"""Windows 10 and 11: cameras and microphones with DirectShow, screens with ddagrab (Desktop Duplication) or gdigrab, and the small things
that ffrec asks of the system, with its own libraries. What could be asked of ffmpeg only once it runs is found out by a short try.

This file can also be loaded on Linux: the tests use what does not need Windows."""
import ctypes
import functools
import io
import locale
import os
import queue
import re
import secrets
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import wave
from contextlib import contextmanager

from languages import tr

from . import DEFAULT_MIC

__all__ = [
    "audio_play", "audio_stream", "big_temp_dir", "CAM_FORMAT", "config_dir", "current_modes", "DEFAULT_CAMERA", "default_monitor",
    "default_videos_dir", "desktop_modes", "detect_caps", "detect_modes", "feeder_cmd", "feeder_started", "find_font", "find_fonts", "fullscreen_freezes", "gpu_present",
    "grab_zoom_frame", "HIDDEN_CAMS", "host_env", "HW_APIS", "HW_FLIP_CTRL_ALL", "HW_PAN_CTRL_ALL", "HW_TESTED", "INSTALL_FFMPEG",
    "kernel_modes", "KNOWN_ERRORS", "LACKS", "Link", "links_for", "list_ctrls", "list_loopbacks",
    "list_microphones", "list_screens", "list_speakers", "_list_v4l2_cameras", "MENU_ENTRY", "mic_stream", "native", "notify", "open_path", "probe_stream",
    "PROGRAM", "read_camera_control", "real_size", "CAMERAS_UNEVEN", "SCREEN_APART", "ScreenPortal", "session_type", "set_camera_control", "show_in_folder",
    "source_info", "source_start", "started", "start_tray", "STDIN", "stop_ffmpeg", "system_language", "TEXT", "TRAY_CODE", "user_temp_dir"
]

DEFAULT_CAMERA = ""                              # none has a name that is known before: the first one of the list
HW_APIS = ("Automatic", "NVIDIA (NVENC)", "Intel (Quick Sync)", "AMD (AMF)", "Windows (Media Foundation)")
HW_TESTED = True
INSTALL_FFMPEG = "ffmpeg.exe has to be in the folder \"ffmpeg\" of ffrec. Unpack the whole .zip file of ffrec again."
KNOWN_ERRORS = (
    (r"could not set video options", "The camera rejected this resolution/FPS. Press 'Rescan' and pick a listed mode."),
    (r"could not run graph|device already in use|could not start", "The camera or microphone could not be started. Another app (browser, Teams, OBS…) may be using it: "
     "close it and try again. Else look in the Windows settings, under Privacy: desktop apps must be allowed to use the camera and the microphone."),
    (r"could not find (video|audio) (only )?device|could not enumerate (video|audio)", "A camera or microphone was not found. Check its connection and press 'Rescan'."),
    (r"ddagrab|gdigrab|duplicat", "The screen could not be captured. Windows does not allow it while it shows the lock screen or asks for permission."),
)
LACKS = frozenset(("VAAPI", "virtual webcam"))
CAMERAS_UNEVEN = True                            # (see _input) their times are made even: see even_cameras in ffrec.py
MENU_ENTRY = False
SCREEN_APART = 0                                 # (with every version of ffmpeg) the screen beside other sources has an ffmpeg of its own: see ScreenFeed in ffrec.py
STDIN = subprocess.PIPE                          # for the key q: see stop_ffmpeg
PROGRAM = {"creationflags": 0x08000000} if os.name == "nt" else {}              # CREATE_NO_WINDOW
TEXT = {"text": True, "encoding": "utf-8", "errors": "replace", **PROGRAM}

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if os.name == "nt":
    # ffmpeg has a folder of its own, beside ffrec.exe, or in the folder of the source code
    for _d in (os.path.join(os.path.dirname(sys.executable), "ffmpeg"), os.path.join(HERE, "ffmpeg")):
        if os.path.exists(os.path.join(_d, "ffmpeg.exe")):
            os.environ["PATH"] = _d + os.pathsep + os.environ.get("PATH", "")
            break
    # an ffmpeg that crashes in the driver of a graphics card (see test_encoders in ffrec.py) must not show a message
    ctypes.windll.kernel32.SetErrorMode(0x0001 | 0x0002)                         # SEM_FAILCRITICALERRORS, SEM_NOGPFAULTERRORBOX


def big_temp_dir():
    """Where large temporary files go."""
    return tempfile.gettempdir()


def config_dir():
    """The folder of the presets and settings."""
    return os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "ffrec")


# ------------------------------------------------------------------ connections with the programs that ffrec starts
class Link:
    """A one-way connection with a program that ffrec starts, besides its normal input and output: from it, or to it with
    to_program=True. `address` is what its command says. After it was started (see `started`): open(), or close().
    Windows has no pipes that ffmpeg could open by a number: this is a socket that only this computer reaches."""

    def __init__(self, to_program=False, large=False):
        self.mode, self.proc, self.closed = "wb" if to_program else "rb", None, False
        self.wait = socket.socket()
        if large:                                # pictures: with more room they need fewer turns
            for side in (socket.SO_SNDBUF, socket.SO_RCVBUF):
                self.wait.setsockopt(socket.SOL_SOCKET, side, 2 ** 20)
        self.wait.bind(("127.0.0.1", 0))
        self.wait.listen(1)
        self.wait.settimeout(0.1)
        self.address = f"tcp://127.0.0.1:{self.wait.getsockname()[1]}"

    def open(self, buffering=-1):
        """Our end, as a file. It does not wait for the program: the first reading or writing does."""
        raw = _LinkFile(self)
        if buffering == 0:
            return raw
        return io.BufferedReader(raw) if self.mode == "rb" else io.BufferedWriter(raw)

    def close(self):
        """It is not needed after all."""
        self.closed = True
        self.wait.close()


class _LinkFile(io.RawIOBase):
    def __init__(self, link):
        self.link, self.sock = link, None

    def readable(self):
        return self.link.mode == "rb"

    def writable(self):
        return self.link.mode == "wb"

    def _socket(self):
        """The connection, or None when the program has ended without making it."""
        link = self.link
        while self.sock is None and not link.closed:
            ended = link.proc is not None and link.proc.poll() is not None       # (asked first: it can connect and end at once)
            try:
                sock = link.wait.accept()[0]
            except TimeoutError:
                if ended:
                    link.close()
                continue
            except OSError:                      # closed meanwhile
                break
            sock.settimeout(None)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            self.sock = sock
            link.wait.close()
        return self.sock

    def readinto(self, room):
        sock = self._socket()
        try:
            return sock.recv_into(room) if sock else 0
        except OSError:                          # the program was stopped: the end, as with a pipe
            return 0

    def write(self, data):
        sock = self._socket()
        if sock is None:
            raise BrokenPipeError("the program has ended")
        return sock.send(data)

    def close(self):
        if not self.closed:
            self.link.close()
            sock = self.sock
            if sock is not None:
                try:
                    sock.shutdown(socket.SHUT_WR if self.link.mode == "wb" else socket.SHUT_RDWR)
                except OSError:
                    pass
                sock.close()
        super().close()


