"""GUI settings window (M5): normal GTK3 ``Gtk.Window`` preferences window.

A regular toplevel (never GtkLayerShell) so it gets ordinary typing,
scrolling and window management on Hyprland without touching the fox
surface's permanently-``NONE`` keyboard-interactivity policy.

Single instance: calling :meth:`open` while the window already exists focuses
the existing window instead of spawning a duplicate. Edits live in a working
copy; only ``Apply`` validates, writes ``config.json`` atomically and
live-reloads through the ``on_apply`` callback. ``Cancel`` / close discards
unsaved edits.
"""

from __future__ import annotations

import copy
import time

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")

from gi.repository import Gdk, Gtk  # noqa: E402

from desklet_pet.settings import DEFAULTS, Settings, VALID_ANCHORS


class SettingsWindow:
    """Tabbed preferences dialog (General / Behavior / Features)."""

    _instance: "SettingsWindow | None" = None

    def __init__(self, application, settings: Settings, on_apply) -> None:
        self._application = application
        self._settings = settings
        self._on_apply_callback = on_apply
        self._window = None
        self._data = copy.deepcopy(settings.to_dict())
        self._widgets: dict[str, object] = {}

    @classmethod
    def open(cls, application, settings: Settings, on_apply) -> "SettingsWindow":
        """Focus the existing window, or create and show a new one."""
        if cls._instance is not None:
            cls._instance._window.present()
            return cls._instance
        win = cls(application, settings, on_apply)
        cls._instance = win
        win._build()
        win._window.show_all()
        return win

    # ------------------------------------------------------------------ build
    def _build(self) -> None:
        window = Gtk.Window(title="Desklet Pet — Settings")
        window.set_destroy_with_parent(True)
        window.set_border_width(12)
        window.set_default_size(640, 520)
        window.connect("delete-event", lambda *_: (self._close(), True)[1])
        window.connect("destroy", lambda *_: self._on_destroy())
        window.connect("key-press-event", self._on_key_press)

        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        window.add(vbox)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scrolled.set_shadow_type(Gtk.ShadowType.NONE)
        vbox.pack_start(scrolled, True, True, 0)

        notebook = Gtk.Notebook()
        scrolled.add(notebook)

        notebook.append_page(self._general_tab(), Gtk.Label(label="General"))
        notebook.append_page(self._behavior_tab(), Gtk.Label(label="Behavior"))
        notebook.append_page(self._features_tab(), Gtk.Label(label="Features"))

        separator = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        vbox.pack_start(separator, False, False, 0)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        actions.set_halign(Gtk.Align.END)
        reset = Gtk.Button(label="Reset Defaults")
        reset.connect("clicked", self._on_reset)
        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda *_: self._close())
        apply = Gtk.Button(label="Apply")
        apply.connect("clicked", self._on_apply)
        try:
            apply.get_style_context().add_class("suggested-action")
        except Exception:
            pass
        actions.pack_end(apply, False, False, 0)
        actions.pack_end(cancel, False, False, 0)
        actions.pack_end(reset, False, False, 0)
        vbox.pack_start(actions, False, False, 0)

        self._window = window
        self._populate()

    # ---------------------------------------------------------------- tabs
    def _tab_box(self) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_border_width(6)
        return box

    def _section_grid(self, box: Gtk.Box, title: str) -> Gtk.Grid:
        label = Gtk.Label()
        label.set_markup(f"<b>{title}</b>")
        label.set_xalign(0)
        box.pack_start(label, False, False, 0)
        grid = Gtk.Grid()
        grid.set_column_spacing(12)
        grid.set_row_spacing(6)
        box.pack_start(grid, False, False, 0)
        return grid

    def _add_row(self, grid: Gtk.Grid, label_text: str, widget, row: int) -> None:
        label = Gtk.Label(label=label_text)
        label.set_xalign(0)
        label.set_tooltip_text(label_text)
        grid.attach(label, 0, row, 1, 1)
        grid.attach(widget, 1, row, 1, 1)

    def _general_tab(self) -> Gtk.Box:
        box = self._tab_box()
        grid = self._section_grid(box, "General")

        scale = Gtk.SpinButton.new_with_range(1, 4, 1)
        scale.set_digits(0)
        scale.set_value(int(self._data["scale"]))
        self._widget("scale", scale)
        self._add_row(grid, "Scale (1-4)", scale, 0)

        anchor = Gtk.ComboBoxText()
        for key, label in (
            ("top-left", "Top-left"),
            ("top-right", "Top-right"),
            ("bottom-left", "Bottom-left"),
            ("bottom-right", "Bottom-right"),
        ):
            anchor.append(key, label)
        anchor.set_active_id(self._data["anchor"])
        self._widget("anchor", anchor)
        self._add_row(grid, "Anchor", anchor, 1)

        margin_x = Gtk.SpinButton.new_with_range(0, 9999, 1)
        margin_x.set_digits(0)
        margin_x.set_value(int(self._data["margin_x"]))
        self._widget("margin_x", margin_x)
        self._add_row(grid, "Margin X", margin_x, 2)

        margin_y = Gtk.SpinButton.new_with_range(0, 9999, 1)
        margin_y.set_digits(0)
        margin_y.set_value(int(self._data["margin_y"]))
        self._widget("margin_y", margin_y)
        self._add_row(grid, "Margin Y", margin_y, 3)

        exclusive = Gtk.SpinButton.new_with_range(-1, 9999, 1)
        exclusive.set_digits(0)
        exclusive.set_value(int(self._data["exclusive_zone"]))
        self._widget("exclusive_zone", exclusive)
        self._add_row(grid, "Exclusive zone (-1 = overlap panels)", exclusive, 4)

        click_through = Gtk.CheckButton(label="Click-through (fox ignores clicks)")
        click_through.set_active(bool(self._data["click_through"]))
        self._widget("click_through", click_through)
        grid.attach(click_through, 0, 5, 2, 1)

        visible = Gtk.CheckButton(label="Fox visible")
        visible.set_active(bool(self._data["visible"]))
        self._widget("visible", visible)
        grid.attach(visible, 0, 6, 2, 1)

        show_pomo = Gtk.CheckButton(label="Show Pomodoro timer badge on the fox")
        show_pomo.set_active(bool(self._data["show_pomo_timer"]))
        self._widget("show_pomo_timer", show_pomo)
        grid.attach(show_pomo, 0, 7, 2, 1)
        return box

    def _behavior_tab(self) -> Gtk.Box:
        box = self._tab_box()
        grid = self._section_grid(box, "Behavior")

        autonomous = Gtk.CheckButton(label="Enable autonomous behavior (idle / sleep cycles)")
        autonomous.set_active(bool(self._data["autonomous_sleep"]))
        self._widget("autonomous_sleep", autonomous)
        grid.attach(autonomous, 0, 0, 2, 1)

        sleep_after = Gtk.SpinButton.new_with_range(0, 10080, 1)
        sleep_after.set_digits(0)
        sleep_after.set_value(float(self._data["sleep_after_min"]))
        self._widget("sleep_after_min", sleep_after)
        self._add_row(grid, "Autonomous sleep after (minutes, 0 = never)", sleep_after, 1)

        label = Gtk.Label(label="Manual preview state (applies to the live fox):")
        label.set_xalign(0)
        box.pack_start(label, False, False, 0)
        preview = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        for state in ("idle", "happy", "working", "resting", "sleep"):
            button = Gtk.Button(label=state)
            button.connect("clicked", lambda *_, s=state: self._preview_state(s))
            preview.pack_start(button, False, False, 0)
        box.pack_start(preview, False, False, 0)
        return box

    def _features_tab(self) -> Gtk.Box:
        box = self._tab_box()
        grid = self._section_grid(box, "Features")

        row = 0
        pomodoro = self._data["pomodoro"]
        for key, label_text, digits in (
            ("work_min", "Work (minutes)", 1),
            ("short_break_min", "Short break (minutes)", 1),
            ("long_break_min", "Long break (minutes)", 1),
        ):
            spin = Gtk.SpinButton.new_with_range(0.5, 480.0, 0.5)
            spin.set_digits(digits)
            spin.set_value(float(pomodoro[key]))
            self._widget(f"pomo_{key}", spin)
            self._add_row(grid, label_text, spin, row)
            row += 1
        every = Gtk.SpinButton.new_with_range(0, 99, 1)
        every.set_digits(0)
        every.set_value(int(pomodoro["long_break_every"]))
        self._widget("pomo_every", every)
        self._add_row(grid, "Long break every N sessions (0 = never)", every, row)
        row += 1

        reminders = self._data["reminders"]
        for key, label_text in (
            ("water_min", "Water interval (minutes)"),
            ("eyes_min", "Eyes / 20-20-20 interval (minutes)"),
            ("stretch_min", "Stretch interval (minutes)"),
        ):
            spin = Gtk.SpinButton.new_with_range(1, 10080, 1)
            spin.set_digits(0)
            spin.set_value(float(reminders[key]))
            self._widget(f"rem_{key}", spin)
            self._add_row(grid, label_text, spin, row)
            row += 1

        notifications = Gtk.CheckButton(label="Desktop notifications (notify-send)")
        notifications.set_active(bool(self._data["notifications"]))
        self._widget("notifications", notifications)
        grid.attach(notifications, 0, row, 2, 1)
        row += 1

        wellness = Gtk.CheckButton(label="Wellness tracking enabled")
        wellness.set_active(bool(self._data["wellness_enabled"]))
        self._widget("wellness_enabled", wellness)
        grid.attach(wellness, 0, row, 2, 1)
        row += 1

        todo = Gtk.CheckButton(label="Todo list enabled")
        todo.set_active(bool(self._data["todo_enabled"]))
        self._widget("todo_enabled", todo)
        grid.attach(todo, 0, row, 2, 1)
        return box

    # ---------------------------------------------------------------- widgets
    def _widget(self, key: str, widget) -> None:
        self._widgets[key] = widget

    # ---------------------------------------------------------------- actions
    def _on_reset(self, _button=None) -> None:
        self._data = copy.deepcopy(DEFAULTS)
        self._populate()

    def _read_values(self) -> dict[str, object]:
        w = self._widgets
        return {
            "scale": int(w["scale"].get_value()),
            "anchor": w["anchor"].get_active_id() or "bottom-right",
            "margin_x": int(w["margin_x"].get_value()),
            "margin_y": int(w["margin_y"].get_value()),
            "exclusive_zone": int(w["exclusive_zone"].get_value()),
            "click_through": bool(w["click_through"].get_active()),
            "visible": bool(w["visible"].get_active()),
            "show_pomo_timer": bool(w["show_pomo_timer"].get_active()),
            "autonomous_sleep": bool(w["autonomous_sleep"].get_active()),
            "sleep_after_min": float(w["sleep_after_min"].get_value()),
            "notifications": bool(w["notifications"].get_active()),
            "wellness_enabled": bool(w["wellness_enabled"].get_active()),
            "todo_enabled": bool(w["todo_enabled"].get_active()),
            "pomodoro": {
                "work_min": float(w["pomo_work_min"].get_value()),
                "short_break_min": float(w["pomo_short_break_min"].get_value()),
                "long_break_min": float(w["pomo_long_break_min"].get_value()),
                "long_break_every": int(w["pomo_every"].get_value()),
            },
            "reminders": {
                "water_min": float(w["rem_water_min"].get_value()),
                "eyes_min": float(w["rem_eyes_min"].get_value()),
                "stretch_min": float(w["rem_stretch_min"].get_value()),
            },
        }

    def _on_apply(self, _button=None) -> None:
        # GTK passes the clicked Gtk.Button as the first argument; we ignore it
        # and always pass a validated mapping (never a widget) to on_apply.
        data = self._read_values()
        if data["anchor"] not in VALID_ANCHORS:
            self._error("Invalid anchor preset")
            return
        settings = self._settings
        for key, value in data.items():
            existing = settings.get(key)
            if isinstance(value, dict) and isinstance(existing, dict):
                existing.update(value)
            else:
                settings[key] = value
        try:
            settings.save()
        except Exception as exc:  # pragma: no cover - filesystem
            self._error(f"Failed to save config: {exc}")
            return
        self._on_apply_callback(settings)
        self._close()

    def _close(self) -> None:
        if self._window is None:
            return
        window = self._window
        self._window = None
        window.destroy()

    def _on_destroy(self) -> None:
        type(self)._instance = None

    def _on_key_press(self, window, event) -> bool:
        if event.keyval == Gdk.KEY_Escape:
            self._close()
            return True
        return False

    def _preview_state(self, state: str) -> None:
        """Apply a manual override to the live fox (Behavior tab preview)."""
        window = getattr(self._application, "_window", None) if self._application else None
        behavior = getattr(window, "_behavior", None) if window is not None else None
        if behavior is None:
            return
        now_ms = time.monotonic() * 1000.0
        target = None if state == "idle" else state
        new_state = behavior.set_override(target, now_ms)
        if new_state is not None and window is not None:
            window.set_state(new_state)

    def _populate(self) -> None:
        for key, widget in self._widgets.items():
            data = self._data
            if key.startswith("pomo_"):
                inner = key[len("pomo_"):]
                if inner == "every":
                    inner = "long_break_every"
                widget.set_value(float(data["pomodoro"][inner]))
            elif key.startswith("rem_"):
                inner = key[len("rem_"):]
                widget.set_value(float(data["reminders"][inner]))
            elif key == "scale":
                widget.set_value(int(data["scale"]))
            elif key == "anchor":
                widget.set_active_id(data["anchor"])
            elif key in ("margin_x", "margin_y", "exclusive_zone", "sleep_after_min"):
                widget.set_value(float(data[key]))
            elif key.endswith("_through") or key in (
                "visible",
                "show_pomo_timer",
                "autonomous_sleep",
                "notifications",
                "wellness_enabled",
                "todo_enabled",
            ):
                widget.set_active(bool(data[key]))

    def _error(self, message: str) -> None:
        dialog = Gtk.MessageDialog(
            parent=self._window,
            flags=0,
            type=Gtk.MessageType.ERROR,
            buttons=Gtk.ButtonsType.OK,
            message=message,
        )
        dialog.run()
        dialog.destroy()
