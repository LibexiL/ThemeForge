"""Tests for 3.0: window effects, the Alt+Tab switcher and the dock - geometry, state machines and the effects engine
driven by a fake Windows API. The real thing runs in the Windows CI self-test."""
import json
import sys
import time
import types

import pytest
from conftest import destroy_window
from PySide6.QtCore import QPointF, QRectF


# ── geometry ───────────────────────────────────────────────────────

def test_lamp_starts_as_the_window_and_ends_in_the_icon(tf):
    src, dst = (100, 100, 900, 700), (480, 1030, 520, 1070)
    n = tf.lamp_n(src)
    assert 24 <= n <= 72
    strips, vertical = tf.lamp_strips(src, dst, 0.0, n)
    assert vertical and len(strips) == n
    assert strips[0][0] == ("y", 0.0, 1 / n) and strips[-1][0][2] == 1.0
    assert all(abs(r[0] - 100) < 0.01 and abs(r[2] - 900) < 0.01 for _, r in strips)   # untouched at the start
    assert abs(strips[0][1][1] - 100) < 0.01 and abs(strips[-1][1][3] - 700.5) < 0.6
    end, _ = tf.lamp_strips(src, dst, 1.0, n)
    assert all(479.9 <= r[0] and r[2] <= 520.1 and 1029.9 <= r[1] and r[3] <= 1070.6 for _, r in end)
    mid, _ = tf.lamp_strips(src, dst, 0.4, n)
    widths = [r[2] - r[0] for _, r in mid]
    assert widths[-1] < widths[0]                       # the bottom narrows first (it leads into the taskbar)


def test_lamp_sideways_for_a_left_taskbar(tf):
    strips, vertical = tf.lamp_strips((300, 100, 900, 600), (4, 300, 44, 340), 0.5, 30)
    assert not vertical and strips[0][0][0] == "x"
    assert strips[0][1][3] - strips[0][1][1] < strips[-1][1][3] - strips[-1][1][1]       # left side narrowed
    assert tf.band_rect(("x", 0.25, 0.5), 400, 200) == (100.0, 0, 200.0, 200)
    assert tf.band_rect(None, 1, 1) is None


@pytest.mark.parametrize("effect", ["lamp", "scale", "glide", "fade"])
def test_every_effect_frame_is_sane(tf, effect):
    src, dst = (0, 0, 800, 600), (380, 1040, 420, 1080)
    for p in (0.0, 0.25, 0.5, 0.75, 1.0):
        for opening in (False, True):
            if opening and effect in ("lamp", "scale"):
                continue
            for band, rect, op in tf.fx_frame(effect if not opening else "pop", src, dst, p, opening):
                assert rect[2] >= rect[0] and rect[3] >= rect[1] and 0 <= op <= 255
    first = tf.fx_frame(effect, src, dst, 0.0)
    assert all(op == 255 for _, _, op in first)
    assert all(op <= 1 for _, _, op in tf.fx_frame(effect, src, dst, 1.0)) or effect == "scale"


def test_covered_by(tf):
    assert tf.covered_by((10, 10, 50, 50), (0, 0, 100, 100))
    assert not tf.covered_by((10, 10, 150, 50), (0, 0, 100, 100))


# ── a fake Windows ─────────────────────────────────────────────────

class FakeU:
    def __init__(self, win):
        self.win = win

    def IsIconic(self, h):
        return self.win.windows.get(h, {}).get("iconic", False)

    def IsWindow(self, h):
        return h in self.win.windows

    def GetForegroundWindow(self):
        return self.win.fg

    def GetAncestor(self, h, flag):
        return h

    def GetAsyncKeyState(self, vk):
        return 0x8000 if vk in self.win.held else 0

    def ShowWindow(self, h, cmd):
        self.win.windows[h]["iconic"] = cmd == 6

    def GetSystemMetrics(self, i):
        return {76: 0, 77: 0, 78: 1920, 79: 1080}[i]

    def IsZoomed(self, h):
        return False

    def SetWindowPos(self, *a):
        return True


class FakeDwm:
    def __init__(self):
        self.flushes = 0

    def DwmFlush(self):
        self.flushes += 1


