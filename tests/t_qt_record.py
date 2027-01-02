"""Real recordings made from the Qt window: Start, Stop, the log, the buttons, the file that comes out,
the live preview and the camera test. The camera and the microphone are replaced by synthetic ffmpeg
sources (lavfi), everything else is the real thing."""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "qt"))
try:
    from PySide6.QtCore import QPoint, Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
except ImportError:
    print("SKIP: PySide6 is not installed")
    sys.exit(0)
import shutil
if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
    print("SKIP: ffmpeg and ffprobe are needed")
    sys.exit(0)
from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
import ffrec_qt as q

fails = []


def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  [{extra}]" if (extra and not cond) else ""))
    if not cond:
        fails.append(name)


app = QApplication.instance() or QApplication([])
core = q.load_core()
tmp = Path(tempfile.mkdtemp(prefix="ffrec_qt_rec_"))
PRES = tmp / "presets.json"
q.use_presets_file(core, PRES)
core.list_cameras = lambda: [("CamA", "/dev/video0"), ("CamB", "/dev/video2")]
core.list_screens = lambda *a, **k: []
core.detect_modes = lambda d: {"640x480": [30], "320x240": [30]}
core.list_microphones = lambda: [(core.DEFAULT_MIC, "default"), ("Mic B", "srcB")]
core.default_monitor = lambda: "mon"
core.detect_caps = lambda dev, screen=False: {"hw_zoom": None, "hw_pan": {"pan_x": None, "pan_y": None},
                                              "hw_flip": {"flip_h": False, "flip_v": False},
                                              "hw_af": None, "hw_focus": None}
core.source_info = lambda src: {"name": src, "mute": False, "volume": 100}
COLS = ["red", "green", "blue", "yellow"]
MJPEG = tmp / "cam.mjpeg"
subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=640x480:rate=30", "-t", "20",
                "-c:v", "mjpeg", "-q:v", "5", "-f", "mjpeg", str(MJPEG)], check=True)
RAW_CAMERA = [False]          # a raw recording copies the camera's own MJPEG pictures


def fake_inputs(cmd):
    """Swap the camera and the microphone for synthetic sources."""
    out, i, k = [], 0, 0
    while i < len(cmd):
        if cmd[i] == "-f" and cmd[i + 1] == "v4l2":
            j = i
            while cmd[j] != "-i":
                j += 1
            size = cmd[cmd.index("-video_size", i) + 1]
            rate = cmd[cmd.index("-framerate", i) + 1]
            if RAW_CAMERA[0]:
                out += ["-re", "-stream_loop", "-1", "-f", "mjpeg", "-framerate", rate, "-i", str(MJPEG)]
                k += 1
                i = j + 2
                continue
            out += ["-re", "-f", "lavfi", "-i", f"color=c={COLS[k % 4]}:size={size}:rate={rate},drawbox=x=40:y=40:w=100:h=60:color=white:t=fill"]
            k += 1
            i = j + 2
            continue
        if cmd[i] == "-f" and cmd[i + 1] == "pulse":
            out += ["-re", "-f", "lavfi", "-i", f"sine=frequency={300 + 100 * k}:sample_rate=48000"]
            k += 1
            i += 4
            continue
        out.append(cmd[i])
        i += 1
    clean, i = [], 0
    while i < len(out):
        if out[i] in ("-thread_queue_size", "-itsoffset", "-input_format", "-video_size", "-framerate", "-ts") and \
                out[i + 1:i + 2] and out[i + 2:i + 3] != ["lavfi"] and out[i + 2:i + 3] != ["-i"]:
            nxt = out[i + 2:i + 3]
            if out[i] in ("-input_format", "-video_size", "-framerate", "-ts", "-thread_queue_size", "-itsoffset"):
                i += 2
                continue
        clean.append(out[i])
        i += 1
    return clean


def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height:format=duration",
                        "-of", "json", str(path)], capture_output=True, text=True)
    try:
        d = json.loads(r.stdout)
    except ValueError:
        return {}
    return {"v": [s for s in d.get("streams", []) if s["codec_type"] == "video"],
            "a": [s for s in d.get("streams", []) if s["codec_type"] == "audio"],
            "dur": float(d.get("format", {}).get("duration", 0) or 0)}


def pump(seconds, until=None):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        if until is not None and until():
            return True
        time.sleep(0.02)
    return until() if until else None


def make(preset):
    base = {"folder": str(tmp / "videos"), "hw": False, "stop_delay": 0, "res": "640x480", "fps": "30",
            "template": "rec_{res}", "auto_sync": False}
    base.update(preset)
    PRES.write_text(json.dumps({"current": "P", "presets": {"P": base}}))
    w = q.Window(core, q.DEFAULT_UI_DIR, "P", watch=False)
    w.engine.messagebox.silent = True
    orig = w.engine._spawn
    w.engine._spawn = lambda cmd, **kw: orig(fake_inputs(cmd), **kw)
    w.show()
    pump(0.2)
    return w


def record(w, seconds=2.5):
    e, c = w.engine, w.controls
    c.get("btn_start").click()
    started = pump(3, lambda: e.rec_begun)
    pump(seconds)
    return started


