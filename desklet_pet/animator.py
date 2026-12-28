"""Pure-stdlib animation state machine for desklet_pet.

Loads state definitions from a manifest dict (the same dict emitted by
``scripts/pack_sprites.py`` and stored in ``assets/sheets/manifest.json``),
advances frames on wall-clock milliseconds, and drives state transitions.

No GTK / GDK / GLib imports: this module is headless-testable with plain
``unittest`` and a mocked clock.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


class Animator:
    """Advance animation frame/state on wall-clock time.

    Parameters
    ----------
    manifest:
        Manifest dict with ``base_size``, ``scale`` and a ``states`` mapping
        where each state is::

            {
                "sheet": "fox.png", "row": 0, "frames": 6,
                "durations": [200, ...]  # ms per frame, optional
                # or
                "fps": 4,                # uniform frames-per-second, optional
                "loop": True,
                "next": "idle",          # state to enter when a non-looping
                                         # state finishes (optional)
            }

        A state must provide either ``durations`` or ``fps``.
    """

    def __init__(self, manifest: dict | None = None) -> None:
        self._states: dict[str, dict] = {}
        self.current_state: str | None = None
        self.current_frame: int = 0
        self._last_ms: float = 0.0

        if manifest:
            self._load(manifest)

    # ------------------------------------------------------------------ load
    def _load(self, manifest: dict) -> None:
        states = manifest.get("states", {}) or {}
        for name, spec in states.items():
            frames = int(spec.get("frames", 1))
            if frames < 1:
                frames = 1
            durations: list[float]
            if "durations" in spec and spec["durations"] is not None:
                durations = [float(d) for d in spec["durations"]]
                if not durations:
                    durations = [1000.0]
            elif "fps" in spec and spec["fps"]:
                fps = float(spec["fps"])
                if fps <= 0:
                    fps = 1.0
                durations = [1000.0 / fps] * frames
            else:
                durations = [1000.0] * frames

            # Guard against a durations list shorter than the frame count.
            if len(durations) < frames:
                durations = durations * ((frames // len(durations)) + 1)

            self._states[name] = {
                "sheet": spec.get("sheet"),
                "row": int(spec.get("row", 0)),
                "frames": frames,
                "durations": durations[:frames],
                "loop": bool(spec.get("loop", True)),
                "next": spec.get("next"),
            }

    # ------------------------------------------------------------------ API
    def set_state(self, name: str, now_ms: float) -> bool:
        """Switch to *state*, resetting frame and timestamp.

        Returns ``True`` only if the state actually changed. Calling with the
        current state is a no-op (returns ``False``).
        """
        if name not in self._states:
            logger.warning("Animator: unknown state %r", name)
            return False
        if self.current_state == name:
            return False
        self.current_state = name
        self.current_frame = 0
        self._last_ms = float(now_ms)
        return True

    def advance(self, now_ms: float) -> bool:
        """Advance the animation by wall-clock time *now_ms* (ms).

        Returns ``True`` only when the frame or state actually changed, so the
        shell can redraw only on change. Large ``now_ms`` jumps (e.g. after a
        suspend) are consumed frame-by-frame rather than skipping ahead.
        """
        now_ms = float(now_ms)
        state = self._states.get(self.current_state) if self.current_state else None
        if state is None:
            return False

        if now_ms < self._last_ms:
            # Clock went backward (or a duplicate tick): anchor here, no change.
            self._last_ms = now_ms
            return False

        durations = state["durations"]
        frame_count = state["frames"]
        changed = False

        while True:
            dur = max(durations[self.current_frame], 1.0)
            if now_ms - self._last_ms < dur:
                break
            self._last_ms += dur

            if self.current_frame + 1 < frame_count:
                self.current_frame += 1
                changed = True
            else:
                # End of this state.
                if state["loop"]:
                    self.current_frame = 0
                    changed = True
                else:
                    nxt = state.get("next")
                    if nxt and nxt != self.current_state and nxt in self._states:
                        self.current_state = nxt
                        self.current_frame = 0
                        state = self._states[nxt]
                        durations = state["durations"]
                        frame_count = state["frames"]
                        changed = True
                        # Keep consuming remaining elapsed time in the new state.
                    else:
                        # Clamp on the last frame; anchor the clock so we don't
                        # keep re-entering this branch every tick.
                        self.current_frame = frame_count - 1
                        self._last_ms = now_ms
                        break

        return changed

    # ------------------------------------------------------------------ info
    def state_names(self) -> list[str]:
        return sorted(self._states)

    def state_meta(self, name: str) -> dict | None:
        return dict(self._states[name]) if name in self._states else None