def links_for(links):
    """The options of subprocess for a program that uses these links."""
    return {}


def started(proc, links):
    """The program that uses these links has been started (None: it could not be)."""
    for link in links:
        link.proc = proc
        if proc is None:
            link.closed = True


def stop_ffmpeg(proc):
    """Ask ffmpeg to finish, with the key q: it writes the end of the file and quits."""
    try:
        proc.stdin.write(b"q")
        proc.stdin.flush()
    except (OSError, ValueError):                # it has ended already
        pass


# ------------------------------------------------------------------ the commands
RAW_FORMATS = ("yuyv422", "nv12", "yuv420p", "uyvy422", "bgr24", "rgb24", "bgr0", "bgra")     # in the order in which they are chosen
CAM_FORMAT = {}                                  # camera -> the ffmpeg input_format that it is read with
_RATES = {}                                      # (camera, size, fps) -> that rate as DirectShow has it (29.97 for 30)


def native(cmd, keys=False):
    """An ffmpeg command as this system needs it. ffrec writes cameras, microphones and screens as on Linux: v4l2, pulse and x11grab.
    `keys`: ffmpeg gets STDIN."""
    out, seg = [], []
    clocked, i = "-copyts" in cmd, 0
    while i < len(cmd):
        if cmd[i] == "-nostdin" and keys:
            i += 1
        elif cmd[i] == "-i" and i + 1 < len(cmd):
            out += _input(seg, str(cmd[i + 1]), clocked)
            seg, i = [], i + 2
        else:
            seg.append(cmd[i])
            i += 1
    return out + seg


def _input(seg, src, clocked):
    """One input: its options, then -i and its source."""
    seg = list(seg)

    def take(name):
        """The value of an option, which is taken out."""
        if name not in seg:
            return None
        k = seg.index(name)
        value = seg[k + 1]
        del seg[k:k + 2]
        return value
    kind = seg[seg.index("-f") + 1] if "-f" in seg else ""
    if kind not in ("v4l2", "pulse", "x11grab"):
        return seg + ["-i", src]
    take("-f")
    if kind == "x11grab":
        w, h = (int(x) for x in take("-video_size").split("x"))
        x, y = (int(n) for n in re.search(r"\+(-?\d+),(-?\d+)$", src).groups())
        return seg + _screen_input((x, y, w, h), take("-framerate"), take("-draw_mouse") or "1")
    if src == SYSTEM_SOUND:                      # (its times are the time of day already)
        return seg + ["-f", "matroska", "-i", system_sound().address]
    take("-ts")
    if clocked and "-itsoffset" in seg:          # ffrec counts from the time of day; DirectShow has a clock of its own
        k = seg.index("-itsoffset") + 1
        if not str(seg[k]).startswith("@"):      # (not known yet: only for the log)
            seg[k] = f"{float(seg[k]) + clock_shift(new=True):.6f}"
    if kind == "pulse":
        return seg + ["-f", "dshow", "-rtbufsize", "20M", "-audio_buffer_size", "50", "-i", "audio=" + _microphone(src)]
    fmt, size, rate = take("-input_format"), take("-video_size"), take("-framerate")
    # The time at which a picture arrives, not the one that the camera gives it: that of a real webcam was half a second too early, all the
    # time, and so was its picture beside the sound. A camera made by a program (OBS) can have times that mean nothing.
    how = ["-f", "dshow", "-rtbufsize", "300M", "-use_video_device_timestamps", "0"]
    if fmt:
        how += ["-pixel_format", fmt] if fmt in RAW_FORMATS else ["-vcodec", fmt]
    if size:
        how += ["-video_size", size]
    if rate:
        how += ["-framerate", _RATES.get((src, size, str(rate)), str(rate))]
    return seg + how + ["-i", "video=" + src]


_SHIFT = [None]


def clock_shift(new=False):
    """Seconds from the clock of DirectShow (the milliseconds since Windows was started) to the time of day."""
    if _SHIFT[0] is None or new:
        ticks = ctypes.windll.winmm.timeGetTime
        ticks.restype = ctypes.c_uint32
        first, end = ticks(), time.perf_counter() + 0.05
        while (now := ticks()) == first and time.perf_counter() < end:           # (it can move in steps of 15 ms: at a step it is right)
            pass
        _SHIFT[0] = time.time() - now / 1000
    return _SHIFT[0]


def source_start(kind, seconds):
    """The time of day of what ffmpeg calls the start of an input of this kind."""
    return seconds + clock_shift() if kind == "dshow" else seconds


# ------------------------------------------------------------------ cameras and microphones
HIDDEN_CAMS = set()                              # (cameras that ffrec writes to: only on Linux)
HW_PAN_CTRL_ALL = {"pan_x": "pan_absolute", "pan_y": "tilt_absolute"}
HW_FLIP_CTRL_ALL = {"flip_h": "horizontal_flip", "flip_v": "vertical_flip"}


def _dshow(*args):
    """What ffmpeg says about DirectShow devices."""
    try:
        return subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", *args], stdin=subprocess.DEVNULL, capture_output=True, **TEXT, timeout=15).stderr
    except (OSError, subprocess.TimeoutExpired):
        return ""


def read_devices(text):
    """({name shown: name for ffmpeg} of the cameras, the same of the microphones), from ffmpeg's list. ffmpeg gets the long names: they
    stay the same, and two devices never share one."""
    found, last = {"video": {}, "audio": {}}, None
    for line in text.splitlines():
        m = re.search(r'\] +"(.*)" \((video|audio|none|audio, video|video, audio)\)\s*$', line)
        if m:
            last = (m.group(1), m.group(2))
            continue
        m = re.search(r'\] +Alternative name "(.*)"\s*$', line)
        if m and last:
            name, kinds = last
            for kind in found:
                if kind in kinds:
                    label, n = name, 2
                    while label in found[kind]:
                        label, n = f"{name} ({n})", n + 1
                    found[kind][label] = m.group(1)
            last = None
    return found["video"], found["audio"]


_SEEN = [0.0, None]


def _devices():
    """The cameras and the microphones. Windows needs half a second for the answer, and several lists ask at the same time: it is good
    for two seconds."""
    if _SEEN[1] is None or time.monotonic() - _SEEN[0] > 2:
        _SEEN[1] = read_devices(_dshow("-list_devices", "true", "-f", "dshow", "-i", "dummy"))
        _SEEN[0] = time.monotonic()
    return _SEEN[1]


