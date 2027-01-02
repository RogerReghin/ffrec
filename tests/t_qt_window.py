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
    from PySide6.QtWidgets import QAbstractButton, QAbstractSpinBox, QApplication, QLineEdit, QPushButton, QTimeEdit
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
# (not the real camera of this computer, which may have a zoom of its own)
core.detect_caps = lambda dev, screen=False: {"hw_zoom": None, "hw_pan": {"pan_x": None, "pan_y": None}, "hw_flip": {"flip_h": False, "flip_v": False}, "hw_af": None, "hw_focus": None}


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
shape, box = v.get("cfg_shape1"), v.get("cfg_box_s1")
check("1a a new preset has no shape, and a box of 60% that is not used", all(w.cfg[f"shape{i}"] == "None" and w.cfg[f"box_s{i}"] == "Transparent 60%" for i in (1, 2, 3, 4)) and shape.currentText() == "None"
      and "drawbox" not in record() and not any(v.get(f"cfg_{x}1").isEnabled() for x in ("box_s", "box_c", "bsize", "round")))
check("1b the lists", [box.itemText(i) for i in range(box.count())] == ["None"] + [f"Transparent {x}%" for x in (90, 80, 70, 60, 50, 40, 30, 20, 10)] + ["Solid"]
      and [shape.itemText(i) for i in range(shape.count())] == ["None", "Rectangle", "Rounded rectangle", "Ellipse", "Circle", "Picture frame"])
shape.setCurrentText("Rectangle")
check("1c a rectangle has its box at once, also around a camera alone", "color=0xffffff@0.4:" in record() and box.isEnabled() and v.get("cfg_box_c1").isEnabled(), record())
for text, want in (("Solid", "color=0xffffff:"), ("Transparent 90%", "color=0xffffff@0.1:"), ("Transparent 80%", "color=0xffffff@0.2:"), ("Transparent 10%", "color=0xffffff@0.9:"), ("Transparent 20%", "color=0xffffff@0.8:")):
    box.setCurrentText(text)
    check(f"1d {text}", want in record(), record())
shape.setCurrentText("Circle")
check("1e the opacity of the other shapes", "255*0.8*" in record(), record())
box.setCurrentText("None")
check("1e2 a cut-out without a box", "alphamerge" in record() and record().count("alphamerge") == 1 and box.isEnabled() and not v.get("cfg_box_c1").isEnabled() and not v.get("cfg_bsize1").isEnabled(), record())
shape.setCurrentText("Rectangle")
check("1e3 a rectangle without a box is the whole picture", "drawbox" not in record() and "-filter_complex" not in record(), record())
box.setCurrentText("Transparent 20%")
w.close()
w = make()
e, v = w.engine, w.video
check("1f the choice is saved", w.cfg["shape1"] == "Rectangle" and "color=0xffffff@0.8:" in record())
v.get("cfg_shape1").setCurrentText("None")
check("1g and can be taken away", "drawbox" not in record())
v.get("cfg_device").setCurrentText("Screen X")
v.get("cfg_device").setCurrentText("CamA")
check("1h another camera or a screen changes nothing", w.cfg["shape1"] == "None" and w.cfg["box_s1"] == "Transparent 20%")

