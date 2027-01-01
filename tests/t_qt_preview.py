"""The live preview of the Qt window follows the settings (effects, layout, presets...), and closing
the program closes the detached windows too. The cameras are synthetic ffmpeg pictures."""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "qt"))
try:
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtGui import QImage
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
except ImportError:
    print("SKIP: PySide6 is not installed")
    sys.exit(0)
import ffrec_qt as q

fails = []


def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  [{extra}]" if (extra and not cond) else ""))
    if not cond:
        fails.append(name)


app = QApplication.instance() or QApplication([])
core = q.load_core()
tmp = Path(tempfile.mkdtemp(prefix="ffrec_qt_pv_"))
PRES = tmp / "presets.json"
q.use_presets_file(core, PRES)
core.list_cameras = lambda: [("CamA", "/dev/video0"), ("CamB", "/dev/video2")]
core.list_screens = lambda *a, **k: []
core.detect_modes = lambda d: {"640x480": [30, 15], "320x240": [30, 15]}
core.list_microphones = lambda: [(core.DEFAULT_MIC, "default")]
core.detect_caps = lambda dev, screen=False: {"hw_zoom": None, "hw_pan": {"pan_x": None, "pan_y": None},
                                              "hw_flip": {"flip_h": False, "flip_v": False},
                                              "hw_af": None, "hw_focus": None}


def pump(seconds, until=None):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        if until is not None and until():
            return True
        time.sleep(0.02)
    return until() if until else None


def make(preset=None, **others):
    base = {"folder": str(tmp / "videos"), "hw": False, "res": "640x480", "fps": "30", "audio": False}
    PRES.write_text(json.dumps({"current": "P", "presets": {
        "P": {**base, **(preset or {})}, **{k: {**base, **v} for k, v in others.items()}}}))
    w = q.Window(core, q.DEFAULT_UI_DIR, "P", watch=False)
    e = w.engine
    e.messagebox.silent = True
    w.cmds = []                                    # the real preview commands, in the order they started

    def spawn(cmd, links=(), **kw):
        w.cmds.append(" ".join(cmd))
        pw, ph = e._preview_dims()
        return subprocess.Popen(["ffmpeg", "-loglevel", "error", "-re", "-f", "lavfi", "-i", f"color=red:s={pw}x{ph}:r=15",
                                 "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"], stdin=subprocess.DEVNULL, **kw)
    e._spawn = spawn
    w.show()
    pump(0.8)
    return w


def restarts(w, act, wait=1.3):
    """How many times the preview started again after act()."""
    n = len(w.cmds)
    act()
    pump(wait)
    return len(w.cmds) - n


def preview_on(w):
    w.preview.get("btn_preview").click()
    pump(1.2)
    return w.engine.preview_proc is not None


def last_cmd(w):
    """The last preview command without the size of its picture: with some fonts the preview area changes by a few pixels
    when the preview starts."""
    return re.sub(r"scale=\d+:\d+", "scale=", w.cmds[-1])


# ------------------------------------------------------------------ 1. effects
w = make()
v, fx, e = w.video, w.effects, w.engine
check("1a no preview is started by a change while it is off", restarts(w, lambda: fx.fx_video.add("vignette" if "vignette" in core.VFX else next(iter(core.VFX)))) == 0
      and e.preview_proc is None)
fx.fx_video.clear()
check("1b the preview runs", preview_on(w), str(w.log_lines[-3:]))
plain = last_cmd(w)
fid = next(f for f in core.VFX if core.fx_chain(core.VFX, [{"f": f, "on": True, "p": core.fx_defaults(core.VFX, f)}],
                                                {"w": 640, "h": 480, "fps": 30}))
