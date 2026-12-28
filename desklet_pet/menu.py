"""Quick menu contents and actions (M5/M6).

Builds a polished dark-card quick menu that lives on the dedicated
``desklet-pet-menu`` layer surface (see ``menu_surface.py``) and wires every
button to the running feature engines. Pure behaviour is delegated to the
stdlib feature modules; this module only owns GTK widgets.

The menu is rebuilt on every ``show`` so the displayed state is always live;
a refresh timer (driven by the surface) keeps the Pomodoro countdown, the
wellness readout and the Pomodoro action-button row live while open.
"""

from __future__ import annotations

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")

import time

from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from desklet_pet.features.pomodoro import (
    PHASE_LONG_BREAK,
    PHASE_PAUSED,
    PHASE_SHORT_BREAK,
    PHASE_STOPPED,
    PHASE_WORK,
    format_badge,
)
from desklet_pet.features.todo import TodoStore
from desklet_pet.features.wellness import CATEGORIES, WellnessTracker

_PHASE_LABELS = {
    PHASE_WORK: "Work",
    PHASE_SHORT_BREAK: "Break",
    PHASE_LONG_BREAK: "Break",
    PHASE_PAUSED: "Paused",
    PHASE_STOPPED: "Stopped",
}

_ANCHOR_LABELS = (
    ("TL", "top-left"),
    ("TR", "top-right"),
    ("BL", "bottom-left"),
    ("BR", "bottom-right"),
)

_CARD_WIDTH = 320

# GTK 3 CSS for the polished dark-card menu. Only properties supported by
# GTK 3 are used; all colours are explicit RGBA so the card is legible on any
# compositor theme.
_CSS = b"""
.card {
    background-color: rgba(22, 23, 30, 0.94);
    border: 1px solid rgba(255, 255, 255, 0.10);
    border-radius: 14px;
}
.section-header {
    font-size: 9px;
    color: rgba(255, 255, 255, 0.55);
}
.pomo-label {
    font-size: 13px;
    font-weight: bold;
    color: rgba(255, 255, 255, 0.95);
}
.score-badge {
    background-color: rgba(255, 255, 255, 0.06);
    border-radius: 8px;
    padding: 2px 8px;
    font-weight: bold;
    font-size: 11px;
    color: rgba(255, 255, 255, 0.80);
}
.divider {
    min-height: 1px;
    background-color: rgba(255, 255, 255, 0.08);
}
.muted {
    font-size: 9px;
    color: rgba(255, 255, 255, 0.5);
}
.btn {
    border-radius: 8px;
    border: 1px solid rgba(255, 255, 255, 0.12);
    background-color: rgba(255, 255, 255, 0.05);
    color: rgba(255, 255, 255, 0.90);
    font-size: 10px;
    padding: 4px 10px;
    min-height: 24px;
}
.btn:hover {
    background-color: rgba(255, 255, 255, 0.12);
}
.btn:active {
    background-color: rgba(255, 255, 255, 0.20);
}
.btn.accent {
    background-color: #e07a38;
    color: #ffffff;
    border: 1px solid #e07a38;
}
.btn.accent:hover {
    background-color: #ea8a50;
}
.btn.ghost {
    background-color: transparent;
    border: 1px solid rgba(255, 255, 255, 0.10);
    color: rgba(255, 255, 255, 0.65);
}
.btn.ghost:hover {
    background-color: rgba(255, 255, 255, 0.08);
    color: rgba(255, 255, 255, 0.95);
}
.btn.active {
    background-color: rgba(224, 122, 56, 0.20);
    border: 1px solid rgba(224, 122, 56, 0.55);
    color: #e07a38;
}
"""

_CSS_INSTALLED = False


def _install_css() -> None:
    """Install the card CSS once per process (application priority)."""
    global _CSS_INSTALLED
    if _CSS_INSTALLED:
        return
    provider = Gtk.CssProvider()
    try:
        provider.load_from_data(_CSS)
        screen = Gdk.Screen.get_default()
        if screen is not None:
            Gtk.StyleContext.add_provider_for_screen(
                screen,
                provider,
                Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
            )
    except Exception:
        # CSS is cosmetic; never fail the menu because of it.
        pass
    _CSS_INSTALLED = True


