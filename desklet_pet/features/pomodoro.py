"""Pure-stdlib Pomodoro state machine for desklet_pet.

Phase graph::

    work -> short_break (long_break every N sessions) -> work -> ...

All time is wall-clock milliseconds injected through ``now_ms``, so this
engine is headless-testable with a mocked clock and imports no GTK / GDK /
GLib. The app shell owns the timer and ticks this engine once per frame.

The state-change signal returned by :meth:`tick` (and :meth:`start`) is
``"working"`` while a focus phase is active, ``"resting"`` during breaks,
and ``None`` when stopped or mid-phase -- the shell drives
``BehaviorEngine.set_override`` from that signal.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

PHASE_WORK = "work"
PHASE_SHORT_BREAK = "short_break"
PHASE_LONG_BREAK = "long_break"
PHASE_PAUSED = "paused"
PHASE_STOPPED = "stopped"

# State-change signal: "working" during focus, "resting" during breaks,
# None when stopped or mid-phase.
SIGNAL_WORKING = "working"
SIGNAL_RESTING = "resting"

DEFAULT_WORK_MIN = 25.0
DEFAULT_SHORT_BREAK_MIN = 5.0
DEFAULT_LONG_BREAK_MIN = 15.0
DEFAULT_LONG_BREAK_EVERY = 4


class PomodoroEngine:
    """Deterministic Pomodoro state machine with an injected clock.

    Parameters
    ----------
    now_ms:
        Current wall-clock time in milliseconds (injected; mocked in tests).
    work_min / short_break_min / long_break_min:
        Phase lengths in minutes.
    long_break_every:
        A long break follows every N completed work sessions (0 disables).
    """

    def __init__(
        self,
        now_ms: float,
        *,
        work_min: float = DEFAULT_WORK_MIN,
        short_break_min: float = DEFAULT_SHORT_BREAK_MIN,
        long_break_min: float = DEFAULT_LONG_BREAK_MIN,
        long_break_every: int = DEFAULT_LONG_BREAK_EVERY,
    ) -> None:
        self.work_min = float(work_min)
        self.short_break_min = float(short_break_min)
        self.long_break_min = float(long_break_min)
        self.long_break_every = max(0, int(long_break_every))

        # Configured defaults, restored by reset() so one-off flags (e.g. a
        # one-off ``pomo start --work-min 1``) never stick across sessions.
        self._default_work_min = self.work_min
        self._default_short_break_min = self.short_break_min
        self._default_long_break_min = self.long_break_min
        self._default_long_break_every = self.long_break_every

        self.phase: str = PHASE_STOPPED
        self.sessions: int = 0
        self._phase_start_ms: float = 0.0
        self._phase_duration_ms: float = 0.0
        self._paused_phase: str | None = None
        self._paused_remaining_ms: float = 0.0
        self._last_ms: float = float(now_ms)

    # ------------------------------------------------------------------ info
    @property
    def is_running(self) -> bool:
        return self.phase in (
            PHASE_WORK,
            PHASE_SHORT_BREAK,
            PHASE_LONG_BREAK,
        )

    def duration_min(self, phase: str) -> float:
        """Configured length of *phase* in minutes."""
        if phase == PHASE_WORK:
            return self.work_min
        if phase == PHASE_SHORT_BREAK:
            return self.short_break_min
        if phase == PHASE_LONG_BREAK:
            return self.long_break_min
        raise ValueError(f"unknown phase {phase!r}")

    def remaining(self, now_ms: float) -> float:
        """Milliseconds left in the current phase (paused: at pause time)."""
        now_ms = float(now_ms)
        if self.phase == PHASE_STOPPED:
            return 0.0
        if self.phase == PHASE_PAUSED:
            return max(0.0, self._paused_remaining_ms)
        left = self._phase_start_ms + self._phase_duration_ms - now_ms
        return max(0.0, left)

    # ------------------------------------------------------------------ API
    def start(
        self,
        now_ms: float,
        *,
        work_min: float | None = None,
        short_break_min: float | None = None,
        long_break_min: float | None = None,
        long_break_every: int | None = None,
    ) -> str | None:
        """Begin or resume a work session.

        Returns ``"working"`` when a fresh focus phase starts, ``None`` when
        resuming a paused timer or called while already running.
        """
        now_ms = float(now_ms)
        if work_min is not None:
            self.work_min = float(work_min)
        if short_break_min is not None:
            self.short_break_min = float(short_break_min)
        if long_break_min is not None:
            self.long_break_min = float(long_break_min)
        if long_break_every is not None:
            self.long_break_every = max(0, int(long_break_every))

        if self.phase in (PHASE_WORK, PHASE_SHORT_BREAK, PHASE_LONG_BREAK):
            return None
        if self.phase == PHASE_PAUSED:
            return self._resume_paused(now_ms)
        return self._start_phase(PHASE_WORK, now_ms)

    def resume(self, now_ms: float) -> str | None:
        """Resume a paused timer; a no-op unless the timer is paused."""
        if self.phase != PHASE_PAUSED:
            return None
        return self._resume_paused(now_ms)

    def _resume_paused(self, now_ms: float) -> str | None:
        phase = self._paused_phase or PHASE_WORK
        new_duration = self._duration_ms(phase)
        # Clamp remaining to the (possibly changed) new duration so the math
        # stays sane if durations were edited while the timer was paused.
        remaining = max(0.0, min(self._paused_remaining_ms, new_duration))
        self.phase = phase
        self._phase_duration_ms = new_duration
        self._phase_start_ms = now_ms - (new_duration - remaining)
        self._paused_phase = None
        self._paused_remaining_ms = 0.0
        return None

    def pause(self, now_ms: float) -> str | None:
        """Pause the running phase, preserving time remaining.

        Returns ``None`` (no state-change signal).
        """
        if not self.is_running:
            return None
        now_ms = float(now_ms)
        self._paused_phase = self.phase
        self._paused_remaining_ms = self.remaining(now_ms)
        self.phase = PHASE_PAUSED
        return None

    def reset(self, now_ms: float) -> str | None:
        """Stop the timer and clear session state. Returns ``None``."""
        self.phase = PHASE_STOPPED
        self.sessions = 0
        self._phase_start_ms = 0.0
        self._phase_duration_ms = 0.0
        self._paused_phase = None
        self._paused_remaining_ms = 0.0
        self._last_ms = float(now_ms)
        # Restore configured defaults: one-off start() flags must not stick.
        self.work_min = self._default_work_min
        self.short_break_min = self._default_short_break_min
        self.long_break_min = self._default_long_break_min
        self.long_break_every = self._default_long_break_every
        return None

    def skip(self, now_ms: float) -> str | None:
        """End the current phase early and move to the next one.

        Skipped work is not counted as a completed session.
        """
        now_ms = float(now_ms)
        if self.phase == PHASE_WORK:
            return self._start_break(now_ms)
        if self.phase in (PHASE_SHORT_BREAK, PHASE_LONG_BREAK):
            return self._start_work(now_ms)
        return None

    def tick(self, now_ms: float) -> str | None:
        """Advance by wall-clock time; return a state-change signal or None.

        At most one phase transition happens per call, so a large
        ``now_ms`` jump (suspend/resume) can never cascade through multiple
        cycles. Backward clock steps are anchored without transitioning.
        """
        now_ms = float(now_ms)
        if now_ms < self._last_ms:
            logger.debug(
                "Pomodoro clock jumped backward (%s -> %s); anchoring",
                self._last_ms,
                now_ms,
            )
        self._last_ms = now_ms
        if not self.is_running:
            return None
        if self.remaining(now_ms) > 0.0:
            return None
        if self.phase == PHASE_WORK:
            self.sessions += 1
            return self._start_break(now_ms)
        return self._start_work(now_ms)

    # ------------------------------------------------------------------- logic
    def _duration_ms(self, phase: str) -> float:
        return {
            PHASE_WORK: self.work_min,
            PHASE_SHORT_BREAK: self.short_break_min,
            PHASE_LONG_BREAK: self.long_break_min,
        }[phase] * 60_000.0

    def _start_phase(self, phase: str, now_ms: float) -> str | None:
        self.phase = phase
        self._phase_start_ms = now_ms
        self._phase_duration_ms = self._duration_ms(phase)
        return SIGNAL_RESTING if phase != PHASE_WORK else SIGNAL_WORKING

    def _start_break(self, now_ms: float) -> str | None:
        if (
            self.long_break_every > 0
            and self.sessions > 0
            and self.sessions % self.long_break_every == 0
        ):
            return self._start_phase(PHASE_LONG_BREAK, now_ms)
        return self._start_phase(PHASE_SHORT_BREAK, now_ms)

    def _start_work(self, now_ms: float) -> str | None:
        return self._start_phase(PHASE_WORK, now_ms)


# ------------------------------------------------------------------ badge helper

_PHASE_LABELS = {
    PHASE_WORK: "work",
    PHASE_SHORT_BREAK: "short break",
    PHASE_LONG_BREAK: "long break",
    PHASE_PAUSED: "paused",
}


def format_badge(engine: PomodoroEngine, now_ms: float) -> str | None:
    """Render the Pomodoro countdown pill text.

    Returns ``MM:SS`` (with an ``II `` pause mark when paused) or ``None``
    when the timer is stopped. Seconds are rounded half up.
    """
    if engine.phase == PHASE_STOPPED:
        return None
    total_seconds = int(engine.remaining(now_ms) / 1000.0 + 0.5)
    minutes, seconds = divmod(total_seconds, 60)
    text = f"{minutes:02d}:{seconds:02d}"
    if engine.phase == PHASE_PAUSED:
        return f"II {text}"
    return text
