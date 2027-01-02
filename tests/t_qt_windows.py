"""systems/windows.py: how it reads ffmpeg's lists and writes its commands, the connections with ffmpeg, and the whole window with real
recordings, stopped with the key q. Cameras, microphones and the screen are made up, with the clock that DirectShow has. It runs on Linux
and on Windows; there it also asks the real system what it can."""
import array
import ast
import ctypes  # noqa: F401            (before sys.platform is changed)
import json
import math
import os
import re
import socket  # noqa: F401
import struct
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.request
import wave
from pathlib import Path

REAL = os.name == "nt"
for stream in (sys.stdout, sys.stderr):
    stream.reconfigure(encoding="utf-8", errors="replace")
if sys.argv[1:] == ["desktop"] and os.name == "nt":
    os.environ["QT_QPA_PLATFORM"] = "windows"                        # real windows, on the screen
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
PART = sys.argv[1] if len(sys.argv) > 1 else ""                     # "": what is quick; "record", "files": real recordings; "again": one of them several times; "desktop": windows on the screen; "real": what Windows itself says
ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "qt")]
tmp = Path(tempfile.mkdtemp(prefix="ffrec windows, it's "))         # (a folder name that needs care)
fails = []


def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  [{extra}]" if (extra and not cond) else ""), flush=True)
    if not cond:
        fails.append(name)


was, sys.platform = sys.platform, "win32"
import systems  # noqa: E402
sys.platform = was
from systems import windows  # noqa: E402
import ffrec_qt as q  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

# ------------------------------------------------------------------ 1. what ffmpeg says about the devices
LIST = r'''[in#0 @ 00000235e7c2e780] "Desk Camera" (video)
[in#0 @ 00000235e7c2e780]   Alternative name "@device_pnp_\\?\usb#vid_0001&pid_0001&mi_00#1&2&0&0000#{65e8773d-8f56-11d0-a3b9-00a0c9223196}\global"
[in#0 @ 00000235e7c2e780] "Desk Camera" (video)
[in#0 @ 00000235e7c2e780]   Alternative name "@device_pnp_\\?\usb#vid_0001&pid_0002&mi_00#1&2&0&0000#{65e8773d-8f56-11d0-a3b9-00a0c9223196}\global"
[in#0 @ 00000235e7c2e780] "Made by a program" (video)
[in#0 @ 00000235e7c2e780]   Alternative name "@device_sw_{860BB310-5D01-11D0-BD3B-00A0C911CE86}\{00000000-0000-0000-0000-000000000001}"
[in#0 @ 00000235e7c2e780] "Câmera (card)" (audio, video)
[in#0 @ 00000235e7c2e780]   Alternative name "@device_sw_{both}"
[in#0 @ 00000235e7c2e780] "Microfone (Áudio)" (audio)
[in#0 @ 00000235e7c2e780]   Alternative name "@device_cm_{33D9A762-90C8-11D0-BD43-00A0C911CE86}\wave_{AAAAAAAA-0000-0000-0000-000000000001}"
[in#0 @ 00000235e7c2e780] "Desk Mic" (audio)
[in#0 @ 00000235e7c2e780]   Alternative name "@device_cm_{33D9A762-90C8-11D0-BD43-00A0C911CE86}\wave_{AAAAAAAA-0000-0000-0000-000000000002}"
Error opening input file dummy.
'''
MODES = '''[in#0 @ 0000022ca7d0cc80] DirectShow video device options (from video devices)
[in#0 @ 0000022ca7d0cc80]  Pin "Capture" (alternative pin name "0")
[in#0 @ 0000022ca7d0cc80]   pixel_format=yuyv422  min s=640x480 fps=30 max s=640x480 fps=30
[in#0 @ 0000022ca7d0cc80]   vcodec=mjpeg  min s=640x480 fps=5 max s=640x480 fps=30
[in#0 @ 0000022ca7d0cc80]   vcodec=mjpeg  min s=640x480 fps=5 max s=640x480 fps=30 (pc, bt470bg/bt709/unknown, center)
[in#0 @ 0000022ca7d0cc80]   vcodec=mjpeg  min s=1280x720 fps=29.97 max s=1280x720 fps=60.0002
'''
cams, mics = windows.read_devices(LIST)
check("1a cameras by name, two with the same one", list(cams) == ["Desk Camera", "Desk Camera (2)", "Made by a program", "Câmera (card)"]
      and cams["Desk Camera (2)"].endswith("pid_0002&mi_00#1&2&0&0000#{65e8773d-8f56-11d0-a3b9-00a0c9223196}\\global"), str(cams))
check("1b microphones, and a device that is both", list(mics) == ["Câmera (card)", "Microfone (Áudio)", "Desk Mic"], str(mics))
check("1c a computer without devices", windows.read_devices("[in#0 @ 1] Could not enumerate video devices (or none found).\n") == ({}, {}))
SAID = {"-list_devices": LIST, "-list_options": MODES}
windows._dshow = lambda *args: SAID.get(args[0], "")
CAM, MIC = cams["Desk Camera"], mics["Desk Mic"]
got = windows.detect_modes(CAM)
check("1d the sizes and rates of MJPEG", got == {"1280x720": [60, 50, 30], "640x480": [30, 25, 24, 20, 15, 10, 5]}, str(got))
SAID["-list_options"] = MODES.replace("mjpeg", "h999").replace("fps=30", "fps=29.97")
got = windows.detect_modes(cams["Desk Camera (2)"])
check("1e a camera without MJPEG, at 29.97", got == {"640x480": [30]} and windows.CAM_FORMAT[cams["Desk Camera (2)"]] == "yuyv422", str(got))
SAID["-list_options"] = ""
check("1f a camera that says nothing", windows.detect_modes("@none") == {})
SAID["-list_options"] = MODES

# ------------------------------------------------------------------ 2. the commands
windows._default_microphone = lambda: "{aaaaaaaa-0000-0000-0000-000000000002}"
windows._outputs = lambda: [(0, (0, 0, 1920, 1080)), (1, (-1280, 0, 1280, 720))]
windows._ddagrab_works = lambda n, place: n == 0
SHIFT = 1_700_000_000.0                          # what the clock of DirectShow is behind the time of day
windows.clock_shift = lambda new=False: SHIFT
cam = ["-thread_queue_size", "1024", "-f", "v4l2", "-ts", "mono2abs", "-input_format", "mjpeg", "-video_size", "1280x720", "-framerate", "30"]
got = windows.native(["ffmpeg", "-nostdin", *cam, "-i", CAM, "-f", "pulse", "-i", "default", "-c", "copy", "o.mkv"], keys=True)
check("2a camera and microphone", got == ["ffmpeg", "-thread_queue_size", "1024", "-f", "dshow", "-rtbufsize", "300M", "-use_video_device_timestamps", "0", "-vcodec", "mjpeg", "-video_size", "1280x720",
      "-framerate", "30", "-i", "video=" + CAM, "-f", "dshow", "-rtbufsize", "20M", "-audio_buffer_size", "50", "-i", "audio=" + MIC, "-c", "copy", "o.mkv"], str(got))
