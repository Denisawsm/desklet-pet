# Desklet Pet — Implementation Plan

**Goal:** An ergonomic, pixelated black-fox desklet pet for Arch Linux + Hyprland (Wayland) with custom animations, reminders, pomodoro, wellness tracking, a todo list, and a compact quick menu.

**Status:** Planning only. No application code or scripts written yet.

---

## 1. Constraints & design decisions (lock these before coding)

| Constraint | Decision |
|---|---|
| Platform | Arch Linux, Hyprland 0.57 (Lua config only — legacy `.conf` and `hyprctl keyword` removed), Wayland only — no X11, no `xdotool`/`wmctrl` |
| Language | Python 3.14 + PyGObject 3.58 (both confirmed present) |
| UI toolkit | GTK3 + `GtkLayerShell` 0.1 (confirmed importable). GTK4 layer-shell typelib is **not** installed; `gtk4-layer-shell` exists in Arch `extra` only as a future migration path off GTK3 |
| Drawing | Cairo via PyGObject (`python-cairo` installed); `cairo.FILTER_NEAREST` for crisp pixel art; do not rely on `ANTIALIAS_NONE` for image scaling |
| IPC / CLI | `Gtk.Application` with `Gio.ApplicationFlags.HANDLES_COMMAND_LINE` — single-instance, zero extra threads |
| Storage | XDG paths: `~/.config/desklet-pet/config.json`, `~/.local/share/desklet-pet/state.json`; atomic writes (`.tmp` + `os.replace`); `schema_version` field |
| Hyprland integration | `hyprctl` via `Gio.Subprocess` only (non-blocking, no zombie `Popen`); idle/sleep via `hypridle.conf` hooks; DPMS via `hyprctl` strictly for screen-power status |
| Notifications | `Gio.DBus` (`org.freedesktop.Notifications`) or `Gio.Subprocess`, falling back to `hyprctl notify` for simple toasts; never block the main loop |
| Timers | Wall-clock timestamps (`time.time()` / `datetime.now()`), not decrementing tick counters; `GLib.timeout_add_seconds()` for coarse intervals owned by the app shell |
| Focus policy | Never steals keyboard focus (`keyboard-interactivity = none` on the fox surface; `nofocus` is a Hyprland window rule, not a layer rule — do not use it here) |
| CPU budget | Redraw only on frame change; tiny drawing area; sleep timers when idle |

**Locked decisions:**
1. **Quick-menu focus:** dedicated second layer surface (`desklet-pet-menu`) with `ON_DEMAND` keyboard interactivity while open; the fox surface stays permanently `NONE`.
2. **Default anchor:** bottom-right.
3. **Exclusive zone:** `0` default (`-1` opt-in "overlap panels" setting).
4. **Click-through default:** `false` (off).
5. **Placeholder art:** procedural 32×32 PNG generator inside `scripts/pack_sprites.py`.
6. **IPC:** `Gtk.Application` with `Gio.ApplicationFlags.HANDLES_COMMAND_LINE` (local argv routing).

**Aesthetic:** black fox, pixel art, crisp edges (no bilinear blur), transparent background, optional integer scaling (1×–4×) so it looks sharp on any monitor. Menu and notifications use high-contrast colors readable on Hyprland's dark themes. Fractional monitor scales (1.25× / 1.5×) still cause compositor resampling blur — true pixel perfection requires integer monitor scale.

---

## 2. Suggested feature set (scope)

**Core (ship these):**
1. **Sprite/animation engine** — idle loop (breathe, blink, tail flick), state machine (idle → walk → sleep → eat → happy → working → resting)
2. **Behavior engine** — state-priority hierarchy `USER_ACTION > FEATURE_STATE > RANDOM_IDLE > TIME_OF_DAY`; time-of-day moods (sleep at night); weighted random idle actions
3. **Pomodoro** — configurable work/break lengths, start/pause/reset, fox changes to "working" while focused and "resting" on break, desktop notification at cycle end
4. **Reminders** — arbitrary time + title, persisted to JSON, checked every 30 s, notification + fox nudge when due
5. **Wellness tracking** — water / eye-break (20-20-20) / posture timers, manual check-ins, decay + streaks, wellness score that changes fox expression
6. **Todo list** — add/check/delete, fox happy-dance animation on completion, "due today" surfaced in the quick menu
7. **Quick menu** — compact menu on a dedicated second layer surface (`Gtk.Window`), keyboard-navigable (`ON_DEMAND` interactivity while open), one-click actions for all features + settings
8. **Settings** — scale, anchor/monitor, click-through toggle (default off), idle sensitivity, feature toggles (JSON + live reload via debounced `Gio.FileMonitor` or `desklet-pet reload` IPC)

