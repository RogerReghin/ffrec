"""Linux: cameras with v4l2-ctl, microphones and the system sound with pactl, screens with x11grab or the Wayland
portal and GStreamer, the tray icon with GTK, and the programs of the desktop (xdg-open, notify-send)."""
import fcntl
import glob
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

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

DEFAULT_CAMERA = "/dev/video0"
HW_APIS = ("VAAPI", "NVENC")                     # the ways to encode with a graphics card; the first one is the default
HW_TESTED = False                                # is each one tried before it is offered? (here vainfo and the driver tell)
INSTALL_FFMPEG = "Install it with: sudo apt install ffmpeg"
KNOWN_ERRORS = ()                                # (what ffmpeg says in small letters, what it means), before those that are common
LACKS = frozenset()                              # what ffrec cannot do here: its fields are not shown
SCREEN_APART = 7                                 # from this version of ffmpeg on, a screen of X11 beside other sources has an ffmpeg of its own: see ScreenFeed in ffrec.py
CAMERAS_UNEVEN = False                           # do pictures of a camera have the time at which they arrive? See even_cameras in ffrec.py
MENU_ENTRY = True                                # does ffrec add itself to the menu of applications? (see qt/desktop.py)
STDIN = subprocess.DEVNULL                       # what an ffmpeg that ffrec stops itself reads: see stop_ffmpeg
PROGRAM = {}                                     # how a program is started (options of subprocess)
TEXT = {"text": True, "encoding": "utf-8", "errors": "replace"}      # the same, when it is read as text


def big_temp_dir():
    """Where large temporary files go: /tmp is often in the memory."""
    return "/var/tmp" if os.access("/var/tmp", os.W_OK) else tempfile.gettempdir()


def config_dir():
    """The folder of the presets and settings."""
    return os.path.expanduser("~/.config/ffrec")


class Link:
    """A one-way connection with a program that ffrec starts, besides its normal input and output: from it, or to it with
    to_program=True. `address` is what its command says. After it was started (see links_for): open(), or close()."""

    def __init__(self, to_program=False, large=False):
        r, w = os.pipe()
        self.theirs, self.ours = (r, w) if to_program else (w, r)
        self.mode, self.address = "wb" if to_program else "rb", f"pipe:{self.theirs}"
        if large:                                # pictures: with more room they need fewer turns
            try:
                fcntl.fcntl(r, 1031, 2 ** 20)    # F_SETPIPE_SZ
            except OSError:
                pass

    def open(self, buffering=-1):
        """Our end, as a file. The end of the program is closed here: it has its own copy."""
        self._close("theirs")
        fd, self.ours = self.ours, None
        return os.fdopen(fd, self.mode, buffering)

    def close(self):
        """It is not needed after all."""
        self._close("theirs")
        self._close("ours")

    def _close(self, end):
        fd = getattr(self, end)
        setattr(self, end, None)
        if fd is not None:
            os.close(fd)


def links_for(links):
    """The options of subprocess for a program that uses these links."""
    return {"pass_fds": tuple(x.theirs for x in links)}


def started(proc, links):
    """The program that uses these links has been started (None: it could not be)."""


def native(cmd, keys=False):
    """An ffmpeg command as this system needs it. ffrec writes cameras, microphones and screens as here: v4l2, pulse and x11grab.
    `keys`: ffmpeg gets STDIN."""
    return cmd


def source_start(kind, seconds):
    """The time of day of what ffmpeg calls the start of an input of this kind ("video4linux2,v4l2")."""
    return seconds


def is_loopback(node):
    """Is /dev/videoN a v4l2loopback (virtual camera) device?"""
    base = os.path.basename(node)
    try:
        with open(f"/sys/class/video4linux/{base}/name") as f:
            if "loopback" in f.read().lower():
                return True
    except OSError:
        pass
    if shutil.which("v4l2-ctl"):
        try:
            info = subprocess.run(["v4l2-ctl", "-d", node, "--info"], capture_output=True, **TEXT,
                                  timeout=5).stdout
            return bool(re.search(r"Driver name\s*:\s*v4l2 loopback", info, re.I))
        except Exception:
            pass
    return False


def list_loopbacks():
    """[(label, /dev/videoN)] of the virtual webcam devices (v4l2loopback) that exist."""
    out = []
    for node in sorted(glob.glob("/dev/video*"), key=_natural):
        if is_loopback(node):
            try:
                with open(f"/sys/class/video4linux/{os.path.basename(node)}/name") as f:
                    nm = f.read().strip()
            except OSError:
                nm = "Virtual camera"
            out.append((f"{nm} ({node})", node))
    return out


def source_info(name):
    """What PulseAudio/PipeWire says about a recording source: {'name', 'mute', 'volume'}.
    'default' is resolved to the real device. Values are None when pactl cannot tell."""
    def pactl(*args):
        try:
            r = subprocess.run(["pactl", *args], capture_output=True, **TEXT, timeout=5)
            return r.stdout.strip() if r.returncode == 0 else None
        except (OSError, subprocess.TimeoutExpired):
            return None
    real = name
    if name in ("", "default", None):
        real = pactl("get-default-source") or name
    mute = pactl("get-source-mute", real)
    vol = pactl("get-source-volume", real)
    pcts = [int(x) for x in re.findall(r"(\d+)%", vol or "")]
    return {"name": real,
            "mute": None if mute is None else ("yes" in mute.lower()),
            "volume": max(pcts) if pcts else None}


HW_PAN_CTRL_ALL = {"pan_x": "pan_absolute", "pan_y": "tilt_absolute"}
HW_FLIP_CTRL_ALL = {"flip_h": "horizontal_flip", "flip_v": "vertical_flip"}


