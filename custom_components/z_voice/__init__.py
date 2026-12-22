"""z-voice: the everyday Alexa commands that Home Assistant Assist is missing."""

from __future__ import annotations

from dataclasses import dataclass, field
import logging
from pathlib import Path
from typing import Any

import yaml

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import intent

from .alarms import AlarmManager
from .const import (
    CONF_ALARM_RING_MINUTES,
    CONF_SNOOZE_MINUTES,
    CONF_TTS_ENTITY,
    CUSTOM_SENTENCES_DIR,
    DEFAULTS,
    ENTRY_TITLE,
    GROUP_ALARMS,
    GROUP_REMINDERS,
    GROUPS,
    INTENT_GROUPS,
    SENTENCES_FILE,
    SENTENCES_LANGUAGE,
    SENTENCES_MARKER,
)
from .helpers import TaskTracker
from .intents import HANDLERS
from .reminders import ReminderManager

_LOGGER = logging.getLogger(__name__)

BUNDLED_SENTENCES = (
    Path(__file__).parent / "sentences" / SENTENCES_LANGUAGE / SENTENCES_FILE
)


@dataclass
class ZVoiceData:
    """What the intent handlers share while the entry is loaded."""

    options: dict[str, Any]
    tracker: TaskTracker
    reminders: ReminderManager
    alarms: AlarmManager
    registered: list[str] = field(default_factory=list)


type ZVoiceConfigEntry = ConfigEntry[ZVoiceData]


def effective_options(entry: ConfigEntry) -> dict[str, Any]:
    """Defaults, every command group on, then whatever the user changed."""
    return {**DEFAULTS, **dict.fromkeys(GROUPS, True), **entry.options}


async def async_setup_entry(hass: HomeAssistant, entry: ZVoiceConfigEntry) -> bool:
    """Register the enabled intents and install their sentences."""
    if entry.title == "z-voice":
        # Entries added before the rename keep their old title otherwise.
        hass.config_entries.async_update_entry(entry, title=ENTRY_TITLE)
    options = effective_options(entry)
    enabled = {group for group in GROUPS if options.get(group, True)}

    tracker = TaskTracker(hass)
    reminders = ReminderManager(hass, tracker, options.get(CONF_TTS_ENTITY))
    alarms = AlarmManager(
        hass,
        tracker,
        options.get(CONF_TTS_ENTITY),
        int(options[CONF_ALARM_RING_MINUTES]),
        int(options[CONF_SNOOZE_MINUTES]),
    )
    data = ZVoiceData(options, tracker, reminders, alarms)
    entry.runtime_data = data

    if GROUP_REMINDERS in enabled:
        await reminders.async_load()
    if GROUP_ALARMS in enabled:
        await alarms.async_load()

    for handler_cls in HANDLERS:
        if INTENT_GROUPS[handler_cls.intent_type] in enabled:
            intent.async_register(hass, handler_cls(data))
            data.registered.append(handler_cls.intent_type)

    intents = set(data.registered)
    if await hass.async_add_executor_job(
        _install_sentences, hass.config.path(), intents
    ):
        await _async_reload_conversation(hass)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ZVoiceConfigEntry) -> bool:
    """Remove the intents and their sentences, and cancel pending jobs."""
    data = entry.runtime_data
    data.tracker.cancel_all()
    for intent_type in data.registered:
        intent.async_remove(hass, intent_type)
    if await hass.async_add_executor_job(_remove_sentences, hass.config.path()):
        await _async_reload_conversation(hass)
    return True


def _sentences_path(config_dir: str) -> Path:
    return Path(config_dir) / CUSTOM_SENTENCES_DIR / SENTENCES_LANGUAGE / SENTENCES_FILE


def _is_ours(path: Path) -> bool:
    try:
        with path.open(encoding="utf-8") as file:
            return file.readline().strip() == SENTENCES_MARKER
    except OSError:
        return False


def _install_sentences(config_dir: str, intents: set[str]) -> bool:
    """Write the enabled intents' sentences where the default agent reads them.

    Home Assistant only loads custom sentences from <config>/custom_sentences/<lang>/,
    not from an integration's own folder, so the bundled file is copied there,
    keeping only the intents that are switched on. Returns True if the file changed.
    """
    target = _sentences_path(config_dir)
    if target.exists() and not _is_ours(target):
        _LOGGER.warning(
            "%s exists and was not written by z-voice; leaving it alone. "
            "Rename it so z-voice can install its sentences",
            target,
        )
        return False

    with BUNDLED_SENTENCES.open(encoding="utf-8") as file:
        bundled = yaml.safe_load(file)
    bundled["intents"] = {
        name: body for name, body in bundled["intents"].items() if name in intents
    }
    content = (
        f"{SENTENCES_MARKER}\n"
        "# Generated from custom_components/z_voice/sentences/en/z_voice.yaml.\n"
        "# Change the commands in the z-voice scripts options; edits here are overwritten.\n"
        + yaml.safe_dump(bundled, sort_keys=False, allow_unicode=True, width=1000)
    )
    if target.exists() and target.read_text(encoding="utf-8") == content:
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return True


def _remove_sentences(config_dir: str) -> bool:
    target = _sentences_path(config_dir)
    if target.exists() and _is_ours(target):
        target.unlink()
        return True
    return False


async def _async_reload_conversation(hass: HomeAssistant) -> None:
    """Make the default agent re-read custom sentences.

    Clears the agent's cached intents directly. The `conversation.reload` service
    without a language would also re-read configuration.yaml, so it is only the
    fallback, called per language.
    """
    try:
        from homeassistant.components.conversation.agent_manager import (  # noqa: PLC0415
            get_agent_manager,
        )

        agent = get_agent_manager(hass).default_agent
    except (ImportError, AttributeError, KeyError):
        agent = None
    if agent is not None:
        await agent.async_reload()
        return
    if not hass.services.has_service("conversation", "reload"):
        return
    for language in {SENTENCES_LANGUAGE, hass.config.language}:
        await hass.services.async_call(
            "conversation", "reload", {"language": language}, blocking=True
        )
