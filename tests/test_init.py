"""End-to-end tests: spoken text through Home Assistant's default agent to service calls."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_mock_service,
)

from custom_components.z_voice.const import DOMAIN
from homeassistant.components import conversation
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import Context, HomeAssistant, SupportsResponse
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
    intent,
)
from homeassistant.setup import async_setup_component

PLATFORM_ENTRY = "test_platform"


@pytest.fixture
def no_wait():
    """Run delayed jobs straight away."""
    with patch("custom_components.z_voice.helpers._sleep", AsyncMock()) as sleep:
        yield sleep


async def _entity(
    hass: HomeAssistant,
    entity_id: str,
    state: str,
    *,
    area_id: str | None = None,
    device_id: str | None = None,
    **attributes,
) -> None:
    domain, object_id = entity_id.split(".")
    entry = er.async_get(hass).async_get_or_create(
        domain,
        PLATFORM_ENTRY,
        object_id,
        suggested_object_id=object_id,
        device_id=device_id,
    )
    assert entry.entity_id == entity_id
    if area_id:
        er.async_get(hass).async_update_entity(entity_id, area_id=area_id)
    attributes.setdefault("friendly_name", object_id.replace("_", " ").title())
    hass.states.async_set(entity_id, state, attributes)


@pytest.fixture
async def home(hass: HomeAssistant, tmp_path: Path) -> dict:
    """A house with a kitchen satellite, lights, fans, weather and a shopping list."""
    hass.config.config_dir = str(tmp_path)
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "conversation", {})
    assert await async_setup_component(hass, "intent", {})

    areas = ar.async_get(hass)
    kitchen = areas.async_create("Kitchen")
    bedroom = areas.async_create("Bedroom")

    platform_entry = MockConfigEntry(domain="test")
    platform_entry.add_to_hass(hass)
    satellite = dr.async_get(hass).async_get_or_create(
        config_entry_id=platform_entry.entry_id,
        identifiers={("test", "kitchen-satellite")},
        name="Kitchen satellite",
    )
    dr.async_get(hass).async_update_device(satellite.id, area_id=kitchen.id)

    await _entity(
        hass,
        "media_player.kitchen_satellite",
        "idle",
        device_id=satellite.id,
        volume_level=0.5,
    )
    await _entity(
        hass,
        "assist_satellite.kitchen_satellite",
        "idle",
        device_id=satellite.id,
        supported_features=1,
    )
    await _entity(
        hass, "light.kitchen_ceiling", "on", area_id=kitchen.id, brightness=200
    )
    await _entity(hass, "light.kitchen_lamp", "off", area_id=kitchen.id)
    await _entity(hass, "light.bedroom_lamp", "on", area_id=bedroom.id, brightness=100)
    await _entity(
        hass,
        "fan.bedroom_fan",
        "on",
        area_id=bedroom.id,
        percentage=33,
        supported_features=1,
    )
    await _entity(
        hass, "fan.kitchen_fan", "off", area_id=kitchen.id, supported_features=1
    )
    await _entity(hass, "switch.porch_light", "off")
    await _entity(
        hass,
        "media_player.living_room_speaker",
        "playing",
        media_title="Blue in Green",
        media_artist="Miles Davis",
    )
    hass.states.async_set(
        "weather.home",
        "cloudy",
        {"temperature": 54.4, "temperature_unit": "°F", "friendly_name": "Home"},
    )
    await _entity(hass, "todo.shopping_list", "2", friendly_name="Shopping List")

    calls = {
        name: async_mock_service(hass, *name.split("."))
        for name in (
            "fan.set_percentage",
            "fan.increase_speed",
            "light.turn_on",
            "switch.turn_on",
            "switch.turn_off",
            "media_player.volume_set",
            "media_player.volume_mute",
            "media_player.media_pause",
            "media_player.media_next_track",
            "media_player.media_stop",
            "media_player.play_media",
            "media_player.join",
            "music_assistant.transfer_queue",
            "assist_satellite.announce",
            "todo.add_item",
            "notify.mobile_app_sams_phone",
        )
    }
    calls["weather.get_forecasts"] = async_mock_service(
        hass,
        "weather",
        "get_forecasts",
        supports_response=SupportsResponse.ONLY,
        response={
            "weather.home": {
                "forecast": [
                    {
                        "datetime": "2026-12-22T12:00:00+00:00",
                        "condition": "rainy",
                        "temperature": 58,
                        "templow": 47,
                        "precipitation_probability": 70,
                    },
                    {
                        "datetime": "2026-12-23T12:00:00+00:00",
                        "condition": "sunny",
                        "temperature": 61,
                        "templow": 45,
                        "precipitation_probability": 5,
                    },
                ]
            }
        },
    )
    calls["todo.get_items"] = async_mock_service(
        hass,
        "todo",
        "get_items",
        supports_response=SupportsResponse.ONLY,
        response={
            "todo.shopping_list": {
                "items": [
                    {"summary": "milk"},
                    {"summary": "eggs"},
                    {"summary": "bread"},
                ]
            }
        },
    )

    entry = MockConfigEntry(domain=DOMAIN, title="z-voice", data={}, options={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return {"entry": entry, "satellite": satellite.id, "calls": calls, "tmp": tmp_path}


async def _say(hass: HomeAssistant, text: str, device_id: str | None = None) -> str:
    result = await conversation.async_converse(
        hass, text, None, Context(), language="en", device_id=device_id
    )
    return result.response.speech["plain"]["speech"]


async def test_sentences_installed(hass: HomeAssistant, home: dict) -> None:
    path = home["tmp"] / "custom_sentences" / "en" / "z_voice.yaml"
    assert path.read_text().startswith("# Managed by the z-voice integration.")
    assert "ZVoiceFanSpeed" in path.read_text()


async def test_fan_speed(hass: HomeAssistant, home: dict) -> None:
    speech = await _say(hass, "set the bedroom fan to high")
    assert speech == "Set Bedroom Fan to high."
    call = home["calls"]["fan.set_percentage"][-1]
    assert call.data == {"entity_id": ["fan.bedroom_fan"], "percentage": 100}

    # No name: the fan in the satellite's room.
    await _say(hass, "set the fan to low", home["satellite"])
    call = home["calls"]["fan.set_percentage"][-1]
    assert call.data == {"entity_id": ["fan.kitchen_fan"], "percentage": 33}

    await _say(hass, "turn the bedroom fan up")
    assert home["calls"]["fan.increase_speed"][-1].data["entity_id"] == [
        "fan.bedroom_fan"
    ]


async def test_volume(hass: HomeAssistant, home: dict) -> None:
    assert await _say(hass, "volume 7", home["satellite"]) == "Volume 7."
    call = home["calls"]["media_player.volume_set"][-1]
    assert call.data == {
        "entity_id": "media_player.kitchen_satellite",
        "volume_level": 0.7,
    }

    assert await _say(hass, "louder", home["satellite"]) == "Volume 6."
    assert home["calls"]["media_player.volume_set"][-1].data["volume_level"] == 0.6

    await _say(hass, "mute", home["satellite"])
    assert home["calls"]["media_player.volume_mute"][-1].data["is_volume_muted"] is True


async def test_dim_uses_satellite_area(hass: HomeAssistant, home: dict) -> None:
    speech = await _say(hass, "dim the lights", home["satellite"])
    assert speech == "Dimmed the Kitchen lights."
    call = home["calls"]["light.turn_on"][-1]
    # Only the light that is on is dimmed.
    assert call.data == {
        "entity_id": ["light.kitchen_ceiling"],
        "brightness_step_pct": -25,
    }

    await _say(hass, "brighten the bedroom lights", home["satellite"])
    call = home["calls"]["light.turn_on"][-1]
    assert call.data == {"entity_id": ["light.bedroom_lamp"], "brightness_step_pct": 25}


async def test_timed_action(hass: HomeAssistant, home: dict, no_wait) -> None:
    speech = await _say(hass, "turn on the porch light for 10 minutes")
    assert speech == "Turned Porch Light on for 10 minutes."
    await hass.async_block_till_done()
    no_wait.assert_awaited_with(600.0)
    assert home["calls"]["switch.turn_on"][-1].data["entity_id"] == [
        "switch.porch_light"
    ]
    assert home["calls"]["switch.turn_off"][-1].data["entity_id"] == [
        "switch.porch_light"
    ]


async def test_weather(hass: HomeAssistant, home: dict) -> None:
    with patch(
        "custom_components.z_voice.intents.dt_util.now",
        return_value=__import__("datetime").datetime.fromisoformat(
            "2026-12-22T10:00:00+00:00"
        ),
    ):
        speech = await _say(hass, "what's the weather")
        assert speech == (
            "Right now it's 54 degrees with cloudy skies. Today, expect rain with a "
            "high of 58 and a low of 47, and a 70 percent chance of rain."
        )
        speech = await _say(hass, "what's tomorrow's weather")
        assert speech == "Tomorrow, expect sunshine with a high of 61 and a low of 45."
        assert (
            await _say(hass, "will it rain tomorrow")
            == "No, rain isn't expected tomorrow."
        )
        assert await _say(hass, "tomorrow's forecast") == (
            "Tomorrow, expect sunshine with a high of 61 and a low of 45."
        )
        assert (await _say(hass, "weather")).startswith("Right now it's 54 degrees")
        assert (await _say(hass, "forecast")).startswith("Right now it's 54 degrees")
        assert await _say(hass, "temperature") == (
            "It's 54 degrees outside. Today, a high of 58 and a low of 47."
        )


async def test_reminder(hass: HomeAssistant, home: dict, no_wait) -> None:
    speech = await _say(
        hass, "remind me to call my mom in 20 minutes", home["satellite"]
    )
    assert speech == "Okay, I'll remind you to call your mom in 20 minutes."
    await hass.async_block_till_done()
    call = home["calls"]["assist_satellite.announce"][-1]
    assert call.data == {
        "entity_id": "assist_satellite.kitchen_satellite",
        "message": "Reminder: call your mom",
    }


async def test_reminder_resplit(hass: HomeAssistant, home: dict, no_wait) -> None:
    speech = await _say(
        hass, "remind me to look at the oven in 5 minutes", home["satellite"]
    )
    assert speech == "Okay, I'll remind you to look at the oven in 5 minutes."


async def test_find_phone(hass: HomeAssistant, home: dict) -> None:
    assert await _say(hass, "find my phone") == "Ringing your phone."
    call = home["calls"]["notify.mobile_app_sams_phone"][-1]
    assert call.data["data"]["channel"] == "alarm_stream"
    assert call.data["data"]["push"]["sound"]["critical"] == 1
    assert await _say(hass, "find sam's phone") == "Ringing sam's phone."


async def test_media(hass: HomeAssistant, home: dict, no_wait) -> None:
    assert await _say(hass, "what's playing", home["satellite"]) == (
        "This is Blue in Green by Miles Davis."
    )
    await _say(hass, "pause", home["satellite"])
    call = home["calls"]["media_player.media_pause"][-1]
    assert call.data["entity_id"] == "media_player.living_room_speaker"
    await _say(hass, "next song", home["satellite"])
    assert home["calls"]["media_player.media_next_track"]
    speech = await _say(hass, "stop playing in 30 minutes", home["satellite"])
    assert speech == "Okay, I'll stop the music in 30 minutes."
    await hass.async_block_till_done()
    assert home["calls"]["media_player.media_stop"]


async def test_shopping_list(hass: HomeAssistant, home: dict) -> None:
    speech = await _say(hass, "put milk on the grocery list")
    assert speech == "Added milk to your shopping list."
    call = home["calls"]["todo.add_item"][-1]
    assert call.data == {"entity_id": "todo.shopping_list", "item": "milk"}
    speech = await _say(hass, "what's on my shopping list")
    assert speech == "You have 3 items: milk, eggs and bread."


async def test_disable_group_and_unload(hass: HomeAssistant, home: dict) -> None:
    entry = home["entry"]
    path = home["tmp"] / "custom_sentences" / "en" / "z_voice.yaml"
    hass.config_entries.async_update_entry(entry, options={"fan": False})
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert "ZVoiceFanSpeed" not in path.read_text()
    assert "ZVoiceVolumeSet" in path.read_text()
    handlers = {h.intent_type for h in intent.async_get(hass)}
    assert "ZVoiceFanSpeed" not in handlers
    assert "ZVoiceVolumeSet" in handlers

    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED
    assert not path.exists()
    assert not {h.intent_type for h in intent.async_get(hass)} & {"ZVoiceVolumeSet"}


async def test_leaves_user_file_alone(hass: HomeAssistant, tmp_path: Path) -> None:
    hass.config.config_dir = str(tmp_path)
    path = tmp_path / "custom_sentences" / "en" / "z_voice.yaml"
    path.parent.mkdir(parents=True)
    path.write_text("language: en\n")
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "conversation", {})
    entry = MockConfigEntry(domain=DOMAIN, data={}, options={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert path.read_text() == "language: en\n"
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert path.read_text() == "language: en\n"


PHRASES = {
    "set the bedroom fan to medium": "ZVoiceFanSpeed",
    "turn the bedroom fan on high": "ZVoiceFanSpeed",
    "set the kitchen fan to 2": "ZVoiceFanSpeed",
    "turn the bedroom fan down": "ZVoiceFanStep",
    "volume 4": "ZVoiceVolumeSet",
    "set the volume to 10": "ZVoiceVolumeSet",
    "set volume 3": "ZVoiceVolumeSet",
    "louder": "ZVoiceVolumeStep",
    "quieter": "ZVoiceVolumeStep",
    "turn it up": "ZVoiceVolumeStep",
    "turn it down": "ZVoiceVolumeStep",
    "mute": "ZVoiceVolumeMute",
    "unmute": "ZVoiceVolumeMute",
    "dim the lights": "ZVoiceLightStep",
    "dim": "ZVoiceLightStep",
    "brighten the lights": "ZVoiceLightStep",
    "dim the kitchen lights": "ZVoiceLightStep",
    "brighten the lights in the bedroom": "ZVoiceLightStep",
    "turn on the porch light for 5 minutes": "ZVoiceTimedAction",
    "turn off the kitchen ceiling for an hour": "ZVoiceTimedAction",
    "run the bedroom fan for 20 minutes": "ZVoiceTimedAction",
    "what's the weather": "ZVoiceWeather",
    "what is the weather like today": "ZVoiceWeather",
    "what's the forecast": "ZVoiceWeather",
    "will it rain today": "ZVoiceWeather",
    "what's tomorrow's weather": "ZVoiceWeather",
    "remind me to take out the trash in 10 minutes": "ZVoiceReminder",
    "remind me to call grandma at 5 pm": "ZVoiceReminder",
    "remind me at 7:30 to feed the cat": "ZVoiceReminder",
    "find my phone": "ZVoiceFindPhone",
    "where is my phone": "ZVoiceFindPhone",
    "find sam's phone": "ZVoiceFindPhone",
    "ring sam's phone": "ZVoiceFindPhone",
    "pause": "ZVoiceMediaControl",
    "resume": "ZVoiceMediaControl",
    "next song": "ZVoiceMediaControl",
    "previous track": "ZVoiceMediaControl",
    "next": "ZVoiceMediaControl",
    "what's playing": "ZVoiceWhatsPlaying",
    "stop playing in 30 minutes": "ZVoiceSleepTimer",
    "put eggs on the grocery list": "ZVoiceListAdd",
    "add oat milk to groceries": "ZVoiceListAdd",
    "add bread to my shopping list": "ZVoiceListAdd",
    "what's on my shopping list": "ZVoiceListRead",
    "read my grocery list": "ZVoiceListRead",
    "what are my reminders": "ZVoiceReminderList",
    "cancel my reminder": "ZVoiceReminderCancel",
    "cancel all my reminders": "ZVoiceReminderCancel",
    "cancel my reminder to call mom": "ZVoiceReminderCancel",
    "wake me up at 7": "ZVoiceAlarmSet",
    "wake me up tomorrow at 6:30": "ZVoiceAlarmSet",
    "set an alarm for 7 am on weekdays": "ZVoiceAlarmSet",
    "set an alarm for 6:30 every monday and friday": "ZVoiceAlarmSet",
    "stop": "ZVoiceAlarmStop",
    "stop the alarm": "ZVoiceAlarmStop",
    "snooze": "ZVoiceAlarmStop",
    "snooze for 5 minutes": "ZVoiceAlarmStop",
    "cancel my alarm": "ZVoiceAlarmCancel",
    "cancel my 7 am alarm": "ZVoiceAlarmCancel",
    "cancel all my alarms": "ZVoiceAlarmCancel",
    "what alarms do I have": "ZVoiceAlarmList",
    "when is my alarm": "ZVoiceAlarmList",
    "move the music to the kitchen": "ZVoiceMediaMove",
    "play this in the bedroom": "ZVoiceMediaMove",
    "play this in the kitchen too": "ZVoiceMediaMove",
    "play the music everywhere": "ZVoiceMediaMove",
    "stop playing": "ZVoiceMediaControl",
    "weather": "ZVoiceWeather",
    "forecast": "ZVoiceWeather",
    "temperature": "ZVoiceWeather",
    "tomorrow's forecast": "ZVoiceWeather",
    "forecast for tomorrow": "ZVoiceWeather",
    "weather tomorrow": "ZVoiceWeather",
    "what's the temperature outside": "ZVoiceWeather",
    "how cold is it outside": "ZVoiceWeather",
    "time": "ZVoiceTime",
    "what time is it": "ZVoiceTime",
    "the time": "ZVoiceTime",
    "date": "ZVoiceDate",
    "what day is it": "ZVoiceDate",
    "what's the date": "ZVoiceDate",
}


@pytest.mark.parametrize(("text", "intent_type"), PHRASES.items())
async def test_phrases(
    hass: HomeAssistant, home: dict, text: str, intent_type: str
) -> None:
    agent = conversation.async_get_agent(hass)
    result = await agent.async_recognize_intent(
        conversation.ConversationInput(
            text=text,
            context=Context(),
            conversation_id=None,
            device_id=home["satellite"],
            satellite_id=None,
            language="en",
            agent_id=conversation.HOME_ASSISTANT_AGENT,
        )
    )
    assert result is not None, text
    assert result.intent.name == intent_type


async def test_builtin_sentences_still_work(hass: HomeAssistant, home: dict) -> None:
    """z-voice must not break Home Assistant's own sentences."""
    calls = async_mock_service(hass, "light", "turn_off")
    await _say(hass, "turn off the bedroom lamp")
    assert calls and calls[-1].data["entity_id"] == ["light.bedroom_lamp"]