got = windows.native(["ffmpeg", *cam[:2], "-f", "v4l2", "-input_format", "yuyv422", "-video_size", "640x480", "-framerate", "30", "-i", cams["Desk Camera (2)"], "o"])
check("2b the own format and exact rate of a camera", got[got.index("-pixel_format") + 1] == "yuyv422" and got[got.index("-framerate") + 1] == "29.97", str(got))
got = windows.native(["ffmpeg", "-nostdin", "-copyts", "-itsoffset", "-1700000100.5", *cam, "-i", cams["Made by a program"], "o"])
check("2c its clock becomes the time of day", float(got[got.index("-itsoffset") + 1]) == -100.5 and got[1] == "-nostdin", str(got))
check("2d its pictures have the time of arrival", got[got.index("-use_video_device_timestamps") + 1] == "0")
screen = lambda size, at: windows.native(["ffmpeg", "-thread_queue_size", "16", "-f", "x11grab", "-framerate", "30", "-video_size", size, "-draw_mouse", "1", "-i", f":0+{at}", "o"])
got = screen("800x600", "100,50")
check("2e a part of the first screen", "ddagrab=output_idx=0:framerate=30:offset_x=100:offset_y=50:video_size=800x600:draw_mouse=1," in got[got.index("-i") + 1], str(got))
for name, args in (("a screen where that does not work", ("1280x720", "-1280,0")), ("all the screens", ("3200x1080", "-1280,0"))):
    got = screen(*args)
    check(f"2f {name}", got[got.index("-f") + 1] == "gdigrab" and got[got.index("-offset_x") + 1] == "-1280" and got[got.index("-video_size") + 1] == args[0], str(got))
got = windows.native(["ffmpeg", "-nostdin", "-copyts", "-thread_queue_size", "1024", "-itsoffset", "-1700000100.5", "-f", "pulse", "-i", windows.default_monitor(), "o"])
check("2g0 the system sound comes from ffrec, and has the time of day", got[got.index("-itsoffset") + 1] == "-1700000100.5" and got[got.index("-f") + 1] == "matroska"
      and got[got.index("-i") + 1].startswith("http://127.0.0.1:") and windows.native(["ffmpeg", "-f", "pulse", "-i", windows.default_monitor()])[-1] == got[got.index("-i") + 1], str(got))
same = ["ffmpeg", "-f", "lavfi", "-i", "testsrc2", "-i", "a b.mp4", "-map", "0:v", "-f", "null", "-"]
check("2g other commands stay as they are", windows.native(same) == same)
# (read, not loaded: the module for Linux needs what Python does not have on Windows)
names = next(ast.literal_eval(n.value) for n in ast.parse((ROOT / "systems/linux.py").read_text(encoding="utf-8")).body
             if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "__all__")
check("2h the module has the names of the one for Linux", set(windows.__all__) == set(names) and all(hasattr(windows, n) for n in windows.__all__))
sys.path[:0] = [str(ROOT / "packaging/windows")]
import build  # noqa: E402
with tempfile.TemporaryDirectory() as folder:
    build.copy_program(folder)
    try:
        got = build.imports(Path(folder))
    except SystemExit as e:
        got = [str(e)]
check("2i the package knows every module that the program needs", "PySide6.QtWidgets" in got and "subprocess" in got, str(got))
got = [(number.split(".")[0], name) for number, (name, *_rest) in build.FFMPEG.items()]
texts = {f: (ROOT / f).read_text(encoding="utf-8") for f in ("README.md", "packaging/release_notes.py", ".github/workflows/appimage.yml")}
lost = [(f, name) for f, text in texts.items() for _n, name in got if not re.search(r"ffrec\.[\w.{}$]+" + name + r"\.windows\.zip", text)]
check("2j two packages, as on Linux: ffmpeg 6 is the default, and the release and the texts know both", got == [("6", ""), ("8", "-ffmpeg8")] and not lost, f"{got} {lost}")


class Beeps:
    """In place of _Loopback: what the computer plays is a beep of 0.2 s at every whole second. In between nothing comes, as on Windows."""
    now, gone, opened, last = "a", False, 0, 0

    def __init__(self, form=None):
        if Beeps.gone:
            raise OSError("no device")
        Beeps.opened += 1
        self.form, self.n, self.device = form or windows.SoundForm(), round(time.time() * 100), Beeps.now
        if self.n - Beeps.last < 10:             # right after another one: 20 ms are missing in between
            self.n = Beeps.last + 2

    def read(self):
        if Beeps.gone:
            raise OSError("it was unplugged")
        out, size = [], self.form.rate // 100
        while self.n / 100 + 0.02 < time.time():
            if self.n % 100 < 20:
                out.append((self.n / 100, array.array("f", [0.5 * math.sin(k / size * 20 * math.pi) for k in range(size) for _ in range(2)]).tobytes()))
            self.n += 1
        Beeps.last = self.n
        return out

    def moved(self):
        return self.device != Beeps.now

    def close(self):
        pass


windows._Loopback = Beeps


class MadeUp:
    """In place of _Camera: a camera with a zoom, a tilt, both kinds of focus and some controls of the picture."""
    can = {("camera", 3): (100, 500, 10, 100, 2), ("camera", 1): (-36, 36, 1, 0, 2), ("camera", 6): (0, 250, 5, 20, 3), ("picture", 0): (0, 255, 1, 128, 2),
           ("picture", 7): (2800, 6500, 10, 4600, 3), ("picture", 1): (5, 5, 1, 5, 2)}
    now, asked, open = {}, [], 0

    def __init__(self, name):
        if name != CAM:
            raise OSError("the camera is not connected")
        MadeUp.open += 1

    def range(self, part, number):
        return self.can.get((part, number))

    def get(self, part, number):
        return self.now.setdefault((part, number), (self.can[part, number][3], self.can[part, number][4] & 1 or 2)) if (part, number) in self.can else None

    def set(self, part, number, value, mode):
        self.asked.append((part, number, value, mode))
        low, high = self.can[part, number][:2]
        if low <= value <= high:
            self.now[part, number] = value, mode
        return low <= value <= high

    def close(self):
        MadeUp.open -= 1


windows._Camera = MadeUp


def beeps(path):
    """The seconds at which the beeps of a file begin."""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-vn", "-af", "silencedetect=n=-30dB:d=0.3", "-f", "null", "-"], capture_output=True, text=True)
    # (ffmpeg 8 also says it at the end of the sound)
    end = float(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=duration", "-of", "csv=p=0", str(path)],
                               capture_output=True, text=True).stdout.strip().strip(",") or 0) - 0.05
    return [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr) if float(x) < end]


def length(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)], capture_output=True, text=True)
    return float(r.stdout or 0)


