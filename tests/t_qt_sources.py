"""The Other Sources page (network cameras and video files: add, change in the list, delete, what the presets do), the
rate of the preview, and what the Preview tab offers for a layout and without a camera. The pictures are real ffmpeg
pictures of a made-up video file."""
import http.server
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "qt"))
try:
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QLineEdit
except ImportError:
    print("SKIP: PySide6 is not installed")
    sys.exit(0)
import ffrec_qt as q

fails = []


def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  [{extra}]" if (extra and not cond) else ""))
    if not cond:
        fails.append(name)


def pump(seconds, until=None):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        if until is not None and until():
            return True
        time.sleep(0.002)
    return until() if until else None


app = QApplication.instance() or QApplication([])
core = q.load_core()
tmp = Path(tempfile.mkdtemp(prefix="ffrec_qt_src_"))
PRES = tmp / "presets.json"
q.use_presets_file(core, PRES)
core.INPUTS_FILE = str(tmp / "inputs.json")
MODES = {"1920x1080": [30, 15], "1280x720": [60, 30], "640x480": [90, 30]}
CAMS = [("CamA", "/dev/video0"), ("CamB", "/dev/video2")]
REAL_CAMERAS = core.list_cameras
core.list_cameras = lambda: CAMS + [(x["label"], "url:" + x["url"]) for x in core.load_custom_inputs()]
core.list_screens = lambda *a, **k: [("Screen X", "screen:x11:1920x1080+0+0")]
core.detect_modes = lambda d: {k: list(v) for k, v in MODES.items()} if str(d).startswith("/dev/") else {}
core.list_microphones = lambda: [(core.DEFAULT_MIC, "default")]
core.detect_caps = lambda dev, screen=False: {"hw_zoom": None, "hw_pan": {"pan_x": None, "pan_y": None}, "hw_flip": {"flip_h": False, "flip_v": False},
                                              "hw_af": None, "hw_focus": None}
clip, clip2 = tmp / "my clip.mp4", tmp / "other" / "my clip.mp4"
clip2.parent.mkdir()
for path, size in ((clip, "1280x720"), (clip2, "1280x720")):
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-f", "lavfi", "-i", f"testsrc2=s={size}:r=30:d=3", "-c:v", "mpeg4", "-pix_fmt", "yuv420p", str(path)], check=True)


def make(preset=None, **others):
    base = {"folder": str(tmp), "hw": False, "res": "1920x1080", "fps": "30", "audio": False, "device": "CamA"}
    PRES.write_text(json.dumps({"current": "P", "presets": {"P": {**base, **(preset or {})}, **{k: {**base, **v} for k, v in others.items()}}}))
    w = q.Window(core, q.DEFAULT_UI_DIR, "P", watch=False)
    w.engine.messagebox.silent = True
    w.said, w.asked, w.answer = [], [], True
    w.sources.notify = lambda title, text: w.said.append(text)
    w.sources.confirm = lambda title, text: (w.asked.append(text), w.answer)[1]
    w.show()
    w.show_tab("video")
    pump(0.2)
    return w


def close(w):
    w.engine._stop_preview()
    w.close()
    pump(0.1)


def rows(o):
    lst = o.sources()
    return [tuple(lst.topLevelItem(i).text(c) for c in (1, 2, 4)) for i in range(lst.topLevelItemCount())]


def cell(o, url, column):
    """0: the name, 3: the status."""
    lst = o.sources()
    return next((lst.topLevelItem(i).text(column) for i in range(lst.topLevelItemCount()) if lst.topLevelItem(i).data(0, Qt.UserRole) == url), None)


def double_click(o, column):
    lst = o.sources()
    at = lst.visualRect(lst.indexFromItem(lst.currentItem(), column)).center()
    QTest.mouseClick(lst.viewport(), Qt.LeftButton, Qt.NoModifier, at)
    QTest.mouseDClick(lst.viewport(), Qt.LeftButton, Qt.NoModifier, at)


def pick(o, url):
    o.refresh_sources(select=url)
    return o.selected_source() == url


