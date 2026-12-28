"""Headless unit tests for ``desklet_pet.behavior`` (pure stdlib, no GTK)."""

import unittest

from desklet_pet.behavior import BehaviorEngine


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
                "durations": [120] * 6,  # 720 ms total, non-looping -> idle
                "loop": False,
                "next": "idle",
            },
            "working": {
                "frames": 4,
                "durations": [240, 240, 240, 240],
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


class TestBehavior(unittest.TestCase):
    def setUp(self):
        self.manifest = _manifest()
        self.engine = BehaviorEngine(0.0, manifest=self.manifest)

    # ------------------------------------------------------------------ basics
    def test_starts_autonomous_idle(self):
        self.assertEqual(self.engine.current_state, "idle")
        self.assertIsNone(self.engine.tick(0.0))
        self.assertIsNone(self.engine.tick(1000.0))

    def test_tick_only_returns_state_on_change(self):
        self.engine.set_override("working", 0.0)
        self.assertEqual(self.engine.current_state, "working")
        # Same state held across ticks: no repeat notifications.
        self.assertIsNone(self.engine.tick(1000.0))
        self.assertIsNone(self.engine.tick(2000.0))
        self.assertEqual(self.engine.current_state, "working")

    # ------------------------------------------------------------------ on_pet
    def test_on_pet_triggers_happy(self):
        self.assertEqual(self.engine.on_pet(0.0), "happy")
        self.assertEqual(self.engine.current_state, "happy")

    def test_on_pet_cooldown_blocks_rapid_clicks(self):
        self.assertEqual(self.engine.on_pet(0.0), "happy")
        self.assertIsNone(self.engine.on_pet(1.0))
        self.assertIsNone(self.engine.on_pet(999.0))
        # Cooldown elapsed at exactly 1000 ms.
        self.assertEqual(self.engine.on_pet(1000.0), "happy")
        # New happy window runs until 1000 + 720.
        self.assertIsNone(self.engine.tick(1500.0))
        self.assertEqual(self.engine.tick(1800.0), "idle")

    def test_on_pet_ignored_while_force_asleep(self):
        self.engine.set_sleep(True, 0.0)
        self.assertEqual(self.engine.current_state, "sleep")
        self.assertIsNone(self.engine.on_pet(100.0))
        self.assertIsNone(self.engine.tick(200.0))
        self.assertEqual(self.engine.current_state, "sleep")

    def test_on_pet_wakes_autonomous_sleep(self):
        engine = BehaviorEngine(
            0.0, manifest=self.manifest, sleep_after_ms=500.0, seed=1
        )
        self.assertIsNone(engine.tick(100.0))
        self.assertIsNone(engine.tick(300.0))
        self.assertEqual(engine.tick(600.0), "sleep")  # inactivity -> sleep
        self.assertEqual(engine.current_state, "sleep")
        # Petting is USER_ACTION > TIME_OF_DAY: wakes autonomous sleep.
        self.assertEqual(engine.on_pet(600.0), "happy")
        self.assertEqual(engine.current_state, "happy")
        self.assertIsNone(engine.tick(1300.0))  # still in happy window
        # No new activity since the pet: inactivity sleep re-engages.
        self.assertEqual(engine.tick(1400.0), "sleep")
        # Cooldown runs until 1600 ms; after it, petting wakes it again.
        self.assertIsNone(engine.on_pet(1500.0))
        self.assertEqual(engine.on_pet(1600.0), "happy")

    # ------------------------------------------------------------------ sleep / wake
    def test_sleep_wake_round_trip(self):
        self.assertEqual(self.engine.set_sleep(True, 100.0), "sleep")
        self.assertEqual(self.engine.current_state, "sleep")
        # Idempotent while asleep.
        self.assertIsNone(self.engine.set_sleep(True, 200.0))
        self.assertIsNone(self.engine.tick(250.0))
        # Wake restores to idle (prior mode was autonomous).
        self.assertEqual(self.engine.set_sleep(False, 300.0), "idle")
        self.assertEqual(self.engine.current_state, "idle")
        # Wake when not asleep is a no-op.
        self.assertIsNone(self.engine.set_sleep(False, 400.0))

    def test_wake_restores_prior_override(self):
        self.engine.set_override("working", 0.0)
        self.assertEqual(self.engine.current_state, "working")
        self.engine.set_sleep(True, 100.0)
        self.assertEqual(self.engine.current_state, "sleep")
        self.assertIsNone(self.engine.tick(200.0))
        self.assertEqual(self.engine.set_sleep(False, 300.0), "working")
        self.assertEqual(self.engine.current_state, "working")
        self.assertIsNone(self.engine.tick(400.0))

    # ------------------------------------------------------------------ override
    def test_override_pins_state(self):
        self.assertEqual(self.engine.set_override("working", 0.0), "working")
        self.assertIsNone(self.engine.tick(5000.0))
        self.assertEqual(self.engine.set_override("resting", 6000.0), "resting")
        self.assertEqual(self.engine.set_override(None, 7000.0), "idle")
        self.assertEqual(self.engine.current_state, "idle")
        self.assertIsNone(self.engine.tick(8000.0))

    def test_override_none_when_already_autonomous_is_noop(self):
        self.assertIsNone(self.engine.set_override(None, 0.0))
        self.assertEqual(self.engine.current_state, "idle")

    def test_unknown_override_rejected(self):
        self.assertIsNone(self.engine.set_override("nope", 0.0))
        self.assertEqual(self.engine.current_state, "idle")

    # ------------------------------------------------------------------ priority
    def test_priority_forced_sleep_beats_override_and_pet(self):
        self.engine.set_override("working", 0.0)
        self.engine.set_sleep(True, 10.0)
        self.assertEqual(self.engine.current_state, "sleep")
        self.assertIsNone(self.engine.on_pet(20.0))
        self.assertIsNone(self.engine.tick(30.0))
        # Wake returns to the prior override.
        self.assertEqual(self.engine.set_sleep(False, 40.0), "working")

    def test_override_beats_user_action(self):
        self.engine.on_pet(0.0)
        self.assertEqual(self.engine.current_state, "happy")
        self.engine.set_override("working", 100.0)
        self.assertEqual(self.engine.current_state, "working")

    # ------------------------------------------------------------------ autonomous transitions
    def test_inactivity_drives_autonomous_sleep(self):
        engine = BehaviorEngine(
            0.0, manifest=self.manifest, sleep_after_ms=400.0, seed=7
        )
        self.assertIsNone(engine.tick(100.0))
        self.assertIsNone(engine.tick(300.0))
        self.assertEqual(engine.tick(500.0), "sleep")
        self.assertEqual(engine.current_state, "sleep")
        self.assertIsNone(engine.tick(600.0))

    def test_resting_break_nap_then_idle(self):
        engine = BehaviorEngine(
            0.0,
            manifest=self.manifest,
            sleep_enabled=False,
            resting_interval_ms=(100.0, 100.0),
            resting_duration_ms=(300.0, 300.0),
            seed=5,
        )
        self.assertIsNone(engine.tick(0.0))
        self.assertEqual(engine.tick(100.0), "resting")
        self.assertEqual(engine.current_state, "resting")
        self.assertIsNone(engine.tick(200.0))
        self.assertEqual(engine.tick(400.0), "idle")
        self.assertEqual(engine.current_state, "idle")

    # ------------------------------------------------------------------ clock jumps
    def test_large_forward_jump_is_graceful(self):
        engine = BehaviorEngine(
            0.0,
            manifest=self.manifest,
            sleep_after_ms=1000.0,
            resting_interval_ms=(10_000_000.0, 10_000_000.0),  # no nap before the jump
        )
        self.assertIsNone(engine.tick(0.0))
        # Suspend/resume-style jump: inactivity sleep fires once, no hang.
        result = engine.tick(2_000_000.0)
        self.assertEqual(result, "sleep")
        self.assertEqual(engine.current_state, "sleep")
        self.assertIsNone(engine.tick(2_000_001.0))

    def test_backward_clock_jump_does_not_crash(self):
        engine = BehaviorEngine(0.0, manifest=self.manifest, sleep_after_ms=1000.0)
        self.assertEqual(engine.tick(1500.0), "sleep")
        result = engine.tick(100.0)  # clock went backward
        self.assertIn(result, (None, "idle", "sleep"))
        self.assertIn(engine.current_state, ("idle", "sleep"))


if __name__ == "__main__":
    unittest.main()
