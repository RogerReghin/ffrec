"""What the Preview tab shows: the whole video, or one camera alone, during the live preview, the camera test and a recording. ffmpeg makes the
pictures, from cameras of one color: Camera 1 is red, Camera 2 is green."""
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
    from PySide6.QtWidgets import QApplication
except ImportError:
    print("SKIP: PySide6 is not installed")
    sys.exit(0)
if not shutil.which("ffmpeg"):
    print("SKIP: ffmpeg is needed")
    sys.exit(0)
import ffrec_qt as q

fails = []


def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  [{extra}]" if (extra and not cond) else ""))
    if not cond:
        fails.append(name)


app = QApplication.instance() or QApplication([])
core = q.load_core()
tmp = Path(tempfile.mkdtemp(prefix="ffrec_qt_view_"))
PRES = tmp / "presets.json"
q.use_presets_file(core, PRES)
core.list_cameras = lambda: [("CamA", "/dev/video0"), ("CamB", "/dev/video2")]
core.list_screens = lambda *a, **k: []
core.detect_modes = lambda d: {"640x480": [30, 15], "320x240": [30, 15]} if d == "/dev/video0" else {"640x360": [30, 15]}
core.list_microphones = lambda: [(core.DEFAULT_MIC, "default")]
core.detect_caps = lambda dev, screen=False: {"hw_zoom": None, "hw_pan": {"pan_x": None, "pan_y": None},
                                              "hw_flip": {"flip_h": False, "flip_v": False}, "hw_af": None, "hw_focus": None}
COLOR = {"/dev/video0": "red", "/dev/video2": "lime"}
CAM2 = json.dumps([{"on": True, "dev": "CamB", "res": "Auto", "fps": "Auto"}])
WHOLE = "Whole video (the complete layout)"


def fake(cmd):
    """The same command with cameras made by ffmpeg."""
    out, i = [], 0
    while i < len(cmd):
        if cmd[i:i + 2] == ["-f", "v4l2"]:
            j = cmd.index("-i", i)
            size, rate = (cmd[cmd.index(o, i) + 1] for o in ("-video_size", "-framerate"))
            out += ["-re", "-f", "lavfi", "-i", f"color=c={COLOR[cmd[j + 1]]}:size={size}:rate={rate}"]
            i = j + 2
        else:
            out.append(cmd[i])
            i += 1
    return out


def pump(seconds, until=None):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        if until is not None and until():
            return True
        time.sleep(0.02)
    return bool(until()) if until else None


def make(**settings):
    base = {"folder": str(tmp / "videos"), "hw": False, "res": "640x480", "fps": "30", "audio": False, "auto_sync": False, "xcams": CAM2,
            "layout": core.LAYOUT_SIDE}
    PRES.write_text(json.dumps({"current": "P", "presets": {"P": {**base, **settings}, "Q": {**base, "preview_cam": 2}, "Odd": {**base, "preview_cam": "x"}}}))
    w = q.Window(core, q.DEFAULT_UI_DIR, "P", watch=False)
    w.engine.messagebox.silent = True
    w.starts = []
    real = w.engine._spawn

    def spawn(cmd, *a, **kw):
        w.starts.append(cmd)
        return real(fake(cmd), *a, **kw)
    w.engine._spawn = spawn
    w.show()
    pump(0.8)
    return w