def type_in(o, text, key=Qt.Key_Return):
    """Change the selected row by hand: the field in the list, new text, Enter (or Esc)."""
    pump(0.05)
    field = next((f for f in o.sources().viewport().findChildren(QLineEdit) if f.isVisible()), None)
    if field is None:
        return None
    was = field.text()
    field.selectAll()
    QTest.keyClicks(field, text)
    QTest.keyClick(field, key)
    pump(0.15)
    return was


stored = lambda name: json.loads(PRES.read_text())["presets"][name]
saved = lambda: [x["url"] for x in core.load_custom_inputs()]

# ------------------------------------------------------------------ 1. the address
check("1a quotes, file:// and ~ are understood", core.clean_source(' "/a b/c.mp4" ') == "/a b/c.mp4" and core.clean_source("file:///a%20b/c.mp4") == "/a b/c.mp4"
      and core.clean_source("~/c.mp4") == os.path.expanduser("~/c.mp4") and core.clean_source(" rtsp://h/s ") == "rtsp://h/s")
check("1b a password is not shown", core.hide_password("rtsp://me:p@ss@host/x") == "rtsp://me:•••@host/x" and "p@ss" not in core.source_label("rtsp://me:p@ss@host/x"),
      core.hide_password("rtsp://me:p@ss@host/x"))
check("1c two sources never have the same name", core.source_label("/a/x.mp4", {"File: x.mp4", "File: x.mp4 (2)"}) == "File: x.mp4 (3)")

# ------------------------------------------------------------------ 2. add
w = make()
v, o = w.video, w.sources
v.get("btn_manage_src").click()
check("2a the button on Sources opens Other Sources", w.tabs.currentWidget() is o.widget and o.sources().isVisible())
check("2b nothing to change yet", rows(o) == [] and not o.get("btn_src_edit").isEnabled() and not o.get("btn_src_delete").isEnabled())
o.ask_text = lambda *a: "rtsp://me:secret@host/live"
o.get("btn_addnet").click()
check("2c a network camera is added", rows(o) == [("Network camera", "rtsp://me:•••@host/live", "")], str(rows(o)))
check("2d and can be chosen as any camera", all("Network: rtsp://host/live" in [v.get(n).itemText(i) for i in range(v.get(n).count())] for n in ("cfg_device", "cfg_cam2_dev")))
check("2e the password is not in the log", not any("secret" in x for x in w.log_lines))
folders = []
o.ask_file = lambda title, folder: (folders.append(folder), str(clip))[1]
o.get("btn_addfile").click()
o.ask_file = lambda title, folder: (folders.append(folder), str(clip2))[1]
o.get("btn_addfile").click()
check("2f two files with the same name get two names", {x["label"] for x in core.load_custom_inputs()} >= {"File: my clip.mp4", "File: my clip.mp4 (2)"}
      and rows(o)[0][:2] == ("Video file", str(clip)), str(core.load_custom_inputs()))
check("2g the window for a file starts where the last one was", folders[1] == str(tmp), str(folders))
o.get("btn_addfile").click()
check("2h the same one again is refused", len(saved()) == 3 and "already" in w.said[-1], str(w.said))
o.ask_text = lambda *a: "no such thing"
o.get("btn_addnet").click()
check("2i so is something that is no address and no file", len(saved()) == 3 and "no file" in w.said[-1], str(w.said))
o.ask_text = o.ask_file = lambda *a: ""
n = len(w.said)
o.get("btn_addnet").click()
o.get("btn_addfile").click()
check("2j Cancel changes nothing", len(saved()) == 3 and len(w.said) == n)
close(w)