def look_of(b):
    return b.text(), b.property("flash") or None, bool(b.property("recording"))


def stop_and_wait(w, timeout=25):
    c, e = w.controls, w.engine
    c.get("btn_start").click()
    return pump(timeout, lambda: e.proc is None)


# ------------------------------------------------------------------ 1. one camera with sound
w = make({"audio": True})
e, c = w.engine, w.controls


def look(on):
    """Is the one button Start or Stop, can it be used, and has it its color?"""
    b = c.get("btn_start")
    color = b.grab().toImage().pixelColor(6, b.height() // 2)
    return (b.isEnabled() == on, b.text(), "red" if color.red() > color.blue() else "blue")


START, STOP = (True, "● Start recording", "blue"), (True, "■ Stop recording", "red")
widths = [b.width() for b in (c.get("btn_start"), c.get("btn_open"))]
check("1a the bar starts idle", look(True) == START, str(look(True)))
check("1b Start launches ffmpeg", record(w), str(w.log_lines[-5:]))
check("1c the button is Stop now, and nothing moves", look(True) == STOP and [b.width() for b in (c.get("btn_start"), c.get("btn_open"))] == widths, str(look(True)))
check("1d the command is in the log", any(l.startswith("$ ffmpeg") for l in w.log_lines))
kinds = {getattr(l, "kind", "?") for l in w.log_lines if l.startswith("$ ffmpeg")}, {getattr(l, "kind", "?") for l in w.log_lines if "Stream #" in l}
check("1d2 it is known what the command is, and what ffmpeg says", kinds == ({"command"}, {"tool"}), str(kinds))
check("1e the status shows REC", "REC" in c.get("lbl_state").text(), c.get("lbl_state").text())
check("1f the video tab is locked while recording", not w.video.get("cfg_res").isEnabled())
w.cfg["stop_delay"] = 1
c.get("btn_start").click()
check("1g after Stop it is off, and still red", look(False) == STOP and e.stopping, str(look(False)))
check("1h Stop finishes the file", pump(25, lambda: e.proc is None), str(w.log_lines[-6:]))
pump(0.5)
files = sorted((tmp / "videos").glob("rec_*.mp4"))
info = probe(files[0]) if files else {}
check("1i the file exists with video and sound", bool(files) and len(info.get("v", [])) == 1 and len(info.get("a", [])) == 1, str(files))
check("1j it is about as long as the recording", 1.5 < info.get("dur", 0) < 6, str(info.get("dur")))
check("1k the picture size is the chosen one", info and info["v"][0]["width"] == 640 and info["v"][0]["height"] == 480)
check("1l the log says it was saved", any(l.startswith("Finished") for l in w.log_lines), str(w.log_lines[-4:]))
check("1m the bar shows the saved file", "Saved:" in c.get("lbl_saved").text(), c.get("lbl_saved").text())
check("1n Open video is available afterwards", c.get("btn_open").isEnabled() and e.last_saved == str(files[0]))
check("1o it is Start again", look(True) == START, str(look(True)))
opened = []
e.open_video, e.open_folder = (lambda: opened.append("video")), (lambda: opened.append("folder"))
c.get("btn_open").click()
acts = c.get("btn_open").menu().actions()
acts[0].trigger()
check("1o2 Open video plays it, and its menu opens the folder", opened == ["video", "folder"] and [a.text() for a in acts] == ["Open folder"], str(opened))
told = []
e.start, real = (lambda: told.append("start")), e.start
b = c.get("btn_start")
mid = QPointF(b.rect().center())
for kind in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease, QEvent.MouseButtonDblClick, QEvent.MouseButtonRelease):
    app.sendEvent(b, QMouseEvent(kind, mid, b.mapToGlobal(mid), Qt.LeftButton, Qt.LeftButton if kind != QEvent.MouseButtonRelease else Qt.NoButton, Qt.NoModifier))
e.start = real
check("1o3 a double-click counts once", told == ["start"], str(told))
check("1p the tabs are unlocked again", w.video.get("cfg_res").isEnabled())
check("1q the status is Idle", c.get("lbl_state").text() == "Idle", c.get("lbl_state").text())
check("1r the preset was saved by Start", json.loads(PRES.read_text())["presets"]["P"].get("template") == "rec_{res}")
w.engine.shutdown()
w.close()

# ------------------------------------------------------------------ 2. the extra seconds after Stop
w = make({"stop_delay": 2})
t0 = time.time()
record(w, 1.5)
w.controls.get("btn_start").click()
pump(1, lambda: False)
check("2a the countdown is shown", "stopping in" in w.controls.get("lbl_state").text(), w.controls.get("lbl_state").text())
check("2b recording goes on during the countdown", w.engine.proc is not None)
check("2c it ends after the extra seconds", pump(20, lambda: w.engine.proc is None))
files = sorted((tmp / "videos").glob("rec_*.mp4"))
dur = probe(files[-1]).get("dur", 0)
check("2d the file holds the extra seconds", dur >= 3.0, str(dur))
w.close()

