"""Atomic XDG persistence for feature state.

Builds on ``desklet_pet.storage`` (``atomic_write_json`` / ``read_json``).
Every store file carries ``schema_version``; missing, corrupt, or
version-mismatched files fall back to the provided default without raising.
Used for Pomodoro stats, reminder due times, wellness state, and (later)
the daily log and todo list.
"""

from __future__ import annotations

import logging
import os
from typing import Any

from desklet_pet.storage import atomic_write_json, read_json

logger = logging.getLogger(__name__)


class FeatureStore:
    """Typed atomic JSON store for one feature's state file."""

    def __init__(
        self,
        path: str | os.PathLike[str],
        default: dict[str, Any] | None = None,
        schema_version: int = 1,
    ) -> None:
        self._path = os.fspath(path)
        self._default = dict(default or {})
        self._schema_version = int(schema_version)

    @property
    def path(self) -> str:
        return self._path

    def load(self) -> dict[str, Any]:
        """Return stored state, or the default on missing/corrupt/version-mismatch."""
        data = read_json(self._path, dict(self._default))
        if not isinstance(data, dict) or data.get("schema_version") != self._schema_version:
            logger.warning(
                "FeatureStore: missing/corrupt/version-mismatched state at %s; using defaults",
                self._path,
            )
            return dict(self._default)
        return data

    def save(self, data: dict[str, Any]) -> None:
        """Atomically persist *data* (adds ``schema_version``)."""
        directory = os.path.dirname(os.path.abspath(self._path)) or "."
        os.makedirs(directory, exist_ok=True)
        payload = dict(data)
        payload["schema_version"] = self._schema_version
        atomic_write_json(self._path, payload)