n = restarts(w, lambda: fx.fx_video.add(fid))
check("1c adding an effect restarts it once", n == 1, str(n))
check("1d the new command has the effect", last_cmd(w) != plain, w.cmds[-1])
n = restarts(w, lambda: w.effects.get("cfg_fx_bypass").setChecked(True))
check("1e Compare shows the picture without effects", n == 1 and last_cmd(w) == plain, f"{n} {w.cmds[-1]}")
n = restarts(w, lambda: w.effects.get("cfg_fx_bypass").setChecked(False))
check("1f and back with them", n == 1 and last_cmd(w) != plain, str(n))
n = restarts(w, fx.fx_video.clear)
check("1g Clear all restarts it too", n == 1 and last_cmd(w) == plain, str(n))
n = restarts(w, lambda: [fx.fx_video.preset(p) for p in list(core.VFX_PRESETS)[:3]])
check("1h several quick changes make one restart", n == 1, str(n))

# ------------------------------------------------------------------ 2. the other settings
n = restarts(w, lambda: v.get("cfg_shape1").setCurrentText("Ellipse"))
check("2a the shape of the picture", n == 1, str(n))
n = restarts(w, lambda: v.get("cfg_fps").setCurrentText("15"))
check("2b the frame rate", n == 1, str(n))
n = restarts(w, lambda: v.get("cfg_res").setCurrentText("320x240"))
check("2c the resolution, once", n == 1 and "320x240" in w.cmds[-1], str(n))
n = restarts(w, lambda: v.get("cfg_cam2_on").setChecked(True))
check("2d a second camera", n >= 1 and "/dev/video2" in w.cmds[-1], f"{n} {w.cmds[-1]}")
n = restarts(w, lambda: v.get("cfg_layout").setCurrentText(core.LAYOUT_SIDE))
restarts(w, lambda: v.get("cfg_layout").setCurrentText(core.LAYOUT_PIP))
check("2e the layout", n >= 1, str(n))
free = next(c for c, b in v.pos_btns[1].items() if b.isEnabled() and c not in ("full", v.pos_of(1)))
n = restarts(w, lambda: v.pos_btns[1][free].click())
check("2f the place of an inset", n == 1, str(n))
n = restarts(w, lambda: v.get("cfg_mx2").setValue(50))
check("2g the position inside its place", n == 1, str(n))
n = restarts(w, lambda: v.get("btn_centre2").click())
check("2h the Centre button", n == 1, str(n))
n = restarts(w, lambda: w.preview.get("cfg_flip_h").setChecked(True))
check("2i flip restarts it once", n == 1, str(n))
n = restarts(w, lambda: (w.page.get("cfg_template").setText("other"), v.get("cfg_quality").setValue(30)))
check("2j settings that do not change the picture leave it running", n == 0, str(n))
w.close()

# ------------------------------------------------------------------ 3. presets
w = make({}, Q={"res": "320x240"})
e = w.engine
check("3 a new preset joins several cameras as picture-in-picture", w.cfg["layout"] == core.LAYOUT_PIP == w.video.get("cfg_layout").currentText())
w.load_preset("Q")
pump(0.5)
check("3a a preset does not start a preview that was off", e.preview_proc is None and not w.cmds)
w.load_preset("P")
preview_on(w)
e.toggle_detach()
pump(1.5)
n = restarts(w, lambda: w.load_preset("Q"))
check("3b loading a preset restarts the preview with it", n >= 1 and "scale=320:240" in w.cmds[-1] and e.preview_proc is not None, f"{n} {w.cmds[-1]}")
check("3c the picture still goes to the detached window", e._pv_win is not None and not e._pv_win.label.pixmap().isNull())
check("3d and the rebuilt tab says so", "Attach" in w.preview.get("btn_detach").text()
      and "own window" in w.preview.get("lbl_picture").text(), w.preview.get("btn_detach").text())
n = restarts(w, lambda: w.video.get("cfg_shape1").setCurrentText("Ellipse"))
check("3e the rebuilt tabs restart it as well", n == 1, str(n))
w.close()


