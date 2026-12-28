"""Headless unit tests for ``desklet_pet.features.pomodoro`` (pure stdlib)."""

import unittest

from desklet_pet.features.pomodoro import (
    DEFAULT_LONG_BREAK_EVERY,
    DEFAULT_LONG_BREAK_MIN,
    DEFAULT_SHORT_BREAK_MIN,
    DEFAULT_WORK_MIN,
    PHASE_LONG_BREAK,
    PHASE_PAUSED,
    PHASE_SHORT_BREAK,
    PHASE_STOPPED,
    PHASE_WORK,
    PomodoroEngine,
    SIGNAL_RESTING,
    SIGNAL_WORKING,
    format_badge,
)


class TestPomodoro(unittest.TestCase):
    def setUp(self):
        self.engine = PomodoroEngine(
            0.0,
            work_min=0.1,          # 6 seconds
            short_break_min=0.05,  # 3 seconds
            long_break_min=0.1,    # 6 seconds
            long_break_every=2,
        )

    # ------------------------------------------------------------------ basics
    def test_starts_stopped(self):
        self.assertEqual(self.engine.phase, "stopped")
        self.assertEqual(self.engine.sessions, 0)
        self.assertEqual(self.engine.remaining(0.0), 0.0)
        self.assertIsNone(self.engine.tick(0.0))

    def test_start_and_run_full_cycle(self):
        self.assertEqual(self.engine.start(0.0), "working")
        self.assertEqual(self.engine.phase, PHASE_WORK)
        self.assertEqual(self.engine.sessions, 0)
        self.assertAlmostEqual(self.engine.remaining(0.0), 6000.0)

        # Mid-phase: no change signal.
        self.assertIsNone(self.engine.tick(1000.0))
        self.assertEqual(self.engine.phase, PHASE_WORK)
        self.assertAlmostEqual(self.engine.remaining(1000.0), 5000.0)

        # Work ends -> short break (session 1, not yet a long break).
        self.assertEqual(self.engine.tick(6000.0), "resting")
        self.assertEqual(self.engine.phase, PHASE_SHORT_BREAK)
        self.assertEqual(self.engine.sessions, 1)

        # Break ends -> work again.
        self.assertEqual(self.engine.tick(9000.0), "working")
        self.assertEqual(self.engine.phase, PHASE_WORK)
        self.assertEqual(self.engine.sessions, 1)

        # Second work session ends -> long break (every 2 sessions).
        self.assertEqual(self.engine.tick(15000.0), "resting")
        self.assertEqual(self.engine.phase, PHASE_LONG_BREAK)
        self.assertEqual(self.engine.sessions, 2)

        # Long break ends -> back to work.
        self.assertEqual(self.engine.tick(21000.0), "working")

    def test_start_while_running_is_noop(self):
        self.engine.start(0.0)
        self.assertIsNone(self.engine.start(100.0))
        self.assertEqual(self.engine.phase, PHASE_WORK)

    def test_tick_after_stop_is_none(self):
        self.engine.start(0.0)
        self.engine.reset(1000.0)
        self.assertEqual(self.engine.phase, PHASE_STOPPED)
        self.assertEqual(self.engine.sessions, 0)
        self.assertIsNone(self.engine.tick(5000.0))

    def test_skip_advances_phases_without_counting_sessions(self):
        self.engine.start(0.0)
        self.assertEqual(self.engine.skip(100.0), "resting")
        self.assertEqual(self.engine.phase, PHASE_SHORT_BREAK)
        self.assertEqual(self.engine.sessions, 0)
        self.assertEqual(self.engine.skip(200.0), "working")
        self.assertEqual(self.engine.phase, PHASE_WORK)
        self.assertEqual(self.engine.sessions, 0)
        # Skipping outside a phase is a no-op.
        self.engine.reset(300.0)
        self.assertIsNone(self.engine.skip(400.0))

    # ------------------------------------------------------------------ pause / resume
    def test_pause_preserves_remaining(self):
        self.engine.start(0.0)
        self.engine.pause(3000.0)  # halfway through work
        self.assertEqual(self.engine.phase, "paused")
        self.assertAlmostEqual(self.engine.remaining(100000.0), 3000.0)
        # Paused: time does not elapse.
        self.assertIsNone(self.engine.tick(100000.0))
        self.assertEqual(self.engine.phase, "paused")

        self.engine.resume(100000.0)
        self.assertEqual(self.engine.phase, PHASE_WORK)
        # 3 seconds remain; they now run from the resume point.
        self.assertAlmostEqual(self.engine.remaining(102000.0), 1000.0)
        self.assertEqual(self.engine.tick(103000.0), "resting")

    def test_pause_when_not_running_is_noop(self):
        self.assertIsNone(self.engine.pause(0.0))
        self.engine.start(0.0)
        self.engine.pause(1000.0)
        self.assertIsNone(self.engine.pause(2000.0))

    def test_resume_when_not_paused_is_noop(self):
        self.assertIsNone(self.engine.resume(0.0))

    # ------------------------------------------------------------------ clock jumps
    def test_large_forward_jump_transitions_once(self):
        self.engine.start(0.0)
        # 10 hours later: work ends exactly once -> short break, no cascade.
        self.assertEqual(self.engine.tick(10_000_000.0), "resting")
        self.assertEqual(self.engine.phase, PHASE_SHORT_BREAK)
        self.assertEqual(self.engine.sessions, 1)
        # Break just started: another tick changes nothing.
        self.assertIsNone(self.engine.tick(10_000_001.0))

    def test_backward_clock_jump_is_anchored(self):
        self.engine.start(0.0)
        self.engine.tick(3000.0)
        result = self.engine.tick(100.0)  # clock went backward
        self.assertIsNone(result)
        self.assertEqual(self.engine.phase, PHASE_WORK)

    def test_remaining_clamps_at_zero(self):
        self.engine.start(0.0)
        self.assertEqual(self.engine.remaining(10_000_000.0), 0.0)

    # ------------------------------------------------------------------ reset
    def test_reset_restores_default_durations(self):
        # Engine built with module defaults; one-off start() flags must not
        # stick across a bare reset().
        engine = PomodoroEngine(0.0)
        self.assertEqual(engine.start(0.0, work_min=1.0, short_break_min=1.0), "working")
        self.assertEqual(engine.work_min, 1.0)
        self.assertEqual(engine.short_break_min, 1.0)

        engine.reset(1000.0)
        self.assertEqual(engine.phase, PHASE_STOPPED)
        self.assertEqual(engine.sessions, 0)
        # Defaults restored.
        self.assertEqual(engine.work_min, DEFAULT_WORK_MIN)
        self.assertEqual(engine.short_break_min, DEFAULT_SHORT_BREAK_MIN)
        self.assertEqual(engine.long_break_min, DEFAULT_LONG_BREAK_MIN)
        self.assertEqual(engine.long_break_every, DEFAULT_LONG_BREAK_EVERY)

    def test_work_to_short_break_transition_leaves_full_break(self):
        engine = PomodoroEngine(
            0.0,
            work_min=1.0,
            short_break_min=1.0,
            long_break_min=1.0,
            long_break_every=0,
        )
        self.assertEqual(engine.start(0.0), SIGNAL_WORKING)
        self.assertEqual(engine.phase, PHASE_WORK)
        self.assertAlmostEqual(engine.remaining(0.0), 60_000.0)

        # Work expires exactly at 60 seconds -> short break starts.
        self.assertEqual(engine.tick(60_000.0), SIGNAL_RESTING)
        self.assertEqual(engine.phase, PHASE_SHORT_BREAK)
        # A fresh break: a full minute remains (not ~1s of leftover math).
        self.assertEqual(engine.remaining(60_000.0), 60_000.0)

    # ------------------------------------------------------------------ format_badge
    def test_format_badge_stopped_returns_none(self):
        self.assertIsNone(format_badge(self.engine, 0.0))

    def test_format_badge_mmss(self):
        self.engine.start(0.0)
        self.assertEqual(format_badge(self.engine, 0.0), "00:06")
        self.assertEqual(format_badge(self.engine, 3000.0), "00:03")

    def test_format_badge_minutes_and_seconds(self):
        engine = PomodoroEngine(0.0, work_min=25.0)
        engine.start(0.0)
        self.assertEqual(format_badge(engine, 61000.0), "23:59")

    def test_format_badge_rounds_half_up(self):
        engine = PomodoroEngine(0.0, work_min=1.0)
        engine.start(0.0)
        # 500 ms remaining -> 0.5 s -> rounds up to 1 second -> 00:01
        self.assertEqual(format_badge(engine, 59500.0), "00:01")
        # 499 ms remaining -> 0.499 s -> rounds down -> 00:00
        self.assertEqual(format_badge(engine, 59501.0), "00:00")

    def test_format_badge_zero_is_00_00(self):
        self.engine.start(0.0)
        self.engine.tick(6000.0)  # work expires -> short break (3 s)
        # Short break fully elapsed but not yet ticked: shows 00:00.
        self.assertEqual(format_badge(self.engine, 9000.0), "00:00")
        self.engine.tick(9000.0)  # short break expires -> work (6 s)
        self.assertEqual(format_badge(self.engine, 9000.0), "00:06")

    def test_format_badge_paused_mark(self):
        self.engine.start(0.0)
        self.engine.pause(3000.0)
        self.assertEqual(format_badge(self.engine, 3000.0), "II 00:03")
        # Paused: remaining does not keep changing.
        self.assertEqual(format_badge(self.engine, 100000.0), "II 00:03")


if __name__ == "__main__":
    unittest.main()
