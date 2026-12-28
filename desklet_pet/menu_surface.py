"""Quick-menu surface (M1 stub): second GtkLayerShell surface, namespace "desklet-pet-menu"."""

from __future__ import annotations

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
gi.require_version("GtkLayerShell", "0.1")

from gi.repository import Gdk, Gtk, GtkLayerShell  # noqa: E402

from desklet_pet.settings import Settings

_ANCHOR_LABELS = (
    ("TL", "top-left"),
    ("TR", "top-right"),
    ("BL", "bottom-left"),
    ("BR", "bottom-right"),
)

_ALL_EDGES = (
    GtkLayerShell.Edge.LEFT,
    GtkLayerShell.Edge.RIGHT,
    GtkLayerShell.Edge.TOP,
    GtkLayerShell.Edge.BOTTOM,
)

_GAP_PX = 8


class MenuSurface:
    """Stub quick menu on the dedicated second layer surface."""

    def __init__(self, settings: Settings, fox) -> None:
        self.settings = settings
        self.fox = fox
        self._visible = False
        self._had_focus = False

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

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_border_width(8)
        self.window.add(box)

        self.click_button = Gtk.Button(label="Click-through: off")
        self.click_button.connect("clicked", self._on_click_through)
        box.pack_start(self.click_button, True, True, 0)

        anchor_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        for label, anchor in _ANCHOR_LABELS:
            button = Gtk.Button(label=label)
            button.connect("clicked", self._on_anchor, anchor)
            anchor_box.pack_start(button, True, True, 0)
        box.pack_start(anchor_box, True, True, 0)

        close = Gtk.Button(label="Close")
        close.connect("clicked", lambda *_: self.hide())
        box.pack_start(close, True, True, 0)

        self.window.connect("key-press-event", self._on_key_press)
        self.window.connect("focus-in-event", self._on_focus_in)
        self.window.connect("focus-out-event", self._on_focus_out)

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
                    GtkLayerShell.set_margin(self.window, edge, margin_y + fox_h + _GAP_PX)
            else:
                GtkLayerShell.set_margin(self.window, edge, 0)

    def _sync_click_label(self) -> None:
        enabled = bool(self.fox.settings.get("click_through", False))
        self.click_button.set_label(f"Click-through: {'on' if enabled else 'off'}")

    # ------------------------------------------------------------------ show
    def show(self) -> None:
        self._apply_geometry()
        self._sync_click_label()
        self._had_focus = False
        GtkLayerShell.set_keyboard_mode(
            self.window, GtkLayerShell.KeyboardMode.ON_DEMAND
        )
        self.window.show_all()
        self.window.present()
        self._visible = True

    def hide(self) -> None:
        self.window.hide()
        GtkLayerShell.set_keyboard_mode(self.window, GtkLayerShell.KeyboardMode.NONE)
        self._visible = False
        self._had_focus = False

    def toggle(self) -> None:
        if self._visible:
            self.hide()
        else:
            self.show()

    # ---------------------------------------------------------------- stubs
    def _on_click_through(self, button) -> None:
        self.fox.toggle_click_through()
        self._sync_click_label()

    def _on_anchor(self, button, anchor: str) -> None:
        self.settings["anchor"] = anchor
        self.fox.apply_settings(self.settings)
        self._apply_geometry()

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
        if self._had_focus:
            self.hide()
        return False