# ------------------------------------------------------------------ 4. closing with detached windows
def quits(w):
    """Close the main window inside the real event loop: does the program end by itself?"""
    QTimer.singleShot(100, w.close)
    guard = QTimer()
    guard.setSingleShot(True)
    guard.timeout.connect(lambda: app.exit(7))
    guard.start(5000)
    rc = app.exec()
    guard.stop()
    return rc == 0


for name, running in (("4a preview off", False), ("4b preview running", True)):
    w = make()
    e = w.engine
    e.toggle_detach()
    if running:
        preview_on(w)
    p = e.preview_proc
    win = e._pv_win
    check(name + ": the detached window is open", win is not None and win.isVisible())
    check(name + ": closing the main window ends the program", quits(w))
    check(name + ": the detached window is gone and ffmpeg stopped",
          e._pv_win is None and (p is None or p.poll() is not None))
w = make({"xcams": json.dumps([{"on": True, "dev": "CamB", "res": "Auto", "fps": "Auto"}])})
e, fx = w.engine, w.effects
button, apply_to = fx.get("btn_fx_window"), fx.get("cb_fxcam")
opened = lambda: (e._pv_win is not None, sorted(e.cam_win))
apply_to.setCurrentIndex(apply_to.findData(1))
button.click()
one = opened()
first = e.cam_win[1]["win"]
first.showMinimized()
pump(0.1)
button.click()
check("4b2 Show detached preview: the window of the chosen camera, and the same one again", one == (False, [1]) == opened() and e.cam_win[1]["win"] is first and first.isVisible() and not first.isMinimized(), f"{one} {opened()}")
apply_to.setCurrentIndex(apply_to.findData("all"))
button.click()
button.click()
check("4b3 the whole video: the detached preview", opened() == (True, [1]) and e._pv_win.isVisible() and "Attach" in w.preview.get("btn_detach").text(), str(opened()))
check("4b4 it does not start the preview", e.preview_proc is None)
e.proc = subprocess.Popen(["sleep", "30"])
asked = len(getattr(e.messagebox, "shown", []))
button.click()
apply_to.setCurrentIndex(apply_to.findData(1))
button.click()
pump(0.1)
check("4b5 while recording it only shows them", opened() == (True, [1]) and len(getattr(e.messagebox, "shown", [])) == asked)
e.proc.kill()
e.proc.wait()
e.proc = None
e.toggle_cam_window(1)
e.toggle_detach()
w.close()
w = make()
w.effects.get("btn_fx_window").click()
check("4b6 the only camera is shown in the detached preview", w.engine._pv_win is not None and not w.engine.cam_win)
w.engine.toggle_detach()
w.close()
w = make({"xcams": json.dumps([{"on": True, "dev": "CamB", "res": "Auto", "fps": "Auto"}])})
w.engine.toggle_cam_window(1)
pump(0.2)
check("4c the window of a camera does not keep it open either", quits(w) and not w.engine.cam_win)
w = make()
e = w.engine
e.toggle_detach()
e.proc = subprocess.Popen(["sleep", "30"])
e.messagebox.answers = False
w.close()
check("4d answering No while recording keeps both windows", w.isVisible() and e._pv_win is not None and e._pv_win.isVisible())
e.messagebox.answers = True
w.close()
check("4e answering Yes closes both", not w.isVisible() and e._pv_win is None and e.proc.poll() is not None)


# ------------------------------------------------------------------ 5. the sizes offered for a shared Wayland screen
class Screen:
    def __init__(self, w, h, ratio):
        self.wh, self.ratio = q.QWidget().size(), ratio
        self.wh.setWidth(w)
        self.wh.setHeight(h)

    def name(self):
        return "DP-3"

    def size(self):
        return self.wh

    def devicePixelRatio(self):
        return self.ratio


import host
import systems.linux
real_app = host.QApplication
core.list_screens = lambda *a, **k: [("Screen (Wayland, PipeWire)", "screen:wayland")]