def host_env():
    """Environment for the desktop's own programs (xdg-open, notify-send...). Inside the
    AppImage the bundled Python/GTK/GStreamer settings must not leak into them."""
    bundle = os.environ.get("FFREC_BUNDLE")
    if not bundle:
        return None
    env = dict(os.environ)
    for k in ("PYTHONHOME", "PYTHONPATH", "GI_TYPELIB_PATH", "GST_PLUGIN_SYSTEM_PATH_1_0",
              "GST_PLUGIN_SCANNER", "GST_REGISTRY_1_0", "GST_PLUGIN_PATH_1_0",
              "SPA_PLUGIN_DIR", "PIPEWIRE_MODULE_DIR", "GSETTINGS_SCHEMA_DIR",
              "GDK_PIXBUF_MODULE_FILE", "GDK_PIXBUF_MODULEDIR", "LD_LIBRARY_PATH", "XDG_DATA_DIRS",
              "GIO_MODULE_DIR", "XLOCALEDIR", "GTK_USE_PORTAL"):
        env.pop(k, None)
    env["PATH"] = ":".join(p for p in env.get("PATH", "").split(":") if not p.startswith(bundle))
    if os.environ.get("FFREC_ORIG_XDG_DATA_DIRS"):
        env["XDG_DATA_DIRS"] = os.environ["FFREC_ORIG_XDG_DATA_DIRS"]
    return env


def default_videos_dir():
    try:
        out = subprocess.run(["xdg-user-dir", "VIDEOS"], capture_output=True,
                             **TEXT, timeout=3, env=host_env()).stdout.strip()
        if out:
            return out
    except Exception:
        pass
    return os.path.expanduser("~/Videos")


def _natural(path):
    return int(re.sub(r"\D", "", path) or 0)


def _device_caps(info):
    """Capability names listed under 'Device Caps' in `v4l2-ctl --info`, or None if absent."""
    lines = info.splitlines()
    for i, line in enumerate(lines):
        if line.strip().startswith("Device Caps"):
            caps = []
            for nxt in lines[i + 1:]:
                if not nxt.strip() or ":" in nxt:
                    break
                caps.append(nxt.strip())
            return caps
    return None


HIDDEN_CAMS = set()   # /dev/videoN nodes ffrec writes to (virtual webcam output)


def _list_v4l2_cameras():
    """[(label, /dev/videoN)] for every camera, labelled with its real name. Only nodes that can
    capture video are listed (cameras also expose metadata nodes that can't be recorded)."""
    have_v4l = bool(shutil.which("v4l2-ctl"))
    found = []  # (name, bus, path)
    for node in sorted(glob.glob("/dev/video*"), key=_natural):
        base = os.path.basename(node)
        name, bus, capture = "", "", None
        if have_v4l:
            try:
                info = subprocess.run(["v4l2-ctl", "-d", node, "--info"], capture_output=True,
                                      **TEXT, timeout=5).stdout
            except Exception:
                info = ""
            m = re.search(r"Card type\s*:\s*(.+)", info)
            name = m.group(1).strip() if m else ""
            m = re.search(r"Bus info\s*:\s*(.+)", info)
            bus = m.group(1).strip() if m else ""
            caps = _device_caps(info)
            if caps is not None:
                capture = any(c.startswith("Video Capture") for c in caps)
        sysdir = f"/sys/class/video4linux/{base}"
        if not name:
            try:
                with open(f"{sysdir}/name") as f:
                    name = f.read().strip()
            except OSError:
                pass
        if capture is None:  # no v4l2-ctl: the first node of a device is the capture one
            try:
                with open(f"{sysdir}/index") as f:
                    capture = f.read().strip() == "0"
            except OSError:
                capture = True
        if capture and node in HIDDEN_CAMS and is_loopback(node):
            capture = False  # the virtual camera ffrec itself writes to: not a camera to record
        if capture and not (bus and any(n == name and b == bus for n, b, _ in found)):
            found.append((name or base, bus, node))
    counts = {}
    for name, _, _ in found:
        counts[name] = counts.get(name, 0) + 1
    return [(name if counts[name] == 1 else f"{name} ({bus or node})", node)
            for name, bus, node in found]


def _sound_label(label, name):
    """What a sound device is called in the lists. One without a name ("-", "(null)") gets its internal name. The sound card of ALSA that
    only exists in memory (snd-aloop) says that it is a loopback: some systems call it "Built-in Audio"."""
    label = (label or "").strip()
    if label.lower() in ("", "-", "null", "(null)"):
        label = ""
    if re.search(r"snd[_-]aloop", name) and "loopback" not in label.lower():
        return f"Loopback ({label})" if label else "Loopback"
    return label or name


def _pactl_sources(kind="source"):
    """[(description, source_name)] for every real input source PulseAudio/PipeWire knows
    (monitors of speakers are left out). With "sink": the outputs."""
    env = {**os.environ, "LC_ALL": "C"}  # pactl translates its output otherwise
    try:  # JSON output (pactl 16+) is the most reliable
        r = subprocess.run(["pactl", "--format=json", "list", kind + "s"], capture_output=True,
                           **TEXT, timeout=5, env=env)
        if r.returncode == 0 and r.stdout.lstrip().startswith("["):
            found = []
            for d in json.loads(r.stdout):
                name = d.get("name") or ""
                if name and not name.endswith(".monitor") and name != "auto_null":       # (auto_null: made up when there is no output)
                    found.append((_sound_label(d.get("description"), name), name))
            return found
    except Exception:
        pass
    try:  # older pactl: read the text listing
        out = subprocess.run(["pactl", "list", kind + "s"], capture_output=True, **TEXT,
                             timeout=5, env=env).stdout
    except Exception:
        return []
    found, name, desc = [], None, None
    for line in out.splitlines() + ["#end"]:
        if line.startswith((kind.capitalize() + " #", "#end")):
            if name and not name.endswith(".monitor") and name != "auto_null":
                found.append((_sound_label(desc, name), name))
            name = desc = None
            continue
        m = re.match(r"\s+Name:\s*(.+)", line)
        if m and name is None:
            name = m.group(1).strip()
            continue
        m = re.match(r"\s+Description:\s*(.+)", line)
        if m and desc is None:
            desc = m.group(1).strip()
    return found


