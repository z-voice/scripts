"""Shared helpers: where a command came from, what is in a room, how to speak back."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
import logging

from homeassistant.components.homeassistant.exposed_entities import async_should_expose
from homeassistant.const import STATE_PAUSED, STATE_PLAYING
from homeassistant.core import HomeAssistant, State, callback
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
    intent,
)
from homeassistant.util import slugify

_LOGGER = logging.getLogger(__name__)

# AssistSatelliteEntityFeature.ANNOUNCE, without importing the voice stack.
_SATELLITE_ANNOUNCE = 1

# Indirection so tests can skip the wait.
_sleep = asyncio.sleep

CONVERSATION = "conversation"


@dataclass(slots=True)
class Origin:
    """The satellite that heard a command, and the room it is in."""

    device_id: str | None
    area_id: str | None
    area_name: str | None


@callback
def resolve_origin(hass: HomeAssistant, intent_obj: intent.Intent) -> Origin:
    """Find the device that heard the command and the area it is in."""
    device_id = intent_obj.device_id
    area_id = None
    if device_id and (device := dr.async_get(hass).async_get(device_id)):
        area_id = device.area_id
    area_name = None
    if area_id and (area := ar.async_get(hass).async_get_area(area_id)):
        area_name = area.name
    return Origin(device_id, area_id, area_name)


def _normalize(text: str) -> str:
    return " ".join(text.casefold().replace("'", "").replace("_", " ").split())


@callback
def find_area(hass: HomeAssistant, name: str | None) -> ar.AreaEntry | None:
    """Find an area by id, name or alias."""
    if not name:
        return None
    registry = ar.async_get(hass)
    if area := registry.async_get_area(name):
        return area
    wanted = _normalize(name)
    for area in registry.async_list_areas():
        names = {area.name, *(area.aliases or ())}
        if wanted in {_normalize(n) for n in names}:
            return area
    return None


@callback
def entity_area_id(hass: HomeAssistant, entity_id: str) -> str | None:
    """Return an entity's area, falling back to its device's area."""
    entry = er.async_get(hass).async_get(entity_id)
    if entry is None:
        return None
    if entry.area_id:
        return entry.area_id
    if entry.device_id and (device := dr.async_get(hass).async_get(entry.device_id)):
        return device.area_id
    return None


@callback
def device_entities(
    hass: HomeAssistant, device_id: str | None, domain: str
) -> list[str]:
    """Return the enabled entities of one domain that belong to a device."""
    if not device_id:
        return []
    return [
        entry.entity_id
        for entry in er.async_entries_for_device(er.async_get(hass), device_id)
        if entry.domain == domain and not entry.disabled
    ]


@callback
def area_entities(
    hass: HomeAssistant, area_id: str | None, domain: str, *, exposed_only: bool = True
) -> list[str]:
    """Return entities of one domain in an area (directly or through their device)."""
    if not area_id:
        return []
    result = []
    for state in hass.states.async_all(domain):
        if entity_area_id(hass, state.entity_id) != area_id:
            continue
        if exposed_only and not async_should_expose(
            hass, CONVERSATION, state.entity_id
        ):
            continue
        result.append(state.entity_id)
    return result


@callback
def satellite_media_player(hass: HomeAssistant, origin: Origin) -> str | None:
    """Return the speaker that belongs to the satellite, or one in its room."""
    if players := device_entities(hass, origin.device_id, "media_player"):
        return players[0]
    if players := area_entities(hass, origin.area_id, "media_player"):
        return _prefer(hass, players, (STATE_PLAYING, STATE_PAUSED))
    return None


@callback
def active_media_player(
    hass: HomeAssistant, origin: Origin, wanted_states: tuple[str, ...]
) -> str | None:
    """Pick the media player a bare "pause" or "next song" is about.

    Order: a player in the satellite's room in one of `wanted_states`, then any
    exposed player in the house in one of those states, then the satellite's own
    speaker.
    """
    in_room = area_entities(hass, origin.area_id, "media_player")
    in_room += [
        e
        for e in device_entities(hass, origin.device_id, "media_player")
        if e not in in_room
    ]
    for entity_id in in_room:
        if (state := hass.states.get(entity_id)) and state.state in wanted_states:
            return entity_id
    for state in hass.states.async_all("media_player"):
        if state.state in wanted_states and async_should_expose(
            hass, CONVERSATION, state.entity_id
        ):
            return state.entity_id
    return satellite_media_player(hass, origin)


def _prefer(hass: HomeAssistant, entity_ids: list[str], states: tuple[str, ...]) -> str:
    for entity_id in entity_ids:
        if (state := hass.states.get(entity_id)) and state.state in states:
            return entity_id
    return entity_ids[0]


def friendly_name(state: State | None, entity_id: str) -> str:
    """Return a speakable name for an entity."""
    if state is None:
        return entity_id.split(".", 1)[-1].replace("_", " ")
    return str(state.attributes.get("friendly_name") or state.name)


async def async_speak_to_origin(
    hass: HomeAssistant, origin: Origin, message: str, tts_entity: str | None
) -> bool:
    """Say `message` on the satellite that heard the original command.

    Uses `assist_satellite.announce` when the satellite supports it, then
    `tts.speak` on the satellite's speaker, then a persistent notification.
    """
    for satellite in device_entities(hass, origin.device_id, "assist_satellite"):
        state = hass.states.get(satellite)
        features = (
            int(state.attributes.get("supported_features", 0) or 0) if state else 0
        )
        if not features & _SATELLITE_ANNOUNCE:
            _LOGGER.debug("%s can't announce; trying its speaker", satellite)
            continue
        try:
            await hass.services.async_call(
                "assist_satellite",
                "announce",
                {"message": message},
                target={"entity_id": satellite},
                blocking=True,
            )
        except Exception:  # noqa: BLE001 - fall through to the next way of speaking
            _LOGGER.debug("Announce on %s failed", satellite, exc_info=True)
        else:
            return True

    player = satellite_media_player(hass, origin)
    tts = tts_entity or next(iter(hass.states.async_entity_ids("tts")), None)
    if player and tts:
        try:
            await hass.services.async_call(
                "tts",
                "speak",
                {"media_player_entity_id": player, "message": message, "cache": False},
                target={"entity_id": tts},
                blocking=True,
            )
        except Exception:  # noqa: BLE001
            _LOGGER.debug("tts.speak on %s failed", player, exc_info=True)
        else:
            return True

    _LOGGER.warning(
        "Couldn't speak %r on the satellite (device %s): it can't announce and has "
        "no speaker with text-to-speech. Sent a notification instead",
        message,
        origin.device_id,
    )
    await hass.services.async_call(
        "persistent_notification",
        "create",
        {"title": "z-voice scripts", "message": message},
        blocking=True,
    )
    return False


class TaskTracker:
    """Background jobs (delayed reverts, sleep timers, reminders) that unload cancels."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Start with no jobs."""
        self._hass = hass
        self._tasks: set[asyncio.Task] = set()

    @callback
    def delay(
        self,
        seconds: float,
        job: Callable[[], Awaitable[None]],
        name: str,
    ) -> asyncio.Task:
        """Run `job` after `seconds` without blocking the conversation."""

        async def _run() -> None:
            await _sleep(max(0.0, seconds))
            try:
                await job()
            except Exception:
                _LOGGER.exception("z-voice job %s failed", name)

        task = self._hass.async_create_background_task(_run(), f"z_voice {name}")
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    @callback
    def cancel_all(self) -> None:
        """Cancel every pending job."""
        for task in list(self._tasks):
            task.cancel()
        self._tasks.clear()