# 1i. presets of v1.65.10 and older look as before
two = json.dumps([{"on": True, "dev": "CamB"}])
for name, old, want in (
        ("a camera alone, box never touched", {"box_s1": "Solid", "shape1": "Rectangle", "box_touched": ""}, ("None", "Transparent 60%")),
        ("a camera alone, box chosen by hand", {"box_s1": "Transparent", "shape1": "Rectangle", "box_touched": "0"}, ("Rectangle", "Transparent 60%")),
        ("no box", {"box_s1": "None", "shape1": "Rectangle", "box_touched": "0", "layout": core.LAYOUT_PIP, "xcams": two}, ("None", "Transparent 60%")),
        ("two cameras joined", {"box_s1": "Solid", "shape1": "Rectangle", "box_touched": "", "layout": core.LAYOUT_SIDE, "xcams": two}, ("Rectangle", "Solid")),
        ("two cameras in separate files", {"box_s1": "Solid", "shape1": "Rectangle", "box_touched": "", "layout": "Separate files", "xcams": two}, ("None", "Transparent 60%")),
        ("on a background", {"box_s1": "Solid", "shape1": "Rectangle", "layout": core.LAYOUT_BG}, ("Rectangle", "Solid")),
        ("an ellipse", {"box_s1": "Transparent", "shape1": "Ellipse"}, ("Ellipse", "Transparent 60%")),
        ("an ellipse without an outline", {"box_s1": "None", "shape1": "Ellipse"}, ("Ellipse", "None")),
        ("an empty preset", {}, ("None", "Transparent 60%")),
        ("v1.66.0, an almost invisible box", {"look": 2, "shape1": "Circle", "box_s1": "Transparent 20%"}, ("Circle", "Transparent 80%")),
        ("v1.66.0, an almost solid one", {"look": 2, "shape1": "Circle", "box_s1": "Transparent 80%"}, ("Circle", "Transparent 20%")),
        ("v1.66.0, a solid one", {"look": 2, "shape1": "Circle", "box_s1": "Solid"}, ("Circle", "Solid")),
        ("v1.66.0, none", {"look": 2, "shape1": "Circle", "box_s1": "None"}, ("Circle", "None")),
        ("this version stays as it is", {"look": 3, "shape1": "Circle", "box_s1": "Transparent 80%"}, ("Circle", "Transparent 80%")),
        ("a preset of this version", {"look": 3, "shape1": "None", "box_s1": "Solid", "layout": core.LAYOUT_BG}, ("None", "Solid"))):
    cfg = w._cfg_of({"presets": {"X": old}}, "X")
    check(f"1i an older preset: {name}", (cfg["shape1"], cfg["box_s1"]) == want and cfg["look"] == 3, f"{cfg['shape1']} {cfg['box_s1']}")

cfg = w._cfg_of({"presets": {"X": {"look": 2, "box_s1": "Transparent 30%", "box_s4": "Transparent 70%"}}}, "X")
check("1j all four boxes are converted, once", (cfg["box_s1"], cfg["box_s4"]) == ("Transparent 70%", "Transparent 30%") and w._cfg_of({"presets": {"X": dict(cfg)}}, "X")["box_s1"] == "Transparent 70%")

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
boxes = [b for b in w.findChildren(QAbstractSpinBox) if b.objectName().startswith("cfg_") and not isinstance(b, QTimeEdit)]
for b in boxes:
    b.setValue(b.minimum())
    b.stepUp()
    up = b.value()
    b.stepDown()
    if not (b.minimum() < up <= b.maximum() and b.value() == b.minimum() and b.singleStep() > 0):
        stuck.append(b.objectName())
check("5c the arrows change every number field", len(boxes) > 4 and not stuck, f"{len(boxes)} fields, stuck: {stuck}")
w.controls.get("cfg_rec_limit_on").setChecked(True)
b = w.controls.get("cfg_rec_limit")
line = b.findChild(QLineEdit)
QTest.mouseClick(line, Qt.LeftButton, Qt.NoModifier, line.cursorRect().center())
b.setCurrentSection(b.sectionAt(0))
b.setSelectedSection(b.sectionAt(0))
QTest.keyClicks(b, "013005")
typed = w.cfg["rec_limit"]
b.setCurrentSection(b.sectionAt(1))
b.stepUp()
check("5c2 a time can be typed, and the arrows change its parts", (typed, w.cfg["rec_limit"]) == (5405, 5465), f"{typed} {w.cfg['rec_limit']}")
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

