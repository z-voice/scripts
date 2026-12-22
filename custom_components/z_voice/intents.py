"""Intent handlers for the commands z-voice adds to Assist."""

from __future__ import annotations

from datetime import datetime, timedelta
import logging
import re
from typing import TYPE_CHECKING, Any

import voluptuous as vol

from homeassistant.components.fan import FanEntityFeature
from homeassistant.components.homeassistant.exposed_entities import async_should_expose
from homeassistant.components.media_player import MediaPlayerEntityFeature
from homeassistant.const import ATTR_ENTITY_ID, STATE_ON, STATE_PAUSED, STATE_PLAYING
from homeassistant.core import HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import (
    config_validation as cv,
    device_registry as dr,
    entity_registry as er,
    intent,
)
from homeassistant.util import dt as dt_util, slugify

from .const import (
    CONF_BRIGHTEN_STEP,
    CONF_DEFAULT_PHONE,
    CONF_DIM_STEP,
    CONF_FAN_HIGH,
    CONF_FAN_LOW,
    CONF_FAN_MEDIUM,
    CONF_PHONE_OWNERS,
    CONF_SNOOZE_MINUTES,
    CONF_TODO_ENTITY,
    CONF_VOLUME_STEP,
    CONF_WEATHER_ENTITY,
    INTENT_ALARM_CANCEL,
    INTENT_ALARM_LIST,
    INTENT_ALARM_SET,
    INTENT_ALARM_STOP,
    INTENT_DATE,
    INTENT_FAN_SPEED,
    INTENT_FAN_STEP,
    INTENT_FIND_PHONE,
    INTENT_LIGHT_STEP,
    INTENT_LIST_ADD,
    INTENT_LIST_READ,
    INTENT_MEDIA_CONTROL,
    INTENT_MEDIA_MOVE,
    INTENT_REMINDER,
    INTENT_REMINDER_CANCEL,
    INTENT_REMINDER_LIST,
    INTENT_SLEEP_TIMER,
    INTENT_TIME,
    INTENT_TIMED_ACTION,
    INTENT_VOLUME_MUTE,
    INTENT_VOLUME_SET,
    INTENT_VOLUME_STEP,
    INTENT_WEATHER,
    INTENT_WHATS_PLAYING,
)
from .helpers import (
    Origin,
    active_media_player,
    area_entities,
    entity_area_id,
    find_area,
    friendly_name,
    fuzzy_entities,
    phones,
    query_words,
    resolve_origin,
    satellite_media_player,
)
from .parsing import (
    join_words,
    parse_alarm,
    parse_clock_time,
    parse_duration,
    second_person,
    speak_days,
    speak_duration,
    speak_time,
    speak_when,
)

if TYPE_CHECKING:
    from . import ZVoiceData

_LOGGER = logging.getLogger(__name__)

_OPTIONAL_STRING = vol.Any(None, cv.string)


def _slot(slots: dict[str, Any], name: str) -> str | None:
    """Return a slot's value as a stripped string, or None."""
    if (slot := slots.get(name)) is None:
        return None
    value = slot.get("value")
    if value is None:
        return None
    value = str(value).strip()
    return value or None


class SpeakError(Exception):
    """A problem the user should hear about, such as "Which fan?"."""


class ZVoiceIntentHandler(intent.IntentHandler):
    """Base handler with access to the integration's options and jobs."""

    async def async_handle(self, intent_obj: intent.Intent) -> intent.IntentResponse:
        """Handle the intent, speaking any SpeakError back to the user.

        Home Assistant replaces an IntentHandleError's message with a generic
        "unexpected error", so problems are returned as error responses instead.
        """
        try:
            return await self.async_handle_intent(intent_obj)
        except SpeakError as err:
            response = intent_obj.create_response()
            response.async_set_error(
                intent.IntentResponseErrorCode.FAILED_TO_HANDLE, str(err)
            )
            return response

    async def async_handle_intent(
        self, intent_obj: intent.Intent
    ) -> intent.IntentResponse:
        """Handle the intent; subclasses implement this."""
        raise NotImplementedError

    def __init__(self, data: ZVoiceData) -> None:
        """Keep a reference to the shared runtime data."""
        self.data = data

    def option(self, key: str) -> Any:
        """Return an option value from the config entry."""
        return self.data.options.get(key)

    def match(
        self,
        intent_obj: intent.Intent,
        origin: Origin,
        domains: set[str],
        *,
        name: str | None = None,
        area: str | None = None,
        use_origin_area: bool = True,
        ask_if_many: str | None = None,
        query: str | None = None,
    ) -> list[State]:
        """Match exposed entities by name or area, defaulting to the satellite's room."""
        if query and name is None and area is None and query_words(query, domains):
            return self._match_query(intent_obj, origin, domains, query, ask_if_many)
        constraints = intent.MatchTargetsConstraints(
            name=name,
            area_name=area,
            domains=domains,
            assistant=intent_obj.assistant,
            allow_duplicate_names=name is None,
        )
        if name is None and area is None and use_origin_area and origin.area_id:
            constraints.area_name = origin.area_id
        preferences = intent.MatchTargetsPreferences(area_id=origin.area_id)
        result = intent.async_match_targets(intent_obj.hass, constraints, preferences)
        if not result.is_match:
            raise intent.MatchFailedError(
                result=result, constraints=constraints, preferences=preferences
            )
        if ask_if_many and constraints.area_name is None and name is None:
            if len(result.states) > 1:
                # No name, no room spoken and the satellite has no area: don't
                # change every one in the house.
                raise SpeakError(ask_if_many)
        return result.states

    def _match_query(
        self,
        intent_obj: intent.Intent,
        origin: Origin,
        domains: set[str],
        query: str,
        ask_if_many: str | None,
    ) -> list[State]:
        """Match by spoken words that may be only part of a name or room."""
        found = fuzzy_entities(intent_obj.hass, query, domains, intent_obj.assistant)
        spoken = re.sub(r"^(the|my|our) ", "", query.strip(), flags=re.I)
        if not found:
            raise SpeakError(f"I couldn't find anything called {spoken}.")
        if len(found) > 1 and origin.area_id:
            here = [
                s
                for s in found
                if entity_area_id(intent_obj.hass, s.entity_id) == origin.area_id
            ]
            found = here or found
        if len(found) > 1 and ask_if_many:
            names = join_words([friendly_name(s, s.entity_id) for s in found[:4]])
            raise SpeakError(f"Which one: {names}?")
        return found

    @staticmethod
    def reply(intent_obj: intent.Intent, speech: str) -> intent.IntentResponse:
        """Build a response that says `speech`."""
        response = intent_obj.create_response()
        response.async_set_speech(speech)
        return response


# --- 1. Fan speed presets -----------------------------------------------------

_FAN_SPEEDS = {"low": CONF_FAN_LOW, "medium": CONF_FAN_MEDIUM, "high": CONF_FAN_HIGH}
_PRESET_WORDS = {
    "low": (
        "low",
        "slow",
        "quiet",
        "silent",
        "sleep",
        "night",
        "1",
        "speed 1",
        "level 1",
    ),
    "medium": ("medium", "mid", "middle", "normal", "2", "speed 2", "level 2"),
    "high": (
        "high",
        "fast",
        "max",
        "maximum",
        "turbo",
        "strong",
        "boost",
        "3",
        "speed 3",
        "level 3",
    ),
}


