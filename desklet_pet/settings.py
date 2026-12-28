"""XDG-backed settings / state for desklet_pet (pure stdlib).

No GTK/GDK/GLib imports so this module can be exercised headlessly.
Covers the full M5 config schema with clamping, validation and atomic saves.
"""

from __future__ import annotations

import copy
import os
from typing import Any

from desklet_pet.storage import atomic_write_json, read_json

SCHEMA_VERSION = 2

_DEFAULTS_SCALE = 3
_DEFAULTS_BASE_SIZE = [32, 32]
_DEFAULTS_ANCHOR = "bottom-right"
_DEFAULTS_MARGIN = 24
_DEFAULTS_LAYER = "overlay"
_DEFAULTS_EXCLUSIVE_ZONE = 0
_DEFAULTS_POMODORO = {
    "work_min": 25.0,
    "short_break_min": 5.0,
    "long_break_min": 15.0,
    "long_break_every": 4,
}
_DEFAULTS_REMINDERS = {
    "water_min": 30.0,
    "eyes_min": 20.0,
    "stretch_min": 60.0,
}

DEFAULTS: dict[str, Any] = {
    "schema_version": SCHEMA_VERSION,
    "scale": _DEFAULTS_SCALE,
    "base_size": list(_DEFAULTS_BASE_SIZE),
    "anchor": _DEFAULTS_ANCHOR,
    "margin_x": _DEFAULTS_MARGIN,
    "margin_y": _DEFAULTS_MARGIN,
    "monitor_index": None,
    "exclusive_zone": _DEFAULTS_EXCLUSIVE_ZONE,
    "layer": _DEFAULTS_LAYER,
    "click_through": False,
    "visible": True,
    "show_pomo_timer": True,
    "autonomous_sleep": True,
    "sleep_after_min": 1.0,
    "notifications": True,
    "wellness_enabled": True,
    "todo_enabled": True,
    "pomodoro": dict(_DEFAULTS_POMODORO),
    "reminders": dict(_DEFAULTS_REMINDERS),
}

VALID_ANCHORS = {
    "top-left",
    "top-right",
    "bottom-left",
    "bottom-right",
    "top",
    "bottom",
    "left",
    "right",
}

VALID_LAYERS = {"overlay", "top"}

# Nested keys whose values are dicts merged with defaults rather than replaced.
_NESTED_DEFAULTS: dict[str, dict[str, Any]] = {
    "pomodoro": _DEFAULTS_POMODORO,
    "reminders": _DEFAULTS_REMINDERS,
}

# Numeric minima for nested fields.
_POMODORO_MIN: dict[str, float] = {
    "work_min": 0.5,
    "short_break_min": 0.5,
    "long_break_min": 0.5,
}
_REMINDER_MIN: dict[str, float] = {
    "water_min": 1.0,
    "eyes_min": 1.0,
    "stretch_min": 1.0,
}


def _xdg_config_home() -> str:
    return os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")


def _xdg_data_home() -> str:
    return os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")


def config_path() -> str:
    """${XDG_CONFIG_HOME:-~/.config}/desklet-pet/config.json"""
    return os.path.join(_xdg_config_home(), "desklet-pet", "config.json")


def state_dir() -> str:
    """${XDG_DATA_HOME:-~/.local/share}/desklet-pet"""
    return os.path.join(_xdg_data_home(), "desklet-pet")


def state_path(name: str = "state.json") -> str:
    return os.path.join(state_dir(), name)


def pomodoro_defaults() -> dict[str, Any]:
    """Default Pomodoro lengths (minutes) and long-break cadence."""
    return dict(_DEFAULTS_POMODORO)


def reminder_defaults() -> dict[str, Any]:
    """Default reminder intervals (minutes)."""
    return dict(_DEFAULTS_REMINDERS)


def _clamp_optional_float(value: Any, minimum: float) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return minimum
    if result != result:  # NaN
        return minimum
    return max(minimum, result)


