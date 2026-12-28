"""Pure-stdlib reminder / wellness check-in scheduler for desklet_pet.

Each reminder keeps an absolute wall-clock due time (``now_ms`` based), so it
survives suspend/resume naturally and is headless-testable with a mocked
clock. No GTK / GDK / GLib imports.

Usage::

    sched = ReminderScheduler(now_ms, {"water": 30, "eyes": 20, "stretch": 60})
    due = sched.tick(now_ms)   # reminder names that just fell due
    sched.ack("water", now_ms)          # reschedule to now + interval
    sched.snooze("eyes", now_ms, 5)     # reschedule to now + 5 min
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

# A clock jump larger than this is treated as suspend/resume: due times are
# rescheduled instead of firing a backlog storm.
MAX_JUMP_MS = 30.0 * 60.0 * 1000.0


class ReminderScheduler:
    """Interval-based reminders (e.g. water, 20-20-20 eyes, stretch)."""

    def __init__(
        self,
        now_ms: float,
        intervals: dict[str, float] | None = None,
    ) -> None:
        # intervals: name -> minutes; stored as milliseconds.
        self._intervals: dict[str, float] = {
            name: float(minutes) * 60_000.0
            for name, minutes in (intervals or {}).items()
        }
        self._next_due: dict[str, float] = {
            name: float(now_ms) + interval
            for name, interval in self._intervals.items()
        }
        self._quiet: bool = False  # screen locked / pomodoro paused
        self._last_ms: float = float(now_ms)

    # ------------------------------------------------------------------ info
    def names(self) -> list[str]:
        """All configured reminder names, sorted."""
        return sorted(self._intervals)

    def interval_ms(self, name: str) -> float | None:
        return self._intervals.get(name)

    def next_due(self, name: str) -> float | None:
        """Absolute due time in ms, or None for an unknown reminder."""
        return self._next_due.get(name)

    def is_quiet(self) -> bool:
        return self._quiet

    # ------------------------------------------------------------------ API
    def set_quiet(self, quiet: bool, now_ms: float) -> None:
        """Suppress firing while *quiet* (locked screen / paused timer)."""
        self._quiet = bool(quiet)
        self._last_ms = float(now_ms)

    def tick(self, now_ms: float) -> list[str]:
        """Return reminder names just due, rescheduling each to its next interval.

        While quiet nothing fires. A clock jump larger than ``MAX_JUMP_MS``
        (suspend/resume) reschedules every reminder instead of firing the
        backlog.
        """
        now_ms = float(now_ms)
        if now_ms - self._last_ms > MAX_JUMP_MS:
            logger.debug(
                "Reminder clock jumped (> %s ms); rescheduling due times",
                MAX_JUMP_MS,
            )
            for name in self._intervals:
                self._next_due[name] = now_ms + self._intervals[name]
            self._last_ms = now_ms
            return []
        self._last_ms = now_ms
        if self._quiet:
            return []
        fired: list[str] = []
        for name in sorted(self._intervals):
            if now_ms >= self._next_due[name]:
                fired.append(name)
                self._next_due[name] = now_ms + self._intervals[name]
        return fired

    def ack(self, name: str, now_ms: float) -> bool:
        """Acknowledge *name*: reschedule to now + its interval."""
        if name not in self._intervals:
            return False
        self._next_due[name] = float(now_ms) + self._intervals[name]
        return True

    def snooze(self, name: str, now_ms: float, minutes: float = 5.0) -> bool:
        """Snooze *name* by *minutes* (default 5)."""
        if name not in self._intervals:
            return False
        self._next_due[name] = float(now_ms) + float(minutes) * 60_000.0
        return True

    def set_intervals(self, intervals_minutes: dict[str, float]) -> None:
        """Update reminder intervals (minutes) without rescheduling due times."""
        for name, minutes in intervals_minutes.items():
            if name in self._intervals:
                self._intervals[name] = float(minutes) * 60_000.0

    # ------------------------------------------------------------------- persistence
    def state(self) -> dict[str, object]:
        """JSON-serialisable snapshot (schema_version + absolute due times)."""
        return {
            "schema_version": 1,
            "next_due": dict(self._next_due),
        }

    def load_state(self, data: dict[str, object], now_ms: float) -> None:
        """Load a previously saved state; missed due times are rescheduled.

        Reminders that fell due while the app was not running are rescheduled
        to now + interval rather than fired immediately.
        """
        now_ms = float(now_ms)
        due = data.get("next_due") if isinstance(data, dict) else None
        if not isinstance(due, dict):
            return
        for name, value in due.items():
            if name not in self._intervals:
                continue
            try:
                value_ms = float(value)
            except (TypeError, ValueError):
                logger.warning("Reminder: invalid due time for %r; skipping", name)
                continue
            if value_ms < now_ms:
                value_ms = now_ms + self._intervals[name]
            self._next_due[name] = value_ms