def colors(label):
    """The colors at the left and the right side of the picture that is shown."""
    pm = label.pixmap()
    if pm.isNull():
        return label.text()
    img, out = pm.toImage(), []
    for x in (0.25, 0.75):
        c = img.pixelColor(int(img.width() * x), img.height() // 2)
        out.append("red" if c.red() > 200 and c.green() < 80 else "green" if c.green() > 200 and c.red() < 80 else "other")
    return tuple(out)


def menu(w):
    m = w.preview.get("btn_view").menu()
    m.aboutToShow.emit()
    return m.actions()


def tab(w):
    return colors(w.preview.get("lbl_picture"))


def shows(w, want, seconds=10):
    return pump(seconds, lambda: tab(w) == want)


title = lambda w: w.preview.get("lbl_view").toolTip()
BOTH, RED, GREEN = ("red", "green"), ("red", "red"), ("green", "green")

# ------------------------------------------------------------------ 1. the choice
w = make()
e, pv = w.engine, w.preview
check("1a the whole video at first, and the title says so", title(w) == WHOLE and e.view_cam() is None, title(w))
acts = menu(w)
check("1b the menu has the whole video and every camera", [a.text() for a in acts] == [WHOLE, "Camera 1 – CamA", "Camera 2 – CamB"]
      and [a.isChecked() for a in acts] == [True, False, False] and all(a.isEnabled() for a in acts), str([a.text() for a in acts]))
acts[2].trigger()
check("1c choosing a camera changes the title, and starts nothing", title(w) == "Camera 2 – CamB" and not w.starts and tab(w) == "Preview off", f"{title(w)} {tab(w)}")
menu(w)[0].trigger()
pv.get("btn_preview").click()
check("1d the live preview shows both cameras", shows(w, BOTH), str(tab(w)))
check("1e and makes no other picture", len(w.starts) == 1 and not e._cam_readers)

# ------------------------------------------------------------------ 2. one camera, in the live preview
menu(w)[2].trigger()
check("2a Camera 2 alone", shows(w, GREEN), str(tab(w)))
check("2b the preview started again once for it", len(w.starts) == 2, str(len(w.starts)))
pump(1)
pm = pv.get("lbl_picture").pixmap()
check("2c it has the proportions of that camera (16:9, Camera 1 is 4:3)", abs(pm.width() / pm.height() - 16 / 9) < 0.05, f"{pm.width()}x{pm.height()}")
n = len(w.starts)
menu(w)[0].trigger()
check("2d back to the whole video at once, without a new start", tab(w) == BOTH and title(w) == WHOLE and len(w.starts) == n, str(tab(w)))
menu(w)[2].trigger()
check("2e and to the same camera again too", tab(w) == GREEN and len(w.starts) == n, str(tab(w)))
pump(1.2)
check("2f the size does not make it start over and over", len(w.starts) <= n + 1, f"{n} {len(w.starts)}")
menu(w)[1].trigger()
check("2g Camera 1 alone", shows(w, RED) and title(w) == "Camera 1 – CamA", str(tab(w)))

# ------------------------------------------------------------------ 3. together with the detached windows
e.toggle_detach()
win = e._pv_win
check("3a the whole video in its own window, Camera 1 in the tab", pump(10, lambda: colors(win.label) == BOTH) and shows(w, RED), f"{colors(win.label)} {tab(w)}")
menu(w)[0].trigger()
check("3b the whole video is in its window, and the tab says so", "own window" in str(tab(w)), str(tab(w)))
menu(w)[2].trigger()
e.toggle_cam_window(1)
check("3c Camera 2 in the tab and in its own window", pump(10, lambda: 1 in e.cam_win and colors(e.cam_win[1]["win"].label) == GREEN) and shows(w, GREEN), str(tab(w)))
e.toggle_detach()
check("3d putting the whole video back leaves the camera in the tab", e._pv_win is None and shows(w, GREEN), str(tab(w)))
e.toggle_cam_window(1)
check("3e closing its window too", 1 not in e.cam_win and shows(w, GREEN), str(tab(w)))

# ------------------------------------------------------------------ 4. cameras that come and go, presets
w.video.get("cfg_cam2_on").setChecked(False)
check("4a its camera is switched off: the picture that is left", shows(w, RED) and title(w) == "Camera 1 – CamA" and not pv.get("btn_view").isEnabled(), f"{tab(w)} {title(w)}")
w.video.get("cfg_cam2_on").setChecked(True)
check("4b and back with it", shows(w, GREEN) and title(w) == "Camera 2 – CamB" and pv.get("btn_view").isEnabled(), f"{tab(w)} {title(w)}")
menu(w)[0].trigger()
shows(w, BOTH)
w.load_preset("Q")
check("4c every preset has its own choice, also while the preview runs", shows(w, GREEN) and title(w) == "Camera 2 – CamB", f"{tab(w)} {title(w)}")
w.load_preset("P")
check("4d and the whole video was kept in the other", shows(w, BOTH) and title(w) == WHOLE, f"{tab(w)} {title(w)}")
w.load_preset("Odd")
check("4e a value that makes no sense is the whole video", w.cfg["preview_cam"] == 0 and title(w) == WHOLE, str(w.cfg["preview_cam"]))
w.load_preset("P")
shows(w, BOTH)
menu(w)[2].trigger()
shows(w, GREEN)
w.preview.get("btn_preview").click()
pump(0.5)
check("4f when the preview stops, the tab says so", tab(w) == "Preview off" and title(w) == "Camera 2 – CamB", str(tab(w)))

# ------------------------------------------------------------------ 5. the camera test shows the tested camera
w.preview.ctl = 0
w.preview.get("btn_test").click()
check("5a the test of Camera 1, while Camera 2 is chosen", shows(w, RED) and title(w) == "Camera 1 – CamA", f"{tab(w)} {title(w)}")
check("5b no other picture can be chosen then", not w.preview.get("btn_view").isEnabled())
pump(20, lambda: e.test_proc is None)
pump(0.3)
check("5c its last picture stays, with the right name", tab(w) == RED and title(w) == "Camera 1 – CamA" and w.preview.get("btn_view").isEnabled(), f"{tab(w)} {title(w)}")

# ------------------------------------------------------------------ 6. a recording
w.controls.get("btn_start").click()
check("6a a recording shows the chosen camera", shows(w, GREEN) and e.proc is not None and title(w) == "Camera 2 – CamB", f"{tab(w)} {title(w)}")
acts = menu(w)
check("6b only the pictures that ffmpeg makes can be chosen now", [a.isEnabled() for a in acts] == [True, False, True] and "next" in acts[1].toolTip(), str([a.isEnabled() for a in acts]))
n = len(w.starts)
acts[0].trigger()
check("6c the whole video, during the recording", shows(w, BOTH, 3), str(tab(w)))
menu(w)[2].trigger()
check("6d and the camera again, without touching the recording", shows(w, GREEN, 3) and len(w.starts) == n and e.proc.poll() is None, str(tab(w)))
w.cfg["stop_delay"] = 0
w.controls.get("btn_stop").click()
pump(30, lambda: e.proc is None)
pump(0.5)
img = tmp / "one.png"
subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(e.last_saved or e.out_path), "-frames:v", "1", str(img)], check=False)
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QLabel
film = QLabel()
film.setPixmap(QPixmap(str(img)))
check("6e the file has both cameras, whatever the tab showed", colors(film) == BOTH, str(colors(film)))
w.preview.get("cfg_rec_preview").setChecked(False)
n = len(w.starts)
w.controls.get("btn_start").click()
pump(10, lambda: e.proc is not None)
check("6f without a preview while recording, no picture is made for the tab", len(w.starts) == n + 1 and not e._cam_readers and "[cp" not in " ".join(w.starts[-1]))
w.controls.get("btn_stop").click()
pump(30, lambda: e.proc is None)
w.save_current()
check("6g the choice is saved in the preset", json.loads(PRES.read_text())["presets"]["P"]["preview_cam"] == 2)
w.close()