async def test_llm_tools_convert(hass: HomeAssistant, home: dict) -> None:
    """Every z-voice intent must be usable as an LLM tool without errors."""
    from voluptuous_openapi import convert  # noqa: PLC0415

    from homeassistant.helpers import llm  # noqa: PLC0415

    api = await llm.async_get_api(
        hass,
        llm.LLM_API_ASSIST,
        llm.LLMContext(
            platform="test",
            context=Context(),
            language="en",
            assistant="conversation",
            device_id=home["satellite"],
        ),
    )
    names = set()
    for tool in api.tools:
        convert(tool.parameters, custom_serializer=api.custom_serializer)
        names.add(tool.name)
    assert {"ZVoiceReminder", "ZVoiceFanSpeed", "ZVoiceWeather"} <= names


async def test_fan_without_room_asks(hass: HomeAssistant, home: dict) -> None:
    """With no room to go on, z-voice asks rather than changing every fan."""
    assert await _say(hass, "set the fan to high") == "Which fan?"
    assert not home["calls"]["fan.set_percentage"]


async def test_reminder_list_and_cancel(hass: HomeAssistant, home: dict) -> None:
    sat = home["satellite"]
    await _say(hass, "remind me to call my mom in 20 minutes", sat)
    await _say(hass, "remind me to feed the cat in 1 hour", sat)
    speech = await _say(hass, "what are my reminders", sat)
    assert speech.startswith("You have 2 reminders: call your mom at ")
    speech = await _say(hass, "cancel my reminder", sat)
    assert speech.startswith("You have 2 reminders.")
    speech = await _say(hass, "cancel my reminder to feed the cat", sat)
    assert speech == "Cancelled your reminder to feed the cat."
    assert await _say(hass, "cancel all my reminders", sat) == (
        "Cancelled your reminder to call your mom."
    )
    assert (
        await _say(hass, "what are my reminders", sat)
        == "You don't have any reminders."
    )