def grab_zoom_frame(device, res, fps, out_png, zoom_value, seconds=5):
    """Capture from the camera for a few seconds with its hardware zoom set to zoom_value
    (sent again once the stream runs, because cameras may reset it) and keep the last picture.
    Returns (ffmpeg exit code, its error text)."""
    ctl = ["v4l2-ctl", "-d", device, "-c", f"zoom_absolute={zoom_value}"]

    def set_zoom():
        try:
            subprocess.run(ctl, capture_output=True, timeout=5)
        except Exception:
            pass

    cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-f", "v4l2",
           "-input_format", "mjpeg", "-video_size", res, "-framerate", str(fps), "-i", device,
           "-vf", "fps=2,scale=320:-2", "-update", "1", "-t", str(seconds), out_png]
    set_zoom()
    p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.PIPE, **TEXT)
    t0, again = time.time(), [0.4, 1.2, 2.5]
    while p.poll() is None:
        if again and time.time() - t0 >= again[0]:
            again.pop(0)
            set_zoom()
        time.sleep(0.05)
    return p.returncode, p.stderr.read()


def default_monitor():
    """PulseAudio/PipeWire source that carries the system sound: the monitor of whatever
    output (speakers, headset...) is the default one right now."""
    env = {**os.environ, "LC_ALL": "C"}
    try:
        out = subprocess.run(["pactl", "get-default-sink"], capture_output=True, **TEXT,
                             timeout=3, env=env).stdout.strip()
        if out:
            return out + ".monitor"
    except Exception:
        pass
    try:
        out = subprocess.run(["pactl", "info"], capture_output=True, **TEXT,
                             timeout=3, env=env).stdout
        m = re.search(r"Default Sink:\s*(\S+)", out)
        if m:
            return m.group(1) + ".monitor"
    except Exception:
        pass
    return "@DEFAULT_MONITOR@"


def list_microphones():
    """[(label, pulse_source_name)]: the system default first, then every input device."""
    mics, seen = [(DEFAULT_MIC, "default")], {}
    for label, src in _pactl_sources():
        seen[label] = seen.get(label, 0) + 1
        mics.append((label if seen[label] == 1 else f"{label} ({seen[label]})", src))
    return mics


def list_speakers():
    """[(label, name)] of the devices that can play sound, without the one chosen in the system ("default")."""
    out, seen = [], {}
    for label, name in _pactl_sources("sink"):
        seen[label] = seen.get(label, 0) + 1
        out.append((label if seen[label] == 1 else f"{label} ({seen[label]})", name))
    return out


def detect_hw_zoom(device):
    """(min, max, step, default) of the camera's own zoom control (zoom_absolute), or None."""
    try:
        out = subprocess.run(["v4l2-ctl", "-d", device, "--list-ctrls"], capture_output=True,
                             **TEXT, timeout=5).stdout
    except Exception:
        return None
    m = re.search(r"zoom_absolute\s+\S+\s+\(int\)\s*:\s*min=(-?\d+)\s+max=(-?\d+)\s+"
                  r"step=(\d+)\s+default=(-?\d+)", out)
    if not m:
        return None
    lo, hi, step, dflt = (int(x) for x in m.groups())
    return (lo, hi, max(1, step), dflt) if hi > lo else None


def detect_hw_ctrl(device, name):
    """(min, max, step, default) of a camera control such as pan_absolute, or None."""
    try:
        out = subprocess.run(["v4l2-ctl", "-d", device, "--list-ctrls"], capture_output=True,
                             **TEXT, timeout=5).stdout
    except Exception:
        return None
    m = re.search(rf"{name}\s+\S+\s+\(int\)\s*:\s*min=(-?\d+)\s+max=(-?\d+)\s+"
                  r"step=(\d+)\s+default=(-?\d+)", out)
    if not m:
        return None
    lo, hi, step, dflt = (int(x) for x in m.groups())
    return (lo, hi, max(1, step), dflt) if hi > lo else None


def detect_hw_bool(device, name):
    """True when the camera has an on/off control with this name (horizontal_flip, ...)."""
    try:
        out = subprocess.run(["v4l2-ctl", "-d", device, "--list-ctrls"], capture_output=True,
                             **TEXT, timeout=5).stdout
    except Exception:
        return False
    return re.search(rf"{name}\s+\S+\s+\(bool\)", out) is not None


def detect_hw_focus(device):
    """(name of the auto-focus switch or None, manual focus range or None)."""
    af = next((n for n in ("focus_automatic_continuous", "focus_auto")
               if detect_hw_bool(device, n)), None)
    return af, detect_hw_ctrl(device, "focus_absolute")


def list_ctrls(device):
    """Parse `v4l2-ctl --list-ctrls` into {name: {"type", "min", "max", "step", "default",
    "value", "inactive"}} for the int and bool controls."""
    try:
        out = subprocess.run(["v4l2-ctl", "-d", device, "--list-ctrls"], capture_output=True,
                             **TEXT, timeout=5).stdout
    except Exception:
        return {}
    res = {}
    for line in out.splitlines():
        m = re.match(r"\s*(\w+)\s+0x[0-9a-fA-F]+\s+\((int|bool)\)\s*:\s*(.*)", line)
        if not m:
            continue
        name, typ, rest = m.groups()
        kv = dict(re.findall(r"(\w+)=(-?\w+)", rest))
        try:
            d = {"type": typ, "default": int(kv.get("default", 0)),
                 "value": int(kv.get("value", kv.get("default", 0))),
                 "inactive": "inactive" in rest}
            if typ == "int":
                d.update(min=int(kv["min"]), max=int(kv["max"]), step=max(1, int(kv.get("step", 1))))
                if d["max"] <= d["min"]:
                    continue
        except (KeyError, ValueError):
            continue
        res[name] = d
    return res


V4L2_RAW_FORMATS = {"YUYV": "yuyv422", "NV12": "nv12", "YU12": "yuv420p", "UYVY": "uyvy422",
                    "YV12": "yuv420p", "RGB3": "rgb24", "BGR3": "bgr24", "H264": "h264"}
CAM_FORMAT = {}    # /dev/videoN -> the ffmpeg input_format that camera is read with