# ------------------------------------------------------------------ 3. connections, and stopping
if PART == "":
    # the controls of the camera itself
    can = windows.list_ctrls(CAM)
    check("3c1 the controls of a camera, with the names of Linux", can == {
        "zoom_absolute": {"type": "int", "min": 100, "max": 500, "step": 10, "default": 100, "value": 100, "inactive": False},
        "tilt_absolute": {"type": "int", "min": -36, "max": 36, "step": 1, "default": 0, "value": 0, "inactive": False},
        "focus_automatic_continuous": {"type": "bool", "default": 1, "value": 1, "inactive": False},
        "focus_absolute": {"type": "int", "min": 0, "max": 250, "step": 5, "default": 20, "value": 20, "inactive": True},
        "brightness": {"type": "int", "min": 0, "max": 255, "step": 1, "default": 128, "value": 128, "inactive": False},
        "white_balance_automatic": {"type": "bool", "default": 1, "value": 1, "inactive": False},
        "white_balance_temperature": {"type": "int", "min": 2800, "max": 6500, "step": 10, "default": 4600, "value": 4600, "inactive": True}}, str(can))
    check("3c2 what ffrec makes of them", windows.detect_caps(CAM) == {"hw_zoom": (100, 500, 10, 100), "hw_pan": {"pan_x": None, "pan_y": (-36, 36, 1, 0)},
          "hw_flip": {"flip_h": False, "flip_v": False}, "hw_af": "focus_automatic_continuous", "hw_focus": (0, 250, 5, 20)}, str(windows.detect_caps(CAM)))
    none = {"hw_zoom": None, "hw_pan": {"pan_x": None, "pan_y": None}, "hw_flip": {"flip_h": False, "flip_v": False}, "hw_af": None, "hw_focus": None}
    check("3c3 a screen, a camera that is a program, and one that is gone have none", windows.detect_caps(CAM, True) == windows.detect_caps(cams["Made by a program"])
          == windows.detect_caps(cams["Desk Camera (2)"]) == none)
    done = [windows.set_camera_control(CAM, n, x) for n, x in (("zoom_absolute", 300), ("focus_automatic_continuous", 0), ("focus_absolute", 60), ("zoom_absolute", 900), ("gain", 3))]
    check("3c4 they are set", [r.returncode for r in done] == [0, 0, 0, 1, 1] and [windows.read_camera_control(CAM, n) for n in (
        "zoom_absolute", "focus_automatic_continuous", "focus_absolute", "gain")] == [300, 0, 60, None] and all(r.stderr for r in done[3:]) and MadeUp.open == 0, str(done) + str(MadeUp.now))
    windows.set_camera_control(CAM, "focus_automatic_continuous", 1)
    check("3c5 the automatic focus comes back", windows.read_camera_control(CAM, "focus_automatic_continuous") == 1 and MadeUp.asked[-1] == ("camera", 6, 60, 1), str(MadeUp.asked))
    MadeUp.now.clear()

    # the timeline of the system sound: (time, how many samples)
    form = windows.SoundForm()
    line, short = windows.Timeline(form, 100.0), lambda parts: [(round(t, 4), len(x) // form.frame) for t, x in parts]
    sound = b"\1" * form.frame * 480
    got = [short(line.put(100.25, sound)), short(line.put(100.262, sound)), short(line.put(100.2, sound)), short(line.put(100.33, sound))]
    check("3s1 missing sound becomes silence, up to the exact time", got[0] == [(100.0, 4800), (100.1, 4800), (100.2, 2400), (100.25, 480)], str(got))
    check("3s2 a small difference is evened out, an overlap is left out", got[1] == [(100.2601, 480)] and got[2] == [] and got[3][0][0] == 100.2701 and got[3][-1] == (100.33, 480), str(got))
    wide = windows.SoundForm(struct.pack("<HHIIHHHHI", 0xFFFE, 6, 96000, 96000 * 24, 24, 32, 22, 32, 0x3F) + b"\3\0" + bytes(14))
    check("3s3 the form of a device with six channels", (wide.channels, wide.rate, wide.frame, wide.bits, wide.point) == (6, 96000, 24, 32, True))

    def listen(name, seconds, *more):
        t = time.time()
        cmd = windows.native(["ffmpeg", "-v", "error", "-nostdin", "-y", "-copyts", "-itsoffset", f"{-t:.6f}", "-f", "pulse", "-i", windows.default_monitor(), "-t", str(seconds),
                              "-af", "aresample=async=1:first_pts=0", str(tmp / name)])
        return t, subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stderr=subprocess.PIPE, **windows.PROGRAM)
    time.sleep((0.5 - time.time()) % 1)              # (not while a beep begins, which would lose its first part)
    both = [listen("one.wav", 4), listen("two.wav", 4)]
    ends = [(p.wait(20), p.stderr.read()) for _t, p in both]
    late = [[abs((t + x + 0.5) % 1 - 0.5) for x in beeps(tmp / f)] for (t, _p), f in zip(both, ("one.wav", "two.wav"))]
    check("3s4 two programs record it at the same time, every beep at its exact time", ends == [(0, b"")] * 2 and all(len(x) >= 3 and max(x) < 0.003 for x in late), f"{ends} {late}")
    time.sleep((0.06 - time.time()) % 1)             # always the hard case: the other device, and the one that comes back, begin in the middle of a beep
    t, p = listen("moved.wav", 7)
    time.sleep(1.2)
    Beeps.now, before = "b", Beeps.opened
    time.sleep(1.3)
    Beeps.gone = True
    time.sleep(1)
    Beeps.gone = False
    done = p.wait(20)
    p.stderr.close()
    check("3s5 another device is chosen, and one is unplugged: the recording goes on", done == 0 and abs(length(tmp / "moved.wav") - 7) < 0.1 and Beeps.opened >= before + 2
          and len(good := [x for x in beeps(tmp / "moved.wav") if not 2.4 < x < 4.7]) >= 3 and all(abs((t + x + 0.5) % 1 - 0.5) < 0.001 for x in good), f"{done} {length(tmp / 'moved.wav')} {Beeps.opened - before} {beeps(tmp / 'moved.wav')}")
    Beeps.gone = True
    _t, p = listen("none.wav", 2)
    done = p.wait(20)
    p.stderr.close()
    Beeps.gone = False
    check("3s6 a computer that cannot play sound: silence", done == 0 and abs(length(tmp / "none.wav") - 2) < 0.1 and beeps(tmp / "none.wav") == [], str(done))
    end = time.time() + 5
    while (left := [x.name for x in threading.enumerate() if "_record" in x.name or "_serve" in x.name]) and time.time() < end:
        time.sleep(0.05)
    check("3s7 nothing goes on after that", not left, str(left))
    try:
        said = urllib.request.urlopen(windows.system_sound().address[:-1], timeout=5).status
    except urllib.error.HTTPError as e:
        said = e.code
    check("3s8 another program does not get it without the key", said == 404, str(said))

    a, b = windows.Link(to_program=True, large=True), windows.Link()
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-nostdin", "-f", "s16le", "-ar", "8000", "-ac", "1", "-i", a.address, "-f", "s16le", b.address], stdin=subprocess.DEVNULL,
                         **windows.PROGRAM, **windows.links_for([a, b]))
    windows.started(p, [a, b])
    out, back = a.open(0), b.open()
    view = memoryview(bytes(range(200)) * 200)
    while view:
        view = view[out.write(view):]
    out.close()
    got = back.read()
    check("3a sound goes to a program and comes back", got == bytes(range(200)) * 200 and p.wait(10) == 0, str(len(got)))
    back.close()
    a, b = windows.Link(), windows.Link(to_program=True)
    p = subprocess.Popen([sys.executable, "-c", "pass"], stdin=subprocess.DEVNULL, **windows.PROGRAM)
    windows.started(p, [a, b])
    t, end = time.time(), a.open(0).read(10)
    try:
        b.open(0).write(b"x")
        end = "it was written"
    except BrokenPipeError:
        pass
    check("3b a program that ends without connecting is the end", not end and time.time() - t < 10, str(end))
    a = windows.Link()
    a.close()
    check("3c nor does one wait that is not needed", a.open(0).read(1) in (b"", None))
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-re", "-f", "lavfi", "-i", "testsrc2=size=320x240", "-y", str(tmp / "q.mp4")], stdin=windows.STDIN, **windows.PROGRAM)
    time.sleep(2)
    windows.stop_ffmpeg(p)
    check("3d the key q ends a recording", p.wait(10) == 0)
    got = windows.read_fonts([("Arial (TrueType)", "arial.ttf"), ("Arial Bold (TrueType)", "arialbd.ttf"), ("Arial Bold Italic (TrueType)", "arialbi.ttf"), ("Arial Black (TrueType)", "ariblk.ttf"),
                              ("Cambria & Cambria Math (TrueType)", "cambria.ttc"), ("Modern (All res)", "modern.fon"), ("Mine (OpenType)", str(tmp / "mine.otf")), ("Only Italic (TrueType)", "i.ttf")], "F")
    check("3e the fonts: the bold file of each", got == {"Arial": os.path.join("F", "arialbd.ttf"), "Arial Black": os.path.join("F", "ariblk.ttf"), "Cambria": os.path.join("F", "cambria.ttc"),
                                                         "Mine": str(tmp / "mine.otf")}, str(got))
    was_native, windows.native = windows.native, lambda cmd, keys=False: ["ffmpeg", "-v", "error", "-nostdin", "-f", "lavfi", "-i", "sine=duration=1"] + was_native(cmd)[was_native(cmd).index("-ac"):]
    mic = windows.mic_stream("x", 48000)
    windows.native = was_native
    got = mic.stdout.read(4000)
    check("3f a microphone is heard through the output of its own program", len(got) > 0 and any(got), str(len(got)))
    mic.kill()
    mic.wait()
    mic.stdout.close()
    windows.stop_ffmpeg(p)                           # (once more: nothing happens)