def _preset_for(modes: list[str], speed: str) -> str | None:
    """Pick the fan preset mode that means low, medium or high."""
    for word in _PRESET_WORDS[speed]:
        for mode in modes:
            if str(mode).lower().strip() == word:
                return mode
    return None


class FanSpeedHandler(ZVoiceIntentHandler):
    """Set a fan to low, medium or high."""

    intent_type = INTENT_FAN_SPEED
    description = "Sets a fan to low, medium or high speed. Without a name or area, uses the fan in the room the user is in."

    @property
    def slot_schema(self) -> dict:
        """Slots."""
        return {
            vol.Required("speed"): vol.In(list(_FAN_SPEEDS)),
            vol.Optional("name"): _OPTIONAL_STRING,
            vol.Optional("area"): _OPTIONAL_STRING,
            vol.Optional("query"): _OPTIONAL_STRING,
        }

    async def async_handle_intent(
        self, intent_obj: intent.Intent
    ) -> intent.IntentResponse:
        """Set the speed."""
        slots = self.async_validate_slots(intent_obj.slots)
        speed = _slot(slots, "speed") or "medium"
        origin = resolve_origin(intent_obj.hass, intent_obj)
        fans = self.match(
            intent_obj,
            origin,
            {"fan"},
            name=_slot(slots, "name"),
            area=_slot(slots, "area"),
            ask_if_many="Which fan?",
            query=_slot(slots, "query"),
        )
        percentage = int(self.option(_FAN_SPEEDS[speed]))
        by_percentage: list[str] = []
        for fan in fans:
            features = int(fan.attributes.get("supported_features", 0) or 0)
            if features & FanEntityFeature.SET_SPEED:
                by_percentage.append(fan.entity_id)
                continue
            # Some fans only have named modes, such as "Low" or "Turbo".
            mode = _preset_for(fan.attributes.get("preset_modes") or [], speed)
            if mode is None:
                raise SpeakError(
                    f"{friendly_name(fan, fan.entity_id)} doesn't have a {speed} speed."
                )
            await intent_obj.hass.services.async_call(
                "fan",
                "set_preset_mode",
                {ATTR_ENTITY_ID: fan.entity_id, "preset_mode": mode},
                blocking=True,
                context=intent_obj.context,
            )
        if by_percentage:
            await intent_obj.hass.services.async_call(
                "fan",
                "set_percentage",
                {ATTR_ENTITY_ID: by_percentage, "percentage": percentage},
                blocking=True,
                context=intent_obj.context,
            )
        names = join_words([friendly_name(s, s.entity_id) for s in fans])
        return self.reply(intent_obj, f"Set {names} to {speed}.")


class FanStepHandler(ZVoiceIntentHandler):
    """Turn a fan up or down one step."""

    intent_type = INTENT_FAN_STEP
    description = "Turns a fan's speed up or down one step."

    @property
    def slot_schema(self) -> dict:
        """Slots."""
        return {
            vol.Required("direction"): vol.In(["up", "down"]),
            vol.Optional("name"): _OPTIONAL_STRING,
            vol.Optional("area"): _OPTIONAL_STRING,
            vol.Optional("query"): _OPTIONAL_STRING,
        }

    async def async_handle_intent(
        self, intent_obj: intent.Intent
    ) -> intent.IntentResponse:
        """Step the speed."""
        slots = self.async_validate_slots(intent_obj.slots)
        direction = _slot(slots, "direction")
        origin = resolve_origin(intent_obj.hass, intent_obj)
        fans = self.match(
            intent_obj,
            origin,
            {"fan"},
            name=_slot(slots, "name"),
            area=_slot(slots, "area"),
            ask_if_many="Which fan?",
            query=_slot(slots, "query"),
        )
        service = "increase_speed" if direction == "up" else "decrease_speed"
        await intent_obj.hass.services.async_call(
            "fan",
            service,
            {ATTR_ENTITY_ID: [s.entity_id for s in fans]},
            blocking=True,
            context=intent_obj.context,
        )
        names = join_words([friendly_name(s, s.entity_id) for s in fans])
        return self.reply(intent_obj, f"Turned {names} {direction}.")


# --- 2. Echo-style volume -----------------------------------------------------


def _require_player(hass: HomeAssistant, origin: Origin) -> str:
    if player := satellite_media_player(hass, origin):
        return player
    raise SpeakError("I couldn't find a speaker for this device.")


class VolumeSetHandler(ZVoiceIntentHandler):
    """Set the satellite's volume on a 1-10 scale."""

    intent_type = INTENT_VOLUME_SET
    description = (
        "Sets the volume of the speaker the user is talking to, on a scale of 0 to 10."
    )

    @property
    def slot_schema(self) -> dict:
        """Slots."""
        return {
            vol.Required("volume_level"): vol.All(vol.Coerce(int), vol.Range(0, 10))
        }

    async def async_handle_intent(
        self, intent_obj: intent.Intent
    ) -> intent.IntentResponse:
        """Set the volume."""
        slots = self.async_validate_slots(intent_obj.slots)
        level = int(slots["volume_level"]["value"])
        player = _require_player(
            intent_obj.hass, resolve_origin(intent_obj.hass, intent_obj)
        )
        await intent_obj.hass.services.async_call(
            "media_player",
            "volume_set",
            {ATTR_ENTITY_ID: player, "volume_level": level / 10.0},
            blocking=True,
            context=intent_obj.context,
        )
        return self.reply(intent_obj, f"Volume {level}.")


class VolumeStepHandler(ZVoiceIntentHandler):
    """Make the satellite louder or quieter."""

    intent_type = INTENT_VOLUME_STEP
    description = "Makes the speaker the user is talking to louder or quieter."

    @property
    def slot_schema(self) -> dict:
        """Slots."""
        return {vol.Required("direction"): vol.In(["up", "down"])}

    async def async_handle_intent(
        self, intent_obj: intent.Intent
    ) -> intent.IntentResponse:
        """Step the volume."""
        slots = self.async_validate_slots(intent_obj.slots)
        up = _slot(slots, "direction") == "up"
        hass = intent_obj.hass
        player = _require_player(hass, resolve_origin(hass, intent_obj))
        state = hass.states.get(player)
        current = state.attributes.get("volume_level") if state else None
        if current is None:
            await hass.services.async_call(
                "media_player",
                "volume_up" if up else "volume_down",
                {ATTR_ENTITY_ID: player},
                blocking=True,
                context=intent_obj.context,
            )
            return self.reply(intent_obj, "Louder." if up else "Quieter.")

        step = float(self.option(CONF_VOLUME_STEP)) / 10.0
        new = round(min(1.0, max(0.0, float(current) + (step if up else -step))), 2)
        await hass.services.async_call(
            "media_player",
            "volume_set",
            {ATTR_ENTITY_ID: player, "volume_level": new},
            blocking=True,
            context=intent_obj.context,
        )
        return self.reply(intent_obj, f"Volume {round(new * 10)}.")


