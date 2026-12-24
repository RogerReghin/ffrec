"""The sync of the live preview, measured with a simulated screen (GStreamer) and a camera that is slow to open: in the
joined picture, and between the windows of the screen and of the camera. The ball on the screen passes the middle at
every full second; the brightness of the camera is the part of the second that has passed."""
import json
import os
import shutil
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
    from PySide6.QtWidgets import QApplication
except ImportError:
    print("SKIP: PySide6 is not installed")
    sys.exit(0)
if not shutil.which("gst-launch-1.0") or subprocess.run(["gst-inspect-1.0", "videotestsrc"], capture_output=True).returncode:
    print("SKIP: needs GStreamer with videotestsrc")
    sys.exit(0)
import ffrec_qt as q

fails = []


def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  [{extra}]" if (extra and not cond) else ""))
    if not cond:
        fails.append(name)


app = QApplication.instance() or QApplication([])
core = q.load_core()
tmp = Path(tempfile.mkdtemp(prefix="ffrec_previewsync_"))
q.use_presets_file(core, tmp / "presets.json")
core.list_cameras = lambda: [("CamA", "/dev/video0"), ("CamB", "/dev/video2")]
core.list_screens = lambda *a, **k: [("Screen W", "screen:wayland")]
core.detect_modes = lambda d: {"640x480": [30], "320x240": [30]}
core.list_microphones = lambda: [(core.DEFAULT_MIC, "default")]
core.detect_caps = lambda dev, screen=False: {"hw_zoom": None, "hw_pan": {"pan_x": None, "pan_y": None},
                                              "hw_flip": {"flip_h": False, "flip_v": False}, "hw_af": None, "hw_focus": None}
real_feeder = core.feeder_cmd
OPENS = float(os.environ.get("OPENS", 0.4))                                      # seconds the camera needs


def feeder(feed, fps):
    c = real_feeder(feed, fps)
    return c[:c.index("pipewiresrc")] + ["videotestsrc", "is-live=true", "pattern=ball", "animation-mode=wall-time", "!",
                                         "video/x-raw,format=BGRx,width=1280,height=720,framerate=60/1"] + c[c.index("!"):]


core.feeder_cmd = feeder


def camera(path):
    try:
        with open(path, "wb") as f:
            time.sleep(OPENS)
            while True:
                f.write(bytes([int(20 + 200 * (time.time() % 1))]) * 4096 + bytes([128]) * 2048)
                f.flush()
                time.sleep(1 / 30)
    except BrokenPipeError:
        pass


