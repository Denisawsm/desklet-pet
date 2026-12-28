"""Desktop notifications for desklet_pet (M6).

Delivery, in order:
  1. ``notify-send`` via lazy ``Gio.Subprocess`` -- fork/exec returns
     immediately so the main loop is never blocked, and the child is reaped
     through a GLib child watch so it can never become a zombie.
  2. ``hyprctl notify`` fallback when ``notify-send`` is unavailable.
  3. Silent no-op when neither binary exists (including headless tests).

``Gio``/``GLib`` are imported lazily inside the send path, so this module
imports cleanly without GTK/GDK/GLib at import time.
"""

from __future__ import annotations

import logging
import shutil

logger = logging.getLogger(__name__)

_APP_NAME = "desklet-pet"

# hyprctl notify <monitor> <timeout ms> <color rgba> <text>
_HYPR_NOTIFY_MONITOR = "0"
_HYPR_NOTIFY_TIMEOUT_MS = "5000"
_HYPR_NOTIFY_COLOR = "rgba(eeeeeeaa)"

#: In-flight Gio.Subprocess instances, held so finalisation cannot interfere
#: with the child-watch reaping. Entries are removed once the child exits.
_PENDING: set = set()


def notify(summary: str, body: str = "") -> None:
    """Show a desktop notification, fire-and-forget.

    Never blocks and never raises: a missed notification is not fatal.
    """
    binary = shutil.which("notify-send")
    if binary is not None:
        try:
            _gio_notify([binary, "--app-name", _APP_NAME, summary, body])
            return
        except Exception as exc:  # pragma: no cover - best effort
            logger.warning("notify-send via Gio.Subprocess failed: %s", exc)
    _hyprctl_notify(summary, body)


def _spawn_silent(argv: list[str]):
    """Spawn *argv* non-blockingly with silenced stdio; reap on exit.

    Returns the Gio.Subprocess.
    """
    import gi

    gi.require_version("Gio", "2.0")
    from gi.repository import Gio, GLib

    flags = Gio.SubprocessFlags.STDOUT_SILENCE | Gio.SubprocessFlags.STDERR_SILENCE
    proc = Gio.Subprocess.new(argv, flags)
    _PENDING.add(proc)
    GLib.child_watch_add(
        GLib.PRIORITY_DEFAULT,
        int(proc.get_identifier()),
        _on_child_exited,
        proc,
    )
    return proc


def _on_child_exited(pid: int, status: int, user_data) -> bool:
    """Child-watch callback: reaps the exited process (no zombie, no wait)."""
    _PENDING.discard(user_data)
    return GLib.SOURCE_REMOVE


def _gio_notify(argv: list[str]) -> None:
    _spawn_silent(argv)


def _hyprctl_notify(summary: str, body: str = "") -> None:
    """Fallback toast via ``hyprctl notify`` when ``notify-send`` is missing."""
    binary = shutil.which("hyprctl")
    if binary is None:
        return
    text = f"{summary}: {body}" if body else summary
    argv = [
        binary,
        "notify",
        _HYPR_NOTIFY_MONITOR,
        _HYPR_NOTIFY_TIMEOUT_MS,
        _HYPR_NOTIFY_COLOR,
        text,
    ]
    try:
        _spawn_silent(argv)
    except Exception as exc:  # pragma: no cover - best effort
        logger.warning("hyprctl notify fallback failed: %s", exc)