# ------------------------------------------------------------------ 7. the background by itself: a video and a picture
blue, yellow = tmp / "blue.mp4", tmp / "yellow.png"
for path, color, more in ((blue, "blue", ["-t", "2"]), (yellow, "yellow", ["-frames:v", "1"])):
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", f"color={color}:s=640x480:r=15", *more, "-pix_fmt", "yuv420p" if path == blue else "rgb24", str(path)], check=True)


def hue(label):
    pm = label.pixmap()
    if pm.isNull():
        return label.text()
    c = pm.toImage().pixelColor(pm.width() // 2, pm.height() // 2)
    return "blue" if c.blue() > 200 and c.red() < 80 else "yellow" if c.red() > 200 and c.green() > 200 and c.blue() < 80 else c.name()


for path, want in ((blue, "blue"), (yellow, "yellow")):
    w = make(layout=core.LAYOUT_BG, bg_image=str(path), bg_size="1280x720", xcams="[]", stop_delay=0)
    e, pv = w.engine, w.preview
    panel = pv.get("lbl_picture")
    acts = menu(w)
    check(f"7a {want}: with one camera, the background can be chosen", [a.text() for a in acts] == [WHOLE, "Camera 1 – CamA", "Background"] and pv.get("btn_view").isEnabled(), str([a.text() for a in acts]))
    acts[2].trigger()
    pv.get("btn_preview").click()
    check(f"7b {want}: it is shown alone, and the title says so", pump(10, lambda: hue(panel) == want) and title(w) == "Background", f"{hue(panel)} {title(w)}")
    pump(1)
    pump(10, lambda: hue(panel) == want)         # (the first picture can change the size of the panel, and then the preview starts again)
    pm = panel.pixmap()
    check(f"7c {want}: with its own proportions (4:3, the video is 16:9)", not pm.isNull() and abs(pm.width() / pm.height() - 4 / 3) < 0.05, f"{pm.width()}x{pm.height()}")
    if path == blue:
        seen, show = [], pv.show_frame
        pv.show_frame = lambda img: (seen.append(time.time()), show(img))
        pump(4)
        check("7d a video goes on, also after its end", len(seen) > 40 and max(b - a for a, b in zip(seen, seen[1:])) < 0.8, str(len(seen)))
    m = pv.get("btn_detach").menu()
    m.aboutToShow.emit()
    check(f"7e {want}: it can be detached", [a.text() for a in m.actions()] == ["Detach camera 1", "Detach background"], str([a.text() for a in m.actions()]))
    m.actions()[1].trigger()
    check(f"7f {want}: in its own window and in the tab", pump(10, lambda: core.BEHIND in e.cam_win and hue(e.cam_win[core.BEHIND]["win"].label) == want and hue(panel) == want), hue(panel))
    check(f"7g {want}: its window has a name", "background" in e.cam_win[core.BEHIND]["win"].windowTitle())
    pv.get("btn_preview").click()
    pump(0.3)
    w.controls.get("btn_start").click()
    check(f"7h {want}: in a recording", pump(10, lambda: hue(panel) == want and hue(e.cam_win[core.BEHIND]["win"].label) == want) and e.proc is not None, hue(panel))
    pump(1.5)
    w.controls.get("btn_stop").click()
    pump(30, lambda: e.proc is None)
    check(f"7i {want}: and the recording is complete", bool(e.last_saved) and os.path.getsize(e.last_saved) > 1000, str(w.log_lines[-4:]))
    w.video.set_value("bg_image", "")
    w.video.changed.emit()
    pump(0.3)
    check(f"7j {want}: without a background its window closes, and the tab shows the whole video", not e.cam_win and title(w) == WHOLE and not pv.get("btn_view").isEnabled(), f"{list(e.cam_win)} {title(w)}")
    w.close()

# ------------------------------------------------------------------ 8. a window for every camera at once
w = make()
e, pv = w.engine, w.preview
pv.get("btn_preview").click()
shows(w, BOTH)
m = pv.get("btn_detach").menu()


def detach(text=None):
    """What the menu offers, and a click on `text`."""
    m.aboutToShow.emit()
    acts = {a.text(): a for a in m.actions() if a.text()}
    offer = [(t, a.isEnabled()) for t, a in acts.items()]
    if text:
        acts[text].trigger()
    return offer


n = len(w.starts)
detach("Detach all cameras")
check("8a every camera gets a window, and the preview starts again only once", sorted(e.cam_win) == [0, 1] and len(w.starts) == n + 1, f"{list(e.cam_win)} {len(w.starts) - n}")
check("8b with their pictures", pump(10, lambda: [colors(e.cam_win[i]["win"].label) for i in (0, 1)] == [RED, GREEN]) and shows(w, BOTH) and e._pv_win is None, str(tab(w)))
n = len(w.starts)
offer = detach("Attach all cameras")
check("8c then the menu offers to attach them all", offer[0] == ("Attach all cameras", True) and not e.cam_win and len(w.starts) == n + 1, str(offer))
detach("Detach camera 2")
first = e.cam_win[1]["win"]
detach("Detach all cameras")
check("8d with one window open, only the other one is opened", sorted(e.cam_win) == [0, 1] and e.cam_win[1]["win"] is first)
pv.get("btn_preview").click()
w.cfg["stop_delay"] = 0
w.controls.get("btn_start").click()
pump(10, lambda: e.proc is not None)
pump(1)
check("8e they stay open during a recording", detach()[0] == ("Attach all cameras", False))
w.controls.get("btn_stop").click()
pump(30, lambda: e.proc is None)
check("8f and can be closed after it", detach("Attach all cameras")[0] == ("Attach all cameras", True) and not e.cam_win)
w.close()

print("\n" + ("ALL VIEW CHECKS PASSED" if not fails else f"{len(fails)} FAILED: {fails}"))
sys.exit(1 if fails else 0)
