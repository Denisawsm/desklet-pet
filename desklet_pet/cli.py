"""CLI bootstrap: Gtk.Application with HANDLES_COMMAND_LINE single-instance routing."""

from __future__ import annotations

import sys


def main(argv: list[str] | None = None) -> int:
    args = sys.argv if argv is None else argv

    # Offline subcommand — handled before importing GTK / GI.
    if len(args) > 1 and args[1] == "pack-sprites":
        print("desklet-pet: 'pack-sprites' arrives in M2 (scripts/pack_sprites.py)")
        return 0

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
                if not rest or rest[0] not in ("sleep", "wake"):
                    command_line.printerr_literal(
                        "desklet-pet: usage: desklet-pet state <sleep|wake>\n"
                    )
                    return 2
                command_line.print_literal(f"desklet-pet: state -> {rest[0]} (stub)\n")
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

            command_line.printerr_literal(
                f"desklet-pet: unknown subcommand '{subcommand}'\n"
            )
            return 1

    app = DeskletPetApplication()
    return app.run(args)