class Settings:
    """Typed wrapper around the on-disk config JSON.

    Defaults reflect the locked decisions (scale 3, 32x32 base, bottom-right,
    exclusive_zone 0, overlay layer, click-through off, Pomodoro timer shown).
    Nested sections (``pomodoro``, ``reminders``) are merged with defaults and
    clamped on load, so partial or corrupt config files degrade gracefully.
    """

    def __init__(self, path: str | None = None) -> None:
        self._path = path or config_path()
        raw = read_json(self._path, dict(DEFAULTS))
        self._data = self._normalize(raw)

    def _normalize(self, raw: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(raw, dict):
            raw = {}
        data = copy.deepcopy(DEFAULTS)
        data.update(raw)

        # Merge nested sections with their defaults (partial config support).
        for key, sub_defaults in _NESTED_DEFAULTS.items():
            section = data.get(key)
            if not isinstance(section, dict):
                section = {}
            merged = copy.deepcopy(sub_defaults)
            merged.update(section)
            data[key] = merged

        # --- scalar validation / clamping ---------------------------------
        try:
            data["scale"] = max(1, min(4, int(data["scale"])))
        except (TypeError, ValueError):
            data["scale"] = DEFAULTS["scale"]

        if data.get("anchor") not in VALID_ANCHORS:
            data["anchor"] = DEFAULTS["anchor"]
        if data.get("layer") not in VALID_LAYERS:
            data["layer"] = DEFAULTS["layer"]

        for key in ("margin_x", "margin_y"):
            try:
                value = int(data[key])
                data[key] = max(0, value)
            except (TypeError, ValueError):
                data[key] = DEFAULTS[key]

        try:
            ez = data["exclusive_zone"]
            data["exclusive_zone"] = int(ez) if ez is not None else _DEFAULTS_EXCLUSIVE_ZONE
        except (TypeError, ValueError):
            data["exclusive_zone"] = _DEFAULTS_EXCLUSIVE_ZONE

        data["click_through"] = bool(data["click_through"])
        data["visible"] = bool(data["visible"])
        data["show_pomo_timer"] = bool(data["show_pomo_timer"])
        data["autonomous_sleep"] = bool(data["autonomous_sleep"])
        data["notifications"] = bool(data["notifications"])
        data["wellness_enabled"] = bool(data["wellness_enabled"])
        data["todo_enabled"] = bool(data["todo_enabled"])

        mi = data.get("monitor_index")
        data["monitor_index"] = int(mi) if mi is not None else None

        try:
            data["sleep_after_min"] = max(0.0, float(data["sleep_after_min"]))
        except (TypeError, ValueError):
            data["sleep_after_min"] = DEFAULTS["sleep_after_min"]

        # --- nested: Pomodoro defaults ------------------------------------
        pomo = data["pomodoro"]
        for key, minimum in _POMODORO_MIN.items():
            pomo[key] = _clamp_optional_float(pomo.get(key), minimum)
        try:
            pomo["long_break_every"] = max(0, int(pomo.get("long_break_every", 0)))
        except (TypeError, ValueError):
            pomo["long_break_every"] = DEFAULTS["pomodoro"]["long_break_every"]

        # --- nested: reminder intervals -----------------------------------
        rem = data["reminders"]
        for key, minimum in _REMINDER_MIN.items():
            rem[key] = _clamp_optional_float(rem.get(key), minimum)

        return data

    def get(self, key: str, default: Any = None) -> Any:
        return self._data.get(key, default)

    def __getitem__(self, key: str) -> Any:
        return self._data[key]

    def __setitem__(self, key: str, value: Any) -> None:
        self._data[key] = value

    def to_dict(self) -> dict[str, Any]:
        return copy.deepcopy(self._data)

    def save(self) -> None:
        directory = os.path.dirname(os.path.abspath(self._path))
        os.makedirs(directory, exist_ok=True)
        atomic_write_json(self._path, self.to_dict())