class FakeWin32:
    def __init__(self):
        self.windows = {}
        self.fg = None
        self.held = set()
        self.u = FakeU(self)
        self.d = FakeDwm()
        self.snap_ok = True
        self.activated, self.closed, self.alpha, self.anim = [], [], {}, True
        self.masked = 0

    def add(self, h, title, exe="C:\\Apps\\app.exe", pid=100, rect=(100, 100, 900, 700)):
        self.windows[h] = {"title": title, "exe": exe, "pid": pid, "rect": rect, "iconic": False}

    def switchable_windows(self):
        return [h for h in self.windows if not self.windows[h].get("hidden")]

    def is_switchable(self, h):
        return h in self.windows

    def title(self, h):
        return self.windows[h]["title"]

    def pid(self, h):
        return self.windows.get(h, {}).get("pid", 0)

    def exe(self, pid):
        return next((w["exe"] for w in self.windows.values() if w["pid"] == pid), "")

    def info(self, h):
        w = self.windows[h]
        return {"hwnd": h, "title": w["title"], "pid": w["pid"], "exe": w["exe"], "minimized": w["iconic"]}

    def frame(self, h):
        return self.windows[h]["rect"] if h in self.windows else None

    def activate(self, h):
        self.activated.append(h)
        self.fg = h
        return True

    def close(self, h):
        self.closed.append(h)

    def minimize(self, h):
        self.windows[h]["iconic"] = True

    def mask_alt(self):
        self.masked += 1

    def set_alpha(self, h, a):
        if self.windows[h].get("elevated"):
            return None
        self.alpha[h] = a
        return ("plain",)

    def restore_alpha(self, h, old):
        self.alpha.pop(h, None)

    def min_animation(self):
        return self.anim

    def set_min_animation(self, on):
        self.anim = on

    def taskbar_rect(self, near=None):
        return (0, 1040, 1920, 1080)

    def monitor_rects(self, h=None, point=None):
        return (0, 0, 1920, 1080), (0, 0, 1920, 1040)

    def cursor(self):
        return (5, 5)

    def icon_image(self, h):
        return None

    def _picture(self, rect):
        from PySide6.QtGui import QColor, QImage
        if not self.snap_ok:
            return None
        img = QImage(int(rect[2] - rect[0]), int(rect[3] - rect[1]), QImage.Format_ARGB32_Premultiplied)
        img.fill(QColor("#5e81ac"))
        return img

    def capture(self, rect):
        return self._picture(rect)

    def print_window(self, h, rect=None):
        return self._picture(rect or self.windows[h]["rect"])


@pytest.fixture
def fakewin(tf, monkeypatch, home):
    fw = FakeWin32()
    monkeypatch.setattr(tf.Win32, "get", classmethod(lambda cls: fw))
    events = {}

    class FakeEvents:
        def __init__(self, cb, ranges):
            events["cb"] = cb

        def close(self):
            events["closed"] = True

    class FakeThumb:
        made = []

        def __init__(self, dest, src):
            self.src, self.size, self.updates = src, (800, 600), 0
            FakeThumb.made.append(self)

        def update(self, dest, opacity=255, source=None, visible=True):
            self.updates += 1

        def close(self):
            self.closed = True

    class FakeHook:
        def __init__(self, handler):
            self.handler = handler
            self.thread = types.SimpleNamespace(is_alive=lambda: True)

        def stop(self):
            pass
    monkeypatch.setattr(tf, "WinEvents", FakeEvents)
    monkeypatch.setattr(tf, "Thumbnail", FakeThumb)
    monkeypatch.setattr(tf, "KeyboardHook", FakeHook)
    monkeypatch.setattr(tf.FxOverlay, "cover", lambda self, rect: 1)
    fw.events, fw.Thumb = events, FakeThumb
    return fw


def run_for(qapp, sec, cond=lambda: False):
    end = time.monotonic() + sec
    while time.monotonic() < end and not cond():
        qapp.processEvents()
        time.sleep(0.005)


# ── window effects engine ──────────────────────────────────────────

def test_effects_engine_minimize_restore_open(tf, fakewin, qapp):
    fw = fakewin
    fw.add(1, "Editor")
    fx = tf.WindowFx(dict(tf.FX_DEFAULTS, enabled=True, minimize="lamp", speed=300))
    assert fw.anim is False                                    # Windows' own animation switched off
    cb = fw.events["cb"]
    fw.minimize(1)
    cb(tf.EVENT_SYSTEM_MINIMIZESTART, 1)
    anim = fx.anims[1]
    assert anim.mode == "thumb" and len(anim.thumbs) == 1      # covers the gap at once with one live preview
    run_for(qapp, 0.2, lambda: anim.mode == "painted")
    assert anim.mode == "painted" and not anim.thumbs and anim.canvas is not None   # then draws a snapshot
    assert fw.d.flushes >= 1
    anim.canvas.grab()                                         # paints the warped snapshot without errors
    run_for(qapp, 2, lambda: not fx.anims)
    assert not fx.anims and fx.stats["painted"] == 1 and fx.counts["minimize"] == 1
    assert fw.alpha == {1: 0} and 1 in fx.prehidden            # kept see-through while minimized...
    assert 1 in fx.snapshots
    saved = json.loads(tf.FX_HIDDEN_FILE.read_text())          # ...and remembered in case we're killed
    assert saved["windows"][0][0] == 1 and saved["pid"] > 0
    fw.windows[1]["iconic"] = False
    cb(tf.EVENT_SYSTEM_MINIMIZEEND, 1)                         # restore plays from the snapshot straight away
    assert fx.anims[1].mode == "painted" and fx.stats["from_snapshot"] == 1
    assert fw.alpha == {1: 0}                                  # still hidden: no flash of the whole window
    run_for(qapp, 2, lambda: not fx.anims)
    assert fw.alpha == {} and not fx.hidden and not fx.prehidden and not tf.FX_HIDDEN_FILE.exists()
    assert fx.stats["painted"] == 2
    fw.add(2, "New app", pid=200)
    cb(tf.EVENT_OBJECT_SHOW, 2)                                # a new window pops in
    assert fx.counts["open"] == 1 and 2 in fx.anims
    cb(tf.EVENT_OBJECT_DESTROY, 2)                             # closed mid-effect: tidied up at once
    assert 2 not in fx.anims and 2 not in fx.hidden
    fx.shutdown()
    assert fw.anim is True and fw.events.get("closed")