def detect_modes(device):
    """Return {'3840x2160': [30, 15], ...} for the MJPG format, or {} on failure."""
    try:
        out = subprocess.run(["v4l2-ctl", "-d", device, "--list-formats-ext"],
                             capture_output=True, **TEXT, timeout=10).stdout
    except Exception:
        return {}
    modes, fmt, size = {}, None, None
    allm = {}
    for line in out.splitlines():
        m = re.search(r"\[\d+\]: '(\w+)'", line)
        if m:
            fmt, size = m.group(1), None
            continue
        m = re.search(r"Size: Discrete (\d+x\d+)", line)
        if m:
            size = m.group(1)
            continue
        m = re.search(r"\(([\d.]+) fps\)", line)
        if m and fmt and size:
            fps = int(round(float(m.group(1))))
            lst = allm.setdefault(fmt, {}).setdefault(size, [])
            if fps not in lst:
                lst.append(fps)
    # MJPG when the camera has it; otherwise the first uncompressed format we can read (phone
    # webcam apps such as Iriun, and many virtual cameras, only offer YUYV / NV12 / YU12)
    pick = "MJPG" if "MJPG" in allm else next((f for f in V4L2_RAW_FORMATS if f in allm), None)
    modes = allm.get(pick, {})
    if pick:
        CAM_FORMAT[device] = V4L2_RAW_FORMATS.get(pick, "mjpeg")

    def pixels(s):
        w, h = s.split("x")
        return int(w) * int(h)

    return {s: sorted(modes[s], reverse=True)
            for s in sorted(modes, key=pixels, reverse=True)}


# ----------------------------------------------------------------- screen capture
def session_type():
    """'wayland', 'x11' or 'unknown', from the environment of the desktop session."""
    t = (os.environ.get("XDG_SESSION_TYPE") or "").lower()
    if t in ("wayland", "x11"):
        return t
    if os.environ.get("WAYLAND_DISPLAY"):
        return "wayland"
    if os.environ.get("DISPLAY"):
        return "x11"
    return "unknown"


def xrandr_monitors():
    """[(name, w, h, x, y)] of the connected monitors, from `xrandr --listmonitors`."""
    try:
        out = subprocess.run(["xrandr", "--listmonitors"], capture_output=True, **TEXT,
                             timeout=5).stdout
    except Exception:
        return []
    mons = []
    for line in out.splitlines():
        m = re.search(r"(\d+)/\d+x(\d+)/\d+\+(-?\d+)\+(-?\d+)\s+(\S+)\s*$", line)
        if m:
            w, h, x, y, name = m.groups()
            mons.append((name, int(w), int(h), int(x), int(y)))
    return mons


def list_screens(session, fallback_size):
    """[(label, 'screen:...')] sources for recording the desktop.
    'screen:x11:WxH+X+Y' is grabbed by ffmpeg's x11grab; 'screen:wayland' goes through the
    PipeWire screen-sharing portal (the only way to capture a real Wayland desktop)."""
    out = []
    if session == "wayland":
        out.append(("Screen (Wayland, PipeWire)", "screen:wayland"))
        tag = " (XWayland, may be black)"
    else:
        tag = " (X11)"
    if not os.environ.get("DISPLAY"):
        return out
    mons = xrandr_monitors()
    if not mons:
        w, h = fallback_size
        out.append((f"Screen{tag}", f"screen:x11:{w}x{h}+0+0"))
        return out
    x0 = min(m[3] for m in mons)
    y0 = min(m[4] for m in mons)
    w = max(m[3] + m[1] for m in mons) - x0
    h = max(m[4] + m[2] for m in mons) - y0
    out.append((f"Screen: {'all displays' if len(mons) > 1 else mons[0][0]}{tag}",
                f"screen:x11:{w}x{h}+{x0}+{y0}"))
    if len(mons) > 1:
        for name, mw, mh, mx, my in mons:
            out.append((f"Screen: {name} {mw}x{mh}{tag}", f"screen:x11:{mw}x{mh}+{mx}+{my}"))
    return out


def current_modes(state):
    """{connector: (w, h)} in real pixels, from the answer of GNOME's GetCurrentState."""
    out = {}
    for monitor in state[1]:
        for mode in monitor[1]:
            if mode[6].get("is-current"):
                out[monitor[0][0]] = (int(mode[1]), int(mode[2]))
    return out


def desktop_modes():
    """{connector: (w, h)} of the screens in use, asked from the GNOME desktop; {} on another desktop."""
    try:
        from gi.repository import Gio
        name = "org.gnome.Mutter.DisplayConfig"
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        return current_modes(bus.call_sync(name, "/org/gnome/Mutter/DisplayConfig", name, "GetCurrentState", None,
                                           None, Gio.DBusCallFlags.NO_AUTO_START, 2000, None).unpack())
    except Exception:
        return {}


def freezes(version, extensions):
    """Does this GNOME stop giving pictures of a screen that a window fills? `extensions` is its answer to ListExtensions. Up to 50.4 it does
    ("unredirection"), unless an extension for that is active (state 1)."""
    number = [int(x) for x in re.findall(r"\d+", version)[:2]]
    return bool(number) and number < [50, 5] and not any("unredirect" in name.lower() and info.get("state") == 1 for name, info in extensions.items())


def fullscreen_freezes():
    """Would a video in full screen be a still picture in the recording of a Wayland screen? False when GNOME does not answer."""
    try:
        from gi.repository import Gio, GLib
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)

        def ask(interface, method, args=None):
            return bus.call_sync("org.gnome.Shell", "/org/gnome/Shell", interface, method, args, None, Gio.DBusCallFlags.NO_AUTO_START, 2000, None).unpack()[0]
        return freezes(ask("org.freedesktop.DBus.Properties", "Get", GLib.Variant("(ss)", ("org.gnome.Shell", "ShellVersion"))),
                       ask("org.gnome.Shell.Extensions", "ListExtensions"))
    except Exception:
        return False


