"""Desktop notifications for desklet_pet.

Fires via ``notify-send`` (dunst/libnotify) with a non-blocking
``subprocess.Popen`` so the main loop is never stalled. Silently no-ops when
``notify-send`` is unavailable or cannot be launched.
"""

from __future__ import annotations

import logging
import shutil
import subprocess

logger = logging.getLogger(__name__)

_APP_NAME = "desklet-pet"


def notify(summary: str, body: str = "") -> None:
    """Show a desktop notification, fire-and-forget.

    Never blocks and never raises: a missed notification is not fatal.
    """
    binary = shutil.which("notify-send")
    if binary is None:
        return
    try:
        subprocess.Popen(
            [binary, "--app-name", _APP_NAME, summary, body],
            start_new_session=True,
            close_fds=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as exc:
        logger.warning("notify-send failed: %s", exc)