def test_lamp_falls_back_to_slices_without_a_snapshot(tf, fakewin, qapp):
    fw = fakewin
    fw.add(1, "Protected video")
    fw.snap_ok = False
    fx = tf.WindowFx(dict(tf.FX_DEFAULTS, enabled=True, minimize="lamp", speed=300))
    fw.minimize(1)
    fw.events["cb"](tf.EVENT_SYSTEM_MINIMIZESTART, 1)
    anim = fx.anims[1]
    run_for(qapp, 0.2, lambda: anim.mode != "thumb")
    assert anim.mode == "slices" and len(anim.thumbs) == tf.lamp_n((100, 100, 900, 700))
    run_for(qapp, 2, lambda: not fx.anims)
    assert fx.stats["slices"] == 1 and all(getattr(t, "closed", False) for t in fw.Thumb.made)
    fx.shutdown()
    assert fw.alpha == {}                                      # nothing left see-through


def test_minimized_windows_shown_again_when_effects_stop(tf, fakewin, qapp):
    fw = fakewin
    fw.add(1, "Editor")
    fx = tf.WindowFx(dict(tf.FX_DEFAULTS, enabled=True, minimize="fade", speed=400))
    fw.minimize(1)
    fw.events["cb"](tf.EVENT_SYSTEM_MINIMIZESTART, 1)
    run_for(qapp, 2, lambda: not fx.anims)
    assert fw.alpha == {1: 0}
    fx.configure(dict(tf.FX_DEFAULTS, minimize="fade", restore=False))   # restore effect switched off
    assert fw.alpha == {}
    fw.events["cb"](tf.EVENT_SYSTEM_MINIMIZESTART, 1)
    run_for(qapp, 2, lambda: not fx.anims)
    assert fw.alpha == {}                                      # not kept hidden without a restore effect
    fx.shutdown()


def test_orphaned_windows_recovered_by_panels(tf, fakewin, monkeypatch):
    fw = fakewin
    fw.add(5, "Left invisible")
    fw.alpha[5] = 0
    monkeypatch.setattr(tf, "IS_WINDOWS", True)
    tf.FX_HIDDEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    tf.FX_HIDDEN_FILE.write_text(json.dumps({"pid": tf.os.getpid(), "windows": [[5, ["plain"]]]}))
    assert tf.recover_fx_orphans() == 0 and fw.alpha == {5: 0}      # its effects process is still running
    tf.FX_HIDDEN_FILE.write_text(json.dumps({"pid": 2 ** 22 + 12345, "windows": [[5, ["plain"]]]}))
    assert tf.recover_fx_orphans() == 1 and fw.alpha == {}          # it died: shown again


def test_blank_snapshots_are_rejected(tf):
    from PySide6.QtGui import QColor, QImage
    img = QImage(200, 100, QImage.Format_RGB32)
    img.fill(QColor("#000000"))
    assert tf.blank_image(img)
    img.fill(QColor("#ffffff"))
    assert not tf.blank_image(img)                             # a plain white window is a real picture


def test_effects_skip_windows_they_cannot_hide(tf, fakewin):
    fw = fakewin
    fw.add(1, "Admin app")
    fw.windows[1]["elevated"] = True
    fx = tf.WindowFx(dict(tf.FX_DEFAULTS, enabled=True))
    fw.events["cb"](tf.EVENT_SYSTEM_MINIMIZEEND, 1)
    assert not fx.anims and not fx.hidden
    fw.add(3, "Tiny", rect=(0, 0, 20, 10))
    fw.events["cb"](tf.EVENT_SYSTEM_MINIMIZESTART, 3)
    assert not fx.anims
    fx.shutdown()


def test_minimize_off_leaves_windows_animation(tf, fakewin):
    fw = fakewin
    fx = tf.WindowFx(dict(tf.FX_DEFAULTS, enabled=True, minimize="off"))
    assert fw.anim is True
    fx.configure(dict(tf.FX_DEFAULTS, minimize="scale"))
    assert fw.anim is False
    fx.shutdown()
    assert fw.anim is True


def test_hidden_windows_recovered_after_a_crash(tf, fakewin):
    fw = fakewin
    fw.add(5, "Left invisible")
    fw.alpha[5] = 0
    tf.FX_HIDDEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    tf.FX_HIDDEN_FILE.write_text(json.dumps([[5, ["plain"]], [99, ["plain"]]]))
    monkey_windows = tf.IS_WINDOWS
    tf.IS_WINDOWS = True
    try:
        assert tf.recover_fx_hidden() == 1
    finally:
        tf.IS_WINDOWS = monkey_windows
    assert fw.alpha == {} and not tf.FX_HIDDEN_FILE.exists()


def test_taskbar_target(tf, fakewin, home):
    fw = fakewin
    fw.add(1, "App", exe="C:\\Apps\\music.exe")
    r = tf.taskbar_target(fw, (100, 100, 500, 400), 1)
    assert r == (300 - 22, 1060 - 22, 300 + 22, 1060 + 22)       # straight below the window, on the taskbar
    fw.cursor = lambda: (1500, 1060)                               # clicked a taskbar button: go there
    assert tf.taskbar_target(fw, (100, 100, 500, 400), 1)[0] == 1500 - 22
    tf.DOCK_ICONS_FILE.parent.mkdir(parents=True, exist_ok=True)
    tf.DOCK_ICONS_FILE.write_text(json.dumps({"time": time.time(), "apps": {"music.exe": [900, 1000, 24]}}))
    assert tf.taskbar_target(fw, (100, 100, 500, 400), 1) == (876, 976, 924, 1024)   # the dock's icon


