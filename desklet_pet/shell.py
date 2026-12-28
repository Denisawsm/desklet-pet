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
import os
import time

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
gi.require_version("GtkLayerShell", "0.1")

from gi.repository import Gdk, Gtk, GLib  # noqa: E402
from gi.repository import GtkLayerShell  # noqa: E402

from desklet_pet.animator import Animator
from desklet_pet.behavior import BehaviorEngine
from desklet_pet.features.notifications import notify
from desklet_pet.features.pomodoro import (
    PHASE_LONG_BREAK,
    PHASE_PAUSED,
    PHASE_SHORT_BREAK,
    PHASE_STOPPED,
    PHASE_WORK,
    PomodoroEngine,
    SIGNAL_RESTING,
    SIGNAL_WORKING,
)
from desklet_pet.features.reminders import ReminderScheduler
from desklet_pet.features.persistence import FeatureStore
from desklet_pet.settings import Settings, state_path
from desklet_pet.sprite import Sprite, load_manifest

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SHEETS_DIR = os.path.join(_REPO_ROOT, "assets", "sheets")

# Poll the animator at ~60 fps; advance() itself only triggers a redraw when a
# frame/state actually changes.
_ANIM_TICK_MS = 16

# Pointer motion (px) beyond the press point turns a press into a drag; a
# release below this threshold is a click and pets the fox.
_CLICK_THRESHOLD_PX = 5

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
        self._drag_press_root = None  # (x_root, y_root) at button press (click detection)
        self._drag_moved = False      # pointer moved past _CLICK_THRESHOLD_PX during the press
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

        # --- animation (M2) ---
        self._scale = int(settings.get("scale", 3))
        self._anim_timer = None
        manifest = load_manifest(_SHEETS_DIR)
        self._animator = Animator(manifest) if manifest else None
        self._sprite = Sprite(_SHEETS_DIR, base_size=int(base_size[0]), scale=self._scale)
        if self._animator is not None:
            self._animator.set_state("idle", time.monotonic() * 1000.0)
        # M3 behavior engine (pure stdlib, drives state transitions).
        self._behavior = BehaviorEngine(time.monotonic() * 1000.0, manifest=manifest)
        # M4: Pomodoro + reminders (pure stdlib; injected clocks).
        # Pomodoro, behavior and the animator run on monotonic time;
        # reminders run on wall-clock epoch ms so due times survive
        # suspend/resume (boot-relative clocks can never corrupt them).
        _m4_now_ms = time.monotonic() * 1000.0
        _pomo_cfg = self.settings.get("pomodoro") or {}
        self._pomodoro = PomodoroEngine(
            _m4_now_ms,
            work_min=float(_pomo_cfg.get("work_min", 25.0)),
            short_break_min=float(_pomo_cfg.get("short_break_min", 5.0)),
            long_break_min=float(_pomo_cfg.get("long_break_min", 15.0)),
            long_break_every=int(_pomo_cfg.get("long_break_every", 4)),
        )
        self._last_pomo_phase = self._pomodoro.phase
        _rem_cfg = self.settings.get("reminders") or {}
        _rem_now_ms = time.time() * 1000.0
        _rem_cfg = self.settings.get("reminders") or {}
        self._reminders = ReminderScheduler(
            _rem_now_ms,
            {
                "water": float(_rem_cfg.get("water_min", 30.0)),
                "eyes": float(_rem_cfg.get("eyes_min", 20.0)),
                "stretch": float(_rem_cfg.get("stretch_min", 60.0)),
            },
        )
        self._reminder_store = FeatureStore(
            state_path("reminders.json"),
            default={"next_due": {}},
            schema_version=1,
        )
        self._reminders.load_state(self._reminder_store.load(), _m4_now_ms)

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
        self._start_anim_timer()

    def hide(self) -> None:
        self.window.hide()
        self._visible = False
        self._stop_anim_timer()

    # ------------------------------------------------------------- animation
    def _start_anim_timer(self) -> None:
        self._stop_anim_timer()
        if self._animator is None:
            return
        self._anim_timer = GLib.timeout_add(_ANIM_TICK_MS, self._tick)

    def _stop_anim_timer(self) -> None:
        if self._anim_timer is not None:
            GLib.source_remove(self._anim_timer)
            self._anim_timer = None

    def _tick(self) -> bool:
        """GLib timeout callback: advance behavior + animator, redraw on change."""
        if not self._visible or self._animator is None:
            return False
        now_ms = time.monotonic() * 1000.0
        changed = False
        # The behavior engine owns state transitions; the animator owns frames.
        if self._behavior is not None:
            next_state = self._behavior.tick(now_ms)
            if next_state is not None and self._animator.set_state(next_state, now_ms):
                changed = True
        # --- M4: Pomodoro drives the behavior override (working / resting).
        # BehaviorEngine.set_override records the override even while forced
        # sleep is active (returning None), so a Pomodoro never wakes a
        # locked screen yet seamlessly restores working/resting on `state
        # wake` when a Pomodoro is active.
        if self._pomodoro is not None:
            signal = self._pomodoro.tick(now_ms)
            phase = self._pomodoro.phase
            phase_changed = phase != self._last_pomo_phase
            new_override: str | None = None
            apply_override = False
            if signal in (SIGNAL_WORKING, SIGNAL_RESTING):
                # Timer expiry transition: work started or a break began.
                new_override, apply_override = signal, True
                if not self._behavior.sleep_forced:
                    if phase == PHASE_WORK:
                        notify(
                            "desklet-pet: pomodoro",
                            "Break over — back to work!",
                        )
                    elif phase == PHASE_SHORT_BREAK:
                        notify(
                            "desklet-pet: pomodoro",
                            "Short break — step away for a few minutes.",
                        )
                    elif phase == PHASE_LONG_BREAK:
                        notify(
                            "desklet-pet: pomodoro",
                            "Long break — well done, take a longer rest.",
                        )
            elif phase_changed and phase in (PHASE_PAUSED, PHASE_STOPPED):
                # Paused: drop the fox to idle. Stopped: clear the override
                # exactly once, so manual `state working` previews survive.
                new_override, apply_override = None, True

            if apply_override:
                new_state = self._behavior.set_override(new_override, now_ms)
                if new_state is not None and self._animator.set_state(new_state, now_ms):
                    changed = True
            self._last_pomo_phase = phase
        # --- M4: reminders / wellness check-ins (quiet while locked/paused).
        # Reminders run on wall-clock epoch ms (see __init__), independent of
        # the monotonic clock used by the animator, behavior and pomodoro.
        if self._reminders is not None:
            wall_ms = time.time() * 1000.0
            sleeping = self._behavior is not None and self._behavior.sleep_forced
            self._reminders.set_quiet(
                sleeping or self._pomodoro.phase == "paused", wall_ms
            )
            for name in self._reminders.tick(wall_ms):
                self._notify_reminder(name)
        if self._animator.advance(now_ms):
            changed = True
        if changed:
            self.drawing_area.queue_draw()
        # Keep ticking while visible; stop when hidden.
        return self._visible

    def _notify_reminder(self, name: str) -> None:
        """Fire a desktop notification for a due reminder and persist state."""
        label = name.capitalize()
        notify(f"desklet-pet: {label}", f"{label} check-in is due.")
        try:
            self._reminder_store.save(self._reminders.state())
        except Exception as exc:  # pragma: no cover - best-effort persist
            logger.warning("Failed to persist reminder state: %s", exc)

    # ------------------------------------------------------------------- draw
    def _on_draw(self, area, cr) -> bool:
        width = area.get_allocated_width()
        height = area.get_allocated_height()
        # Clear fully transparent every frame.
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0, 0, 0, 0)
        cr.paint()
        drawn = False
        if self._animator is not None and self._sprite is not None:
            state = self._animator.current_state or "idle"
            drawn = self._sprite.draw(
                cr, state, self._animator.current_frame, 0, 0
            )
        # Fall back to the M1 placeholder when the sprite is unavailable.
        if not drawn:
            self._draw_placeholder(cr, width, height)
        return False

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
        # Re-scale sprites when the integer scale changes (M2).
        self._scale = scale
        if self._sprite is not None:
            self._sprite.reload(scale)
        if self._visible:
            self.window.resize(*self._size)

    def set_state(self, name: str) -> bool:
        """Switch the live animation state (used by the ``state`` CLI subcommand)."""
        if self._animator is None:
            return False
        changed = self._animator.set_state(name, time.monotonic() * 1000.0)
        if changed:
            self.drawing_area.queue_draw()
            if self._visible and self._anim_timer is None:
                self._start_anim_timer()
        return changed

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
        self._drag_press_root = self._drag_start_root
        self._drag_moved = False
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
        if not self._drag_moved and (
            abs(dx) > _CLICK_THRESHOLD_PX or abs(dy) > _CLICK_THRESHOLD_PX
        ):
            self._drag_moved = True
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
        was_dragging = self._dragging
        moved = self._drag_moved
        press_root = self._drag_press_root
        self._dragging = False
        self._drag_press_root = None
        self._drag_moved = False

        if was_dragging and moved and self._drag_margins is not None:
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

        # Short click (left release without a drag) pets the fox; dragging the
        # fox never triggers a reaction.
        if (
            press_root is not None
            and not moved
            and not self._click_through
            and self._behavior is not None
            and self._animator is not None
        ):
            now_ms = time.monotonic() * 1000.0
            new_state = self._behavior.on_pet(now_ms)
            if new_state is not None and self._animator.set_state(new_state, now_ms):
                self.drawing_area.queue_draw()
                if self._visible and self._anim_timer is None:
                    self._start_anim_timer()
        return True

    def _persist_margins(self) -> None:
        try:
            self.settings.save()
        except Exception as exc:  # pragma: no cover - best-effort
            logger.warning("Failed to persist drag position: %s", exc)