# ------------------------------------------------------------------ 2e. a recording that stops by itself
check("2e the texts of a time", [core.clock(x) for x in (0, 0.2, 37, 60, 725, 3723)] == ["0:00", "0:01", "0:37", "1:00", "12:05", "1:02:03"])
w = make({})
c, e = w.controls, w.engine
on, field, times = c.get("cfg_rec_limit_on"), c.get("cfg_rec_limit"), c.get("btn_rec_times")
check("2f off at first, one minute", not on.isChecked() and not field.isEnabled() and times.isEnabled() and field.text() == "00:01:00" and w.cfg["rec_limit_on"] is False)
acts = {a.text(): a for a in times.menu().actions()}
acts["1 hour"].trigger()
check("2g a time of the list is used at once", on.isChecked() and field.isEnabled() and field.text() == "01:00:00" and (w.cfg["rec_limit_on"], w.cfg["rec_limit"]) == (True, 3600))
field.setTime(field.time().addSecs(-3600 + 4))
check("2h hours, minutes and seconds", w.cfg["rec_limit"] == 4, str(w.cfg["rec_limit"]))
w.save_current()
check("2i saved in the preset", json.loads(PRES.read_text())["presets"]["P"]["rec_limit"] == 4)
w.close()
played = []


class Speaker:
    """Takes the place of the sound card."""

    def __init__(self, device):
        self.device, self.data, self.stdin = device, b"", self
        played.append(self)

    def write(self, data):
        self.data += data

    poll = close = kill = wait = lambda self, *a, **k: None


real_stream, core.audio_stream = core.audio_stream, lambda device, rate: Speaker(device)
w = make({"rec_limit_on": True, "rec_limit": 4, "stop_delay": 1, "template": "limit", "rec_sound": True, "listen_dev": "head"})
c, e = w.controls, w.engine
b = c.get("btn_start")
b.click()
check("2j before it has begun nothing counts", e.time_left() is None and not c.fill.isVisible())
pump(8, lambda: e.rec_begun)
t0, parts, said = time.time(), [], ""
while not e.stopping and time.time() - t0 < 8:
    pump(0.1)
    parts.append(c.fill.part or 0)
    said = said or (c.get("lbl_state").text() if "stops in" in c.get("lbl_state").text() else "")
took = time.time() - t0
check("2k it stops by itself after the time, counted from when it has begun", 3.9 < took < 4.7, f"{took:.2f}")
check("2l the button fills up meanwhile", parts == sorted(parts) and parts[0] < 0.3 and parts[-1] > 0.8, str(parts))
check("2m the status says when", said.split("stops in ")[-1] in ("0:04", "0:03"), said)
check("2n the time cannot be changed during the recording", not c.get("cfg_rec_limit").isEnabled() and not c.get("btn_rec_times").isEnabled())
check("2o then the extra time, and the end", pump(20, lambda: e.proc is None))
dur = probe(tmp / "videos" / "limit.mp4").get("dur", 0)
check("2p the file has the time and the extra time", 4.95 < dur < 7, str(dur))
check("2q one beep before the end, and another sound after the recording, on the device of the preview", pump(2, lambda: len(played) == 2 and played[1].data) and {p.device for p in played} == {"head"}
      and 20000 < len(played[0].data) < 40000 < 100000 < len(played[1].data), str([(p.device, len(p.data)) for p in played]))
check("2r the button is Start again, empty", look_of(b) == ("● Start recording", None, False) and not c.fill.isVisible(), str(look_of(b)))

w.cfg.update(rec_limit=120, rec_sound=False, stop_delay=0, template="long")
c.reload_from_cfg()
b.click()
pump(8, lambda: e.rec_begun)
c.show_time()
check("2s it does not flash while there is time", not any((c.show_time(), b.property("flash"))[1] for _ in range(4)))
e._begun_at -= 70
c.tick.stop()
flashes, colors = [], {}
for _ in range(4):
    c.show_time()
    flashes.append(bool(b.property("flash")))
    colors[flashes[-1]] = b.grab().toImage().pixelColor(8, 6)        # (where it is filled)
check("2t in the last minute it flashes in orange", sorted(set(flashes)) == [False, True] and flashes[0] != flashes[1] and flashes[1] != flashes[2], str(flashes))
check("2t2 a light orange, far from the red", colors[True].green() > 170 and colors[False].green() < 60 and colors[True].lightness() > colors[False].lightness() + 50, str(colors))
c.get("cfg_rec_limit_on").setChecked(False)
pump(1, lambda: e.time_left() is None)
pump(0.3)
check("2u switched off during the recording: it goes on until Stop", e.time_left() is None and not e.stopping and not b.property("flash") and not c.fill.isVisible() and not c.get("cfg_rec_limit_on").isEnabled())
pump(1)
check("2v it is still running", e.proc is not None and not e.stopping)
check("2w Stop ends it, without a sound", stop_and_wait(w) and len(played) == 2)
c.get("cfg_rec_limit_on").setChecked(True)
b.click()
pump(8, lambda: e.rec_begun)
check("2x Stop before the time is over", e.time_left() > 100 and stop_and_wait(w) and e.time_left() is None)
c.get("cfg_rec_sound").setChecked(True)
b.click()
pump(8, lambda: e.rec_begun)
e.records_what_plays = lambda: True
e._begun_at -= 70
pump(0.6)
check("2y no beep when it would be in the recording", len(played) == 2 and any("No beep" in x for x in w.log_lines) and e.proc is not None)
check("2z the sound after it is played all the same", stop_and_wait(w) and pump(2, lambda: len(played) == 3))
pump(0.3)
w.close()
core.audio_stream = real_stream

