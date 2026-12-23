"""EcoNet Away: the EcoNet app's "I'm Away" as a switch.

It has no connection of its own. It uses the one the built-in EcoNet integration keeps open.
"""

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady

from .const import ECONET

PLATFORMS = [Platform.SWITCH]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up EcoNet Away once EcoNet itself is running."""
    if not any(
        e.state is ConfigEntryState.LOADED
        for e in hass.config_entries.async_entries(ECONET)
    ):
        raise ConfigEntryNotReady("EcoNet is not ready yet")
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload EcoNet Away."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