**Phase-2 suggestions (explicitly out of scope for now):**
- MPRIS media-control buttons in the quick menu
- Do Not Disturb toggle during pomodoro
- Weather accessory (fox holds an umbrella when raining, via `wttr.in` — no API key)
- Fox name/renaming, holiday outfit overlays
- Sleep when screen locks (handled by `hypridle` hooks + `desklet-pet state sleep/wake`)

---

## 3. Window / shell model (Hyprland 0.57 specifics)

- **Namespaces:** fox surface uses namespace `"desklet-pet"`; quick menu uses a separate layer surface with namespace `"desklet-pet-menu"`. Registration (`GtkLayerShell.set_namespace`) happens in `shell.py` for the fox surface and `menu_surface.py` for the menu surface.
- **Fox surface:** one `Gtk.Window`, wrapped by `GtkLayerShell`:
  - layer = `overlay` or `top`; **`exclusive_zone` default = 0** (reserves no screen space, stays clear of bars/panels). `-1` ("overlap panels") is an optional setting, not the default.
  - `keyboard-interactivity = none` permanently (never grabs focus); `nofocus` is a Hyprland **window** rule, not a layer rule — it is not used here.
  - anchor configurable (default **bottom-right**), margins configurable
  - follows the monitor it's created on; move to a different monitor via menu
- **Transparency:** RGBA visual, `set_app_paintable(True)`, CSS `background: transparent`, Cairo `OPERATOR_SOURCE` to clear; compositor handles alpha (Hyprland does this fine).
- **Click-through mode:** empty input region via `window.input_shape_combine_region(cairo.Region())` using `import cairo` (**pycairo**, not `from gi.repository import cairo`); pass `None` to restore pointer input. Default is **off** (`false`). Recovery from accidental lockout is always possible via `desklet-pet click-through` (toggles off) or `desklet-pet menu` (opens the quick menu without needing to click the fox).
- **Drag to move:** layer-shell anchors don't support free dragging, so implement drag-by-margins on the fox surface:
  - compute deltas from the **initial button-press coordinates** (not shifted window-local pointer coordinates mid-drag),
  - invert deltas properly for bottom/right anchors,
  - throttle margin updates to frame ticks,
  - keep corner/edge anchor presets primary (drag is secondary).
- **Visibility toggle:** hide/show the widget (layer surface reserves nothing when hidden, so no gap is left). Since the surface never takes focus, `toggle` must **not** call `hyprctl dispatch focuswindow` — that risks stealing focus from the active window.
- **Quick menu surface:** dedicated second layer surface (`desklet-pet-menu`), `ON_DEMAND` keyboard interactivity while open, `NONE` when closed. M1 ships a tiny stub menu (`Click-through off` + `Close`) to validate clipping and outside-click dismissal before the full menu is built in M5.
- **Hyprland 0.57 Lua config (`hyprland.lua`):** replace all legacy `.conf` / `windowrulev2` snippets:

  ```lua
  hl.bind("SUPER + F12", hl.dsp.exec_cmd("desklet-pet toggle"))

  hl.layer_rule({
    name = "desklet-pet",
    match = { namespace = "^desklet-pet$" },
    no_anim = true,
  })
  ```

  The regex anchor `^desklet-pet$` ensures the rule matches only the fox surface, not `desklet-pet-menu`.

- **Hyprland 0.57 black-box fallback:** if the transparent surface renders black under some compositor settings, wrap it in `hl.config()`:

  ```lua
  hl.config({ render = { use_fp16 = 0, use_shader_blur_blend = true } })
  ```

- **Notifications:** try `notify-send` via `Gio.Subprocess` first (dunst/libnotify), fall back to `hyprctl notify` (native Hyprland toast). Never block the main loop on notification delivery.
- **Idle/sleep hooks:** replace `hyprctl` idle polling with `hypridle.conf` hooks (`on_lock_cmd` / `on_unlock_cmd` calling `desklet-pet state sleep` / `desklet-pet state wake`). Reserve `hyprctl` DPMS checks strictly for screen-power status if needed.
- **Autostart (M6):** pick **one** method — either `hl.on("hyprland.start", ...)` in `hyprland.lua` or a systemd user service ordered against `hyprland-session.target` / `graphical-session.target` — ensuring `WAYLAND_DISPLAY` and `HYPRLAND_INSTANCE_SIGNATURE` (or `uwsm` session env) are present. Note that `uwsm` manages `graphical-session.target` separately, so don't duplicate `hl.on("hyprland.start", ...)` and a systemd unit. `hypridle.conf` ships as an **optional** snippet in `scripts/install.sh`, not a hard dependency.

---

## 4. Sprite & animation pipeline