def offered(screens, res="3840x2160", desktop=None, kernel=()):
    core.desktop_modes = lambda: desktop or {}
    systems.linux.kernel_modes = lambda _name: list(kernel)      # (real_size, in the same module, asks it)
    host.QApplication = type("App", (), {"screens": staticmethod(lambda: screens), "processEvents": real_app.processEvents})
    w = make({"device": "Screen (Wayland, PipeWire)", "res": res})
    host.QApplication = real_app
    cb = w.video.get("cfg_res")
    return w, [cb.itemText(i) for i in range(cb.count())]


w, sizes = offered([Screen(3840, 2160, 1.0)])
check("5a a 4K screen offers 4K and the smaller sizes", sizes[:4] == ["Auto", "3840x2160", "2560x1440", "1920x1080"], str(sizes))
check("5b a preset saved with 4K keeps it", w.cfg["res"] == "3840x2160", w.cfg["res"])
w.close()
w, sizes = offered([Screen(1920, 1080, 2.0)])
check("5c also with the desktop scaled to 200%", "3840x2160" in sizes, str(sizes))
w.close()
w, sizes = offered([Screen(1920, 1080, 1.0), Screen(3840, 2160, 1.0)])
check("5d also when the 4K screen is the second one", "3840x2160" in sizes, str(sizes))
w.close()
w, sizes = offered([Screen(1920, 1080, 1.0)], "Auto")
check("5e a full HD screen is not offered 4K", "3840x2160" not in sizes and "1920x1080" in sizes, str(sizes))
w.engine._feed_go = lambda: None
w.engine._feed_ready({"feed": {"w": 3840, "h": 2160}})
cb = w.video.get("cfg_res")
check("5f after sharing, the list has the real size of what is shared", cb.findText("3840x2160") >= 0,
      str([cb.itemText(i) for i in range(cb.count())]))
cb.setCurrentText("3840x2160")
check("5g and choosing it records at 4K", tuple(w.engine.screen_out()) == (3840, 2160), str(w.engine.screen_out()))
# GNOME that gives no pictures of what fills the screen
e, note = w.engine, w.preview.get("lbl_result")
e.messagebox.silent = True
warned = lambda: [t for k, t, _x in e.messagebox.calls if k == "warning"]
e._warn_still()
check("5g2 nothing is said when all is well", "still picture" not in note.text() and not warned())
e._feed_go = lambda: None
e._feed_ready({"feed": {"w": 3840, "h": 2160}, "still": True})
check("5g3 the note is on the Preview tab, and in the log with the address", "still picture" in note.text() and not note.isHidden() and any("still picture" in x and core.STILL_HELP in x for x in w.log_lines), note.text())
e._warn_still()
e._warn_still()
check("5g4 the message comes before the first recording, and only once", warned() == ["Videos in full screen"] and core.STILL_HELP in e.messagebox.calls[-1][2], str(e.messagebox.calls))
check("5g5 also after a restart", json.loads(w._look_file().read_text())["told_still"] is True)
kind, e.src_kind = e.src_kind, lambda: "camera"
e._with_feed(lambda: None)
check("5g6 with a camera instead of the screen the note is gone", note.text() == "", note.text())
e.src_kind = kind
w.close()
# a 4K screen at 150%: Qt says 2560x1440 with the scale rounded up to 2
for how, kw in (("the desktop", {"desktop": {"DP-3": (3840, 2160)}}), ("the kernel", {"kernel": [(3840, 2160), (4096, 2160), (1920, 1080)]})):
    w, sizes = offered([Screen(2560, 1440, 2.0)], **kw)
    check(f"5h 4K at 150%, size from {how}: 4K is the largest", sizes[:3] == ["Auto", "3840x2160", "2560x1440"], str(sizes))
    check(f"5i 4K at 150%, size from {how}: a preset with 4K keeps it", w.cfg["res"] == "3840x2160", w.cfg["res"])
    w.close()
