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


def arrow(w):
    """Can the arrow of Start preview be used?"""
    b = w.preview.get("btn_preview")
    return b.isEnabled() and b.menu() is not None and b.property("empty") is False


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
    m = w.preview.get("btn_preview").menu()
    m.aboutToShow.emit()
    return m.actions()


def tab(w):
    return colors(w.preview.get("lbl_picture"))


def shows(w, want, seconds=10):
    return pump(seconds, lambda: tab(w) == want)


SAYS = "Previewing: "
title = lambda w: w.preview.get("lbl_view").toolTip().removeprefix(SAYS)
BOTH, RED, GREEN = ("red", "green"), ("red", "red"), ("green", "green")

# ------------------------------------------------------------------ 1. the choice
w = make()
e, pv = w.engine, w.preview
check("1a the whole video at first, and the title says so", title(w) == WHOLE and e.view_cam() is None, title(w))
acts = menu(w)
check("1b the menu has the whole video and every camera", [a.text() for a in acts] == [WHOLE, "Camera 1 – CamA", "Camera 2 – CamB"]
      and [a.isChecked() for a in acts] == [True, False, False] and all(a.actionGroup() and a.actionGroup().isExclusive() for a in acts) and all(a.isEnabled() for a in acts), str([a.text() for a in acts]))
acts[2].trigger()
check("1c choosing a camera changes the title, and starts nothing", title(w) == "Camera 2 – CamB" and not w.starts and tab(w) == "Preview off", f"{title(w)} {tab(w)}")
menu(w)[0].trigger()
check("1z the text above the picture says what is shown", pv.get("lbl_view").toolTip().startswith(SAYS + title(w)) and bool(title(w)), pv.get("lbl_view").toolTip())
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
check("4a its camera is switched off: the picture that is left", shows(w, RED) and title(w) == "Camera 1 – CamA" and not arrow(w), f"{tab(w)} {title(w)}")
w.video.get("cfg_cam2_on").setChecked(True)
check("4b and back with it", shows(w, GREEN) and title(w) == "Camera 2 – CamB" and arrow(w), f"{tab(w)} {title(w)}")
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
check("5b no other picture can be chosen then", not arrow(w))
pump(20, lambda: e.test_proc is None)
pump(0.3)
check("5c its last picture stays, with the right name", tab(w) == RED and title(w) == "Camera 1 – CamA" and arrow(w), f"{tab(w)} {title(w)}")

# ------------------------------------------------------------------ 6. a recording
w.controls.get("btn_start").click()
check("6a a recording shows the chosen camera", shows(w, GREEN) and e.proc is not None and title(w) == "Camera 2 – CamB", f"{tab(w)} {title(w)}")
acts = menu(w)
check("6b only the pictures that ffmpeg makes can be chosen now", [a.isEnabled() for a in acts] == [True, False, True] and "next" in acts[1].toolTip(), str([a.isEnabled() for a in acts]))
b = w.preview.get("btn_preview")
n = len(w.starts)
b.click()
pump(0.5)
check("6b2 but the preview cannot be started, and looks like it", b.isEnabled() and b.property("half") is True and e.preview_proc is None and len(w.starts) == n and e.proc.poll() is None)
acts = menu(w)
n = len(w.starts)
acts[0].trigger()
check("6c the whole video, during the recording", shows(w, BOTH, 3), str(tab(w)))
menu(w)[2].trigger()
check("6d and the camera again, without touching the recording", shows(w, GREEN, 3) and len(w.starts) == n and e.proc.poll() is None, str(tab(w)))
w.cfg["stop_delay"] = 0
check("6d2 the recording has begun", pump(5, lambda: e.rec_begun))
w.controls.get("btn_start").click()
pump(30, lambda: e.proc is None)
pump(0.5)
img = tmp / "one.png"
subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(e.last_saved or e.out_path), "-frames:v", "1", str(img)], check=False)
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QLabel
film = QLabel()
film.setPixmap(QPixmap(str(img)))
check("6e the file has both cameras, whatever the tab showed", colors(film) == BOTH, str(colors(film)))
check("6e2 afterwards it can again", arrow(w) and not w.preview.get("btn_preview").property("half"))
w.preview.get("cfg_rec_preview").setChecked(False)
n = len(w.starts)
w.controls.get("btn_start").click()
pump(10, lambda: e.rec_begun)
check("6f without a preview while recording, no picture is made for the tab", len(w.starts) == n + 1 and not e._cam_readers and "[cp" not in " ".join(w.starts[-1]))
w.controls.get("btn_start").click()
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
    check(f"7a {want}: with one camera, the background can be chosen", [a.text() for a in acts] == [WHOLE, "Camera 1 – CamA", "Background"] and arrow(w), str([a.text() for a in acts]))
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
    w.controls.get("btn_start").click()
    pump(30, lambda: e.proc is None)
    check(f"7i {want}: and the recording is complete", bool(e.last_saved) and os.path.getsize(e.last_saved) > 1000, str(w.log_lines[-4:]))
    w.video.set_value("bg_image", "")
    w.video.changed.emit()
    pump(0.3)
    check(f"7j {want}: without a background its window closes, and the tab shows the whole video", not e.cam_win and title(w) == WHOLE and not arrow(w), f"{list(e.cam_win)} {title(w)}")
    w.close()