# ------------------------------------------------------------------ 4. the window
app = QApplication([])
core = q.load_core()
# "Auto": the smallest size that fills its place, but never a slow one when there is a quicker one
slow = {"1920x1080": [5], "1280x720": [10], "640x480": [30, 15], "320x240": [30]}
got = [core.pick_mode_for(slow, (900, 700)), core.pick_mode_for(slow, (300, 200)), core.pick_mode_for(slow, (300, 200), whole=True), core.pick_mode_for(slow, (900, 700), wanted="1280x720"),
       core.pick_mode_for(slow, (300, 200), wanted_fps="15"), core.pick_mode_for(slow, (300, 200), wanted_fps="10"), core.pick_mode_for({"1920x1080": [5], "1280x720": [10]}, (600, 400)),
       core.pick_mode_for({"3840x2160": [30], "1920x1080": [60, 30]}, (3000, 2000), fps=60), core.pick_mode_for({"1920x1080": [60, 30], "640x480": [30]}, (600, 400), fps=60)]
want = [("640x480", 30), ("320x240", 30), ("640x480", 30), ("1280x720", 10), ("640x480", 15), ("1280x720", 10), ("1280x720", 10), ("3840x2160", 30), ("1920x1080", 60)]
check("1g the size of a camera with \"Auto\" is quick enough", got == want, str(got))
q.use_presets_file(core, tmp / "presets.json")


LATE = 0                                         # seconds that the pictures of a camera need to arrive


def fake(cmd):
    """The command with a made-up picture or sound for each DirectShow device and screen, with the times that a real one has."""
    out, i = [], 0
    while i < len(cmd):
        k = cmd.index("-i", i) if "-i" in cmd[i:] else len(cmd)
        seg, src = cmd[i:k], cmd[k + 1] if k < len(cmd) else ""
        kind = seg[seg.index("-f") + 1] if "-f" in seg else ""
        if k < len(cmd) and (kind == "dshow" or "ddagrab" in src):
            val = lambda name, other: seg[seg.index(name) + 1] if name in seg else other
            size, rate = val("-video_size", "640x480"), val("-framerate", "30")
            keep = [x for n in ("-thread_queue_size", "-itsoffset") if n in seg for x in (n, val(n, ""))]
            head = seg[:next(j for j, x in enumerate(seg) if x in ("-thread_queue_size", "-itsoffset", "-f"))]
            behind = 0 if "ddagrab" in src else SHIFT
            times = f"PTS='N/{{}}/TB+st(0,if(eq(N,0),(RTCTIME/1000000-{behind:.0f})/TB,ld(0)))'"
            if src.startswith("audio="):
                new = "aevalsrc=0.3*sin(2*PI*440*t):s=48000,arealtime,a" + "setpts=" + "'st(0,if(eq(N,0),(RTCTIME/1000000-%d)/TB-PTS,ld(0)));PTS+ld(0)'" % behind
            else:
                if "ddagrab" in src:
                    size, rate = re.search(r"video_size=(\w+)", src).group(1), re.search(r"framerate=(\d+)", src).group(1)
                if "ddagrab" in src:                 # (it has no pictures for the time in which nobody asked for them)
                    new = f"testsrc2=size={size}:rate={rate},realtime=limit={1.2 / int(rate):.3f},settb=1/1000000,setpts='RTCTIME/(1000000*TB)'"
                    out += head + keep + ["-f", "lavfi", "-i", new]
                    i = k + 2
                    continue
                new = f"testsrc2=size={size}:rate={rate},realtime=limit=30,setpts='st(0,if(eq(N,0),(RTCTIME/1000000-{behind + LATE:.3f})/TB-PTS,ld(0)));PTS+ld(0)'"
            out += head + keep + ["-f", "lavfi", "-i", new]
        else:
            out += cmd[i:k + 2]
        i = k + 2
    return out


made = []
native = core.native
core.native = lambda cmd, keys=False: (made.append(native(cmd, keys)), fake(made[-1]))[1]
core.source_start = lambda kind, t: t + SHIFT if t < SHIFT / 2 else t
if not REAL:
    windows.monitors = lambda: [("DISPLAY1", (0, 0, 1920, 1080), True)]
    windows.default_videos_dir = lambda: str(tmp)
    core.list_speakers = lambda: [("Speakers", "Speakers")]