def kernel_modes(connector):
    """[(w, h)] the monitor on this connector can show, or of all monitors when it is not known."""
    files = glob.glob(f"/sys/class/drm/card*-{glob.escape(connector)}/modes") if connector else []
    out = []
    for path in files or glob.glob("/sys/class/drm/card*-*/modes"):
        try:
            with open(path) as f:
                out += [(int(w), int(h)) for w, h in re.findall(r"^(\d+)x(\d+)$", f.read(), re.M)]
        except OSError:
            pass
    return out


def real_size(connector, w, h, scale, desktop):
    """The real pixels of a screen that a toolkit calls w x h with this scale. Multiplying is not enough:
    at 150% a 4K screen is reported as 2560x1440 with the scale rounded up to 2, which gives 5120x2880.
    `desktop` is the answer of desktop_modes()."""
    def turned(mode):
        return mode if (mode[0] >= mode[1]) == (w >= h) else (mode[1], mode[0])
    if connector in desktop:
        return turned(desktop[connector])
    fits = [m for m in map(turned, list(desktop.values()) or kernel_modes(connector))
            if w <= m[0] <= w * scale + 2 and abs(m[0] * h - m[1] * w) <= 0.01 * m[0] * h]
    return max(fits, default=(round(w * scale), round(h * scale)))


class ScreenPortal:
    """A screen-sharing session with xdg-desktop-portal (how a Wayland desktop is captured).
    start() shows the system's 'choose what to share' dialog (only the first time, afterwards the
    permission is remembered through a restore token) and returns what is needed to read the
    PipeWire stream. Blocking: run it in a thread."""
    BUS = "org.freedesktop.portal.Desktop"
    PATH = "/org/freedesktop/portal/desktop"
    CAST = "org.freedesktop.portal.ScreenCast"
    _n = 0

    def __init__(self):
        self.conn = None
        self.session = None
        self.ctx = None
        self.revoked = False   # True when the desktop ended the sharing (e.g. "Stop sharing")
        self._closing = False

    def _prop(self, name):
        GLib = self._GLib
        try:
            r = self.conn.call_sync(self.BUS, self.PATH, "org.freedesktop.DBus.Properties", "Get",
                                    GLib.Variant("(ss)", (self.CAST, name)), GLib.VariantType("(v)"),
                                    self._Gio.DBusCallFlags.NONE, 5000, None)
            return r.unpack()[0]
        except Exception:
            return None

    def _request(self, method, build, timeout):
        """Call a portal method that answers through a Request/Response signal."""
        GLib, Gio = self._GLib, self._Gio
        ScreenPortal._n += 1
        token = f"ffrec{os.getpid()}x{ScreenPortal._n}"
        sender = self.conn.get_unique_name()[1:].replace(".", "_")
        req = f"/org/freedesktop/portal/desktop/request/{sender}/{token}"
        got = {}

        def on_response(_c, _s, _p, _i, _sig, params, *_a):
            got["r"] = params.unpack()
        sid = self.conn.signal_subscribe(self.BUS, "org.freedesktop.portal.Request", "Response",
                                         req, None, Gio.DBusSignalFlags.NONE, on_response)
        try:
            self.conn.call_sync(self.BUS, self.PATH, self.CAST, method, build(token),
                                GLib.VariantType("(o)"), Gio.DBusCallFlags.NONE, 10000, None)
            end = time.time() + timeout
            while "r" not in got and time.time() < end:
                self.ctx.iteration(False)
                time.sleep(0.02)
        finally:
            self.conn.signal_unsubscribe(sid)
        if "r" not in got:
            raise RuntimeError("Timed out waiting for the screen-sharing dialog.")
        code, results = got["r"]
        if code == 1:
            raise RuntimeError("Screen sharing was cancelled.")
        if code != 0:
            raise RuntimeError("The desktop portal refused screen sharing.")
        return results

    def start(self, restore_token="", timeout=180):
        try:
            import gi
            gi.require_version("Gio", "2.0")
            from gi.repository import Gio, GLib
        except Exception:
            raise RuntimeError("Python's GObject bindings are missing. Install them with: "
                               "sudo apt install python3-gi")
        self._Gio, self._GLib = Gio, GLib
        self.ctx = GLib.MainContext.new()
        self.ctx.push_thread_default()
        try:
            try:
                self.conn = Gio.bus_get_sync(Gio.BusType.SESSION, None)
                version = self._prop("version") or 1
                modes = self._prop("AvailableCursorModes") or 0
            except Exception as e:
                raise RuntimeError(f"Cannot reach the desktop portal ({e}). Is xdg-desktop-portal "
                                   "(and xdg-desktop-portal-gnome) installed and running?")
            V = GLib.Variant
            res = self._request("CreateSession", lambda t: V("(a{sv})", ({
                "handle_token": V("s", t), "session_handle_token": V("s", t + "s")},)), 30)
            self.session = str(res["session_handle"])

            def select(t):
                o = {"handle_token": V("s", t), "types": V("u", 3), "multiple": V("b", False)}
                if modes & 2:
                    o["cursor_mode"] = V("u", 2)      # draw the pointer into the picture
                elif modes & 1:
                    o["cursor_mode"] = V("u", 1)
                if version >= 4:
                    o["persist_mode"] = V("u", 2)     # remember the choice until revoked
                    if restore_token:
                        o["restore_token"] = V("s", restore_token)
                return V("(oa{sv})", (self.session, o))
            self._request("SelectSources", select, 30)
            res = self._request("Start", lambda t: V("(osa{sv})", (
                self.session, "", {"handle_token": V("s", t)})), timeout)
            streams = res.get("streams") or []
            if not streams:
                raise RuntimeError("Nothing was selected for sharing.")
            node, props = streams[0]
            size = props.get("size") if isinstance(props, dict) else None
            r, fds = self.conn.call_with_unix_fd_list_sync(
                self.BUS, self.PATH, self.CAST, "OpenPipeWireRemote",
                V("(oa{sv})", (self.session, {})), GLib.VariantType("(h)"),
                Gio.DBusCallFlags.NONE, 10000, None, None)
            fd = fds.get(r.unpack()[0])
            w, h = (int(size[0]), int(size[1])) if size else (0, 0)
            threading.Thread(target=self._watch_closed, daemon=True).start()
            stype = props.get("source_type") if isinstance(props, dict) else None
            self._open_args = (Gio, GLib, V)
            return {"fd": fd, "node": int(node), "w": w, "h": h,
                    "source_type": int(stype) if stype else 0,   # 1 = a monitor, 2 = a window
                    "token": res.get("restore_token", "") or ""}
        except Exception:
            self.close()
            raise
        finally:
            self.ctx.pop_thread_default()

    def open_remote(self):
        """Another connection to the PipeWire daemon for this session (to look at the stream)."""
        Gio, GLib, V = self._open_args
        r, fds = self.conn.call_with_unix_fd_list_sync(
            self.BUS, self.PATH, self.CAST, "OpenPipeWireRemote",
            V("(oa{sv})", (self.session, {})), GLib.VariantType("(h)"),
            Gio.DBusCallFlags.NONE, 10000, None, None)
        return fds.get(r.unpack()[0])

    def _watch_closed(self):
        """Wait for the portal's Session.Closed signal: the user (or the desktop) ended the sharing."""
        GLib, Gio = self._GLib, self._Gio
        ctx = GLib.MainContext.new()
        ctx.push_thread_default()
        sess = self.session

        def on_closed(*_a):
            if not self._closing:
                self.revoked = True
        sid = self.conn.signal_subscribe(self.BUS, "org.freedesktop.portal.Session", "Closed",
                                         sess, None, Gio.DBusSignalFlags.NONE, on_closed)
        try:
            while not self._closing and not self.revoked and self.session:
                ctx.iteration(False)
                time.sleep(0.1)
        finally:
            self.conn.signal_unsubscribe(sid)
            ctx.pop_thread_default()

    def close(self):
        """End the sharing session (the 'screen is being shared' indicator goes away)."""
        self._closing = True
        sess, self.session = self.session, None
        if sess and self.conn:
            try:
                self.conn.call_sync(self.BUS, sess, "org.freedesktop.portal.Session", "Close",
                                    None, None, self._Gio.DBusCallFlags.NONE, 3000, None)
            except Exception:
                pass