class QuickMenu:
    """The quick-menu contents, rebuilt on every ``show``.

    Buttons act on the live engines directly so the menu always reflects the
    current state when it opens; a refresh timer (driven by the surface)
    keeps the Pomodoro countdown, wellness labels and Pomodoro action-button
    row live while open.
    """

    def __init__(self, surface, fox, on_settings, on_quit) -> None:
        self.surface = surface
        self.fox = fox
        self.settings = fox.settings
        self._behavior = fox._behavior
        self._pomodoro = fox._pomodoro
        self._reminders = fox._reminders
        self._wellness = fox._wellness
        self._todo = fox._todo
        self._reminder_store = fox._reminder_store
        self._wellness_store = fox._wellness_store
        self._on_settings = on_settings
        self._on_quit = on_quit

        self._pomo_label = None
        self._pomo_buttons: dict = {}
        self._pomo_grid = None
        self._pomo_wrapper = None
        self._last_pomo_phase = None
        self._wellness_score = None
        self._wellness_next = None
        self._todo_rows: dict = {}
        self._todo_entry = None
        self._click_button = None
        self._anchor_buttons: dict = {}
        self._updating = False

    # ------------------------------------------------------------------ build
    def build(self, box) -> None:
        """(Re)build every widget inside *box* (cleared first)."""
        for child in list(box):
            box.remove(child)
        self._pomo_buttons = {}
        self._todo_rows = {}
        self._updating = False

        _install_css()

        # Dark rounded card containing every section.
        card = Gtk.EventBox()
        card.get_style_context().add_class("card")
        card.set_above_child(False)
        card.set_size_request(_CARD_WIDTH, -1)

        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        inner.set_border_width(14)

        # ---- Pomodoro
        inner.pack_start(self._section_header("Pomodoro"), False, False, 0)
        self._pomo_label = Gtk.Label(label="Stopped")
        self._pomo_label.set_xalign(0)
        self._pomo_label.get_style_context().add_class("pomo-label")

        self._pomo_wrapper = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self._pomo_wrapper.pack_start(self._pomo_label, False, False, 0)
        phase = self._pomodoro.phase
        self._pomo_grid = self._build_pomo_grid(phase)
        self._pomo_wrapper.pack_start(self._pomo_grid, False, False, 0)
        self._last_pomo_phase = phase
        inner.pack_start(self._pomo_wrapper, False, False, 0)

        inner.pack_start(self._divider(), False, False, 0)

        # ---- Wellness & reminders
        inner.pack_start(self._section_header("Wellness"), False, False, 0)
        self._wellness_score = Gtk.Label(label="Score 100")
        self._wellness_score.get_style_context().add_class("score-badge")
        inner.pack_start(self._wellness_score, False, False, 0)

        wgrid = Gtk.Grid()
        wgrid.set_column_spacing(8)
        wgrid.set_row_spacing(8)
        col = 0
        for name in ("water", "eyes", "stretch"):
            label = name.capitalize() + (" (20-20-20)" if name == "eyes" else "")
            button = Gtk.Button(label=label)
            button.connect("clicked", lambda *_, n=name: self._do_wellness_checkin(n))
            button.get_style_context().add_class("btn")
            wgrid.attach(button, col, 0, 1, 1)
            col += 1
            if col == 3:
                col = 0
        inner.pack_start(wgrid, False, False, 0)
        self._wellness_next = Gtk.Label(label="Next: --")
        self._wellness_next.set_xalign(0)
        self._wellness_next.get_style_context().add_class("muted")
        inner.pack_start(self._wellness_next, False, False, 0)

        inner.pack_start(self._divider(), False, False, 0)

        # ---- Todo
        inner.pack_start(self._section_header("Todo"), False, False, 0)
        self._todo_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self._rebuild_todo_rows()
        inner.pack_start(self._todo_box, False, False, 0)
        add_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        self._todo_entry = Gtk.Entry()
        self._todo_entry.set_placeholder_text("New task…")
        self._todo_entry.set_width_chars(14)
        self._todo_entry.connect("activate", self._do_todo_add)
        add_button = Gtk.Button(label="Add")
        add_button.connect("clicked", lambda *_: self._do_todo_add())
        add_button.get_style_context().add_class("btn")
        add_button.get_style_context().add_class("accent")
        add_row.pack_start(self._todo_entry, True, True, 0)
        add_row.pack_start(add_button, False, False, 0)
        inner.pack_start(add_row, False, False, 0)

        inner.pack_start(self._divider(), False, False, 0)

        # ---- Controls
        inner.pack_start(self._section_header("Controls"), False, False, 0)
        anchor_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
        current_anchor = str(self.settings.get("anchor", "bottom-right"))
        self._anchor_buttons = {}
        for label, anchor in _ANCHOR_LABELS:
            button = Gtk.Button(label=label)
            button.connect("clicked", lambda *_, a=anchor: self._do_anchor(a))
            button.get_style_context().add_class("btn")
            if anchor == current_anchor:
                button.get_style_context().add_class("active")
            self._anchor_buttons[anchor] = button
            anchor_row.pack_start(button, False, False, 0)
        inner.pack_start(anchor_row, False, False, 0)

        cgrid = Gtk.Grid()
        cgrid.set_column_spacing(6)
        cgrid.set_row_spacing(6)
        self._click_button = Gtk.Button(label="Click-through: off")
        self._click_button.connect("clicked", self._do_click_through)
        self._click_button.get_style_context().add_class("btn")
        cgrid.attach(self._click_button, 0, 0, 1, 1)
        settings_button = Gtk.Button(label="Settings…")
        settings_button.connect("clicked", lambda *_: self._on_settings())
        settings_button.get_style_context().add_class("btn")
        settings_button.get_style_context().add_class("ghost")
        cgrid.attach(settings_button, 1, 0, 1, 1)
        hide_button = Gtk.Button(label="Hide")
        hide_button.connect("clicked", lambda *_: self.surface.hide())
        hide_button.get_style_context().add_class("btn")
        hide_button.get_style_context().add_class("ghost")
        cgrid.attach(hide_button, 0, 1, 1, 1)
        quit_button = Gtk.Button(label="Quit")
        quit_button.connect("clicked", lambda *_: self._on_quit())
        quit_button.get_style_context().add_class("btn")
        quit_button.get_style_context().add_class("ghost")
        cgrid.attach(quit_button, 1, 1, 1, 1)
        inner.pack_start(cgrid, False, False, 0)

        card.add(inner)
        box.pack_start(card, True, True, 0)

        self.refresh()

    # ---------------------------------------------------------------- sections
    def _section_header(self, title: str) -> Gtk.Label:
        """Muted uppercase micro-header for a section."""
        label = Gtk.Label(label=GLib.markup_escape_text(title).upper())
        label.set_xalign(0)
        label.get_style_context().add_class("section-header")
        return label

    def _divider(self) -> Gtk.Box:
        divider = Gtk.Box()
        divider.set_size_request(-1, 1)
        divider.get_style_context().add_class("divider")
        return divider

    @staticmethod
    def pomo_button_specs(phase: str) -> list[tuple[str, str, bool, bool]]:
        """Pomodoro action buttons for *phase*.

        Returns a list of ``(label, handler, accent, ghost)`` tuples:

        * ``stopped`` -> ``Start``
        * ``work`` / ``short_break`` / ``long_break`` -> ``Pause``, ``Skip``, ``Reset``
        * ``paused`` -> ``Resume``, ``Skip``, ``Reset``
        """
        if phase == PHASE_STOPPED:
            return [("Start", "_do_pomo_start", True, False)]
        if phase == PHASE_PAUSED:
            return [
                ("Resume", "_do_pomo_resume", True, False),
                ("Skip", "_do_pomo_skip", False, True),
                ("Reset", "_do_pomo_reset", False, True),
            ]
        # PHASE_WORK / PHASE_SHORT_BREAK / PHASE_LONG_BREAK
        return [
            ("Pause", "_do_pomo_pause", True, False),
            ("Skip", "_do_pomo_skip", False, True),
            ("Reset", "_do_pomo_reset", False, True),
        ]

    def _build_pomo_grid(self, phase) -> Gtk.Grid:
        """Build the Pomodoro action button row for *phase*."""
        grid = Gtk.Grid()
        grid.set_column_spacing(6)
        grid.set_row_spacing(6)
        for row, (label, callback, accent, ghost) in enumerate(
            self.pomo_button_specs(phase)
        ):
            self._pomo_button(
                grid, label, getattr(self, callback), row, 0,
                accent=accent, ghost=ghost,
            )
        return grid

    def _pomo_button(self, grid, label, callback, row, col, accent=False, ghost=False) -> None:
        button = Gtk.Button(label=label)
        button.connect("clicked", lambda *_: callback())
        button.get_style_context().add_class("btn")
        if accent:
            button.get_style_context().add_class("accent")
        if ghost:
            button.get_style_context().add_class("ghost")
        key = label.lower()
        self._pomo_buttons[key] = button
        grid.attach(button, col, row, 1, 1)

    def refresh_pomo_buttons(self) -> None:
        """Swap the Pomodoro button row when the phase changes.

        Called by every Pomodoro button handler right after mutating the
        engine, and from :meth:`refresh` so external transitions (timer
        expiry, CLI ``pomo`` commands while the menu is open) swap the row
        live instead of waiting for the menu to be reopened.
        """
        if self._pomo_wrapper is None:
            return
        phase = self._pomodoro.phase
        if phase == self._last_pomo_phase:
            return
        old_grid = self._pomo_grid
        self._pomo_wrapper.remove(old_grid)
        new_grid = self._build_pomo_grid(phase)
        self._pomo_wrapper.pack_start(new_grid, False, False, 0)
        new_grid.show_all()
        self._pomo_grid = new_grid
        self._last_pomo_phase = phase

    # ---------------------------------------------------------------- refresh
    def refresh(self) -> None:
        """Update live labels / sensitivity (called once per second while open)."""
        self._updating = True
        try:
            now_ms = time.monotonic() * 1000.0
            wall_ms = time.time() * 1000.0
            phase = self._pomodoro.phase
            badge = format_badge(self._pomodoro, now_ms)
            if phase == PHASE_STOPPED:
                self._pomo_label.set_text("Stopped")
            else:
                self._pomo_label.set_text(f"{_PHASE_LABELS[phase]} · {badge}")

            # External phase transitions swap the button row live.
            self.refresh_pomo_buttons()

            running = phase in (PHASE_WORK, PHASE_SHORT_BREAK, PHASE_LONG_BREAK)
            start_button = self._pomo_buttons.get("start")
            if start_button is not None:
                start_button.set_sensitive(phase == PHASE_STOPPED)
            resume_button = self._pomo_buttons.get("resume")
            if resume_button is not None:
                resume_button.set_sensitive(phase == PHASE_PAUSED)
            pause_skip_reset = running or phase == PHASE_PAUSED
            for verb in ("pause", "skip", "reset"):
                button = self._pomo_buttons.get(verb)
                if button is not None:
                    button.set_sensitive(pause_skip_reset)

            status = self._wellness.status()
            self._wellness_score.set_text(f"Score {int(status['score'])}")
            dues = []
            for name in self._reminders.names():
                next_due = self._reminders.next_due(name)
                if next_due is None:
                    continue
                left = max(0.0, next_due - wall_ms)
                minutes, seconds = divmod(int(left // 1000), 60)
                dues.append(f"{name.capitalize()} {minutes:02d}:{seconds:02d}")
            if dues:
                self._wellness_next.set_text("Next: " + "  ·  ".join(dues))
            else:
                self._wellness_next.set_text("Next: --")

            for item_id, check in self._todo_rows.items():
                item = self._todo.find(item_id)
                if item is not None:
                    check.set_active(item.done)

            # Keep the Click-through label and anchor highlight in sync even
            # when settings changed from outside (CLI / settings window)
            # while the menu is open.
            click_on = bool(self.settings.get("click_through", False))
            self._click_button.set_label(
                f"Click-through: {'on' if click_on else 'off'}"
            )
            current_anchor = str(self.settings.get("anchor", "bottom-right"))
            for anchor, button in self._anchor_buttons.items():
                context = button.get_style_context()
                is_active = anchor == current_anchor
                if is_active and not context.has_class("active"):
                    context.add_class("active")
                elif not is_active and context.has_class("active"):
                    context.remove_class("active")
        finally:
            self._updating = False

    # ---------------------------------------------------------------- todo UI
    def _rebuild_todo_rows(self) -> None:
        for child in list(self._todo_box):
            self._todo_box.remove(child)
        self._todo_rows = {}
        for item in self._todo.list():
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            check = Gtk.CheckButton(label=self._todo_label(item))
            check.set_active(item.done)
            check.connect("toggled", lambda *_, i=item.id: self._do_todo_toggle(i))
            self._todo_rows[item.id] = check
            row.pack_start(check, True, True, 0)
            delete = Gtk.Button(label="Del")
            delete.connect("clicked", lambda *_, i=item.id: self._do_todo_delete(i))
            delete.get_style_context().add_class("btn")
            delete.get_style_context().add_class("ghost")
            row.pack_start(delete, False, False, 0)
            self._todo_box.pack_start(row, False, False, 0)

    @staticmethod
    def _todo_label(item) -> str:
        due = f" [due {item.due}]" if item.due else ""
        return f"{item.text}{due}"

    # ---------------------------------------------------------------- actions
    def _do_pomo_start(self) -> None:
        now_ms = time.monotonic() * 1000.0
        signal = self._pomodoro.start(now_ms)
        if signal is not None:
            new_state = self._behavior.set_override(signal, now_ms)
            if new_state is not None:
                self.fox.set_state(new_state)
        self.refresh_pomo_buttons()
        self.refresh()

    def _do_pomo_pause(self) -> None:
        now_ms = time.monotonic() * 1000.0
        self._pomodoro.pause(now_ms)
        new_state = self._behavior.set_override(None, now_ms)
        if new_state is not None:
            self.fox.set_state(new_state)
        self.refresh_pomo_buttons()
        self.refresh()

    def _do_pomo_resume(self) -> None:
        now_ms = time.monotonic() * 1000.0
        self._pomodoro.resume(now_ms)
        self.refresh_pomo_buttons()
        self.refresh()

    def _do_pomo_skip(self) -> None:
        now_ms = time.monotonic() * 1000.0
        signal = self._pomodoro.skip(now_ms)
        if signal is not None:
            new_state = self._behavior.set_override(signal, now_ms)
            if new_state is not None:
                self.fox.set_state(new_state)
        self.refresh_pomo_buttons()
        self.refresh()

    def _do_pomo_reset(self) -> None:
        now_ms = time.monotonic() * 1000.0
        self._pomodoro.reset(now_ms)
        new_state = self._behavior.set_override(None, now_ms)
        if new_state is not None:
            self.fox.set_state(new_state)
        self.refresh_pomo_buttons()
        self.refresh()

    def _do_wellness_checkin(self, name: str) -> None:
        wall_ms = time.time() * 1000.0
        self._wellness.check_in(name, wall_ms)
        self._reminders.ack(name, wall_ms)
        self._reminder_store.save(self._reminders.state())
        self._wellness_store.save(self._wellness.state())
        self.refresh()

    def _do_todo_add(self) -> None:
        text = (self._todo_entry.get_text() or "").strip()
        if not text:
            return
        self._todo.add(text, now_ms=time.time() * 1000.0)
        self._todo_entry.set_text("")
        self._rebuild_todo_rows()
        self.refresh()

    def _do_todo_toggle(self, item_id: int) -> None:
        if self._updating:
            return
        wall_ms = time.time() * 1000.0
        newly_done = self._todo.toggle(item_id, wall_ms)
        if newly_done is None:
            return
        # Completing a task triggers a non-forced happy reaction: ignored by
        # the behavior engine while the screen is locked (sleep_forced).
        mono_ms = time.monotonic() * 1000.0
        new_state = self._behavior.on_pet(mono_ms)
        if new_state is not None:
            self.fox.set_state(new_state)
        self._rebuild_todo_rows()
        self.refresh()

    def _do_todo_delete(self, item_id: int) -> None:
        self._todo.delete(item_id)
        self._rebuild_todo_rows()
        self.refresh()

    def _do_anchor(self, anchor: str) -> None:
        self.settings["anchor"] = anchor
        self.fox.apply_settings(self.settings)
        self.surface._apply_geometry()
        self.build(self.surface.box)

    def _do_click_through(self, button) -> None:
        self.fox.toggle_click_through()
        self._click_button.set_label(
            f"Click-through: {'on' if self.fox.settings.get('click_through') else 'off'}"
        )
