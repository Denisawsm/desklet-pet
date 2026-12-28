"""Quick-menu surface (M1/M5): second GtkLayerShell surface, namespace "desklet-pet-menu".

The surface itself owns geometry, show/hide, keyboard interactivity
(``ON_DEMAND`` while open, ``NONE`` when closed) and dismissal on ``Escape``
or focus loss. Menu contents/actions live in ``desklet_pet.menu.QuickMenu``
and are rebuilt every time the menu opens so the displayed state is always
live. ``on_settings`` / ``on_quit`` are wired by the CLI (the surface has no
knowledge of the application instance).
"""

from __future__ import annotations

import gi
import time

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
gi.require_version("GtkLayerShell", "0.1")

from gi.repository import Gdk, Gtk, GtkLayerShell, GLib  # noqa: E402

from desklet_pet.menu import QuickMenu
from desklet_pet.settings import Settings

_ALL_EDGES = (
    GtkLayerShell.Edge.LEFT,
    GtkLayerShell.Edge.RIGHT,
    GtkLayerShell.Edge.TOP,
    GtkLayerShell.Edge.BOTTOM,
)

_GAP_PX = 8

# Refresh the live labels (Pomodoro countdown, wellness) once per second
# while the menu is open.
_REFRESH_MS = 1000

# After the menu maps, ignore focus-out for this grace period so Hyprland
# focus flicker during initial settlement never dismisses the menu.
_OPEN_GRACE_MS = 500


class MenuSurface:
    """Quick menu on the dedicated second layer surface."""

    def __init__(
        self,
        settings: Settings,
        fox,
        on_settings=None,
        on_quit=None,
    ) -> None:
        self.settings = settings
        self.fox = fox
        self._on_settings = on_settings
        self._on_quit = on_quit
        self._visible = False
        self._had_focus = False
        self._refresh_timer = None
        self._show_time = 0.0  # monotonic time the menu last opened

        self.window = Gtk.Window(title="desklet-pet-menu")
        self.window.set_decorated(False)
        self.window.set_skip_taskbar_hint(True)
        self.window.set_skip_pager_hint(True)
        self.window.set_resizable(False)
        self.window.set_accept_focus(True)
        self.window.set_focus_on_map(True)

        GtkLayerShell.init_for_window(self.window)
        GtkLayerShell.set_namespace(self.window, "desklet-pet-menu")
        GtkLayerShell.set_layer(self.window, GtkLayerShell.Layer.OVERLAY)
        GtkLayerShell.set_exclusive_zone(self.window, 0)
        GtkLayerShell.set_keyboard_mode(self.window, GtkLayerShell.KeyboardMode.NONE)
        self._apply_geometry()

        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.box.set_border_width(10)
        self.window.add(self.box)

        self.menu = QuickMenu(
            self, self.fox, self._open_settings, self._quit_app
        )
        self.window.connect("key-press-event", self._on_key_press)
        self.window.connect("focus-in-event", self._on_focus_in)
        self.window.connect("focus-out-event", self._on_focus_out)

    # ---------------------------------------------------------------- callbacks
    def _open_settings(self) -> None:
        if self._on_settings is not None:
            self._on_settings()

    def _quit_app(self) -> None:
        if self._on_quit is not None:
            self._on_quit()
        else:
            self.hide()

    # ---------------------------------------------------------------- geometry
    def _apply_geometry(self) -> None:
        """Mirror the fox's anchor/margins, offset vertically by fox height + gap."""
        edges = set(self.fox._preset_edges())
        margin_x = int(self.settings.get("margin_x", 24))
        margin_y = int(self.settings.get("margin_y", 24))
        fox_h = int(self.fox._size[1])

        for edge in _ALL_EDGES:
            GtkLayerShell.set_anchor(self.window, edge, edge in edges)
            if edge in edges:
                if edge in (GtkLayerShell.Edge.LEFT, GtkLayerShell.Edge.RIGHT):
                    GtkLayerShell.set_margin(self.window, edge, margin_x)
                else:
                    GtkLayerShell.set_margin(
                        self.window, edge, margin_y + fox_h + _GAP_PX
                    )
            else:
                GtkLayerShell.set_margin(self.window, edge, 0)

    # ------------------------------------------------------------------ show
    def show(self) -> None:
        self._apply_geometry()
        self._stop_refresh()
        for child in list(self.box):
            self.box.remove(child)
        self._had_focus = False
        self.menu.build(self.box)
        GtkLayerShell.set_keyboard_mode(
            self.window, GtkLayerShell.KeyboardMode.ON_DEMAND
        )
        self.window.show_all()
        self.window.present()
        self._visible = True
        self._show_time = time.monotonic()
        self._start_refresh()

    def hide(self) -> None:
        self._stop_refresh()
        self.window.hide()
        GtkLayerShell.set_keyboard_mode(self.window, GtkLayerShell.KeyboardMode.NONE)
        self._visible = False
        self._had_focus = False

    def toggle(self) -> None:
        if self._visible:
            self.hide()
        else:
            self.show()

    # --------------------------------------------------------------- live refresh
    def _start_refresh(self) -> None:
        self._stop_refresh()
        self._refresh_timer = GLib.timeout_add(_REFRESH_MS, self._refresh)

    def _stop_refresh(self) -> None:
        if self._refresh_timer is not None:
            GLib.source_remove(self._refresh_timer)
            self._refresh_timer = None

    def _refresh(self) -> bool:
        if not self._visible:
            return False
        self.menu.refresh()
        return True

    # ------------------------------------------------------------------- keys
    def _on_key_press(self, window, event) -> bool:
        if event.keyval == Gdk.KEY_Escape:
            self.hide()
            return True
        return False

    def _on_focus_in(self, window, event) -> bool:
        self._had_focus = True
        return False

    def _on_focus_out(self, window, event) -> bool:
        # Only dismiss once the menu has had time to settle; Hyprland can fire
        # focus-out during initial map before the surface is stable. The menu
        # otherwise stays open until Escape, a closing button, or a genuine
        # focus loss after the grace period.
        if self._had_focus and (time.monotonic() - self._show_time) * 1000.0 > _OPEN_GRACE_MS:
            self.hide()
        return False