async def test_alarm_set_list_cancel(hass: HomeAssistant, home: dict) -> None:
    sat = home["satellite"]
    speech = await _say(hass, "set an alarm for 7 am on weekdays", sat)
    assert speech == "Alarm set for 7 AM on weekdays."
    speech = await _say(hass, "wake me up at 6:30", sat)
    assert speech.startswith("Alarm set for 6:30 AM")
    speech = await _say(hass, "what alarms do I have", sat)
    assert speech.startswith("You have 2 alarms: ")
    assert "7 AM on weekdays" in speech
    speech = await _say(hass, "cancel my alarm", sat)
    assert "Which one should I cancel?" in speech
    speech = await _say(hass, "cancel my 7 am alarm", sat)
    assert speech == "Cancelled your alarm for 7 AM on weekdays."
    speech = await _say(hass, "cancel all my alarms", sat)
    assert speech.startswith("Cancelled your alarm for 6:30 AM")
    assert (
        await _say(hass, "what alarms do I have", sat) == "You don't have any alarms."
    )


async def test_alarm_rings_until_stopped(hass: HomeAssistant, home: dict) -> None:
    """The alarm repeats on its satellite; "stop" silences it, and repeats stay set."""
    import asyncio  # noqa: PLC0415

    from custom_components.z_voice import alarms as alarms_module  # noqa: PLC0415
    from homeassistant.util import dt as dt_util  # noqa: PLC0415

    gate = asyncio.Event()
    never = asyncio.Event()
    long_waits = 0

    async def fake_sleep(seconds: float) -> None:
        # The first alarm wait is released by the test; later ones (the next
        # day's alarm) never end. Ring gaps take 30 ms, so the alarm is still
        # ringing (150 rings, about 4.5 s) when the test says "stop".
        nonlocal long_waits
        if seconds > alarms_module._RING_GAP:
            long_waits += 1
            await (gate if long_waits == 1 else never).wait()
        else:
            await asyncio.sleep(0.03)

    sat = home["satellite"]
    manager = home["entry"].runtime_data.alarms
    with patch("custom_components.z_voice.helpers._sleep", fake_sleep):
        await _say(hass, "set an alarm for 7 am every day", sat)
        alarm_id = manager.alarms_for(sat)[0]["id"]
        gate.set()
        await asyncio.sleep(0.1)
        announces = home["calls"]["assist_satellite.announce"]
        assert announces
        assert "Your alarm is going off" in announces[0].data["message"]
        assert manager.ringing_ids(sat) == [alarm_id]
        assert await _say(hass, "stop", sat) == "Alarm off."
        assert manager.ringing_ids(sat) == []
        count = len(announces)
        await asyncio.sleep(0.1)
        assert len(announces) == count
        # A daily alarm is set again for the next day.
        remaining = manager.alarms_for(sat)
        assert [a["id"] for a in remaining] == [alarm_id]
        due = dt_util.parse_datetime(remaining[0]["due"])
        assert due > dt_util.now()
        await hass.config_entries.async_unload(home["entry"].entry_id)