core.list_cameras = lambda: windows._list_v4l2_cameras() + core.list_extra_inputs()


def pump(seconds, until=lambda: False):
    end = time.time() + seconds
    while time.time() < end and not until():
        app.processEvents()
        time.sleep(0.01)
    return until()


def window(**preset):
    base = {"folder": str(tmp / "vídeos"), "hw": False, "stop_delay": 0, "res": "640x480", "fps": "30", "template": "rec", "device": "Desk Camera"}
    Path(core.PRESETS_FILE).write_text(json.dumps({"current": "P", "presets": {"P": dict(base, **preset)}}), encoding="utf-8")
    w = q.Window(core, q.DEFAULT_UI_DIR, "P", watch=False)
    w.engine.messagebox.silent = True
    w.show()
    pump(0.3)
    return w


def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,codec_type,start_time,duration,width,height:format=duration", "-of", "json", str(path)],
                       capture_output=True, text=True)
    return json.loads(r.stdout or "{}")


def record(w, seconds=4, during=lambda: None):
    """(the streams of the file, the log)"""
    e = w.engine
    w.controls.get("btn_start").click()
    if not pump(10, lambda: e.rec_begun):
        return [], "it did not start"
    pump(20, lambda: e._prog[0] not in (None, "N/A") and not str(e._prog[0]).startswith("00:00:00.0"))
    pump(seconds)
    during()
    if e.proc is not None:                       # (the menu of the tray icon can have stopped it: the button is Start again then)
        w.controls.get("btn_start").click()
    pump(30, lambda: e.proc is None and not e.fixing)
    pump(0.3)
    log = w.pages["log"].get("txt_log").toPlainText()
    return (probe(e.last_saved).get("streams", []) if e.last_saved else []), log


if PART in ("", "record", "again", "desktop"):
    w = window()
    check("4a0 every tab is there", list(w.pages) == [k for k, _t, _f in w.TABS], str(list(w.pages)))
    check("4a no problem while the window is made", not [x for pg in w.pages.values() for x in pg.problems], str([pg.problems for pg in w.pages.values()]))
    shown = [n for pg in w.pages.values() for what, names in q.ABSENT.items() if what in windows.LACKS for n in names if pg.get(n) is not None and not pg.get(n).isHidden()]
    check("4b what Windows cannot do is not shown", not shown, str(shown))
    v = w.pages["video"]
    sounds = [v.get("cfg_aud1").itemText(i) for i in range(v.get("cfg_aud1").count())]
    check("4c the system sound is a choice", core.AUD_MICS_SYS in sounds and "System sound" in sounds, str(sounds))
    check("4d the cameras and the screen are in the list", all(x in w.pages["video"].cam_labels for x in ("Desk Camera", "Desk Camera (2)")) and any(x.startswith("Screen") for x in v.cam_labels), str(v.cam_labels))