1. Draw frames in LibreSprite/Aseprite at base resolution **32×32** (bumped from 24×24 to allow jump frames and Phase-2 accessories).
2. Export each animation as a horizontal strip (one PNG per animation).
3. `scripts/pack_sprites.py` combines strips into atlas sheets + emits a manifest JSON:
   ```json
   {
     "states": {
       "idle":   {"sheet": "fox.png", "row": 0, "frames": 6, "fps": 4, "loop": true,  "next": "idle"},
       "sleep":  {"sheet": "fox.png", "row": 1, "frames": 4, "fps": 2, "loop": true,  "next": "idle"},
       "happy":  {"sheet": "fox.png", "row": 2, "frames": 8, "fps": 12, "loop": false, "next": "idle"}
     },
     "base_size": [32, 32],
     "scale": 3
   }
   ```
   Each state may optionally use per-frame `durations` (ms) instead of uniform `fps`.
4. `scripts/pack_sprites.py` includes a **procedural 32×32 PNG generator** (placeholder art) so M2 can be validated without waiting on hand-drawn LibreSprite/Aseprite art.
5. `pack-sprites` is strictly offline: dispatch before `Gtk.Application` initializes, or run `python3 scripts/pack_sprites.py` directly — it must never import GTK.
6. Runtime: `sprite.py` loads sheets with `GdkPixbuf` (`GdkPixbuf.InterpType.NEAREST`) or Cairo `CAIRO_FILTER_NEAREST` / `cairo.FILTER_NEAREST` on the source pattern; `animator.py` advances frames on a `GLib` timer and emits state transitions; `behavior.py` owns the state machine and picks the next state weighted by time-of-day and feature events.

Rendering target: one `Gtk.DrawingArea` sized `base_size × scale`, `queue_draw()` only when the frame actually changes.

---

## 5. Project layout

```
desklet-pet/
├── PLAN.md              # this file
├── CLAUDE.md            # only if it already exists; keep consistent with PLAN.md
├── pyproject.toml       # `desklet-pet` console entry point -> desklet_pet.cli:main
├── desklet_pet/
│   ├── __init__.py
│   ├── __main__.py      # `python3 -m desklet_pet` entry; delegates to cli.main()
│   ├── cli.py           # Gtk.Application bootstrap + HANDLES_COMMAND_LINE subcommand routing
│   ├── shell.py         # GtkWindow + GtkLayerShell (fox surface, namespace "desklet-pet"), drag-by-margins, click-through, visibility toggle
│   ├── menu_surface.py  # second layer surface, namespace "desklet-pet-menu", ON_DEMAND interactivity while open
│   ├── sprite.py        # sprite sheet loader, nearest-neighbor scaling (FILTER_NEAREST)
│   ├── animator.py      # pure stdlib: advance(now_ms) / state transitions; app shell owns GLib.timeout_add (NO Gtk/Gdk/GLib imports — headless-testable)
│   ├── behavior.py      # state machine USER_ACTION > FEATURE_STATE > RANDOM_IDLE > TIME_OF_DAY (NO Gtk/Gdk imports)
│   ├── features/
│   │   ├── pomodoro.py  # pure stdlib; tick(now) / remaining(now); app shell owns GLib.timeout_add_seconds
│   │   ├── reminders.py # wall-clock due checks, pure stdlib
│   │   ├── wellness.py  # decay + streaks, pure stdlib
│   │   └── todo.py      # add/check/delete, pure stdlib
│   ├── menu.py          # quick-menu contents/actions (rendered on menu_surface.py)
│   ├── settings.py      # JSON config/state, XDG paths, atomic writes, schema_version, live reload
│   ├── hyprland.py      # Gio.Subprocess wrapper (notify, focus rules docs, DPMS only for power status)
│   ├── ipc.py           # Gtk.Application command-line action routing (toggle, click-through, menu, state, reload) — `pack-sprites` is strictly offline (Section 4) and not routed through Gtk.Application
│   └── storage.py       # JSON read/write helpers, atomic writes, corrupt-JSON fallback
├── assets/
│   ├── sprites/         # source .ase/.aseprite files (reference only)
│   └── sheets/          # packed PNG sheets + manifests (generated by scripts/pack_sprites.py)
├── scripts/
│   ├── pack_sprites.py  # offline atlas packer + procedural 32×32 placeholder PNG generator (no GTK import)
│   └── install.sh       # systemd user service OR hyprland.lua autostart (pick one), .desktop, hyprland.lua snippet, optional hypridle.conf snippet
└── tests/               # headless pytest targets: corrupt JSON fallback, behavior priority/night mood, time-mocked Pomodoro/wellness
```

Subcommands (routed by `Gtk.Application` + `HANDLES_COMMAND_LINE`): `desklet-pet` (run), `toggle`, `click-through` (toggle), `menu`, `state <sleep|wake>`, `reload`. For M1, CLI command routing lives directly in `cli.py`; extract `ipc.py` later only if it grows. `pack-sprites` is strictly offline (Section 4) and not routed through `Gtk.Application`.