async def test_snooze(hass: HomeAssistant, home: dict) -> None:
    sat = home["satellite"]
    assert await _say(hass, "snooze", sat) == "No alarm is ringing."
    manager = home["entry"].runtime_data.alarms
    with patch.object(manager, "ringing_ids", return_value=["x"]):
        assert (
            await _say(hass, "snooze for 5 minutes", sat) == "Snoozing for 5 minutes."
        )
    snoozed = manager.alarms_for(sat)
    assert len(snoozed) == 1 and snoozed[0]["label"] == "snooze"


async def test_bare_stop_pauses_music(hass: HomeAssistant, home: dict) -> None:
    assert await _say(hass, "stop", home["satellite"]) == "Stopped."
    call = home["calls"]["media_player.media_pause"][-1]
    assert call.data["entity_id"] == "media_player.living_room_speaker"


async def test_move_music(hass: HomeAssistant, home: dict) -> None:
    sat = home["satellite"]
    # The living room speaker says nothing about what it plays.
    speech = await _say(hass, "move the music to the bedroom", sat)
    assert speech == "There's no speaker in the Bedroom."
    bedroom = ar.async_get(hass).async_get_area_by_name("Bedroom")
    await _entity(
        hass,
        "media_player.bedroom_speaker",
        "idle",
        area_id=bedroom.id,
        supported_features=524288,
    )
    speech = await _say(hass, "move the music to the bedroom", sat)
    assert speech.startswith("I can't move this to the Bedroom.")

    hass.states.async_set(
        "media_player.living_room_speaker",
        "playing",
        {
            "media_content_id": "http://radio.example/stream",
            "media_content_type": "music",
            "supported_features": 524288,
        },
    )
    speech = await _say(hass, "play this in the bedroom", sat)
    assert speech == "Moving the music to the Bedroom."
    call = home["calls"]["media_player.play_media"][-1]
    assert call.data["entity_id"] == "media_player.bedroom_speaker"
    assert call.data["media_content_id"] == "http://radio.example/stream"
    assert home["calls"]["media_player.media_pause"][-1].data["entity_id"] == (
        "media_player.living_room_speaker"
    )

    speech = await _say(hass, "play this in the bedroom too", sat)
    assert speech == "Also playing in the Bedroom."
    call = home["calls"]["media_player.join"][-1]
    assert call.data == {
        "entity_id": "media_player.living_room_speaker",
        "group_members": ["media_player.bedroom_speaker"],
    }


