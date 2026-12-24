"""Capturing an area of the screen: how it is made to fit, the window it is selected in, and that a recording and the
preview have exactly that part of the picture. The shared Wayland screen is a test picture from GStreamer."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "qt"))
try:
    from PySide6.QtCore import QPoint, Qt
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
tmp = Path(tempfile.mkdtemp(prefix="ffrec_area_"))
PRES = tmp / "presets.json"
q.use_presets_file(core, PRES)
core.list_cameras = lambda: [("CamA", "/dev/video0"), ("CamB", "/dev/video2")]
core.list_screens = lambda *a, **k: [("Screen X", "screen:x11:1920x1080+100+50"), ("Screen W", "screen:wayland")]
core.detect_modes = lambda d: {"640x480": [30], "320x240": [30]}
core.list_microphones = lambda: [(core.DEFAULT_MIC, "default")]
core.detect_caps = lambda dev, screen=False: {"hw_zoom": None, "hw_pan": {"pan_x": None, "pan_y": None},
                                              "hw_flip": {"flip_h": False, "flip_v": False}, "hw_af": None, "hw_focus": None}


def pump(seconds, until=None):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        if until is not None and until():
            return True
        time.sleep(0.02)
    return until() if until else None


def make(**preset):
    base = {"folder": str(tmp / "out"), "hw": False, "device": "Screen X", "res": "1280x720", "fps": "30", "stop_delay": 0, "rec_preview": False, "audio": False}
    PRES.write_text(json.dumps({"current": "P", "presets": {"P": {**base, **preset}, "Q": base}}))
    w = q.Window(core, q.DEFAULT_UI_DIR, "P", watch=False)
    w.engine.messagebox.silent = True
    w.show()
    app.processEvents()
    return w


# ------------------------------------------------------------------ 1. made to fit
fit = core.fit_area
for name, args, want in (("a good one is kept", ((100, 50, 800, 600), 1920, 1080), (100, 50, 800, 600)),
                         ("the width in 8s, the rest even", ((101, 51, 805, 601), 1920, 1080), (100, 50, 800, 600)),
                         ("moved inside", ((1900, 1000, 800, 600), 1920, 1080), (1120, 480, 800, 600)),
                         ("not larger than the screen", ((0, 0, 5000, 4000), 1920, 1080), (0, 0, 1920, 1080)),
                         ("not too small", ((5, 5, 3, 3), 1920, 1080), (4, 4, 128, 128)),
                         ("16:9", ((0, 0, 1280, 100), 1920, 1080, 16 / 9), (0, 0, 1280, 720)),
                         ("vertical, limited by the height", ((0, 0, 1900, 100), 1920, 1080, 9 / 16), (0, 0, 600, 1066))):
    check(f"1a {name}", fit(*args) == want, str(fit(*args)))
check("1b nonsense in the preset is no area", [core.read_area(t) for t in ("", "1,2", "a,b,c,d", None)] == [None] * 4 and core.read_area("1,2,3,4") == (1, 2, 3, 4))

# ------------------------------------------------------------------ 2. X11, and what follows from an area
w = make()
e, pv = w.engine, w.preview
cmd = lambda: list(map(str, e.build_command(str(tmp / "o.mp4"))))
after = lambda c, opt: c[c.index(opt) + 1]
whole = cmd()
check("2a the whole screen", after(whole, "-video_size") == "1920x1080" and any(a.endswith("+100,50") for a in whole))
e.set_area((200, 100, 640, 480))
c = cmd()
check("2b only the area is read, at its place on the desktop", after(c, "-video_size") == "640x480" and any(a.endswith("+300,150") for a in c), str(c))
res = w.video.get("cfg_res")
check("2c the resolution is that of the area", w.cfg["res"] == "Auto" and e.screen_out() == (640, 480) and "640x480" in [res.itemText(i) for i in range(res.count())])
check("2d the tab says it", "640x480 at 200, 100" in pv.get("lbl_area_note").text() and pv.get("lbl_area_note").isVisible())
check("2e the preview has the proportions of the area", abs(e._preview_dims()[0] / e._preview_dims()[1] - 4 / 3) < .02, str(e._preview_dims()))
w.load_preset("Q")
check("2f another preset has the whole screen", after(cmd(), "-video_size") == "1920x1080" and pv is not None)
w.load_preset("P")
check("2g and this one still its area", after(cmd(), "-video_size") == "640x480")
e.set_area(None)
check("2h the whole screen again, with the resolution of before", cmd() == whole and w.cfg["res"] == "1280x720" and not w.preview.get("lbl_area_note").isVisible(), w.cfg["res"])
w.cfg["area"] = "1800,1000,640,480"
check("2i an area that does not fit is moved inside", after(cmd(), "-video_size") == "640x480" and any(a.endswith("+1380,650") for a in cmd()))
w.cfg["area"] = ""
check("2j the button is there for a screen", w.preview.get("btn_area").isVisible() and w.preview.get("btn_area").isEnabled() and not w.preview.get("btn_reselect").isVisible())
w.cfg["area"] = "0,0,640,480"
w.video.get("cfg_device").setCurrentText("CamA")
check("2k not for a camera, and a camera is not cut", not w.preview.get("btn_area").isVisible() and "x11grab" not in cmd() and after(cmd(), "-video_size") in ("640x480", "320x240"))
w.close()

# ------------------------------------------------------------------ 3. the window
w = make()
e = w.engine
taken = []


def grab(done):
    taken.append(1)
    img = QImage(1920, 1080, QImage.Format_RGB888)
    img.fill(Qt.darkGreen)
    done(1920, 1080, bytes(img.constBits()))
    return True


e.grab_screen = grab
w.preview.get("btn_area").click()
dlg = e.area_win
check("3a the button opens the window with the picture", dlg is not None and dlg.widget.isVisible() and not dlg.view.pic.isNull() and not dlg.problems, str(dlg and dlg.problems))
pump(0.2)
view, spins = dlg.view, dlg.spins
numbers = lambda: tuple(s.value() for s in spins)


def at(x, y):
    box, k = view.frame()
    return QPoint(round(box.x() + x * k), round(box.y() + y * k))


def drag(x0, y0, x1, y1):
    QTest.mousePress(view, Qt.LeftButton, Qt.NoModifier, at(x0, y0))
    QTest.mouseMove(view, at((x0 + x1) / 2, (y0 + y1) / 2))
    QTest.mouseMove(view, at(x1, y1))
    QTest.mouseRelease(view, Qt.LeftButton, Qt.NoModifier, at(x1, y1))


near = lambda got, want, by=12: all(abs(a - b) <= by for a, b in zip(got, want))
drag(400, 200, 1200, 800)
check("3b a rectangle is drawn, the numbers follow", near(view.area, (400, 200, 800, 600)) and numbers() == view.area, f"{view.area} {numbers()}")
drag(1200, 800, 1000, 700)
check("3c a corner resizes it", near(view.area, (400, 200, 600, 500)), str(view.area))
drag(400, 450, 300, 450)
check("3d the left edge: the right one stays", near(view.area, (300, 200, 700, 500)), str(view.area))
drag(600, 400, 700, 500)
check("3e inside it: moved", near(view.area, (400, 300, 700, 500)), str(view.area))
drag(600, 500, 5000, 5000)
check("3f not out of the screen", view.area[0] + view.area[2] <= 1920 and view.area[1] + view.area[3] <= 1080 and near(view.area[2:], (700, 500)), str(view.area))
drag(300, 100, 100, 50)
check("3g a new one, drawn to the left and up", near(view.area[:2], (100, 50)) or view.area[2:] == (200, 128), str(view.area))
dlg.shape.setCurrentText("16:9")
check("3h a fixed shape", abs(view.area[2] / view.area[3] - 16 / 9) < .03, str(view.area))
drag(1000, 1000, 200, 300)
check("3i drawing keeps it", abs(view.area[2] / view.area[3] - 16 / 9) < .02 and view.area[2] > 600, str(view.area))
spins[3].setValue(720)
check("3j the height typed: the width follows", numbers()[2:] == (1280, 720) == view.area[2:], str(numbers()))
dlg.shape.setCurrentText("Free")
for s, v in zip(spins, (320, 180, 800, 600)):
    s.setValue(v)
check("3k typed numbers", view.area == (320, 180, 800, 600), str(view.area))
view.set_area((0, 0, 1920, 1080))
spins[0].setValue(600)
spins[1].setValue(300)
check("3k2 X and Y typed first: the area gets smaller", view.area == (600, 300, 1320, 780), str(view.area))
view.set_area((320, 180, 800, 600))
dlg.get("btn_area_use").click()
check("3l Use this area", w.cfg["area"] == "320,180,800,600" and e.area_win is None and w.cfg["res"] == "Auto")
w.preview.get("btn_area").click()
check("3m opened again it shows the area", e.area_win.view.area == (320, 180, 800, 600), str(e.area_win.view.area))
e.area_win.get("btn_area_cancel").click()
check("3n Cancel changes nothing", w.cfg["area"] == "320,180,800,600" and e.area_win is None)
w.preview.get("btn_area").click()
n = len(taken)
again = e.area_win.get("btn_area_again")
again.click()
check("3o New picture counts down", not again.isEnabled() and len(taken) == n)
check("3p and takes one, the area stays", pump(5, lambda: len(taken) == n + 1) and again.isEnabled() and e.area_win.view.area == (320, 180, 800, 600))
e.area_win.get("btn_area_whole").click()
check("3q Whole screen", w.cfg["area"] == "" and w.cfg["res"] == "1280x720" and e.area_win is None)
w.preview.get("btn_area").click()
w.close()
pump(0.2)
check("3r the window closes with the main window", e.area_win is None)

# ------------------------------------------------------------------ 4. a shared Wayland screen: exactly that part is recorded
if not shutil.which("gst-launch-1.0") or subprocess.run(["gst-inspect-1.0", "videotestsrc"], capture_output=True).returncode:
    print("     (part 4 needs GStreamer with videotestsrc)")
else:
    real_feeder, real_which, real_run = core.feeder_cmd, shutil.which, subprocess.run
    feeds, answers = [], []

    def feeder(feed, fps):
        feeds.append(dict(feed))
        c = real_feeder(feed, fps)
        return c[:c.index("pipewiresrc")] + ["videotestsrc", "is-live=true", "pattern=smpte", "!", "video/x-raw,format=BGRx,width=1280,height=720,framerate=30/1"] + c[c.index("!"):]

    class Portal:
        revoked = False

        def start(self, token=""):
            if answers:
                raise RuntimeError(answers.pop())
            return {"fd": os.open(os.devnull, os.O_RDONLY), "node": 1, "w": 1280, "h": 720, "token": "T"}

        def close(self):
            pass

    class Inspect:
        returncode, stdout, stderr = 0, "keepalive-time", ""

    core.feeder_cmd, core.ScreenPortal, core.probe_stream = feeder, Portal, lambda *a: None
    core.shutil.which = lambda n, *a, **k: "/usr/bin/" + n if n.startswith("gst-") else real_which(n, *a, **k)
    core.subprocess.run = lambda c, *a, **k: Inspect if isinstance(c, list) and c[:1] == ["gst-inspect-1.0"] else real_run(c, *a, **k)
    w = make(device="Screen W", res="Auto", template="part", quality=10)
    e, pv = w.engine, w.preview
    check("4a both buttons are there, side by side", pv.get("btn_area").isVisible() and pv.get("btn_reselect").isVisible()
          and pv.get("btn_area").y() == pv.get("btn_reselect").y() and pv.get("btn_area").x() > pv.get("btn_reselect").x())
    pv.get("btn_area").click()
    ok = pump(15, lambda: e.area_win is not None and not e.area_win.view.pic.isNull())
    check("4b a picture of the shared screen arrives", bool(ok) and e.area_win.view.size_px == (1280, 720), str(w.log_lines[-4:]))
    screen = e.area_win.view.pic.toImage().convertToFormat(QImage.Format_RGB888)
    for s, v in zip(e.area_win.spins, (300, 380, 640, 300)):
        s.setValue(v)
    e.area_win.get("btn_area_use").click()
    area = core.read_area(w.cfg["area"])

    def differs(img):
        """How much a picture differs from that part of the screen, on average (0 to 255)."""
        part = screen.copy(*area)
        img = img.convertToFormat(QImage.Format_RGB888)
        if (img.width(), img.height()) != area[2:]:
            img = img.scaled(area[2], area[3], Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        ds = []
        for y in range(5, area[3], 23):
            for x in range(5, area[2], 17):
                a, b = part.pixelColor(x, y), img.pixelColor(x, y)
                ds.append(abs(a.red() - b.red()) + abs(a.green() - b.green()) + abs(a.blue() - b.blue()))
        return sum(ds) / len(ds) / 3

    e.start()
    pump(15, lambda: e.proc is not None)
    pump(2)
    pv.refresh()
    check("4c while recording it cannot be changed", not pv.get("btn_area").isEnabled() and e.grab_screen(lambda *a: None) is False)
    e.set_area(None)                             # its window was still open, for example
    check("4c2 not from its window either", core.read_area(w.cfg["area"]) == area)
    e.stop()
    pump(20, lambda: e.proc is None)
    f = tmp / "out" / "part.mp4"
    png = tmp / "part.png"
    real_run(["ffmpeg", "-v", "error", "-y", "-ss", "0.5", "-i", str(f), "-frames:v", "1", str(png)])
    got = QImage(str(png))
    check("4d the recording has the size of the area", (got.width(), got.height()) == area[2:] == (640, 300), f"{got.size()} {area} {w.log_lines[-5:]}")
    check("4e and exactly that part of the screen", not got.isNull() and differs(got) < 8, str(differs(got) if not got.isNull() else ""))
    check("4f it was cut before ffmpeg", feeds[-1].get("crop") == (300, 380, 340, 40), str(feeds[-1]))
    check("4g the log says it", any("Only an area of the screen is captured: 640x300 at 300, 380" in x for x in w.log_lines))
    pump(1)
    pv.get("btn_preview").click()
    pump(15, lambda: e._photo is not None)
    check("4h the preview shows the same part", e._photo is not None and differs(e._photo) < 16, str(e._photo and differs(e._photo)))
    pv.get("btn_area").click()
    ok = pump(15, lambda: e.area_win is not None)
    check("4i while the preview is on: a picture of the whole screen", bool(ok) and e.area_win.view.pic.width() == 1280 and e.area_win.view.area == area)
    e.area_win.get("btn_area_cancel").click()
    check("4j and the preview goes on", pump(15, lambda: e.preview_proc is not None and e._photo is not None) and feeds[-1].get("crop") == (300, 380, 340, 40), str(w.log_lines[-4:]))
    pv.get("btn_preview").click()
    pump(0.5)
    answers.append("Screen sharing was cancelled.")
    pv.get("btn_area").click()
    pump(10, lambda: not e._feed_job)
    check("4k sharing cancelled: no window, the area stays", e.area_win is None and w.cfg["area"] == "300,380,640,300" and not e._whole and pv.get("btn_area").isEnabled(), str(w.log_lines[-3:]))
    pv.get("btn_reselect").click()
    pump(15, lambda: e.preview_proc is not None)
    check("4l Choose what to share: something else, so the area is off", w.cfg["area"] == "" and not any(feeds[-1].get("crop") or ()), str(feeds[-1]))
    w.close()

print("\n" + ("ALL AREA PASSED" if not fails else f"{len(fails)} FAILED: {fails}"))
sys.exit(1 if fails else 0)
