#!/usr/bin/env bash
#
# scripts/install.sh -- Install desklet-pet onto $PATH and configure autostart.
#
# Idempotent: safe to re-run at any time. Nothing is started here -- the user
# enables autostart when ready (see the output below).
#
#   1. Installs the `desklet-pet` console script onto $PATH
#      (pyproject.toml: desklet-pet = "desklet_pet.cli:main").
#         Preferred: `pip install --user --no-build-isolation --no-deps -e .`
#         Fallback:  a ~/.local/bin/desklet-pet wrapper running
#                    `python3 -m desklet_pet` from this repo.
#   2. Installs ~/.local/share/applications/desklet-pet.desktop.
#   3. Writes the systemd user unit
#      ~/.config/systemd/user/desklet-pet.service (the ONE autostart method,
#      wanted by graphical-session.target) and prints enable instructions.
#   4. Prints examples/hyprland.lua.snippet (SUPER + F12 menu, SUPER +
#      SHIFT + F12 click-through, no_anim layer rule) and notes the optional
#      examples/hypridle.conf.snippet hooks.
#
# Nothing outside the user's own config/cache directories is touched; this
# repo itself is never modified.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

BIN_DIR="$HOME/.local/bin"
APPLICATIONS_DIR="$HOME/.local/share/applications"
SYSTEMD_USER_DIR="$HOME/.config/systemd/user"

mkdir -p "$BIN_DIR" "$APPLICATIONS_DIR" "$SYSTEMD_USER_DIR"

# -----------------------------------------------------------------------------
# 1. desklet-pet onto $PATH
# -----------------------------------------------------------------------------
if python3 -m pip --version >/dev/null 2>&1; then
    echo "[install] user editable install of $REPO_ROOT"
    python3 -m pip install --user --no-build-isolation --no-deps -e "$REPO_ROOT"
    echo "[install] desklet-pet console script installed ($BIN_DIR/desklet-pet)"
    echo "[install]   entry point: pyproject.toml [project.scripts] desklet-pet = desklet_pet.cli:main"
elif command -v pip >/dev/null 2>&1; then
    echo "[install] user editable install of $REPO_ROOT"
    pip install --user --no-build-isolation --no-deps "$REPO_ROOT"
    echo "[install] desklet-pet console script installed ($BIN_DIR/desklet-pet)"
    echo "[install]   entry point: pyproject.toml [project.scripts] desklet-pet = desklet_pet.cli:main"
else
    echo "[install] pip not found: writing $BIN_DIR/desklet-pet wrapper"
    cat > "$BIN_DIR/desklet-pet" <<'EOF'
#!/usr/bin/env bash
# desklet-pet wrapper -- runs the pet from this repo (keep the repo in place).
exec python3 -m desklet_pet "$@"
EOF
    chmod +x "$BIN_DIR/desklet-pet"
    echo "[install] wrote $BIN_DIR/desklet-pet"
fi

# -----------------------------------------------------------------------------
# 2. .desktop entry
# -----------------------------------------------------------------------------
DESKTOP_FILE="$APPLICATIONS_DIR/desklet-pet.desktop"
cat > "$DESKTOP_FILE" <<EOF
[Desktop Entry]
Name=Desklet Pet
Comment=Pixelated black-fox desklet pet for Hyprland / Wayland
Exec=desklet-pet toggle
Type=Application
Categories=Utility;GTK;
StartupNotify=false
Terminal=false
EOF
echo "[install] wrote $DESKTOP_FILE (Exec=desklet-pet toggle -- single-instance, so it)"
echo "[install]   opens or raises the running pet instead of starting a second one)"

# -----------------------------------------------------------------------------
# 3. Autostart: systemd user unit (the ONE autostart method)
# -----------------------------------------------------------------------------
UNIT_FILE="$SYSTEMD_USER_DIR/desklet-pet.service"
cat > "$UNIT_FILE" <<EOF
[Unit]
Description=Desklet Pet -- black-fox desklet for Hyprland (Wayland)
After=graphical-session.target
Wants=graphical-session.target

[Service]
Type=simple
ExecStart=desklet-pet run
Restart=on-failure
RestartSec=5
# The fox surface never takes keyboard focus; safe to autostart with the session.

[Install]
WantedBy=graphical-session.target
EOF
echo "[install] wrote $UNIT_FILE"
echo
echo "===== Enable autostart (ONE method only) ====="
echo "  systemctl --user daemon-reload"
echo "  systemctl --user enable --now desklet-pet.service"
echo "  systemctl --user status desklet-pet.service"
echo
echo "Do NOT also run \"desklet-pet toggle\" from hyprland.start / hyprland.lua --"
echo "that starts the pet a second time (the unit above is the single autostart)."

# -----------------------------------------------------------------------------
# 4. Hyprland Lua snippet (bindings + layer rule)
# -----------------------------------------------------------------------------
SNIPPET="$REPO_ROOT/examples/hyprland.lua.snippet"
echo
echo "===== $SNIPPET ====="
cat "$SNIPPET"
echo "===== end snippet ====="
echo
echo "Optional idle hooks: examples/hypridle.conf.snippet"
echo "  (desklet-pet state sleep  on hypridle lock/timeout)"
echo "  (desklet-pet state wake   on unlock/resume)"
echo
echo "[install] done."