# ------------------------------------------------------------------ 3. change in the list
X = json.dumps([{"on": True, "dev": "Network: rtsp://host/live", "res": "Auto", "fps": "Auto"}])
w = make({"device": "File: my clip.mp4"}, Other={"xcams": X}, Away={"device": "url:rtsp://me:secret@host/live"}, Plain={})
v, o = w.video, w.sources
v.on_manage_src()
check("3a the list says which camera uses a source", dict((r[1], r[2]) for r in rows(o))[str(clip)] == "Camera 1", str(rows(o)))
pick(o, "rtsp://me:secret@host/live")
double_click(o, 2)
check("3b a double click opens a field with the whole address", type_in(o, "rtsp://me:new@host/live") == "rtsp://me:secret@host/live")
check("3c a new password: the name stays", core.load_custom_inputs()[0] == {"label": "Network: rtsp://host/live", "url": "rtsp://me:new@host/live"}, str(core.load_custom_inputs()))
o.get("btn_src_edit").click()
type_in(o, "http://cam/two")
check("3d a new address is saved and stays selected", "http://cam/two" in saved() and len(saved()) == 3 and o.selected_source() == "http://cam/two", str(saved()))
check("3e presets that are not loaded follow it", json.loads(stored("Other")["xcams"])[0]["dev"] == "Network: http://cam/two"
      and json.loads(stored("Other")["xcams"])[0]["on"] is True and stored("Plain")["device"] == "CamA", str(stored("Other")["xcams"]))
o.get("btn_src_edit").click()
type_in(o, "rubbish", Qt.Key_Escape)
check("3f Esc keeps the old one", "http://cam/two" in saved() and rows(o)[-1][1] == "http://cam/two", str(rows(o)))
o.get("btn_src_edit").click()
type_in(o, str(clip))
check("3g a path that is already there is refused and the field opens again", "already" in str(w.said[-1:]) and o.src_editing == "http://cam/two" and len(set(saved())) == 3, f"{w.said} {o.src_editing} {saved()}")
type_in(o, "x", Qt.Key_Escape)
renamed = tmp / "renamed.mp4"
clip.rename(renamed)
asked = []
pick(o, str(clip))
o.ask_file = lambda title, start: (asked.append((title, start)), "")[1]
o.get("btn_src_edit").click()
check("3g2 a file is edited in the window that chooses files, at the file it has now", asked == [("Edit local file", str(clip))] and o.src_editing is None and str(clip) in saved(), str(asked))
o.ask_file = lambda title, start: str(clip2)
o.get("btn_src_edit").click()
check("3g3 a file that is in the list already is refused", "already" in w.said[-1] and str(clip) in saved())
o.ask_file = lambda title, start: str(renamed)
double_click(o, 2)
check("3h Camera 1 follows its file to the new path", w.cfg["device"] == "File: renamed.mp4" and v.get("cfg_device").currentText() == "File: renamed.mp4"
      and w.engine.cam_path() == "url:" + str(renamed) and stored("P")["device"] == "File: renamed.mp4", w.cfg["device"])

# ------------------------------------------------------------------ 3n. names
double_click(o, 0)
check("3n1 a double click on the name opens a field with it", type_in(o, "  My   film ") == "File: renamed.mp4" and cell(o, str(renamed), 0) == "My film", str(core.load_custom_inputs()))
check("3n2 the camera lists and the preset have the new name", w.cfg["device"] == v.get("cfg_device").currentText() == stored("P")["device"] == "My film" and w.engine.cam_path() == "url:" + str(renamed)
      and "File: renamed.mp4" not in v.cam_labels, w.cfg["device"])
pick(o, "http://cam/two")
o.get("btn_src_rename").click()
type_in(o, "Door")
check("3n3 so do the presets that are not loaded", json.loads(stored("Other")["xcams"])[0]["dev"] == "Door", stored("Other")["xcams"])
for other in ("CamA", "Screen X", "My film"):
    n = len(w.said)
    o.get("btn_src_rename").click()
    type_in(o, other)
    check(f"3n4 the name of another source is refused: {other}", len(w.said) == n + 1 and "already" in w.said[-1] and o.src_editing == "http://cam/two" and cell(o, "http://cam/two", 0) == "Door")
    type_in(o, "x", Qt.Key_Escape)
o.get("btn_src_edit").click()
type_in(o, "http://cam/three")
check("3n5 a name that was typed stays with a new address", cell(o, "http://cam/three", 0) == "Door" and json.loads(stored("Other")["xcams"])[0]["dev"] == "Door")
o.get("btn_src_edit").click()
type_in(o, "http://cam/two")
o.sources().setCurrentItem(o.sources().currentItem(), 0)
QTest.keyClick(o.sources(), Qt.Key_F2)
type_in(o, " ")
check("3n6 F2 on the name; an empty one gives the automatic name back", cell(o, "http://cam/two", 0) == "Network: http://cam/two" and json.loads(stored("Other")["xcams"])[0]["dev"] == "Network: http://cam/two", str(core.load_custom_inputs()))