def _list_v4l2_cameras():
    """[(label, name for ffmpeg)] of every camera. (It has the name that it has on Linux.)"""
    return list(_devices()[0].items())


_MICS = {}                                       # name for ffmpeg -> label


def list_microphones():
    """[(label, name for ffmpeg)]: the default of the system first, then every input device."""
    mics = _devices()[1]
    _MICS.clear()
    _MICS.update((path, label) for label, path in mics.items())
    return [(DEFAULT_MIC, "default"), *mics.items()]


def _microphone(name):
    """The name for ffmpeg of a microphone; "default": the one that is chosen in Windows now."""
    if name not in ("", "default"):
        return name
    if not _MICS:
        list_microphones()
    wanted = _default_microphone().lower()
    return next((path for path in _MICS if wanted and wanted in path.lower()), next(iter(_MICS), "default"))


def source_info(name):
    """{'name', 'mute', 'volume'} of a microphone; the last two are not known here."""
    path = _microphone(name)
    return {"name": _MICS.get(path, path), "mute": None, "volume": None}


def read_modes(text):
    """{format: {size: {rounded fps: the rate as it is written}}} from ffmpeg's list of what a camera can do."""
    out = {}
    for m in re.finditer(r"(vcodec|pixel_format)=(\S+)\s+min s=(\d+x\d+) fps=([\d.]+) max s=(\d+x\d+) fps=([\d.]+)", text):
        _what, fmt, small, low, big, high = m.groups()
        for size in {small, big}:
            rates = out.setdefault(fmt, {}).setdefault(size, {})
            for rate in (high, *(str(r) for r in (60, 50, 30, 25, 24, 20, 15, 10, 5) if float(low) <= r <= float(high))):
                rates.setdefault(round(float(rate)), rate)
    return out


def detect_modes(device):
    """{'3840x2160': [30, 15], ...} of MJPEG when the camera has it, else of the first other format that ffmpeg can read, or {}."""
    found = read_modes(_dshow("-list_options", "true", "-f", "dshow", "-i", "video=" + device))
    pick = next((f for f in ("mjpeg", *RAW_FORMATS, "h264") if f in found), None)
    if pick is None:
        return {}
    CAM_FORMAT[device] = pick
    for size, rates in found[pick].items():
        for fps, rate in rates.items():
            _RATES[(device, size, str(fps))] = rate if float(rate) < fps else str(fps)

    def pixels(size):
        w, h = size.split("x")
        return int(w) * int(h)
    return {s: sorted((r for r in found[pick][s] if r), reverse=True) for s in sorted(found[pick], key=pixels, reverse=True)}


# The controls of a camera, with the names that they have on Linux: (where DirectShow has it, its number there, is it the automatic mode of it?)
_CONTROLS = {
    "zoom_absolute": ("camera", 3, False), "pan_absolute": ("camera", 0, False), "tilt_absolute": ("camera", 1, False),
    "focus_automatic_continuous": ("camera", 6, True), "focus_absolute": ("camera", 6, False),
    "brightness": ("picture", 0, False), "contrast": ("picture", 1, False), "hue": ("picture", 2, False), "saturation": ("picture", 3, False),
    "sharpness": ("picture", 4, False), "gamma": ("picture", 5, False), "backlight_compensation": ("picture", 8, False), "gain": ("picture", 9, False),
    "white_balance_automatic": ("picture", 7, True), "white_balance_temperature": ("picture", 7, False)}
_AUTO, _MANUAL = 1, 2


class _Camera:
    """The controls of a camera (IAMCameraControl and IAMVideoProcAmp). They can be used while ffmpeg records it. OSError: there is no such camera."""

    def __init__(self, name):
        ole, p, self.parts, held = ctypes.windll.ole32, ctypes.POINTER(ctypes.c_void_p), {}, []
        ole.CoInitializeEx(None, 0)

        def new():
            held.append(ctypes.c_void_p())
            return held[-1]
        maker, every, context, found = new(), new(), new(), new()
        try:
            ole.CreateBindCtx(0, ctypes.byref(context))
            if ole.CoCreateInstance(ctypes.byref(_guid("{62BE5D10-60EB-11D0-BD3B-00A0C911CE86}")), None, 1,
                                    ctypes.byref(_guid("{29840822-5B84-11D0-BD3B-00A0C911CE86}")), ctypes.byref(maker)) < 0:
                raise OSError("DirectShow does not answer")
            _method(maker, 3, ctypes.c_void_p, p, ctypes.c_uint32)(_guid("{860BB310-5D01-11D0-BD3B-00A0C911CE86}"), ctypes.byref(every), 0)     # the cameras
            while every and not found:
                one, text = new(), ctypes.c_void_p()
                if _method(every, 3, ctypes.c_uint32, p, ctypes.c_void_p)(1, ctypes.byref(one), None) != 0:                 # Next
                    raise OSError("the camera is not connected")
                if _method(one, 20, ctypes.c_void_p, ctypes.c_void_p, p)(context, None, ctypes.byref(text)) < 0:            # GetDisplayName
                    continue
                here = ctypes.wstring_at(text.value).replace(":", "_")           # (as ffmpeg writes it)
                ole.CoTaskMemFree(text)
                if here == name and _method(one, 8, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, p)(                  # BindToObject
                        context, None, _guid("{56A86895-0AD4-11CE-B03A-0020AF0BA770}"), ctypes.byref(found)) < 0:
                    raise OSError("the camera does not answer")
            if not found:
                raise OSError("the camera is not connected")
            for part, number in (("camera", "{C6E13370-30AC-11D0-A18C-00A0C9118956}"), ("picture", "{C6E13360-30AC-11D0-A18C-00A0C9118956}")):
                here = ctypes.c_void_p()
                if _method(found, 0, ctypes.c_void_p, p)(_guid(number), ctypes.byref(here)) >= 0:                           # QueryInterface
                    self.parts[part] = here
        finally:
            for obj in reversed(held):
                _release(obj)

    def range(self, part, number):
        """(lowest, highest, step, usual value, which modes it has), or None."""
        got = [ctypes.c_long() for _ in range(5)]
        if part not in self.parts or _method(self.parts[part], 3, ctypes.c_long, *[ctypes.POINTER(ctypes.c_long)] * 5)(number, *map(ctypes.byref, got)) < 0:
            return None
        return tuple(x.value for x in got)

    def get(self, part, number):
        """(value, mode), or None."""
        value, mode, p = ctypes.c_long(), ctypes.c_long(), ctypes.POINTER(ctypes.c_long)
        if part not in self.parts or _method(self.parts[part], 5, ctypes.c_long, p, p)(number, ctypes.byref(value), ctypes.byref(mode)) < 0:
            return None
        return value.value, mode.value

    def set(self, part, number, value, mode):
        return part in self.parts and _method(self.parts[part], 4, ctypes.c_long, ctypes.c_long, ctypes.c_long)(number, value, mode) >= 0

    def close(self):
        for obj in self.parts.values():
            _release(obj)
        self.parts = {}