w, sizes = offered([Screen(2560, 1440, 2.0)])
check("5j without any real size, 4K is still in the list", "3840x2160" in sizes, str(sizes))
w.close()
real = core.real_size
check("5k a screen that is turned", real("DP-3", 1440, 2560, 2.0, {"DP-3": (3840, 2160)}) == (2160, 3840))
check("5l full HD at 125%", real("DP-3", 1536, 864, 2.0, {"DP-3": (1920, 1080)}) == (1920, 1080))
mode = lambda w, h, now: (f"{w}x{h}", w, h, 60.0, 1.0, [1.0, 2.0], {"is-current": True} if now else {})
state = (1, [(("DP-3", "V", "P", "S"), [mode(4096, 2160, False), mode(3840, 2160, True)], {}),
             (("HDMI-1", "V", "P", "S"), [mode(1920, 1080, False)], {})], [], {})
check("5m the answer of GNOME is read: the mode in use, no screen that is off", core.current_modes(state) == {"DP-3": (3840, 2160)},
      str(core.current_modes(state)))

# ------------------------------------------------------------------ 6. the picture area is exactly as big as the picture
w, _sizes = offered([Screen(1920, 1080, 1.0)])
lbl, btn = w.preview.get("lbl_picture"), w.preview.get("cfg_rec_preview")


def settle():
    for _ in range(6):
        app.processEvents()


for size in ((1000, 1000), (1500, 1200), (1004, 760)):     # (high enough for a 4:3 picture, also with a narrow font: the panel is wider then)
    w.resize(*size)
    for sw, sh in ((1920, 1080), (1080, 1350)):  # the size of the shared screen
        w.engine.last_screen = (sw, sh)
        w.preview.show_text("Preview off")
        settle()
        high = lbl.width() * sh / sw             # a window that is not high enough for that limits it
        near = max(3, high * 0.01)               # (the size of a preview is rounded to even numbers)
        check(f"6a {size}, screen {sw}x{sh}: without a picture the area has the proportions of the video",
              abs(lbl.maximumHeight() - high) <= near and (abs(lbl.height() - high) <= near or (sh > sw and lbl.height() < high)), str(lbl.size()))
    for pw, ph in ((640, 360), (640, 480), (640, 400)):
        img = QImage(pw, ph, QImage.Format_RGB888)
        w.preview.show_frame(img)
        settle()
        w.preview.show_frame(img)
        pm = lbl.pixmap().size()
        check(f"6b {size}, picture {pw}x{ph}: as wide as the panel, nothing around it", pm.width() == lbl.width() and 0 <= lbl.height() - pm.height() <= 1
              and "#111111" not in lbl.styleSheet(), f"{pm} {lbl.size()}")
        check(f"6c {size}, picture {pw}x{ph}: at the top, with the checkboxes right below", 0 <= btn.y() - lbl.geometry().bottom() <= 12 and lbl.y() < 20, f"{lbl.geometry()} {btn.geometry()}")
w.resize(1500, 700)
img = QImage(480, 600, QImage.Format_RGB888)
w.preview.show_frame(img)
settle()
w.preview.show_frame(img)
check("6e a tall picture in a low window: whole, at the left, nothing black around it", lbl.pixmap().height() == lbl.height() and lbl.pixmap().width() < lbl.width()
      and "transparent" in lbl.styleSheet() and bool(lbl.alignment() & Qt.AlignLeft), f"{lbl.pixmap().size()} {lbl.size()}")
pv, split, controls = w.preview, w.preview.get("split_preview"), w.preview.get("grp_ctl")
w.resize(1400, 900)
settle()
before, wide = lbl.width(), split.sizes()[1]
split.moveSplitter(split.sizes()[0] - 150, 1)
settle()
check("6f the bar between the picture and the camera controls resizes both", lbl.width() == before - 150 and split.sizes()[1] == wide + 150
      and abs(lbl.maximumHeight() - lbl.width() * 600 / 480) <= 2, f"{before} {lbl.size()} {split.sizes()}")