if PART == "record":
    e = w.engine
    e._start_preview()
    pump(12, lambda: e._photo is not None)
    check("4e the live preview has a picture", e._photo is not None and "dshow" in made[-1], str(e.preview_err[-3:]))
    t = time.time()
    e._stop_preview()
    check("4f it ends at once", time.time() - t < 2.5, f"{time.time() - t:.1f} s")
    got, log = record(w)
    check("4g camera and microphone are recorded, stopped with q", [s["codec_name"] for s in got] == ["h264", "aac"] and 3 < float(got[0]["duration"]) < 9 and "terminating" not in log, str(got) + log[-600:])
    m = re.search(r"the audio started ([+-]\d+) ms", log)
    check("4h their start times are compared", bool(m) and abs(int(m.group(1))) < 3000, log[-800:])
    check("4i the log shows the command of Windows", "-f dshow" in log or "lavfi" in log)
    w.close()
    # the tray icon: all windows are hidden, and its menu shows them and stops the recording
    from PySide6.QtWidgets import QSystemTrayIcon
    there, seen, colors = QSystemTrayIcon.isSystemTrayAvailable, [], []
    QSystemTrayIcon.isSystemTrayAvailable = staticmethod(lambda: True)
    w = window(tray_hide=True, vcam_on=True, vcam_dev="/dev/video10")
    e = w.engine

    def menu():
        icon, act = e.tray, {a.text().strip("■ "): a for a in e.tray.menu.actions()}
        seen.extend([w.isVisible(), icon.icon.isVisible() or not REAL, icon.info.text()])
        shade = lambda: icon.icon.icon().pixmap(64, 64).toImage().pixelColor(32, 32).name()
        colors.append(shade())
        for on in (1, 0):
            e.tray_flash(on)
            colors.append(shade())
        act["Show ffrec window"].trigger()
        seen.append(pump(3, w.isVisible))
        act["Stop recording"].trigger()
        seen.append(pump(8, lambda: e.proc is None))
        seen.append(icon.poll() == 0 and e.tray is None)
    got, log = record(w, 2.5, menu)
    check("4i2 a preset of Linux that hides the windows and has a virtual webcam: it records, with an icon in the tray", len(got) == 2 and seen[:2] == [False, True]
          and "REC" in seen[2] and seen[3:] == [True] * 3 and w.isVisible() and "tray icon" in log and "v4l2" not in log, f"{seen} {got} " + str([x for x in log.splitlines() if "v4l2" in x or "tray" in x]))
    check("4i2b the icon is red, orange when the Stop button flashes, and red again", colors == ["#dc2626", "#ffc04d", "#dc2626"], str(colors))
    QSystemTrayIcon.isSystemTrayAvailable = staticmethod(lambda: False)
    got, log = record(w, 1)
    check("4i3 Windows shows no tray icons: the windows are minimized, and come back", len(got) == 2 and "no tray icons" in log and w.isVisible() and not w.isMinimized(), log[-600:])
    QSystemTrayIcon.isSystemTrayAvailable = there
    w.close()
    # the zoom of the camera itself
    MadeUp.now.clear()
    w = window(zoom_mode=core.ZOOM_CAMERA, zoom_hw=250, autofocus=False, focus=40)
    got, log = record(w, 1)
    check("4i4 the camera gets its zoom and its focus, and the picture is not zoomed again", MadeUp.now.get(("camera", 3)) == (250, 2) and MadeUp.now.get(("camera", 6)) == (40, 2)
          and "crop=" not in log and "was not set" not in log and len(got) == 2, f"{MadeUp.now} " + log[-600:])
    png = str(tmp / "zoom.png")
    was_native, windows.native = windows.native, core.native
    rc, err = windows.grab_zoom_frame(CAM, "640x480", 30, png, 400, 3)
    windows.native = was_native
    check("4i5 the zoom check has its picture", rc == 0 and os.path.exists(png) and MadeUp.now[("camera", 3)] == (400, 2), err)
    w.close()

    screen = next(x for x in v.cam_labels if x.startswith("Screen"))
    core.native = lambda cmd, keys=False: (made.append(native(cmd, keys)), fake(made[-1]))[1]
    if REAL:                                         # (the made-up answers of above: the first screen of any size)
        size = re.search(r"x11:(\d+)x(\d+)\+(-?\d+)\+(-?\d+)", dict(v.cam_map)[screen]).groups()
        windows._outputs = lambda: [(0, tuple(int(n) for n in (size[2], size[3], size[0], size[1])))]
    w = window(device=screen, res="1280x720", hw=True)
    got, log = record(w)
    check("4j screen and microphone, on one clock", [s["codec_name"] for s in got] == ["h264", "aac"] and "on one clock" in log, str(got) + log[-900:])
    m = re.search(r"started after: screen (-?\d+) ms, microphone (-?\d+) ms", log)
    check("4k both clocks are understood", bool(m) and all(-500 < int(x) < 5000 for x in m.groups()), log[-900:])
    print("     length of picture and sound:", [x["duration"] for x in got])
    check("4l they start together in the file", len(got) == 2 and abs(float(got[0]["start_time"]) - float(got[1]["start_time"])) < 0.2, str(got))
    w.close()

    # a camera whose pictures come half a second late: ffmpeg 8 stopped the screen meanwhile, and 3 of its pictures per second were left
    LATE = 0.5
    w = window(device=screen, res="1280x720", layout=core.LAYOUT_PIP, xcams=json.dumps([{"on": True, "dev": "Desk Camera", "res": "640x480", "fps": "30"}]))
    begin = len(made)
    got, log = record(w)
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "packet=pts_time", "-of", "csv=p=0", str(w.engine.last_saved)], capture_output=True, text=True)
    times = sorted(float(x.strip(",")) for x in r.stdout.split())
    rate, gap = (len(times) - 1) / max(0.1, times[-1] - times[0]) if times else 0, max((b - a for a, b in zip(times, times[1:])), default=9)
    print(f"     {rate:.1f} pictures per second, longest gap {gap * 1000:.0f} ms")
    check("4l2 a screen beside a slow camera keeps its pictures", rate > (24 if REAL else 28) and "on one clock" in log, f"{rate:.1f} {gap:.2f} " + log[-900:])
    alone = [c for c in made[begin:] if "rawvideo" in c and any("grab" in x for x in c)]
    check("4l3 it has an ffmpeg of its own, that makes it smaller, and the log shows both", len(alone) == 2 and ("scale=1280:720:flags=bilinear,format=yuv420p" in alone[0] or
          (REAL and "format=yuv420p" in alone[0]))   # (the screen of GitHub has 1024x768: it stays in that size)
          and "records the screen" in log and not any("grab" in x for c in made[begin:] if "libx264" in c for x in c), str(made[begin:]))
    check("4l4 that one ends with the recording", not [t for t in threading.enumerate() if "_read_errors" in t.name or "(_read)" in t.name], str(threading.enumerate()))
    w.engine._start_preview()
    check("4l5 the preview of both has a picture", pump(12, lambda: w.engine._photo is not None), str(w.engine.preview_err[-3:]))
    p = w.engine.preview_proc
    feed = p.feeds[0]
    dec = feed.dec
    w.engine._stop_preview()
    check("4l6 and leaves nothing behind", pump(3, lambda: feed.stopped and dec.poll() is not None))
    LATE = 0
    w.close()

    # the screen with the system sound: a beep at every whole second of the clock
    w = window(device=screen, res="1280x720", aud1="System sound")
    e = w.engine
    got, log = record(w)
    late = [(e._clock_t0 + x + 0.5) % 1 - 0.5 for x in beeps(e.last_saved)] if e.last_saved else []
    print("     the beeps, ms late:", [round(x * 1000) for x in late], " length of picture and sound:", [x["duration"] for x in got])
    check("4l7 screen and system sound, each beep at its time", [s["codec_name"] for s in got] == ["h264", "aac"] and "system sound" in log and len(late) >= 3
          and all(abs(x) < 0.04 for x in late), f"{late} {got} " + log[-900:])
    w.close()

    # only the screen, in its full size, without sound and without encoding (few pictures: they are large)
    w = window(device=screen, res="Original", fps="5", audio=False, capture=core.CAPTURE_MODES[1])
    got, log = record(w, 1)
    cmd = made[-1]
    check("4l8 raw to disk, only a screen", [s["codec_name"] for s in got] == ["rawvideo"] and got[0]["width"] > 640 and "copy" not in cmd, f"{got} {cmd} " + log[-900:])
    if w.engine.last_saved:
        Path(w.engine.last_saved).unlink()
    w.close()

if PART == "desktop":
    # a maximized window that is hidden and comes back: its contents fill it, as before
    from ctypes import wintypes as win_types
    q.desktop.set_icon(app)
    w.close()

    def state(w, name):
        """[maximized, the size inside the window for Qt, the same for Windows, the size of the contents, how much of the screen is not what the window should show (%)]"""
        c, inside, wrong = w.centralWidget() if hasattr(w, "centralWidget") else w, (w.width(), w.height()), 0
        if REAL:
            box = win_types.RECT()
            ctypes.WinDLL("user32").GetClientRect(win_types.HWND(int(w.winId())), ctypes.byref(box))
            inside = round(box.right / w.devicePixelRatio()), round(box.bottom / w.devicePixelRatio())
            at = w.mapToGlobal(w.rect().topLeft())
            shown, meant = w.screen().grabWindow(0, at.x(), at.y(), w.width(), w.height()).toImage(), w.grab().toImage()
            (ROOT / "pictures").mkdir(exist_ok=True)
            shown.save(str(ROOT / f"pictures/{name}.png"))
            spots = [(x, y) for x in range(4, min(shown.width(), meant.width()), 9) for y in range(4, min(shown.height(), meant.height()), 9)]
            wrong = round(100 * sum(abs(shown.pixelColor(*p).lightness() - meant.pixelColor(*p).lightness()) > 24 for p in spots) / max(1, len(spots)), 1)
        return [w.isMaximized(), (w.width(), w.height()), inside, (c.width(), c.height()), wrong]
    for biggest in (True, False):
        w = window()
        q.desktop.show_icon(app, w)
        if biggest:
            w.showMaximized()
        w.raise_()
        w.activateWindow()
        pump(1.5)
        was = state(w, f"before_{biggest}")
        w.engine.withdraw()
        pump(1.5)
        w.engine.deiconify()
        w.engine.lift()
        w.engine.focus_force()
        pump(2)
        now = state(w, f"after_{biggest}")
        print(f"NOTE maximized: {biggest}; before {was}, after {now}")
        check(f"7a a window that was hidden is as it was, maximized: {biggest}", was[0] == biggest and now[:4] == was[:4] and now[1] == now[2] and now[4] < was[4] + 3 and w.isVisible(), f"{was} {now}")
        if REAL:
            ask = ctypes.WinDLL("user32").SendMessageW
            ask.argtypes, ask.restype = [win_types.HWND, win_types.UINT, win_types.WPARAM, win_types.LPARAM], ctypes.c_ssize_t
            icons = [ask(int(w.winId()), 0x7F, size, 0) for size in (0, 1)]                                                      # WM_GETICON, small and big
            check(f"7b the window has its icons, maximized: {biggest}", all(icons), str(icons))
        w.showNormal()
        w.close()