@contextmanager
def _camera(device):
    """The controls of a camera. (Those that a program makes have none, and nothing of that program is loaded here.)"""
    if not device.startswith("@device_pnp_"):
        raise OSError("this camera has no controls")
    camera = _Camera(device)
    try:
        yield camera
    finally:
        camera.close()


def list_ctrls(device):
    """{name: {"type", "min", "max", "step", "default", "value", "inactive"}} of what the camera can do by itself."""
    out = {}
    try:
        with _camera(device) as camera:
            for name, (part, number, auto) in _CONTROLS.items():
                can, now = camera.range(part, number), camera.get(part, number)
                if can is None or now is None:
                    continue
                low, high, step, usual, modes = can
                if auto and modes & _AUTO:
                    out[name] = {"type": "bool", "default": 1, "value": int(bool(now[1] & _AUTO)), "inactive": False}
                elif not auto and high > low and modes & _MANUAL:
                    out[name] = {"type": "int", "min": low, "max": high, "step": max(1, step), "default": usual, "value": now[0], "inactive": bool(now[1] & _AUTO)}
    except OSError:
        pass
    return out


def detect_caps(dev, screen=False):
    """What a camera can do by itself: zoom, pan/tilt, auto-focus and manual focus. (DirectShow has no flip.)"""
    can = {} if screen else list_ctrls(dev)
    span = lambda name: tuple(can[name][k] for k in ("min", "max", "step", "default")) if name in can else None
    zoom = span("zoom_absolute")
    return {"hw_zoom": zoom, "hw_pan": {k: span(c) if zoom else None for k, c in HW_PAN_CTRL_ALL.items()},
            "hw_flip": {"flip_h": False, "flip_v": False},
            "hw_af": "focus_automatic_continuous" if "focus_automatic_continuous" in can else None, "hw_focus": span("focus_absolute")}


def set_camera_control(device, name, value):
    """Change one control of a camera. Returns it like a program that has ended: its return code and its message."""
    why = "the camera does not have it"
    try:
        if name in _CONTROLS:
            part, number, auto = _CONTROLS[name]
            with _camera(device) as camera:
                now = camera.get(part, number)
                if now is not None:
                    done = camera.set(part, number, now[0], _AUTO if value else _MANUAL) if auto else camera.set(part, number, int(value), _MANUAL)
                    why = "" if done else "the camera did not accept it"
    except OSError as e:
        why = str(e)
    return subprocess.CompletedProcess([], 1 if why else 0, "", why)


def read_camera_control(device, name):
    """The value a control of a camera has now, or None."""
    part, number, auto = _CONTROLS.get(name, ("", 0, False))
    with _camera(device) as camera:
        now = camera.get(part, number)
    return None if now is None else int(bool(now[1] & _AUTO)) if auto else now[0]


def grab_zoom_frame(device, res, fps, out_png, zoom_value, seconds=5):
    """Record from the camera for a few seconds with its own zoom at zoom_value (set again once it runs, because cameras may forget it) and
    keep the last picture. Returns (ffmpeg's exit code, its error text)."""
    set_camera_control(device, "zoom_absolute", zoom_value)
    p = subprocess.Popen(native(["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-f", "v4l2", "-input_format", CAM_FORMAT.get(device, "mjpeg"),
                                 "-video_size", res, "-framerate", str(fps), "-i", device, "-vf", "fps=2,scale=320:-2", "-update", "1", "-t", str(seconds), out_png]),
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, **TEXT)
    for wait in (0.4, 0.8, 1.3):
        time.sleep(wait)
        set_camera_control(device, "zoom_absolute", zoom_value)
    try:
        return p.returncode if p.poll() is not None else p.wait(seconds + 20), p.stderr.read()
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()
        return 1, "the camera did not answer in time"


def list_loopbacks():
    return []


SYSTEM_SOUND = "@system"                         # in a command of ffrec: what the computer plays; see SystemSound


def default_monitor():
    return SYSTEM_SOUND


# ------------------------------------------------------------------ screens
class _Rect(ctypes.Structure):
    _fields_ = [(n, ctypes.c_int32) for n in ("left", "top", "right", "bottom")]


class _OutputDesc(ctypes.Structure):             # DXGI_OUTPUT_DESC
    _fields_ = [("name", ctypes.c_uint16 * 32), ("rect", _Rect), ("attached", ctypes.c_int32), ("rotation", ctypes.c_uint32),
                ("monitor", ctypes.c_void_p)]


class _MonitorInfo(ctypes.Structure):            # MONITORINFOEXW
    _fields_ = [("size", ctypes.c_uint32), ("rect", _Rect), ("work", _Rect), ("flags", ctypes.c_uint32), ("name", ctypes.c_uint16 * 32)]


def _text(units):
    return bytes(units).decode("utf-16-le", "replace").split("\0")[0]


def _place(r):
    """(x, y, w, h) of a rectangle."""
    return r.left, r.top, r.right - r.left, r.bottom - r.top


@contextmanager
def _real_pixels():
    """Inside it Windows gives the real pixels of a scaled screen, whatever the program said about itself."""
    fn = getattr(ctypes.windll.user32, "SetThreadDpiAwarenessContext", None)
    if fn is None:
        yield
        return
    fn.restype, fn.argtypes = ctypes.c_void_p, [ctypes.c_void_p]
    old = fn(-4)                                 # PER_MONITOR_AWARE_V2
    try:
        yield
    finally:
        if old:
            fn(old)


def _method(obj, number, *types):
    """Method `number` of a COM object."""
    table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    call = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *types)(table[number])
    return lambda *args: call(obj, *args)


def _release(obj):
    if obj:
        _method(obj, 2)()


def _guid(text):
    out = (ctypes.c_byte * 16)()
    ctypes.windll.ole32.CLSIDFromString(ctypes.c_wchar_p(text), ctypes.byref(out))
    return out


def monitors():
    """[(name, (x, y, w, h), is it the main one?)] in real pixels."""
    out = []
    user = ctypes.windll.user32
    user.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]

    def one(monitor, _dc, _rect, _data):
        info = _MonitorInfo(size=ctypes.sizeof(_MonitorInfo))
        if user.GetMonitorInfoW(monitor, ctypes.byref(info)):
            out.append((_text(info.name).replace("\\\\.\\", ""), _place(info.rect), bool(info.flags & 1)))
        return 1
    callback = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(one)
    user.EnumDisplayMonitors.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
    with _real_pixels():
        user.EnumDisplayMonitors(None, None, ctypes.cast(callback, ctypes.c_void_p), None)
    return out