row = [pv.get(n) for n in ("btn_preview", "btn_detach", "lbl_view", "btn_ctl_panel")]
at = [b.mapTo(w, b.rect().center()) for b in row]
check("6f2 the buttons are in one row above the picture", [p.x() for p in at] == sorted(p.x() for p in at) and max(p.y() for p in at) - min(p.y() for p in at) < 3
      and at[0].y() < lbl.mapTo(w, lbl.rect().topLeft()).y(), str(at))
places = [b.geometry() for b in row]
pv.get("btn_ctl_panel").click()
settle()
check("6g the button hides the camera controls: the picture has the whole width", controls.isHidden() and lbl.width() == split.width()
      and pv.get("btn_ctl_panel").text().startswith("Show"), f"{lbl.width()} {split.width()}")
check("6g2 and the buttons stay where they are", [b.geometry() for b in row] == places, f"{places} {[b.geometry() for b in row]}")
w.close()
w, _sizes = offered([Screen(1920, 1080, 1.0)])
w.resize(1400, 900)
settle()
pv, split, controls, lbl = w.preview, w.preview.get("split_preview"), w.preview.get("grp_ctl"), w.preview.get("lbl_picture")
check("6h that is remembered", controls.isHidden() and lbl.width() == split.width() and pv.get("btn_ctl_panel").text().startswith("Show"))
pv.get("btn_ctl_panel").click()
settle()
check("6i the controls come back, as wide as before", not controls.isHidden() and split.sizes()[1] == wide + 150, f"{split.sizes()} {wide}")
w.close()
w, _sizes = offered([Screen(1920, 1080, 1.0)])
w.resize(1400, 900)
settle()
split, lbl = w.preview.get("split_preview"), w.preview.get("lbl_picture")
check("6j and so the next time", abs(split.sizes()[1] - wide - 150) <= 1, f"{split.sizes()} {wide}")
w.resize(1600, 900)
settle()
check("6k a wider window makes the picture wider, not the controls", abs(split.sizes()[1] - wide - 150) <= 1, str(split.sizes()))
pv, controls = w.preview, w.preview.get("grp_ctl")
pv.get("btn_ctl_panel").click()                          # (hidden)
w.resize(300, 800)                                       # as narrow as it can be
settle()
widths, tab, asked, count = [w.width()], w.tabs.currentWidget(), [], pv.keep_room
pv.keep_room = lambda: (asked.append(1), count())
for what in [pv.get("btn_ctl_panel"), *pv.folds.values(), pv.get("btn_ctl_panel"), pv.get("btn_ctl_panel"), *pv.folds.values()]:
    what.click()                                         # (shown, the groups closed, hidden, shown, the groups opened)
    settle()
    widths.append(w.width() if tab.horizontalScrollBar().maximum() == 0 else "cut off")
check("6h2 the controls and their groups are shown and hidden: the window keeps its width, and nothing is cut off", len(set(widths)) == 1, str(widths))
del asked[:]
pump(0.5)
check("6h3 and nothing is measured again and again", len(asked) < 3 and not controls.isHidden(), str(len(asked)))
w.resize(1600, 900)
settle()
# the groups of the camera controls: a click on the title closes or opens them
pv, controls = w.preview, w.preview.get("grp_ctl")
heads, shown = pv.folds, lambda *names: [pv.get(n).isVisible() for n in names]
inside = ("cfg_zoom_mode", "cfg_flip_h", "cfg_autofocus")
where = [pv.get(n).y() for n in ("grp_flip", "grp_focus", "grp_zoom")]
check("6l three groups, only Flip open at first, and Zoom and pan is the last one", list(heads) == ["grp_flip", "grp_focus", "grp_zoom"] and shown(*inside) == [False, True, False] and where == sorted(where)
      and [h.text() for h in heads.values()] == ["Flip", "Focus", "Zoom and pan"], f"{list(heads)} {shown(*inside)} {where}")