# ── Alt+Tab ────────────────────────────────────────────────────────

@pytest.fixture
def switcher(tf, fakewin, qapp):
    fw = fakewin
    for h, t in ((10, "Editor"), (11, "Browser"), (12, "Music")):
        fw.add(h, t, pid=h)
    fw.fg = 10
    sw = tf.AltTabSwitcher(dict(tf.FX_DEFAULTS, enabled=True), tf.PRESETS["Nord"])
    yield sw
    sw.shutdown()


def keys(sw, *seq):
    out = []
    for vk, down, flags in seq:
        out.append(sw.on_key(vk, down, flags))
    return out


def test_alt_tab_hold_and_release(tf, fakewin, switcher, qapp):
    sw, fw = switcher, fakewin
    ALT = 0x20
    assert keys(sw, (tf.VK_TAB, True, ALT)) == [True]           # swallowed: Windows' switcher never sees it
    assert fw.masked == 1                                       # Alt won't open a menu bar when released
    run_for(qapp, 0.4, lambda: sw.isVisible())
    assert sw.isVisible() and [it["title"] for it in sw.items] == ["Editor", "Browser", "Music"] and sw.sel == 1
    assert len(sw.thumbs) == 3
    keys(sw, (tf.VK_TAB, False, ALT), (tf.VK_TAB, True, ALT))
    run_for(qapp, 0.05)
    assert sw.sel == 2
    fw.held = {tf.VK_SHIFT}
    keys(sw, (tf.VK_TAB, True, ALT))
    run_for(qapp, 0.05)
    assert sw.sel == 1
    fw.held = set()
    assert keys(sw, (tf.VK_LMENU, False, 0)) == [False]         # Alt's release goes through
    run_for(qapp, 0.05)
    assert fw.activated == [11] and not sw.isVisible() and not sw.thumbs


def test_alt_tab_quick_tap_and_cancel(tf, fakewin, switcher, qapp):
    sw, fw = switcher, fakewin
    keys(sw, (tf.VK_TAB, True, 0x20), (tf.VK_TAB, False, 0x20), (tf.VK_LMENU, False, 0))
    run_for(qapp, 0.3)
    assert fw.activated == [11] and not sw.isVisible()           # switched without flashing the switcher up
    keys(sw, (tf.VK_TAB, True, 0x20))
    run_for(qapp, 0.3, lambda: sw.isVisible())
    assert keys(sw, (tf.VK_ESCAPE, True, 0x20)) == [True]
    run_for(qapp, 0.05)
    assert not sw.isVisible() and fw.activated == [11]


def test_alt_tab_ignores_other_combinations(tf, fakewin, switcher):
    sw, fw = switcher, fakewin
    assert keys(sw, (tf.VK_TAB, True, 0)) == [False]             # plain Tab
    fw.held = {tf.VK_CONTROL}
    assert keys(sw, (tf.VK_TAB, True, 0x20)) == [False]          # Ctrl+Alt+Tab stays Windows'
    fw.held = {tf.VK_LWIN}
    assert keys(sw, (tf.VK_TAB, True, 0x20)) == [False]
    assert keys(sw, (0x41, True, 0x20)) == [False]               # Alt+A untouched


def test_alt_tab_arrows_delete_and_layout(tf, fakewin, switcher, qapp):
    sw, fw = switcher, fakewin
    keys(sw, (tf.VK_TAB, True, 0x20))
    run_for(qapp, 0.4, lambda: sw.isVisible())
    keys(sw, (tf.VK_RIGHT, True, 0x20))
    run_for(qapp, 0.05)
    assert sw.sel == 2
    assert keys(sw, (0x2E, True, 0x20)) == [True]                # Delete closes the selected window
    run_for(qapp, 0.05)
    assert fw.closed == [12] and len(sw.items) == 2 and sw.sel == 0
    assert all(sw.panel.contains(c) for c in sw.cards)
    sw.grab()                                                    # paints without errors
    keys(sw, (tf.VK_RETURN, True, 0x20))
    run_for(qapp, 0.05)
    assert fw.activated == [10]


# ── dock ───────────────────────────────────────────────────────────

def test_dock_positions_magnify_and_slide(tf):
    panel = tf.panel_template("dock")
    items = [{"shown": 1.0} for _ in range(5)]
    lay, full = tf.dock_layout(panel, 5)
    pos, (bl, bw) = tf.dock_positions(items, panel, full.width())
    assert len(pos) == 5 and all(abs(s - panel["dock_icon"]) < 1e-6 for _, s in pos)
    assert abs((bl + bw / 2) - full.width() / 2) < 0.01 and bw == lay["dock_bar"].width()
    big, (_, bw2) = tf.dock_positions(items, panel, full.width(), mouse_x=pos[2][0], mag_amt=1.0)
    assert big[2][1] > big[1][1] > panel["dock_icon"] and bw2 > bw   # the hovered icon is biggest
    assert big[2][1] <= panel["dock_icon"] * panel["dock_magnify"] / 100 + 0.01
    items[1]["shown"] = 0.0                                          # a closing app takes no room
    gone, (_, bw3) = tf.dock_positions(items, panel, full.width())
    assert gone[1][1] == 0 and bw3 < bw