def _outputs():
    """[(number, (x, y, w, h))] of the screens that ddagrab reaches: those of the first graphics card, that are not turned."""
    out, factory, card = [], ctypes.c_void_p(), ctypes.c_void_p()
    p = ctypes.POINTER(ctypes.c_void_p)
    try:
        with _real_pixels():
            if ctypes.windll.dxgi.CreateDXGIFactory1(ctypes.byref(_guid("{770AAE78-F26F-4DBA-A829-253C83D1B387}")), ctypes.byref(factory)) < 0:
                return []
            if _method(factory, 7, ctypes.c_uint, p)(0, ctypes.byref(card)) >= 0:                # EnumAdapters
                for n in range(16):
                    screen, desc = ctypes.c_void_p(), _OutputDesc()
                    if _method(card, 7, ctypes.c_uint, p)(n, ctypes.byref(screen)) < 0:          # EnumOutputs
                        break
                    if _method(screen, 7, ctypes.c_void_p)(ctypes.addressof(desc)) >= 0 and desc.attached and desc.rotation in (0, 1):
                        out.append((n, _place(desc.rect)))
                    _release(screen)
    except (OSError, AttributeError):
        pass
    finally:
        _release(card)
        _release(factory)
    return out


@functools.lru_cache(None)
def _ddagrab_works(number, place):
    """Does ddagrab give pictures of this screen? (On some computers with two graphics cards it does not.) Asked once for each screen and
    size of it."""
    said = _dshow("-f", "lavfi", "-i", f"ddagrab=output_idx={number}:framerate=30,hwdownload,format=bgra", "-frames:v", "3", "-f", "null", "-")
    return bool(re.search(r"frame=\s*3\b", said))


def _screen_input(place, rate, mouse):
    """The input for a part (x, y, w, h) of the desktop. ddagrab is much lighter, but reaches only one screen at a time.
    (Both use real pixels: ffmpeg.exe tells Windows that it knows scaled screens.)"""
    x, y, w, h = place
    for number, (sx, sy, sw, sh) in _outputs():
        if sx <= x and sy <= y and x + w <= sx + sw and y + h <= sy + sh and _ddagrab_works(number, (sx, sy, sw, sh)):
            # its times begin at 0: they become the time of day of each picture, like those of the others
            clock = "setpts='st(0,if(eq(N,0),RTCTIME/(1000000*TB)-PTS,ld(0)));PTS+ld(0)'"
            return ["-f", "lavfi", "-i", f"ddagrab=output_idx={number}:framerate={rate}:offset_x={x - sx}:offset_y={y - sy}:"
                    f"video_size={w}x{h}:draw_mouse={mouse},hwdownload,format=bgra,{clock}"]
    return ["-use_wallclock_as_timestamps", "1", "-f", "gdigrab", "-framerate", str(rate), "-draw_mouse", mouse, "-offset_x", str(x),
            "-offset_y", str(y), "-video_size", f"{w}x{h}", "-i", "desktop"]


def session_type():
    return "windows"


def list_screens(session, fallback_size):
    """[(label, 'screen:x11:WxH+X+Y')] of all the screens together, and of each one. (x11: a screen that ffmpeg reads itself, see native.)"""
    found = monitors()
    if not found:
        w, h = fallback_size
        return [("Screen", f"screen:x11:{w}x{h}+0+0")]
    out = []
    if len(found) > 1:
        x, y = min(p[0] for _n, p, _m in found), min(p[1] for _n, p, _m in found)
        w, h = max(p[0] + p[2] for _n, p, _m in found) - x, max(p[1] + p[3] for _n, p, _m in found) - y
        out.append(("Screen: all displays", f"screen:x11:{w}x{h}+{x}+{y}"))
    for name, (x, y, w, h), _main in found:
        n = re.sub(r"\D", "", name)
        out.append((f"Screen: display {n or name}" if len(found) > 1 else "Screen", f"screen:x11:{w}x{h}+{x}+{y}"))
    return out


def desktop_modes():
    return {}


def fullscreen_freezes():
    return False


def real_size(connector, w, h, scale, desktop):
    """The real pixels of a screen that Qt calls w x h with this scale."""
    return round(w * scale), round(h * scale)


# only for Linux: a shared Wayland screen, and the code of its tray icon
current_modes = kernel_modes = feeder_cmd = feeder_started = probe_stream = ScreenPortal = TRAY_CODE = None


def host_env():
    return None


# ------------------------------------------------------------------ sound: the default microphone, and playing
@contextmanager
def _default_device(flow):
    """The device (IMMDevice) that is chosen in Windows for playing (flow 0) or for recording (1), or None."""
    ole = ctypes.windll.ole32
    ole.CoInitializeEx(None, 0)                  # (it says no when the thread has done it in another way: that is fine too)
    maker, device = ctypes.c_void_p(), ctypes.c_void_p()
    try:
        if ole.CoCreateInstance(ctypes.byref(_guid("{BCDE0395-E52F-467C-8E3D-C4579291692E}")), None, 23,
                                ctypes.byref(_guid("{A95664D2-9614-4F35-A746-DE8DB63617E6}")), ctypes.byref(maker)) >= 0:
            _method(maker, 4, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p))(flow, 0, ctypes.byref(device))   # GetDefaultAudioEndpoint
        yield device if device else None
    finally:
        _release(device)
        _release(maker)


def _device_id(device):
    name = ctypes.c_void_p()
    if not device or _method(device, 5, ctypes.POINTER(ctypes.c_void_p))(ctypes.byref(name)) < 0:                            # GetId
        return ""
    text = ctypes.wstring_at(name.value)
    ctypes.windll.ole32.CoTaskMemFree(name)
    return text


def _default_microphone():
    """The {...} of the microphone that is chosen in Windows, which is also in its name for ffmpeg, or ""."""
    try:
        with _default_device(1) as device:
            m = re.search(r"\{[0-9a-fA-F-]{36}\}$", _device_id(device))
            return m.group(0) if m else ""
    except OSError:
        return ""


# ------------------------------------------------------------------ the system sound
class SoundForm:
    """How sound is written: a WAVEFORMATEX of Windows, as bytes."""

    def __init__(self, data=struct.pack("<HHIIHHH", 3, 2, 48000, 384000, 8, 32, 0)):             # 48 kHz, stereo, 32 bits with a point
        self.data = data
        kind, self.channels, self.rate, _second, self.frame, self.bits, _more = struct.unpack_from("<HHIIHHH", data)
        self.point = (struct.unpack_from("<H", data, 24)[0] if kind == 0xFFFE else kind) == 3