def probe_stream(portal, feed, keepalive):
    """Look at the shared stream itself: the size of its frames and, for a window, where the
    window really is inside them (the desktop often sends a frame bigger than the window, with
    the window in a corner and black around it). Returns (frame_w, frame_h, (l, t, r, b)) or
    None. The crop is (0, 0, 0, 0) when there is nothing to cut off."""
    import tempfile
    fd = None
    tmp = tempfile.mkdtemp(prefix="ffrec-probe-")
    raw = os.path.join(tmp, "f.raw")
    try:
        fd = portal.open_remote()
        cmd = ["gst-launch-1.0", "-v", "pipewiresrc", f"fd={fd}", f"path={feed['node']}",
               "num-buffers=4"]
        if keepalive:
            cmd.append("keepalive-time=200")
        cmd += ["!", "videoconvert", "!", "video/x-raw,format=I420", "!", "filesink",
                f"location={raw}"]
        g = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **TEXT,
                             pass_fds=(fd,))
        try:
            out = g.communicate(timeout=8)[0]
        except subprocess.TimeoutExpired:
            g.kill()
            out = g.communicate()[0]
        sizes = re.findall(r"width=\(int\)(\d+), height=\(int\)(\d+)", out or "")
        if not sizes or not os.path.exists(raw):
            return None
        fw, fh = int(sizes[-1][0]), int(sizes[-1][1])
        crop = (0, 0, 0, 0)
        if feed.get("source_type") == 2 and shutil.which("ffmpeg"):
            r = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-f", "rawvideo", "-pixel_format",
                                "yuv420p", "-video_size", f"{fw}x{fh}", "-i", raw, "-vf",
                                "cropdetect=limit=24:round=2:reset=0", "-f", "null", "-"],
                               capture_output=True, **TEXT, timeout=20)
            m = re.findall(r"crop=(\d+):(\d+):(\d+):(\d+)", r.stderr)
            if m:
                cw, ch, cx, cy = (int(v) for v in m[-1])
                if cw >= 16 and ch >= 16 and (cw < fw or ch < fh):
                    crop = (cx, cy, max(0, fw - cx - cw), max(0, fh - cy - ch))
        return fw, fh, crop
    except Exception:
        return None
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        shutil.rmtree(tmp, ignore_errors=True)


def feeder_cmd(feed, fps):
    """GStreamer pipeline that reads the shared screen from PipeWire and writes raw I420 frames of a
    fixed size and rate to the pipe feed["out"], for ffmpeg to read. Its messages go to stdout: see
    feeder_started."""
    cmd = ["gst-launch-1.0", "pipewiresrc", f"fd={feed['fd']}", f"path={feed['node']}",
           "do-timestamp=true"]
    if feed.get("keepalive"):
        cmd.append("keepalive-time=200")  # resend the last picture while the screen is static
    # I420 is 2.7x smaller than BGRx on the pipe and needs no colour conversion in ffmpeg.
    # The queues put reading, converting and writing in separate threads. videorate comes first: a 4K
    # screen at 60 Hz is more than one processor core can convert, so the frames that are not
    # needed go before the conversion, and the conversion uses more cores.
    threads = f"n-threads={min(4, os.cpu_count() or 1)}"
    q = ["queue", "max-size-buffers=4", "max-size-bytes=0", "max-size-time=0"]
    cmd += ["!"] + q + ["!", "videorate", "!", f"video/x-raw,framerate={fps}/1", "!"]
    l, t, r, b = feed.get("crop") or (0, 0, 0, 0)
    if l or t or r or b:  # only the window itself, not the empty frame around it, or the selected area
        cmd += ["videocrop", f"left={l}", f"top={t}", f"right={r}", f"bottom={b}", "!"]     # first: the rest is not converted
    cmd += ["videoconvert", threads, "!"]
    cmd += ["videoscale", threads, "!",
            f"video/x-raw,format=I420,width={feed['w']},height={feed['h']},framerate={fps}/1",
            "!"] + q + ["!", "fdsink", f"fd={feed['out']}"]
    return cmd