def test_dock_paints_and_reports_hits(tf):
    from PySide6.QtGui import QImage, QPainter
    panel = tf.panel_template("dock")
    items = [dict(x, shown=1.0, windows=list(range(x["windows"]))) for x in tf.SAMPLE_DOCK]
    items[0]["launching"] = items[1]["attention"] = True
    lay, full = tf.dock_layout(panel, len(items))
    pos, (bl, bw) = tf.dock_positions(items, panel, full.width(), mouse_x=200, mag_amt=0.7)
    bar = QRectF(bl, lay["dock_bar"].top(), bw, lay["dock_bar"].height())
    hits = []
    img = QImage(int(full.width()), int(full.height()), QImage.Format_ARGB32)
    qp = QPainter(img)
    tf.paint_panel(qp, QPointF(0, 0), dict(panel, kind="dock"), tf.PRESETS["Dracula"],
                   {"t": 1.2, "dock": {"items": items, "pos": pos, "bar": bar, "width": full.width(), "hover": 2},
                    "dock_hits": hits})
    qp.end()
    assert len(hits) == len(items)
    assert hits[3][0].contains(QPointF(pos[3][0], bar.center().y()))


def test_dock_grouping_keys(tf):
    assert tf.app_key({"exe": "C:\\Apps\\Chrome.exe", "title": "x", "hwnd": 1}) == \
        tf.os.path.normcase("C:\\Apps\\Chrome.exe")
    assert tf.app_key({"exe": "C:\\Windows\\explorer.exe", "title": "Downloads", "hwnd": 1}) == "win:Downloads"
    assert tf.app_key({"exe": "", "title": "?", "hwnd": 7}) == "hwnd:7"


def test_dock_window_follows_apps(tf, fakewin, home, qapp, monkeypatch):
    fw = fakewin
    monkeypatch.setattr(tf, "PANEL_KINDS", tf.PANEL_KINDS + [("dock", "Dock")])
    monkeypatch.setattr(tf, "IS_WINDOWS", True)
    monkeypatch.setattr(tf, "set_taskbar_autohide", lambda on: None)
    fw.add(1, "Song", exe="C:\\Apps\\music.exe", pid=1)
    fw.add(2, "Doc A", exe="C:\\Apps\\editor.exe", pid=2)
    fw.add(3, "Doc B", exe="C:\\Apps\\editor.exe", pid=2)
    fw.fg = 2
    s = tf.load_settings()
    panel = dict(tf.panel_template("dock"), dock_pinned=[str(home / "Pinned.exe")], anim_speed=300)
    s["panels"] = [panel]
    tf.save_settings(s)
    d = tf.DockWindow(panel["id"])
    try:
        names = [it["name"] for it in d.items]
        assert names == ["Pinned", "Music", "Editor"]
        editor = d.items[2]
        assert editor["windows"] == [2, 3] and editor["active"]
        d.click(editor)                                         # several windows: cycle to the next one
        assert fw.activated == [3]
        d.click(d.items[1])                                     # one window, not active: bring it up
        assert fw.activated[-1] == 1
        d.click(d.items[1])                                     # ...and again: minimize it
        assert fw.windows[1]["iconic"]
        del fw.windows[1]
        d.tracker.resync()
        assert d.items[1]["leaving"]                            # shrinks away instead of vanishing
        run_for(qapp, 2, lambda: len(d.items) == 2)
        assert [it["name"] for it in d.items] == ["Pinned", "Editor"]
        d.show()
        qapp.processEvents()
        d.grab()
    finally:
        d.shutdown()
        d.close()


def test_effects_settings_defaults(tf, home):
    s = tf.load_settings()
    assert s["fx"] == tf.FX_DEFAULTS and not s["fx"]["enabled"]
    data = json.loads(tf.SETTINGS_FILE.read_text()) if tf.SETTINGS_FILE.exists() else {}
    data["fx"] = {"enabled": True, "minimize": "glide"}
    tf.SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    tf.SETTINGS_FILE.write_text(json.dumps(data))
    s = tf.load_settings()
    assert s["fx"]["minimize"] == "glide" and s["fx"]["alttab"] is True


def test_effects_tab(tf, home, qapp, monkeypatch):
    started = []
    monkeypatch.setattr(tf, "start_tf_process", lambda *a, **k: started.append(a))   # no real effects process
    monkeypatch.setattr(tf, "fx_running", lambda: False)
    w = tf.MainWindow()
    try:
        tab = tf.EffectsTab(w)
        tab.refresh()
        assert not tab.inputs["minimize"].isEnabled()
        tab.master.setChecked(True)
        assert w.settings["fx"]["enabled"] and tab.inputs["minimize"].isEnabled()
        tab.inputs["minimize"].setCurrentIndex(tab.inputs["minimize"].findData("scale"))
        assert w.settings["fx"]["minimize"] == "scale" and tab.preview.effect == "scale"
        tab.preview.pal = w.pal
        tab.preview.resize(400, 240)
        tab.preview.grab()
    finally:
        destroy_window(w)


def test_glow_halo_stays_inside_the_window(tf):
    from PySide6.QtGui import QColor, QImage, QPainter
    img = QImage(400, 200, QImage.Format_ARGB32)
    img.fill(QColor("#000000"))
    qp = QPainter(img)
    v = dict(tf.vis_template(), style="bars", glow=True)
    tf.paint_visualizer(qp, QRectF(0, 0, 400, 200), [0.8] * tf.vis_bar_count(v), v, tf.PRESETS["Nord"])
    qp.end()
    assert img.pixelColor(200, 190) != QColor("#000000")


