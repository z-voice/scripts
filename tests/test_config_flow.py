"""Config and options flows."""

from custom_components.z_voice.const import DOMAIN, GROUPS as DEFAULT_GROUPS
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
                "time_date": True,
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


async def test_choose_commands_at_setup(hass: HomeAssistant, tmp_path) -> None:
    """Unticking alarms and reminders at setup leaves their sentences out."""
    hass.config.config_dir = str(tmp_path)
    assert await async_setup_component(hass, "homeassistant", {})
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert {str(k) for k in result["data_schema"].schema} >= {"alarms", "reminders"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"alarms": False, "reminders": False}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry = result["result"]
    assert entry.options["alarms"] is False
    assert entry.options["fan"] is True
    await hass.async_block_till_done()
    sentences = (tmp_path / "custom_sentences" / "en" / "z_voice.yaml").read_text()
    assert "ZVoiceAlarmSet" not in sentences
    assert "ZVoiceReminder:" not in sentences
    assert "ZVoiceFanSpeed" in sentences


async def test_phone_owners_option(hass: HomeAssistant, tmp_path) -> None:
    """The Phones section lists people, and saves which phone is whose."""
    from pytest_homeassistant_custom_component.common import (  # noqa: PLC0415
        MockConfigEntry,
        async_mock_service,
    )

    hass.config.config_dir = str(tmp_path)
    assert await async_setup_component(hass, "homeassistant", {})
    async_mock_service(hass, "notify", "mobile_app_pixel_8")
    async_mock_service(hass, "notify", "mobile_app_iphone")
    hass.states.async_set("person.sam", "home", {"friendly_name": "Sam"})
    entry = MockConfigEntry(domain=DOMAIN, data={}, options={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    phones = next(v for k, v in result["data_schema"].schema.items() if k == "phones")
    assert {str(k) for k in phones.schema.schema} == {"default_phone", "Sam"}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "commands": {g: True for g in DEFAULT_GROUPS},
            "fan_speeds": {"fan_low": 33, "fan_medium": 66, "fan_high": 100},
            "lighting": {"dim_step": 25, "brighten_step": 25},
            "volume_settings": {"volume_step": 1},
            "alarm_settings": {"alarm_ring_minutes": 10, "snooze_minutes": 9},
            "phones": {"Sam": ["mobile_app_pixel_8"]},
            "defaults": {},
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["phone_owners"] == {"person.sam": ["mobile_app_pixel_8"]}
    assert entry.options["default_phone"] is None