class Reader(threading.Thread):
    """In the place of FrameReader: notes the moment and the contents of every picture."""
    made = []

    def __init__(self, stream, w, h):
        super().__init__(daemon=True)
        self.stream, self.w, self.h, self.got = stream, w, h, []
        Reader.made.append(self)

    def run(self):
        try:
            while len(data := self.stream.read(self.w * self.h * 3)) == self.w * self.h * 3:
                self.got.append((time.time(), data[1::3]))            # the green of every pixel is enough
        except (OSError, ValueError):
            pass

    def take(self):
        return None

    def ball(self, x1):
        """[(moment, number of the picture before it and the part of the way to the next)] when the ball passes the middle."""
        xs = []
        for _t, px in self.got:
            on = [x for y in range(0, self.h, 6) for x, p in enumerate(px[y * self.w:y * self.w + x1]) if p > 128]
            xs.append(sum(on) / len(on) if len(on) > 5 else None)
        out = []
        for i in range(1, len(xs)):
            a, b = xs[i - 1], xs[i]
            if None not in (a, b) and a < x1 / 2 <= b:
                part = (x1 / 2 - a) / (b - a)
                out.append((self.got[i - 1][0] + part * (self.got[i][0] - self.got[i - 1][0]), i - 1, part))
        return out

    def second(self, i, x):
        """The part of the second that the camera shows in picture i (its middle row, column x)."""
        return (self.got[i][1][self.h // 2 * self.w + x] * 219 / 255 + 16 - 20) / 200


core.FrameReader = Reader


def away(x):
    """Seconds, as the shortest way round the full second, in ms."""
    return round(((x + .5) % 1 - .5) * 1000)


def middle(xs):
    return sorted(xs)[len(xs) // 2] if xs else None


def measure(sync, windows):
    (tmp / "presets.json").write_text(json.dumps({"current": "P", "presets": {"P": {
        "folder": str(tmp), "hw": False, "device": "Screen W", "res": "1280x720", "fps": "30", "layout": core.LAYOUT_SIDE, "auto_sync": sync,
        "box_s1": "None", "box_s2": "None", "xcams": json.dumps([{"on": True, "dev": "CamA", "res": "640x480", "fps": "30"}])}}}))
    w = q.Window(core, q.DEFAULT_UI_DIR, "P", watch=False)
    e = w.engine
    e._keepalive, e.last_screen = True, (1280, 720)
    e._box_size = (640, 360)
    fifo = tmp / f"cam{sync}{windows}"
    os.mkfifo(fifo)
    spawn = e._spawn

    def fake(cmd, **kw):
        cmd = list(map(str, cmd))
        i = cmd.index("v4l2")
        j = cmd.index("/dev/video0")
        keep = cmd[cmd.index("-itsoffset", i):][:2] if "-itsoffset" in cmd[i:j] else []
        cmd[i - 1:j + 1] = ["-use_wallclock_as_timestamps", "1", *keep, "-f", "rawvideo", "-pixel_format", "yuv420p", "-video_size", "64x64",
                            "-framerate", "30", "-i", str(fifo)]
        threading.Thread(target=camera, args=(fifo,), daemon=True).start()
        return spawn(cmd, **kw)

    e._spawn = fake
    if windows:
        e.toggle_cam_window(0)
        e.toggle_cam_window(1)
    Reader.made.clear()
    e.feed = {"fd": os.open(os.devnull, os.O_RDONLY), "node": 1, "w": 1280, "h": 720, "keepalive": True, "portal": type("P", (), {"close": lambda s: None})()}
    t0 = time.time()
    e._start_preview_go()
    took = time.time() - t0
    end = time.time() + 8
    while time.time() < end:
        app.processEvents()
        time.sleep(.02)
    readers = list(Reader.made)
    e.shutdown()
    w.close()
    main = readers[-1]
    for r in readers:                            # the start is left out: the devices are still opening
        r.got = [g for g in r.got if g[0] > t0 + 3]
    joined, behind = [], []
    for t, i, part in main.ball(main.w // 2):
        joined.append(away(main.second(i, main.w * 3 // 4) + part * .1))
        behind.append(away(t))
    out = {"joined": middle(joined), "behind": middle(behind), "took": round(took * 1000), "pictures": len(main.got), "err": e.preview_err[-3:]}
    if windows:
        scr, cam = readers[0], readers[1]
        out["screen window behind"] = middle([away(t) for t, _i, _p in scr.ball(scr.w)])
        out["camera window behind"] = middle([away(t - cam.second(i, cam.w // 2)) for i, (t, _px) in enumerate(cam.got)])
    return out


old = sys.argv[1:] == ["off"]                     # only shows what it is without the automatic sync
for name, windows in (("joined picture", False), ("with a window for each", True)):
    got = measure(not old, windows)
    print(f"     {name}: {got}")
    if old:
        continue
    check(f"{name}: camera and screen fit", got["joined"] is not None and abs(got["joined"]) <= 100, str(got))
    check(f"{name}: the picture is shown soon", got["behind"] is not None and 0 <= got["behind"] < 450 and got["pictures"] > 35, str(got))
    if windows:
        a, b = got["screen window behind"], got["camera window behind"]
        check("the windows of the screen and of the camera show the same moment", None not in (a, b) and abs(a - b) <= 100, str(got))
print("\n" + ("ALL PREVIEW SYNC PASSED" if not fails else f"{len(fails)} FAILED: {fails}"))
sys.exit(1 if fails else 0)