class _Loopback:
    """What Windows plays now on the device that is chosen there, recorded with WASAPI. Without `form` it has the form of the device.
    OSError: there is none, or it is gone."""

    def __init__(self, form=None):
        self.client, self.capture, self.form = ctypes.c_void_p(), ctypes.c_void_p(), form
        p, now = ctypes.POINTER(ctypes.c_void_p), ctypes.c_int64()
        self.kernel = ctypes.windll.kernel32
        self.kernel.QueryPerformanceFrequency(ctypes.byref(now))
        second = now.value
        self.kernel.QueryPerformanceCounter(ctypes.byref(now))
        self.zero = time.time() - now.value / second                             # from the clock of Windows' sound to the time of day
        try:
            with _default_device(0) as device:
                self.device = _device_id(device)
                if not device:
                    raise OSError("no device plays sound")
                self._ok(_method(device, 3, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, p)(                              # Activate
                    _guid("{1CB9AD4C-DBFA-4C32-B178-C2F568A703B2}"), 23, None, ctypes.byref(self.client)))
            flags = 0x00020000                                                   # LOOPBACK
            if form is None:
                mix = ctypes.c_void_p()
                self._ok(_method(self.client, 8, p)(ctypes.byref(mix)))                                                         # GetMixFormat
                self.form = SoundForm(ctypes.string_at(mix.value, 18 + struct.unpack("<H", ctypes.string_at(mix.value + 16, 2))[0]))
                ctypes.windll.ole32.CoTaskMemFree(mix)
            else:
                flags |= 0x80000000 | 0x08000000                                 # AUTOCONVERTPCM, SRC_DEFAULT_QUALITY
            self._ok(_method(self.client, 3, ctypes.c_int, ctypes.c_uint32, ctypes.c_int64, ctypes.c_int64, ctypes.c_char_p, ctypes.c_void_p)(
                0, flags, 10 ** 7, 0, self.form.data, None))                     # Initialize: shared, with room for a second
            self._ok(_method(self.client, 14, ctypes.c_void_p, p)(_guid("{C8ADBD64-E71E-48A0-A4DE-185C395CD317}"), ctypes.byref(self.capture)))  # GetService
            self._ok(_method(self.client, 10)())                                                                                # Start
        except BaseException:
            self.close()
            raise

    @staticmethod
    def _ok(result):
        if result < 0:
            raise OSError(f"Windows sound error {result & 0xFFFFFFFF:#x}")

    def read(self):
        """[(time of day of its first sample, the sound)] that came since the last time. Nothing comes while nothing is played."""
        out, u32, u64 = [], ctypes.c_uint32, ctypes.c_uint64
        ref = ctypes.POINTER
        get = _method(self.capture, 3, ref(ctypes.c_void_p), ref(u32), ref(u32), ref(u64), ref(u64))                            # GetBuffer
        while True:
            data, frames, flags, place, when = ctypes.c_void_p(), u32(), u32(), u64(), u64()
            result = get(ctypes.byref(data), ctypes.byref(frames), ctypes.byref(flags), ctypes.byref(place), ctypes.byref(when))
            self._ok(result)
            if result or not frames.value:                                       # AUDCLNT_S_BUFFER_EMPTY
                return out
            size = frames.value * self.form.frame
            sound = bytes(size) if flags.value & 2 else ctypes.string_at(data.value, size)                                      # SILENT
            at = time.time() - frames.value / self.form.rate if flags.value & 4 else self.zero + when.value / 1e7               # TIMESTAMP_ERROR
            self._ok(_method(self.capture, 4, u32)(frames.value))                                                               # ReleaseBuffer
            out.append((at, sound))

    def moved(self):
        """Has another device been chosen in Windows?"""
        with _default_device(0) as device:
            return _device_id(device) != self.device

    def close(self):
        if self.client:
            _method(self.client, 11)()                                                                                          # Stop
        for obj in (self.capture, self.client):
            _release(obj)
        self.capture = self.client = None


