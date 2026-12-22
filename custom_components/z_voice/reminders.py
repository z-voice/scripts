"""Spoken reminders that survive a Home Assistant restart."""

from __future__ import annotations

import asyncio
from datetime import datetime
import logging
from typing import Any
import uuid

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import STORAGE_KEY, STORAGE_VERSION
from .helpers import Origin, TaskTracker, async_speak_to_origin
from .parsing import second_person

_LOGGER = logging.getLogger(__name__)

# A reminder that comes due while Home Assistant is down is still spoken if it
# is less than this many seconds late; older ones are dropped.
_LATE_LIMIT = 15 * 60


class ReminderManager:
    """Store reminders and speak each one on its satellite when it is due."""

    def __init__(
        self, hass: HomeAssistant, tracker: TaskTracker, tts_entity: str | None
    ) -> None:
        """Set up an empty manager."""
        self._hass = hass
        self._tracker = tracker
        self._tts_entity = tts_entity
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, STORAGE_KEY)
        self._reminders: dict[str, dict[str, Any]] = {}
        self._tasks: dict[str, asyncio.Task] = {}

    async def async_load(self) -> None:
        """Load saved reminders and schedule them."""
        data = await self._store.async_load() or {}
        now = dt_util.utcnow()
        for reminder in data.get("reminders", []):
            due = dt_util.parse_datetime(reminder.get("due", ""))
            if due is None or (now - due).total_seconds() > _LATE_LIMIT:
                continue
            self._reminders[reminder["id"]] = reminder
            self._schedule(reminder, due)
        await self._async_save()

    async def async_add(self, task: str, due: datetime, origin: Origin) -> None:
        """Save a reminder and schedule it."""
        reminder = {
            "id": uuid.uuid4().hex,
            "task": task,
            "due": dt_util.as_utc(due).isoformat(),
            "device_id": origin.device_id,
            "area_id": origin.area_id,
        }
        self._reminders[reminder["id"]] = reminder
        self._schedule(reminder, dt_util.as_utc(due))
        await self._async_save()

    def _schedule(self, reminder: dict[str, Any], due: datetime) -> None:
        delay = (due - dt_util.utcnow()).total_seconds()

        async def _fire() -> None:
            self._tasks.pop(reminder["id"], None)
            self._reminders.pop(reminder["id"], None)
            await self._async_save()
            origin = Origin(reminder.get("device_id"), reminder.get("area_id"), None)
            await async_speak_to_origin(
                self._hass,
                origin,
                f"Reminder: {second_person(reminder['task'])}",
                self._tts_entity,
            )

        self._tasks[reminder["id"]] = self._tracker.delay(
            delay, _fire, f"reminder {reminder['id']}"
        )

    def reminders_for(self, device_id: str | None) -> list[dict[str, Any]]:
        """Reminders set on this satellite, or every reminder if it has none."""
        mine = [r for r in self._reminders.values() if r.get("device_id") == device_id]
        reminders = mine if (device_id and mine) else list(self._reminders.values())
        return sorted(reminders, key=lambda r: r["due"])

    async def async_remove(self, reminder_ids: list[str]) -> None:
        """Delete reminders before they are spoken."""
        for reminder_id in reminder_ids:
            self._reminders.pop(reminder_id, None)
            if task := self._tasks.pop(reminder_id, None):
                task.cancel()
        await self._async_save()

    async def _async_save(self) -> None:
        await self._store.async_save({"reminders": list(self._reminders.values())})
