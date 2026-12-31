"""A screen of X11 beside a camera whose pictures come half a second late: it keeps its pictures. ffmpeg 7 and newer stop the inputs that they do not
wait for, and an X11 screen loses its pictures then (see ScreenFeed in ffrec.py).
  t_qt_x11.py real     records the screen of $DISPLAY (run it under xvfb-run); without "real" that screen is made up, and loses pictures in the same way"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REAL = sys.argv[1:] == ["real"]
ROOT = Path(__file__).resolve().parent.parent
os.environ["XDG_SESSION_TYPE"] = "x11"
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(ROOT / "qt"))
from PySide6.QtWidgets import QApplication  # noqa: E402
import ffrec_qt as q  # noqa: E402

fails, made = [], []


def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  [{extra}]" if (extra and not cond) else ""))
    if not cond:
        fails.append(name)


app = QApplication.instance() or QApplication([])
core = q.load_core()
tmp = Path(tempfile.mkdtemp(prefix="ffrec_x11_"))
q.use_presets_file(core, tmp / "presets.json")
core.list_cameras = lambda: [("Camera", "/dev/video0")]
core.detect_modes = lambda dev: {"640x480": [30]}
core.list_microphones = lambda: [(core.DEFAULT_MIC, "default")]
core.source_info = lambda src: {"name": src, "mute": False, "volume": 100}
if not REAL:
    from systems import linux
    linux.xrandr_monitors = lambda: [("Screen-1", 1280, 720, 0, 0)]
real_popen = subprocess.Popen


def fake_popen(cmd, *a, **k):
    """The camera and the sound are made up, with the time of day as real ones have it."""
    if isinstance(cmd, list) and cmd and cmd[0] == "ffmpeg" and "-i" in cmd:
        made.append(cmd)
        out, i = [cmd[0]], 1
        while i < len(cmd):
            j = cmd.index("-i", i) if "-i" in cmd[i:] else len(cmd)
            seg, src = cmd[i:j], cmd[j + 1] if j < len(cmd) else ""
            kind = seg[seg.index("-f") + 1] if "-f" in seg and j < len(cmd) else ""
            if kind in ("v4l2", "pulse") or kind == "x11grab" and not REAL:
                val = lambda name: seg[seg.index(name) + 1]
                n = min(seg.index(x) for x in ("-f", "-framerate", "-video_size", "-input_format", "-ts", "-thread_queue_size") if x in seg)
                keep = seg[:n] + [x for o in ("-itsoffset", "-copyts") if o in seg[n:] for x in ((o, val(o)) if o == "-itsoffset" else (o,))]
                if kind == "pulse":
                    new = "aevalsrc=0.3*sin(2*PI*440*t):s=48000,arealtime,asetpts='st(0,if(eq(N,0),RTCTIME/1000000/TB-PTS,ld(0)));PTS+ld(0)'"
                elif kind == "v4l2":
                    new = "testsrc2=size=640x480:rate=30,realtime=limit=30,setpts='st(0,if(eq(N,0),(RTCTIME/1000000-0.5)/TB-PTS,ld(0)));PTS+ld(0)'"
                else:
                    rate = val("-framerate")
                    new = f"testsrc2=size={val('-video_size')}:rate={rate},format=bgr0,realtime=limit={1.2 / int(rate):.3f},settb=1/1000000,setpts='RTCTIME/(1000000*TB)'"
                out += keep + ["-f", "lavfi", "-i", new]
            else:
                out += cmd[i:j + 2]
            i = j + 2
        cmd = out
    return real_popen(cmd, *a, **k)


core.subprocess.Popen = fake_popen


def pump(seconds, until=lambda: False):
    end = time.time() + seconds
    while time.time() < end and not until():
        app.processEvents()
        time.sleep(0.01)
    return until()


def record(seconds=4, size="854x480", **preset):
    """(the streams, times of the pictures, the log, the commands)"""
    base = {"folder": str(tmp / "out"), "hw": False, "stop_delay": 0, "fps": "30", "template": "rec", "audio": True, "monitor": False, "rec_preview": True, "device": SCREEN, "res": size}
    Path(core.PRESETS_FILE).write_text(json.dumps({"current": "P", "presets": {"P": dict(base, **preset)}}), encoding="utf-8")
    w = q.Window(core, q.DEFAULT_UI_DIR, "P", watch=False)
    e = w.engine
    e.messagebox.silent = True
    pump(0.5)
    begin = len(made)
    w.controls.get("btn_start").click()
    pump(20, lambda: e.proc is not None)
    pump(20, lambda: e._prog[0] not in (None, "N/A") and not str(e._prog[0]).startswith("00:00:00.0"))
    pump(seconds)
    w.controls.get("btn_stop").click()
    pump(30, lambda: e.proc is None and not e.fixing)
    pump(0.3)
    log, file = w.pages["log"].get("txt_log").toPlainText(), e.last_saved
    w.close()
    ask = lambda *what: subprocess.run(["ffprobe", "-v", "error", *what, str(file)], capture_output=True, text=True).stdout
    got = json.loads(ask("-show_entries", "stream=codec_name,codec_type,pix_fmt,start_time,duration", "-of", "json") or "{}").get("streams", []) if file else []
    times = sorted(float(x.strip(",")) for x in ask("-select_streams", "v", "-show_entries", "packet=pts_time", "-of", "csv=p=0").split() if x.strip(",") != "N/A") if file else []
    return got, times, log, [c for c in made[begin:] if "volumedetect" not in c]


new = core.ffmpeg_number() >= core.SCREEN_APART
print(f"     {core.ffmpeg_in_use()}: the screen {'has an ffmpeg of its own' if new else 'is in the same ffmpeg'}")
late = json.dumps([{"on": True, "dev": "Camera", "res": "640x480", "fps": "30"}])

SCREEN = next(label for label, path in core.list_screens("x11", (1280, 720)) if path.startswith("screen:x11"))
got, times, log, cmds = record(layout=core.LAYOUT_PIP, xcams=late)
rate, gap = (len(times) - 1) / max(0.1, times[-1] - times[0]) if len(times) > 1 else 0, max((b - a for a, b in zip(times, times[1:])), default=9)
print(f"     {rate:.1f} pictures per second, longest gap {gap * 1000:.0f} ms")
grabs = [c for c in cmds if "x11grab" in c]
check("1a a screen beside a slow camera keeps its pictures", rate > (22 if REAL else 26) and gap < 0.3, f"{rate:.1f} {gap:.2f} " + log[-900:])
check("1b picture and sound, on one clock", [s["codec_type"] for s in got] == ["video", "audio"] and "on one clock" in log, f"{got} " + log[-900:])
check("1c with a new ffmpeg the screen has one of its own, with an old one it is as before", len(cmds) == 1 + new and len(grabs) == 1 and "/dev/video0" in cmds[0]
      and ("libx264" in grabs[0]) != new and (not new or REAL or "scale=854:480:flags=bilinear,format=yuv420p" in grabs[0]), str(cmds))                          # (the screen of xvfb is not offered in that size)
m = re.search(r"started after: (.*)", log)
check("1d the log knows when each of them started", bool(m) and "screen" in m.group(1), log[-900:])

got, times, log, cmds = record(2,)
check("2a the screen with a microphone", [s["codec_type"] for s in got] == ["video", "audio"] and len(times) > 30, f"{got} {len(times)} " + log[-900:])

got, times, log, cmds = record(1.5, audio=False)
check("2b only the screen stays in one ffmpeg", [s["codec_type"] for s in got] == ["video"] and len(cmds) == 1, f"{got} {len(cmds)} " + log[-900:])

got, times, log, cmds = record(1.5, "Original", fps="5", capture=core.CAPTURE_MODES[1])
check("2c raw to disk with a microphone", [s["codec_name"] for s in got] == ["rawvideo", "pcm_s16le"], f"{got} " + log[-900:])

got, times, log, cmds = record(1.5, "Original", fps="5", capture=core.CAPTURE_MODES[1], audio=False)
check("2d and of only the screen", [s["codec_name"] for s in got] == ["rawvideo"], f"{got} " + log[-900:])

# the graphics card, and what else a command says before its first source
cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-vaapi_device", "/dev/dri/renderD128", "-copyts", "-thread_queue_size", "16", "-itsoffset", "1.5", "-f", "x11grab", "-framerate", "30",
       "-video_size", "1280x720", "-draw_mouse", "1", "-i", ":0+0,0", "-f", "pulse", "-i", "default", "-vf", "format=nv12,hwupload", "-c:v", "h264_vaapi", "out.mp4"]
main, alone = core.screen_apart(cmd)
if new:
    check("3 the command that encodes keeps its graphics card", main == ["ffmpeg", "-hide_banner", "-nostdin", "-vaapi_device", "/dev/dri/renderD128", "-copyts", "-itsoffset", "1.5", "-f", "nut", "-i",
          core.SCREEN, *cmd[cmd.index(":0+0,0") + 1:]] and "-vaapi_device" not in alone and alone[alone.index("-i") + 1] == ":0+0,0", f"{main} {alone}")
else:
    check("3 nothing changes with an old ffmpeg", main == cmd and alone is None)

print("\n" + ("ALL X11 PASSED" if not fails else f"{len(fails)} FAILED: {fails}"))
sys.exit(1 if fails else 0)
