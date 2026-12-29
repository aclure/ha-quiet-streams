"""Set up Quiet Streams from the UI."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
)

from .const import CONF_CLOSE_OTHERS, CONF_HIDE_REPAIRS, CONF_KEEP_OPEN, DOMAIN, PROTECT

OPTIONS = vol.Schema(
    {
        vol.Optional(CONF_KEEP_OPEN, default=[]): EntitySelector(
            EntitySelectorConfig(domain="camera", integration=PROTECT, multiple=True)
        ),
        vol.Required(CONF_HIDE_REPAIRS, default=True): BooleanSelector(),
        vol.Required(CONF_CLOSE_OTHERS, default=False): BooleanSelector(),
    }
)


class QuietStreamsConfigFlow(ConfigFlow, domain=DOMAIN):
    """One form with the options."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the options."""
        if not self.hass.config_entries.async_entries(PROTECT):
            return self.async_abort(reason="no_protect")
        if user_input is not None:
            return self.async_create_entry(
                title="Quiet Streams", data={}, options=user_input
            )
        return self.async_show_form(step_id="user", data_schema=OPTIONS)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> QuietStreamsOptionsFlow:
        """Change the options later."""
        return QuietStreamsOptionsFlow()


class QuietStreamsOptionsFlow(OptionsFlowWithReload):
    """The same form again."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the options."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                OPTIONS, self.config_entry.options
            ),
        )
