"""Atomic JSON storage helpers (pure stdlib, no GTK/GDK/GLib)."""

from __future__ import annotations

import json
import logging
import os
import tempfile
from typing import Any, TypeVar

T = TypeVar("T")

logger = logging.getLogger(__name__)


def atomic_write_json(path: str | os.PathLike[str], data: Any) -> None:
    """Write *data* as JSON to *path* atomically (.tmp + os.replace).

    The temp file is created in the same directory so ``os.replace`` is a
    same-filesystem rename, and the temp file is cleaned up on failure.
    """
    path = os.fspath(path)
    directory = os.path.dirname(os.path.abspath(path)) or "."
    fd, tmp_path = tempfile.mkstemp(prefix=".desklet-pet-tmp-", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(tmp_path, path)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except FileNotFoundError:
            pass
        raise


def read_json(path: str | os.PathLike[str], default: T) -> Any:
    """Read JSON from *path*, returning *default* on missing or corrupt JSON.

    A warning is logged for missing/corrupt files so the caller can decide
    whether to migrate or reset. Never raises for the common failure modes.
    """
    path = os.fspath(path)
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        logger.warning("State file not found at %s; using defaults", path)
        return default
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("Corrupt or unreadable JSON at %s (%s); using defaults", path, exc)
        return default
