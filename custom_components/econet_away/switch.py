"""The switch: on is "I'm Away", off is "I'm Home".

Away belongs to a location (a home), not to one device. The app publishes
{"location_id": ..., "@AWAY": true} and the cloud then reports the new state for the
equipment in that location. An away command for a single device is ignored by at least
some equipment. pyeconet has no command for a location, so this sends it over pyeconet's
connection.
"""

from collections.abc import Iterator
from datetime import datetime
import json
import logging
from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_call_later
from homeassistant.util import slugify

from .const import ECONET

_LOGGER = logging.getLogger(__name__)

PARALLEL_UPDATES = 1
PUSH_UPDATE = "econet.push_update"  # the EcoNet integration sends this after every message
CHECK_AFTER = 8  # seconds after a command to ask the cloud what it is now


def _equipment(entry: ConfigEntry) -> list[Any]:
    """Return all the equipment of an EcoNet entry, thermostats first."""
    if entry.state is not ConfigEntryState.LOADED:
        return []
    groups = entry.runtime_data
    order = sorted(groups, key=lambda kind: getattr(kind, "name", "") != "THERMOSTAT")
    return [equipment for kind in order for equipment in groups[kind]]


def _locations(entry: ConfigEntry) -> Iterator[tuple[str, dict, list[Any]]]:
    """Yield the id, the raw data and the equipment of each location."""
    equipment = _equipment(entry)
    if not equipment:
        return
    for location in equipment[0]._api._locations:  # noqa: SLF001
        location_id = location.get("location_id")
        serials = {e.get("serial_number") for e in location.get("equiptments") or []}
        inside = [e for e in equipment if e.serial_number in serials]
        if location_id and inside:
            yield str(location_id), location, inside


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add a switch for each location."""
    switches = [
        EcoNetAwaySwitch(hass, econet, location_id, inside[0])
        for econet in hass.config_entries.async_entries(ECONET)
        for location_id, _, inside in _locations(econet)
    ]
    if not switches:
        _LOGGER.warning("EcoNet did not report a location id, so Away can't be offered")
    async_add_entities(switches)


class EcoNetAwaySwitch(SwitchEntity):
    """Away for one EcoNet location."""

    _attr_has_entity_name = True
    _attr_translation_key = "away"
    _attr_icon = "mdi:home-export-outline"
    _attr_should_poll = False

    def __init__(
        self, hass: HomeAssistant, econet: ConfigEntry, location_id: str, main: Any
    ) -> None:
        """Remember where to look. The equipment itself is read again each time, as EcoNet can reload."""
        self._econet = econet
        self._location_id = location_id
        self._check: CALLBACK_TYPE | None = None
        self._attr_unique_id = f"{location_id}_away"
        self.entity_id = f"switch.{slugify(main.device_name)}_away"
        self.device_entry = dr.async_get(hass).async_get_device_by_identifier(
            (ECONET, main.device_id), econet.entry_id
        )

    def _find(self) -> tuple[dict, list[Any]] | None:
        """Return this location as it is now."""
        for location_id, location, inside in _locations(self._econet):
            if location_id == self._location_id:
                return location, inside
        return None

    @property
    def available(self) -> bool:
        """Return if EcoNet is running and still has this location."""
        return self._find() is not None

    @property
    def is_on(self) -> bool | None:
        """Return if the location is away. The equipment's own value is the freshest: it is pushed."""
        if (found := self._find()) is None:
            return None
        location, inside = found
        told = [
            info["@AWAY"]
            for e in inside
            if isinstance((info := e._equipment_info).get("@AWAY"), bool)  # noqa: SLF001
        ]
        return any(told) if told else bool(location.get("@AWAY"))

    async def async_added_to_hass(self) -> None:
        """Follow EcoNet's updates."""
        self.async_on_remove(
            async_dispatcher_connect(self.hass, PUSH_UPDATE, self._updated)
        )
        self.async_on_remove(self._cancel_check)

    @callback
    def _updated(self) -> None:
        self.async_write_ha_state()

    @callback
    def _cancel_check(self) -> None:
        if self._check:
            self._check()
            self._check = None

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Set I'm Away."""
        await self._send(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Set I'm Home."""
        await self._send(False)

    async def _send(self, away: bool) -> None:
        if (found := self._find()) is None:
            raise HomeAssistantError("EcoNet is not available")
        api = found[1][0]._api  # noqa: SLF001
        client = getattr(api, "_mqtt_client", None)
        if client is None or not client.is_connected():
            raise HomeAssistantError("EcoNet is not connected, so Away was not changed")
        now = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
        payload = {
            "transactionId": f"ANDROID_{now}",
            "location_id": self._location_id,
            "@AWAY": away,
        }
        result = await self.hass.async_add_executor_job(
            client.publish,
            f"user/{api.account_id}/device/desired",
            json.dumps(payload),
        )
        if result.rc != 0:
            raise HomeAssistantError(f"EcoNet did not take the change ({result.rc})")
        self._cancel_check()
        self._check = async_call_later(self.hass, CHECK_AFTER, self._refresh)

    async def _refresh(self, _now: datetime) -> None:
        """Ask the cloud what it is now, in case it didn't push the change."""
        self._check = None
        if (found := self._find()) is None:
            return
        try:
            await found[1][0]._api.refresh_equipment()  # noqa: SLF001
        except Exception as err:  # noqa: BLE001 - only a check, the next push corrects it
            _LOGGER.debug("Could not check Away: %s", err)
        self.async_write_ha_state()
