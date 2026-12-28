"""Headless unit tests for ``desklet_pet.animator`` (pure stdlib, no GTK)."""

import unittest

from desklet_pet.animator import Animator


def _manifest():
    return {
        "base_size": [32, 32],
        "scale": 3,
        "states": {
            "idle": {
                "frames": 6,
                "durations": [200, 200, 200, 200, 200, 200],
                "loop": True,
                "next": "idle",
            },
            "sleep": {
                "frames": 4,
                "durations": [400, 400, 400, 400],
                "loop": True,
                "next": "sleep",
            },
            "happy": {
                "frames": 6,
                "durations": [120] * 6,
                "loop": False,
                "next": "idle",
            },
            "working": {
                "frames": 4,
                "fps": 10,
                "loop": True,
                "next": "working",
            },
            "resting": {
                "frames": 4,
                "durations": [300, 300, 300, 300],
                "loop": True,
                "next": "resting",
            },
        },
    }


class TestAnimator(unittest.TestCase):
    def setUp(self):
        self.animator = Animator(_manifest())

    def test_set_state_same_is_noop(self):
        self.assertTrue(self.animator.set_state("idle", 0))
        self.assertEqual(self.animator.current_state, "idle")
        self.assertEqual(self.animator.current_frame, 0)
        self.assertFalse(self.animator.set_state("idle", 100))
        self.assertEqual(self.animator.current_frame, 0)

    def test_unknown_state_rejected(self):
        self.assertFalse(self.animator.set_state("nope", 0))
        self.assertIsNone(self.animator.current_state)

    def test_looping_durations_wraparound(self):
        self.animator.set_state("idle", 0)
        self.assertEqual(self.animator.current_frame, 0)
        # Between frames: no change.
        self.assertFalse(self.animator.advance(100))
        self.assertEqual(self.animator.current_frame, 0)
        # One frame duration elapsed -> change.
        self.assertTrue(self.animator.advance(200))
        self.assertEqual(self.animator.current_frame, 1)
        # 6-frame loop wraps: from frame 1, 5 more durations (1000 ms) returns
        # to frame 0, with the clock anchored at the jump target.
        self.assertTrue(self.animator.advance(1200))
        self.assertEqual(self.animator.current_frame, 0)
        self.assertEqual(self.animator._last_ms, 1200)

    def test_looping_from_fps(self):
        self.animator.set_state("working", 0)
        # fps=10 -> 100 ms per frame, 4 frames.
        self.assertTrue(self.animator.advance(100))
        self.assertEqual(self.animator.current_frame, 1)
        # 3 more frame durations (300 ms) wraps the 4-frame loop back to 0.
        self.assertTrue(self.animator.advance(400))
        self.assertEqual(self.animator.current_frame, 0)

    def test_non_looping_happy_transitions_to_idle(self):
        self.animator.set_state("happy", 0)
        # 6 frames x 120 ms = 720 ms to reach the end and flip to "idle".
        self.assertTrue(self.animator.advance(720))
        self.assertEqual(self.animator.current_state, "idle")
        self.assertEqual(self.animator.current_frame, 0)
        # Idle loops; a further tick does not keep flipping state.
        self.assertFalse(self.animator.advance(720 + 50))
        self.assertEqual(self.animator.current_state, "idle")

    def test_advance_false_between_true_on_change(self):
        self.animator.set_state("idle", 0)
        self.assertFalse(self.animator.advance(50))
        self.assertFalse(self.animator.advance(150))
        self.assertEqual(self.animator.current_frame, 0)
        self.assertTrue(self.animator.advance(250))
        self.assertEqual(self.animator.current_frame, 1)

    def test_large_now_ms_jump_clamped(self):
        self.animator.set_state("idle", 0)
        # Huge jump: 100000 ms = 500 frames -> frame 2, clock anchored at 100000.
        self.assertTrue(self.animator.advance(100000))
        self.assertEqual(self.animator.current_frame, 2)
        self.assertEqual(self.animator._last_ms, 100000)
        # One more ms elapsed: no change, clamped (no runaway).
        self.assertFalse(self.animator.advance(100001))
        self.assertEqual(self.animator.current_frame, 2)

    def test_clock_moving_backward_is_noop(self):
        self.animator.set_state("idle", 1000)
        self.assertFalse(self.animator.advance(500))
        self.assertEqual(self.animator.current_frame, 0)
        self.assertEqual(self.animator._last_ms, 500)


if __name__ == "__main__":
    unittest.main()
