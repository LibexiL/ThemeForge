"""Tests for 3.0: window effects, the Alt+Tab switcher and the dock - geometry, state machines and the effects engine
driven by a fake Windows API. The real thing runs in the Windows CI self-test."""
import json
import sys
import time
import types

import pytest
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


class FakeWin32:
    def __init__(self):
        self.windows = {}
        self.fg = None
        self.held = set()
        self.u = FakeU(self)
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
    assert 1 in fx.anims and fx.counts["minimize"] == 1
    assert len(fx.anims[1].thumbs) == tf.lamp_n((100, 100, 900, 700))
    run_for(qapp, 2, lambda: not fx.anims)
    assert not fx.anims and all(getattr(t, "closed", False) for t in fw.Thumb.made)
    fw.windows[1]["iconic"] = False
    cb(tf.EVENT_SYSTEM_MINIMIZEEND, 1)                         # restore: hide the real window, play it backwards
    assert fw.alpha == {1: 0} and 1 in fx.hidden
    assert json.loads(tf.FX_HIDDEN_FILE.read_text())[0][0] == 1  # remembered in case we're killed
    run_for(qapp, 2, lambda: not fx.anims)
    assert fw.alpha == {} and not fx.hidden and not tf.FX_HIDDEN_FILE.exists()
    fw.add(2, "New app", pid=200)
    cb(tf.EVENT_OBJECT_SHOW, 2)                                # a new window pops in
    assert fx.counts["open"] == 1 and 2 in fx.anims
    cb(tf.EVENT_OBJECT_DESTROY, 2)                             # closed mid-effect: tidied up at once
    assert 2 not in fx.anims and 2 not in fx.hidden
    fx.shutdown()
    assert fw.anim is True and fw.events.get("closed")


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
        w.close()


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