def feeder_started(line):
    """True for the message (in English) with which GStreamer starts its clock. That moment is the time
    of the first frame: videorate fills the time until the screen really arrives."""
    return line.startswith("New clock")


# --------------------------------------------------------------------- system tray
# The tray icon lives in its own small process (GTK + AppIndicator), because GTK and Qt do not
# share one process well. It talks to ffrec through plain text lines:
#   helper -> ffrec:  READY | FAIL <why> | stop | show
#   ffrec -> helper:  label <text>   (shown in the menu);  flash 1 or 0   (an orange icon, or the red one again);  closing stdin makes it quit
TRAY_CODE = r"""
import sys
try:
    import gi
    gi.require_version("Gtk", "3.0")
    try:
        gi.require_version("AyatanaAppIndicator3", "0.1")
        from gi.repository import AyatanaAppIndicator3 as AI
    except (ValueError, ImportError):
        gi.require_version("AppIndicator3", "0.1")
        from gi.repository import AppIndicator3 as AI
    from gi.repository import Gtk, GLib, Gio
except Exception as e:
    print("FAIL missing GTK/AppIndicator bindings (%s). Install: sudo apt install "
          "gir1.2-ayatanaappindicator3-0.1 gir1.2-gtk-3.0" % e, flush=True)
    sys.exit(2)
try:   # is anything on the desktop actually showing tray icons?
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    r = bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                      "NameHasOwner", GLib.Variant("(s)", ("org.kde.StatusNotifierWatcher",)),
                      None, Gio.DBusCallFlags.NONE, 3000, None)
    if not r.unpack()[0]:
        print("FAIL this desktop shows no tray icons. On GNOME, enable the 'AppIndicator and "
              "KStatusNotifierItem Support' extension.", flush=True)
        sys.exit(3)
except Exception:
    pass
icon_dir, icon_name = sys.argv[1], sys.argv[2]
ind = AI.Indicator.new_with_path("ffrec-recording", icon_name,
                                 AI.IndicatorCategory.APPLICATION_STATUS, icon_dir)
ind.set_status(AI.IndicatorStatus.ACTIVE)
ind.set_title("ffrec is recording")
menu = Gtk.Menu()
info = Gtk.MenuItem(label="Recording")
info.set_sensitive(False)
stop = Gtk.MenuItem(label="■  Stop recording")
stop.connect("activate", lambda *_: print("stop", flush=True))
show = Gtk.MenuItem(label="Show ffrec window")
show.connect("activate", lambda *_: print("show", flush=True))
for item in (info, stop, show):
    menu.append(item)
menu.show_all()
ind.set_menu(menu)
buf = [""]
def on_stdin(fd, cond):
    chunk = sys.stdin.buffer.raw.read(4096) if hasattr(sys.stdin, "buffer") else b""
    if not chunk:
        Gtk.main_quit()
        return False
    buf[0] += chunk.decode("utf-8", "replace")
    while "\n" in buf[0]:
        line, buf[0] = buf[0].split("\n", 1)
        if line.startswith("label "):
            info.set_label(line[6:])
        elif line.startswith("flash "):
            ind.set_icon_full(sys.argv[3] if line[6:] == "1" else icon_name, "ffrec")
    return True
GLib.io_add_watch(sys.stdin.fileno(), GLib.PRIORITY_DEFAULT, GLib.IO_IN | GLib.IO_HUP, on_stdin)
print("READY", flush=True)
Gtk.main()
"""


def write_tray_icon(directory, name="ffrec-rec", color=(220, 38, 38)):
    """A recording dot, red or in another color, as a PNG (written with plain zlib, no imaging library needed)."""
    import struct
    import zlib
    size = 48
    rows = []
    c = (size - 1) / 2
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            d = ((x - c) ** 2 + (y - c) ** 2) ** 0.5
            a = 255 if d <= 20 else (int(255 * (21.5 - d) / 1.5) if d < 21.5 else 0)
            row += bytes((*color, max(0, min(255, a))))
        rows.append(bytes(row))
    raw = b"".join(rows)

    def chunk(tag, data):
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xffffffff)
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))
    os.makedirs(directory, exist_ok=True)
    with open(os.path.join(directory, name + ".png"), "wb") as f:
        f.write(png)