arr = core.BG_ARRANGEMENTS[5]
slots = core.bg_slots(arr, 1280, 720, 5, 2)
check("7k the table of 2x2: four cells of one size, inside the margin", len({(round(w_), round(h_)) for _x, _y, w_, h_ in slots}) == 1 and len(slots) == 4
      and [round(v, 1) for v in slots[0][:2]] == [64, 64] and round(slots[3][0] + slots[3][2], 1) == 1280 - 64 and round(slots[3][1] + slots[3][3], 1) == 720 - 64
      and round(slots[1][0] - slots[0][0] - slots[0][2], 1) == 25.6, str(slots))
w = make(layout=core.LAYOUT_BG, bg_image=str(blue), bg_size="1280x720", bg_arr=arr)
panel = w.preview.get("lbl_picture")


def cells():
    pm = panel.pixmap()
    if pm.isNull():
        return None
    img = pm.toImage()
    rgb = [img.pixelColor(int(pm.width() * x), int(pm.height() * y)) for y in (0.27, 0.73) for x in (0.27, 0.73)]
    return ["red" if c.red() > 200 else "green" if c.green() > 200 else "blue" if c.blue() > 200 else c.name() for c in rgb]


w.preview.get("btn_preview").click()
check("7l two cameras side by side above, and the background in the empty cells", pump(10, lambda: cells() == ["red", "green", "blue", "blue"]), str(cells()))
check("7m the text on the Layout page fits this table", "own cell" in w.video.get("lbl_bg_help").text())
for on, want in (({1: True, 2: False, 3: True}, ["red", "blue", "green", "blue"]), ({1: True, 2: False, 4: True}, ["red", "blue", "blue", "green"]), ({1: False, 2: True, 4: True}, ["blue", "red", "blue", "green"]),
                 ({1: False, 3: True}, ["blue", "blue", "red", "blue"])):
    for n in (1, 2, 3, 4):                       # (the first camera that is used is CamA, red, and the other one CamB, green)
        w.video.get(f"cfg_cam{n}_on" if n > 1 else "chk_cam1_use").setChecked(on.get(n, False))
    for n, dev in zip([n for n in on if on[n]], ("CamA", "CamB")):
        w.video.set_value("device" if n == 1 else f"cam{n}_dev", dev)
    w.video.changed.emit()
    used = [n for n in on if on[n]]
    check(f"7m2 only cameras {used}: each in its own cell", pump(10, lambda: cells() == want), f"{cells()} {w.cfg['device']} {w.cfg['xcams']}")
w.video.get("cfg_bg_arr").setCurrentText(core.BG_ARRANGEMENTS[1])
check("7n and the others", "4/5" in w.video.get("lbl_bg_help").text())
for layout in (core.LAYOUT_BG, core.LAYOUT_PIP):
    w.video.set_value("layout", layout)
    w.video.changed.emit()
    names = [w.video.get(f"label_pos{n}") for n in (1, 2, 3, 4)]
    check(f"7n2 {layout}: the sliders that move a camera have its name", [(x.text(), x.isHidden()) for x in names] == [(f"Camera {n}", False) for n in (1, 2, 3, 4)]
          and w.video.get("host_pos1").isHidden() == (layout == core.LAYOUT_BG))
w.video.set_value("layout", core.LAYOUT_BG)
w.video.changed.emit()


def places():
    """Where the cameras are seen: the big cell, and the three small ones of the table that is chosen."""
    pm = panel.pixmap()
    if pm.isNull():
        return None
    img, k = pm.toImage(), pm.width() / 1280
    out = []
    for x, y, cw, ch in core.bg_slots(w.cfg["bg_arr"], 1280, 720, 4, 1):
        c = img.pixelColor(int((x + cw / 2) * k), int((y + ch / 2) * k))
        out.append("red" if c.red() > 200 else "green" if c.green() > 200 else "blue" if c.blue() > 200 else c.name())
    return out