# ------------------------------------------------------------------ 3s. status, with real (local) servers
class Web(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        code = int(self.path.strip("/").split("/")[0])
        self.send_response(code)
        self.end_headers()
        if code == 200:
            try:
                self.wfile.write(stream.read_bytes())
            except OSError:
                pass

    def log_message(self, *a):
        pass


def rtsp(server, answer):
    """A camera that answers OPTIONS, and the rest with an error."""
    while True:
        try:
            c, _a = server.accept()
        except OSError:
            return
        with c:
            while data := c.recv(4096).decode():
                seq = data.split("CSeq: ")[1].split("\r\n")[0]
                c.sendall(f"RTSP/1.0 {'200 OK' if data.startswith('OPTIONS') else answer}\r\nCSeq: {seq}\r\n\r\n".encode())


web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Web)
threading.Thread(target=web.serve_forever, daemon=True).start()
cam = socket.create_server(("127.0.0.1", 0))
threading.Thread(target=rtsp, args=(cam, "403 Forbidden"), daemon=True).start()
gone = socket.create_server(("127.0.0.1", 0))
closed = gone.getsockname()[1]
gone.close()
W = f"http://127.0.0.1:{web.server_port}"
bad, empty, sound = tmp / "bad.mp4", tmp / "locked.mp4", tmp / "sound.wav"
silent, novideo = tmp / "silent.mp3", tmp / "novideo.mp4"
silent.write_text("no sound " * 200)
subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-f", "lavfi", "-i", "sine=d=1", str(novideo)], check=True)
bad.write_text("no video " * 200)
empty.write_bytes(clip2.read_bytes())
empty.chmod(0)
subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-f", "lavfi", "-i", "sine=d=1", str(sound)], check=True)
stream = tmp / "stream.ts"                       # (an MP4 file may need to be read from its end first)
subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(clip2), "-c:v", "mpeg2video", str(stream)], check=True)
kept = core.load_custom_inputs()
CASES = [(str(clip2), "OK"), (str(tmp / "no.mp4"), "File not found error"), (str(empty), "Permission denied error"), (str(bad), "Not a video error"), (str(sound), "OK"), (str(silent), "Not a sound error"), (str(novideo), "No video error"),
         (W + "/200/a", "OK"), (W + "/404/a", "404 error"), (W + "/403/a", "403 error"), (W + "/503/a", "503 error"),
         (f"rtsp://me:secret@127.0.0.1:{cam.getsockname()[1]}/live", "403 error"), (f"rtsp://127.0.0.1:{closed}/live", "Connection refused error")]
if os.geteuid() == 0:
    CASES.pop(2)
core.save_custom_inputs([{"label": f"S{i}", "url": u} for i, (u, _s) in enumerate(CASES)])
o.refresh_sources()
files = [u for u, _s in CASES if u.startswith("/")]
check("3s1 files are looked at by themselves", pump(8, lambda: all(cell(o, u, 3) == s for u, s in CASES if u in files)), str([(u, cell(o, u, 3)) for u in files]))
check("3s2 a network camera that is not used is not connected to", all(cell(o, u, 3) == "Not tested" for u, _s in CASES if u not in files))
for u, _s in CASES:
    if u not in files:
        pick(o, u)
        t0 = time.time()
        o.get("btn_src_test").click()
        if time.time() - t0 > 0.5 or cell(o, u, 3) == "Not tested":
            check("3s3 the test does not hold up the window", False, u)
pump(12, lambda: not any(cell(o, u, 3) == "Testing…" for u, _s in CASES))
for u, s in CASES:
    check(f"3s4 {u.rpartition('/')[0][-12:] if u not in files else os.path.basename(u)}: {s}", cell(o, u, 3) == s, str(cell(o, u, 3)))