_FILLER = {"the", "my", "our", "a", "an", "in", "on", "of", "please"}
_DOMAIN_WORDS = {
    "fan": {"fan", "fans"},
    "light": {"light", "lights", "lighting", "lamp", "lamps"},
}


def _words(text: str | None) -> set[str]:
    if not text:
        return set()
    return set(_normalize(text).replace("-", " ").split())


def _same(word: str, words: set[str]) -> bool:
    """True if `word` is in `words`, ignoring a plural or possessive s."""
    return word in words or word.rstrip("s") in words or f"{word}s" in words


def query_words(query: str | None, domains: set[str]) -> list[str]:
    """The words in a spoken query that can tell entities apart."""
    ignore = set(_FILLER)
    for domain in domains:
        ignore |= _DOMAIN_WORDS.get(domain, set())
    return [w for w in _words(query) if w not in ignore]


@callback
def fuzzy_entities(
    hass: HomeAssistant, query: str, domains: set[str], assistant: str | None
) -> list[State]:
    """Entities whose name, aliases, device or room contain every spoken word.

    "master fan" finds "Master Bedroom Fan", and a "Ceiling Fan" in the
    "Master Bedroom" area, where Home Assistant's exact matching finds nothing.
    """
    wanted = query_words(query, domains)
    if not wanted:
        return []

    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)
    area_reg = ar.async_get(hass)
    found = []
    for domain in domains:
        for state in hass.states.async_all(domain):
            if assistant and not async_should_expose(hass, assistant, state.entity_id):
                continue
            words = _words(state.attributes.get("friendly_name") or state.name)
            entry = ent_reg.async_get(state.entity_id)
            area_id = None
            if entry is not None:
                words |= _words(entry.name) | _words(entry.original_name)
                for alias in entry.aliases or ():
                    words |= _words(alias)
                area_id = entry.area_id
                if entry.device_id and (device := dev_reg.async_get(entry.device_id)):
                    words |= _words(device.name_by_user) | _words(device.name)
                    area_id = area_id or device.area_id
            if area_id and (area := area_reg.async_get_area(area_id)):
                words |= _words(area.name)
                for alias in area.aliases or ():
                    words |= _words(alias)
            if all(_same(w, words) for w in wanted):
                found.append(state)
    return found


@callback
def phones(hass: HomeAssistant) -> dict[str, str]:
    """Companion app phones: notify service name -> the phone's name in Home Assistant."""
    services = {
        name
        for name in hass.services.async_services().get("notify", {})
        if name.startswith("mobile_app_")
    }
    named: dict[str, str] = {}
    for device in dr.async_get(hass).devices.values():
        if not any(domain == "mobile_app" for domain, _ in device.identifiers):
            continue
        service = f"mobile_app_{slugify(device.name or '')}"
        if service in services:
            named[service] = device.name_by_user or device.name or service
    for service in services - named.keys():
        named[service] = service.removeprefix("mobile_app_").replace("_", " ")
    return dict(sorted(named.items(), key=lambda item: item[1].lower()))