tall = lbl.height()
for h in heads.values():
    h.setChecked(True)
settle()
check("6l1 opening them leaves the picture as it is", lbl.height() == tall and shown(*inside) == [True] * 3, f"{tall} {lbl.height()}")
high = controls.minimumHeight()
QTest.mouseClick(heads["grp_zoom"], Qt.LeftButton)
clicked = heads["grp_zoom"].hasFocus()
heads["grp_focus"].setFocus(Qt.TabFocusReason)
settle()
picture = heads["grp_focus"].grab().toImage()
edge = {picture.pixelColor(x, 1).name() for x in range(20, picture.width() - 20)}
check("6l2 a title that was clicked is not marked, and one that was reached with Tab has no blue border", not clicked and heads["grp_focus"].hasFocus() and len(edge) == 1
      and edge != {"#2563eb"} and picture.pixelColor(picture.width() // 2, 0).name() in edge, f"{clicked} {edge}")
QTest.keyClick(heads["grp_focus"], Qt.Key_Space)
settle()
check("6m a click, or the space bar, closes a group: only its title is left", shown(*inside) == [False, True, False] and pv.get("grp_zoom").height() < 50, f"{shown(*inside)} {pv.get('grp_zoom').height()}")
check("6n and the panel needs less height", controls.minimumHeight() < high - 150, f"{high} {controls.minimumHeight()}")
pv.engine()._detect_zoom()                               # (it shows and hides sliders of a closed group)
settle()
check("6o a closed group stays closed when the program changes what is in it", shown(*inside) == [False, True, False], str(shown(*inside)))
QTest.mouseClick(heads["grp_flip"], Qt.LeftButton)
settle()
least = controls.minimumHeight()
check("6p all of them closed", shown(*inside) == [False] * 3 and least < high - 250, f"{high} {least}")
QTest.mouseClick(heads["grp_flip"], Qt.LeftButton)
w.reload_ui("preview")
settle()
pv = w.preview
check("6q what is closed is remembered", [n for n, h in pv.folds.items() if not h.isChecked()] == ["grp_focus", "grp_zoom"] and shown(*inside) == [False, True, False], str(shown(*inside)))
for h in pv.folds.values():
    h.setChecked(True)
settle()
check("6r and everything can be opened again", shown(*inside) == [True] * 3 and pv.get("grp_ctl").minimumHeight() >= high - 2, f"{high} {pv.get('grp_ctl').minimumHeight()}")
lbl = w.preview.get("lbl_picture")
w.preview.show_text("Preview off")
check("6d a message has its dark background again", "#111111" in lbl.styleSheet() and lbl.text() == "Preview off")
w.close()

# every tab is there, whatever cameras the preset that is loaded first has (the Preview tab is made before the others)
two = json.dumps([{"on": True, "dev": "CamB", "res": "Auto", "fps": "Auto"}])
for name, preset in (("Camera 1", {}), ("only Camera 2", {"cam1_on": False, "xcams": two}), ("both", {"xcams": two}), ("no camera", {"cam1_on": False})):
    w = make(preset)
    w.nav.buttons["video"].click()
    w.nav.buttons["preview"].click()
    check(f"7 the Preview tab opens with {name}", len(w.pages) == len(w.TABS) and w.preview is not None and w.tabs.currentWidget() is w.preview.widget
          and not any("Could not load" in x for x in w.log_lines), f"{list(w.pages)} {w.log_lines[-3:]}")
    w.close()

print("\n" + ("ALL QT PREVIEW PASSED" if not fails else f"{len(fails)} FAILED: {fails}"))
sys.exit(1 if fails else 0)