if PART == "again":
    # The screen with the system sound froze once on GitHub, after 0.7 s, with ffmpeg 9.0.2. When it does so again, this says what each part is doing.
    w.close()
    screen = next(x for x in v.cam_labels if x.startswith("Screen"))
    if REAL:
        size = re.search(r"x11:(\d+)x(\d+)\+(-?\d+)\+(-?\d+)", dict(v.cam_map)[screen]).groups()
        windows._outputs = lambda: [(0, tuple(int(n) for n in (size[2], size[3], size[0], size[1])))]

    def doing():
        """What the threads of the sound and of the screen do, and what waits in them."""
        out, names = [], {t.ident: t.name for t in threading.enumerate()}
        for ident, frame in list(sys._current_frames().items()):
            at = traceback.extract_stack(frame)[-1]
            while frame and frame.f_code.co_name not in ("_serve", "_record", "_read", "_write"):
                frame = frame.f_back
            if not frame or "threading" in frame.f_code.co_filename:
                continue
            has, note = frame.f_locals, ""
            if isinstance(has.get("waiting"), list):
                note = f"{sum(map(len, has['waiting']))} bytes wait"
            elif "line" in has:
                note = f"{time.time() - has['line'].at:.2f} s behind"
            elif isinstance(has.get("self"), core.ScreenFeed):
                note = f"{has['self'].size} bytes wait"
            out.append(f"{names.get(ident)}: {frame.f_code.co_name}:{frame.f_lineno}, {at.name}:{at.lineno} {note}")
        return out
    froze = []
    for n in range(6):
        w = window(device=screen, res="1280x720", aud1="System sound")
        e, now = w.engine, []
        got, log = record(w, 3, lambda: now.extend(doing()))
        long = [float(x.get("duration", 0)) for x in got]
        print(f"     {n + 1}: length of picture and sound:", long, flush=True)
        if len(long) != 2 or min(long) < 2:
            froze.append(f"{n + 1}: {long} {now} " + log[-300:])
        w.close()
    check("4m the screen with the system sound, six times: it never freezes", not froze, f"{len(froze)} times; " + " | ".join(froze))

if PART == "files":
    # a video file as a camera, with its sound, that is paused; text on the picture
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=25:duration=20", "-f", "lavfi", "-i", "sine=duration=20", str(tmp / "clip.mp4")], check=True)
    core.add_source(str(tmp / "clip.mp4"))
    name = next(x["label"] for x in core.load_custom_inputs())
    core.media_info("url:" + str(tmp / "clip.mp4"))
    fx = [{"f": "text", "on": True, "p": dict(core.fx_defaults(core.VFX, "text"), text="It's: 100 %")}]
    w = window(device=name, res="Original", fps="Original", aud1=core.AUD_OWN, listen=False, vfx=json.dumps({"0": fx}))
    w.engine._start_preview()
    pump(12, lambda: w.engine._photo is not None)
    check("4m a video file with text in the preview", w.engine._photo is not None, str(w.engine.preview_err[:4] + w.engine.preview_err[-2:]))


    def pause():
        w.engine.pause_source(0, True)
        pump(1)
        w.engine.pause_source(0, False)
        pump(1)


    got, log = record(w, 2, pause)
    check("4n it is recorded with its sound, and paused", [s["codec_name"] for s in got] == ["h264", "aac"] and "Camera 1 paused" in log and "goes on" in log, str(got) + log[-900:])
    check("4o its pictures come through a socket", any("tcp://127.0.0.1:" in str(a) for a in made[-1]), str(made[-1])[:600])
    w.close()

    # live output beside the file, through "tee": file names of Windows inside its options
    w = window(hls_on=True, one_encode=True, hls_dir=str(tmp / "live"))
    got, log = record(w, 5)
    check("4p file and live output from one encode", [s["codec_name"] for s in got] == ["h264", "aac"] and (tmp / "live/index.m3u8").exists(), str(got) + log[-900:])
    w.close()

# ------------------------------------------------------------------ 5. encoders of graphics cards
if PART == "":
    # the pictures of a camera come a few ms sooner or later than they should: how many different ones per second does a video of 30 fps have?
    def pictures(even, late=0.02, rate=30):
        cmd = ["-f", "v4l2", "-framerate", str(rate), "-i", "x", "-filter_complex", "[0:v]fps=30[o]"]
        graph = (core.even_cameras(cmd) if even else cmd)[-1].replace("[0:v]", "[i]")
        source = f"color=black:s=16x16:r={rate}:d=12,format=gray,geq=lum='mod(N,250)',settb=1/1000000,setpts='(N/{rate}+0.007+{late}*random(0))/TB'[i];"
        out = subprocess.run(["ffmpeg", "-v", "error", "-filter_complex", source + graph, "-map", "[o]", "-f", "rawvideo", "-"], capture_output=True, stdin=subprocess.DEVNULL).stdout[::256]
        return round(sum(a != b for a, b in zip(out, out[1:])) / max(1, len(out)) * 30, 1)
    left = [pictures(False), pictures(True), pictures(True, 0), pictures(True, 0.02, 15)]
    print("     different pictures per second, as they come, made even, on time, and a camera with 15:", left)
    check("3p none of them is lost", left[0] < 26 and left[1] > 27.9 and left[2] > 29.5 and 14.5 < left[3] < 15.1, str(left))

    args = lambda **k: core.video_encoder_args(dict({"quality": 20, "vkbps": 5000}, **k), engine=k.pop("eng"))
    check("5a AMD", args(eng="amf") == ["-c:v", "h264_amf", "-quality", "speed", "-rc", "cqp", "-qp_i", "20", "-qp_p", "20", "-pix_fmt", "nv12"], str(args(eng="amf")))
    check("5b Intel, a steady bitrate", args(eng="qsv", rc=core.RATE_MODES[2]) == ["-c:v", "h264_qsv", "-preset", "veryfast", "-b:v", "5000k", "-maxrate", "5000k", "-bufsize", "10000k", "-pix_fmt", "nv12"])
    got = core.video_encoder_args({"stream_kbps": 3000, "fps": 30}, "live", engine="mf")
    check("5c Media Foundation, live", got == ["-c:v", "h264_mf", "-hw_encoding", "1", "-rate_control", "cbr", "-b:v", "3000k", "-maxrate", "3000k", "-g", "60", "-pix_fmt", "nv12"], str(got))
    got = [args(eng=e, codec="H.265 (HEVC)")[:2] for e in ("amf", "qsv", "mf")]
    check("5c2 H.265 has the same options, with its own encoder", got == [["-c:v", f"hevc_{e}"] for e in ("amf", "qsv", "mf")]
          and args(eng="amf", codec="H.265 (HEVC)")[2:] == args(eng="amf")[2:], str(got))
    works = core.tested_codecs("amf")
    check("5d a card that this computer does not have is not offered", works == set(), str(works))
    core._TESTS.clear()
    core._CAPS["encoders"] = {"h264_amf", "h264_mf", "libx264"}
    run = subprocess.run
    subprocess.run = lambda cmd, **k: subprocess.CompletedProcess(cmd, 0 if "h264_mf" in cmd else -1073741819, "", "frame=   15 fps=0.0" if "h264_mf" in cmd else "")
    try:
        v = dict(core.DEFAULTS, hw=True)
        check("5e Automatic takes the one that works, also after another one crashed", core.effective_engine(v) == "mf" and core.effective_engine(dict(v, hwapi="AMD (AMF)")) == "sw")
        check("5f and the processor does the other codecs", core.effective_engine(dict(v, codec="H.265 (HEVC)")) == "sw")
        # a card that also has H.265, beside one whose driver crashes
        asked, core._CAPS["encoders"] = [], {f"{c}_{e}" for c in ("h264", "hevc") for e in ("amf", "qsv", "mf")} | {"h264_nvenc", "hevc_nvenc", "av1_nvenc"}
        core._TESTS.clear()
        subprocess.run = lambda cmd, **k: (asked.append(cmd[cmd.index("-c:v") + 1]), subprocess.CompletedProcess(cmd, 0 if "amf" in asked[-1] else 1, "", "frame=   15 fps=0.0"))[1]
        hevc = dict(v, codec="H.265 (HEVC)")
        check("5f2 a card with H.265 does it", core.effective_engine(hevc) == "amf" and core.effective_engine(dict(v, codec="AV1")) == "sw"
              and core.hw_codecs("AMD (AMF)", v) == {"H.264", "H.265 (HEVC)"}, str(asked))
        check("5f3 H.265 is only tried where H.264 works", sorted(asked) == ["h264_amf", "h264_mf", "h264_nvenc", "h264_qsv", "hevc_amf"], str(asked))
    finally:
        subprocess.run = run
    check("5g what goes wrong is explained", "Privacy" in core.explain_error("[in#0 @ 1] Could not run graph (sometimes caused by a device already in use by other application)", True)
          and "resolution" in core.explain_error("[in#0] Could not set video options", False))

