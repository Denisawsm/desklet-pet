"""Sprite sheet loader (GTK / Cairo).

Loads ``assets/sheets/manifest.json`` and the packed PNG via
``GdkPixbuf.Pixbuf.new_from_file(...)``, slices ``base_size``-sized frames and
pre-scales them per integer ``scale`` using nearest-neighbor interpolation
(``GdkPixbuf.InterpType.NEAREST``), drawn with ``cairo.FILTER_NEAREST`` for
crisp pixel art.

Degrades cleanly (logs a warning, returns ``None``) if the manifest or sheet is
missing, so the shell can fall back to its M1 placeholder.
"""

from __future__ import annotations

import json
import logging
import os

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")

from gi.repository import Gdk, GdkPixbuf  # noqa: E402

import cairo  # pycairo -- NOT gi.repository.cairo

logger = logging.getLogger(__name__)


class Sprite:
    """Nearest-neighbor sprite sheet loader.

    Frames are cached keyed by ``(state, frame_index, scale)`` and re-scaled
    when :meth:`reload` is called with a new scale.
    """

    def __init__(self, sheets_dir: str, base_size: int = 32, scale: int = 3) -> None:
        self.sheets_dir = sheets_dir
        self.base_size = int(base_size)
        self._scale = 1
        self._manifest: dict | None = None
        self._sheet: GdkPixbuf.Pixbuf | None = None
        self._cache: dict[tuple[str, int, int], GdkPixbuf.Pixbuf] = {}
        self.reload(scale)

    # ------------------------------------------------------------------ load
    def _load_manifest(self) -> bool:
        manifest_path = os.path.join(self.sheets_dir, "manifest.json")
        try:
            with open(manifest_path, "r", encoding="utf-8") as fh:
                self._manifest = json.load(fh)
        except FileNotFoundError:
            logger.warning("Sprite: manifest not found at %s", manifest_path)
            return False
        except (json.JSONDecodeError, OSError) as exc:
            logger.warning("Sprite: corrupt manifest at %s (%s)", manifest_path, exc)
            return False
        return True

    def _load_sheet(self) -> bool:
        if self._manifest is None:
            return False
        # Prefer the first state's sheet; fall back to "fox.png".
        sheet_name = "fox.png"
        for spec in self._manifest.get("states", {}).values():
            if spec.get("sheet"):
                sheet_name = spec["sheet"]
                break
        sheet_path = os.path.join(self.sheets_dir, sheet_name)
        try:
            self._sheet = GdkPixbuf.Pixbuf.new_from_file(sheet_path)
        except Exception as exc:  # includes GLib.GError from new_from_file
            logger.warning("Sprite: cannot load sheet %s (%s)", sheet_path, exc)
            self._sheet = None
            return False
        return True

    # ------------------------------------------------------------------ API
    def reload(self, scale: int) -> None:
        """Re-load and re-scale all frames for an integer *scale*."""
        scale = max(1, int(scale))
        self._scale = scale
        self._cache.clear()
        self._sheet = None
        self._manifest = None
        if not self._load_manifest():
            return
        self._load_sheet()

    def get_frame(self, state: str, index: int) -> GdkPixbuf.Pixbuf | None:
        """Return a nearest-neighbor-scaled ``GdkPixbuf`` for *state*/*index*,
        or ``None`` if unavailable."""
        if self._sheet is None or self._manifest is None:
            return None
        states = self._manifest.get("states", {})
        spec = states.get(state)
        if spec is None:
            return None
        frames = int(spec.get("frames", 1))
        index = max(0, min(int(index), frames - 1))
        row = int(spec.get("row", 0))

        cache_key = (state, index, self._scale)
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached

        x = index * self.base_size
        y = row * self.base_size
        if x + self.base_size > self._sheet.get_width() or y + self.base_size > self._sheet.get_height():
            logger.warning(
                "Sprite: frame %s[%d] at row %d is outside sheet bounds",
                state,
                index,
                row,
            )
            return None

        try:
            frame = self._sheet.new_subpixbuf(x, y, self.base_size, self.base_size)
        except (TypeError, ValueError) as exc:
            logger.warning("Sprite: cannot slice frame %s[%d] (%s)", state, index, exc)
            return None

        scaled_w = self.base_size * self._scale
        scaled_h = self.base_size * self._scale
        try:
            scaled = frame.scale_simple(
                scaled_w, scaled_h, GdkPixbuf.InterpType.NEAREST
            )
        except (TypeError, ValueError) as exc:
            logger.warning("Sprite: cannot scale frame %s[%d] (%s)", state, index, exc)
            return None

        self._cache[cache_key] = scaled
        return scaled

    def draw(self, cr: cairo.Context, state: str, index: int, x: int, y: int) -> bool:
        """Draw *state*/*index* at (*x*, *y*) on *cr* using nearest-neighbor
        filtering. Returns ``True`` if something was drawn."""
        pixbuf = self.get_frame(state, index)
        if pixbuf is None:
            return False
        Gdk.cairo_set_source_pixbuf(cr, pixbuf, x, y)
        source = cr.get_source()
        if source is not None:
            source.set_filter(cairo.FILTER_NEAREST)
        cr.paint()
        return True


def load_manifest(sheets_dir: str) -> dict | None:
    """Load the manifest dict from *sheets_dir* (pure file IO, no GTK)."""
    manifest_path = os.path.join(sheets_dir, "manifest.json")
    try:
        with open(manifest_path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        logger.warning("Sprite: manifest not found at %s", manifest_path)
        return None
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("Sprite: corrupt manifest at %s (%s)", manifest_path, exc)
        return None
