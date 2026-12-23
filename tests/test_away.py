"""Run EcoNet Away next to the real EcoNet integration and pyeconet. Only the cloud is faked.

Needs homeassistant and pyeconet installed: python tests/test_away.py
"""

import asyncio
import json
from pathlib import Path
import shutil
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from homeassistant import bootstrap, config_entries, loader
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from pyeconet import EcoNetApiInterface

ROOT = Path(__file__).parents[1]
LIMITS = {"lowerLimit": 50, "upperLimit": 90}


def cloud(away: bool = False, **location) -> list[dict]:
    """Return what the cloud says about the account."""
    return [
        {
            "location_id": "LOC1",
            "@AWAY": away,
            "@LOCATION_NAME": "Home",
            "equiptments": [
                {
                    "device_type": "HVAC",
                    "device_name": "dev1",
                    "serial_number": "ser1",
                    "@TYPE": "HVAC",
                    "@NAME": {"value": "Thermostat"},
                    "@AWAY": away,
                    "@CONNECTED": True,
                    "@RUNNINGSTATUS": "",
                    "@SETPOINT": {"value": 65, "constraints": LIMITS},
                    "@HEATSETPOINT": {"value": 65, "constraints": LIMITS},
                    "@COOLSETPOINT": {"value": 75, "constraints": LIMITS},
                    "@MODE": {"value": 0, "constraints": {"enumText": ["Heating", "Cooling", "Auto", "Fan Only", "Off"]}},
                    "@FANSPEED": {"value": 0, "constraints": {"enumText": ["Auto", "Low", "Medium", "High"]}},
                }
            ],
            **location,
        }
    ]


async def main() -> None:
    """Run all the checks in one Home Assistant."""
    config = Path(tempfile.mkdtemp())
    shutil.copytree(ROOT / "custom_components", config / "custom_components")
    sys.path.insert(0, str(config))
    hass = HomeAssistant(str(config))
    hass.config.skip_pip = True
    loader.async_setup(hass)
    hass.config_entries = config_entries.ConfigEntries(hass, {})
    await bootstrap.async_load_base_functionality(hass)
    await async_setup_component(hass, "homeassistant", {})

    api = EcoNetApiInterface("a@b.c", "x", account_id="acc", user_token="tok")
    api._mqtt_client = client = Mock()
    client.is_connected.return_value = True
    client.publish.return_value = SimpleNamespace(rc=0)
    now = {"locations": cloud()}

    async def get_location():
        api._locations = json.loads(json.dumps(now["locations"]))
        return api._locations

    api._get_location = get_location
    api.subscribe = Mock()
    api.unsubscribe = Mock()

    def push(**message) -> None:
        """A message from the cloud, on pyeconet's own path."""
        api._on_message(None, None, SimpleNamespace(topic="t", payload=json.dumps(message)))

    def state() -> str | None:
        found = hass.states.get("switch.thermostat_away")
        return found and found.state

    async def call(service: str) -> None:
        await hass.services.async_call("switch", service, {"entity_id": "switch.thermostat_away"}, blocking=True)

    flows = hass.config_entries.flow
    with patch.object(EcoNetApiInterface, "login", AsyncMock(return_value=api)), patch(
        "custom_components.econet_away.switch.CHECK_AFTER", 0.2
    ):
        no = await flows.async_init("econet_away", context={"source": "user"})
        assert no["type"] == "abort" and no["reason"] == "no_econet", no
        form = await flows.async_init("econet", context={"source": "user"})
        done = await flows.async_configure(form["flow_id"], {"email": "a@b.c", "password": "x"})
        await hass.async_block_till_done()
        econet = done["result"]
        assert econet.state.name == "LOADED", econet.state
        assert hass.states.get("climate.thermostat").state == "heat"

        form = await flows.async_init("econet_away", context={"source": "user"})
        assert form["type"] == "form", form
        done = await flows.async_configure(form["flow_id"], {})
        await hass.async_block_till_done()
        entry = done["result"]
        assert entry.state.name == "LOADED", entry.state
        assert state() == "off", hass.states.async_entity_ids()
        print("ok   set up:", hass.states.get("switch.thermostat_away").name)
        mine = er.async_get(hass).async_get("switch.thermostat_away")
        assert mine.device_id == er.async_get(hass).async_get("climate.thermostat").device_id
        print("ok   on the thermostat's device")
        again = await flows.async_init("econet_away", context={"source": "user"})
        assert again["type"] == "abort", again
        client.publish.assert_not_called()
        print("ok   setting up sends nothing")

        await call("turn_on")
        topic, payload = client.publish.call_args.args
        payload = json.loads(payload)
        assert topic == "user/acc/device/desired"
        assert payload.pop("transactionId").startswith("ANDROID_")
        assert payload == {"location_id": "LOC1", "@AWAY": True}, payload
        print("ok   away sends", payload)
        push(**{"device_name": "dev1", "serial_number": "ser1", "@AWAY": True})
        await hass.async_block_till_done()
        assert state() == "on"
        print("ok   a pushed change shows")
        now["locations"] = cloud(True)

        client.publish.reset_mock()
        await call("turn_off")
        assert json.loads(client.publish.call_args.args[1])["@AWAY"] is False
        now["locations"] = cloud(False)
        await asyncio.sleep(0.5)
        await hass.async_block_till_done()
        assert state() == "off"
        print("ok   without a push, it asks the cloud")

        client.is_connected.return_value = False
        client.publish.reset_mock()
        try:
            await call("turn_on")
        except HomeAssistantError as err:
            print("ok   not connected:", err)
        else:
            raise AssertionError("should have failed")
        client.publish.assert_not_called()
        client.is_connected.return_value = True

        await hass.config_entries.async_unload(econet.entry_id)
        hass.states.async_set("sensor.x", "1")
        await hass.async_block_till_done()
        await hass.config_entries.async_setup(econet.entry_id)
        await hass.async_block_till_done()
        push(**{"device_name": "dev1", "serial_number": "ser1", "@AWAY": True})
        await hass.async_block_till_done()
        assert state() == "on", state()
        print("ok   survives a reload of EcoNet")

        assert await hass.config_entries.async_remove(entry.entry_id)
        await hass.async_block_till_done()
        assert state() is None and hass.states.get("climate.thermostat").state == "heat"
        print("ok   removing it leaves EcoNet alone")
    await hass.async_stop(force=True)


if __name__ == "__main__":
    asyncio.run(main())
    print("all ok")
