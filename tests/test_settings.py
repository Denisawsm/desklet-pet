"""Headless unit tests for ``desklet_pet.settings`` (pure stdlib).

Covers schema validation / clamping, the full M5 config schema (incl.
show_pomo_timer), atomic save/load round-trip, and corrupt/missing config
fallback.
"""

import os
import tempfile
import unittest

from desklet_pet.settings import (
    DEFAULTS,
    SCHEMA_VERSION,
    Settings,
    config_path,
    state_path,
)


def _write(path, text):
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


class TestSettings(unittest.TestCase):
    # ------------------------------------------------------------- defaults
    def test_defaults_match_constants(self):
        # Use a guaranteed-missing path so an on-disk M4 config (schema 1)
        # can't shadow the built-in defaults.
        path = os.path.join(tempfile.mkdtemp(), "missing.json")
        settings = Settings(path)
        self.assertEqual(settings["schema_version"], SCHEMA_VERSION)
        self.assertEqual(settings["scale"], DEFAULTS["scale"])
        self.assertEqual(settings["anchor"], "bottom-right")
        self.assertEqual(settings["exclusive_zone"], 0)
        self.assertEqual(settings["layer"], "overlay")
        self.assertTrue(settings["click_through"] is False)
        self.assertTrue(settings["visible"])
        self.assertTrue(settings["show_pomo_timer"])
        self.assertEqual(
            settings["pomodoro"],
            {"work_min": 25.0, "short_break_min": 5.0, "long_break_min": 15.0, "long_break_every": 4},
        )
        self.assertEqual(
            settings["reminders"],
            {"water_min": 30.0, "eyes_min": 20.0, "stretch_min": 60.0},
        )
        self.assertTrue(settings["wellness_enabled"])
        self.assertTrue(settings["todo_enabled"])

    # ------------------------------------------------------------- clamping
    def test_scale_clamped_to_1_4(self):
        path = os.path.join(tempfile.mkdtemp(), "config.json")
        _write(path, '{"scale": 9}')
        settings = Settings(path)
        self.assertEqual(settings["scale"], 4)

        _write(path, '{"scale": 0}')
        self.assertEqual(Settings(path)["scale"], 1)

        _write(path, '{"scale": "not-a-number"}')
        self.assertEqual(Settings(path)["scale"], DEFAULTS["scale"])

    def test_invalid_anchor_and_layer_fall_back(self):
        path = os.path.join(tempfile.mkdtemp(), "config.json")
        _write(path, '{"anchor": "center", "layer": "bottom"}')
        settings = Settings(path)
        self.assertEqual(settings["anchor"], "bottom-right")
        self.assertEqual(settings["layer"], "overlay")

    def test_negative_margins_clamp_to_zero(self):
        path = os.path.join(tempfile.mkdtemp(), "config.json")
        _write(path, '{"margin_x": -10, "margin_y": -5}')
        settings = Settings(path)
        self.assertEqual(settings["margin_x"], 0)
        self.assertEqual(settings["margin_y"], 0)

    def test_exclusive_zone_coerced(self):
        path = os.path.join(tempfile.mkdtemp(), "config.json")
        _write(path, '{"exclusive_zone": "abc"}')
        self.assertEqual(Settings(path)["exclusive_zone"], 0)

        _write(path, '{"exclusive_zone": -1}')
        self.assertEqual(Settings(path)["exclusive_zone"], -1)

    def test_pomodoro_clamps_and_fills_missing(self):
        path = os.path.join(tempfile.mkdtemp(), "config.json")
        _write(path, '{"pomodoro": {"work_min": 0.1}}')
        settings = Settings(path)
        self.assertEqual(settings["pomodoro"]["work_min"], 0.5)
        self.assertEqual(settings["pomodoro"]["short_break_min"], 5.0)
        self.assertEqual(settings["pomodoro"]["long_break_every"], 4)

    def test_reminders_clamp_and_fill_missing(self):
        path = os.path.join(tempfile.mkdtemp(), "config.json")
        _write(path, '{"reminders": {"water_min": 0.0}}')
        settings = Settings(path)
        self.assertEqual(settings["reminders"]["water_min"], 1.0)
        self.assertEqual(settings["reminders"]["eyes_min"], 20.0)
        self.assertEqual(settings["reminders"]["stretch_min"], 60.0)

    def test_show_pomo_timer_bool(self):
        path = os.path.join(tempfile.mkdtemp(), "config.json")
        _write(path, '{"show_pomo_timer": false}')
        settings = Settings(path)
        self.assertFalse(settings["show_pomo_timer"])
        self.assertFalse(settings.get("show_pomo_timer"))

    def test_booleans_coerced(self):
        path = os.path.join(tempfile.mkdtemp(), "config.json")
        _write(path, '{"visible": 0, "notifications": "yes"}')
        settings = Settings(path)
        self.assertFalse(settings["visible"])
        self.assertTrue(settings["notifications"])

    # ------------------------------------------------------------- fallbacks
    def test_missing_config_uses_defaults(self):
        path = os.path.join(tempfile.mkdtemp(), "missing.json")
        settings = Settings(path)
        self.assertEqual(settings.to_dict(), DEFAULTS)

    def test_corrupt_config_uses_defaults(self):
        path = os.path.join(tempfile.mkdtemp(), "config.json")
        _write(path, "{ not valid json !!!")
        settings = Settings(path)
        self.assertEqual(settings["scale"], DEFAULTS["scale"])
        self.assertEqual(settings["anchor"], "bottom-right")
        self.assertTrue(settings["show_pomo_timer"])

    def test_non_dict_config_uses_defaults(self):
        path = os.path.join(tempfile.mkdtemp(), "config.json")
        _write(path, '[1, 2, 3]')
        settings = Settings(path)
        self.assertEqual(settings.to_dict(), DEFAULTS)

    # ------------------------------------------------------------- round trip
    def test_save_load_round_trip(self):
        path = os.path.join(tempfile.mkdtemp(), "config.json")
        settings = Settings(path)
        settings["scale"] = 2
        settings["anchor"] = "top-left"
        settings["show_pomo_timer"] = False
        settings["pomodoro"]["work_min"] = 10.0
        settings["reminders"]["eyes_min"] = 15.0
        settings.save()

        # Raw file is valid JSON.
        import json

        with open(path, encoding="utf-8") as handle:
            raw = json.load(handle)
        self.assertEqual(raw["scale"], 2)
        self.assertEqual(raw["anchor"], "top-left")
        self.assertFalse(raw["show_pomo_timer"])
        self.assertEqual(raw["pomodoro"]["work_min"], 10.0)

        # Reloading yields the same values.
        reloaded = Settings(path)
        self.assertEqual(reloaded["scale"], 2)
        self.assertEqual(reloaded["anchor"], "top-left")
        self.assertFalse(reloaded["show_pomo_timer"])
        self.assertEqual(reloaded["pomodoro"]["work_min"], 10.0)
        self.assertEqual(reloaded["reminders"]["eyes_min"], 15.0)
        self.assertEqual(reloaded["reminders"]["water_min"], 30.0)  # untouched default


class TestPaths(unittest.TestCase):
    def test_config_and_state_paths(self):
        self.assertTrue(config_path().endswith(os.path.join("desklet-pet", "config.json")))
        self.assertTrue(state_path().endswith(os.path.join("desklet-pet", "state.json")))


if __name__ == "__main__":
    unittest.main()