class VolumeMuteHandler(ZVoiceIntentHandler):
    """Mute or unmute the satellite's speaker."""

    intent_type = INTENT_VOLUME_MUTE
    description = "Mutes or unmutes the speaker the user is talking to."

    @property
    def slot_schema(self) -> dict:
        """Slots."""
        return {vol.Required("mute"): vol.In(["on", "off"])}

    async def async_handle_intent(
        self, intent_obj: intent.Intent
    ) -> intent.IntentResponse:
        """Mute or unmute."""
        slots = self.async_validate_slots(intent_obj.slots)
        mute = _slot(slots, "mute") == "on"
        player = _require_player(
            intent_obj.hass, resolve_origin(intent_obj.hass, intent_obj)
        )
        await intent_obj.hass.services.async_call(
            "media_player",
            "volume_mute",
            {ATTR_ENTITY_ID: player, "is_volume_muted": mute},
            blocking=True,
            context=intent_obj.context,
        )
        return self.reply(intent_obj, "Muted." if mute else "Unmuted.")


# --- 3. Area-aware dim / brighten ---------------------------------------------


class LightStepHandler(ZVoiceIntentHandler):
    """Dim or brighten the lights in a room, defaulting to the satellite's room."""

    intent_type = INTENT_LIGHT_STEP
    description = "Dims or brightens lights by a step. Without a name or area, uses the room the user is in."

    @property
    def slot_schema(self) -> dict:
        """Slots."""
        return {
            vol.Required("direction"): vol.In(["up", "down"]),
            vol.Optional("name"): _OPTIONAL_STRING,
            vol.Optional("area"): _OPTIONAL_STRING,
            vol.Optional("query"): _OPTIONAL_STRING,
        }

    async def async_handle_intent(
        self, intent_obj: intent.Intent
    ) -> intent.IntentResponse:
        """Step the brightness."""
        slots = self.async_validate_slots(intent_obj.slots)
        up = _slot(slots, "direction") == "up"
        name, area = _slot(slots, "name"), _slot(slots, "area")
        origin = resolve_origin(intent_obj.hass, intent_obj)
        if (
            name is None
            and area is None
            and _slot(slots, "query") is None
            and origin.area_id is None
        ):
            raise SpeakError("Which room? Try saying, dim the kitchen lights.")
        query = _slot(slots, "query")
        lights = self.match(
            intent_obj, origin, {"light"}, name=name, area=area, query=query
        )
        lit = [s for s in lights if s.state == STATE_ON]
        if up:
            targets = lit or lights
        else:
            targets = lit
            if not targets:
                return self.reply(intent_obj, "Those lights are already off.")
        step = int(self.option(CONF_BRIGHTEN_STEP if up else CONF_DIM_STEP))
        await intent_obj.hass.services.async_call(
            "light",
            "turn_on",
            {
                ATTR_ENTITY_ID: [s.entity_id for s in targets],
                "brightness_step_pct": step if up else -step,
            },
            blocking=True,
            context=intent_obj.context,
        )
        if name:
            what = name
        elif query:
            what = "the " + re.sub(r"^(the|my|our) ", "", query, flags=re.I)
            if not re.search(r"\b(lights?|lamps?|lighting)$", what):
                what += " lights"
        else:
            area_entry = find_area(intent_obj.hass, area)
            room = area_entry.name if area_entry else (area or origin.area_name)
            what = f"the {room} lights" if room else "the lights"
        return self.reply(intent_obj, f"{'Brightened' if up else 'Dimmed'} {what}.")


# --- 4. Timed device actions --------------------------------------------------

_TIMED_DOMAINS = {"light", "switch", "fan", "cover", "input_boolean"}


def _on_off_service(domain: str, turn_on: bool) -> tuple[str, str]:
    if domain == "cover":
        return "cover", "open_cover" if turn_on else "close_cover"
    return domain, "turn_on" if turn_on else "turn_off"


class TimedActionHandler(ZVoiceIntentHandler):
    """Turn something on or off now, and back again after a while."""

    intent_type = INTENT_TIMED_ACTION
    description = (
        "Turns a light, switch, fan or cover on (or off) for a length of time, "
        "then switches it back. Duration is spoken text such as '10 minutes'."
    )

    @property
    def slot_schema(self) -> dict:
        """Slots."""
        return {
            vol.Optional("name"): _OPTIONAL_STRING,
            vol.Optional("query"): _OPTIONAL_STRING,
            vol.Required("action"): vol.In(["on", "off"]),
            vol.Required("duration"): cv.string,
        }

    async def async_handle_intent(
        self, intent_obj: intent.Intent
    ) -> intent.IntentResponse:
        """Act now and schedule the revert."""
        hass = intent_obj.hass
        slots = self.async_validate_slots(intent_obj.slots)
        turn_on = _slot(slots, "action") == "on"
        duration = parse_duration(_slot(slots, "duration"))
        if duration is None:
            raise SpeakError("Sorry, I didn't catch how long.")
        if _slot(slots, "name") is None and _slot(slots, "query") is None:
            raise SpeakError("What should I turn on?")
        origin = resolve_origin(hass, intent_obj)
        targets = self.match(
            intent_obj,
            origin,
            _TIMED_DOMAINS,
            name=_slot(slots, "name"),
            use_origin_area=False,
            query=_slot(slots, "query"),
            ask_if_many="Which one?",
        )
        entity_ids = [s.entity_id for s in targets]

        async def _set(on: bool) -> None:
            by_service: dict[tuple[str, str], list[str]] = {}
            for entity_id in entity_ids:
                by_service.setdefault(
                    _on_off_service(entity_id.split(".")[0], on), []
                ).append(entity_id)
            for (domain, service), ids in by_service.items():
                await hass.services.async_call(
                    domain,
                    service,
                    {ATTR_ENTITY_ID: ids},
                    blocking=True,
                    context=intent_obj.context,
                )

        await _set(turn_on)

        async def _revert() -> None:
            await _set(not turn_on)

        self.data.tracker.delay(
            duration.total_seconds(), _revert, f"revert {','.join(entity_ids)}"
        )
        names = join_words([friendly_name(s, s.entity_id) for s in targets])
        verb = "on" if turn_on else "off"
        return self.reply(
            intent_obj, f"Turned {names} {verb} for {speak_duration(duration)}."
        )


# --- 5. Conversational forecast -----------------------------------------------

_CONDITIONS = {
    "clear-night": "clear skies",
    "cloudy": "cloudy skies",
    "exceptional": "unusual weather",
    "fog": "fog",
    "hail": "hail",
    "lightning": "thunderstorms",
    "lightning-rainy": "thunderstorms and rain",
    "partlycloudy": "partly cloudy skies",
    "pouring": "heavy rain",
    "rainy": "rain",
    "snowy": "snow",
    "snowy-rainy": "sleet",
    "sunny": "sunshine",
    "windy": "wind",
    "windy-variant": "wind and clouds",
}
_WET = {"rainy", "pouring", "lightning-rainy", "snowy-rainy", "hail"}


def _condition(value: Any) -> str:
    return _CONDITIONS.get(str(value), str(value).replace("-", " "))


def _degrees(value: Any) -> str:
    try:
        return f"{round(float(value))}"
    except (TypeError, ValueError):
        return str(value)