async def test_move_music_assistant(hass: HomeAssistant, home: dict) -> None:
    bedroom = ar.async_get(hass).async_get_area_by_name("Bedroom")
    registry = er.async_get(hass)
    for object_id, area_id, state in (
        ("ma_living", None, "playing"),
        ("ma_bedroom", bedroom.id, "idle"),
    ):
        entry = registry.async_get_or_create(
            "media_player", "music_assistant", object_id, suggested_object_id=object_id
        )
        if area_id:
            registry.async_update_entity(entry.entity_id, area_id=area_id)
        hass.states.async_set(entry.entity_id, state, {})
    hass.states.async_set("media_player.living_room_speaker", "idle", {})
    speech = await _say(hass, "move the music to the bedroom", home["satellite"])
    assert speech == "Moving the music to the Bedroom."
    call = home["calls"]["music_assistant.transfer_queue"][-1]
    assert call.data == {
        "entity_id": "media_player.ma_bedroom",
        "source_player": "media_player.ma_living",
        "auto_play": True,
    }


async def test_users_own_phrases(hass: HomeAssistant, home: dict) -> None:
    """The README's example: a user's own file pointing at a z-voice command."""
    own = home["tmp"] / "custom_sentences" / "en" / "my_phrases.yaml"
    own.write_text(
        "language: en\n"
        "intents:\n"
        "  ZVoiceFanSpeed:\n"
        "    data:\n"
        "      - sentences:\n"
        '          - "crank the {name} [fan]"\n'
        "        slots:\n"
        "          speed: high\n"
    )
    await hass.services.async_call(
        "conversation", "reload", {"language": "en"}, blocking=True
    )
    assert await _say(hass, "crank the bedroom fan") == "Set Bedroom Fan to high."
    # z-voice's own sentences still work alongside.
    assert await _say(hass, "set the bedroom fan to low") == "Set Bedroom Fan to low."


