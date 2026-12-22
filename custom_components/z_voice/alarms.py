"""Alarms that ring on the satellite they were set on, until someone says stop."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
import logging
from typing import Any
import uuid

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from . import helpers
from .const import ALARM_STORAGE_KEY, STORAGE_VERSION
from .helpers import Origin, TaskTracker, async_speak_to_origin, device_entities
from .parsing import next_alarm_time, speak_time

_LOGGER = logging.getLogger(__name__)

# A one-off alarm that came due while Home Assistant was off still rings if it
# is less than this late.
_LATE_LIMIT = 15 * 60
# Pause between repeats, so the satellite can hear "stop" or "snooze".
_RING_GAP = 4.0


class AlarmManager:
    """Keep alarms, ring them, and stop or snooze them on request."""

    def __init__(
        self,
        hass: HomeAssistant,
        tracker: TaskTracker,
        tts_entity: str | None,
        ring_minutes: int,
        snooze_minutes: int,
    ) -> None:
        """Set up an empty manager."""
        self._hass = hass
        self._tracker = tracker
        self._tts_entity = tts_entity
        self._ring_seconds = ring_minutes * 60
        self.snooze_minutes = snooze_minutes
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, ALARM_STORAGE_KEY
        )
        self._alarms: dict[str, dict[str, Any]] = {}
        self._waiting: dict[str, asyncio.Task] = {}
        # Alarms ringing now: alarm id -> (device id, ringing task).
        self._ringing: dict[str, tuple[str | None, asyncio.Task]] = {}

    # --- storage -------------------------------------------------------------

    async def async_load(self) -> None:
        """Load saved alarms and schedule them."""
        data = await self._store.async_load() or {}
        now = dt_util.now()
        for alarm in data.get("alarms", []):
            due = dt_util.parse_datetime(alarm.get("due", ""))
            if due is None:
                continue
            due = dt_util.as_local(due)
            if (now - due).total_seconds() > _LATE_LIMIT:
                if not alarm.get("days"):
                    continue
                due = next_alarm_time(now, due.hour, due.minute, tuple(alarm["days"]))
                alarm["due"] = due.isoformat()
            self._alarms[alarm["id"]] = alarm
            self._schedule(alarm)
        await self._async_save()

    async def _async_save(self) -> None:
        await self._store.async_save({"alarms": list(self._alarms.values())})

    # --- public --------------------------------------------------------------

    async def async_add(
        self,
        due: datetime,
        days: tuple[int, ...] | None,
        origin: Origin,
        *,
        label: str | None = None,
    ) -> dict[str, Any]:
        """Save an alarm and schedule it."""
        alarm = {
            "id": uuid.uuid4().hex,
            "due": dt_util.as_local(due).isoformat(),
            "days": list(days) if days else None,
            "device_id": origin.device_id,
            "area_id": origin.area_id,
            "label": label,
        }
        self._alarms[alarm["id"]] = alarm
        self._schedule(alarm)
        await self._async_save()
        return alarm

    def alarms_for(self, device_id: str | None) -> list[dict[str, Any]]:
        """Alarms set on this satellite, or every alarm if it has none."""
        mine = [a for a in self._alarms.values() if a.get("device_id") == device_id]
        alarms = mine if (device_id and mine) else list(self._alarms.values())
        return sorted(alarms, key=lambda a: a["due"])

    async def async_remove(self, alarm_ids: list[str]) -> None:
        """Delete alarms, and stop them if they are ringing."""
        for alarm_id in alarm_ids:
            self._alarms.pop(alarm_id, None)
            if task := self._waiting.pop(alarm_id, None):
                task.cancel()
            if ringing := self._ringing.pop(alarm_id, None):
                ringing[1].cancel()
        await self._async_save()

    def ringing_ids(self, device_id: str | None) -> list[str]:
        """Alarms ringing on this satellite, or anywhere if none ring here."""
        here = [i for i, (dev, _) in self._ringing.items() if dev == device_id]
        return here or list(self._ringing)

    def stop(self, alarm_ids: list[str]) -> None:
        """Stop ringing alarms (repeating ones stay set for next time)."""
        for alarm_id in alarm_ids:
            if ringing := self._ringing.pop(alarm_id, None):
                ringing[1].cancel()

    async def async_snooze(self, alarm_ids: list[str], minutes: int) -> datetime:
        """Stop ringing alarms and ring them again after `minutes`."""
        due = dt_util.now() + timedelta(minutes=minutes)
        for alarm_id in alarm_ids:
            ringing = self._ringing.get(alarm_id)
            device_id = ringing[0] if ringing else None
            self.stop([alarm_id])
            alarm = self._alarms.get(alarm_id, {})
            await self.async_add(
                due,
                None,
                Origin(device_id or alarm.get("device_id"), alarm.get("area_id"), None),
                label="snooze",
            )
        return due

    # --- scheduling and ringing ----------------------------------------------

    def _schedule(self, alarm: dict[str, Any]) -> None:
        due = dt_util.parse_datetime(alarm["due"])
        assert due is not None
        delay = (due - dt_util.now()).total_seconds()

        async def _due() -> None:
            self._waiting.pop(alarm["id"], None)
            await self._async_went_off(alarm)

        self._waiting[alarm["id"]] = self._tracker.delay(
            delay, _due, f"alarm {alarm['id']}"
        )

    async def _async_went_off(self, alarm: dict[str, Any]) -> None:
        if alarm.get("days"):
            due = dt_util.parse_datetime(alarm["due"])
            assert due is not None
            next_due = next_alarm_time(
                dt_util.as_local(due), due.hour, due.minute, tuple(alarm["days"])
            )
            alarm["due"] = next_due.isoformat()
            self._schedule(alarm)
        else:
            self._alarms.pop(alarm["id"], None)
        await self._async_save()

        task = self._tracker.delay(0, lambda: self._async_ring(alarm), "ring alarm")
        self._ringing[alarm["id"]] = (alarm.get("device_id"), task)

    async def _async_ring(self, alarm: dict[str, Any]) -> None:
        """Announce on the satellite every few seconds until stopped or timed out."""
        origin = Origin(alarm.get("device_id"), alarm.get("area_id"), None)
        now = dt_util.now()
        message = (
            "Your snoozed alarm."
            if alarm.get("label") == "snooze"
            else f"It's {speak_time(now, now)}. Your alarm is going off."
        )
        satellites = device_entities(self._hass, origin.device_id, "assist_satellite")
        try:
            if not satellites:
                # No satellite to ring on (for example set from the text chat).
                await async_speak_to_origin(
                    self._hass, origin, message, self._tts_entity
                )
                return
            loop = asyncio.get_running_loop()
            deadline = loop.time() + self._ring_seconds
            # Each ring is an announcement plus a gap, at least _RING_GAP seconds.
            for _ in range(max(1, int(self._ring_seconds // _RING_GAP))):
                if loop.time() >= deadline:
                    break
                spoken = await async_speak_to_origin(
                    self._hass, origin, message, self._tts_entity
                )
                if not spoken:
                    # It fell back to a notification: one is enough.
                    break
                await helpers._sleep(_RING_GAP)  # noqa: SLF001
        finally:
            current = self._ringing.get(alarm["id"])
            if current and current[1] is asyncio.current_task():
                self._ringing.pop(alarm["id"], None)
