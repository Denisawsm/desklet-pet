"""XDG-backed settings / state for desklet_pet (pure stdlib).

No GTK/GDK/GLib imports so this module can be exercised headlessly.
"""

from __future__ import annotations

import os
from typing import Any

from desklet_pet.storage import atomic_write_json, read_json

SCHEMA_VERSION = 1

DEFAULTS: dict[str, Any] = {
    "schema_version": SCHEMA_VERSION,
    "scale": 3,
    "base_size": [32, 32],
    "anchor": "bottom-right",
    "margin_x": 24,
    "margin_y": 24,
    "exclusive_zone": 0,
    "layer": "overlay",
    "click_through": False,
    "monitor_index": None,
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


class Settings:
    """Typed wrapper around the on-disk config JSON.

    Defaults reflect the locked M1 decisions (scale 3, 32x32 base, bottom-right,
    exclusive_zone 0, overlay layer, click-through off).
    """

    def __init__(self, path: str | None = None) -> None:
        self._path = path or config_path()
        raw = read_json(self._path, dict(DEFAULTS))
        self._data = self._normalize(raw)

    def _normalize(self, raw: dict[str, Any]) -> dict[str, Any]:
        data = dict(DEFAULTS)
        data.update(raw)

        try:
            data["scale"] = max(1, min(4, int(data["scale"])))
        except (TypeError, ValueError):
            data["scale"] = DEFAULTS["scale"]

        if data.get("anchor") not in VALID_ANCHORS:
            data["anchor"] = DEFAULTS["anchor"]
        if data.get("layer") not in VALID_LAYERS:
            data["layer"] = DEFAULTS["layer"]

        try:
            data["margin_x"] = int(data["margin_x"])
        except (TypeError, ValueError):
            data["margin_x"] = DEFAULTS["margin_x"]
        try:
            data["margin_y"] = int(data["margin_y"])
        except (TypeError, ValueError):
            data["margin_y"] = DEFAULTS["margin_y"]

        try:
            ez = data["exclusive_zone"]
            data["exclusive_zone"] = int(ez) if ez is not None else 0
        except (TypeError, ValueError):
            data["exclusive_zone"] = DEFAULTS["exclusive_zone"]

        data["click_through"] = bool(data["click_through"])

        mi = data.get("monitor_index")
        data["monitor_index"] = int(mi) if mi is not None else None

        return data

    def get(self, key: str, default: Any = None) -> Any:
        return self._data.get(key, default)

    def __getitem__(self, key: str) -> Any:
        return self._data[key]

    def __setitem__(self, key: str, value: Any) -> None:
        self._data[key] = value

    def to_dict(self) -> dict[str, Any]:
        return dict(self._data)

    def save(self) -> None:
        directory = os.path.dirname(os.path.abspath(self._path))
        os.makedirs(directory, exist_ok=True)
        atomic_write_json(self._path, self.to_dict())