def _forecast_for(
    forecast: list[dict[str, Any]], day: datetime
) -> dict[str, Any] | None:
    for entry in forecast:
        when = dt_util.parse_datetime(str(entry.get("datetime", "")))
        if when and dt_util.as_local(when).date() == day.date():
            return entry
    return None


class WeatherHandler(ZVoiceIntentHandler):
    """Say the current weather plus today's or tomorrow's forecast."""

    intent_type = INTENT_WEATHER
    description = "Gives the weather forecast for today or tomorrow, or says whether it will rain."

    @property
    def slot_schema(self) -> dict:
        """Slots."""
        return {
            vol.Optional("day"): vol.Any(None, vol.In(["today", "tomorrow"])),
            vol.Optional("question"): vol.Any(
                None, vol.In(["summary", "rain", "temperature"])
            ),
        }

    def _weather_entity(self, hass: HomeAssistant) -> str:
        if (entity_id := self.option(CONF_WEATHER_ENTITY)) and hass.states.get(
            entity_id
        ):
            return entity_id
        if entity_id := next(
            iter(sorted(hass.states.async_entity_ids("weather"))), None
        ):
            return entity_id
        raise SpeakError("I don't have a weather service set up.")

    async def async_handle_intent(
        self, intent_obj: intent.Intent
    ) -> intent.IntentResponse:
        """Fetch the forecast and summarise it."""
        hass = intent_obj.hass
        slots = self.async_validate_slots(intent_obj.slots)
        day = _slot(slots, "day") or "today"
        question = _slot(slots, "question") or "summary"
        entity_id = self._weather_entity(hass)
        state = hass.states.get(entity_id)
        assert state is not None

        forecast: list[dict[str, Any]] = []
        try:
            result = await hass.services.async_call(
                "weather",
                "get_forecasts",
                {"type": "daily"},
                target={ATTR_ENTITY_ID: entity_id},
                blocking=True,
                return_response=True,
            )
            forecast = (result or {}).get(entity_id, {}).get("forecast", []) or []
        except HomeAssistantError:
            _LOGGER.debug("Daily forecast unavailable for %s", entity_id, exc_info=True)

        now = dt_util.now()
        target_day = now + timedelta(days=1) if day == "tomorrow" else now
        entry = _forecast_for(forecast, target_day)
        if entry is None and forecast:
            index = 1 if day == "tomorrow" else 0
            entry = forecast[index] if len(forecast) > index else None

        if question == "rain":
            return self.reply(intent_obj, self._rain_answer(day, entry, state))
        if question == "temperature":
            return self.reply(intent_obj, self._temperature_answer(entry, state))

        parts: list[str] = []
        if day == "today" and (temp := state.attributes.get("temperature")) is not None:
            parts.append(
                f"Right now it's {_degrees(temp)} degrees with {_condition(state.state)}."
            )
        if entry:
            label = "Tomorrow" if day == "tomorrow" else "Today"
            sentence = f"{label}, expect {_condition(entry.get('condition'))}"
            details = []
            if entry.get("temperature") is not None:
                details.append(f"a high of {_degrees(entry['temperature'])}")
            if entry.get("templow") is not None:
                details.append(f"a low of {_degrees(entry['templow'])}")
            if details:
                sentence += " with " + " and ".join(details)
            if (chance := entry.get("precipitation_probability")) and float(
                chance
            ) >= 30:
                sentence += f", and a {_degrees(chance)} percent chance of rain"
            parts.append(sentence + ".")
        elif day == "tomorrow":
            parts.append("I don't have tomorrow's forecast.")
        if not parts:
            raise SpeakError("The weather service isn't reporting anything right now.")
        return self.reply(intent_obj, " ".join(parts))

    @staticmethod
    def _temperature_answer(entry: dict[str, Any] | None, state: State) -> str:
        temp = state.attributes.get("temperature")
        parts = []
        if temp is not None:
            parts.append(f"It's {_degrees(temp)} degrees outside.")
        if entry:
            details = []
            if entry.get("temperature") is not None:
                details.append(f"a high of {_degrees(entry['temperature'])}")
            if entry.get("templow") is not None:
                details.append(f"a low of {_degrees(entry['templow'])}")
            if details:
                parts.append("Today, " + " and ".join(details) + ".")
        if not parts:
            raise SpeakError("The weather service isn't reporting a temperature.")
        return " ".join(parts)

    @staticmethod
    def _rain_answer(day: str, entry: dict[str, Any] | None, state: State) -> str:
        when = "tomorrow" if day == "tomorrow" else "today"
        if entry is None:
            if day == "today" and state.state in _WET:
                return f"Yes, it's {_condition(state.state)} right now."
            return f"I don't have a forecast for {when}."
        chance = entry.get("precipitation_probability")
        wet = entry.get("condition") in _WET
        if chance is not None:
            chance_f = float(chance)
            if wet or chance_f >= 60:
                return f"Yes, rain is likely {when}, with a {_degrees(chance)} percent chance."
            if chance_f >= 20:
                return f"Maybe. There's a {_degrees(chance)} percent chance of rain {when}."
            return f"No, rain isn't expected {when}."
        if wet:
            return f"Yes, expect {_condition(entry.get('condition'))} {when}."
        return f"No, rain isn't expected {when}. Expect {_condition(entry.get('condition'))}."


# --- 5b. Time and date ---------------------------------------------------------

_ORDINAL = {1: "st", 2: "nd", 3: "rd", 21: "st", 22: "nd", 23: "rd", 31: "st"}


class TimeHandler(ZVoiceIntentHandler):
    """Say the time, for "time" on its own as well as "what time is it"."""

    intent_type = INTENT_TIME
    description = "Says the current time."

    async def async_handle_intent(
        self, intent_obj: intent.Intent
    ) -> intent.IntentResponse:
        """Say the time."""
        now = dt_util.now()
        return self.reply(intent_obj, f"It's {speak_time(now, now)}.")


class DateHandler(ZVoiceIntentHandler):
    """Say the day and date."""

    intent_type = INTENT_DATE
    description = "Says today's day of the week and date."

    async def async_handle_intent(
        self, intent_obj: intent.Intent
    ) -> intent.IntentResponse:
        """Say the date."""
        now = dt_util.now()
        day = f"{now.day}{_ORDINAL.get(now.day, 'th')}"
        return self.reply(intent_obj, f"It's {now:%A}, {now:%B} {day}.")


# --- 6. Spoken reminders ------------------------------------------------------


def _split_reminder(
    task: str | None, duration: str | None, at: str | None, now: datetime
) -> tuple[str, datetime, bool] | None:
    """Work out the task and due time, re-splitting when a word like "in" was misread.

    "remind me to look at the oven in 5 minutes" can arrive as task="look",
    time="the oven in 5 minutes", so on a parse failure the whole phrase is
    re-split at each " in " / " at " from the right.
    """
    if task and duration and (delta := parse_duration(duration)):
        return task, now + delta, True
    if task and at and (when := parse_clock_time(at, now)):
        return task, when, False
    joined = " ".join(
        part
        for part in (
            task,
            "in " + duration if duration else None,
            "at " + at if at else None,
        )
        if part
    )
    for match in reversed(list(re.finditer(r" (in|at) ", joined))):
        head, tail = joined[: match.start()], joined[match.end() :]
        if not head:
            continue
        if match.group(1) == "in" and (delta := parse_duration(tail)):
            return head, now + delta, True
        if match.group(1) == "at" and (when := parse_clock_time(tail, now)):
            return head, when, False
    return None