check("3s5 no password in the list", not any("secret" in o.sources().topLevelItem(i).toolTip(c) + o.sources().topLevelItem(i).text(c) for i in range(len(CASES)) for c in range(5)))
clip2.rename(tmp / "away.mp4")
o.refresh_sources()
check("3s6 a file that is gone", cell(o, str(clip2), 3) == "File not found error")
(tmp / "away.mp4").rename(clip2)
o.refresh_sources()
check("3s7 and back", pump(5, lambda: cell(o, str(clip2), 3) == "OK"))
o.ask_text = lambda *a: W + "/404/new"
o.get("btn_addnet").click()
check("3s8 a new network camera is tested at once", pump(8, lambda: cell(o, W + "/404/new", 3) == "404 error"), str(cell(o, W + "/404/new", 3)))
pick(o, W + "/200/a")
double_click(o, 3)
check("3s9 a double click on the status tests again", o.src_editing is None and pump(8, lambda: cell(o, W + "/200/a", 3) == "OK"))
if len(sys.argv) > 1:
    w.resize(1011, 760)
    pump(0.3)
    w.grab().save(sys.argv[1])
core.save_custom_inputs(kept)
v.rescan()

# ------------------------------------------------------------------ 3t. the table: stripes, and columns that can be resized
lst = o.sources()
head = lst.header()
widths = lambda page=None: [(page or o).sources().header().sectionSize(c) for c in range(5)]
drag = lambda column, by: (QTest.mousePress(head.viewport(), Qt.LeftButton, Qt.NoModifier, at := QPoint(head.sectionViewportPosition(column) + head.sectionSize(column) - 1, head.height() // 2)),
                           QTest.mouseMove(head.viewport(), at + QPoint(by // 2, 0)), QTest.mouseMove(head.viewport(), at + QPoint(by, 0)),
                           QTest.mouseRelease(head.viewport(), Qt.LeftButton, Qt.NoModifier, at + QPoint(by, 0)), pump(0.5))
w.resize(1200, 760)
pump(0.3)
first = widths()
check("3t1 the columns fill the width at first", abs(sum(first) - lst.viewport().width()) <= 2 and min(first) > 40, f"{first} {lst.viewport().width()}")
w.resize(1400, 760)
pump(0.3)
check("3t2 and follow the window", sum(widths()) - sum(first) >= 190 and widths()[2] > first[2], f"{first} {widths()}")
image = lst.viewport().grab().toImage()
row = [lst.visualItemRect(lst.topLevelItem(i)).center().y() for i in range(2)]
lst.clearSelection()
lst.setCurrentItem(None)
image = lst.viewport().grab().toImage()
colours = [image.pixelColor(lst.viewport().width() - 5, y).name() for y in row]
check("3t3 every other row has another color", colours[0] != colours[1], str(colours))
was = widths()
drag(0, -80)
check("3t4 a column is resized with the mouse", 60 <= was[0] - widths()[0] <= 100 and widths()[1:3] == was[1:3], f"{was} {widths()}")
chosen = widths()[:4]
w.resize(1200, 760)
pump(0.3)
o.refresh_sources()
check("3t5 it then stays as it is, in any window", widths()[:4] == chosen, f"{chosen} {widths()}")
w.reload_ui("sources")
pump(0.5)
o = w.sources
o.notify = lambda title, text: w.said.append(text)
o.confirm = lambda title, text: (w.asked.append(text), w.answer)[1]
check("3t6 and is remembered", widths()[:4] == chosen, f"{chosen} {widths()}")

# ------------------------------------------------------------------ 4. while a recording runs
w.busy = True
o.refresh()
check("4a nothing can be changed during a recording", not any(o.get(n).isEnabled() for n in ("btn_addnet", "btn_addfile", "btn_addaudio", "btn_src_rename", "btn_src_edit", "btn_src_test", "btn_src_delete")))
o.on_src_edit()
o.on_src_rename()
o.on_src_delete()
check("4b nor with the keyboard", o.src_editing is None and w.asked == [])
w.busy = False
o.refresh()

# ------------------------------------------------------------------ 5. delete
pick(o, "http://cam/two")
w.answer = False
o.get("btn_src_delete").click()
check("5a it asks first, and says which presets use it", len(saved()) == 3 and "Other" in w.asked[-1] and "Plain" not in w.asked[-1], str(w.asked))
w.answer = True
v.get("cfg_cam2_on").setChecked(True)
v.get("cfg_cam2_dev").setCurrentText("Network: http://cam/two")
check("5b the list follows the cameras", ("Network camera", "http://cam/two", "Camera 2") in rows(o), str(rows(o)))
o.get("btn_src_delete").click()
check("5c deleted: it is in no list any more", "http://cam/two" not in saved() and "Network: http://cam/two" not in v.cam_labels)
check("5d a camera that used it is off, not another camera", not v.get("cfg_cam2_on").isChecked() and v.camera_ids() == [0], str(w.cfg["xcams"]))
check("5e also in the other presets", json.loads(stored("Other")["xcams"])[0]["on"] is False, stored("Other")["xcams"])
pick(o, str(renamed))
o.get("btn_src_delete").click()
check("5f the file itself is still there", renamed.exists() and "not deleted" in w.asked[-1] and w.cfg["device"] == "CamA", w.cfg["device"])
close(w)

# ------------------------------------------------------------------ 6. the preview has the FPS selected for the main camera
w = make({"preview_fps": "10"})                  # (a setting up to v1.66.0)
v, pv, e = w.video, w.preview, w.engine
preview = lambda: " ".join(e.build_preview_command())
check("6a there is nothing to choose any more", pv.get("cfg_preview_fps") is None and "preview_fps" not in core.DEFAULTS and not pv.problems, str(pv.problems))
cmd = preview()
check("6b the rate of Camera 1, whatever an older preset says", e.preview_fps() == 30 and "fps=30" in cmd and "fps=10" not in cmd, cmd)
v.get("cfg_res").setCurrentText("640x480")
v.get("cfg_fps").setCurrentText("90")
cmd = preview()
check("6c it follows a change", "-video_size 640x480 -framerate 90" in cmd and "fps=90" in cmd, cmd)
v.get("chk_cam1_use").setChecked(False)
check("6f no camera: its controls are off", not pv.get("cb_ctl").isEnabled() and not pv.get("btn_image").isEnabled())
v.get("cfg_cam2_on").setChecked(True)
check("6g the main camera can be Camera 2", pv.get("cb_ctl").isEnabled() and e.preview_fps() == int(e.main_mode()[1]) != 90, str(e.preview_fps()))
v.get("cfg_cam2_on").setChecked(False)
v.get("chk_cam1_use").setChecked(True)
v.get("cfg_device").setCurrentText("Screen X")
v.get("cfg_fps").setCurrentText("60")
cmd = preview()
check("6i a screen is read at that rate", "-framerate 60" in cmd and "fps=60" in cmd, cmd)
v.get("cfg_device").setCurrentText("CamA")
v.get("cfg_res").setCurrentText("1280x720")
v.get("cfg_fps").setCurrentText("60")
cmd = preview()
check("6j a camera is opened in a mode that has it", "-video_size 1280x720 -framerate 60" in cmd and "fps=60" in cmd, cmd)
v.get("cfg_res").setCurrentText("1920x1080")
v.get("cfg_fps").setCurrentText("30")
for two, save in ((False, core.SAVE_NO), (True, core.SAVE_NO), (True, core.SAVE_TRACKS)):
    v.get("cfg_cam2_on").setChecked(two)
    v.get("cfg_save_sources").setCurrentText(save)
    cmd = " ".join(e.build_command(str(tmp / "o.mp4"), preview=True))
    check(f"6m the same in a recording: two cameras {two}, each saved: {save}", "fps=30,scale" in cmd and "fps=10" not in cmd, cmd)
close(w)

# ------------------------------------------------------------------ 7. real pictures of a video file, at each rate
core.save_custom_inputs([{"label": "File: clip", "url": str(clip2)}])
w = make({"device": "File: clip", "res": "1280x720"})
pv, e = w.preview, w.engine
w.show_tab("preview")
shown, show = [], pv.show_frame
pv.show_frame = lambda img: (shown.append(time.time()), show(img))


def rate():
    """Pictures per second that reach the window."""
    n = len(shown)
    if not pump(8, lambda: len(shown) > n + 5):
        return 0
    n = len(shown)
    pump(2)
    return (len(shown) - n) / 2


pv.get("btn_preview").click()
got = rate()
check("7a all pictures of the file are shown, not only made", 24 <= got <= 33, str(got))
print("     shown:", got)
pv.get("btn_preview").click()
pump(5, lambda: e.preview_proc is None)
w.controls.get("btn_start").click()
pump(5, lambda: e.proc is not None)
got = rate()
print("     shown in a recording:", got)
check("7e a recording too", 24 <= got <= 33, str(got))
w.controls.get("btn_stop").click()
pump(25, lambda: e.proc is None)
close(w)

# ------------------------------------------------------------------ 8. a file of the list behind the cameras
def film(path, size):
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-f", "lavfi", "-i", f"testsrc2=s={size}:r=10:d=1", "-pix_fmt", "yuv420p", str(path)], check=True)
    return str(path)


film2, film10, moved, still = film(tmp / "b2.mp4", "1280x720"), film(tmp / "b10.mp4", "640x360"), film(tmp / "moved.mp4", "640x360"), str(tmp / "still.png")
subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-f", "lavfi", "-i", "color=blue:s=1920x1080", "-frames:v", "1", still], check=True)
core.save_custom_inputs([{"label": "Film 10", "url": film10}, {"label": "Film 2", "url": film2}, {"label": "Tune", "url": str(tmp / "t.mp3")}, {"label": "Net", "url": "http://host/x.mp4"}])
BG = {"layout": core.LAYOUT_BG, "bg_size": "1920x1080"}
w = make(BG, Other={**BG, "bg_image": film10}, Still={**BG, "bg_image": still})
v, o = w.video, w.sources
box = v.get("cfg_bg_image")
listed = lambda: [box.itemText(i) for i in range(box.count())]
NONE = "No background (black)"
check("8a the video files of Other Sources, no sounds and no network cameras", listed() == [NONE, "Film 2", "Film 10"] and box.currentText() == NONE and w.cfg["bg_image"] == "", str(listed()))
box.setCurrentIndex(1)
check("8b one of them is the background, and sets the size of the video", w.cfg["bg_image"] == film2 and w.engine._bg_video() == (1280, 720) and w.cfg["bg_size"] == core.pick_bg_size(1280, 720) != "1920x1080"
      and film2 in w.engine.build_command(str(tmp / "o.mp4")), f"{w.cfg['bg_image']} {w.cfg['bg_size']}")
check("8c it is saved as its path", (w.save_current(), stored("P")["bg_image"])[1] == film2)
o.refresh()
check("8d Other Sources says so", cell(o, film2, 4) == "Background image" and cell(o, film10, 4) == "", str(rows(o)))
import pages_video
old, pages_video.QFileDialog = pages_video.QFileDialog, type("D", (), {"getOpenFileName": staticmethod(lambda *a, **k: (still, ""))})
v.on_bg_browse()
check("8e a picture from the disk with Browse", w.cfg["bg_image"] == still and listed() == [NONE, "Film 2", "Film 10", "still.png"] and box.currentText() == "still.png" and still in box.toolTip()
      and w.engine._bg_video() is None and still in w.engine.build_command(str(tmp / "o.mp4")), f"{listed()} {w.cfg['bg_image']}")
pages_video.QFileDialog = type("D", (), {"getOpenFileName": staticmethod(lambda *a, **k: ("", ""))})
v.on_bg_browse()
check("8f Cancel changes nothing", w.cfg["bg_image"] == still and box.currentText() == "still.png")
pages_video.QFileDialog = type("D", (), {"getOpenFileName": staticmethod(lambda *a, **k: (film10, ""))})
v.on_bg_browse()
check("8g a file of the list with Browse is not there twice", listed() == [NONE, "Film 2", "Film 10"] and box.currentText() == "Film 10" and w.cfg["bg_image"] == film10, str(listed()))
pages_video.QFileDialog = old
v.get("btn_bg_clear").click()
check("8h Clear", w.cfg["bg_image"] == "" and box.currentIndex() == 0)
w.save_current()
for name, path, text in (("Still", still, "still.png"), ("Other", film10, "Film 10"), ("P", "", NONE)):
    w.load_preset(name)                      # (the tabs are made again)
    v, o, box = w.video, w.sources, w.video.get("cfg_bg_image")
    w.save_current()
    check(f"8i another preset shows its own background: {text}", w.cfg["bg_image"] == path == stored(name)["bg_image"] and box.currentText() == text, f"{w.cfg['bg_image']} {box.currentText()}")
w.load_preset("Other")
v, o, box = w.video, w.sources, w.video.get("cfg_bg_image")
o.confirm = lambda title, text: True
v.on_manage_src()
pick(o, film10)
o.ask_file = lambda title, start: moved
o.get("btn_src_edit").click()
check("8j the background follows its file to a new path", w.cfg["bg_image"] == moved == stored("Other")["bg_image"] and box.currentData() == moved and stored("Still")["bg_image"] == still, f"{w.cfg['bg_image']} {listed()}")
pick(o, moved)
o.get("btn_src_delete").click()
check("8k taken off the list, the file stays the background", moved not in saved() and w.cfg["bg_image"] == moved and listed() == [NONE, "Film 2", "moved.mp4"] and box.currentText() == "moved.mp4", str(listed()))
close(w)

# ------------------------------------------------------------------ 9. "Camera: " in front of the real cameras
mocked, core.list_cameras, real = core.list_cameras, REAL_CAMERAS, core._list_v4l2_cameras
core._list_v4l2_cameras = lambda: [("Zoom cam", "/dev/video0"), ("Alpha cam", "/dev/video2"), ("USB Camera 10", "/dev/video4"), ("USB Camera 2", "/dev/video6")]
core.save_custom_inputs([{"label": "File: b.mp4", "url": film2}, {"label": "Network: x", "url": "http://host/x"}])
w = make({"device": "Zoom cam", "xcams": json.dumps([{"on": True, "dev": "/dev/video2", "res": "Auto", "fps": "Auto"}, {"on": True, "dev": "USB Camera 2", "res": "Auto", "fps": "Auto"}])})
v = w.video
names = [v.get("cfg_device").itemText(i) for i in range(v.get("cfg_device").count())]
cams = ["Camera: Alpha cam", "Camera: USB Camera 2", "Camera: USB Camera 10", "Camera: Zoom cam"]
check("9a the real cameras are together, in order, and only they have the prefix", names[:4] == cams and not any(x.startswith("Camera: ") for x in names[4:]) and "File: b.mp4" in names and "Screen X" in names, str(names))
check("9b a preset with the old names keeps its cameras", (w.cfg["device"], v.get_setting("cam2_dev"), v.get_setting("cam3_dev")) == (cams[3], cams[0], cams[1]) and w.engine.cam_path() == "/dev/video0"
      and v.get("cfg_device").currentText() == cams[3], f"{w.cfg['device']} {w.cfg['xcams']}")
check("9c the titles do not say it twice", v.camera_label(0) == "Camera 1 – Zoom cam" and "Camera:" not in v.folds["grp_cam1"].holds and "Zoom cam" in v.folds["grp_cam1"].holds, f"{v.camera_label(0)} {v.folds['grp_cam1'].holds}")
w.cfg["template"] = "{cam1}_{cam2}"
check("9c2 nor do the names of the files", w.engine._name_tokens()["cam1"] == core.clean_part("Zoom cam") and w.engine._file_name() == w.pages["output"].file_name() and "Camera" not in w.engine._file_name()[:20], w.engine._file_name())
w.save_current()
check("9d it is saved with its new name, and found again", stored("P")["device"] == cams[3] and core.match_label(cams[3], v.cam_map, "") == cams[3] and core.match_label("Gone", v.cam_map, "none") == "none")
close(w)
core.list_cameras, core._list_v4l2_cameras = mocked, real

print("\n" + ("ALL QT SOURCES PASSED" if not fails else f"{len(fails)} FAILED: {fails}"))
sys.exit(1 if fails else 0)