class Timeline:
    """Sound without holes: what is missing becomes silence, and what overlaps is left out. The times follow those of the device."""
    FAR = 0.03                                   # seconds; a smaller difference is evened out little by little

    def __init__(self, form, begin):
        self.form, self.at, self.quiet = form, begin, True

    def put(self, when, sound):
        """[(time, sound)] to pass on for this sound."""
        out, gap = [], when - self.at
        far = 0 if self.quiet else self.FAR      # (after a silence nothing can click: the exact time)
        if gap > far:
            out = self.silence(when)
        elif gap < -far:
            sound = sound[round(-gap * self.form.rate) * self.form.frame:]
        else:
            self.at += gap * 0.05
        if sound:
            self.quiet = False
            out.append((self.at, sound))
            self.at += len(sound) / self.form.frame / self.form.rate
        return out

    def silence(self, until):
        out = []
        while (frames := min(round((until - self.at) * self.form.rate), self.form.rate // 10)) > 0:
            out.append((self.at, bytes(frames * self.form.frame)))
            self.at += frames / self.form.rate
            self.quiet = True
        return out


class SystemSound:
    """ffmpeg cannot record what Windows plays. It gets it from here, like a file from a web server that only this computer reaches, as
    a Matroska stream with the time of day. Every ffmpeg that asks has a recording of its own, as long as it is connected."""
    MARGIN = 0.1                                 # seconds without sound before it is silence: what is played comes a little later

    def __init__(self):
        self.key = "/" + secrets.token_hex(12)   # other programs do not know it
        self.wait = socket.socket()
        self.wait.bind(("127.0.0.1", 0))
        self.wait.listen(8)
        self.address = f"http://127.0.0.1:{self.wait.getsockname()[1]}{self.key}"
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                sock = self.wait.accept()[0]
            except OSError:
                return
            threading.Thread(target=self._serve, args=(sock,), daemon=True).start()

    def _serve(self, sock):
        ready, waiting, stopped = threading.Condition(), [], threading.Event()
        try:
            with sock:
                sock.settimeout(5)
                asked = b""
                while b"\r\n\r\n" not in asked and len(asked) < 10000 and (more := sock.recv(4096)):
                    asked += more
                if asked.split(b" ")[:2] != [b"GET", self.key.encode()]:
                    sock.sendall(b"HTTP/1.0 404 Not Found\r\n\r\n")
                    return
                sock.settimeout(None)            # (ffmpeg may let it wait: the sound is kept meanwhile)
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                sock.sendall(b"HTTP/1.0 200 OK\r\nContent-Type: video/x-matroska\r\n\r\n")

                def give(data):
                    with ready:
                        waiting.append(data)
                        ready.notify()
                threading.Thread(target=self._record, args=(give, stopped), daemon=True).start()
                while True:
                    with ready:
                        while not waiting:
                            ready.wait()
                        data = b"".join(waiting)
                        waiting.clear()
                    if not data:                 # the recording ended with an error
                        return
                    sock.sendall(data)
        except OSError:                          # ffmpeg has ended
            pass
        finally:
            stopped.set()

    def _open(self, form=None):
        try:
            return _Loopback(form)
        except OSError:
            return None

    def _record(self, give, stopped):
        """Until `stopped`: the sound of the device that is chosen in Windows, also when that changes."""
        source = None
        try:
            source = self._open()
            form = source.form if source else SoundForm()
            line, look = Timeline(form, time.time()), time.monotonic() + 1
            give(self._head(form))
            while not stopped.wait(0.01):
                parts = []
                try:
                    if time.monotonic() > look:
                        look = time.monotonic() + 1
                        if source and source.moved():
                            raise OSError("another device")
                        source = source or self._open(form)
                    for when, sound in source.read() if source else ():
                        parts += line.put(when, sound)
                except OSError:                  # the device is gone, or another one was chosen: on with that one
                    if source:
                        source.close()
                    source = self._open(form)
                    line.quiet = True            # (the hole between the two devices is filled, or the sound would be early from here on)
                parts += line.silence(time.time() - self.MARGIN)
                if parts:
                    give(b"".join(self._part(*part) for part in parts))
        finally:
            if source:
                source.close()
            give(b"")

    # ---- Matroska: https://www.matroska.org/technical/elements.html
    @staticmethod
    def _el(code, data):
        if isinstance(data, int):
            data = data.to_bytes(8, "big")
        return bytes.fromhex(code) + (1 << 56 | len(data)).to_bytes(8, "big") + data

    def _head(self, form):
        el = self._el
        codec = b"A_PCM/FLOAT/IEEE" if form.point else b"A_PCM/INT/LIT"
        track = (el("d7", 1) + el("73c5", 1) + el("83", 2) + el("86", codec)
                 + el("e1", el("b5", struct.pack(">d", form.rate)) + el("9f", form.channels) + el("6264", form.bits)))
        return (el("1a45dfa3", el("4282", b"matroska") + el("4287", 4) + el("4285", 2)) + bytes.fromhex("18538067") + b"\x01" + b"\xff" * 7
                + el("1549a966", el("2ad7b1", 1000)) + el("1654ae6b", el("ae", track)))          # (the times are in microseconds)

    def _part(self, when, sound):
        return self._el("1f43b675", self._el("e7", round(when * 1e6)) + self._el("a3", b"\x81\0\0\x80" + sound))


@functools.lru_cache(None)
def system_sound():
    return SystemSound()


class _OutCaps(ctypes.Structure):                # WAVEOUTCAPSW
    _pack_ = 1
    _fields_ = [("maker", ctypes.c_uint16), ("product", ctypes.c_uint16), ("version", ctypes.c_uint32), ("name", ctypes.c_uint16 * 32),
                ("formats", ctypes.c_uint32), ("channels", ctypes.c_uint16), ("reserved", ctypes.c_uint16), ("support", ctypes.c_uint32)]


class _WaveHeader(ctypes.Structure):             # WAVEHDR
    _fields_ = [("data", ctypes.c_char_p), ("length", ctypes.c_uint32), ("recorded", ctypes.c_uint32), ("user", ctypes.c_void_p),
                ("flags", ctypes.c_uint32), ("loops", ctypes.c_uint32), ("next", ctypes.c_void_p), ("reserved", ctypes.c_void_p)]


def _speakers():
    """{name: number}"""
    mm, out = ctypes.windll.winmm, {}
    for n in range(mm.waveOutGetNumDevs()):
        caps = _OutCaps()
        if mm.waveOutGetDevCapsW(ctypes.c_size_t(n), ctypes.byref(caps), ctypes.sizeof(caps)) == 0:
            name, k = _text(caps.name), 2
            while name in out:
                name, k = f"{_text(caps.name)} ({k})", k + 1
            out[name] = n
    return out


def list_speakers():
    """[(label, name)] of the devices that can play sound, without the one chosen in the system ("default")."""
    return [(name, name) for name in _speakers()]


class _Player:
    """Plays what is written to its stdin (stereo, 16 bits). It behaves like the program that does this on Linux."""
    WAITING = 0.1                                # seconds of sound that may wait in Windows

    def __init__(self, number, rate):
        self.mm, self.handle, self.stdin = ctypes.windll.winmm, ctypes.c_void_p(), self
        for name in ("waveOutPrepareHeader", "waveOutUnprepareHeader", "waveOutWrite"):
            getattr(self.mm, name).argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint]
        for name in ("waveOutReset", "waveOutClose"):
            getattr(self.mm, name).argtypes = [ctypes.c_void_p]
        self.most, self.parts, self.lock, self.ended = int(self.WAITING * rate) * 4, [], threading.RLock(), False
        form = struct.pack("<HHIIHHH", 1, 2, rate, rate * 4, 4, 16, 0)           # WAVEFORMATEX
        if self.mm.waveOutOpen(ctypes.byref(self.handle), ctypes.c_uint(number), form, None, None, 0):
            raise OSError("the sound device cannot be opened")

    def _tidy(self):
        """Forget what has been played. Returns the bytes that still wait."""
        while self.parts and self.parts[0].flags & 1:                            # WHDR_DONE
            self.mm.waveOutUnprepareHeader(self.handle, ctypes.byref(self.parts[0]), ctypes.sizeof(_WaveHeader))
            self.parts.pop(0)
        return sum(h.length for h in self.parts)

    def write(self, data):
        while True:
            with self.lock:
                if self.ended:
                    raise BrokenPipeError("the player was stopped")
                if not data:
                    return 0
                if self._tidy() < self.most:
                    head = _WaveHeader(data=bytes(data), length=len(data))
                    size = ctypes.sizeof(head)
                    if self.mm.waveOutPrepareHeader(self.handle, ctypes.byref(head), size) or self.mm.waveOutWrite(self.handle, ctypes.byref(head), size):
                        raise OSError("the sound device is gone")
                    self.parts.append(head)
                    return len(data)
            time.sleep(0.005)

    def flush(self):
        pass

    def close(self):
        pass

    def poll(self):
        return 0 if self.ended else None

    def wait(self, timeout=None):
        return 0

    def kill(self):
        with self.lock:
            if not self.ended:
                self.ended = True
                self.mm.waveOutReset(self.handle)
                self._tidy()
                self.mm.waveOutClose(self.handle)
    terminate = kill


def audio_stream(device, rate):
    """Something that plays what is written to its stdin (stereo, 16 bits) on a device of list_speakers or on "default". None: it cannot."""
    try:
        return _Player(0xFFFFFFFF if device in ("", "default") else _speakers()[device], rate)
    except (OSError, KeyError):
        return None


def mic_stream(device, rate):
    """Start a program that writes the sound of a microphone (stereo, 16 bits) to its stdout, with little delay. A recording can use the same
    microphone. None: it cannot be started."""
    try:
        return subprocess.Popen(native(["ffmpeg", "-v", "error", "-nostdin", "-f", "pulse", "-i", device or "default", "-ac", "2", "-ar", str(rate), "-f", "s16le",
                                        "-flush_packets", "1", "pipe:1"]), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0, **PROGRAM)
    except OSError:
        return None


class _Wav:
    """A wav file that is being played, with what ffrec asks of a program that does it."""

    def __init__(self, path):
        import winsound
        self.sound = winsound
        with wave.open(path) as f:
            self.end = time.monotonic() + f.getnframes() / f.getframerate() + 0.3
        winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)

    def poll(self):
        return None if time.monotonic() < self.end else 0

    def terminate(self):
        self.end = 0
        self.sound.PlaySound(None, 0)
    kill = terminate

    def wait(self, timeout=None):
        return 0


