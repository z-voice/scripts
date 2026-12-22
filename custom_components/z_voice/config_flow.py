"""Set up z-voice from the UI, and change its options there."""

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
from homeassistant.data_entry_flow import section
from homeassistant.helpers import selector

from .const import (
    CONF_ALARM_RING_MINUTES,
    CONF_BRIGHTEN_STEP,
    CONF_DEFAULT_PHONE,
    CONF_DIM_STEP,
    CONF_FAN_HIGH,
    CONF_FAN_LOW,
    CONF_FAN_MEDIUM,
    CONF_SNOOZE_MINUTES,
    CONF_TODO_ENTITY,
    CONF_TTS_ENTITY,
    CONF_VOLUME_STEP,
    CONF_WEATHER_ENTITY,
    DEFAULTS,
    DOMAIN,
    ENTRY_TITLE,
    GROUPS,
)

SECTION_COMMANDS = "commands"
SECTION_FAN = "fan_speeds"
SECTION_LIGHTS = "lighting"
SECTION_VOLUME = "volume_settings"
SECTION_ALARMS = "alarm_settings"
SECTION_DEFAULTS = "defaults"

_PERCENT = selector.NumberSelector(
    selector.NumberSelectorConfig(
        min=1,
        max=100,
        step=1,
        unit_of_measurement="%",
        mode=selector.NumberSelectorMode.SLIDER,
    )
)
_VOLUME_STEP = selector.NumberSelector(
    selector.NumberSelectorConfig(
        min=1, max=5, step=1, mode=selector.NumberSelectorMode.SLIDER
    )
)

_MINUTES = selector.NumberSelector(
    selector.NumberSelectorConfig(
        min=1,
        max=30,
        step=1,
        unit_of_measurement="min",
        mode=selector.NumberSelectorMode.BOX,
    )
)

_SECTION_KEYS = {
    SECTION_COMMANDS: GROUPS,
    SECTION_FAN: (CONF_FAN_LOW, CONF_FAN_MEDIUM, CONF_FAN_HIGH),
    SECTION_LIGHTS: (CONF_DIM_STEP, CONF_BRIGHTEN_STEP),
    SECTION_VOLUME: (CONF_VOLUME_STEP,),
    SECTION_ALARMS: (CONF_ALARM_RING_MINUTES, CONF_SNOOZE_MINUTES),
    SECTION_DEFAULTS: (
        CONF_WEATHER_ENTITY,
        CONF_TODO_ENTITY,
        CONF_DEFAULT_PHONE,
        CONF_TTS_ENTITY,
    ),
}
_INT_KEYS = {
    CONF_FAN_LOW,
    CONF_FAN_MEDIUM,
    CONF_FAN_HIGH,
    CONF_DIM_STEP,
    CONF_BRIGHTEN_STEP,
    CONF_VOLUME_STEP,
    CONF_ALARM_RING_MINUTES,
    CONF_SNOOZE_MINUTES,
}


class ZVoiceConfigFlow(ConfigFlow, domain=DOMAIN):
    """One click to add z-voice; everything else is in the options."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm and create the entry."""
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        if user_input is not None:
            return self.async_create_entry(title=ENTRY_TITLE, data={})
        return self.async_show_form(step_id="user")

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> ZVoiceOptionsFlow:
        """Return the options flow."""
        return ZVoiceOptionsFlow()


class ZVoiceOptionsFlow(OptionsFlowWithReload):
    """Turn command groups on and off, and change their defaults."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show every option on one page, grouped into sections."""
        if user_input is not None:
            options: dict[str, Any] = {}
            for section_key, keys in _SECTION_KEYS.items():
                values = user_input.get(section_key, {})
                for key in keys:
                    value = values.get(key)
                    if key in _INT_KEYS and value is not None:
                        value = int(value)
                    options[key] = value
            return self.async_create_entry(data=options)

        current = {
            **DEFAULTS,
            **dict.fromkeys(GROUPS, True),
            **self.config_entry.options,
        }
        suggested = {
            section_key: {
                key: current.get(key) for key in keys if current.get(key) is not None
            }
            for section_key, keys in _SECTION_KEYS.items()
        }
        schema = self.add_suggested_values_to_schema(self._schema(), suggested)
        return self.async_show_form(step_id="init", data_schema=schema)

    def _schema(self) -> vol.Schema:
        phones = sorted(
            name
            for name in self.hass.services.async_services().get("notify", {})
            if name.startswith("mobile_app_")
        )
        defaults: dict[Any, Any] = {
            vol.Optional(CONF_WEATHER_ENTITY): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="weather")
            ),
            vol.Optional(CONF_TODO_ENTITY): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="todo")
            ),
        }
        if phones:
            defaults[vol.Optional(CONF_DEFAULT_PHONE)] = selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=phones, mode=selector.SelectSelectorMode.DROPDOWN
                )
            )
        defaults[vol.Optional(CONF_TTS_ENTITY)] = selector.EntitySelector(
            selector.EntitySelectorConfig(domain="tts")
        )

        return vol.Schema(
            {
                vol.Required(SECTION_COMMANDS): section(
                    vol.Schema(
                        {
                            vol.Required(group): selector.BooleanSelector()
                            for group in GROUPS
                        }
                    ),
                    {"collapsed": False},
                ),
                vol.Required(SECTION_FAN): section(
                    vol.Schema(
                        {
                            vol.Required(CONF_FAN_LOW): _PERCENT,
                            vol.Required(CONF_FAN_MEDIUM): _PERCENT,
                            vol.Required(CONF_FAN_HIGH): _PERCENT,
                        }
                    ),
                    {"collapsed": True},
                ),
                vol.Required(SECTION_LIGHTS): section(
                    vol.Schema(
                        {
                            vol.Required(CONF_DIM_STEP): _PERCENT,
                            vol.Required(CONF_BRIGHTEN_STEP): _PERCENT,
                        }
                    ),
                    {"collapsed": True},
                ),
                vol.Required(SECTION_VOLUME): section(
                    vol.Schema({vol.Required(CONF_VOLUME_STEP): _VOLUME_STEP}),
                    {"collapsed": True},
                ),
                vol.Required(SECTION_ALARMS): section(
                    vol.Schema(
                        {
                            vol.Required(CONF_ALARM_RING_MINUTES): _MINUTES,
                            vol.Required(CONF_SNOOZE_MINUTES): _MINUTES,
                        }
                    ),
                    {"collapsed": True},
                ),
                vol.Required(SECTION_DEFAULTS): section(
                    vol.Schema(defaults), {"collapsed": True}
                ),
            }
        )
