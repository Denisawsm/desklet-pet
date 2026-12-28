"""Headless unit tests for ``desklet_pet.features.wellness`` (pure stdlib)."""

import unittest

from desklet_pet.features.wellness import DEFAULT_SCORE, WellnessTracker

NOW = 1_700_000_000_000.0  # epoch-ms scale "now"


class TestWellness(unittest.TestCase):
    def setUp(self):
        self.tracker = WellnessTracker(NOW)

    # ------------------------------------------------------------- check-ins
    def test_check_in_raises_score_and_streak(self):
        self.assertTrue(self.tracker.check_in("water", NOW))
        self.assertEqual(self.tracker.streak("water"), 1)
        self.assertEqual(self.tracker.score, DEFAULT_SCORE + 10.0)

    def test_repeated_checkin_increments_streak(self):
        self.tracker.check_in("water", NOW)
        self.tracker.check_in("water", NOW + 1000.0)
        self.assertEqual(self.tracker.streak("water"), 2)

    def test_checkin_outside_streak_window_resets_streak(self):
        self.tracker.check_in("water", NOW)
        self.tracker.check_in("water", NOW + 25 * 60 * 60 * 1000.0)  # > 24h later
        self.assertEqual(self.tracker.streak("water"), 1)

    def test_unknown_category_rejected(self):
        self.assertFalse(self.tracker.check_in("nope", NOW))
        self.assertEqual(self.tracker.score, DEFAULT_SCORE)
        self.assertEqual(self.tracker.streak("water"), 0)

    def test_score_capped_at_100(self):
        tracker = WellnessTracker(NOW, score=99.0)
        tracker.check_in("water", NOW)
        self.assertEqual(tracker.score, 100.0)

    # --------------------------------------------------------------- decay
    def test_decay_lowers_score(self):
        tracker = WellnessTracker(NOW, score=50.0)
        tracker.decay(NOW + 2 * 60 * 60 * 1000.0 + 1.0)  # two decay intervals
        self.assertEqual(tracker.score, 40.0)

    def test_score_bounded_at_zero(self):
        tracker = WellnessTracker(NOW, score=3.0)
        tracker.decay(NOW + 72 * 60 * 60 * 1000.0)  # far more than needed
        self.assertEqual(tracker.score, 0.0)

    def test_big_time_jump_decays_normally(self):
        # A long absence decays the score (bounded at zero); the MAX_JUMP
        # suspend guard applies to check-in streaks, not to decay.
        tracker = WellnessTracker(NOW, score=50.0)
        tracker.decay(NOW + 48 * 60 * 60 * 1000.0)
        self.assertEqual(tracker.score, 0.0)
        # Check-ins still work after the jump, starting a fresh streak.
        self.assertTrue(
            tracker.check_in("water", NOW + 48 * 60 * 60 * 1000.0)
        )
        self.assertEqual(tracker.streak("water"), 1)

    def test_backward_clock_jump_is_anchored(self):
        tracker = WellnessTracker(NOW, score=50.0)
        tracker.decay(NOW + 1000.0)
        result = tracker.decay(NOW + 500.0)  # clock went backward
        self.assertEqual(result, 50.0)

    # ------------------------------------------------------------ persistence
    def test_state_round_trip(self):
        self.tracker.check_in("eyes", NOW)
        self.tracker.check_in("eyes", NOW + 1000.0)
        state = self.tracker.state()
        self.assertEqual(state["streaks"]["eyes"], 2)

        restored = WellnessTracker(0.0)
        restored.load_state(state, NOW + 1_000_000.0)
        self.assertEqual(restored.streak("eyes"), 2)
        self.assertEqual(restored.score, self.tracker.score)


if __name__ == "__main__":
    unittest.main()