MASTER_PHRASES = [
    "set the master fan to high",
    "set the master fan high",
    "set  master fan to high",
    "master fan high",
]


@pytest.mark.parametrize("text", MASTER_PHRASES)
@pytest.mark.parametrize(
    ("setup", "entity_id", "spoken_name"),
    [
        ("named", "fan.master_fan", "Master Fan"),
        ("longer_name", "fan.master_bedroom_fan", "Master Bedroom Fan"),
        ("by_room", "fan.ceiling_fan", "Ceiling Fan"),
    ],
)
async def test_partial_fan_names(
    hass: HomeAssistant,
    home: dict,
    text: str,
    setup: str,
    entity_id: str,
    spoken_name: str,
) -> None:
    """Short phrases and partial names, as people actually say them."""
    master = ar.async_get(hass).async_create("Master Bedroom")
    await _entity(
        hass,
        entity_id,
        "on",
        area_id=None if setup == "named" else master.id,
        friendly_name=spoken_name,
        supported_features=1,
    )
    assert await _say(hass, text) == f"Set {spoken_name} to high."
    call = home["calls"]["fan.set_percentage"][-1]
    assert call.data == {"entity_id": [entity_id], "percentage": 100}


async def test_fan_preset_modes(hass: HomeAssistant, home: dict) -> None:
    """Fans with named modes instead of percentages."""
    calls = async_mock_service(hass, "fan", "set_preset_mode")
    await _entity(
        hass,
        "fan.office_fan",
        "on",
        friendly_name="Office Fan",
        supported_features=8,
        preset_modes=["Sleep", "Normal", "Turbo"],
    )
    assert await _say(hass, "set the office fan to high") == "Set Office Fan to high."
    assert calls[-1].data == {"entity_id": "fan.office_fan", "preset_mode": "Turbo"}
    assert await _say(hass, "office fan low") == "Set Office Fan to low."
    assert calls[-1].data["preset_mode"] == "Sleep"