class ReminderHandler(ZVoiceIntentHandler):
    """Speak a reminder on the satellite at a later time."""

    intent_type = INTENT_REMINDER
    description = (
        "Sets a spoken reminder. Give the task, and either a relative duration "
        "('in 20 minutes') or a clock time ('at 5 pm')."
    )

    @property
    def slot_schema(self) -> dict:
        """Slots."""
        return {
            vol.Required("task"): cv.string,
            vol.Optional("duration"): _OPTIONAL_STRING,
            vol.Optional("time"): _OPTIONAL_STRING,
        }

    async def async_handle_intent(
        self, intent_obj: intent.Intent
    ) -> intent.IntentResponse:
        """Schedule the reminder."""
        hass = intent_obj.hass
        slots = self.async_validate_slots(intent_obj.slots)
        now = dt_util.now()
        parsed = _split_reminder(
            _slot(slots, "task"), _slot(slots, "duration"), _slot(slots, "time"), now
        )
        if parsed is None:
            raise SpeakError("Sorry, I didn't catch when to remind you.")
        task, due, relative = parsed
        task = re.sub(r"^(to|that) ", "", task.strip())
        origin = resolve_origin(hass, intent_obj)
        await self.data.reminders.async_add(task, due, origin)
        spoken_task = second_person(task)
        if relative:
            when = "in " + speak_duration(
                timedelta(seconds=round((due - now).total_seconds()))
            )
        else:
            when = "at " + speak_time(due, now)
        return self.reply(intent_obj, f"Okay, I'll remind you to {spoken_task} {when}.")


# --- 6b. Listing and cancelling reminders --------------------------------------


class ReminderListHandler(ZVoiceIntentHandler):
    """Say which reminders are set."""

    intent_type = INTENT_REMINDER_LIST
    description = "Lists the spoken reminders that are set."

    async def async_handle_intent(
        self, intent_obj: intent.Intent
    ) -> intent.IntentResponse:
        """List reminders."""
        origin = resolve_origin(intent_obj.hass, intent_obj)
        reminders = self.data.reminders.reminders_for(origin.device_id)
        if not reminders:
            return self.reply(intent_obj, "You don't have any reminders.")
        now = dt_util.now()
        spoken = [
            f"{second_person(r['task'])} at {speak_when(_local(r['due']), now)}"
            for r in reminders[:10]
        ]
        count = "one reminder" if len(reminders) == 1 else f"{len(reminders)} reminders"
        return self.reply(intent_obj, f"You have {count}: {join_words(spoken)}.")


class ReminderCancelHandler(ZVoiceIntentHandler):
    """Cancel one reminder, a matching one, or all of them."""

    intent_type = INTENT_REMINDER_CANCEL
    description = (
        "Cancels spoken reminders: all of them, or the one whose task matches."
    )

    @property
    def slot_schema(self) -> dict:
        """Slots."""
        return {
            vol.Optional("task"): _OPTIONAL_STRING,
            vol.Optional("all"): _OPTIONAL_STRING,
        }

    async def async_handle_intent(
        self, intent_obj: intent.Intent
    ) -> intent.IntentResponse:
        """Cancel reminders."""
        slots = self.async_validate_slots(intent_obj.slots)
        origin = resolve_origin(intent_obj.hass, intent_obj)
        reminders = self.data.reminders.reminders_for(origin.device_id)
        if not reminders:
            return self.reply(intent_obj, "You don't have any reminders.")
        if task := _slot(slots, "task"):
            wanted = re.sub(r"^(to|about) ", "", task.lower())
            reminders = [r for r in reminders if wanted in r["task"].lower()]
            if not reminders:
                raise SpeakError(
                    f"I couldn't find a reminder to {second_person(wanted)}."
                )
        elif not _slot(slots, "all") and len(reminders) > 1:
            raise SpeakError(
                f"You have {len(reminders)} reminders. Say cancel all my reminders, "
                "or cancel my reminder to, and what it's about."
            )
        await self.data.reminders.async_remove([r["id"] for r in reminders])
        if len(reminders) == 1:
            return self.reply(
                intent_obj,
                f"Cancelled your reminder to {second_person(reminders[0]['task'])}.",
            )
        return self.reply(intent_obj, f"Cancelled {len(reminders)} reminders.")


# --- 6c. Alarms ----------------------------------------------------------------


def _local(value: str) -> datetime:
    parsed = dt_util.parse_datetime(value)
    assert parsed is not None
    return dt_util.as_local(parsed)


def _speak_alarm(alarm: dict[str, Any], now: datetime) -> str:
    due = _local(alarm["due"])
    if alarm.get("days"):
        return f"{speak_time(due, due)} {speak_days(alarm['days'])}"
    return speak_when(due, now)


class AlarmSetHandler(ZVoiceIntentHandler):
    """Set a one-off or repeating alarm on this satellite."""

    intent_type = INTENT_ALARM_SET
    description = (
        "Sets an alarm that rings on the speaker the user is talking to. The time "
        "may include repeat days, such as '7 am on weekdays'."
    )

    @property
    def slot_schema(self) -> dict:
        """Slots."""
        return {
            vol.Required("time"): cv.string,
            vol.Optional("wake"): _OPTIONAL_STRING,
        }

    async def async_handle_intent(
        self, intent_obj: intent.Intent
    ) -> intent.IntentResponse:
        """Set the alarm."""
        slots = self.async_validate_slots(intent_obj.slots)
        now = dt_util.now()
        parsed = parse_alarm(
            _slot(slots, "time"),
            now,
            default_meridiem="am" if _slot(slots, "wake") else None,
        )
        if parsed is None:
            raise SpeakError("Sorry, I didn't catch the time for the alarm.")
        due, days = parsed
        origin = resolve_origin(intent_obj.hass, intent_obj)
        alarm = await self.data.alarms.async_add(due, days, origin)
        return self.reply(intent_obj, f"Alarm set for {_speak_alarm(alarm, now)}.")


class AlarmStopHandler(ZVoiceIntentHandler):
    """Stop or snooze a ringing alarm. A bare "stop" also stops the music."""

    intent_type = INTENT_ALARM_STOP
    description = "Stops or snoozes an alarm that is ringing."

    @property
    def slot_schema(self) -> dict:
        """Slots."""
        return {
            vol.Required("command"): vol.In(["stop", "snooze"]),
            vol.Optional("duration"): _OPTIONAL_STRING,
        }

    async def async_handle_intent(
        self, intent_obj: intent.Intent
    ) -> intent.IntentResponse:
        """Stop or snooze."""
        hass = intent_obj.hass
        slots = self.async_validate_slots(intent_obj.slots)
        origin = resolve_origin(hass, intent_obj)
        ringing = self.data.alarms.ringing_ids(origin.device_id)
        if _slot(slots, "command") == "snooze":
            if not ringing:
                return self.reply(intent_obj, "No alarm is ringing.")
            duration = parse_duration(_slot(slots, "duration"))
            minutes = (
                max(1, round(duration.total_seconds() / 60))
                if duration
                else int(self.option(CONF_SNOOZE_MINUTES))
            )
            await self.data.alarms.async_snooze(ringing, minutes)
            return self.reply(intent_obj, f"Snoozing for {minutes} minutes.")

        if ringing:
            self.data.alarms.stop(ringing)
            return self.reply(intent_obj, "Alarm off.")
        # Nothing ringing: "stop" means stop the music, like on an Echo.
        player = active_media_player(hass, origin, (STATE_PLAYING,))
        state = hass.states.get(player) if player else None
        if state is not None and state.state == STATE_PLAYING:
            await hass.services.async_call(
                "media_player",
                "media_pause",
                {ATTR_ENTITY_ID: player},
                blocking=True,
                context=intent_obj.context,
            )
            return self.reply(intent_obj, "Stopped.")
        return self.reply(intent_obj, "There's nothing to stop.")