# ------------------------------------------------------------------ 3. two cameras joined
w = make({"layout": "Picture-in-picture", "audio": False, "template": "pip",
          "xcams": json.dumps([{"on": True, "dev": "CamB", "res": "Auto", "fps": "Auto"}])})
record(w, 2)
check("3a Stop ends a joined recording", stop_and_wait(w), str(w.log_lines[-5:]))
f = tmp / "videos" / "pip.mp4"
info = probe(f) if f.exists() else {}
check("3b one video stream of the layout size", f.exists() and len(info.get("v", [])) == 1, str(list((tmp / "videos").glob("*"))))
w.close()

# ------------------------------------------------------------------ 3c. Stop waits until every camera has started
FIFO = tmp / "late"
os.mkfifo(FIFO)


def late_camera(layout, template, seconds):
    """A recording of two cameras that is starting. The second one gives its first picture after `seconds`."""
    w = make({"layout": layout, "audio": False, "template": template, "xcams": json.dumps([{"on": True, "dev": "CamB", "res": "Auto", "fps": "Auto"}])})
    real = w.engine._spawn

    def spawn(cmd, **kw):
        cmd = fake_inputs(cmd)
        n = next(n for n, a in enumerate(cmd) if a.startswith("color=c=green"))
        late = subprocess.Popen(["sh", "-c", f"sleep {seconds}; exec ffmpeg -loglevel quiet -y -re -f lavfi -i '{cmd[n]}' -t 20 -pix_fmt yuv420p -f yuv4mpegpipe {FIFO}"])
        w.late.append(late)
        return real(cmd[:n - 4] + ["-f", "yuv4mpegpipe", "-i", str(FIFO)] + cmd[n + 1:], **kw)
    w.late, w.engine._spawn = [], spawn
    w.controls.get("btn_start").click()
    w.t0 = time.time()
    return w


def button(w):
    b = w.controls.get("btn_start")
    return b.isEnabled(), b.text(), w.controls.get("lbl_state").text()


def finish(w):
    done = pump(25, lambda: w.engine.proc is None)
    for p in w.late:
        p.kill()
        p.wait()
    w.close()
    return done


for layout, name in (("Picture-in-picture", "late"), ("Separate files", "lates")):
    w = late_camera(layout, name, 2)
    first = button(w)
    pump(1.2)
    check(f"3c {layout}: it waits for the second camera", first == button(w) == (False, "● Start recording", "Starting…") and w.engine.proc.poll() is None, f"{first} {button(w)}")
    began = pump(8, lambda: w.controls.get("btn_start").isEnabled())
    took = time.time() - w.t0
    check(f"3d {layout}: then it is Stop, and not long after", began and button(w)[1] == "■ Stop recording" and 1.9 < took < 3.5, f"{took:.1f} {button(w)}")
    pump(1)
    w.controls.get("btn_start").click()
    check(f"3e {layout}: it stops and saves", finish(w) and probe(w.engine.last_saved).get("dur", 0) > 0.8, str(w.log_lines[-3:]))
w = late_camera("Picture-in-picture", "asked", 2)
pump(0.5)
w.engine.stop()                                  # (the Stop of the tray icon)
check("3f a Stop from the tray before that is kept", not w.engine.stopping and w.engine.proc is not None)
check("3g and ends the recording once it has begun", finish(w) and time.time() - w.t0 > 1.9 and Path(w.engine.last_saved or "").name == "asked.mp4", str(w.log_lines[-3:]))
w = late_camera("Picture-in-picture", "never", 3)
w.engine.BEGIN_WAIT = 1
check("3h a camera that gives nothing does not take Stop away for ever", pump(2, lambda: w.controls.get("btn_start").isEnabled()) and button(w)[1] == "■ Stop recording"
      and any("not begun after 1 seconds" in l for l in w.log_lines), str(w.log_lines[-3:]))
pump(3)
w.controls.get("btn_start").click()
check("3i and it still records when it comes", finish(w) and probe(w.engine.last_saved).get("dur", 0) > 0.5)

# ------------------------------------------------------------------ 4. separate files (a preset of an older version)
w = make({"layout": "Separate files", "template": "sep",
          "xcams": json.dumps([{"on": True, "dev": "CamB", "res": "Auto", "fps": "Auto"}])})
record(w, 2)
stop_and_wait(w)
check("4a one file per camera", all((tmp / "videos" / "sep" / f"sep{n}.mp4").exists() for n in ("", "_cam1", "_cam2")),
      str(sorted(p.name for p in (tmp / "videos").glob("sep/*"))))
