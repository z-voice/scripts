"""Config and options flows."""

from custom_components.z_voice.const import DOMAIN
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.setup import async_setup_component


async def test_user_flow_and_options(hass: HomeAssistant, tmp_path) -> None:
    hass.config.config_dir = str(tmp_path)
    assert await async_setup_component(hass, "homeassistant", {})
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry = result["result"]
    await hass.async_block_till_done()

    # Only one z-voice.
    again = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert again["type"] is FlowResultType.ABORT

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "commands": {
                "fan": True,
                "volume": True,
                "lights": False,
                "timed": True,
                "weather": True,
                "reminders": True,
                "alarms": True,
                "phone": True,
                "media": True,
                "shopping_list": True,
            },
            "fan_speeds": {"fan_low": 20, "fan_medium": 50, "fan_high": 90},
            "lighting": {"dim_step": 10, "brighten_step": 30},
            "volume_settings": {"volume_step": 2},
            "alarm_settings": {"alarm_ring_minutes": 5, "snooze_minutes": 10},
            "defaults": {"weather_entity": "weather.home"},
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options["lights"] is False
    assert entry.options["fan_low"] == 20
    assert entry.options["volume_step"] == 2
    assert entry.options["snooze_minutes"] == 10
    assert entry.options["weather_entity"] == "weather.home"
    assert entry.options["todo_entity"] is None