class AlarmCancelHandler(ZVoiceIntentHandler):
    """Cancel one alarm, the alarm at a given time, or all of them."""

    intent_type = INTENT_ALARM_CANCEL
    description = "Cancels alarms: all of them, or the one at a given time."

    @property
    def slot_schema(self) -> dict:
        """Slots."""
        return {
            vol.Optional("time"): _OPTIONAL_STRING,
            vol.Optional("all"): _OPTIONAL_STRING,
        }

    async def async_handle_intent(
        self, intent_obj: intent.Intent
    ) -> intent.IntentResponse:
        """Cancel alarms."""
        slots = self.async_validate_slots(intent_obj.slots)
        origin = resolve_origin(intent_obj.hass, intent_obj)
        alarms = self.data.alarms.alarms_for(origin.device_id)
        if not alarms:
            return self.reply(intent_obj, "You don't have any alarms.")
        now = dt_util.now()
        if time_text := _slot(slots, "time"):
            parsed = parse_alarm(time_text, now)
            if parsed is None:
                raise SpeakError("Sorry, which alarm?")
            wanted = parsed[0]
            alarms = [
                a
                for a in alarms
                if (_local(a["due"]).hour, _local(a["due"]).minute)
                in (
                    (wanted.hour, wanted.minute),
                    ((wanted.hour + 12) % 24, wanted.minute),
                )
            ]
            if not alarms:
                raise SpeakError(
                    f"You don't have an alarm at {speak_time(wanted, wanted)}."
                )
        elif not _slot(slots, "all") and len(alarms) > 1:
            spoken = join_words([_speak_alarm(a, now) for a in alarms[:5]])
            raise SpeakError(
                f"You have {len(alarms)} alarms: {spoken}. Which one should I cancel?"
            )
        await self.data.alarms.async_remove([a["id"] for a in alarms])
        if len(alarms) == 1:
            return self.reply(
                intent_obj, f"Cancelled your alarm for {_speak_alarm(alarms[0], now)}."
            )
        return self.reply(intent_obj, f"Cancelled {len(alarms)} alarms.")


class AlarmListHandler(ZVoiceIntentHandler):
    """Say which alarms are set."""

    intent_type = INTENT_ALARM_LIST
    description = "Lists the alarms that are set."

    async def async_handle_intent(
        self, intent_obj: intent.Intent
    ) -> intent.IntentResponse:
        """List alarms."""
        origin = resolve_origin(intent_obj.hass, intent_obj)
        alarms = self.data.alarms.alarms_for(origin.device_id)
        if not alarms:
            return self.reply(intent_obj, "You don't have any alarms.")
        now = dt_util.now()
        spoken = join_words([_speak_alarm(a, now) for a in alarms[:10]])
        if len(alarms) == 1:
            return self.reply(intent_obj, f"You have an alarm for {spoken}.")
        return self.reply(intent_obj, f"You have {len(alarms)} alarms: {spoken}.")


# --- 7. Find my phone ---------------------------------------------------------

_MY = {"my", "me", "mine", "the", "a", "our"}


def _device_for_service(hass: HomeAssistant, service: str) -> dr.DeviceEntry | None:
    for device in dr.async_get(hass).devices.values():
        if not any(domain == "mobile_app" for domain, _ in device.identifiers):
            continue
        if f"mobile_app_{slugify(device.name or '')}" == service:
            return device
    return None


def _person_matches(person: State, wanted: str) -> bool:
    person_slug = slugify(str(person.attributes.get("friendly_name") or person.name))
    return wanted in (
        person_slug,
        person_slug.split("_")[0],
        person.entity_id.split(".")[1],
    )


def _services_for_person(
    hass: HomeAssistant, spoken: str, owners: dict[str, list[str]] | None = None
) -> list[str]:
    """Phones for a spoken name.

    In order: the phones chosen for that person in the options, the phones the
    person tracks, then phones whose own name contains the word ("pixel").
    """
    wanted = slugify(re.sub(r"('s|s')$", "", spoken.strip()))
    available = phones(hass)
    found: list[str] = []
    people = [p for p in hass.states.async_all("person") if _person_matches(p, wanted)]
    for person in people:
        for service in (owners or {}).get(person.entity_id, []):
            if service in available and service not in found:
                found.append(service)
    if not found:
        ent_reg = er.async_get(hass)
        dev_reg = dr.async_get(hass)
        for person in people:
            for tracker in person.attributes.get("device_trackers", []) or []:
                entry = ent_reg.async_get(tracker)
                if (
                    entry
                    and entry.device_id
                    and (device := dev_reg.async_get(entry.device_id))
                ):
                    service = f"mobile_app_{slugify(device.name or '')}"
                    if service in available and service not in found:
                        found.append(service)
    if not found and wanted:
        found = [
            service
            for service, label in available.items()
            if wanted in service or wanted in slugify(label)
        ]
    if not found and wanted.endswith("s"):
        # "sams phone" without an apostrophe.
        return (
            _services_for_person(hass, wanted[:-1], owners) if len(wanted) > 2 else []
        )
    return found


def _phone_names(
    hass: HomeAssistant, available: dict[str, str], owners: dict[str, list[str]]
) -> list[str]:
    """Speakable names for phones: "Sam's phone" when an owner is set, else its name."""
    names = []
    for service, label in available.items():
        owner = next(
            (
                friendly_name(hass.states.get(person), person)
                for person, services in owners.items()
                if service in services
            ),
            None,
        )
        names.append(f"{owner}'s phone" if owner else label)
    return names