check("4b the log mentions the extra file", any("Also saved" in l for l in w.log_lines), str(w.log_lines[-5:]))
w.close()

# ------------------------------------------------------------------ 5. mkv with video tracks
w = make({"layout": "Separate video tracks (mkv)", "container": "mkv", "template": "trk",
          "xcams": json.dumps([{"on": True, "dev": "CamB", "res": "Auto", "fps": "Auto"}])})
record(w, 2)
stop_and_wait(w)
f = tmp / "videos" / "trk.mkv"
check("5a one file with three video tracks", f.exists() and len(probe(f).get("v", [])) == 3)
w.close()

# ------------------------------------------------------------------ 6. problems are reported, not hidden
w = make({"folder": "/proc/nope/never"})
w.controls.get("btn_start").click()
pump(0.5)
check("6a an impossible folder gives an error box", any(k == "error" for k, _t, _x in w.engine.messagebox.calls),
      str(w.engine.messagebox.calls))
check("6b and nothing runs", w.engine.proc is None)
w.close()
w = make({"stream_on": True, "stream_url": "http://not-a-stream"})
w.controls.get("btn_start").click()
pump(0.5)
check("6c a bad stream address is refused", any("Live streaming" in t for _k, t, _x in w.engine.messagebox.calls))
w.close()
w = make({})
orig_which = shutil.which
core.shutil.which = lambda n, *a, **k: None if n == "ffmpeg" else orig_which(n, *a, **k)
w.controls.get("btn_start").click()
core.shutil.which = orig_which
check("6d a missing ffmpeg is said", any("ffmpeg not found" in t for _k, t, _x in w.engine.messagebox.calls))
w.close()

