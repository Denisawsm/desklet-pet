"""Headless unit tests for ``desklet_pet.features.reminders`` (pure stdlib).

The scheduler treats a single gap larger than ``MAX_JUMP_MS`` (30 min) as
suspend/resume and reschedules rather than firing a backlog, so tests anchor
the clock with small steps before jumping ahead.
"""

import unittest

from desklet_pet.features.reminders import ReminderScheduler

INTERVALS = {"water": 30.0, "eyes": 20.0, "stretch": 60.0}  # minutes


class TestReminders(unittest.TestCase):
    def setUp(self):
        self.sched = ReminderScheduler(0.0, INTERVALS)
        self.sched.tick(500.0)  # anchor the clock so small jumps stay sane

    def _tick(self, ms: float) -> list[str]:
        return self.sched.tick(ms)

    # ------------------------------------------------------------------ firing
    def test_fires_after_interval(self):
        self.assertEqual(self._tick(1000.0), [])
        # 21 minutes: eyes (20 min) is due, water (30 min) is not.
        due = self._tick(21 * 60_000.0)
        self.assertEqual(due, ["eyes"])
        # Eyes rescheduled to now + 20 min.
        self.assertEqual(
            self.sched.next_due("eyes"), 21 * 60_000.0 + 20 * 60_000.0
        )

    def test_no_fire_before_due(self):
        self.assertEqual(self._tick(19 * 60_000.0 - 1), [])
        self.assertEqual(self._tick(19 * 60_000.0), [])

    def test_reminders_due_at_their_intervals(self):
        # Advance in steps smaller than the suspend threshold.
        self.assertEqual(self._tick(20 * 60_000.0), ["eyes"])
        self.assertEqual(self._tick(30 * 60_000.0), ["water"])
        self.assertEqual(self._tick(40 * 60_000.0), ["eyes"])
        # Eyes (20+20+20), stretch (60) and water (30+30) share the boundary.
        self.assertEqual(
            sorted(self._tick(60 * 60_000.0)), ["eyes", "stretch", "water"]
        )

    # ------------------------------------------------------------------ ack / snooze
    def test_ack_reschedules(self):
        self._tick(31 * 60_000.0)  # > 30 min gap: suspend jump, all rescheduled
        # eyes (20 min) is due at 51 min, water (ack'd) at 61 min.
        self.assertTrue(self.sched.ack("water", 31 * 60_000.0))
        self.assertEqual(
            self.sched.next_due("water"), 31 * 60_000.0 + 30 * 60_000.0
        )
        self.assertEqual(self._tick(60 * 60_000.0), ["eyes"])
        self.assertEqual(self._tick(61 * 60_000.0), ["water"])

    def test_snooze_reschedules(self):
        self._tick(21 * 60_000.0)  # eyes due
        self.assertTrue(self.sched.snooze("eyes", 21 * 60_000.0, 5.0))
        self.assertEqual(
            self.sched.next_due("eyes"), 21 * 60_000.0 + 5 * 60_000.0
        )
        self.assertEqual(self._tick(25 * 60_000.0), [])
        self.assertEqual(self._tick(26 * 60_000.0), ["eyes"])

    def test_unknown_reminder_noop(self):
        self.assertFalse(self.sched.ack("nope", 0.0))
        self.assertFalse(self.sched.snooze("nope", 0.0))
        self.assertIsNone(self.sched.next_due("nope"))

    # ------------------------------------------------------------------ quiet (sleeping / paused)
    def test_quiet_suppresses_firing(self):
        self.sched.set_quiet(True, 500.0)
        # Eyes (20 min) and water (30 min) come due while quiet: suppressed.
        self.assertEqual(self._tick(29 * 60_000.0), [])
        self.sched.set_quiet(False, 29 * 60_000.0)
        # Both still due after quiet ends: fire immediately on wake.
        self.assertEqual(sorted(self._tick(31 * 60_000.0)), ["eyes", "water"])

    # ------------------------------------------------------------------ large jump
    def test_large_jump_reschedules_without_storm(self):
        self._tick(2 * 60 * 60_000.0)  # 2-hour suspend: nothing fires
        # All due times rescheduled to now + interval.
        for name in self.sched.names():
            self.assertGreater(
                self.sched.next_due(name), 2 * 60 * 60_000.0
            )
        # Normal intervals resume after the jump (small steps).
        self.assertEqual(
            self._tick(2 * 60 * 60_000.0 + 20 * 60_000.0), ["eyes"]
        )
        self.assertEqual(self._tick(2 * 60 * 60_000.0 + 29 * 60_000.0), [])
        self.assertEqual(
            self._tick(2 * 60 * 60_000.0 + 31 * 60_000.0), ["water"]
        )

    def test_state_round_trip(self):
        self._tick(61 * 60_000.0)  # jump past all intervals: reschedule, no storm
        self.assertEqual(self._tick(61 * 60_000.0 + 1000.0), [])
        state = self.sched.state()
        self.assertEqual(state["schema_version"], 1)
        self.assertEqual(set(state["next_due"]), set(INTERVALS))

        new_sched = ReminderScheduler(0.0, INTERVALS)
        new_sched.load_state(state, 100_000_000.0)
        # All due times were in the past relative to the new clock:
        # rescheduled, not fired immediately.
        for name in new_sched.names():
            self.assertGreater(new_sched.next_due(name), 100_000_000.0)

    def test_load_state_reschedules_boot_relative_due_times(self):
        # Saved due times from a boot-relative (monotonic) clock are in the
        # deep past relative to the current epoch-ms clock: reset each to
        # now + interval instead of firing them immediately.
        now_ms = 1_700_000_000_000.0  # epoch-ms scale "now"
        state = {
            "schema_version": 1,
            "next_due": {"water": 500.0, "eyes": 1500.0, "stretch": 2500.0},
        }
        self.sched.load_state(state, now_ms)
        for name in self.sched.names():
            self.assertEqual(
                self.sched.next_due(name), now_ms + self.sched.interval_ms(name)
            )


if __name__ == "__main__":
    unittest.main()