def test_silent_visualizer_stops_repainting(tf, home, qapp, monkeypatch):
    s = tf.load_settings()
    v = tf.vis_template("bottom")
    s["visualizers"] = [v]
    tf.save_settings(s)
    monkeypatch.setattr(tf, "make_audio_feed", lambda key, parent=None: types.SimpleNamespace(
        frame=types.SimpleNamespace(connect=lambda f: None), configure=lambda *a, **k: None, stop=lambda: None))
    win = tf.VisualizerWindow(v["id"])
    try:
        win.born -= 5
        calls = []
        monkeypatch.setattr(win, "update", lambda: calls.append(1))
        win.on_frame([0.0] * 10)
        win.on_frame([0.0] * 10)
        win.on_frame([0.0] * 10)
        assert len(calls) == 1                                    # one blank frame, then nothing
        win.on_frame([0.5] * 10)
        assert len(calls) == 2
        win.set_covered(True)
        win.on_frame([0.5] * 10)
        assert len(calls) == 2                                    # hidden behind a full-screen app
    finally:
        win.shutdown()
        win.close()


def test_pdh_counter_needs_windows(tf):
    if sys.platform == "win32":
        pytest.skip("covered by the self-test")
    with pytest.raises(Exception):
        tf.PdhCounter(tf.GPU_COUNTER)


@pytest.fixture
def dock(tf, fakewin, home, qapp, monkeypatch):
    fw = fakewin
    monkeypatch.setattr(tf, "PANEL_KINDS", tf.PANEL_KINDS + [("dock", "Dock")])
    monkeypatch.setattr(tf, "IS_WINDOWS", True)
    calls = []
    monkeypatch.setattr(tf, "set_taskbar_autohide", lambda on: calls.append(("autohide", on)))
    monkeypatch.setattr(tf, "hide_taskbar_windows", lambda hide: calls.append(("hide", hide)))
    fw.add(1, "Song", exe="C:\\Apps\\music.exe", pid=1)
    s = tf.load_settings()
    panel = dict(tf.panel_template("dock"), anim_speed=300)
    s["panels"] = [panel]
    tf.save_settings(s)
    d = tf.DockWindow(panel["id"])
    d.calls = calls

    def change(**kw):
        s = tf.load_settings()
        s["panels"][0].update(kw)
        tf.save_settings(s)
        d.settings = tf.load_settings()
        d.reload()
    d.change = change
    yield d
    d.shutdown()
    d.close()


def test_dock_placement_applies_while_running(tf, dock):
    before = dock.geometry()
    dock.change(gap_y=120)
    assert dock.geometry().bottom() == before.bottom() - 114             # moved up, no restart needed
    dock.change(alignment="bottom_left", gap_x=30)
    assert dock.geometry().left() == int(dock.area().left()) + 30
    dock.change(alignment="top_middle", gap_y=10)
    assert dock.geometry().top() == int(dock.area().top()) + 10
    lay, _ = tf.dock_layout(dock.panel, 2)
    assert lay["dock_bar"].top() == 0                                      # bar against the top edge


def test_dock_autohides_when_the_mouse_leaves_and_comes_back(tf, dock, qapp):
    dock.change(dock_autohide="always")
    dock.show()
    dock.enterEvent(None)
    run_for(qapp, 0.3)
    assert not dock.collapsed and dock.hide_k == 0.0
    dock.leaveEvent(None)
    run_for(qapp, 0.3)
    assert not dock.collapsed                                              # waits a moment first
    run_for(qapp, 2.5, lambda: dock.collapsed)
    assert dock.collapsed and dock.geometry().height() == 2                # a strip on the screen edge
    assert dock.geometry().bottom() == int(dock.area().bottom())
    dock.enterEvent(None)                                                  # touch the edge: it comes back
    run_for(qapp, 1.0, lambda: dock.hide_k == 0.0)
    assert not dock.collapsed and dock.hide_k == 0.0 and dock.geometry().height() > 40
    dock.enterEvent(None)
    dock.leaveEvent(None)
    run_for(qapp, 2.5, lambda: dock.collapsed)
    assert dock.collapsed
    dock.change(dock_autohide="never")
    assert not dock.collapsed and dock.hide_k == 0.0


def test_dock_hides_the_windows_taskbar_completely(tf, dock):
    dock.change(dock_hide_taskbar=True)
    assert ("autohide", True) in dock.calls and ("hide", True) in dock.calls
    assert dock.bar_watch.isActive()                                       # kept hidden
    dock.change(dock_hide_taskbar=False)
    assert dock.calls[-2:] == [("autohide", False), ("hide", False)] or ("hide", False) in dock.calls
    assert not dock.bar_watch.isActive()


def test_dock_motion_settings_are_used(tf, dock, qapp):
    dock.change(pulse=True)
    assert dock.continuous()                                               # keeps drawing for the breathing glow
    dock.change(pulse=False, animations=False)
    assert not dock.continuous()
    dock.items[0]["shown"] = 0.0
    dock.step(0.016)
    assert dock.items[0]["shown"] == 1.0                                   # animations off: instant
    dock.change(animations=True, entrance="pop")
    assert tf.dock_grow(dock.panel, 0.3) < 1 and tf.dock_grow(dict(dock.panel, entrance="fade"), 0.3) == 1