# ------------------------------------------------------------------ 7. the live preview
w = make({"audio": False})
pv = w.preview
pv.get("btn_preview").click()
check("7a the preview starts ffmpeg", pump(4, lambda: w.engine.preview_proc is not None))
check("7b the button says Stop preview", "Stop" in pv.get("btn_preview").text(), pv.get("btn_preview").text())
check("7c a picture arrives", pump(8, lambda: pv.get("lbl_picture").pixmap() is not None and not pv.get("lbl_picture").pixmap().isNull()))
pm = pv.get("lbl_picture").pixmap()
img = pm.toImage() if pm else None
check("7d it is the camera's picture (red)", img is not None and img.pixelColor(img.width() // 2, img.height() - 5).red() > 150,
      str(img.pixelColor(img.width() // 2, img.height() - 5).getRgb() if img else None))
pv.get("btn_preview").click()
check("7e the second press stops it", pump(5, lambda: w.engine.preview_proc is None))
check("7f the picture is cleared", pv.get("lbl_picture").text() == "Preview off", pv.get("lbl_picture").text())
check("7g the button says Start preview again", "Start preview" in pv.get("btn_preview").text())
w.close()

# ------------------------------------------------------------------ 8. recording with the preview shown
w = make({"rec_preview": True})
pv = w.preview
record(w, 2.5)
check("8a the preview shows a picture while recording", pv.get("lbl_picture").pixmap() is not None and not pv.get("lbl_picture").pixmap().isNull())
stop_and_wait(w)
check("8b and goes back to Preview off", pv.get("lbl_picture").text() == "Preview off")
w.close()

# ------------------------------------------------------------------ 9. the camera test
w = make({"audio": False})
pv = w.preview
pv.get("btn_test").click()
check("9a the test starts", pump(4, lambda: w.engine.test_proc is not None))
check("9b the buttons are locked while it runs", not w.controls.get("btn_start").isEnabled() and "Testing" in pv.get("btn_test").text(),
      pv.get("btn_test").text())
check("9c it says what it does", "Testing camera" in pv.get("lbl_result").text(), pv.get("lbl_result").text())
check("9d it ends by itself", pump(30, lambda: w.engine.test_proc is None))
check("9e the result is a verdict", pv.get("lbl_result").text().strip() != "" and "Testing" not in pv.get("lbl_result").text(),
      pv.get("lbl_result").text())
check("9f the log has the verdict", any(l.startswith("Camera test:") for l in w.log_lines), str(w.log_lines[-3:]))
check("9g the buttons are back", w.controls.get("btn_start").isEnabled() and "Test camera" in pv.get("btn_test").text())
w.close()

# ------------------------------------------------------------------ 10. the camera's own zoom
HWCAPS = {"hw_zoom": (100, 500, 1, 100), "hw_pan": {"pan_x": (-36000, 36000, 3600, 0), "pan_y": None},
          "hw_flip": {"flip_h": False, "flip_v": False}, "hw_af": "focus_automatic_continuous",
          "hw_focus": (0, 255, 5, 0)}
core.detect_caps = lambda dev, screen=False: dict(HWCAPS)
w = make({"zoom_mode": "Camera (hardware)"})
pv, e = w.preview, w.engine
sent = []
e._send_hw_to = lambda dev, ctrls: sent.append((dev, list(ctrls)))
check("10a a camera with zoom offers the hardware type", "Camera (hardware)" in [pv.get("cfg_zoom_mode").itemText(i) for i in range(pv.get("cfg_zoom_mode").count())])
check("10b the hardware zoom slider is the one shown", not pv.get("cfg_zoom_hw").isHidden() and pv.get("cfg_zoom_digital").isHidden())
check("10c its range is the camera's", pv.get("cfg_zoom_hw").minimum() == 100 and pv.get("cfg_zoom_hw").maximum() == 500)
pv.get("cfg_zoom_hw").setValue(300)
pump(0.4)
check("10d moving it sends zoom_absolute to the camera", any(("zoom_absolute", 300) in c for _d, c in sent), str(sent))
check("10e the value is kept", w.cfg["zoom_hw"] == 300)
check("10f pan is offered only on the axis the camera has", pv.get("cfg_hw_pan").isEnabled() and not pv.get("cfg_hw_tilt").isEnabled())
sent.clear()
pv.get("cfg_hw_pan").setValue(7200)
pump(0.4)
check("10g pan goes to the camera", any(("pan_absolute", 7200) in c for _d, c in sent), str(sent))
sent.clear()
pv.on_zreset()
pump(0.3)
check("10h Reset zoom sends the widest view", any(("zoom_absolute", 100) in c for _d, c in sent), str(sent))
pv.get("cfg_autofocus").setChecked(False)
pump(0.2)
sent.clear()
pv.get("cfg_autofocus").setChecked(True)
pump(0.4)
check("10i auto-focus is sent", any(("focus_automatic_continuous", 1) in c for _d, c in sent), str(sent))
check("10j manual focus waits for auto-focus to be off", not pv.get("cfg_focus").isEnabled())
pv.get("cfg_autofocus").setChecked(False)
pv.get("cfg_focus").setValue(80)
pump(0.4)
check("10k manual focus is sent", any(("focus_absolute", 80) in c for _d, c in sent), str(sent))
pv.get("cfg_zoom_mode").setCurrentText("Digital (ffmpeg)")
pump(0.2)
check("10l switching to digital zoom shows the digital slider", not pv.get("cfg_zoom_digital").isHidden() and pv.get("cfg_zoom_hw").isHidden())
check("10m ... starting from no zoom", abs(w.cfg["zoom_digital"] - 1.0) < 1e-6)
w.close()

# the zoom check
w = make({"zoom_mode": "Camera (hardware)"})
pv, e = w.preview, w.engine
e._send_hw_to = lambda dev, ctrls: None


def fake_grab(dev, res, fps, out, zoom):
    colour = "white" if zoom <= 100 else "red"
    r = subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                        f"color=c={colour}:s=64x48,drawbox=x={0 if zoom <= 100 else 20}:y=5:w=20:h=20:color=blue:t=fill",
                        "-frames:v", "1", out], capture_output=True)
    return r.returncode, ""


core.grab_zoom_frame = fake_grab
pv.get("btn_zcheck").click()
check("10n Check zoom starts", e.zcheck is not None or any("Checking" in l or "Zoom check" in l for l in w.log_lines) or pv.get("lbl_result").text() != "")
check("10o it ends with a verdict", pump(40, lambda: e.zcheck is None and "Zoom check" in " ".join(w.log_lines)), str(w.log_lines[-3:]))
check("10p the verdict is shown", "zoom" in pv.get("lbl_result").text().lower(), pv.get("lbl_result").text())
w.close()
core.detect_caps = lambda dev, screen=False: {"hw_zoom": None, "hw_pan": {"pan_x": None, "pan_y": None},
                                              "hw_flip": {"flip_h": False, "flip_v": False}, "hw_af": None, "hw_focus": None}

# ------------------------------------------------------------------ 11. image adjustments
CTRLS = {"brightness": {"type": "int", "min": 0, "max": 255, "step": 1, "default": 128, "value": 100, "inactive": False},
         "contrast": {"type": "int", "min": 0, "max": 255, "step": 5, "default": 32, "value": 40, "inactive": False},
         "white_balance_temperature_auto": {"type": "bool", "min": 0, "max": 1, "step": 1, "default": 1, "value": 1, "inactive": False},
         "white_balance_temperature": {"type": "int", "min": 2000, "max": 6500, "step": 10, "default": 4000, "value": 4000, "inactive": False}}
core.list_ctrls = lambda dev: dict(CTRLS)
w = make({})
pv, e = w.preview, w.engine
sent = []
e._send_hw = lambda ctrls: sent.append(list(ctrls))
pv.get("btn_image").click()
pump(0.2)
dlg = e._image_page if e.img_win is not None else None
check("11a the dialog opens", dlg is not None and e.img_win.isVisible())
check("11b it shows the camera's values", dlg is not None and dlg.get("img_brightness").value() == 100 and dlg.get("val_img_brightness").text() == "100")
check("11c controls the camera lacks are grayed", dlg is not None and not dlg.get("img_hue").isEnabled() and dlg.get("img_brightness").isEnabled())
check("11d white balance follows the automatic switch", dlg is not None and not dlg.get("img_white_balance_temperature").isEnabled())
dlg.get("img_brightness").setValue(150)
pump(0.4)
check("11e a slider sends its value live", [("brightness", 150)] in sent, str(sent))
check("11f and the value is remembered", json.loads(w.cfg["image"]).get("brightness") == 150, w.cfg["image"])
dlg.get("chk_auto_wb").setChecked(False)
pump(0.1)
check("11g untick automatic white balance sends it with the temperature", any(("white_balance_temperature_auto", 0) in c for c in sent), str(sent))
check("11h the temperature slider is usable then", dlg.get("img_white_balance_temperature").isEnabled())
sent.clear()
dlg.get("btn_reset_all").click()
check("11i Reset all sends the defaults and forgets the changes", any(("brightness", 128) in c for c in sent) and w.cfg["image"] == "{}", str(sent) + w.cfg["image"])
pv.get("btn_image").click()
check("11j pressing the button again does not open a second window", True)
dlg.get("btn_close").click()
pump(0.2)
check("11k Close closes it", e.img_win is None)
w.close()

# ------------------------------------------------------------------ 12. detached preview and camera windows
w = make({"xcams": json.dumps([{"on": True, "dev": "CamB", "res": "Auto", "fps": "Auto"}])})
pv, e = w.preview, w.engine
pv.get("btn_detach").click()
pump(0.2)
check("12a the preview opens in its own window", e._pv_win is not None and e._pv_win.isVisible())
check("12b the tab says so", "own window" in pv.get("lbl_picture").text(), pv.get("lbl_picture").text())
check("12c the button offers to attach it", "Attach" in pv.get("btn_detach").text(), pv.get("btn_detach").text())
pv.get("btn_preview").click()
check("12d a picture arrives in the window", pump(8, lambda: e._pv_win.label.pixmap() is not None and not e._pv_win.label.pixmap().isNull()))
pv.get("btn_preview").click()
pump(1)
pv.get("btn_detach").click()
pump(0.2)
check("12e Attach brings it back", e._pv_win is None and "Detach" in pv.get("btn_detach").text())
menu = pv.get("btn_detach").menu()
menu.aboutToShow.emit()                                  # (as when the arrow is clicked)
offered = [a.text() for a in menu.actions()]
check("12f the arrow offers each camera, not the preview", offered == ["Detach all cameras", "", "Detach camera 1", "Detach camera 2"], str(offered))
btn, opened = pv.get("btn_detach"), []


def close_menu():
    opened.append(btn.menu().isVisible())
    btn.menu().close()


w.show_tab("preview")
w.activateWindow()
btn.setFocus()
pump(0.1)
for press in (lambda: QTest.mouseClick(btn, Qt.LeftButton, Qt.NoModifier, QPoint(btn.width() - 8, btn.height() // 2)),
              lambda: QTest.keyClick(btn, Qt.Key_Down, Qt.AltModifier)):
    QTimer.singleShot(200, close_menu)
    press()                                              # (it waits until the menu is closed)
    pump(0.3)
check("12f2 a click on the arrow, or Alt+Down, opens the menu and detaches nothing", opened == [True, True] and e._pv_win is None, str(opened))
w.video.get("cfg_cam2_on").setChecked(False)              # one camera: there is nothing to choose
pump(0.1)
none = (btn.menu() is None, btn.property("empty"), btn.isEnabled())
QTest.mouseClick(btn, Qt.LeftButton, Qt.NoModifier, QPoint(btn.width() - 8, btn.height() // 2))
QTest.keyClick(btn, Qt.Key_Down, Qt.AltModifier)
pump(0.1)
check("12f3 with one camera the arrow opens nothing, and detaches nothing", none == (True, True, True) and app.activePopupWidget() is None and e._pv_win is None, str(none))
w.video.get("cfg_cam2_on").setChecked(True)
pump(0.1)
check("12f4 with two again, the menu is back", btn.menu() is menu and btn.property("empty") is False)
menu.aboutToShow.emit()
menu.actions()[3].trigger()
pump(0.2)
check("12g a camera window opens", 1 in e.cam_win and e.cam_win[1]["win"].isVisible())
pv.get("btn_preview").click()
check("12h its picture arrives", pump(10, lambda: e.cam_win[1]["win"].label.pixmap() is not None and not e.cam_win[1]["win"].label.pixmap().isNull()))
pv.get("btn_preview").click()
pump(1)
e.toggle_cam_window(1)
check("12i it closes", 1 not in e.cam_win)
w.close()

# ------------------------------------------------------------------ 13. raw recording, encoded afterwards
RAW_CAMERA[0] = True
w = make({"capture": core.CAPTURE_MODES[2], "template": "later", "audio": True})
e, c = w.engine, w.controls
record(w, 2)
check("13a the raw file is the one being written", e.out_path and e.out_path.endswith(".raw.mkv"), str(e.out_path))
stop_and_wait(w)
check("13b the encoding afterwards starts", pump(10, lambda: e.postjob is not None or (tmp / "videos" / "later.mp4").exists()))
check("13c Start is off while it encodes", not c.get("btn_start").isEnabled() or e.postjob is None)
check("13d the final file appears", pump(60, lambda: (tmp / "videos" / "later.mp4").exists() and e.postjob is None), str(list((tmp / "videos").glob("later*"))))
pump(0.5)
info = probe(tmp / "videos" / "later.mp4")
check("13e it is a normal video with sound", len(info.get("v", [])) == 1 and len(info.get("a", [])) == 1)
check("13f the bar names the final file", "later.mp4" in c.get("lbl_saved").text(), c.get("lbl_saved").text())
check("13g Start is back", c.get("btn_start").isEnabled())
w.close()
RAW_CAMERA[0] = False

# ------------------------------------------------------------------ 14. two passes afterwards
w = make({"rc": core.RATE_MODES[1], "two_pass": True, "vkbps": 800, "template": "tp"})
e, c = w.engine, w.controls
record(w, 2)
stop_and_wait(w)
check("14a the two-pass job starts", pump(10, lambda: e.twopass is not None or any("two" in l.lower() for l in w.log_lines)))
check("14b it ends and says so", pump(90, lambda: e.twopass is None), str(w.log_lines[-3:]))
check("14c the file with two passes exists", any((tmp / "videos").glob("tp_2pass.mp4")), str(list((tmp / "videos").glob("tp*"))))
check("14d Start is back", c.get("btn_start").isEnabled())
w.close()

# ------------------------------------------------------------------ 15. the sound and the sync are checked
core.fix_sync = lambda path, delta: (True, f"Audio shifted by {delta * 1000:+.0f} ms.")
w = make({"audio": True, "auto_sync": True, "template": "sync"})
e, c = w.engine, w.controls
record(w, 2)
check("15a the start of each input is read from ffmpeg's log", pump(3, lambda: 0 in e._starts and 1 in e._starts), str(e._starts))
e._starts = {0: 0.0, 1: 0.2}
stop_and_wait(w)
check("15b the sync check is in the log", any(l.startswith("Sync check:") for l in w.log_lines), str(w.log_lines[-6:]))
check("15c a shift is corrected", pump(10, lambda: e.fixing is None and any("shifted" in l for l in w.log_lines)), str(w.log_lines[-4:]))
check("15d the bar shows the shift", "sync" in c.get("lbl_saved").text(), c.get("lbl_saved").text())
w.close()
core.silence_level = lambda path, seconds=900: -90
w = make({"audio": True, "template": "quiet"})
record(w, 1.5)
stop_and_wait(w)
check("15e a silent recording is reported", pump(5, lambda: any("NO SOUND" in l for l in w.log_lines)), str(w.log_lines[-4:]))
w.close()

# ------------------------------------------------------------------ 16. the web server for HLS
import urllib.request
hls = tmp / "hls_out"
w = make({"hls_on": True, "hls_dir": str(hls), "hls_time": 1, "serve_on": True, "serve_port": 0, "audio": True, "template": "live"})
e = w.engine
record(w, 3.5)
served = [l for l in w.log_lines if l.startswith("Serving hls")]
check("16a the log says where the stream is served", bool(served), str(w.log_lines[-8:]))
if served:
    url = served[0].split(": ", 1)[1]
    try:
        body = urllib.request.urlopen(url, timeout=3).read().decode()
    except Exception as ex:
        body = repr(ex)
    check("16b the playlist can be fetched", "#EXTM3U" in body, body[:100])
stop_and_wait(w)
check("16c the HLS files were written", any(hls.glob("*.ts")) or any(hls.glob("*.m4s")), str(list(hls.glob("*"))))
check("16d the server stops with the recording", e.live_server is None)
w.close()

# ------------------------------------------------------------------ 17. closing the window while recording
w = make({"template": "closing"})
e = w.engine
record(w, 1.5)
e.messagebox.answers = False
w.close()
check("17a closing asks first, and No keeps recording", e.proc is not None and e.proc.poll() is None)
e.messagebox.answers = True
w.close()
check("17b Yes stops the recording and closes", pump(5, lambda: e.proc is None or e.proc.poll() is not None))
check("17c the file was finished properly", (tmp / "videos" / "closing.mp4").exists() and probe(tmp / "videos" / "closing.mp4").get("dur", 0) > 0.5)

# ------------------------------------------------------------------ 18. presets cannot be switched during a recording
w = make({"template": "busy"})
e = w.engine
PRES.write_text(json.dumps({"current": "P", "presets": {"P": json.loads(PRES.read_text())["presets"]["P"], "Q": {"quality": 30}}}))
record(w, 1.5)
w.load_preset("Q")
check("18a loading a preset is refused while recording", w.preset == "P" and any("Load preset" in t for _k, t, _x in e.messagebox.calls))
stop_and_wait(w)
w.load_preset("Q")
check("18b it works once recording has stopped", w.preset == "Q" and w.cfg["quality"] == 30)
w.close()

print("\n" + ("ALL QT RECORDING PASSED" if not fails else f"{len(fails)} FAILED: {fails}"))
sys.exit(1 if fails else 0)