**Testability requirement:** `animator.py`, `behavior.py`, `storage.py`, and `features/*` must stay free of `Gtk`/`Gdk`/`GLib` imports so `pytest` runs headlessly without Wayland. `features/pomodoro.py` exposes `tick(now)` / `remaining(now)` and the app shell owns the `GLib.timeout_add_seconds` timer. Initial test targets: corrupt-JSON fallback, behavior priority/night mood, time-mocked Pomodoro and wellness timers.

---

## 6. Milestones

| Milestone | Deliverable | Definition of done |
|---|---|---|
| **M1 — Shell** | Borderless transparent layer-shell window on all workspaces, click-through toggle (default off), drag-by-margins + corner/edge presets, `Mod+F12` hide/show Lua keybind, tiny stub menu on second surface (`Click-through off` + `Close`) | `python3 -m desklet_pet` shows an empty transparent pet on screen; popup clipping and outside-click dismissal verified on the menu surface; right-click doesn't steal focus; `desklet-pet click-through` and `desklet-pet menu` recover from lockout |
| **M2 — Animation** | Sprite loader, idle loop animating crisply at integer scale, state switching works, procedural placeholder 32×32 art validates the pipeline | Black fox idle animation running, no blurring (FILTER_NEAREST), redraws only on frame change |
| **M3 — Behavior** | Random idle actions (blink, groom, look around), sleep at night, state-priority hierarchy, event bus wired | Fox acts autonomously; feature events can change its state; priority `USER_ACTION > FEATURE_STATE > RANDOM_IDLE > TIME_OF_DAY` enforced |
| **M4 — Pomodoro + Reminders** | Working/resting sprites, cycle-end notifications, arbitrary reminders with JSON persistence, wall-clock timers | Start a pomodoro, fox changes sprite; set a reminder, get notified when due; timers survive suspend/resume |
| **M5 — Wellness + Todo + Menu** | Wellness score with decay/streaks, todo list with completion reaction, full quick menu, settings JSON + live reload | All features reachable from the quick menu; settings persist across restarts; `desklet-pet reload` applies changes |
| **M6 — Polish + Install** | systemd user service OR hyprland.lua autostart (one method only), install script, hyprland.lua + optional hypridle.conf snippets, tests/ smoke checks | One-command install; pet auto-starts on login; survives Hyprland restart |

Success criterion for M1–M6: run `python3 -m desklet_pet`, see the fox, open the quick menu, start a pomodoro, hide with the keybind — all without the window ever stealing keyboard focus.

---

## 7. Risks & mitigations

| Risk | Mitigation |
|---|---|
| GTK4 layer-shell missing | Use GTK3 + GtkLayerShell 0.1 (verified importable); revisit GTK4 only if the user installs `gtk4-layer-shell` from Arch `extra` |
| Layer-shell can't free-drag | Drag-by-margins + corner/edge anchor presets in menu |
| Focus stealing breaks Hyprland workflow | `keyboard-interactivity = none` on fox surface (permanently `NONE`); menu surface uses `ON_DEMAND` only while open; test with an active terminal under the pet; never `hyprctl dispatch focuswindow` |
| Quick menu can't receive keyboard input | Dedicated second layer surface with `ON_DEMAND` interactivity while open; test popup clipping + outside-dismiss in M1/M5 |
| Accidental click-through lockout | Click-through defaults to `false`; `desklet-pet click-through` toggles off; `desklet-pet menu` opens without clicking the fox |
| High CPU from redraws | Redraw only on frame change; keep drawing area ≤ 200 px; sleep timers when idle |
| Wayland global shortcuts | Toggle handled by Hyprland Lua keybind (`hl.bind("SUPER + F12", ...)`), not in-app grabbing |
| Blurry sprite scaling | Integer scale factors only, `cairo.FILTER_NEAREST` / `GdkPixbuf.InterpType.NEAREST`; fractional monitor scales still blur — integer monitor scale required for pixel perfection |
| Timers drift across suspend | Wall-clock timestamps + `GLib.timeout_add_seconds()` owned by app shell, not decrementing ticks |
| Blocking I/O zombies | `Gio.Subprocess` / `Gio.DBus` only; no `subprocess.run` or unmanaged `Popen` |
| Layer rule matching menu surface | Anchor regex to `match = { namespace = "^desklet-pet$" }` so it never matches `desklet-pet-menu` |

---

## 8. How to start

All decisions are locked. Recommended first step: **M1 — Shell** (`desklet_pet/cli.py`, `desklet_pet/__main__.py`, `desklet_pet/shell.py`, `desklet_pet/menu_surface.py`, `desklet_pet/settings.py` stub), then verify `python3 -m desklet_pet` shows the pet on your Hyprland desktop before any animation or feature code is written.
