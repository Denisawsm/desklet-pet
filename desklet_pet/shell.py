"""Fox surface (M1): transparent GtkLayerShell surface, namespace "desklet-pet".

The fox is a layer-shell surface (never a plain xdg_toplevel) so Hyprland
places it via layer rules and it never becomes a normal client window:

    hl.layer_rule({ name = "desklet-pet", match = { namespace = "^desklet-pet$" } })

Geometry is driven entirely by anchors + margins (drag-by-margins moves the
margins, not the window), ``exclusive_zone`` defaults to 0, and keyboard
interactivity stays permanently ``KeyboardMode.NONE`` -- the surface never
requests or steals keyboard focus.

Click-through is an empty pycairo input region (``cairo.Region()``); full
pointer input is restored with ``None``.
"""

from __future__ import annotations

import cairo  # pycairo -- NOT gi.repository.cairo
import logging

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
gi.require_version("GtkLayerShell", "0.1")

from gi.repository import Gdk, Gtk, GLib  # noqa: E402
from gi.repository import GtkLayerShell  # noqa: E402

from desklet_pet.settings import Settings

logger = logging.getLogger(__name__)

# Throttle margin updates during a drag to ~60 fps.
_DRAG_THROTTLE_MS = 16

# Anchor preset -> layer-shell edges anchored to the output edge.
ANCHOR_PRESETS: dict[str, tuple] = {
    "top-left": (GtkLayerShell.Edge.TOP, GtkLayerShell.Edge.LEFT),
    "top-right": (GtkLayerShell.Edge.TOP, GtkLayerShell.Edge.RIGHT),
    "bottom-left": (GtkLayerShell.Edge.BOTTOM, GtkLayerShell.Edge.LEFT),
    "bottom-right": (GtkLayerShell.Edge.BOTTOM, GtkLayerShell.Edge.RIGHT),
    "top": (GtkLayerShell.Edge.TOP,),
    "bottom": (GtkLayerShell.Edge.BOTTOM,),
    "left": (GtkLayerShell.Edge.LEFT,),
    "right": (GtkLayerShell.Edge.RIGHT,),
}

_ALL_EDGES = (
    GtkLayerShell.Edge.LEFT,
    GtkLayerShell.Edge.RIGHT,
    GtkLayerShell.Edge.TOP,
    GtkLayerShell.Edge.BOTTOM,
)

_HORIZONTAL_EDGES = (GtkLayerShell.Edge.LEFT, GtkLayerShell.Edge.RIGHT)
_VERTICAL_EDGES = (GtkLayerShell.Edge.TOP, GtkLayerShell.Edge.BOTTOM)