for k, used, want in ((1, (1, 3), ["red", "blue", "green", "blue"]), (2, (1, 4), ["red", "blue", "blue", "green"]), (3, (2, 4), ["blue", "red", "blue", "green"]), (4, (3,), ["blue", "blue", "red", "blue"]),
                      (0, (2, 3), ["red"])):
    w.video.get("cfg_bg_arr").setCurrentText(core.BG_ARRANGEMENTS[k])
    for n in (1, 2, 3, 4):
        w.video.get(f"cfg_cam{n}_on" if n > 1 else "chk_cam1_use").setChecked(n in used)
    for n, dev in zip(used, ("CamA", "CamB")):
        w.video.set_value("device" if n == 1 else f"cam{n}_dev", dev)
    w.video.changed.emit()
    check(f"7o {core.BG_ARRANGEMENTS[k]}, cameras {used}: each in its own cell", pump(10, lambda: places() == want), str(places()))
w.preview.get("btn_preview").click()
w.video.get("cfg_bg_arr").setCurrentText(core.BG_ARRANGEMENTS[1])
for n in (1, 2, 3, 4):
    w.video.get(f"cfg_cam{n}_on" if n > 1 else "chk_cam1_use").setChecked(n in (1, 4))
w.video.set_value("device", "CamA")
w.video.set_value("cam4_dev", "CamB")
w.video.changed.emit()
w.cfg["stop_delay"] = 0
w.controls.get("btn_start").click()
pump(10, lambda: w.engine.rec_begun)
pump(2)
w.controls.get("btn_start").click()
pump(30, lambda: w.engine.proc is None)
subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(w.engine.last_saved), "-frames:v", "1", str(img)], check=False)
panel = QLabel()
panel.setPixmap(QPixmap(str(img)))
check("7p the same in a recording", places() == ["red", "blue", "blue", "green"], str(places()))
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
pump(10, lambda: e.rec_begun)
pump(1)
check("8e they stay open during a recording", detach()[0] == ("Attach all cameras", False))
w.controls.get("btn_start").click()
pump(30, lambda: e.proc is None)
check("8f and can be closed after it", detach("Attach all cameras")[0] == ("Attach all cameras", True) and not e.cam_win)
w.close()

# ------------------------------------------------------------------ 8. the sliders that move a camera
w = make(layout=core.LAYOUT_BG, res="1280x720")
core.detect_modes = lambda d: {"1280x720": [30]}
box, still = w.video.get("cfg_free_move"), tmp / "moved.png"
check("8a free movement is off at first, and both layouts have it", box is not None and not box.isChecked() and not box.isHidden() and core.DEFAULTS["free_move"] is False)


def where(mx, my):
    """The edges of Camera 2 (green) in the first picture of a recording, in % of the video: left, top, right, bottom."""
    w.cfg["mx2"], w.cfg["my2"] = mx, my
    w.engine.out_path = str(tmp / "moved.mkv")
    cmd = fake(w.engine.build_command(w.engine.out_path, preview=False))
    end = next(i for i, a in enumerate(cmd) if Path(a).name.startswith("moved."))
    subprocess.run(cmd[:end] + ["-frames:v", "1", "-y", str(tmp / "moved.mkv")], stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(tmp / "moved.mkv"), "-frames:v", "1", str(still)], stdin=subprocess.DEVNULL)
    img = QPixmap(str(still)).toImage()
    spots = [(x, y) for x in range(0, img.width(), 4) for y in range(0, img.height(), 4) if (c := img.pixelColor(x, y)).green() > 200 and c.red() < 80]
    xs, ys = [x * 100 / img.width() for x, _y in spots] or [-1], [y * 100 / img.height() for _x, y in spots] or [-1]
    return min(xs), min(ys), max(xs), max(ys)


for layout, arr in ((core.LAYOUT_BG, 1), (core.LAYOUT_BG, 5), (core.LAYOUT_PIP, 1)):
    w.video.set_value("layout", layout)
    w.cfg["bg_arr"] = core.BG_ARRANGEMENTS[arr]
    w.video.changed.emit()
    name = layout if layout == core.LAYOUT_PIP else core.BG_ARRANGEMENTS[arr]
    box.setChecked(False)
    rest, near = where(0, 0), where(-100, 0)
    check(f"8b {name}: without it, a camera stays in its place", rest[0] - near[0] < 8 and near[0] > 30, f"{rest} {near}")
    said = w.video.get("lbl_pip_note").text()
    box.setChecked(True)
    same, first, last = where(0, 0), where(-100, -100), where(100, 100)
    check(f"8c {name}: with it, 0% is the same place, and the ends are the corners of the video",
          same == rest and max(first[:2]) < 1 and min(last[2:]) > 98, f"{rest} {same} {first} {last}")
    half = where(-50, 0)
    check(f"8d {name}: and half is half of the way", abs(half[0] - rest[0] / 2) < 1 and abs(half[1] - rest[1]) < 1, f"{rest} {half}")
    check(f"8e {name}: the note says it", "any place" in w.video.get("lbl_pip_note").text() and "inside its place" in said, said)
w.close()

print("\n" + ("ALL VIEW CHECKS PASSED" if not fails else f"{len(fails)} FAILED: {fails}"))
sys.exit(1 if fails else 0)
