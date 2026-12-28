"""Wellness tracking (M5): pure stdlib, wall-clock epoch ms.

Manual check-ins for ``water``, ``eyes`` (20-20-20) and ``stretch``/posture
with per-category streak tracking, time-based score decay and a bounded
wellness score. All time is injected through ``now_ms`` (wall-clock
``time.time() * 1000.0``), so this module is headless-testable with a mocked
clock. It imports no GTK / GDK / GLib.

Checking in also acks the matching reminder -- that coordination is owned by
the shell (``wellness.check_in`` then ``reminders.ack``) so reminder timers
and wellness check-ins never drift apart.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

CATEGORIES = ("water", "eyes", "stretch")

DEFAULT_SCORE = 50.0
SCORE_MIN = 0.0
SCORE_MAX = 100.0
CHECKIN_POINTS = 10.0        # points added per manual check-in
DECAY_INTERVAL_MS = 60.0 * 60.0 * 1000.0  # decay step: every 1 hour
DECAY_POINTS = 5.0           # points lost per decay step without activity
STREAK_WINDOW_MS = 24.0 * 60.0 * 60.0 * 1000.0  # streak keeps ticking within 24h
MAX_JUMP_MS = 30.0 * 60.0 * 1000.0  # clock jump beyond this = suspend/resume


class WellnessTracker:
    """Bounded wellness score with per-category streaks and time decay."""

    def __init__(
        self,
        now_ms: float,
        categories: tuple[str, ...] = CATEGORIES,
        score: float = DEFAULT_SCORE,
    ) -> None:
        self._categories = tuple(categories)
        self._streaks: dict[str, int] = {name: 0 for name in self._categories}
        self._last_checkin: dict[str, float | None] = {
            name: None for name in self._categories
        }
        self._score = min(SCORE_MAX, max(SCORE_MIN, float(score)))
        self._last_decay_ms = float(now_ms)
        self._last_ms = float(now_ms)

    # ------------------------------------------------------------------ info
    @property
    def score(self) -> float:
        return self._score

    def streak(self, name: str) -> int:
        return int(self._streaks.get(name, 0))

    def streaks(self) -> dict[str, int]:
        return dict(self._streaks)

    def last_checkin(self, name: str) -> float | None:
        return self._last_checkin.get(name)

    def status(self) -> dict[str, object]:
        return {
            "score": self._score,
            "streaks": dict(self._streaks),
            "last_checkin": dict(self._last_checkin),
        }

    # ------------------------------------------------------------------ API
    def check_in(self, name: str, now_ms: float) -> bool:
        """Manually check in for *category*; return False for unknown names.

        Increments the category streak (resetting to 1 when the previous
        check-in is older than the streak window), raises the score, and
        anchors the decay clock.
        """
        if name not in self._streaks:
            return False
        now_ms = float(now_ms)
        if now_ms - self._last_ms > MAX_JUMP_MS:
            # Suspend/resume: anchor the decay clock instead of decaying the
            # gap; the clock is unreliable across suspend.
            self._last_decay_ms = now_ms
        self._last_ms = now_ms

        last = self._last_checkin[name]
        if last is not None and now_ms - last < STREAK_WINDOW_MS:
            self._streaks[name] += 1
        else:
            self._streaks[name] = 1
        self._last_checkin[name] = now_ms
        self._score = min(SCORE_MAX, self._score + CHECKIN_POINTS)
        logger.debug("Wellness: check-in %r -> score=%.0f streak=%d", name, self._score, self._streaks[name])
        return True

    def decay(self, now_ms: float) -> float:
        """Apply time-based decay up to *now_ms*; return the current score.

        Loses ``DECAY_POINTS`` per ``DECAY_INTERVAL_MS`` without activity.
        Large forward jumps (suspend/resume) anchor the clock instead of
        draining the score; backward jumps are anchored too.
        """
        now_ms = float(now_ms)
        if now_ms < self._last_ms:
            # Backward clock step: anchor so we never drain negative time.
            logger.debug(
                "Wellness clock jumped backward (%s -> %s); anchoring",
                self._last_ms,
                now_ms,
            )
        self._last_ms = now_ms

        intervals = int((now_ms - self._last_decay_ms) // DECAY_INTERVAL_MS)
        if intervals > 0:
            self._score = max(SCORE_MIN, self._score - intervals * DECAY_POINTS)
            self._last_decay_ms += intervals * DECAY_INTERVAL_MS
            logger.debug("Wellness: decay %d step(s) -> score=%.0f", intervals, self._score)
        return self._score

    # --------------------------------------------------------------- persistence
    def state(self) -> dict[str, object]:
        """JSON-serialisable snapshot (schema_version added by FeatureStore)."""
        return {
            "score": self._score,
            "streaks": self._streaks,
            "last_checkin": self._last_checkin,
            "last_decay_ms": self._last_decay_ms,
        }

    def load_state(self, data: dict[str, object], now_ms: float) -> None:
        """Load previously saved state; *now_ms* anchors the clocks."""
        now_ms = float(now_ms)
        if not isinstance(data, dict):
            self._last_ms = now_ms
            self._last_decay_ms = now_ms
            return
        try:
            self._score = min(
                SCORE_MAX,
                max(SCORE_MIN, float(data.get("score", DEFAULT_SCORE))),
            )
        except (TypeError, ValueError):
            self._score = DEFAULT_SCORE
        streaks = data.get("streaks")
        if isinstance(streaks, dict):
            for name in self._categories:
                try:
                    self._streaks[name] = int(streaks.get(name, 0))
                except (TypeError, ValueError):
                    self._streaks[name] = 0
        checkins = data.get("last_checkin")
        if isinstance(checkins, dict):
            for name in self._categories:
                try:
                    value = checkins.get(name)
                    self._last_checkin[name] = None if value is None else float(value)
                except (TypeError, ValueError):
                    self._last_checkin[name] = None
        try:
            self._last_decay_ms = float(data.get("last_decay_ms", now_ms))
        except (TypeError, ValueError):
            self._last_decay_ms = now_ms
        self._last_ms = now_ms