async def test_partial_room_lights_and_timed(
    hass: HomeAssistant, home: dict, no_wait
) -> None:
    master = ar.async_get(hass).async_create("Master Bedroom")
    await _entity(
        hass, "light.ceiling", "on", area_id=master.id, friendly_name="Ceiling"
    )
    assert await _say(hass, "dim the master lights") == "Dimmed the master lights."
    call = home["calls"]["light.turn_on"][-1]
    assert call.data == {"entity_id": ["light.ceiling"], "brightness_step_pct": -25}

    await _entity(
        hass,
        "switch.master_fan_plug",
        "off",
        area_id=master.id,
        friendly_name="Fan Plug",
    )
    speech = await _say(hass, "turn on the master fan plug for 10 minutes")
    assert speech == "Turned Fan Plug on for 10 minutes."


async def test_partial_name_not_found(hass: HomeAssistant, home: dict) -> None:
    assert await _say(hass, "set the garage fan to high") == (
        "I couldn't find anything called garage."
    )


async def test_old_title_renamed(hass: HomeAssistant, home: dict) -> None:
    assert home["entry"].title == "z-voice scripts"


async def test_find_phone_by_owner_and_which(hass: HomeAssistant, home: dict) -> None:
    pixel = async_mock_service(hass, "notify", "mobile_app_pixel_8")
    hass.states.async_set("person.alex", "home", {"friendly_name": "Alex"})
    # Two phones, no default: say which ones it knows.
    assert await _say(hass, "find my phone") == (
        "Which phone? I know pixel 8 and sams phone."
    )
    hass.config_entries.async_update_entry(
        home["entry"], options={"phone_owners": {"person.alex": ["mobile_app_pixel_8"]}}
    )
    await hass.config_entries.async_reload(home["entry"].entry_id)
    await hass.async_block_till_done()
    assert await _say(hass, "find alex's phone") == "Ringing alex's phone."
    assert pixel
    assert await _say(hass, "find my phone") == (
        "Which phone? I know Alex's phone and sams phone."
    )


async def test_reminder_on_satellite_without_announce(
    hass: HomeAssistant, home: dict, no_wait
) -> None:
    """A satellite that can't announce falls back to a notification, and says so in the log."""
    notes = async_mock_service(hass, "persistent_notification", "create")
    hass.states.async_set(
        "assist_satellite.kitchen_satellite", "idle", {"supported_features": 0}
    )
    await _say(hass, "remind me to check the oven in 1 minute", home["satellite"])
    await hass.async_block_till_done()
    assert not home["calls"]["assist_satellite.announce"]
    assert notes and notes[-1].data["message"] == "Reminder: check the oven"


async def test_time_and_date(hass: HomeAssistant, home: dict) -> None:
    import datetime  # noqa: PLC0415

    now = datetime.datetime(2026, 12, 22, 17, 30, tzinfo=datetime.UTC)
    with patch("custom_components.z_voice.intents.dt_util.now", return_value=now):
        assert await _say(hass, "time") == "It's 5:30 PM."
        assert await _say(hass, "what day is it") == "It's Tuesday, December 22nd."