class FindPhoneHandler(ZVoiceIntentHandler):
    """Ring a household phone loudly, even when it is on silent."""

    intent_type = INTENT_FIND_PHONE
    description = "Rings a household member's phone at full volume so it can be found."

    @property
    def slot_schema(self) -> dict:
        """Slots."""
        return {vol.Optional("person"): _OPTIONAL_STRING}

    async def async_handle_intent(
        self, intent_obj: intent.Intent
    ) -> intent.IntentResponse:
        """Ring the phone."""
        hass = intent_obj.hass
        slots = self.async_validate_slots(intent_obj.slots)
        person = _slot(slots, "person")
        if person and person.lower() in _MY:
            person = None

        available = phones(hass)
        owners = self.option(CONF_PHONE_OWNERS) or {}
        if not available:
            raise SpeakError("No phones with the Home Assistant app are set up.")
        if person:
            services = _services_for_person(hass, person, owners)
            if not services:
                known = join_words(_phone_names(hass, available, owners))
                raise SpeakError(
                    f"I couldn't find a phone for {person}. I know {known}."
                )
        else:
            default = self.option(CONF_DEFAULT_PHONE)
            if default and default in available:
                services = [default]
            elif len(available) == 1:
                services = list(available)
            else:
                known = join_words(_phone_names(hass, available, owners))
                raise SpeakError(f"Which phone? I know {known}.")

        for service in services:
            await self._ring(hass, service)
        if person:
            owner = re.sub(r"('s|s')$", "", person)
            target = f"{owner}'s phone"
        else:
            target = "your phone"
        return self.reply(intent_obj, f"Ringing {target}.")

    @staticmethod
    async def _ring(hass: HomeAssistant, service: str) -> None:
        device = _device_for_service(hass, service)
        is_apple = bool(device and (device.manufacturer or "").lower() == "apple")
        if device and not is_apple:
            # Android: raise the alarm stream to its maximum (the app clamps 100 to the max).
            await hass.services.async_call(
                "notify",
                service,
                {
                    "message": "command_volume_level",
                    "data": {"media_stream": "alarm_stream", "command": 100},
                },
                blocking=True,
            )
        await hass.services.async_call(
            "notify",
            service,
            {
                "title": "Find my phone",
                "message": "Here I am!",
                "data": {
                    # Android: play on the alarm stream so silent mode doesn't stop it.
                    "channel": "alarm_stream",
                    "priority": "high",
                    "ttl": 0,
                    "tag": "z_voice_find_phone",
                    # iOS: a critical alert plays when muted or on Do Not Disturb.
                    "push": {
                        "sound": {"name": "default", "critical": 1, "volume": 1.0},
                        "interruption-level": "critical",
                    },
                },
            },
            blocking=True,
        )


# --- 8. Media transport and sleep timer ---------------------------------------

_MEDIA_COMMANDS = {
    "pause": ("media_pause", (STATE_PLAYING,), "Paused."),
    "resume": ("media_play", (STATE_PAUSED,), "Resuming."),
    "next": ("media_next_track", (STATE_PLAYING, STATE_PAUSED), "Skipping."),
    "previous": ("media_previous_track", (STATE_PLAYING, STATE_PAUSED), "Going back."),
    "stop": ("media_stop", (STATE_PLAYING, STATE_PAUSED), "Stopped."),
}


class MediaControlHandler(ZVoiceIntentHandler):
    """Pause, resume or skip whatever is playing near the satellite."""

    intent_type = INTENT_MEDIA_CONTROL
    description = "Pauses, resumes, stops or skips whatever is playing in the user's room, or elsewhere in the house."

    @property
    def slot_schema(self) -> dict:
        """Slots."""
        return {vol.Required("command"): vol.In(list(_MEDIA_COMMANDS))}

    async def async_handle_intent(
        self, intent_obj: intent.Intent
    ) -> intent.IntentResponse:
        """Send the transport command."""
        hass = intent_obj.hass
        slots = self.async_validate_slots(intent_obj.slots)
        service, wanted, speech = _MEDIA_COMMANDS[_slot(slots, "command") or "pause"]
        player = active_media_player(hass, resolve_origin(hass, intent_obj), wanted)
        if player is None:
            raise SpeakError("Nothing is playing.")
        await hass.services.async_call(
            "media_player",
            service,
            {ATTR_ENTITY_ID: player},
            blocking=True,
            context=intent_obj.context,
        )
        return self.reply(intent_obj, speech)


class WhatsPlayingHandler(ZVoiceIntentHandler):
    """Say the title and artist of what is playing."""

    intent_type = INTENT_WHATS_PLAYING
    description = (
        "Says the song title and artist of what is playing in the user's room."
    )

    async def async_handle_intent(
        self, intent_obj: intent.Intent
    ) -> intent.IntentResponse:
        """Read the media attributes."""
        hass = intent_obj.hass
        player = active_media_player(
            hass, resolve_origin(hass, intent_obj), (STATE_PLAYING,)
        )
        state = hass.states.get(player) if player else None
        if state is None or state.state != STATE_PLAYING:
            return self.reply(intent_obj, "Nothing is playing right now.")
        title = state.attributes.get("media_title")
        artist = state.attributes.get("media_artist") or state.attributes.get(
            "media_album_artist"
        )
        if title and artist:
            return self.reply(intent_obj, f"This is {title} by {artist}.")
        if title:
            return self.reply(intent_obj, f"This is {title}.")
        return self.reply(
            intent_obj,
            f"Something is playing on {friendly_name(state, state.entity_id)}, but it isn't saying what.",
        )


class SleepTimerHandler(ZVoiceIntentHandler):
    """Stop the music after a while."""

    intent_type = INTENT_SLEEP_TIMER
    description = "Stops what is playing in the user's room after a duration such as '30 minutes'."

    @property
    def slot_schema(self) -> dict:
        """Slots."""
        return {vol.Required("duration"): cv.string}

    async def async_handle_intent(
        self, intent_obj: intent.Intent
    ) -> intent.IntentResponse:
        """Schedule the stop."""
        hass = intent_obj.hass
        slots = self.async_validate_slots(intent_obj.slots)
        duration = parse_duration(_slot(slots, "duration"))
        if duration is None:
            raise SpeakError("Sorry, I didn't catch how long.")
        player = active_media_player(
            hass, resolve_origin(hass, intent_obj), (STATE_PLAYING,)
        )
        if player is None:
            raise SpeakError("Nothing is playing.")

        async def _stop() -> None:
            try:
                await hass.services.async_call(
                    "media_player",
                    "media_stop",
                    {ATTR_ENTITY_ID: player},
                    blocking=True,
                )
            except HomeAssistantError:
                await hass.services.async_call(
                    "media_player",
                    "media_pause",
                    {ATTR_ENTITY_ID: player},
                    blocking=True,
                )

        self.data.tracker.delay(
            duration.total_seconds(), _stop, f"sleep timer {player}"
        )
        return self.reply(
            intent_obj, f"Okay, I'll stop the music in {speak_duration(duration)}."
        )


# --- 8b. Move music to another room --------------------------------------------


def _platform(hass: HomeAssistant, entity_id: str) -> str | None:
    entry = er.async_get(hass).async_get(entity_id)
    return entry.platform if entry else None


def _can_group(state: State | None) -> bool:
    if state is None:
        return False
    features = int(state.attributes.get("supported_features", 0) or 0)
    return bool(features & MediaPlayerEntityFeature.GROUPING)


