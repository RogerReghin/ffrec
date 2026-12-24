"""What the window has to do for the recording code: the border chosen by hand, the size of a background picture, the
windows and the controls of the additional cameras, and errors that go to the log."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from xml.etree import ElementTree

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "qt"))
try:
    from PySide6.QtCore import QLocale, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QAbstractSpinBox, QApplication, QLineEdit, QPushButton
except ImportError:
    print("SKIP: PySide6 is not installed")
    sys.exit(0)
import ffrec_qt as q
import pages_video

fails = []


def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  [{extra}]" if (extra and not cond) else ""))
    if not cond:
        fails.append(name)


app = QApplication.instance() or QApplication([])
core = q.load_core()
tmp = Path(tempfile.mkdtemp(prefix="ffrec_qt_win_"))
q.use_presets_file(core, tmp / "presets.json")
core.list_cameras = lambda: [("CamA", "/dev/video0"), ("CamB", "/dev/video2"), ("CamC", "/dev/video4")]
core.list_screens = lambda *a, **k: [("Screen X", "screen:x11:1920x1080+0+0")]
core.detect_modes = lambda d: {"1920x1080": [30], "640x480": [30]}
core.list_microphones = lambda: [(core.DEFAULT_MIC, "default")]


def make():
    w = q.Window(core, q.DEFAULT_UI_DIR, None, watch=False)
    w.show()
    app.processEvents()
    w.engine.messagebox.silent = True
    return w


w = make()
e, v = w.engine, w.video
v.get("cfg_hw").setChecked(False)
record = lambda: " ".join(map(str, e.build_command(str(tmp / "o.mp4"))))
check("1a a camera alone has no border until one is chosen", "drawbox" not in record())
v.get("cfg_bsize1").setCurrentText("8")
check("1b a border size chosen by hand is drawn", "drawbox" in record(), record())
w.close()
check("1c the choice is saved", json.loads((tmp / "presets.json").read_text())["presets"]["Default"].get("box_touched") == "0")
w = make()
e, v = w.engine, w.video
check("1d and is still there the next time", "drawbox" in record())
v.get("cfg_box_s1").setCurrentText("None")
check("1e and can be taken away", "drawbox" not in record())
w.close()
(tmp / "presets.json").unlink()
w = make()
e, v = w.engine, w.video
v.get("cfg_device").setCurrentText("Screen X")
check("1f a screen gets no border by itself", w.cfg["box_s1"] == "None" and v.get("cfg_box_s1").currentText() == "None")
v.get("cfg_device").setCurrentText("CamA")
check("1g and a camera has it again", w.cfg["box_s1"] == "Solid" and not w.cfg["box_touched"])

# 2. a background picture sets the size of the video
pic = tmp / "bg.png"
subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-f", "lavfi", "-i", "color=size=2500x1400", "-frames:v", "1", str(pic)], check=True)
pages_video.QFileDialog = type("D", (), {"getOpenFileName": staticmethod(lambda *a, **k: (str(pic), ""))})
v.on_bg_browse()
check("2 a background picture of 2500x1400 gives a video of 2560x1440", w.cfg["bg_image"] == str(pic) and w.cfg["bg_size"] == "2560x1440"
      and v.get("cfg_bg_size").currentText() == "2560x1440", w.cfg["bg_size"])

# 2b. the video keeps its frame rate with a background picture (ffmpeg calls every picture a video of 25 fps)
for fps in (30, 60):
    graph = core.layout_stack(core.LAYOUT_BG, 1, [(320, 180)], 640, 360, fps=fps, bg=(core.BG_ARRANGEMENTS[0], 4, 1, 1))
    out = tmp / f"rate{fps}.mkv"
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-f", "lavfi", "-i", f"testsrc2=s=320x180:r={fps}", "-i", str(pic), "-filter_complex",
                        "[0:v]null[c0];" + graph, "-map", "[m0]", "-t", "2", "-c:v", "libx264", "-preset", "ultrafast", str(out)],
                       capture_output=True, text=True)
    got = subprocess.run(["ffprobe", "-v", "error", "-count_packets", "-show_entries", "stream=r_frame_rate,nb_read_packets", "-of", "csv=p=0",
                          str(out)], capture_output=True, text=True).stdout.strip()
    check(f"2b a background picture and a source of {fps} fps give {fps} fps, no frame lost", got == f"{fps}/1,{2 * fps}", got + r.stderr[-300:])

# 3. additional cameras
v.get("cfg_cam2_on").setChecked(True)
e.toggle_cam_window(1)
check("3a camera 2 has its own window", 1 in e.cam_win)
v.get("cfg_cam2_on").setChecked(False)
app.processEvents()
check("3b it closes when the camera is switched off", 1 not in e.cam_win)
v.get("cfg_cam2_on").setChecked(True)
cb = w.preview.get("cb_ctl")
cb.setCurrentIndex(cb.findData(1))
w.preview.pick_camera()
asked = []
real = e._detect_zoom
e._detect_zoom = lambda: (asked.append(e.ctl), real())
v.get("cfg_cam2_dev").setCurrentText("CamC")
check("3c another device for the camera on screen: its zoom is read again", asked == [1], str(asked))

# 4. an error that nobody caught
try:
    raise ValueError("a test")
except ValueError:
    with contextlib.redirect_stderr(io.StringIO()):
        w.internal_error(*sys.exc_info())
check("4 an unexpected error is in the log", any("Internal error" in x and "ValueError: a test" in x for x in w.log_lines))
w.close()

# 5. every number field can be changed: the arrows and typing, up to its two limits
(tmp / "presets.json").write_text(json.dumps({"current": "Default", "presets": {"Default": {"round1": 0.0, "round2": 5.5}}}))
w = make()
e, v = w.engine, w.video
check("5a a corner of 0, saved by mistake, is the normal value again", v.get("cfg_round1").value() == 18.0 and w.cfg["round1"] == 18.0)
check("5b another corner stays as it was", v.get("cfg_round2").value() == 5.5)
stuck = []
boxes = [b for b in w.findChildren(QAbstractSpinBox) if b.objectName().startswith("cfg_")]
for b in boxes:
    b.setValue(b.minimum())
    b.stepUp()
    up = b.value()
    b.stepDown()
    if not (b.minimum() < up <= b.maximum() and b.value() == b.minimum() and b.singleStep() > 0):
        stuck.append(b.objectName())
check("5c the arrows change every number field", len(boxes) > 4 and not stuck, f"{len(boxes)} fields, stuck: {stuck}")
r1 = v.get("cfg_round1")
check("5d a corner goes from 0.01 to 50", (r1.minimum(), r1.maximum(), r1.singleStep()) == (0.01, 50.0, 0.5))
v.get("cfg_shape1").setCurrentText("Rounded rectangle")     # (the field is locked for the other shapes)
line = r1.findChild(QLineEdit)
line.selectAll()
QTest.keyClicks(line, r1.locale().toString(12.5, "f", 2))
QTest.keyClick(line, Qt.Key_Return)
check("5e a typed corner is taken and reaches the recording", w.cfg["round1"] == 12.5 and e._corner_of(0) == 12.5, str(w.cfg["round1"]))
w.close()
check("5f and is saved", json.loads((tmp / "presets.json").read_text())["presets"]["Default"]["round1"] == 12.5)
bad = [f"{f.name}: {n.text}" for f in (ROOT / "qt/ui").glob("*.ui") for n in ElementTree.parse(f).iter("number") if not (n.text or "").lstrip("-").isdigit()]
check("5g no decimal number in a .ui file is marked as a whole number (Qt reads it as 0)", not bad, str(bad))

# 5h. the decimal sign is the one of the regional settings of the system
commands = set()
for name, typed, zoom in (("de_DE", "7,25", "×1,5"), ("pt_PT", "7,25", "×1,5"), ("en_US", "7.25", "×1.5")):
    QLocale.setDefault(QLocale(name))
    w = make()
    r1 = w.video.get("cfg_round1")
    line = r1.findChild(QLineEdit)
    line.selectAll()
    QTest.keyClicks(line, typed)
    QTest.keyClick(line, Qt.Key_Return)
    check(f"5h {name}: {typed} can be typed and is shown", w.cfg["round1"] == 7.25 and line.text() == typed, f"{w.cfg['round1']} {line.text()}")
    w.preview.get("cfg_zoom_digital").setValue(100)
    w.preview.get("cfg_zoom_digital").setValue(150)
    check(f"5i {name}: the zoom is shown as {zoom}", w.preview.get("val_zoom_digital").text() == zoom, w.preview.get("val_zoom_digital").text())
    w.engine.lbl_zoom.config(text="×1.5")
    check(f"5j {name}: also when the recording code writes it", w.preview.get("val_zoom_digital").text() == zoom)
    commands.add(" ".join(map(str, w.engine.build_command(str(tmp / "o.mp4")))))
    w.close()
QLocale.setDefault(QLocale.system())
check("5l the ffmpeg command is the same everywhere", len(commands) == 1, str(commands))
check("5k only the dot inside a number changes", q.regional("fps. 30 x.y") == "fps. 30 x.y")

# 6. the text on a colour button can be read
b = QPushButton()
for colour, text in (("#ffff00", "#000"), ("#00ff00", "#000"), ("#ffffff", "#000"), ("#0000ff", "#fff"), ("#000000", "#fff"), ("#ff0000", "#fff")):
    q.widget_set(b, colour)
    check(f"6 {colour} has {text} text", f" color: {text};" in b.styleSheet(), b.styleSheet())

# 7. the icon, and the entry in the applications menu that gives it to Wayland desktops
import configparser
import re
import desktop
desktop.set_icon(app)
w = make()
check("7a the window has the icon", not w.windowIcon().isNull() and w.windowIcon().availableSizes()[0].width() == 256)
w.close()
data = tmp / "data dir"
old_env, old_argv = dict(os.environ), sys.argv
os.environ.pop("FFREC_BUNDLE", None)
os.environ["XDG_DATA_HOME"] = str(data)
sys.argv = [str(tmp / "my 100% $new" / "ffrec.py")]


def read_entry():
    cp = configparser.RawConfigParser()
    cp.optionxform = str
    cp.read(data / "applications/ffrec.desktop")
    return cp["Desktop Entry"]


def command(text):                               # what the desktop makes of an Exec line
    text = text.replace("\\\\", "\\").replace("%%", "%")
    return [re.sub(r"\\(.)", r"\1", arg) for arg in re.findall(r'"((?:\\.|[^"\\])*)"', text)]


path = desktop.write_menu_entry()
got = read_entry()
check("7b the entry has the name Wayland looks for", path == data / "applications/ffrec.desktop" and app.desktopFileName() == "ffrec")
check("7c it starts this copy, also with odd characters in the path", command(got["Exec"]) == [sys.executable, sys.argv[0]], got["Exec"])
check("7d its icon is there", Path(got["Icon"]).read_bytes() == (ROOT / "qt/ffrec.png").read_bytes())
os.environ.update(FFREC_BUNDLE="/mnt/x", APPIMAGE="/home/me/ffrec.appimage")
desktop.write_menu_entry()
check("7e the AppImage starts itself", command(read_entry()["Exec"]) == ["/home/me/ffrec.appimage"], read_entry()["Exec"])
path.write_text("[Desktop Entry]\nName=mine\n")
check("7f an entry of somebody else is left alone", desktop.write_menu_entry() is None and read_entry()["Name"] == "mine")
path.unlink()
os.environ["XDG_DATA_HOME"] = "/proc/none"
check("7g a folder that cannot be written is no problem", desktop.write_menu_entry() is None)
os.environ.clear()
os.environ.update(old_env)
sys.argv = old_argv

# ------------------------------------------------------------------ 8. every setting is saved, also those without a field
core.list_cameras = lambda: [("CamA", "/dev/video0"), ("CamB", "/dev/video2"), ("CamC", "/dev/video4"), ("CamD", "/dev/video6")]
PRES = tmp / "presets.json"
saved = lambda name="P": json.loads(PRES.read_text())["presets"][name]
four = {"hw": False, "device": "CamA", "layout": core.LAYOUT_PIP, "pip_grid": "5x5", "pos1": "full", "pos2": "0,4", "pos3": "1,4", "pos4": "0,4",
        "xcams": json.dumps([{"on": True, "dev": d, "res": "Auto", "fps": "Auto"} for d in ("CamB", "CamC", "CamD")])}
PRES.write_text(json.dumps({"current": "P", "presets": {"P": four, "Q": {"hw": False}}}))
w = make()
check("8a a place that two cameras have: the second one moves", w.cfg["pos4"] not in ("0,4", "1,4", "full"), w.cfg["pos4"])
w.video.pos_btns[3]["2,2"].click()
w.video.pos_btns[1]["3,0"].click()
w.engine.v["image"].set('{"brightness": 12}')
w.engine.v["portal_token"].set("TOKEN")
w.close()
got = saved()
check("8b the places are in the preset after closing", [got.get(k) for k in core.POS_KEYS] == ["full", "3,0", "1,4", "2,2"], str([got.get(k) for k in core.POS_KEYS]))
check("8c and the image adjustments and the permission to share the screen", got.get("image") == '{"brightness": 12}' and got.get("portal_token") == "TOKEN")
check("8d no setting is left out", not [k for k in core.DEFAULTS if k not in got], str([k for k in core.DEFAULTS if k not in got]))
w = make()
check("8e they are there the next time", [w.cfg[k] for k in core.POS_KEYS] == ["full", "3,0", "1,4", "2,2"] and w.video.pos_btns[3]["2,2"].styleSheet() != "")
w.video.pos_btns[3]["4,0"].click()
w.load_preset("Q")
check("8f another preset has its own", w.cfg["portal_token"] == "" and w.cfg["image"] == "{}" and w.cfg["pos4"] == "0,2", f"{w.cfg['pos4']}")
w.load_preset("P")
check("8g and back: the last place chosen", w.cfg["pos4"] == "4,0" and w.cfg["portal_token"] == "TOKEN", w.cfg["pos4"])
w.video.save()
check("8h the Video tab saves them as well when it is alone", saved()["pos4"] == "4,0")
w.close()

print("\n" + ("ALL QT WINDOW PASSED" if not fails else f"{len(fails)} FAILED: {fails}"))
sys.exit(1 if fails else 0)