def start_tray(code):
    """Start the tray icon: a program that says and hears what is written above TRAY_CODE. OSError: it cannot be started."""
    icon_dir = user_temp_dir("tray")
    write_tray_icon(icon_dir)
    write_tray_icon(icon_dir, "ffrec-soon", (255, 192, 77))
    for text in ("Recording", "■  Stop recording", "Show ffrec window"):
        code = code.replace(f'label="{text}"', f"label={tr(text)!r}")
    return subprocess.Popen([sys.executable, "-c", code, icon_dir, "ffrec-rec", "ffrec-soon"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def detect_caps(dev, screen=False):
    """What a camera can do by itself: zoom, pan/tilt, flip, auto-focus and manual focus."""
    if screen:
        return {"hw_zoom": None, "hw_pan": {"pan_x": None, "pan_y": None},
                "hw_flip": {"flip_h": False, "flip_v": False}, "hw_af": None, "hw_focus": None}
    zoom = detect_hw_zoom(dev)
    af, focus = detect_hw_focus(dev)
    return {"hw_zoom": zoom,
            "hw_pan": {k: (detect_hw_ctrl(dev, c) if zoom else None)
                       for k, c in HW_PAN_CTRL_ALL.items()},
            "hw_flip": {k: detect_hw_bool(dev, c) for k, c in HW_FLIP_CTRL_ALL.items()},
            "hw_af": af, "hw_focus": focus}


def audio_play(path):
    """Start playing a wav; returns the process (so it can be stopped) or None."""
    for cmd in (["paplay", path], ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", path]):
        if shutil.which(cmd[0]):
            try:
                return subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                return None
    return None


def audio_stream(device, rate):
    """Start a program that plays what is written to its stdin (stereo, 16 bits) on a device of list_speakers or on
    "default". Its pipe is short, so that little sound waits there. None: it cannot be started."""
    to = [] if device in ("", "default") else [f"--device={device}"]
    cmd = ["pacat", "--playback", "--raw", "--format=s16le", f"--rate={rate}", "--channels=2", "--latency-msec=60",
           "--client-name=ffrec", "--stream-name=ffrec", *to]
    if not shutil.which("pacat"):
        cmd = ["ffmpeg", "-v", "error", "-f", "s16le", "-ar", str(rate), "-ac", "2", "-i", "pipe:0", "-f", "pulse", *(
            ["-device", device] if to else []), "ffrec"]
    try:
        return subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, bufsize=0,
                                pipesize=8192)
    except OSError:
        return None


def mic_stream(device, rate):
    """Start a program that writes the sound of a microphone (stereo, 16 bits) to its stdout, with little delay. It does not
    disturb a recording of the same microphone. None: it cannot be started."""
    if shutil.which("pacat"):
        cmd = ["pacat", "--record", "--raw", "--format=s16le", f"--rate={rate}", "--channels=2", "--latency-msec=30",
               "--client-name=ffrec", "--stream-name=ffrec preview", *([] if device in ("", "default") else [f"--device={device}"])]
    else:
        cmd = ["ffmpeg", "-v", "error", "-nostdin", "-f", "pulse", "-fragment_size", "3840", "-i", device or "default",
               "-ac", "2", "-ar", str(rate), "-f", "s16le", "pipe:1"]
    try:
        return subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
    except OSError:
        return None


# ------------------------------------------------------------------ small things that ffrec asks of the system
def set_camera_control(device, name, value):
    """Change one control of a camera. Returns the finished v4l2-ctl (its return code and its messages)."""
    return subprocess.run(["v4l2-ctl", "-d", device, "-c", f"{name}={value}"],
                          capture_output=True, **TEXT, timeout=5)


def read_camera_control(device, name):
    """The value a control of a camera has now, or None."""
    out = subprocess.run(["v4l2-ctl", "-d", device, "-C", name], capture_output=True, **TEXT, timeout=5).stdout
    m = re.search(rf"{name}\s*[:=]\s*(-?\d+)", out)
    return int(m.group(1)) if m else None


def gpu_present(api):
    """Is there a graphics card for this way of encoding ("VAAPI" or "NVENC")?"""
    return os.path.exists({"VAAPI": "/dev/dri", "NVENC": "/dev/nvidiactl"}[api])


def find_font():
    """A bold font file for the text effects, or ""."""
    try:
        r = subprocess.run(["fc-match", "-f", "%{file}", "sans:bold"], capture_output=True, **TEXT,
                           timeout=5)
        if r.returncode == 0 and os.path.exists(r.stdout.strip()):
            return r.stdout.strip()
    except Exception:
        pass
    for cand in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                 "/usr/share/fonts/truetype/ubuntu/Ubuntu-B.ttf"):
        if os.path.exists(cand):
            return cand
    return ""


def find_fonts():
    """{name of a font: its file} of the installed fonts, for the text effects: the bold one of each, or the nearest to it."""
    try:
        out = subprocess.run(["fc-list", ":scalable=true:color=false", "-f", "%{family[0]}|%{slant}|%{weight}|%{width}|%{index}|%{file}\n"],
                             capture_output=True, **TEXT, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    best = {}
    for line in out.splitlines():
        name, *numbers, path = line.split("|", 5) if line.count("|") >= 5 else ("", "")
        # ffmpeg opens the first font of a file
        if not name or name[0] == "." or numbers[3] != "0" or not path.lower().endswith((".ttf", ".otf", ".ttc", ".otc", ".woff", ".pfb")):
            continue
        slant, weight, width = (float(x) if re.fullmatch(r"[\d.]+", x) else usual for x, usual in zip(numbers, (0, 80, 100)))    # (a range: the usual one)
        rank = (slant, abs(width - 100), abs(weight - 200), path)
        if name not in best or rank < best[name]:
            best[name] = rank
    return {name: rank[-1] for name, rank in best.items()}


def user_temp_dir(name):
    """A folder for small temporary files, one for each user of the computer. It may not exist yet."""
    return os.path.join(tempfile.gettempdir(), f"ffrec-{name}-{os.getuid()}")


def open_path(target):
    """Open a file, a folder or a web address with the program that the desktop uses for it."""
    subprocess.Popen(["xdg-open", target], env=host_env(), stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def show_in_folder(path):
    """Open the folder of a file, with the file selected when the file manager supports it (GNOME Files, Nemo,
    Dolphin...); otherwise just open the folder."""
    if shutil.which("gdbus"):
        try:
            uri = Path(path).as_uri()
            r = subprocess.run(
                ["gdbus", "call", "--session", "--dest", "org.freedesktop.FileManager1",
                 "--object-path", "/org/freedesktop/FileManager1",
                 "--method", "org.freedesktop.FileManager1.ShowItems", f"['{uri}']", ""],
                capture_output=True, timeout=5, env=host_env())
            if r.returncode == 0:
                return
        except Exception:
            pass
    open_path(os.path.dirname(path))


def system_language():
    """The language of the desktop, such as pt_BR (not the one of its dates and numbers, which can be another)."""
    chosen = next((os.environ[k] for k in ("LC_ALL", "LC_MESSAGES", "LANG") if os.environ.get(k)), "C").split(".")[0].split("@")[0]
    if chosen in ("C", "POSIX"):
        return "en_US"
    return (os.environ.get("LANGUAGE") or chosen).split(":")[0].split(".")[0].split("@")[0] or chosen


def notify(text):
    """An urgent message from the desktop, for when the window may be hidden."""
    if shutil.which("notify-send"):
        try:
            subprocess.Popen(["notify-send", "-u", "critical", "ffrec", text], env=host_env(),
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            pass


def stop_ffmpeg(proc):
    """Ask ffmpeg to finish: it writes the end of the file and quits, the same as with the key q."""
    proc.send_signal(signal.SIGINT)