class MediaMoveHandler(ZVoiceIntentHandler):
    """Move what is playing to another room, or add rooms to it."""

    intent_type = INTENT_MEDIA_MOVE
    description = (
        "Moves what is playing to the speakers in another area (mode 'move'), "
        "adds that area's speakers (mode 'join'), or plays it on every speaker "
        "(mode 'everywhere')."
    )

    @property
    def slot_schema(self) -> dict:
        """Slots."""
        return {
            vol.Required("mode"): vol.In(["move", "join", "everywhere"]),
            vol.Optional("area"): _OPTIONAL_STRING,
        }

    async def async_handle_intent(
        self, intent_obj: intent.Intent
    ) -> intent.IntentResponse:
        """Move or group the music."""
        hass = intent_obj.hass
        slots = self.async_validate_slots(intent_obj.slots)
        mode = _slot(slots, "mode") or "move"
        origin = resolve_origin(hass, intent_obj)
        source = active_media_player(hass, origin, (STATE_PLAYING, STATE_PAUSED))
        source_state = hass.states.get(source) if source else None
        if (
            source is None
            or source_state is None
            or source_state.state
            not in (
                STATE_PLAYING,
                STATE_PAUSED,
            )
        ):
            raise SpeakError("Nothing is playing.")
        platform = _platform(hass, source)

        if mode == "everywhere":
            targets = [
                s.entity_id
                for s in hass.states.async_all("media_player")
                if s.entity_id != source
                and _platform(hass, s.entity_id) == platform
                and _can_group(s)
                and async_should_expose(hass, "conversation", s.entity_id)
            ]
            if not targets or not _can_group(source_state):
                raise SpeakError("Your speakers can't play together.")
            await self._join(intent_obj, source, targets)
            return self.reply(intent_obj, "Playing everywhere.")

        area = find_area(hass, _slot(slots, "area"))
        if area is None:
            raise SpeakError("Which room?")
        candidates = [
            e for e in area_entities(hass, area.id, "media_player") if e != source
        ]
        if not candidates:
            raise SpeakError(f"There's no speaker in the {area.name}.")
        same = [e for e in candidates if _platform(hass, e) == platform]
        target = (same or candidates)[0]

        if mode == "join":
            if not same or not _can_group(source_state):
                raise SpeakError(
                    f"The speakers in the {area.name} can't join this music."
                )
            await self._join(intent_obj, source, same)
            return self.reply(intent_obj, f"Also playing in the {area.name}.")

        await self._move(intent_obj, source, source_state, target, area.name)
        return self.reply(intent_obj, f"Moving the music to the {area.name}.")

    @staticmethod
    async def _join(intent_obj: intent.Intent, source: str, targets: list[str]) -> None:
        await intent_obj.hass.services.async_call(
            "media_player",
            "join",
            {ATTR_ENTITY_ID: source, "group_members": targets},
            blocking=True,
            context=intent_obj.context,
        )

    @staticmethod
    async def _move(
        intent_obj: intent.Intent,
        source: str,
        source_state: State,
        target: str,
        area_name: str,
    ) -> None:
        hass = intent_obj.hass
        if _platform(hass, source) == "music_assistant" and hass.services.has_service(
            "music_assistant", "transfer_queue"
        ):
            # Music Assistant moves the whole queue, keeping the position.
            await hass.services.async_call(
                "music_assistant",
                "transfer_queue",
                {"source_player": source, "auto_play": True},
                target={ATTR_ENTITY_ID: target},
                blocking=True,
                context=intent_obj.context,
            )
            return
        content_id = source_state.attributes.get("media_content_id")
        content_type = source_state.attributes.get("media_content_type")
        if not content_id or not content_type:
            raise SpeakError(
                f"I can't move this to the {area_name}. "
                "The speaker playing it doesn't say what it is."
            )
        await hass.services.async_call(
            "media_player",
            "play_media",
            {
                ATTR_ENTITY_ID: target,
                "media_content_id": content_id,
                "media_content_type": content_type,
            },
            blocking=True,
            context=intent_obj.context,
        )
        await hass.services.async_call(
            "media_player",
            "media_pause",
            {ATTR_ENTITY_ID: source},
            blocking=True,
            context=intent_obj.context,
        )


# --- 9. Shopping list ---------------------------------------------------------


class _ListHandler(ZVoiceIntentHandler):
    def _todo_entity(self, hass: HomeAssistant) -> str:
        if (entity_id := self.option(CONF_TODO_ENTITY)) and hass.states.get(entity_id):
            return entity_id
        lists = sorted(hass.states.async_entity_ids("todo"))
        if "todo.shopping_list" in lists:
            return "todo.shopping_list"
        for entity_id in lists:
            name = friendly_name(hass.states.get(entity_id), entity_id).lower()
            if "shopping" in name or "grocer" in name:
                return entity_id
        if lists:
            return lists[0]
        raise SpeakError("I couldn't find a shopping list.")


class ListAddHandler(_ListHandler):
    """Add an item to the shopping list."""

    intent_type = INTENT_LIST_ADD
    description = "Adds an item to the household shopping or grocery list."

    @property
    def slot_schema(self) -> dict:
        """Slots."""
        return {vol.Required("item"): cv.string}

    async def async_handle_intent(
        self, intent_obj: intent.Intent
    ) -> intent.IntentResponse:
        """Add the item."""
        hass = intent_obj.hass
        slots = self.async_validate_slots(intent_obj.slots)
        item = re.sub(
            r"^(some|a|an) ", "", _slot(slots, "item") or "", flags=re.I
        ).strip()
        if not item:
            raise SpeakError("What should I add?")
        entity_id = self._todo_entity(hass)
        await hass.services.async_call(
            "todo",
            "add_item",
            {"item": item},
            target={ATTR_ENTITY_ID: entity_id},
            blocking=True,
            context=intent_obj.context,
        )
        list_name = friendly_name(hass.states.get(entity_id), entity_id)
        return self.reply(intent_obj, f"Added {item} to your {list_name.lower()}.")


class ListReadHandler(_ListHandler):
    """Read out what is still on the shopping list."""

    intent_type = INTENT_LIST_READ
    description = "Reads out the items still on the household shopping or grocery list."

    async def async_handle_intent(
        self, intent_obj: intent.Intent
    ) -> intent.IntentResponse:
        """Read the items."""
        hass = intent_obj.hass
        entity_id = self._todo_entity(hass)
        result = await hass.services.async_call(
            "todo",
            "get_items",
            {"status": ["needs_action"]},
            target={ATTR_ENTITY_ID: entity_id},
            blocking=True,
            return_response=True,
        )
        items = [
            str(item.get("summary"))
            for item in (result or {}).get(entity_id, {}).get("items", [])
            if item.get("summary")
        ]
        if not items:
            return self.reply(intent_obj, "Your shopping list is empty.")
        count = "one item" if len(items) == 1 else f"{len(items)} items"
        shown = items[:15]
        speech = f"You have {count}: {join_words(shown)}."
        if len(items) > len(shown):
            speech += f" And {len(items) - len(shown)} more."
        return self.reply(intent_obj, speech)


HANDLERS: tuple[type[ZVoiceIntentHandler], ...] = (
    FanSpeedHandler,
    FanStepHandler,
    VolumeSetHandler,
    VolumeStepHandler,
    VolumeMuteHandler,
    LightStepHandler,
    TimedActionHandler,
    WeatherHandler,
    TimeHandler,
    DateHandler,
    ReminderHandler,
    ReminderListHandler,
    ReminderCancelHandler,
    AlarmSetHandler,
    AlarmStopHandler,
    AlarmCancelHandler,
    AlarmListHandler,
    FindPhoneHandler,
    MediaControlHandler,
    WhatsPlayingHandler,
    SleepTimerHandler,
    MediaMoveHandler,
    ListAddHandler,
    ListReadHandler,
)
