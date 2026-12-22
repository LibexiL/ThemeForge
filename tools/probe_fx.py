"""Experiment on a real Windows desktop: which window tricks work? Prints one JSON line per finding."""
import json
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import themeforge as tf  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

app = QApplication(sys.argv[:1])
w = tf.Win32.get()
results = {}


def note(key, val):
    results[key] = val
    print(json.dumps({key: val}, default=str), flush=True)


def pump(sec):
    end = time.monotonic() + sec
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)


def pixel(x, y):
    img = QGuiApplication.primaryScreen().grabWindow(0, x, y, 1, 1).toImage()
    return img.pixelColor(0, 0).name()


class Solid(QWidget):
    def __init__(self, color, title, geo):
        super().__init__()
        self.setWindowTitle(title)
        self.setStyleSheet(f"background: {color};")
        self.setAutoFillBackground(True)
        p = self.palette()
        p.setColor(self.backgroundRole(), QColor(color))
        self.setPalette(p)
        self.setGeometry(*geo)


def overlay(geo, translucent=True):
    o = QWidget()
    o.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint | Qt.WindowTransparentForInput)
    if translucent:
        o.setAttribute(Qt.WA_TranslucentBackground)
    o.setGeometry(*geo)
    o.show()
    return o


def step(name, fn):
    try:
        fn()
    except Exception:
        note(name + ".error", traceback.format_exc()[-600:])


dpr = QGuiApplication.primaryScreen().devicePixelRatio()
note("dpr", dpr)
note("screen", QGuiApplication.primaryScreen().geometry().getRect())
src = Solid("#ff00ff", "TF probe source", (100, 100, 320, 240))
src.show()
pump(0.8)
sh = int(src.winId())
note("grab.source_center", pixel(260, 220))
note("switchable.source", w.is_switchable(sh))
note("frame.source", w.frame(sh))
note("anim.before", w.min_animation())


def thumbs():
    for translucent in (True, False):
        o = overlay((500, 100, 320, 240), translucent)
        pump(0.3)
        t = tf.Thumbnail(int(o.winId()), sh)
        note(f"thumb.size.{translucent}", t.size)
        t.update((0, 0, int(320 * dpr), int(240 * dpr)), 255)
        pump(0.6)
        note(f"thumb.pixel.translucent={translucent}", pixel(660, 220))
        t.update((0, 0, int(320 * dpr), int(240 * dpr)), 128)
        pump(0.4)
        note(f"thumb.pixel.half.translucent={translucent}", pixel(660, 220))
        t.close()
        o.close()
        pump(0.2)


step("thumbs", thumbs)


def alpha_hidden():
    o = overlay((500, 100, 320, 240), True)
    pump(0.3)
    t = tf.Thumbnail(int(o.winId()), sh)
    t.update((0, 0, int(320 * dpr), int(240 * dpr)), 255)
    old = w.set_alpha(sh, 0)
    note("alpha.old", old)
    pump(0.6)
    note("alpha.source_center_hidden", pixel(260, 220))
    note("alpha.thumb_of_hidden", pixel(660, 220))
    w.restore_alpha(sh, old)
    pump(0.4)
    note("alpha.source_center_restored", pixel(260, 220))
    note("alpha.exstyle_after", hex(w.ex_style(sh)))
    t.close()
    o.close()


step("alpha", alpha_hidden)


def minimize():
    seen = []
    ev = tf.WinEvents(lambda e, h: seen.append((hex(e), h == sh)), [(0x16, 0x17)])
    o = overlay((500, 100, 320, 240), True)
    pump(0.3)
    t = tf.Thumbnail(int(o.winId()), sh)
    t.update((0, 0, int(320 * dpr), int(240 * dpr)), 255)
    w.set_min_animation(False)
    note("anim.after_off", w.min_animation())
    w.minimize(sh)
    pump(0.8)
    note("min.events", seen)
    note("min.iconic", bool(w.u.IsIconic(sh)))
    note("min.thumb_of_minimized", pixel(660, 220))
    note("min.placement_frame", w.frame(sh))
    w.u.ShowWindow(sh, 9)
    pump(0.8)
    note("min.events_after_restore", seen)
    t.close()
    o.close()
    ev.close()
    w.set_min_animation(True)
    note("anim.restored", w.min_animation())


step("minimize", minimize)


def alt_tab():
    a = Solid("#00ff00", "TF probe A", (100, 400, 300, 200))
    b = Solid("#0000ff", "TF probe B", (450, 400, 300, 200))
    a.show()
    b.show()
    pump(0.6)
    ha, hb = int(a.winId()), int(b.winId())
    note("alttab.activate_a", w.activate(ha))
    pump(0.3)
    order = [w.title(h) for h in w.switchable_windows()]
    note("alttab.list", order[:8])
    keys = []

    def handler(vk, down, flags):
        keys.append((vk, down, flags & 0x20 != 0, flags & 0x10 != 0))
        if vk == tf.VK_TAB and (flags & 0x20):
            return True
        return False
    hook = tf.KeyboardHook(handler)
    pump(0.2)
    kb = w.u.keybd_event
    kb(tf.VK_MENU, 0, 0, 0)
    pump(0.05)
    kb(tf.VK_TAB, 0, 0, 0)
    pump(0.05)
    kb(tf.VK_TAB, 0, 2, 0)
    pump(0.05)
    w.mask_alt()
    kb(tf.VK_MENU, 0, 2, 0)
    pump(0.4)
    note("alttab.keys", keys)
    note("alttab.fg_after_keys_is_a", w.u.GetForegroundWindow() == ha)
    note("alttab.fg_title", w.title(w.u.GetForegroundWindow()))
    note("alttab.activate_b", w.activate(hb))
    pump(0.3)
    note("alttab.fg_is_b", w.u.GetForegroundWindow() == hb)
    hook.stop()
    for x in (a, b):
        x.close()


step("alttab", alt_tab)


def icons():
    img = w.icon_image(sh)
    note("icon.size", None if img is None else (img.width(), img.height()))
    note("taskbars", w.taskbar_rects())
    note("monitor", w.monitor_rects(point=(10, 10)))


step("icons", icons)
src.close()
Path("probe.json").write_text(json.dumps(results, default=str, indent=1))