# ------------------------------------------------------------------ 6. the real Windows
if PART == "real":
    import importlib
    real = importlib.reload(windows)
    check("6a the screens", real.monitors() and all(m[1][2] > 0 for m in real.monitors()), str(real.monitors()))
    print("     screens:", real.monitors(), "reached by ddagrab:", real._outputs())
    check("6b the folders of the user", os.path.isabs(real.default_videos_dir()) and os.path.isabs(real.config_dir()), real.default_videos_dir())
    check("6c a font", os.path.exists(real.find_font()))
    fonts = real.find_fonts()
    check("6c2 the list of fonts", len(fonts) > 10 and "Arial" in fonts and all(os.path.exists(p) for p in fonts.values()), str(list(fonts.items())[:20]))
    check("6c3 the controls of the cameras are asked for", real.list_ctrls("@device_pnp_none") == {} and "not connected" in real.set_camera_control("@device_pnp_none", "zoom_absolute", 1).stderr,
          real.set_camera_control("@device_pnp_none", "zoom_absolute", 1).stderr)
    print("     controls:", {n: list(real.list_ctrls(d)) for n, d in real._list_v4l2_cameras()})
    print("     microphone:", repr(real._default_microphone()), " speakers:", real.list_speakers(), " cameras:", real._list_v4l2_cameras())
    check("6d the clock of DirectShow", abs(real.clock_shift(new=True) - (time.time() - time.monotonic())) < 5, f"{real.clock_shift()} {time.time() - time.monotonic()}")
    with wave.open(str(tmp / "s.wav"), "wb") as f:
        f.setparams((2, 2, 48000, 0, "NONE", ""))
        f.writeframes(bytes(48000))
    p = real.audio_play(str(tmp / "s.wav"))
    check("6e a sound that is played can be stopped", p is None or (p.poll() is None, p.terminate(), p.poll())[2] == 0)
    p = real.audio_stream("default", 48000)      # (a computer without speakers has none)
    print("     a player:", p)
    if p:
        t = time.time()
        for _ in range(25):
            p.stdin.write(bytes(7680))
        took = time.time() - t
        p.kill()
        check("6f sound is played at its own pace", 0.7 < took < 1.5 and p.poll() == 0, f"{took:.2f} s")
    # the system sound, while a tone is played (GitHub's computers may have no speakers: then it is silence)
    try:
        source, why = real._Loopback(), ""
        print("     system sound:", source.form.rate, "Hz,", source.form.channels, "channels,", source.form.bits, "bits, floating point:", source.form.point)
        source.close()
    except OSError as err:
        source, why = None, str(err)
        print("     no system sound:", err)
    check("6f2 the sound of Windows can be asked for", source is not None or "no device" in why, why)
    player, more = real.audio_stream("default", 48000), threading.Event()

    def tone():
        part = array.array("h", [int(8000 * math.sin(k * 2 * math.pi / 48)) for k in range(4800) for _ in range(2)]).tobytes()
        while player and not more.is_set():
            player.write(part)
    threading.Thread(target=tone, daemon=True).start()
    r = subprocess.run(real.native(["ffmpeg", "-hide_banner", "-nostats", "-y", "-f", "pulse", "-i", real.default_monitor(), "-t", "3", "-af", "volumedetect", str(tmp / "system.wav")]),
                       stdin=subprocess.DEVNULL, capture_output=True, **real.TEXT, timeout=60)
    more.set()
    loud = float((re.findall(r"max_volume: (\S+) dB", r.stderr) or ["-99"])[0])
    print("     recorded for 3 s, loudest:", loud, "dB")
    check("6f3 the system sound is recorded", r.returncode == 0 and abs(length(tmp / "system.wav") - 3) < 0.1 and (loud > -60 or not (player and source)), r.stderr[-500:])
    x, y, wide, high = real.monitors()[0][1]
    cmd = real.native(["ffmpeg", "-hide_banner", "-y", "-f", "x11grab", "-framerate", "15", "-video_size", f"{wide // 2 * 2}x{high // 2 * 2}", "-draw_mouse", "1", "-i", f":0+{x},{y}",
                       "-t", "2", "-pix_fmt", "yuv420p", str(tmp / "screen.mp4")])
    r = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, **real.TEXT, timeout=60)
    print("     ", " ".join(cmd))
    check("6g the real screen is recorded", r.returncode == 0 and probe(tmp / "screen.mp4").get("streams", [{}])[0].get("width") == wide // 2 * 2, r.stderr[-500:])
    print("     encoders:", {k: core.tested_codecs(k) for k in ("nvenc", "qsv", "amf", "mf")} if not core._TESTS.clear() and not core._CAPS.clear() else "")

print("\n" + ("ALL WINDOWS PASSED" if not fails else f"{len(fails)} FAILED: {fails}"))
sys.stdout.flush()
os._exit(1 if fails else 0)
