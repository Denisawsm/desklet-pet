"""CLI bootstrap: Gtk.Application with HANDLES_COMMAND_LINE single-instance routing."""

from __future__ import annotations

import importlib.util
import os
import sys
import time


def main(argv: list[str] | None = None) -> int:
    args = sys.argv if argv is None else argv

    # Offline subcommand — handled before importing GTK / GI.
    if len(args) > 1 and args[1] == "pack-sprites":
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        script = os.path.join(repo_root, "scripts", "pack_sprites.py")
        spec = importlib.util.spec_from_file_location("pack_sprites", script)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.main(args[2:])

    import gi

    gi.require_version("Gdk", "3.0")
    gi.require_version("Gtk", "3.0")
    gi.require_version("GtkLayerShell", "0.1")

    from gi.repository import Gio, Gtk, GtkLayerShell

    if not GtkLayerShell.is_supported():
        print(
            "desklet-pet: compositor does not support wlr-layer-shell",
            file=sys.stderr,
        )
        return 1

    from desklet_pet.menu_surface import MenuSurface
    from desklet_pet.settings import Settings
    from desklet_pet.shell import FoxWindow

    class DeskletPetApplication(Gtk.Application):
        def __init__(self) -> None:
            super().__init__(
                application_id="dev.desklet_pet.App",
                flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE,
            )
            self.settings = Settings()
            self._window: FoxWindow | None = None
            self._menu: MenuSurface | None = None
            self._held = False

        def do_startup(self) -> None:
            Gtk.Application.do_startup(self)
            self._window = FoxWindow(self.settings)
            self._menu = MenuSurface(self.settings, self._window)
            self._window.on_menu_toggle = self._menu.toggle

        def do_command_line(self, command_line: Gio.CommandLine) -> int:
            cli_args = command_line.get_arguments()
            subcommand = cli_args[1] if len(cli_args) > 1 else "run"

            if subcommand == "run":
                if self._window is not None:
                    self._window.show()
                if not self._held:
                    self.hold()
                    self._held = True
                return 0

            if not self._held:
                command_line.printerr_literal(
                    f"desklet-pet: no running instance for '{subcommand}'\n"
                )
                return 1

            return self._route(subcommand, cli_args[2:], command_line)

        def _route(
            self,
            subcommand: str,
            rest: list[str],
            command_line: Gio.CommandLine,
        ) -> int:
            assert self._window is not None

            if subcommand == "toggle":
                if self._menu is not None:
                    self._menu.hide()
                self._window.toggle_visibility()
                return 0
            if subcommand == "click-through":
                self._window.toggle_click_through()
                return 0
            if subcommand == "menu":
                if self._menu is not None:
                    self._menu.toggle()
                return 0
            if subcommand == "state":
                valid = ("sleep", "wake", "idle", "happy", "working", "resting", "auto")
                if not rest or rest[0] not in valid:
                    command_line.printerr_literal(
                        f"desklet-pet: usage: desklet-pet state <{'|'.join(valid)}>\n"
                    )
                    return 2
                assert self._window is not None
                now_ms = time.monotonic() * 1000.0
                requested = rest[0]
                if requested == "sleep":
                    new_state = self._window._behavior.set_sleep(True, now_ms)
                elif requested == "wake":
                    new_state = self._window._behavior.set_sleep(False, now_ms)
                elif requested == "auto":
                    # Clear manual override so autonomous behavior resumes.
                    new_state = self._window._behavior.set_override(None, now_ms)
                else:
                    new_state = self._window._behavior.set_override(requested, now_ms)
                if new_state is not None:
                    self._window.set_state(new_state)
                command_line.print_literal(
                    f"desklet-pet: state -> {new_state or requested}\n"
                )
                return 0
            if subcommand == "reload":
                self.settings = Settings()
                self._window.apply_settings(self.settings)
                if self._menu is not None:
                    self._menu.settings = self.settings
                return 0
            if subcommand == "quit":
                if self._menu is not None:
                    self._menu.hide()
                if self._held:
                    self.release()
                    self._held = False
                self.quit()
                return 0
            if subcommand == "pomo":
                return self._pomo_route(rest, command_line)
            if subcommand == "remind":
                return self._remind_route(rest, command_line)

            command_line.printerr_literal(
                f"desklet-pet: unknown subcommand '{subcommand}'\n"
            )
            return 1

    # ------------------------------------------------------------------ pomo
        @staticmethod
        def _parse_flags(rest: list[str]) -> tuple[list[str], dict[str, str]]:
            flags: dict[str, str] = {}
            positionals: list[str] = []
            i = 0
            while i < len(rest):
                token = rest[i]
                if token.startswith("--"):
                    key, _, value = token[2:].partition("=")
                    if value:
                        flags[key] = value
                        i += 1
                    elif i + 1 < len(rest) and not rest[i + 1].startswith("-"):
                        flags[key] = rest[i + 1]
                        i += 2
                    else:
                        flags[key] = "true"
                        i += 1
                else:
                    positionals.append(token)
                    i += 1
            return positionals, flags

        def _pomo_route(self, rest: list[str], command_line) -> int:
            assert self._window is not None
            engine = self._window._pomodoro
            now_ms = time.monotonic() * 1000.0
            if not rest:
                command_line.printerr_literal(
                    "desklet-pet: usage: desklet-pet pomo <start|pause|resume|reset|skip|status>\n"
                    "       desklet-pet pomo start [minutes] [--work-min N] [--short-break-min N]\n"
                    "       [--long-break-min N] [--long-break-every N]\n"
                )
                return 2
            verb = rest[0]
            try:
                if verb == "start":
                    positionals, flags = self._parse_flags(rest[1:])
                    kwargs: dict[str, float | int] = {}
                    if positionals:
                        kwargs["work_min"] = float(positionals[0])
                    for flag, attr in (
                        ("work-min", "work_min"),
                        ("short-break-min", "short_break_min"),
                        ("long-break-min", "long_break_min"),
                    ):
                        if flag in flags:
                            kwargs[attr] = float(flags[flag])
                    if "long-break-every" in flags:
                        kwargs["long_break_every"] = int(flags["long-break-every"])
                    engine.start(now_ms, **kwargs)
                elif verb == "pause":
                    engine.pause(now_ms)
                elif verb == "resume":
                    engine.resume(now_ms)
                elif verb == "reset":
                    engine.reset(now_ms)
                elif verb == "skip":
                    engine.skip(now_ms)
                elif verb == "status":
                    pass
                else:
                    command_line.printerr_literal(f"desklet-pet: unknown pomo verb '{verb}'\n")
                    return 2
            except (TypeError, ValueError) as exc:
                command_line.printerr_literal(f"desklet-pet: invalid pomo arguments: {exc}\n")
                return 2
            command_line.print_literal(self._pomo_status_line(engine, now_ms) + "\n")
            return 0

        @staticmethod
        def _pomo_status_line(engine, now_ms: float) -> str:
            if engine.phase == "stopped":
                return f"desklet-pet: pomo stopped (sessions={engine.sessions})"
            minutes, seconds = divmod(int(engine.remaining(now_ms) // 1000), 60)
            return (
                f"desklet-pet: pomo {engine.phase} session={engine.sessions}"
                f" remaining={minutes:02d}:{seconds:02d}"
            )

        # ------------------------------------------------------------------ remind
        def _remind_route(self, rest: list[str], command_line) -> int:
            assert self._window is not None
            scheduler = self._window._reminders
            store = self._window._reminder_store
            now_ms = time.time() * 1000.0
            if not rest:
                lines = ["desklet-pet: reminders:"]
                for name in scheduler.names():
                    next_due = scheduler.next_due(name)
                    if next_due is None:
                        lines.append(f"  {name}: unconfigured")
                        continue
                    left = max(0.0, next_due - now_ms)
                    minutes, seconds = divmod(int(left // 1000), 60)
                    lines.append(f"  {name}: due in {minutes:02d}:{seconds:02d}")
                command_line.print_literal("\n".join(lines) + "\n")
                return 0
            if len(rest) < 2:
                command_line.printerr_literal(
                    "desklet-pet: usage: desklet-pet remind <ack|snooze> <name> [minutes]\n"
                )
                return 2
            verb, name = rest[0], rest[1]
            if verb == "ack":
                ok = scheduler.ack(name, now_ms)
            elif verb == "snooze":
                minutes = 5.0
                if len(rest) >= 3:
                    try:
                        minutes = float(rest[2])
                    except ValueError as exc:
                        command_line.printerr_literal(f"desklet-pet: invalid minutes: {exc}\n")
                        return 2
                ok = scheduler.snooze(name, now_ms, minutes)
            else:
                command_line.printerr_literal(f"desklet-pet: unknown remind verb '{verb}'\n")
                return 2
            if not ok:
                command_line.printerr_literal(f"desklet-pet: unknown reminder '{name}'\n")
                return 2
            store.save(scheduler.state())
            command_line.print_literal(f"desklet-pet: reminder '{name}' {verb}ed\n")
            return 0

    app = DeskletPetApplication()
    return app.run(args)
