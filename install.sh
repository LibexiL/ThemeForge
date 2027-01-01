#!/usr/bin/env bash
# WetPaint installer for Nobara / Fedora KDE Plasma.
#
#   From a clone or download:  bash install.sh
#   One-liner:                 curl -fsSL https://github.com/LibexiL/ThemeForge/releases/latest/download/install.sh | bash
#
# Installs to ~/.local/share/themeforge (no root needed except for dnf packages).
set -euo pipefail

REPO="LibexiL/ThemeForge"
APPDIR="$HOME/.local/share/themeforge"
SRC=""

# Use the copy next to this script when there is one, otherwise download the latest release
if [ -n "${BASH_SOURCE[0]:-}" ] && [ -f "$(dirname "${BASH_SOURCE[0]}")/themeforge.py" ]; then
    SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/themeforge.py"
fi

echo "→ Installing dependencies (PySide6, cava, conky, playerctl, curl)…"
if ! sudo dnf install -y python3-pyside6 cava conky playerctl curl; then
    echo "  dnf couldn't install everything; trying the rest separately and PySide6 from pip"
    sudo dnf install -y cava conky playerctl curl || true
    python3 -m pip install --user "PySide6>=6.5"
fi

mkdir -p "$APPDIR" "$HOME/.local/bin" "$HOME/.local/share/applications"

if [ -n "$SRC" ]; then
    echo "→ Installing $SRC"
    cp "$SRC" "$APPDIR/themeforge.py"
else
    echo "→ Downloading the latest release from github.com/$REPO"
    base="https://github.com/$REPO/releases/latest/download"
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT
    curl -fsSL "$base/themeforge.py" -o "$tmp/themeforge.py"
    curl -fsSL "$base/themeforge.py.sha256" -o "$tmp/themeforge.py.sha256"
    (cd "$tmp" && sha256sum -c themeforge.py.sha256)
    cp "$tmp/themeforge.py" "$APPDIR/themeforge.py"
fi

chmod +x "$APPDIR/themeforge.py"
ln -sf "$APPDIR/themeforge.py" "$HOME/.local/bin/themeforge"

ICONS="$HOME/.local/share/icons/hicolor/scalable/apps"
mkdir -p "$ICONS"
cat > "$ICONS/themeforge.svg" <<'EOF'
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><defs><clipPath id="t"><rect width="100" height="100" rx="22"/></clipPath></defs><g clip-path="url(#t)"><rect width="100" height="100" fill="#1a1a1c"/><rect x="18" y="19" width="54" height="21" fill="#ff5ea8"></rect><path d="M72 29.5H83V51H50V60" fill="none" stroke="#e8e6e1" stroke-width="7"></path><rect x="42" y="59" width="16" height="25" fill="#e8e6e1"></rect></g></svg>
EOF

cat > "$HOME/.local/share/applications/themeforge.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=WetPaint
Comment=Theme kitty, cava, KDE, widgets, panels and visualizers from one palette
Exec=python3 $APPDIR/themeforge.py
Icon=themeforge
Categories=Settings;DesktopSettings;Qt;
Keywords=theme;colors;palette;conky;cava;kitty;visualizer;
Terminal=false
EOF
update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true

echo
echo "✓ WetPaint $(python3 "$APPDIR/themeforge.py" --version | awk '{print $2}') installed."
echo "  Open it from the app menu, or run:  themeforge"
echo "  It checks GitHub for updates on startup (you can turn that off in the app)."