# 9. the first start
home = tmp / "home"
keep = core.PRESETS_FILE, core.INPUTS_FILE
core.PRESETS_FILE, core.INPUTS_FILE = str(home / "presets.json"), str(home / "inputs.json")
core.first_run()
first = core.load_custom_inputs()
check("9a the first start: five network cameras, and the presets are saved", len(first) == 5 and all(core.is_network(x["url"]) for x in first) and (home / "presets.json").exists(), str(first))
core.save_custom_inputs(first[1:])
core.first_run()
check("9b a deleted one does not come back", core.load_custom_inputs() == first[1:])
(home / "presets.json").unlink()
mine = {"label": "Mine", "url": first[2]["url"]}
core.save_custom_inputs([mine])
core.first_run()
check("9c the own ones stay, and nothing is there twice", core.load_custom_inputs()[0] == mine and len({x["url"] for x in core.load_custom_inputs()}) == len(core.load_custom_inputs()) == 5)
core.PRESETS_FILE, core.INPUTS_FILE = keep
env = dict(os.environ, HOME=str(tmp / "new home"))
os.makedirs(env["HOME"])
subprocess.run([sys.executable, str(ROOT / "qt/ffrec_qt.py"), "--screenshot", str(tmp / "s.png")], env=env, check=True, timeout=60, capture_output=True)
got = Path(env["HOME"]) / ".config/ffrec"
check("9d the program does it when it starts", len(json.loads((got / "inputs.json").read_text())) == 5 and (got / "presets.json").exists())
core.list_cameras = lambda: [("A network camera", "url:http://127.0.0.1:9/x"), ("Test picture", "lavfi:testsrc2")]
core.list_screens = lambda *a, **k: []
w.video.put_setting("device", "/dev/video0")
w.video.rescan()
check("9e without a camera, no network camera is chosen by itself", w.cfg["device"] == "Test picture", w.cfg["device"])

# 10. no blue frame around a button; one that is reached with the keyboard has a darker background
import style
w = q.Window(core, q.DEFAULT_UI_DIR, None, watch=False)
w.show()
w.activateWindow()
w.show_tab("preview")
app.processEvents()
plain, accent = w.preview.get("btn_preview"), style.colours()["accent"]


def colours_of(b):
    pic = b.grab().toImage()
    return {pic.pixelColor(x, y).name() for y in (0, 1, 2) for x in range(12, pic.width() - 12)}


def click(b):                                            # (through the window: Qt has to know that a button of the mouse is down)
    win = w.windowHandle()
    at = b.mapTo(w, b.rect().center())
    QTest.mousePress(win, Qt.LeftButton, Qt.NoModifier, at)
    app.processEvents()
    QTest.mouseRelease(win, Qt.LeftButton, Qt.NoModifier, at)
    app.processEvents()


w.preview.on_preview = w.controls.on_start = lambda: None
w.engine.toggle_preview = w.engine.start = lambda *a: None
usual = colours_of(plain)
click(plain)
clicked = (plain.hasFocus(), bool(plain.property("by_key")), accent in colours_of(plain))
w.nav.setFocus()
plain.setFocus(Qt.TabFocusReason)
app.processEvents()
tabbed = (plain.hasFocus(), bool(plain.property("by_key")), accent in colours_of(plain), colours_of(plain) != usual)
check("10a a button that was clicked is not marked", clicked == (True, False, False), str(clicked))
check("10b one that was reached with Tab is, without a blue frame", tabbed == (True, True, False, True), f"{tabbed} {usual} {colours_of(plain)}")
click(plain)
check("10c a click on it changes nothing", plain.hasFocus())
entries = [b for b in w.nav.findChildren(QAbstractButton) if b.isVisible()]
blue = []
for b in entries + [w.preview.get("btn_detach"), w.controls.get("btn_open"), w.effects.fx_video.btn_add]:
    b.setFocus(Qt.TabFocusReason)
    app.processEvents()
    if accent in colours_of(b):
        blue.append(b.objectName() or b.text())
check("10d nor do the other buttons and the entries of the bar on the left have one", len(entries) > 6 and not blue, f"{len(entries)} {blue}")
w.close()

print("\n" + ("ALL QT WINDOW PASSED" if not fails else f"{len(fails)} FAILED: {fails}"))
sys.exit(1 if fails else 0)
