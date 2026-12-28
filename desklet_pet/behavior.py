"""Pure-stdlib behavior engine for desklet_pet.

Autonomous state machine driven by an injected wall-clock clock (``now_ms`` in
milliseconds), so it is headless-testable with plain ``unittest`` and a mocked
clock. No GTK / GDK / GLib imports.

State priority (highest first)::

    1. FORCED SLEEP  (``set_sleep``, e.g. hypridle sleep/wake hooks)
    2. MANUAL OVERRIDE (``set_override``; ``None`` resumes autonomy)
    3. USER ACTION     (``on_pet`` one-shot ``happy`` reaction + cooldown)
    4. AUTONOMOUS      (``tick``: idle, occasional ``resting`` break nap,
                        inactivity -> ``sleep``)

- Forced sleep pins the fox to ``sleep``; petting is ignored while the screen
  is locked. ``set_sleep(False)`` (wake) restores the prior mode (an active
  override or ``idle``) and also wakes autonomous (time-of-day) sleep.
- ``on_pet`` wakes autonomous sleep with ``happy`` but is ignored during forced
  sleep; a cooldown stops rapid clicks from restarting the hop mid-animation.
- ``tick`` returns a state name only when the effective state should change, so
  the shell redraws only on change. Large forward jumps (suspend/resume) and
  backward clock steps are handled without per-millisecond iteration.
"""

from __future__ import annotations

import logging
import random

logger = logging.getLogger(__name__)

DEFAULT_PET_COOLDOWN_MS = 1000.0
DEFAULT_SLEEP_AFTER_MS = 60_000.0
DEFAULT_RESTING_INTERVAL_MS = (20_000.0, 60_000.0)
DEFAULT_RESTING_DURATION_MS = (3_000.0, 8_000.0)
DEFAULT_HAPPY_MS = 1000.0


