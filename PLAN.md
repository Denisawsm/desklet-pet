# Desklet Pet — Implementation Plan

**Goal:** An ergonomic, pixelated black-fox desklet pet for Arch Linux + Hyprland (Wayland) with custom animations, reminders, pomodoro (with an on-pet countdown pill), wellness tracking, a todo list, a compact quick menu, and a GUI settings window.

**Status:** M1–M4 complete and verified live. Moving into M5.

## 1. Constraints & design decisions (lock these before coding)

| Constraint | Decision |
| --- | --- |
| Platform | Arch Linux, Hyprland 0.57 (Lua config only — legacy `.conf` and `hyprctl keyword` removed), Wayland only — no X11, no `xdotool`/`wmctrl` |
| Language | Python 3.14 + PyGObject 3.58 (both confirmed present) |
| UI toolkit | GTK3 + `GtkLayerShell` 0.1 (confirmed importable). GTK4 layer-shell typelib is **not** installed; `gtk4-layer-shell` exists in Arch `extra` only as a future migration path off GTK3 |
| Drawing | Cairo via PyGObject (`python-cairo` installed); `cairo.FILTER_NEAREST` for crisp pixel art; do not rely on `ANTIALIAS_NONE` for image scaling |
| IPC / CLI | `Gtk.Application` with `Gio.ApplicationFlags.HANDLES_COMMAND_LINE` — single-instance, zero extra threads |
| Storage | XDG paths: `~/.config/desklet-pet/config.json`, `~/.local/share/desklet-pet/*.json`; atomic writes (`.tmp` + `os.replace`); `schema_version` field |
| Hyprland integration | `hyprctl` via `Gio.Subprocess` only (non-blocking, no zombie `Popen`); idle/sleep via `hypridle.conf` hooks; DPMS via `hyprctl` strictly for screen-power status |
| Notifications | `notify-send` (non-blocking) or `Gio.DBus` (`org.freedesktop.Notifications`), falling back to `hyprctl notify` for simple toasts; never block the main loop |
| Timers | Monotonic ms (`time.monotonic() * 1000.0`) for `animator`/`behavior`/`pomodoro` runtime; wall-clock epoch ms (`time.time() * 1000.0`) for persisted `reminders`, `wellness`, and `todo` due times |
| Focus policy | Never steals keyboard focus (`keyboard-interactivity = none` on the fox surface; `nofocus` is a Hyprland window rule, not a layer rule — do not use it here) |
| CPU budget | Redraw only on frame/state/timer-badge change; tiny drawing area; sleep timers when idle |

**Locked decisions:**