@pytest.mark.parametrize("opts", [
    dict(dock_labels=False), dict(dock_indicator="line"), dict(dock_indicator="glow"), dict(dock_indicator="none"),
    dict(dock_tiles="rounded"), dict(dock_tiles="circle"), dict(dock_tiles="outline"), dict(dock_hover="lift"),
    dict(dock_hover="both"), dict(dock_hover="glow"), dict(dock_hover="none"), dict(alignment="top_middle"),
    dict(entrance="slide"), dict(dock_separator=False, dock_gap=30)])
def test_dock_styles_paint(tf, opts):
    from PySide6.QtGui import QImage, QPainter
    panel = dict(tf.panel_template("dock"), **opts)
    items = [dict(x, shown=0.6 if i == 2 else 1.0, windows=list(range(x["windows"])), pinned=i < 2)
             for i, x in enumerate(tf.SAMPLE_DOCK)]
    lay, full = tf.dock_layout(panel, len(items))
    pos, (bl, bw) = tf.dock_positions(items, panel, full.width(), mouse_x=150, mag_amt=1.0)
    if panel["dock_hover"] in ("lift", "none", "glow"):
        assert all(abs(s - panel["dock_icon"] * tf.dock_grow(panel, it["shown"])) < 1e-6
                   for (_, s), it in zip(pos, items))                     # no magnifying
    bar = QRectF(bl, lay["dock_bar"].top(), bw, lay["dock_bar"].height())
    img = QImage(int(full.width()), int(full.height()), QImage.Format_ARGB32)
    img.fill(0)
    qp = QPainter(img)
    hits = []
    tf.paint_panel(qp, QPointF(0, 0), panel, tf.PRESETS["Nord"],
                   {"t": 1.0, "dock": {"items": items, "pos": pos, "bar": bar, "width": full.width(), "hover": 1,
                                       "lift": {1: 1.0}}, "dock_hits": hits})
    qp.end()
    assert len(hits) == len(items)


def test_dock_settings_hide_rows_that_mean_nothing(tf, home, qapp, monkeypatch):
    monkeypatch.setattr(tf, "PANEL_KINDS", tf.PANEL_KINDS + [("dock", "Dock")])
    w = tf.MainWindow()
    try:
        tab = w.panels_tab if hasattr(w, "panels_tab") else next(
            x for x in w.findChildren(tf.PanelsTab))
        tab.items.append(tf.panel_template("dock"))
        tab.select(len(tab.items) - 1)
        assert not tab.style_forms["width"].isRowVisible(tab.inputs["width"])
        assert not tab.style_forms["hover_fade"].isRowVisible(tab.inputs["hover_fade"])
        assert tab.content_form.isRowVisible(tab.inputs["dock_labels"])
        tab.items.append(tf.panel_template("clock"))
        tab.select(len(tab.items) - 1)
        assert tab.style_forms["width"].isRowVisible(tab.inputs["width"])
    finally:
        destroy_window(w)


def test_pinned_icons_skip_the_shortcut_arrow(tf, home):
    ico = home / "game.ico"
    ico.write_bytes(b"\0")
    url = home / "Game.url"
    url.write_text(f"[InternetShortcut]\nURL=steam://rungameid/1\nIconFile={ico}\nIconIndex=0\n")
    assert tf.icon_source(str(url)) == str(ico)
    assert tf.icon_source(str(home / "missing.lnk")) == str(home / "missing.lnk")


@pytest.mark.parametrize("style", ["coverflow", "carousel", "flip"])
def test_alt_tab_3d_styles(tf, fakewin, qapp, monkeypatch, style):
    from PySide6.QtGui import QColor, QImage
    fw = fakewin
    monkeypatch.setattr(tf.WindowShots, "work", lambda self: None)
    monkeypatch.setattr(tf.WindowShots, "_inst", None)
    for h, t in ((10, "Editor"), (11, "Browser"), (12, "Music"), (13, "Chat")):
        fw.add(h, t, pid=h)
    fw.fg = 10
    sw = tf.AltTabSwitcher(dict(tf.FX_DEFAULTS, enabled=True, alttab_style=style), tf.PRESETS["Nord"])
    try:
        img = QImage(800, 500, QImage.Format_ARGB32_Premultiplied)
        img.fill(QColor("#5e81ac"))
        sw.shots.put(11, img)
        assert sw.shots.get_shot(11).width() == tf.WindowShots.MAX_W        # kept small
        keys(sw, (tf.VK_TAB, True, 0x20))
        run_for(qapp, 0.4, lambda: sw.isVisible())
        assert sw.isVisible() and not sw.thumbs                                # drawn, not live previews
        assert set(sw.shots.pending) >= {10, 11, 12, 13}                       # fresh pictures asked for
        run_for(qapp, 1.0, lambda: not sw.anim.isActive())
        assert abs(sw.pos - sw.sel) < 0.01                                     # the view glided to the selection
        sw.grab()
        assert len(sw.polys) == 4
        front = sw.polys[0]
        assert front[0] == sw.sel                                              # the selected card is in front
        c = front[1].boundingRect().center()
        assert sw.card_at(c) == sw.sel
        keys(sw, (tf.VK_RIGHT, True, 0x20))
        run_for(qapp, 0.05)
        assert sw.sel == 2
        if style != "coverflow":                                               # round the ring the short way
            sw.select(0)
            run_for(qapp, 1.0, lambda: not sw.anim.isActive())
            assert sw.pos < 0.01 or sw.pos > 3.99
        keys(sw, (tf.VK_LMENU, False, 0))
        run_for(qapp, 0.05)
        assert not sw.isVisible()
    finally:
        sw.shutdown()


