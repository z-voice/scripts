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
    CONF_PHONE_OWNERS,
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
from .helpers import phones as list_phones

SECTION_COMMANDS = "commands"
SECTION_FAN = "fan_speeds"
SECTION_LIGHTS = "lighting"
SECTION_VOLUME = "volume_settings"
SECTION_ALARMS = "alarm_settings"
SECTION_PHONES = "phones"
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
    SECTION_DEFAULTS: (CONF_WEATHER_ENTITY, CONF_TODO_ENTITY, CONF_TTS_ENTITY),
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


def _commands_schema(default: bool | None = None) -> vol.Schema:
    """One checkbox per command group."""
    return vol.Schema(
        {
            (
                vol.Required(group, default=default)
                if default is not None
                else vol.Required(group)
            ): selector.BooleanSelector()
            for group in GROUPS
        }
    )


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
            return self.async_create_entry(
                title=ENTRY_TITLE,
                data={},
                options={group: bool(user_input.get(group, True)) for group in GROUPS},
            )
        return self.async_show_form(step_id="user", data_schema=_commands_schema(True))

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
            phone_values = user_input.get(SECTION_PHONES, {})
            options[CONF_DEFAULT_PHONE] = phone_values.get(CONF_DEFAULT_PHONE)
            people = self._people()
            options[CONF_PHONE_OWNERS] = {
                people[label]: list(services)
                for label, services in phone_values.items()
                if label in people and services
            }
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
        owners = current.get(CONF_PHONE_OWNERS) or {}
        suggested[SECTION_PHONES] = {
            label: owners[entity_id]
            for label, entity_id in self._people().items()
            if owners.get(entity_id)
        }
        if current.get(CONF_DEFAULT_PHONE):
            suggested[SECTION_PHONES][CONF_DEFAULT_PHONE] = current[CONF_DEFAULT_PHONE]
        schema = self.add_suggested_values_to_schema(self._schema(), suggested)
        return self.async_show_form(step_id="init", data_schema=schema)

    def _people(self) -> dict[str, str]:
        """Person name shown in the form -> person entity id."""
        people: dict[str, str] = {}
        for state in sorted(
            self.hass.states.async_all("person"), key=lambda s: s.name.lower()
        ):
            label = str(state.attributes.get("friendly_name") or state.name)
            if label in people or label in (CONF_DEFAULT_PHONE,):
                label = f"{label} ({state.entity_id})"
            people[label] = state.entity_id
        return people

    def _phones_section(self, phone_options: list) -> dict:
        """Default phone, and which phone is whose, by the names people say."""
        if not phone_options:
            return {}
        fields: dict[Any, Any] = {
            vol.Optional(CONF_DEFAULT_PHONE): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=phone_options, mode=selector.SelectSelectorMode.DROPDOWN
                )
            )
        }
        for label in self._people():
            fields[vol.Optional(label)] = selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=phone_options,
                    multiple=True,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            )
        return {
            vol.Required(SECTION_PHONES): section(
                vol.Schema(fields), {"collapsed": False}
            )
        }

    def _schema(self) -> vol.Schema:
        found = list_phones(self.hass)
        phone_options = [
            selector.SelectOptionDict(value=service, label=label)
            for service, label in found.items()
        ]
        defaults: dict[Any, Any] = {
            vol.Optional(CONF_WEATHER_ENTITY): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="weather")
            ),
            vol.Optional(CONF_TODO_ENTITY): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="todo")
            ),
        }
        defaults[vol.Optional(CONF_TTS_ENTITY)] = selector.EntitySelector(
            selector.EntitySelectorConfig(domain="tts")
        )

        return vol.Schema(
            {
                vol.Required(SECTION_COMMANDS): section(
                    _commands_schema(), {"collapsed": False}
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
                **self._phones_section(phone_options),
                vol.Required(SECTION_DEFAULTS): section(
                    vol.Schema(defaults), {"collapsed": True}
                ),
            }
        )