class FoxWindow:
    """The fox layer-shell surface.

    Keyboard mode is permanently NONE; pointer input is enabled unless
    click-through is on.
    """

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._click_through = bool(settings.get("click_through", False))
        self._visible = False
        self._dragging = False
        self._drag_start_root = None  # (x_root, y_root) at button press
        self._drag_margins = None     # {edge.value: margin} at button press
        self._last_apply_ms = 0

        self.window = Gtk.Window(title="desklet-pet")
        self.window.set_decorated(False)
        self.window.set_skip_taskbar_hint(True)
        self.window.set_skip_pager_hint(True)
        self.window.set_resizable(False)
        self.window.set_accept_focus(False)
        self.window.set_focus_on_map(False)
        self.window.set_position(Gtk.WindowPosition.NONE)
        self.window.set_app_paintable(True)

        # RGBA visual so the compositor can composite alpha.
        screen = self.window.get_screen()
        rgba_visual = screen.get_rgba_visual()
        if rgba_visual is not None:
            self.window.set_visual(rgba_visual)
        else:
            logger.warning("No RGBA visual; transparency may not work")

        # CSS transparency (belt and suspenders with the RGBA visual).
        css = Gtk.CssProvider()
        css.load_from_data(
            b"window { background-color: transparent; background-image: none; }"
        )
        self.window.get_style_context().add_provider(
            css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

        base_size = settings.get("base_size", [32, 32])
        scale = int(settings.get("scale", 3))
        self._size = (int(base_size[0]) * scale, int(base_size[1]) * scale)

        self.drawing_area = Gtk.DrawingArea()
        self.drawing_area.set_size_request(*self._size)
        self.drawing_area.set_app_paintable(True)
        self.drawing_area.connect("draw", self._on_draw)
        self.drawing_area.set_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
        )
        self.drawing_area.connect("button-press-event", self._on_button_press)
        self.drawing_area.connect("motion-notify-event", self._on_motion)
        self.drawing_area.connect("button-release-event", self._on_button_release)
        self.window.add(self.drawing_area)

        # Layer-shell setup must precede realization/mapping.
        GtkLayerShell.init_for_window(self.window)
        GtkLayerShell.set_namespace(self.window, "desklet-pet")
        layer_name = str(settings.get("layer", "overlay"))
        layer = (
            GtkLayerShell.Layer.OVERLAY
            if layer_name == "overlay"
            else GtkLayerShell.Layer.TOP
        )
        GtkLayerShell.set_layer(self.window, layer)
        GtkLayerShell.set_keyboard_mode(self.window, GtkLayerShell.KeyboardMode.NONE)
        GtkLayerShell.set_exclusive_zone(
            self.window, int(settings.get("exclusive_zone", 0))
        )
        self._apply_anchors()
        self._apply_margins()

    # ---------------------------------------------------------------- geometry
    def _monitor_rect(self) -> tuple[int, int, int, int]:
        """(x, y, w, h) of the monitor the fox should be placed on."""
        screen = Gdk.Screen.get_default()
        monitor_index = self.settings.get("monitor_index")
        if screen is not None and monitor_index is not None:
            try:
                index = int(monitor_index)
                if 0 <= index < screen.get_n_monitors():
                    rect = screen.get_monitor_geometry(index)
                    return (rect.x, rect.y, rect.width, rect.height)
            except (TypeError, ValueError):
                logger.warning("Invalid monitor_index %r; using default screen", monitor_index)
        if screen is not None:
            return (0, 0, screen.get_width(), screen.get_height())
        return (0, 0, 1920, 1080)

    def _preset_edges(self) -> set:
        preset = str(self.settings.get("anchor", "bottom-right"))
        if preset not in ANCHOR_PRESETS:
            preset = "bottom-right"
        return set(ANCHOR_PRESETS[preset])

    def _apply_anchors(self) -> None:
        edges = self._preset_edges()
        for edge in _ALL_EDGES:
            GtkLayerShell.set_anchor(self.window, edge, edge in edges)

    def _margin_for_edge(self, edge) -> int:
        if edge in _HORIZONTAL_EDGES:
            return int(self.settings.get("margin_x", 24))
        return int(self.settings.get("margin_y", 24))

    def _apply_margins(self) -> None:
        edges = self._preset_edges()
        for edge in _ALL_EDGES:
            value = self._margin_for_edge(edge) if edge in edges else 0
            GtkLayerShell.set_margin(self.window, edge, int(value))

    # ------------------------------------------------------------------ show
    def show(self) -> None:
        """Map the surface at its anchor/margin geometry, then apply click-through."""
        self._apply_anchors()
        self._apply_margins()
        GtkLayerShell.set_exclusive_zone(
            self.window, int(self.settings.get("exclusive_zone", 0))
        )
        self.window.resize(*self._size)
        self.window.show_all()
        self._visible = True
        self.apply_click_through(self._click_through)

    def hide(self) -> None:
        self.window.hide()
        self._visible = False

    def toggle_visibility(self) -> None:
        if self._visible:
            self.hide()
        else:
            self.show()

    # ------------------------------------------------------------- settings
    def apply_settings(self, settings: Settings) -> None:
        self.settings = settings
        base_size = settings.get("base_size", [32, 32])
        scale = int(settings.get("scale", 3))
        self._size = (int(base_size[0]) * scale, int(base_size[1]) * scale)
        self._apply_anchors()
        self._apply_margins()
        GtkLayerShell.set_exclusive_zone(
            self.window, int(settings.get("exclusive_zone", 0))
        )
        self.window.resize(*self._size)
        self.drawing_area.set_size_request(*self._size)
        self.drawing_area.queue_draw()
        self.apply_click_through(bool(settings.get("click_through", False)))
        if self._visible:
            self.window.resize(*self._size)

    # ---------------------------------------------------------- click-through
    def apply_click_through(self, enabled: bool) -> None:
        """Enable/disable pointer input on the fox surface.

        ``cairo.Region()`` = empty input region (click-through); ``None`` =
        full input region. Safe to call while mapped.
        """
        self._click_through = bool(enabled)
        gdk_window = self.window.get_window()
        if gdk_window is None:
            logger.warning("Cannot apply click-through: window not realized")
            return
        try:
            region = cairo.Region() if enabled else None
            gdk_window.input_shape_combine_region(region, 0, 0)
        except (TypeError, ValueError) as exc:
            # PyGObject doesn't accept None here: fall back to a full-window
            # region when restoring input, keep the empty region otherwise.
            if not enabled:
                width, height = self.window.get_size()
                region = cairo.Region(
                    cairo.RectangleInt(0, 0, max(width, 1), max(height, 1))
                )
                gdk_window.input_shape_combine_region(region, 0, 0)
            else:
                logger.warning(
                    "input_shape_combine_region failed (%s); click-through may be inaccurate",
                    exc,
                )
        self.settings["click_through"] = self._click_through
        try:
            self.settings.save()
        except Exception as exc:  # pragma: no cover - best-effort persist
            logger.warning("Failed to persist click-through: %s", exc)

    def toggle_click_through(self) -> None:
        self.apply_click_through(not self._click_through)

    # ------------------------------------------------------------------- draw
    def _on_draw(self, area, cr) -> bool:
        width = area.get_allocated_width()
        height = area.get_allocated_height()
        # Clear fully transparent every frame.
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0, 0, 0, 0)
        cr.paint()
        # M1 placeholder: crisp, translucent marker so the bounds are verifiable.
        self._draw_placeholder(cr, width, height)
        return False

    def _draw_placeholder(self, cr, width: int, height: int) -> None:
        cr.set_operator(cairo.OPERATOR_OVER)
        cr.set_antialias(cairo.ANTIALIAS_NONE)
        # Small pixelated square at centre.
        cr.set_source_rgba(0.3, 0.3, 0.3, 0.45)
        marker = 6
        mx = (width - marker) // 2
        my = (height - marker) // 2
        cr.rectangle(mx, my, marker, marker)
        cr.fill()
        # Thin corner frames to mark the bounds.
        cr.set_source_rgba(0.5, 0.5, 0.5, 0.5)
        cr.set_line_width(1.0)
        frame = 8
        cr.move_to(frame, 2)
        cr.line_to(2, 2)
        cr.line_to(2, frame)
        cr.move_to(width - frame, 2)
        cr.line_to(width - 2, 2)
        cr.line_to(width - 2, frame)
        cr.stroke()

    # -------------------------------------------------------------------- drag
    def _on_button_press(self, area, event) -> bool:
        if self._click_through or event.button != 1:
            return False
        self._dragging = True
        self._drag_start_root = (int(event.x_root), int(event.y_root))
        self._drag_margins = {
            edge.value: self._margin_for_edge(edge) for edge in _ALL_EDGES
        }
        self._last_apply_ms = 0
        return True

    def _on_motion(self, area, event) -> bool:
        if not self._dragging or self._drag_start_root is None:
            return False
        now_ms = GLib.get_monotonic_time() // 1000
        if now_ms - self._last_apply_ms < _DRAG_THROTTLE_MS:
            return False
        self._last_apply_ms = now_ms
        dx = int(event.x_root) - self._drag_start_root[0]
        dy = int(event.y_root) - self._drag_start_root[1]
        margins = dict(self._drag_margins)
        for edge in _ALL_EDGES:
            value = margins[edge.value]
            if edge in _HORIZONTAL_EDGES:
                delta = dx if edge is GtkLayerShell.Edge.LEFT else -dx
            else:
                delta = dy if edge is GtkLayerShell.Edge.TOP else -dy
            margins[edge.value] = max(0, value + delta)
            GtkLayerShell.set_margin(self.window, edge, margins[edge.value])
        self._drag_margins = margins
        return False

    def _on_button_release(self, area, event) -> bool:
        if event.button != 1:
            return False
        self._dragging = False
        if self._drag_margins is not None:
            edges = self._preset_edges()
            margin_x = int(self.settings.get("margin_x", 24))
            margin_y = int(self.settings.get("margin_y", 24))
            if GtkLayerShell.Edge.RIGHT in edges:
                margin_x = self._drag_margins[GtkLayerShell.Edge.RIGHT.value]
            elif GtkLayerShell.Edge.LEFT in edges:
                margin_x = self._drag_margins[GtkLayerShell.Edge.LEFT.value]
            if GtkLayerShell.Edge.BOTTOM in edges:
                margin_y = self._drag_margins[GtkLayerShell.Edge.BOTTOM.value]
            elif GtkLayerShell.Edge.TOP in edges:
                margin_y = self._drag_margins[GtkLayerShell.Edge.TOP.value]
            self.settings["margin_x"] = margin_x
            self.settings["margin_y"] = margin_y
            self._drag_margins = None
            self._persist_margins()
        return True

    def _persist_margins(self) -> None:
        try:
            self.settings.save()
        except Exception as exc:  # pragma: no cover - best-effort
            logger.warning("Failed to persist drag position: %s", exc)