class BehaviorEngine:
    """Autonomous behavior state machine with an injected clock.

    Parameters
    ----------
    now_ms:
        Current wall-clock time in milliseconds (injected; mocked in tests).
    manifest:
        Sprite manifest dict; used for the ``happy`` reaction length and the
        set of valid override states. Missing/invalid entries fall back to
        defaults.
    sleep_enabled:
        Whether inactivity may autonomously drive the fox to ``sleep``.
    sleep_after_ms:
        Inactivity (ms) after which the fox autonomously goes to ``sleep``.
    pet_cooldown_ms:
        Cooldown (ms) between ``on_pet`` ``happy`` reactions.
    resting_interval_ms:
        (min, max) ms between the starts of ``resting`` break naps.
    resting_duration_ms:
        (min, max) ms a ``resting`` break nap lasts.
    seed:
        Seed for the resting-schedule RNG (deterministic when given).
    """

    def __init__(
        self,
        now_ms: float,
        *,
        manifest: dict | None = None,
        sleep_enabled: bool = True,
        sleep_after_ms: float = DEFAULT_SLEEP_AFTER_MS,
        pet_cooldown_ms: float = DEFAULT_PET_COOLDOWN_MS,
        resting_interval_ms: tuple[float, float] = DEFAULT_RESTING_INTERVAL_MS,
        resting_duration_ms: tuple[float, float] = DEFAULT_RESTING_DURATION_MS,
        seed: int | None = None,
    ) -> None:
        self._rng = random.Random(seed)
        self._sleep_enabled = bool(sleep_enabled)
        self._sleep_after_ms = float(sleep_after_ms)
        self._pet_cooldown_ms = float(pet_cooldown_ms)
        self._resting_interval_ms = (
            float(resting_interval_ms[0]),
            float(resting_interval_ms[1]),
        )
        self._resting_duration_ms = (
            float(resting_duration_ms[0]),
            float(resting_duration_ms[1]),
        )
        states = (manifest or {}).get("states", {}) or {}
        self._valid_states: set[str] = set(states.keys())
        self._happy_ms = self._happy_duration_ms(manifest)

        # Forced sleep (hypridle hooks). While set, nothing else matters.
        self._sleep_forced = False
        # Mode to restore on wake: None => "auto" => resume at "idle",
        # otherwise an override state name pinned before sleep.
        self._sleep_wake_restore: str | None = None

        # Manual override (CLI / future M4 hooks); None == autonomous.
        self._override: str | None = None

        # One-shot user action: a ``happy`` reaction plays until _happy_until.
        self._pet_cooldown_until = float("-inf")
        self._happy_until = float("-inf")

        # Autonomous break nap.
        self._resting_until: float | None = None
        self._next_resting_at: float | None = None

        self._current = "idle"
        self._last_ms = float(now_ms)
        self._last_activity_ms = float(now_ms)
        self._schedule_resting(now_ms)

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _happy_duration_ms(manifest: dict | None) -> float:
        """Total length of the ``happy`` animation, from the manifest."""
        try:
            happy = ((manifest or {}).get("states", {}) or {}).get("happy") or {}
            durations = happy.get("durations")
            if durations:
                return float(sum(durations))
            fps = happy.get("fps")
            frames = int(happy.get("frames", 1))
            if fps:
                return frames * (1000.0 / float(fps))
        except (TypeError, ValueError):
            logger.warning("Invalid happy timing in manifest; using default")
        return DEFAULT_HAPPY_MS

    def _schedule_resting(self, now_ms: float) -> None:
        lo, hi = self._resting_interval_ms
        self._next_resting_at = now_ms + self._rng.uniform(lo, hi)

    # ------------------------------------------------------------------ API
    @property
    def current_state(self) -> str:
        """Last effective state produced by this engine."""
        return self._current

    @property
    def sleep_forced(self) -> bool:
        """True while hypridle has forced the fox to sleep (screen locked).

        While set, nothing else matters: Pomodoro transitions must not wake
        a locked screen.
        """
        return self._sleep_forced

    def set_sleep(self, active: bool, now_ms: float) -> str | None:
        """Force sleep on/off (hypridle sleep/wake hooks).

        Returns the state to switch to, or ``None`` when nothing changes.
        """
        now_ms = float(now_ms)
        active = bool(active)
        if active:
            if not self._sleep_forced:
                self._sleep_forced = True
                self._sleep_wake_restore = (
                    self._override if self._override is not None else None
                )
            desired = "sleep"
        elif self._sleep_forced:
            self._sleep_forced = False
            self._last_activity_ms = now_ms
            restore = self._sleep_wake_restore
            self._sleep_wake_restore = None
            desired = restore if restore is not None else "idle"
        elif self._current == "sleep":
            # Waking autonomous (time-of-day) sleep.
            self._current = "idle"
            self._last_activity_ms = now_ms
            return "idle"
        else:
            return None

        if desired != self._current:
            self._current = desired
            return desired
        return None

    def set_override(self, state: str | None, now_ms: float) -> str | None:
        """Pin a manual state (``working``, ``resting``, ...); ``None`` resumes
        autonomy. Returns the state to switch to, or ``None`` on no change.

        While forced sleep is active the change is recorded but masked until
        wake restores the prior mode.
        """
        now_ms = float(now_ms)
        if state is None:
            if self._override is None:
                return None
            self._override = None
        else:
            state = str(state)
            if self._valid_states and state not in self._valid_states:
                logger.warning("Behavior: unknown override state %r", state)
                return None
            self._override = state

        if self._sleep_forced:
            return None
        desired = state if state is not None else "idle"
        if desired != self._current:
            self._current = desired
            return desired
        return None

    def on_pet(self, now_ms: float) -> str | None:
        """Left-click reaction: one-shot ``happy`` with a cooldown.

        Returns ``"happy"`` when a reaction starts, ``None`` when ignored
        (cooldown, or forced sleep). Wakes autonomous sleep.
        """
        now_ms = float(now_ms)
        if self._sleep_forced:
            # Screen locked: the fox sleeps through pets.
            return None
        if now_ms < self._pet_cooldown_until:
            return None
        self._pet_cooldown_until = now_ms + self._pet_cooldown_ms
        self._last_activity_ms = now_ms
        self._happy_until = now_ms + self._happy_ms
        self._current = "happy"
        return "happy"

    def tick(self, now_ms: float) -> str | None:
        """Advance timers and return the next state, or ``None`` unchanged.

        Returns a state name only when the effective state should change, so
        the shell can redraw only on change. Large forward jumps
        (suspend/resume) and backward clock steps are handled gracefully.
        """
        now_ms = float(now_ms)
        if now_ms < self._last_ms:
            logger.debug(
                "Behavior clock jumped backward (%s -> %s); anchoring",
                self._last_ms,
                now_ms,
            )
        self._last_ms = now_ms

        desired = self._desired(now_ms)
        if desired != self._current:
            self._current = desired
            return desired
        return None

    # ------------------------------------------------------------------- logic
    def _desired(self, now_ms: float) -> str:
        if self._sleep_forced:
            return "sleep"
        if self._override is not None:
            return self._override
        if now_ms < self._happy_until:
            return "happy"

        # Autonomous: finish a break nap, then maybe start one.
        if self._resting_until is not None:
            if now_ms >= self._resting_until:
                self._resting_until = None
            else:
                return "resting"
        if self._next_resting_at is None:
            self._schedule_resting(now_ms)
        elif now_ms >= self._next_resting_at:
            lo, hi = self._resting_duration_ms
            self._resting_until = now_ms + self._rng.uniform(lo, hi)
            self._next_resting_at = None
            return "resting"

        # Inactivity sleep (time-of-day mood) beats plain idle.
        if (
            self._sleep_enabled
            and now_ms - self._last_activity_ms > self._sleep_after_ms
        ):
            return "sleep"
        return "idle"