def test_window_pictures_store(tf, fakewin, monkeypatch, qapp):
    from PySide6.QtGui import QImage
    monkeypatch.setattr(tf.WindowShots, "_inst", None)
    shots = tf.WindowShots.get()
    fakewin.add(5, "Notes")
    got = []
    shots.ready.connect(got.append)
    shots.request([5])
    run_for(qapp, 1.0, lambda: shots.get_shot(5) is not None)
    assert shots.get_shot(5) is not None
    run_for(qapp, 0.1)
    assert 5 in got
    for h in range(100, 100 + tf.WindowShots.KEEP + 5):
        shots.put(h, QImage(10, 10, QImage.Format_RGB32))
    assert len(shots.imgs) == tf.WindowShots.KEEP
    shots.forget(5)
    assert shots.get_shot(5) is None


def test_dock_end_task(tf, dock, monkeypatch):
    ended = []
    monkeypatch.setattr(tf, "end_process", lambda pid: ended.append(pid) or True)
    it = next(x for x in dock.items if x["windows"])
    dock.end_task(it)
    assert ended == [1]


def test_dock_drag_and_drop_reorders(tf, fakewin, home, qapp, monkeypatch):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QMouseEvent
    fw = fakewin
    monkeypatch.setattr(tf, "PANEL_KINDS", tf.PANEL_KINDS + [("dock", "Dock")])
    monkeypatch.setattr(tf, "IS_WINDOWS", True)
    monkeypatch.setattr(tf, "set_taskbar_autohide", lambda on: None)
    pins = [str(home / f"{n}.exe") for n in ("Alpha", "Beta", "Gamma")]
    fw.add(1, "Song", exe="C:\\Apps\\music.exe", pid=1)
    s = tf.load_settings()
    panel = dict(tf.panel_template("dock"), dock_pinned=pins, animations=False)
    s["panels"] = [panel]
    tf.save_settings(s)
    d = tf.DockWindow(panel["id"])
    try:
        d.show()
        for it in d.items:                                         # settled, as after the opening animation
            it["shown"] = 1.0
        run_for(qapp, 0.2)
        d.grab()
        assert [it["name"] for it in d.items] == ["Alpha", "Beta", "Gamma", "Music"]
        assert len(d.hits) == 4
        y = d.frame_state()["bar"].center().y()
        x0, x_end = d.pos[0][0], d.pos[3][0] + 30
        assert d.item_at(QPointF(x0, y)) == 0

        def ev(kind, x, buttons):
            return QMouseEvent(kind, QPointF(x, y), QPointF(x, y), Qt.LeftButton, buttons, Qt.NoModifier)
        d.mousePressEvent(ev(QEvent.MouseButtonPress, x0, Qt.LeftButton))
        assert not fw.activated                                    # no click yet: might be a drag
        for x in range(int(x0), int(x_end), 12):
            d.mouseMoveEvent(ev(QEvent.MouseMove, x, Qt.LeftButton))
            d.grab()
        assert d.drag is not None
        d.mouseReleaseEvent(ev(QEvent.MouseButtonRelease, x_end, Qt.NoButton))
        assert [it["name"] for it in d.items] == ["Beta", "Gamma", "Music", "Alpha"]
        saved = tf.load_settings()["panels"][0]
        assert [tf.QFileInfo(p).completeBaseName() for p in saved["dock_pinned"]] == ["Beta", "Gamma", "Alpha"]
        assert saved["dock_order"][:4] == [it["key"] for it in d.items]
        assert not fw.activated                                    # a drag isn't a click
        d.settings = tf.load_settings()
        d.reload()
        d.rebuild()
        assert [it["name"] for it in d.items] == ["Beta", "Gamma", "Music", "Alpha"]   # order kept
        x = d.pos[2][0]                                            # a plain click still works
        d.mousePressEvent(ev(QEvent.MouseButtonPress, x, Qt.LeftButton))
        d.mouseReleaseEvent(ev(QEvent.MouseButtonRelease, x, Qt.NoButton))
        assert fw.activated == [1]
    finally:
        d.shutdown()
        d.close()


def test_alt_tab_hovering_does_not_select(tf, fakewin, switcher, qapp):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QMouseEvent
    sw, fw = switcher, fakewin
    keys(sw, (tf.VK_TAB, True, 0x20))
    run_for(qapp, 0.4, lambda: sw.isVisible())
    assert sw.sel == 1
    other = sw.cards[2].center()
    sw.event(QMouseEvent(QEvent.MouseMove, other, other, Qt.NoButton, Qt.NoButton, Qt.NoModifier))
    run_for(qapp, 0.05)
    assert sw.sel == 1 and sw.isVisible()                       # just pointing at it does nothing
    sw.mousePressEvent(QMouseEvent(QEvent.MouseButtonPress, other, other, Qt.LeftButton, Qt.LeftButton,
                                   Qt.NoModifier))
    run_for(qapp, 0.05)
    assert fw.activated == [12] and not sw.isVisible()          # a click switches to it
