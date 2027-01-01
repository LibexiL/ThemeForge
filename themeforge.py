#!/usr/bin/env python3
"""
WetPaint - one palette for your whole Nobara / KDE Plasma desktop.

Themes kitty, cava, KDE Plasma (plus GTK apps that follow it), Konsole,
the wallpaper, your existing conky configs, desktop widgets you build
yourself (rendered with conky) and desktop music visualizers (audio from cava).

    python3 themeforge.py                   open the app
    python3 themeforge.py --apply           re-apply the saved theme (no GUI)
    python3 themeforge.py --start-widgets   start widgets/visualizers marked "start at login"
    python3 themeforge.py --update          check GitHub for a newer version and install it
    python3 themeforge.py --restore         put back the config files WetPaint changed
    python3 themeforge.py --fix-windows     hide WetPaint's desktop windows from the taskbar (KWin rule)
    python3 themeforge.py --version
"""

import colorsys
import copy
import hashlib
import html
import json
import math
import os
import random
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from PySide6.QtCore import (QDateTime, QFileInfo, QFileSystemWatcher, QObject, QPointF, QProcess, QRect, QRectF,
                            QSize, Qt, QTimer, QUrl, Signal)
from PySide6.QtGui import (QBrush, QColor, QConicalGradient, QCursor, QDesktopServices, QFont, QFontDatabase,
                           QFontMetricsF, QGradient, QGuiApplication, QIcon, QImage,
                           QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QPolygonF,
                           QRadialGradient, QTransform)
from PySide6.QtWidgets import (QApplication, QCheckBox, QColorDialog, QComboBox, QDateTimeEdit,
                               QDialog, QFileIconProvider, QSystemTrayIcon, QDialogButtonBox, QDoubleSpinBox,
                               QFileDialog, QFontComboBox, QFormLayout, QFrame,
                               QGridLayout, QGroupBox, QHBoxLayout, QInputDialog,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMenu,
                               QMessageBox, QPlainTextEdit, QPushButton,
                               QScrollArea, QSpinBox, QSplitter, QTabWidget,
                               QToolButton, QVBoxLayout, QWidget)

VERSION = "3.1.0"
# GitHub "owner/repo" the auto-updater checks for new releases
GITHUB_REPO = "LibexiL/ThemeForge"
IS_WINDOWS = sys.platform == "win32"
IS_FROZEN = bool(getattr(sys, "frozen", False))       # the packaged Windows app (PyInstaller)
HOME = Path.home()
if IS_WINDOWS:
    CFG_DIR = Path(os.environ.get("APPDATA") or HOME / "AppData" / "Roaming") / "ThemeForge"
    CACHE_DIR = Path(os.environ.get("LOCALAPPDATA") or HOME / "AppData" / "Local") / "ThemeForge" / "cache"
else:
    CFG_DIR = HOME / ".config" / "themeforge"
    CACHE_DIR = HOME / ".cache" / "themeforge"
SETTINGS_FILE = CFG_DIR / "settings-v2.json"
THEMES_DIR = CFG_DIR / "themes"
WIDGETS_DIR = CFG_DIR / "widgets"
ORIG_DIR = CFG_DIR / "backups" / "originals"
AUTOSTART_FILE = HOME / ".config" / "autostart" / "themeforge-widgets.desktop"
SCRIPT = Path(sys.executable if IS_FROZEN else __file__).resolve()
QUIET = (dict(creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) if IS_WINDOWS
         else dict(start_new_session=True))     # child processes: no console window / own session
NOWINDOW = dict(creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) if IS_WINDOWS else {}


def self_command(*args):
    """Command line that runs this copy of WetPaint with args (packaged exe, or Python + this script)."""
    if IS_FROZEN:
        return [sys.executable, *args]
    exe = sys.executable
    if IS_WINDOWS:                          # pythonw: no console window behind GUI processes
        w = Path(exe).with_name("pythonw.exe")
        if w.exists():
            exe = str(w)
    return [exe, str(SCRIPT), *args]


def open_path(path):
    """Open a file, folder or URL with the system's default app."""
    if IS_WINDOWS:
        os.startfile(str(path))           # noqa: S606 - opening the user's own files is the point
    else:
        subprocess.Popen(["xdg-open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **QUIET)


# ════════════════════════════════════════════════════════════════════
#  Color helpers
# ════════════════════════════════════════════════════════════════════

def clamp(v, lo=0.0, hi=1.0):
    return max(lo, min(hi, v))


def hex_to_rgb(h):
    h = h.strip().lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def rgb_to_hex(rgb):
    return "#%02x%02x%02x" % tuple(int(round(clamp(c, 0, 255))) for c in rgb)


def to_hls(h):
    r, g, b = (c / 255 for c in hex_to_rgb(h))
    return colorsys.rgb_to_hls(r, g, b)


def from_hls(h, l, s):
    r, g, b = colorsys.hls_to_rgb(h % 1.0, clamp(l), clamp(s))
    return rgb_to_hex((r * 255, g * 255, b * 255))


def adjust(h, dl=0.0, ds=0.0):
    H, L, S = to_hls(h)
    return from_hls(H, L + dl, S + ds)


def mix(a, b, t):
    ra, rb = hex_to_rgb(a), hex_to_rgb(b)
    return rgb_to_hex(tuple(x + (y - x) * t for x, y in zip(ra, rb)))


def luminance(h):
    def ch(c):
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = hex_to_rgb(h)
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def contrast(a, b):
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def text_on(bg, light="#ffffff", dark="#111111"):
    return light if contrast(bg, light) >= contrast(bg, dark) else dark


def is_dark(h):
    return luminance(h) < 0.2


def valid_hex(h):
    return isinstance(h, str) and bool(re.fullmatch(r"#?[0-9a-fA-F]{6}", h.strip()))


def norm_hex(h):
    return "#" + h.strip().lstrip("#").lower()


def hue_dist(a, b):
    d = abs(a - b) % 1.0
    return min(d, 1 - d)


def dedupe(seq):
    out = []
    for c in seq:
        if c not in out:
            out.append(c)
    return out


# ════════════════════════════════════════════════════════════════════
#  Palettes
# ════════════════════════════════════════════════════════════════════

ROLES = [("background", "Background"), ("surface", "Surface"),
         ("foreground", "Text"), ("muted", "Muted text"),
         ("accent", "Accent"), ("accent2", "Second accent")]
ANSI_NAMES = ["Black", "Red", "Green", "Yellow", "Blue", "Magenta", "Cyan", "White"]


def default_gradient(p):
    a = p["ansi"]
    return dedupe([p["accent2"], p["accent"], a[5], a[1]])


def build_palette(name, bg, surface, fg, muted, accent, accent2,
                  red, green, yellow, blue, magenta, cyan, gradient=None):
    step = 0.07 if is_dark(bg) else -0.07
    normal = [surface, red, green, yellow, blue, magenta, cyan, mix(fg, muted, 0.3)]
    bright = [muted] + [adjust(c, step) for c in (red, green, yellow, blue, magenta, cyan)] + [fg]
    p = {"name": name, "background": bg, "surface": surface, "foreground": fg,
         "muted": muted, "accent": accent, "accent2": accent2, "ansi": normal + bright}
    p["gradient"] = list(gradient) if gradient else default_gradient(p)
    return p


#            bg         surface    text       muted      accent     accent2    red        green      yellow     blue       magenta    cyan
_PRESET_DATA = {
    "Catppuccin Mocha": ("#1e1e2e", "#313244", "#cdd6f4", "#6c7086", "#cba6f7", "#89b4fa", "#f38ba8", "#a6e3a1", "#f9e2af", "#89b4fa", "#f5c2e7", "#94e2d5"),
    "Catppuccin Latte": ("#eff1f5", "#ccd0da", "#4c4f69", "#9ca0b0", "#8839ef", "#1e66f5", "#d20f39", "#40a02b", "#df8e1d", "#1e66f5", "#ea76cb", "#179299"),
    "Tokyo Night":      ("#1a1b26", "#24283b", "#c0caf5", "#565f89", "#7aa2f7", "#bb9af7", "#f7768e", "#9ece6a", "#e0af68", "#7aa2f7", "#bb9af7", "#7dcfff"),
    "Nord":             ("#2e3440", "#3b4252", "#eceff4", "#4c566a", "#88c0d0", "#81a1c1", "#bf616a", "#a3be8c", "#ebcb8b", "#81a1c1", "#b48ead", "#8fbcbb"),
    "Gruvbox Dark":     ("#282828", "#3c3836", "#ebdbb2", "#928374", "#fe8019", "#fabd2f", "#fb4934", "#b8bb26", "#fabd2f", "#83a598", "#d3869b", "#8ec07c"),
    "Dracula":          ("#282a36", "#44475a", "#f8f8f2", "#6272a4", "#bd93f9", "#ff79c6", "#ff5555", "#50fa7b", "#f1fa8c", "#bd93f9", "#ff79c6", "#8be9fd"),
    "Rosé Pine":        ("#191724", "#26233a", "#e0def4", "#6e6a86", "#c4a7e7", "#ebbcba", "#eb6f92", "#31748f", "#f6c177", "#9ccfd8", "#c4a7e7", "#ebbcba"),
    "Everforest Dark":  ("#2d353b", "#3d484d", "#d3c6aa", "#859289", "#a7c080", "#83c092", "#e67e80", "#a7c080", "#dbbc7f", "#7fbbb3", "#d699b6", "#83c092"),
}
PRESETS = {name: build_palette(name, *vals) for name, vals in _PRESET_DATA.items()}


def valid_palette(p):
    try:
        if not all(valid_hex(p[k]) for k, _ in ROLES):
            return False
        if len(p["ansi"]) != 16 or not all(valid_hex(c) for c in p["ansi"]):
            return False
        return 1 <= len(p["gradient"]) <= 8 and all(valid_hex(c) for c in p["gradient"])
    except Exception:
        return False


def role_color(p, role):
    if role in ("background", "surface", "foreground", "muted", "accent", "accent2"):
        return p[role]
    idx = {"red": 1, "green": 2, "yellow": 3, "blue": 4, "magenta": 5, "cyan": 6}.get(role)
    return p["ansi"][idx] if idx else p["foreground"]


def best_text(c, p):
    """Whichever of the palette's background/foreground reads better on c."""
    return p["background"] if contrast(c, p["background"]) >= contrast(c, p["foreground"]) else p["foreground"]


def kde_view_color(p):
    bg = p["background"]
    return mix(bg, "#000000", 0.18) if is_dark(bg) else mix(bg, "#ffffff", 0.6)


# ── wallpaper → palette ─────────────────────────────────────────────

def extract_clusters(path, k=8, iters=10):
    img = QImage(str(path))
    if img.isNull():
        raise ValueError("Couldn't open that image.")
    img = img.scaled(64, 64, Qt.IgnoreAspectRatio, Qt.SmoothTransformation).convertToFormat(QImage.Format_RGB32)
    px = []
    for y in range(img.height()):
        for x in range(img.width()):
            v = img.pixel(x, y)
            px.append(((v >> 16) & 255, (v >> 8) & 255, v & 255))

    def d2(a, b):
        return (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2

    rnd = random.Random(7)
    cents = [px[rnd.randrange(len(px))]]
    while len(cents) < k:                       # k-means++ seeding
        dist = [min(d2(p, c) for c in cents) for p in px]
        total = sum(dist)
        if total == 0:
            break
        r, acc = rnd.random() * total, 0
        for p, d in zip(px, dist):
            acc += d
            if acc >= r:
                cents.append(p)
                break
    buckets = []
    for _ in range(iters):
        buckets = [[] for _ in cents]
        for p in px:
            buckets[min(range(len(cents)), key=lambda j: d2(p, cents[j]))].append(p)
        cents = [tuple(sum(c[i] for c in b) / len(b) for i in range(3)) if b else cents[j]
                 for j, b in enumerate(buckets)]
    res = [(rgb_to_hex(c), len(b) / len(px)) for c, b in zip(cents, buckets) if b]
    return sorted(res, key=lambda t: -t[1])


def palette_from_wallpaper(path, light=False):
    info = [(h, w, *to_hls(h)) for h, w in extract_clusters(path)]   # hex, weight, H, L, S
    base = max(info, key=lambda t: t[3]) if light else min(info, key=lambda t: t[3])
    bh, bs = base[2], min(base[4], 0.35)
    if light:
        bg, surface = from_hls(bh, 0.95, bs * 0.5), from_hls(bh, 0.87, bs * 0.5)
        fg, muted = from_hls(bh, 0.20, 0.20), from_hls(bh, 0.48, 0.10)
        acc_l, ansi_l = 0.42, 0.42
    else:
        bg, surface = from_hls(bh, 0.11, bs * 0.6), from_hls(bh, 0.18, bs * 0.6)
        fg, muted = from_hls(bh, 0.88, 0.18), from_hls(bh, 0.55, 0.12)
        acc_l, ansi_l = 0.70, 0.68

    vivid = sorted(info, key=lambda t: -(t[4] * (0.3 + t[1]) ** 0.5 * (1 - abs(t[3] - 0.5))))
    a = vivid[0]
    a_hue = a[2] if a[4] > 0.1 else 0.62          # greyscale wallpaper → default to blue
    accent = from_hls(a_hue, acc_l, max(a[4], 0.55))
    second = next((t for t in vivid[1:] if hue_dist(t[2], a_hue) > 0.08 and t[4] > 0.15), None)
    accent2 = (from_hls(second[2], acc_l, max(second[4], 0.5)) if second
               else from_hls(a_hue + 0.12, acc_l, max(a[4], 0.5)))

    avg_s = sum(t[4] * t[1] for t in info)
    sat = clamp(0.45 + avg_s * 0.5, 0.5, 0.8)

    def pick(target):
        cands = [t for t in info if t[4] > 0.25 and hue_dist(t[2], target) < 0.05]
        hue = max(cands, key=lambda t: t[1])[2] if cands else target
        return from_hls(hue, ansi_l, sat)

    red, yellow, green, cyan, blue, magenta = (pick(x) for x in (0.0, 0.12, 0.33, 0.5, 0.61, 0.83))
    return build_palette(f"From {Path(path).name}", bg, surface, fg, muted, accent, accent2,
                         red, green, yellow, blue, magenta, cyan)


# ════════════════════════════════════════════════════════════════════
#  Small file / process helpers
# ════════════════════════════════════════════════════════════════════

def backup(path):
    """Keep the very first version of any file we touch, so it can be restored."""
    path = Path(path)
    try:
        rel = path.relative_to(HOME)
    except ValueError:
        return
    orig = ORIG_DIR / rel
    absent = ORIG_DIR / (str(rel) + ".tf-absent")
    if orig.exists() or absent.exists():
        return
    orig.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        shutil.copy2(path, orig)
    else:
        absent.touch()


def ini_get(path, section, key):
    path = Path(path)
    if not path.exists():
        return None
    cur = None
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        s = line.strip()
        if s.startswith("["):
            cur = s
        elif cur == f"[{section}]" and "=" in s:
            k, v = s.split("=", 1)
            if k.strip() == key:
                return v.strip()
    return None


def ini_set(path, section, key, value):
    """Set one key in a KDE-style INI file, leaving everything else alone."""
    path = Path(path)
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines() if path.exists() else []
    header, out = f"[{section}]", []
    in_sec = found = done = False
    for line in lines:
        s = line.strip()
        if s.startswith("["):
            if in_sec and not done:
                while out and not out[-1].strip():
                    out.pop()
                out += [f"{key}={value}", ""]
                done = True
            in_sec = s == header
            found = found or in_sec
        elif in_sec and not done and "=" in s and s.split("=", 1)[0].strip() == key:
            out.append(f"{key}={value}")
            done = True
            continue
        out.append(line)
    if in_sec and not done:
        out.append(f"{key}={value}")
        done = True
    if not found:
        if out and out[-1].strip():
            out.append("")
        out += [header, f"{key}={value}"]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


KWIN_RULES = HOME / ".config" / "kwinrulesrc"
KWIN_RULE_GROUP = "themeforge-desktop-windows"
# Every window WetPaint puts on the desktop is titled "themeforge-…" (panels, visualizers and conky widgets).
# Force them out of the taskbar, pager and Alt+Tab, below other windows, and never focused - otherwise
# Plasma lists them as "demanding attention", which keeps an auto-hiding panel open.
KWIN_RULE = {"Description": "ThemeForge widgets, panels and visualizers", "title": "themeforge-", "titlematch": "2",
             "skiptaskbar": "true", "skiptaskbarrule": "2", "skippager": "true", "skippagerrule": "2",
             "skipswitcher": "true", "skipswitcherrule": "2", "below": "true", "belowrule": "2",
             "acceptfocus": "false", "acceptfocusrule": "2", "fsplevel": "4", "fsplevelrule": "2"}


def kwin_reconfigure():
    if not shutil.which("dbus-send"):
        return
    try:
        subprocess.run(["dbus-send", "--session", "--type=method_call", "--dest=org.kde.KWin", "/KWin",
                        "org.kde.KWin.reconfigure"], capture_output=True, timeout=3)
    except (subprocess.SubprocessError, OSError):
        pass


def ensure_kwin_rule():
    """Add (or repair) the KWin rule for WetPaint's desktop windows. Returns True if it changed anything."""
    if IS_WINDOWS or not (shutil.which("kwin_wayland") or shutil.which("kwin_x11") or KWIN_RULES.exists()):
        return False                      # not a KDE Plasma session
    try:
        current = {k: ini_get(KWIN_RULES, KWIN_RULE_GROUP, k) for k in KWIN_RULE}
        listed = [x for x in (ini_get(KWIN_RULES, "General", "rules") or "").split(",") if x]
        if current == KWIN_RULE and KWIN_RULE_GROUP in listed:
            return False
        backup(KWIN_RULES)
        for k, v in KWIN_RULE.items():
            ini_set(KWIN_RULES, KWIN_RULE_GROUP, k, v)
        if KWIN_RULE_GROUP not in listed:
            listed.append(KWIN_RULE_GROUP)
        ini_set(KWIN_RULES, "General", "rules", ",".join(listed))
        ini_set(KWIN_RULES, "General", "count", str(len(listed)))
        kwin_reconfigure()                # KWin re-applies rules to windows that are already open
        return True
    except Exception as e:
        print(f"WetPaint: couldn't add the KWin window rule ({e})", file=sys.stderr)
        return False


def run_cmd(cmd, log):
    if not shutil.which(cmd[0]):
        log(f"   ! {cmd[0]} isn't installed")
        return False
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=30, **NOWINDOW)
    except Exception as e:
        log(f"   ! {e}")
        return False
    out = (r.stdout + r.stderr).strip()
    if out:
        log("   " + out.splitlines()[-1])
    return r.returncode == 0


def signal_procs(name, sig):
    if IS_WINDOWS or sig is None:
        return 0
    try:
        pids = subprocess.run(["pgrep", "-x", name], capture_output=True, text=True, timeout=5).stdout.split()
    except (FileNotFoundError, subprocess.SubprocessError):
        return 0
    n = 0
    for pid in pids:
        try:
            os.kill(int(pid), sig)
            n += 1
        except (ProcessLookupError, PermissionError, ValueError):
            pass
    return n


def conky_procs():
    if IS_WINDOWS:
        return []
    try:
        out = subprocess.run(["pgrep", "-a", "conky"], capture_output=True, text=True, timeout=5).stdout
    except (FileNotFoundError, subprocess.SubprocessError):
        return []
    procs = []
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 2 and Path(parts[1]).name == "conky":
            procs.append((int(parts[0]), parts[2:]))
    return procs


def conky_pids(path, procs=None):
    procs = conky_procs() if procs is None else procs
    sp = str(path)
    return [pid for pid, args in procs if sp in args or f"--config={sp}" in args]


def start_conky(path):
    if not shutil.which("conky"):
        return False
    ensure_kwin_rule()
    subprocess.Popen(["conky", "-c", str(path)], stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)
    return True


def stop_conky(path):
    for pid in conky_pids(path):
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass


def detect_iface():
    try:
        out = subprocess.run(["ip", "route", "show", "default"], capture_output=True, text=True, timeout=3).stdout
        m = re.search(r"\bdev\s+(\S+)", out)
        return m.group(1) if m else ""
    except Exception:
        return ""


# ════════════════════════════════════════════════════════════════════
#  Widgets (rendered by conky)
# ════════════════════════════════════════════════════════════════════

ALIGNMENTS = [("top_left", "Top left"), ("top_middle", "Top center"), ("top_right", "Top right"),
              ("middle_left", "Middle left"), ("middle_middle", "Center"), ("middle_right", "Middle right"),
              ("bottom_left", "Bottom left"), ("bottom_middle", "Bottom center"), ("bottom_right", "Bottom right")]
# conky color0..color9 → palette role
COLOR_SLOTS = ["foreground", "accent", "accent2", "muted", "red", "green", "yellow", "surface", "blue", "magenta"]
ROLE_NAMES = {"foreground": "Text", "accent": "Accent", "accent2": "Second accent", "muted": "Muted",
              "red": "Red", "green": "Green", "yellow": "Yellow", "surface": "Surface",
              "blue": "Blue", "magenta": "Magenta"}
TEXT_ALIGN = [("left", "Left"), ("center", "Center"), ("right", "Right")]


def F(key, kind, label, default, opts=None):
    return (key, kind, label, default, opts)


SIZE = (6, 160)
BLOCK_TYPES = {
    "clock":      ("Clock", [F("format", "text", "Time format", "%H:%M"), F("size", "int", "Size", 42, SIZE),
                             F("bold", "bool", "Bold", True), F("align", "align", "Align", "center"),
                             F("role", "role", "Color", "foreground")]),
    "date":       ("Date", [F("format", "text", "Date format", "%A, %d %B"), F("size", "int", "Size", 12, SIZE),
                            F("bold", "bool", "Bold", False), F("align", "align", "Align", "center"),
                            F("role", "role", "Color", "accent")]),
    "heading":    ("Heading", [F("text", "text", "Text", "SYSTEM"), F("size", "int", "Size", 11, SIZE),
                               F("bold", "bool", "Bold", True), F("align", "align", "Align", "left"),
                               F("role", "role", "Color", "accent")]),
    "text":       ("Text", [F("text", "text", "Text", "Hello there"), F("size", "int", "Size", 10, SIZE),
                            F("bold", "bool", "Bold", False), F("align", "align", "Align", "left"),
                            F("role", "role", "Color", "foreground")]),
    "cpu":        ("CPU", [F("label", "text", "Label", "CPU"),
                           F("style", "choice", "Style", "graph", ["graph", "bar", "text"]),
                           F("role", "role", "Color", "accent")]),
    "memory":     ("Memory", [F("label", "text", "Label", "RAM"),
                              F("style", "choice", "Style", "bar", ["bar", "graph", "text"]),
                              F("role", "role", "Color", "accent")]),
    "disk":       ("Disk", [F("label", "text", "Label", "Disk"), F("path", "text", "Mount point", "/"),
                            F("style", "choice", "Style", "bar", ["bar", "text"]),
                            F("role", "role", "Color", "accent")]),
    "network":    ("Network", [F("label_down", "text", "Download label", "Download"),
                               F("label_up", "text", "Upload label", "Upload"),
                               F("iface", "text", "Interface (blank = auto)", ""),
                               F("style", "choice", "Style", "graph", ["graph", "text"]),
                               F("role", "role", "Color", "accent2")]),
    "cputemp":    ("CPU temperature", [F("label", "text", "Label", "CPU temp"),
                                       F("units", "choice", "Units", "c", ["c", "f"]),
                                       F("role", "role", "Color", "foreground")]),
    "gpu":        ("GPU", [F("label", "text", "Label", "GPU"),
                           F("style", "choice", "Style", "bar", ["bar", "text"]),
                           F("temp", "bool", "Show temperature", True),
                           F("units", "choice", "Units", "c", ["c", "f"]),
                           F("role", "role", "Color", "accent")]),
    "calendar":   ("Calendar", [F("start", "choice", "Week starts on", "sunday", ["sunday", "monday"]),
                                F("size", "int", "Size", 10, SIZE), F("align", "align", "Align", "center"),
                                F("role", "role", "Today color", "accent")]),
    "nowplaying": ("Now playing", [F("size", "int", "Title size", 12, SIZE), F("align", "align", "Align", "left"),
                                   F("role", "role", "Color", "accent")]),
    "weather":    ("Weather", [F("location", "text", "Location (blank = auto)", ""),
                               F("units", "choice", "Units", "metric", ["metric", "us"]),
                               F("interval", "int", "Refresh (seconds)", 900, (60, 86400)),
                               F("size", "int", "Size", 11, SIZE), F("align", "align", "Align", "left"),
                               F("role", "role", "Color", "foreground")]),
    "processes":  ("Top processes", [F("count", "int", "How many", 3, (1, 10)),
                                     F("role", "role", "Color", "foreground")]),
    "uptime":     ("Uptime", [F("label", "text", "Label", "Uptime")]),
    "command":    ("Command output", [F("label", "text", "Label", "Kernel"),
                                      F("command", "text", "Shell command", "uname -r"),
                                      F("interval", "int", "Refresh (seconds)", 600, (1, 86400)),
                                      F("role", "role", "Color", "foreground")]),
    "separator":  ("Separator line", [F("role", "role", "Color", "muted")]),
    "spacer":     ("Empty space", [F("lines", "int", "Lines", 1, (1, 10))]),
}


def new_block(btype, **over):
    b = {"type": btype}
    for key, _kind, _label, default, _opts in BLOCK_TYPES[btype][1]:
        b[key] = default
    b.update(over)
    return b


def block_summary(b):
    title = BLOCK_TYPES[b["type"]][0]
    detail = {"clock": b.get("format"), "date": b.get("format"), "heading": b.get("text"),
              "text": b.get("text"), "cpu": b.get("style"), "memory": b.get("style"),
              "disk": b.get("path"), "network": b.get("iface") or "auto",
              "cputemp": "°F" if b.get("units") == "f" else "°C", "gpu": b.get("style"),
              "calendar": f"{b.get('start', 'sunday').capitalize()} first",
              "weather": b.get("location") or "auto", "processes": f"top {b.get('count')}",
              "command": b.get("command")}.get(b["type"])
    return f"{title}  ·  {detail}" if detail else title


WIDGET_TEMPLATES = [("system", "System monitor"), ("clock", "Clock & date"),
                    ("nowplaying", "Now playing"), ("weather", "Weather"), ("blank", "Blank")]


def widget_template(kind):
    w = {"id": uuid.uuid4().hex[:8], "name": "New widget", "alignment": "top_right", "gap_x": 40,
         "gap_y": 60, "width": 260, "font": "Noto Sans", "font_size": 10, "opacity": 70,
         "padding": 16, "interval": 1.0, "autostart": False, "blocks": []}
    if kind == "system":
        w.update(name="System monitor", blocks=[
            new_block("heading", text="SYSTEM"), new_block("cpu"), new_block("memory"),
            new_block("disk"), new_block("separator"), new_block("network"),
            new_block("separator"), new_block("processes"), new_block("uptime")])
    elif kind == "clock":
        w.update(name="Clock", alignment="top_left", width=320, opacity=0, gap_y=50,
                 blocks=[new_block("clock", size=64), new_block("date", size=14)])
    elif kind == "nowplaying":
        w.update(name="Now playing", alignment="bottom_left", width=300, gap_y=70,
                 blocks=[new_block("heading", text="NOW PLAYING", size=9), new_block("nowplaying")])
    elif kind == "weather":
        w.update(name="Weather", alignment="top_left", gap_y=220, width=280, blocks=[
            new_block("heading", text="WEATHER", size=9), new_block("weather", size=16)])
    return w


def normalize_widget(w):
    base = widget_template("blank")
    for k, v in base.items():
        w.setdefault(k, v)
    blocks = []
    for b in w.get("blocks", []):
        if b.get("type") in BLOCK_TYPES:
            nb = new_block(b["type"])
            nb.update({k: v for k, v in b.items() if k in nb})
            blocks.append(nb)
    w["blocks"] = blocks
    return w


def widget_path(w):
    return WIDGETS_DIR / f"{w['id']}.conf"


def esc(s):
    # '#' starts a comment in conky's text section; ']]' would close the Lua string
    return str(s).replace("#", "\\#").replace("]]", "] ]")


def conky_lines(b, w, p):
    t, fam = b["type"], w["font"]
    A = {"left": "", "center": "${alignc}", "right": "${alignr}"}.get(b.get("align", "left"), "")

    def C(role):
        return "${color%d}" % (COLOR_SLOTS.index(role) if role in COLOR_SLOTS else 0)

    def hx(role):
        return role_color(p, role).lstrip("#")

    def font(size, bold=False):
        return "${font %s:%ssize=%d}" % (fam, "bold:" if bold else "", size)

    def kv(label, value, lr="muted", vr="foreground"):
        return f"{C(lr)}{esc(label)}${{alignr}}{C(vr)}{value}"

    def graph(var, role):
        # explicit width: some conky versions draw a 0-width ("full width") graph as a sliver
        return f"${{{var} 28,{w['width']} {hx(role)} {hx('accent2' if role != 'accent2' else 'accent')}}}"

    def helper(*args):
        return " ".join([f"'{HELPER_PATH}'", *args])

    if t in ("clock", "date"):
        return [f"{A}{font(b['size'], b['bold'])}{C(b['role'])}${{time {esc(b['format'])}}}${{font}}"]
    if t in ("heading", "text"):
        return [f"{A}{font(b['size'], b['bold'])}{C(b['role'])}{esc(b['text'])}${{font}}"]
    if t == "cpu":
        out = [kv(b["label"], "${cpu cpu0}%")]
        if b["style"] == "bar":
            out.append(f"{C(b['role'])}${{cpubar cpu0 6}}")
        elif b["style"] == "graph":
            out.append(graph("cpugraph cpu0", b["role"]))
        return out
    if t == "memory":
        out = [kv(b["label"], "${mem} / ${memmax}")]
        if b["style"] == "bar":
            out.append(f"{C(b['role'])}${{membar 6}}")
        elif b["style"] == "graph":
            out.append(graph("memgraph", b["role"]))
        return out
    if t == "disk":
        P = b["path"].strip() or "/"
        out = [kv(b["label"], f"${{fs_used {P}}} / ${{fs_size {P}}}")]
        if b["style"] == "bar":
            out.append(f"{C(b['role'])}${{fs_bar 6 {P}}}")
        return out
    if t == "network":
        I = b["iface"].strip() or detect_iface() or "eth0"
        out = [kv(b["label_down"], f"${{downspeed {I}}}")]
        if b["style"] == "graph":
            out.append(graph(f"downspeedgraph {I}", b["role"]))
        out.append(kv(b["label_up"], f"${{upspeed {I}}}"))
        if b["style"] == "graph":
            out.append(graph(f"upspeedgraph {I}", b["role"]))
        return out
    if t == "cputemp":
        return [kv(b["label"], f"${{execi 5 {helper('cputemp', b['units'])}}}", vr=b["role"])]
    if t == "gpu":
        out = [kv(b["label"], f"${{execi 3 {helper('gpu', 'usage')}}}")]
        if b["style"] == "bar":
            out.append(f"{C(b['role'])}${{execibar 3 {helper('gpu', 'usage-raw')}}}")
        if b["temp"]:
            out.append(kv(f"{b['label']} temp", f"${{execi 5 {helper('gpu', 'temp', b['units'])}}}"))
        return out
    if t == "calendar":
        mono = "${font monospace:size=%d}" % b["size"]
        slot = COLOR_SLOTS.index(b["role"]) if b["role"] in COLOR_SLOTS else 1
        cmd = helper("calendar", b["start"], str(slot), b.get("align", "center"))
        return [f"{mono}${{execpi 600 {cmd}}}${{font}}"]
    if t == "nowplaying":
        title = "${execi 2 (playerctl metadata title 2>/dev/null || echo 'Nothing playing') | cut -c1-40}"
        artist = "${execi 2 playerctl metadata artist 2>/dev/null | cut -c1-44}"
        return [f"{A}{font(b['size'], True)}{C(b['role'])}{title}${{font}}", f"{A}{C('muted')}{artist}"]
    if t == "weather":
        loc = re.sub(r"[^\w,.+-]", "", b["location"].strip().replace(" ", "+"))
        unit = "u" if b["units"] == "us" else "m"
        cmd = f"curl -s --max-time 10 'wttr.in/{loc}?format=%t+%C&{unit}'"
        return [f"{A}{font(b['size'])}{C(b['role'])}${{execi {b['interval']} {cmd}}}${{font}}"]
    if t == "processes":
        return [f"{C(b['role'])}${{top name {i}}}${{alignr}}{C('muted')}${{top cpu {i}}}%"
                for i in range(1, b["count"] + 1)]
    if t == "uptime":
        return [kv(b["label"], "${uptime_short}")]
    if t == "command":
        v = f"${{execi {b['interval']} {esc(b['command'])}}}"
        return [kv(b["label"], v, vr=b["role"])] if b["label"].strip() else [f"{C(b['role'])}{v}"]
    if t == "separator":
        return [f"{C(b['role'])}${{hr 1}}"]
    if t == "spacer":
        return [""] * b["lines"]
    return []


def conky_config(w, p):
    cols = "\n".join(f"    color{i} = '{role_color(p, r).lstrip('#')}'," for i, r in enumerate(COLOR_SLOTS))
    text = "\n".join(line for b in w["blocks"] for line in conky_lines(b, w, p))
    alpha = round(w["opacity"] * 2.55)
    return f"""-- ThemeForge widget "{w['name']}" - generated file, edit it in ThemeForge instead
conky.config = {{
    alignment = '{w['alignment']}',
    gap_x = {w['gap_x']},
    gap_y = {w['gap_y']},
    minimum_width = {w['width']},
    maximum_width = {w['width']},
    update_interval = {w['interval']},
    double_buffer = true,
    background = false,
    own_window = true,
    own_window_type = 'normal',
    own_window_class = 'Conky',
    own_window_title = 'themeforge-{w['id']}',
    own_window_hints = 'undecorated,below,sticky,skip_taskbar,skip_pager',
    own_window_argb_visual = true,
    own_window_argb_value = {alpha},
    own_window_transparent = {'true' if alpha == 0 else 'false'},
    own_window_colour = '{p['background'].lstrip('#')}',
    border_inner_margin = {w['padding']},
    draw_borders = false,
    draw_outline = false,
    draw_shades = false,
    draw_graph_borders = false,
    use_xft = true,
    font = '{w['font']}:size={w['font_size']}',
    default_color = '{p['foreground'].lstrip('#')}',
{cols}
    cpu_avg_samples = 2,
    net_avg_samples = 2,
    no_buffers = true,
    format_human_readable = true,
    text_buffer_size = 4096,
}}

conky.text = [[
{text}
]]
"""


HELPER_PATH = CFG_DIR / "bin" / "tf-helper"
HELPER_SRC = r"""#!/usr/bin/env python3
# ThemeForge widget helper - generated by ThemeForge and overwritten when it changes.
#   tf-helper cputemp c|f
#   tf-helper gpu usage|usage-raw|temp [c|f]
#   tf-helper calendar sunday|monday <conky color slot> left|center|right
import calendar
import datetime
import glob
import shutil
import subprocess
import sys


def read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return None


def fmt_temp(celsius, units):
    if celsius is None:
        return "n/a"
    return f"{round(celsius * 9 / 5 + 32)}°F" if units == "f" else f"{round(celsius)}°C"


def hwmon_temp(names, preferred=("tctl", "tdie", "package id 0", "edge", "junction")):
    for h in sorted(glob.glob("/sys/class/hwmon/hwmon*")):
        if read(h + "/name") not in names:
            continue
        first = None
        for inp in sorted(glob.glob(h + "/temp*_input")):
            v = read(inp)
            if v is None or not v.lstrip("-").isdigit():
                continue
            label = (read(inp.replace("_input", "_label")) or "").lower()
            if label in preferred:
                return int(v) / 1000
            first = first if first is not None else int(v) / 1000
        if first is not None:
            return first
    return None


def nvidia(query):
    if not shutil.which("nvidia-smi"):
        return None
    try:
        out = subprocess.run(["nvidia-smi", f"--query-gpu={query}", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=3).stdout.strip().splitlines()
        return out[0].strip() if out and out[0].strip().replace(".", "").isdigit() else None
    except Exception:
        return None


def gpu_usage():
    v = nvidia("utilization.gpu")
    if v is not None:
        return int(float(v))
    for f in sorted(glob.glob("/sys/class/drm/card*/device/gpu_busy_percent")):
        v = read(f)
        if v and v.isdigit():
            return int(v)
    return None


def gpu_temp():
    v = nvidia("temperature.gpu")
    if v is not None:
        return float(v)
    return hwmon_temp(("amdgpu", "nouveau", "radeon", "i915", "xe"))


def month(start, slot, align):
    today = datetime.date.today()
    first = 6 if start == "sunday" else 0
    A = {"center": "${alignc}", "right": "${alignr}"}.get(align, "")
    names = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]
    names = names[first:] + names[:first]
    lines = [A + "${color%s}%s${color0}" % (slot, today.strftime("%B %Y").center(20).rstrip()),
             A + "${color3}" + " ".join(names) + "${color0}"]
    for week in calendar.Calendar(first).monthdayscalendar(today.year, today.month):
        cells = []
        for d in week:
            if d == 0:
                cells.append("  ")
            elif d == today.day:
                cells.append("${color%s}%2d${color0}" % (slot, d))
            else:
                cells.append("%2d" % d)
        lines.append(A + " ".join(cells))
    return "\n".join(lines)


def main(a):
    if not a:
        return ""
    if a[0] == "cputemp":
        return fmt_temp(hwmon_temp(("k10temp", "coretemp", "zenpower", "cpu_thermal", "acpitz")),
                        a[1] if len(a) > 1 else "c")
    if a[0] == "gpu":
        what = a[1] if len(a) > 1 else "usage"
        if what == "temp":
            return fmt_temp(gpu_temp(), a[2] if len(a) > 2 else "c")
        u = gpu_usage()
        if what == "usage-raw":
            return str(u or 0)
        return "n/a" if u is None else f"{u}%"
    if a[0] == "calendar":
        return month(a[1] if len(a) > 1 else "sunday", a[2] if len(a) > 2 else "1",
                     a[3] if len(a) > 3 else "center")
    return ""


print(main(sys.argv[1:]))
"""


def ensure_helper():
    try:
        if HELPER_PATH.exists() and HELPER_PATH.read_text(encoding="utf-8") == HELPER_SRC:
            return
    except OSError:
        pass
    HELPER_PATH.parent.mkdir(parents=True, exist_ok=True)
    HELPER_PATH.write_text(HELPER_SRC, encoding="utf-8")
    HELPER_PATH.chmod(0o755)


def write_widget(w, p):
    ensure_helper()
    WIDGETS_DIR.mkdir(parents=True, exist_ok=True)
    path = widget_path(w)
    path.write_text(conky_config(w, p), encoding="utf-8")
    return path


SAMPLE_PROCS = [("firefox", "6.2"), ("kwin_wayland", "3.1"), ("plasmashell", "2.4"), ("kitty", "1.0"),
                ("cava", "0.8"), ("pipewire", "0.5"), ("steam", "0.4"), ("discord", "0.3"),
                ("baloo_file", "0.2"), ("dolphin", "0.1")]


def preview_rows(b, w, p):
    """Rough visual stand-in for what conky will draw."""
    t, al = b["type"], b.get("align", "left")
    if t in ("clock", "date"):
        try:
            s = time.strftime(b["format"])
        except Exception:
            s = b["format"]
        return [("text", s, b["role"], b["size"], b["bold"], al)]
    if t in ("heading", "text"):
        return [("text", re.sub(r"\$\{[^}]*\}", "…", b["text"]), b["role"], b["size"], b["bold"], al)]
    if t == "cpu":
        rows = [("kv", b["label"], "23%", "muted", "foreground")]
        if b["style"] == "bar":
            rows.append(("bar", 0.23, b["role"]))
        elif b["style"] == "graph":
            rows.append(("graph", 1, b["role"]))
        return rows
    if t == "memory":
        rows = [("kv", b["label"], "5.1GiB / 31.2GiB", "muted", "foreground")]
        if b["style"] == "bar":
            rows.append(("bar", 0.16, b["role"]))
        elif b["style"] == "graph":
            rows.append(("graph", 2, b["role"]))
        return rows
    if t == "disk":
        rows = [("kv", b["label"], "212GiB / 931GiB", "muted", "foreground")]
        if b["style"] == "bar":
            rows.append(("bar", 0.23, b["role"]))
        return rows
    if t == "network":
        rows = [("kv", b["label_down"], "1.4MiB", "muted", "foreground")]
        if b["style"] == "graph":
            rows.append(("graph", 3, b["role"]))
        rows.append(("kv", b["label_up"], "86KiB", "muted", "foreground"))
        if b["style"] == "graph":
            rows.append(("graph", 4, b["role"]))
        return rows
    if t == "cputemp":
        return [("kv", b["label"], "126°F" if b["units"] == "f" else "52°C", "muted", b["role"])]
    if t == "gpu":
        rows = [("kv", b["label"], "37%", "muted", "foreground")]
        if b["style"] == "bar":
            rows.append(("bar", 0.37, b["role"]))
        if b["temp"]:
            rows.append(("kv", f"{b['label']} temp", "135°F" if b["units"] == "f" else "57°C",
                         "muted", "foreground"))
        return rows
    if t == "calendar":
        import calendar as _cal
        today = time.localtime()
        first = 6 if b["start"] == "sunday" else 0
        names = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]
        names = names[first:] + names[:first]
        rows = [("mono", [(time.strftime("%B %Y").center(20).rstrip(), b["role"])], b["size"], b["align"]),
                ("mono", [(" ".join(names), "muted")], b["size"], b["align"])]
        for week in _cal.Calendar(first).monthdayscalendar(today.tm_year, today.tm_mon):
            segs = []
            for i, d in enumerate(week):
                sep = " " if i else ""
                if d == today.tm_mday:
                    segs += [(sep, "foreground"), ("%2d" % d, b["role"])]
                else:
                    segs.append((sep + ("%2d" % d if d else "  "), "foreground"))
            rows.append(("mono", segs, b["size"], b["align"]))
        return rows
    if t == "nowplaying":
        return [("text", "Song title", b["role"], b["size"], True, al),
                ("text", "Artist name", "muted", w["font_size"], False, al)]
    if t == "weather":
        s = "+64°F Partly cloudy" if b["units"] == "us" else "+18°C Partly cloudy"
        return [("text", s, b["role"], b["size"], False, al)]
    if t == "processes":
        return [("kv", n, v + "%", b["role"], "muted") for n, v in SAMPLE_PROCS[:b["count"]]]
    if t == "uptime":
        return [("kv", b["label"], "3h 12m", "muted", "foreground")]
    if t == "command":
        out = f"‹{b['command']}›"
        if b["label"].strip():
            return [("kv", b["label"], out, "muted", b["role"])]
        return [("text", out, b["role"], w["font_size"], False, "left")]
    if t == "separator":
        return [("hr", b["role"])]
    if t == "spacer":
        return [("space", b["lines"])]
    return []


# ════════════════════════════════════════════════════════════════════
#  Desktop windows drawn by WetPaint: music visualizers and panels
# ════════════════════════════════════════════════════════════════════

VIS_DIR = CFG_DIR / "visualizers"
PANELS_DIR = CFG_DIR / "panels"
LIVE_PALETTE_FILE = CFG_DIR / "live-palette.json"
ART_CACHE = CACHE_DIR / "art"
GLOW_MARGIN = 18


def write_live_palette(p):
    """The palette running visualizers and panels draw with (changes on Apply and in album-art mode)."""
    CFG_DIR.mkdir(parents=True, exist_ok=True)
    tmp = LIVE_PALETTE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(p), encoding="utf-8")
    tmp.replace(LIVE_PALETTE_FILE)


def read_live_palette(fallback):
    try:
        p = json.loads(LIVE_PALETTE_FILE.read_text(encoding="utf-8"))
        return p if valid_palette(p) else fallback
    except Exception:
        return fallback


def _mtime(path):
    try:
        return path.stat().st_mtime
    except OSError:
        return 0


# ── background processes (one per visualizer / panel, plus the tray service) ──

def _process_argvs():
    """(pid, argv) for processes that might be WetPaint."""
    if IS_WINDOWS:
        try:
            import psutil
        except ImportError:
            return []
        out = []
        for pr in psutil.process_iter(["pid", "cmdline"]):
            try:
                argv = pr.info["cmdline"] or []
            except Exception:
                continue
            if any("themeforge" in a.lower() for a in argv[:2]):
                out.append((pr.info["pid"], argv))
        return out
    try:
        out = subprocess.run(["pgrep", "-f", "themeforge"], capture_output=True, text=True, timeout=5).stdout
    except (FileNotFoundError, subprocess.SubprocessError):
        return []
    res = []
    for tok in out.split():
        try:
            pid = int(tok)
            res.append((pid, Path(f"/proc/{pid}/cmdline").read_bytes().decode(errors="ignore").split("\0")))
        except (ValueError, OSError):
            continue
    return res


def _is_themeforge(arg):
    a = arg.lower().replace("\\", "/")
    return a.endswith("themeforge.py") or a.endswith("/themeforge") or a.endswith("themeforge.exe")


def tf_pids(flag, item_id=None):
    """PIDs of WetPaint processes started with `flag` (and item_id), read from each process's real
    argument list so shells or editors that merely mention the command don't count."""
    pids = []
    for pid, argv in _process_argvs():
        if pid == os.getpid() or flag not in argv:
            continue
        if not any(_is_themeforge(a) for a in argv[:argv.index(flag)]):
            continue
        i = argv.index(flag)
        if item_id is None or (i + 1 < len(argv) and argv[i + 1] == item_id):
            pids.append(pid)
    return pids


def start_tf_process(flag, item_id=None, x11=False, log_dir=None):
    log_dir = log_dir or CFG_DIR
    log_dir.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    if x11 and not IS_WINDOWS:
        env["QT_QPA_PLATFORM"] = "xcb"      # XWayland lets the window place itself
    if flag in ("--panel", "--visualizer"):
        ensure_kwin_rule()
    args = self_command(flag, *([item_id] if item_id else []))
    with open(log_dir / f"{item_id or flag.strip('-')}.log", "w", encoding="utf-8") as log:
        subprocess.Popen(args, env=env, stdout=log, stderr=log, stdin=subprocess.DEVNULL, **QUIET)


def stop_tf_process(flag, item_id=None):
    for pid in tf_pids(flag, item_id):
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:                    # already gone (Windows raises a plain OSError)
            pass


def vis_pids(vid=None):
    return tf_pids("--visualizer", vid)


def start_visualizer(v):
    if not audio_available():
        return False
    start_tf_process("--visualizer", v["id"], v.get("x11", True), VIS_DIR)
    return True


def stop_visualizer(vid):
    stop_tf_process("--visualizer", vid)


def panel_pids(pid=None):
    return tf_pids("--panel", pid)


X11_ROW = [] if IS_WINDOWS else [("x11", "bool", "Pin to exact position (runs through XWayland)", None)]


def missing_dep(what, who="WetPaint"):
    """(title, text) for a message box about a missing helper."""
    if IS_WINDOWS:
        pkgs = "PyAudioWPatch and numpy" if what == "audio" else "the winrt packages"
        return (f"{pkgs} needed", f"{'Visualizers' if what == 'audio' else who} need {pkgs}. The installer "
                "includes them; when running from source, install them with:\n"
                "    pip install -r requirements-windows.txt")
    if what == "audio":
        return "cava needed", "Visualizers get their audio data from cava.\n\nInstall it with:\n    sudo dnf install cava"
    return ("playerctl needed", f"{who} reads your music player through playerctl.\n\n"
            "Install it with:\n    sudo dnf install playerctl")


def start_panel(panel):
    start_tf_process("--panel", panel["id"], panel.get("x11", True), PANELS_DIR)
    return True


def stop_panel(pid):
    stop_tf_process("--panel", pid)
    if IS_WINDOWS:
        time.sleep(0.2)
        restore_taskbar_if_orphaned()          # a stopped dock can't put the taskbar back itself


# ── geometry ───────────────────────────────────────────────────────

def align_rect(alignment, gap_x, gap_y, W, H, g):
    vert, horiz = alignment.split("_")
    x = {"left": g.left() + gap_x, "middle": g.left() + (g.width() - W) / 2 + gap_x,
         "right": g.left() + g.width() - W - gap_x}[horiz]
    y = {"top": g.top() + gap_y, "middle": g.top() + (g.height() - H) / 2 + gap_y,
         "bottom": g.top() + g.height() - H - gap_y}[vert]
    return QRectF(x, y, W, H)


def screen_for(name):
    scr = next((s for s in QGuiApplication.screens() if s.name() == name), None)
    return scr or QGuiApplication.primaryScreen()


# ── panels ─────────────────────────────────────────────────────────

PANEL_KINDS = [("launcher", "Games launcher"), ("nowplaying", "Now playing card"), ("clock", "Clock"),
               ("system", "System gauges"), ("weather", "Weather"), ("calendar", "Calendar"),
               ("countdown", "Countdown"), ("drives", "Drives"), ("network", "Network graph"),
               ("notes", "Notes & to-do"), ("lyrics", "Lyrics")] + (
    [("dock", "Dock (animated taskbar)")] if IS_WINDOWS else [])
SYSTEM_METRICS = [("cpu", "CPU"), ("ram", "RAM"), ("gpu", "GPU"), ("cputemp", "CPU temp"),
                  ("gputemp", "GPU temp"), ("disk", "Disk"), ("net", "Network"), ("cores", "CPU threads")]
if IS_WINDOWS:            # Windows doesn't expose CPU temperature without extra drivers
    SYSTEM_METRICS = [m for m in SYSTEM_METRICS if m[0] != "cputemp"]
CLOCK_STYLES = [("ring", "Digital with seconds ring"), ("digital", "Digital"), ("analog", "Analog")]
ART_STYLES = [("square", "Square"), ("vinyl", "Spinning record")]
BACKGROUNDS = [("solid", "Solid"), ("gradient", "Gradient"), ("frosted", "Frosted glass"),
               ("outline", "Outline only")]
ENTRANCES = [("fade", "Fade in"), ("slide", "Slide up"), ("pop", "Pop in"), ("none", "None")]
HIGHLIGHTS = [("accent", "Accent"), ("accent2", "Second accent"), ("red", "Red"), ("green", "Green"),
              ("yellow", "Yellow"), ("blue", "Blue"), ("magenta", "Magenta"), ("cyan", "Cyan")]
SAMPLE_NOTES = ("# Today\n- [x] Finish the WetPaint setup\n- [ ] Daily Trove run\n- [ ] Back up the game saves\n"
                "\n# Ideas\n- Neon theme for the bedroom PC\n- Album-art mode at night\n")


def panel_template(kind="launcher"):
    p = {"id": uuid.uuid4().hex[:8], "kind": kind, "name": "Panel", "title": "", "alignment": "bottom_left",
         "gap_x": 40, "gap_y": 60, "width": 360, "opacity": 75, "radius": 14, "padding": 16, "border": True,
         "glow": False, "shimmer": False, "animations": True, "screen": "", "x11": True, "autostart": False,
         # look & motion (every panel)
         "font": "", "font_scale": 100, "highlight": "accent", "background": "solid", "shadow": False,
         "entrance": "fade", "pulse": False, "hover_fade": False, "anim_speed": 100,
         # games launcher
         "folder": "~/Games", "columns": 4, "icon_size": 48, "labels": True,
         # now playing
         "art_size": 104, "controls": True, "progress": True, "art_style": "square",
         # clock
         "clock_style": "ring", "clock_size": 44, "show_seconds": True, "show_date": True,
         "date_format": "%A, %d %B", "twelve_hour": False,
         # system gauges
         "metrics": ["cpu", "ram", "gpu", "disk" if IS_WINDOWS else "cputemp"], "gauge_size": 84, "units": "c",
         # weather
         "location": "", "weather_units": "us", "forecast_days": 3, "refresh": 20,
         # calendar
         "week_start": "sunday",
         # countdown
         "event": "New Year", "target": f"{time.localtime().tm_year + 1}-01-01 00:00",
         # drives
         "mounts": "",
         # network graph
         "graph_seconds": 60, "graph_height": 80,
         # notes
         "notes_file": "~/Notes/desktop.md", "max_lines": 14,
         # lyrics
         "lyrics_size": 15, "lyrics_height": 320, "lyrics_align": "left", "lyrics_wipe": True, "lyrics_hl": "fg",
         "lyrics_header": True, "lyrics_offset": 0,
         # dock
         "dock_icon": 48, "dock_magnify": 150, "dock_autohide": "never", "dock_hide_taskbar": False,
         "dock_running": True, "dock_pinned": [], "dock_labels": True, "dock_indicator": "auto",
         "dock_tiles": "none", "dock_gap": 12, "dock_separator": True, "dock_hover": "magnify",
         "dock_bounce": True, "dock_order": []}
    defaults = {
        "launcher": dict(name="Games", title="GAMES"),
        "nowplaying": dict(name="Now playing", title="NOW PLAYING", alignment="bottom_right", gap_y=220, width=400),
        "clock": dict(name="Clock", alignment="top_left", gap_y=40, width=260, opacity=0, border=False),
        "system": dict(name="System", title="SYSTEM", alignment="top_right", gap_y=40, width=420),
        "weather": dict(name="Weather", title="WEATHER", alignment="top_left", gap_y=320, width=360),
        "calendar": dict(name="Calendar", alignment="top_left", gap_y=560, width=300),
        "countdown": dict(name="Countdown", title="COUNTDOWN", alignment="top_middle", gap_y=40, width=380),
        "drives": dict(name="Drives", title="DRIVES", alignment="middle_right", gap_y=60, width=340),
        "network": dict(name="Network", title="NETWORK", alignment="middle_right", gap_y=-160, width=340),
        "notes": dict(name="Notes", title="NOTES", alignment="middle_left", width=320, background="frosted"),
        "lyrics": dict(name="Lyrics", alignment="middle_right", gap_y=120, width=420, background="frosted"),
        "dock": dict(name="Dock", alignment="bottom_middle", gap_x=0, gap_y=6, background="frosted", radius=20,
                     shadow=True, autostart=True, padding=10),
    }
    if kind not in defaults:
        kind = p["kind"] = "launcher"
    p.update(defaults[kind])
    return p


def normalize_panel(panel):
    base = panel_template(panel.get("kind", "launcher"))
    for k, v in base.items():
        panel.setdefault(k, v)
    if panel["kind"] not in dict(PANEL_KINDS):
        panel["kind"] = "launcher"
    return panel


def parse_desktop_file(path):
    entry, main = {}, False
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return entry
    for line in text.splitlines():
        st = line.strip()
        if st.startswith("["):
            main = st == "[Desktop Entry]"
        elif main and "=" in st and not st.startswith("#"):
            k, v = st.split("=", 1)
            entry.setdefault(k.strip(), v.strip())
    return entry


def parse_url_file(path):
    """Windows Internet Shortcut (.url, what Steam and Epic put on the desktop) → its [InternetShortcut] keys."""
    entry, main = {}, False
    try:
        text = read_text_any(path)
    except OSError:
        return entry
    for line in text.splitlines():
        st = line.strip()
        if st.startswith("["):
            main = st.lower() == "[internetshortcut]"
        elif main and "=" in st:
            k, v = st.split("=", 1)
            entry.setdefault(k.strip(), v.strip())
    return entry


WIN_RUNNABLE = (".exe", ".bat", ".cmd", ".com")


def launcher_items(folder):
    d = Path(os.path.expanduser(folder or ""))
    if not folder or not d.is_dir():
        return []
    items = []
    for f in sorted(d.iterdir(), key=lambda x: x.name.lower()):
        if f.name.startswith(".") or f.name.lower() == "desktop.ini":
            continue
        if IS_WINDOWS and f.is_file():
            ext = f.suffix.lower()
            if ext == ".url":
                e = parse_url_file(f)
                items.append({"name": f.stem, "icon": e.get("IconFile", ""), "path": str(f), "type": "shortcut"})
            elif ext == ".lnk":
                items.append({"name": f.stem, "icon": "", "path": str(f), "type": "shortcut"})
            elif ext in WIN_RUNNABLE:
                items.append({"name": f.stem, "icon": "", "path": str(f), "type": "exe"})
            else:
                items.append({"name": f.name, "icon": "", "path": str(f), "type": "file"})
            continue
        if f.suffix == ".desktop":
            e = parse_desktop_file(f)
            if e.get("Hidden", "").lower() == "true" or e.get("NoDisplay", "").lower() == "true":
                continue
            items.append({"name": e.get("Name") or f.stem, "icon": e.get("Icon", ""), "path": str(f),
                          "type": "desktop"})
        elif f.is_dir():
            items.append({"name": f.name, "icon": "folder", "path": str(f), "type": "dir"})
        else:
            exe = os.access(f, os.X_OK)
            items.append({"name": f.stem if exe else f.name, "icon": "", "path": str(f),
                          "type": "exe" if exe else "file"})
    return items


_count_cache = {}


DOCK_AUTOHIDE_OPTS = [("never", "Never - always show it"), ("always", "When the mouse moves away from it"),
                      ("windows", "When a window covers it")]
DOCK_INDICATORS = [("auto", "Dots, and a pill for the active app"), ("dots", "Dots"), ("line", "Line under the icon"),
                   ("glow", "Glow behind the icon"), ("none", "None")]
DOCK_TILES = [("none", "None"), ("rounded", "Rounded squares"), ("circle", "Circles"), ("outline", "Outlines")]
DOCK_HOVER = [("magnify", "Magnify"), ("lift", "Lift up"), ("both", "Magnify and lift"), ("glow", "Glow"),
              ("none", "None")]


def panel_item_count(panel):
    if panel["kind"] == "dock":
        return max(1, len(panel.get("dock_pinned") or []))
    if panel["kind"] == "drives":
        return len(drives_info(panel.get("mounts", ""))) or 1
    if panel["kind"] != "launcher":
        return 0
    key = panel["folder"]
    hit = _count_cache.get(key)
    if hit and time.time() - hit[0] < 2:
        return hit[1]
    n = len(launcher_items(key))
    _count_cache[key] = (time.time(), n)
    return n


def desktop_exec_command(entry):
    cmd = re.sub(r"%[fFuUdDnNickvm]", "", entry.get("Exec", ""))
    return cmd.replace("%%", "%").strip()


def launch_item(item):
    path = item["path"]
    if IS_WINDOWS:
        if item["type"] == "exe":
            flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            subprocess.Popen([path], cwd=str(Path(path).parent), creationflags=flags, close_fds=True)
        else:
            os.startfile(path)              # .lnk, .url (steam://…), folders and documents
        return True
    quiet = dict(stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    if item["type"] == "desktop":
        for tool in (["kioclient", "exec"], ["gio", "launch"]):
            if shutil.which(tool[0]):
                subprocess.Popen(tool + [path], **quiet)
                return True
        e = parse_desktop_file(path)
        if e.get("Type") == "Link" and e.get("URL"):
            subprocess.Popen(["xdg-open", e["URL"]], **quiet)
            return True
        cmd = desktop_exec_command(e)
        if cmd:
            subprocess.Popen(["sh", "-c", cmd], cwd=e.get("Path") or None, **quiet)
            return True
        return False
    if item["type"] == "exe":
        subprocess.Popen([path], cwd=str(Path(path).parent), **quiet)
        return True
    subprocess.Popen(["xdg-open", path], **quiet)
    return True


# ── data for the calendar, countdown, drives and notes panels ──────

def notes_path(panel):
    return Path(os.path.expanduser(panel.get("notes_file") or "~/Notes/desktop.md"))


_notes_cache = {}


def parse_notes(text):
    """Markdown-ish lines → [(kind, text, line_index)]; kinds: h, todo, done, bullet, text, gap."""
    out = []
    for i, raw in enumerate(text.splitlines()):
        line = raw.rstrip()
        st = line.strip()
        m = re.match(r"^[-*+]\s+\[([ xX])\]\s*(.*)$", st)
        if not st:
            if out and out[-1][0] != "gap":
                out.append(("gap", "", i))
        elif st.startswith("#"):
            out.append(("h", st.lstrip("#").strip(), i))
        elif m:
            out.append(("done" if m.group(1).lower() == "x" else "todo", m.group(2), i))
        elif re.match(r"^[-*+]\s+", st):
            out.append(("bullet", re.sub(r"^[-*+]\s+", "", st), i))
        else:
            out.append(("text", st, i))
    while out and out[-1][0] == "gap":
        out.pop()
    return out


def notes_lines(panel):
    path = notes_path(panel)
    m = _mtime(path)
    hit = _notes_cache.get(str(path))
    if hit and hit[0] == m:
        lines = hit[1]
    else:
        try:
            lines = parse_notes(path.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            lines = [("text", "No notes file yet - right-click → Edit notes", -1)]
        _notes_cache[str(path)] = (m, lines)
    return lines[:max(1, panel.get("max_lines", 14))]


def toggle_note(panel, line_index):
    """Tick or untick the to-do on that line of the notes file."""
    path = notes_path(panel)
    lines = path.read_text(encoding="utf-8", errors="replace").split("\n")
    if not 0 <= line_index < len(lines):
        return False
    ln = lines[line_index]
    new = re.sub(r"\[([ xX])\]", lambda m: "[ ]" if m.group(1).lower() == "x" else "[x]", ln, count=1)
    if new == ln:
        return False
    lines[line_index] = new
    tmp = path.with_name(f".{path.name}.tf-tmp")
    tmp.write_text("\n".join(lines), encoding="utf-8")
    tmp.replace(path)
    return True


def ensure_notes_file(panel):
    path = notes_path(panel)
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(SAMPLE_NOTES, encoding="utf-8")
    return path


REAL_FS = {"ext2", "ext3", "ext4", "btrfs", "xfs", "f2fs", "zfs", "bcachefs", "ntfs", "ntfs3", "fuseblk",
           "vfat", "exfat", "jfs", "reiserfs"}


def win_volume_label(root):
    import ctypes
    buf = ctypes.create_unicode_buffer(261)
    ok = ctypes.windll.kernel32.GetVolumeInformationW(ctypes.c_wchar_p(root), buf, 261, None, None, None, None, 0)
    return buf.value if ok else ""


def _win_drives(wanted):
    import psutil
    want = {w.rstrip("\\/").upper() for w in wanted}
    system = os.environ.get("SystemDrive", "C:").upper()
    out = []
    for part in psutil.disk_partitions(all=False):
        mnt = part.mountpoint
        if not part.fstype:
            continue
        if want:
            if mnt.rstrip("\\/").upper() not in want:
                continue
        elif "cdrom" in part.opts or "removable" in part.opts:
            continue                 # USB sticks, SD cards and install media only when listed by name
        try:
            du = shutil.disk_usage(mnt)
        except OSError:
            continue
        letter = mnt.rstrip("\\/")
        name = win_volume_label(mnt) or ("System" if letter.upper() == system else "Local Disk")
        out.append({"mount": mnt, "label": f"{name} ({letter})", "used": du.used, "total": du.total})
    return out[:8]


def drives_info(mounts=""):
    """[{mount, label, used, total}] for real filesystems (or the mount points listed, comma separated)."""
    wanted = [m.strip() for m in (mounts or "").split(",") if m.strip()]
    if IS_WINDOWS:
        return _win_drives(wanted)
    seen, out = set(), []
    try:
        rows = [ln.split() for ln in Path("/proc/mounts").read_text(encoding="utf-8").splitlines()]
    except OSError:
        rows = []
    rows = [(r[0], r[1].replace("\\040", " "), r[2]) for r in rows if len(r) >= 3]
    if wanted:
        rows = [r for m in wanted for r in rows if r[1] == m][:]
    else:
        skip = ("/boot", "/snap", "/var/lib/", "/proc", "/sys", "/run/user", "/efi")
        rows = [r for r in rows if r[2] in REAL_FS and not r[1].startswith(skip)]
        rows.sort(key=lambda r: (len(r[1]), r[1]))
    for dev, mnt, _fs in rows:
        if dev in seen:
            continue                      # btrfs subvolumes etc. share a device - show it once
        seen.add(dev)
        try:
            st = os.statvfs(mnt)
        except OSError:
            continue
        total = st.f_blocks * st.f_frsize
        if total <= 0:
            continue
        used = total - st.f_bfree * st.f_frsize
        label = {"/": "System", "/home": "Home"}.get(mnt, Path(mnt).name or mnt)
        out.append({"mount": mnt, "label": label, "used": used, "total": total})
    return out[:8]


SAMPLE_DRIVES = [{"mount": "/", "label": "System", "used": 273e9, "total": 388e9},
                 {"mount": "/run/media/games", "label": "Games", "used": 785e9, "total": 1.82e12}]


def fmt_bytes(n):
    for unit, size in (("TB", 1e12), ("GB", 1e9), ("MB", 1e6)):
        if n >= size:
            return f"{n / size:.1f} {unit}" if n / size < 100 else f"{n / size:.0f} {unit}"
    return f"{n / 1e3:.0f} KB"


def calendar_weeks(year, month, week_start="sunday"):
    """Always 6 weeks of datetime.date, so the panel never changes height between months."""
    import calendar as _cal
    import datetime
    weeks = _cal.Calendar(6 if week_start == "sunday" else 0).monthdatescalendar(year, month)
    while len(weeks) < 6:
        last = weeks[-1][-1]
        weeks.append([last + datetime.timedelta(days=k) for k in range(1, 8)])
    return weeks


def shift_month(year, month, offset):
    k = year * 12 + (month - 1) + offset
    return k // 12, k % 12 + 1


def parse_target(text):
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return time.mktime(time.strptime(text.strip(), fmt))
        except (ValueError, AttributeError):
            continue
    return None


def countdown_parts(remaining):
    r = max(0, int(remaining))
    return {"days": r // 86400, "hours": r // 3600 % 24, "minutes": r // 60 % 60, "seconds": r % 60}


def panel_width(panel):
    W = max(120, panel["width"])
    if panel["kind"] == "clock" and panel["clock_style"] != "digital":
        W = max(W, panel["clock_size"] * 3.2 + 2 * panel["padding"])
    if panel["kind"] == "system":
        W = max(W, panel["gauge_size"] + 2 * panel["padding"])
    return W


def panel_layout(panel, n_items=0):
    """Rects, relative to the panel's top-left corner, for everything on a panel; plus the full size."""
    kind = panel["kind"]
    if kind == "dock":
        return dock_layout(panel, n_items)
    pad, W = panel["padding"], panel_width(panel)
    lay = {}
    y = pad
    if panel["title"].strip():
        lay["title"] = QRectF(pad, y, W - 2 * pad, 16)
        y += 26
    if kind == "launcher":
        cols = max(1, panel["columns"])
        cw = (W - 2 * pad) / cols
        ch = panel["icon_size"] + (32 if panel["labels"] else 14)
        rows = max(1, math.ceil(n_items / cols))
        lay["items"] = [QRectF(pad + (i % cols) * cw, y + (i // cols) * ch, cw, ch) for i in range(n_items)]
        lay["empty"] = QRectF(pad, y, W - 2 * pad, ch)
        y += rows * ch
    elif kind == "nowplaying":
        a = max(48, panel["art_size"])
        lay["art"] = QRectF(pad, y, a, a)
        x = pad + a + 16
        tw = max(40, W - pad - x)
        ty = y + 2
        lay["song"] = QRectF(x, ty, tw, 22)
        ty += 22
        lay["artist"] = QRectF(x, ty, tw, 18)
        ty += 26
        if panel["progress"]:
            lay["progress"] = QRectF(x, ty, tw, 5)
            lay["progress_hit"] = QRectF(x, ty - 6, tw, 17)
            lay["times"] = QRectF(x, ty + 8, tw, 14)
            ty += 28
        if panel["controls"]:
            bs, big = 30, 36
            cx = x + tw / 2
            lay["prev"] = QRectF(cx - big / 2 - 14 - bs, ty + (big - bs) / 2, bs, bs)
            lay["play"] = QRectF(cx - big / 2, ty, big, big)
            lay["next"] = QRectF(cx + big / 2 + 14, ty + (big - bs) / 2, bs, bs)
            ty += big
        y = max(y + a, ty)
    elif kind == "clock":
        cs = panel["clock_size"]
        if panel["clock_style"] == "digital":
            lay["time"] = QRectF(pad, y, W - 2 * pad, cs * 1.4)
            y += cs * 1.4
            if panel["show_date"]:
                lay["date"] = QRectF(pad, y, W - 2 * pad, 22)
                y += 24
            if panel["show_seconds"]:
                lay["secbar"] = QRectF(pad + 4, y + 6, W - 2 * pad - 8, 4)
                y += 16
        else:
            D = cs * 3.2
            lay["face"] = QRectF((W - D) / 2, y, D, D)
            y += D
            if panel["clock_style"] == "analog" and panel["show_date"]:
                lay["date"] = QRectF(pad, y + 6, W - 2 * pad, 22)
                y += 30
    elif kind == "system":
        mets = [m for m in panel["metrics"] if m in dict(SYSTEM_METRICS) and m not in ("net", "cores")]
        g, gap = panel["gauge_size"], 14
        cols = max(1, int((W - 2 * pad + gap) // (g + gap)))
        cols = min(cols, max(1, len(mets)))
        rows = math.ceil(len(mets) / cols) if mets else 0
        cell_h = g + 26
        lay["gauges"] = []
        for i, m in enumerate(mets):
            r, c = divmod(i, cols)
            in_row = min(cols, len(mets) - r * cols)
            x0 = pad + (W - 2 * pad - (in_row * g + (in_row - 1) * gap)) / 2
            lay["gauges"].append((m, QRectF(x0 + c * (g + gap), y + r * cell_h, g, g)))
        y += rows * cell_h
        if "cores" in panel["metrics"]:
            lay["cores"] = QRectF(pad, y + 4, W - 2 * pad, 44)
            lay["cores_label"] = QRectF(pad, y + 50, W - 2 * pad, 16)
            y += 70
        if "net" in panel["metrics"]:
            lay["net"] = QRectF(pad, y + 2, W - 2 * pad, 20)
            y += 26
        if not mets and not {"net", "cores"} & set(panel["metrics"]):
            lay["empty"] = QRectF(pad, y, W - 2 * pad, 40)
            y += 40
    elif kind == "weather":
        ic = 78
        lay["wicon"] = QRectF(pad - 4, y, ic, ic)
        x = pad + ic + 10
        tw = max(40, W - pad - x)
        lay["wtemp"] = QRectF(x, y + 2, tw, 38)
        lay["wdesc"] = QRectF(x, y + 40, tw, 18)
        lay["wmore"] = QRectF(x, y + 59, tw, 16)
        y += ic
        n = max(0, min(3, panel["forecast_days"]))
        if n:
            y += 12
            cw = (W - 2 * pad) / n
            lay["days"] = [QRectF(pad + i * cw, y, cw, 76) for i in range(n)]
            y += 76
    elif kind == "calendar":
        cw = (W - 2 * pad) / 7
        lay["cal_head"] = QRectF(pad, y, W - 2 * pad, 26)
        lay["cal_prev"] = QRectF(W - pad - 52, y + 1, 24, 24)
        lay["cal_next"] = QRectF(W - pad - 24, y + 1, 24, 24)
        y += 32
        lay["cal_names"] = [QRectF(pad + c * cw, y, cw, 18) for c in range(7)]
        y += 20
        ch = max(24.0, min(cw, 34.0))
        lay["cal_cells"] = [QRectF(pad + c * cw, y + r * ch, cw, ch) for r in range(6) for c in range(7)]
        y += 6 * ch
    elif kind == "countdown":
        lay["cd_event"] = QRectF(pad, y, W - 2 * pad, 22)
        y += 28
        gap = 10
        cw = (W - 2 * pad - 3 * gap) / 4
        ch = max(44.0, min(cw * 0.95, 84.0))
        lay["cd_cards"] = [QRectF(pad + k * (cw + gap), y, cw, ch) for k in range(4)]
        lay["cd_labels"] = [QRectF(pad + k * (cw + gap), y + ch + 4, cw, 16) for k in range(4)]
        y += ch + 22
        lay["cd_target"] = QRectF(pad, y, W - 2 * pad, 16)
        y += 18
    elif kind == "drives":
        n = max(1, n_items)
        lay["drive_rows"] = [QRectF(pad, y + k * 42, W - 2 * pad, 36) for k in range(n)]
        y += n * 42 - 6
    elif kind == "network":
        lay["graph"] = QRectF(pad, y, W - 2 * pad, max(30, panel["graph_height"]))
        y += lay["graph"].height() + 6
        lay["netinfo"] = QRectF(pad, y, W - 2 * pad, 20)
        y += 22
    elif kind == "notes":
        rows = []
        for kind_, text, idx in notes_lines(panel):
            h = {"h": 26, "gap": 8}.get(kind_, 21)
            rows.append((kind_, text, idx, QRectF(pad, y, W - 2 * pad, h)))
            y += h
        lay["note_rows"] = rows
    elif kind == "lyrics":
        if panel["lyrics_header"]:
            lay["lyric_head"] = QRectF(pad, y, W - 2 * pad, 18)
            y += 24
        lay["lyrics"] = QRectF(pad, y, W - 2 * pad, max(80, panel["lyrics_height"]))
        y += lay["lyrics"].height()
    return lay, QRectF(0, 0, W, y + pad)


def panel_rect(panel, g, n_items=None):
    n = panel_item_count(panel) if n_items is None else n_items
    _lay, full = panel_layout(panel, n)
    return align_rect(panel["alignment"], panel["gap_x"], panel["gap_y"], full.width(), full.height(), g)


def panel_hit(panel, n_items, pos):
    lay, full = panel_layout(panel, n_items)
    for i, r in enumerate(lay.get("items", [])):
        if r.contains(pos):
            return ("item", i)
    for key in ("prev", "play", "next"):
        if key in lay and lay[key].adjusted(-4, -4, 4, 4).contains(pos):
            return (key, None)
    if "progress_hit" in lay and lay["progress_hit"].contains(pos):
        r = lay["progress"]
        return ("seek", clamp((pos.x() - r.left()) / r.width()))
    if panel["kind"] == "weather" and full.contains(pos):
        return ("forecast", None)
    if panel["kind"] == "calendar":
        if lay["cal_prev"].contains(pos):
            return ("month", -1)
        if lay["cal_next"].contains(pos):
            return ("month", 1)
        if lay["cal_head"].contains(pos):
            return ("month", 0)
    if panel["kind"] == "notes":
        for kind_, _text, idx, r in lay["note_rows"]:
            if kind_ in ("todo", "done") and r.contains(pos):
                return ("check", idx)
    return None


def fmt_time(sec):
    if sec is None or sec < 0:
        return "-:--"
    sec = int(sec)
    return f"{sec // 3600}:{sec // 60 % 60:02d}:{sec % 60:02d}" if sec >= 3600 else f"{sec // 60}:{sec % 60:02d}"


def _draw_transport_icon(qp, kind, r, col):
    qp.save()
    qp.setPen(Qt.NoPen)
    qp.setBrush(QColor(col))
    c = r.center()
    s = r.width() * 0.22
    if kind in ("prev", "next"):
        d = -1 if kind == "prev" else 1
        tri = QPainterPath(QPointF(c.x() - d * s * 0.9, c.y() - s))
        tri.lineTo(c.x() + d * s * 0.7, c.y())
        tri.lineTo(c.x() - d * s * 0.9, c.y() + s)
        tri.closeSubpath()
        qp.drawPath(tri)
        qp.drawRect(QRectF(c.x() + d * s * 0.7 - (s * 0.28 if d > 0 else 0), c.y() - s, s * 0.28, 2 * s))
    elif kind == "pause":
        qp.drawRoundedRect(QRectF(c.x() - s * 0.85, c.y() - s, s * 0.6, 2 * s), 1, 1)
        qp.drawRoundedRect(QRectF(c.x() + s * 0.25, c.y() - s, s * 0.6, 2 * s), 1, 1)
    else:   # play
        tri = QPainterPath(QPointF(c.x() - s * 0.7, c.y() - s * 1.1))
        tri.lineTo(c.x() + s * 1.1, c.y())
        tri.lineTo(c.x() - s * 0.7, c.y() + s * 1.1)
        tri.closeSubpath()
        qp.drawPath(tri)
    qp.restore()


def ease_out(k):
    k = clamp(k)
    return 1 - (1 - k) ** 3


def _alpha(col, a):
    c = QColor(col)
    c.setAlphaF(clamp(a))
    return c


_FONT = {"family": "", "scale": 1.0}       # set per panel while painting


def _font(size, bold=False):
    f = QFont(_FONT["family"]) if _FONT["family"] else QFont()
    f.setPointSizeF(max(1.0, size * _FONT["scale"]))
    f.setBold(bold)
    return f


def panel_palette(p, panel):
    """The palette with the panel's chosen highlight color in the accent slot."""
    role = panel.get("highlight", "accent")
    if role == "accent":
        return p
    q = dict(p)
    if role == "accent2":
        q["accent"], q["accent2"] = p["accent2"], p["accent"]
    else:
        q["accent"] = role_color(p, role)
    return q


def paint_panel(qp, origin, panel, p, state):
    """Draw a panel with its top-left corner at origin.

    state: t (seconds, drives ambient motion), appear (0..1 entrance), fade (0..1 hover fade), glow (bass 0..1),
    moving (drag mode), plus kind-specific data - items/icons/hover/hover_amt/press/ripples (launcher),
    np/art/art_prev/art_mix/vinyl/title_since (now playing), now (clock, countdown), stats/shown (system),
    weather, month_offset/month_anim (calendar), drives/drive_shown, net_hist/net_max/net_phase (network),
    check_anim (notes)."""
    old_font = dict(_FONT)
    _FONT.update(family=panel.get("font") or "", scale=clamp(panel.get("font_scale", 100) / 100, 0.6, 1.6))
    try:
        return _paint_panel(qp, origin, panel, panel_palette(p, panel), state)
    finally:
        _FONT.update(old_font)


def _paint_panel(qp, origin, panel, p, state):
    items = state.get("items", [])
    n_items = len(state["drives"]) if panel["kind"] == "drives" and state.get("drives") else len(items)
    if panel["kind"] == "dock":
        n_items = len((state.get("dock") or {}).get("items") or SAMPLE_DOCK)
    lay, full = panel_layout(panel, n_items)
    if panel["kind"] == "dock":                         # only the bar has a background; icons grow above it
        full = (state.get("dock") or {}).get("bar") or lay["dock_bar"]
    anim = panel.get("animations", True)
    t = state.get("t", 0.0) * panel.get("anim_speed", 100) / 100
    bg, fg, ac = p["background"], p["foreground"], p["accent"]
    style = panel.get("background", "solid")
    qp.save()
    qp.setRenderHint(QPainter.Antialiasing)
    qp.setRenderHint(QPainter.SmoothPixmapTransform)
    qp.translate(origin)
    entrance = panel.get("entrance", "fade")
    a = ease_out(state.get("appear", 1.0)) if anim and entrance != "none" else 1.0
    if a < 1:
        qp.setOpacity(qp.opacity() * a)
        if entrance == "slide":
            qp.translate(0, (1 - a) * 18)
        elif entrance == "pop":
            c = full.center()
            k = 0.88 + 0.12 * a
            qp.translate(c)
            qp.scale(k, k)
            qp.translate(-c)
    fade = state.get("fade", 0.0)
    if fade > 0:
        qp.setOpacity(qp.opacity() * (1 - 0.8 * fade))
    rad = panel["radius"]
    body = QPainterPath()
    body.addRoundedRect(full, rad, rad)

    if panel.get("shadow"):
        for k in range(6, 0, -1):
            sh = QPainterPath()
            sh.addRoundedRect(full.adjusted(-k * 1.5, -k * 1.5 + 5, k * 1.5, k * 1.5 + 5), rad + k, rad + k)
            qp.fillPath(sh.subtracted(body), _alpha("#000000", 0.05))
    glow = state.get("glow", 0.0) if panel["glow"] else 0.0
    if panel.get("pulse") and anim:
        glow = max(glow, 0.18 + 0.22 * (0.5 + 0.5 * math.sin(t * 1.7)))
    if glow > 0.02:
        for k in range(6, 0, -1):
            grow = k * 3
            outer = QPainterPath()
            outer.addRoundedRect(full.adjusted(-grow, -grow, grow, grow), rad + grow, rad + grow)
            qp.fillPath(outer.subtracted(body), _alpha(ac, glow * 0.09))

    op = panel["opacity"] / 100
    if style == "gradient":
        g = QLinearGradient(full.topLeft(), full.bottomRight())
        g.setColorAt(0, _alpha(bg, op))
        g.setColorAt(1, _alpha(mix(bg, ac, 0.28), op))
        qp.fillPath(body, QBrush(g))
    elif style == "frosted":
        qp.fillPath(body, _alpha(mix(bg, fg, 0.07), op))
        sheen = QLinearGradient(full.topLeft(), QPointF(full.left(), full.top() + full.height() * 0.45))
        sheen.setColorAt(0, _alpha("#ffffff", 0.09 * max(op, 0.4)))
        sheen.setColorAt(1, _alpha("#ffffff", 0.0))
        qp.fillPath(body, QBrush(sheen))
        inner = QPainterPath()
        inner.addRoundedRect(full.adjusted(1.5, 1.5, -1.5, -1.5), rad - 1.5, rad - 1.5)
        qp.setPen(QPen(_alpha("#ffffff", 0.10), 1))
        qp.setBrush(Qt.NoBrush)
        qp.drawPath(inner)
    elif style != "outline":
        qp.fillPath(body, _alpha(bg, op))

    if panel.get("shimmer") and anim:
        g = QConicalGradient(full.center(), (-t * 70) % 360)
        g.setColorAt(0.0, _alpha(ac, 0.95))
        g.setColorAt(0.10, _alpha(p["accent2"], 0.8))
        g.setColorAt(0.24, _alpha(ac, 0.0))
        g.setColorAt(0.50, _alpha(ac, 0.0))
        g.setColorAt(0.60, _alpha(p["accent2"], 0.55))
        g.setColorAt(0.74, _alpha(ac, 0.0))
        g.setColorAt(1.0, _alpha(ac, 0.95))
        qp.setPen(QPen(QBrush(g), 1.8))
        qp.setBrush(Qt.NoBrush)
        qp.drawPath(body)
    elif panel["border"] or glow > 0.02 or style == "outline":
        edge = QColor(mix(bg, ac, 0.4))
        if glow > 0.02:
            edge = QColor(mix(mix(bg, ac, 0.4), ac, clamp(glow)))
        qp.setPen(QPen(edge, 1.2))
        qp.setBrush(Qt.NoBrush)
        qp.drawPath(body)

    qp.save()
    if panel["kind"] != "dock":                       # dock icons magnify up out of the bar
        qp.setClipPath(body)
    if "title" in lay:
        f = _font(8.5, True)
        f.setLetterSpacing(QFont.AbsoluteSpacing, 1.2)
        qp.setFont(f)
        qp.setPen(QColor(ac))
        qp.drawText(lay["title"], Qt.AlignLeft | Qt.AlignVCenter, panel["title"])
    painter = {"launcher": _paint_launcher, "nowplaying": _paint_nowplaying, "clock": _paint_clock,
               "system": _paint_system, "weather": _paint_weather, "calendar": _paint_calendar,
               "countdown": _paint_countdown, "drives": _paint_drives, "network": _paint_network,
               "notes": _paint_notes, "lyrics": _paint_lyrics, "dock": _paint_dock}[panel["kind"]]
    painter(qp, lay, panel, p, state, t if anim else 0.0, anim)
    qp.restore()
    if state.get("moving"):
        qp.setPen(QPen(QColor(ac), 2, Qt.DashLine))
        qp.setBrush(_alpha(ac, 0.08))
        qp.drawPath(body)
        qp.setFont(_font(9, True))
        qp.setPen(QColor(fg))
        qp.drawText(full, Qt.AlignCenter | Qt.TextWordWrap, "Drag to move · click to drop\nHold Shift to skip snapping")
    qp.restore()
    return full


# ── lyrics ─────────────────────────────────────────────────────────

def _paint_lyrics(qp, lay, panel, p, state, t, anim):
    fg, mu, ac = p["foreground"], p["muted"], p["accent"]
    np, ly = state.get("np"), state.get("lyrics") or {}
    hits = state.get("lyric_hits")
    if hits is not None:
        hits.clear()
    area = lay["lyrics"]
    if "lyric_head" in lay:
        qp.setFont(_font(9))
        qp.setPen(QColor(mu))
        head = " · ".join(x for x in ((np or {}).get("title"), (np or {}).get("artist")) if x) or "Lyrics"
        qp.drawText(lay["lyric_head"], Qt.AlignLeft | Qt.AlignVCenter,
                    QFontMetricsF(qp.font()).elidedText(head, Qt.ElideRight, lay["lyric_head"].width()))
    align = Qt.AlignHCenter if panel["lyrics_align"] == "center" else Qt.AlignLeft

    def message(text, big=None):
        if big:
            qp.setFont(_font(panel["lyrics_size"] * 1.6, True))
            qp.setPen(QColor(ac))
            qp.drawText(area.adjusted(0, 0, 0, -area.height() * 0.15), Qt.AlignCenter, big)
        qp.setFont(_font(10))
        qp.setPen(QColor(mu))
        r = area.adjusted(0, area.height() * (0.35 if big else 0), 0, 0)
        qp.drawText(r, Qt.AlignCenter | Qt.TextWordWrap, text)

    if not np or np.get("status") == "Stopped" or not np.get("title"):
        return message("Play something to see its lyrics here.")
    st = ly.get("state", "loading")
    if st == "loading":
        return message("Looking for lyrics…")
    if st == "none":
        return message(f"No lyrics found for “{np['title']}”.")
    if st == "error":
        return message("Couldn't reach the lyrics service.\nTrying again in a minute.")
    if st == "instrumental":
        return message("Instrumental", big="♪")
    lines, synced = ly["lines"], st == "synced"
    pos = (np.get("position") or 0.0) + panel["lyrics_offset"] / 1000
    cur = lyric_index(lines, pos) if synced else -1
    font = _font(panel["lyrics_size"], True)
    qp.setFont(font)
    fm = QFontMetricsF(font)
    lh = fm.height() * 1.06
    gap = lh * 0.7
    blocks, y = [], 0.0
    for _ts, text in lines:
        rows = wrap_text(fm, text or "♪", area.width())
        blocks.append((y, rows))
        y += len(rows) * lh + gap
    scroll = state.get("lyric_scroll")
    if scroll is None:
        scroll = lyric_scroll(lines, pos, synced, np.get("length"))
    i0 = int(clamp(math.floor(scroll), 0, len(blocks) - 1))
    frac = scroll - i0
    ytop = blocks[i0][0] + (frac * (blocks[i0 + 1][0] - blocks[i0][0]) if i0 + 1 < len(blocks) else 0)
    base = area.top() + area.height() * 0.3 - ytop
    fade = min(56.0, area.height() * 0.2)
    sung = QColor(ac if panel["lyrics_hl"] == "accent" else fg)
    hover = state.get("hover")
    qp.save()
    qp.setClipRect(area)
    for i, (by, rows) in enumerate(blocks):
        top = base + by
        h = len(rows) * lh
        if top + h < area.top() - lh or top > area.bottom() + lh:
            continue
        ts, text = lines[i]
        if synced:
            alpha = 1.0 if i == cur else (0.32 if i < cur else 0.45)
            if hover == ("lyric", ts) and i != cur:
                alpha = 0.75
        else:
            alpha = 0.85
        if not text:                                          # a gap: ♪ that breathes while it's current
            alpha *= (0.55 + 0.45 * math.sin(t * 3.2)) if i == cur and anim else 1.0
        prog = lyric_wipe(lines, i, pos, np.get("length")) if (i == cur and panel["lyrics_wipe"] and text) else None
        widths = [fm.horizontalAdvance(r) for r in rows]
        filled = (prog or 0.0) * sum(widths)
        for k, row in enumerate(rows):
            ry = top + k * lh
            mid = ry + lh / 2
            edge = clamp(min(mid - area.top(), area.bottom() - mid) / fade)
            if edge <= 0:
                continue
            qp.setOpacity(alpha * edge)
            rw = widths[k]
            x0 = area.left() + ((area.width() - rw) / 2 if align == Qt.AlignHCenter else 0)
            rr = QRectF(x0, ry, rw + 2, lh)
            if prog is None:
                qp.setPen(sung if (i == cur and synced) else QColor(fg))
            else:
                fill = clamp(filled, 0, rw)
                filled -= rw
                g = QLinearGradient(x0 + fill - 10, 0, x0 + fill + 10, 0)
                g.setColorAt(0, sung)
                g.setColorAt(1, _alpha(fg, 0.42))
                qp.setPen(QPen(QBrush(g), 1))
            qp.drawText(rr, Qt.AlignLeft | Qt.AlignVCenter, row)
        if synced and hits is not None:
            vis = QRectF(area.left(), top, area.width(), h).intersected(area)
            if vis.height() > 4:
                hits.append((vis, ts))
    qp.restore()


# ── launcher ───────────────────────────────────────────────────────

def _paint_launcher(qp, lay, panel, p, state, t, anim):
    items, icons = state.get("items", []), state.get("icons", {})
    hover, amt, press = state.get("hover"), state.get("hover_amt", {}), state.get("press", {})
    bg, fg, mu, ac = p["background"], p["foreground"], p["muted"], p["accent"]
    isz = panel["icon_size"]
    if not items:
        qp.setFont(_font(9))
        qp.setPen(QColor(mu))
        qp.drawText(lay["empty"], Qt.AlignCenter | Qt.TextWordWrap, f"Put game shortcuts in {panel['folder']}")
    for i, (it, r) in enumerate(zip(items, lay["items"])):
        h = amt.get(i, 1.0 if hover == ("item", i) else 0.0) if anim else (1.0 if hover == ("item", i) else 0.0)
        pr = press.get(i, 0.0) if anim else 0.0
        if h > 0.01:
            qp.setPen(Qt.NoPen)
            qp.setBrush(_alpha(ac, 0.18 * h))
            qp.drawRoundedRect(r.adjusted(3, 2, -3, -2), 9, 9)
            halo = QRadialGradient(QPointF(r.center().x(), r.top() + 7 + isz / 2), isz * 0.8)
            halo.setColorAt(0, _alpha(ac, 0.35 * h))
            halo.setColorAt(1, _alpha(ac, 0))
            qp.setBrush(QBrush(halo))
            qp.drawEllipse(QPointF(r.center().x(), r.top() + 7 + isz / 2), isz * 0.8, isz * 0.8)
        scale = 1 + 0.10 * h - 0.12 * pr
        s = isz * scale
        cy = r.top() + 7 + isz / 2 - 4 * h + 2 * pr
        ir = QRectF(r.center().x() - s / 2, cy - s / 2, s, s)
        ic = icons.get(it["path"])
        if ic is not None and not ic.isNull():
            ic.paint(qp, ir.toRect())
        else:
            tile = mix(bg, ac, 0.5 + 0.2 * h)
            qp.setPen(Qt.NoPen)
            qp.setBrush(QColor(tile))
            qp.drawRoundedRect(ir, s * 0.22, s * 0.22)
            qp.setPen(QColor(best_text(tile, p)))
            qp.setFont(_font(s * 0.3, True))
            qp.drawText(ir, Qt.AlignCenter, it["name"][:1].upper())
        if panel["labels"]:
            qp.setFont(_font(8.5))
            qp.setPen(QColor(mix(mix(fg, mu, 0.35), fg, h)))
            lr = QRectF(r.left() + 3, r.top() + 7 + isz + 4, r.width() - 6, 16)
            text = QFontMetricsF(qp.font()).elidedText(it["name"], Qt.ElideRight, lr.width())
            qp.drawText(lr, Qt.AlignHCenter | Qt.AlignTop, text)
    for x, y, age in state.get("ripples", []):
        k = clamp(age / 0.55)
        qp.setPen(Qt.NoPen)
        qp.setBrush(_alpha(ac, 0.35 * (1 - k)))
        qp.drawEllipse(QPointF(x, y), 6 + k * 70, 6 + k * 70)


# ── now playing ────────────────────────────────────────────────────

def _draw_art(qp, rect, pm, opacity=1.0):
    if pm is None or pm.isNull():
        return
    sc = pm.scaled(rect.size().toSize(), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    qp.save()
    qp.setOpacity(qp.opacity() * opacity)
    qp.drawPixmap(rect, sc, QRectF((sc.width() - rect.width()) / 2, (sc.height() - rect.height()) / 2,
                                   rect.width(), rect.height()))
    qp.restore()


def _art_placeholder(qp, rect, p):
    g = QLinearGradient(rect.topLeft(), rect.bottomRight())
    _stops(g, p["gradient"])
    qp.fillRect(rect, g)
    qp.setPen(QColor(best_text(p["gradient"][0], p)))
    qp.setFont(_font(rect.height() * 0.3, True))
    qp.drawText(rect, Qt.AlignCenter, "♪")


def _marquee(qp, rect, text, t, since, anim):
    fm = QFontMetricsF(qp.font())
    w = fm.horizontalAdvance(text)
    if w <= rect.width() or not anim:
        qp.drawText(rect, Qt.AlignLeft | Qt.AlignVCenter, fm.elidedText(text, Qt.ElideRight, rect.width()))
        return
    gap, speed, pause = 48.0, 32.0, 2.0
    cycle = pause + (w + gap) / speed
    k = (t - since) % cycle
    off = 0.0 if k < pause else (k - pause) * speed
    qp.save()
    qp.setClipRect(rect)
    base = rect.top() + (rect.height() + fm.ascent() - fm.descent()) / 2
    qp.drawText(QPointF(rect.left() - off, base), text)
    qp.drawText(QPointF(rect.left() - off + w + gap, base), text)
    qp.restore()


def _paint_nowplaying(qp, lay, panel, p, state, t, anim):
    bg, fg, mu, ac = p["background"], p["foreground"], p["muted"], p["accent"]
    np = state.get("np") or {}
    hover = state.get("hover")
    playing = np.get("status") == "Playing"
    ar = lay["art"]
    art, prev, mixk = state.get("art"), state.get("art_prev"), state.get("art_mix", 1.0) if anim else 1.0
    if panel.get("art_style") == "vinyl":
        c = ar.center()
        R = ar.width() / 2
        qp.setPen(Qt.NoPen)
        disc = QRadialGradient(c, R)
        disc.setColorAt(0, QColor("#2a2a2e"))
        disc.setColorAt(1, QColor("#0c0c0e"))
        qp.setBrush(QBrush(disc))
        qp.drawEllipse(c, R, R)
        qp.setBrush(Qt.NoBrush)
        for k in range(5):
            qp.setPen(QPen(_alpha("#ffffff", 0.05 + 0.02 * (k % 2)), 1))
            rr = R * (0.62 + k * 0.075)
            qp.drawEllipse(c, rr, rr)
        sheen = QConicalGradient(c, 45)
        sheen.setColorAt(0.0, _alpha("#ffffff", 0.10))
        sheen.setColorAt(0.12, _alpha("#ffffff", 0.0))
        sheen.setColorAt(0.5, _alpha("#ffffff", 0.10))
        sheen.setColorAt(0.62, _alpha("#ffffff", 0.0))
        sheen.setColorAt(1.0, _alpha("#ffffff", 0.10))
        qp.setPen(Qt.NoPen)
        qp.setBrush(QBrush(sheen))
        qp.drawEllipse(c, R, R)
        lr = QRectF(c.x() - R * 0.55, c.y() - R * 0.55, R * 1.1, R * 1.1)
        qp.save()
        qp.translate(c)
        qp.rotate(state.get("vinyl", 0.0))
        qp.translate(-c)
        clip = QPainterPath()
        clip.addEllipse(lr)
        qp.setClipPath(clip, Qt.IntersectClip)
        if art is None or art.isNull():
            _art_placeholder(qp, lr, p)
        else:
            _draw_art(qp, lr, prev, 1 - mixk)
            _draw_art(qp, lr, art, mixk)
        qp.restore()
        qp.setPen(Qt.NoPen)
        qp.setBrush(QColor(bg))
        qp.drawEllipse(c, R * 0.06, R * 0.06)
    else:
        clip = QPainterPath()
        clip.addRoundedRect(ar, 10, 10)
        qp.save()
        qp.setClipPath(clip, Qt.IntersectClip)
        if (art is None or art.isNull()) and (prev is None or prev.isNull()):
            _art_placeholder(qp, ar, p)
        else:
            if art is None or art.isNull():
                _art_placeholder(qp, ar, p)
            _draw_art(qp, ar, prev, 1 - mixk)
            _draw_art(qp, ar, art, mixk)
        qp.restore()

    title = np.get("title") or ("Nothing playing" if not np else "Unknown title")
    qp.setFont(_font(11.5, True))
    qp.setPen(QColor(fg))
    sr = QRectF(lay["song"])
    if playing and anim:                       # little equalizer next to the title
        sr.setWidth(sr.width() - 22)
        qp.save()
        qp.setPen(Qt.NoPen)
        qp.setBrush(QColor(ac))
        bx = lay["song"].right() - 16
        for k in range(4):
            hk = 4 + 10 * abs(math.sin(t * (5.0 + k * 1.7) + k))
            qp.drawRoundedRect(QRectF(bx + k * 4.2, lay["song"].bottom() - 5 - hk, 3, hk), 1, 1)
        qp.restore()
    _marquee(qp, sr, title, t, state.get("title_since", 0.0), anim)
    qp.setFont(_font(9.5))
    qp.setPen(QColor(ac))
    _marquee(qp, lay["artist"], np.get("artist") or "", t, state.get("title_since", 0.0), anim)
    if "progress" in lay:
        r = lay["progress"]
        length, pos = np.get("length"), np.get("position")
        frac = clamp(pos / length) if length and pos is not None else 0
        qp.setPen(Qt.NoPen)
        qp.setBrush(QColor(mix(bg, fg, 0.18)))
        qp.drawRoundedRect(r, 2.5, 2.5)
        if frac > 0:
            g = QLinearGradient(r.topLeft(), r.topRight())
            _stops(g, [p["accent2"], ac])
            qp.setBrush(QBrush(g))
            fill = QRectF(r.left(), r.top(), max(5, r.width() * frac), r.height())
            qp.drawRoundedRect(fill, 2.5, 2.5)
            if playing and anim:                # soft light travelling along the bar
                sx = fill.left() + (t * 60) % max(1, fill.width() + 40) - 20
                sg = QLinearGradient(sx - 20, 0, sx + 20, 0)
                sg.setColorAt(0, _alpha("#ffffff", 0))
                sg.setColorAt(0.5, _alpha("#ffffff", 0.45))
                sg.setColorAt(1, _alpha("#ffffff", 0))
                qp.save()
                qp.setClipRect(fill)
                qp.setBrush(QBrush(sg))
                qp.drawRect(fill)
                qp.restore()
            if hover and hover[0] == "seek":
                qp.setBrush(QColor(fg))
                qp.drawEllipse(QPointF(r.left() + r.width() * frac, r.center().y()), 5, 5)
        qp.setFont(_font(8))
        qp.setPen(QColor(mu))
        qp.drawText(lay["times"], Qt.AlignLeft | Qt.AlignVCenter, fmt_time(pos) if np else "")
        qp.drawText(lay["times"], Qt.AlignRight | Qt.AlignVCenter, fmt_time(length) if np else "")
    pulse = state.get("glow", 0.0) if (playing and anim) else 0.0
    for key in ("prev", "play", "next"):
        if key not in lay:
            continue
        r = lay[key]
        if key == "play":
            g = 1 + 0.10 * pulse
            r = QRectF(r.center().x() - r.width() * g / 2, r.center().y() - r.height() * g / 2,
                       r.width() * g, r.height() * g)
            if pulse > 0.05:
                qp.setPen(Qt.NoPen)
                qp.setBrush(_alpha(ac, 0.25 * pulse))
                qp.drawEllipse(r.adjusted(-5, -5, 5, 5))
            qp.setPen(Qt.NoPen)
            qp.setBrush(QColor(mix(ac, fg, 0.15) if hover == ("play", None) else ac))
            qp.drawEllipse(r)
            _draw_transport_icon(qp, "pause" if playing else "play", r, best_text(ac, p))
        else:
            if hover == (key, None):
                qp.setPen(Qt.NoPen)
                qp.setBrush(_alpha(ac, 0.22))
                qp.drawEllipse(r)
            _draw_transport_icon(qp, key, r, fg)


# ── clock ──────────────────────────────────────────────────────────

def _paint_clock(qp, lay, panel, p, state, t, anim):
    bg, fg, mu, ac, ac2 = (p[k] for k in ("background", "foreground", "muted", "accent", "accent2"))
    now = state.get("now") or time.time()
    lt = time.localtime(now)
    frac = now % 1 if anim else 0.0
    sec = lt.tm_sec + frac
    twelve = panel["twelve_hour"]
    hh = time.strftime("%I", lt).lstrip("0") if twelve else time.strftime("%H", lt)
    mm = time.strftime("%M", lt)
    ampm = time.strftime("%p", lt) if twelve else ""
    try:
        date = time.strftime(panel["date_format"], lt)
    except ValueError:
        date = panel["date_format"]
    style = panel["clock_style"]
    cs = panel["clock_size"]

    def draw_time(rect, size):
        f = _font(size * 0.75, True)
        qp.setFont(f)
        fm = QFontMetricsF(f)
        small = _font(size * 0.26, True)
        parts = [hh, ":", mm]
        w = sum(fm.horizontalAdvance(x) for x in parts)
        aw = QFontMetricsF(small).horizontalAdvance(" " + ampm) if ampm else 0
        x = rect.center().x() - (w + aw) / 2
        y = rect.center().y() + (fm.ascent() - fm.descent()) / 2
        base_op = qp.opacity()
        blink = 0.35 + 0.65 * (0.5 + 0.5 * math.cos(2 * math.pi * frac)) if anim and panel["show_seconds"] else 1.0
        for k, part in enumerate(parts):
            qp.setOpacity(base_op * (blink if k == 1 else 1.0))
            qp.setPen(QColor(ac if k == 1 else fg))
            qp.drawText(QPointF(x, y), part)
            x += fm.horizontalAdvance(part)
        qp.setOpacity(base_op)
        if ampm:
            qp.setFont(small)
            qp.setPen(QColor(mu))
            qp.drawText(QPointF(x, y), " " + ampm)

    if style == "digital":
        op = qp.opacity()
        draw_time(lay["time"], cs * 1.25)
        qp.setOpacity(op)
        if "date" in lay:
            qp.setFont(_font(max(8, cs * 0.24)))
            qp.setPen(QColor(ac))
            qp.drawText(lay["date"], Qt.AlignCenter, date)
        if "secbar" in lay:
            r = lay["secbar"]
            qp.setPen(Qt.NoPen)
            qp.setBrush(_alpha(fg, 0.12))
            qp.drawRoundedRect(r, 2, 2)
            k = sec / 60
            g = QLinearGradient(r.topLeft(), r.topRight())
            _stops(g, [ac2, ac])
            qp.setBrush(QBrush(g))
            qp.drawRoundedRect(QRectF(r.left(), r.top(), max(4, r.width() * k), r.height()), 2, 2)
            tip = QPointF(r.left() + r.width() * k, r.center().y())
            halo = QRadialGradient(tip, 9)
            halo.setColorAt(0, _alpha(ac, 0.8))
            halo.setColorAt(1, _alpha(ac, 0))
            qp.setBrush(QBrush(halo))
            qp.drawEllipse(tip, 9, 9)
        return

    face = lay["face"]
    c = face.center()
    R = face.width() / 2
    if style == "ring":
        wd = max(4.0, R * 0.07)
        ring = face.adjusted(wd, wd, -wd, -wd)
        qp.setBrush(Qt.NoBrush)
        qp.setPen(QPen(_alpha(fg, 0.10), wd, Qt.SolidLine, Qt.RoundCap))
        qp.drawEllipse(ring)
        if panel["show_seconds"]:
            k = sec / 60
            g = QConicalGradient(c, 90)
            g.setColorAt(0.0, QColor(ac))
            g.setColorAt(1 - max(0.001, k), QColor(ac2))
            g.setColorAt(1.0, QColor(ac))
            qp.setPen(QPen(QBrush(g), wd, Qt.SolidLine, Qt.RoundCap))
            qp.drawArc(ring, 90 * 16, -int(k * 360 * 16))
            a = math.radians(90 - k * 360)
            tip = QPointF(c.x() + ring.width() / 2 * math.cos(a), c.y() - ring.height() / 2 * math.sin(a))
            halo = QRadialGradient(tip, wd * 2.4)
            halo.setColorAt(0, _alpha(ac, 0.9))
            halo.setColorAt(1, _alpha(ac, 0))
            qp.setPen(Qt.NoPen)
            qp.setBrush(QBrush(halo))
            qp.drawEllipse(tip, wd * 2.4, wd * 2.4)
        tr = QRectF(face.left(), c.y() - cs * 0.62, face.width(), cs * 0.95)
        op = qp.opacity()
        draw_time(tr, cs)
        qp.setOpacity(op)
        if panel["show_date"]:
            dr = QRectF(face.left() + R * 0.22, c.y() + cs * 0.38, face.width() - R * 0.44, cs * 0.4)
            size = max(7.0, cs * 0.2)
            while size > 6.5 and QFontMetricsF(_font(size)).horizontalAdvance(date) > dr.width():
                size -= 0.5                     # shrink to fit inside the ring before eliding
            qp.setFont(_font(size))
            qp.setPen(QColor(mu))
            qp.drawText(dr, Qt.AlignCenter, QFontMetricsF(qp.font()).elidedText(date, Qt.ElideRight, dr.width()))
        return

    # analog
    qp.setPen(QPen(_alpha(fg, 0.15), 1.2))
    qp.setBrush(_alpha(mix(bg, p["surface"], 0.5), 0.55))
    qp.drawEllipse(c, R - 1, R - 1)
    for k in range(60):
        a = math.radians(k * 6)
        big = k % 5 == 0
        r1, r2 = R * (0.84 if big else 0.9), R * 0.95
        qp.setPen(QPen(QColor(ac2) if big else _alpha(fg, 0.35), 2.2 if big else 1, Qt.SolidLine, Qt.RoundCap))
        qp.drawLine(QPointF(c.x() + r1 * math.sin(a), c.y() - r1 * math.cos(a)),
                    QPointF(c.x() + r2 * math.sin(a), c.y() - r2 * math.cos(a)))

    def hand(angle_deg, length, width, col, tail=0.0):
        a = math.radians(angle_deg)
        qp.setPen(QPen(QColor(col), width, Qt.SolidLine, Qt.RoundCap))
        qp.drawLine(QPointF(c.x() - tail * math.sin(a), c.y() + tail * math.cos(a)),
                    QPointF(c.x() + length * math.sin(a), c.y() - length * math.cos(a)))
    minute = lt.tm_min + sec / 60
    hour = lt.tm_hour % 12 + minute / 60
    hand(hour * 30, R * 0.5, max(3, R * 0.06), fg)
    hand(minute * 6, R * 0.74, max(2, R * 0.04), fg)
    if panel["show_seconds"]:
        hand(sec * 6, R * 0.82, 1.6, ac, tail=R * 0.15)
    qp.setPen(Qt.NoPen)
    qp.setBrush(QColor(ac))
    qp.drawEllipse(c, R * 0.045, R * 0.045)
    if "date" in lay:
        qp.setFont(_font(max(8, cs * 0.24)))
        qp.setPen(QColor(ac))
        qp.drawText(lay["date"], Qt.AlignCenter, date)


# ── system gauges ──────────────────────────────────────────────────

def fmt_rate(bps):
    for unit, size in (("GB/s", 1e9), ("MB/s", 1e6), ("KB/s", 1e3)):
        if bps >= size:
            return f"{bps / size:.1f} {unit}"
    return f"{int(bps)} B/s"


def _paint_system(qp, lay, panel, p, state, t, anim):
    bg, fg, mu, ac, ac2 = (p[k] for k in ("background", "foreground", "muted", "accent", "accent2"))
    stats, shown = state.get("stats") or {}, state.get("shown") or {}
    names = dict(SYSTEM_METRICS)
    if "empty" in lay:
        qp.setFont(_font(9))
        qp.setPen(QColor(mu))
        qp.drawText(lay["empty"], Qt.AlignCenter, "Pick what to show in WetPaint")
    for m, r in lay["gauges"]:
        target, text = stats.get(m, (0.0, "–"))
        frac = clamp(shown.get(m, target))
        wd = max(4.0, r.width() * 0.085)
        arc = r.adjusted(wd, wd, -wd, -wd)
        qp.setBrush(Qt.NoBrush)
        qp.setPen(QPen(_alpha(fg, 0.10), wd, Qt.SolidLine, Qt.RoundCap))
        qp.drawArc(arc, 225 * 16, -270 * 16)
        hot = frac > 0.85
        col = p["ansi"][1] if hot else ac
        if frac > 0.003:
            g = QConicalGradient(arc.center(), 225)
            g.setColorAt(0.0, QColor(ac2))
            g.setColorAt(0.75, QColor(col))
            g.setColorAt(1.0, QColor(ac2))
            qp.setPen(QPen(QBrush(g), wd, Qt.SolidLine, Qt.RoundCap))
            qp.drawArc(arc, 225 * 16, -int(frac * 270 * 16))
            a = math.radians(225 - frac * 270)
            tip = QPointF(arc.center().x() + arc.width() / 2 * math.cos(a),
                          arc.center().y() - arc.height() / 2 * math.sin(a))
            pulse = 0.55 + 0.45 * math.sin(t * 3 + r.left() * 0.05) if anim else 0.8
            halo = QRadialGradient(tip, wd * 1.9)
            halo.setColorAt(0, _alpha(col, 0.75 * pulse))
            halo.setColorAt(1, _alpha(col, 0))
            qp.setPen(Qt.NoPen)
            qp.setBrush(QBrush(halo))
            qp.drawEllipse(tip, wd * 1.9, wd * 1.9)
        qp.setFont(_font(max(7, r.height() * 0.16), True))
        qp.setPen(QColor(fg))
        qp.drawText(r, Qt.AlignCenter, text)
        qp.setFont(_font(8.5))
        qp.setPen(QColor(mu))
        qp.drawText(QRectF(r.left() - 10, r.bottom() + 2, r.width() + 20, 18), Qt.AlignHCenter | Qt.AlignTop,
                    names.get(m, m))
    if "cores" in lay:
        _paint_cores(qp, lay, p, state, t, anim)
    if "net" in lay:
        down, up = stats.get("net", (0.0, 0.0))
        r = lay["net"]
        qp.setFont(_font(9))
        half = QRectF(r.left(), r.top(), r.width() / 2, r.height())
        for k, (label, val, col) in enumerate((("Down", down, ac2), ("Up", up, ac))):
            hr = half.translated(k * r.width() / 2, 0)
            qp.setPen(QColor(mu))
            qp.drawText(hr, Qt.AlignLeft | Qt.AlignVCenter, label)
            qp.setPen(QColor(col))
            qp.drawText(hr.adjusted(0, 0, -12, 0), Qt.AlignRight | Qt.AlignVCenter, fmt_rate(val))


# ── weather ────────────────────────────────────────────────────────

WEATHER_CODES = {
    "clear": (113,), "partly": (116,), "cloudy": (119, 122), "fog": (143, 248, 260),
    "rain": (176, 263, 266, 293, 296, 299, 302, 305, 308, 353, 356, 359),
    "snow": (179, 227, 230, 323, 326, 329, 332, 335, 338, 368, 371, 392, 395),
    "sleet": (182, 185, 281, 284, 311, 314, 317, 320, 350, 362, 365, 374, 377),
    "thunder": (200, 386, 389)}


def weather_kind(code):
    for kind, codes in WEATHER_CODES.items():
        if code in codes:
            return kind
    return "cloudy"


def _cloud_path(cx, cy, s):
    path = QPainterPath()
    path.setFillRule(Qt.WindingFill)           # overlapping puffs merge instead of cutting holes
    path.addEllipse(QPointF(cx - s * 0.32, cy + s * 0.06), s * 0.26, s * 0.22)
    path.addEllipse(QPointF(cx + s * 0.02, cy - s * 0.1), s * 0.32, s * 0.3)
    path.addEllipse(QPointF(cx + s * 0.34, cy + s * 0.06), s * 0.24, s * 0.2)
    path.addRoundedRect(QRectF(cx - s * 0.56, cy + s * 0.02, s * 1.12, s * 0.26), s * 0.13, s * 0.13)
    return path.simplified()


def draw_weather_icon(qp, rect, kind, t, p, night=False):
    """Animated weather icon drawn in the palette's colors; t (seconds) drives the motion."""
    fg, bg = p["foreground"], p["background"]
    sun_col, wet, bolt = p["ansi"][3], p["ansi"][6], p["ansi"][3]
    cloud_col = mix(fg, bg, 0.12)
    s = min(rect.width(), rect.height())
    cx, cy = rect.center().x(), rect.center().y()
    qp.save()
    qp.setRenderHint(QPainter.Antialiasing)
    qp.setPen(Qt.NoPen)

    def sun(x, y, r):
        qp.save()
        qp.translate(x, y)
        qp.rotate(t * 18)
        for k in range(8):
            qp.rotate(45)
            ln = r * (0.42 + 0.08 * math.sin(t * 2.4 + k))
            qp.setPen(QPen(QColor(sun_col), max(1.5, r * 0.13), Qt.SolidLine, Qt.RoundCap))
            qp.drawLine(QPointF(r * 1.25, 0), QPointF(r * 1.25 + ln, 0))
        qp.restore()
        g = QRadialGradient(QPointF(x, y), r * 1.2)
        g.setColorAt(0, QColor(adjust(sun_col, 0.12)))
        g.setColorAt(1, QColor(sun_col))
        qp.setPen(Qt.NoPen)
        qp.setBrush(QBrush(g))
        qp.drawEllipse(QPointF(x, y), r, r)

    def moon(x, y, r):
        disc = QPainterPath()
        disc.addEllipse(QPointF(x, y), r, r)
        cut = QPainterPath()
        cut.addEllipse(QPointF(x + r * 0.55, y - r * 0.35), r * 0.9, r * 0.9)
        qp.fillPath(disc.subtracted(cut), QColor(mix(fg, sun_col, 0.35)))
        for k, (sx, sy) in enumerate(((-0.9, -0.6), (0.9, 0.5), (0.2, -1.05))):
            a = 0.3 + 0.7 * (0.5 + 0.5 * math.sin(t * 2.2 + k * 2.1))
            qp.setBrush(_alpha(fg, a))
            qp.drawEllipse(QPointF(x + sx * r * 1.25, y + sy * r), r * 0.07, r * 0.07)

    def cloud(x, y, size, col=None, alpha=1.0):
        bob = math.sin(t * 1.3) * size * 0.03
        drift = math.sin(t * 0.6) * size * 0.04
        qp.fillPath(_cloud_path(x + drift, y + bob, size), _alpha(col or cloud_col, alpha))

    if kind == "clear":
        (moon if night else sun)(cx, cy, s * 0.22)
    elif kind == "partly":
        (moon if night else sun)(cx + s * 0.16, cy - s * 0.14, s * 0.17)
        cloud(cx - s * 0.06, cy + s * 0.12, s * 0.62)
    elif kind == "cloudy":
        cloud(cx + s * 0.14, cy - s * 0.1, s * 0.48, mix(cloud_col, bg, 0.35))
        cloud(cx - s * 0.04, cy + s * 0.08, s * 0.68)
    elif kind == "fog":
        cloud(cx, cy - s * 0.12, s * 0.6, alpha=0.85)
        for k in range(3):
            off = math.sin(t * 0.9 + k * 1.3) * s * 0.07
            qp.setPen(QPen(_alpha(fg, 0.55), max(1.5, s * 0.04), Qt.SolidLine, Qt.RoundCap))
            y = cy + s * (0.16 + k * 0.1)
            qp.drawLine(QPointF(cx - s * 0.3 + off, y), QPointF(cx + s * 0.3 + off, y))
    else:
        top = cy - s * 0.12
        span = s * 0.36
        for k in range(5):
            x = cx - s * 0.26 + k * s * 0.13
            for j in range(2):
                phase = (t * (0.9 if kind == "snow" else 1.6) + k * 0.37 + j * 0.5) % 1.0
                y = top + s * 0.18 + phase * span
                a = math.sin(phase * math.pi)
                if kind == "snow" or (kind == "sleet" and k % 2):
                    sway = math.sin(t * 2 + k) * s * 0.03
                    qp.setPen(Qt.NoPen)
                    qp.setBrush(_alpha(fg, a))
                    qp.drawEllipse(QPointF(x + sway, y), s * 0.03, s * 0.03)
                else:
                    qp.setPen(QPen(_alpha(wet, a), max(1.2, s * 0.03), Qt.SolidLine, Qt.RoundCap))
                    qp.drawLine(QPointF(x, y), QPointF(x - s * 0.03, y + s * 0.08))
        cloud(cx, top, s * 0.66, mix(cloud_col, bg, 0.2) if kind == "thunder" else None)
        if kind == "thunder":
            k = t % 3.4
            flash = 1.0 if k < 0.12 or 0.25 < k < 0.33 else 0.0
            if flash:
                qp.fillPath(_cloud_path(cx, top, s * 0.66), _alpha("#ffffff", 0.25))
            bolt_path = QPainterPath(QPointF(cx + s * 0.02, top + s * 0.14))
            for dx, dy in ((-0.1, 0.2), (0.02, 0.2), (-0.06, 0.38), (0.12, 0.14), (0.0, 0.14), (0.08, 0.0)):
                bolt_path.lineTo(cx + s * dx, top + s * dy)
            bolt_path.closeSubpath()
            qp.fillPath(bolt_path, _alpha(bolt, 0.35 + 0.65 * flash))
    qp.restore()


SAMPLE_WEATHER = {"temp": 64, "feels": 62, "unit": "F", "desc": "Partly cloudy", "code": 116, "humidity": 58,
                  "wind": "7 mph", "area": "Your town", "night": False,
                  "days": [{"name": "Today", "code": 116, "hi": 68, "lo": 51},
                           {"name": "Mon", "code": 296, "hi": 61, "lo": 49},
                           {"name": "Tue", "code": 113, "hi": 70, "lo": 50}]}


def sample_weather(units="us"):
    if units == "us":
        return SAMPLE_WEATHER
    c = lambda f: round((f - 32) * 5 / 9)  # noqa: E731
    w = dict(SAMPLE_WEATHER, temp=c(64), feels=c(62), unit="C", wind="11 km/h")
    w["days"] = [dict(d, hi=c(d["hi"]), lo=c(d["lo"])) for d in SAMPLE_WEATHER["days"]]
    return w


def _paint_weather(qp, lay, panel, p, state, t, anim):
    fg, mu, ac = p["foreground"], p["muted"], p["accent"]
    w = state.get("weather")
    err = state.get("weather_error")
    if not w:
        draw_weather_icon(qp, lay["wicon"], "cloudy", t, p)
        qp.setFont(_font(10))
        qp.setPen(QColor(mu))
        qp.drawText(lay["wtemp"].united(lay["wdesc"]), Qt.AlignLeft | Qt.AlignVCenter | Qt.TextWordWrap,
                    f"Couldn't get the weather ({err})" if err else "Getting the weather…")
        return
    draw_weather_icon(qp, lay["wicon"], weather_kind(w["code"]), t, p, w.get("night", False))
    qp.setFont(_font(25, True))
    qp.setPen(QColor(fg))
    fm = QFontMetricsF(qp.font())
    temp = f"{w['temp']}°"
    qp.drawText(lay["wtemp"], Qt.AlignLeft | Qt.AlignVCenter, temp)
    qp.setFont(_font(10, True))
    qp.setPen(QColor(mu))
    qp.drawText(lay["wtemp"].adjusted(fm.horizontalAdvance(temp) + 2, 6, 0, 0), Qt.AlignLeft | Qt.AlignTop,
                w["unit"])
    qp.setFont(_font(10))
    qp.setPen(QColor(ac))
    fm = QFontMetricsF(qp.font())
    qp.drawText(lay["wdesc"], Qt.AlignLeft | Qt.AlignVCenter, fm.elidedText(w["desc"], Qt.ElideRight,
                                                                            lay["wdesc"].width()))
    qp.setFont(_font(8.5))
    qp.setPen(QColor(mu))
    more = f"Feels {w['feels']}° · {w['humidity']}% · {w['wind']}"
    fm = QFontMetricsF(qp.font())
    qp.drawText(lay["wmore"], Qt.AlignLeft | Qt.AlignVCenter, fm.elidedText(more, Qt.ElideRight,
                                                                            lay["wmore"].width()))
    for k, (d, r) in enumerate(zip(w.get("days", []), lay.get("days", []))):
        qp.setPen(Qt.NoPen)
        qp.setBrush(_alpha(fg, 0.05))
        qp.drawRoundedRect(r.adjusted(3, 0, -3, 0), 9, 9)
        qp.setFont(_font(8.5, True))
        qp.setPen(QColor(mu))
        qp.drawText(QRectF(r.left(), r.top() + 4, r.width(), 16), Qt.AlignHCenter | Qt.AlignTop, d["name"])
        draw_weather_icon(qp, QRectF(r.center().x() - 17, r.top() + 20, 34, 34), weather_kind(d["code"]),
                          t * 0.8 + k, p)
        qp.setFont(_font(9, True))
        hi, lo = f"{d['hi']}°", f"  {d['lo']}°"
        fmh = QFontMetricsF(qp.font())
        x = r.center().x() - (fmh.horizontalAdvance(hi) + fmh.horizontalAdvance(lo)) / 2
        qp.setPen(QColor(fg))
        qp.drawText(QPointF(x, r.bottom() - 6), hi)
        qp.setPen(QColor(mu))
        qp.drawText(QPointF(x + fmh.horizontalAdvance(hi), r.bottom() - 6), lo)


# ── calendar ───────────────────────────────────────────────────────

def _chevron(qp, r, left, col):
    c = r.center()
    s = r.width() * 0.18
    d = -1 if left else 1
    qp.setPen(QPen(QColor(col), 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    qp.setBrush(Qt.NoBrush)
    path = QPainterPath(QPointF(c.x() - d * s * 0.5, c.y() - s))
    path.lineTo(c.x() + d * s * 0.5, c.y())
    path.lineTo(c.x() - d * s * 0.5, c.y() + s)
    qp.drawPath(path)


def _paint_calendar(qp, lay, panel, p, state, t, anim):
    import datetime
    bg, fg, mu, ac = p["background"], p["foreground"], p["muted"], p["accent"]
    today = datetime.date.fromtimestamp(state.get("now") or time.time())
    year, month = shift_month(today.year, today.month, state.get("month_offset", 0))
    hover = state.get("hover")
    qp.setFont(_font(11.5, True))
    qp.setPen(QColor(fg))
    qp.drawText(lay["cal_head"], Qt.AlignLeft | Qt.AlignVCenter,
                datetime.date(year, month, 1).strftime("%B %Y"))
    for key, left in (("cal_prev", True), ("cal_next", False)):
        r = lay[key]
        if hover == ("month", -1 if left else 1):
            qp.setPen(Qt.NoPen)
            qp.setBrush(_alpha(ac, 0.22))
            qp.drawEllipse(r)
        _chevron(qp, r, left, fg)
    names = ["Su", "Mo", "Tu", "We", "Th", "Fr", "Sa"] if panel["week_start"] == "sunday" else \
        ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]
    qp.setFont(_font(8, True))
    qp.setPen(QColor(mu))
    for name, r in zip(names, lay["cal_names"]):
        qp.drawText(r, Qt.AlignCenter, name)
    slide = state.get("month_anim", 0.0) if anim else 0.0      # -1..1 while changing months
    qp.save()
    if slide:
        qp.translate(slide * 24, 0)
        qp.setOpacity(qp.opacity() * (1 - abs(slide)))
    weeks = calendar_weeks(year, month, panel["week_start"])
    days = [d for w in weeks for d in w]
    for d, r in zip(days, lay["cal_cells"]):
        inside = d.month == month
        c = r.center()
        rr = min(r.width(), r.height()) * 0.42
        if d == today:
            pulse = 0.5 + 0.5 * math.sin(t * 2.2) if anim else 0.6
            halo = QRadialGradient(c, rr * 1.9)
            halo.setColorAt(0, _alpha(ac, 0.45 * pulse))
            halo.setColorAt(1, _alpha(ac, 0))
            qp.setPen(Qt.NoPen)
            qp.setBrush(QBrush(halo))
            qp.drawEllipse(c, rr * 1.9, rr * 1.9)
            qp.setBrush(QColor(ac))
            qp.drawEllipse(c, rr, rr)
            qp.setPen(QColor(best_text(ac, p)))
            qp.setFont(_font(9.5, True))
        else:
            weekend = d.weekday() >= 5
            qp.setPen(QColor(fg if inside and not weekend else mix(fg, mu, 0.5) if inside else
                             mix(mu, bg, 0.45)))
            qp.setFont(_font(9.5))
        qp.drawText(r, Qt.AlignCenter, str(d.day))
    qp.restore()


# ── countdown ──────────────────────────────────────────────────────

def _paint_countdown(qp, lay, panel, p, state, t, anim):
    bg, fg, mu, ac = p["background"], p["foreground"], p["muted"], p["accent"]
    now = state.get("now") or time.time()
    target = parse_target(panel["target"])
    qp.setFont(_font(11, True))
    qp.setPen(QColor(fg))
    fm = QFontMetricsF(qp.font())
    qp.drawText(lay["cd_event"], Qt.AlignCenter, fm.elidedText(panel["event"] or "Countdown", Qt.ElideRight,
                                                               lay["cd_event"].width()))
    qp.setFont(_font(8))
    qp.setPen(QColor(mu))
    if target is None:
        qp.drawText(lay["cd_target"], Qt.AlignCenter, "Set a date like 2026-12-25 18:00")
        target = now
    else:
        qp.drawText(lay["cd_target"], Qt.AlignCenter, time.strftime("%A %d %B %Y, %H:%M", time.localtime(target)))
    remaining = target - now
    done = remaining <= 0
    parts = countdown_parts(remaining)
    units = [("days", 10 ** 9), ("hours", 24), ("minutes", 60), ("seconds", 60)]
    for k, ((unit, wrap), card, label) in enumerate(zip(units, lay["cd_cards"], lay["cd_labels"])):
        qp.setPen(Qt.NoPen)
        qp.setBrush(QColor(mix(bg, fg, 0.08)))
        qp.drawRoundedRect(card, 10, 10)
        value = parts[unit]
        # how long since this unit last changed → roll the old digit up and the new one in
        period = {"days": 86400, "hours": 3600, "minutes": 60, "seconds": 1}[unit]
        since = period - (remaining % period) if remaining > 0 else 99
        roll = clamp(since / 0.45) if anim and not done else 1.0
        old = (value + 1) % wrap if unit != "days" else value + 1
        qp.save()
        clip = QPainterPath()
        clip.addRoundedRect(card, 10, 10)
        qp.setClipPath(clip, Qt.IntersectClip)
        qp.setFont(_font(card.height() * 0.36, True))
        e = ease_out(roll)
        base = qp.opacity()
        if e < 1:
            qp.setOpacity(base * (1 - e))
            qp.setPen(QColor(fg))
            qp.drawText(card.translated(0, -e * card.height() * 0.6), Qt.AlignCenter, f"{old:02d}")
            qp.setOpacity(base * e)
        qp.setPen(QColor(ac if done else fg))
        qp.drawText(card.translated(0, (1 - e) * card.height() * 0.6), Qt.AlignCenter, f"{value:02d}")
        qp.restore()
        qp.setPen(QPen(_alpha(bg, 0.5), 1))
        qp.drawLine(QPointF(card.left() + 6, card.center().y()), QPointF(card.right() - 6, card.center().y()))
        qp.setFont(_font(7.5, True))
        qp.setPen(QColor(mu))
        qp.drawText(label, Qt.AlignCenter, unit.upper())
    if done:
        qp.setFont(_font(11, True))
        qp.setPen(QColor(ac))
        qp.drawText(lay["cd_event"].translated(0, 0), Qt.AlignRight | Qt.AlignVCenter, "It's here!")


# ── drives ─────────────────────────────────────────────────────────

def _paint_drives(qp, lay, panel, p, state, t, anim):
    bg, fg, mu, ac, ac2 = (p[k] for k in ("background", "foreground", "muted", "accent", "accent2"))
    drives = state.get("drives") or []
    shown = state.get("drive_shown") or {}
    if not drives:
        qp.setFont(_font(9))
        qp.setPen(QColor(mu))
        qp.drawText(lay["drive_rows"][0], Qt.AlignCenter, "No drives found")
        return
    for d, r in zip(drives, lay["drive_rows"]):
        frac = clamp(shown.get(d["mount"], d["used"] / d["total"]))
        qp.setFont(_font(9.5, True))
        qp.setPen(QColor(fg))
        qp.drawText(QRectF(r.left(), r.top(), r.width(), 18), Qt.AlignLeft | Qt.AlignVCenter, d["label"])
        qp.setFont(_font(8.5))
        qp.setPen(QColor(mu))
        qp.drawText(QRectF(r.left(), r.top(), r.width(), 18), Qt.AlignRight | Qt.AlignVCenter,
                    f"{fmt_bytes(d['total'] - d['used'])} free of {fmt_bytes(d['total'])}")
        bar = QRectF(r.left(), r.top() + 23, r.width(), 7)
        qp.setPen(Qt.NoPen)
        qp.setBrush(_alpha(fg, 0.10))
        qp.drawRoundedRect(bar, 3.5, 3.5)
        g = QLinearGradient(bar.topLeft(), bar.topRight())
        _stops(g, [ac2, p["ansi"][1] if frac > 0.9 else ac])
        qp.setBrush(QBrush(g))
        fill = QRectF(bar.left(), bar.top(), max(7, bar.width() * frac), bar.height())
        qp.drawRoundedRect(fill, 3.5, 3.5)
        if anim:
            sx = fill.left() + (t * 45 + r.top()) % max(1, fill.width() + 60) - 30
            sg = QLinearGradient(sx - 24, 0, sx + 24, 0)
            sg.setColorAt(0, _alpha("#ffffff", 0))
            sg.setColorAt(0.5, _alpha("#ffffff", 0.3))
            sg.setColorAt(1, _alpha("#ffffff", 0))
            qp.save()
            qp.setClipRect(fill)
            qp.setBrush(QBrush(sg))
            qp.drawRect(fill)
            qp.restore()


# ── network graph ──────────────────────────────────────────────────

def _paint_network(qp, lay, panel, p, state, t, anim):
    bg, fg, mu, ac, ac2 = (p[k] for k in ("background", "foreground", "muted", "accent", "accent2"))
    hist = state.get("net_hist") or []
    gr = lay["graph"]
    qp.setPen(QPen(_alpha(fg, 0.07), 1))
    for k in range(1, 4):
        y = gr.top() + gr.height() * k / 4
        qp.drawLine(QPointF(gr.left(), y), QPointF(gr.right(), y))
    n = max(2, panel["graph_seconds"])
    top = max(state.get("net_max", 0.0), 1024.0)
    phase = state.get("net_phase", 0.0) if anim else 0.0      # 0..1 between samples → smooth scrolling
    step = gr.width() / (n - 1)
    qp.save()
    qp.setClipRect(gr)
    for idx, col in ((0, ac2), (1, ac)):
        vals = [h[idx] for h in hist[-(n + 1):]]
        if len(vals) < 2:
            continue
        pts = [QPointF(gr.right() - (len(vals) - 1 - i + phase) * step,
                       gr.bottom() - clamp(v / top) * gr.height() * 0.92) for i, v in enumerate(vals)]
        line = _smooth_path(pts)
        if idx == 0:
            area = QPainterPath(line)
            area.lineTo(pts[-1].x(), gr.bottom())
            area.lineTo(pts[0].x(), gr.bottom())
            area.closeSubpath()
            g = QLinearGradient(0, gr.top(), 0, gr.bottom())
            g.setColorAt(0, _alpha(col, 0.45))
            g.setColorAt(1, _alpha(col, 0.02))
            qp.fillPath(area, QBrush(g))
        qp.setPen(QPen(QColor(col), 1.8 if idx == 0 else 1.4, Qt.SolidLine if idx == 0 else Qt.DashLine))
        qp.setBrush(Qt.NoBrush)
        qp.drawPath(line)
        tip = pts[-1]
        halo = QRadialGradient(tip, 7)
        halo.setColorAt(0, _alpha(col, 0.9))
        halo.setColorAt(1, _alpha(col, 0))
        qp.setPen(Qt.NoPen)
        qp.setBrush(QBrush(halo))
        qp.drawEllipse(tip, 7, 7)
    qp.restore()
    down, up = hist[-1] if hist else (0.0, 0.0)
    r = lay["netinfo"]
    qp.setFont(_font(9))
    half = QRectF(r.left(), r.top(), r.width() / 2 - 8, r.height())
    for k, (label, val, col) in enumerate((("Down", down, ac2), ("Up", up, ac))):
        hr = half.translated(k * (r.width() / 2 + 8), 0)
        qp.setPen(QColor(mu))
        qp.drawText(hr, Qt.AlignLeft | Qt.AlignVCenter, label)
        qp.setPen(QColor(col))
        qp.drawText(hr, Qt.AlignRight | Qt.AlignVCenter, fmt_rate(val))
    qp.setFont(_font(7.5))
    qp.setPen(QColor(mu))
    qp.drawText(gr.adjusted(4, 2, -4, 0), Qt.AlignRight | Qt.AlignTop, fmt_rate(top))


# ── notes ──────────────────────────────────────────────────────────

def _paint_notes(qp, lay, panel, p, state, t, anim):
    fg, mu, ac = p["foreground"], p["muted"], p["accent"]
    hover = state.get("hover")
    checks = state.get("check_anim", {})
    for kind, text, idx, r in lay["note_rows"]:
        if kind == "gap":
            continue
        if kind == "h":
            qp.setFont(_font(10.5, True))
            qp.setPen(QColor(ac))
            fm = QFontMetricsF(qp.font())
            qp.drawText(r.adjusted(0, 4, 0, 0), Qt.AlignLeft | Qt.AlignVCenter,
                        fm.elidedText(text, Qt.ElideRight, r.width()))
            continue
        x = r.left()
        if kind in ("todo", "done"):
            box = QRectF(x + 1, r.center().y() - 7, 14, 14)
            k = checks.get(idx, 1.0) if anim else 1.0
            on = kind == "done"
            if hover == ("check", idx):
                qp.setPen(Qt.NoPen)
                qp.setBrush(_alpha(ac, 0.15))
                qp.drawRoundedRect(r.adjusted(-4, 0, 4, 0), 6, 6)
            qp.setPen(QPen(QColor(ac if on else mix(fg, mu, 0.4)), 1.5))
            qp.setBrush(QColor(ac) if on else Qt.NoBrush)
            if on and k < 1:
                g = 0.6 + 0.4 * ease_out(k)                   # tick pops in
                c = box.center()
                qp.drawRoundedRect(QRectF(c.x() - 7 * g, c.y() - 7 * g, 14 * g, 14 * g), 4, 4)
            else:
                qp.drawRoundedRect(box, 4, 4)
            if on:
                tick = QPainterPath(QPointF(box.left() + 3.2, box.center().y() + 0.3))
                tick.lineTo(box.left() + 6, box.bottom() - 3.6)
                tick.lineTo(box.right() - 3, box.top() + 3.8)
                qp.setPen(QPen(QColor(best_text(ac, p)), 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                qp.setBrush(Qt.NoBrush)
                base = qp.opacity()
                qp.setOpacity(base * ease_out(k))
                qp.drawPath(tick)
                qp.setOpacity(base)
            x += 22
        elif kind == "bullet":
            qp.setPen(Qt.NoPen)
            qp.setBrush(QColor(ac))
            qp.drawEllipse(QPointF(x + 5, r.center().y()), 2.6, 2.6)
            x += 16
        qp.setFont(_font(9.5))
        tr = QRectF(x, r.top(), r.right() - x, r.height())
        fm = QFontMetricsF(qp.font())
        shown = fm.elidedText(text, Qt.ElideRight, tr.width())
        qp.setPen(QColor(mix(fg, mu, 0.55) if kind == "done" else fg))
        qp.drawText(tr, Qt.AlignLeft | Qt.AlignVCenter, shown)
        if kind == "done":
            w = fm.horizontalAdvance(shown)
            k = checks.get(idx, 1.0) if anim else 1.0
            qp.setPen(QPen(QColor(mix(fg, mu, 0.5)), 1.2))
            qp.drawLine(QPointF(tr.left(), tr.center().y() + 1), QPointF(tr.left() + w * ease_out(k),
                                                                          tr.center().y() + 1))


# ── system: per-thread CPU bars ────────────────────────────────────

def _paint_cores(qp, lay, p, state, t, anim):
    fg, mu, ac, ac2 = p["foreground"], p["muted"], p["accent"], p["accent2"]
    stats, shown = state.get("stats") or {}, state.get("shown") or {}
    cores = shown.get("cores") or (stats.get("cores") or ([], ""))[0]
    r = lay["cores"]
    if not cores:
        return
    n = len(cores)
    gap = 3 if n > 16 else 4
    bw = (r.width() - gap * (n - 1)) / n
    g = QLinearGradient(0, r.bottom(), 0, r.top())
    _stops(g, [ac2, ac])
    for i, v in enumerate(cores):
        x = r.left() + i * (bw + gap)
        qp.setPen(Qt.NoPen)
        qp.setBrush(_alpha(fg, 0.08))
        qp.drawRoundedRect(QRectF(x, r.top(), bw, r.height()), 2, 2)
        h = max(2.0, clamp(v) * r.height())
        qp.setBrush(QBrush(g) if v < 0.9 else QColor(p["ansi"][1]))
        qp.drawRoundedRect(QRectF(x, r.bottom() - h, bw, h), 2, 2)
    qp.setFont(_font(8.5))
    qp.setPen(QColor(mu))
    avg = sum(cores) / n
    qp.drawText(lay["cores_label"], Qt.AlignLeft | Qt.AlignVCenter, f"{n} CPU threads")
    qp.drawText(lay["cores_label"], Qt.AlignRight | Qt.AlignVCenter, f"avg {round(avg * 100)}%  ·  "
                f"busiest {round(max(cores) * 100)}%")


# ── album art / now playing data ───────────────────────────────────

NP_FORMAT = ("{{status}}\t{{xesam:title}}\t{{xesam:artist}}\t{{mpris:artUrl}}\t{{mpris:length}}\t"
             "{{position}}\t{{playerName}}\t{{xesam:album}}")


def parse_np(out):
    line = (out or "").strip("\n").split("\n")[0]
    f = line.split("\t")
    if len(f) < 6 or f[0] not in ("Playing", "Paused", "Stopped"):
        return None

    def secs(v):
        try:
            return int(float(v)) / 1_000_000
        except ValueError:
            return None
    return {"status": f[0], "title": f[1], "artist": f[2], "art": f[3], "length": secs(f[4]),
            "position": secs(f[5]), "player": f[6] if len(f) > 6 else "", "album": f[7] if len(f) > 7 else ""}


def fetch_art(url):
    """Local path for an MPRIS art URL (file:// or http[s]://, downloads are cached)."""
    from urllib.parse import unquote, urlparse
    if not url:
        return None
    if url.startswith("file://"):
        path = Path(QUrl(url).toLocalFile() or unquote(urlparse(url).path))     # Qt handles file:///C:/…
        return path if path.is_file() else None
    if os.path.isabs(url):
        return Path(url) if Path(url).is_file() else None
    if not url.startswith(("http://", "https://")):
        return None
    ART_CACHE.mkdir(parents=True, exist_ok=True)
    f = ART_CACHE / hashlib.sha1(url.encode()).hexdigest()
    if not f.exists():
        data = _http_get(url, timeout=10, limit=12 * 1024 * 1024)
        tmp = f.with_suffix(".part")
        tmp.write_bytes(data)
        tmp.replace(f)
        old = sorted(ART_CACHE.iterdir(), key=lambda x: x.stat().st_mtime)
        for stale in old[:-150]:
            stale.unlink(missing_ok=True)
    return f


# ── lyrics (LRCLIB) ────────────────────────────────────────────────

LYRICS_DIR = CACHE_DIR / "lyrics"
LRCLIB = "https://lrclib.net"
_LRC_STAMP = re.compile(r"\[(\d+):(\d+(?:[.:]\d+)?)\]")
_LRC_WORD = re.compile(r"<\d+:\d+(?:[.:]\d+)?>")
_TITLE_JUNK = re.compile(r"\s*[(\[][^()\[\]]*\b(official|video|audio|lyrics?|visuali[sz]er|mv|hd|4k|hq|explicit|"
                         r"clean version|live session)\b[^()\[\]]*[)\]]", re.I)
_FEAT = re.compile(r"\s*(?:[(\[]\s*(?:feat\.?|ft\.?|featuring|with)\s[^)\]]*[)\]]|\s(?:feat\.?|ft\.?|featuring)\s.*$)",
                   re.I)
LYRICS_STATES = ("loading", "synced", "plain", "instrumental", "none", "error")
SAMPLE_LYRICS = [(0.0, "This is the lyrics panel"), (3.2, "Lines scroll by in time with the song"),
                 (6.6, "and the one being sung fills in"), (9.8, "word by word as it goes"), (13.0, ""),
                 (16.0, "Click any line to jump to it"), (19.4, "Lyrics come from LRCLIB,"),
                 (22.6, "a free and open lyrics database"), (26.0, "")]


def _squash(s):
    return re.sub(r"[^0-9a-z]+", "", (s or "").lower())


def clean_track(title, artist):
    """What players report → what a lyrics database knows. Browsers and YouTube give things like
    'Band - "Song" (Official Music Video)' by 'BandVEVO'."""
    t, a = (title or "").strip(), (artist or "").strip()
    a = re.sub(r"\s*-\s*Topic$", "", a)
    a = re.sub(r"(?<=[a-z])VEVO$", "", a).strip()
    t = _TITLE_JUNK.sub("", t)
    m = re.match(r"^(.+?)\s+[-–—|]\s+(.+)$", t)
    if m:
        head = _squash(m.group(1))
        if not a or head == _squash(a) or (head and (head in _squash(a) or _squash(a) in head)):
            a, t = m.group(1).strip(), m.group(2).strip()
    t = _FEAT.sub("", t)
    t = t.strip().strip("\"'“”‘’").strip()
    a = re.split(r"\s*(?:,|&|\bx\b|\bfeat\.?|\bft\.?)\s*", a)[0].strip() or a
    return t, a


def parse_lrc(text):
    """LRC → [(seconds, line)], sorted. Handles several stamps per line, [offset:], and word-level <mm:ss> tags.
    An empty line is a gap (shown as ♪)."""
    offset, out = 0.0, []
    for raw in (text or "").splitlines():
        m = re.match(r"\s*\[offset:\s*([+-]?\d+)\s*\]", raw, re.I)
        if m:
            offset = int(m.group(1)) / 1000
            continue
        stamps = _LRC_STAMP.findall(raw)
        if not stamps:
            continue
        body = _LRC_WORD.sub("", _LRC_STAMP.sub("", raw)).strip()
        body = re.sub(r"\s{2,}", " ", body)
        for mm, ss in stamps:
            out.append((max(0.0, int(mm) * 60 + float(ss.replace(":", ".")) - offset), body))
    out.sort(key=lambda x: x[0])
    tidy = []
    for t, line in out:                       # collapse runs of gaps
        if not line and tidy and not tidy[-1][1]:
            continue
        tidy.append((t, line))
    while tidy and not tidy[-1][1]:
        tidy.pop()
    return tidy


def lyrics_from_record(rec):
    if not rec:
        return {"state": "none", "lines": []}
    if rec.get("syncedLyrics"):
        lines = parse_lrc(rec["syncedLyrics"])
        if lines:
            return {"state": "synced", "lines": [list(x) for x in lines]}
    if rec.get("plainLyrics"):
        return {"state": "plain", "lines": [[None, x.strip()] for x in rec["plainLyrics"].splitlines()]}
    if rec.get("instrumental"):
        return {"state": "instrumental", "lines": []}
    return {"state": "none", "lines": []}


def best_lyrics_record(recs, length=None):
    """The search result most likely to be this recording: synced first, then the closest length."""
    def fits(r):
        return not length or not r.get("duration") or abs(r["duration"] - length) <= 20
    cands = [r for r in recs or [] if fits(r) and (r.get("syncedLyrics") or r.get("plainLyrics")
                                                     or r.get("instrumental"))]
    if not cands:
        return None
    return min(cands, key=lambda r: (0 if r.get("syncedLyrics") else 1 if r.get("plainLyrics") else 2,
                                     abs((r.get("duration") or length) - length) if length else 0))


def lrclib_get(path, params, timeout=10):
    """GET an LRCLIB endpoint; None on 404."""
    import urllib.parse
    url = f"{LRCLIB}{path}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": f"ThemeForge v{VERSION} (https://github.com/{GITHUB_REPO})"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read(4 * 1024 * 1024))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


def lyrics_cache_file(title, artist):
    key = f"{_squash(title)}|{_squash(artist)}"
    return LYRICS_DIR / (hashlib.sha1(key.encode()).hexdigest() + ".json")


def fetch_lyrics(title, artist, album="", length=None, http=None):
    """Lyrics for a song: {"state": synced|plain|instrumental|none, "lines": [[seconds or None, text]]}.
    Found lyrics are cached for good; "not found" is cached for a day (LRCLIB keeps adding songs)."""
    http = http or lrclib_get
    t, a = clean_track(title, artist)
    if not t:
        return {"state": "none", "lines": []}
    f = lyrics_cache_file(t, a)
    try:
        cached = json.loads(f.read_text(encoding="utf-8"))
        if cached.get("state") != "none" or time.time() - cached.get("time", 0) < 86400:
            return cached
    except (OSError, ValueError):
        pass
    length = length if length and 1 <= length <= 3600 else None
    rec = None
    base = {"track_name": t, "artist_name": a} if a else None
    if base:
        for extra in ([{"album_name": album}] if album else []) + [{}]:
            params = dict(base, **extra)
            if length:
                params["duration"] = round(length)
            rec = http("/api/get", params)
            if rec:
                break
    if not rec:
        rec = best_lyrics_record(http("/api/search", base or {"track_name": t}), length)
    if not rec and a:
        rec = best_lyrics_record(http("/api/search", {"q": f"{a} {t}"}), length)
    res = lyrics_from_record(rec)
    res.update(title=t, artist=a, time=time.time())
    try:
        LYRICS_DIR.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(res), encoding="utf-8")
    except OSError:
        pass
    return res


def lyric_index(lines, pos):
    """Index of the line being sung at `pos` seconds (-1 before the first)."""
    import bisect
    return bisect.bisect_right([ln[0] for ln in lines], pos) - 1


def lyric_scroll(lines, pos, synced=True, length=None, glide=0.45):
    """Float line index the panel is scrolled to: it glides to each new line as it starts."""
    if not lines:
        return 0.0
    if not synced:
        return clamp((pos or 0) / length, 0, 1) * (len(lines) - 1) if length else 0.0
    i = lyric_index(lines, pos)
    if i < 0:
        return 0.0
    k = clamp((pos - lines[i][0]) / glide)
    return max(0.0, i - 1 + ease_out(k)) if i > 0 else 0.0


def lyric_wipe(lines, i, pos, length=None):
    """0..1: how much of line i has been sung (a steady wipe, sped up for short lines)."""
    if i < 0 or i >= len(lines):
        return 0.0
    start = lines[i][0]
    nxt = lines[i + 1][0] if i + 1 < len(lines) else (length or start + 6)
    dur = max(0.4, min(nxt - start, 0.6 + 0.075 * len(lines[i][1] or "")))
    return clamp((pos - start) / dur)


def wrap_text(fm, text, width):
    """Greedy word wrap with QFontMetricsF."""
    words, rows, cur = text.split(), [], ""
    for w in words:
        trial = f"{cur} {w}" if cur else w
        if cur and fm.horizontalAdvance(trial) > width:
            rows.append(cur)
            cur = w
        else:
            cur = trial
    if cur or not rows:
        rows.append(cur)
    return rows


PLAYERS_HINT = ("Works with any player that shows up in the Windows volume and media controls - Spotify, "
                "browsers, the Media Player app, foobar2000…" if IS_WINDOWS else
                "Works with any player that shows up in playerctl - Spotify, browsers, mpv, Strawberry, Elisa…")


def media_available():
    """Can WetPaint see what's playing? (playerctl on Linux, Windows' media controls on Windows)"""
    if IS_WINDOWS:
        try:
            import winrt.windows.media.control  # noqa: F401
            return True
        except Exception:
            return False
    return bool(shutil.which("playerctl"))


def _seconds(v):
    """A WinRT TimeSpan (timedelta in pywinrt, or 100 ns ticks) → seconds."""
    if v is None:
        return None
    if hasattr(v, "total_seconds"):
        return v.total_seconds()
    return int(v) / 10_000_000


SMTC_STATUS = {4: "Playing", 5: "Paused"}


def smtc_snapshot(session, props, art_url, now=None):
    """What a Windows media session reports → the same dict parse_np makes from playerctl."""
    info = session.get_playback_info()
    status = SMTC_STATUS.get(int(info.playback_status), "Stopped")
    tl = session.get_timeline_properties()
    start, end = _seconds(tl.start_time) or 0.0, _seconds(tl.end_time)
    pos = _seconds(tl.position)
    length = (end - start) if end and end > start else None
    if pos is not None:
        pos -= start
        upd = getattr(tl, "last_updated_time", None)
        if status == "Playing" and upd is not None and hasattr(upd, "tzinfo"):
            import datetime
            now = now or datetime.datetime.now(datetime.timezone.utc)
            if upd.tzinfo is None:
                upd = upd.replace(tzinfo=datetime.timezone.utc)
            pos += max(0.0, (now - upd).total_seconds())     # Windows only updates the timeline now and then
        if length:
            pos = min(pos, length)
    player = (session.source_app_user_model_id or "").rsplit("!", 1)[-1]
    if player.lower().endswith(".exe"):
        player = player[:-4]
    return {"status": status, "title": props.title or "", "artist": props.artist or props.album_artist or "",
            "art": art_url or "", "length": length, "position": pos, "player": player,
            "album": getattr(props, "album_title", "") or ""}


async def _smtc_read_thumbnail(ref):
    from winrt.windows.storage.streams import Buffer, DataReader, InputStreamOptions
    stream = await ref.open_read_async()
    size = int(stream.size)
    if not size or size > 16 * 1024 * 1024:
        return None
    buf = Buffer(size)
    buf = await stream.read_async(buf, size, InputStreamOptions.READ_AHEAD) or buf
    try:
        return bytes(memoryview(buf))[:buf.length]
    except TypeError:
        reader = DataReader.from_buffer(buf)
        data = bytearray(buf.length)
        reader.read_bytes(data)
        return bytes(data)


class _SmtcWorker:
    """Talks to Windows' media controls (what the volume flyout shows) on its own thread with its own asyncio loop."""

    def __init__(self, emit, interval):
        import queue
        self.emit, self.interval = emit, interval
        self.q = queue.Queue()
        self.stopped = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        import asyncio
        import queue
        loop = asyncio.new_event_loop()
        mgr = None
        while not self.stopped.is_set():
            try:
                if mgr is None:
                    from winrt.windows.media.control import \
                        GlobalSystemMediaTransportControlsSessionManager as Manager
                    mgr = loop.run_until_complete(Manager.request_async())
                try:
                    cmd = self.q.get(timeout=self.interval)
                except queue.Empty:
                    cmd = None
                if self.stopped.is_set():
                    break
                sess = mgr.get_current_session()
                if cmd and sess is not None:
                    loop.run_until_complete(self._command(sess, *cmd))
                    loop.run_until_complete(asyncio.sleep(0.25))
                self.emit(loop.run_until_complete(self._poll(sess)) if sess is not None else None)
            except Exception as e:
                print(f"media controls: {e}", file=sys.stderr)
                mgr = None
                self.stopped.wait(3)
        loop.close()

    @staticmethod
    async def _command(sess, kind, arg):
        if kind == "play":
            await sess.try_toggle_play_pause_async()
        elif kind == "next":
            await sess.try_skip_next_async()
        elif kind == "prev":
            await sess.try_skip_previous_async()
        elif kind == "seek":
            await sess.try_change_playback_position_async(int(arg * 10_000_000))

    async def _poll(self, sess):
        props = await sess.try_get_media_properties_async()
        url = ""
        if props.thumbnail is not None:
            key = f"{sess.source_app_user_model_id}|{props.title}|{props.artist}|{props.album_title}"
            f = ART_CACHE / ("smtc-" + hashlib.sha1(key.encode()).hexdigest())
            if not f.exists():
                try:
                    data = await _smtc_read_thumbnail(props.thumbnail)
                except Exception:
                    data = None
                if data:
                    ART_CACHE.mkdir(parents=True, exist_ok=True)
                    tmp = f.with_suffix(".part")
                    tmp.write_bytes(data)
                    tmp.replace(f)
            if f.exists():
                url = f.as_uri()
        return smtc_snapshot(sess, props, url)

    def command(self, kind, arg=None):
        self.q.put((kind, arg))

    def stop(self):
        self.stopped.set()
        self.q.put(None)


class MediaSource(QObject):
    """What's playing, polled every `interval` seconds. `updated` carries parse_np's dict, or None.
    Linux asks playerctl (any MPRIS player); Windows asks the system media controls (Spotify, browsers,
    the Media Player app, anything that shows in the volume flyout)."""
    updated = Signal(object)

    def __init__(self, interval=1.0, parent=None):
        super().__init__(parent)
        self.interval = interval
        self.worker = None
        self.proc = None
        self.timer = QTimer(self)
        self.timer.setInterval(int(interval * 1000))
        self.timer.timeout.connect(self.poll)

    def start(self):
        if IS_WINDOWS:
            if self.worker is None and media_available():
                self.worker = _SmtcWorker(self.updated.emit, self.interval)
            return
        if self.proc is None:
            self.proc = QProcess(self)
            self.proc.finished.connect(self._on_done)
        self.timer.start()
        self.poll()

    def stop(self):
        self.timer.stop()
        if self.worker:
            self.worker.stop()
            self.worker = None

    def running(self):
        return self.worker is not None or self.timer.isActive()

    def poll(self):
        if IS_WINDOWS:
            if self.worker:
                self.worker.q.put(None)          # wake it for an immediate poll
            return
        if self.proc and self.proc.state() == QProcess.NotRunning and shutil.which("playerctl"):
            self.proc.start("playerctl", ["metadata", "--format", NP_FORMAT])

    def _on_done(self, *_):
        self.updated.emit(parse_np(bytes(self.proc.readAllStandardOutput()).decode(errors="ignore")))

    def command(self, kind, arg=None):
        """kind: play (toggle), next, prev, or seek (arg = seconds from the start)."""
        if IS_WINDOWS:
            if self.worker:
                self.worker.command(kind, arg)
            return
        if kind == "seek":
            QProcess.startDetached("playerctl", ["position", f"{arg:.1f}"])
        else:
            QProcess.startDetached("playerctl", [{"prev": "previous", "play": "play-pause", "next": "next"}[kind]])
        QTimer.singleShot(250, self.poll)


# ── system stats and weather for panels ────────────────────────────

_helper_cache = {}


def helper_funcs():
    """The sensor functions from the widget helper script, loaded once into this process."""
    if not _helper_cache:
        exec(compile(HELPER_SRC.replace("print(main(sys.argv[1:]))", ""), "tf-helper", "exec"), _helper_cache)
    return _helper_cache


CPU_SENSORS = ("k10temp", "coretemp", "zenpower", "cpu_thermal", "acpitz")


def _cpu_times():
    if IS_WINDOWS:
        import psutil
        t = psutil.cpu_times()
        return t.idle, sum(t)
    with open("/proc/stat") as f:
        v = [int(x) for x in f.readline().split()[1:]]
    return v[3] + (v[4] if len(v) > 4 else 0), sum(v)


def _core_times():
    if IS_WINDOWS:
        import psutil
        return [(t.idle, sum(t)) for t in psutil.cpu_times(percpu=True)]
    out = []
    with open("/proc/stat") as f:
        for line in f:
            if re.match(r"cpu\d+ ", line):
                v = [int(x) for x in line.split()[1:]]
                out.append((v[3] + (v[4] if len(v) > 4 else 0), sum(v)))
    return out


def _net_bytes():
    rx = tx = 0
    if IS_WINDOWS:
        import psutil
        for name, c in psutil.net_io_counters(pernic=True).items():
            if "loopback" not in name.lower():
                rx += c.bytes_recv
                tx += c.bytes_sent
        return rx, tx
    with open("/proc/net/dev") as f:
        for line in f.readlines()[2:]:
            name, data = line.split(":", 1)
            if name.strip() == "lo":
                continue
            fields = data.split()
            rx += int(fields[0])
            tx += int(fields[8])
    return rx, tx


_win_gpu_cache = [0.0, None]


def parse_typeperf(out):
    """Sum of the values in typeperf's CSV sample row (None if there isn't one)."""
    import csv
    import io
    for row in csv.reader(io.StringIO(out)):
        if len(row) > 1 and not row[0].startswith("(PDH") and re.match(r"\d", row[0] or ""):
            vals = []
            for x in row[1:]:
                try:
                    vals.append(float(x))
                except ValueError:
                    pass
            return sum(vals) if vals else None
    return None


GPU_COUNTER = r"\GPU Engine(*engtype_3D)\Utilization Percentage"


class PdhCounter:
    """A Windows performance counter read in-process through PDH (pdh.dll). Wildcard counters return the sum of
    their instances. Far cheaper than running typeperf, which starts a process and sets up PDH every time."""

    def __init__(self, path):
        import ctypes
        from ctypes import wintypes as wt

        class VALUE(ctypes.Structure):                      # PDH_FMT_COUNTERVALUE
            _fields_ = [("CStatus", wt.DWORD), ("doubleValue", ctypes.c_double)]

        class ITEM(ctypes.Structure):                       # PDH_FMT_COUNTERVALUE_ITEM_W
            _fields_ = [("szName", ctypes.c_wchar_p), ("FmtValue", VALUE)]
        self.ct, self.ITEM = ctypes, ITEM
        pdh = self.pdh = ctypes.WinDLL("pdh")
        self.query, self.counter = wt.HANDLE(), wt.HANDLE()
        for fn, args in ((pdh.PdhOpenQueryW, (None, None, ctypes.byref(self.query))),
                         (pdh.PdhAddEnglishCounterW, (self.query, path, None, ctypes.byref(self.counter)))):
            err = fn(*args)
            if err:
                raise OSError(f"PDH error 0x{err & 0xFFFFFFFF:08X}")
        pdh.PdhCollectQueryData(self.query)                 # rates need a first sample to compare against

    def read(self):
        ct = self.ct
        if self.pdh.PdhCollectQueryData(self.query):
            return None
        size, count = ct.c_ulong(0), ct.c_ulong(0)
        fmt = 0x00000200 | 0x00008000                       # PDH_FMT_DOUBLE | PDH_FMT_NOCAP100
        self.pdh.PdhGetFormattedCounterArrayW(self.counter, fmt, ct.byref(size), ct.byref(count), None)
        if not size.value:
            return 0.0
        buf = ct.create_string_buffer(size.value)
        if self.pdh.PdhGetFormattedCounterArrayW(self.counter, fmt, ct.byref(size), ct.byref(count), buf):
            return None
        items = ct.cast(buf, ct.POINTER(self.ITEM * count.value)).contents
        return sum(it.FmtValue.doubleValue for it in items if it.FmtValue.CStatus in (0, 1))

    def close(self):
        self.pdh.PdhCloseQuery(self.query)


_pdh_gpu = []


def _win_gpu_usage():
    """GPU 3D usage from Windows performance counters (works for AMD, Intel and NVIDIA); cached ~2 s."""
    if time.monotonic() - _win_gpu_cache[0] < 2:
        return _win_gpu_cache[1]
    val = None
    try:
        if not _pdh_gpu:
            _pdh_gpu.append(PdhCounter(GPU_COUNTER))
        total = _pdh_gpu[0].read()
        val = None if total is None else int(min(100, round(total)))
    except Exception:
        try:                                                # fall back to typeperf if PDH isn't usable
            out = subprocess.run(["typeperf", GPU_COUNTER, "-sc", "1"], capture_output=True, text=True,
                                 timeout=10, **NOWINDOW).stdout
            total = parse_typeperf(out)
            val = None if total is None else int(min(100, round(total)))
        except Exception:
            val = None
    _win_gpu_cache[:] = [time.monotonic(), val]
    return val


_nv_cache = [0.0, (None, None)]
_nv_found = []


def _has_nvidia_smi():
    if not _nv_found:
        _nv_found.append(bool(shutil.which("nvidia-smi")))      # PATH lookups aren't free either
    return _nv_found[0]


def _gpu_reading():
    """(usage %, temp °C) - one nvidia-smi call on NVIDIA, sysfs (Linux) or performance counters (Windows)
    otherwise; None where unknown."""
    if _has_nvidia_smi():
        if time.monotonic() - _nv_cache[0] < 2:             # it's a process launch: don't run it every frame
            return _nv_cache[1]
        try:
            out = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu,temperature.gpu",
                                  "--format=csv,noheader,nounits"], capture_output=True, text=True,
                                 timeout=3, **NOWINDOW).stdout.strip().splitlines()
            u, tmp = (x.strip() for x in out[0].split(","))
            _nv_cache[:] = [time.monotonic(), (int(float(u)), float(tmp))]
            return _nv_cache[1]
        except Exception:
            pass
    if IS_WINDOWS:
        return _win_gpu_usage(), None
    h = helper_funcs()
    return h["gpu_usage"](), h["gpu_temp"]()


def collect_stats(prev=None, units="c"):
    """One sample of everything the system panel can show: {metric: (fraction 0..1, label)}, plus state
    to pass back in next time (CPU and network are measured between samples)."""
    h = helper_funcs()
    now = time.monotonic()
    out = {}
    idle, total = _cpu_times()
    cores = _core_times()
    try:
        rx, tx = _net_bytes()
    except OSError:
        rx = tx = 0
    if prev and len(prev.get("cores", [])) == len(cores):
        fr = []
        for (i1, t1), (i0, t0) in zip(cores, prev["cores"]):
            dt_ = t1 - t0
            fr.append(clamp(1 - (i1 - i0) / dt_) if dt_ else 0.0)
        out["cores"] = (fr, f"{len(fr)} threads")
    else:
        out["cores"] = ([0.0] * len(cores), f"{len(cores)} threads")
    if prev:
        dt = max(0.001, now - prev["t"])
        d_total = total - prev["total"]
        cpu = clamp(1 - (idle - prev["idle"]) / d_total) if d_total else 0.0
        down, up = max(0, rx - prev["rx"]) / dt, max(0, tx - prev["tx"]) / dt
    else:
        cpu, down, up = 0.0, 0.0, 0.0
    out["cpu"] = (cpu, f"{round(cpu * 100)}%")
    if IS_WINDOWS:
        import psutil
        vm = psutil.virtual_memory()
        mem = {"MemTotal": vm.total // 1024, "MemAvailable": vm.available // 1024}
    else:
        mem = {}
        with open("/proc/meminfo") as f:
            for line in f:
                k, v = line.split(":", 1)
                mem[k] = int(v.split()[0])
    used = mem.get("MemTotal", 1) - mem.get("MemAvailable", 0)
    out["ram"] = (clamp(used / max(1, mem.get("MemTotal", 1))), f"{used / 1048576:.1f}G")
    try:
        du = shutil.disk_usage((os.environ.get("SystemDrive", "C:") + "\\") if IS_WINDOWS else "/")
        out["disk"] = (du.used / du.total, f"{round(du.used / du.total * 100)}%")
    except OSError:
        out["disk"] = (0.0, "n/a")
    ct = None if IS_WINDOWS else h["hwmon_temp"](CPU_SENSORS)    # Windows has no CPU temperature API
    out["cputemp"] = (clamp(ct / 100) if ct else 0.0, h["fmt_temp"](ct, units))
    gu, gt = _gpu_reading()
    out["gpu"] = (clamp(gu / 100) if gu is not None else 0.0, "n/a" if gu is None else f"{gu}%")
    out["gputemp"] = (clamp(gt / 100) if gt else 0.0, h["fmt_temp"](gt, units))
    out["net"] = (down, up)
    return out, {"t": now, "idle": idle, "total": total, "rx": rx, "tx": tx, "cores": cores}


def fake_stats(t):
    """Animated sample values for previews."""
    def wave(a, b, c):
        return clamp(a + b * math.sin(t * c))
    cpu, gpu = wave(0.34, 0.22, 0.9), wave(0.45, 0.3, 0.6)
    return {"cpu": (cpu, f"{round(cpu * 100)}%"), "ram": (0.41, "12.8G"), "gpu": (gpu, f"{round(gpu * 100)}%"),
            "cputemp": (0.52, "52°C"), "gputemp": (0.61, "61°C"), "disk": (0.70, "70%"),
            "net": (1.4e6 + 9e5 * math.sin(t), 86e3),
            "cores": ([wave(0.3 + 0.04 * i, 0.25, 0.7 + i * 0.13) for i in range(12)], "12 threads")}


WEATHER_CACHE = CFG_DIR / "weather.json"


def _clock_minutes(s):
    m = re.match(r"(\d+):(\d+)\s*([AP]M)?", s or "", re.I)
    if not m:
        return None
    hh, mm, ap = int(m.group(1)), int(m.group(2)), (m.group(3) or "").upper()
    if ap == "PM" and hh != 12:
        hh += 12
    if ap == "AM" and hh == 12:
        hh = 0
    return hh * 60 + mm


def parse_weather(data, units="us"):
    """wttr.in ?format=j1 JSON → the small dict the weather panel draws."""
    us = units == "us"
    T = "F" if us else "C"
    cur = data["current_condition"][0]
    w = {"temp": int(cur[f"temp_{T}"]), "feels": int(cur[f"FeelsLike{T}"]), "unit": T,
         "desc": cur["weatherDesc"][0]["value"].strip(), "code": int(cur["weatherCode"]),
         "humidity": int(cur["humidity"]),
         "wind": f"{cur['windspeedMiles']} mph" if us else f"{cur['windspeedKmph']} km/h",
         "area": "", "night": False, "days": [], "fetched": time.time()}
    try:
        w["area"] = data["nearest_area"][0]["areaName"][0]["value"]
    except (KeyError, IndexError):
        pass
    days = data.get("weather", [])
    try:
        astro = days[0]["astronomy"][0]
        rise, set_ = _clock_minutes(astro["sunrise"]), _clock_minutes(astro["sunset"])
        lt = time.localtime()
        nowm = lt.tm_hour * 60 + lt.tm_min
        if rise is not None and set_ is not None:
            w["night"] = not (rise <= nowm < set_)
    except (KeyError, IndexError):
        pass
    for i, d in enumerate(days[:3]):
        hourly = d.get("hourly") or [{}]
        code = int(hourly[min(4, len(hourly) - 1)].get("weatherCode", 116))
        try:
            name = "Today" if i == 0 else time.strftime("%a", time.strptime(d["date"], "%Y-%m-%d"))
        except (KeyError, ValueError):
            name = ""
        w["days"].append({"name": name, "code": code, "hi": int(d[f"maxtemp{T}"]), "lo": int(d[f"mintemp{T}"])})
    return w


def weather_url(location, fmt=True):
    loc = re.sub(r"[^\w,.+~-]", "", (location or "").strip().replace(" ", "+"))
    return f"https://wttr.in/{loc}" + ("?format=j1" if fmt else "")


def fetch_weather(location, units):
    w = parse_weather(json.loads(_http_get(weather_url(location), timeout=15)), units)
    try:
        cache = json.loads(WEATHER_CACHE.read_text(encoding="utf-8")) if WEATHER_CACHE.exists() else {}
        cache[f"{location}|{units}"] = w
        WEATHER_CACHE.write_text(json.dumps(cache), encoding="utf-8")
    except Exception:
        pass
    return w


def cached_weather(location, units):
    try:
        return json.loads(WEATHER_CACHE.read_text(encoding="utf-8")).get(f"{location}|{units}")
    except Exception:
        return None


def lerp_palette(a, b, k):
    """Palette part-way from a to b (0..1), for smooth color transitions."""
    if k >= 1:
        return b
    out = dict(b)
    for key, _ in ROLES:
        out[key] = mix(a[key], b[key], k)
    out["ansi"] = [mix(x, y, k) for x, y in zip(a["ansi"], b["ansi"])]
    ga, gb = a["gradient"], b["gradient"]
    n = max(len(ga), len(gb))

    def sample(g, i):
        if len(g) == 1 or n == 1:
            return g[0]
        pos = i * (len(g) - 1) / (n - 1)
        j = int(pos)
        return g[j] if j + 1 >= len(g) else mix(g[j], g[j + 1], pos - j)
    out["gradient"] = [mix(sample(ga, i), sample(gb, i), k) for i in range(n)]
    return out


class AudioFeed(QObject):
    """Runs cava in raw mode and emits each frame as a list of 0..1 values."""
    frame = Signal(list)

    def __init__(self, key, parent=None):
        super().__init__(parent)
        self.cfg = VIS_DIR / f"{key}.cava"
        self.conf = None
        self.buf = b""
        self.proc = QProcess(self)
        self.proc.readyReadStandardOutput.connect(self._read)
        self.proc.finished.connect(lambda *_: QTimer.singleShot(2000, self._start))

    def configure(self, bars, framerate=60, smoothing=77, stereo=False, source=("default", "", ())):
        conf = (bars, framerate, smoothing, stereo, tuple(source))
        if conf == self.conf:
            return
        self.conf = conf
        VIS_DIR.mkdir(parents=True, exist_ok=True)
        self.cfg.write_text(cava_raw_config({"bars": bars, "framerate": framerate, "smoothing": smoothing,
                                             "stereo": stereo, "source": tuple(source)}), encoding="utf-8")
        self.stop()
        self._start()

    def _start(self):
        if self.conf and self.proc.state() == QProcess.NotRunning and shutil.which("cava"):
            self.buf = b""
            self.proc.start("cava", ["-p", str(self.cfg)])

    def _read(self):
        self.buf += bytes(self.proc.readAllStandardOutput())
        if b"\n" not in self.buf:
            return
        *lines, self.buf = self.buf.split(b"\n")
        vals = parse_cava_frame(lines[-1].decode(errors="ignore"))
        if vals is not None:
            self.frame.emit(vals)

    def stop(self):
        if self.proc.state() != QProcess.NotRunning:
            self.proc.blockSignals(True)
            self.proc.kill()
            self.proc.waitForFinished(1000)
            self.proc.blockSignals(False)


class Spectrum:
    """Turns audio samples into 0..1 bar heights the way cava does: log-spaced bands, auto sensitivity,
    falling smoothing, and in stereo the left channel mirrored so the bass sits in the middle."""

    def __init__(self, bars, rate, stereo=False, smoothing=77, n_fft=None):
        import numpy as np
        self.np = np
        self.stereo = stereo
        self.per = max(2, bars // 2 if stereo else bars)
        self.n_fft = n_fft or (4096 if rate > 60000 else 2048)
        self.window = np.hanning(self.n_fft).astype(np.float32)
        freqs = np.fft.rfftfreq(self.n_fft, 1.0 / rate)
        hi = min(16000.0, rate / 2 * 0.95)
        edges = np.geomspace(50.0, hi, self.per + 1)
        idx = np.searchsorted(freqs, edges)
        for i in range(1, len(idx)):                         # every band gets at least one FFT bin
            idx[i] = max(idx[i], idx[i - 1] + 1)
        self.idx = np.minimum(idx, len(freqs) - 1)
        centers = np.sqrt(edges[:-1] * edges[1:])
        self.eq = (centers / 50.0) ** 0.5                    # treble is quieter; lift it like cava's EQ
        self.decay = 0.55 + 0.4 * min(1.0, max(0.0, smoothing / 100))
        self.gain = 1.0
        self.prev = np.zeros(self.per * (2 if stereo else 1))

    def bands(self, mono):
        np = self.np
        mag = np.abs(np.fft.rfft(mono * self.window)) / self.n_fft
        cum = np.concatenate(([0.0], np.cumsum(mag)))
        a, b = self.idx[:-1], self.idx[1:]
        return (cum[b] - cum[a]) / (b - a) * self.eq

    def process(self, samples):
        """samples: array (n_fft, channels) of floats → list of bar heights."""
        np = self.np
        x = np.asarray(samples, dtype=np.float32)
        if x.ndim == 1:
            x = x[:, None]
        if self.stereo:
            left, right = x[:, 0], x[:, -1]
            raw = np.concatenate((self.bands(left)[::-1], self.bands(right)))
        else:
            raw = self.bands(x.mean(axis=1))
        loud = raw.max() > 1e-6
        val = raw * self.gain * 40.0
        if val.max() > 1.0:
            self.gain *= 0.97                                 # too loud → back off quickly
        elif loud:
            self.gain = min(self.gain * 1.004, 400.0)         # quiet music → slowly turn up
        val = np.minimum(val, 1.0)
        out = np.maximum(val, self.prev * self.decay)      # jump up with the beat, fall back smoothly
        self.prev = out
        return [float(v) for v in out]


# ── choosing what a visualizer listens to ──────────────────────────

AUDIO_MODES = [("default", "Everything playing"), ("output", "A specific output device"),
               ("input", "An input device (microphone, line-in)")]
if IS_WINDOWS:
    AUDIO_MODES += [("apps", "Only certain apps"), ("except", "Everything except certain apps")]


def audio_source(v):
    """The part of a visualizer's settings that decides what it hears (hashable, so a change restarts capture)."""
    mode = v.get("audio_mode", "default")
    if mode not in dict(AUDIO_MODES):
        mode = "default"
    return (mode, v.get("audio_device", "") if mode in ("output", "input") else "",
            tuple(app_names(v.get("audio_apps", ""))) if mode in ("apps", "except") else ())


def app_names(text):
    """'Discord, chrome.exe;  Spotify' → ['discord', 'chrome', 'spotify']"""
    out = []
    for part in re.split(r"[,;\n]+", text or ""):
        n = part.strip().lower()
        if n.endswith(".exe"):
            n = n[:-4]
        if n and n not in out:
            out.append(n)
    return out


def _proc_name(p):
    try:
        n = p.name().lower()
    except Exception:
        return ""
    return n[:-4] if n.endswith(".exe") else n


def process_roots(names, procs=None):
    """PIDs of the top process of every running app called one of `names` (its children are captured with it)."""
    if procs is None:
        import psutil
        procs = psutil.process_iter(["pid", "name"])
    want = set(names)
    procs = list(procs)
    by_pid = {p.pid: p for p in procs}
    roots = []
    for p in procs:
        if _proc_name(p) not in want:
            continue
        try:
            parent = by_pid.get(p.ppid())
        except Exception:
            parent = None
        if parent is None or _proc_name(parent) != _proc_name(p):
            roots.append(p.pid)
    return sorted(roots)


def blocked_by(pid, names, procs_by_pid):
    """Is process `pid`, or anything that started it, one of the blocked apps?"""
    seen = set()
    while pid and pid not in seen and pid in procs_by_pid:
        seen.add(pid)
        p = procs_by_pid[pid]
        if _proc_name(p) in names:
            return True
        try:
            pid = p.ppid()
        except Exception:
            return False
    return False


def capture_plan(source, roots_of, session_pids, procs_by_pid, self_pid=None):
    """What to open for a source: ("device", kind, name) | ("exclude", pid) | ("include", (pids…)).
    roots_of(names) → root pids; session_pids() → pids that have an audio session right now."""
    mode, device, apps = source
    self_pid = self_pid or os.getpid()
    if mode == "output":
        return ("device", "output", device)
    if mode == "input":
        return ("device", "input", device)
    if mode == "apps":
        return ("include", tuple(roots_of(list(apps))))
    if mode == "except":
        blocked = roots_of(list(apps))
        if not blocked:
            return ("exclude", self_pid)                       # none of them running: everything but WetPaint
        if len(blocked) == 1:
            return ("exclude", blocked[0])                     # Windows can leave out one app (and its children)
        keep = sorted({pid for pid in session_pids() if pid and not blocked_by(pid, set(apps), procs_by_pid)})
        return ("include", tuple(keep))                        # several: listen to every other app instead
    return ("device", "output", "")


def audio_devices():
    """{"output": [names], "input": [names]} the visualizers can listen to."""
    out = {"output": [], "input": []}
    if IS_WINDOWS:
        try:
            import pyaudiowpatch as pyaudio
            pa = pyaudio.PyAudio()
            try:
                wasapi = pa.get_host_api_info_by_type(pyaudio.paWASAPI)["index"]
                for i in range(pa.get_device_count()):
                    d = pa.get_device_info_by_index(i)
                    if d.get("hostApi") != wasapi:
                        continue
                    name = re.sub(r"\s*\[Loopback\]$", "", d["name"])
                    if d.get("isLoopbackDevice"):
                        out["output"].append(name)
                    elif d.get("maxInputChannels", 0) > 0:
                        out["input"].append(name)
            finally:
                pa.terminate()
        except Exception as e:
            print(f"audio devices: {e}", file=sys.stderr)
        return out
    try:
        text = subprocess.run(["pactl", "list", "sources"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return out
    for block in text.split("\n\n"):
        name = re.search(r"^\s*Name:\s*(.+)$", block, re.M)
        desc = re.search(r"^\s*Description:\s*(.+)$", block, re.M)
        if not name:
            continue
        n = name.group(1).strip()
        label = f"{desc.group(1).strip()}  ({n})" if desc else n
        out["output" if n.endswith(".monitor") else "input"].append(label)
    return out


def device_id(label):
    """Linux labels look like 'Description  (pulse.source.name)'; cava needs the name."""
    m = re.search(r"\(([^()]+)\)\s*$", label or "")
    return m.group(1) if m and not IS_WINDOWS else (label or "")


def audio_apps_playing():
    """Names of the apps that have an audio session right now (for the app picker)."""
    names = []
    if IS_WINDOWS:
        try:
            from pycaw.pycaw import AudioUtilities
            for sess in AudioUtilities.GetAllSessions():
                if sess.Process is not None:
                    n = _proc_name(sess.Process)
                    if n and n not in names:
                        names.append(n)
        except Exception as e:
            print(f"audio sessions: {e}", file=sys.stderr)
        return sorted(names)
    try:
        text = subprocess.run(["pactl", "list", "sink-inputs"], capture_output=True, text=True, timeout=5).stdout
        for m in re.finditer(r'application\.process\.binary = "([^"]+)"', text):
            if m.group(1).lower() not in names:
                names.append(m.group(1).lower())
    except (OSError, subprocess.SubprocessError):
        pass
    return sorted(names)


def _session_pids():
    from pycaw.pycaw import AudioUtilities
    return [s.ProcessId for s in AudioUtilities.GetAllSessions() if s.ProcessId]


# ── Windows process loopback (record only some apps, or all but one) ─

_PLB = {}


def com_init_mta():
    """Join this thread to COM's multithreaded apartment, which per-app recording needs. comtypes sets COM up on
    whichever thread first imports it, so tell it which mode first; a thread already set up (e.g. Qt's) is fine."""
    if "comtypes" not in sys.modules:
        sys.coinit_flags = 0                         # COINIT_MULTITHREADED
    import comtypes
    try:
        comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
    except OSError as e:
        if (getattr(e, "winerror", None) or 0) & 0xFFFFFFFF != 0x80010106:     # RPC_E_CHANGED_MODE
            raise


def _process_loopback_api():
    """WASAPI process-loopback COM definitions, built on first use (Windows 10 2004+ and Windows 11)."""
    if _PLB:
        return _PLB
    import ctypes
    from ctypes import POINTER, c_int, c_long, c_longlong, c_uint32, c_uint64, c_void_p, wintypes
    import comtypes
    from comtypes import COMMETHOD, GUID, HRESULT, IUnknown, COMObject

    class WAVEFORMATEX(ctypes.Structure):
        _pack_ = 1
        _fields_ = [("wFormatTag", wintypes.WORD), ("nChannels", wintypes.WORD),
                    ("nSamplesPerSec", wintypes.DWORD), ("nAvgBytesPerSec", wintypes.DWORD),
                    ("nBlockAlign", wintypes.WORD), ("wBitsPerSample", wintypes.WORD), ("cbSize", wintypes.WORD)]

    class ACTIVATION_PARAMS(ctypes.Structure):          # AUDIOCLIENT_ACTIVATION_PARAMS
        _fields_ = [("ActivationType", c_int), ("TargetProcessId", wintypes.DWORD),
                    ("ProcessLoopbackMode", c_int)]

    class PROPVARIANT_BLOB(ctypes.Structure):
        _fields_ = [("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort), ("r2", ctypes.c_ushort),
                    ("r3", ctypes.c_ushort), ("cbSize", ctypes.c_ulong), ("pBlobData", c_void_p)]

    class IAudioCaptureClient(IUnknown):
        _iid_ = GUID("{C8ADBD64-E71E-48A0-A4DE-185C395CD317}")
        _methods_ = [
            COMMETHOD([], HRESULT, "GetBuffer", (["out"], POINTER(POINTER(ctypes.c_byte)), "data"),
                      (["out"], POINTER(c_uint32), "frames"), (["out"], POINTER(wintypes.DWORD), "flags"),
                      (["out"], POINTER(c_uint64), "devpos"), (["out"], POINTER(c_uint64), "qpcpos")),
            COMMETHOD([], HRESULT, "ReleaseBuffer", (["in"], c_uint32, "frames")),
            COMMETHOD([], HRESULT, "GetNextPacketSize", (["out"], POINTER(c_uint32), "frames")),
        ]

    class IAudioClient(IUnknown):
        _iid_ = GUID("{1CB9AD4C-DBFA-4C32-B178-C2F568A703B2}")
        _methods_ = [
            COMMETHOD([], HRESULT, "Initialize", (["in"], c_int, "mode"), (["in"], wintypes.DWORD, "flags"),
                      (["in"], c_longlong, "buffer"), (["in"], c_longlong, "period"),
                      (["in"], POINTER(WAVEFORMATEX), "fmt"), (["in"], POINTER(GUID), "session")),
            COMMETHOD([], HRESULT, "GetBufferSize", (["out"], POINTER(c_uint32), "n")),
            COMMETHOD([], HRESULT, "GetStreamLatency", (["out"], POINTER(c_longlong), "latency")),
            COMMETHOD([], HRESULT, "GetCurrentPadding", (["out"], POINTER(c_uint32), "n")),
            COMMETHOD([], HRESULT, "IsFormatSupported", (["in"], c_int, "mode"), (["in"], POINTER(WAVEFORMATEX), "fmt"),
                      (["out"], POINTER(POINTER(WAVEFORMATEX)), "closest")),
            COMMETHOD([], HRESULT, "GetMixFormat", (["out"], POINTER(POINTER(WAVEFORMATEX)), "fmt")),
            COMMETHOD([], HRESULT, "GetDevicePeriod", (["out"], POINTER(c_longlong), "default"),
                      (["out"], POINTER(c_longlong), "minimum")),
            COMMETHOD([], HRESULT, "Start"),
            COMMETHOD([], HRESULT, "Stop"),
            COMMETHOD([], HRESULT, "Reset"),
            COMMETHOD([], HRESULT, "SetEventHandle", (["in"], wintypes.HANDLE, "event")),
            COMMETHOD([], HRESULT, "GetService", (["in"], POINTER(GUID), "iid"),
                      (["out"], POINTER(POINTER(IUnknown)), "service")),
        ]

    class IActivateAudioInterfaceAsyncOperation(IUnknown):
        _iid_ = GUID("{72A22D78-CDE4-431D-B8CC-843A71199B6D}")
        _methods_ = [COMMETHOD([], HRESULT, "GetActivateResult", (["out"], POINTER(c_long), "result"),
                               (["out"], POINTER(POINTER(IUnknown)), "activated"))]

    class IActivateAudioInterfaceCompletionHandler(IUnknown):
        _iid_ = GUID("{41D949AB-9862-444A-80F6-C261334DA5EB}")
        _methods_ = [COMMETHOD([], HRESULT, "ActivateCompleted",
                               (["in"], POINTER(IActivateAudioInterfaceAsyncOperation), "operation"))]

    class IAgileObject(IUnknown):                      # tells Windows the handler may be called from any thread
        _iid_ = GUID("{94EA2B94-E9CC-49E0-C0FF-EE64CA8F5B90}")
        _methods_ = []

    class Handler(COMObject):
        _com_interfaces_ = [IActivateAudioInterfaceCompletionHandler, IAgileObject]

        def __init__(self):
            super().__init__()
            self.done = threading.Event()

        def ActivateCompleted(self, this, operation):
            self.done.set()
            return 0

    activate = ctypes.WinDLL("Mmdevapi.dll").ActivateAudioInterfaceAsync
    activate.argtypes = [wintypes.LPCWSTR, POINTER(GUID), POINTER(PROPVARIANT_BLOB),
                         POINTER(IActivateAudioInterfaceCompletionHandler),
                         POINTER(POINTER(IActivateAudioInterfaceAsyncOperation))]
    activate.restype = c_long
    k32 = ctypes.WinDLL("kernel32")
    k32.CreateEventW.restype = wintypes.HANDLE
    k32.CreateEventW.argtypes = [c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _PLB.update(ctypes=ctypes, comtypes=comtypes, WAVEFORMATEX=WAVEFORMATEX, ACTIVATION_PARAMS=ACTIVATION_PARAMS,
                PROPVARIANT_BLOB=PROPVARIANT_BLOB, IAudioClient=IAudioClient, IAudioCaptureClient=IAudioCaptureClient,
                IActivateAudioInterfaceAsyncOperation=IActivateAudioInterfaceAsyncOperation,
                IActivateAudioInterfaceCompletionHandler=IActivateAudioInterfaceCompletionHandler,
                Handler=Handler, activate=activate, k32=k32)
    return _PLB


class ProcessLoopback:
    """Records what one app (and the processes it started) plays, or everything except that app."""
    RATE, CHANNELS = 44100, 2

    def __init__(self, pid, exclude=False):
        api = _process_loopback_api()
        ct = api["ctypes"]
        self.api, self.pid = api, pid
        self.params = api["ACTIVATION_PARAMS"](1, pid, 1 if exclude else 0)   # PROCESS_LOOPBACK, INCLUDE/EXCLUDE
        self.pv = api["PROPVARIANT_BLOB"](vt=65, cbSize=ct.sizeof(self.params),     # VT_BLOB
                                          pBlobData=ct.cast(ct.pointer(self.params), ct.c_void_p))
        self.handler = api["Handler"]()
        op = ct.POINTER(api["IActivateAudioInterfaceAsyncOperation"])()
        hr = api["activate"]("VAD\\Process_Loopback", ct.byref(api["IAudioClient"]._iid_), ct.byref(self.pv),
                             self.handler.QueryInterface(api["IActivateAudioInterfaceCompletionHandler"]),
                             ct.byref(op))
        if hr < 0:
            raise OSError(f"couldn't start recording app audio (0x{hr & 0xFFFFFFFF:08X})")
        if not self.handler.done.wait(5):
            raise TimeoutError("Windows didn't answer the request to record app audio")
        result, unk = op.GetActivateResult()
        if result < 0:
            raise OSError(f"Windows refused to record app audio (0x{result & 0xFFFFFFFF:08X})")
        self.client = unk.QueryInterface(api["IAudioClient"])
        r, ch = self.RATE, self.CHANNELS
        self.fmt = api["WAVEFORMATEX"](1, ch, r, r * ch * 2, ch * 2, 16, 0)            # 16-bit PCM
        flags = 0x00020000 | 0x00040000 | 0x80000000 | 0x08000000      # LOOPBACK, EVENTCALLBACK, AUTOCONVERTPCM, SRC
        self.client.Initialize(0, flags, 1_000_000, 0, ct.byref(self.fmt), None)
        self.event = api["k32"].CreateEventW(None, False, False, None)
        self.client.SetEventHandle(self.event)
        self.capture = self.client.GetService(ct.byref(api["IAudioCaptureClient"]._iid_)).QueryInterface(
            api["IAudioCaptureClient"])
        self.client.Start()

    def read(self):
        """Everything recorded since the last call, as float32 frames (n, 2)."""
        import numpy as np
        ct = self.api["ctypes"]
        chunks = []
        for _ in range(64):
            if not self.capture.GetNextPacketSize():
                break
            data, frames, flags, _dev, _qpc = self.capture.GetBuffer()
            if frames:
                if flags & 0x2:                                          # AUDCLNT_BUFFERFLAGS_SILENT
                    chunks.append(np.zeros((frames, self.CHANNELS), np.float32))
                else:
                    raw = np.ctypeslib.as_array(ct.cast(data, ct.POINTER(ct.c_int16)), shape=(frames * self.CHANNELS,))
                    chunks.append((raw.astype(np.float32) / 32768.0).reshape(-1, self.CHANNELS))
            self.capture.ReleaseBuffer(frames)
        return np.concatenate(chunks) if chunks else np.zeros((0, self.CHANNELS), np.float32)

    def close(self):
        try:
            self.client.Stop()
        except Exception:
            pass
        self.capture = self.client = None
        if getattr(self, "event", None):
            self.api["k32"].CloseHandle(self.event)
            self.event = None


def probe_process_loopback():
    """Self-test: can this PC record a single app's audio? (Records this process for a moment.)"""
    com_init_mta()
    s = ProcessLoopback(os.getpid())
    try:
        time.sleep(0.2)
        return {"frames": int(len(s.read()))}
    finally:
        s.close()


class LoopbackFeed(QObject):
    """Windows stand-in for AudioFeed: listens to what the speakers play (WASAPI loopback), a chosen device, or
    chosen apps, and emits each frame as a list of 0..1 values. Same interface as AudioFeed."""
    frame = Signal(list)
    SCAN_EVERY = 3.0          # seconds between checks for apps starting or quitting

    def __init__(self, key, parent=None):
        super().__init__(parent)
        self.key = key
        self.conf = None
        self.stop_ev = None
        self.thread = None

    def configure(self, bars, framerate=60, smoothing=77, stereo=False, source=("default", "", ())):
        conf = (bars, framerate, smoothing, stereo, tuple(source))
        if conf == self.conf:
            return
        self.conf = conf
        self.stop()
        self.stop_ev = threading.Event()
        self.thread = threading.Thread(target=self._run, args=(conf, self.stop_ev), daemon=True)
        self.thread.start()

    def _run(self, conf, stop_ev):
        while not stop_ev.is_set():
            try:
                self._capture(conf, stop_ev)
            except Exception as e:
                print(f"audio capture: {e}", file=sys.stderr)
                stop_ev.wait(3)

    def _capture(self, conf, stop_ev):
        if conf[4][0] in ("apps", "except"):
            return self._capture_apps(conf, stop_ev)
        return self._capture_device(conf, stop_ev)

    @staticmethod
    def find_device(pa, kind, name):
        """A WASAPI device by the name shown in WetPaint: an output's loopback, or an input. Default if blank."""
        import pyaudiowpatch as pyaudio
        if kind == "output" and not name:
            return pa.get_default_wasapi_loopback()
        wasapi = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
        devices = [pa.get_device_info_by_index(i) for i in range(pa.get_device_count())]
        devices = [d for d in devices if d.get("hostApi") == wasapi["index"]]
        if kind == "output":
            if name:
                for d in devices:
                    if d.get("isLoopbackDevice") and re.sub(r"\s*\[Loopback\]$", "", d["name"]) == name:
                        return d
                print(f"audio capture: {name} isn't connected - using the default speakers", file=sys.stderr)
            return pa.get_default_wasapi_loopback()
        for d in devices:
            if not d.get("isLoopbackDevice") and d.get("maxInputChannels", 0) > 0 and (not name or d["name"] == name):
                if name or d["index"] == wasapi.get("defaultInputDevice"):
                    return d
        raise RuntimeError(f"no input device {name!r}" if name else "no microphone or line-in found")

    def _capture_device(self, conf, stop_ev):
        import numpy as np
        import pyaudiowpatch as pyaudio
        bars, framerate, smoothing, stereo, source = conf
        pa = pyaudio.PyAudio()
        stream = None
        try:
            dev = self.find_device(pa, "input" if source[0] == "input" else "output", source[1])
            rate, ch = int(dev["defaultSampleRate"]), max(1, min(2, int(dev["maxInputChannels"])))
            spec = Spectrum(bars, rate, stereo, smoothing)
            hop = max(64, rate // max(10, framerate))
            stream = pa.open(format=pyaudio.paFloat32, channels=ch, rate=rate, input=True,
                             input_device_index=dev["index"], frames_per_buffer=hop)
            ring = np.zeros((spec.n_fft, ch), dtype=np.float32)
            period = 1.0 / max(10, framerate)
            nxt = last_data = time.monotonic()
            while not stop_ev.is_set():
                avail = stream.get_read_available()
                if avail > 0:
                    data = np.frombuffer(stream.read(avail, exception_on_overflow=False), dtype=np.float32)
                    new = data[: len(data) // ch * ch].reshape(-1, ch)[-spec.n_fft:]
                    last_data = time.monotonic()
                elif time.monotonic() - last_data > 2 * period:
                    new = np.zeros((hop, ch), dtype=np.float32)   # Windows sends nothing during silence
                else:
                    new = None
                if new is not None and len(new):
                    ring = np.concatenate((ring[len(new):], new))
                self.frame.emit(spec.process(ring))
                now = time.monotonic()
                if now - last_data > 20:
                    return      # long silence: reopen, which also picks up newly chosen speakers/headphones
                nxt = max(nxt + period, now)
                stop_ev.wait(max(0.0, nxt - time.monotonic()))
        finally:
            if stream is not None:
                stream.close()
            pa.terminate()

    def _capture_apps(self, conf, stop_ev):
        """Only some apps, or everything except some: one process-loopback recording per app, mixed together.
        Re-checks every few seconds, so apps that start or quit are picked up."""
        import numpy as np
        import psutil
        bars, framerate, smoothing, stereo, source = conf
        com_init_mta()
        ch = ProcessLoopback.CHANNELS
        spec = Spectrum(bars, ProcessLoopback.RATE, stereo, smoothing)
        hop = max(64, ProcessLoopback.RATE // max(10, framerate))
        period = 1.0 / max(10, framerate)
        streams, plan, next_scan = {}, None, 0.0

        def sessions():
            try:
                return _session_pids()
            except Exception as e:
                print(f"audio sessions: {e}", file=sys.stderr)
                return []
        try:
            nxt = time.monotonic()
            while not stop_ev.is_set():
                now = time.monotonic()
                if now >= next_scan:
                    next_scan = now + self.SCAN_EVERY
                    procs = list(psutil.process_iter(["pid", "name"]))
                    by_pid = {pr.pid: pr for pr in procs}
                    want = capture_plan(source, lambda names: process_roots(names, procs), sessions, by_pid)
                    if want != plan:
                        keys = ({("exclude", want[1])} if want[0] == "exclude"
                                else {("include", pid) for pid in want[1]})
                        for k in [k for k in streams if k not in keys]:
                            streams.pop(k)[0].close()
                        ok = True
                        for k in keys - streams.keys():
                            try:
                                streams[k] = [ProcessLoopback(k[1], exclude=k[0] == "exclude"),
                                              np.zeros((spec.n_fft, ch), np.float32), now]
                            except Exception as e:
                                ok = False
                                print(f"audio capture ({k[0]} {k[1]}): {e}", file=sys.stderr)
                        plan = want if ok else None            # retry the ones that failed next time
                mix = np.zeros((spec.n_fft, ch), np.float32)
                for st in streams.values():
                    new = st[0].read()[-spec.n_fft:]
                    if len(new):
                        st[2] = now
                    elif now - st[2] > 2 * period:
                        new = np.zeros((hop, ch), np.float32)     # nothing comes while an app is silent
                    if len(new):
                        st[1] = np.concatenate((st[1][len(new):], new))
                    mix += st[1]
                self.frame.emit(spec.process(mix))
                nxt = max(nxt + period, time.monotonic())
                stop_ev.wait(max(0.0, nxt - time.monotonic()))
        finally:
            for st in streams.values():
                st[0].close()

    def stop(self):
        if self.stop_ev:
            self.stop_ev.set()
        if self.thread:
            self.thread.join(1.5)
        self.thread = self.stop_ev = None


def make_audio_feed(key, parent=None):
    return LoopbackFeed(key, parent) if IS_WINDOWS else AudioFeed(key, parent)


def audio_available():
    if IS_WINDOWS:
        try:
            import numpy  # noqa: F401
            import pyaudiowpatch  # noqa: F401
            return True
        except Exception:
            return False
    return bool(shutil.which("cava"))


# ── visualizers ────────────────────────────────────────────────────

VIS_STYLES = [("bars", "Bars"), ("mirror", "Mirrored bars"), ("blocks", "LED blocks"),
              ("wave", "Wave"), ("mirrorwave", "Mirrored wave"), ("radial", "Radial ring"),
              ("orb", "Orb (round wave)"), ("particles", "Particle fountain"), ("dots", "Dot columns"),
              ("frame", "Frame (around a panel)")]
VIS_COLORS = [("gradient", "Palette gradient"), ("accent", "Accent"), ("accent2", "Second accent"),
              ("foreground", "Text"), ("red", "Red"), ("green", "Green"), ("yellow", "Yellow"),
              ("blue", "Blue"), ("magenta", "Magenta"), ("cyan", "Cyan")]
VIS_TEMPLATES = [("bottom", "Bars along the bottom"), ("center", "Mirrored bars, centered"),
                 ("radial", "Radial ring"), ("wave", "Wave"), ("mirrorwave", "Mirrored wave"),
                 ("led", "LED meter"), ("orb", "Spinning orb"), ("particles", "Particle fountain"),
                 ("dots", "Dot columns"), ("frame", "Frame around a panel")]


def vis_template(kind="bottom"):
    v = {"id": uuid.uuid4().hex[:8], "name": "Visualizer", "style": "bars", "bars": 64, "gap": 25,
         "rounded": True, "stereo": False, "flip": False, "color": "gradient", "opacity": 90,
         "smoothing": 77, "framerate": 60, "alignment": "bottom_middle", "gap_x": 0, "gap_y": 0,
         "width": 0, "height": 160, "screen": "", "x11": True, "autostart": False,
         "glow": False, "wrap": "", "depth": 36, "peaks": False, "spin": 0, "flow": False,
         "audio_mode": "default", "audio_device": "", "audio_apps": ""}
    presets = {
        "bottom": dict(name="Bottom bars", bars=96, gap=30, height=150, opacity=85, peaks=True),
        "center": dict(name="Center bars", style="mirror", bars=72, width=1100, height=260,
                       alignment="middle_middle", stereo=True),
        "radial": dict(name="Radial ring", style="radial", bars=96, gap=35, width=440, height=440,
                       alignment="middle_right", gap_x=120, stereo=True, glow=True, spin=10),
        "wave": dict(name="Wave", style="wave", bars=48, height=200, opacity=80),
        "mirrorwave": dict(name="Mirrored wave", style="mirrorwave", bars=48, width=1000, height=180,
                           alignment="top_middle", gap_y=80, stereo=True),
        "led": dict(name="LED meter", style="blocks", bars=24, gap=28, width=480, height=170,
                    alignment="bottom_left", gap_x=40, gap_y=60, rounded=False, peaks=True),
        "orb": dict(name="Spinning orb", style="orb", bars=64, width=420, height=420, alignment="middle_right",
                    gap_x=140, stereo=True, glow=True, spin=14, opacity=85),
        "particles": dict(name="Particle fountain", style="particles", bars=48, height=320, opacity=90,
                          stereo=True, glow=True, flow=True),
        "dots": dict(name="Dot columns", style="dots", bars=40, gap=30, width=700, height=200, peaks=True,
                     alignment="bottom_middle", gap_y=40),
        "frame": dict(name="Panel frame", style="frame", bars=120, gap=40, depth=30, stereo=True, glow=True,
                      width=480, height=300, alignment="middle_middle"),
    }
    v.update(presets.get(kind, {}))
    return v


def normalize_vis(v):
    for k, val in vis_template().items():
        v.setdefault(k, val)
    if v["style"] not in dict(VIS_STYLES):
        v["style"] = "bars"
    return v


def vis_bar_count(v):
    n = max(4, int(v["bars"]))
    return n + (n % 2) if v["stereo"] else n      # cava wants an even count in stereo


def cava_raw_config(v):
    return "\n".join([
        "; Generated by ThemeForge for a desktop visualizer - edit it in ThemeForge instead",
        "[general]", f"bars = {vis_bar_count(v)}", f"framerate = {v['framerate']}", "autosens = 1", "",
        "[output]", "method = raw", "raw_target = /dev/stdout", "data_format = ascii",
        "ascii_max_range = 1000", "bar_delimiter = 59", "frame_delimiter = 10",
        f"channels = {'stereo' if v['stereo'] else 'mono'}", "mono_option = average", "",
        "[smoothing]", f"noise_reduction = {v['smoothing']}", "", *cava_input_lines(v.get("source"))])


def cava_input_lines(source):
    """[input] section for a chosen PulseAudio/PipeWire source (cava listens to the default otherwise)."""
    if not source or source[0] not in ("output", "input") or not source[1]:
        return []
    return ["[input]", "method = pulse", f"source = {device_id(source[1])}", ""]


def parse_cava_frame(line):
    line = line.strip().rstrip(";")
    if not line:
        return None
    try:
        return [clamp(int(x) / 1000) for x in line.split(";")]
    except ValueError:
        return None


def fake_spectrum(n, t, stereo=False):
    """Plausible-looking animated spectrum for previews."""
    half = (n + 1) // 2 if stereo else n
    vals = []
    for i in range(half):
        x = i / max(1, half - 1)
        env = 0.82 * math.exp(-x * 1.8) + 0.18
        wob = 0.55 + 0.45 * math.sin(t * 4.1 + i * 0.55) * math.cos(t * 2.3 - i * 0.21)
        beat = 0.72 + 0.28 * max(0.0, math.sin(t * 7.5))
        vals.append(clamp(env * wob * beat * 1.15, 0.02, 1.0))
    return (vals[::-1] + vals)[:n] if stereo else vals


def bass_level(vals, stereo=False):
    n = len(vals)
    if not n:
        return 0.0
    k = max(1, n // 10)
    half = max(1, k // 2)
    part = vals[n // 2 - half: n // 2 + half] if stereo else vals[:k]
    return sum(part) / max(1, len(part))


def wrapped_panel(v, panels):
    if not v.get("wrap"):
        return None
    return next((normalize_panel(dict(x)) for x in panels or [] if x.get("id") == v["wrap"]), None)


def vis_geometry(v, g, panels=None):
    """Where visualizer v sits inside screen rect g (QRectF). A frame wrapped around a panel hugs it."""
    panel = wrapped_panel(v, panels)
    if panel is not None:
        d = v["depth"] + 4
        return panel_rect(panel, g).adjusted(-d, -d, d, d)
    W = g.width() if v["width"] <= 0 else min(v["width"], g.width())
    H = min(v["height"], g.height())
    return align_rect(v["alignment"], v["gap_x"], v["gap_y"], W, H, g)


def _stops(grad, cols, start=0.0):
    if len(cols) == 1:
        grad.setColorAt(start, QColor(cols[0]))
        grad.setColorAt(1.0, QColor(cols[0]))
        return
    for i, c in enumerate(cols):
        grad.setColorAt(start + (1 - start) * i / (len(cols) - 1), QColor(c))


def _smooth_path(pts):
    path = QPainterPath(pts[0])
    for a, b in zip(pts, pts[1:]):
        mx = (a.x() + b.x()) / 2
        path.cubicTo(QPointF(mx, a.y()), QPointF(mx, b.y()), b)
    return path


def _perimeter_point(inner, s):
    """Point and outward angle at distance s clockwise from the top-left corner of a rectangle."""
    W, H = inner.width(), inner.height()
    s %= 2 * (W + H)
    if s < W:
        return QPointF(inner.left() + s, inner.top()), -90
    if s < W + H:
        return QPointF(inner.right(), inner.top() + s - W), 0
    if s < 2 * W + H:
        return QPointF(inner.right() - (s - W - H), inner.bottom()), 90
    return QPointF(inner.left(), inner.bottom() - (s - 2 * W - H)), 180


def _closed_spline(pts):
    """Smooth closed curve through pts (Catmull-Rom as cubic Béziers)."""
    n = len(pts)
    path = QPainterPath(pts[0])
    for i in range(n):
        p0, p1, p2, p3 = pts[i - 1], pts[i], pts[(i + 1) % n], pts[(i + 2) % n]
        c1 = QPointF(p1.x() + (p2.x() - p0.x()) / 6, p1.y() + (p2.y() - p0.y()) / 6)
        c2 = QPointF(p2.x() - (p3.x() - p1.x()) / 6, p2.y() - (p3.y() - p1.y()) / 6)
        path.cubicTo(c1, c2, p2)
    path.closeSubpath()
    return path


def flow_colors(cols, k, n=6):
    """The gradient rotated by k (0..1) around a loop - for slowly flowing colors."""
    if len(cols) < 2:
        return list(cols)
    ring = list(cols) + [cols[0]]
    out = []
    for i in range(n):
        pos = ((i / (n - 1)) + k) % 1.0 * (len(ring) - 1)
        j = int(pos)
        out.append(mix(ring[j], ring[min(j + 1, len(ring) - 1)], pos - j))
    return out


class ParticleSim:
    """Sparks thrown up by rising bars, falling back under gravity (positions relative to the drawing rect)."""
    MAX = 450

    def __init__(self, seed=3):
        self.parts = []
        self.prev = []
        self.rng = random.Random(seed)

    def update(self, vals, dt, W, H):
        n = len(vals)
        if len(self.prev) != n:
            self.prev = list(vals)
        for i, val in enumerate(vals):
            rise = val - self.prev[i]
            if rise > 0.03 and val > 0.22 and len(self.parts) < self.MAX:
                for _ in range(1 + int(rise * 6)):
                    self.parts.append([(i + 0.5) / n * W + self.rng.uniform(-3, 3), H - val * H * 0.3,
                                       self.rng.uniform(-35, 35),
                                       -(140 + 560 * val) * self.rng.uniform(0.7, 1.1) * H / 320,
                                       1.0, self.rng.uniform(1.5, 3.4)])
        self.prev = list(vals)
        g = 760 * H / 320
        alive = []
        for p in self.parts:
            p[2] *= 0.99
            p[3] += g * dt
            p[0] += p[2] * dt
            p[1] += p[3] * dt
            p[4] -= dt * 0.65
            if p[4] > 0 and p[1] < H + 8:
                alive.append(p)
        self.parts = alive


def _draw_vis(qp, rect, vals, v, cols, grow=0.0, peaks=None, t=0.0, sim=None):
    n = len(vals)
    style, flip = v["style"], v["flip"]
    if v.get("wrap"):
        style = "frame"
    L, T, W, H = rect.left(), rect.top(), rect.width(), rect.height()
    slot = W / n
    bw = max(1.0, slot * (1 - v["gap"] / 100))
    op = qp.opacity()
    qp.setPen(Qt.NoPen)

    def box(r, rad):
        r = r.adjusted(-grow, -grow, grow, grow)
        rad = rad + grow if rad > 0.5 else 0
        if rad > 0.5:
            qp.drawRoundedRect(r, rad, rad)
        else:
            qp.drawRect(r)

    if style == "radial":
        qp.save()
        cx, cy = rect.center().x(), rect.center().y()
        R = min(W, H) / 2
        r0 = R * 0.42
        lmax = R - r0 - 2 - grow
        grad = QRadialGradient(QPointF(0, 0), R)
        _stops(grad, cols, start=r0 / R)
        qp.translate(cx, cy)
        if not grow:
            qp.setOpacity(op * 0.45)
            qp.setPen(QPen(QColor(cols[0]), 1.5))
            qp.setBrush(Qt.NoBrush)
            qp.drawEllipse(QPointF(0, 0), r0 - 5, r0 - 5)
            qp.setOpacity(op)
            qp.setPen(Qt.NoPen)
        qp.setBrush(QBrush(grad))
        th = max(1.0, 2 * math.pi * r0 / n * (1 - v["gap"] / 100))
        rot = t * v.get("spin", 0)
        for i, val in enumerate(vals):
            qp.save()
            qp.rotate(-90 + 360 * i / n + rot)
            box(QRectF(r0, -th / 2, max(1.5, val * lmax), th), th / 2 if v["rounded"] else 0)
            if peaks and not grow and i < len(peaks):
                qp.setBrush(QColor(mix(cols[-1], "#ffffff", 0.25)))
                qp.drawEllipse(QPointF(r0 + peaks[i][0] * lmax + 4, 0), 1.8, 1.8)
                qp.setBrush(QBrush(grad))
            qp.restore()
        qp.restore()
        return

    if style == "orb":
        cx, cy = rect.center().x(), rect.center().y()
        R = min(W, H) / 2
        r0 = R * 0.45
        lmax = R - r0 - 4
        rot = math.radians(t * v.get("spin", 0))
        pts = []
        for i, val in enumerate(vals):
            a = -math.pi / 2 + 2 * math.pi * i / n + rot
            r = r0 + val * lmax + grow
            pts.append(QPointF(cx + r * math.cos(a), cy + r * math.sin(a)))
        shape = _closed_spline(pts)
        grad = QRadialGradient(QPointF(cx, cy), R)
        _stops(grad, cols, start=0.35)
        if not grow:
            qp.setOpacity(op * 0.5)
            qp.setBrush(QBrush(grad))
            qp.drawPath(shape)
            qp.setOpacity(op * 0.35)
            qp.setBrush(Qt.NoBrush)
            qp.setPen(QPen(QColor(cols[0]), 1.2))
            qp.drawEllipse(QPointF(cx, cy), r0 * 0.92, r0 * 0.92)
            qp.setOpacity(op)
        qp.setBrush(Qt.NoBrush)
        qp.setPen(QPen(QBrush(grad), 2.2 + grow * 2))
        qp.drawPath(shape)
        return

    if style == "frame":
        d = v["depth"]
        inner = rect.adjusted(d + 4, d + 4, -(d + 4), -(d + 4))
        if inner.width() < 8 or inner.height() < 8:
            inner = rect.adjusted(W * 0.2, H * 0.2, -W * 0.2, -H * 0.2)
            d = min(W, H) * 0.18
        per = 2 * (inner.width() + inner.height())
        step = per / n
        th = max(1.0, step * (1 - v["gap"] / 100))
        offset = t * v.get("spin", 0) / 360 * per
        grad = QLinearGradient(QPointF(0, 0), QPointF(d, 0))
        _stops(grad, cols)
        qp.setBrush(QBrush(grad))
        for i, val in enumerate(vals):
            pt, ang = _perimeter_point(inner, (i + 0.5) * step + offset)
            qp.save()
            qp.translate(pt)
            qp.rotate(ang)
            box(QRectF(2, -th / 2, max(1.5, val * d), th), th / 2 if v["rounded"] else 0)
            qp.restore()
        return

    if style in ("mirror", "mirrorwave"):
        cy = T + H / 2
        grad = QLinearGradient(0, cy, 0, T)
        grad.setSpread(QGradient.ReflectSpread)
    else:
        grad = QLinearGradient(0, T, 0, T + H) if flip else QLinearGradient(0, T + H, 0, T)
    _stops(grad, cols)
    qp.setBrush(QBrush(grad))

    def bar_x(i):
        return L + i * slot + (slot - bw) / 2

    cap = QColor(mix(cols[-1], "#ffffff", 0.25))
    caps = peaks if (peaks and not grow and len(peaks) == n) else None
    if style == "particles":
        base = 0.3
        if not grow:
            qp.setOpacity(op * 0.55)
            for i, val in enumerate(vals):
                h = val * H * base
                if h >= 0.5:
                    box(QRectF(bar_x(i), T + H - h, bw, h), min(bw / 2, h / 2) if v["rounded"] else 0)
            qp.setOpacity(op)
        if sim is not None:
            for x, y, _vx, _vy, life, size in sim.parts:
                frac = clamp(1 - y / max(1.0, H))
                col = cols[min(len(cols) - 1, int(frac * (len(cols) - 1) + 0.5))]
                qp.setBrush(_alpha(col, clamp(life * 1.4)))
                qp.drawEllipse(QPointF(L + x, T + y), size + grow, size + grow)
        return
    if style == "dots":
        d = max(2.0, bw)
        step = d * 1.3
        total = max(1, int(H // step))
        rr = d / 2 + grow
        for i, val in enumerate(vals):
            cx = bar_x(i) + bw / 2
            for k in range(int(round(val * total))):
                qp.drawEllipse(QPointF(cx, T + H - k * step - d / 2), rr, rr)
        if caps:
            qp.setBrush(cap)
            for i, (pk, _) in enumerate(caps):
                k = min(total - 1, int(round(pk * total)))
                qp.drawEllipse(QPointF(bar_x(i) + bw / 2, T + H - k * step - d / 2), d / 2, d / 2)
        return
    if style == "bars":
        for i, val in enumerate(vals):
            h = val * H
            if h >= 0.5:
                box(QRectF(bar_x(i), T if flip else T + H - h, bw, h),
                    min(bw / 2, h / 2) if v["rounded"] else 0)
        if caps:
            qp.setBrush(cap)
            for i, (pk, _) in enumerate(caps):
                y = T + pk * H + 2 if flip else T + H - pk * H - 4.5
                qp.drawRoundedRect(QRectF(bar_x(i), y, bw, 2.5), 1, 1)
    elif style == "mirror":
        for i, val in enumerate(vals):
            h = val * H / 2
            if h >= 0.25:
                box(QRectF(bar_x(i), cy - h, bw, 2 * h), min(bw / 2, h) if v["rounded"] else 0)
        if caps:
            qp.setBrush(cap)
            for i, (pk, _) in enumerate(caps):
                h = pk * H / 2
                qp.drawRoundedRect(QRectF(bar_x(i), cy - h - 4.5, bw, 2.5), 1, 1)
                qp.drawRoundedRect(QRectF(bar_x(i), cy + h + 2, bw, 2.5), 1, 1)
    elif style == "blocks":
        seg = max(3.0, min(bw * 0.55, H / 10))
        step = seg + max(1.5, seg * 0.45)
        total = max(1, int(H // step))
        rad = min(bw, seg) / 2 if v["rounded"] else 1.0
        for i, val in enumerate(vals):
            x = bar_x(i)
            for k in range(int(round(val * total))):
                y = T + k * step if flip else T + H - k * step - seg
                box(QRectF(x, y, bw, seg), rad)
        if caps:
            qp.setBrush(cap)
            for i, (pk, _) in enumerate(caps):
                k = min(total - 1, int(round(pk * total)))
                y = T + k * step if flip else T + H - k * step - seg
                qp.drawRoundedRect(QRectF(bar_x(i), y, bw, seg), 1, 1)
    elif style == "wave":
        edge = T if flip else T + H
        pts = [QPointF(L + (i + 0.5) * slot, T + val * H if flip else T + H - val * H)
               for i, val in enumerate(vals)]
        pts = [QPointF(L, pts[0].y())] + pts + [QPointF(L + W, pts[-1].y())]
        line = _smooth_path(pts)
        if not grow:
            fill = QPainterPath(line)
            fill.lineTo(L + W, edge)
            fill.lineTo(L, edge)
            fill.closeSubpath()
            qp.setOpacity(op * 0.65)
            qp.drawPath(fill)
            qp.setOpacity(op)
        qp.setBrush(Qt.NoBrush)
        qp.setPen(QPen(QColor(cols[-1]), 2.2 + grow * 2))
        qp.drawPath(line)
    elif style == "mirrorwave":
        top = [QPointF(L + (i + 0.5) * slot, cy - val * H / 2) for i, val in enumerate(vals)]
        top = [QPointF(L, cy)] + top + [QPointF(L + W, cy)]
        bottom = [QPointF(pt.x(), 2 * cy - pt.y()) for pt in reversed(top)]
        shape = _smooth_path(top + bottom[1:])
        shape.closeSubpath()
        if not grow:
            qp.setOpacity(op * 0.6)
            qp.drawPath(shape)
            qp.setOpacity(op)
        qp.setBrush(Qt.NoBrush)
        qp.setPen(QPen(QColor(cols[-1]), 1.8 + grow * 2))
        qp.drawPath(shape)


def paint_visualizer(qp, rect, vals, v, p, peaks=None, t=0.0, sim=None):
    n = len(vals)
    if not n or rect.width() < 4 or rect.height() < 4:
        return
    cols = list(p["gradient"]) if v["color"] == "gradient" else [role_color(p, v["color"])]
    if v.get("flow") and len(cols) > 1:
        cols = flow_colors(cols, t * 0.07)
    base_op = clamp(v["opacity"] / 100) * qp.opacity()
    qp.save()
    qp.setRenderHint(QPainter.Antialiasing)
    if v.get("glow"):
        # Draw once into an offscreen layer, then make the glow from shrunken copies of it: enlarging a small
        # image smoothly blurs it, so the halo costs two cheap image draws instead of three extra full redraws.
        # The halo is the visualizer drawn into a fifth-size image (filling it is nearly free) and stretched back
        # up with smoothing, which blurs it - instead of three extra full-size redraws.
        m = GLOW_DIV * 4                                   # transparent margin the blur can spread into
        area = rect.adjusted(-m, -m, m, m)
        sw, sh = max(1, int(area.width() / GLOW_DIV)), max(1, int(area.height() / GLOW_DIV))
        small = _vis_layer(sw, sh)
        lp = QPainter(small)
        lp.setRenderHint(QPainter.Antialiasing)
        lp.scale(sw / area.width(), sh / area.height())
        lp.translate(-area.left(), -area.top())
        _draw_vis(lp, rect, vals, v, cols, 3, None, t, sim)
        lp.end()
        bass = bass_level(vals, v["stereo"])
        qp.setRenderHint(QPainter.SmoothPixmapTransform)
        wider = small.scaled(max(1, sw // 3), max(1, sh // 3), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        for img, strength in ((small, 0.5), (wider, 0.45)):
            qp.setOpacity(clamp(base_op * strength * (0.3 + 1.2 * bass)))
            qp.drawImage(area, img)
    qp.setOpacity(base_op)
    _draw_vis(qp, rect, vals, v, cols, 0, peaks, t, sim)
    qp.restore()


GLOW_DIV = 5
_VIS_LAYERS = {}


def _vis_layer(w, h):
    """A reusable transparent image (allocating a new one every frame is wasteful)."""
    img = _VIS_LAYERS.get((w, h))
    if img is None:
        if len(_VIS_LAYERS) > 4:
            _VIS_LAYERS.clear()
        img = _VIS_LAYERS[(w, h)] = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
    img.fill(0)
    return img


def covered_by(inner, outer):
    """Is rect inner (left, top, right, bottom) entirely inside rect outer?"""
    return outer[0] <= inner[0] and outer[1] <= inner[1] and outer[2] >= inner[2] and outer[3] >= inner[3]


def desktop_layer_state(raised, fg_is_desktop, desktop_above_us, fg_is_ours):
    """Whether WetPaint's desktop windows should be lifted above other windows right now.
    "Show desktop" (Win+D) doesn't minimize anything on Windows 10/11: it brings the desktop itself to the
    front, which covers windows kept at the bottom. So, like Rainmeter's "On desktop" skins, lift ours above
    it while the desktop is in front, and drop back once another app is in front again."""
    if raised:
        return fg_is_desktop or fg_is_ours
    return fg_is_desktop and desktop_above_us


class _WinZOrder:
    """Win32 calls for keeping a WetPaint window on the desktop layer (Windows only)."""
    SWP = 0x0001 | 0x0002 | 0x0010            # NOSIZE | NOMOVE | NOACTIVATE
    TOPMOST, NOTOPMOST, BOTTOM = -1, -2, 1

    def __init__(self):
        import ctypes
        from ctypes import wintypes
        self.ct = ctypes
        u = ctypes.windll.user32
        u.GetForegroundWindow.restype = wintypes.HWND
        u.GetWindow.restype = wintypes.HWND
        u.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
        u.FindWindowExW.restype = wintypes.HWND
        u.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
        u.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                   ctypes.c_int, wintypes.UINT]
        u.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        u.IsIconic.argtypes = [wintypes.HWND]
        u.IsWindowVisible.argtypes = [wintypes.HWND]
        self.u, self.wt = u, wintypes

    def rect(self, hwnd):
        r = self.wt.RECT()
        if not self.u.GetWindowRect(hwnd, self.ct.byref(r)):
            return None
        return r.left, r.top, r.right, r.bottom

    def covers(self, other, hwnd):
        """Does window `other` completely hide window `hwnd`? (a maximized or full-screen app over a panel)"""
        if not other or other == hwnd or not self.u.IsWindowVisible(other) or self.u.IsIconic(other):
            return False
        a, b = self.rect(other), self.rect(hwnd)
        return bool(a and b) and covered_by(b, a)

    def class_name(self, hwnd):
        buf = self.ct.create_unicode_buffer(64)
        self.u.GetClassNameW(hwnd, buf, 64)
        return buf.value

    def foreground(self):
        return self.u.GetForegroundWindow()

    def is_desktop(self, hwnd):
        if not hwnd or self.class_name(hwnd) not in ("Progman", "WorkerW"):
            return False
        return bool(self.u.FindWindowExW(hwnd, None, "SHELLDLL_DefView", None))

    def is_ours(self, hwnd):
        pid = self.wt.DWORD()
        self.u.GetWindowThreadProcessId(hwnd, self.ct.byref(pid))
        return pid.value == os.getpid()

    def above(self, hwnd, other):
        """Is `other` higher in the z-order than `hwnd`?"""
        h = hwnd
        for _ in range(5000):
            h = self.u.GetWindow(h, 3)              # GW_HWNDPREV: the window just above
            if not h:
                return False
            if h == other:
                return True
        return False

    def place(self, hwnd, raised):
        if raised:
            self.u.SetWindowPos(hwnd, self.TOPMOST, 0, 0, 0, 0, self.SWP)
        else:
            self.u.SetWindowPos(hwnd, self.NOTOPMOST, 0, 0, 0, 0, self.SWP)
            self.u.SetWindowPos(hwnd, self.BOTTOM, 0, 0, 0, 0, self.SWP)


class DesktopWindow(QWidget):
    """Base for WetPaint's own desktop windows: frameless, kept below other windows, reloads itself when
    the settings or the live palette change, fades in, and blends smoothly into new colors."""
    FRAME_MS = 33          # ~30 fps for ambient animation; cheap for small windows

    def __init__(self, item_id, click_through):
        super().__init__()
        self.item_id = item_id
        flags = Qt.FramelessWindowHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus
        if not IS_WINDOWS:
            flags |= Qt.WindowStaysOnBottomHint     # on Windows Qt would pin it there; _WinZOrder manages it
        if click_through:
            flags |= Qt.WindowTransparentForInput
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_X11DoNotAcceptFocus)
        self.stamp = None
        self.settings = None
        self.covered = False       # completely hidden behind a maximized/full-screen app: don't animate
        self.pal = None            # palette we're heading to
        self.pal_from = None       # palette we're blending from (None = not blending)
        self.pal_t0 = 0.0
        self.born = time.monotonic()
        self.poll = QTimer(self)
        self.poll.setInterval(500)
        self.poll.timeout.connect(self.check_reload)
        self.anim = QTimer(self)
        self.anim.setInterval(self.FRAME_MS)
        self.anim.timeout.connect(self.on_anim)
        self.last_frame = time.monotonic()

    ON_DESKTOP = True         # kept down on the desktop layer (the dock stays on top instead)

    def showEvent(self, e):
        super().showEvent(e)
        if IS_WINDOWS and self.ON_DESKTOP and not hasattr(self, "zorder"):
            try:
                self.zorder = _WinZOrder()
            except Exception as err:
                print(f"desktop layer: {err}", file=sys.stderr)
                self.zorder = None
                return
            self.raised = False
            self.zorder.place(int(self.winId()), False)
            self.layer_timer = QTimer(self)
            self.layer_timer.setInterval(250)
            self.layer_timer.timeout.connect(self.check_desktop_layer)
            self.layer_timer.start()

    def check_desktop_layer(self):
        """Windows: stay visible through "Show desktop" (Win+D) without ever covering your apps."""
        z = self.zorder
        hwnd = int(self.winId())
        try:
            fg = z.foreground()
            fg_desktop = z.is_desktop(fg)
            above = fg_desktop and not self.raised and z.above(hwnd, fg)
            want = desktop_layer_state(self.raised, fg_desktop, above, bool(fg) and z.is_ours(fg))
            if want != self.raised:
                self.raised = want
                z.place(hwnd, want)
            self.set_covered(not self.raised and not fg_desktop and z.covers(fg, hwnd))
        except Exception as err:
            print(f"desktop layer: {err}", file=sys.stderr)
            self.layer_timer.stop()

    def check_reload(self):
        if IS_WINDOWS:
            self.polls = getattr(self, "polls", 0) + 1
            if self.polls % 10 == 0:
                recover_fx_orphans()
        stamp = (_mtime(SETTINGS_FILE), _mtime(LIVE_PALETTE_FILE))
        if stamp == self.stamp:
            return True
        self.stamp = stamp
        self.settings = load_settings()
        target = read_live_palette(self.settings["palette"])
        if self.pal is None:
            self.pal = target
        elif target != self.pal:
            self.pal_from = self.shown_palette()
            self.pal = target
            self.pal_t0 = time.monotonic()
            self.kick()
        if not self.reload():
            QApplication.quit()
            return False
        self.update()
        return True

    def shown_palette(self):
        if self.pal_from is None:
            return self.pal
        k = (time.monotonic() - self.pal_t0) / 0.9
        if k >= 1:
            self.pal_from = None
            return self.pal
        return lerp_palette(self.pal_from, self.pal, ease_out(k))

    def appear(self):
        return clamp((time.monotonic() - self.born) / 0.45)

    def kick(self):
        if not self.anim.isActive() and not self.covered:
            self.last_frame = time.monotonic()
            self.anim.start()

    def set_covered(self, covered):
        """Pause drawing while a maximized or full-screen window hides this one completely (games, videos)."""
        if covered == self.covered:
            return
        self.covered = covered
        if covered:
            self.anim.stop()
        else:
            self.kick()
            self.update()

    def on_anim(self):
        if self.covered:
            self.anim.stop()
            return
        now = time.monotonic()
        dt = min(0.1, now - self.last_frame)
        self.last_frame = now
        busy = self.step(dt)
        self.update()
        if not (busy or self.pal_from is not None or self.appear() < 1):
            self.anim.stop()

    def step(self, dt):
        """Advance animations by dt seconds; return True while something is still moving."""
        return False

    def reload(self):
        return True

    def shutdown(self):
        pass


class VisualizerWindow(DesktopWindow):
    """Click-through desktop window that draws cava's output."""

    def __init__(self, vid):
        super().__init__(vid, click_through=True)
        self.setWindowTitle(f"themeforge-vis-{vid}")
        self.vals = []
        self.peaks = []
        self.sim = ParticleSim()
        self.last_audio = time.monotonic()
        self.painted_blank = False
        self.v = None
        self.feed = make_audio_feed(vid, self)
        self.feed.frame.connect(self.on_frame)
        if not self.check_reload():
            raise SystemExit(f"No visualizer with id {vid}")
        self.poll.start()

    def reload(self):
        v = next((normalize_vis(x) for x in self.settings.get("visualizers", []) if x.get("id") == self.item_id),
                 None)
        if v is None:
            return False
        self.v = v
        self.feed.configure(vis_bar_count(v), v["framerate"], v["smoothing"], v["stereo"], audio_source(v))
        panel = wrapped_panel(v, self.settings.get("panels"))
        scr = screen_for(panel["screen"] if panel else v["screen"])
        self.setGeometry(vis_geometry(v, QRectF(scr.availableGeometry()), self.settings.get("panels")).toRect())
        return True

    def on_frame(self, vals):
        now = time.monotonic()
        dt = min(0.2, now - self.last_audio)
        self.last_audio = now
        self.vals = vals
        self.peaks = update_peaks(self.peaks, vals, dt)
        if self.v and self.v["style"] == "particles":
            self.sim.update(vals, dt, self.width(), self.height())
        if self.covered:
            return                     # hidden behind a full-screen app: nobody can see it
        if self.blank_frame():
            if self.painted_blank:
                return                 # silence: the last frame painted is already this one
            self.painted_blank = True
        else:
            self.painted_blank = False
        self.update()

    def blank_frame(self):
        """Nothing to draw and nothing moving on its own (spin, flowing colors, fading in)?"""
        if not self.v or self.v.get("spin") or self.v.get("flow") or self.appear() < 1:
            return False
        if self.sim.parts or max(self.vals, default=0) > 0.002:
            return False
        return not self.peaks or max(p for p, _ in self.peaks) <= 0.002

    def paintEvent(self, e):
        if not self.v or not self.vals:
            return
        qp = QPainter(self)
        qp.setOpacity(ease_out(self.appear()))
        paint_visualizer(qp, QRectF(self.rect()), self.vals, self.v, self.shown_palette(),
                         self.peaks if self.v.get("peaks") else None, time.monotonic() - self.born, self.sim)
        qp.end()

    def shutdown(self):
        self.feed.stop()


def update_peaks(peaks, vals, dt, hold=0.35, fall=0.9):
    """Falling peak caps: [(value, seconds held)] per bar."""
    if len(peaks) != len(vals):
        peaks = [(v, 0.0) for v in vals]
    out = []
    for (pk, held), v in zip(peaks, vals):
        if v >= pk:
            out.append((v, 0.0))
        elif held < hold:
            out.append((pk, held + dt))
        else:
            out.append((max(v, pk - fall * dt), held + dt))
    return out


# ── snapping while moving a panel ──────────────────────────────────

SNAP_DIST = 10        # px: how close an edge has to come before it snaps
SNAP_GAP = 16         # px: the even gap left between panels placed side by side


def snap_move(r, others, screen, dist=SNAP_DIST, gap=SNAP_GAP):
    """How far to nudge a panel being dragged (rect r) so it lines up with the other panels and the screen.
    Returns (dx, dy, guides); each guide is ("v", x, y1, y2) or ("h", y, x1, x2), for the moved rect."""
    best = {"x": None, "y": None}

    def consider(axis, d, line, ref, kind):
        cur = best[axis]
        if abs(d) <= dist and (cur is None or abs(d) < cur[0] - 1e-6):
            best[axis] = (abs(d), d, line, ref, kind)

    def lines_x(q):
        return q.left(), q.center().x(), q.right()

    def lines_y(q):
        return q.top(), q.center().y(), q.bottom()
    for mine, target in zip(lines_x(r), lines_x(screen)):
        consider("x", target - mine, target, screen, "screen")
    for mine, target in zip(lines_y(r), lines_y(screen)):
        consider("y", target - mine, target, screen, "screen")
    for o in others:
        for mine, target in zip(lines_x(r), lines_x(o)):          # line up left, centre or right edges
            consider("x", target - mine, target, o, "align")
        for mine, target in zip(lines_y(r), lines_y(o)):
            consider("y", target - mine, target, o, "align")
        near_y = r.top() < o.bottom() + 3 * gap and o.top() < r.bottom() + 3 * gap
        near_x = r.left() < o.right() + 3 * gap and o.left() < r.right() + 3 * gap
        if near_y:                                                 # side by side, with an even gap or touching
            for g in (gap, 0):
                consider("x", o.right() + g - r.left(), o.right() + g / 2, o, "beside")
                consider("x", o.left() - g - r.right(), o.left() - g / 2, o, "beside")
        if near_x:
            for g in (gap, 0):
                consider("y", o.bottom() + g - r.top(), o.bottom() + g / 2, o, "beside")
                consider("y", o.top() - g - r.bottom(), o.top() - g / 2, o, "beside")
    dx = best["x"][1] if best["x"] else 0.0
    dy = best["y"][1] if best["y"] else 0.0
    moved = r.translated(dx, dy)
    guides = []
    if best["x"]:
        _, _, x, ref, kind = best["x"]
        if kind == "screen":
            guides.append(("v", x, ref.top(), ref.bottom()))
        else:
            guides.append(("v", x, min(moved.top(), ref.top()), max(moved.bottom(), ref.bottom())))
    if best["y"]:
        _, _, y, ref, kind = best["y"]
        if kind == "screen":
            guides.append(("h", y, ref.left(), ref.right()))
        else:
            guides.append(("h", y, min(moved.left(), ref.left()), max(moved.right(), ref.right())))
    return dx, dy, guides


def other_panel_rects(skip_id, settings=None):
    """Screen rects of the other panels that are running right now."""
    s = settings or load_settings()
    running = {argv[argv.index("--panel") + 1] for _pid, argv in _process_argvs()
               if "--panel" in argv and argv.index("--panel") + 1 < len(argv)}
    out = []
    for x in s.get("panels", []):
        if x.get("id") == skip_id or x.get("id") not in running:
            continue
        x = normalize_panel(dict(x))
        try:
            out.append(panel_rect(x, QRectF(screen_for(x["screen"]).availableGeometry())))
        except Exception:
            continue
    return out


class SnapGuides(QWidget):
    """See-through, click-through overlay that draws the snap guide lines across the screen while a panel moves."""

    def __init__(self, color):
        super().__init__()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint
                            | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowTitle("themeforge-guides")
        self.color = QColor(color)
        self.guides = []

    def show_guides(self, guides, screen_geom):
        if self.geometry() != screen_geom:
            self.setGeometry(screen_geom)
        if guides != self.guides:
            self.guides = guides
            self.update()
        if not self.isVisible():
            self.show()

    def paintEvent(self, e):
        if not self.guides:
            return
        qp = QPainter(self)
        qp.setRenderHint(QPainter.Antialiasing)
        o = QPointF(self.geometry().topLeft())
        for kind, at, a, b in self.guides:
            if kind == "v":
                p1, p2 = QPointF(at, a) - o, QPointF(at, b) - o
            else:
                p1, p2 = QPointF(a, at) - o, QPointF(b, at) - o
            glow = QColor(self.color)
            glow.setAlphaF(0.25)
            qp.setPen(QPen(glow, 5, Qt.SolidLine, Qt.RoundCap))
            qp.drawLine(p1, p2)
            qp.setPen(QPen(self.color, 1.5, Qt.DashLine, Qt.RoundCap))
            qp.drawLine(p1, p2)
            qp.setPen(Qt.NoPen)
            qp.setBrush(self.color)
            for pt in (p1, p2):
                qp.drawEllipse(pt, 3, 3)
        qp.end()


class PanelWindow(DesktopWindow):
    """Clickable desktop panel (launcher, now playing, clock, system, weather, calendar, countdown, drives,
    network graph or notes)."""
    art_ready = Signal(str, object)
    lyrics_ready = Signal(str, object)
    stats_ready = Signal(object)
    weather_ready = Signal(object, object)

    def __init__(self, pid):
        super().__init__(pid, click_through=False)
        self.setWindowTitle(f"themeforge-panel-{pid}")
        self.setMouseTracking(True)
        self.panel = None
        self.items, self.icons = [], {}
        self.hover = None
        self.hover_amt, self.press, self.ripples = {}, {}, []
        self.np, self.np_at = None, 0.0
        self.art_url, self.art, self.art_prev, self.art_mix = None, None, None, 1.0
        self.title_key, self.title_since = None, 0.0
        self.vinyl = 0.0
        self.glow = 0.0
        self.stats, self.shown, self.stats_prev = {}, {}, None
        self.stats_stop = threading.Event()
        self.stats_thread = None
        self.weather, self.weather_error, self.weather_key = None, None, None
        self.fade, self.fade_target = 0.0, 0.0
        self.moving, self.drag_offset = False, None
        self.snap_others, self.snapped, self.guides = [], False, None
        self.month_offset, self.month_anim = 0, 0.0
        self.drives, self.drive_shown = [], {}
        self.net_hist, self.net_prev, self.net_t, self.net_max = [], None, 0.0, 0.0
        self.check_anim = {}
        self.lyrics, self.lyrics_key, self.lyric_hits = None, None, []
        self.notes_watch = QFileSystemWatcher(self)
        self.notes_watch.fileChanged.connect(lambda *_: self.notes_changed())
        self.notes_watch.directoryChanged.connect(lambda *_: self.notes_changed())
        self.data_timer = QTimer(self)
        self.data_timer.timeout.connect(self.sample_data)
        self.watcher = QFileSystemWatcher(self)
        self.watcher.directoryChanged.connect(lambda *_: self.load_items())
        self.feed = make_audio_feed(f"panel-{pid}", self)
        self.feed.frame.connect(self.on_frame)
        self.media = MediaSource(1.0, self)
        self.media.updated.connect(self.on_np)
        self.slow = QTimer(self)                 # once-a-second repaint when animations are off
        self.slow.setInterval(1000)
        self.slow.timeout.connect(self.update)
        self.weather_timer = QTimer(self)
        self.weather_timer.timeout.connect(self.fetch_weather)
        self.art_ready.connect(self.on_art)
        self.lyrics_ready.connect(self.on_lyrics)
        self.stats_ready.connect(self.on_stats)
        self.weather_ready.connect(self.on_weather)
        if not self.check_reload():
            raise SystemExit(f"No panel with id {pid}")
        self.poll.start()
        self.kick()

    # ── settings
    def reload(self):
        panel = next((normalize_panel(x) for x in self.settings.get("panels", []) if x.get("id") == self.item_id),
                     None)
        if panel is None:
            return False
        old = self.panel
        self.panel = panel
        kind = panel["kind"]
        if kind == "launcher" and (not old or old["folder"] != panel["folder"]):
            self.load_items()
        if kind in ("nowplaying", "lyrics") and not self.media.running():
            self.media.start()
        if kind == "system" and self.stats_thread is None:
            self.stats_thread = threading.Thread(target=self.stats_loop, daemon=True)
            self.stats_thread.start()
        if kind == "weather":
            key = (panel["location"], panel["weather_units"])
            self.weather_timer.setInterval(max(5, panel["refresh"]) * 60_000)
            if key != self.weather_key:
                self.weather_key = key
                self.weather = cached_weather(*key)
                self.weather_error = None
                self.fetch_weather()
                self.weather_timer.start()
        if kind in ("drives", "network"):
            self.data_timer.setInterval(10_000 if kind == "drives" else 1000)
            if not self.data_timer.isActive():
                self.data_timer.start()
                self.sample_data()
        if kind == "notes":
            path = notes_path(panel)
            for w in (self.notes_watch.files(), self.notes_watch.directories()):
                if w:
                    self.notes_watch.removePaths(w)
            if path.exists():
                self.notes_watch.addPath(str(path))
            if path.parent.is_dir():
                self.notes_watch.addPath(str(path.parent))
        if kind == "calendar":
            self.slow.setInterval(60_000)
            self.slow.start()
        elif kind in ("clock", "nowplaying", "lyrics", "weather", "countdown", "network") and not panel["animations"]:
            self.slow.setInterval(1000)
            self.slow.start()
        else:
            self.slow.stop()
        if panel["glow"] or (kind == "nowplaying" and panel["animations"]):
            self.feed.configure(12, 30, 70, False)
        else:
            self.feed.stop()
            self.feed.conf = None
            self.glow = 0.0
        self.place()
        self.kick()
        return True

    def place(self):
        scr = screen_for(self.panel["screen"])
        n = (len(self.drives) or 1) if self.panel["kind"] == "drives" else len(self.items)
        r = panel_rect(self.panel, QRectF(scr.availableGeometry()), n)
        m = GLOW_MARGIN
        self.setGeometry(r.adjusted(-m, -m, m, m).toRect())

    # ── animation
    def continuous(self):
        p = self.panel
        if not p or not p["animations"]:
            return False
        if p["shimmer"] or p.get("pulse") or p["kind"] in ("clock", "weather", "countdown", "network"):
            return True
        if p["kind"] in ("nowplaying", "lyrics"):
            return bool(self.np and self.np["status"] == "Playing")
        return False

    def step(self, dt):
        p = self.panel
        if not p:
            return False
        dt *= max(0.25, p.get("anim_speed", 100) / 100)
        busy = self.continuous()
        k = min(1.0, dt * 12)
        if self.fade != self.fade_target:                     # fade-on-hover
            self.fade += (self.fade_target - self.fade) * min(1.0, dt * 8)
            if abs(self.fade - self.fade_target) < 0.01:
                self.fade = self.fade_target
            busy = True
        if self.month_anim:                                   # calendar month slide
            d = dt * 4
            self.month_anim = 0.0 if abs(self.month_anim) <= d else self.month_anim - math.copysign(d,
                                                                                                    self.month_anim)
            busy = True
        for i in list(self.check_anim):                       # to-do tick pop
            self.check_anim[i] = min(1.0, self.check_anim[i] + dt / 0.35)
            if self.check_anim[i] >= 1.0:
                del self.check_anim[i]
            busy = True
        for d in self.drives:                                 # drive bars fill smoothly
            target = d["used"] / d["total"]
            cur = self.drive_shown.get(d["mount"], 0.0)
            nxt = cur + (target - cur) * min(1.0, dt * 3)
            self.drive_shown[d["mount"]] = target if abs(nxt - target) < 0.002 else nxt
            busy = busy or self.drive_shown[d["mount"]] != target
        if self.net_hist:                                     # graph scale eases to the new peak
            want = max(max(max(h) for h in self.net_hist) * 1.15, 1024.0)
            self.net_max += (want - self.net_max) * min(1.0, dt * 3)
        for i in list(self.hover_amt):                        # hover in/out
            target = 1.0 if self.hover == ("item", i) else 0.0
            self.hover_amt[i] += (target - self.hover_amt[i]) * k
            if abs(self.hover_amt[i] - target) < 0.01:
                self.hover_amt[i] = target
                if target == 0.0:
                    del self.hover_amt[i]
            else:
                busy = True
        for i in list(self.press):                            # click bounce
            self.press[i] = max(0.0, self.press[i] - dt * 3.5)
            if self.press[i] == 0.0:
                del self.press[i]
            busy = True
        self.ripples = [(x, y, age + dt) for x, y, age in self.ripples if age + dt < 0.55]
        busy = busy or bool(self.ripples)
        if self.art_mix < 1:                                  # album art crossfade
            self.art_mix = min(1.0, self.art_mix + dt / 0.6)
            busy = True
        if self.np and self.np["status"] == "Playing":       # record spin (~22 rpm looks calm)
            self.vinyl = (self.vinyl + dt * 130) % 360
        for m, (target, _) in self.stats.items():             # gauges glide to new values
            if m == "net":
                continue
            if isinstance(target, list):
                cur = self.shown.get(m) or [0.0] * len(target)
                if len(cur) != len(target):
                    cur = [0.0] * len(target)
                nxt = [c + (tg - c) * min(1.0, dt * 4) for c, tg in zip(cur, target)]
                done = all(abs(a - b) < 0.002 for a, b in zip(nxt, target))
                self.shown[m] = list(target) if done else nxt
                busy = busy or not done
                continue
            cur = self.shown.get(m, 0.0)
            nxt = cur + (target - cur) * min(1.0, dt * 4)
            self.shown[m] = target if abs(nxt - target) < 0.002 else nxt
            busy = busy or self.shown[m] != target
        return busy

    def state(self):
        return {"t": time.monotonic() - self.born, "appear": self.appear(), "items": self.items,
                "icons": self.icons, "hover": self.hover, "hover_amt": self.hover_amt, "press": self.press,
                "ripples": self.ripples, "np": self.live_np(), "art": self.art, "art_prev": self.art_prev,
                "art_mix": self.art_mix, "vinyl": self.vinyl, "title_since": self.title_since - self.born,
                "glow": self.glow, "now": time.time(), "stats": self.stats, "shown": self.shown,
                "weather": self.weather, "weather_error": self.weather_error, "fade": self.fade,
                "moving": self.moving, "month_offset": self.month_offset, "month_anim": self.month_anim,
                "drives": self.drives, "drive_shown": self.drive_shown, "net_hist": self.net_hist,
                "net_max": self.net_max, "net_phase": clamp(time.monotonic() - self.net_t),
                "check_anim": self.check_anim, "lyrics": self.lyrics, "lyric_hits": self.lyric_hits}

    # ── drives, network, notes
    def sample_data(self):
        kind = self.panel["kind"]
        if kind == "drives":
            before = len(self.drives)
            self.drives = drives_info(self.panel.get("mounts", ""))
            if len(self.drives) != before:
                self.place()
        elif kind == "network":
            try:
                rx, tx = _net_bytes()
            except OSError:
                return
            now = time.monotonic()
            if self.net_prev:
                dt = max(0.001, now - self.net_prev[0])
                self.net_hist.append((max(0, rx - self.net_prev[1]) / dt, max(0, tx - self.net_prev[2]) / dt))
                self.net_hist = self.net_hist[-(self.panel["graph_seconds"] + 2):]
                self.net_t = now
            self.net_prev = (now, rx, tx)
        self.kick()
        self.update()

    def notes_changed(self):
        path = notes_path(self.panel)
        if path.exists() and str(path) not in self.notes_watch.files():
            self.notes_watch.addPath(str(path))       # editors that save by replacing the file
        self.place()
        self.kick()
        self.update()

    # ── launcher
    def load_items(self):
        folder = Path(os.path.expanduser(self.panel["folder"]))
        if self.watcher.directories():
            self.watcher.removePaths(self.watcher.directories())
        if folder.is_dir():
            self.watcher.addPath(str(folder))
        self.items = launcher_items(self.panel["folder"])
        self.icons = {it["path"]: icon_for_item(it) for it in self.items}
        if self.panel:
            self.place()
        self.update()

    # ── now playing
    def on_np(self, np):
        was_playing = bool(self.np and self.np["status"] == "Playing")
        self.np = np
        self.np_at = time.monotonic()
        key = ((self.np or {}).get("title"), (self.np or {}).get("artist"))
        if key != self.title_key:
            self.title_key, self.title_since = key, time.monotonic()
        url = (self.np or {}).get("art") or ""
        if url != self.art_url:
            self.art_url = url
            if url:
                def work(u=url):
                    try:
                        path = fetch_art(u)
                    except Exception:
                        path = None
                    self.art_ready.emit(u, str(path) if path else "")
                threading.Thread(target=work, daemon=True).start()
            else:
                self.art_prev, self.art, self.art_mix = self.art, None, 0.0
        if self.panel and self.panel["kind"] == "lyrics":
            self.want_lyrics()
        if self.np and self.np["status"] == "Playing" and not was_playing:
            self.kick()
        self.update()

    def want_lyrics(self):
        np = self.np or {}
        if not np.get("title"):
            return
        key = f"{np['title']}\n{np.get('artist', '')}"
        if key == self.lyrics_key:
            return
        self.lyrics_key, self.lyrics = key, {"state": "loading", "lines": []}

        def work(k=key, n=dict(np)):
            try:
                res = fetch_lyrics(n["title"], n.get("artist", ""), n.get("album", ""), n.get("length"))
            except Exception as e:
                print(f"lyrics: {e}", file=sys.stderr)
                res = {"state": "error", "lines": []}
            self.lyrics_ready.emit(k, res)
        threading.Thread(target=work, daemon=True).start()

    def on_lyrics(self, key, res):
        if key != self.lyrics_key:
            return
        self.lyrics = res
        if res.get("state") == "error":
            def retry(k=key):
                if self.lyrics_key == k:
                    self.lyrics_key = None
                    self.want_lyrics()
            QTimer.singleShot(60_000, retry)
        self.kick()
        self.update()

    def on_art(self, url, path):
        if url == self.art_url:
            self.art_prev = self.art
            self.art = QPixmap(path) if path else None
            self.art_mix = 0.0 if self.panel["animations"] else 1.0
            self.kick()

    def live_np(self):
        if not self.np:
            return None
        np = dict(self.np)
        if np["status"] == "Playing" and np.get("position") is not None:
            np["position"] = np["position"] + (time.monotonic() - self.np_at)
            if np.get("length"):
                np["position"] = min(np["position"], np["length"])
        return np

    # ── audio (glow and the play-button pulse)
    def on_frame(self, vals):
        target = clamp(bass_level(vals) * 1.4)
        self.glow = self.glow * 0.6 + target * 0.4
        if self.panel and self.panel["glow"] and not self.anim.isActive():
            self.update()

    # ── system
    def stats_loop(self):
        prev = None
        while not self.stats_stop.is_set():
            try:
                units = self.panel["units"] if self.panel else "c"
                data, prev = collect_stats(prev, units)
                self.stats_ready.emit(data)
            except Exception as e:
                print(f"system panel: {e}", file=sys.stderr)
            self.stats_stop.wait(1.5)

    def on_stats(self, data):
        self.stats = data
        if not self.panel["animations"]:
            self.shown = {m: v[0] for m, v in data.items() if m != "net"}
        self.kick()

    # ── weather
    def fetch_weather(self):
        loc, units = self.weather_key or ("", "us")

        def work():
            try:
                self.weather_ready.emit(fetch_weather(loc, units), None)
            except Exception as e:
                self.weather_ready.emit(None, str(e))
        threading.Thread(target=work, daemon=True).start()

    def on_weather(self, w, err):
        if w:
            self.weather, self.weather_error = w, None
            self.place()
        else:
            self.weather_error = err
        self.update()

    # ── drawing / input
    def paintEvent(self, e):
        if not self.panel:
            return
        qp = QPainter(self)
        paint_panel(qp, QPointF(GLOW_MARGIN, GLOW_MARGIN), self.panel, self.shown_palette(), self.state())
        qp.end()

    def hit(self, pos):
        pt = QPointF(pos.x() - GLOW_MARGIN, pos.y() - GLOW_MARGIN)
        h = panel_hit(self.panel, len(self.items), pt)
        if h is None and self.panel["kind"] == "lyrics":
            for r, ts in self.lyric_hits:
                if r.contains(pt):
                    return ("lyric", ts)
        return h

    def enterEvent(self, e):
        if self.panel and self.panel.get("hover_fade") and not self.moving:
            self.fade_target = 1.0
            self.kick()

    def mouseMoveEvent(self, e):
        if self.moving:
            if self.drag_offset is not None:
                self.drag_to(e.globalPosition())
            return
        h = self.hit(e.position())
        if h != self.hover:
            self.hover = h
            self.setCursor(Qt.PointingHandCursor if h else Qt.ArrowCursor)
            if h and h[0] == "item":
                self.setToolTip(self.items[h[1]]["name"])
                self.hover_amt.setdefault(h[1], 0.0)
            elif h and h[0] == "forecast":
                self.setToolTip("Open the full forecast")
            elif h and h[0] == "lyric":
                self.setToolTip(f"Jump to {fmt_time(h[1])}")
            else:
                self.setToolTip("")
            self.kick()
            self.update()

    def leaveEvent(self, e):
        self.hover = None
        self.fade_target = 0.0
        self.kick()
        self.update()

    def start_move(self):
        self.moving = True
        self.fade = self.fade_target = 0.0
        self.setCursor(Qt.SizeAllCursor)
        try:
            self.snap_others = other_panel_rects(self.item_id)
        except Exception as err:
            print(f"snapping: {err}", file=sys.stderr)
            self.snap_others = []
        self.update()

    def drag_to(self, global_pos):
        """Follow the mouse, snapping into line with other panels and the screen (hold Shift to place freely)."""
        top_left = global_pos - self.drag_offset
        m = GLOW_MARGIN
        body = QRectF(top_left.x() + m, top_left.y() + m, self.width() - 2 * m, self.height() - 2 * m)
        scr = QGuiApplication.screenAt(global_pos.toPoint()) or self.screen()
        guides = []
        if not (QApplication.keyboardModifiers() & Qt.ShiftModifier):
            dx, dy, guides = snap_move(body, self.snap_others, QRectF(scr.availableGeometry()))
            top_left += QPointF(dx, dy)
        self.snapped = bool(guides)
        self.move(top_left.toPoint())
        if guides:
            if self.guides is None:
                self.guides = SnapGuides(self.shown_palette()["accent"])
            self.guides.show_guides(guides, scr.geometry())
        elif self.guides is not None:
            self.guides.hide()

    def end_move(self):
        self.drag_offset = None
        self.moving = False
        self.setCursor(Qt.ArrowCursor)
        if self.guides is not None:
            self.guides.close()
            self.guides = None
        self.save_position()
        self.snapped = False
        self.update()

    def mouseReleaseEvent(self, e):
        if self.moving and self.drag_offset is not None:
            self.end_move()

    def save_position(self):
        """Turn where the window was dropped into offsets for its alignment, snapped to 4 px."""
        g = QRectF(screen_for(self.panel["screen"]).availableGeometry())
        m = GLOW_MARGIN
        r = QRectF(self.geometry()).adjusted(m, m, -m, -m)
        vert, horiz = self.panel["alignment"].split("_")
        gx = {"left": r.left() - g.left(), "middle": r.left() - (g.left() + (g.width() - r.width()) / 2),
              "right": g.right() + 1 - r.right() - 1}[horiz]
        gy = {"top": r.top() - g.top(), "middle": r.top() - (g.top() + (g.height() - r.height()) / 2),
              "bottom": g.bottom() + 1 - r.bottom() - 1}[vert]
        step = 1 if self.snapped else 4          # keep snapped panels exactly in line; otherwise a 4 px grid
        s = load_settings()
        for x in s["panels"]:
            if x["id"] == self.item_id:
                x["gap_x"], x["gap_y"] = int(round(gx / step) * step), int(round(gy / step) * step)
        save_settings(s)

    def mousePressEvent(self, e):
        if e.button() == Qt.RightButton:
            self.context_menu(e.globalPosition().toPoint())
            return
        if e.button() != Qt.LeftButton:
            return
        if self.moving:
            self.drag_offset = e.globalPosition() - QPointF(self.pos())
            return
        h = self.hit(e.position())
        if not h:
            return
        kind, arg = h
        if kind == "item":
            self.press[arg] = 1.0
            pos = e.position()
            self.ripples.append((pos.x() - GLOW_MARGIN, pos.y() - GLOW_MARGIN, 0.0))
            self.kick()
            launch_item(self.items[arg])
        elif kind in ("prev", "play", "next"):
            self.media.command(kind)
        elif kind == "seek" and self.np and self.np.get("length"):
            self.media.command("seek", arg * self.np["length"])
        elif kind == "lyric":
            self.media.command("seek", max(0.0, arg - self.panel["lyrics_offset"] / 1000 + 0.05))
        elif kind == "forecast":
            QDesktopServices.openUrl(QUrl(weather_url(self.panel["location"], fmt=False)))
        elif kind == "month":
            self.month_offset = 0 if arg == 0 else self.month_offset + arg
            self.month_anim = float(arg) if arg else 0.6
            self.kick()
        elif kind == "check":
            try:
                if toggle_note(self.panel, arg):
                    self.check_anim[arg] = 0.0
                    self.notes_changed()
            except OSError as err:
                print(f"notes: {err}", file=sys.stderr)

    def refetch_lyrics(self):
        np = self.np or {}
        if np.get("title"):
            try:
                lyrics_cache_file(*clean_track(np["title"], np.get("artist", ""))).unlink()
            except OSError:
                pass
        self.lyrics_key = None
        self.want_lyrics()

    def context_menu(self, pos):
        m = QMenu(self)
        if self.panel["kind"] == "launcher":
            folder = Path(os.path.expanduser(self.panel["folder"]))
            m.addAction("Open games folder").triggered.connect(
                lambda: (folder.mkdir(parents=True, exist_ok=True),
                         QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))))
            m.addAction("Refresh").triggered.connect(self.load_items)
        if self.panel["kind"] == "weather":
            m.addAction("Refresh weather").triggered.connect(self.fetch_weather)
        if self.panel["kind"] == "notes":
            m.addAction("Edit notes").triggered.connect(
                lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(ensure_notes_file(self.panel)))))
        if self.panel["kind"] == "calendar":
            m.addAction("Back to this month").triggered.connect(
                lambda: (setattr(self, "month_offset", 0), self.update()))
        if self.panel["kind"] == "drives":
            m.addAction("Refresh").triggered.connect(self.sample_data)
        if self.panel["kind"] == "lyrics":
            m.addAction("Search for the lyrics again").triggered.connect(self.refetch_lyrics)
        m.addAction("Move this panel").triggered.connect(self.start_move)
        m.addAction("Edit in WetPaint").triggered.connect(
            lambda: subprocess.Popen(self_command(), **QUIET))
        m.addSeparator()
        m.addAction("Close this panel").triggered.connect(QApplication.quit)
        m.exec(pos)

    def shutdown(self):
        self.stats_stop.set()
        self.feed.stop()
        self.media.stop()


def icon_for_item(it):
    ic = QIcon()
    name = it.get("icon") or ""
    if os.path.isabs(name) and Path(name).exists():
        ic = QIcon(name)
        if ic.isNull() or not ic.availableSizes():
            ic = QFileIconProvider().icon(QFileInfo(name))       # an .exe named as the icon
    elif name:
        ic = QIcon.fromTheme(name)
    if ic.isNull() and it["type"] != "desktop":
        ic = QFileIconProvider().icon(QFileInfo(it["path"]))
    return ic          # a null icon makes the panel draw a lettered tile in the accent color


def run_desktop_window(cls, item_id, flag):
    if tf_pids(flag, item_id):
        return          # already running
    app = QApplication(sys.argv[:1])
    app.setApplicationName("ThemeForge")
    app.setQuitOnLastWindowClosed(False)
    win = cls(item_id)
    app.aboutToQuit.connect(win.shutdown)
    signal.signal(signal.SIGTERM, lambda *_: app.quit())
    signal.signal(signal.SIGINT, lambda *_: app.quit())
    tick = QTimer()         # lets Python handle signals while Qt's loop runs
    tick.start(300)
    tick.timeout.connect(lambda: None)
    win.show()
    app.exec()


# ════════════════════════════════════════════════════════════════════
#  Auto-updater (GitHub releases)
# ════════════════════════════════════════════════════════════════════

def parse_version(v):
    nums = [int(x) for x in re.findall(r"\d+", str(v))[:3]]
    return tuple(nums + [0] * (3 - len(nums)))


def is_git_checkout():
    return (SCRIPT.parent / ".git").exists()


def is_system_install():
    """Installed by dnf/rpm (e.g. from COPR) - the package manager does the updating."""
    return str(SCRIPT).startswith(("/usr/", "/opt/"))


def is_windows_installed():
    """The Windows build installed by ThemeForge-Setup.exe (it leaves an uninstaller next to the exe)."""
    return IS_WINDOWS and IS_FROZEN and any(SCRIPT.parent.glob("unins*.exe"))


def is_portable():
    """The Windows portable zip: a frozen build without an installer, so it can't update itself."""
    return IS_WINDOWS and IS_FROZEN and not is_windows_installed()


def manual_update_hint():
    """How to update when the built-in updater can't (None when it can)."""
    if is_system_install():
        return "Update it with <code>sudo dnf upgrade themeforge</code>."
    if is_portable():
        return "Download <b>ThemeForge-Windows.zip</b> from the release page and unzip it over this copy."
    return None


RESUME_FILE = CFG_DIR / "resume-after-update.json"


COMMUNITY_INDEX_URL = f"https://raw.githubusercontent.com/{GITHUB_REPO}/main/themes/index.json"


def fetch_community_themes():
    data = json.loads(_http_get(COMMUNITY_INDEX_URL))
    out = []
    for t in data.get("themes", []):
        p = t.get("palette", {})
        if valid_palette(p):
            p["name"] = t.get("name") or p.get("name") or "Community theme"
            out.append({"name": p["name"], "author": t.get("author", ""),
                        "description": t.get("description", ""), "palette": p})
    return out


def _http_get(url, timeout=15, limit=8 * 1024 * 1024):
    req = urllib.request.Request(url, headers={"User-Agent": f"ThemeForge/{VERSION}",
                                               "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise RuntimeError("download is unexpectedly large")
    return data


def fetch_latest_release():
    try:
        data = json.loads(_http_get(f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise RuntimeError(f"no releases published yet on github.com/{GITHUB_REPO}") from None
        if e.code == 403:
            raise RuntimeError("GitHub rate limit reached - try again in an hour") from None
        raise RuntimeError(f"GitHub answered {e.code}") from None
    except urllib.error.URLError as e:
        raise RuntimeError(f"couldn't reach GitHub ({e.reason})") from None
    tag = data["tag_name"]
    assets = {a["name"]: a["browser_download_url"] for a in data.get("assets", [])}
    return {"version": tag.lstrip("vV"), "tag": tag, "notes": data.get("body") or "",
            "url": data.get("html_url") or f"https://github.com/{GITHUB_REPO}/releases",
            "script": assets.get("themeforge.py")
            or f"https://raw.githubusercontent.com/{GITHUB_REPO}/{tag}/themeforge.py",
            "sha256": assets.get("themeforge.py.sha256"),
            "setup": assets.get("ThemeForge-Setup.exe") or assets.get("WetPaint-Setup.exe"),
            "setup_sha256": assets.get("ThemeForge-Setup.exe.sha256") or assets.get("WetPaint-Setup.exe.sha256")}


def check_for_update():
    """Newest release if it's newer than this copy, else None."""
    rel = fetch_latest_release()
    return rel if parse_version(rel["version"]) > parse_version(VERSION) else None


def download_windows_installer(rel):
    """Fetch and verify ThemeForge-Setup.exe for the release; returns its path."""
    if not rel.get("setup") or not rel.get("setup_sha256"):
        raise RuntimeError("this release has no Windows installer")
    data = _http_get(rel["setup"], timeout=120, limit=400 * 1024 * 1024)
    expected = _http_get(rel["setup_sha256"]).decode().split()[0].lower()
    if hashlib.sha256(data).hexdigest() != expected:
        raise RuntimeError("the download didn't match its published checksum, so it wasn't installed")
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = CACHE_DIR / f"ThemeForge-Setup-{rel['version']}.exe"
    tmp = path.with_suffix(".part")
    tmp.write_bytes(data)
    tmp.replace(path)
    return path


def run_windows_installer(path, s):
    """Close every WetPaint window (the installer has to replace the .exe they run from), remember what
    was running so the new version brings it back, and start the installer quietly. It reopens WetPaint."""
    running = {"visualizers": [v["id"] for v in s.get("visualizers", []) if vis_pids(v["id"])],
               "panels": [x["id"] for x in s.get("panels", []) if panel_pids(x["id"])],
               "service": bool(tf_pids("--service"))}
    RESUME_FILE.write_text(json.dumps(running), encoding="utf-8")
    for flag in ("--visualizer", "--panel", "--service"):
        stop_tf_process(flag)
    subprocess.Popen([str(path), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS"],
                     close_fds=True)


def resume_after_update():
    """Restart what was running before the Windows installer closed it."""
    try:
        running = json.loads(RESUME_FILE.read_text(encoding="utf-8"))
        RESUME_FILE.unlink()
    except (OSError, ValueError):
        return
    s = load_settings()
    for v in s.get("visualizers", []):
        if v["id"] in running.get("visualizers", []):
            start_visualizer(v)
    for x in s.get("panels", []):
        if x["id"] in running.get("panels", []):
            start_panel(x)
    if running.get("service"):
        ensure_service()


def install_update(rel):
    if is_windows_installed():
        rel["installer"] = str(download_windows_installer(rel))
        return rel["version"]
    if is_portable():
        raise RuntimeError("this is the portable copy - download ThemeForge-Windows.zip from the release page")
    if is_git_checkout():
        raise RuntimeError("this copy is a git checkout - update it with `git pull` instead")
    if is_system_install():
        raise RuntimeError("WetPaint was installed with dnf - update it with `sudo dnf upgrade themeforge`")
    data = _http_get(rel["script"])
    if rel.get("sha256"):
        expected = _http_get(rel["sha256"]).decode().split()[0].lower()
        if hashlib.sha256(data).hexdigest() != expected:
            raise RuntimeError("the download didn't match its published checksum, so it wasn't installed")
    src = data.decode("utf-8")
    compile(src, "themeforge.py", "exec")           # refuse anything that isn't valid Python
    m = re.search(r'^VERSION\s*=\s*"([^"]+)"', src, re.M)
    if not m or parse_version(m.group(1)) != parse_version(rel["version"]):
        raise RuntimeError("the downloaded file's version doesn't match the release")
    if not os.access(SCRIPT.parent, os.W_OK) or not os.access(SCRIPT, os.W_OK):
        raise RuntimeError(f"no permission to replace {SCRIPT}")
    shutil.copy2(SCRIPT, SCRIPT.with_name(SCRIPT.name + ".bak"))
    tmp = SCRIPT.with_name(f".{SCRIPT.name}.new")
    tmp.write_bytes(data)
    os.chmod(tmp, SCRIPT.stat().st_mode)
    os.replace(tmp, SCRIPT)
    return rel["version"]


# ════════════════════════════════════════════════════════════════════
#  Targets (things that get themed)
# ════════════════════════════════════════════════════════════════════

def apply_kitty(p, s, log):
    d = HOME / ".config" / "kitty"
    d.mkdir(parents=True, exist_ok=True)
    a, sel_fg = p["ansi"], best_text(p["accent"], p)
    lines = ["# Generated by ThemeForge - rewritten every time you apply", f"# Palette: {p.get('name', 'custom')}", "",
             f"background {p['background']}", f"foreground {p['foreground']}",
             f"selection_background {p['accent']}", f"selection_foreground {sel_fg}",
             f"cursor {p['accent']}", f"cursor_text_color {p['background']}", f"url_color {p['accent2']}",
             f"active_border_color {p['accent']}", f"inactive_border_color {p['surface']}",
             f"bell_border_color {a[3]}",
             f"active_tab_background {p['accent']}", f"active_tab_foreground {sel_fg}",
             f"inactive_tab_background {p['surface']}", f"inactive_tab_foreground {p['muted']}",
             f"tab_bar_background {p['background']}", ""]
    lines += [f"color{i} {c}" for i, c in enumerate(a)]
    (d / "themeforge.conf").write_text("\n".join(lines) + "\n", encoding="utf-8")

    conf = d / "kitty.conf"
    backup(conf)
    text = conf.read_text(encoding="utf-8", errors="replace") if conf.exists() else ""
    marker = "# ThemeForge palette (keep this last so it wins)"
    kept = [ln for ln in text.splitlines() if ln.strip() not in ("include themeforge.conf", marker)]
    while kept and not kept[-1].strip():
        kept.pop()
    kept += ["", marker, "include themeforge.conf"]
    conf.write_text("\n".join(kept) + "\n", encoding="utf-8")
    n = signal_procs("kitty", signal.SIGUSR1)
    log(f"✓ kitty - palette written, {n} open window(s) reloaded")


def apply_cava(p, s, log):
    path = HOME / ".config" / "cava" / "config"
    backup(path)
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines() if path.exists() else []
    out, skip = [], False
    for line in lines:
        st = line.strip()
        if st.startswith("[") and "]" in st:
            skip = st.lower().startswith("[color]")
            if skip:
                continue
        if not skip:
            out.append(line)
    while out and not out[-1].strip():
        out.pop()
    g = p["gradient"][:8] or [p["accent"]]
    sec = ["", "[color]", "; Generated by ThemeForge", "background = 'default'", f"foreground = '{g[0]}'"]
    if len(g) > 1:
        sec += ["gradient = 1", f"gradient_count = {len(g)}"]
        sec += [f"gradient_color_{i + 1} = '{c}'" for i, c in enumerate(g)]
    else:
        sec.append("gradient = 0")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(out + sec) + "\n", encoding="utf-8")
    n = signal_procs("cava", signal.SIGUSR1)
    log(f"✓ cava - {len(g)}-color gradient written, {n} running instance(s) reloaded")


_KDE_EFFECTS = """[ColorEffects:Disabled]
Color=56,56,56
ColorAmount=0
ColorEffect=0
ContrastAmount=0.65
ContrastEffect=1
IntensityAmount=0.1
IntensityEffect=2

[ColorEffects:Inactive]
ChangeSelectionColor=true
Color=112,111,110
ColorAmount=0.025
ColorEffect=2
ContrastAmount=0.1
ContrastEffect=2
Enable=false
IntensityAmount=0
IntensityEffect=0
"""


def kde_colors(p, scheme):
    bg, sf, fg, mu, ac, ac2 = (p[k] for k in ("background", "surface", "foreground", "muted", "accent", "accent2"))
    an = p["ansi"]
    red, green, yellow, magenta = an[1], an[2], an[3], an[5]
    dark = is_dark(bg)
    sel_fg = best_text(ac, p)

    def c(h):
        return "%d,%d,%d" % hex_to_rgb(h)

    def sec(header, back, fore=fg, inactive=mu, active=ac):
        return "\n".join([
            f"[{header}]", f"BackgroundAlternate={c(mix(back, fore, 0.04))}", f"BackgroundNormal={c(back)}",
            f"DecorationFocus={c(ac)}", f"DecorationHover={c(ac)}", f"ForegroundActive={c(active)}",
            f"ForegroundInactive={c(inactive)}", f"ForegroundLink={c(ac2)}", f"ForegroundNegative={c(red)}",
            f"ForegroundNeutral={c(yellow)}", f"ForegroundNormal={c(fore)}", f"ForegroundPositive={c(green)}",
            f"ForegroundVisited={c(magenta)}", ""])

    header = mix(bg, sf, 0.5)
    parts = [
        _KDE_EFFECTS,
        sec("Colors:Button", sf),
        sec("Colors:Complementary", mix(bg, "#000000", 0.25)) if dark
        else sec("Colors:Complementary", fg, fore=bg, inactive=mix(bg, fg, 0.4)),
        sec("Colors:Header", header),
        sec("Colors:Header][Inactive", bg),
        sec("Colors:Selection", ac, fore=sel_fg, inactive=sel_fg, active=sel_fg),
        sec("Colors:Tooltip", sf),
        sec("Colors:View", kde_view_color(p)),
        sec("Colors:Window", bg),
        f"[General]\nColorScheme={scheme}\nName=ThemeForge ({p.get('name', 'custom')})\nshadeSortColumn=true\n",
        "[KDE]\ncontrast=4\n",
        f"[WM]\nactiveBackground={c(header)}\nactiveBlend={c(fg)}\nactiveForeground={c(fg)}\n"
        f"inactiveBackground={c(bg)}\ninactiveBlend={c(mu)}\ninactiveForeground={c(mu)}\n",
    ]
    return "\n".join(parts)


KDEGLOBALS = HOME / ".config" / "kdeglobals"


def apply_kde(p, s, log):
    current = ini_get(KDEGLOBALS, "General", "ColorScheme")
    if current and not current.startswith("ThemeForge") and not s.get("kde_original_scheme"):
        s["kde_original_scheme"] = current
    # Plasma ignores re-applying the scheme that's already active, so alternate between two names
    name = "ThemeForgeB" if current == "ThemeForgeA" else "ThemeForgeA"
    d = HOME / ".local" / "share" / "color-schemes"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{name}.colors").write_text(kde_colors(p, name), encoding="utf-8")
    ok = run_cmd(["plasma-apply-colorscheme", name], log)
    log(("✓" if ok else "✗") + " KDE Plasma - color scheme " + ("applied" if ok else "written but not applied"))
    if ok and s.get("kde_accent", True):
        if "kde_original_accent" not in s:
            s["kde_original_accent"] = ini_get(KDEGLOBALS, "General", "AccentColor") or ""
        if run_cmd(["plasma-apply-colorscheme", "--accent-color", p["accent"]], lambda *_: None):
            log(f"   accent color set to {p['accent']}")
        else:
            log("   ! couldn't set the accent color (System Settings → Colors → Accent)")


def konsole_scheme(p):
    bg, fg, an = p["background"], p["foreground"], p["ansi"]
    out = []

    def block(name, col):
        out.extend([f"[{name}]", "Color=%d,%d,%d" % hex_to_rgb(col), ""])

    block("Background", bg)
    block("BackgroundFaint", bg)
    block("BackgroundIntense", p["surface"])
    for i in range(8):
        block(f"Color{i}", an[i])
        block(f"Color{i}Faint", mix(an[i], bg, 0.35))
        block(f"Color{i}Intense", an[i + 8])
    block("Foreground", fg)
    block("ForegroundFaint", p["muted"])
    block("ForegroundIntense", fg)
    out += ["[General]", "Blur=false", "ColorRandomization=false", "Description=ThemeForge",
            "Opacity=1", "Wallpaper=", ""]
    return "\n".join(out)


def apply_konsole(p, s, log):
    d = HOME / ".local" / "share" / "konsole"
    d.mkdir(parents=True, exist_ok=True)
    (d / "ThemeForge.colorscheme").write_text(konsole_scheme(p), encoding="utf-8")
    rc = HOME / ".config" / "konsolerc"
    prof = ini_get(rc, "Desktop Entry", "DefaultProfile")
    if prof and (d / prof).exists():
        backup(d / prof)
        ini_set(d / prof, "Appearance", "ColorScheme", "ThemeForge")
    else:
        pf = d / "ThemeForge.profile"
        if not pf.exists():
            pf.write_text("[Appearance]\nColorScheme=ThemeForge\n\n[General]\nName=ThemeForge\nParent=FALLBACK/\n", encoding="utf-8")
        backup(rc)
        ini_set(rc, "Desktop Entry", "DefaultProfile", "ThemeForge.profile")
        prof = "ThemeForge.profile"
    log(f"✓ Konsole - scheme set on profile “{prof}” (new windows pick it up)")


def apply_widgets(p, s, log):
    procs = conky_procs()
    running = 0
    for w in s["widgets"]:
        path = write_widget(w, p)
        running += bool(conky_pids(path, procs))
    log(f"✓ Widgets - {len(s['widgets'])} regenerated, {running} running one(s) update live")


def apply_live(p, s, log):
    # running visualizers and panels watch this file and switch colors within a second
    write_live_palette(p)
    n = sum(bool(vis_pids(v["id"])) for v in s.get("visualizers", []))
    n += sum(bool(panel_pids(x["id"])) for x in s.get("panels", []))
    log(f"✓ Visualizers & panels - new colors handed to {n} running window(s)")


CONKY_KEYMAP = [("default_color", "foreground"), ("own_window_colour", "background"),
                ("color0", "foreground"), ("color1", "accent"), ("color2", "accent2"), ("color3", "muted"),
                ("color4", "red"), ("color5", "green"), ("color6", "yellow"), ("color7", "surface"),
                ("color8", "blue"), ("color9", "magenta")]


def recolor_conky(path, p):
    text = path.read_text(encoding="utf-8", errors="replace")
    total = 0
    for key, role in CONKY_KEYMAP:
        hexv = role_color(p, role).lstrip("#")
        pat = re.compile(r"^(\s*%s)(\s*=\s*|\s+)(['\"]?)#?[0-9A-Fa-f]{6}(['\"]?)" % key, re.M)
        text, n = pat.subn(lambda m: f"{m.group(1)}{m.group(2)}{m.group(3)}{hexv}{m.group(4)}", text)
        total += n
    if total:
        backup(path)
        path.write_text(text, encoding="utf-8")
    return total


def apply_external_conky(p, s, log):
    done = 0
    for e in s.get("external_conky", []):
        if not e.get("recolor"):
            continue
        path = Path(e["path"])
        if not path.exists():
            log(f"   ! {path} is missing")
            continue
        n = recolor_conky(path, p)
        log(f"   {path.name}: {n} color setting(s) updated" if n else
            f"   {path.name}: no color0-9 / default_color hex values found to replace")
        done += 1
    log(f"✓ Other conky configs - {done} recolored" if done else
        "- Other conky configs - none have “Recolor on Apply” turned on (Widgets tab)")


def apply_wallpaper(p, s, log):
    wp = s.get("wallpaper")
    if not wp or not Path(wp).exists():
        log("- Wallpaper - no image picked on the Colors tab")
        return
    if IS_WINDOWS:
        import ctypes
        ok = bool(ctypes.windll.user32.SystemParametersInfoW(20, 0, str(Path(wp).resolve()), 3))
    else:
        ok = run_cmd(["plasma-apply-wallpaperimage", wp], log)
    log(("✓" if ok else "✗") + f" Wallpaper - {Path(wp).name}")


# ── icons ──────────────────────────────────────────────────────────

ICON_DIRS = [HOME / ".local" / "share" / "icons", HOME / ".icons", Path("/usr/share/icons")]
PAPIRUS_COLORS = {
    "black": "#4f4f4f", "blue": "#5294e2", "bluegrey": "#607d8b", "brown": "#ae8e6c", "carmine": "#a30002",
    "cyan": "#00bcd4", "darkcyan": "#45abb7", "deeporange": "#eb6637", "green": "#87b158", "grey": "#8e8e8e",
    "indigo": "#5c6bc0", "magenta": "#ca71df", "nordic": "#81a1c1", "orange": "#ee923a", "palebrown": "#d1bfae",
    "paleorange": "#eeca8f", "pink": "#f06292", "red": "#e25252", "teal": "#16a085", "violet": "#7e57c2",
    "white": "#e4e4e4", "yellow": "#f9bd30"}


def installed_icon_themes():
    """{name: directory} of icon themes that contain actual icons (not cursor-only)."""
    found = {}
    for base in ICON_DIRS:
        if not base.is_dir():
            continue
        for d in sorted(base.iterdir()):
            idx = d / "index.theme"
            if d.name in found or not idx.is_file():
                continue
            try:
                txt = idx.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if re.search(r"^Directories\s*=\s*\S", txt, re.M) and not re.search(r"^Hidden\s*=\s*true", txt, re.M | re.I):
                found[d.name] = d
    return found


PAPIRUS_NEUTRAL = ("black", "grey", "white")


def nearest_papirus_color(h):
    H, L, S = to_hls(h)
    if S < 0.18 or L > 0.92 or L < 0.1:            # greyish accent → pick by lightness among neutrals
        return min(PAPIRUS_NEUTRAL, key=lambda k: abs(to_hls(PAPIRUS_COLORS[k])[1] - L))

    def dist(k):
        h2, l2, s2 = to_hls(PAPIRUS_COLORS[k])
        return hue_dist(H, h2) * 4 + abs(L - l2) * 0.5 + abs(S - s2) * 0.3
    return min((k for k in PAPIRUS_COLORS if k not in PAPIRUS_NEUTRAL), key=dist)


def find_plasma_changeicons():
    for c in (shutil.which("plasma-changeicons"), "/usr/libexec/plasma-changeicons",
              "/usr/lib64/libexec/plasma-changeicons", "/usr/lib/libexec/plasma-changeicons",
              "/usr/lib/x86_64-linux-gnu/libexec/plasma-changeicons"):
        if c and os.access(c, os.X_OK):
            return c
    return None


def apply_icons(p, s, log):
    themes = installed_icon_themes()
    want = s.get("icon_theme") or ""
    current = ini_get(KDEGLOBALS, "Icons", "Theme") or "breeze"
    if want and want not in themes:
        log(f"   ! icon theme “{want}” isn't installed")
        want = ""
    if want and want != current:
        s.setdefault("icon_original_theme", current)
        tool = find_plasma_changeicons()
        if tool:
            run_cmd([tool, want], log)
        else:
            ini_set(KDEGLOBALS, "Icons", "Theme", want)
            run_cmd(["dbus-send", "--session", "--type=signal", "/KIconLoader",
                     "org.kde.KIconLoader.iconChanged", "int32:0"], lambda *_: None)
        log(f"   icon theme → {want}")
        current = want
    theme = want or current
    msg = f"✓ Icons - using {theme}"
    if s.get("papirus_folders", True) and theme.lower().startswith("papirus") and shutil.which("papirus-folders"):
        color = nearest_papirus_color(p["accent"])
        if s.get("papirus_color_applied") != f"{theme}:{color}":
            cmd = ["papirus-folders", "-C", color, "--theme", theme]
            tdir = themes.get(theme)
            if tdir and not os.access(tdir, os.W_OK):
                cmd = ["pkexec"] + cmd       # system-wide Papirus needs root; Plasma shows a password prompt
            if run_cmd(cmd, log):
                s["papirus_color_applied"] = f"{theme}:{color}"
                msg += f", folders recolored {color}"
            else:
                msg += " (folder color not changed)"
        else:
            msg += f", folders already {color}"
    log(msg)


# ── apps ───────────────────────────────────────────────────────────

def _rgba(h, a):
    r, g, b = hex_to_rgb(h)
    return f"rgba({r}, {g}, {b}, {a})"


def discord_css(p):
    bg, sf, fg, mu, ac, ac2 = (p[k] for k in ("background", "surface", "foreground", "muted", "accent", "accent2"))
    dark = is_dark(bg)
    lower = mix(bg, "#000000", 0.18) if dark else mix(bg, "#000000", 0.05)
    lowest = mix(bg, "#000000", 0.32) if dark else mix(bg, "#000000", 0.1)
    side = mix(bg, sf, 0.45)
    an = p["ansi"]
    v = {
        # classic names
        "--background-primary": bg, "--background-secondary": side, "--background-secondary-alt": lower,
        "--background-tertiary": lower, "--background-floating": lowest, "--background-nested-floating": lowest,
        "--background-accent": ac, "--background-message-hover": _rgba(fg, 0.035),
        "--background-modifier-hover": _rgba(fg, 0.06), "--background-modifier-active": _rgba(fg, 0.1),
        "--background-modifier-selected": _rgba(ac, 0.22), "--background-modifier-accent": _rgba(fg, 0.08),
        "--background-mobile-primary": bg, "--background-mobile-secondary": side,
        "--channeltextarea-background": sf, "--modal-background": bg, "--modal-footer-background": lower,
        "--text-normal": fg, "--text-muted": mu, "--text-link": ac2, "--text-positive": an[2],
        "--text-warning": an[3], "--text-danger": an[1], "--text-brand": ac,
        "--header-primary": fg, "--header-secondary": mu, "--channels-default": mu,
        "--interactive-normal": mix(fg, mu, 0.45), "--interactive-hover": fg, "--interactive-active": fg,
        "--interactive-muted": mix(mu, bg, 0.4), "--channel-icon": mu,
        "--brand-experiment": ac, "--brand-500": ac, "--brand-560": adjust(ac, -0.06),
        "--brand-600": adjust(ac, -0.1), "--brand-360": adjust(ac, 0.08), "--brand-260": adjust(ac, 0.15),
        "--scrollbar-thin-thumb": sf, "--scrollbar-auto-thumb": sf, "--scrollbar-auto-track": lower,
        "--scrollbar-auto-scrollbar-color-thumb": sf, "--scrollbar-auto-scrollbar-color-track": lower,
        "--input-background": sf, "--deprecated-card-bg": side,
        # 2025 "visual refresh" names
        "--background-base-low": bg, "--background-base-lower": lower, "--background-base-lowest": lowest,
        "--background-surface-high": side, "--background-surface-higher": sf,
        "--background-surface-highest": mix(sf, fg, 0.08), "--chat-background-default": bg,
        "--app-frame-background": lowest, "--bg-base-primary": bg, "--bg-base-secondary": side,
        "--bg-base-tertiary": lower, "--bg-surface-raised": sf, "--bg-surface-overlay": lowest,
        "--input-background-default": sf, "--text-default": fg, "--text-strong": fg, "--text-subtle": mu,
        "--border-subtle": _rgba(fg, 0.08), "--border-faint": _rgba(fg, 0.05), "--border-normal": _rgba(fg, 0.12),
        "--control-brand-foreground": ac, "--control-brand-foreground-new": ac,
        "--button-filled-brand-background": ac, "--button-filled-brand-background-hover": adjust(ac, -0.06),
        "--button-filled-brand-text": best_text(ac, p), "--mention-foreground": ac,
        "--mention-background": _rgba(ac, 0.18), "--info-help-foreground": ac2,
    }
    body = "\n".join(f"    {k}: {val} !important;" for k, val in v.items())
    return f"""/**
 * @name ThemeForge
 * @author WetPaint
 * @description Colors from your WetPaint palette ({p.get('name', 'custom')}). Rewritten every time you Apply.
 * @version {VERSION}
 * @source https://github.com/{GITHUB_REPO}
 */

:root, .theme-dark, .theme-light, .theme-darker, .theme-midnight,
.visual-refresh, .visual-refresh.theme-dark, .visual-refresh.theme-light {{
{body}
}}

::selection {{ background: {_rgba(ac, 0.35)}; }}
"""


_ROAMING = Path(os.environ.get("APPDATA") or HOME / "AppData" / "Roaming")
DISCORD_THEME_DIRS = [  # (client, config dir); themes go in <dir>/themes
    ("Vencord", _ROAMING / "Vencord"), ("Vesktop", _ROAMING / "vesktop"), ("Equicord", _ROAMING / "Equicord"),
    ("Equibop", _ROAMING / "equibop"), ("BetterDiscord", _ROAMING / "BetterDiscord"),
] if IS_WINDOWS else [
    ("Vencord", HOME / ".config" / "Vencord"),
    ("Vesktop", HOME / ".config" / "vesktop"),
    ("Vesktop (Flatpak)", HOME / ".var" / "app" / "dev.vencord.Vesktop" / "config" / "vesktop"),
    ("Equicord", HOME / ".config" / "Equicord"),
    ("Equibop", HOME / ".config" / "equibop"),
    ("BetterDiscord", HOME / ".config" / "BetterDiscord"),
]


def discord_clients():
    return [(name, d) for name, d in DISCORD_THEME_DIRS if d.is_dir()]


def apply_discord(p, s, log):
    clients = discord_clients()
    if not clients:
        log("- Discord - no Vencord, Vesktop, Equicord or BetterDiscord found (plain Discord can't load themes)")
        return
    css = discord_css(p)
    for name, d in clients:
        f = d / "themes" / "themeforge.theme.css"
        backup(f)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(css, encoding="utf-8")
    names = ", ".join(n for n, _ in clients)
    log(f"✓ Discord - theme written for {names}. Turn on “ThemeForge” once in Discord → Settings → Themes; "
        "after that it updates live.")


def btop_theme(p):
    bg, sf, fg, mu, ac, ac2 = (p[k] for k in ("background", "surface", "foreground", "muted", "accent", "accent2"))
    an = p["ansi"]
    g = p["gradient"]
    lo, mid, hi = g[0], g[len(g) // 2], g[-1]
    t = {
        "main_bg": bg, "main_fg": fg, "title": fg, "hi_fg": ac, "selected_bg": sf, "selected_fg": ac,
        "inactive_fg": mu, "graph_text": mu, "meter_bg": sf, "proc_misc": ac2,
        "cpu_box": ac, "mem_box": ac2, "net_box": an[6], "proc_box": an[5], "div_line": sf,
        "temp_start": an[2], "temp_mid": an[3], "temp_end": an[1],
        "cpu_start": lo, "cpu_mid": mid, "cpu_end": hi,
        "free_start": an[2], "free_mid": an[2], "free_end": an[10],
        "cached_start": an[4], "cached_mid": an[4], "cached_end": an[12],
        "available_start": an[6], "available_mid": an[6], "available_end": an[14],
        "used_start": an[5], "used_mid": an[1], "used_end": an[9],
        "download_start": mix(ac2, bg, 0.5), "download_mid": ac2, "download_end": adjust(ac2, 0.1),
        "upload_start": mix(ac, bg, 0.5), "upload_mid": ac, "upload_end": adjust(ac, 0.1),
        "process_start": lo, "process_mid": mid, "process_end": hi,
    }
    return "# Generated by ThemeForge - rewritten every time you Apply\n" + "\n".join(
        f'theme[{k}]="{v}"' for k, v in t.items()) + "\n"


def apply_btop(p, s, log):
    d = HOME / ".config" / "btop"
    theme = d / "themes" / "themeforge.theme"
    backup(theme)
    theme.parent.mkdir(parents=True, exist_ok=True)
    theme.write_text(btop_theme(p), encoding="utf-8")
    conf = d / "btop.conf"
    backup(conf)
    lines = conf.read_text(encoding="utf-8", errors="replace").splitlines() if conf.exists() else []
    lines = [ln for ln in lines if not re.match(r"\s*color_theme\s*=", ln)]
    lines.append('color_theme = "themeforge"')
    conf.write_text("\n".join(lines) + "\n", encoding="utf-8")
    log("✓ btop - theme written and selected (open btop again to see it)")


STARSHIP_NAMES = ["black", "red", "green", "yellow", "blue", "purple", "cyan", "white"]


def starship_palette(p):
    a = p["ansi"]
    rows = [f'{n} = "{a[i]}"' for i, n in enumerate(STARSHIP_NAMES)]
    rows += [f'bright-{n} = "{a[i + 8]}"' for i, n in enumerate(STARSHIP_NAMES)]
    rows += [f'{k} = "{p[k]}"' for k in ("background", "surface", "foreground", "muted", "accent", "accent2")]
    return rows


STARSHIP_MARK = "# Generated by ThemeForge - named colors in your prompt now follow your palette"


def starship_toml(text, p):
    out, skip, seen_table = [], False, False
    for ln in text.splitlines():
        st = ln.strip()
        if st == STARSHIP_MARK:
            continue
        if st.startswith("["):
            seen_table = True
            skip = st.replace(" ", "") in ("[palettes.themeforge]", "[palettes.'themeforge']",
                                           '[palettes."themeforge"]')
            if skip:
                continue
        if skip:
            continue
        if not seen_table and re.match(r"palette\s*=", st):
            continue
        if not st and out and not out[-1].strip():
            continue                    # collapse blank runs
        out.append(ln)
    first = next((i for i, ln in enumerate(out) if ln.strip().startswith("[")), len(out))
    head, tail = out[:first], out[first:]
    while head and not head[-1].strip():
        head.pop()
    while tail and not tail[-1].strip():
        tail.pop()
    head += ['palette = "themeforge"   # set by WetPaint', ""]
    body = head + tail
    while body and not body[-1].strip():
        body.pop()
    body += ["", STARSHIP_MARK, "[palettes.themeforge]"] + starship_palette(p)
    return "\n".join(body) + "\n"


def apply_starship(p, s, log):
    path = Path(os.environ.get("STARSHIP_CONFIG") or HOME / ".config" / "starship.toml")
    backup(path)
    text = path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(starship_toml(text, p), encoding="utf-8")
    log("✓ Starship - palette set (named colors like red/blue/purple now use your theme; open a new prompt)")


def find_spicetify():
    la = Path(os.environ.get("LOCALAPPDATA") or HOME / "AppData" / "Local")
    for c in (shutil.which("spicetify"), str(HOME / ".spicetify" / "spicetify"),
              str(HOME / ".local" / "bin" / "spicetify"), str(la / "spicetify" / "spicetify.exe")):
        if c and os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    return None


find_spicetify.label = "Spicetify"


def spicetify_colors(p):
    bg, sf, fg, mu, ac, ac2 = (p[k] for k in ("background", "surface", "foreground", "muted", "accent", "accent2"))
    lower = mix(bg, "#000000", 0.25) if is_dark(bg) else mix(bg, "#000000", 0.06)
    c = {"text": fg, "subtext": mu, "main": bg, "sidebar": lower, "player": lower, "card": sf,
         "shadow": "#000000", "selected-row": fg, "button": ac, "button-active": adjust(ac, 0.06),
         "button-disabled": mu, "tab-active": sf, "notification": ac2, "notification-error": p["ansi"][1],
         "misc": mu}
    return "; Generated by ThemeForge\n[themeforge]\n" + "\n".join(
        f"{k:<19}= {v.lstrip('#')}" for k, v in c.items()) + "\n"


def apply_spotify(p, s, log):
    tool = find_spicetify()
    if not tool:
        log("- Spotify - Spicetify isn't installed (see spicetify.app)")
        return
    try:
        cfg_dir = subprocess.run([tool, "path", "userdata"], capture_output=True, text=True, **NOWINDOW,
                                 timeout=15).stdout.strip().splitlines()[-1]
        tdir = Path(cfg_dir) / "Themes" / "ThemeForge"
    except Exception:
        tdir = HOME / ".config" / "spicetify" / "Themes" / "ThemeForge"
    tdir.mkdir(parents=True, exist_ok=True)
    (tdir / "color.ini").write_text(spicetify_colors(p), encoding="utf-8")
    css = tdir / "user.css"
    if not css.exists():
        css.write_text("/* WetPaint - colors come from color.ini; add your own tweaks here */\n", encoding="utf-8")
    run_cmd([tool, "config", "current_theme", "ThemeForge", "color_scheme", "themeforge"], lambda *_: None)
    if s.get("spicetify_ready"):
        ok = run_cmd([tool, "refresh"], log)
    else:
        ok = run_cmd([tool, "backup", "apply"], log) or run_cmd([tool, "apply"], log)
        s["spicetify_ready"] = ok
    log(("✓" if ok else "✗") + " Spotify - Spicetify theme " + ("applied" if ok else "written, but spicetify failed"))


EXPORT_DIR = CFG_DIR / "exports"


def vivaldi_theme(p):
    return {
        "accentFromPage": False, "accentOnWindow": True, "accentSaturationLimit": 1, "alpha": 1,
        "backgroundImage": "", "backgroundPosition": "stretch", "blur": 0,
        "colorAccentBg": p["accent"], "colorBg": p["background"], "colorFg": p["foreground"],
        "colorHighlightBg": p["accent2"], "colorWindowBg": mix(p["background"], p["surface"], 0.5),
        "contrast": 0, "dimBlurred": False, "engineVersion": 1,
        "id": str(uuid.uuid5(uuid.NAMESPACE_URL, "themeforge:" + json.dumps(p, sort_keys=True))),
        "name": f"WetPaint - {p.get('name', 'custom')}", "preferSystemAccent": False, "radius": 6,
        "simpleScrollbar": True, "transparencyTabBar": False, "transparencyTabs": False, "url": "", "version": 1}


def apply_vivaldi(p, s, log):
    import zipfile
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    out = EXPORT_DIR / "ThemeForge-vivaldi.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("settings.json", json.dumps(vivaldi_theme(p), indent=2))
    log(f"✓ Vivaldi - theme saved to {out}. Import it in Vivaldi → Settings → Themes → Import "
        "(Vivaldi can't be themed from outside, so this step is manual).")


# ── Windows ────────────────────────────────────────────────────────

def _appdata():
    return Path(os.environ.get("APPDATA") or HOME / "AppData" / "Roaming")


def _localappdata():
    return Path(os.environ.get("LOCALAPPDATA") or HOME / "AppData" / "Local")


def read_text_any(path):
    """Text of a file that may be UTF-16 (Rainmeter, some Windows tools) or UTF-8 with a BOM."""
    raw = Path(path).read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    return raw.decode("utf-8-sig", errors="replace")


# registry access goes through these three so tests can swap in a fake registry
def win_reg_get(path, name):
    """(kind, value) or None. kind is "dword", "sz" or "binary"."""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as k:
            value, typ = winreg.QueryValueEx(k, name)
    except FileNotFoundError:
        return None
    kind = {winreg.REG_DWORD: "dword", winreg.REG_BINARY: "binary"}.get(typ, "sz")
    return kind, (value.hex() if kind == "binary" else value)


def win_reg_set(path, name, kind, value):
    import winreg
    typ = {"dword": winreg.REG_DWORD, "binary": winreg.REG_BINARY}.get(kind, winreg.REG_SZ)
    if kind == "binary" and isinstance(value, str):
        value = bytes.fromhex(value)
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, name, 0, typ, value)


def win_reg_delete(path, name):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, name)
    except FileNotFoundError:
        pass


def win_broadcast_colors():
    """Tell running apps (Explorer, title bars, UWP apps) that the colors changed."""
    if not IS_WINDOWS:
        return
    import ctypes
    from ctypes import wintypes
    result = wintypes.DWORD()
    for what in ("ImmersiveColorSet", "WindowsThemeElement"):
        ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, what, 0x0002, 2000, ctypes.byref(result))


WIN_PERSONALIZE = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
WIN_DWM = r"Software\Microsoft\Windows\DWM"
WIN_ACCENT = r"Software\Microsoft\Windows\CurrentVersion\Explorer\Accent"
WIN_DESKTOP = r"Control Panel\Desktop"
WIN_MODES = [("auto", "Match the palette"), ("dark", "Always dark"), ("light", "Always light")]


def abgr(h):
    r, g, b = hex_to_rgb(h)
    return (0xFF << 24) | (b << 16) | (g << 8) | r


def argb(h, alpha=0xC4):
    r, g, b = hex_to_rgb(h)
    return (alpha << 24) | (r << 16) | (g << 8) | b


def accent_palette_bytes(h):
    """Windows' AccentPalette: 8 shades (light → dark) as RGBA bytes, built around the accent."""
    shades = [adjust(h, 0.30), adjust(h, 0.20), adjust(h, 0.10), h, adjust(h, -0.10), adjust(h, -0.20),
              adjust(h, -0.30), mix(h, "#808080", 0.6)]
    out = bytearray()
    for c in shades:
        out += bytes((*hex_to_rgb(c), 0))
    return bytes(out)


def win_accent_values(p, s):
    mode = s.get("win_mode", "auto")
    dark = {"dark": True, "light": False}.get(mode, is_dark(p["background"]))
    ac = p["accent"]
    return [
        (WIN_PERSONALIZE, "AppsUseLightTheme", "dword", 0 if dark else 1),
        (WIN_PERSONALIZE, "SystemUsesLightTheme", "dword", 0 if dark else 1),
        (WIN_PERSONALIZE, "ColorPrevalence", "dword", 1 if s.get("win_taskbar") else 0),
        (WIN_DWM, "AccentColor", "dword", abgr(ac)),
        (WIN_DWM, "ColorizationColor", "dword", argb(ac)),
        (WIN_DWM, "ColorizationAfterglow", "dword", argb(ac)),
        (WIN_DWM, "ColorPrevalence", "dword", 1 if s.get("win_titlebars", True) else 0),
        (WIN_ACCENT, "AccentColorMenu", "dword", abgr(ac)),
        (WIN_ACCENT, "StartColorMenu", "dword", abgr(adjust(ac, -0.2))),
        (WIN_ACCENT, "AccentPalette", "binary", accent_palette_bytes(ac).hex()),
        (WIN_DESKTOP, "AutoColorization", "dword", 0),     # stop Windows picking the accent from the wallpaper
    ]


def apply_win_accent(p, s, log):
    orig = s.setdefault("win_original", {})
    for path, name, kind, value in win_accent_values(p, s):
        key = f"{path}|{name}"
        if key not in orig:
            orig[key] = win_reg_get(path, name)          # None = didn't exist; deleted again on restore
        win_reg_set(path, name, kind, value)
    win_broadcast_colors()
    mode = "dark" if win_accent_values(p, s)[0][3] == 0 else "light"
    log(f"✓ Windows - accent {p['accent']}, {mode} mode"
        + (", colored title bars" if s.get("win_titlebars", True) else "")
        + (", colored Start and taskbar" if s.get("win_taskbar") else ""))


def restore_win_registry(s, log):
    orig = s.pop("win_original", None)
    if not orig:
        return
    for key, val in orig.items():
        path, name = key.split("|", 1)
        try:
            if val is None:
                win_reg_delete(path, name)
            else:
                win_reg_set(path, name, val[0], val[1])
        except OSError as e:
            log(f"   ! couldn't restore {name}: {e}")
    win_broadcast_colors()
    log("   Windows accent color and light/dark mode back to how they were")


def wt_settings_files():
    la = _localappdata()
    cands = [la / "Packages" / "Microsoft.WindowsTerminal_8wekyb3d8bbwe" / "LocalState" / "settings.json",
             la / "Packages" / "Microsoft.WindowsTerminalPreview_8wekyb3d8bbwe" / "LocalState" / "settings.json",
             la / "Microsoft" / "Windows Terminal" / "settings.json"]
    return [c for c in cands if c.exists()]


def find_windows_terminal():
    files = wt_settings_files()
    return str(files[0]) if files else None


find_windows_terminal.label = "Windows Terminal"


_WS = re.compile(r"\s*")


def _json_scan(text, handle):
    """Walk JSON-ish text outside of strings; handle(text, i) returns how many chars to drop at i (0 = keep)."""
    out, i, n, in_str = [], 0, len(text), False
    while i < n:
        c = text[i]
        if in_str:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            in_str = c != '"'
            i += 1
            continue
        drop = handle(text, i)
        if drop:
            i += drop
            continue
        in_str = c == '"'
        out.append(c)
        i += 1
    return "".join(out)


def strip_jsonc(text):
    """JSON with comments and trailing commas (what Windows Terminal accepts) → plain JSON."""
    def comments(t, i):
        if t.startswith("//", i):
            j = t.find("\n", i)
            return (len(t) if j < 0 else j) - i
        if t.startswith("/*", i):
            j = t.find("*/", i + 2)
            return (len(t) if j < 0 else j + 2) - i
        return 0

    def trailing_commas(t, i):
        if t[i] != ",":
            return 0
        j = _WS.match(t, i + 1).end()
        return 1 if t[j:j + 1] in ("}", "]") else 0
    return _json_scan(_json_scan(text, comments), trailing_commas)


WT_NAMES = ["black", "red", "green", "yellow", "blue", "purple", "cyan", "white"]


def wt_scheme(p):
    a = p["ansi"]
    sch = {"name": "ThemeForge", "background": p["background"], "foreground": p["foreground"],
           "cursorColor": p["accent"], "selectionBackground": p["accent"]}
    for i, n in enumerate(WT_NAMES):
        sch[n] = a[i]
        sch["bright" + n.capitalize()] = a[i + 8]
    return sch


def wt_apply_settings(data, p):
    data["schemes"] = [x for x in data.get("schemes", []) if x.get("name") != "ThemeForge"] + [wt_scheme(p)]
    prof = data.get("profiles")
    if isinstance(prof, list):                       # very old settings format
        for x in prof:
            x["colorScheme"] = "ThemeForge"
    else:
        prof = data.setdefault("profiles", {})
        prof.setdefault("defaults", {})["colorScheme"] = "ThemeForge"
        for x in prof.get("list", []):
            if "colorScheme" in x:                   # a per-profile scheme would override the default
                x["colorScheme"] = "ThemeForge"
    return data


def apply_wterminal(p, s, log):
    files = wt_settings_files()
    for f in files:
        backup(f)
        data = json.loads(strip_jsonc(read_text_any(f)))
        tmp = f.with_name(f.name + ".tf-tmp")
        tmp.write_text(json.dumps(wt_apply_settings(data, p), indent=4), encoding="utf-8")
        tmp.replace(f)
    log(f"✓ Windows Terminal - ThemeForge scheme set as the default ({len(files)} settings file"
        f"{'s' if len(files) != 1 else ''}; open windows update right away)")


def rainmeter_paths():
    ini = _appdata() / "Rainmeter" / "Rainmeter.ini"
    skins = None
    if ini.exists():
        try:
            m = re.search(r"^SkinPath\s*=\s*(.+)$", read_text_any(ini), re.M)
            skins = m.group(1).strip() if m else None
        except OSError:
            pass
    skins = Path(skins) if skins else HOME / "Documents" / "Rainmeter" / "Skins"
    exe = None
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
        if base and (Path(base) / "Rainmeter" / "Rainmeter.exe").exists():
            exe = Path(base) / "Rainmeter" / "Rainmeter.exe"
            break
    return skins, exe


def find_rainmeter():
    skins, exe = rainmeter_paths()
    return str(exe) if exe else (str(skins) if skins.exists() else None)


find_rainmeter.label = "Rainmeter"


def rainmeter_vars(p):
    def rgb(h):
        return ",".join(str(c) for c in hex_to_rgb(h))
    lines = ["; Generated by ThemeForge - rewritten every time you Apply.",
             "; In a skin: @Include=#SKINSPATH#ThemeForge\\@Resources\\Colors.inc  then  FontColor=#TFAccent#",
             "[Variables]"]
    for key, label in (("background", "Background"), ("surface", "Surface"), ("foreground", "Foreground"),
                       ("muted", "Muted"), ("accent", "Accent"), ("accent2", "Accent2")):
        lines.append(f"TF{label}={rgb(p[key])}")
    lines += [f"TFColor{i}={rgb(c)}" for i, c in enumerate(p["ansi"])]
    lines += [f"TFGradient{i + 1}={rgb(c)}" for i, c in enumerate(p["gradient"])]
    return "\n".join(lines) + "\n"


def apply_rainmeter(p, s, log):
    skins, exe = rainmeter_paths()
    f = skins / "ThemeForge" / "@Resources" / "Colors.inc"
    backup(f)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(rainmeter_vars(p), encoding="utf-8")
    if exe:
        subprocess.Popen([str(exe), "!RefreshApp"], **QUIET)
    log(f"✓ Rainmeter - color variables written to {f} (skins that @Include it update on refresh)")


LINUX_TARGETS = [
    ("kitty", "kitty", "Writes themeforge.conf, includes it from kitty.conf, live-reloads open windows", "kitty", apply_kitty),
    ("cava", "cava", "Rewrites the [color] section with your gradient and live-reloads", "cava", apply_cava),
    ("kde", "KDE Plasma", "Color scheme for apps, panels and title bars (GTK apps on Breeze follow it too)",
     "plasma-apply-colorscheme", apply_kde),
    ("konsole", "Konsole", "Color scheme, set on your default profile", "konsole", apply_konsole),
    ("widgets", "WetPaint widgets", "Regenerates the widgets you built with the new colors", "conky", apply_widgets),
    ("visualizers", "Visualizers & panels", "Running visualizers, launchers and now playing cards switch colors",
     None, apply_live),
    ("conky", "Other conky configs", "Recolors conky files you added on the Widgets tab (opt-in per file)", "conky",
     apply_external_conky),
    ("wallpaper", "Wallpaper", "Sets the image you picked on the Colors tab", "plasma-apply-wallpaperimage",
     apply_wallpaper),
    ("icons", "Icons", "Switches icon theme and matches Papirus folder colors to your accent (options below)",
     None, apply_icons),
    ("discord", "Discord", "Theme for Vencord, Vesktop, Equicord or BetterDiscord", None, apply_discord),
    ("spotify", "Spotify", "Spicetify color scheme", find_spicetify, apply_spotify),
    ("btop", "btop", "Writes a btop theme and selects it", "btop", apply_btop),
    ("starship", "Starship prompt", "Palette for starship.toml - named colors follow your theme", "starship",
     apply_starship),
    ("vivaldi", "Vivaldi", "Exports a Vivaldi theme you import once per change", None, apply_vivaldi),
]
WINDOWS_TARGETS = [
    ("winaccent", "Windows colors", "Accent color, dark or light mode and colored title bars (options on the right)",
     None, apply_win_accent),
    ("wterminal", "Windows Terminal", "Adds a color scheme called ThemeForge and makes it the default",
     find_windows_terminal, apply_wterminal),
    ("visualizers", "Visualizers & panels", "Running visualizers and panels switch colors", None, apply_live),
    ("wallpaper", "Wallpaper", "Sets the image you picked on the Colors tab", None, apply_wallpaper),
    ("discord", "Discord", "Theme for Vencord, Vesktop, Equicord or BetterDiscord", None, apply_discord),
    ("spotify", "Spotify", "Spicetify color scheme", find_spicetify, apply_spotify),
    ("starship", "Starship prompt", "Palette for starship.toml - named colors follow your theme", "starship",
     apply_starship),
    ("rainmeter", "Rainmeter", "Color variables your Rainmeter skins can @Include", find_rainmeter,
     apply_rainmeter),
    ("vivaldi", "Vivaldi", "Exports a Vivaldi theme you import once per change", None, apply_vivaldi),
]
TARGETS = WINDOWS_TARGETS if IS_WINDOWS else LINUX_TARGETS


def target_available(exe):
    """(ok, label) for a target's required program; exe can be a name, a finder function or None."""
    if exe is None:
        return True, "ready"
    path = exe() if callable(exe) else shutil.which(exe)
    name = getattr(exe, "label", "spicetify") if callable(exe) else exe
    return (True, "installed") if path else (False, f"{name} not found")


def apply_all(s, log):
    p, done = s["palette"], 0
    for key, name, _desc, exe, fn in TARGETS:
        if not s["targets"].get(key):
            continue
        ok, why = target_available(exe)
        if not ok:
            log(f"- {name} - skipped, {why}")
            continue
        try:
            fn(p, s, log)
            done += 1
        except Exception as e:
            log(f"✗ {name} - failed: {e}")
    return done


def restore_originals(s, log):
    if IS_WINDOWS and s.get("fx", {}).get("enabled"):
        s["fx"]["enabled"] = False
        stop_fx()
        log("   window effects and the Alt+Tab switcher turned off; Windows' own animations are back")
    if ORIG_DIR.exists():
        for f in sorted(ORIG_DIR.rglob("*")):
            if f.is_dir():
                continue
            rel = str(f.relative_to(ORIG_DIR))
            if rel.endswith(".tf-absent"):
                target = HOME / rel[: -len(".tf-absent")]
                if target.exists():
                    target.unlink()
                    log(f"   removed {target} (didn't exist before WetPaint)")
            else:
                target = HOME / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, target)
                log(f"   restored {target}")
        shutil.rmtree(ORIG_DIR, ignore_errors=True)
    else:
        log("   no config files to put back")
    if IS_WINDOWS:
        restore_win_registry(s, log)
    orig = s.pop("kde_original_scheme", None)
    if orig:
        run_cmd(["plasma-apply-colorscheme", orig], log)
        log(f"   KDE color scheme back to {orig}")
    if "kde_original_accent" in s:
        acc = s.pop("kde_original_accent")
        if acc:
            r, g, b = (int(x) for x in acc.split(",")[:3])
            run_cmd(["plasma-apply-colorscheme", "--accent-color", rgb_to_hex((r, g, b))], log)
        else:
            tool = shutil.which("kwriteconfig6") or shutil.which("kwriteconfig5")
            if tool:
                run_cmd([tool, "--file", "kdeglobals", "--group", "General", "--key", "AccentColor", "--delete"],
                        lambda *_: None)
        log("   KDE accent color back to how it was")
    icons = s.pop("icon_original_theme", None)
    if icons:
        tool = find_plasma_changeicons()
        if tool:
            run_cmd([tool, icons], log)
        log(f"   icon theme back to {icons}")
    s.pop("spicetify_ready", None)
    kwin_reconfigure()
    signal_procs("kitty", getattr(signal, "SIGUSR1", None))
    signal_procs("cava", getattr(signal, "SIGUSR1", None))
    log("✓ Originals restored.")


# ════════════════════════════════════════════════════════════════════
#  Settings
# ════════════════════════════════════════════════════════════════════

def detect_conky_files():
    found = []
    rc = HOME / ".conkyrc"
    if rc.exists():
        found.append(rc)
    d = HOME / ".config" / "conky"
    if d.is_dir():
        found += sorted(d.glob("*.conf"))
    return [{"path": str(f), "recolor": False, "autostart": False} for f in found]


ALBUM_DEFAULTS = {"enabled": False, "light": False, "revert": True,
                  "targets": ["visualizers", "wterminal"] if IS_WINDOWS else ["kitty", "cava", "widgets", "visualizers"]}


def default_settings():
    return {"palette": copy.deepcopy(PRESETS["Catppuccin Mocha"]),
            "targets": {key: key in ("kitty", "cava", "kde", "widgets", "visualizers", "winaccent", "wterminal")
                        for key, *_ in TARGETS},
            "wallpaper": "",
            "widgets": [] if IS_WINDOWS else [widget_template("clock"), widget_template("system")],
            "visualizers": [vis_template("bottom")],
            "panels": [],
            "external_conky": detect_conky_files(),
            "profiles": [],
            "current_profile": "",
            "album": copy.deepcopy(ALBUM_DEFAULTS),
            "wpe": dict(WPE_DEFAULTS),
            "fx": dict(FX_DEFAULTS),
            "tray": False,
            "icon_theme": "",
            "papirus_folders": True,
            "kde_accent": True,
            "win_mode": "auto", "win_titlebars": True, "win_taskbar": False,
            "check_updates": True,
            "last_update_check": 0,
            "skip_version": ""}


def load_settings():
    s = default_settings()
    try:
        data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        targets = s["targets"]
        album = s["album"]
        s.update(data)
        targets.update(data.get("targets", {}))
        album.update(data.get("album") or {})
        s["targets"], s["album"] = targets, album
        s["wpe"] = {**WPE_DEFAULTS, **(data.get("wpe") or {})}
        s["fx"] = {**FX_DEFAULTS, **(data.get("fx") or {})}
        if not valid_palette(s["palette"]):
            s["palette"] = copy.deepcopy(PRESETS["Catppuccin Mocha"])
    except FileNotFoundError:
        pass
    except Exception as e:
        print(f"WetPaint: couldn't read settings ({e}); using defaults", file=sys.stderr)
    s.pop("visualizers_palette", None)          # replaced by live-palette.json in 2.2
    s["widgets"] = [normalize_widget(w) for w in s.get("widgets", [])]
    s["visualizers"] = [normalize_vis(v) for v in s.get("visualizers", [])]
    s["panels"] = [normalize_panel(x) for x in s.get("panels", [])]
    s["profiles"] = [x for x in s.get("profiles", []) if isinstance(x, dict) and x.get("name")
                     and valid_palette(x.get("palette", {}))]
    return s


_save_lock = threading.Lock()


def save_settings(s):
    with _save_lock:
        CFG_DIR.mkdir(parents=True, exist_ok=True)
        tmp = SETTINGS_FILE.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(s, indent=2), encoding="utf-8")
        tmp.replace(SETTINGS_FILE)


def service_wanted(s):
    return bool(s.get("tray") or s["album"].get("enabled") or (s.get("wpe") or {}).get("enabled"))


WIN_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def _win_autostart(command):
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, WIN_RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if command:
            winreg.SetValueEx(k, "ThemeForge", 0, winreg.REG_SZ, command)
        else:
            try:
                winreg.DeleteValue(k, "ThemeForge")
            except FileNotFoundError:
                pass


def update_autostart(s):
    wanted = (any(w.get("autostart") for w in s["widgets"])
              or any(e.get("autostart") for e in s.get("external_conky", []))
              or any(v.get("autostart") for v in s.get("visualizers", []))
              or any(x.get("autostart") for x in s.get("panels", []))
              or service_wanted(s) or (IS_WINDOWS and s.get("fx", {}).get("enabled")))
    if IS_WINDOWS:
        cmd = subprocess.list2cmdline(self_command("--start-widgets")) if wanted else ""
        try:
            _win_autostart(cmd)
        except OSError as e:
            print(f"WetPaint: couldn't update autostart ({e})", file=sys.stderr)
        return
    if wanted:
        AUTOSTART_FILE.parent.mkdir(parents=True, exist_ok=True)
        AUTOSTART_FILE.write_text(
            "[Desktop Entry]\nType=Application\nName=WetPaint (widgets, visualizers, tray)\n"
            f'Exec="{sys.executable}" "{SCRIPT}" --start-widgets\n'
            "X-KDE-autostart-after=panel\nNoDisplay=true\n", encoding="utf-8")
    elif AUTOSTART_FILE.exists():
        AUTOSTART_FILE.unlink()


def start_autostart(s):
    procs = conky_procs()
    for w in s["widgets"]:
        if w.get("autostart"):
            path = write_widget(w, s["palette"])
            if not conky_pids(path, procs):
                start_conky(path)
    for e in s.get("external_conky", []):
        if e.get("autostart") and Path(e["path"]).exists() and not conky_pids(e["path"], procs):
            start_conky(e["path"])
    for v in s.get("visualizers", []):
        if v.get("autostart") and not vis_pids(v["id"]):
            start_visualizer(v)
    for x in s.get("panels", []):
        if x.get("autostart") and not panel_pids(x["id"]):
            start_panel(x)
    if service_wanted(s):
        ensure_service()
    if IS_WINDOWS and s.get("fx", {}).get("enabled"):
        start_fx()


# ════════════════════════════════════════════════════════════════════
#  Profiles, album-art mode and the background service (tray icon)
# ════════════════════════════════════════════════════════════════════

BOOKKEEPING_KEYS = ("kde_original_scheme", "kde_original_accent", "icon_original_theme",
                    "papirus_color_applied", "spicetify_ready")
ALBUM_TARGETS = [("visualizers", "Visualizers & panels"), ("wterminal", "Windows Terminal"),
                 ("discord", "Discord"), ("winaccent", "Windows accent color")] if IS_WINDOWS else [
    ("kitty", "kitty"), ("cava", "cava"), ("widgets", "Widgets"),
    ("visualizers", "Visualizers & panels"), ("konsole", "Konsole"), ("discord", "Discord"),
    ("btop", "btop"), ("kde", "KDE Plasma (slower, briefly redraws apps)")]
ALBUM_STATUS_FILE = CFG_DIR / "album-status.json"
SHORTCUT_DESKTOP = HOME / ".local" / "share" / "applications" / "themeforge-next-profile.desktop"
APPLY_LOCK = threading.RLock()


def apply_targets(p, s, keys, log):
    done = 0
    for key, name, _desc, exe, fn in TARGETS:
        if key not in keys:
            continue
        ok, _why = target_available(exe)
        if not ok:
            continue
        try:
            fn(p, s, log)
            done += 1
        except Exception as e:
            log(f"✗ {name} - failed: {e}")
    return done


def save_bookkeeping(applied):
    """Merge only WetPaint's own bookkeeping into the settings file, so a background apply
    never overwrites edits made in the app at the same time."""
    fresh = load_settings()
    changed = False
    for k in BOOKKEEPING_KEYS:
        if k in applied and fresh.get(k) != applied[k]:
            fresh[k] = applied[k]
            changed = True
    if changed:
        save_settings(fresh)


def list_user_themes():
    return [f.stem for f in sorted(THEMES_DIR.glob("*.json"), key=lambda f: f.stem.lower())] \
        if THEMES_DIR.exists() else []


def load_user_theme(name):
    p = json.loads((THEMES_DIR / f"{name}.json").read_text(encoding="utf-8"))
    p["name"] = name
    if not valid_palette(p):
        raise ValueError("that theme file is missing some colors")
    return p


def running_state(s):
    procs = conky_procs()
    return {"widgets": [w["id"] for w in s["widgets"] if conky_pids(widget_path(w), procs)],
            "visualizers": [v["id"] for v in s["visualizers"] if vis_pids(v["id"])],
            "panels": [x["id"] for x in s["panels"] if panel_pids(x["id"])],
            "external_conky": [e["path"] for e in s.get("external_conky", []) if conky_pids(e["path"], procs)]}


def capture_profile(s, name):
    prof = {"name": name, "palette": copy.deepcopy(s["palette"]), "wallpaper": s.get("wallpaper", ""),
            "targets": dict(s["targets"]), "album": bool(s["album"]["enabled"]),
            "icon_theme": s.get("icon_theme", "")}
    prof.update(running_state(s))
    return prof


def save_profile(s, name):
    prof = capture_profile(s, name)
    for i, x in enumerate(s["profiles"]):
        if x["name"] == name:
            s["profiles"][i] = prof
            break
    else:
        s["profiles"].append(prof)
    s["current_profile"] = name
    return prof


def set_running(s, wanted):
    """Start/stop widgets, visualizers, panels and conky files so exactly `wanted` ones run."""
    procs = conky_procs()
    for w in s["widgets"]:
        path = widget_path(w)
        on, running = w["id"] in wanted.get("widgets", []), bool(conky_pids(path, procs))
        if on and not running:
            start_conky(write_widget(w, s["palette"]))
        elif running and not on:
            stop_conky(path)
    for e in s.get("external_conky", []):
        on, running = e["path"] in wanted.get("external_conky", []), bool(conky_pids(e["path"], procs))
        if on and not running and Path(e["path"]).exists():
            start_conky(e["path"])
        elif running and not on:
            stop_conky(e["path"])
    for v in s["visualizers"]:
        on, running = v["id"] in wanted.get("visualizers", []), bool(vis_pids(v["id"]))
        if on and not running:
            start_visualizer(v)
        elif running and not on:
            stop_visualizer(v["id"])
    for x in s["panels"]:
        on, running = x["id"] in wanted.get("panels", []), bool(panel_pids(x["id"]))
        if on and not running:
            start_panel(x)
        elif running and not on:
            stop_panel(x["id"])


def switch_profile(s, name, log):
    prof = next((x for x in s["profiles"] if x["name"] == name), None)
    if prof is None:
        raise ValueError(f"there's no profile called “{name}”")
    with APPLY_LOCK:
        s["palette"] = copy.deepcopy(prof["palette"])
        if prof.get("wallpaper"):
            s["wallpaper"] = prof["wallpaper"]
        s["targets"].update(prof.get("targets", {}))
        s["icon_theme"] = prof.get("icon_theme", s.get("icon_theme", ""))
        s["album"]["enabled"] = bool(prof.get("album"))
        s["current_profile"] = name
        log(f"— Switching to profile “{name}” at {time.strftime('%H:%M:%S')} —")
        apply_all(s, log)
        write_live_palette(s["palette"])
        set_running(s, prof)
        save_settings(s)
        update_autostart(s)
    if service_wanted(s):
        ensure_service()
    log(f"✓ Profile “{name}” is active")


def next_profile_name(s):
    names = [x["name"] for x in s["profiles"]]
    if not names:
        return None
    cur = s.get("current_profile")
    i = names.index(cur) if cur in names else -1
    return names[(i + 1) % len(names)]


def notify(title, body=""):
    if IS_WINDOWS:
        return                              # the tray shows its own messages on Windows
    if shutil.which("notify-send"):
        subprocess.Popen(["notify-send", "-a", "WetPaint", "-i", "preferences-desktop-color", title, body],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


WIN_HOTKEY = "CTRL+ALT+SHIFT+T"


def win_shortcut_path():
    return _appdata() / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "WetPaint Next Profile.lnk"


def ps_quote(text):
    return "'" + str(text).replace("'", "''") + "'"


def install_shortcut_entry():
    if IS_WINDOWS:
        # Windows runs a Start-menu shortcut's hotkey from anywhere, so the shortcut *is* the key binding
        lnk = win_shortcut_path()
        lnk.parent.mkdir(parents=True, exist_ok=True)
        lnk.with_name("ThemeForge Next Profile.lnk").unlink(missing_ok=True)   # from before the rename
        cmd = self_command("--next-profile")
        ps = (f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut({ps_quote(lnk)});"
              f"$s.TargetPath={ps_quote(cmd[0])};$s.Arguments={ps_quote(subprocess.list2cmdline(cmd[1:]))};"
              f"$s.Hotkey={ps_quote(WIN_HOTKEY)};$s.Description='Switch to your next WetPaint desktop profile';"
              f"$s.WorkingDirectory={ps_quote(Path(cmd[0]).parent)};$s.Save()")
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                       capture_output=True, timeout=30, **NOWINDOW)
        return lnk
    SHORTCUT_DESKTOP.parent.mkdir(parents=True, exist_ok=True)
    SHORTCUT_DESKTOP.write_text(
        "[Desktop Entry]\nType=Application\nName=WetPaint: Next profile\n"
        "Comment=Switch to your next WetPaint desktop profile\n"
        f'Exec="{sys.executable}" "{SCRIPT}" --next-profile\n'
        "Icon=preferences-desktop-color\nCategories=Settings;Utility;\nTerminal=false\n", encoding="utf-8")
    subprocess.run(["update-desktop-database", str(SHORTCUT_DESKTOP.parent)], capture_output=True)
    return SHORTCUT_DESKTOP


def ensure_service():
    if not tf_pids("--service"):
        start_tf_process("--service", None, False, CFG_DIR)


def stop_everything(s):
    for w in s["widgets"]:
        stop_conky(widget_path(w))
    for v in s["visualizers"]:
        stop_visualizer(v["id"])
    for x in s["panels"]:
        stop_panel(x["id"])


APP_ICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><defs><clipPath id="t"><rect width="100" height="100" rx="22"/></clipPath></defs><g clip-path="url(#t)"><rect width="100" height="100" fill="#1a1a1c"/><rect x="18" y="19" width="54" height="21" fill="#ff5ea8"></rect><path d="M72 29.5H83V51H50V60" fill="none" stroke="#e8e6e1" stroke-width="7"></path><rect x="42" y="59" width="16" height="25" fill="#e8e6e1"></rect></g></svg>
"""


def app_icon():
    """The WetPaint mark: a paint roller with a pink cylinder."""
    ic = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        pm = QPixmap(size, size)
        pm.fill(Qt.transparent)
        qp = QPainter(pm)
        qp.setRenderHint(QPainter.Antialiasing)
        qp.scale(size / 100, size / 100)
        tile = QPainterPath()
        tile.addRoundedRect(QRectF(0, 0, 100, 100), 22, 22)
        qp.fillPath(tile, QColor("#1a1a1c"))
        qp.fillRect(QRectF(18, 19, 54, 21), QColor("#ff5ea8"))
        qp.setPen(QPen(QColor("#e8e6e1"), 7, Qt.SolidLine, Qt.FlatCap, Qt.MiterJoin))
        arm = QPainterPath(QPointF(72, 29.5))
        for x, y in ((83, 29.5), (83, 51), (50, 51), (50, 60)):
            arm.lineTo(x, y)
        qp.drawPath(arm)
        qp.fillRect(QRectF(42, 59, 16, 25), QColor("#e8e6e1"))
        qp.end()
        ic.addPixmap(pm)
    return ic


def refresh_desktop_entry():
    """Linux: the updater only swaps themeforge.py, so give the app-menu entry from install.sh the current
    name and icon here."""
    if IS_WINDOWS:
        return
    entry = HOME / ".local" / "share" / "applications" / "themeforge.desktop"
    icon = HOME / ".local" / "share" / "icons" / "hicolor" / "scalable" / "apps" / "themeforge.svg"
    try:
        text = entry.read_text(encoding="utf-8")
        new = text.replace("Name=ThemeForge\n", "Name=WetPaint\n").replace("Icon=preferences-desktop-color\n", "Icon=themeforge\n")
        if new == text and icon.exists():
            return
        icon.parent.mkdir(parents=True, exist_ok=True)
        icon.write_text(APP_ICON_SVG, encoding="utf-8")
        entry.write_text(new, encoding="utf-8")
    except OSError:
        pass      # not installed with install.sh, or read-only


def palette_icon(p, size=64):
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    qp = QPainter(pm)
    qp.setRenderHint(QPainter.Antialiasing)
    r = QRectF(3, 3, size - 6, size - 6)
    cols = [p["accent"], p["accent2"], p["ansi"][5], p["ansi"][6]]
    for i, c in enumerate(cols):
        path = QPainterPath(r.center())
        path.arcTo(r, 90 - i * 90, -90)
        path.closeSubpath()
        qp.fillPath(path, QColor(c))
    qp.setPen(QPen(QColor(p["background"]), size * 0.08))
    qp.setBrush(QColor(p["background"]))
    qp.drawEllipse(r.center(), size * 0.17, size * 0.17)
    qp.end()
    return QIcon(pm)


# ── Wallpaper Engine ───────────────────────────────────────────────

WPE_DEFAULTS = {"enabled": False, "monitor": "", "light": False, "config": "", "last": ""}
WPE_STATUS_FILE = CFG_DIR / "wallpaper-engine-status.json"
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".bmp", ".gif", ".webp", ".tif", ".tiff")
KDE_APPLETSRC = HOME / ".config" / "plasma-org.kde.plasma.desktop-appletsrc"


def steam_libraries():
    """Every Steam library folder on this machine (the main install first)."""
    roots = []
    if IS_WINDOWS:
        try:
            v = win_reg_get(r"Software\Valve\Steam", "SteamPath")
            if v:
                roots.append(Path(v[1]))
        except OSError:
            pass
        for env in ("ProgramFiles(x86)", "ProgramFiles"):
            if os.environ.get(env):
                roots.append(Path(os.environ[env]) / "Steam")
    else:
        roots += [HOME / ".steam" / "steam", HOME / ".local" / "share" / "Steam",
                  HOME / ".var" / "app" / "com.valvesoftware.Steam" / ".local" / "share" / "Steam"]
    libs, seen = [], set()

    def add(p):
        key = os.path.normcase(os.path.realpath(str(p)))
        if key not in seen and Path(p).is_dir():
            seen.add(key)
            libs.append(Path(p))
    for r in roots:
        add(r)
        try:
            text = read_text_any(r / "steamapps" / "libraryfolders.vdf")
        except OSError:
            continue
        for m in re.finditer(r'"path"\s+"([^"]+)"', text):
            add(m.group(1).replace("\\\\", "\\"))
    return libs


def find_wpe_config(s=None):
    """Wallpaper Engine's config.json (Windows) or Plasma's applet config when the Wallpaper Engine for KDE
    plugin is in use (Linux). None when there's neither."""
    custom = ((s or {}).get("wpe") or {}).get("config")
    if custom and Path(custom).is_file():
        return Path(custom)
    if IS_WINDOWS:
        for lib in steam_libraries():
            f = lib / "steamapps" / "common" / "wallpaper_engine" / "config.json"
            if f.is_file():
                return f
        return None
    try:
        if "WallpaperSource=" in KDE_APPLETSRC.read_text(encoding="utf-8", errors="replace"):
            return KDE_APPLETSRC
    except OSError:
        pass
    return None


def _find_dict(obj, key):
    """Depth-first search for the first dict stored under `key`."""
    if isinstance(obj, dict):
        if isinstance(obj.get(key), dict):
            return obj[key]
        for v in obj.values():
            found = _find_dict(v, key)
            if found is not None:
                return found
    elif isinstance(obj, list):
        for v in obj:
            found = _find_dict(v, key)
            if found is not None:
                return found
    return None


def wpe_selected(path):
    """{monitor: wallpaper file} in the order Wallpaper Engine lists them."""
    text = read_text_any(path)
    if Path(path).suffix.lower() != ".json":            # Plasma: one WallpaperSource per desktop/screen
        out = {}
        for i, m in enumerate(re.finditer(r"^WallpaperSource=(.+)$", text, re.M)):
            src = m.group(1).strip()
            if src.startswith("file://"):
                from urllib.parse import unquote, urlparse
                src = unquote(urlparse(src).path)
            out[f"Screen{i}"] = src
        return out
    sel = _find_dict(json.loads(text), "selectedwallpapers") or {}
    return {mon: e["file"] for mon, e in sel.items() if isinstance(e, dict) and e.get("file")}


def wpe_monitor_label(key, i):
    m = re.search(r"DISPLAY#([^#]+)#", key)
    return f"Monitor {i + 1}" + (f" ({m.group(1)})" if m else "")


def wpe_pick(selected, monitor=""):
    """(monitor, file) to follow: the chosen monitor if it's there, else the first one."""
    if monitor in selected:
        return monitor, selected[monitor]
    for mon, f in selected.items():
        return mon, f
    return None, None


def wpe_wallpaper_info(file):
    """Title, type and the best image to take colors from for a wallpaper file."""
    p = Path(file)
    folder = p.parent if p.suffix else p
    try:
        proj = json.loads(read_text_any(folder / "project.json"))
    except (OSError, ValueError):
        proj = {}
    cands = []
    if p.suffix.lower() in IMAGE_EXTS:
        cands.append(p)                                   # an image wallpaper: use it at full size
    if proj.get("preview"):
        cands.append(folder / proj["preview"])
    cands += [folder / f"preview{ext}" for ext in (".jpg", ".png", ".gif", ".webp")]
    image = next((c for c in cands if c.is_file()), None)
    return {"title": str(proj.get("title") or folder.name), "type": str(proj.get("type") or "").lower(),
            "image": image, "folder": folder}


class WallpaperEngineWatcher(QObject):
    """Rebuilds the palette whenever the Wallpaper Engine wallpaper changes and applies it."""
    finished = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.enabled = False
        self.conf = dict(WPE_DEFAULTS)
        self.path = None
        self.path_checked = 0.0
        self.stamp = None
        self.busy = False
        self.again = False
        self.timer = QTimer(self)
        self.timer.setInterval(3000)
        self.timer.timeout.connect(self.check)
        self.finished.connect(self.on_finished)

    def configure(self, s):
        conf = dict(s.get("wpe") or WPE_DEFAULTS)
        on = bool(conf.get("enabled"))
        changed = {k: conf.get(k) for k in ("monitor", "light", "config", "last")} != \
            {k: self.conf.get(k) for k in ("monitor", "light", "config", "last")}
        self.conf = conf
        if on != self.enabled:
            self.enabled = on
            if on:
                self.timer.start()
            else:
                self.timer.stop()
        if on and changed:
            self.stamp = None                           # settings changed: look again now
            self.check()

    def check(self):
        if not self.enabled:
            return
        now = time.monotonic()
        if self.path is None or self.conf.get("config") or now - self.path_checked > 60:
            self.path, self.path_checked = find_wpe_config({"wpe": self.conf}), now
        if self.path is None:
            write_wpe_status({"state": "missing"})
            return
        stamp = (str(self.path), _mtime(self.path), self.conf.get("monitor"), self.conf.get("light"),
                 self.conf.get("last"))
        if stamp == self.stamp:
            return
        self.stamp = stamp
        if self.busy:
            self.again = True
            return
        self.busy = True
        threading.Thread(target=self.work, args=(self.path, dict(self.conf)), daemon=True).start()

    def work(self, path, conf):
        try:
            monitor, file = wpe_pick(wpe_selected(path), conf.get("monitor", ""))
            if not file:
                write_wpe_status({"state": "none", "config": str(path)})
                return
            if file == conf.get("last"):
                return                                    # already matched (e.g. after a restart)
            info = wpe_wallpaper_info(file)
            if not info["image"]:
                write_wpe_status({"state": "error", "config": str(path), "title": info["title"],
                                  "message": "this wallpaper has no preview image to take colors from"})
                return
            p = palette_from_wallpaper(info["image"], conf.get("light", False))
            p["name"] = f"Wallpaper Engine: {info['title']}"
            with APPLY_LOCK:
                s = load_settings()
                s["palette"] = p
                s["wpe"]["last"] = file
                album_on = s["album"].get("enabled") and album_active()
                if not album_on:                          # album-art mode goes back to this palette later
                    run = dict(s, targets=dict(s["targets"], wallpaper=False))   # Wallpaper Engine draws it
                    apply_all(run, print)
                    s.update({k: v for k, v in run.items() if k != "targets"})
                save_settings(s)
            write_wpe_status({"state": "on", "config": str(path), "title": info["title"], "monitor": monitor,
                              "type": info["type"], "palette": p, "time": time.time()})
        except Exception as e:
            print(f"Wallpaper Engine: {e}", file=sys.stderr)
            write_wpe_status({"state": "error", "config": str(path), "message": str(e)})
        finally:
            self.finished.emit()

    def on_finished(self):
        self.busy = False
        if self.again:
            self.again = False
            self.stamp = None
            self.check()


def write_wpe_status(st):
    try:
        WPE_STATUS_FILE.parent.mkdir(parents=True, exist_ok=True)
        WPE_STATUS_FILE.write_text(json.dumps(st), encoding="utf-8")
    except OSError:
        pass


def album_active():
    try:
        return json.loads(ALBUM_STATUS_FILE.read_text(encoding="utf-8")).get("state") == "on"
    except (OSError, ValueError):
        return False


class AlbumArtWatcher(QObject):
    """Recolors the album-art targets whenever a new cover starts playing."""
    finished = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.enabled = False
        self.last_art = None
        self.active = False
        self.idle_since = None
        self.busy = False
        self.pending = None
        self.media = MediaSource(2.0, self)
        self.media.updated.connect(self.on_np)
        self.finished.connect(self.on_finished)

    def set_enabled(self, on):
        if on == self.enabled:
            return
        self.enabled = on
        if on:
            self.last_art = None
            self.media.start()
        else:
            self.media.stop()
            if self.active:
                self.run(None)

    def on_np(self, np):
        if not self.enabled:
            return
        if np and np["status"] == "Playing" and np["art"]:
            self.idle_since = None
            if np["art"] != self.last_art:
                self.last_art = np["art"]
                self.run(np)
        elif self.active:
            self.idle_since = self.idle_since or time.monotonic()
            s = load_settings()
            if s["album"].get("revert", True) and time.monotonic() - self.idle_since > 15:
                self.last_art = None
                self.run(None)

    def run(self, np):
        """np=None means go back to the user's own theme."""
        if self.busy:
            self.pending = ("np", np)
            return
        self.busy = True
        threading.Thread(target=self.work, args=(np,), daemon=True).start()

    def work(self, np):
        try:
            s = load_settings()
            keys = s["album"].get("targets", [])
            if np is None:
                p = s["palette"]
                status = {"state": "off", "time": time.time()}
            else:
                path = fetch_art(np["art"])
                if not path:
                    raise RuntimeError("couldn't get the album art")
                p = palette_from_wallpaper(path, s["album"].get("light", False))
                p["name"] = f"♪ {np['title'] or 'Now playing'}"
                status = {"state": "on", "title": np["title"], "artist": np["artist"], "time": time.time(),
                          "palette": p}
            with APPLY_LOCK:
                apply_targets(p, s, keys, print)
                save_bookkeeping(s)
            self.active = np is not None
            ALBUM_STATUS_FILE.write_text(json.dumps(status), encoding="utf-8")
        except Exception as e:
            print(f"album-art mode: {e}", file=sys.stderr)
        finally:
            self.finished.emit()

    def on_finished(self):
        self.busy = False
        if self.pending:
            _, np = self.pending
            self.pending = None
            if self.enabled or np is None:
                self.run(np)


class Service(QObject):
    """Background process: tray icon + album-art mode. Exits when neither is switched on."""

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.tray = None
        self.menu = None
        self.stamp = None
        self.album = AlbumArtWatcher(self)
        self.wpe = WallpaperEngineWatcher(self)
        self.timer = QTimer(self)
        self.timer.setInterval(1500)
        self.timer.timeout.connect(self.sync)
        self.timer.start()
        self.sync()

    def sync(self):
        stamp = (_mtime(SETTINGS_FILE), _mtime(LIVE_PALETTE_FILE))
        if stamp == self.stamp:
            return
        self.stamp = stamp
        s = load_settings()
        if not service_wanted(s):
            self.album.set_enabled(False)
            self.wpe.configure({"wpe": dict(WPE_DEFAULTS)})
            QTimer.singleShot(3000 if self.album.busy or self.wpe.busy else 0, self.app.quit)
            return
        self.album.set_enabled(bool(s["album"].get("enabled")))
        self.wpe.configure(s)
        if s.get("tray") and not QSystemTrayIcon.isSystemTrayAvailable():
            self.stamp = None           # the panel's tray isn't up yet (e.g. right after login) - retry
            return
        if s.get("tray"):
            if self.tray is None:
                self.tray = QSystemTrayIcon(self)
                self.tray.activated.connect(self.on_activated)
            self.tray.setIcon(palette_icon(read_live_palette(s["palette"])))
            prof = s.get("current_profile")
            self.tray.setToolTip("WetPaint" + (f" — {prof}" if prof else "") + f"\n{s['palette'].get('name', '')}")
            self.build_menu(s)
            self.tray.show()
        elif self.tray is not None:
            self.tray.hide()
            self.tray.deleteLater()
            self.tray = None

    def build_menu(self, s):
        m = QMenu()
        m.addAction("Open WetPaint").triggered.connect(open_app)
        m.addSeparator()
        pm = m.addMenu("Profiles")
        if s["profiles"]:
            for x in s["profiles"]:
                a = pm.addAction(x["name"].replace("&", "&&"))
                a.setCheckable(True)
                a.setChecked(x["name"] == s.get("current_profile"))
                a.triggered.connect(lambda *_, n=x["name"]: self.in_background(self.do_profile, n))
            pm.addSeparator()
            pm.addAction("Next profile").triggered.connect(
                lambda *_: self.in_background(self.do_profile, None))
        else:
            pm.addAction("No profiles yet - save one in WetPaint").setEnabled(False)
        tm = m.addMenu("Themes")
        for name in PRESETS:
            tm.addAction(name).triggered.connect(lambda *_, n=name: self.in_background(self.do_theme, n, False))
        users = list_user_themes()
        if users:
            tm.addSeparator()
            for name in users:
                tm.addAction(f"★ {name}").triggered.connect(
                    lambda *_, n=name: self.in_background(self.do_theme, n, True))
        a = m.addAction("Match album art")
        a.setCheckable(True)
        a.setChecked(bool(s["album"].get("enabled")))
        a.toggled.connect(self.toggle_album)
        a = m.addAction("Match Wallpaper Engine")
        a.setCheckable(True)
        a.setChecked(bool(s["wpe"].get("enabled")))
        a.toggled.connect(self.toggle_wpe)
        m.addSeparator()
        m.addAction("Apply my theme again").triggered.connect(
            lambda *_: self.in_background(lambda: apply_all(load_settings(), print)))
        m.addAction("Stop widgets, visualizers && panels").triggered.connect(
            lambda *_: stop_everything(load_settings()))
        m.addSeparator()
        m.addAction("Hide tray icon").triggered.connect(self.hide_tray)
        self.menu = m
        self.tray.setContextMenu(m)

    def on_activated(self, reason):
        if reason == QSystemTrayIcon.Trigger:
            open_app()
        elif reason == QSystemTrayIcon.MiddleClick:
            self.in_background(self.do_profile, None)

    def in_background(self, fn, *args):
        threading.Thread(target=lambda: self._guard(fn, *args), daemon=True).start()

    @staticmethod
    def _guard(fn, *args):
        try:
            with APPLY_LOCK:
                fn(*args)
        except Exception as e:
            notify("WetPaint", str(e))

    @staticmethod
    def do_profile(name):
        s = load_settings()
        name = name or next_profile_name(s)
        if not name:
            notify("WetPaint", "You haven't saved any profiles yet.")
            return
        switch_profile(s, name, print)
        notify(f"Profile: {name}")

    @staticmethod
    def do_theme(name, user):
        s = load_settings()
        s["palette"] = load_user_theme(name) if user else copy.deepcopy(PRESETS[name])
        apply_all(s, print)
        save_settings(s)

    @staticmethod
    def toggle_album(on):
        s = load_settings()
        s["album"]["enabled"] = on
        save_settings(s)
        update_autostart(s)

    @staticmethod
    def toggle_wpe(on):
        s = load_settings()
        s["wpe"].update(enabled=on, last="")
        save_settings(s)
        update_autostart(s)

    @staticmethod
    def hide_tray():
        s = load_settings()
        s["tray"] = False
        save_settings(s)
        update_autostart(s)


def open_app():
    subprocess.Popen(self_command(), **QUIET,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def run_service():
    if tf_pids("--service"):
        return
    app = QApplication(sys.argv[:1])
    app.setApplicationName("ThemeForge")
    app.setDesktopFileName("themeforge")
    app.setQuitOnLastWindowClosed(False)
    svc = Service(app)
    signal.signal(signal.SIGTERM, lambda *_: app.quit())
    signal.signal(signal.SIGINT, lambda *_: app.quit())
    tick = QTimer()
    tick.start(300)
    tick.timeout.connect(lambda: None)
    app.exec()
    svc.album.set_enabled(False)


# ════════════════════════════════════════════════════════════════════
#  GUI
# ════════════════════════════════════════════════════════════════════

def app_qss(p):
    bg, sf, fg, mu, ac = (p[k] for k in ("background", "surface", "foreground", "muted", "accent"))
    sel_fg, view, line = best_text(ac, p), kde_view_color(p), mix(sf, fg, 0.12)
    return f"""
    QWidget {{ background: {bg}; color: {fg}; font-size: 10pt; }}
    QLabel#title {{ font-size: 18pt; font-weight: bold; }}
    QLabel#muted, QLabel#hint {{ color: {mu}; }}
    QLabel#warn {{ color: {p["ansi"][3]}; }}
    QLabel#section {{ color: {mu}; font-weight: bold; letter-spacing: 1px; padding-top: 6px; }}
    QLabel#thumb {{ background: {view}; border: 1px dashed {line}; border-radius: 6px; color: {mu}; }}
    QTabWidget::pane {{ border: 1px solid {sf}; border-radius: 8px; top: -1px; }}
    QTabBar::tab {{ background: transparent; color: {mu}; padding: 8px 18px; border: none;
                    border-bottom: 2px solid transparent; font-weight: bold; }}
    QTabBar::tab:selected {{ color: {fg}; border-bottom: 2px solid {ac}; }}
    QTabBar::tab:hover {{ color: {fg}; }}
    QPushButton, QToolButton {{ background: {sf}; color: {fg}; border: 1px solid {line};
                                border-radius: 6px; padding: 6px 12px; }}
    QPushButton:hover, QToolButton:hover {{ border-color: {ac}; }}
    QPushButton:disabled {{ color: {mu}; }}
    QPushButton#primary {{ background: {ac}; color: {sel_fg}; border: none; font-weight: bold; padding: 7px 16px; }}
    QPushButton#primary:hover {{ background: {mix(ac, fg, 0.15)}; }}
    QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit, QListWidget {{
        background: {view}; border: 1px solid {line}; border-radius: 6px; padding: 4px 6px;
        selection-background-color: {ac}; selection-color: {sel_fg}; }}
    QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{ min-height: 22px; }}
    QLineEdit:focus, QSpinBox:focus, QComboBox:focus {{ border-color: {ac}; }}
    QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled,
    QCheckBox:disabled {{ color: {mu}; }}
    QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid {mix(line, fg, 0.35)};
                           border-radius: 4px; background: {view}; }}
    QCheckBox::indicator:checked {{ background: {ac}; border-color: {ac}; }}
    QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
    QScrollBar::handle:vertical {{ background: {line}; border-radius: 5px; min-height: 30px; }}
    QScrollBar::handle:vertical:hover {{ background: {mu}; }}
    QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 0; }}
    QScrollBar::handle:horizontal {{ background: {line}; border-radius: 5px; min-width: 30px; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
    QComboBox QAbstractItemView {{ background: {sf}; border: 1px solid {line}; }}
    QListWidget::item {{ padding: 6px; border-radius: 4px; }}
    QListWidget::item:selected {{ background: {ac}; color: {sel_fg}; }}
    QGroupBox {{ border: 1px solid {sf}; border-radius: 8px; margin-top: 16px; padding: 12px 10px 10px 10px; }}
    QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; color: {mu}; font-weight: bold; }}
    QScrollArea {{ border: none; }}
    QSplitter::handle {{ background: {bg}; width: 8px; }}
    QMenu {{ background: {sf}; border: 1px solid {line}; padding: 4px; }}
    QMenu::item {{ padding: 6px 18px; border-radius: 4px; }}
    QMenu::item:selected {{ background: {ac}; color: {sel_fg}; }}
    QStatusBar {{ color: {mu}; }}
    QFrame#banner {{ background: {mix(bg, ac, 0.18)}; border: 1px solid {mix(bg, ac, 0.45)};
                     border-radius: 8px; }}
    QFrame#banner QLabel {{ background: transparent; }}
    QCheckBox {{ spacing: 8px; }}
    """


def section_label(text):
    lbl = QLabel(text.upper())
    lbl.setObjectName("section")
    return lbl


def hint_label(text):
    lbl = QLabel(text)
    lbl.setObjectName("hint")
    lbl.setWordWrap(True)
    return lbl


def spin(lo, hi, suffix=""):
    s = QSpinBox()
    s.setRange(lo, hi)
    s.setSuffix(suffix)
    return s


def color_icon(h):
    pm = QPixmap(14, 14)
    pm.fill(QColor(h))
    return QIcon(pm)


class SwatchButton(QPushButton):
    colorPicked = Signal(str)

    def __init__(self, color="#000000", compact=False):
        super().__init__()
        self.compact = compact
        self.color = color
        self.setCursor(Qt.PointingHandCursor)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.clicked.connect(self.pick)
        self.customContextMenuRequested.connect(self.menu)
        if compact:
            self.setFixedSize(38, 30)
        self.set_color(color)

    def set_color(self, c):
        self.color = c
        self.setText("" if self.compact else c)
        self.setToolTip(f"{c}\nClick to change · right-click to type or copy hex")
        edge = mix(c, "#808080", 0.4)
        self.setStyleSheet(
            f"QPushButton {{ background: {c}; color: {text_on(c)}; border: 1px solid {edge};"
            f" border-radius: 6px; padding: 6px 8px; font-family: monospace; }}"
            f" QPushButton:hover {{ border: 2px solid {text_on(c)}; }}")

    def pick(self):
        col = QColorDialog.getColor(QColor(self.color), self, "Pick a color")
        if col.isValid():
            self._emit(col.name())

    def _emit(self, c):
        self.set_color(c)
        self.colorPicked.emit(c)

    def menu(self, pos):
        m = QMenu(self)
        a_hex = m.addAction("Type a hex value…")
        a_copy = m.addAction("Copy hex")
        act = m.exec(self.mapToGlobal(pos))
        if act == a_hex:
            txt, ok = QInputDialog.getText(self, "Hex color", "Color (#rrggbb):", text=self.color)
            if ok and valid_hex(txt):
                self._emit(norm_hex(txt))
        elif act == a_copy:
            QApplication.clipboard().setText(self.color)


# ── palette preview (mock KDE window + kitty running cava) ─────────

class PalettePreview(QWidget):
    def __init__(self):
        super().__init__()
        self.pal = None
        self.t = 0.0
        self.setMinimumSize(440, 520)
        self.timer = QTimer(self)
        self.timer.setInterval(50)
        self.timer.timeout.connect(self.tick)

    def set_palette(self, p):
        self.pal = p
        self.update()

    def showEvent(self, e):
        self.timer.start()
        super().showEvent(e)

    def hideEvent(self, e):
        self.timer.stop()
        super().hideEvent(e)

    def tick(self):
        self.t += 0.05
        self.update()

    def paintEvent(self, e):
        if not self.pal:
            return
        p = self.pal
        qp = QPainter(self)
        qp.setRenderHint(QPainter.Antialiasing)
        qp.fillRect(self.rect(), QColor(mix(p["background"], "#000000", 0.35)))
        r = QRectF(self.rect()).adjusted(14, 14, -14, -14)
        kh = r.height() * 0.47
        self.draw_kde(qp, QRectF(r.left(), r.top(), r.width(), kh), p)
        self.draw_term(qp, QRectF(r.left(), r.top() + kh + 14, r.width(), r.height() - kh - 14), p)
        qp.end()

    @staticmethod
    def _font(size, bold=False):
        f = QFont()
        f.setPointSizeF(size)
        f.setBold(bold)
        return f

    def draw_kde(self, qp, r, p):
        bg, sf, fg, mu, ac = (p[k] for k in ("background", "surface", "foreground", "muted", "accent"))
        an, sel_fg, view = p["ansi"], best_text(ac, p), kde_view_color(p)
        qp.save()
        clip = QPainterPath()
        clip.addRoundedRect(r, 9, 9)
        qp.setClipPath(clip)
        qp.fillRect(r, QColor(bg))

        tb = QRectF(r.left(), r.top(), r.width(), 32)
        qp.fillRect(tb, QColor(mix(bg, sf, 0.5)))
        qp.setFont(self._font(9, True))
        qp.setPen(QColor(fg))
        qp.drawText(tb, Qt.AlignCenter, "Home — Dolphin")
        for i, col in enumerate((mu, mu, an[1])):
            qp.setPen(Qt.NoPen)
            qp.setBrush(QColor(col))
            qp.drawEllipse(QPointF(tb.right() - 18 - (2 - i) * 20, tb.center().y()), 6, 6)

        sb = QRectF(r.left(), tb.bottom(), r.width() * 0.3, r.height() - 32)
        qp.setFont(self._font(7.5, True))
        qp.setPen(QColor(mu))
        qp.drawText(QRectF(sb.left() + 14, sb.top() + 8, sb.width(), 18), Qt.AlignVCenter, "PLACES")
        qp.setFont(self._font(9))
        y = sb.top() + 30
        for i, name in enumerate(["Home", "Desktop", "Documents", "Downloads", "Music", "Pictures"]):
            if y + 26 > sb.bottom():
                break
            row = QRectF(sb.left() + 6, y, sb.width() - 12, 25)
            if i == 0:
                qp.setPen(Qt.NoPen)
                qp.setBrush(QColor(ac))
                qp.drawRoundedRect(row, 5, 5)
            qp.setPen(Qt.NoPen)
            qp.setBrush(QColor(sel_fg if i == 0 else p["accent2"]))
            qp.drawRoundedRect(QRectF(row.left() + 8, row.center().y() - 5, 10, 10), 2, 2)
            qp.setPen(QColor(sel_fg if i == 0 else fg))
            qp.drawText(row.adjusted(26, 0, 0, 0), Qt.AlignVCenter, name)
            y += 27

        va = QRectF(sb.right(), tb.bottom(), r.width() - sb.width(), r.height() - 32)
        qp.fillRect(va, QColor(view))
        qp.setPen(QColor(mix(view, fg, 0.12)))
        qp.drawLine(QPointF(va.left(), va.top()), QPointF(va.left(), va.bottom()))
        qp.setFont(self._font(12, True))
        qp.setPen(QColor(fg))
        qp.drawText(QRectF(va.left() + 16, va.top() + 8, va.width(), 24), Qt.AlignVCenter, "Home")
        qp.setFont(self._font(8.5))
        qp.setPen(QColor(mu))
        qp.drawText(QRectF(va.left() + 16, va.top() + 30, va.width(), 18), Qt.AlignVCenter,
                    "4 folders · 3 files")
        files = [("Documents", True), ("Games", True), ("Music", True), ("Pictures", True),
                 ("notes.md", False), ("build.sh", False), ("wall.png", False)]
        y = va.top() + 54
        qp.setFont(self._font(9))
        bottom_ui = va.bottom() - 52
        for i, (name, folder) in enumerate(files):
            if y + 24 > bottom_ui:
                break
            row = QRectF(va.left() + 8, y, va.width() - 16, 23)
            if i == 2:
                qp.setPen(Qt.NoPen)
                qp.setBrush(QColor(mix(view, ac, 0.18)))
                qp.drawRoundedRect(row, 4, 4)
            elif i % 2:
                qp.fillRect(row, QColor(mix(view, fg, 0.03)))
            qp.setPen(Qt.NoPen)
            qp.setBrush(QColor(ac if folder else mu))
            qp.drawRoundedRect(QRectF(row.left() + 8, row.center().y() - 6, 14, 12), 2, 2)
            qp.setPen(QColor(fg))
            qp.drawText(row.adjusted(32, 0, 0, 0), Qt.AlignVCenter, name)
            y += 24

        track = QRectF(va.left() + 16, va.bottom() - 44, va.width() * 0.42, 6)
        qp.setPen(Qt.NoPen)
        qp.setBrush(QColor(mix(view, fg, 0.12)))
        qp.drawRoundedRect(track, 3, 3)
        qp.setBrush(QColor(ac))
        qp.drawRoundedRect(QRectF(track.left(), track.top(), track.width() * 0.62, 6), 3, 3)
        qp.setFont(self._font(9))
        for label, fill, txt, x in (("Cancel", sf, fg, va.right() - 176), ("Apply", ac, sel_fg, va.right() - 90)):
            btn = QRectF(x, va.bottom() - 36, 76, 26)
            qp.setPen(QPen(QColor(mix(fill, fg, 0.15)), 1))
            qp.setBrush(QColor(fill))
            qp.drawRoundedRect(btn, 5, 5)
            qp.setPen(QColor(txt))
            qp.drawText(btn, Qt.AlignCenter, label)
        qp.restore()
        qp.setPen(QPen(QColor(mix(bg, fg, 0.15)), 1))
        qp.setBrush(Qt.NoBrush)
        qp.drawRoundedRect(r, 9, 9)

    def draw_term(self, qp, r, p):
        bg, sf, fg, mu, ac = (p[k] for k in ("background", "surface", "foreground", "muted", "accent"))
        an = p["ansi"]
        qp.save()
        clip = QPainterPath()
        clip.addRoundedRect(r, 9, 9)
        qp.setClipPath(clip)
        qp.fillRect(r, QColor(bg))

        mono = QFontDatabase.systemFont(QFontDatabase.FixedFont)
        mono.setPointSizeF(9.5)
        qp.setFont(mono)
        fm = QFontMetricsF(mono)
        for i, (label, fill, txt) in enumerate(((" 1  ~ ", ac, best_text(ac, p)), (" 2  cava ", sf, mu))):
            tab = QRectF(r.left() + i * 104, r.top(), 104, 24)
            qp.fillRect(tab, QColor(fill))
            qp.setPen(QColor(txt))
            qp.drawText(tab, Qt.AlignCenter, label.strip())

        lines = [
            [(an[2], "user@nobara"), (fg, ":"), (an[4], "~"), (fg, "$ ls")],
            [(an[4], "Documents  "), (an[4], "Music  "), (an[2], "build.sh  "), (fg, "notes.md  "),
             (an[5], "wall.png  "), (an[6], "link")],
            [(an[2], "user@nobara"), (fg, ":"), (an[4], "~"), (fg, "$ git status")],
            [(an[2], "  modified:   themeforge.py")],
            [(an[1], "  deleted:    old-theme.conf")],
            [(an[3], "warning: "), (fg, "2 files changed  "), (mu, "# comment")],
        ]
        x0, lh = r.left() + 12, fm.height() + 2
        y = r.top() + 24 + 10 + fm.ascent()
        for segs in lines:
            if y > r.bottom() - 70:
                break
            x = x0
            for col, txt in segs:
                qp.setPen(QColor(col))
                qp.drawText(QPointF(x, y), txt)
                x += fm.horizontalAdvance(txt)
            y += lh
        sw = (r.width() - 24) / 16
        top = y - fm.ascent() + 2
        for i, c in enumerate(an):
            qp.fillRect(QRectF(x0 + i * sw, top, sw - 3, 14), QColor(c))
        # cava
        ca = QRectF(r.left() + 12, top + 26, r.width() - 24, r.bottom() - 10 - (top + 26))
        if ca.height() > 16:
            n, gap = 36, 3
            bw = (ca.width() - gap * (n - 1)) / n
            grad = QLinearGradient(0, ca.bottom(), 0, ca.top())
            g = p["gradient"]
            if len(g) == 1:
                grad.setColorAt(0, QColor(g[0]))
                grad.setColorAt(1, QColor(g[0]))
            else:
                for i, c in enumerate(g):
                    grad.setColorAt(i / (len(g) - 1), QColor(c))
            brush = QBrush(grad)
            for i in range(n):
                v = (0.5 + 0.25 * math.sin(self.t * 3 + i * 0.45)
                     + 0.25 * math.sin(self.t * 5.3 - i * 0.8) * math.cos(self.t * 1.7 + i * 0.2))
                v *= 1 - 0.4 * abs(i / n - 0.3)
                h = max(2.0, clamp(v) * ca.height())
                qp.fillRect(QRectF(ca.left() + i * (bw + gap), ca.bottom() - h, bw, h), brush)
        qp.restore()
        qp.setPen(QPen(QColor(mix(bg, fg, 0.15)), 1))
        qp.setBrush(Qt.NoBrush)
        qp.drawRoundedRect(r, 9, 9)


# ── widget preview ─────────────────────────────────────────────────

class WidgetPreview(QWidget):
    def __init__(self):
        super().__init__()
        self.w = None
        self.pal = None
        self.wall = None
        self.wall_path = None
        self.setMinimumSize(360, 420)
        t = QTimer(self)
        t.setInterval(1000)
        t.timeout.connect(self.update)
        t.start()

    def set_data(self, w, p, wallpaper):
        self.w, self.pal = w, p
        if wallpaper != self.wall_path:
            self.wall_path = wallpaper
            self.wall = QPixmap(wallpaper) if wallpaper and Path(wallpaper).exists() else None
        self.update()

    def font(self, size, bold=False):
        f = QFont(self.w["font"])
        f.setPointSizeF(max(1, size))
        f.setBold(bold)
        return f

    def row_h(self, row):
        base = QFontMetricsF(self.font(self.w["font_size"])).height()
        kind = row[0]
        if kind == "text":
            return QFontMetricsF(self.font(row[3], row[4])).height()
        if kind == "kv":
            return base
        if kind == "bar":
            return 12
        if kind == "graph":
            return 32
        if kind == "hr":
            return 9
        if kind == "space":
            return base * row[1]
        if kind == "mono":
            return QFontMetricsF(self.mono(row[2])).height()
        return 0

    @staticmethod
    def mono(size):
        f = QFontDatabase.systemFont(QFontDatabase.FixedFont)
        f.setPointSizeF(max(1, size))
        return f

    def paintEvent(self, e):
        qp = QPainter(self)
        qp.setRenderHint(QPainter.Antialiasing)
        r = self.rect()
        p = self.pal
        if not p:
            return
        if self.wall and not self.wall.isNull():
            sc = self.wall.scaled(r.size(), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            qp.drawPixmap(0, 0, sc, (sc.width() - r.width()) // 2, (sc.height() - r.height()) // 2,
                          r.width(), r.height())
        else:
            g = QLinearGradient(0, 0, r.width(), r.height())
            g.setColorAt(0, QColor(mix(p["background"], "#000000", 0.3)))
            g.setColorAt(1, QColor(mix(p["surface"], p["accent"], 0.3)))
            qp.fillRect(r, g)
        if not self.w:
            qp.setPen(QColor(p["foreground"]))
            qp.drawText(r, Qt.AlignCenter, "Create or pick a widget")
            return
        w = self.w
        rows = [row for b in w["blocks"] for row in preview_rows(b, w, p)]
        heights = [self.row_h(row) for row in rows]
        pad, inner = w["padding"], w["width"]
        pw, ph = inner + 2 * pad, max(sum(heights), 10) + 2 * pad
        scale = min(1.0, (r.width() - 24) / pw, (r.height() - 24) / ph)
        vert, horiz = w["alignment"].split("_")
        m = 12
        px = {"left": m, "middle": (r.width() - pw * scale) / 2, "right": r.width() - m - pw * scale}[horiz]
        py = {"top": m, "middle": (r.height() - ph * scale) / 2, "bottom": r.height() - m - ph * scale}[vert]
        qp.save()
        qp.translate(px, py)
        qp.scale(scale, scale)
        bgc = QColor(p["background"])
        bgc.setAlpha(round(w["opacity"] * 2.55))
        qp.fillRect(QRectF(0, 0, pw, ph), bgc)
        if w["opacity"] == 0:
            qp.setPen(QPen(QColor(mix(p["foreground"], p["background"], 0.5)), 1, Qt.DashLine))
            qp.setBrush(Qt.NoBrush)
            qp.drawRect(QRectF(0, 0, pw, ph))
        y = pad
        for row, h in zip(rows, heights):
            self.draw_row(qp, row, QRectF(pad, y, inner, h))
            y += h
        qp.restore()

    def draw_row(self, qp, row, rect):
        p, w = self.pal, self.w
        kind = row[0]
        align = {"left": Qt.AlignLeft, "center": Qt.AlignHCenter, "right": Qt.AlignRight}
        if kind == "text":
            _, text, role, size, bold, al = row
            qp.setFont(self.font(size, bold))
            qp.setPen(QColor(role_color(p, role)))
            qp.drawText(rect, align.get(al, Qt.AlignLeft) | Qt.AlignVCenter, text)
        elif kind == "mono":
            _, segs, size, al = row
            f = self.mono(size)
            fm = QFontMetricsF(f)
            qp.setFont(f)
            total = sum(fm.horizontalAdvance(t) for t, _ in segs)
            x = {"center": rect.left() + (rect.width() - total) / 2,
                 "right": rect.right() - total}.get(al, rect.left())
            y = rect.top() + fm.ascent()
            for text, role in segs:
                qp.setPen(QColor(role_color(p, role)))
                qp.drawText(QPointF(x, y), text)
                x += fm.horizontalAdvance(text)
        elif kind == "kv":
            _, label, value, lr, vr = row
            qp.setFont(self.font(w["font_size"]))
            qp.setPen(QColor(role_color(p, lr)))
            qp.drawText(rect, Qt.AlignLeft | Qt.AlignVCenter, label)
            qp.setPen(QColor(role_color(p, vr)))
            qp.drawText(rect, Qt.AlignRight | Qt.AlignVCenter, value)
        elif kind == "bar":
            _, frac, role = row
            col = role_color(p, role)
            track = QRectF(rect.left(), rect.top() + 3, rect.width(), 6)
            qp.fillRect(track, QColor(mix(col, p["background"], 0.75)))
            qp.fillRect(QRectF(track.left(), track.top(), track.width() * frac, 6), QColor(col))
        elif kind == "graph":
            _, seed, role = row
            rnd = random.Random(seed)
            n, vals, v = 48, [], 0.3
            for _ in range(n):
                v = clamp(v + rnd.uniform(-0.18, 0.18), 0.05, 0.95)
                vals.append(v)
            gr = QRectF(rect.left(), rect.top() + 2, rect.width(), rect.height() - 4)
            path = QPainterPath(QPointF(gr.left(), gr.bottom()))
            for i, v in enumerate(vals):
                path.lineTo(gr.left() + gr.width() * i / (n - 1), gr.bottom() - v * gr.height())
            path.lineTo(gr.right(), gr.bottom())
            path.closeSubpath()
            grad = QLinearGradient(0, gr.bottom(), 0, gr.top())
            grad.setColorAt(0, QColor(role_color(p, role)))
            grad.setColorAt(1, QColor(p["accent"] if role == "accent2" else p["accent2"]))
            qp.fillPath(path, QBrush(grad))
        elif kind == "hr":
            qp.setPen(QPen(QColor(role_color(p, row[1])), 1))
            y = rect.center().y()
            qp.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))


# ── Colors tab ─────────────────────────────────────────────────────

class ColorsTab(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        outer = QHBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFixedWidth(480)
        panel = QWidget()
        col = QVBoxLayout(panel)
        col.setContentsMargins(4, 4, 12, 4)
        col.setSizeConstraint(QVBoxLayout.SetMinimumSize)

        gb = QGroupBox("Start from a wallpaper")
        g = QGridLayout(gb)
        self.thumb = QLabel("No image yet")
        self.thumb.setObjectName("thumb")
        self.thumb.setAlignment(Qt.AlignCenter)
        self.thumb.setFixedSize(208, 117)
        g.addWidget(self.thumb, 0, 0, 4, 1)
        b_choose = QPushButton("Choose image…")
        b_choose.clicked.connect(self.choose_wallpaper)
        b_dark = QPushButton("Generate dark theme")
        b_dark.clicked.connect(lambda *_: self.generate(False))
        b_light = QPushButton("Generate light theme")
        b_light.clicked.connect(lambda *_: self.generate(True))
        g.addWidget(b_choose, 0, 1)
        g.addWidget(b_dark, 1, 1)
        g.addWidget(b_light, 2, 1)
        self.set_wall = QCheckBox("Also set it as my wallpaper")
        self.set_wall.toggled.connect(self.toggle_wall)
        g.addWidget(self.set_wall, 3, 1)
        col.addWidget(gb)

        gb = QGroupBox("Interface")
        g = QGridLayout(gb)
        self.role_btns = {}
        for i, (key, label) in enumerate(ROLES):
            btn = SwatchButton()
            btn.colorPicked.connect(lambda c, k=key: self.win.edit_palette(k, c))
            self.role_btns[key] = btn
            g.addWidget(QLabel(label), i // 2, (i % 2) * 2)
            g.addWidget(btn, i // 2, (i % 2) * 2 + 1)
        col.addWidget(gb)

        gb = QGroupBox("Terminal colors")
        g = QGridLayout(gb)
        g.setHorizontalSpacing(4)
        self.ansi_btns = []
        for j, name in enumerate(ANSI_NAMES):
            lbl = QLabel(name[:3])
            lbl.setObjectName("muted")
            lbl.setAlignment(Qt.AlignCenter)
            g.addWidget(lbl, 0, j + 1)
        for row, rname in enumerate(("Normal", "Bright")):
            lbl = QLabel(rname)
            lbl.setObjectName("muted")
            g.addWidget(lbl, row + 1, 0)
            for j in range(8):
                idx = row * 8 + j
                btn = SwatchButton(compact=True)
                btn.colorPicked.connect(lambda c, i=idx: self.win.edit_ansi(i, c))
                self.ansi_btns.append(btn)
                g.addWidget(btn, row + 1, j + 1)
        col.addWidget(gb)

        gb = QGroupBox(("Visualizer" if IS_WINDOWS else "cava") + " gradient  (bottom → top)")
        v = QVBoxLayout(gb)
        self.grad_row = QHBoxLayout()
        self.grad_row.setSpacing(4)
        v.addLayout(self.grad_row)
        row = QHBoxLayout()
        b_add = QPushButton("+ Add stop")
        b_add.clicked.connect(self.add_stop)
        b_rm = QPushButton("− Remove last")
        b_rm.clicked.connect(self.remove_stop)
        b_reset = QPushButton("Match palette")
        b_reset.clicked.connect(lambda *_: self.win.set_gradient(default_gradient(self.win.pal)))
        row.addWidget(b_add)
        row.addWidget(b_rm)
        row.addWidget(b_reset)
        row.addStretch()
        v.addLayout(row)
        v.addWidget(hint_label("Up to 8 colors. One color = solid bars."))
        col.addWidget(gb)
        col.addStretch()
        scroll.setWidget(panel)
        outer.addWidget(scroll)

        self.preview = PalettePreview()
        outer.addWidget(self.preview, 1)

    def refresh(self):
        p = self.win.pal
        for key, btn in self.role_btns.items():
            btn.set_color(p[key])
        for i, btn in enumerate(self.ansi_btns):
            btn.set_color(p["ansi"][i])
        while self.grad_row.count():
            item = self.grad_row.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for i, c in enumerate(p["gradient"]):
            btn = SwatchButton(c, compact=True)
            btn.colorPicked.connect(lambda c2, i=i: self.win.edit_gradient(i, c2))
            self.grad_row.addWidget(btn)
        self.grad_row.addStretch()
        self.set_wall.blockSignals(True)
        self.set_wall.setChecked(bool(self.win.settings["targets"].get("wallpaper")))
        self.set_wall.blockSignals(False)
        self.update_thumb()
        self.preview.set_palette(p)

    def update_thumb(self):
        wp = self.win.settings.get("wallpaper")
        if wp and Path(wp).exists():
            pm = QPixmap(wp).scaled(self.thumb.size(), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            self.thumb.setPixmap(pm.copy((pm.width() - 208) // 2, (pm.height() - 117) // 2, 208, 117))
        else:
            self.thumb.setText("No image yet")

    def toggle_wall(self, on):
        self.win.settings["targets"]["wallpaper"] = on
        self.win.targets_tab.refresh()
        self.win.schedule_save()

    def choose_wallpaper(self):
        start = HOME / "Pictures"
        path, _ = QFileDialog.getOpenFileName(self, "Choose a wallpaper", str(start if start.exists() else HOME),
                                              "Images (*.png *.jpg *.jpeg *.webp *.bmp)")
        if not path:
            return False
        self.win.settings["wallpaper"] = path
        self.update_thumb()
        self.win.widgets_tab.refresh_preview()
        self.generate(not is_dark(self.win.pal["background"]))
        return True

    def generate(self, light):
        wp = self.win.settings.get("wallpaper")
        if not wp or not Path(wp).exists():
            self.choose_wallpaper()
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            p = palette_from_wallpaper(wp, light)
        except Exception as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, "WetPaint", f"Couldn't read colors from that image:\n{e}")
            return
        QApplication.restoreOverrideCursor()
        self.win.set_palette(p)

    def add_stop(self):
        g = list(self.win.pal["gradient"])
        if len(g) < 8:
            g.append(mix(g[-1], self.win.pal["accent"], 0.5) if len(g) else self.win.pal["accent"])
            self.win.set_gradient(g)

    def remove_stop(self):
        g = list(self.win.pal["gradient"])
        if len(g) > 1:
            self.win.set_gradient(g[:-1])


# ── Widgets tab ────────────────────────────────────────────────────

class WidgetsTab(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.cur = None
        self.cur_block = None
        self.loading = False
        self.write_timer = QTimer(self)
        self.write_timer.setSingleShot(True)
        self.write_timer.setInterval(400)
        self.write_timer.timeout.connect(self.write_current)

        root = QHBoxLayout(self)
        split = QSplitter()
        root.addWidget(split)

        # left: widget list + external conky files
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.addWidget(section_label("Your widgets"))
        self.wlist = QListWidget()
        self.wlist.currentRowChanged.connect(self.select_widget)
        lv.addWidget(self.wlist, 3)
        row = QHBoxLayout()
        b_new = QToolButton()
        b_new.setText("New ▾")
        b_new.setPopupMode(QToolButton.InstantPopup)
        m = QMenu(b_new)
        for key, label in WIDGET_TEMPLATES:
            m.addAction(label.replace("&", "&&")).triggered.connect(lambda *_, k=key: self.add_widget(k))
        b_new.setMenu(m)
        b_dup = QPushButton("Duplicate")
        b_dup.clicked.connect(self.dup_widget)
        b_del = QPushButton("Delete")
        b_del.clicked.connect(self.del_widget)
        for b in (b_new, b_dup, b_del):
            row.addWidget(b)
        lv.addLayout(row)

        lv.addWidget(section_label("Existing conky configs"))
        lv.addWidget(hint_label("Recolor swaps the hex values of default_color, own_window_colour "
                                "and color0–9 for palette colors (0 text, 1 accent, 2 accent 2, 3 muted…)."))
        self.elist = QListWidget()
        self.elist.currentRowChanged.connect(self.select_ext)
        lv.addWidget(self.elist, 2)
        row = QHBoxLayout()
        b_add = QPushButton("Add…")
        b_add.clicked.connect(self.add_ext)
        b_rm = QPushButton("Remove")
        b_rm.clicked.connect(self.rm_ext)
        self.ext_toggle = QPushButton("Start")
        self.ext_toggle.clicked.connect(self.toggle_ext)
        for b in (b_add, b_rm, self.ext_toggle):
            row.addWidget(b)
        lv.addLayout(row)
        self.ext_recolor = QCheckBox("Recolor on Apply")
        self.ext_recolor.toggled.connect(lambda v: self.set_ext("recolor", v))
        self.ext_auto = QCheckBox("Start at login")
        self.ext_auto.toggled.connect(lambda v: self.set_ext("autostart", v))
        lv.addWidget(self.ext_recolor)
        lv.addWidget(self.ext_auto)
        split.addWidget(left)

        # middle: editor
        mid_scroll = QScrollArea()
        mid_scroll.setWidgetResizable(True)
        mid_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        mid = QWidget()
        mv = QVBoxLayout(mid)
        mv.setContentsMargins(4, 0, 12, 0)
        mv.setSizeConstraint(QVBoxLayout.SetMinimumSize)
        gb = QGroupBox("Widget")
        f = QFormLayout(gb)
        self.f_name = QLineEdit()
        self.f_name.textEdited.connect(lambda v: self.set_field("name", v))
        self.f_align = QComboBox()
        for k, label in ALIGNMENTS:
            self.f_align.addItem(label, k)
        self.f_align.currentIndexChanged.connect(lambda i: self.set_field("alignment", self.f_align.itemData(i)))
        self.f_gapx = spin(-4000, 4000, " px")
        self.f_gapx.valueChanged.connect(lambda v: self.set_field("gap_x", v))
        self.f_gapy = spin(-4000, 4000, " px")
        self.f_gapy.valueChanged.connect(lambda v: self.set_field("gap_y", v))
        self.f_width = spin(60, 2000, " px")
        self.f_width.valueChanged.connect(lambda v: self.set_field("width", v))
        self.f_font = QFontComboBox()
        self.f_font.currentFontChanged.connect(lambda fnt: self.set_field("font", fnt.family()))
        self.f_fsize = spin(6, 48, " pt")
        self.f_fsize.valueChanged.connect(lambda v: self.set_field("font_size", v))
        self.f_opacity = spin(0, 100, " %")
        self.f_opacity.valueChanged.connect(lambda v: self.set_field("opacity", v))
        self.f_pad = spin(0, 100, " px")
        self.f_pad.valueChanged.connect(lambda v: self.set_field("padding", v))
        self.f_interval = QDoubleSpinBox()
        self.f_interval.setRange(0.5, 60)
        self.f_interval.setSingleStep(0.5)
        self.f_interval.setSuffix(" s")
        self.f_interval.valueChanged.connect(lambda v: self.set_field("interval", v))
        self.f_auto = QCheckBox("Start this widget when I log in")
        self.f_auto.toggled.connect(self.set_autostart)
        gap_row = QHBoxLayout()
        gap_row.addWidget(self.f_gapx)
        gap_row.addWidget(QLabel("↕"))
        gap_row.addWidget(self.f_gapy)
        f.addRow("Name", self.f_name)
        f.addRow("Position", self.f_align)
        f.addRow("Offset  ↔", gap_row)
        f.addRow("Width", self.f_width)
        f.addRow("Font", self.f_font)
        f.addRow("Base size", self.f_fsize)
        f.addRow("Background", self.f_opacity)
        f.addRow("Padding", self.f_pad)
        f.addRow("Update every", self.f_interval)
        f.addRow("", self.f_auto)
        mv.addWidget(gb)

        gb = QGroupBox("Blocks  (top to bottom)")
        bv = QVBoxLayout(gb)
        self.blist = QListWidget()
        self.blist.setMinimumHeight(190)
        self.blist.currentRowChanged.connect(self.select_block)
        bv.addWidget(self.blist)
        row = QHBoxLayout()
        b_addb = QToolButton()
        b_addb.setText("Add block ▾")
        b_addb.setPopupMode(QToolButton.InstantPopup)
        m = QMenu(b_addb)
        for key, (title, _f) in BLOCK_TYPES.items():
            m.addAction(title.replace("&", "&&")).triggered.connect(lambda *_, k=key: self.add_block(k))
        b_addb.setMenu(m)
        row.addWidget(b_addb)
        for label, fn in (("↑", lambda *_: self.move_block(-1)), ("↓", lambda *_: self.move_block(1)),
                          ("Remove", self.remove_block)):
            b = QPushButton(label)
            b.clicked.connect(fn)
            row.addWidget(b)
        row.addStretch()
        bv.addLayout(row)
        mv.addWidget(gb)

        gb = QGroupBox("Block settings")
        self.bform = QFormLayout(gb)
        mv.addWidget(gb)
        mv.addStretch()
        mid_scroll.setWidget(mid)
        split.addWidget(mid_scroll)

        # right: preview + run controls
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(4, 0, 0, 0)
        self.preview = WidgetPreview()
        rv.addWidget(self.preview, 1)
        rv.addWidget(hint_label("Preview uses sample values. Run it to see the real widget — "
                                "while it's running, your edits show up on the desktop within a second."))
        row = QHBoxLayout()
        self.run_btn = QPushButton("Run on desktop")
        self.run_btn.setObjectName("primary")
        self.run_btn.clicked.connect(self.run_widget)
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.clicked.connect(self.stop_widget)
        b_cfg = QPushButton("View conky config")
        b_cfg.clicked.connect(self.view_config)
        row.addWidget(self.run_btn)
        row.addWidget(self.stop_btn)
        row.addWidget(b_cfg)
        row.addStretch()
        self.status = QLabel()
        row.addWidget(self.status)
        rv.addLayout(row)
        split.addWidget(right)
        split.setSizes([270, 430, 560])

        self.status_timer = QTimer(self)
        self.status_timer.setInterval(3000)
        self.status_timer.timeout.connect(self.refresh_status)
        self.status_timer.start()

    # ── model helpers
    @property
    def widgets(self):
        return self.win.settings["widgets"]

    @property
    def externals(self):
        return self.win.settings.setdefault("external_conky", [])

    def refresh(self):
        row = self.wlist.currentRow()
        self.wlist.blockSignals(True)
        self.wlist.clear()
        for w in self.widgets:
            self.wlist.addItem(w["name"])
        self.wlist.blockSignals(False)
        self.elist.blockSignals(True)
        self.elist.clear()
        for e in self.externals:
            self.elist.addItem(Path(e["path"]).name)
        self.elist.blockSignals(False)
        if self.widgets:
            self.wlist.setCurrentRow(min(max(row, 0), len(self.widgets) - 1))
            self.select_widget(self.wlist.currentRow())
        else:
            self.select_widget(-1)
        self.select_ext(self.elist.currentRow())
        self.refresh_status()

    def refresh_preview(self):
        self.preview.set_data(self.cur, self.win.pal, self.win.settings.get("wallpaper"))

    def changed(self):
        self.refresh_preview()
        self.write_timer.start()
        self.win.schedule_save()

    def write_current(self):
        if self.cur:
            write_widget(self.cur, self.win.pal)

    # ── widget list
    def select_widget(self, row):
        self.cur = self.widgets[row] if 0 <= row < len(self.widgets) else None
        self.loading = True
        w = self.cur
        for wdg in (self.f_name, self.f_align, self.f_gapx, self.f_gapy, self.f_width, self.f_font,
                    self.f_fsize, self.f_opacity, self.f_pad, self.f_interval, self.f_auto):
            wdg.setEnabled(w is not None)
        if w:
            self.f_name.setText(w["name"])
            self.f_align.setCurrentIndex(max(0, self.f_align.findData(w["alignment"])))
            self.f_gapx.setValue(w["gap_x"])
            self.f_gapy.setValue(w["gap_y"])
            self.f_width.setValue(w["width"])
            self.f_font.setCurrentFont(QFont(w["font"]))
            self.f_fsize.setValue(w["font_size"])
            self.f_opacity.setValue(w["opacity"])
            self.f_pad.setValue(w["padding"])
            self.f_interval.setValue(w["interval"])
            self.f_auto.setChecked(w["autostart"])
        self.loading = False
        self.refresh_blocks(0)
        self.refresh_preview()
        self.refresh_status()

    def set_field(self, key, val):
        if self.loading or not self.cur:
            return
        self.cur[key] = val
        if key == "name":
            item = self.wlist.currentItem()
            if item:
                item.setText(val)
        self.changed()

    def set_autostart(self, on):
        if self.loading or not self.cur:
            return
        self.cur["autostart"] = on
        update_autostart(self.win.settings)
        self.changed()

    def add_widget(self, kind):
        w = widget_template(kind)
        self.widgets.append(w)
        write_widget(w, self.win.pal)
        self.refresh()
        self.wlist.setCurrentRow(len(self.widgets) - 1)
        self.win.schedule_save()

    def dup_widget(self):
        if not self.cur:
            return
        w = copy.deepcopy(self.cur)
        w["id"] = uuid.uuid4().hex[:8]
        w["name"] += " copy"
        w["gap_y"] += 40
        self.widgets.append(w)
        write_widget(w, self.win.pal)
        self.refresh()
        self.wlist.setCurrentRow(len(self.widgets) - 1)
        self.win.schedule_save()

    def del_widget(self):
        if not self.cur:
            return
        if QMessageBox.question(self, "Delete widget", f"Delete “{self.cur['name']}”?") != QMessageBox.Yes:
            return
        path = widget_path(self.cur)
        stop_conky(path)
        if path.exists():
            path.unlink()
        self.widgets.remove(self.cur)
        self.cur = None
        update_autostart(self.win.settings)
        self.refresh()
        self.win.schedule_save()

    # ── blocks
    def refresh_blocks(self, select=None):
        self.blist.blockSignals(True)
        self.blist.clear()
        if self.cur:
            for b in self.cur["blocks"]:
                self.blist.addItem(block_summary(b))
        self.blist.blockSignals(False)
        n = self.blist.count()
        if n and select is not None:
            self.blist.setCurrentRow(max(0, min(select, n - 1)))
        self.select_block(self.blist.currentRow())

    def select_block(self, row):
        self.cur_block = row if self.cur and 0 <= row < len(self.cur["blocks"]) else None
        self.build_block_form()

    def build_block_form(self):
        while self.bform.rowCount():
            self.bform.removeRow(0)
        if self.cur_block is None:
            self.bform.addRow(hint_label("Add a block or pick one from the list to edit it."))
            return
        b = self.cur["blocks"][self.cur_block]
        title, fields = BLOCK_TYPES[b["type"]]
        head = QLabel(title)
        head.setStyleSheet("font-weight: bold;")
        self.bform.addRow(head)
        for key, kind, label, default, opts in fields:
            val = b.get(key, default)
            if kind == "text":
                wdg = QLineEdit(str(val))
                wdg.textEdited.connect(lambda v, k=key: self.set_block(k, v))
            elif kind == "int":
                wdg = spin(*opts)
                wdg.setValue(int(val))
                wdg.valueChanged.connect(lambda v, k=key: self.set_block(k, v))
            elif kind == "bool":
                wdg = QCheckBox()
                wdg.setChecked(bool(val))
                wdg.toggled.connect(lambda v, k=key: self.set_block(k, v))
            else:
                wdg = QComboBox()
                if kind == "role":
                    for r in COLOR_SLOTS:
                        wdg.addItem(color_icon(role_color(self.win.pal, r)), ROLE_NAMES[r], r)
                elif kind == "align":
                    for k2, l2 in TEXT_ALIGN:
                        wdg.addItem(l2, k2)
                else:
                    for o in opts:
                        wdg.addItem({"us": "US (°F)", "metric": "Metric (°C)", "c": "°C", "f": "°F"}.get(o, o.capitalize()), o)
                wdg.setCurrentIndex(max(0, wdg.findData(val)))
                wdg.currentIndexChanged.connect(lambda i, k=key, w=wdg: self.set_block(k, w.itemData(i)))
            self.bform.addRow(label, wdg)
        tips = {"text": "Conky variables work here, e.g. ${kernel} or ${nodename}.",
                "clock": "strftime codes: %H:%M 24-hour, %I:%M %p 12-hour, %S seconds.",
                "date": "strftime codes: %A weekday, %d day, %B month, %Y year.",
                "command": "Runs through the shell. Avoid { } braces — conky treats them specially.",
                "nowplaying": "Uses playerctl, so it works with Spotify, browsers, mpv and most players.",
                "weather": "From wttr.in. Use a city name, airport code, or leave blank for your IP location."}
        if b["type"] in tips:
            self.bform.addRow(hint_label(tips[b["type"]]))

    def set_block(self, key, val):
        if self.cur_block is None:
            return
        b = self.cur["blocks"][self.cur_block]
        b[key] = val
        item = self.blist.item(self.cur_block)
        if item:
            item.setText(block_summary(b))
        self.changed()

    def add_block(self, btype):
        if not self.cur:
            return
        pos = (self.cur_block + 1) if self.cur_block is not None else len(self.cur["blocks"])
        self.cur["blocks"].insert(pos, new_block(btype))
        self.refresh_blocks(pos)
        self.changed()

    def move_block(self, d):
        i = self.cur_block
        if i is None:
            return
        j = i + d
        bl = self.cur["blocks"]
        if 0 <= j < len(bl):
            bl[i], bl[j] = bl[j], bl[i]
            self.refresh_blocks(j)
            self.changed()

    def remove_block(self):
        if self.cur_block is None:
            return
        del self.cur["blocks"][self.cur_block]
        self.refresh_blocks(self.cur_block)
        self.changed()

    # ── running
    def run_widget(self):
        if not self.cur:
            return
        if not shutil.which("conky"):
            QMessageBox.information(self, "conky needed", "Widgets are drawn by conky.\n\n"
                                    "Install it with:\n    sudo dnf install conky playerctl")
            return
        path = write_widget(self.cur, self.win.pal)
        if not conky_pids(path):
            start_conky(path)
        QTimer.singleShot(900, self.refresh_status)

    def stop_widget(self):
        if self.cur:
            stop_conky(widget_path(self.cur))
            QTimer.singleShot(500, self.refresh_status)

    def view_config(self):
        if not self.cur:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle(f"conky config — {self.cur['name']}")
        dlg.resize(760, 620)
        v = QVBoxLayout(dlg)
        v.addWidget(hint_label(str(widget_path(self.cur))))
        txt = QPlainTextEdit(conky_config(self.cur, self.win.pal))
        txt.setReadOnly(True)
        txt.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        v.addWidget(txt)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(dlg.reject)
        v.addWidget(bb)
        dlg.exec()

    def refresh_status(self):
        if not self.isVisible():
            return
        procs = conky_procs()
        for i, w in enumerate(self.widgets):
            item = self.wlist.item(i)
            if item:
                item.setText(("●  " if conky_pids(widget_path(w), procs) else "") + w["name"])
        for i, e in enumerate(self.externals):
            item = self.elist.item(i)
            if item:
                item.setText(("●  " if conky_pids(e["path"], procs) else "") + Path(e["path"]).name)
        running = bool(self.cur and conky_pids(widget_path(self.cur), procs))
        self.status.setText("● running" if running else "○ not running")
        self.status.setStyleSheet(f"color: {self.win.pal['ansi'][2] if running else self.win.pal['muted']};")
        e = self.cur_ext()
        self.ext_toggle.setText("Stop" if e and conky_pids(e["path"], procs) else "Start")

    # ── external conky files
    def cur_ext(self):
        i = self.elist.currentRow()
        return self.externals[i] if 0 <= i < len(self.externals) else None

    def select_ext(self, _row):
        e = self.cur_ext()
        for wdg in (self.ext_recolor, self.ext_auto, self.ext_toggle):
            wdg.setEnabled(e is not None)
        self.ext_recolor.blockSignals(True)
        self.ext_auto.blockSignals(True)
        self.ext_recolor.setChecked(bool(e and e.get("recolor")))
        self.ext_auto.setChecked(bool(e and e.get("autostart")))
        self.ext_recolor.blockSignals(False)
        self.ext_auto.blockSignals(False)
        if e:
            self.elist.setToolTip(e["path"])
        self.refresh_status()

    def set_ext(self, key, val):
        e = self.cur_ext()
        if e:
            e[key] = val
            if key == "autostart":
                update_autostart(self.win.settings)
            self.win.schedule_save()

    def add_ext(self):
        start = HOME / ".config" / "conky"
        path, _ = QFileDialog.getOpenFileName(self, "Add a conky config", str(start if start.exists() else HOME),
                                              "All files (*)")
        if path and not any(e["path"] == path for e in self.externals):
            self.externals.append({"path": path, "recolor": True, "autostart": False})
            self.refresh()
            self.elist.setCurrentRow(len(self.externals) - 1)
            self.win.schedule_save()

    def rm_ext(self):
        e = self.cur_ext()
        if e:
            self.externals.remove(e)
            update_autostart(self.win.settings)
            self.refresh()
            self.win.schedule_save()

    def toggle_ext(self):
        e = self.cur_ext()
        if not e:
            return
        if conky_pids(e["path"]):
            stop_conky(e["path"])
        else:
            start_conky(e["path"])
        QTimer.singleShot(800, self.refresh_status)


# ── Visualizers tab ────────────────────────────────────────────────

class VisualizerPreview(QWidget):
    """A miniature of your screen with the visualizer placed on it, animated with fake audio."""

    def __init__(self):
        super().__init__()
        self.v = None
        self.pal = None
        self.wall = None
        self.wall_path = None
        self.panels = []
        self.peaks = []
        self.sim = ParticleSim()
        self.sim_t = time.monotonic()
        self.t = 0.0
        self.setMinimumSize(380, 260)
        self.timer = QTimer(self)
        self.timer.setInterval(33)
        self.timer.timeout.connect(self.tick)

    def set_data(self, v, p, wallpaper, panels=None):
        self.v, self.pal = v, p
        self.panels = panels or []
        if wallpaper != self.wall_path:
            self.wall_path = wallpaper
            self.wall = QPixmap(wallpaper) if wallpaper and Path(wallpaper).exists() else None
        self.update()

    def showEvent(self, e):
        self.timer.start()
        super().showEvent(e)

    def hideEvent(self, e):
        self.timer.stop()
        super().hideEvent(e)

    def tick(self):
        self.t += 0.033
        if self.v:
            self.peaks = update_peaks(self.peaks, fake_spectrum(vis_bar_count(self.v), self.t, self.v["stereo"]),
                                      0.033)
        self.update()

    def screen_geom(self):
        scr = QGuiApplication.primaryScreen()
        if self.v:
            scr = next((s for s in QGuiApplication.screens() if s.name() == self.v["screen"]), scr)
        g = scr.geometry() if scr else None
        return QRectF(0, 0, g.width(), g.height()) if g and g.width() > 0 else QRectF(0, 0, 1920, 1080)

    def paintEvent(self, e):
        p = self.pal
        if not p:
            return
        qp = QPainter(self)
        qp.setRenderHint(QPainter.Antialiasing)
        qp.fillRect(self.rect(), QColor(mix(p["background"], "#000000", 0.35)))
        sg = self.screen_geom()
        k = min((self.width() - 24) / sg.width(), (self.height() - 24) / sg.height())
        sr = QRectF((self.width() - sg.width() * k) / 2, (self.height() - sg.height() * k) / 2,
                    sg.width() * k, sg.height() * k)
        if self.wall and not self.wall.isNull():
            pm = self.wall.scaled(sr.size().toSize(), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            qp.drawPixmap(sr.topLeft(), pm, QRectF((pm.width() - sr.width()) / 2,
                                                   (pm.height() - sr.height()) / 2, sr.width(), sr.height()))
        else:
            g = QLinearGradient(sr.topLeft(), sr.bottomRight())
            g.setColorAt(0, QColor(mix(p["background"], "#000000", 0.2)))
            g.setColorAt(1, QColor(mix(p["surface"], p["accent"], 0.25)))
            qp.fillRect(sr, g)
        qp.setPen(QPen(QColor(mix(p["foreground"], p["background"], 0.6)), 1))
        qp.setBrush(Qt.NoBrush)
        qp.drawRect(sr)
        if not self.v:
            qp.setPen(QColor(p["foreground"]))
            qp.drawText(sr, Qt.AlignCenter, "Create or pick a visualizer")
            return
        panels = self.panels
        g = vis_geometry(self.v, sg, panels)
        vr = QRectF(sr.left() + g.left() * k, sr.top() + g.top() * k, g.width() * k, g.height() * k)
        wrapped = wrapped_panel(self.v, panels)
        if wrapped is not None:
            n_items = panel_item_count(wrapped)
            pr = panel_rect(wrapped, sg, n_items)
            qp.save()
            qp.translate(sr.left(), sr.top())
            qp.scale(k, k)
            paint_panel(qp, pr.topLeft(), wrapped, p, {"items": [{"name": "", "path": str(i)}
                                                                  for i in range(n_items)],
                                                       "np": {"status": "Playing", "title": "Song title",
                                                              "artist": "Artist", "length": 200,
                                                              "position": 80}})
            qp.restore()
        else:
            qp.setPen(QPen(QColor(mix(p["foreground"], p["background"], 0.4)), 1, Qt.DotLine))
            qp.drawRect(vr)
        n = vis_bar_count(self.v)
        if wrapped is not None or self.v["style"] in ("frame", "orb"):
            qp.save()
            qp.translate(vr.left(), vr.top())
            qp.scale(k, k)
            paint_visualizer(qp, QRectF(0, 0, g.width(), g.height()), fake_spectrum(n, self.t, self.v["stereo"]),
                             self.v, p, self.peaks if self.v.get("peaks") else None, self.t)
            qp.restore()
        else:
            vals = fake_spectrum(n, self.t, self.v["stereo"])
            if self.v["style"] == "particles":
                now = time.monotonic()
                self.sim.update(vals, min(0.1, now - self.sim_t), vr.width(), vr.height())
                self.sim_t = now
            paint_visualizer(qp, vr, vals, self.v, p, self.peaks if self.v.get("peaks") else None, self.t,
                             self.sim)
        qp.end()


class VisualizersTab(QWidget):
    FIELDS = [  # key, kind, label, options
        ("Look", [
            ("name", "text", "Name", None),
            ("style", "combo", "Style", VIS_STYLES),
            ("color", "combo", "Colors", VIS_COLORS),
            ("bars", "int", "Bars", (4, 256, "")),
            ("gap", "int", "Gap between bars", (0, 90, " %")),
            ("rounded", "bool", "Rounded ends", None),
            ("stereo", "bool", "Stereo - bass in the middle", None),
            ("flip", "bool", "Hang from the top", None),
            ("glow", "bool", "Glow with the bass", None),
            ("peaks", "bool", "Falling peak caps", None),
            ("flow", "bool", "Flowing colors", None),
            ("spin", "int", "Spin (ring, orb, frame)", (0, 360, " °/s")),
            ("opacity", "int", "Opacity", (5, 100, " %")),
            ("smoothing", "int", "Smoothing", (0, 100, " %")),
            ("framerate", "int", "Frame rate", (10, 144, " fps")),
        ]),
        ("Audio", [
            ("audio_mode", "combo", "Listen to", AUDIO_MODES),
            ("audio_device", "device", "Device", None),
            *([("audio_apps", "apps", "Apps", None)] if IS_WINDOWS else []),   # cava can't pick apps
        ]),
        ("Placement", [
            ("wrap", "panel", "Wrap around", None),
            ("depth", "int", "Frame bar length", (6, 300, " px")),
            ("alignment", "combo", "Position", ALIGNMENTS),
            ("gap_x", "int", "Offset  ↔", (-8000, 8000, " px")),
            ("gap_y", "int", "Offset  ↕", (-8000, 8000, " px")),
            ("width", "int", "Width", (0, 8000, " px")),
            ("height", "int", "Height", (20, 4000, " px")),
            ("screen", "screen", "Screen", None),
            *X11_ROW,
            ("autostart", "bool", "Start when I log in", None),
        ]),
    ]

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.cur = None
        self.loading = False
        self.inputs = {}
        root = QHBoxLayout(self)
        split = QSplitter()
        root.addWidget(split)

        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.addWidget(section_label("Your visualizers"))
        self.vlist = QListWidget()
        self.vlist.currentRowChanged.connect(self.select)
        lv.addWidget(self.vlist, 1)
        row = QHBoxLayout()
        b_new = QToolButton()
        b_new.setText("New ▾")
        b_new.setPopupMode(QToolButton.InstantPopup)
        m = QMenu(b_new)
        for key, label in VIS_TEMPLATES:
            m.addAction(label.replace("&", "&&")).triggered.connect(lambda *_, k=key: self.add(k))
        b_new.setMenu(m)
        b_dup = QPushButton("Duplicate")
        b_dup.clicked.connect(self.duplicate)
        b_del = QPushButton("Delete")
        b_del.clicked.connect(self.delete)
        for b in (b_new, b_dup, b_del):
            row.addWidget(b)
        lv.addLayout(row)
        lv.addWidget(hint_label("Each visualizer is its own click-through window on your desktop, "
                                "drawn by WetPaint from " + ("whatever your speakers are playing"
                                                               if IS_WINDOWS else "cava's audio data")
                                + ". Run as many as you like."))
        split.addWidget(left)

        mid_scroll = QScrollArea()
        mid_scroll.setWidgetResizable(True)
        mid_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        mid = QWidget()
        mv = QVBoxLayout(mid)
        mv.setContentsMargins(4, 0, 12, 0)
        mv.setSizeConstraint(QVBoxLayout.SetMinimumSize)
        for title, fields in self.FIELDS:
            gb = QGroupBox(title)
            f = QFormLayout(gb)
            for key, kind, label, opts in fields:
                wdg = self.make_input(key, kind, opts)
                if kind == "bool":
                    wdg.setText(label)
                    f.addRow("", wdg)
                else:
                    f.addRow(label, wdg)
                self.inputs[key] = getattr(wdg, "field", wdg)
            if title == "Audio":
                self.audio_hint = hint_label("")
                f.addRow(self.audio_hint)
            mv.addWidget(gb)
        mv.addStretch()
        mid_scroll.setWidget(mid)
        split.addWidget(mid_scroll)

        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(4, 0, 0, 0)
        self.preview = VisualizerPreview()
        rv.addWidget(self.preview, 1)
        rv.addWidget(hint_label("Preview uses fake audio. While a visualizer runs, changes here reach it "
                                "within a second; its colors follow your theme each time you Apply."))
        row = QHBoxLayout()
        self.run_btn = QPushButton("Run on desktop")
        self.run_btn.setObjectName("primary")
        self.run_btn.clicked.connect(self.run)
        b_stop = QPushButton("Stop")
        b_stop.clicked.connect(self.stop)
        b_all = QPushButton("Stop all")
        b_all.clicked.connect(self.stop_all)
        for b in (self.run_btn, b_stop, b_all):
            row.addWidget(b)
        row.addStretch()
        self.status = QLabel()
        row.addWidget(self.status)
        rv.addLayout(row)
        split.addWidget(right)
        split.setSizes([260, 420, 580])

        self.status_timer = QTimer(self)
        self.status_timer.setInterval(3000)
        self.status_timer.timeout.connect(self.refresh_status)
        self.status_timer.start()

    @property
    def items(self):
        return self.win.settings.setdefault("visualizers", [])

    def make_input(self, key, kind, opts):
        if kind == "apps":
            w = QWidget()
            row = QHBoxLayout(w)
            row.setContentsMargins(0, 0, 0, 0)
            w.field = QLineEdit()
            w.field.setPlaceholderText("e.g. discord, chrome")
            w.field.textEdited.connect(lambda val: self.set_field(key, val))
            row.addWidget(w.field, 1)
            self.apps_btn = QPushButton("Pick…")
            self.apps_btn.clicked.connect(self.pick_apps)
            row.addWidget(self.apps_btn)
            return w
        if kind == "device":
            w = QComboBox()
            w.currentIndexChanged.connect(lambda i, box=w: self.set_field(key, box.itemData(i) or ""))
            return w
        if kind == "text":
            w = QLineEdit()
            w.textEdited.connect(lambda val: self.set_field(key, val))
        elif kind == "int":
            w = spin(opts[0], opts[1], opts[2])
            if key == "width":
                w.setSpecialValueText("Full width")
            w.valueChanged.connect(lambda val: self.set_field(key, val))
        elif kind == "bool":
            w = QCheckBox()
            w.toggled.connect(lambda val: self.set_field(key, val))
        else:
            w = QComboBox()
            if kind == "panel":
                w.addItem("Nothing - place it myself", "")
            elif kind == "screen":
                w.addItem("Primary screen", "")
                for s in QGuiApplication.screens():
                    w.addItem(f"{s.name()}  ({s.geometry().width()}×{s.geometry().height()})", s.name())
            else:
                for data, label in opts:
                    w.addItem(label, data)
            w.currentIndexChanged.connect(lambda i, box=w: self.set_field(key, box.itemData(i)))
        return w

    def refresh(self):
        row = self.vlist.currentRow()
        self.vlist.blockSignals(True)
        self.vlist.clear()
        for v in self.items:
            self.vlist.addItem(v["name"])
        self.vlist.blockSignals(False)
        if self.items:
            self.vlist.setCurrentRow(min(max(row, 0), len(self.items) - 1))
        self.select(self.vlist.currentRow())

    def refresh_preview(self):
        self.preview.set_data(self.cur, self.win.pal, self.win.settings.get("wallpaper"),
                              self.win.settings.get("panels"))

    def fill_panel_combo(self):
        box = self.inputs["wrap"]
        box.blockSignals(True)
        box.clear()
        box.addItem("Nothing - place it myself", "")
        for x in self.win.settings.get("panels", []):
            box.addItem(f"{x['name']}  ({dict(PANEL_KINDS)[x['kind']].lower()})", x["id"])
        box.blockSignals(False)

    def fill_device_combo(self):
        box, mode = self.inputs["audio_device"], self.cur.get("audio_mode", "default") if self.cur else "default"
        box.blockSignals(True)
        box.clear()
        if mode in ("output", "input"):
            box.addItem("Default " + ("speakers / headphones" if mode == "output" else "microphone"), "")
            for name in audio_devices().get(mode, []):
                box.addItem(name, name)
            want = self.cur.get("audio_device", "")
            if want and box.findData(want) < 0:
                box.addItem(f"{want} (not connected)", want)
            box.setCurrentIndex(max(0, box.findData(want)))
        box.blockSignals(False)

    def pick_apps(self):
        if not self.cur:
            return
        playing = audio_apps_playing()
        chosen = app_names(self.cur.get("audio_apps", ""))
        dlg = QDialog(self)
        dlg.setWindowTitle("Pick apps")
        lay = QVBoxLayout(dlg)
        lay.addWidget(hint_label("Apps that are playing sound, or have since they started. Start the app and play "
                                 "something if yours isn't listed, or type its name (as in Task Manager's Details "
                                 "tab) in the box instead."))
        lst = QListWidget()
        for n in sorted(set(playing) | set(chosen)):
            it = QListWidgetItem(n)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if n in chosen else Qt.Unchecked)
            lst.addItem(it)
        lay.addWidget(lst)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        if dlg.exec() == QDialog.Accepted:
            names = [lst.item(i).text() for i in range(lst.count()) if lst.item(i).checkState() == Qt.Checked]
            text = ", ".join(names)
            self.inputs["audio_apps"].setText(text)
            self.set_field("audio_apps", text)

    def update_enabled(self):
        if not self.cur:
            return
        mode = self.cur.get("audio_mode", "default")
        self.inputs["audio_device"].setEnabled(mode in ("output", "input"))
        if "audio_apps" in self.inputs:
            self.inputs["audio_apps"].setEnabled(mode in ("apps", "except"))
            self.apps_btn.setEnabled(mode in ("apps", "except"))
        self.audio_hint.setText({
            "default": "Everything your default speakers or headphones play.",
            "output": "Everything one output device plays - handy when games go to headphones and music to speakers.",
            "input": "A microphone, line-in or capture card.",
            "apps": "Only these apps (and anything they start). Needs Windows 10 version 2004 or newer.",
            "except": "Everything except these apps - e.g. leave out Discord voice chat or a game. Needs Windows 10 "
                      "version 2004 or newer.",
        }.get(mode, ""))
        wrapped = bool(self.cur.get("wrap"))
        for key in ("alignment", "gap_x", "gap_y", "width", "height", "screen"):
            self.inputs[key].setEnabled(not wrapped)
        self.inputs["depth"].setEnabled(wrapped or self.cur["style"] == "frame")

    def select(self, row):
        self.cur = self.items[row] if 0 <= row < len(self.items) else None
        self.fill_panel_combo()
        self.loading = True
        for key, w in self.inputs.items():
            w.setEnabled(self.cur is not None)
            if not self.cur:
                continue
            val = self.cur[key]
            if isinstance(w, QLineEdit):
                w.setText(val)
            elif isinstance(w, QSpinBox):
                w.setValue(int(val))
            elif isinstance(w, QCheckBox):
                w.setChecked(bool(val))
            elif key == "audio_device":
                continue                                   # filled below, once the mode is known
            else:
                idx = w.findData(val)
                if idx < 0 and key == "screen":
                    w.addItem(f"{val} (not connected)", val)
                    idx = w.count() - 1
                w.setCurrentIndex(max(0, idx))
        if self.cur:
            self.fill_device_combo()
        self.loading = False
        self.update_enabled()
        self.refresh_preview()
        self.refresh_status()

    def set_field(self, key, val):
        if self.loading or not self.cur:
            return
        self.cur[key] = val
        if key == "audio_mode":
            self.cur["audio_device"] = ""
            self.fill_device_combo()
        if key == "name":
            item = self.vlist.currentItem()
            if item:
                item.setText(val)
        if key == "autostart":
            update_autostart(self.win.settings)
        if key == "wrap" and val and self.cur["style"] != "frame":
            self.cur["style"] = "frame"
            self.select(self.vlist.currentRow())
        self.update_enabled()
        self.refresh_preview()
        self.win.schedule_save()

    def add(self, kind):
        v = vis_template(kind)
        if kind == "frame":
            panels = self.win.settings.get("panels", [])
            target = next((x for x in panels if x["kind"] == "nowplaying"), panels[0] if panels else None)
            if target:
                v["wrap"] = target["id"]
                v["name"] = f"Frame around {target['name']}"
        self.items.append(v)
        self.refresh()
        self.vlist.setCurrentRow(len(self.items) - 1)
        self.win.schedule_save()

    def duplicate(self):
        if not self.cur:
            return
        v = copy.deepcopy(self.cur)
        v["id"] = uuid.uuid4().hex[:8]
        v["name"] += " copy"
        self.items.append(v)
        self.refresh()
        self.vlist.setCurrentRow(len(self.items) - 1)
        self.win.schedule_save()

    def delete(self):
        if not self.cur:
            return
        if QMessageBox.question(self, "Delete visualizer", f"Delete “{self.cur['name']}”?") != QMessageBox.Yes:
            return
        stop_visualizer(self.cur["id"])
        self.items.remove(self.cur)
        self.cur = None
        update_autostart(self.win.settings)
        self.refresh()
        self.win.schedule_save()

    def run(self):
        if not self.cur:
            return
        if not audio_available():
            QMessageBox.information(self, *missing_dep("audio"))
            return
        self.win.save_now()          # the visualizer process reads settings from disk
        if not vis_pids(self.cur["id"]):
            start_visualizer(self.cur)
        QTimer.singleShot(1500, self.refresh_status)

    def stop(self):
        if self.cur:
            stop_visualizer(self.cur["id"])
            QTimer.singleShot(600, self.refresh_status)

    def stop_all(self):
        for v in self.items:
            stop_visualizer(v["id"])
        QTimer.singleShot(600, self.refresh_status)

    def refresh_status(self):
        if not self.isVisible():
            return
        running = set()
        for v in self.items:
            if vis_pids(v["id"]):
                running.add(v["id"])
        for i, v in enumerate(self.items):
            item = self.vlist.item(i)
            if item:
                item.setText(("●  " if v["id"] in running else "") + v["name"])
        on = bool(self.cur and self.cur["id"] in running)
        self.status.setText("● running" if on else "○ not running")
        self.status.setStyleSheet(f"color: {self.win.pal['ansi'][2] if on else self.win.pal['muted']};")


# ── Panels tab ─────────────────────────────────────────────────────

def desktop_dir():
    if IS_WINDOWS:
        from PySide6.QtCore import QStandardPaths
        return Path(QStandardPaths.writableLocation(QStandardPaths.DesktopLocation) or HOME / "Desktop")
    try:
        out = subprocess.run(["xdg-user-dir", "DESKTOP"], capture_output=True, text=True, timeout=3).stdout.strip()
        if out and Path(out).is_dir():
            return Path(out)
    except (FileNotFoundError, subprocess.SubprocessError):
        pass
    return HOME / "Desktop"


SHORTCUT_PATTERNS = ("*.lnk", "*.url") if IS_WINDOWS else ("*.desktop",)


def desktop_shortcuts():
    """Shortcut files on the desktop (on Windows also the all-users Public desktop, where installers put them)."""
    dirs = [desktop_dir()]
    if IS_WINDOWS and os.environ.get("PUBLIC"):
        dirs.append(Path(os.environ["PUBLIC"]) / "Desktop")
    return sorted({f for d in dirs if d.is_dir() for pat in SHORTCUT_PATTERNS for f in d.glob(pat)},
                  key=lambda f: f.name.lower())


def apps_menu_dir():
    if IS_WINDOWS:
        return _appdata() / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    start = HOME / ".local" / "share" / "applications"
    return start if start.exists() else Path("/usr/share/applications")


def copy_shortcuts(files, folder):
    dest = Path(os.path.expanduser(folder))
    dest.mkdir(parents=True, exist_ok=True)
    n = 0
    for f in files:
        f = Path(f)
        target = dest / f.name
        if f.is_file() and not target.exists():
            shutil.copy2(f, target)
            n += 1
    return n


class PanelPreview(QWidget):
    def __init__(self):
        super().__init__()
        self.panel = None
        self.pal = None
        self.wall = None
        self.wall_path = None
        self.items = []
        self.icons = {}
        self.folder = None
        self.drives, self.drives_at = [], 0.0
        self.t = 0.0
        self.setMinimumSize(380, 300)
        self.timer = QTimer(self)
        self.timer.setInterval(40)
        self.timer.timeout.connect(self.tick)

    def set_data(self, panel, p, wallpaper):
        self.panel, self.pal = panel, p
        if wallpaper != self.wall_path:
            self.wall_path = wallpaper
            self.wall = QPixmap(wallpaper) if wallpaper and Path(wallpaper).exists() else None
        if panel and panel["kind"] == "launcher" and panel["folder"] != self.folder:
            self.reload_items()
        self.update()

    def reload_items(self):
        self.folder = self.panel["folder"]
        self.items = launcher_items(self.folder)
        self.icons = {it["path"]: icon_for_item(it) for it in self.items}
        self.update()

    def showEvent(self, e):
        self.timer.start()
        super().showEvent(e)

    def hideEvent(self, e):
        self.timer.stop()
        super().hideEvent(e)

    def tick(self):
        self.t += 0.04
        if self.panel:
            self.update()

    def paintEvent(self, e):
        p = self.pal
        if not p:
            return
        qp = QPainter(self)
        qp.setRenderHint(QPainter.Antialiasing)
        r = self.rect()
        if self.wall and not self.wall.isNull():
            sc = self.wall.scaled(r.size(), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            qp.drawPixmap(0, 0, sc, (sc.width() - r.width()) // 2, (sc.height() - r.height()) // 2,
                          r.width(), r.height())
        else:
            g = QLinearGradient(0, 0, r.width(), r.height())
            g.setColorAt(0, QColor(mix(p["background"], "#000000", 0.3)))
            g.setColorAt(1, QColor(mix(p["surface"], p["accent"], 0.3)))
            qp.fillRect(r, g)
        if not self.panel:
            qp.setPen(QColor(p["foreground"]))
            qp.drawText(r, Qt.AlignCenter, "Create or pick a panel")
            return
        panel = self.panel
        items = self.items if panel["kind"] == "launcher" else []
        if panel["kind"] == "drives":
            if time.time() - self.drives_at > 5:
                self.drives, self.drives_at = drives_info(panel.get("mounts", "")) or SAMPLE_DRIVES, time.time()
        n = len(self.drives) if panel["kind"] == "drives" else len(SAMPLE_DOCK) if panel["kind"] == "dock" else len(items)
        _lay, full = panel_layout(panel, n)
        m = GLOW_MARGIN
        scale = min(1.0, (r.width() - 2 * m) / full.width(), (r.height() - 2 * m) / full.height())
        area = QRectF(m, m, (r.width() - 2 * m) / scale, (r.height() - 2 * m) / scale)
        pos = align_rect(panel["alignment"], 0, 0, full.width(), full.height(), area).topLeft()
        length = 214.0
        np = {"status": "Playing", "title": "A song title long enough to scroll across the card",
              "artist": "Artist name", "art": "", "length": length, "position": (self.t * 4) % length}
        if panel["kind"] == "lyrics":
            np = {"status": "Playing", "title": "Song title", "artist": "Artist", "art": "", "length": 28.0,
                  "position": self.t % 28.0}
        glow = bass_level(fake_spectrum(24, self.t)) if (panel["glow"] or panel["kind"] == "nowplaying") else 0.0
        stats = fake_stats(self.t)
        qp.scale(scale, scale)
        hist = [(2.2e6 + 1.6e6 * math.sin((self.t - k) * 0.35) * math.cos((self.t - k) * 0.11),
                 2.4e5 + 1.5e5 * math.sin((self.t - k) * 0.5)) for k in range(panel["graph_seconds"], -1, -1)]
        paint_panel(qp, pos, panel, p, {"t": self.t, "items": items, "icons": self.icons, "np": np, "glow": glow,
                                        "vinyl": (self.t * 130) % 360, "now": time.time(), "stats": stats,
                                        "shown": {m: v[0] for m, v in stats.items() if m != "net"},
                                        "weather": sample_weather(panel["weather_units"]),
                                        "drives": self.drives, "net_hist": hist,
                                        "net_max": max(max(h) for h in hist) * 1.15, "net_phase": self.t % 1.0,
                                        "lyrics": {"state": "synced", "lines": SAMPLE_LYRICS}})
        qp.end()


class PanelsTab(QWidget):
    CONTENT = {
        "launcher": [("folder", "folder", "Shortcuts folder", None), ("columns", "int", "Columns", (1, 12, "")),
                     ("icon_size", "int", "Icon size", (16, 160, " px")), ("labels", "bool", "Show names", None)],
        "nowplaying": [("art_style", "combo", "Album art", ART_STYLES),
                       ("art_size", "int", "Album art size", (48, 320, " px")),
                       ("progress", "bool", "Progress bar (click to seek)", None),
                       ("controls", "bool", "Playback buttons", None)],
        "clock": [("clock_style", "combo", "Style", CLOCK_STYLES), ("clock_size", "int", "Size", (16, 160, " px")),
                  ("show_seconds", "bool", "Show seconds", None), ("show_date", "bool", "Show the date", None),
                  ("date_format", "text", "Date format", None), ("twelve_hour", "bool", "12-hour time", None)],
        "system": [("metrics", "checks", "Show", SYSTEM_METRICS), ("gauge_size", "int", "Gauge size", (48, 220, " px")),
                   ("units", "combo", "Temperatures", [("c", "°C"), ("f", "°F")])],
        "weather": [("location", "text", "Location (blank = auto)", None),
                    ("weather_units", "combo", "Units", [("us", "°F, mph"), ("metric", "°C, km/h")]),
                    ("forecast_days", "int", "Forecast days", (0, 3, "")),
                    ("refresh", "int", "Refresh every", (5, 180, " min"))],
        "calendar": [("week_start", "combo", "Week starts on", [("sunday", "Sunday"), ("monday", "Monday")])],
        "countdown": [("event", "text", "Counting down to", None), ("target", "datetime", "Date and time", None)],
        "drives": [("mounts", "text", "Drives, e.g. C:, D: (blank = all)" if IS_WINDOWS
                    else "Mount points (blank = all)", None)],
        "network": [("graph_seconds", "int", "History", (10, 600, " s")),
                    ("graph_height", "int", "Graph height", (30, 300, " px"))],
        "notes": [("notes_file", "file", "Notes file", None), ("max_lines", "int", "Show up to", (1, 60, " lines"))],
        "dock": [("dock_pinned", "pins", "Pinned apps", None),
                 ("dock_icon", "int", "Icon size", (24, 128, " px")),
                 ("dock_gap", "int", "Space between icons", (0, 60, " px")),
                 ("dock_hover", "combo", "Under the mouse", DOCK_HOVER),
                 ("dock_magnify", "int", "Magnify by", (100, 250, " %")),
                 ("dock_tiles", "combo", "Behind each icon", DOCK_TILES),
                 ("dock_indicator", "combo", "Open apps marker", DOCK_INDICATORS),
                 ("dock_autohide", "combo", "Auto-hide", DOCK_AUTOHIDE_OPTS),
                 ("dock_labels", "bool", "Show app names when hovering", None),
                 ("dock_separator", "bool", "Line between pinned and open apps", None),
                 ("dock_bounce", "bool", "Bounce while an app starts", None),
                 ("dock_running", "bool", "Show open apps too", None),
                 ("dock_hide_taskbar", "bool", "Hide the Windows taskbar while the dock runs", None)],
        "lyrics": [("lyrics_size", "int", "Text size", (8, 48, " pt")),
                   ("lyrics_height", "int", "Height", (80, 1600, " px")),
                   ("lyrics_align", "combo", "Align", [("left", "Left"), ("center", "Center")]),
                   ("lyrics_wipe", "bool", "Fill in the words as they're sung", None),
                   ("lyrics_hl", "combo", "Sung words", [("fg", "Text color"), ("accent", "Highlight color")]),
                   ("lyrics_header", "bool", "Show the song name", None),
                   ("lyrics_offset", "int", "Timing adjust", (-10000, 10000, " ms"))],
    }
    LOOK = [("name", "text", "Name", None), ("title", "text", "Title", None),
            ("width", "int", "Width", (120, 2000, " px")), ("background", "combo", "Background", BACKGROUNDS),
            ("opacity", "int", "Opacity", (0, 100, " %")), ("highlight", "combo", "Highlight color", HIGHLIGHTS),
            ("font", "font", "Font", None), ("font_scale", "int", "Text size", (60, 160, " %")),
            ("radius", "int", "Corner radius", (0, 60, " px")), ("padding", "int", "Padding", (4, 80, " px")),
            ("border", "bool", "Outline", None), ("shadow", "bool", "Drop shadow", None)]
    NOT_FOR = {"dock": {"width", "title", "glow", "hover_fade"}}      # Look/Motion rows that mean nothing there
    MOTION = [("animations", "bool", "Animations", None), ("entrance", "combo", "Entrance", ENTRANCES),
              ("anim_speed", "int", "Animation speed", (25, 300, " %")),
              ("shimmer", "bool", "Animated shimmer outline", None), ("pulse", "bool", "Breathing glow", None),
              ("glow", "bool", "Glow with the bass" + ("" if IS_WINDOWS else " (needs cava)"), None),
              ("hover_fade", "bool", "Fade out while the mouse is over it", None)]
    PLACE = [("alignment", "combo", "Position", ALIGNMENTS), ("gap_x", "int", "Offset  ↔", (-8000, 8000, " px")),
             ("gap_y", "int", "Offset  ↕", (-8000, 8000, " px")), ("screen", "screen", "Screen", None),
             *X11_ROW,
             ("autostart", "bool", "Start when I log in", None)]

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.cur = None
        self.loading = False
        self.inputs = {}
        self.content_rows = {}
        root = QHBoxLayout(self)
        split = QSplitter()
        root.addWidget(split)

        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.addWidget(section_label("Your panels"))
        self.plist = QListWidget()
        self.plist.currentRowChanged.connect(self.select)
        lv.addWidget(self.plist, 1)
        row = QHBoxLayout()
        b_new = QToolButton()
        b_new.setText("New ▾")
        b_new.setPopupMode(QToolButton.InstantPopup)
        m = QMenu(b_new)
        for key, label in PANEL_KINDS:
            m.addAction(label.replace("&", "&&")).triggered.connect(lambda *_, k=key: self.add(k))
        b_new.setMenu(m)
        b_dup = QPushButton("Duplicate")
        b_dup.clicked.connect(self.duplicate)
        b_del = QPushButton("Delete")
        b_del.clicked.connect(self.delete)
        for b in (b_new, b_dup, b_del):
            row.addWidget(b)
        lv.addLayout(row)
        lv.addWidget(hint_label("Panels are animated, clickable windows on your desktop, drawn by WetPaint "
                                "in your palette. Right-click one on the desktop → Move this panel to drag it "
                                "into place."))
        split.addWidget(left)

        mid_scroll = QScrollArea()
        mid_scroll.setWidgetResizable(True)
        mid_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        mid = QWidget()
        mv = QVBoxLayout(mid)
        mv.setContentsMargins(4, 0, 12, 0)
        mv.setSizeConstraint(QVBoxLayout.SetMinimumSize)
        gb = QGroupBox("Content")
        self.content_form = QFormLayout(gb)
        for kind, fields in self.CONTENT.items():
            for key, ftype, label, opts in fields:
                w = self.make_input(key, ftype, opts)
                if ftype == "bool":
                    w.setText(label)
                    self.content_form.addRow("", w)
                else:
                    self.content_form.addRow(label, w)
                self.inputs[key] = w
                self.content_rows[key] = kind
        self.launcher_tools = QWidget()
        tl = QVBoxLayout(self.launcher_tools)
        tl.setContentsMargins(0, 4, 0, 0)
        for label, fn in (("Copy game shortcuts from my Desktop", self.copy_from_desktop),
                          ("Add apps or games from the " + ("Start menu…" if IS_WINDOWS else "app menu…"),
                           self.add_apps),
                          ("Open the shortcuts folder", self.open_folder)):
            b = QPushButton(label)
            b.clicked.connect(fn)
            tl.addWidget(b)
        self.content_form.addRow("", self.launcher_tools)
        self.notes_tools = QPushButton("Create the notes file with an example")
        self.notes_tools.clicked.connect(self.create_notes)
        self.content_form.addRow("", self.notes_tools)
        mv.addWidget(gb)
        self.style_forms = {}
        for title, fields in (("Look", self.LOOK), ("Motion", self.MOTION), ("Placement", self.PLACE)):
            gb = QGroupBox(title)
            f = QFormLayout(gb)
            for key, ftype, label, opts in fields:
                w = self.make_input(key, ftype, opts)
                if ftype == "bool":
                    w.setText(label)
                    f.addRow("", w)
                else:
                    f.addRow(label, w)
                self.inputs[key] = w
                self.style_forms[key] = f
            mv.addWidget(gb)
        mv.addStretch()
        mid_scroll.setWidget(mid)
        split.addWidget(mid_scroll)

        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(4, 0, 0, 0)
        self.preview = PanelPreview()
        rv.addWidget(self.preview, 1)
        rv.addWidget(hint_label("Right-click a running panel for more options. While it runs, changes here show "
                                "up on the desktop within a second."))
        row = QHBoxLayout()
        b_run = QPushButton("Run on desktop")
        b_run.setObjectName("primary")
        b_run.clicked.connect(self.run)
        b_stop = QPushButton("Stop")
        b_stop.clicked.connect(self.stop)
        b_all = QPushButton("Stop all")
        b_all.clicked.connect(self.stop_all)
        for b in (b_run, b_stop, b_all):
            row.addWidget(b)
        row.addStretch()
        self.status = QLabel()
        row.addWidget(self.status)
        rv.addLayout(row)
        split.addWidget(right)
        split.setSizes([260, 420, 580])

        self.status_timer = QTimer(self)
        self.status_timer.setInterval(3000)
        self.status_timer.timeout.connect(self.refresh_status)
        self.status_timer.start()

    @property
    def items(self):
        return self.win.settings.setdefault("panels", [])

    def make_input(self, key, kind, opts):
        if kind == "text":
            w = QLineEdit()
            w.textEdited.connect(lambda val: self.set_field(key, val))
        elif kind == "int":
            w = spin(opts[0], opts[1], opts[2])
            w.valueChanged.connect(lambda val: self.set_field(key, val))
        elif kind == "bool":
            w = QCheckBox()
            w.toggled.connect(lambda val: self.set_field(key, val))
        elif kind == "checks":
            w = QWidget()
            g = QGridLayout(w)
            g.setContentsMargins(0, 0, 0, 0)
            w.boxes = {}
            for i, (k, label) in enumerate(opts):
                cb = QCheckBox(label)
                cb.toggled.connect(lambda _on, box=w: self.set_field(
                    key, [k2 for k2, c in box.boxes.items() if c.isChecked()]))
                w.boxes[k] = cb
                g.addWidget(cb, i // 2, i % 2)
        elif kind == "font":
            w = QComboBox()
            w.addItem("Default", "")
            for fam in QFontDatabase.families():
                w.addItem(fam, fam)
            w.currentIndexChanged.connect(lambda i, box=w: self.set_field(key, box.itemData(i)))
        elif kind == "datetime":
            w = QDateTimeEdit()
            w.setCalendarPopup(True)
            w.setDisplayFormat("yyyy-MM-dd  HH:mm")
            w.dateTimeChanged.connect(lambda dt: self.set_field(key, dt.toString("yyyy-MM-dd HH:mm")))
        elif kind == "pins":
            w = QWidget()
            h = QHBoxLayout(w)
            h.setContentsMargins(0, 0, 0, 0)
            w.pins = QLabel()
            w.pins.setWordWrap(True)
            add = QPushButton("Add apps…")
            add.clicked.connect(lambda: self.add_pins(key))
            clear = QPushButton("Clear")
            clear.clicked.connect(lambda: self.set_field(key, []) or self.select(self.plist.currentRow()))
            h.addWidget(w.pins, 1)
            h.addWidget(add)
            h.addWidget(clear)
        elif kind in ("folder", "file"):
            w = QWidget()
            h = QHBoxLayout(w)
            h.setContentsMargins(0, 0, 0, 0)
            w.edit = QLineEdit()
            fallback = "~/Games" if kind == "folder" else "~/Notes/desktop.md"
            w.edit.editingFinished.connect(lambda: self.set_field(key, w.edit.text().strip() or fallback))
            b = QPushButton("Browse…")
            b.clicked.connect(self.browse_folder if kind == "folder" else self.browse_notes)
            h.addWidget(w.edit, 1)
            h.addWidget(b)
        else:
            w = QComboBox()
            if kind == "screen":
                w.addItem("Primary screen", "")
                for sc in QGuiApplication.screens():
                    w.addItem(f"{sc.name()}  ({sc.geometry().width()}×{sc.geometry().height()})", sc.name())
            else:
                for data, label in opts:
                    w.addItem(label, data)
            w.currentIndexChanged.connect(lambda i, box=w: self.set_field(key, box.itemData(i)))
        return w

    def refresh(self):
        row = self.plist.currentRow()
        self.plist.blockSignals(True)
        self.plist.clear()
        for x in self.items:
            self.plist.addItem(x["name"])
        self.plist.blockSignals(False)
        if self.items:
            self.plist.setCurrentRow(min(max(row, 0), len(self.items) - 1))
        self.select(self.plist.currentRow())

    def refresh_preview(self):
        self.preview.set_data(self.cur, self.win.pal, self.win.settings.get("wallpaper"))

    def select(self, row):
        self.cur = self.items[row] if 0 <= row < len(self.items) else None
        self.loading = True
        kind = self.cur["kind"] if self.cur else None
        for key, w in self.inputs.items():
            w.setEnabled(self.cur is not None)
            if key in self.content_rows:
                self.content_form.setRowVisible(w, self.content_rows[key] == kind)
            elif key in self.style_forms:
                self.style_forms[key].setRowVisible(w, key not in self.NOT_FOR.get(kind, ()))
            if not self.cur:
                continue
            val = self.cur[key]
            if isinstance(w, QLineEdit):
                w.setText(val)
            elif isinstance(w, QSpinBox):
                w.setValue(int(val))
            elif isinstance(w, QCheckBox):
                w.setChecked(bool(val))
            elif isinstance(w, QComboBox):
                idx = w.findData(val)
                if idx < 0 and key == "screen":
                    w.addItem(f"{val} (not connected)", val)
                    idx = w.count() - 1
                w.setCurrentIndex(max(0, idx))
            elif hasattr(w, "boxes"):
                for k2, cb in w.boxes.items():
                    cb.setChecked(k2 in val)
            elif isinstance(w, QDateTimeEdit):
                dt = QDateTime.fromString(val, "yyyy-MM-dd HH:mm")
                w.setDateTime(dt if dt.isValid() else QDateTime.currentDateTime())
            elif hasattr(w, "pins"):
                names = [QFileInfo(x).completeBaseName() for x in val]
                w.pins.setText(", ".join(names) if names else "None yet - add some, or right-click an open app "
                                                              "on the dock and choose Pin")
            else:
                w.edit.setText(val)
        self.content_form.setRowVisible(self.launcher_tools, kind == "launcher")
        self.content_form.setRowVisible(self.notes_tools, kind == "notes")
        self.loading = False
        self.refresh_preview()
        self.refresh_status()

    def add_pins(self, key):
        if not self.cur:
            return
        what = "App shortcuts (*.lnk *.url *.exe)" if IS_WINDOWS else "App shortcuts (*.desktop)"
        files, _ = QFileDialog.getOpenFileNames(self, "Pin apps to the dock", str(apps_menu_dir()), what)
        if files:
            pins = list(self.cur.get(key) or [])
            pins += [f for f in files if f not in pins]
            self.set_field(key, pins)
            self.select(self.plist.currentRow())

    def set_field(self, key, val):
        if self.loading or not self.cur:
            return
        self.cur[key] = val
        if key == "name":
            item = self.plist.currentItem()
            if item:
                item.setText(val)
        if key == "autostart":
            update_autostart(self.win.settings)
        if key == "folder":
            self.preview.folder = None
        self.refresh_preview()
        self.win.schedule_save()

    def browse_folder(self):
        if not self.cur:
            return
        start = os.path.expanduser(self.cur["folder"])
        path = QFileDialog.getExistingDirectory(self, "Folder with game shortcuts",
                                                start if Path(start).is_dir() else str(HOME))
        if path:
            path = "~" + path[len(str(HOME)):] if path.startswith(str(HOME)) else path
            self.inputs["folder"].edit.setText(path)
            self.set_field("folder", path)

    def browse_notes(self):
        if not self.cur:
            return
        start = str(notes_path(self.cur))
        path, _ = QFileDialog.getSaveFileName(self, "Notes file (it's created if it doesn't exist)", start,
                                              "Notes (*.md *.txt);;All files (*)",
                                              options=QFileDialog.DontConfirmOverwrite)
        if path:
            path = "~" + path[len(str(HOME)):] if path.startswith(str(HOME)) else path
            self.inputs["notes_file"].edit.setText(path)
            self.set_field("notes_file", path)

    def create_notes(self):
        if self.cur:
            path = ensure_notes_file(self.cur)
            self.refresh_preview()
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def copy_from_desktop(self):
        if not self.cur:
            return
        files = desktop_shortcuts()
        n = copy_shortcuts(files, self.cur["folder"])
        self.preview.reload_items()
        QMessageBox.information(self, "Shortcuts copied",
                                f"Copied {n} shortcut(s) into {self.cur['folder']}.\n\n"
                                "The originals are still on your Desktop - delete them there if you want a "
                                "clean desktop." if n else
                                f"No new shortcuts ({', '.join(SHORTCUT_PATTERNS)}) found on {desktop_dir()}.")

    def add_apps(self):
        if not self.cur:
            return
        what = ("App and game shortcuts (*.lnk *.url *.exe)" if IS_WINDOWS else "App shortcuts (*.desktop)")
        files, _ = QFileDialog.getOpenFileNames(self, "Pick apps or games (Steam games live here)",
                                                str(apps_menu_dir()), what)
        if files:
            copy_shortcuts(files, self.cur["folder"])
            self.preview.reload_items()

    def open_folder(self):
        if self.cur:
            d = Path(os.path.expanduser(self.cur["folder"]))
            d.mkdir(parents=True, exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(d)))

    def add(self, kind):
        self.items.append(panel_template(kind))
        self.refresh()
        self.plist.setCurrentRow(len(self.items) - 1)
        self.win.schedule_save()

    def duplicate(self):
        if not self.cur:
            return
        x = copy.deepcopy(self.cur)
        x["id"] = uuid.uuid4().hex[:8]
        x["name"] += " copy"
        self.items.append(x)
        self.refresh()
        self.plist.setCurrentRow(len(self.items) - 1)
        self.win.schedule_save()

    def delete(self):
        if not self.cur:
            return
        if QMessageBox.question(self, "Delete panel", f"Delete “{self.cur['name']}”?") != QMessageBox.Yes:
            return
        stop_panel(self.cur["id"])
        for v in self.win.settings.get("visualizers", []):
            if v.get("wrap") == self.cur["id"]:
                v["wrap"] = ""
        self.items.remove(self.cur)
        self.cur = None
        update_autostart(self.win.settings)
        self.refresh()
        self.win.schedule_save()

    def run(self):
        if not self.cur:
            return
        if self.cur["kind"] in ("nowplaying", "lyrics") and not media_available():
            QMessageBox.information(self, *missing_dep("media", "The lyrics panel" if self.cur["kind"] == "lyrics"
                                                       else "The now playing card"))
        if self.cur["kind"] == "launcher":
            Path(os.path.expanduser(self.cur["folder"])).mkdir(parents=True, exist_ok=True)
        self.win.save_now()
        if not panel_pids(self.cur["id"]):
            start_panel(self.cur)
        QTimer.singleShot(1500, self.refresh_status)

    def stop(self):
        if self.cur:
            stop_panel(self.cur["id"])
            QTimer.singleShot(600, self.refresh_status)

    def stop_all(self):
        for x in self.items:
            stop_panel(x["id"])
        QTimer.singleShot(600, self.refresh_status)

    def refresh_status(self):
        if not self.isVisible():
            return
        running = {x["id"] for x in self.items if panel_pids(x["id"])}
        for i, x in enumerate(self.items):
            item = self.plist.item(i)
            if item:
                item.setText(("●  " if x["id"] in running else "") + x["name"])
        on = bool(self.cur and self.cur["id"] in running)
        self.status.setText("● running" if on else "○ not running")
        self.status.setStyleSheet(f"color: {self.win.pal['ansi'][2] if on else self.win.pal['muted']};")


# ── Profiles tab ───────────────────────────────────────────────────

class SwatchStrip(QWidget):
    def __init__(self):
        super().__init__()
        self.cols = []
        self.setFixedHeight(22)

    def set_colors(self, cols):
        self.cols = list(cols)
        self.update()

    def paintEvent(self, e):
        if not self.cols:
            return
        qp = QPainter(self)
        qp.setRenderHint(QPainter.Antialiasing)
        w = self.width() / len(self.cols)
        for i, c in enumerate(self.cols):
            qp.fillRect(QRectF(i * w, 0, w + 0.5, self.height()), QColor(c))
        qp.end()


def palette_strip(p):
    return [p["background"], p["surface"], p["accent"], p["accent2"]] + p["ansi"][1:7] + [p["foreground"]]


class ProfilesTab(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.loading = False
        outer = QHBoxLayout(self)
        split = QSplitter()
        outer.addWidget(split)

        # profiles
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 10, 0)
        gb = QGroupBox("Desktop profiles")
        v = QVBoxLayout(gb)
        v.addWidget(hint_label("A profile remembers your colors, wallpaper, what Apply changes, album-art mode, "
                               "and which widgets, visualizers and panels are running - so “Gaming” and “Chill” "
                               "are one click apart."))
        self.plist = QListWidget()
        self.plist.setIconSize(self.plist.iconSize() * 1.4)
        self.plist.currentRowChanged.connect(self.show_details)
        self.plist.itemDoubleClicked.connect(lambda *_: self.switch())
        v.addWidget(self.plist, 1)
        self.details = hint_label("")
        v.addWidget(self.details)
        self.strip = SwatchStrip()
        v.addWidget(self.strip)
        row = QHBoxLayout()
        b_switch = QPushButton("Switch to it")
        b_switch.setObjectName("primary")
        b_switch.clicked.connect(self.switch)
        b_save = QPushButton("Save current setup as…")
        b_save.clicked.connect(self.save_new)
        row.addWidget(b_switch)
        row.addWidget(b_save)
        v.addLayout(row)
        row = QHBoxLayout()
        for label, fn in (("Update with current setup", self.update_selected), ("Rename…", self.rename),
                          ("Delete", self.delete)):
            b = QPushButton(label)
            b.clicked.connect(fn)
            row.addWidget(b)
        v.addLayout(row)
        lv.addWidget(gb, 1)

        gb = QGroupBox("Tray icon && keyboard shortcut")
        v = QVBoxLayout(gb)
        self.tray_cb = QCheckBox("Show WetPaint in the system tray (switch profiles and themes from there)")
        self.tray_cb.toggled.connect(self.toggle_tray)
        v.addWidget(self.tray_cb)
        b_short = QPushButton("Set up a keyboard shortcut for “Next profile”…")
        b_short.clicked.connect(self.setup_shortcut)
        v.addWidget(b_short)
        v.addWidget(hint_label("Middle-click the tray icon for the next profile. From a terminal or script: "
                               "themeforge --profile Gaming, themeforge --next-profile"))
        lv.addWidget(gb)
        split.addWidget(left)

        # album-art mode
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(10, 0, 0, 0)
        gb = QGroupBox("Album-art mode")
        v = QVBoxLayout(gb)
        self.album_cb = QCheckBox("Recolor my desktop to match the album art of whatever is playing")
        self.album_cb.setStyleSheet("font-weight: bold;")
        self.album_cb.toggled.connect(lambda on: self.set_album("enabled", on))
        v.addWidget(self.album_cb)
        v.addWidget(hint_label(PLAYERS_HINT + " Your saved theme isn't touched; WetPaint goes back to it when "
                               "you turn this off."))
        v.addWidget(section_label("What follows the album art"))
        grid = QGridLayout()
        self.album_targets = {}
        for i, (key, label) in enumerate(ALBUM_TARGETS):
            cb = QCheckBox(label.replace("&", "&&"))
            cb.toggled.connect(lambda on, k=key: self.toggle_album_target(k, on))
            self.album_targets[key] = cb
            grid.addWidget(cb, i // 2, i % 2)
        v.addLayout(grid)
        self.album_light = QCheckBox("Use light palettes")
        self.album_light.toggled.connect(lambda on: self.set_album("light", on))
        self.album_revert = QCheckBox("Go back to my own theme when the music stops (after 15 seconds)")
        self.album_revert.toggled.connect(lambda on: self.set_album("revert", on))
        v.addWidget(self.album_light)
        v.addWidget(self.album_revert)
        v.addWidget(section_label("Right now"))
        self.album_status = QLabel("Off")
        self.album_status.setWordWrap(True)
        v.addWidget(self.album_status)
        self.album_strip = SwatchStrip()
        v.addWidget(self.album_strip)
        v.addStretch()
        rv.addWidget(gb, 1)

        gb = QGroupBox("Wallpaper Engine")
        v = QVBoxLayout(gb)
        self.wpe_cb = QCheckBox("Match my Wallpaper Engine wallpaper")
        self.wpe_cb.setStyleSheet("font-weight: bold;")
        self.wpe_cb.toggled.connect(lambda on: self.set_wpe("enabled", on))
        v.addWidget(self.wpe_cb)
        v.addWidget(hint_label(
            "Whenever you pick a new wallpaper in Wallpaper Engine, WetPaint builds a palette from it and applies "
            "it to everything ticked on the Apply tab. Your wallpaper itself is left to Wallpaper Engine. Video and "
            "scene wallpapers use their preview image." if IS_WINDOWS else
            "Works with the Wallpaper Engine for KDE plugin: when you pick a new wallpaper there, WetPaint "
            "builds a palette from it and applies it to everything ticked on the Apply tab."))
        f = QFormLayout()
        self.wpe_monitor = QComboBox()
        self.wpe_monitor.currentIndexChanged.connect(
            lambda i: self.set_wpe("monitor", self.wpe_monitor.itemData(i) or ""))
        f.addRow("Follow", self.wpe_monitor)
        v.addLayout(f)
        self.wpe_light = QCheckBox("Use light palettes")
        self.wpe_light.toggled.connect(lambda on: self.set_wpe("light", on))
        v.addWidget(self.wpe_light)
        self.wpe_status = QLabel("Off")
        self.wpe_status.setWordWrap(True)
        v.addWidget(self.wpe_status)
        self.wpe_strip = SwatchStrip()
        v.addWidget(self.wpe_strip)
        row = QHBoxLayout()
        b = QPushButton("Match it again now")
        b.clicked.connect(lambda: self.set_wpe("last", ""))
        row.addWidget(b)
        self.wpe_pick_btn = QPushButton("Choose config file…")
        self.wpe_pick_btn.clicked.connect(self.pick_wpe_config)
        row.addWidget(self.wpe_pick_btn)
        row.addStretch()
        v.addLayout(row)
        rv.addWidget(gb)
        split.addWidget(right)
        split.setSizes([620, 620])

        self.timer = QTimer(self)
        self.timer.setInterval(2500)
        self.timer.timeout.connect(self.refresh_album_status)
        self.timer.start()

    @property
    def s(self):
        return self.win.settings

    def refresh(self):
        self.loading = True
        row = self.plist.currentRow()
        self.plist.clear()
        for x in self.s["profiles"]:
            cur = x["name"] == self.s.get("current_profile")
            self.plist.addItem(x["name"] + ("   ★ active" if cur else ""))
            self.plist.item(self.plist.count() - 1).setIcon(palette_icon(x["palette"], 48))
        if self.s["profiles"]:
            self.plist.setCurrentRow(min(max(row, 0), len(self.s["profiles"]) - 1))
        self.show_details(self.plist.currentRow())
        al = self.s["album"]
        self.album_cb.setChecked(bool(al.get("enabled")))
        for key, cb in self.album_targets.items():
            cb.setChecked(key in al.get("targets", []))
        self.album_light.setChecked(bool(al.get("light")))
        self.album_revert.setChecked(bool(al.get("revert", True)))
        self.tray_cb.setChecked(bool(self.s.get("tray")))
        wpe = self.s["wpe"]
        self.wpe_cb.setChecked(bool(wpe.get("enabled")))
        self.wpe_light.setChecked(bool(wpe.get("light")))
        self.fill_wpe_monitors()
        self.loading = False
        self.refresh_album_status()

    def selected(self):
        i = self.plist.currentRow()
        return self.s["profiles"][i] if 0 <= i < len(self.s["profiles"]) else None

    def show_details(self, _row):
        x = self.selected()
        if not x:
            self.details.setText("No profiles yet. Set your desktop up the way you like it, then "
                                 "“Save current setup as…”.")
            self.strip.set_colors([])
            return
        bits = [f"Palette: {x['palette'].get('name', 'custom')}"]
        for key, word in (("widgets", "widget"), ("visualizers", "visualizer"), ("panels", "panel")):
            n = len(x.get(key, []))
            bits.append(f"{n} {word}{'s' if n != 1 else ''}")
        if x.get("album"):
            bits.append("album-art mode on")
        if x.get("wallpaper"):
            bits.append(f"wallpaper {Path(x['wallpaper']).name}")
        self.details.setText(" · ".join(bits))
        self.strip.set_colors(palette_strip(x["palette"]))

    def save_new(self):
        name, ok = QInputDialog.getText(self, "Save profile", "Profile name (e.g. Gaming, Chill, Work):")
        name = (name or "").strip()
        if not ok or not name:
            return
        if any(x["name"] == name for x in self.s["profiles"]) and QMessageBox.question(
                self, "Save profile", f"Replace “{name}”?") != QMessageBox.Yes:
            return
        save_profile(self.s, name)
        self.win.save_now()
        self.refresh()
        self.win.statusBar().showMessage(f"Saved profile “{name}”", 5000)

    def update_selected(self):
        x = self.selected()
        if x:
            save_profile(self.s, x["name"])
            self.win.save_now()
            self.refresh()

    def rename(self):
        x = self.selected()
        if not x:
            return
        name, ok = QInputDialog.getText(self, "Rename profile", "New name:", text=x["name"])
        name = (name or "").strip()
        if ok and name and name != x["name"]:
            if self.s.get("current_profile") == x["name"]:
                self.s["current_profile"] = name
            x["name"] = name
            self.win.save_now()
            self.refresh()

    def delete(self):
        x = self.selected()
        if x and QMessageBox.question(self, "Delete profile", f"Delete “{x['name']}”?") == QMessageBox.Yes:
            self.s["profiles"].remove(x)
            if self.s.get("current_profile") == x["name"]:
                self.s["current_profile"] = ""
            self.win.save_now()
            self.refresh()

    def switch(self):
        x = self.selected()
        if not x:
            return
        log = self.win.targets_tab.append_log
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            switch_profile(self.s, x["name"], log)
        except Exception as e:
            QMessageBox.warning(self, "Switch profile", str(e))
        finally:
            QApplication.restoreOverrideCursor()
        self.win.note_saved()
        self.win.reload_everything(from_disk=False)
        self.win.statusBar().showMessage(f"Switched to “{x['name']}”", 6000)

    def set_album(self, key, val):
        if self.loading:
            return
        self.s["album"][key] = val
        self.service_settings_changed()

    def toggle_album_target(self, key, on):
        if self.loading:
            return
        t = [k for k in self.s["album"].get("targets", []) if k != key]
        if on:
            t.append(key)
        self.s["album"]["targets"] = t
        self.service_settings_changed()

    def fill_wpe_monitors(self):
        box, want = self.wpe_monitor, self.s["wpe"].get("monitor", "")
        box.blockSignals(True)
        box.clear()
        box.addItem("First monitor", "")
        path = find_wpe_config(self.s)
        try:
            selected = wpe_selected(path) if path else {}
        except Exception:
            selected = {}
        for i, mon in enumerate(selected):
            title = wpe_wallpaper_info(selected[mon])["title"]
            box.addItem(f"{wpe_monitor_label(mon, i)} - {title}", mon)
        if want and box.findData(want) < 0:
            box.addItem(wpe_monitor_label(want, box.count() - 1) + " (not connected)", want)
        box.setCurrentIndex(max(0, box.findData(want)))
        box.blockSignals(False)
        self.wpe_pick_btn.setVisible(path is None or bool(self.s["wpe"].get("config")))

    def set_wpe(self, key, value):
        if self.loading:
            return
        self.s["wpe"][key] = value
        if key != "last":
            self.s["wpe"]["last"] = ""                # re-match with the new setting
        if key == "enabled" and value and not find_wpe_config(self.s):
            QMessageBox.information(
                self, "Wallpaper Engine not found",
                "WetPaint couldn't find Wallpaper Engine's config.json in your Steam libraries. Click "
                "“Choose config file…” and pick it from the folder Wallpaper Engine is installed in "
                "(…\\steamapps\\common\\wallpaper_engine)." if IS_WINDOWS else
                "WetPaint couldn't find a desktop using the Wallpaper Engine for KDE plugin. Set one up in "
                "Desktop and Wallpaper settings, then try again.")
        self.service_settings_changed()
        self.refresh_wpe_status()

    def pick_wpe_config(self):
        start = next((str(lib / "steamapps" / "common") for lib in steam_libraries()), str(HOME))
        path, _ = QFileDialog.getOpenFileName(self, "Wallpaper Engine's config.json", start, "config.json (*.json)")
        if path:
            self.s["wpe"]["config"] = path
            self.set_wpe("config", path)
            self.fill_wpe_monitors()

    def refresh_wpe_status(self):
        wpe = self.s["wpe"]
        if not wpe.get("enabled"):
            self.wpe_status.setText("Off")
            self.wpe_strip.set_colors([])
            return
        try:
            st = json.loads(WPE_STATUS_FILE.read_text(encoding="utf-8"))
        except Exception:
            st = {}
        state = st.get("state")
        if not tf_pids("--service"):
            self.wpe_status.setText("Starting…")
        elif state == "on":
            self.wpe_status.setText(f"Matching <b>{html.escape(st.get('title') or 'your wallpaper')}</b>")
            self.wpe_strip.set_colors(palette_strip(st["palette"]) if valid_palette(st.get("palette", {})) else [])
            return
        elif state == "missing":
            self.wpe_status.setText("Wallpaper Engine not found - choose its config.json.")
        elif state == "error":
            self.wpe_status.setText(f"Couldn't match {html.escape(st.get('title') or 'the wallpaper')}: "
                                    f"{html.escape(st.get('message', ''))}")
        else:
            self.wpe_status.setText("Waiting for Wallpaper Engine…")
        self.wpe_strip.set_colors([])

    def toggle_tray(self, on):
        if self.loading:
            return
        self.s["tray"] = on
        self.service_settings_changed()

    def service_settings_changed(self):
        self.win.save_now()
        update_autostart(self.s)
        if service_wanted(self.s):
            if self.s["album"].get("enabled") and not media_available():
                QMessageBox.information(self, *missing_dep("media", "Album-art mode"))
            ensure_service()

    def setup_shortcut(self):
        if IS_WINDOWS:
            path = install_shortcut_entry()
            if not path.exists():
                QMessageBox.warning(self, "Keyboard shortcut", "Windows didn't create the shortcut.")
                return
            QMessageBox.information(
                self, "Keyboard shortcut",
                "Press Ctrl+Alt+Shift+T anywhere to switch to your next profile.\n\n"
                "To use different keys, right-click “WetPaint Next Profile” in the Start menu → "
                "Open file location → Properties, and set “Shortcut key”.\n\n"
                f"({path})")
            return
        path = install_shortcut_entry()
        QMessageBox.information(
            self, "Keyboard shortcut",
            "Added “WetPaint: Next profile” to your app menu.\n\n"
            "System Settings will open on the Shortcuts page. There:\n"
            "  1. Click “Add New” → “Application…”\n"
            "  2. Pick “WetPaint: Next profile”\n"
            "  3. Click its shortcut button and press the keys you want (e.g. Meta+Shift+T)\n\n"
            f"({path})")
        subprocess.Popen(["systemsettings", "kcm_keys"], start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def refresh_album_status(self):
        if not self.isVisible():
            return
        self.refresh_wpe_status()
        al = self.s["album"]
        if not al.get("enabled"):
            self.album_status.setText("Off")
            self.album_strip.set_colors([])
            return
        running = bool(tf_pids("--service"))
        try:
            st = json.loads(ALBUM_STATUS_FILE.read_text(encoding="utf-8"))
        except Exception:
            st = {}
        if not running:
            self.album_status.setText("Starting…")
        elif st.get("state") == "on":
            self.album_status.setText(f"Matching <b>{st.get('title') or 'Unknown'}</b> — {st.get('artist') or ''}")
            self.album_strip.set_colors(palette_strip(st["palette"]) if valid_palette(st.get("palette", {}))
                                        else [])
        else:
            self.album_status.setText("Waiting for music…")
            self.album_strip.set_colors([])


# ── Targets tab ────────────────────────────────────────────────────

class TargetsTab(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        outer = QHBoxLayout(self)
        split = QSplitter()
        outer.addWidget(split)

        # left: the targets, scrollable
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setMinimumWidth(420)
        inner = QWidget()
        lv = QVBoxLayout(inner)
        lv.setContentsMargins(0, 0, 10, 0)
        lv.setSizeConstraint(QVBoxLayout.SetMinimumSize)
        gb = QGroupBox("What “Apply to desktop” changes")
        g = QGridLayout(gb)
        g.setColumnStretch(0, 1)
        g.setVerticalSpacing(2)
        self.checks = {}
        for i, (key, name, desc, exe, _fn) in enumerate(TARGETS):
            cb = QCheckBox(name.replace("&", "&&"))
            cb.setStyleSheet("font-weight: bold;")
            cb.toggled.connect(lambda on, k=key: self.toggle(k, on))
            self.checks[key] = cb
            ok, why = target_available(exe)
            st = QLabel("" if ok else "not installed")
            st.setObjectName("warn")
            st.setToolTip(why)
            cb.setToolTip(desc)
            g.addWidget(cb, i * 2, 0)
            g.addWidget(st, i * 2, 1, Qt.AlignRight)
            d = hint_label(desc)
            d.setContentsMargins(26, 0, 0, 8)
            g.addWidget(d, i * 2 + 1, 0, 1, 2)
        lv.addWidget(gb)
        lv.addStretch()
        scroll.setWidget(inner)
        split.addWidget(scroll)

        # right: options, actions, log, updates
        right = QWidget()
        v = QVBoxLayout(right)
        v.setContentsMargins(10, 0, 0, 0)
        gb = QGroupBox("Options")
        f = QFormLayout(gb)
        self.bools = {}
        if IS_WINDOWS:
            self.mode_box = QComboBox()
            for key, label in WIN_MODES:
                self.mode_box.addItem(label, key)
            self.mode_box.currentIndexChanged.connect(lambda i: self.set_opt("win_mode", self.mode_box.itemData(i)))
            f.addRow("Light / dark mode", self.mode_box)
            opts = [("win_titlebars", "Color window title bars and borders with the accent", True),
                    ("win_taskbar", "Color Start, the taskbar and the action center too", False)]
        else:
            self.icon_box = QComboBox()
            self.icon_box.addItem("Keep my current icon theme", "")
            for name in sorted(installed_icon_themes(), key=str.lower):
                self.icon_box.addItem(name, name)
            self.icon_box.currentIndexChanged.connect(
                lambda i: self.set_opt("icon_theme", self.icon_box.itemData(i)))
            f.addRow("Icon theme", self.icon_box)
            opts = [("papirus_folders", "Recolor Papirus folders to match the accent", True),
                    ("kde_accent", "Set the KDE accent color too", True)]
        for key, label, default in opts:
            cb = QCheckBox(label)
            cb.toggled.connect(lambda on, k=key: self.set_opt(k, on))
            self.bools[key] = (cb, default)
            f.addRow("", cb)
        clients = discord_clients()
        f.addRow("Discord", QLabel(", ".join(n for n, _ in clients) if clients else "no theme-capable client found"))
        b_exports = QPushButton("Open exported themes folder")
        b_exports.clicked.connect(lambda *_: (EXPORT_DIR.mkdir(parents=True, exist_ok=True),
                                              QDesktopServices.openUrl(QUrl.fromLocalFile(str(EXPORT_DIR)))))
        f.addRow("Vivaldi", b_exports)
        v.addWidget(gb)

        row = QHBoxLayout()
        b_apply = QPushButton("Apply to desktop")
        b_apply.setObjectName("primary")
        b_apply.clicked.connect(self.win.apply_desktop)
        b_restore = QPushButton("Restore my original files…")
        b_restore.clicked.connect(self.restore)
        b_folder = QPushButton("Open WetPaint folder")
        b_folder.clicked.connect(lambda *_: QDesktopServices.openUrl(QUrl.fromLocalFile(str(CFG_DIR))))
        row.addWidget(b_apply)
        row.addWidget(b_restore)
        row.addWidget(b_folder)
        row.addStretch()
        v.addLayout(row)
        v.addWidget(section_label("Log"))
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        v.addWidget(self.log, 1)
        v.addWidget(hint_label(
            "Before changing any of your config files for the first time, WetPaint copies the original "
            f"into {ORIG_DIR}. “Restore” puts those back, plus "
            + ("your Windows accent color and light/dark mode." if IS_WINDOWS
               else "your KDE colors, accent and icon theme.")))
        split.addWidget(right)
        split.setSizes([560, 720])

        gb = QGroupBox("Updates")
        row = QHBoxLayout(gb)
        row.addWidget(QLabel(f"WetPaint {VERSION}"))
        self.auto_update = QCheckBox("Check for updates when WetPaint starts")
        self.auto_update.toggled.connect(self.toggle_auto_update)
        row.addWidget(self.auto_update)
        b_check = QPushButton("Check now")
        b_check.clicked.connect(lambda *_: self.win.check_updates(manual=True))
        row.addWidget(b_check)
        self.update_status = QLabel()
        self.update_status.setObjectName("muted")
        row.addWidget(self.update_status, 1)
        b_gh = QPushButton("GitHub page")
        b_gh.clicked.connect(lambda *_: QDesktopServices.openUrl(QUrl(f"https://github.com/{GITHUB_REPO}")))
        row.addWidget(b_gh)
        v.addWidget(gb)
        if is_git_checkout():
            self.update_status.setText("Running from a git checkout - update with git pull.")

    def toggle_auto_update(self, on):
        self.win.settings["check_updates"] = on
        self.win.schedule_save()

    def set_opt(self, key, val):
        self.win.settings[key] = val
        self.win.schedule_save()

    def refresh(self):
        st = self.win.settings
        for key, cb in self.checks.items():
            cb.blockSignals(True)
            cb.setChecked(bool(st["targets"].get(key)))
            cb.blockSignals(False)
        for key, (w, default) in self.bools.items():
            w.blockSignals(True)
            w.setChecked(bool(st.get(key, default)))
            w.blockSignals(False)
        if IS_WINDOWS:
            self.mode_box.blockSignals(True)
            self.mode_box.setCurrentIndex(max(0, self.mode_box.findData(st.get("win_mode", "auto"))))
            self.mode_box.blockSignals(False)
        else:
            self.icon_box.blockSignals(True)
            idx = self.icon_box.findData(st.get("icon_theme", ""))
            if idx < 0:
                self.icon_box.addItem(f"{st['icon_theme']} (not installed)", st["icon_theme"])
                idx = self.icon_box.count() - 1
            self.icon_box.setCurrentIndex(idx)
            self.icon_box.blockSignals(False)
        self.auto_update.blockSignals(True)
        self.auto_update.setChecked(bool(self.win.settings.get("check_updates", True)))
        self.auto_update.blockSignals(False)

    def toggle(self, key, on):
        self.win.settings["targets"][key] = on
        if key == "wallpaper":
            self.win.colors_tab.refresh()
        self.win.schedule_save()

    def append_log(self, text):
        self.log.appendPlainText(text)
        QApplication.processEvents()

    def restore(self):
        if QMessageBox.question(self, "Restore originals",
                                "Put back the files WetPaint changed, as they were before its first apply?"
                                ) != QMessageBox.Yes:
            return
        self.log.appendPlainText(f"— Restoring originals at {time.strftime('%H:%M:%S')} —")
        restore_originals(self.win.settings, self.append_log)
        self.win.save_now()


class CommunityDialog(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.themes = []
        self.setWindowTitle("Community themes")
        self.resize(640, 560)
        v = QVBoxLayout(self)
        v.addWidget(hint_label(f"Themes shared by other WetPaint users in github.com/{GITHUB_REPO}. "
                               "Installing one adds it to your Theme list - nothing changes until you Apply."))
        self.status = QLabel("Loading…")
        self.status.setObjectName("muted")
        v.addWidget(self.status)
        self.list = QListWidget()
        self.list.setIconSize(QSize(180, 28))
        self.list.setWordWrap(True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.itemDoubleClicked.connect(lambda *_: self.install(True))
        v.addWidget(self.list, 1)
        row = QHBoxLayout()
        b_share = QPushButton("How to share yours")
        b_share.clicked.connect(lambda *_: QDesktopServices.openUrl(
            QUrl(f"https://github.com/{GITHUB_REPO}/blob/main/CONTRIBUTING.md")))
        row.addWidget(b_share)
        row.addStretch()
        b_install = QPushButton("Install")
        b_install.clicked.connect(lambda *_: self.install(False))
        b_use = QPushButton("Install && use")
        b_use.setObjectName("primary")
        b_use.clicked.connect(lambda *_: self.install(True))
        b_close = QPushButton("Close")
        b_close.clicked.connect(self.reject)
        for b in (b_install, b_use, b_close):
            row.addWidget(b)
        v.addLayout(row)
        win.run_in_thread(fetch_community_themes, self.loaded)

    def loaded(self, themes, err):
        if err:
            self.status.setText(f"Couldn't load community themes: {err}")
            return
        self.themes = themes or []
        mine = set(list_user_themes())
        self.status.setText(f"{len(self.themes)} themes")
        for t in self.themes:
            pm = QPixmap(180, 28)
            pm.fill(Qt.transparent)
            qp = QPainter(pm)
            cols = palette_strip(t["palette"])
            w = 180 / len(cols)
            for i, c in enumerate(cols):
                qp.fillRect(QRectF(i * w, 0, w + 0.5, 28), QColor(c))
            qp.end()
            label = t["name"] + (f"  ·  by {t['author']}" if t["author"] else "")
            if t["name"] in mine:
                label += "  ·  installed"
            if t["description"]:
                label += f"\n{t['description']}"
            item = QListWidgetItem(QIcon(pm), label)
            self.list.addItem(item)
        if self.themes:
            self.list.setCurrentRow(0)

    def install(self, use):
        i = self.list.currentRow()
        if not 0 <= i < len(self.themes):
            return
        t = self.themes[i]
        if t["name"] in list_user_themes():
            name = t["name"]
        else:
            name = self.win.install_theme(t["palette"], t["name"])
        self.win.populate_presets(self.win.pal.get("name"))
        if use:
            self.win.set_palette(load_user_theme(name))
            self.accept()
        else:
            self.list.item(i).setText(self.list.item(i).text().split("\n")[0] + "  ·  installed")


class _Bridge(QObject):
    """Carries a background thread's result back to the GUI thread."""
    done = Signal(object, object)


# ── main window ────────────────────────────────────────────────────

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.settings = load_settings()
        self.setWindowTitle("WetPaint")
        self.setWindowIcon(app_icon())
        self.resize(1320, 860)

        central = QWidget()
        v = QVBoxLayout(central)
        v.setContentsMargins(16, 12, 16, 8)
        top = QHBoxLayout()
        title = QLabel("WetPaint")
        title.setObjectName("title")
        sub = QLabel("one palette for your whole desktop")
        sub.setObjectName("muted")
        top.addWidget(title)
        top.addSpacing(10)
        top.addWidget(sub)
        top.addStretch()
        top.addWidget(QLabel("Theme"))
        self.preset_box = QComboBox()
        self.preset_box.setMinimumWidth(220)
        self.preset_box.setPlaceholderText("Custom")
        self.preset_box.activated.connect(self.load_preset)
        top.addWidget(self.preset_box)
        b_save = QPushButton("Save as…")
        b_save.clicked.connect(self.save_theme)
        self.b_del = QPushButton("Delete")
        self.b_del.clicked.connect(self.delete_theme)
        b_more = QToolButton()
        b_more.setText("More ▾")
        b_more.setPopupMode(QToolButton.InstantPopup)
        mm = QMenu(b_more)
        mm.addAction("Browse community themes…").triggered.connect(self.browse_community)
        mm.addAction("Import a theme file…").triggered.connect(self.import_theme)
        mm.addAction("Export this theme…").triggered.connect(self.export_theme)
        mm.addSeparator()
        mm.addAction("Share your theme on GitHub").triggered.connect(lambda *_: QDesktopServices.openUrl(
            QUrl(f"https://github.com/{GITHUB_REPO}/blob/main/CONTRIBUTING.md")))
        b_more.setMenu(mm)
        top.addWidget(b_save)
        top.addWidget(self.b_del)
        top.addWidget(b_more)
        top.addSpacing(10)
        b_apply = QPushButton("Apply to desktop")
        b_apply.setObjectName("primary")
        b_apply.clicked.connect(self.apply_desktop)
        top.addWidget(b_apply)
        v.addLayout(top)

        # "new version available" banner, hidden until the updater finds something
        self.pending_release = None
        self.banner = QFrame()
        self.banner.setObjectName("banner")
        bl = QHBoxLayout(self.banner)
        bl.setContentsMargins(12, 6, 8, 6)
        self.banner_text = QLabel()
        bl.addWidget(self.banner_text, 1)
        for label, fn, primary in (("What's new", self.open_release, False),
                                   ("Update now", self.update_now, True),
                                   ("Skip this version", self.skip_version, False),
                                   ("✕", self.banner_close, False)):
            b = QPushButton(label)
            if primary:
                b.setObjectName("primary")
                self.banner_update_btn = b
            b.clicked.connect(fn)
            bl.addWidget(b)
        self.banner.hide()
        v.addWidget(self.banner)
        self._bridges = []

        self.tabs = QTabWidget()
        self.colors_tab = ColorsTab(self)
        self.widgets_tab = WidgetsTab(self)
        self.vis_tab = VisualizersTab(self)
        self.panels_tab = PanelsTab(self)
        self.profiles_tab = ProfilesTab(self)
        self.targets_tab = TargetsTab(self)
        self.fx_tab = EffectsTab(self) if IS_WINDOWS else None
        self.tabs.addTab(self.colors_tab, "Colors")
        if not IS_WINDOWS:                   # conky widgets are Linux-only; panels cover the same ground
            self.tabs.addTab(self.widgets_tab, "Widgets")
        self.tabs.addTab(self.vis_tab, "Visualizers")
        self.tabs.addTab(self.panels_tab, "Panels")
        self.tabs.addTab(self.profiles_tab, "Profiles")
        if self.fx_tab:
            self.tabs.addTab(self.fx_tab, "Effects")
        self.tabs.addTab(self.targets_tab, "Apply && targets")
        v.addWidget(self.tabs, 1)
        self.setCentralWidget(central)

        self.qss_timer = QTimer(self)
        self.qss_timer.setSingleShot(True)
        self.qss_timer.setInterval(120)
        self.qss_timer.timeout.connect(self.restyle)
        self.save_timer = QTimer(self)
        self.save_timer.setSingleShot(True)
        self.save_timer.setInterval(800)
        self.save_timer.timeout.connect(self.save_now)

        self.own_mtime = _mtime(SETTINGS_FILE)
        self.ext_timer = QTimer(self)
        self.ext_timer.setInterval(1500)
        self.ext_timer.timeout.connect(self.check_external_changes)
        self.ext_timer.start()

        self.populate_presets(self.pal.get("name"))
        self.restyle()
        self.refresh_tabs()
        ensure_kwin_rule()
        self.statusBar().showMessage(f"WetPaint {VERSION} - edits are previewed here; "
                                     "nothing on your desktop changes until you Apply.")
        QTimer.singleShot(2500, self.maybe_check_updates)

    @property
    def pal(self):
        return self.settings["palette"]

    # ── palette editing
    def set_palette(self, p):
        self.settings["palette"] = copy.deepcopy(p)
        self.populate_presets(p.get("name"))
        self.colors_tab.refresh()
        self.palette_changed()

    def mark_custom(self):
        if self.pal.get("name") in PRESETS or self.pal.get("name") in list_user_themes():
            self.pal["name"] = self.pal["name"] + " (edited)"
        self.preset_box.setCurrentIndex(-1)

    def edit_palette(self, key, c):
        self.pal[key] = c
        self.mark_custom()
        self.palette_changed()

    def edit_ansi(self, i, c):
        self.pal["ansi"][i] = c
        self.mark_custom()
        self.palette_changed()

    def edit_gradient(self, i, c):
        self.pal["gradient"][i] = c
        self.mark_custom()
        self.palette_changed()

    def set_gradient(self, g):
        self.pal["gradient"] = list(g)
        self.mark_custom()
        self.colors_tab.refresh()
        self.palette_changed()

    def refresh_tabs(self):
        for tab in (self.colors_tab, self.widgets_tab, self.vis_tab, self.panels_tab, self.profiles_tab,
                    self.targets_tab, self.fx_tab):
            if tab:
                tab.refresh()

    def reload_everything(self, from_disk=True):
        if from_disk:
            self.settings = load_settings()
            self.own_mtime = _mtime(SETTINGS_FILE)
        self.populate_presets(self.pal.get("name"))
        self.restyle()
        self.refresh_tabs()

    def note_saved(self):
        self.own_mtime = _mtime(SETTINGS_FILE)

    def check_external_changes(self):
        """The tray, a shortcut or album-art mode may have changed the settings file."""
        m = _mtime(SETTINGS_FILE)
        if m and m != self.own_mtime and not self.save_timer.isActive():
            self.reload_everything()
            self.statusBar().showMessage("Picked up changes made outside this window.", 4000)

    def palette_changed(self):
        self.colors_tab.preview.set_palette(self.pal)
        self.widgets_tab.refresh_preview()
        self.vis_tab.refresh_preview()
        self.panels_tab.refresh_preview()
        if self.fx_tab:
            self.fx_tab.set_palette(self.pal)
        self.widgets_tab.build_block_form()
        self.qss_timer.start()
        self.schedule_save()

    def restyle(self):
        QApplication.instance().setStyleSheet(app_qss(self.pal))

    # ── presets / saved themes
    def populate_presets(self, select=None):
        box = self.preset_box
        box.blockSignals(True)
        box.clear()
        for name in PRESETS:
            box.addItem(name, ("builtin", name))
        users = list_user_themes()
        if users:
            box.insertSeparator(box.count())
            for name in users:
                box.addItem(f"★ {name}", ("user", name))
        idx = -1
        for i in range(box.count()):
            d = box.itemData(i)
            if d and d[1] == select:
                idx = i
        box.setCurrentIndex(idx)
        box.blockSignals(False)
        d = box.currentData()
        self.b_del.setEnabled(bool(d and d[0] == "user"))

    def load_preset(self, idx):
        d = self.preset_box.itemData(idx)
        if not d:
            return
        kind, name = d
        if kind == "builtin":
            p = copy.deepcopy(PRESETS[name])
        else:
            try:
                p = load_user_theme(name)
            except Exception as e:
                QMessageBox.warning(self, "WetPaint", f"Couldn't load that theme: {e}")
                return
        self.set_palette(p)

    def save_theme(self):
        name, ok = QInputDialog.getText(self, "Save theme", "Theme name:",
                                        text=self.pal.get("name", "").replace(" (edited)", ""))
        name = re.sub(r"[/\\:*?\"<>|]", "", name or "").strip()
        if not ok or not name:
            return
        THEMES_DIR.mkdir(parents=True, exist_ok=True)
        path = THEMES_DIR / f"{name}.json"
        if path.exists() and QMessageBox.question(self, "Save theme", f"Replace “{name}”?") != QMessageBox.Yes:
            return
        self.pal["name"] = name
        path.write_text(json.dumps(self.pal, indent=2), encoding="utf-8")
        self.populate_presets(name)
        self.save_now()
        self.statusBar().showMessage(f"Saved “{name}”", 4000)

    def delete_theme(self):
        d = self.preset_box.currentData()
        if not d or d[0] != "user":
            return
        if QMessageBox.question(self, "Delete theme", f"Delete saved theme “{d[1]}”?") == QMessageBox.Yes:
            (THEMES_DIR / f"{d[1]}.json").unlink(missing_ok=True)
            self.populate_presets(None)

    # ── sharing themes
    def install_theme(self, p, name=None):
        name = re.sub(r"[/\\:*?\"<>|]", "", name or p.get("name") or "Imported").strip() or "Imported"
        THEMES_DIR.mkdir(parents=True, exist_ok=True)
        base, n = name, 2
        while (THEMES_DIR / f"{name}.json").exists():
            name = f"{base} {n}"
            n += 1
        p = copy.deepcopy(p)
        p["name"] = name
        (THEMES_DIR / f"{name}.json").write_text(json.dumps(p, indent=2), encoding="utf-8")
        return name

    def import_theme(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import a WetPaint theme", str(HOME), "Themes (*.json)")
        if not path:
            return
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            p = data.get("palette", data)
            p.setdefault("name", data.get("name") or Path(path).stem)
            if "gradient" not in p and all(k in p for k, _ in ROLES) and len(p.get("ansi", [])) == 16:
                p["gradient"] = default_gradient(p)
            if not valid_palette(p):
                raise ValueError("it isn't a WetPaint theme (some colors are missing)")
        except Exception as e:
            QMessageBox.warning(self, "Import theme", f"Couldn't import {Path(path).name}:\n{e}")
            return
        name = self.install_theme(p)
        self.set_palette(load_user_theme(name))
        self.statusBar().showMessage(f"Imported “{name}”", 5000)

    def export_theme(self):
        name = self.pal.get("name", "My theme").replace(" (edited)", "")
        fname = re.sub(r"[^\w -]", "", name).strip() or "theme"
        path, _ = QFileDialog.getSaveFileName(self, "Export this theme", str(HOME / f"{fname}.json"),
                                              "Themes (*.json)")
        if path:
            author = self.settings.get("theme_author", "")
            out = {"name": name, "author": author, "description": "", "palette": self.pal}
            Path(path).write_text(json.dumps(out, indent=2), encoding="utf-8")
            self.statusBar().showMessage(f"Exported to {path}", 6000)

    def browse_community(self):
        CommunityDialog(self).exec()

    # ── applying / saving
    def apply_desktop(self):
        self.save_now()
        log = self.targets_tab.append_log
        log(f"— Applying “{self.pal.get('name', 'custom')}” at {time.strftime('%H:%M:%S')} —")
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            n = apply_all(self.settings, log)
        finally:
            QApplication.restoreOverrideCursor()
        log("")
        self.save_now()
        self.widgets_tab.refresh_status()
        self.statusBar().showMessage(f"Applied to {n} target(s) — details on the Apply & targets tab.", 8000)

    # ── updates
    def run_in_thread(self, fn, callback):
        bridge = _Bridge()
        bridge.done.connect(callback)
        self._bridges.append(bridge)

        def work():
            try:
                res, err = fn(), None
            except Exception as e:
                res, err = None, e
            bridge.done.emit(res, err)

        threading.Thread(target=work, daemon=True).start()

    def maybe_check_updates(self):
        s = self.settings
        if not s.get("check_updates", True) or is_git_checkout():
            return
        if time.time() - s.get("last_update_check", 0) < 6 * 3600:
            return
        self.check_updates(manual=False)

    def check_updates(self, manual=False):
        if is_git_checkout():
            if manual:
                QMessageBox.information(self, "Updates", "This copy of WetPaint is a git checkout.\n"
                                        "Update it with:  git pull")
            return
        self.targets_tab.update_status.setText("Checking GitHub…")
        self.run_in_thread(check_for_update, lambda rel, err: self.on_update_checked(rel, err, manual))

    def on_update_checked(self, rel, err, manual):
        self.settings["last_update_check"] = time.time()
        self.schedule_save()
        status = self.targets_tab.update_status
        if err:
            status.setText(f"Couldn't check: {err}")
            if manual:
                QMessageBox.warning(self, "Updates", f"Couldn't check for updates:\n{err}")
            return
        if not rel:
            status.setText(f"You're on the latest version ({VERSION}).")
            return
        status.setText(f"Version {rel['version']} is available.")
        if not manual and rel["version"] == self.settings.get("skip_version"):
            return
        self.pending_release = rel
        if manual_update_hint():
            self.banner_text.setText(f"<b>WetPaint {rel['version']}</b> is out — you have {VERSION}. "
                                     + manual_update_hint())
            self.banner_update_btn.hide()
        else:
            self.banner_text.setText(f"<b>WetPaint {rel['version']}</b> is out — you have {VERSION}.")
            self.banner_update_btn.setEnabled(True)
        self.banner.show()

    def open_release(self):
        if self.pending_release:
            QDesktopServices.openUrl(QUrl(self.pending_release["url"]))

    def skip_version(self):
        if self.pending_release:
            self.settings["skip_version"] = self.pending_release["version"]
            self.schedule_save()
        self.banner.hide()

    def banner_close(self):
        self.banner.hide()

    def update_now(self):
        rel = self.pending_release
        if not rel:
            return
        self.banner_update_btn.setEnabled(False)
        self.banner_text.setText(f"Downloading WetPaint {rel['version']}…")
        self.run_in_thread(lambda: install_update(rel), self.on_updated)

    def on_updated(self, version, err):
        if err:
            self.banner_update_btn.setEnabled(True)
            self.banner_text.setText("Update failed.")
            QMessageBox.warning(self, "Update failed", f"WetPaint wasn't changed:\n{err}")
            return
        self.banner.hide()
        rel = self.pending_release or {}
        if rel.get("installer"):
            QMessageBox.information(self, "Updating", f"WetPaint closes now, installs {version} and opens again."
                                    " Panels and visualizers that are running come back too.")
            self.save_now()
            run_windows_installer(rel["installer"], self.settings)
            QApplication.quit()
            return
        self.targets_tab.update_status.setText(f"Updated to {version} - restart to use it.")
        if QMessageBox.question(self, "Update installed",
                                f"WetPaint {version} is installed.\nRestart now?") == QMessageBox.Yes:
            self.restart()

    def restart(self):
        self.save_now()
        # running windows and the service are still the old code - restart them too
        for v in self.settings.get("visualizers", []):
            if vis_pids(v["id"]):
                stop_visualizer(v["id"])
                start_visualizer(v)
        for x in self.settings.get("panels", []):
            if panel_pids(x["id"]):
                stop_panel(x["id"])
                start_panel(x)
        if tf_pids("--service"):
            stop_tf_process("--service")
            for _ in range(30):
                if not tf_pids("--service"):
                    break
                time.sleep(0.1)
            ensure_service()
        if IS_WINDOWS:
            subprocess.Popen(self_command(), **QUIET)
            QApplication.quit()
        else:
            os.execv(sys.executable, [sys.executable, str(SCRIPT)])

    def schedule_save(self):
        self.save_timer.start()

    def save_now(self):
        self.save_timer.stop()
        try:
            save_settings(self.settings)
            self.own_mtime = _mtime(SETTINGS_FILE)
        except Exception as e:
            self.statusBar().showMessage(f"Couldn't save settings: {e}", 8000)

    def closeEvent(self, e):
        self.save_now()
        super().closeEvent(e)


# ════════════════════════════════════════════════════════════════════
#  Windows: windows, live thumbnails and input hooks (ctypes)
#  Used by the dock, the window effects and the Alt+Tab switcher.
# ════════════════════════════════════════════════════════════════════

SHELL_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Windows.UI.Core.CoreWindow",
                 "NotifyIconOverflowWindow", "TopLevelWindowForOverflowXamlIsland", "XamlExplorerHostIslandWindow"}
EVENT_SYSTEM_FOREGROUND, EVENT_SYSTEM_MINIMIZESTART, EVENT_SYSTEM_MINIMIZEEND = 0x0003, 0x0016, 0x0017
EVENT_OBJECT_DESTROY, EVENT_OBJECT_SHOW, EVENT_OBJECT_HIDE = 0x8001, 0x8002, 0x8003
EVENT_OBJECT_LOCATIONCHANGE, EVENT_OBJECT_NAMECHANGE = 0x800B, 0x800C
EVENT_OBJECT_CLOAKED, EVENT_OBJECT_UNCLOAKED = 0x8017, 0x8018
VK_TAB, VK_SHIFT, VK_CONTROL, VK_MENU, VK_ESCAPE, VK_RETURN = 0x09, 0x10, 0x11, 0x12, 0x1B, 0x0D
VK_LEFT, VK_UP, VK_RIGHT, VK_DOWN, VK_LWIN, VK_RWIN = 0x25, 0x26, 0x27, 0x28, 0x5B, 0x5C
VK_LMENU, VK_RMENU, VK_MASK = 0xA4, 0xA5, 0xE8          # 0xE8 is unassigned: used to mask a lone Alt


class Win32:
    """ctypes bindings (user32, dwmapi, kernel32, gdi32, shell32), created on first use on Windows."""
    _inst = None

    @classmethod
    def get(cls):
        if cls._inst is None:
            cls._inst = cls()
        return cls._inst

    def __init__(self):
        import ctypes
        from ctypes import wintypes as wt
        self.ct, self.wt = ctypes, wt
        u = self.u = ctypes.WinDLL("user32", use_last_error=True)
        d = self.d = ctypes.WinDLL("dwmapi")
        k = self.k = ctypes.WinDLL("kernel32", use_last_error=True)
        g = self.g = ctypes.WinDLL("gdi32")
        sh = self.sh = ctypes.WinDLL("shell32")
        H, P = wt.HWND, ctypes.POINTER
        LRESULT = ctypes.c_ssize_t
        self.LRESULT = LRESULT

        def sig(fn, res, *args):
            fn.restype, fn.argtypes = res, list(args)
            return fn

        class THUMB(ctypes.Structure):                    # DWM_THUMBNAIL_PROPERTIES
            _fields_ = [("dwFlags", wt.DWORD), ("rcDestination", wt.RECT), ("rcSource", wt.RECT),
                        ("opacity", ctypes.c_ubyte), ("fVisible", wt.BOOL), ("fSourceClientAreaOnly", wt.BOOL)]

        class KBD(ctypes.Structure):                      # KBDLLHOOKSTRUCT
            _fields_ = [("vkCode", wt.DWORD), ("scanCode", wt.DWORD), ("flags", wt.DWORD), ("time", wt.DWORD),
                        ("dwExtraInfo", ctypes.c_size_t)]

        class MOUSEINPUT(ctypes.Structure):
            _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD), ("dwFlags", wt.DWORD),
                        ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

        class KEYBDINPUT(ctypes.Structure):
            _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD), ("time", wt.DWORD),
                        ("dwExtraInfo", ctypes.c_size_t)]

        class _U(ctypes.Union):
            _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]

        class INPUT(ctypes.Structure):
            _fields_ = [("type", wt.DWORD), ("u", _U)]

        class MONITORINFO(ctypes.Structure):
            _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT), ("rcWork", wt.RECT), ("dwFlags", wt.DWORD)]

        class WINDOWPLACEMENT(ctypes.Structure):
            _fields_ = [("length", wt.UINT), ("flags", wt.UINT), ("showCmd", wt.UINT), ("ptMinPosition", wt.POINT),
                        ("ptMaxPosition", wt.POINT), ("rcNormalPosition", wt.RECT)]

        class ANIMATIONINFO(ctypes.Structure):
            _fields_ = [("cbSize", wt.UINT), ("iMinAnimate", ctypes.c_int)]

        class APPBARDATA(ctypes.Structure):
            _fields_ = [("cbSize", wt.DWORD), ("hWnd", H), ("uCallbackMessage", wt.UINT), ("uEdge", wt.UINT),
                        ("rc", wt.RECT), ("lParam", wt.LPARAM)]

        class ICONINFO(ctypes.Structure):
            _fields_ = [("fIcon", wt.BOOL), ("xHotspot", wt.DWORD), ("yHotspot", wt.DWORD),
                        ("hbmMask", wt.HBITMAP), ("hbmColor", wt.HBITMAP)]

        class BITMAP(ctypes.Structure):
            _fields_ = [("bmType", wt.LONG), ("bmWidth", wt.LONG), ("bmHeight", wt.LONG), ("bmWidthBytes", wt.LONG),
                        ("bmPlanes", wt.WORD), ("bmBitsPixel", wt.WORD), ("bmBits", ctypes.c_void_p)]

        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG), ("biPlanes", wt.WORD),
                        ("biBitCount", wt.WORD), ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
                        ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD),
                        ("biClrImportant", wt.DWORD)]
        self.THUMB, self.KBD, self.INPUT, self.MONITORINFO = THUMB, KBD, INPUT, MONITORINFO
        self.WINDOWPLACEMENT, self.ANIMATIONINFO, self.APPBARDATA = WINDOWPLACEMENT, ANIMATIONINFO, APPBARDATA
        self.ICONINFO, self.BITMAP, self.BITMAPINFOHEADER = ICONINFO, BITMAP, BITMAPINFOHEADER
        self.WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, H, wt.LPARAM)
        self.WINEVENTPROC = ctypes.WINFUNCTYPE(None, wt.HANDLE, wt.DWORD, H, wt.LONG, wt.LONG, wt.DWORD, wt.DWORD)
        self.HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wt.WPARAM, wt.LPARAM)
        sig(u.EnumWindows, wt.BOOL, self.WNDENUMPROC, wt.LPARAM)
        for name in ("IsWindow", "IsWindowVisible", "IsIconic", "IsZoomed"):
            sig(getattr(u, name), wt.BOOL, H)
        sig(u.GetWindowTextLengthW, ctypes.c_int, H)
        sig(u.GetWindowTextW, ctypes.c_int, H, wt.LPWSTR, ctypes.c_int)
        sig(u.GetClassNameW, ctypes.c_int, H, wt.LPWSTR, ctypes.c_int)
        self._get_long = sig(getattr(u, "GetWindowLongPtrW", u.GetWindowLongW), LRESULT, H, ctypes.c_int)
        self._set_long = sig(getattr(u, "SetWindowLongPtrW", u.SetWindowLongW), LRESULT, H, ctypes.c_int, LRESULT)
        self._get_class_long = sig(getattr(u, "GetClassLongPtrW", u.GetClassLongW), ctypes.c_size_t, H, ctypes.c_int)
        sig(u.GetAncestor, H, H, wt.UINT)
        sig(u.GetLastActivePopup, H, H)
        sig(u.GetWindow, H, H, wt.UINT)
        sig(u.GetWindowThreadProcessId, wt.DWORD, H, P(wt.DWORD))
        sig(u.GetForegroundWindow, H)
        sig(u.SetForegroundWindow, wt.BOOL, H)
        sig(u.BringWindowToTop, wt.BOOL, H)
        sig(u.SwitchToThisWindow, None, H, wt.BOOL)
        sig(u.ShowWindow, wt.BOOL, H, ctypes.c_int)
        sig(u.PostMessageW, wt.BOOL, H, wt.UINT, wt.WPARAM, wt.LPARAM)
        sig(u.SendMessageTimeoutW, LRESULT, H, wt.UINT, wt.WPARAM, wt.LPARAM, wt.UINT, wt.UINT, P(ctypes.c_size_t))
        sig(u.GetWindowRect, wt.BOOL, H, P(wt.RECT))
        sig(u.GetWindowPlacement, wt.BOOL, H, P(WINDOWPLACEMENT))
        sig(u.SetWindowPos, wt.BOOL, H, H, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT)
        sig(u.SetWinEventHook, wt.HANDLE, wt.DWORD, wt.DWORD, wt.HMODULE, self.WINEVENTPROC, wt.DWORD, wt.DWORD,
            wt.DWORD)
        sig(u.UnhookWinEvent, wt.BOOL, wt.HANDLE)
        sig(u.SetWindowsHookExW, wt.HANDLE, ctypes.c_int, self.HOOKPROC, wt.HINSTANCE, wt.DWORD)
        sig(u.UnhookWindowsHookEx, wt.BOOL, wt.HANDLE)
        sig(u.CallNextHookEx, LRESULT, wt.HANDLE, ctypes.c_int, wt.WPARAM, wt.LPARAM)
        sig(u.GetMessageW, wt.BOOL, P(wt.MSG), H, wt.UINT, wt.UINT)
        sig(u.TranslateMessage, wt.BOOL, P(wt.MSG))
        sig(u.DispatchMessageW, LRESULT, P(wt.MSG))
        sig(u.PostThreadMessageW, wt.BOOL, wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM)
        sig(u.GetAsyncKeyState, ctypes.c_short, ctypes.c_int)
        sig(u.SendInput, wt.UINT, wt.UINT, P(INPUT), ctypes.c_int)
        sig(u.keybd_event, None, wt.BYTE, wt.BYTE, wt.DWORD, ctypes.c_size_t)
        sig(u.SystemParametersInfoW, wt.BOOL, wt.UINT, wt.UINT, ctypes.c_void_p, wt.UINT)
        sig(u.GetLayeredWindowAttributes, wt.BOOL, H, P(wt.DWORD), P(wt.BYTE), P(wt.DWORD))
        sig(u.SetLayeredWindowAttributes, wt.BOOL, H, wt.DWORD, wt.BYTE, wt.DWORD)
        sig(u.MonitorFromWindow, wt.HMONITOR, H, wt.DWORD)
        sig(u.MonitorFromPoint, wt.HMONITOR, wt.POINT, wt.DWORD)
        sig(u.GetMonitorInfoW, wt.BOOL, wt.HMONITOR, P(MONITORINFO))
        sig(u.FindWindowW, H, wt.LPCWSTR, wt.LPCWSTR)
        sig(u.FindWindowExW, H, H, H, wt.LPCWSTR, wt.LPCWSTR)
        sig(u.GetCursorPos, wt.BOOL, P(wt.POINT))
        sig(u.GetSystemMetrics, ctypes.c_int, ctypes.c_int)
        sig(u.RegisterShellHookWindow, wt.BOOL, H)
        sig(u.DeregisterShellHookWindow, wt.BOOL, H)
        sig(u.RegisterWindowMessageW, wt.UINT, wt.LPCWSTR)
        sig(u.GetIconInfo, wt.BOOL, wt.HICON, P(ICONINFO))
        sig(u.GetDC, wt.HDC, H)
        sig(u.ReleaseDC, ctypes.c_int, H, wt.HDC)
        sig(d.DwmGetWindowAttribute, ctypes.c_long, H, wt.DWORD, ctypes.c_void_p, wt.DWORD)
        sig(d.DwmRegisterThumbnail, ctypes.c_long, H, H, P(wt.HANDLE))
        sig(d.DwmUnregisterThumbnail, ctypes.c_long, wt.HANDLE)
        sig(d.DwmUpdateThumbnailProperties, ctypes.c_long, wt.HANDLE, P(THUMB))
        sig(d.DwmQueryThumbnailSourceSize, ctypes.c_long, wt.HANDLE, P(wt.SIZE))
        sig(d.DwmFlush, ctypes.c_long)
        sig(k.OpenProcess, wt.HANDLE, wt.DWORD, wt.BOOL, wt.DWORD)
        sig(k.QueryFullProcessImageNameW, wt.BOOL, wt.HANDLE, wt.DWORD, wt.LPWSTR, P(wt.DWORD))
        sig(k.CloseHandle, wt.BOOL, wt.HANDLE)
        sig(k.GetCurrentThreadId, wt.DWORD)
        sig(k.GetModuleHandleW, wt.HMODULE, wt.LPCWSTR)
        sig(g.GetObjectW, ctypes.c_int, wt.HANDLE, ctypes.c_int, ctypes.c_void_p)
        sig(g.GetDIBits, ctypes.c_int, wt.HDC, wt.HBITMAP, wt.UINT, wt.UINT, ctypes.c_void_p, ctypes.c_void_p, wt.UINT)
        sig(g.DeleteObject, wt.BOOL, wt.HANDLE)
        sig(g.CreateCompatibleDC, wt.HDC, wt.HDC)
        sig(g.CreateCompatibleBitmap, wt.HBITMAP, wt.HDC, ctypes.c_int, ctypes.c_int)
        sig(g.SelectObject, wt.HANDLE, wt.HDC, wt.HANDLE)
        sig(g.BitBlt, wt.BOOL, wt.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.HDC, ctypes.c_int,
            ctypes.c_int, wt.DWORD)
        sig(g.DeleteDC, wt.BOOL, wt.HDC)
        sig(u.PrintWindow, wt.BOOL, H, wt.HDC, wt.UINT)
        sig(sh.SHAppBarMessage, ctypes.c_size_t, wt.DWORD, P(APPBARDATA))
        self._exe_cache = {}

    # ── window facts
    def title(self, h):
        n = self.u.GetWindowTextLengthW(h)
        if n <= 0:
            return ""
        buf = self.ct.create_unicode_buffer(n + 1)
        self.u.GetWindowTextW(h, buf, n + 1)
        return buf.value

    def class_name(self, h):
        buf = self.ct.create_unicode_buffer(128)
        self.u.GetClassNameW(h, buf, 128)
        return buf.value

    def ex_style(self, h):
        return self._get_long(h, -20) & 0xFFFFFFFF                  # GWL_EXSTYLE

    def pid(self, h):
        pid = self.wt.DWORD()
        self.u.GetWindowThreadProcessId(h, self.ct.byref(pid))
        return pid.value

    def exe(self, pid):
        if pid in self._exe_cache:
            return self._exe_cache[pid]
        path = ""
        hp = self.k.OpenProcess(0x1000, False, pid)                  # PROCESS_QUERY_LIMITED_INFORMATION
        if hp:
            buf, n = self.ct.create_unicode_buffer(1024), self.wt.DWORD(1024)
            if self.k.QueryFullProcessImageNameW(hp, 0, buf, self.ct.byref(n)):
                path = buf.value
            self.k.CloseHandle(hp)
        if len(self._exe_cache) > 512:
            self._exe_cache.clear()
        self._exe_cache[pid] = path
        return path

    def cloaked(self, h):
        val = self.wt.DWORD()
        return not self.d.DwmGetWindowAttribute(h, 14, self.ct.byref(val), 4) and val.value != 0   # DWMWA_CLOAKED

    def frame(self, h):
        """The visible frame (without the invisible resize borders), as (left, top, right, bottom)."""
        r = self.wt.RECT()
        if self.d.DwmGetWindowAttribute(h, 9, self.ct.byref(r), self.ct.sizeof(r)):       # EXTENDED_FRAME_BOUNDS
            if not self.u.GetWindowRect(h, self.ct.byref(r)):
                return None
        return r.left, r.top, r.right, r.bottom

    def is_switchable(self, h):
        """Would Alt+Tab list this window? (visible, not cloaked, not a tool window, the active one of its owner)"""
        u = self.u
        if not u.IsWindowVisible(h) or self.cloaked(h):
            return False
        ex = self.ex_style(h)
        if not ex & 0x00040000:                                     # WS_EX_APPWINDOW forces it in
            if ex & 0x00000080 or ex & 0x08000000:                  # WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE
                return False
            walk = u.GetAncestor(h, 3)                              # GA_ROOTOWNER (Raymond Chen's rule)
            while True:
                nxt = u.GetLastActivePopup(walk)
                if nxt == walk or u.IsWindowVisible(nxt):
                    break
                walk = nxt
            if walk != h:
                return False
        return bool(self.title(h)) and self.class_name(h) not in SHELL_CLASSES

    def switchable_windows(self):
        """Alt+Tab's list, most recently used first (Windows keeps top-level windows in that order)."""
        out = []

        def cb(h, _):
            try:
                if self.is_switchable(h):
                    out.append(h)
            except Exception:
                pass
            return True
        proc = self.WNDENUMPROC(cb)
        self.u.EnumWindows(proc, 0)
        return out

    def info(self, h):
        pid = self.pid(h)
        return {"hwnd": h, "title": self.title(h), "pid": pid, "exe": self.exe(pid),
                "minimized": bool(self.u.IsIconic(h))}

    # ── doing things to windows
    def activate(self, h):
        """Bring a window to the front, restoring it if minimized."""
        u = self.u
        if u.IsIconic(h):
            u.ShowWindow(h, 9)                                      # SW_RESTORE
        u.SwitchToThisWindow(h, True)
        if u.GetForegroundWindow() != h:
            inp = self.INPUT(type=0)                                # an empty mouse event makes us the process with
            u.SendInput(1, self.ct.byref(inp), self.ct.sizeof(inp))  # the last input, which may set the foreground
            u.SetForegroundWindow(h)
            u.BringWindowToTop(h)
        return u.GetForegroundWindow() == h

    def minimize(self, h):
        self.u.PostMessageW(h, 0x0112, 0xF020, 0)                   # WM_SYSCOMMAND, SC_MINIMIZE

    def close(self, h):
        self.u.PostMessageW(h, 0x0112, 0xF060, 0)                   # WM_SYSCOMMAND, SC_CLOSE

    def mask_alt(self):
        """Press and release an unassigned key, so a released Alt doesn't open the active app's menu bar."""
        for flags in (0, 2):
            self.u.keybd_event(VK_MASK, 0, flags, 0)

    # ── hiding a window without touching what it draws (layered alpha)
    def set_alpha(self, h, alpha):
        """Make another app's window see-through (0) or opaque (255). Returns what to restore, or None if the
        window can't be changed (elevated apps, or windows that draw their own transparency)."""
        ex = self.ex_style(h)
        old = None
        if ex & 0x00080000:                                         # already WS_EX_LAYERED
            key, a, flags = self.wt.DWORD(), self.wt.BYTE(), self.wt.DWORD()
            if not self.u.GetLayeredWindowAttributes(h, self.ct.byref(key), self.ct.byref(a), self.ct.byref(flags)):
                return None                                          # per-pixel alpha window: leave it alone
            old = ("layered", key.value, a.value, flags.value)
        else:
            self._set_long(h, -20, ex | 0x00080000)
            old = ("plain",)
        if not self.u.SetLayeredWindowAttributes(h, 0, alpha, 2):  # LWA_ALPHA
            self.restore_alpha(h, old)
            return None
        return old

    def restore_alpha(self, h, old):
        if not old or not self.u.IsWindow(h):
            return
        if old[0] == "plain":
            self.u.SetLayeredWindowAttributes(h, 0, 255, 2)
            self._set_long(h, -20, self.ex_style(h) & ~0x00080000)
        else:
            self.u.SetLayeredWindowAttributes(h, old[1], old[2], old[3])

    # ── screens
    def monitor_rects(self, h=None, point=None):
        """(monitor rect, work area) of the monitor holding window h or a point, each (l, t, r, b)."""
        mi = self.MONITORINFO(cbSize=self.ct.sizeof(self.MONITORINFO))
        mon = (self.u.MonitorFromWindow(h, 2) if h else self.u.MonitorFromPoint(self.wt.POINT(*point), 2))
        self.u.GetMonitorInfoW(mon, self.ct.byref(mi))
        m, w = mi.rcMonitor, mi.rcWork
        return (m.left, m.top, m.right, m.bottom), (w.left, w.top, w.right, w.bottom)

    def cursor(self):
        p = self.wt.POINT()
        self.u.GetCursorPos(self.ct.byref(p))
        return p.x, p.y

    def taskbar_rects(self):
        out = []
        for cls in ("Shell_TrayWnd", "Shell_SecondaryTrayWnd"):
            h = None
            while True:
                h = self.u.FindWindowExW(None, h, cls, None)
                if not h:
                    break
                r = self.wt.RECT()
                if self.u.IsWindowVisible(h) and self.u.GetWindowRect(h, self.ct.byref(r)):
                    out.append((r.left, r.top, r.right, r.bottom))
        return out

    def taskbar_rect(self, near=None):
        """The taskbar on the monitor holding point `near` (or the main one), as (l, t, r, b)."""
        rects = self.taskbar_rects()
        if near and rects:
            mon, _ = self.monitor_rects(point=near)
            for r in rects:
                if covered_by(r, mon):
                    return r
        return rects[0] if rects else None

    def min_animation(self):
        info = self.ANIMATIONINFO(cbSize=self.ct.sizeof(self.ANIMATIONINFO))
        self.u.SystemParametersInfoW(0x0048, info.cbSize, self.ct.byref(info), 0)        # SPI_GETANIMATION
        return bool(info.iMinAnimate)

    def set_min_animation(self, on):
        """Windows' own minimize/maximize/open animations (Settings → Accessibility → Animation effects)."""
        info = self.ANIMATIONINFO(cbSize=self.ct.sizeof(self.ANIMATIONINFO), iMinAnimate=int(bool(on)))
        self.u.SystemParametersInfoW(0x0049, info.cbSize, self.ct.byref(info), 0x3)      # SPI_SETANIMATION, save+tell

    # ── snapshots
    def _snap(self, width, height, draw):
        """Run draw(memory_dc) on a width×height bitmap and return it as a QImage, or None if nothing was drawn."""
        if width <= 0 or height <= 0 or width * height > 40_000_000:
            return None
        ct, g = self.ct, self.g
        screen = self.u.GetDC(None)
        mem = g.CreateCompatibleDC(screen)
        bmp = g.CreateCompatibleBitmap(screen, width, height)
        try:
            old = g.SelectObject(mem, bmp)
            ok = draw(mem)
            g.SelectObject(mem, old)
            if not ok:
                return None
            hdr = self.BITMAPINFOHEADER(biSize=ct.sizeof(self.BITMAPINFOHEADER), biWidth=width, biHeight=-height,
                                        biPlanes=1, biBitCount=32, biCompression=0)
            buf = (ct.c_ubyte * (width * height * 4))()
            if not g.GetDIBits(screen, bmp, 0, height, buf, ct.byref(hdr), 0):
                return None
            img = QImage(bytes(buf), width, height, width * 4, QImage.Format_RGB32).copy()
        finally:
            g.DeleteObject(bmp)
            g.DeleteDC(mem)
            self.u.ReleaseDC(None, screen)
        if blank_image(img):
            return None
        return img.convertToFormat(QImage.Format_ARGB32_Premultiplied)

    def capture(self, rect):
        """What's on screen in rect (physical pixels), including layered windows such as our own."""
        l, t, r, b = (int(round(v)) for v in rect)
        screen = self.u.GetDC(None)
        try:
            return self._snap(r - l, b - t, lambda mem: self.g.BitBlt(mem, 0, 0, r - l, b - t, screen, l, t,
                                                                      0x00CC0020 | 0x40000000))   # SRCCOPY|CAPTUREBLT
        finally:
            self.u.ReleaseDC(None, screen)

    def print_window(self, h, rect=None):
        """Ask a window to draw itself (works while it's see-through), cropped to its visible frame."""
        wr = self.wt.RECT()
        if not self.u.GetWindowRect(h, self.ct.byref(wr)):
            return None
        img = self._snap(wr.right - wr.left, wr.bottom - wr.top,
                         lambda mem: self.u.PrintWindow(h, mem, 2))          # PW_RENDERFULLCONTENT
        if img is None or not rect:
            return img
        return img.copy(int(rect[0] - wr.left), int(rect[1] - wr.top), int(rect[2] - rect[0]), int(rect[3] - rect[1]))

    # ── icons
    def icon_image(self, h):
        """The window's own icon as a QImage, or None."""
        res = self.ct.c_size_t(0)
        hicon = 0
        for which in (1, 2, 0):                                     # ICON_BIG, ICON_SMALL2, ICON_SMALL
            if self.u.SendMessageTimeoutW(h, 0x007F, which, 0, 0x0002, 40, self.ct.byref(res)) and res.value:
                hicon = res.value
                break
        if not hicon:
            hicon = self._get_class_long(h, -14) or self._get_class_long(h, -34)        # GCLP_HICON, GCLP_HICONSM
        return self.hicon_to_image(hicon) if hicon else None

    def hicon_to_image(self, hicon):
        ct = self.ct
        ii = self.ICONINFO()
        if not self.u.GetIconInfo(hicon, ct.byref(ii)):
            return None
        try:
            bm = self.BITMAP()
            src = ii.hbmColor or ii.hbmMask
            if not self.g.GetObjectW(src, ct.sizeof(bm), ct.byref(bm)):
                return None
            w, hgt = bm.bmWidth, bm.bmHeight if ii.hbmColor else bm.bmHeight // 2
            if w <= 0 or hgt <= 0 or w > 512:
                return None
            hdr = self.BITMAPINFOHEADER(biSize=ct.sizeof(self.BITMAPINFOHEADER), biWidth=w, biHeight=-hgt,
                                        biPlanes=1, biBitCount=32, biCompression=0)
            buf = (ct.c_ubyte * (w * hgt * 4))()
            dc = self.u.GetDC(None)
            try:
                if not ii.hbmColor or not self.g.GetDIBits(dc, ii.hbmColor, 0, hgt, buf, ct.byref(hdr), 0):
                    return None
                px = bytearray(buf)
                if not any(px[3::4]):                               # an old icon without alpha: use its mask
                    mbuf = (ct.c_ubyte * (w * hgt * 4))()
                    mhdr = self.BITMAPINFOHEADER(biSize=ct.sizeof(self.BITMAPINFOHEADER), biWidth=w, biHeight=-hgt,
                                                 biPlanes=1, biBitCount=32, biCompression=0)
                    self.g.GetDIBits(dc, ii.hbmMask, 0, hgt, mbuf, ct.byref(mhdr), 0)
                    mask = bytes(mbuf)
                    for i in range(3, len(px), 4):
                        px[i] = 0 if mask[i - 3] else 255
            finally:
                self.u.ReleaseDC(None, dc)
            return QImage(bytes(px), w, hgt, w * 4, QImage.Format_ARGB32).copy()
        finally:
            for b in (ii.hbmColor, ii.hbmMask):
                if b:
                    self.g.DeleteObject(b)


class Thumbnail:
    """A live DWM thumbnail of window `src` drawn inside our window `dest`: the compositor draws it on the GPU,
    so it costs us nothing per frame beyond telling DWM where it goes."""

    def __init__(self, dest, src):
        w = self.w = Win32.get()
        self.handle = w.wt.HANDLE()
        if w.d.DwmRegisterThumbnail(dest, src, w.ct.byref(self.handle)):
            raise OSError("couldn't show a live preview of that window")
        size = w.wt.SIZE()
        w.d.DwmQueryThumbnailSourceSize(self.handle, w.ct.byref(size))
        self.size = (size.cx, size.cy)

    def update(self, dest, opacity=255, source=None, visible=True):
        """dest/source are (l, t, r, b) in physical pixels; dest is relative to our window's top-left."""
        w = self.w
        p = w.THUMB()
        p.dwFlags = 0x1 | 0x4 | 0x8 | (0x2 if source else 0)        # DESTINATION, OPACITY, VISIBLE, SOURCE
        p.rcDestination = w.wt.RECT(*[int(round(v)) for v in dest])
        if source:
            p.rcSource = w.wt.RECT(*[int(round(v)) for v in source])
        p.opacity = int(clamp(opacity, 0, 255))
        p.fVisible = bool(visible)
        w.d.DwmUpdateThumbnailProperties(self.handle, w.ct.byref(p))

    def close(self):
        if self.handle:
            self.w.d.DwmUnregisterThumbnail(self.handle)
            self.handle = None


class WinEvents:
    """Out-of-context WinEvent hooks: Windows calls `callback(event, hwnd)` on this (Qt's) thread for top-level
    window events. Cheap: nothing is injected into other apps."""

    def __init__(self, callback, ranges):
        w = self.w = Win32.get()
        self.callback = callback

        def proc(_hook, event, hwnd, id_obj, id_child, _thread, _time):
            if hwnd and id_obj == 0 and id_child == 0:              # OBJID_WINDOW, CHILDID_SELF
                try:
                    callback(event, hwnd)
                except Exception as e:
                    print(f"window event: {e}", file=sys.stderr)
        self.proc = w.WINEVENTPROC(proc)                            # keep a reference: Windows calls it later
        self.hooks = [w.u.SetWinEventHook(lo, hi, None, self.proc, 0, 0, 0x0000 | 0x0002)   # OUTOFCONTEXT,
                      for lo, hi in ranges]                                                # SKIPOWNPROCESS

    def close(self):
        for h in self.hooks:
            if h:
                self.w.u.UnhookWinEvent(h)
        self.hooks = []


class KeyboardHook:
    """A low-level keyboard hook on its own thread. handler(vk, down, flags) runs on that thread for every key
    and returns True to swallow the key. It has to be quick: Windows drops hooks that keep it waiting."""

    def __init__(self, handler):
        self.handler = handler
        self.tid = None
        self.ok = threading.Event()
        self.error = None
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        self.ok.wait(3)
        if self.error:
            raise OSError(self.error)

    def _run(self):
        w = Win32.get()
        self.tid = w.k.GetCurrentThreadId()

        def proc(code, wparam, lparam):
            if code == 0:
                kb = w.ct.cast(lparam, w.ct.POINTER(w.KBD)).contents
                try:
                    if self.handler(kb.vkCode, wparam in (0x100, 0x104), kb.flags):
                        return 1
                except Exception as e:
                    print(f"keyboard hook: {e}", file=sys.stderr)
            return w.u.CallNextHookEx(None, code, wparam, lparam)
        self.proc = w.HOOKPROC(proc)
        hook = w.u.SetWindowsHookExW(13, self.proc, w.k.GetModuleHandleW(None), 0)     # WH_KEYBOARD_LL
        if not hook:
            self.error = f"couldn't watch the keyboard (error {w.ct.get_last_error()})"
            self.ok.set()
            return
        self.ok.set()
        msg = w.wt.MSG()
        while w.u.GetMessageW(w.ct.byref(msg), None, 0, 0) > 0:
            w.u.TranslateMessage(w.ct.byref(msg))
            w.u.DispatchMessageW(w.ct.byref(msg))
        w.u.UnhookWindowsHookEx(hook)

    def stop(self):
        if self.tid:
            Win32.get().u.PostThreadMessageW(self.tid, 0x0012, 0, 0)                     # WM_QUIT
            self.thread.join(1)

# ── window effects: minimize / restore / open (Windows) ────────────

FX_DEFAULTS = {"enabled": False, "minimize": "lamp", "restore": True, "open": "pop", "speed": 100,
               "alttab": True, "alttab_style": "thumbs", "alttab_dim": True}
FX_MINIMIZE = [("lamp", "Magic lamp"), ("scale", "Shrink into the taskbar"), ("glide", "Glide down"),
               ("fade", "Fade"), ("off", "Off (no animation)")]
FX_OPEN = [("pop", "Pop in"), ("glide", "Glide up"), ("fade", "Fade in"), ("off", "Off")]
FX_HIDDEN_FILE = CFG_DIR / "fx-hidden.json"
FX_STOP_FILE = CFG_DIR / "fx.stop"
DOCK_ICONS_FILE = CFG_DIR / "dock-icons.json"
LAMP_STRIPS = 32


def ease_in_out(k):
    k = clamp(k)
    return k * k * (3 - 2 * k)


def lamp_strips(src, dst, p, n=LAMP_STRIPS):
    """The magic-lamp shape at progress p (0 = the window, 1 = squeezed into the taskbar spot `dst`).
    src/dst are (l, t, r, b). Returns n strips: ((axis, v0, v1) - the slice of the window as 0-1 fractions across
    "y" or "x" - and its dest rect l, t, r, b).
    The edge nearest the taskbar narrows first and leads the way; the rest of the window pours in after it."""
    sl, st, sr, sb = src
    dl, dt, dr, db = dst
    scx, scy, dcx, dcy = (sl + sr) / 2, (st + sb) / 2, (dl + dr) / 2, (dt + db) / 2
    vertical = abs(dcy - scy) >= abs(dcx - scx)          # taskbar below/above (usual) or left/right
    lines = []
    for i in range(n + 1):
        v = i / n
        lead = v if (dcy >= scy if vertical else dcx >= scx) else 1 - v      # 1 = the edge nearest the target
        move = ease_in_out(p * 1.55 - (1 - lead) * 0.55)                    # how far along this line has travelled
        squeeze = ease_in_out(p * 2.4 - (1 - lead) * 1.4)                   # and how much it has narrowed
        if vertical:
            y = st + v * (sb - st) + (dt + v * (db - dt) - (st + v * (sb - st))) * move
            a = sl + (dl - sl) * squeeze
            b = sr + (dr - sr) * squeeze
            lines.append((y, a, b))
        else:
            x = sl + v * (sr - sl) + (dl + v * (dr - dl) - (sl + v * (sr - sl))) * move
            a = st + (dt - st) * squeeze
            b = sb + (db - sb) * squeeze
            lines.append((x, a, b))
    out = []
    for i in range(n):
        (m0, a0, b0), (m1, a1, b1) = lines[i], lines[i + 1]
        lo, hi = (a0 + a1) / 2, (b0 + b1) / 2
        if vertical:
            rect = (lo, min(m0, m1), hi, max(m0, m1) + 0.5)
        else:
            rect = (min(m0, m1), lo, max(m0, m1) + 0.5, hi)
        out.append((("y" if vertical else "x", i / n, (i + 1) / n), rect))
    return out, vertical


def band_rect(band, w, h):
    """A slice of a w×h window as (l, t, r, b), or None for the whole window."""
    if not band:
        return None
    axis, a, b = band
    return (0, a * h, w, b * h) if axis == "y" else (a * w, 0, b * w, h)


def lerp_rect(a, b, k):
    return tuple(x + (y - x) * k for x, y in zip(a, b))


def scale_rect(r, s, dy=0.0):
    cx, cy, hw, hh = (r[0] + r[2]) / 2, (r[1] + r[3]) / 2, (r[2] - r[0]) / 2 * s, (r[3] - r[1]) / 2 * s
    return cx - hw, cy - hh + dy, cx + hw, cy + hh + dy


def lamp_n(src):
    """Strips for a window: enough that the curve looks smooth (~12 px each), within what DWM handles easily."""
    return int(clamp(max(src[3] - src[1], src[2] - src[0]) / 12, 24, 72))


def fx_frame(effect, src, dst, p, opening=False, rows=None):
    """[(source band or None, dest rect, opacity 0-255)] for one frame of an effect at progress p (0..1).
    Minimize effects run p 0→1; a restore plays the same frames backwards. `rows`: lamp strips (default: few
    enough for live thumbnails; a drawn snapshot uses lamp_rows for a smooth edge)."""
    if effect == "lamp":
        strips, _ = lamp_strips(src, dst, p, rows or lamp_n(src))
        op = 255 * (1 - ease_in_out((p - 0.82) / 0.18))
        return [(band, rect, op) for band, rect in strips]
    k = ease_in_out(p)
    if opening:
        if effect == "pop":
            return [(None, scale_rect(src, 0.86 + 0.14 * ease_out_back(1 - p)), 255 * (1 - p))]
        if effect == "glide":
            return [(None, scale_rect(src, 1.0, 36 * k), 255 * (1 - p))]
        return [(None, src, 255 * (1 - p))]                              # fade
    if effect == "scale":
        return [(None, lerp_rect(src, dst, k), 255 * (1 - ease_in_out((p - 0.6) / 0.4)))]
    if effect == "glide":
        return [(None, scale_rect(src, 1 - 0.12 * k, 70 * k), 255 * (1 - k))]
    return [(None, src, 255 * (1 - k))]                                   # fade


def ease_out_back(k):
    k = clamp(k)
    c = 1.4
    return 1 + (c + 1) * (k - 1) ** 3 + c * (k - 1) ** 2


def exe_name(path):
    """'C:\\Apps\\Music.exe' → 'music.exe' (Windows or POSIX separators)."""
    return re.split(r"[\\/]", path or "")[-1].lower()


def taskbar_target(w, src, hwnd=None, size=44):
    """Where a window goes when minimized: its WetPaint dock icon if the dock is running, else the spot on
    the taskbar under the mouse (clicking a taskbar button) or straight below the window."""
    cx, cy = (src[0] + src[2]) / 2, (src[1] + src[3]) / 2
    if hwnd is not None:
        try:
            icons = json.loads(DOCK_ICONS_FILE.read_text(encoding="utf-8"))
            if time.time() - icons.get("time", 0) < 30:
                exe = exe_name(w.exe(w.pid(hwnd)))
                if exe in icons.get("apps", {}):
                    x, y, r = icons["apps"][exe]
                    return x - r, y - r, x + r, y + r
        except (OSError, ValueError, KeyError, TypeError):
            pass
    bar = w.taskbar_rect(near=(int(cx), int(cy)))
    if not bar:
        mon, _ = w.monitor_rects(point=(int(cx), int(cy)))
        bar = (mon[0], mon[3] - 48, mon[2], mon[3])
    mx, my = w.cursor()
    horizontal = (bar[2] - bar[0]) >= (bar[3] - bar[1])
    h = size / 2
    if horizontal:
        x = mx if bar[0] <= mx <= bar[2] and bar[1] - 2 <= my <= bar[3] + 2 else clamp(cx, bar[0] + h, bar[2] - h)
        y = (bar[1] + bar[3]) / 2
    else:
        y = my if bar[1] <= my <= bar[3] and bar[0] - 2 <= mx <= bar[2] + 2 else clamp(cy, bar[1] + h, bar[3] - h)
        x = (bar[0] + bar[2]) / 2
    return x - h, y - h, x + h, y + h


class FxOverlay(QWidget):
    """An invisible, click-through, always-on-top window that hosts the live window thumbnails an effect moves.
    Qt never paints it: only DWM draws into it, so an effect costs a few property updates per frame."""

    def __init__(self):
        super().__init__()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint | Qt.WindowTransparentForInput
                            | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowTitle("themeforge-fx")
        self.origin = (0, 0)

    def cover(self, rect):
        """Cover rect (physical pixels) - the whole virtual desktop."""
        w = Win32.get()
        if not self.isVisible():
            self.show()
        h = int(self.winId())
        w.u.SetWindowPos(h, -1, rect[0], rect[1], rect[2] - rect[0], rect[3] - rect[1], 0x0010 | 0x0040)
        self.origin = (rect[0], rect[1])
        return h

    def paintEvent(self, e):
        pass


class FxCanvas(QWidget):
    """A click-through, always-on-top window that draws a window's snapshot warped into the magic-lamp shape.
    Rows are 2 px tall with smoothed edges, and only the part that changed is redrawn each frame."""

    def __init__(self):
        super().__init__()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint | Qt.WindowTransparentForInput
                            | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowTitle("themeforge-fx")
        self.origin = (0, 0)
        self.img, self.strips, self.opacity, self.box = None, [], 255, None

    def place(self, rect):
        """Cover rect (physical pixels)."""
        if not self.isVisible():
            self.show()
        Win32.get().u.SetWindowPos(int(self.winId()), -1, int(rect[0]), int(rect[1]), int(rect[2] - rect[0]),
                                   int(rect[3] - rect[1]), 0x0010 | 0x0040)
        self.origin = (int(rect[0]), int(rect[1]))

    def show_frame(self, img, strips, opacity):
        self.img, self.strips, self.opacity = img, strips, opacity
        ox, oy = self.origin
        box = None
        for _, (l, t, r, b) in strips:
            if r - l >= 0.3 and b - t > 0:
                box = (l, t, r, b) if box is None else (min(box[0], l), min(box[1], t), max(box[2], r), max(box[3], b))
        dirty = [x for x in (self.box, box) if x]
        self.box = box
        if dirty:
            d = self.devicePixelRatioF() or 1.0
            l, t = min(x[0] for x in dirty) - ox, min(x[1] for x in dirty) - oy
            r, b = max(x[2] for x in dirty) - ox, max(x[3] for x in dirty) - oy
            self.update(int(l / d) - 2, int(t / d) - 2, int((r - l) / d) + 5, int((b - t) / d) + 5)

    def clear(self):
        self.img, self.strips, self.box = None, [], None
        self.hide()

    def paintEvent(self, e):
        if self.img is None or not self.strips:
            return
        qp = QPainter(self)
        d = self.devicePixelRatioF() or 1.0
        qp.scale(1 / d, 1 / d)
        qp.translate(-self.origin[0], -self.origin[1])
        qp.setRenderHint(QPainter.SmoothPixmapTransform)
        qp.setRenderHint(QPainter.Antialiasing)
        qp.setOpacity(clamp(self.opacity / 255))
        iw, ih = self.img.width(), self.img.height()
        for band, (l, t, r, b) in self.strips:
            if r - l < 0.3 or b - t <= 0:
                continue
            sl, st, sr, sb = band_rect(band, iw, ih) or (0, 0, iw, ih)
            qp.drawImage(QRectF(l, t, r - l, b - t), self.img, QRectF(sl, st, sr - sl, sb - st))
        qp.end()


def lamp_rows(src, vertical=True):
    """Rows for drawing the lamp from a snapshot: one per 2 px, so the curve's edge looks smooth."""
    size = (src[3] - src[1]) if vertical else (src[2] - src[0])
    return int(clamp(size / 2, 24, 720))


class FxAnim:
    """One running effect on one window. The magic lamp draws a snapshot of the window ("painted"); the other
    effects move one live DWM thumbnail; "slices" is the lamp made of thumbnail strips, used when no snapshot
    could be taken."""

    def __init__(self, fx, hwnd, kind, effect, src, dst, duration):
        self.fx, self.hwnd, self.kind, self.effect = fx, hwnd, kind, effect
        self.src, self.dst, self.duration = src, dst, max(0.05, duration)
        self.t0 = time.monotonic()
        self.thumbs = []
        self.size = None
        self.img, self.canvas = None, None
        self.mode = "thumb"

    def start(self, overlay_hwnd, slices=False):
        n = lamp_n(self.src) if slices else 1
        self.mode = "slices" if slices else "thumb"
        for _ in range(n):
            t = Thumbnail(overlay_hwnd, self.hwnd)
            self.thumbs.append(t)
        self.size = self.thumbs[0].size

    def paint_with(self, img, canvas):
        """Switch to drawing a snapshot on our own canvas (the live thumbnail, if any, goes once it's covered)."""
        self.img, self.canvas, self.mode = img, canvas, "painted"
        s, d = self.src, self.dst
        canvas.place((min(s[0], d[0]) - 2, min(s[1], d[1]) - 2, max(s[2], d[2]) + 2, max(s[3], d[3]) + 2))
        self.t0 = time.monotonic()
        self.draw(None)
        canvas.repaint()
        if self.thumbs:
            Win32.get().d.DwmFlush()                       # the drawn copy is on screen: drop the live one
            self.close_thumbs()
            self.t0 = time.monotonic()

    def progress(self):
        return clamp((time.monotonic() - self.t0) / self.duration)

    def draw(self, origin):
        k = self.progress()
        p = 1 - k if self.kind == "restore" else k
        if self.mode == "painted":
            vertical = lamp_strips(self.src, self.dst, 0.0, 1)[1]
            strips, _ = lamp_strips(self.src, self.dst, p, lamp_rows(self.src, vertical))
            self.canvas.show_frame(self.img, strips, 255 * (1 - ease_in_out((p - 0.82) / 0.18)))
            return k >= 1
        if self.mode == "slices":
            frames = fx_frame("lamp", self.src, self.dst, p)
        elif self.effect == "lamp":                       # waiting for the snapshot: hold the window where it is
            frames = [(None, self.src if self.kind != "restore" else self.dst, 255 if self.kind != "restore" else 0)]
            k = 0
        else:
            frames = fx_frame(self.effect, self.src, self.dst, p, opening=self.kind == "open")
        ox, oy = origin
        sw, sh = self.size
        for t, (band, rect, op) in zip(self.thumbs, frames):
            dest = (rect[0] - ox, rect[1] - oy, rect[2] - ox, rect[3] - oy)
            source = band_rect(band, sw, sh)
            t.update(dest, op, source, visible=dest[2] - dest[0] >= 1 and dest[3] - dest[1] >= 1)
        return k >= 1

    def close_thumbs(self):
        for t in self.thumbs:
            t.close()
        self.thumbs = []

    def close(self):
        self.close_thumbs()
        if self.canvas is not None:
            self.fx.release_canvas(self.canvas)
            self.canvas = None


class WindowFx(QObject):
    """KDE-style window effects on Windows: minimizing pours a window into the taskbar (magic lamp, shrink, glide
    or fade); restoring plays it backwards; new windows pop in. Windows' own minimize animation is switched off
    while this runs and put back when it stops.
    A window minimized with an effect is kept see-through while it's minimized, so restoring it doesn't flash the
    whole window up before the effect starts; its snapshot is kept to play the restore from."""
    SNAPSHOTS = 6

    def __init__(self, conf):
        super().__init__()
        self.w = Win32.get()
        self.conf = dict(FX_DEFAULTS, **(conf or {}))
        self.rects, self.anims, self.hidden = {}, {}, {}
        self.snapshots = {}                                # hwnd → snapshot taken as it was minimized
        self.prehidden = set()                             # minimized windows kept see-through for their restore
        self.canvases = []
        self.known = set(self.w.switchable_windows())
        for h in self.known:
            self.rects[h] = self.w.frame(h)
        self.overlay = FxOverlay()
        first = FxCanvas()                                 # made ahead, so the first minimize doesn't wait for it
        first.winId()
        self.canvases.append(first)
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.setInterval(8)
        self.timer.timeout.connect(self.tick)
        self.counts = {"minimize": 0, "restore": 0, "open": 0}
        self.stats = {"painted": 0, "slices": 0, "thumb": 0, "prehidden": 0, "from_snapshot": 0}
        self.native_anim = self.w.min_animation()
        if self.native_anim and self.conf["minimize"] != "off":
            self.w.set_min_animation(False)
        self.events = WinEvents(self.on_event, [(EVENT_SYSTEM_FOREGROUND, EVENT_SYSTEM_FOREGROUND),
                                                (EVENT_SYSTEM_MINIMIZESTART, EVENT_SYSTEM_MINIMIZEEND),
                                                (EVENT_OBJECT_DESTROY, EVENT_OBJECT_SHOW),
                                                (EVENT_OBJECT_LOCATIONCHANGE, EVENT_OBJECT_LOCATIONCHANGE)])

    def configure(self, conf):
        self.conf = dict(FX_DEFAULTS, **(conf or {}))
        want_native = self.conf["minimize"] == "off"
        if self.w.min_animation() != want_native:
            self.w.set_min_animation(want_native and self.native_anim)
        if want_native or not self.conf["restore"]:
            for h in list(self.prehidden):
                self.unhide(h)

    def speed(self):
        return 100 / max(25, self.conf.get("speed", 100))

    def canvas(self):
        return self.canvases.pop() if self.canvases else FxCanvas()

    def release_canvas(self, c):
        c.clear()
        if len(self.canvases) < 3:
            self.canvases.append(c)
        else:
            c.close()

    def on_event(self, event, h):
        w = self.w
        if event == EVENT_SYSTEM_FOREGROUND and self.conf.get("alttab") and \
                self.conf.get("alttab_style") in ALTTAB_3D:
            prev, self.last_fg = getattr(self, "last_fg", None), h
            if prev and prev != h and prev in self.known:
                WindowShots.get().request([prev])          # a picture of the window you just left, for Alt+Tab
        if event == EVENT_OBJECT_LOCATIONCHANGE or event == EVENT_SYSTEM_FOREGROUND:
            if h in self.rects or (w.u.GetAncestor(h, 2) == h and h in self.known):
                if not w.u.IsIconic(h) and h not in self.anims:
                    self.rects[h] = w.frame(h)
        elif event == EVENT_OBJECT_DESTROY:
            self.rects.pop(h, None)
            self.known.discard(h)
            self.snapshots.pop(h, None)
            if WindowShots._inst:
                WindowShots._inst.forget(h)
            self.finish(h)
        elif event == EVENT_OBJECT_SHOW:
            if h not in self.known and w.u.GetAncestor(h, 2) == h and w.is_switchable(h):
                self.known.add(h)
                self.rects[h] = w.frame(h)
                if self.conf["open"] != "off":
                    self.begin(h, "open")
        elif event == EVENT_SYSTEM_MINIMIZESTART:
            if self.conf["minimize"] != "off" and (h in self.known or w.is_switchable(h)):
                self.known.add(h)
                self.begin(h, "minimize")
        elif event == EVENT_SYSTEM_MINIMIZEEND:
            if self.conf["minimize"] != "off" and self.conf["restore"]:
                self.begin(h, "restore")
            else:
                self.unhide(h)

    def begin(self, h, kind):
        w = self.w
        keep_hidden = kind == "restore" and h in self.prehidden
        self.finish(h, unhide=not keep_hidden)
        self.prehidden.discard(h)
        if kind == "minimize":
            src = self.rects.get(h)
        else:
            src = w.frame(h)
            self.rects[h] = src
        if not src or src[2] - src[0] < 40 or src[3] - src[1] < 30:
            self.unhide(h)
            return
        if kind != "minimize" and not keep_hidden:         # the real window is already showing: hide it while
            old = w.set_alpha(h, 0)                        # the effect plays, then show it again
            if old is None:
                return
            self.hidden[h] = old
            save_fx_hidden(self.hidden)
        effect = self.conf["open"] if kind == "open" else self.conf["minimize"]
        dst = taskbar_target(w, src, h)
        dur = (0.22 if kind == "open" else 0.36 if effect == "lamp" else 0.26) * self.speed()
        anim = FxAnim(self, h, kind, effect, src, dst, dur)
        snap = self.snapshots.get(h) if kind == "restore" and effect == "lamp" else None
        try:
            if snap is not None:
                self.stats["from_snapshot"] += 1
                anim.paint_with(snap, self.canvas())
            else:
                anim.start(self.overlay.cover(virtual_screen(w)))
        except Exception as e:
            print(f"effect: {e}", file=sys.stderr)
            anim.close()
            self.unhide(h)
            return
        if kind == "open":
            anim.t0 += 0.04                                # let the app draw its first frame
        self.anims[h] = anim
        self.counts[kind] += 1
        if anim.mode != "painted":
            anim.draw(self.overlay.origin)
            if effect == "lamp":
                QTimer.singleShot(0, lambda: self.snapshot(h, anim))
        if not self.timer.isActive():
            self.timer.start()

    def snapshot(self, h, anim):
        """Take the picture the lamp is drawn from: the live thumbnail now on screen (minimize) or the window
        itself (restore), then switch the effect to drawing it. Falls back to thumbnail strips."""
        if self.anims.get(h) is not anim or anim.mode != "thumb":
            return
        w = self.w
        img = None
        try:
            if anim.kind == "minimize":
                w.d.DwmFlush()                             # make sure the thumbnail has been drawn
                img = w.capture(anim.src)
            else:
                img = w.print_window(h, anim.src)
            if img is not None:
                img = round_corners(img, w, h, anim.src)
                anim.paint_with(img, self.canvas())
                return
        except Exception as e:
            print(f"effect snapshot: {e}", file=sys.stderr)
        try:
            ov = self.overlay.cover(virtual_screen(w))
            anim.close_thumbs()
            anim.start(ov, slices=True)
            anim.t0 = time.monotonic()
        except Exception as e:
            print(f"effect: {e}", file=sys.stderr)
            self.finish(h)

    def tick(self):
        for h, anim in list(self.anims.items()):
            try:
                done = anim.draw(self.overlay.origin)
            except Exception as e:
                print(f"effect: {e}", file=sys.stderr)
                done = True
            if done:
                self.finish(h, done=True)
        if not self.anims:
            self.timer.stop()
            self.overlay.hide()

    def finish(self, h, unhide=True, done=False):
        anim = self.anims.pop(h, None)
        if anim and done:
            self.stats[anim.mode] += 1
        if anim and done and anim.kind == "minimize":
            if anim.img is not None:
                self.snapshots.pop(h, None)
                self.snapshots[h] = anim.img
                if self.conf.get("alttab_style") in ALTTAB_3D:
                    WindowShots.get().put(h, anim.img)     # minimized windows still have a picture in Alt+Tab
                while len(self.snapshots) > self.SNAPSHOTS:
                    self.snapshots.pop(next(iter(self.snapshots)))
            if self.conf["restore"] and self.w.u.IsIconic(h) and h not in self.hidden:
                old = self.w.set_alpha(h, 0)               # keep it see-through while minimized (see above)
                if old is not None:
                    self.hidden[h] = old
                    self.prehidden.add(h)
                    self.stats["prehidden"] += 1
                    save_fx_hidden(self.hidden)
            unhide = False
        if unhide and h not in self.prehidden:
            if self.unhide(h) and anim is not None:
                self.w.d.DwmFlush()                        # the window is back on screen before its stand-in goes
        if anim:
            anim.close()

    def unhide(self, h):
        self.prehidden.discard(h)
        old = self.hidden.pop(h, None)
        if old is not None:
            self.w.restore_alpha(h, old)
            save_fx_hidden(self.hidden)
            return True
        return False

    def shutdown(self):
        self.events.close()
        for h in list(self.anims):
            self.finish(h)
        for h in list(self.hidden):
            self.unhide(h)
        if self.native_anim and not self.w.min_animation():
            self.w.set_min_animation(True)
        self.overlay.close()
        for c in self.canvases:
            c.close()
        self.canvases = []


def blank_image(img):
    """True for an all-black picture: a snapshot that didn't work (a plain white window is fine)."""
    w, h = img.width(), img.height()
    if w < 2 or h < 2:
        return True
    return all(img.pixel(int((w - 1) * x), int((h - 1) * y)) & 0xFFFFFF == 0
               for x in (0, 0.13, 0.31, 0.5, 0.69, 0.87, 1) for y in (0, 0.17, 0.38, 0.5, 0.62, 0.83, 1))


def round_corners(img, w, h, rect):
    """Windows 11 draws windows with rounded corners, so a snapshot's square corners hold bits of whatever was
    behind: cut them off (not for maximized windows, which are square)."""
    try:
        if sys.getwindowsversion().build < 22000:
            return img
        _, work = w.monitor_rects(h)
        if tuple(rect) == tuple(work) or w.u.IsZoomed(h):
            return img
    except Exception:
        return img
    out = img.convertToFormat(QImage.Format_ARGB32_Premultiplied)
    r = 8 * max(1.0, (QGuiApplication.primaryScreen().devicePixelRatio() if QGuiApplication.primaryScreen() else 1))
    qp = QPainter(out)
    qp.setRenderHint(QPainter.Antialiasing)
    qp.setCompositionMode(QPainter.CompositionMode_DestinationIn)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, out.width(), out.height()), r, r)
    qp.fillPath(path, QColor(0, 0, 0, 255))
    qp.end()
    return out


def virtual_screen(w):
    sm = w.u.GetSystemMetrics
    x, y = sm(76), sm(77)                                  # SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN
    return x, y, x + sm(78), y + sm(79)                    # SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN


def save_fx_hidden(hidden):
    """Remember windows we made invisible, so they're shown again even if this process is killed mid-effect."""
    try:
        if hidden:
            FX_HIDDEN_FILE.parent.mkdir(parents=True, exist_ok=True)
            FX_HIDDEN_FILE.write_text(json.dumps({"pid": os.getpid(),
                                                  "windows": [[h, list(old)] for h, old in hidden.items()]}),
                                      encoding="utf-8")
        else:
            FX_HIDDEN_FILE.unlink(missing_ok=True)
    except OSError:
        pass


def recover_fx_hidden():
    """Show again any window a killed effects process left invisible."""
    if not IS_WINDOWS or not FX_HIDDEN_FILE.exists():
        return 0
    n = 0
    try:
        w = Win32.get()
        data = json.loads(FX_HIDDEN_FILE.read_text(encoding="utf-8"))
        for h, old in (data.get("windows", []) if isinstance(data, dict) else data):
            if w.u.IsWindow(h):
                w.restore_alpha(h, tuple(old))
                n += 1
    except (OSError, ValueError, TypeError):
        pass
    FX_HIDDEN_FILE.unlink(missing_ok=True)
    return n

def pid_alive(pid):
    try:
        import psutil
        return psutil.pid_exists(pid)
    except ImportError:
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False


def recover_fx_orphans():
    """If the effects process died while it had windows see-through (minimized ones wait like that for their
    restore effect), show them again now and put Windows' own minimize animation back. Cheap when there's
    nothing to do; panels call it every few seconds."""
    if not IS_WINDOWS or not FX_HIDDEN_FILE.exists():
        return 0
    try:
        data = json.loads(FX_HIDDEN_FILE.read_text(encoding="utf-8"))
        pid = data.get("pid") if isinstance(data, dict) else None
    except (OSError, ValueError):
        return 0
    if pid and pid_alive(pid):
        return 0
    n = recover_fx_hidden()
    try:
        if FX_NATIVE_FILE.exists() and FX_NATIVE_FILE.read_text(encoding="utf-8").strip() == "1":
            Win32.get().set_min_animation(True)
    except OSError:
        pass
    return n

# ── Alt+Tab switcher (Windows) ─────────────────────────────────────

ALTTAB_STYLES = [("thumbs", "Live previews in a grid"), ("coverflow", "3D cover flow"),
                 ("carousel", "3D carousel"), ("flip", "3D flip stack"), ("icons", "Icons only (compact)")]
ALTTAB_3D = ("coverflow", "carousel", "flip")


class WindowShots(QObject):
    """Small pictures of windows for the 3D Alt+Tab styles (which tilt them in perspective, something live DWM
    previews can't do). Taken on a background thread with PrintWindow, so nothing waits for them: when you
    leave a window, when Alt+Tab starts, and from the magic lamp's snapshot when a window is minimized."""
    ready = Signal(object)
    MAX_W, KEEP = 560, 48
    _inst = None

    @classmethod
    def get(cls):
        if cls._inst is None:
            cls._inst = cls()
        return cls._inst

    def __init__(self):
        super().__init__()
        import queue
        import threading
        self.imgs = {}
        self.lock = threading.Lock()
        self.q = queue.Queue()
        self.pending = set()
        threading.Thread(target=self.work, daemon=True).start()

    def shrink(self, img):
        if img.width() > self.MAX_W:
            img = img.scaledToWidth(self.MAX_W, Qt.SmoothTransformation)
        return img

    def put(self, h, img):
        if img is None:
            return
        with self.lock:
            self.imgs.pop(h, None)
            self.imgs[h] = self.shrink(img)
            while len(self.imgs) > self.KEEP:
                self.imgs.pop(next(iter(self.imgs)))
        self.ready.emit(h)

    def get_shot(self, h):
        with self.lock:
            return self.imgs.get(h)

    def forget(self, h):
        with self.lock:
            self.imgs.pop(h, None)

    def request(self, hwnds):
        for h in hwnds:
            if h not in self.pending:
                self.pending.add(h)
                self.q.put(h)

    def work(self):
        while True:
            h = self.q.get()
            self.pending.discard(h)
            try:
                w = Win32.get()
                if not w.u.IsWindow(h) or w.u.IsIconic(h):
                    continue
                img = w.print_window(h, w.frame(h))
                if img is not None:
                    self.put(h, img)
            except Exception as e:
                print(f"window picture: {e}", file=sys.stderr)


class AltTabSwitcher(QWidget):
    """A KDE-style Alt+Tab in your palette: live previews of every window (drawn by DWM on the GPU), a highlight
    that glides between them, and a quick fade in. A quick Alt+Tab tap switches without flashing anything up.
    Keys: Tab / Shift+Tab or arrows to move, Enter or releasing Alt to switch, Esc to cancel, Delete to close the
    selected window. The mouse works too."""
    command = Signal(str, int)
    REVEAL_MS = 110

    def __init__(self, conf, pal):
        super().__init__()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowTitle("themeforge-alttab")
        self.w = Win32.get()
        self.conf, self.pal = dict(FX_DEFAULTS, **(conf or {})), pal
        self.items, self.sel, self.cards, self.thumbs = [], 0, [], {}
        self.open = False          # Qt side: a switch is in progress
        self.holding = False       # hook side: Alt+Tab is being held
        self.hl = None             # highlight rect, gliding toward the selected card
        self.shown_at = 0.0
        self.panel = QRectF()
        self.icons = {}
        self.pos = 0.0             # 3D styles: where the view is (glides toward sel)
        self.polys = []            # 3D styles: each card's outline on screen, front first (for the mouse)
        self.shots = WindowShots.get()
        self.shots.ready.connect(self.on_shot)
        self.command.connect(self.on_command, Qt.QueuedConnection)
        self.reveal_timer = QTimer(self)
        self.reveal_timer.setSingleShot(True)
        self.reveal_timer.timeout.connect(self.reveal)
        self.anim = QTimer(self)
        self.anim.setInterval(15)
        self.anim.timeout.connect(self.step)
        self.hook = KeyboardHook(self.on_key)

    # ── keyboard (runs on the hook's thread: keep it short)
    def on_key(self, vk, down, flags):
        if vk == VK_MASK:
            return False
        if vk == VK_TAB and down and (flags & 0x20 or self.holding):        # LLKHF_ALTDOWN
            ks = self.w.u.GetAsyncKeyState
            if ks(VK_CONTROL) & 0x8000 or ks(VK_LWIN) & 0x8000 or ks(VK_RWIN) & 0x8000:
                return False                                                # Ctrl+Alt+Tab, Win+Tab: Windows'
            if not self.holding:
                self.holding = True
                self.w.mask_alt()                  # releasing Alt now won't open the menu bar of the app it's on
            self.command.emit("step", -1 if ks(VK_SHIFT) & 0x8000 else 1)
            return True
        if not self.holding:
            return False
        if vk == VK_TAB:
            return True
        if vk in (VK_MENU, VK_LMENU, VK_RMENU) and not down:
            self.holding = False
            self.command.emit("commit", 0)
            return False                                                    # let Alt's release through
        if down:
            if vk == VK_ESCAPE:
                self.command.emit("cancel", 0)
                return True
            if vk in (VK_LEFT, VK_RIGHT, VK_UP, VK_DOWN):
                self.command.emit("move", vk)
                return True
            if vk == VK_RETURN:
                self.command.emit("commit", 0)
                return True
            if vk == 0x2E:                                                  # Delete: close that window
                self.command.emit("close", 0)
                return True
        return False

    def style(self):
        return self.conf.get("alttab_style", "thumbs")

    def is3d(self):
        return self.style() in ALTTAB_3D

    def on_shot(self, h):
        if self.open and self.isVisible() and self.is3d() and any(it["hwnd"] == h for it in self.items):
            self.update()

    # ── commands (Qt's thread)
    def on_command(self, cmd, arg):
        if cmd == "step":
            if not self.open:
                self.begin(arg)
            elif self.items:
                self.select(self.sel + arg)
        elif not self.open:
            return
        elif cmd == "move":
            cols = 1 if self.is3d() else max(1, self.cols)
            delta = {VK_LEFT: -1, VK_RIGHT: 1, VK_UP: -cols, VK_DOWN: cols}[arg]
            self.select(self.sel + delta)
        elif cmd == "commit":
            target = self.items[self.sel]["hwnd"] if self.items else None
            self.finish()
            if target:
                self.w.activate(target)
        elif cmd == "cancel":
            self.finish()
        elif cmd == "close" and self.items:
            self.w.close(self.items[self.sel]["hwnd"])
            gone = self.items.pop(self.sel)["hwnd"]
            t = self.thumbs.pop(gone, None)
            if t:
                t.close()
            if not self.items:
                self.finish()
                return
            self.sel %= len(self.items)
            if self.isVisible():
                self.layout_cards()
                self.update()

    def begin(self, direction):
        own = os.getpid()
        hwnds = [h for h in self.w.switchable_windows() if self.w.pid(h) != own]
        fg = self.w.u.GetForegroundWindow()
        if fg in hwnds:                                    # the window you're in always comes first
            hwnds.remove(fg)
            hwnds.insert(0, fg)
        if not hwnds:
            return
        self.items = [self.w.info(h) for h in hwnds]
        n = len(self.items)
        self.sel = (1 % n) if direction > 0 else n - 1
        self.open = True
        if self.is3d():
            self.shots.request(hwnds)                      # fresh pictures, arriving while the switcher opens
        self.reveal_timer.start(self.REVEAL_MS)

    def select(self, i):
        if self.items:
            self.sel = i % len(self.items)
            self.anim.start()
            self.update()

    def reveal(self):
        if not self.open or not self.items:
            return
        pos = QCursor.pos()
        scr = QGuiApplication.screenAt(pos) or QGuiApplication.primaryScreen()
        self.setGeometry(scr.geometry())
        self.layout_cards()
        self.hl = None
        self.pos = 0.0
        self.shown_at = time.monotonic()
        self.show()
        self.raise_()
        if self.style() == "thumbs":
            me = int(self.winId())
            for it in self.items:
                try:
                    self.thumbs[it["hwnd"]] = Thumbnail(me, it["hwnd"])
                except OSError:
                    pass
        self.anim.start()
        self.step()

    def finish(self):
        self.open = False
        self.reveal_timer.stop()
        self.anim.stop()
        for t in self.thumbs.values():
            t.close()
        self.thumbs = {}
        self.hide()

    # ── layout and drawing
    def layout_cards(self):
        geo = QRectF(self.rect())
        thumbs = self.conf.get("alttab_style", "thumbs") == "thumbs"
        n = len(self.items)
        tw, th = (230.0, 140.0) if thumbs else (92.0, 70.0)
        label, pad, gap = 30.0, 12.0, 12.0
        scale = 1.0
        for _ in range(12):                                 # shrink the cards until they all fit
            cw, ch = (tw + 2 * pad) * scale, (th + label + 2 * pad) * scale
            cols = max(1, min(n, int((geo.width() * 0.88 + gap) // (cw + gap))))
            rows = math.ceil(n / cols)
            if rows * (ch + gap) <= geo.height() * 0.78 or scale < 0.35:
                break
            scale *= 0.85
        self.cols, self.scale = cols, scale
        width = cols * cw + (cols - 1) * gap + 2 * gap
        height = rows * ch + (rows - 1) * gap + 2 * gap
        self.panel = QRectF(geo.center().x() - width / 2, geo.center().y() - height / 2, width, height)
        self.cards = []
        for i in range(n):
            r, c = divmod(i, cols)
            in_row = min(cols, n - r * cols)               # centre a short last row
            x0 = self.panel.left() + gap + (cols - in_row) * (cw + gap) / 2
            self.cards.append(QRectF(x0 + c * (cw + gap), self.panel.top() + gap + r * (ch + gap), cw, ch))

    def appear(self):
        return ease_out(clamp((time.monotonic() - self.shown_at) / 0.16))

    def transform(self, r, k):
        """Scale a rect about the panel's centre for the opening animation."""
        s = 0.94 + 0.06 * k
        c = self.panel.center()
        return QRectF(c.x() + (r.left() - c.x()) * s, c.y() + (r.top() - c.y()) * s, r.width() * s, r.height() * s)

    def step(self):
        if not self.open or not self.cards:
            return
        if self.is3d():
            n = len(self.items)
            diff = self.sel - self.pos
            if self.style() != "coverflow":                # carousel and stack go round the shortest way
                diff = (diff + n / 2) % n - n / 2
            moving = abs(diff) > 0.002
            self.pos = self.sel if not moving else self.pos + diff * 0.2
            if self.style() != "coverflow":
                self.pos %= n
            self.update()
            if not moving and self.appear() >= 1:
                self.anim.stop()
            return
        target = self.cards[self.sel]
        if self.hl is None:
            self.hl = QRectF(target)
        else:
            k = 0.35
            self.hl = QRectF(self.hl.left() + (target.left() - self.hl.left()) * k,
                             self.hl.top() + (target.top() - self.hl.top()) * k, target.width(), target.height())
        settled = abs(self.hl.left() - target.left()) < 0.5 and abs(self.hl.top() - target.top()) < 0.5
        if settled:
            self.hl = QRectF(target)
        self.place_thumbs()
        self.update()
        if settled and self.appear() >= 1:
            self.anim.stop()

    def thumb_box(self, card):
        pad, label = 12 * self.scale, 30 * self.scale
        return card.adjusted(pad, pad, -pad, -pad - label)

    def place_thumbs(self):
        k = self.appear()
        dpr = self.devicePixelRatioF()
        for it, card in zip(self.items, self.cards):
            t = self.thumbs.get(it["hwnd"])
            if not t:
                continue
            box = self.transform(self.thumb_box(card), k)
            sw, sh = t.size
            if sw <= 0 or sh <= 0:
                continue
            f = min(box.width() / sw, box.height() / sh)
            w, h = sw * f, sh * f
            x, y = box.center().x() - w / 2, box.center().y() - h / 2
            t.update((x * dpr, y * dpr, (x + w) * dpr, (y + h) * dpr), 255 * k)

    def icon(self, it, size):
        key = it["hwnd"]
        if key not in self.icons:
            img = None
            try:
                img = self.w.icon_image(key)
            except Exception:
                pass
            pm = QPixmap.fromImage(img) if img is not None else None
            if pm is None or pm.isNull():
                ic = QFileIconProvider().icon(QFileInfo(it["exe"])) if it["exe"] else QIcon()
                pm = ic.pixmap(64, 64)
            self.icons[key] = pm
            if len(self.icons) > 256:
                self.icons.pop(next(iter(self.icons)))
        return self.icons[key]

    # ── 3D styles
    def card_pose(self, i):
        """(x, y, turn in degrees, scale, opacity, depth) of card i for the current style and view position."""
        n = len(self.items)
        W, H = self.width(), self.height()
        cx, cy = W / 2, H * 0.46
        style = self.style()
        o = i - self.pos
        if style != "coverflow":
            o = (o + n / 2) % n - n / 2
        if style == "coverflow":
            a = clamp(o, -1, 1)
            x = cx + a * W * 0.2 + (o - a) * W * 0.07
            return x, cy, -a * 58, 1 - 0.2 * abs(a), clamp(1.25 - abs(o) * 0.16), -abs(o)
        if style == "carousel":
            step = min(math.radians(42), 2 * math.pi / max(n, 3))
            th = o * step
            z = math.cos(th)
            depth = (z + 1) / 2
            x = cx + W * 0.32 * math.sin(th)
            y = cy - (1 - depth) * H * 0.17                # the far side of the ring sits higher up
            return x, y, -math.degrees(th), 0.38 + 0.62 * depth ** 1.3, 0.2 + 0.8 * depth ** 1.5, z
        if o < -0.5:                                       # flip stack: the far end of the cycle
            o += n
        if o < 0:                                          # flying out toward you as the stack moves on
            f = -o * 2
            return (cx - W * 0.1 - f * W * 0.12, cy + H * 0.06 + f * H * 0.04, -34, 1 + f * 0.25,
                    clamp(1 - f), 1)
        return (cx - W * 0.1 + o * W * 0.05, cy + H * 0.06 - o * H * 0.05, -34, 1 - o * 0.07,
                clamp(1.1 - o * 0.14), -o)

    def card_size(self, img):
        h = self.height() * (0.4 if self.style() != "carousel" else 0.36)
        aspect = clamp(img.width() / max(1, img.height()), 0.6, 2.2) if img is not None else 1.6
        return h * aspect, h

    def paint_3d(self, qp, k):
        p = self.pal
        poses = []
        for i, it in enumerate(self.items):
            x, y, turn, sc, op, depth = self.card_pose(i)
            if op > 0.01:
                poses.append((depth, i, x, y, turn, sc, op))
        poses.sort()                                       # far cards first
        self.polys = []
        intro = 0.9 + 0.1 * k
        for depth, i, x, y, turn, sc, op in poses:
            it = self.items[i]
            img = self.shots.get_shot(it["hwnd"])
            w, h = self.card_size(img)
            tr = QTransform()
            c = QPointF(self.width() / 2, self.height() / 2)
            tr.translate(c.x() + (x - c.x()) * intro, c.y() + (y - c.y()) * intro)
            tr.rotate(turn, Qt.YAxis, 1600)
            tr.scale(sc * intro, sc * intro)
            rect = QRectF(-w / 2, -h / 2, w, h)
            near = depth > -1.6
            qp.save()
            qp.setTransform(tr)
            qp.setRenderHint(QPainter.SmoothPixmapTransform, near)
            qp.setOpacity(op * k)
            if img is not None:
                qp.drawImage(rect, img)
                if self.style() == "coverflow":            # a faint reflection on the floor
                    qp.save()
                    qp.setOpacity(op * k * 0.14)
                    qp.translate(0, h)
                    qp.scale(1, -1)
                    qp.drawImage(QRectF(-w / 2, h * 0.05, w, h * 0.45), img,
                                 QRectF(0, img.height() * 0.55, img.width(), img.height() * 0.45))
                    qp.restore()
            else:                                          # no picture yet (or minimized): its icon on a card
                qp.setPen(Qt.NoPen)
                qp.setBrush(_alpha(mix(p["background"], p["foreground"], 0.08), 0.95))
                qp.drawRoundedRect(rect, 14, 14)
                pm = self.icon(it, h * 0.3)
                big = h * 0.3
                qp.drawPixmap(QRectF(-big / 2, -big / 2 - h * 0.05, big, big), pm, QRectF(pm.rect()))
            selected = i == self.sel
            qp.setBrush(Qt.NoBrush)
            qp.setPen(QPen(QColor(p["accent"]) if selected else _alpha(p["foreground"], 0.18),
                           (3.0 if selected else 1.0) / max(0.3, sc)))
            qp.drawRoundedRect(rect.adjusted(-1, -1, 1, 1), 10, 10)
            qp.restore()
            self.polys.insert(0, (i, tr.map(QPolygonF(rect))))
        it = self.items[self.sel]                         # the selected window's name, flat at the bottom
        qp.setOpacity(k)
        f = _font(12, True)
        qp.setFont(f)
        fm = QFontMetricsF(f)
        title = fm.elidedText(it["title"], Qt.ElideRight, self.width() * 0.6)
        tw = fm.horizontalAdvance(title) + 60
        lr = QRectF(self.width() / 2 - tw / 2, self.height() * 0.86, tw, 40)
        qp.setPen(QPen(_alpha(p["accent"], 0.4), 1))
        qp.setBrush(_alpha(p["background"], 0.9))
        qp.drawRoundedRect(lr, 20, 20)
        pm = self.icon(it, 22)
        qp.drawPixmap(QRectF(lr.left() + 14, lr.center().y() - 11, 22, 22), pm, QRectF(pm.rect()))
        qp.setPen(QColor(p["foreground"]))
        qp.drawText(lr.adjusted(44, 0, -14, 0), Qt.AlignVCenter | Qt.AlignLeft, title)

    def paintEvent(self, e):
        if not self.open or not self.cards:
            return
        p = self.pal
        k = self.appear()
        qp = QPainter(self)
        qp.setRenderHint(QPainter.Antialiasing)
        if self.conf.get("alttab_dim", True) or self.is3d():
            qp.fillRect(self.rect(), _alpha("#000000", (0.45 if self.is3d() else 0.28) * k))
        if self.is3d():
            self.paint_3d(qp, k)
            qp.end()
            return
        qp.setOpacity(k)
        panel = self.transform(self.panel, k)
        qp.setPen(QPen(_alpha(p["accent"], 0.35), 1))
        qp.setBrush(_alpha(p["background"], 0.86))
        qp.drawRoundedRect(panel, 18, 18)
        if self.hl is not None:
            hl = self.transform(self.hl, k)
            qp.setBrush(_alpha(p["accent"], 0.22))
            qp.setPen(QPen(QColor(p["accent"]), 2))
            qp.drawRoundedRect(hl.adjusted(-2, -2, 2, 2), 12, 12)
        thumbs = self.conf.get("alttab_style", "thumbs") == "thumbs"
        f = _font(9.5)
        qp.setFont(f)
        fm = QFontMetricsF(f)
        for i, (it, card) in enumerate(zip(self.items, self.cards)):
            c = self.transform(card, k)
            box = self.transform(self.thumb_box(card), k)
            label = QRectF(c.left() + 10 * self.scale, box.bottom() + 4 * self.scale, c.width() - 20 * self.scale,
                           26 * self.scale)
            isz = 18 * self.scale if thumbs else min(box.width(), box.height()) * 0.8
            pm = self.icon(it, isz)
            if thumbs:
                if it["hwnd"] not in self.thumbs:              # no live preview (e.g. minimized long ago)
                    qp.setPen(Qt.NoPen)
                    qp.setBrush(_alpha(p["surface"], 0.8))
                    qp.drawRoundedRect(box, 8, 8)
                    big = min(box.width(), box.height()) * 0.45
                    qp.drawPixmap(QRectF(box.center().x() - big / 2, box.center().y() - big / 2, big, big),
                                  pm, QRectF(pm.rect()))
                qp.drawPixmap(QRectF(label.left(), label.center().y() - isz / 2, isz, isz), pm, QRectF(pm.rect()))
                text_r = label.adjusted(isz + 6 * self.scale, 0, 0, 0)
            else:
                qp.drawPixmap(QRectF(box.center().x() - isz / 2, box.center().y() - isz / 2, isz, isz), pm,
                              QRectF(pm.rect()))
                text_r = label
            qp.setPen(QColor(p["foreground"] if i == self.sel else p["muted"]))
            qp.drawText(text_r, (Qt.AlignVCenter | (Qt.AlignLeft if thumbs else Qt.AlignHCenter)),
                        fm.elidedText(it["title"], Qt.ElideRight, text_r.width()))
        qp.end()

    # ── mouse
    def card_at(self, pos):
        if self.is3d():
            for i, poly in self.polys:
                if poly.containsPoint(pos, Qt.OddEvenFill):
                    return i
            return None
        for i, c in enumerate(self.cards):
            if c.contains(pos):
                return i
        return None

    def mousePressEvent(self, e):                       # only a click picks a window (hovering does nothing)
        i = self.card_at(e.position())
        if i is None:
            if self.is3d() or not self.panel.contains(e.position()):
                self.finish()
            return
        self.sel = i
        self.on_command("commit", 0)

    def shutdown(self):
        self.hook.stop()
        self.finish()


# ── the effects process ────────────────────────────────────────────

class FxHost(QObject):
    """Runs window effects and the Alt+Tab switcher, following the settings; exits when they're turned off."""

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.fx = self.switcher = None
        self.stamp = None
        self.timer = QTimer(self)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self.check)
        self.timer.start()
        self.check()

    def check(self):
        if FX_STOP_FILE.exists():
            self.app.quit()
            return
        stamp = (_mtime(SETTINGS_FILE), _mtime(LIVE_PALETTE_FILE))
        if stamp == self.stamp:
            return
        self.stamp = stamp
        s = load_settings()
        conf = s["fx"]
        if not conf.get("enabled"):
            self.app.quit()
            return
        pal = read_live_palette(s["palette"])
        effects = conf["minimize"] != "off" or conf["open"] != "off"
        try:
            if effects and self.fx is None:
                self.fx = WindowFx(conf)
                FX_NATIVE_FILE.write_text("1" if self.fx.native_anim else "0", encoding="utf-8")
            elif not effects and self.fx is not None:
                self.fx.shutdown()
                self.fx = None
            elif self.fx is not None:
                self.fx.configure(conf)
            if conf["alttab"] and self.switcher is None:
                self.switcher = AltTabSwitcher(conf, pal)
            elif not conf["alttab"] and self.switcher is not None:
                self.switcher.shutdown()
                self.switcher = None
            elif self.switcher is not None:
                self.switcher.conf, self.switcher.pal = dict(FX_DEFAULTS, **conf), pal
        except Exception as e:
            print(f"effects: {e}", file=sys.stderr)

    def shutdown(self):
        if self.fx:
            self.fx.shutdown()
        if self.switcher:
            self.switcher.shutdown()
        FX_NATIVE_FILE.unlink(missing_ok=True)
        FX_STOP_FILE.unlink(missing_ok=True)


FX_NATIVE_FILE = CFG_DIR / "fx-native-anim"


def run_fx():
    if not IS_WINDOWS:
        print("Window effects and the Alt+Tab switcher are for Windows (KDE Plasma has its own).", file=sys.stderr)
        return
    if tf_pids("--fx"):
        return
    FX_STOP_FILE.unlink(missing_ok=True)
    recover_fx_hidden()
    app = QApplication(sys.argv[:1])
    app.setApplicationName("ThemeForge")
    app.setQuitOnLastWindowClosed(False)
    host = FxHost(app)
    app.aboutToQuit.connect(host.shutdown)
    signal.signal(signal.SIGINT, lambda *_: app.quit())
    tick = QTimer()
    tick.start(300)
    tick.timeout.connect(lambda: None)
    app.exec()


def fx_running():
    return bool(tf_pids("--fx"))


def start_fx():
    if IS_WINDOWS and not fx_running():
        start_tf_process("--fx")


def stop_fx(wait=2.0):
    """Ask the effects process to tidy up and quit (it shows hidden windows again and puts Windows' own
    animation back); kill it only if it doesn't."""
    if not IS_WINDOWS or not fx_running():
        return
    try:
        FX_STOP_FILE.write_text("stop", encoding="utf-8")
    except OSError:
        pass
    end = time.monotonic() + wait
    while time.monotonic() < end and fx_running():
        time.sleep(0.1)
    if fx_running():
        stop_tf_process("--fx")
        recover_fx_hidden()
        if FX_NATIVE_FILE.exists() and FX_NATIVE_FILE.read_text(encoding="utf-8").strip() == "1":
            Win32.get().set_min_animation(True)
        FX_NATIVE_FILE.unlink(missing_ok=True)
    FX_STOP_FILE.unlink(missing_ok=True)


def sync_fx(s):
    """Start or stop the effects process to match the settings."""
    if not IS_WINDOWS:
        return
    if s["fx"].get("enabled"):
        start_fx()
    else:
        stop_fx()

# ── the dock (Windows): a themed, animated taskbar ─────────────────

DOCK_KIND = [("dock", "Dock (animated taskbar)")] if IS_WINDOWS else []
TASKBAR_STATE_FILE = CFG_DIR / "taskbar-state.json"
SAMPLE_DOCK = [{"name": n, "windows": w, "active": a, "pinned": p} for n, w, a, p in (
    ("Files", 1, False, True), ("Browser", 2, True, True), ("Music", 1, False, True), ("Chat", 0, False, True),
    ("Games", 0, False, True), ("Terminal", 1, False, False), ("Notes", 0, False, True))]


def dock_edge(panel):
    """Which screen edge the dock sits against: icons grow away from it."""
    return "top" if panel.get("alignment", "").startswith("top") else "bottom"


def dock_magnifies(panel):
    return panel.get("dock_hover", "magnify") in ("magnify", "both") and panel["dock_magnify"] > 100


def dock_metrics(panel):
    sz = max(24, panel["dock_icon"])
    gap = clamp(panel.get("dock_gap", 12), 0, 200)
    pad = clamp(panel.get("padding", 10), 4, 40)
    mag = max(100, panel["dock_magnify"]) / 100 if dock_magnifies(panel) else 1.0
    lift = sz * 0.3 if panel.get("dock_hover") in ("lift", "both") else 0
    head = sz * (mag - 1) + lift + (30 if panel.get("dock_labels", True) else 6) + 10   # room to grow into
    return sz, gap, pad, head


def dock_layout(panel, n_items):
    """Window-sized layout for a dock with n items: the bar sits against the screen edge, and icons grow into
    the room on the other side when magnified."""
    sz, gap, pad, head = dock_metrics(panel)
    n = max(1, n_items)
    bar_w = 2 * pad + n * sz + (n - 1) * gap
    mag = max(100, panel["dock_magnify"]) / 100 if dock_magnifies(panel) else 1.0
    extra = sz * (mag - 1) * 2.2                                          # magnification widens the bar
    W = bar_w + extra + 16
    bar_h = sz + 2 * pad + 6
    top = 0 if dock_edge(panel) == "top" else head
    lay = {"dock_bar": QRectF((W - bar_w) / 2, top, bar_w, bar_h),
           "dock_slots": [(W - bar_w) / 2 + pad + sz / 2 + i * (sz + gap) for i in range(n_items)]}
    return lay, QRectF(0, 0, W, head + bar_h)


def dock_grow(panel, shown):
    """An appearing/closing icon's size factor for the dock's entrance style (pop scales, the others don't)."""
    if panel.get("entrance", "fade") == "pop" and panel.get("animations", True):
        return ease_out_back(shown) if shown < 1 else 1.0
    return 1.0


def dock_positions(items, panel, width, mouse_x=None, mag_amt=0.0):
    """Animated geometry of the dock for one frame: [(center x, size)] per item and the bar's (left, width).
    An item's slot grows/shrinks with `shown` (so neighbours slide over as apps open and close); near the mouse
    icons magnify."""
    sz, gap, pad, _ = dock_metrics(panel)
    mag = max(100, panel["dock_magnify"]) / 100 if dock_magnifies(panel) else 1.0
    base, x = [], 0.0
    for it in items:
        w = (sz + gap) * it.get("shown", 1.0)
        base.append(x + w / 2)
        x += w
    total0 = x - gap * (items[-1].get("shown", 1.0) if items else 0)
    left0 = (width - total0) / 2
    sizes, slots = [], []
    for it, c in zip(items, base):
        m = 1.0
        if mouse_x is not None and mag_amt > 0 and mag > 1:
            d = (mouse_x - (left0 + c)) / (sz * 1.6)
            m = 1 + (mag - 1) * math.exp(-d * d) * mag_amt
        shown = it.get("shown", 1.0)
        slots.append((sz * m + gap) * shown)
        sizes.append(sz * m * dock_grow(panel, shown) if shown > 0 else 0.0)
    total = sum(slots) - (gap * items[-1].get("shown", 1.0) if items else 0)
    left = (width - total) / 2
    out, x = [], left
    for s, w, it in zip(sizes, slots, items):
        out.append((x + (w - gap * it.get("shown", 1.0)) / 2, s))
        x += w
    return out, (left - pad, max(0.0, total) + 2 * pad)


def _dock_tile(qp, r, style, p, ac):
    if style == "none":
        return
    t = QRectF(r)
    qp.setPen(Qt.NoPen if style != "outline" else QPen(_alpha(ac, 0.55), 1.2))
    qp.setBrush(Qt.NoBrush if style == "outline" else _alpha(mix(p["surface"], p["foreground"], 0.08), 0.85))
    if style == "circle":
        qp.drawEllipse(t)
    else:
        qp.drawRoundedRect(t, t.width() * 0.26, t.width() * 0.26)


def _dock_marker(qp, style, it, n, cx, y, size, p, ac, fg, anim, t):
    if style == "none" or not n:
        return
    qp.setPen(Qt.NoPen)
    active = it.get("active")
    if style == "line":
        w = size * (0.62 if active else 0.3)
        qp.setBrush(QColor(ac) if active else _alpha(fg, 0.6))
        qp.drawRoundedRect(QRectF(cx - w / 2, y - 1.5, w, 3), 1.5, 1.5)
    elif style == "glow":
        g = QRadialGradient(QPointF(cx, y), size * 0.62)
        a = 0.5 if active else 0.2
        if active and anim:
            a += 0.08 * math.sin(t * 2.5)
        g.setColorAt(0, _alpha(ac if active else fg, a))
        g.setColorAt(0.6, _alpha(ac if active else fg, a * 0.45))
        g.setColorAt(1, _alpha(ac if active else fg, 0.0))
        qp.setBrush(QBrush(g))
        qp.drawEllipse(QPointF(cx, y), size * 0.62, size * 0.62)
    elif style == "auto" and active:
        qp.setBrush(_alpha(ac, 0.35))
        qp.drawRoundedRect(QRectF(cx - 11, y - 2.5, 22, 5), 2.5, 2.5)
        qp.setBrush(QColor(ac))
        qp.drawRoundedRect(QRectF(cx - 8, y - 1.5, 16, 3), 1.5, 1.5)
    else:                                                                 # dots (one per window, up to 3)
        qp.setBrush(QColor(ac) if active else _alpha(fg, 0.75))
        k = min(3, n)
        for j in range(k):
            qp.drawEllipse(QPointF(cx + (j - (k - 1) / 2) * 6, y), 1.8, 1.8)


def _paint_dock(qp, lay, panel, p, state, t, anim):
    fg, mu, ac = p["foreground"], p["muted"], p["accent"]
    d = state.get("dock") or {}
    items = d.get("items")
    if items is None:                                                    # preview: sample apps
        items = [dict(x, shown=1.0) for x in SAMPLE_DOCK]
    bar = d.get("bar") or lay["dock_bar"]
    W = d.get("width") or (bar.left() * 2 + bar.width())
    pos = d.get("pos")
    if pos is None:
        pos, _ = dock_positions(items, panel, W, d.get("mouse"), d.get("mag", 0.0))
    sz, gap, pad, _head = dock_metrics(panel)
    top = dock_edge(panel) == "top"
    away = 1 if top else -1                                              # direction icons grow in (screen y)
    hits = state.get("dock_hits")
    if hits is not None:
        hits.clear()
    edge_y = bar.top() + pad + 3 if top else bar.bottom() - pad - 3     # icons' edge nearest the screen edge
    marker_y = bar.top() + 7 if top else bar.bottom() - 7
    hover = d.get("hover")
    hover_style = panel.get("dock_hover", "magnify")
    entrance = panel.get("entrance", "fade") if anim else "none"
    tiles = panel.get("dock_tiles", "none")
    marker = panel.get("dock_indicator", "auto")
    lift_amt = d.get("lift") or {}
    if panel.get("dock_separator", True):                                # between pinned and open apps
        for i in range(1, len(items)):
            if items[i - 1].get("pinned") and not items[i].get("pinned") and i < len(pos):
                x = (pos[i - 1][0] + pos[i - 1][1] / 2 + pos[i][0] - pos[i][1] / 2) / 2
                k = min(items[i - 1].get("shown", 1.0), items[i].get("shown", 1.0))
                qp.setPen(QPen(_alpha(fg, 0.22 * k), 1))
                qp.drawLine(QPointF(x, bar.top() + pad), QPointF(x, bar.bottom() - pad))
                break
    for i, (it, (cx, s)) in enumerate(zip(items, pos)):
        shown = it.get("shown", 1.0)
        if s < 1 or shown <= 0.01:
            continue
        rise = 0.0
        if anim and panel.get("dock_bounce", True) and it.get("launching"):
            rise = abs(math.sin(t * 7.5)) * sz * 0.32
        if anim and it.get("attention"):
            rise = max(rise, abs(math.sin(t * 5.0)) * sz * 0.2)
        if hover_style in ("lift", "both"):
            rise += sz * 0.3 * lift_amt.get(i, 1.0 if hover == i else 0.0)
        if entrance == "slide" and shown < 1:
            rise -= (1 - ease_out(shown)) * sz * 0.9
        y0 = edge_y + away * rise
        r = QRectF(cx - s / 2, y0, s, s) if top else QRectF(cx - s / 2, y0 - s, s, s)
        qp.save()
        qp.setOpacity(qp.opacity() * (clamp(shown * 1.4) if entrance != "none" else 1.0))
        if it.get("attention") and anim:
            qp.setPen(Qt.NoPen)
            qp.setBrush(_alpha(ac, 0.25 + 0.2 * math.sin(t * 5)))
            qp.drawRoundedRect(r.adjusted(-5, -5, 5, 5), s * 0.28, s * 0.28)
        if hover_style == "glow" and hover == i:
            g = QRadialGradient(r.center(), s * 0.85)
            g.setColorAt(0, _alpha(ac, 0.45))
            g.setColorAt(1, _alpha(ac, 0.0))
            qp.setPen(Qt.NoPen)
            qp.setBrush(QBrush(g))
            qp.drawEllipse(r.center(), s * 0.85, s * 0.85)
        _dock_tile(qp, r, tiles, p, ac)
        n = it.get("windows", 0) if isinstance(it.get("windows"), int) else len(it.get("windows", []))
        if marker == "glow":
            _dock_marker(qp, marker, it, n, cx, r.center().y(), s, p, ac, fg, anim, t)
        pm = it.get("pixmap")
        inner = r.adjusted(s * 0.15, s * 0.15, -s * 0.15, -s * 0.15) if tiles != "none" else r
        if pm is not None and not pm.isNull():
            qp.drawPixmap(inner, pm, QRectF(pm.rect()))
        else:                                                             # no icon: a lettered tile
            col = QColor(mix(ac, p["ansi"][(sum(map(ord, it["name"])) % 6) + 1], 0.5))
            qp.setPen(Qt.NoPen)
            qp.setBrush(col)
            qp.drawRoundedRect(inner.adjusted(s * 0.06, s * 0.06, -s * 0.06, -s * 0.06), s * 0.24, s * 0.24)
            qp.setPen(QColor(p["background"]))
            qp.setFont(_font(max(6.0, s * 0.3), True))
            qp.drawText(inner, Qt.AlignCenter, it["name"][:1].upper())
        if marker != "glow":
            _dock_marker(qp, marker, it, n, cx, marker_y, s, p, ac, fg, anim, t)
        if hover == i and it.get("name") and panel.get("dock_labels", True):
            qp.setFont(_font(9))
            fm = QFontMetricsF(qp.font())
            label = fm.elidedText(it.get("title") or it["name"], Qt.ElideRight, 260)
            w = fm.horizontalAdvance(label) + 18
            lr = QRectF(cx - w / 2, r.bottom() + 8, w, 22) if top else QRectF(cx - w / 2, r.top() - 30, w, 22)
            qp.setPen(QPen(_alpha(ac, 0.4), 1))
            qp.setBrush(_alpha(p["background"], 0.92))
            qp.drawRoundedRect(lr, 8, 8)
            qp.setPen(QColor(fg))
            qp.drawText(lr, Qt.AlignCenter, label)
        qp.restore()
        if hits is not None:
            hits.append((QRectF(cx - (s + gap) / 2, bar.top() - 4, s + gap, bar.height() + 8).united(r), i))
    if not items:
        qp.setPen(QColor(mu))
        qp.setFont(_font(9))
        qp.drawText(bar, Qt.AlignCenter, "Open apps show up here")


def icon_source(path):
    """The file whose icon to show for a pinned shortcut: the .lnk's target (no shortcut arrow), or the icon a
    .url names (Steam and Epic games). Falls back to the shortcut itself."""
    low = path.lower()
    try:
        if low.endswith(".lnk"):
            target = QFileInfo(path).symLinkTarget()
            if target and os.path.isfile(target):
                return target
        elif low.endswith(".url"):
            icon = parse_url_file(path).get("IconFile", "")
            if icon and os.path.isfile(icon):
                return icon
    except Exception:
        pass
    return path


def pin_target(path):
    """What a pinned shortcut runs (a .lnk resolved), lower-cased, to match it against running apps."""
    info = QFileInfo(path)
    target = info.symLinkTarget() if path.lower().endswith(".lnk") else ""
    return os.path.normcase(target or path)


def app_key(info):
    exe = info.get("exe") or ""
    if exe_name(exe) in ("applicationframehost.exe", "explorer.exe") and info.get("title"):
        return "win:" + info["title"]                    # UWP apps and Explorer folders: one icon per window
    return os.path.normcase(exe) if exe else f"hwnd:{info['hwnd']}"


class DockTracker(QObject):
    """Keeps the list of open windows current from WinEvents (no polling of other apps)."""
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.w = Win32.get()
        self.windows, self.order, self.active, self.flash = {}, [], None, set()
        self.pending = False
        self.events = WinEvents(self.on_event, [(EVENT_SYSTEM_FOREGROUND, EVENT_SYSTEM_FOREGROUND),
                                                (EVENT_SYSTEM_MINIMIZESTART, EVENT_SYSTEM_MINIMIZEEND),
                                                (EVENT_OBJECT_DESTROY, EVENT_OBJECT_HIDE),
                                                (EVENT_OBJECT_NAMECHANGE, EVENT_OBJECT_NAMECHANGE),
                                                (EVENT_OBJECT_CLOAKED, EVENT_OBJECT_UNCLOAKED)])
        self.safety = QTimer(self)                       # in case an event was missed
        self.safety.setInterval(4000)
        self.safety.timeout.connect(self.resync)
        self.safety.start()
        self.resync()

    def on_event(self, event, h):
        if event == EVENT_SYSTEM_FOREGROUND:
            self.flash.discard(h)
        if not self.pending:
            self.pending = True
            QTimer.singleShot(40, self.resync)           # one rescan for a burst of events

    def resync(self):
        self.pending = False
        own = os.getpid()
        hs = [h for h in self.w.switchable_windows() if self.w.pid(h) != own]
        new = {h: self.w.info(h) for h in hs}
        for h in hs:
            if h not in self.order:
                self.order.append(h)
        self.order = [h for h in self.order if h in new]
        fg = self.w.u.GetForegroundWindow()
        if new != self.windows or fg != self.active:
            self.windows, self.active = new, fg
            self.changed.emit()

    def close(self):
        self.events.close()


class DockWindow(DesktopWindow):
    """The dock: pinned and running apps in your palette. Apps pop in when they open and shrink away when they
    close (their neighbours slide over), icons magnify under the mouse, the active app's marker glides along,
    and apps that want attention bounce."""
    ON_DESKTOP = False

    def __init__(self, pid):
        super().__init__(pid, click_through=False)
        self.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        self.setWindowTitle(f"themeforge-panel-{pid}")
        self.setMouseTracking(True)
        self.panel = None
        self.items, self.hits, self.pos = [], [], []
        self.mouse, self.mag, self.hover = None, 0.0, None
        self.hide_k, self.hovered = 0.0, False
        self.left_at = time.monotonic()                  # when the mouse left (auto-hide waits a moment)
        self.collapsed = False                           # hidden down to a thin strip at the screen edge
        self.lift = {}                                    # per-icon lift under the mouse (animated)
        self.shown_frame = None
        self.press = None                                 # (item index, where) of a left press: click or drag
        self.drag = None                                  # the key of the icon being dragged
        self.smooth_x, self.unsettled, self.smooth_t = {}, False, time.monotonic()
        self.icons, self.launching = {}, {}
        self.width_items = 0
        self.taskbar_hidden = False
        self.icons_written = 0.0
        self.tracker = DockTracker(self) if IS_WINDOWS else None
        if self.tracker:
            self.tracker.changed.connect(self.rebuild)
        self.watch = QTimer(self)                         # auto-hide: does a window touch the dock?
        self.watch.setInterval(300)
        self.watch.timeout.connect(self.check_overlap)
        self.bar_watch = QTimer(self)                     # keep the Windows taskbar hidden (Explorer re-shows it)
        self.bar_watch.setInterval(1000)
        self.bar_watch.timeout.connect(lambda: self.taskbar_hidden and hide_taskbar_windows(True))
        if not self.check_reload():
            raise SystemExit(f"No panel with id {pid}")
        self.poll.start()
        self.rebuild()

    def reload(self):
        panel = next((normalize_panel(x) for x in self.settings.get("panels", []) if x.get("id") == self.item_id),
                     None)
        if panel is None or panel["kind"] != "dock":
            return False
        self.panel = panel
        self.watch.start() if panel["dock_autohide"] == "windows" else self.watch.stop()
        if panel["dock_autohide"] == "never":
            self.hide_k = 0.0
            self.expand()
        self.set_taskbar_hidden(panel["dock_hide_taskbar"])
        self.icons.clear()
        self.rebuild()
        self.place()                                       # position, offset and screen apply straight away
        self.kick()
        return True

    # ── which apps
    def rebuild(self):
        if not self.panel:
            return
        groups = {}
        for path in self.panel["dock_pinned"]:
            key = pin_target(path)
            groups.setdefault(key, {"key": key, "name": QFileInfo(path).completeBaseName(), "path": path,
                                    "windows": [], "pinned": True})
        tr = self.tracker
        if tr and self.panel["dock_running"]:
            for h in tr.order:
                info = tr.windows.get(h)
                if not info:
                    continue
                key = app_key(info)
                g = groups.get(key)
                if g is None:
                    name = os.path.splitext(exe_name(info["exe"]))[0] if info["exe"] else info["title"]
                    g = groups[key] = {"key": key, "name": name.capitalize() if name.islower() else name,
                                       "path": info["exe"], "windows": [], "pinned": False}
                g["windows"].append(h)
                g.setdefault("title", info["title"])
        order = {k: i for i, k in enumerate(self.panel.get("dock_order") or [])}
        if self.drag is not None:                          # mid-drag: keep the order being dragged into
            order = {it["key"]: i for i, it in enumerate(self.items)}
        keys = sorted(groups, key=lambda k: (order.get(k, len(order) + list(groups).index(k)),))
        groups = {k: groups[k] for k in keys}
        old = {it["key"]: it for it in self.items}
        items = []
        for key, g in groups.items():
            it = old.pop(key, None) or {"shown": 0.0, "leaving": False}
            it.update(g)
            it["leaving"] = False
            it["active"] = bool(tr and tr.active in g["windows"])
            it["attention"] = bool(tr and any(h in tr.flash for h in g["windows"]))
            if g["windows"]:
                self.launching.pop(key, None)
            it["launching"] = key in self.launching and time.monotonic() - self.launching[key] < 8
            it["pixmap"] = self.icon_for(it)
            items.append(it)
        for key, it in old.items():                        # closed apps shrink away where they were
            it["leaving"], it["windows"], it["active"] = True, [], False
            idx = next((i for i, x in enumerate(self.items) if x["key"] == key), len(items))
            items.insert(min(idx, len(items)), it)
        self.items = items
        self.fit_window()
        self.kick()
        self.update()

    def icon_for(self, it):
        key = it["key"]
        if key in self.icons:
            return self.icons[key]
        pm = QPixmap()
        path = it.get("path") or ""
        if path and not key.startswith("win:"):
            pm = QFileIconProvider().icon(QFileInfo(icon_source(path))).pixmap(256, 256)
        if pm.isNull() and it.get("windows") and IS_WINDOWS:
            img = Win32.get().icon_image(it["windows"][0])
            if img is not None:
                pm = QPixmap.fromImage(img)
        self.icons[key] = pm
        return pm

    def fit_window(self):
        n = len(self.items)
        if n == self.width_items and self.isVisible():
            return
        if n < self.width_items and any(it["leaving"] for it in self.items):
            return                                         # shrink once the closing icons have gone
        self.width_items = n
        self.place()

    def area(self):
        """The screen area the dock lines up in: above the Windows taskbar, or the whole screen once it's hidden."""
        scr = screen_for(self.panel["screen"])
        return QRectF(scr.geometry() if self.taskbar_hidden else scr.availableGeometry())

    def home_rect(self):
        lay, full = dock_layout(self.panel, self.width_items)
        return align_rect(self.panel["alignment"], self.panel["gap_x"], self.panel["gap_y"], full.width(),
                          full.height(), self.area()).toRect()

    def place(self):
        if not self.panel:
            return
        if self.collapsed:
            self.collapse()
            return
        self.setGeometry(self.home_rect())
        if IS_WINDOWS:
            try:
                self.shown_frame = Win32.get().frame(int(self.winId()))
            except Exception:
                self.shown_frame = None

    # ── auto-hide
    def collapse(self):
        """Fully hidden: shrink to a 2 px strip on the screen edge that brings the dock back when touched."""
        home, area = self.home_rect(), self.area()
        if dock_edge(self.panel) == "top":
            strip = QRect(home.left(), int(area.top()), home.width(), 2)
        else:
            strip = QRect(home.left(), int(area.bottom()) - 1, home.width(), 2)
        self.collapsed = True
        self.mouse, self.hover = None, None
        self.setGeometry(strip)
        self.update()

    def expand(self):
        if self.collapsed:
            self.collapsed = False
            self.setGeometry(self.home_rect())
            self.update()

    # ── animation
    def continuous(self):
        p = self.panel
        return bool(p and p["animations"] and (p["shimmer"] or p.get("pulse")))

    def step(self, dt):
        p = self.panel
        anim = bool(p and p["animations"])
        dt *= max(0.25, (p or {}).get("anim_speed", 100) / 100)
        busy = self.continuous()
        k = min(1.0, dt * 10) if anim else 1.0
        rate = 9 if (p or {}).get("entrance") != "none" else 1000
        for it in list(self.items):
            target = 0.0 if it["leaving"] else 1.0
            if it["shown"] != target:
                it["shown"] += (target - it["shown"]) * (min(1.0, dt * rate) if anim else 1.0)
                if abs(it["shown"] - target) < 0.01:
                    it["shown"] = target
                busy = True
            if it["leaving"] and it["shown"] == 0.0:
                self.items.remove(it)
                self.fit_window()
            if it.get("launching") or it.get("attention"):
                busy = True
        for i in set(self.lift) | ({self.hover} if self.hover is not None else set()):
            want = 1.0 if i == self.hover else 0.0
            v = self.lift.get(i, 0.0)
            v += (want - v) * k
            if abs(v - want) < 0.01:
                v = want
            if v == 0.0:
                self.lift.pop(i, None)
            else:
                self.lift[i] = v
            if v != want:
                busy = True
        want = 1.0 if self.mouse is not None else 0.0
        if self.mag != want:
            self.mag += (want - self.mag) * k
            if abs(self.mag - want) < 0.01:
                self.mag = want
            busy = True
        hidden = self.want_hidden()
        target = 1.0 if hidden else 0.0
        if not hidden and self.collapsed:
            self.expand()
        if self.hide_k != target:
            self.hide_k += (target - self.hide_k) * (min(1.0, dt * 8) if anim else 1.0)
            if abs(self.hide_k - target) < 0.01:
                self.hide_k = target
            busy = True
        if self.hide_k == 1.0 and hidden and not self.collapsed:
            self.collapse()
        if not hidden and self.left_at and self.panel and self.panel["dock_autohide"] == "always":
            busy = True                                    # counting down to hiding
        if self.unsettled or self.drag is not None:
            busy = True
        for key, t0 in list(self.launching.items()):
            if time.monotonic() - t0 > 8:
                del self.launching[key]
        if not busy:
            self.publish_icons()
        return busy

    def want_hidden(self):
        mode = self.panel["dock_autohide"] if self.panel else "never"
        if mode == "never" or self.hovered or self.menu_open:
            return False
        if time.monotonic() < self.left_at + 0.6:          # a moment's grace after the mouse leaves
            return False
        return mode == "always" or getattr(self, "overlapped", False)

    def reveal(self):
        """The mouse touched the hidden dock's strip: show it, and give the mouse a moment to reach it."""
        self.hovered = False
        self.left_at = time.monotonic() + 0.8
        self.kick()

    menu_open = False

    def check_overlap(self):
        """Hide-when-a-window-touches-it: compare the foreground window with the dock."""
        try:
            w = Win32.get()
            fg = w.u.GetForegroundWindow()
            over = False
            if fg and w.pid(fg) != os.getpid() and not w.u.IsIconic(fg):
                a, b = w.frame(fg), self.shown_frame
                if a and b:
                    bar_top = b[3] - (b[3] - b[1]) * 0.45
                    over = a[0] < b[2] and a[2] > b[0] and a[3] > bar_top and a[1] < b[3]
            if over != getattr(self, "overlapped", False):
                self.overlapped = over
                self.kick()
        except Exception as e:
            print(f"dock: {e}", file=sys.stderr)
            self.watch.stop()

    def frame_state(self):
        W = self.home_rect().width() if self.collapsed else self.width()
        mouse_x = self.mouse.x() if self.mouse is not None else None
        pos, (bl, bw) = dock_positions(self.items, self.panel, W, mouse_x, self.mag)
        now = time.monotonic()                             # icons glide to new places (reordering, dragging)
        a = 1 - math.exp(-(now - self.smooth_t) * 16) if self.panel["animations"] else 1.0
        self.smooth_t = now
        self.unsettled = False
        out = []
        for it, (cx, size) in zip(self.items, pos):
            key = it["key"]
            if key == self.drag and mouse_x is not None:
                x = mouse_x
            elif key in self.smooth_x:
                x = self.smooth_x[key] + (cx - self.smooth_x[key]) * a
                if abs(x - cx) > 0.5:
                    self.unsettled = True
                else:
                    x = cx
            else:
                x = cx
            self.smooth_x[key] = x
            out.append((x, size))
        if len(self.smooth_x) > len(self.items) + 32:
            live = {it["key"] for it in self.items}
            self.smooth_x = {k: v for k, v in self.smooth_x.items() if k in live}
        self.pos = out
        lay, full = dock_layout(self.panel, self.width_items)
        bar = QRectF(bl, full.height() - lay["dock_bar"].height(), bw, lay["dock_bar"].height())
        return {"items": self.items, "pos": self.pos, "bar": bar, "width": W, "hover": self.hover,
                "mouse": mouse_x, "mag": self.mag, "lift": self.lift}

    def paintEvent(self, e):
        if not self.panel:
            return
        qp = QPainter(self)
        if self.collapsed:                                 # a nearly invisible strip still catches the mouse
            qp.fillRect(QRectF(self.rect()), _alpha(self.shown_palette()["accent"], 0.04))
            qp.end()
            return
        st = {"t": time.monotonic() - self.born, "appear": self.appear(), "dock": self.frame_state(),
              "dock_hits": self.hits}
        k = ease_in_out(self.hide_k)
        if k > 0:                                          # hiding, in the panel's entrance style
            style = self.panel.get("entrance", "fade")
            h = self.height()
            down = -1 if dock_edge(self.panel) == "top" else 1
            if style == "fade":
                qp.setOpacity(1 - k)
                qp.translate(0, down * h * 0.25 * k)
            elif style == "pop":
                bar = st["dock"]["bar"]
                c = QPointF(bar.center().x(), bar.top() if down < 0 else bar.bottom())
                qp.setOpacity(1 - k * 0.9)
                qp.translate(c)
                qp.scale(1 - 0.5 * k, 1 - 0.5 * k)
                qp.translate(-c)
            else:
                qp.translate(0, down * h * k)
        paint_panel(qp, QPointF(0, 0), self.panel, self.shown_palette(), st)
        qp.end()

    # ── mouse
    def item_at(self, pos):
        for r, i in self.hits:
            if r.contains(pos):
                return i
        return None

    def mouseMoveEvent(self, e):
        if self.collapsed:
            self.reveal()
            return
        self.mouse = e.position()
        self.hovered = True
        self.left_at = 0.0
        if self.press and (e.buttons() & Qt.LeftButton):
            i, start = self.press
            if self.drag is None and abs(e.position().x() - start.x()) > 6 and i < len(self.items):
                self.drag = self.items[i]["key"]           # picked up: it follows the mouse
            if self.drag is not None:
                self.drag_to(e.position().x())
        h = self.item_at(e.position())
        if h != self.hover:
            self.hover = h
        self.kick()
        self.update()

    def leaveEvent(self, e):
        if self.collapsed:
            return
        self.mouse, self.hover, self.hovered = None, None, False
        self.left_at = time.monotonic()
        self.kick()

    def enterEvent(self, e):
        if self.collapsed:
            self.reveal()
            return
        self.hovered = True
        self.left_at = 0.0
        self.kick()

    def mousePressEvent(self, e):
        i = self.item_at(e.position())
        if i is None or i >= len(self.items):
            return
        it = self.items[i]
        if e.button() == Qt.LeftButton:
            self.press = (i, e.position())                 # a click on release, unless it becomes a drag
        elif e.button() == Qt.MiddleButton:
            self.launch(it)
        elif e.button() == Qt.RightButton:
            self.menu(it, e.globalPosition().toPoint())

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.LeftButton or self.press is None:
            return
        i, _ = self.press
        self.press = None
        if self.drag is not None:
            self.drag = None
            self.save_order()
            self.kick()
        elif i < len(self.items):
            self.click(self.items[i])

    def drag_to(self, x):
        """Move the dragged icon to the slot under the mouse; its neighbours slide over."""
        idx = next((j for j, it in enumerate(self.items) if it["key"] == self.drag), None)
        if idx is None:
            self.drag = None
            return
        live = [(j, cx) for j, (it, (cx, _)) in enumerate(zip(self.items, self.pos))
                if j != idx and not it["leaving"]]
        target = sum(1 for _, cx in live if cx < x)
        others = [it for j, it in enumerate(self.items) if j != idx]
        slots = [j for j, it in enumerate(others) if not it["leaving"]]
        insert = slots[target] if target < len(slots) else len(others)
        if insert != idx:
            it = self.items.pop(idx)
            self.items.insert(insert, it)
            self.hits.clear()
        self.kick()
        self.update()

    def save_order(self):
        """Remember the order you arranged (pinned apps keep it in their pin list too)."""
        keys = [it["key"] for it in self.items if not it["leaving"]]
        s = load_settings()
        for x in s["panels"]:
            if x.get("id") == self.item_id:
                rest = [k for k in x.get("dock_order") or [] if k not in keys]
                x["dock_order"] = keys + rest[:64]
                pins = list(x.get("dock_pinned") or [])
                rank = {k: i for i, k in enumerate(keys)}
                x["dock_pinned"] = sorted(pins, key=lambda pth: rank.get(pin_target(pth), len(rank)))
        save_settings(s)

    def click(self, it):
        w = Win32.get()
        wins = it.get("windows") or []
        if not wins:
            self.launch(it)
            return
        fg = w.u.GetForegroundWindow()
        if len(wins) == 1:
            h = wins[0]
            if fg == h and not w.u.IsIconic(h):
                w.minimize(h)
            else:
                w.activate(h)
            return
        nxt = wins[(wins.index(fg) + 1) % len(wins)] if fg in wins else wins[0]
        w.activate(nxt)

    def launch(self, it):
        path = it.get("path")
        if not path:
            return
        try:
            os.startfile(path) if IS_WINDOWS else subprocess.Popen([path], **QUIET)
            self.launching[it["key"]] = time.monotonic()
            it["launching"] = True
            self.kick()
        except OSError as err:
            print(f"dock: couldn't start {path}: {err}", file=sys.stderr)

    def menu(self, it, at):
        w = Win32.get()
        m = QMenu()
        for h in it.get("windows") or []:
            m.addAction(w.title(h) or "Window").triggered.connect(lambda _=False, h=h: w.activate(h))
        if it.get("windows"):
            m.addSeparator()
        if it.get("path"):
            m.addAction("Open a new window").triggered.connect(lambda: self.launch(it))
        m.addAction("Unpin from the dock" if it["pinned"] else "Pin to the dock").triggered.connect(
            lambda: self.toggle_pin(it))
        if it.get("windows"):
            label = "Close window" if len(it["windows"]) == 1 else f"Close all {len(it['windows'])} windows"
            m.addAction(label).triggered.connect(lambda: [w.close(h) for h in it["windows"]])
            m.addAction("End task").triggered.connect(lambda: self.end_task(it))
        self.menu_open = True
        try:
            m.exec(at)
        finally:
            self.menu_open = False
            self.left_at = time.monotonic()
            self.kick()

    def end_task(self, it):
        """Force the app to quit, like the taskbar's End task (for apps that are stuck or ignore Close)."""
        pids = {Win32.get().pid(h) for h in it.get("windows") or []} - {0, os.getpid()}
        for pid in pids:
            if not end_process(pid):
                print(f"dock: couldn't end task {pid} (it may be running as administrator)", file=sys.stderr)
        self.tracker and QTimer.singleShot(400, self.tracker.resync)

    def toggle_pin(self, it):
        s = load_settings()
        for x in s["panels"]:
            if x.get("id") == self.item_id:
                pins = list(x.get("dock_pinned") or [])
                if it["pinned"]:
                    pins = [p for p in pins if pin_target(p) != it["key"]]
                elif it.get("path"):
                    pins.append(it["path"])
                x["dock_pinned"] = pins
        save_settings(s)

    # ── extras
    def publish_icons(self):
        """Tell the window effects where each app's icon is, so minimizing pours windows into the right one."""
        if not IS_WINDOWS or time.monotonic() - self.icons_written < 1 or not self.pos:
            return
        self.icons_written = time.monotonic()
        try:
            w = Win32.get()
            l, t, r, b = w.frame(int(self.winId()))
            dpr = self.devicePixelRatioF()
            bar = self.frame_state()["bar"]
            apps = {}
            for it, (cx, s) in zip(self.items, self.pos):
                exe = exe_name(it.get("path") or "")
                if exe and not it["leaving"]:
                    apps[exe] = [l + cx * dpr, t + (bar.bottom() - s / 2 - 10) * dpr, s * dpr / 2]
            DOCK_ICONS_FILE.write_text(json.dumps({"time": time.time(), "apps": apps}), encoding="utf-8")
        except Exception:
            pass

    def set_taskbar_hidden(self, hide):
        """Hide the Windows taskbar completely while the dock runs: auto-hide frees the space it reserves, and
        hiding its windows stops it sliding up over the dock (kept hidden, as Explorer sometimes re-shows it)."""
        if not IS_WINDOWS or hide == self.taskbar_hidden:
            return
        try:
            set_taskbar_autohide(hide)
            hide_taskbar_windows(hide)
            self.taskbar_hidden = hide
            self.bar_watch.start() if hide else self.bar_watch.stop()
        except Exception as e:
            print(f"dock: couldn't change the taskbar ({e})", file=sys.stderr)

    def shutdown(self):
        if self.tracker:
            self.tracker.close()
        if self.taskbar_hidden:
            hide_taskbar_windows(False)
            set_taskbar_autohide(False)
        DOCK_ICONS_FILE.unlink(missing_ok=True)


def taskbar_state():
    w = Win32.get()
    abd = w.APPBARDATA(cbSize=w.ct.sizeof(w.APPBARDATA), hWnd=w.u.FindWindowW("Shell_TrayWnd", None))
    return int(w.sh.SHAppBarMessage(4, w.ct.byref(abd)))                    # ABM_GETSTATE


def set_taskbar_autohide(on):
    """Let the Windows taskbar slide away (the dock replaces it), remembering how it was set; or put it back."""
    w = Win32.get()
    abd = w.APPBARDATA(cbSize=w.ct.sizeof(w.APPBARDATA), hWnd=w.u.FindWindowW("Shell_TrayWnd", None))
    if on:
        if not TASKBAR_STATE_FILE.exists():
            TASKBAR_STATE_FILE.write_text(json.dumps({"state": taskbar_state()}), encoding="utf-8")
        abd.lParam = taskbar_state() | 0x1                                  # ABS_AUTOHIDE
    else:
        try:
            abd.lParam = json.loads(TASKBAR_STATE_FILE.read_text(encoding="utf-8"))["state"]
        except (OSError, ValueError, KeyError):
            return
        TASKBAR_STATE_FILE.unlink(missing_ok=True)
    w.sh.SHAppBarMessage(10, w.ct.byref(abd))                               # ABM_SETSTATE


def end_process(pid):
    """Terminate a process outright (End task). True if it's gone."""
    try:
        import psutil
        proc = psutil.Process(pid)
        proc.kill()
        proc.wait(2)
        return True
    except ImportError:
        try:
            os.kill(pid, signal.SIGTERM)                   # TerminateProcess on Windows
            return True
        except OSError:
            return False
    except Exception:
        return False


def hide_taskbar_windows(hide):
    """Hide or show the Windows taskbar on every monitor (Start still opens with the Windows key)."""
    w = Win32.get()
    for cls in ("Shell_TrayWnd", "Shell_SecondaryTrayWnd"):
        h = None
        while True:
            h = w.u.FindWindowExW(None, h, cls, None)
            if not h:
                break
            if bool(w.u.IsWindowVisible(h)) == hide:
                w.u.ShowWindow(h, 0 if hide else 5)                         # SW_HIDE / SW_SHOW


def restore_taskbar_if_orphaned():
    """Put the taskbar back if a dock that hid it was killed."""
    if not IS_WINDOWS or not TASKBAR_STATE_FILE.exists():
        return
    running = {argv[argv.index("--panel") + 1] for _pid, argv in _process_argvs()
               if "--panel" in argv and argv.index("--panel") + 1 < len(argv)}
    s = load_settings()
    if not any(x.get("kind") == "dock" and x.get("dock_hide_taskbar") and x.get("id") in running
               for x in s.get("panels", [])):
        try:
            hide_taskbar_windows(False)
            set_taskbar_autohide(False)
        except Exception as e:
            print(f"couldn't restore the taskbar: {e}", file=sys.stderr)

class EffectPreview(QWidget):
    """Loops the chosen minimize effect on a pretend window, with the same maths the real effect uses."""

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(220)
        self.effect, self.open_effect, self.pal, self.speed = "lamp", "pop", None, 100
        self.t0 = time.monotonic()
        self.timer = QTimer(self)
        self.timer.setInterval(16)
        self.timer.timeout.connect(self.update)
        self.win_img = None

    def showEvent(self, e):
        self.timer.start()
        super().showEvent(e)

    def hideEvent(self, e):
        self.timer.stop()
        super().hideEvent(e)

    def window_image(self, w, h):
        p = self.pal
        key = (w, h, p["background"], p["accent"])
        if self.win_img is None or self.win_img[0] != key:
            img = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
            img.fill(QColor(p["background"]))
            qp = QPainter(img)
            qp.fillRect(QRectF(0, 0, w, 26), QColor(mix(p["background"], p["accent"], 0.35)))
            qp.setPen(QColor(p["foreground"]))
            qp.setFont(_font(9, True))
            qp.drawText(QRectF(10, 0, w, 26), Qt.AlignVCenter, "An app")
            for i in range(5):
                qp.fillRect(QRectF(14, 40 + i * 22, w * (0.75 - 0.1 * (i % 3)), 10),
                            _alpha(p["ansi"][1 + i % 6], 0.8))
            qp.end()
            self.win_img = (key, img)
        return self.win_img[1]

    def paintEvent(self, e):
        if not self.pal:
            return
        p = self.pal
        qp = QPainter(self)
        qp.setRenderHint(QPainter.Antialiasing)
        qp.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect())
        qp.fillRect(r, QColor(mix(p["background"], "#000000", 0.25)))
        bar = QRectF(r.left(), r.bottom() - 30, r.width(), 30)
        qp.fillRect(bar, _alpha(p["surface"], 0.95))
        for i in range(5):
            qp.setBrush(_alpha(p["ansi"][1 + i], 0.85))
            qp.setPen(Qt.NoPen)
            qp.drawRoundedRect(QRectF(r.center().x() - 70 + i * 30, bar.top() + 6, 18, 18), 5, 5)
        dst = (r.center().x() + 2 - 10, bar.top() + 5, r.center().x() + 2 + 10, bar.top() + 25)
        src = (r.width() * 0.2, 16, r.width() * 0.8, bar.top() - 26)
        img = self.window_image(int(src[2] - src[0]), int(src[3] - src[1]))
        cycle = 2.6 * 100 / max(25, self.speed)
        k = ((time.monotonic() - self.t0) % cycle) / cycle
        # 0-0.3 minimize, 0.3-0.45 gone, 0.45-0.75 restore, 0.75-1 shown
        if self.effect == "off":
            frames = [(None, src, 255)]
        elif k < 0.3:
            frames = fx_frame(self.effect, src, dst, k / 0.3, rows=lamp_rows(src))
        elif k < 0.45:
            frames = []
        elif k < 0.75:
            frames = fx_frame(self.effect, src, dst, 1 - (k - 0.45) / 0.3, rows=lamp_rows(src))
        else:
            frames = [(None, src, 255)]
        for band, rect, op in frames:
            qp.setOpacity(clamp(op / 255))
            b = band_rect(band, img.width(), img.height())
            s = QRectF(QPointF(b[0], b[1]), QPointF(b[2], b[3])) if b else QRectF(img.rect())
            qp.drawImage(QRectF(QPointF(rect[0], rect[1]), QPointF(rect[2], rect[3])), img, s)
        qp.end()


class EffectsTab(QWidget):
    """Windows: KDE-style window effects, the Alt+Tab switcher, and a shortcut to the dock."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.loading = False
        outer = QHBoxLayout(self)
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 10, 0)
        self.master = QCheckBox("Turn on window effects and the Alt+Tab switcher")
        self.master.setStyleSheet("font-weight: bold;")
        self.master.toggled.connect(lambda on: self.set("enabled", on))
        lv.addWidget(self.master)
        self.status = QLabel()
        lv.addWidget(self.status)

        gb = QGroupBox("Windows opening, minimizing and restoring")
        f = QFormLayout(gb)
        self.inputs = {}
        for key, label, opts in (("minimize", "Minimizing", FX_MINIMIZE), ("open", "Opening apps", FX_OPEN)):
            box = QComboBox()
            for data, text in opts:
                box.addItem(text, data)
            box.currentIndexChanged.connect(lambda i, k=key, b=box: self.set(k, b.itemData(i)))
            f.addRow(label, box)
            self.inputs[key] = box
        cb = QCheckBox("Play it backwards when restoring a window")
        cb.toggled.connect(lambda on: self.set("restore", on))
        f.addRow("", cb)
        self.inputs["restore"] = cb
        sp = spin(25, 300, " %")
        sp.valueChanged.connect(lambda v: self.set("speed", v))
        f.addRow("Speed", sp)
        self.inputs["speed"] = sp
        f.addRow(hint_label("Windows' own minimize and opening animations are switched off while these run, and "
                            "switched back on when you turn them off. Games and apps running as administrator "
                            "are left alone."))
        lv.addWidget(gb)

        gb = QGroupBox("Alt+Tab")
        f = QFormLayout(gb)
        cb = QCheckBox("Use WetPaint's switcher for Alt+Tab")
        cb.toggled.connect(lambda on: self.set("alttab", on))
        f.addRow("", cb)
        self.inputs["alttab"] = cb
        box = QComboBox()
        for data, text in ALTTAB_STYLES:
            box.addItem(text, data)
        box.currentIndexChanged.connect(lambda i, b=box: self.set("alttab_style", b.itemData(i)))
        f.addRow("Show", box)
        self.inputs["alttab_style"] = box
        cb = QCheckBox("Dim the screen behind it")
        cb.toggled.connect(lambda on: self.set("alttab_dim", on))
        f.addRow("", cb)
        self.inputs["alttab_dim"] = cb
        f.addRow(hint_label("Hold Alt and press Tab (Shift+Tab goes back), or use the arrow keys or the mouse. "
                            "Let go of Alt or press Enter to switch, Esc to cancel, Delete to close the selected "
                            "window. Ctrl+Alt+Tab and Win+Tab stay Windows' own."))
        lv.addWidget(gb)

        gb = QGroupBox("Taskbar")
        v = QVBoxLayout(gb)
        v.addWidget(hint_label("The dock is an animated taskbar in your colors: apps pop in as they open and shrink "
                               "away as they close, icons magnify under the mouse, and the active app's marker "
                               "glides along. It can hide the Windows taskbar while it runs."))
        b = QPushButton("Add a dock")
        b.clicked.connect(self.add_dock)
        v.addWidget(b, 0, Qt.AlignLeft)
        lv.addWidget(gb)
        lv.addStretch()
        outer.addWidget(left, 1)

        right = QWidget()
        rv = QVBoxLayout(right)
        rv.addWidget(QLabel("Preview"))
        self.preview = EffectPreview()
        rv.addWidget(self.preview, 1)
        rv.addWidget(hint_label("The real effect uses a live picture of the window itself, drawn by Windows' "
                                "compositor on the graphics card."))
        outer.addWidget(right, 1)
        self.status_timer = QTimer(self)
        self.status_timer.setInterval(2000)
        self.status_timer.timeout.connect(self.refresh_status)
        self.status_timer.start()

    @property
    def conf(self):
        return self.win.settings.setdefault("fx", dict(FX_DEFAULTS))

    def refresh(self):
        self.loading = True
        c = dict(FX_DEFAULTS, **self.conf)
        self.master.setChecked(bool(c["enabled"]))
        for key, w in self.inputs.items():
            if isinstance(w, QComboBox):
                w.setCurrentIndex(max(0, w.findData(c[key])))
            elif isinstance(w, QSpinBox):
                w.setValue(int(c[key]))
            else:
                w.setChecked(bool(c[key]))
        self.loading = False
        self.sync_enabled()
        self.update_preview()
        self.refresh_status()

    def sync_enabled(self):
        on = bool(self.conf.get("enabled"))
        for w in self.inputs.values():
            w.setEnabled(on)
        self.inputs["alttab_style"].setEnabled(on and self.conf.get("alttab", True))
        self.inputs["alttab_dim"].setEnabled(on and self.conf.get("alttab", True))

    def update_preview(self):
        c = dict(FX_DEFAULTS, **self.conf)
        self.preview.effect, self.preview.speed, self.preview.pal = c["minimize"], c["speed"], self.win.pal
        self.preview.win_img = None

    def set_palette(self, p):
        self.preview.pal = p
        self.preview.win_img = None

    def set(self, key, val):
        if self.loading:
            return
        self.conf[key] = val
        self.win.save_now()
        update_autostart(self.win.settings)
        self.sync_enabled()
        self.update_preview()
        if key == "enabled":
            sync_fx(self.win.settings)
        self.refresh_status()

    def refresh_status(self):
        if not self.isVisible():
            return
        if not self.conf.get("enabled"):
            self.status.setText("Off - Windows' own animations and Alt+Tab are in use.")
        elif fx_running():
            self.status.setText("● Running")
        else:
            self.status.setText("Starting…")

    def add_dock(self):
        s = self.win.settings
        dock = next((x for x in s.get("panels", []) if x.get("kind") == "dock"), None)
        if dock is None:
            dock = panel_template("dock")
            s.setdefault("panels", []).append(dock)
            self.win.save_now()
        start_panel(dock)
        update_autostart(s)
        self.win.panels_tab.refresh()
        self.win.tabs.setCurrentWidget(self.win.panels_tab)
        rows = [i for i, x in enumerate(s["panels"]) if x["id"] == dock["id"]]
        if rows:
            self.win.panels_tab.plist.setCurrentRow(rows[0])

# ════════════════════════════════════════════════════════════════════
#  Self-test (used by CI on Windows, and handy for bug reports)
# ════════════════════════════════════════════════════════════════════

def run_selftest(report_path=None):
    """Exercise everything that doesn't need a person watching: the bundled libraries, settings, stats,
    every panel and visualizer style drawn off-screen, the theme writers and the audio and media back ends.
    Writes a JSON report; returns 0 when every required check passed."""
    from PySide6.QtGui import QImage
    app = QApplication.instance() or QApplication(sys.argv[:1])
    checks = []

    def check(name, fn, required=True):
        try:
            detail = fn()
            checks.append({"name": name, "ok": True, "required": required, "detail": repr(detail)[:300]})
        except BaseException as e:      # noqa: BLE001 - a self-test reports everything
            checks.append({"name": name, "ok": False, "required": required,
                           "detail": f"{type(e).__name__}: {e}"[:600]})

    def imports():
        mods = ["PySide6.QtWidgets", "psutil"] if IS_WINDOWS else ["PySide6.QtWidgets"]
        if IS_WINDOWS:
            mods += ["numpy", "pyaudiowpatch", "winrt.windows.media.control", "winrt.windows.foundation",
                     "winrt.windows.storage.streams", "comtypes", "pycaw.pycaw"]
        import importlib
        return [importlib.import_module(m).__name__ for m in mods]

    def settings():
        s = load_settings()
        assert valid_palette(s["palette"])
        save_settings(s)
        return sorted(k for k, on in s["targets"].items() if on)

    def stats():
        _, state = collect_stats()
        time.sleep(0.3)
        st, _ = collect_stats(state)
        assert 0 <= st["cpu"][0] <= 1 and 0 <= st["ram"][0] <= 1
        return {k: (v[1] if isinstance(v, tuple) else v) for k, v in st.items() if k != "cores"}

    def paint_all():
        pal = PRESETS["Dracula"]
        state = {"t": 1.0, "now": time.time(), "appear": 1.0, "glow": 0.3, "drives": SAMPLE_DRIVES,
                 "weather": SAMPLE_WEATHER}
        for kind, _ in PANEL_KINDS:
            panel = panel_template(kind)
            n = len(SAMPLE_DRIVES) if kind == "drives" else 0
            _, full = panel_layout(panel, n)
            img = QImage(int(full.width()) + 40, int(full.height()) + 40, QImage.Format_ARGB32)
            img.fill(0)
            qp = QPainter(img)
            paint_panel(qp, QPointF(20, 20), panel, pal, state)
            qp.end()
        for style, _ in VIS_STYLES:
            v = dict(vis_template(), style=style, peaks=True, glow=True)
            vals = fake_spectrum(vis_bar_count(v), 1.0, v["stereo"])
            img = QImage(400, 300, QImage.Format_ARGB32)
            img.fill(0)
            qp = QPainter(img)
            paint_visualizer(qp, QRectF(0, 0, 400, 300), vals, v, pal, update_peaks([], vals, 0), 1.0,
                             ParticleSim())
            qp.end()
        return f"{len(PANEL_KINDS)} panels, {len(VIS_STYLES)} visualizer styles"

    def writers():
        p = PRESETS["Nord"]
        out = [len(json.dumps(wt_scheme(p))), len(rainmeter_vars(p)), len(win_accent_values(p, {}))]
        json.loads(strip_jsonc('{"a": [1, 2,], // note\n "b": "x//y", /* c */}'))
        return out

    def spectrum():
        import numpy as np
        sp = Spectrum(32, 48000, stereo=True)
        t = np.arange(sp.n_fft) / 48000
        x = np.sin(2 * np.pi * 1000 * t).astype(np.float32)[:, None]
        vals = sp.process(np.hstack([x, x]))
        assert len(vals) == 32 and max(vals) > 0
        return round(max(vals), 3)

    def loopback_device():
        import pyaudiowpatch as pyaudio
        pa = pyaudio.PyAudio()
        try:
            dev = pa.get_default_wasapi_loopback()
            return dev["name"], int(dev["defaultSampleRate"])
        finally:
            pa.terminate()

    def media_session():
        import asyncio
        from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as Manager
        loop = asyncio.new_event_loop()
        try:
            mgr = loop.run_until_complete(Manager.request_async())
            sess = mgr.get_current_session()
            return "no media playing" if sess is None else sess.source_app_user_model_id
        finally:
            loop.close()

    def processes():
        return {"self": self_command("--panel", "x"), "running": len(_process_argvs())}

    def symbols():
        for stream in (sys.stdout, sys.stderr):
            print("✓ ✗ → ♪ — WetPaint", file=stream, flush=True)
        return sys.stdout.encoding
    check("log output handles ✓ ✗ → ♪", symbols)
    check("bundled libraries import", imports)
    check("settings load and save", settings)
    check("system stats", stats)
    check("drives", lambda: [d["mount"] for d in drives_info()])
    check("GPU reading", _gpu_reading, required=False)
    check("panels and visualizers paint", paint_all)
    check("theme file writers", writers)
    check("process lookup", processes)

    def image_formats():
        from PySide6.QtGui import QImageReader
        have = {bytes(f).decode() for f in QImageReader.supportedImageFormats()}
        missing = {"gif", "jpeg", "png", "webp"} - have
        if missing:
            raise RuntimeError(f"can't read {sorted(missing)}")
        return sorted(have)
    check("image formats for wallpapers and album art", image_formats)
    def wpe_install():
        path = find_wpe_config(load_settings())
        if not path:
            raise RuntimeError("not found")
        return {"config": str(path), "selected": wpe_selected(path)}
    check("Wallpaper Engine install", wpe_install, required=False)
    if IS_WINDOWS:
        def app_audio():
            out = subprocess.run(self_command("--probe-audio") if IS_FROZEN else
                                 [sys.executable, str(SCRIPT), "--probe-audio"],
                                 capture_output=True, text=True, timeout=30, **NOWINDOW)
            lines = [ln for ln in out.stdout.splitlines() if ln.startswith("{")]
            if not lines:
                raise RuntimeError(f"probe crashed (exit {out.returncode}): {out.stderr[-300:]}")
            res = json.loads(lines[-1])
            if not res["ok"]:
                raise RuntimeError(res["detail"])
            return res["detail"]
        check("record one app's audio (process loopback)", app_audio, required=False)
        check("apps playing sound (pycaw)", audio_apps_playing, required=False)

    def lyrics_service():
        res = fetch_lyrics("Bohemian Rhapsody", "Queen", "A Night at the Opera", 355)
        if res["state"] not in ("synced", "plain"):
            raise RuntimeError(f"no lyrics ({res['state']})")
        return {"state": res["state"], "lines": len(res["lines"])}      # counts only, never the words
    check("lyrics service (LRCLIB)", lyrics_service, required=False)
    check("media source available", lambda: media_available() or (_ for _ in ()).throw(RuntimeError("no")),
          required=IS_WINDOWS)
    check("audio capture available", lambda: audio_available() or (_ for _ in ()).throw(RuntimeError("no")),
          required=IS_WINDOWS)
    if IS_WINDOWS or importlib_ok("numpy"):
        check("spectrum analyzer", spectrum, required=IS_WINDOWS)
    if IS_WINDOWS:
        check("Windows Terminal found", find_windows_terminal, required=False)
        check("audio output device (WASAPI loopback)", loopback_device, required=False)
        check("Windows media controls", media_session, required=False)
        check("accent color registry read", lambda: win_reg_get(WIN_DWM, "AccentColor"), required=False)
    if os.environ.get("THEMEFORGE_SELFTEST_PROCESSES"):        # CI only: really start a panel and a visualizer
        def child_processes():
            s = load_settings()
            panel, vis = panel_template("clock"), vis_template("bottom")
            s["panels"].append(panel)
            s["visualizers"].append(vis)
            save_settings(s)
            try:
                start_panel(panel)
                start_visualizer(vis)
                found = {}
                for _ in range(60):
                    found = {"panel": panel_pids(panel["id"]), "visualizer": vis_pids(vis["id"])}
                    if all(found.values()):
                        break
                    time.sleep(0.5)
                time.sleep(3)                            # still alive a few seconds later?
                alive = {"panel": panel_pids(panel["id"]), "visualizer": vis_pids(vis["id"])}
                logs = {k: (d / f"{i}.log").read_text(encoding="utf-8", errors="replace")[-400:] if (d / f"{i}.log").exists() else ""
                        for k, d, i in (("panel", PANELS_DIR, panel["id"]), ("visualizer", VIS_DIR, vis["id"]))}
                if not all(alive.values()):
                    raise RuntimeError(f"not running: {alive}; logs: {logs}")
                if "desktop layer:" in logs["panel"] + logs["visualizer"]:
                    raise RuntimeError(f"desktop layer error; logs: {logs}")
                return {"pids": alive, "logs": logs}
            finally:
                stop_panel(panel["id"])
                stop_visualizer(vis["id"])
                s = load_settings()
                s["panels"] = [x for x in s["panels"] if x["id"] != panel["id"]]
                s["visualizers"] = [x for x in s["visualizers"] if x["id"] != vis["id"]]
                save_settings(s)
        check("panel and visualizer processes start", child_processes)
        if IS_WINDOWS:
            def pump(sec):
                end = time.monotonic() + sec
                while time.monotonic() < end:
                    app.processEvents()
                    time.sleep(0.01)

            def helper(*titles):
                """Real windows owned by another process (our own hooks deliberately ignore WetPaint's)."""
                cmd = self_command("--test-windows", *titles) if IS_FROZEN else \
                    [sys.executable, str(SCRIPT), "--test-windows", *titles]
                proc = subprocess.Popen(cmd, **NOWINDOW)
                w = Win32.get()
                found = {}
                for _ in range(100):
                    found = {w.title(h): h for h in w.switchable_windows() if w.title(h) in titles}
                    if len(found) == len(titles):
                        break
                    pump(0.1)
                if len(found) != len(titles):
                    proc.kill()
                    raise RuntimeError(f"test windows didn't appear: {sorted(found)}")
                return proc, found

            def window_effects():
                w = Win32.get()
                fx = WindowFx(dict(FX_DEFAULTS, enabled=True, minimize="lamp", open="pop", restore=True))
                proc = None
                try:
                    proc, found = helper("TF effects A", "TF effects B")
                    pump(0.8)
                    ha = found["TF effects A"]
                    opened = fx.counts["open"]
                    w.minimize(ha)
                    pump(0.9)
                    minimized = fx.counts["minimize"]
                    iconic = bool(w.u.IsIconic(ha))
                    waiting = ha in fx.prehidden and bool(w.ex_style(ha) & 0x00080000)
                    snap = fx.snapshots.get(ha)
                    w.u.ShowWindow(ha, 9)
                    pump(0.9)
                    restored = fx.counts["restore"]
                    left_hidden = [h for h in found.values() if w.ex_style(h) & 0x00080000]
                    res = {"open": opened, "minimize": minimized, "restore": restored, "iconic": iconic,
                           "drawn": dict(fx.stats), "snapshot": snap.size().toTuple() if snap else None,
                           "hidden_while_minimized": waiting, "still_animating": len(fx.anims),
                           "left_hidden": left_hidden, "native_animation_was": fx.native_anim}
                    if opened < 2 or minimized < 1 or restored < 1 or not iconic or fx.anims or left_hidden \
                            or fx.hidden or fx.stats["painted"] < 2 or fx.stats["from_snapshot"] < 1 or not waiting:
                        raise RuntimeError(res)
                    return res
                finally:
                    fx.shutdown()
                    if proc:
                        proc.kill()

            def alt_tab():
                w = Win32.get()
                sw = AltTabSwitcher(dict(FX_DEFAULTS, enabled=True), PRESETS["Catppuccin Mocha"])
                proc = None
                try:
                    proc, found = helper("TF switch A", "TF switch B")
                    w.activate(found["TF switch A"])
                    pump(0.4)
                    kb = w.u.keybd_event
                    kb(VK_MENU, 0, 0, 0)
                    pump(0.05)
                    kb(VK_TAB, 0, 0, 0)
                    kb(VK_TAB, 0, 2, 0)
                    pump(0.35)
                    shown, titles = sw.isVisible(), [it["title"] for it in sw.items]
                    expected = sw.items[sw.sel]["hwnd"] if sw.items else None
                    kb(VK_MENU, 0, 2, 0)
                    pump(0.5)
                    fg = w.u.GetForegroundWindow()
                    res = {"shown": shown, "items": titles[:6], "switched_to": w.title(fg),
                           "hook_alive": sw.hook.thread.is_alive()}
                    if not shown or fg != expected or fg != found.get("TF switch B"):
                        raise RuntimeError(res)
                    w.activate(found["TF switch B"])                  # a quick tap switches without showing it
                    pump(0.3)
                    kb(VK_MENU, 0, 0, 0)
                    kb(VK_TAB, 0, 0, 0)
                    kb(VK_TAB, 0, 2, 0)
                    kb(VK_MENU, 0, 2, 0)
                    pump(0.5)
                    res["quick_tap_to"] = w.title(w.u.GetForegroundWindow())
                    if w.u.GetForegroundWindow() != found["TF switch A"]:
                        raise RuntimeError(res)
                    shots = WindowShots.get()                       # pictures for the 3D styles
                    shots.request(list(found.values()))
                    end = time.monotonic() + 3
                    while time.monotonic() < end and not all(shots.get_shot(h) for h in found.values()):
                        pump(0.1)
                    pics = {t: (shots.get_shot(h).size().toTuple() if shots.get_shot(h) else None)
                            for t, h in found.items()}
                    res["3d_pictures"] = pics
                    if not all(pics.values()):
                        raise RuntimeError(res)
                    sw.conf["alttab_style"] = "coverflow"
                    w.activate(found["TF switch A"])
                    pump(0.3)
                    kb(VK_MENU, 0, 0, 0)
                    kb(VK_TAB, 0, 0, 0)
                    kb(VK_TAB, 0, 2, 0)
                    pump(0.5)
                    res["3d_cards"] = len(sw.polys)
                    kb(VK_MENU, 0, 2, 0)
                    pump(0.4)
                    if res["3d_cards"] < 2 or w.u.GetForegroundWindow() != found["TF switch B"]:
                        raise RuntimeError(res)
                    return res
                finally:
                    sw.shutdown()
                    if proc:
                        proc.kill()

            def dock():
                s = load_settings()
                panel = dict(panel_template("dock"), dock_hide_taskbar=False)
                s["panels"].append(panel)
                save_settings(s)
                d, proc = None, None
                try:
                    d = DockWindow(panel["id"])
                    d.show()
                    pump(0.5)
                    before = len(d.items)
                    proc, found = helper("TF dock A", "TF dock B")
                    pump(0.8)
                    mine = [it for it in d.items if set(found.values()) & set(it.get("windows") or [])]
                    grouped = len(mine) == 1 and len(mine[0]["windows"]) == 2
                    proc.kill()
                    proc.wait(5)
                    pump(1.2)
                    gone = not any(set(found.values()) & set(it.get("windows") or []) for it in d.items)
                    state_before = taskbar_state()
                    set_taskbar_autohide(True)
                    hidden = bool(taskbar_state() & 1)
                    set_taskbar_autohide(False)
                    res = {"items_before": before, "grouped_two_windows": grouped, "closed_app_left": gone,
                           "taskbar_autohide_works": hidden, "taskbar_restored": taskbar_state() == state_before}
                    if not (grouped and gone and res["taskbar_restored"]):
                        raise RuntimeError(res)
                    return res
                finally:
                    if d:
                        d.shutdown()
                        d.close()
                    if proc and proc.poll() is None:
                        proc.kill()
                    s = load_settings()
                    s["panels"] = [x for x in s["panels"] if x["id"] != panel["id"]]
                    save_settings(s)
            check("window effects play and tidy up (real windows)", window_effects)
            check("Alt+Tab switcher switches windows", alt_tab)
            check("dock follows windows opening and closing", dock)

        def show_desktop():
            """Press Win+D twice and watch a desktop window get lifted and dropped back."""
            import ctypes
            w = DesktopWindow("selftest", click_through=True)
            w.resize(120, 120)
            w.show()

            def wait(sec):
                end = time.monotonic() + sec
                while time.monotonic() < end:
                    app.processEvents()
                    time.sleep(0.02)

            def win_d():
                kb = ctypes.windll.user32.keybd_event
                kb(0x5B, 0, 0, 0)
                kb(0x44, 0, 0, 0)
                kb(0x44, 0, 2, 0)
                kb(0x5B, 0, 2, 0)
            wait(1)
            if not getattr(w, "zorder", None):
                raise RuntimeError("desktop layer handling didn't start")
            fg0 = w.zorder.class_name(w.zorder.foreground())
            win_d()
            wait(2)
            fg1 = w.zorder.class_name(w.zorder.foreground())
            lifted = w.raised
            win_d()
            wait(2)
            dropped = not w.raised
            w.close()
            result = {"foreground before": fg0, "after Win+D": fg1, "lifted": lifted, "dropped after": dropped}
            if not (lifted and dropped):
                raise RuntimeError(result)
            return result
        if IS_WINDOWS:
            check("Win+D keeps panels visible", show_desktop, required=False)
    failed = [c["name"] for c in checks if c["required"] and not c["ok"]]
    report = {"version": VERSION, "platform": sys.platform, "frozen": IS_FROZEN, "python": sys.version.split()[0],
              "qt_platform": app.platformName(), "checks": checks, "failed": failed}
    text = json.dumps(report, indent=2)
    if report_path:
        Path(report_path).write_text(text, encoding="utf-8")
    else:
        print(text)
    return 1 if failed else 0


def importlib_ok(name):
    import importlib.util
    return importlib.util.find_spec(name) is not None


def fix_stdio():
    """Make print() safe everywhere. A windowed Windows build has no console at all, and a background process
    whose output goes to a log file gets the ANSI code page there, which can't encode ✓, ✗, → or ♪."""
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name)
        if stream is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))
        elif (getattr(stream, "encoding", "") or "").lower().replace("-", "") != "utf8" \
                and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="backslashreplace")
            except (ValueError, OSError):
                pass


def main():
    args = sys.argv[1:]
    fix_stdio()
    if "--version" in args:
        print(f"WetPaint {VERSION}")
        return
    if "--probe-audio" in args:                # run by --selftest in its own process: COM mistakes can't crash it
        try:
            print(json.dumps({"ok": True, "detail": probe_process_loopback()}))
        except Exception as e:
            print(json.dumps({"ok": False, "detail": f"{type(e).__name__}: {e}"}))
        return
    if "--selftest" in args:
        i = args.index("--selftest")
        sys.exit(run_selftest(args[i + 1] if i + 1 < len(args) else None))
    for flag, cls in (("--visualizer", VisualizerWindow), ("--panel", PanelWindow)):
        if flag in args:
            i = args.index(flag)
            if i + 1 < len(args):
                if flag == "--panel" and any(x.get("id") == args[i + 1] and x.get("kind") == "dock"
                                             for x in load_settings().get("panels", [])):
                    cls = DockWindow
                run_desktop_window(cls, args[i + 1], flag)
            return
    if "--service" in args:
        run_service()
        return
    if "--fx" in args:
        run_fx()
        return
    if "--test-windows" in args:               # plain windows in their own process, for --selftest
        i = args.index("--test-windows")
        app = QApplication(sys.argv[:1])
        wins = []
        for k, title in enumerate(args[i + 1:]):
            wdg = QWidget()
            wdg.setWindowTitle(title)
            pal = wdg.palette()
            pal.setColor(wdg.backgroundRole(), QColor(("#ff00ff", "#00c0ff", "#ffaa00")[k % 3]))
            wdg.setPalette(pal)
            wdg.setAutoFillBackground(True)
            wdg.setGeometry(120 + k * 360, 140, 320, 240)
            wdg.show()
            wins.append(wdg)
        app.exec()
        return
    if "--fix-windows" in args:
        print("KWin rule added - WetPaint windows are now hidden from the taskbar." if ensure_kwin_rule()
              else "The KWin rule is already in place (or this isn't a KDE Plasma session).")
        return
    if "--list-profiles" in args:
        s = load_settings()
        for x in s["profiles"]:
            print(("* " if x["name"] == s.get("current_profile") else "  ") + x["name"])
        return
    if "--profile" in args or "--next-profile" in args:
        s = load_settings()
        if "--next-profile" in args:
            name = next_profile_name(s)
        else:
            i = args.index("--profile")
            name = " ".join(args[i + 1:]).strip()
        if not name:
            print("No profiles saved yet - save one on WetPaint's Profiles tab.", file=sys.stderr)
            notify("WetPaint", "You haven't saved any profiles yet.")
            sys.exit(1)
        try:
            switch_profile(s, name, print)
            notify(f"Profile: {name}")
        except ValueError as e:
            print(e, file=sys.stderr)
            sys.exit(1)
        return
    if "--update" in args:
        try:
            rel = check_for_update()
            if not rel:
                print(f"WetPaint {VERSION} is the latest version.")
                return
            print(f"Updating {VERSION} → {rel['version']}…")
            version = install_update(rel)
            if rel.get("installer"):
                run_windows_installer(rel["installer"], load_settings())
                print(f"Installing WetPaint {version}…")
                return
            print(f"Installed WetPaint {version}. Restart WetPaint to use it.")
        except Exception as e:
            print(f"Update failed: {e}", file=sys.stderr)
            sys.exit(1)
        return
    if "--restore" in args:
        s = load_settings()
        restore_originals(s, print)
        save_settings(s)
        return
    if "--apply" in args:
        s = load_settings()
        n = apply_all(s, print)
        save_settings(s)
        print(f"Applied to {n} target(s).")
        return
    if "--start-widgets" in args:
        s = load_settings()
        if "--now" not in args:
            time.sleep(4)   # give Plasma a moment after login
        start_autostart(s)
        return
    app = QApplication(sys.argv)
    app.setApplicationName("ThemeForge")
    app.setDesktopFileName("themeforge")
    if IS_WINDOWS:
        resume_after_update()
        recover_fx_hidden()                    # tidy up after an effects process or dock that was killed
        restore_taskbar_if_orphaned()
    refresh_desktop_entry()
    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