1. **Quick-menu focus:** dedicated second layer surface (`desklet-pet-menu`) with `ON_DEMAND` keyboard interactivity while open; the fox surface stays permanently `NONE`.
2. **Settings GUI:** opened from the quick menu or `desklet-pet settings` as a normal GTK3 preferences window (takes focus only while open, closes cleanly with `Escape` or `Close`, and never affects the fox surface's `NONE` focus policy). Writes atomically to `~/.config/desklet-pet/config.json` and applies changes live.
3. **Visible Pomodoro timer:** compact rounded pill badge (`MM:SS`) rendered inside the fox surface's single Cairo `def _on_draw` (above sprite on `bottom-*` anchors, below on `top-*` anchors). Hidden when `stopped`, during `sleep_forced`, or when `show_pomo_timer` is `false`. Cached so Cairo only redraws when `(phase, mm_ss_text, visible)` changes.
4. **Default anchor:** bottom-right.
5. **Exclusive zone:** `0` default (`-1` opt-in "overlap panels" setting).
6. **Click-through default:** `false` (off).
7. **Placeholder art:** procedural 32×32 PNG generator inside `scripts/pack_sprites.py`.
8. **IPC:** `Gtk.Application` with `Gio.ApplicationFlags.HANDLES_COMMAND_LINE` (local argv routing).

**Aesthetic:** black fox, pixel art, crisp edges (no bilinear blur), transparent background, optional integer scaling (1×–4×) so it looks sharp on any monitor. Menu, timer pill, settings window, and notifications use high-contrast colors readable on Hyprland's dark themes. Fractional monitor scales (1.25× / 1.5×) still cause compositor resampling blur — true pixel perfection requires integer monitor scale.

## 2. Suggested feature set (scope)

**Core (ship these):**

1. **Sprite/animation engine** — idle loop (breathe, blink, tail flick), state machine (`idle` → `sleep` → `happy` → `working` → `resting`)
2. **Behavior engine** — priority hierarchy `forced sleep (hypridle) > manual/feature override > on_pet happy > autonomous idle/resting/sleep`
3. **Pomodoro** — configurable work/break lengths, start/pause/resume/reset/skip, fox switches to `working` while focused, `resting` on break, `idle` when paused/stopped, desktop notification on timer-expiry transitions, and an **on-pet visible countdown pill badge (`MM:SS`)**
4. **Reminders** — wall-clock epoch-ms intervals (`water`, `eyes` 20-20-20, `stretch`), persisted to `~/.local/share/desklet-pet/reminders.json`, ack/snooze, quiet while locked/paused, desktop notification when due
5. **Wellness tracking** — manual check-ins (`water`, `eyes`, `stretch`) synced with `reminders.ack`, streak tracking, time-based decay, bounded wellness score
6. **Todo list** — add/check/delete, optional due-today tag, persisted atomically, fox `happy` reaction on completion (respecting `sleep_forced`)
7. **Quick menu** — compact menu on a dedicated second layer surface (`desklet-pet-menu`), keyboard-navigable (`ON_DEMAND` interactivity while open), one-click actions for all features + a **Settings…** button
8. **Settings (JSON + GUI)** — a GTK3 preferences window (`settings_window.py`) reachable from the quick menu or `desklet-pet settings`, allowing live editing of:
   - **General:** integer scale (1×–4×), anchor corner/edge, X/Y margins, target monitor, exclusive zone (`0` vs `-1` overlap panels), click-through toggle (default off), visibility toggle
   - **Behavior:** autonomous behavior toggle, idle/nap/sleep sensitivity, optional manual preview state buttons
   - **Features:** Pomodoro defaults (`work_min`, `short_break_min`, `long_break_min`, `long_break_every`), **`show_pomo_timer` toggle**, reminder intervals (`water`, `eyes`, `stretch`), notifications toggle, wellness/todo toggles
   - **Actions:** `Apply` / `Save` (atomic write to `config.json` + immediate live reload), `Reset Defaults`, `Cancel`

**Phase-2 suggestions (explicitly out of scope for now):**

- MPRIS media-control buttons in the quick menu
- Do Not Disturb toggle during pomodoro
- Waybar JSON output subcommand (`desklet-pet pomo waybar`)
- Weather accessory (fox holds an umbrella when raining, via `wttr.in`)
- Fox name/renaming, holiday outfit overlays

## 3. Window / shell model (Hyprland 0.57 specifics)

- **Namespaces:** fox surface uses namespace `"desklet-pet"`; quick menu uses a separate layer surface with namespace `"desklet-pet-menu"`. Registration (`GtkLayerShell.set_namespace`) happens in `shell.py` and `menu_surface.py`.
- **Fox surface:** one `Gtk.Window`, wrapped by `GtkLayerShell`:
  - layer = `overlay` or `top`; **`exclusive_zone` default = 0** (`-1` overlap panels optional).
  - `keyboard-interactivity = none` permanently (never grabs focus).
  - anchor configurable (default **bottom-right**), margins configurable.
  - single `def _on_draw` renders the sprite and, when active, the compact Pomodoro countdown pill badge (`MM:SS`).
- **Transparency:** RGBA visual, `set_app_paintable(True)`, CSS `background: transparent`, Cairo `OPERATOR_SOURCE` to clear.
- **Click-through mode:** empty input region via `window.input_shape_combine_region(cairo.Region())` (**pycairo**); pass `None` to restore pointer input. Default is **off** (`false`). Recovery always possible via `desklet-pet click-through`, `desklet-pet menu`, or `desklet-pet settings`.
- **Drag to move:** drag-by-margins computed from initial press coords; press/release delta < 5 px triggers click-to-pet (`happy`) instead of dragging.
- **Quick menu surface:** dedicated second layer surface (`desklet-pet-menu`), `ON_DEMAND` keyboard interactivity while open, `NONE` when closed.
- **Settings window (`settings_window.py`):** regular standalone GTK3 `Gtk.Window` with a tabbed `Gtk.Notebook` (`General`, `Behavior`, `Features`). Does **not** use `GtkLayerShell`. Single-instance guarded.
- **Hyprland 0.57 Lua config (`hyprland.lua`):**

  ```lua
  hl.bind("SUPER + F12", hl.dsp.exec_cmd("desklet-pet toggle"))

  hl.layer_rule({
    name = "desklet-pet",
    match = { namespace = "^desklet-pet$" },
    no_anim = true,
  })
  ```

- **Idle/sleep hooks:** `hypridle.conf` listener hooks invoking `desklet-pet state sleep` / `desklet-pet state wake`.

## 4. Sprite & animation pipeline

1. 32×32 base resolution frames packed into `assets/sheets/fox.png` + `assets/sheets/manifest.json` (`idle`, `sleep`, `happy`, `working`, `resting`).
2. `scripts/pack_sprites.py` is strictly offline (no GTK imports).
3. Runtime: `sprite.py` loads sheets with `FILTER_NEAREST`; `animator.py` advances frames on the single `GLib.timeout_add` tick; `behavior.py` owns state priority.
4. Rendering target: one `Gtk.DrawingArea` sized to fit the scaled sprite plus the optional Pomodoro badge strip when visible; `queue_draw()` only when frame, state, or cached badge `(phase, mm_ss_text, visible)` changes.

## 5. Project layout

```
desklet-pet/
├── PLAN.md
├── pyproject.toml
├── desklet_pet/
│   ├── __init__.py
│   ├── __main__.py
│   ├── cli.py               # Gtk.Application (self.hold()) + HANDLES_COMMAND_LINE routing
│   ├── shell.py             # FoxWindow (GtkLayerShell), drag/click-to-pet, single _on_draw (+ Pomodoro pill badge)
│   ├── menu_surface.py      # second layer surface (desklet-pet-menu), ON_DEMAND while open
│   ├── settings_window.py   # normal GTK3 Gtk.Window (General, Behavior, Features) -> atomic save + live reload
│   ├── sprite.py            # nearest-neighbor sprite loader
│   ├── animator.py          # pure stdlib
│   ├── behavior.py          # pure stdlib (FoxWindow stores as self._behavior)
│   ├── features/
│   │   ├── pomodoro.py      # pure stdlib (+ shared MM:SS badge formatter)
│   │   ├── reminders.py     # pure stdlib (wall-clock epoch ms)
│   │   ├── wellness.py      # pure stdlib (wall-clock epoch ms)
│   │   ├── todo.py          # pure stdlib (wall-clock epoch ms)
│   │   ├── notifications.py # non-blocking notify-send wrapper (Gio.Subprocess in M6)
│   │   └── persistence.py   # FeatureStore over atomic storage.py
│   ├── menu.py              # quick-menu contents/actions
│   ├── settings.py          # XDG config.json, atomic writes, schema_version, live reload
│   └── storage.py           # atomic JSON read/write + corrupt-JSON fallback
├── assets/sheets/           # fox.png + manifest.json
├── examples/                # hypridle.conf.snippet
├── scripts/
│   ├── pack_sprites.py      # offline atlas packer + procedural art
│   └── install.sh           # M6
└── tests/                   # headless unittest suite
```

## 6. Milestones

| Milestone | Deliverable | Status |
| --- | --- | --- |
| **M1 — Shell** | Layer-shell fox + stub menu surfaces, drag, click-through, toggle | Done & verified |
| **M2 — Animation** | 32×32 black-fox sprite sheet, `animator.py`, `sprite.py`, `FILTER_NEAREST` | Done & verified |
| **M3 — Behavior** | Autonomous cycles, click-to-pet, `hypridle` sleep/wake hooks, `_behavior` fix | Done & verified |
| **M4 — Pomodoro + Reminders** | Pomodoro engine, default-duration reset, pause/resume, `notify-send` toasts, epoch-ms `reminders.json` | Done & verified |
| **M5 — Wellness + Todo + Quick Menu + Settings GUI + Visible Timer** | `wellness.py`, `todo.py`, full `menu.py`, `settings_window.py`, `show_pomo_timer` pill badge inside `_on_draw`, live reload | **Next** |
| **M6 — Polish + Install** | Sync `patch_sleep.py` into `pack_sprites.py`, migrate `notifications.py` to `Gio.Subprocess`, `install.sh`, autostart | Pending |