def audio_play(path):
    """Start playing a wav; returns what can be asked and stopped like a process, or None."""
    try:
        return _Wav(path)
    except (OSError, RuntimeError, EOFError, wave.Error):
        return None


# ------------------------------------------------------------------ small things that ffrec asks of the system
def gpu_present(api):
    return True                                  # each way to encode is tried: see tested_codecs in ffrec.py


def find_font():
    """A bold font file for the text effects, or ""."""
    fonts = os.path.join(os.environ.get("WINDIR") or "C:\\Windows", "Fonts")
    return next((p for p in (os.path.join(fonts, n) for n in ("segoeuib.ttf", "arialbd.ttf", "tahomabd.ttf")) if os.path.exists(p)), "")


def read_fonts(entries, folder):
    """{name of a font: its file} from what Windows keeps about its fonts, [("Arial Bold (TrueType)", "arialbd.ttf")]: the bold one of
    each, or the usual one. Only the first font of a file: ffmpeg opens that one."""
    best = {}
    for name, path in entries:
        name = re.sub(r"\s*\((TrueType|OpenType|All res)\)$", "", str(name)).split(" & ")[0].strip()
        path = os.path.join(folder, str(path))
        if not name or not path.lower().endswith((".ttf", ".otf", ".ttc", ".otc")) or re.search(r"\b(Italic|Oblique)$", name):
            continue
        bold = name.endswith(" Bold")
        family = name.removesuffix(" Bold").removesuffix(" Regular")
        if family not in best or bold > best[family][0]:
            best[family] = bold, path
    return {name: path for name, (_bold, path) in best.items()}


def find_fonts():
    """{name of a font: its file} of the installed fonts, for the text effects."""
    entries = []
    try:
        import winreg
    except ImportError:
        return {}
    for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):           # those of the computer, and of the user (with their whole path)
        try:
            with winreg.OpenKey(root, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts") as key:
                entries += [winreg.EnumValue(key, n)[:2] for n in range(winreg.QueryInfoKey(key)[1])]
        except OSError:
            pass
    found = read_fonts(entries, os.path.join(os.environ.get("WINDIR") or "C:\\Windows", "Fonts"))
    return {name: path for name, path in found.items() if os.path.exists(path)}


def default_videos_dir():
    path = ctypes.c_wchar_p()
    try:
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(_guid("{18989B1D-99B5-455B-841C-AB7C74E4DDFC}")), 0, None, ctypes.byref(path)) == 0:
            return path.value                    # (its few bytes are not given back: it is asked once or twice)
    except (OSError, AttributeError):
        pass
    return os.path.join(os.path.expanduser("~"), "Videos")


class _Tray:
    """The icon near the clock while ffrec is hidden, made with Qt. It behaves like the program that does this on Linux (see TRAY_CODE in
    linux.py): it says READY, FAIL, stop or show, hears "label ..." and "flash ...", and goes away when its stdin is closed."""

    def __init__(self):
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
        from PySide6.QtWidgets import QMenu, QSystemTrayIcon
        self.said, self.ended, self.stdin, self.stderr = queue.Queue(), False, self, io.BytesIO()
        self.stdout = iter(self.said.get, None)
        self.dots = []                           # red, and orange: see "flash"
        for color in ("#dc2626", "#ffc04d"):
            dot = QPixmap(64, 64)
            dot.fill(Qt.transparent)
            with QPainter(dot) as paint:
                paint.setRenderHint(QPainter.Antialiasing)
                paint.setPen(Qt.NoPen)
                paint.setBrush(QColor(color))
                paint.drawEllipse(4, 4, 56, 56)
            self.dots.append(QIcon(dot))
        self.menu = QMenu()
        self.info = self.menu.addAction(tr("Recording"))
        self.info.setEnabled(False)
        self.menu.addAction(tr("■  Stop recording")).triggered.connect(lambda: self.said.put(b"stop"))
        self.menu.addAction(tr("Show ffrec window")).triggered.connect(lambda: self.said.put(b"show"))
        self.icon = QSystemTrayIcon(self.dots[0])
        self.icon.setToolTip(tr("ffrec is recording"))
        self.icon.setContextMenu(self.menu)
        self.icon.activated.connect(lambda why: why == QSystemTrayIcon.DoubleClick and self.said.put(b"show"))
        self.icon.show()
        self.said.put(b"READY" if QSystemTrayIcon.isSystemTrayAvailable() else b"FAIL Windows shows no tray icons now.")

    def write(self, data):
        text = data.decode("utf-8", "replace").strip()
        if text.startswith("label ") and not self.ended:
            self.info.setText(text[6:])
            self.icon.setToolTip("ffrec: " + text[6:][:100])                     # (Windows takes 127 letters)
        elif text.startswith("flash ") and not self.ended:
            self.icon.setIcon(self.dots[text[6:] == "1"])

    def flush(self):
        pass

    def close(self):
        if not self.ended:
            self.ended = True
            self.icon.hide()
            self.icon.deleteLater()
            self.menu.deleteLater()
            self.said.put(None)
    kill = close

    def poll(self):
        return 0 if self.ended else None

    def wait(self, timeout=None):
        return 0


def start_tray(code):
    """Show the tray icon; returns what can be asked and stopped like the program of Linux."""
    return _Tray()


def user_temp_dir(name):
    """A folder for small temporary files; the temporary folder is that of the user already. It may not exist yet."""
    return os.path.join(tempfile.gettempdir(), f"ffrec-{name}")


def open_path(target):
    """Open a file, a folder or a web address with the program that Windows uses for it."""
    os.startfile(target)


def show_in_folder(path):
    """Open the folder of a file, with the file selected."""
    subprocess.Popen(f'explorer /select,"{os.path.normpath(path)}"')


def system_language():
    """The language of Windows itself, such as pt_BR (not the one of its dates and numbers, which can be another)."""
    try:
        return locale.windows_locale.get(ctypes.windll.kernel32.GetUserDefaultUILanguage(), "en_US")
    except (AttributeError, OSError):
        return "en_US"


def notify(text):
    """(The window comes back by itself, with a message of its own.)"""
