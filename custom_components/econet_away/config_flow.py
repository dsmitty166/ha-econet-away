"""Config flow for EcoNet Away: nothing to fill in, it uses the EcoNet integration's sign-in."""

from typing import Any

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult

from .const import DOMAIN, ECONET


class EcoNetAwayConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add EcoNet Away."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for a confirmation, then add it."""
        if not self.hass.config_entries.async_entries(ECONET):
            return self.async_abort(reason="no_econet")
        if user_input is None:
            return self.async_show_form(step_id="user")
        return self.async_create_entry(title="EcoNet Away", data={})
