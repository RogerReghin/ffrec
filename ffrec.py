#!/usr/bin/env python3
"""ffrec - small Tkinter GUI for recording a V4L2 webcam + PulseAudio with ffmpeg.

Requirements (Ubuntu / Zorin), when run as a plain script:
    sudo apt install ffmpeg v4l-utils python3-tk
Optional: python3-gi gir1.2-ayatanaappindicator3-0.1 gstreamer1.0-tools gstreamer1.0-pipewire
(Wayland screen capture and the system-tray stop button). The AppImage has all of this inside.
"""

APP_VERSION = "v25"

import glob
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import queue
import time
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
import tkinter.font as tkfont

CONFIG_FILE = os.path.expanduser("~/.config/ffrec.json")

# Used when the camera modes can't be detected
DEFAULT_MODES = {
    "3840x2160": [30, 15],
    "2560x1440": [30, 15],
    "1920x1080": [60, 30, 15],
    "1280x720": [60, 30, 15],
    "640x480": [30, 15],
}
AUDIO_BITRATES = ["64k", "96k", "128k", "192k", "256k", "320k"]
CONTAINERS = ["mp4", "mkv"]
ZOOM_DIGITAL = "Digital (ffmpeg)"
ZOOM_CAMERA = "Camera (hardware)"
DEFAULT_MIC = "Default microphone"

DEFAULTS = {
    "device": "/dev/video0",
    "res": "3840x2160",
    "fps": "30",
    "hw": True,
    "lowpower": True,
    "vaapi_device": "/dev/dri/renderD128",
    "quality": 22,
    "audio": True,
    "abitrate": "192k",
    "asource": "default",
    "folder": "",
    "template": "rec_{res}_{fps}fps_{timestamp}",
    "container": "mp4",
    "stop_delay": 5,
    "rec_preview": True,
    "zoom_mode": ZOOM_CAMERA,   # falls back to digital when the camera has no zoom control
    "zoom_digital": 1.0,
    "zoom_hw": -1,
    "tray_hide": True,   # hide the window to the system tray while recording the desktop
    "portal_token": "",  # lets the Wayland screen-sharing permission be remembered
    "image": "{}",      # JSON: image controls the user changed (brightness, ...) -> value
    "autofocus": True,  # camera auto-focus on/off
    "focus": -1,        # manual focus (raw camera units), used when auto-focus is off
    "flip_h": False,    # mirror left/right
    "flip_v": False,    # flip upside down
    "hw_pan": 0,        # camera pan_absolute (raw camera units)
    "hw_tilt": 0,       # camera tilt_absolute (raw camera units)
    "pan_x": 0.0,       # digital zoom pan: -1 = left edge, 0 = centre, 1 = right edge
    "pan_y": 0.0,       # -1 = top, 0 = centre, 1 = bottom
    "monitor": False,   # also record the system sound
    "mic_gain": 100,    # percent
    "mon_gain": 100,    # percent
    "audio_delay": 0,   # ms: positive delays the audio, negative delays the video
    "auto_sync": False, # measure the audio/video offset and fix it after recording
    "layout": "Side by side",  # how several cameras share the picture (or separate files)
    "box_on": True,     # draw a box around each camera when several are joined
    "box_c1": "#ffffff", "box_c2": "#ffffff", "box_c3": "#ffffff", "box_c4": "#ffffff",
    "xcams": "[]",      # JSON: the additional cameras [{"on": bool, "dev": label}]
    "xmics": "[]",      # JSON: the additional microphones [{"on": bool, "src": label, "gain": %}]
}

LAYOUT_SIDE, LAYOUT_STACK, LAYOUT_GRID, LAYOUT_PIP, LAYOUT_SEP, LAYOUT_TRACKS = (
    "Side by side", "Stacked", "Grid", "Picture-in-picture", "Separate files",
    "Separate video tracks (mkv)")
LAYOUTS = [LAYOUT_SIDE, LAYOUT_STACK, LAYOUT_GRID, LAYOUT_PIP, LAYOUT_SEP, LAYOUT_TRACKS]
SPLIT_LAYOUTS = (LAYOUT_SEP, LAYOUT_TRACKS)  # the cameras are not joined into one picture
BOX_KEYS = ("box_c1", "box_c2", "box_c3", "box_c4")
MAX_EXTRA_CAMS = 3
MAX_EXTRA_MICS = 3


def host_env():
    """Environment for the desktop's own programs (xdg-open, notify-send...). Inside the
    AppImage the bundled Python/GTK/GStreamer settings must not leak into them."""
    bundle = os.environ.get("FFREC_BUNDLE")
    if not bundle:
        return None
    env = dict(os.environ)
    for k in ("PYTHONHOME", "PYTHONPATH", "GI_TYPELIB_PATH", "GST_PLUGIN_SYSTEM_PATH_1_0",
              "GST_PLUGIN_SCANNER", "GST_REGISTRY_1_0", "GST_PLUGIN_PATH_1_0", "TCL_LIBRARY",
              "TK_LIBRARY", "SPA_PLUGIN_DIR", "PIPEWIRE_MODULE_DIR", "GSETTINGS_SCHEMA_DIR",
              "GDK_PIXBUF_MODULE_FILE", "GDK_PIXBUF_MODULEDIR", "LD_LIBRARY_PATH", "XDG_DATA_DIRS"):
        env.pop(k, None)
    env["PATH"] = ":".join(p for p in env.get("PATH", "").split(":") if not p.startswith(bundle))
    if os.environ.get("FFREC_ORIG_XDG_DATA_DIRS"):
        env["XDG_DATA_DIRS"] = os.environ["FFREC_ORIG_XDG_DATA_DIRS"]
    return env


def default_videos_dir():
    try:
        out = subprocess.run(["xdg-user-dir", "VIDEOS"], capture_output=True,
                             text=True, timeout=3, env=host_env()).stdout.strip()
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


def list_cameras():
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
                                      text=True, timeout=5).stdout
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
        if capture and not (bus and any(n == name and b == bus for n, b, _ in found)):
            found.append((name or base, bus, node))
    counts = {}
    for name, _, _ in found:
        counts[name] = counts.get(name, 0) + 1
    return [(name if counts[name] == 1 else f"{name} ({bus or node})", node)
            for name, bus, node in found]


def _pactl_sources():
    """[(description, source_name)] for every real input source PulseAudio/PipeWire knows
    (monitors of speakers are left out)."""
    env = {**os.environ, "LC_ALL": "C"}  # pactl translates its output otherwise
    try:  # JSON output (pactl 16+) is the most reliable
        r = subprocess.run(["pactl", "--format=json", "list", "sources"], capture_output=True,
                           text=True, timeout=5, env=env)
        if r.returncode == 0 and r.stdout.lstrip().startswith("["):
            found = []
            for d in json.loads(r.stdout):
                name = d.get("name") or ""
                if name and not name.endswith(".monitor"):
                    found.append((d.get("description") or name, name))
            return found
    except Exception:
        pass
    try:  # older pactl: read the text listing
        out = subprocess.run(["pactl", "list", "sources"], capture_output=True, text=True,
                             timeout=5, env=env).stdout
    except Exception:
        return []
    found, name, desc = [], None, None
    for line in out.splitlines() + ["Source #end"]:
        if line.startswith("Source #"):
            if name and not name.endswith(".monitor"):
                found.append((desc or name, name))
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


APP_NOISE = re.compile(r"unable to decode APP fields")
REPEAT_NOISE = re.compile(r"^\s*Last message repeated \d+ times?")


def fix_sync(path, delta):
    """Re-time a finished recording without re-encoding it. delta is how many seconds the audio
    started after the video: positive delays the audio by that much, negative delays the video.
    Returns (ok, message). The original is only replaced when the new file was written."""
    base, ext = os.path.splitext(path)
    tmp = base + ".syncfix" + ext
    off = f"{abs(delta):.3f}"
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
    if delta > 0:
        cmd += ["-i", path, "-itsoffset", off, "-i", path]
    else:
        cmd += ["-itsoffset", off, "-i", path, "-i", path]
    cmd += ["-map", "0:v:0", "-map", "1:a:0", "-c", "copy", tmp]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        if r.returncode != 0 or not os.path.exists(tmp) or os.path.getsize(tmp) == 0:
            return False, "Sync fix failed, the original file was kept: " + (r.stderr.strip()[-200:] or "no details")
        os.replace(tmp, path)
    except Exception as e:
        return False, f"Sync fix failed, the original file was kept: {e}"
    finally:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
    what = "audio delayed" if delta > 0 else "video delayed"
    return True, f"Sync fixed without re-encoding ({what} by {abs(delta) * 1000:.0f} ms)."


def compare_frames(a, b):
    """Similarity of two pictures of the same size, 0..1 (SSIM), or None if it can't be measured."""
    try:
        r = subprocess.run(["ffmpeg", "-hide_banner", "-i", a, "-i", b, "-lavfi", "ssim",
                            "-f", "null", "-"], capture_output=True, text=True, timeout=30)
    except Exception:
        return None
    m = re.search(r"All:([\d.]+)", r.stderr)
    return float(m.group(1)) if m else None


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

    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "v4l2",
           "-input_format", "mjpeg", "-video_size", res, "-framerate", str(fps), "-i", device,
           "-vf", "fps=2,scale=320:-2", "-update", "1", "-t", str(seconds), out_png]
    set_zoom()
    p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.PIPE, text=True)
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
        out = subprocess.run(["pactl", "get-default-sink"], capture_output=True, text=True,
                             timeout=3, env=env).stdout.strip()
        if out:
            return out + ".monitor"
    except Exception:
        pass
    try:
        out = subprocess.run(["pactl", "info"], capture_output=True, text=True,
                             timeout=3, env=env).stdout
        m = re.search(r"Default Sink:\s*(\S+)", out)
        if m:
            return m.group(1) + ".monitor"
    except Exception:
        pass
    return "@DEFAULT_MONITOR@"


def shorten(text, n=70):
    """Shorten a long file name in the middle, keeping the start and the extension."""
    if len(text) <= n:
        return text
    head = n // 2 - 1
    return text[:head] + "…" + text[-(n - head - 1):]


def list_microphones():
    """[(label, pulse_source_name)]: the system default first, then every input device."""
    mics, seen = [(DEFAULT_MIC, "default")], {}
    for label, src in _pactl_sources():
        seen[label] = seen.get(label, 0) + 1
        mics.append((label if seen[label] == 1 else f"{label} ({seen[label]})", src))
    return mics


def match_label(current, mapping, default_label):
    """Map a saved or previous value (a label, a device path or a source name) to a label."""
    if current in mapping:
        return current
    for label, value in mapping.items():
        if value == current:
            return label
    return default_label


def detect_hw_zoom(device):
    """(min, max, step, default) of the camera's own zoom control (zoom_absolute), or None."""
    try:
        out = subprocess.run(["v4l2-ctl", "-d", device, "--list-ctrls"], capture_output=True,
                             text=True, timeout=5).stdout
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
                             text=True, timeout=5).stdout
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
                             text=True, timeout=5).stdout
    except Exception:
        return False
    return re.search(rf"{name}\s+\S+\s+\(bool\)", out) is not None


def detect_hw_focus(device):
    """(name of the auto-focus switch or None, manual focus range or None)."""
    af = next((n for n in ("focus_automatic_continuous", "focus_auto")
               if detect_hw_bool(device, n)), None)
    return af, detect_hw_ctrl(device, "focus_absolute")


IMAGE_CTRLS = [("brightness", "Brightness"), ("contrast", "Contrast"),
               ("saturation", "Saturation"), ("hue", "Hue"), ("gamma", "Gamma"),
               ("gain", "Gain"), ("sharpness", "Sharpness")]
WB_AUTO_NAMES = ("white_balance_automatic", "white_balance_temperature_auto")
WB_TEMP = "white_balance_temperature"


def list_ctrls(device):
    """Parse `v4l2-ctl --list-ctrls` into {name: {"type", "min", "max", "step", "default",
    "value", "inactive"}} for the int and bool controls."""
    try:
        out = subprocess.run(["v4l2-ctl", "-d", device, "--list-ctrls"], capture_output=True,
                             text=True, timeout=5).stdout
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


def res_wh(res):
    try:
        w, h = (int(x) for x in res.split("x"))
        return w, h
    except ValueError:
        return None


def zoom_crop(z, px=0.0, py=0.0):
    """ffmpeg crop filter keeping 1/z of the picture ('' when there is no zoom).
    px/py move the kept area: -1 = against the left/top edge, 0 = centre, 1 = right/bottom."""
    if z <= 1.001:
        return ""
    fx = (max(-1.0, min(1.0, px)) + 1) / 2
    fy = (max(-1.0, min(1.0, py)) + 1) / 2
    return (f"crop=trunc(iw/{z:.3f}/2)*2:trunc(ih/{z:.3f}/2)*2:"
            f"trunc((iw-ow)*{fx:.4f}/2)*2:trunc((ih-oh)*{fy:.4f}/2)*2")


def detect_modes(device):
    """Return {'3840x2160': [30, 15], ...} for the MJPG format, or {} on failure."""
    try:
        out = subprocess.run(["v4l2-ctl", "-d", device, "--list-formats-ext"],
                             capture_output=True, text=True, timeout=10).stdout
    except Exception:
        return {}
    modes, fmt, size = {}, None, None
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
        if m and fmt == "MJPG" and size:
            fps = int(round(float(m.group(1))))
            lst = modes.setdefault(size, [])
            if fps not in lst:
                lst.append(fps)

    def pixels(s):
        w, h = s.split("x")
        return int(w) * int(h)

    return {s: sorted(modes[s], reverse=True)
            for s in sorted(modes, key=pixels, reverse=True)}


def render_name(template, res, fps, now=None):
    """Tokens: {res} {fps} {timestamp} {date} {time}; strftime codes (%Y %m %d %H ...) also work."""
    now = now or datetime.now()
    s = (template.replace("{res}", res)
                 .replace("{fps}", str(fps))
                 .replace("{timestamp}", "%Y%m%d_%H%M%S")
                 .replace("{date}", "%Y-%m-%d")
                 .replace("{time}", "%H-%M-%S"))
    try:
        s = now.strftime(s)
    except ValueError:
        pass
    return s.replace("/", "_").strip() or "rec"


def unique_path(path):
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    n = 1
    while os.path.exists(f"{base}_{n}{ext}"):
        n += 1
    return f"{base}_{n}{ext}"


# ------------------------------------------------------ preview / camera test
PREVIEW_MAX = (480, 270)  # size of the preview box in pixels
PREVIEW_CAP = (960, 540)  # the largest picture the live preview asks ffmpeg for
PREVIEW_MIN = (320, 180)
PREVIEW_FPS = 10          # frames per second sent to the preview (cheap on the CPU)
TEST_SECONDS = 5          # length of the camera test

STATUS_COLORS = {
    False: {"ok": "#26a269", "warn": "#c64600", "error": "#c01c28", "info": "gray"},
    True: {"ok": "#8ff0a4", "warn": "#ffa348", "error": "#ff7b63", "info": "gray"},
}


def preview_size(res, box=PREVIEW_MAX):
    """Even-sized (w, h) that fits the box and keeps the aspect ratio of `res`."""
    try:
        w, h = (int(x) for x in res.split("x"))
    except ValueError:
        return box
    scale = min(box[0] / w, box[1] / h)
    return max(2, int(w * scale) // 2 * 2), max(2, int(h * scale) // 2 * 2)


def pick_preview_mode(modes, res, fps):
    """Cheap camera mode for the standalone live preview: the smallest mode with the same
    aspect ratio as the selected one (same field of view) and a width of at least 640."""
    try:
        w, h = (int(x) for x in res.split("x"))
    except ValueError:
        return res, fps
    best = None
    for size, fps_list in modes.items():
        mw, mh = (int(x) for x in size.split("x"))
        if mw * h == mh * w and mw >= 640 and (best is None or mw * mh < best[0]):
            best = (mw * mh, size, fps_list)
    if not best:
        return res, fps
    return best[1], min(best[2], key=lambda f: abs(f - 30))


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
        out = subprocess.run(["xrandr", "--listmonitors"], capture_output=True, text=True,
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


def screen_sizes(w, h):
    """Output sizes offered for a screen of w x h: the real size and smaller ones of the same shape."""
    sizes = [f"{w - w % 2}x{h - h % 2}"]
    for ow in (2560, 1920, 1600, 1280, 1024, 854):
        if ow < w:
            oh = int(round(ow * h / w))
            oh -= oh % 2
            sizes.append(f"{ow}x{oh}")
    return list(dict.fromkeys(sizes))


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
            return {"fd": fd, "node": int(node), "w": w, "h": h,
                    "token": res.get("restore_token", "") or ""}
        except Exception:
            self.close()
            raise
        finally:
            self.ctx.pop_thread_default()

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


def feeder_cmd(feed, fps):
    """GStreamer pipeline that reads the shared screen from PipeWire and writes raw BGRx frames
    of a fixed size and rate to stdout, for ffmpeg to read from a pipe."""
    cmd = ["gst-launch-1.0", "-q", "pipewiresrc", f"fd={feed['fd']}", f"path={feed['node']}",
           "do-timestamp=true"]
    if feed.get("keepalive"):
        cmd.append("keepalive-time=200")  # resend the last picture while the screen is static
    # I420 is 2.7x smaller than BGRx on the pipe and needs no colour conversion in ffmpeg.
    # The queues put reading, converting and writing in separate threads.
    q = ["queue", "max-size-buffers=4", "max-size-bytes=0", "max-size-time=0"]
    cmd += ["!"] + q + ["!", "videoconvert", "!", "videoscale", "!", "videorate", "!",
            f"video/x-raw,format=I420,width={feed['w']},height={feed['h']},framerate={fps}/1",
            "!"] + q + ["!", "fdsink", "fd=1"]
    return cmd


# --------------------------------------------------------------------- system tray
# The tray icon lives in its own small process (GTK + AppIndicator), because GTK and Tk do not
# share one process well. It talks to ffrec through plain text lines:
#   helper -> ffrec:  READY | FAIL <why> | stop | show
#   ffrec -> helper:  label <text>   (shown in the menu);  closing stdin makes it quit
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
    return True
GLib.io_add_watch(sys.stdin.fileno(), GLib.PRIORITY_DEFAULT, GLib.IO_IN | GLib.IO_HUP, on_stdin)
print("READY", flush=True)
Gtk.main()
"""


def write_tray_icon(directory, name="ffrec-rec"):
    """A red recording dot as a PNG (written with plain zlib, no imaging library needed)."""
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
            row += bytes((220, 38, 38, max(0, min(255, a))))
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


def _even(x):
    return max(2, int(x) // 2 * 2)


def layout_cells(layout, W, H, n):
    """(w, h) of the cell of each of the n pictures, inside a canvas of W x H."""
    if layout == LAYOUT_PIP:
        pw = _even(W / 4)
        return [(_even(W), _even(H))] + [(pw, _even(pw * 9 / 16))] * (n - 1)
    if layout == LAYOUT_STACK:
        return [(_even(W), _even(H / n))] * n
    if layout == LAYOUT_GRID and n > 2:
        return [(_even(W / 2), _even(H / 2))] * n
    return [(_even(W / n), _even(H))] * n  # side by side (and a grid of two)


def layout_stack(layout, n, cells, W, H):
    """Filter text that joins the pictures [c0]..[c{n-1}] into [m0]."""
    ins = "".join(f"[c{i}]" for i in range(n))
    if n == 1:
        return "[c0]null[m0]"
    if layout == LAYOUT_PIP:
        out, cur = [], "c0"
        for k in range(1, n):
            pw, ph = cells[k]
            x, y = int(W) - pw - 20, int(H) - 20 - ph - (ph + 12) * (k - 1)
            dst = "m0" if k == n - 1 else f"o{k}"
            out.append(f"[{cur}][c{k}]overlay={x}:{y}[{dst}]")
            cur = dst
        return ";".join(out)
    if layout == LAYOUT_STACK:
        return f"{ins}vstack=inputs={n}[m0]"
    if layout == LAYOUT_GRID and n > 2:
        pos = "0_0|w0_0|0_h0|w0_h0".split("|")[:n]
        return f"{ins}xstack=inputs={n}:layout={'|'.join(pos)}:fill=black[m0]"
    return f"{ins}hstack=inputs={n}[m0]"


def pick_mode_for(modes, cell, exact_res=None, fps=30):
    """(size, fps) of a camera mode: the exact resolution when asked for and present, else the
    smallest mode that still covers the cell, else the largest one."""
    if not modes:
        modes = DEFAULT_MODES
    size = None
    if exact_res and exact_res in modes:
        size = exact_res
    elif exact_res:
        size = next(iter(modes))  # modes are sorted largest first
    else:
        best = None
        for sz in modes:
            mw, mh = (int(x) for x in sz.split("x"))
            if mw >= cell[0] and mh >= cell[1] and (best is None or mw * mh < best[0]):
                best = (mw * mh, sz)
        size = best[1] if best else next(iter(modes))
    return size, min(modes[size], key=lambda f: abs(f - fps))


def rational_scale(s):
    """(zoom, subsample) whose ratio is the largest one not above s (zoom up to 2 only: a
    bigger zoom of a Tk image is too slow for live video)."""
    best = (1, 4)
    for z in (1, 2):
        for sub in (1, 2, 3, 4):
            r = z / sub
            if r <= s * 1.02 and r > best[0] / best[1]:
                best = (z, sub)
    return best


class FrameReader(threading.Thread):
    """Reads raw RGB frames from ffmpeg's stdout and keeps only the newest one.
    It always drains the pipe: if nobody read it, ffmpeg would block and stall a recording."""

    def __init__(self, stream, width, height):
        super().__init__(daemon=True)
        self.stream, self.w, self.h = stream, width, height
        self.size = width * height * 3
        self._lock = threading.Lock()
        self._frame = None

    def run(self):
        try:
            while True:
                data = self.stream.read(self.size)
                if len(data) < self.size:
                    break
                with self._lock:
                    self._frame = data
        except Exception:
            pass
        try:  # keep draining so ffmpeg can never block on a full pipe
            while self.stream.read(65536):
                pass
        except Exception:
            pass

    def take(self):
        with self._lock:
            frame, self._frame = self._frame, None
        return frame


def explain_error(text, hw):
    """Short human explanation for a failed ffmpeg run, based on its output."""
    t = text.lower()
    rules = [
        (hw and any(k in t for k in ("vaapi", "va display", "device creation failed",
                                     "no usable encoding", "hwupload", "low_power", "/dev/dri")),
         "The hardware encoder failed. Try switching off 'Low-power encoder' or hardware "
         "acceleration, and check the VAAPI device."),
        ("device or resource busy" in t,
         "The camera is busy: another app (browser, Cheese, OBS…) is using it. "
         "Close it and try again."),
        ("permission denied" in t,
         "No permission to open the device. Add your user to the 'video' group and log in again."),
        ("not a video capture device" in t,
         "This /dev/video node is not a capture device. Try the next /dev/videoN."),
        ("no such file or directory" in t,
         "A device was not found. Check the Camera field and the USB connection."),
        (bool(re.search(r"\[pulse[^\]]*\][^\n]*(refused|no such|fail|error)", t)),
         "Could not open the audio source. Check the Source field ('default') or list "
         "sources with: pactl list short sources"),
        ("invalid argument" in t,
         "The camera rejected this resolution/FPS. Press 'Rescan' and pick a listed mode."),
    ]
    for cond, msg in rules:
        if cond:
            return msg
    tail = [l for l in text.splitlines() if l.strip() and "speed=" not in l][-3:]
    return "ffmpeg failed:\n" + "\n".join(tail) if tail else "ffmpeg failed (no details)."


def analyze_test(rc, text, res, want_fps, with_audio, hw, monitor=False, mic=True):
    """Turn the output of the test run into (level, message); level is ok, warn or error."""
    if rc != 0:
        return "error", "✖ " + explain_error(text, hw)

    stats = [l for l in text.splitlines() if "frame=" in l and "time=" in l]
    frames, secs, speed, dropped = 0, 0.0, None, 0
    if stats:
        last = stats[-1]
        m = re.search(r"frame=\s*(\d+)", last)
        frames = int(m.group(1)) if m else 0
        m = re.search(r"time=(\d+):(\d+):([\d.]+)", last)
        if m:
            secs = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
        m = re.search(r"speed=\s*([\d.]+)x", last)
        speed = float(m.group(1)) if m else None
        m = re.search(r"drop=\s*(\d+)", last)
        dropped = int(m.group(1)) if m else 0
    if frames == 0:
        return "error", "✖ No frames received from the camera.\n" + explain_error(text, hw)

    level, notes, extra = "ok", [], []

    def warn(msg):
        nonlocal level
        level = "warn"
        notes.append("• " + msg)

    got = frames / secs if secs > 0 else 0.0
    m = re.search(r"changed the video from (\S+) to (\S+)", text)
    if m:
        warn(f"The camera doesn't support {m.group(1)} here; it delivered {m.group(2)} instead.")
    m = re.search(r"changed the time per frame from (\d+)/(\d+) to (\d+)/(\d+)", text)
    fps_changed = bool(m and int(m.group(3)))
    if fps_changed:
        new_fps = int(m.group(4)) / int(m.group(3))
        warn(f"The camera can't do {want_fps} fps at this resolution; it switched to {new_fps:g} fps.")
    elif got < 0.9 * want_fps:
        warn(f"Only {got:.1f} fps arrived (wanted {want_fps}). Low light makes many webcams "
             "slow down; also try a USB 3 port without a hub.")
    if speed is not None and speed < 0.95:
        warn(f"Encoding runs at {speed:.2f}x real time, so a recording would fall behind. "
             "Lower the resolution/FPS or use hardware acceleration.")
    if dropped:
        warn(f"{dropped} frames were dropped.")

    if with_audio:
        m = re.search(r"max_volume:\s*(-?[\d.]+) dB", text)
        if not m:
            warn("No audio level was reported. Check the audio Source.")
        else:
            peak = float(m.group(1))
            if peak < -55:
                if mic and monitor:
                    what, hint = "The audio (microphone and system sound)", "Check the microphone choice and the mute switch, and speak during the test."
                elif monitor:
                    what, hint = "The system sound", "Play something during the test."
                else:
                    what, hint = "The microphone", "Check the microphone choice and the mute switch, and speak during the test."
                warn(f"{what} looks silent (peak {peak:.0f} dB). {hint}")
            else:
                extra.append(f"{'Audio' if (mic and monitor) else ('System sound' if monitor else 'Microphone')} OK (peak {peak:.0f} dB)")

    head = "✔ Camera works" if level == "ok" else "⚠ Camera works, with warnings"
    stat = f"Received {got:.1f} fps"
    if speed is not None:
        stat += f" · encoder speed {speed:.2f}x"
    return level, "\n".join([f"{head}: {res} @ {want_fps} fps", stat] + extra + notes)


# ---------------------------------------------------------------- flat theme
BG = "#f4f5f7"
FIELD = "#ffffff"
BORDER = "#d5d9e0"
TEXT = "#1f2328"
MUTED = "#6b7280"
STATUSBAR = "#e9ebef"
BTN = "#e6e8ec"
BTN_HOVER = "#d9dce2"
BTN_PRESSED = "#cbd0d8"
ACCENT = "#2563eb"
ACCENT_HOVER = "#1d4ed8"
ACCENT_PRESSED = "#1e40af"
DANGER = "#dc2626"
DANGER_HOVER = "#b91c1c"
DANGER_PRESSED = "#991b1b"
DISABLED_BG = "#eceef1"
DISABLED_FG = "#9aa1ab"
THUMB = "#c4c9d1"
THUMB_HOVER = "#a9afb9"


def apply_flat_theme(root):
    """Flat, modern look using the 'clam' ttk theme with custom colors (no extra packages)."""
    root.configure(bg=BG)
    style = ttk.Style(root)
    style.theme_use("clam")

    for name in ("TkDefaultFont", "TkTextFont"):
        tkfont.nametofont(name).configure(size=10)
    bold = tkfont.nametofont("TkDefaultFont").copy()
    bold.configure(weight="bold")
    root._bold_font = bold  # keep a reference

    style.configure(".", background=BG, foreground=TEXT, bordercolor=BORDER,
                    lightcolor=BORDER, darkcolor=BORDER, focuscolor=BG, troughcolor=BG)
    style.configure("TLabel", background=BG, foreground=TEXT)
    style.configure("Status.TFrame", background=STATUSBAR)
    style.configure("Status.TLabel", background=STATUSBAR, foreground=TEXT)
    style.configure("StatusMuted.TLabel", background=STATUSBAR, foreground=MUTED)

    # Group boxes: thin 1px outline instead of the grooved/raised frame
    style.configure("TLabelframe", background=BG, borderwidth=1, relief="solid",
                    bordercolor=BORDER, lightcolor=BORDER, darkcolor=BORDER)
    style.configure("TLabelframe.Label", background=BG, foreground=MUTED, font=bold)

    # Buttons: solid fills, no bevel
    def button(name, bg, hover, pressed, fg=TEXT, dis_bg=DISABLED_BG, dis_fg=DISABLED_FG):
        style.configure(name, background=bg, foreground=fg, bordercolor=bg, lightcolor=bg,
                        darkcolor=bg, focuscolor=bg, borderwidth=0, relief="flat",
                        padding=(14, 7))
        states = [("disabled", dis_bg), ("pressed", pressed), ("active", hover)]
        style.map(name, background=states, bordercolor=states, lightcolor=states,
                  darkcolor=states, foreground=[("disabled", dis_fg)])

    button("TButton", BTN, BTN_HOVER, BTN_PRESSED)
    button("Accent.TButton", ACCENT, ACCENT_HOVER, ACCENT_PRESSED, fg="#ffffff",
           dis_bg="#a9c1f5", dis_fg="#ffffff")
    button("Danger.TButton", DANGER, DANGER_HOVER, DANGER_PRESSED, fg="#ffffff",
           dis_bg="#f2aaaa", dis_fg="#ffffff")

    # Text fields, dropdowns, spinboxes: white field, 1px border, accent border on focus
    for name, pad in (("TEntry", 6), ("TCombobox", 5), ("TSpinbox", 5)):
        style.configure(name, fieldbackground=FIELD, foreground=TEXT, bordercolor=BORDER,
                        lightcolor=FIELD, darkcolor=FIELD, padding=pad,
                        insertcolor=TEXT, selectbackground=ACCENT, selectforeground="#ffffff")
    style.configure("TCombobox", background=FIELD, arrowcolor=MUTED, arrowsize=14)
    style.configure("TSpinbox", background=FIELD, arrowcolor=MUTED, arrowsize=12)
    style.map("TEntry", fieldbackground=[("disabled", DISABLED_BG)],
              foreground=[("disabled", DISABLED_FG)], bordercolor=[("focus", ACCENT)])
    style.map("TCombobox",
              fieldbackground=[("disabled", DISABLED_BG), ("readonly", FIELD)],
              foreground=[("disabled", DISABLED_FG)],
              selectbackground=[("readonly", FIELD)], selectforeground=[("readonly", TEXT)],
              background=[("disabled", DISABLED_BG), ("active", BTN)],
              arrowcolor=[("disabled", DISABLED_FG)], bordercolor=[("focus", ACCENT)])
    style.map("TSpinbox", fieldbackground=[("disabled", DISABLED_BG)],
              foreground=[("disabled", DISABLED_FG)], bordercolor=[("focus", ACCENT)],
              background=[("disabled", DISABLED_BG), ("active", BTN)])

    # Checkboxes: flat square, filled with the accent color when checked
    style.configure("TCheckbutton", background=BG, indicatorbackground=FIELD,
                    indicatorforeground="#ffffff", upperbordercolor=BORDER,
                    lowerbordercolor=BORDER)
    style.map("TCheckbutton", background=[("active", BG)],
              indicatorbackground=[("disabled", DISABLED_BG), ("selected", ACCENT)],
              indicatorforeground=[("selected", "#ffffff")],
              foreground=[("disabled", DISABLED_FG)])

    # Tabs: flat, the selected one picks up the accent color underneath
    style.configure("TNotebook", background=BG, borderwidth=0, tabmargin=(0, 0, 0, 0))
    style.configure("TNotebook.Tab", background=BTN, foreground=MUTED, padding=(18, 8),
                    borderwidth=0, bordercolor=BG, lightcolor=BTN, darkcolor=BTN)
    style.map("TNotebook.Tab",
              expand=[("selected", (0, 0, 0, 0))],
              background=[("selected", BG), ("active", BTN_HOVER)],
              foreground=[("selected", ACCENT), ("active", TEXT)],
              lightcolor=[("selected", BG)], darkcolor=[("selected", BG)],
              bordercolor=[("selected", BG)])
    style.layout("TNotebook.Tab", [("Notebook.tab", {"sticky": "nswe", "children": [
        ("Notebook.padding", {"sticky": "nswe", "children": [
            ("Notebook.label", {"sticky": ""})]})]})])

    # Slim flat scrollbar
    style.configure("Vertical.TScrollbar", background=THUMB, troughcolor=BG, bordercolor=BG,
                    lightcolor=THUMB, darkcolor=THUMB, arrowcolor=MUTED, gripcount=0,
                    relief="flat", arrowsize=12, borderwidth=0)
    active = [("active", THUMB_HOVER)]
    style.map("Vertical.TScrollbar", background=active, lightcolor=active, darkcolor=active)

    # Zoom slider: flat trough with an accent-colored thumb
    style.configure("Horizontal.TScale", background=ACCENT, troughcolor=BORDER,
                    bordercolor=BG, lightcolor=ACCENT, darkcolor=ACCENT, borderwidth=0,
                    sliderlength=18, sliderthickness=14, troughrelief="flat", gripcount=0)
    scale_states = [("disabled", DISABLED_FG), ("active", ACCENT_HOVER)]
    style.map("Horizontal.TScale", background=scale_states, lightcolor=scale_states,
              darkcolor=scale_states)

    # Dropdown list of comboboxes
    root.option_add("*TCombobox*Listbox.background", FIELD)
    root.option_add("*TCombobox*Listbox.foreground", TEXT)
    root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
    root.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")
    root.option_add("*TCombobox*Listbox.relief", "flat")
    root.option_add("*TCombobox*Listbox.borderWidth", 0)


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        apply_flat_theme(self)
        self.log_colors = (FIELD, TEXT, BORDER, False)  # colors for the plain tk widgets
        self.title(f"FFmpeg Webcam Recorder {APP_VERSION}")
        self.minsize(900, 640)
        self._box_size = PREVIEW_MAX   # size of the preview area on screen
        self._box_after = None
        self._modes_cache = {}
        self._out_extras = []

        self.proc = None
        self.out_path = None
        self.last_saved = None
        self.start_time = 0.0
        self.stopping = False
        self.lines = queue.Queue()
        self.modes = dict(DEFAULT_MODES)
        # zoom state
        self.session = session_type()  # 'wayland' or 'x11': decides how the screen is captured
        self._feed_size = None         # size of the frames the Wayland feeder sends
        self.rec_screen = False        # is the running recording a desktop one?
        self.share_lost = None         # why the desktop sharing ended by itself, if it did
        self._prog = (None, 0.0)       # last ffmpeg 'time=' seen and when it changed (stall watch)
        self.tray = None               # the system-tray helper process, while recording
        self.tray_ready = False
        self.tray_hidden = False       # is the main window hidden because of the tray?
        self.tray_events = queue.Queue()
        self._tray_t0 = 0.0
        self._tray_label_t = 0.0
        self._keepalive = False        # can the PipeWire source repeat frames of a still desktop?
        self._token_backup = None      # the remembered sharing choice, while a new one is asked for
        self.feed = None               # a granted Wayland screen-sharing stream, until it is used
        self.last_screen = None        # (w, h) of the last shared Wayland screen
        self._feed_job = None          # a screen-sharing request waiting for the user
        self._feed_go = None
        self._feed_fps = 30
        self.img_win = None    # the "Image adjustments" window, when open
        self.hw_af = None      # name of the camera control that switches auto-focus, if any
        self.hw_focus = None   # (min, max, step, default) of manual focus, if any
        self._focus_after = None
        self.hw_flip = {"flip_h": False, "flip_v": False}  # does the camera flip by itself?
        self.hw_pan = {"pan_x": None, "pan_y": None}  # camera pan/tilt ranges, when it has them
        self.hw_zoom = None          # (min, max, step, default) of the camera's zoom control
        self._zoom_busy = False
        self._hw_after = None
        self._restart_after = None
        self._guard_running = False
        self._busy_since = None
        self._last_zoom_apply = 0.0
        self._zoom_sched = 0
        self.zcheck = None           # a running "Check zoom": dict, "done" is set when finished
        self.fixing = None           # a running sync fix after recording
        self._starts, self._cur_in = {}, None   # first-timestamp of each ffmpeg input (from its log)
        self._noise_seen = self._noise_noted = False
        # live preview / camera test state
        self.frame_reader = None
        self._photo = None
        self.preview_proc = None
        self.preview_err = []
        self.preview_err_thread = None
        self.test_proc = None
        self.test_err = []
        self.test_err_thread = None
        self.test_t0 = 0.0

        cfg = dict(DEFAULTS)
        try:
            with open(CONFIG_FILE) as f:
                cfg.update(json.load(f))
        except Exception:
            pass
        if not cfg["folder"]:
            cfg["folder"] = default_videos_dir()

        # cameras and microphones by their real names (older settings held /dev/videoN, 'default')
        self.cam_map, self.mic_map = {}, {}
        self._scan_devices()
        cfg["device"] = match_label(cfg["device"], self.cam_map, self.cam_labels[0])
        cfg["asource"] = match_label(cfg["asource"], self.mic_map, DEFAULT_MIC)

        self.v = {
            "device": tk.StringVar(value=cfg["device"]),
            "res": tk.StringVar(value=cfg["res"]),
            "fps": tk.StringVar(value=str(cfg["fps"])),
            "hw": tk.BooleanVar(value=cfg["hw"]),
            "lowpower": tk.BooleanVar(value=cfg["lowpower"]),
            "vaapi_device": tk.StringVar(value=cfg["vaapi_device"]),
            "quality": tk.IntVar(value=cfg["quality"]),
            "audio": tk.BooleanVar(value=cfg["audio"]),
            "abitrate": tk.StringVar(value=cfg["abitrate"]),
            "asource": tk.StringVar(value=cfg["asource"]),
            "folder": tk.StringVar(value=cfg["folder"]),
            "template": tk.StringVar(value=cfg["template"]),
            "container": tk.StringVar(value=cfg["container"]),
            "stop_delay": tk.IntVar(value=cfg["stop_delay"]),
            "rec_preview": tk.BooleanVar(value=cfg["rec_preview"]),
            "zoom_mode": tk.StringVar(value=cfg["zoom_mode"]),
            "zoom_digital": tk.DoubleVar(value=cfg["zoom_digital"]),
            "zoom_hw": tk.IntVar(value=cfg["zoom_hw"]),
            "portal_token": tk.StringVar(value=cfg["portal_token"]),
            "tray_hide": tk.BooleanVar(value=cfg["tray_hide"]),
            "image": tk.StringVar(value=cfg["image"]),
            "autofocus": tk.BooleanVar(value=cfg["autofocus"]),
            "focus": tk.IntVar(value=cfg["focus"]),
            "flip_h": tk.BooleanVar(value=cfg["flip_h"]),
            "flip_v": tk.BooleanVar(value=cfg["flip_v"]),
            "hw_pan": tk.IntVar(value=cfg["hw_pan"]),
            "hw_tilt": tk.IntVar(value=cfg["hw_tilt"]),
            "pan_x": tk.DoubleVar(value=cfg["pan_x"]),
            "pan_y": tk.DoubleVar(value=cfg["pan_y"]),
            "monitor": tk.BooleanVar(value=cfg["monitor"]),
            "mic_gain": tk.IntVar(value=cfg["mic_gain"]),
            "mon_gain": tk.IntVar(value=cfg["mon_gain"]),
            "audio_delay": tk.IntVar(value=cfg["audio_delay"]),
            "auto_sync": tk.BooleanVar(value=cfg["auto_sync"]),
            "layout": tk.StringVar(value=cfg["layout"] if cfg["layout"] in LAYOUTS else LAYOUTS[0]),
            "box_on": tk.BooleanVar(value=cfg["box_on"]),
        }
        for k in BOX_KEYS:
            c = str(cfg[k])
            self.v[k] = tk.StringVar(value=c if re.fullmatch(r"#[0-9a-fA-F]{6}", c) else "#ffffff")
        self._zoom_pref = cfg["zoom_mode"]  # the zoom type the user wants, when the camera allows it

        # additional cameras and microphones (rows of the Video and Audio tabs)
        def saved_list(text):
            try:
                data = json.loads(text) if isinstance(text, str) else text
            except ValueError:
                data = []
            return data if isinstance(data, list) else []

        xc, xm = saved_list(cfg["xcams"]), saved_list(cfg["xmics"])
        self.xcam, self.xmic = [], []
        cams_only = self._camera_labels()
        for i in range(MAX_EXTRA_CAMS):
            d = xc[i] if i < len(xc) and isinstance(xc[i], dict) else {}
            dev = match_label(d.get("dev", ""), self.cam_map, "")
            if not dev or dev not in cams_only:
                dev = cams_only[min(i + 1, len(cams_only) - 1)] if cams_only else ""
            self.xcam.append({"on": tk.BooleanVar(value=bool(d.get("on"))),
                              "dev": tk.StringVar(value=dev)})
        for i in range(MAX_EXTRA_MICS):
            d = xm[i] if i < len(xm) and isinstance(xm[i], dict) else {}
            src = match_label(d.get("src", ""), self.mic_map, DEFAULT_MIC)
            try:
                gain = int(d.get("gain", 100))
            except (TypeError, ValueError):
                gain = 100
            self.xmic.append({"on": tk.BooleanVar(value=bool(d.get("on"))),
                              "src": tk.StringVar(value=src),
                              "gain": tk.IntVar(value=max(0, min(200, gain)))})

        self._build_ui()
        for var in self.v.values():
            var.trace_add("write", lambda *_: self._refresh_state())
        for row in self.xcam + self.xmic:
            for var in row.values():
                var.trace_add("write", lambda *_: self._extras_changed())
        for k in ("layout", "box_on") + BOX_KEYS:
            self.v[k].trace_add("write", lambda *_: self._extras_changed())
        self._detect_modes()
        self._detect_zoom()
        self._refresh_state()
        self._log(f"Desktop session: {self.session}." + (
            " Wayland screens are captured through PipeWire (a permission dialog appears the "
            "first time)." if self.session == "wayland" else ""))
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(200, self._poll)
        self.after(100, self._tick_preview)
        self.after(500, self._zoom_guard)

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        pad = {"padx": 8, "pady": 4}
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)

        # ---- tabs: Preview (main), Video (with Encoding), Audio, Output, Log
        self.nb = ttk.Notebook(self)
        self.nb.grid(row=0, column=0, sticky="nsew", padx=10, pady=(10, 0))
        tabs = {}
        for key, title in (("preview", "Preview"), ("video", "Video"), ("audio", "Audio"),
                           ("output", "Output"), ("log", "Log")):
            f = ttk.Frame(self.nb, padding=10)
            self.nb.add(f, text=title)
            tabs[key] = f

        # ================= Preview tab: a big picture that follows the window + camera controls
        pt = tabs["preview"]
        pt.columnconfigure(0, weight=1)
        pt.rowconfigure(0, weight=1)
        left = ttk.Frame(pt)
        left.grid(row=0, column=0, sticky="nsew")
        left.columnconfigure(0, weight=1)
        left.rowconfigure(0, weight=1)
        self.preview_box = tk.Frame(left, width=PREVIEW_MIN[0], height=PREVIEW_MIN[1], bg="#111111")
        self.preview_box.grid(row=0, column=0, sticky="nsew")
        self.preview_box.grid_propagate(False)
        self.preview_label = tk.Label(self.preview_box, text="Preview off", bg="#111111",
                                      fg="#8a8a8a", bd=0)
        self.preview_label.place(relx=0.5, rely=0.5, anchor="center")
        self.preview_box.bind("<Configure>", self._on_box_resize)

        pb = ttk.Frame(left)
        pb.grid(row=1, column=0, sticky="ew", pady=(10, 0))
        self.btn_preview = ttk.Button(pb, text="▶ Live preview", command=self.toggle_preview)
        self.btn_preview.pack(side="left", padx=(0, 6))
        self.btn_test = ttk.Button(pb, text="✔ Test camera", command=self.test_camera)
        self.btn_test.pack(side="left")
        self.btn_zcheck = ttk.Button(pb, text="⌕ Check zoom", command=self.check_zoom)
        self.btn_zcheck.pack(side="left", padx=(6, 0))
        ttk.Checkbutton(left, text="Show preview while recording",
                        variable=self.v["rec_preview"]).grid(row=2, column=0, sticky="w",
                                                             pady=(8, 0))
        self.lbl_result = ttk.Label(left, text="", wraplength=600, justify="left")
        self.lbl_result.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        left.bind("<Configure>", lambda e: self.lbl_result.config(wraplength=max(200, e.width - 10)))

        side = ttk.LabelFrame(pt, text="Camera controls")
        side.grid(row=0, column=1, sticky="ns", padx=(12, 0))
        zf = ttk.Frame(side)
        zf.pack(fill="both", expand=True, padx=10, pady=8)
        zf.columnconfigure(1, weight=1)
        WRAP = 300
        ttk.Label(zf, text="Zoom").grid(row=0, column=0, sticky="w")
        self.zoom_scale = ttk.Scale(zf, from_=1.0, to=4.0, orient="horizontal",
                                    command=self._on_zoom)
        self.zoom_scale.grid(row=0, column=1, sticky="ew", padx=8)
        self.lbl_zoom = ttk.Label(zf, text="×1.0", width=12, anchor="e")
        self.lbl_zoom.grid(row=0, column=2)
        ttk.Button(zf, text="Reset", command=self._zoom_reset).grid(
            row=1, column=2, sticky="ew", pady=(6, 0))
        ttk.Label(zf, text="Type").grid(row=1, column=0, sticky="w", pady=(6, 0))
        self.cb_zoom_mode = ttk.Combobox(zf, textvariable=self.v["zoom_mode"],
                                         values=[ZOOM_DIGITAL], state="readonly", width=22)
        self.cb_zoom_mode.grid(row=1, column=1, sticky="w", padx=8, pady=(6, 0))
        self.cb_zoom_mode.bind("<<ComboboxSelected>>", lambda e: self._on_zoom_mode())
        self.pan_widgets = []
        for r, (label, key) in enumerate((("Pan ↔", "pan_x"), ("Pan ↕", "pan_y")), start=2):
            lb = ttk.Label(zf, text=label)
            lb.grid(row=r, column=0, sticky="w", pady=(6, 0))
            sc = ttk.Scale(zf, from_=-1.0, to=1.0, orient="horizontal",
                           command=lambda val, k=key: self._on_pan(k, val))
            sc.grid(row=r, column=1, sticky="ew", padx=8, pady=(6, 0))
            sc.set(self.v[key].get())
            lv = ttk.Label(zf, text="", width=12, anchor="e")
            lv.grid(row=r, column=2, pady=(6, 0))
            self.pan_widgets.append((key, lb, sc, lv))
        self.lbl_zoom_hint = ttk.Label(zf, text="", foreground="gray",
                                       wraplength=WRAP, justify="left")
        self.lbl_zoom_hint.grid(row=4, column=0, columnspan=3, sticky="w", pady=(4, 0))
        self.lbl_pan_note = ttk.Label(zf, text="", foreground="#b45309",
                                      wraplength=WRAP, justify="left")
        self.lbl_pan_note.grid(row=5, column=0, columnspan=3, sticky="w", pady=(4, 0))
        ttk.Label(zf, text="Flip").grid(row=6, column=0, sticky="w", pady=(6, 0))
        fr = ttk.Frame(zf)
        fr.grid(row=6, column=1, columnspan=2, sticky="w", padx=8, pady=(6, 0))
        self.chk_flip_h = ttk.Checkbutton(fr, text="Horizontal (mirror)", variable=self.v["flip_h"],
                                          command=self._on_flip)
        self.chk_flip_h.pack(side="left")
        self.chk_flip_v = ttk.Checkbutton(fr, text="Vertical", variable=self.v["flip_v"],
                                          command=self._on_flip)
        self.chk_flip_v.pack(side="left", padx=(12, 0))
        self.lbl_flip_note = ttk.Label(zf, text="", foreground="gray",
                                       wraplength=WRAP, justify="left")
        self.lbl_flip_note.grid(row=7, column=0, columnspan=3, sticky="w", pady=(2, 0))
        ttk.Label(zf, text="Focus").grid(row=8, column=0, sticky="w", pady=(6, 0))
        self.chk_af = ttk.Checkbutton(zf, text="Auto-focus", variable=self.v["autofocus"],
                                      command=self._on_autofocus)
        self.chk_af.grid(row=8, column=1, sticky="w", padx=8, pady=(6, 0))
        ttk.Label(zf, text="Manual").grid(row=9, column=0, sticky="w", pady=(6, 0))
        self.focus_scale = ttk.Scale(zf, from_=0, to=255, orient="horizontal",
                                     command=self._on_focus)
        self.focus_scale.grid(row=9, column=1, sticky="ew", padx=8, pady=(6, 0))
        self.lbl_focus = ttk.Label(zf, text="", width=12, anchor="e")
        self.lbl_focus.grid(row=9, column=2, pady=(6, 0))
        self.lbl_focus_note = ttk.Label(zf, text="", foreground="gray",
                                        wraplength=WRAP, justify="left")
        self.lbl_focus_note.grid(row=10, column=0, columnspan=3, sticky="w", pady=(2, 0))
        row11 = ttk.Frame(zf)
        row11.grid(row=11, column=0, columnspan=3, sticky="w", pady=(8, 0))
        self.btn_image = ttk.Button(row11, text="◐ Image adjustments…", command=self.open_image_dialog)
        self.btn_image.pack(side="left")
        row12 = ttk.Frame(zf)
        row12.grid(row=12, column=0, columnspan=3, sticky="w", pady=(6, 0))
        self.btn_reselect = ttk.Button(row12, text="🖵 Choose what to share…",
                                       command=self.reselect_screen)
        self.btn_reselect.pack(side="left")

        # ================= Video tab: source, additional cameras, and Encoding as a sub group
        vt = tabs["video"]
        vt.columnconfigure(0, weight=1)
        vf = ttk.LabelFrame(vt, text="Video source")
        vf.grid(row=0, column=0, sticky="ew", **pad)
        vf.columnconfigure(1, weight=1)

        ttk.Label(vf, text="Camera").grid(row=0, column=0, sticky="w", **pad)
        self.cb_device = ttk.Combobox(vf, textvariable=self.v["device"], values=self.cam_labels,
                                      width=18, state="readonly")
        self.cb_device.grid(row=0, column=1, sticky="ew", **pad)
        self.cb_device.bind("<<ComboboxSelected>>", lambda e: self._on_camera_change())
        self.btn_rescan = ttk.Button(vf, text="Rescan", command=self._rescan)
        self.btn_rescan.grid(row=0, column=2, **pad)

        ttk.Label(vf, text="Resolution").grid(row=1, column=0, sticky="w", **pad)
        self.cb_res = ttk.Combobox(vf, textvariable=self.v["res"], width=18,
                                   state="readonly")
        self.cb_res.grid(row=1, column=1, sticky="ew", **pad)
        self.cb_res.bind("<<ComboboxSelected>>",
                         lambda e: (self._update_fps_list(), self._restart_preview()))

        ttk.Label(vf, text="FPS").grid(row=2, column=0, sticky="w", **pad)
        self.cb_fps = ttk.Combobox(vf, textvariable=self.v["fps"], width=18,
                                   state="readonly")
        self.cb_fps.grid(row=2, column=1, sticky="ew", **pad)

        # additional cameras
        xf = ttk.LabelFrame(vt, text="Additional cameras")
        xf.grid(row=1, column=0, sticky="ew", **pad)
        xf.columnconfigure(1, weight=1)
        ttk.Label(xf, text="Layout").grid(row=0, column=0, sticky="w", **pad)
        self.cb_layout = ttk.Combobox(xf, textvariable=self.v["layout"], values=LAYOUTS,
                                      width=30, state="readonly")
        self.cb_layout.grid(row=0, column=1, sticky="w", **pad)
        self.chk_box = ttk.Checkbutton(xf, text="Draw a box around each camera",
                                       variable=self.v["box_on"])
        self.chk_box.grid(row=1, column=0, columnspan=2, sticky="w", **pad)
        ttk.Label(xf, text="Box colour", foreground=MUTED).grid(row=1, column=2, **pad)
        ttk.Label(xf, text="Camera 1 (main)").grid(row=2, column=0, sticky="w", padx=(30, 8), pady=4)
        self.lbl_main_cam = ttk.Label(xf, textvariable=self.v["device"], foreground=MUTED)
        self.lbl_main_cam.grid(row=2, column=1, sticky="w", **pad)
        self.swatches = []
        sw = self._make_swatch(xf, "box_c1")
        sw.grid(row=2, column=2, **pad)
        self.xcam_chk, self.xcam_cb = [], []
        for i, row in enumerate(self.xcam):
            chk = ttk.Checkbutton(xf, text=f"Camera {i + 2}", variable=row["on"])
            chk.grid(row=i + 3, column=0, sticky="w", **pad)
            cb = ttk.Combobox(xf, textvariable=row["dev"], values=self._camera_labels(),
                              state="readonly")
            cb.grid(row=i + 3, column=1, sticky="ew", **pad)
            self._make_swatch(xf, f"box_c{i + 2}").grid(row=i + 3, column=2, **pad)
            self.xcam_chk.append(chk)
            self.xcam_cb.append(cb)
        self.lbl_multi_note = ttk.Label(
            xf, text="", foreground="gray", wraplength=700, justify="left")
        self.lbl_multi_note.grid(row=MAX_EXTRA_CAMS + 3, column=0, columnspan=3, sticky="w", **pad)
        xf.bind("<Configure>", lambda e: self.lbl_multi_note.config(wraplength=max(200, e.width - 30)))

        # Encoding (a sub group of the Video tab)
        ef = ttk.LabelFrame(vt, text="Encoding")
        ef.grid(row=2, column=0, sticky="ew", **pad)
        ef.columnconfigure(1, weight=1)

        ttk.Checkbutton(ef, text="Hardware acceleration (VAAPI H.264)",
                        variable=self.v["hw"]).grid(row=0, column=0, columnspan=3,
                                                    sticky="w", **pad)
        self.chk_lp = ttk.Checkbutton(ef, text="Low-power encoder (-low_power 1)",
                                      variable=self.v["lowpower"])
        self.chk_lp.grid(row=1, column=0, columnspan=3, sticky="w", padx=24, pady=2)
        ttk.Label(ef, text="VAAPI device").grid(row=2, column=0, sticky="w", **pad)
        self.ent_vaapi = ttk.Entry(ef, textvariable=self.v["vaapi_device"])
        self.ent_vaapi.grid(row=2, column=1, columnspan=2, sticky="ew", **pad)

        self.lbl_q = ttk.Label(ef, text="Quality (QP, lower = better)")
        self.lbl_q.grid(row=3, column=0, sticky="w", **pad)
        ttk.Spinbox(ef, from_=10, to=40, width=6, textvariable=self.v["quality"]).grid(
            row=3, column=1, sticky="w", **pad)

        ttk.Label(ef, text="Container").grid(row=4, column=0, sticky="w", **pad)
        cf2 = ttk.Frame(ef)
        cf2.grid(row=4, column=1, columnspan=2, sticky="w", **pad)
        self.cb_container = ttk.Combobox(cf2, textvariable=self.v["container"], values=CONTAINERS,
                                         width=8, state="readonly")
        self.cb_container.pack(side="left")
        self.lbl_container_note = ttk.Label(cf2, text="", foreground="#b45309")
        self.lbl_container_note.pack(side="left", padx=(10, 0))

        # ================= Audio tab
        at = tabs["audio"]
        at.columnconfigure(0, weight=1)
        af = ttk.LabelFrame(at, text="Audio")
        af.grid(row=0, column=0, sticky="ew", **pad)
        af.columnconfigure(1, weight=1)

        self.chk_mic = ttk.Checkbutton(af, text="Record microphone", variable=self.v["audio"])
        self.chk_mic.grid(row=0, column=0, columnspan=2, sticky="w", **pad)
        ttk.Label(af, text="Microphone").grid(row=1, column=0, sticky="w", **pad)
        self.ent_asrc = ttk.Combobox(af, textvariable=self.v["asource"], values=self.mic_labels,
                                     state="readonly", postcommand=self._refresh_mics)
        self.ent_asrc.grid(row=1, column=1, sticky="ew", **pad)
        ttk.Button(af, text="Rescan", command=lambda: self._refresh_mics(log=True)).grid(
            row=1, column=2, **pad)
        ttk.Label(af, text="Microphone volume").grid(row=2, column=0, sticky="w", **pad)
        self.sc_mic = ttk.Scale(af, from_=0, to=200, orient="horizontal",
                                command=lambda val: self._on_gain("mic_gain", self.lbl_mic_gain, val))
        self.sc_mic.grid(row=2, column=1, sticky="ew", **pad)
        self.lbl_mic_gain = ttk.Label(af, text="100%", width=6, anchor="e")
        self.lbl_mic_gain.grid(row=2, column=2, **pad)

        self.chk_mon = ttk.Checkbutton(af, text="Record system sound (monitor)",
                                       variable=self.v["monitor"])
        self.chk_mon.grid(row=3, column=0, columnspan=3, sticky="w", **pad)
        ttk.Label(af, text="System sound volume").grid(row=4, column=0, sticky="w", **pad)
        self.sc_mon = ttk.Scale(af, from_=0, to=200, orient="horizontal",
                                command=lambda val: self._on_gain("mon_gain", self.lbl_mon_gain, val))
        self.sc_mon.grid(row=4, column=1, sticky="ew", **pad)
        self.lbl_mon_gain = ttk.Label(af, text="100%", width=6, anchor="e")
        self.lbl_mon_gain.grid(row=4, column=2, **pad)
        self.sc_mic.set(self.v["mic_gain"].get())
        self.sc_mon.set(self.v["mon_gain"].get())

        ttk.Label(af, text="Quality (AAC bitrate)").grid(row=5, column=0, sticky="w", **pad)
        qf = ttk.Frame(af)
        qf.grid(row=5, column=1, columnspan=2, sticky="w", **pad)
        self.cb_ab = ttk.Combobox(qf, textvariable=self.v["abitrate"],
                                  values=AUDIO_BITRATES, width=8, state="readonly")
        self.cb_ab.pack(side="left")
        ttk.Label(qf, text="Audio delay (ms)").pack(side="left", padx=(18, 6))
        self.sp_delay = ttk.Spinbox(qf, from_=-2000, to=2000, increment=10, width=6,
                                    textvariable=self.v["audio_delay"])
        self.sp_delay.pack(side="left")
        self.chk_sync = ttk.Checkbutton(af, text="Auto-correct audio/video sync after recording",
                                        variable=self.v["auto_sync"])
        self.chk_sync.grid(row=6, column=0, columnspan=3, sticky="w", **pad)

        # additional microphones, mixed together with the ones above
        mf = ttk.LabelFrame(at, text="Additional microphones (mixed with the sound above)")
        mf.grid(row=1, column=0, sticky="ew", **pad)
        mf.columnconfigure(1, weight=1)
        self.xmic_chk, self.xmic_cb, self.xmic_sc, self.xmic_lbl = [], [], [], []
        for i, row in enumerate(self.xmic):
            chk = ttk.Checkbutton(mf, text=f"Microphone {i + 2}", variable=row["on"])
            chk.grid(row=2 * i, column=0, sticky="w", **pad)
            cb = ttk.Combobox(mf, textvariable=row["src"], values=self.mic_labels,
                              state="readonly", postcommand=self._refresh_mics)
            cb.grid(row=2 * i, column=1, columnspan=2, sticky="ew", **pad)
            ttk.Label(mf, text="Volume").grid(row=2 * i + 1, column=0, sticky="e", padx=(8, 8), pady=(0, 4))
            lbl = ttk.Label(mf, text="100%", width=6, anchor="e")
            sc = ttk.Scale(mf, from_=0, to=200, orient="horizontal",
                           command=lambda val, r=row, l=lbl: self._on_xgain(r, l, val))
            sc.grid(row=2 * i + 1, column=1, sticky="ew", padx=8, pady=(0, 4))
            lbl.grid(row=2 * i + 1, column=2, padx=8, pady=(0, 4))
            sc.set(row["gain"].get())
            lbl.config(text=f"{row['gain'].get()}%")
            self.xmic_chk.append(chk)
            self.xmic_cb.append(cb)
            self.xmic_sc.append(sc)
            self.xmic_lbl.append(lbl)

        # ================= Output tab
        ot = tabs["output"]
        ot.columnconfigure(0, weight=1)
        of = ttk.LabelFrame(ot, text="Output")
        of.grid(row=0, column=0, sticky="ew", **pad)
        of.columnconfigure(1, weight=1)

        ttk.Label(of, text="Folder").grid(row=0, column=0, sticky="w", **pad)
        ttk.Entry(of, textvariable=self.v["folder"], width=40).grid(
            row=0, column=1, sticky="ew", **pad)
        ttk.Button(of, text="Browse…", command=self._browse).grid(row=0, column=2, **pad)

        ttk.Label(of, text="Filename template").grid(row=1, column=0, sticky="w", **pad)
        ttk.Entry(of, textvariable=self.v["template"]).grid(
            row=1, column=1, columnspan=2, sticky="ew", **pad)
        ttk.Label(of, text="Tokens: {res} {fps} {timestamp} {date} {time} — "
                           "strftime codes like %Y-%m-%d also work",
                  foreground="gray").grid(row=2, column=0, columnspan=3,
                                          sticky="w", **pad)
        self.lbl_preview = ttk.Label(of, text="", foreground="#1a6")
        self.lbl_preview.grid(row=3, column=0, columnspan=3, sticky="w", **pad)

        ttk.Label(of, text="Extra recording after Stop (s)").grid(
            row=4, column=0, sticky="w", **pad)
        ttk.Spinbox(of, from_=0, to=60, width=6,
                    textvariable=self.v["stop_delay"]).grid(
            row=4, column=1, sticky="w", **pad)
        self.chk_tray = ttk.Checkbutton(
            of, text="When recording the desktop, hide this window to the system tray",
            variable=self.v["tray_hide"])
        self.chk_tray.grid(row=5, column=0, columnspan=3, sticky="w", **pad)

        # ================= Log tab
        lt = tabs["log"]
        lt.columnconfigure(0, weight=1)
        lt.rowconfigure(1, weight=1)
        lh = ttk.Frame(lt)
        lh.grid(row=0, column=0, sticky="ew")
        ttk.Label(lh, text="ffmpeg output and messages", foreground=MUTED).pack(side="left")
        ttk.Button(lh, text="Clear log", command=self.clear_log).pack(side="right")
        logf = ttk.Frame(lt)
        logf.grid(row=1, column=0, sticky="nsew", pady=(6, 0))
        logf.columnconfigure(0, weight=1)
        logf.rowconfigure(0, weight=1)
        self.log = tk.Text(logf, height=4, width=56, state="disabled", wrap="word",
                           font=("monospace", 9), relief="flat", borderwidth=0,
                           padx=8, pady=6, bg=self.log_colors[0], fg=self.log_colors[1],
                           insertbackground=self.log_colors[1], highlightthickness=1,
                           highlightbackground=self.log_colors[2],
                           highlightcolor=self.log_colors[2])
        sb = ttk.Scrollbar(logf, orient="vertical", command=self.log.yview)
        self.log.configure(yscrollcommand=sb.set)
        self.log.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")

        self.locked_widgets = [self.cb_device, self.cb_res, self.cb_fps]

        # ================= Controls, always visible under the tabs
        cf = ttk.Frame(self)
        cf.grid(row=1, column=0, sticky="ew", padx=12, pady=8)
        self.btn_start = ttk.Button(cf, text="● Start recording", command=self.start,
                                    style="Accent.TButton")
        self.btn_start.pack(side="left", padx=4)
        self.btn_stop = ttk.Button(cf, text="■ Stop", command=self.stop, state="disabled",
                                   style="Danger.TButton")
        self.btn_stop.pack(side="left", padx=4)
        open_box = ttk.Frame(cf)
        open_box.pack(side="left", padx=4)
        self.btn_open = ttk.Button(open_box, text="▶ Open video", command=self.open_video,
                                   state="disabled")
        self.btn_open.pack(side="left")
        self.btn_open_more = ttk.Button(open_box, text="▾", width=2, command=self._open_menu,
                                        state="disabled")
        self.btn_open_more.pack(side="left", padx=(2, 0))
        field, fg, border, dark = self.log_colors
        self.open_menu = tk.Menu(self, tearoff=0, bg=field, fg=fg, bd=0, relief="flat",
                                 activebackground="#3584e4", activeforeground="#ffffff")
        self.open_menu.add_command(label="Open video", command=self.open_video)
        self.open_menu.add_command(label="Open video folder", command=self.open_folder)

        # Status bar along the bottom of the window: metrics on the left, saved file on the right
        ttk.Separator(self, orient="horizontal").grid(row=2, column=0, sticky="ew")
        bar = ttk.Frame(self, style="Status.TFrame", padding=(14, 7))
        bar.grid(row=3, column=0, sticky="ew")
        self.lbl_status = ttk.Label(bar, text="Idle", style="Status.TLabel")
        self.lbl_status.pack(side="left")
        self.lbl_saved = ttk.Label(bar, text="", style="StatusMuted.TLabel")
        self.lbl_saved.pack(side="right")

        # a comfortable first size (the user can resize freely)
        self.update_idletasks()
        w = min(max(1100, self.winfo_reqwidth()), self.winfo_screenwidth() - 60)
        h = min(max(760, self.winfo_reqheight()), self.winfo_screenheight() - 90)
        self.geometry(f"{w}x{h}")

    # ------------------------------------------------------------ helpers
    def _browse(self):
        d = filedialog.askdirectory(initialdir=self.v["folder"].get())
        if d:
            self.v["folder"].set(d)

    def src_kind(self):
        """'camera', 'x11' (ffmpeg x11grab) or 'wayland' (PipeWire portal) for the chosen source."""
        p = self.cam_path()
        if p.startswith("screen:wayland"):
            return "wayland"
        if p.startswith("screen:x11:"):
            return "x11"
        return "camera"

    def screen_geom(self):
        """(w, h, x, y) of the screen area being captured."""
        p = self.cam_path()
        if p.startswith("screen:x11:"):
            m = re.match(r"(\d+)x(\d+)\+(-?\d+)\+(-?\d+)", p[len("screen:x11:"):])
            if m:
                return tuple(int(g) for g in m.groups())
        if self.feed and self.feed.get("w"):
            return (self.feed["w"], self.feed["h"], 0, 0)
        if self.last_screen:
            return (self.last_screen[0], self.last_screen[1], 0, 0)
        return (self.winfo_screenwidth(), self.winfo_screenheight(), 0, 0)

    def screen_out(self):
        """Even (w, h) of the recorded picture: the chosen width, with the screen's own shape."""
        cw, ch, _x, _y = self.screen_geom()
        wh = res_wh(self.v["res"].get()) or (cw, ch)
        ow = wh[0] - wh[0] % 2
        oh = int(round(ow * ch / cw))
        return ow, oh - oh % 2

    def _box(self):
        """Size of the picture asked of ffmpeg for the preview: the preview area, within limits."""
        w, h = self._box_size
        return (min(PREVIEW_CAP[0], max(PREVIEW_MIN[0], w)),
                min(PREVIEW_CAP[1], max(PREVIEW_MIN[1], h)))

    def _preview_dims(self):
        if self.src_kind() == "camera":
            return preview_size(self.v["res"].get(), self._box())
        return preview_size("%dx%d" % self.screen_out(), self._box())

    def _on_box_resize(self, event):
        """The preview area changed size (window resized): after it settles, restart a running
        live preview so ffmpeg delivers pictures of the new size."""
        self._box_size = (max(1, event.width), max(1, event.height))
        if self._box_after:
            self.after_cancel(self._box_after)
        self._box_after = self.after(600, self._box_settled)

    def _box_settled(self):
        self._box_after = None
        r = self.frame_reader
        if self.preview_proc and not self.proc and not self.test_proc and r:
            pw, ph = self._preview_dims()
            if abs(pw - r.w) > 0.12 * r.w or abs(ph - r.h) > 0.12 * r.h:
                self._restart_preview()

    # ---- additional cameras and microphones
    def _camera_labels(self):
        """Names of the real cameras (screens cannot be an additional camera)."""
        return [l for l, pth in self.cam_map.items() if not str(pth).startswith("screen:")]

    def extra_cams(self):
        """Device paths of the enabled additional cameras (no duplicates, no screens)."""
        seen = {self.cam_path()}
        out = []
        for row in self.xcam:
            if not row["on"].get():
                continue
            label = row["dev"].get()
            pth = self.cam_map.get(label, label)
            if pth and not str(pth).startswith("screen:") and pth not in seen:
                out.append(pth)
                seen.add(pth)
        return out

    def extra_cam_indices(self):
        """Row numbers (0..2) of the cameras extra_cams() returns, for their box colours."""
        seen = {self.cam_path()}
        out = []
        for i, row in enumerate(self.xcam):
            if not row["on"].get():
                continue
            pth = self.cam_map.get(row["dev"].get(), row["dev"].get())
            if pth and not str(pth).startswith("screen:") and pth not in seen:
                out.append(i)
                seen.add(pth)
        return out

    def extra_mics(self):
        """[(pulse source, gain 0..2)] of the enabled additional microphones."""
        out = []
        for row in self.xmic:
            if not row["on"].get():
                continue
            try:
                gain = max(0, min(200, int(row["gain"].get()))) / 100
            except (tk.TclError, ValueError):
                gain = 1.0
            label = row["src"].get()
            out.append((self.mic_map.get(label, label), gain))
        return out

    def _modes_for(self, path):
        if path == self.cam_path() and self.src_kind() == "camera":
            return self.modes
        if path not in self._modes_cache:
            self._modes_cache[path] = detect_modes(path) or dict(DEFAULT_MODES)
        return self._modes_cache[path]

    def _make_swatch(self, parent, key):
        """A small coloured button that opens the colour chooser for one camera's box."""
        btn = tk.Button(parent, width=4, relief="flat", bd=0, highlightthickness=1,
                        highlightbackground=BORDER, cursor="hand2",
                        command=lambda: self._pick_color(key))
        self.swatches.append((key, btn))

        def paint(*_):
            c = self.v[key].get()
            try:
                btn.config(bg=c, activebackground=c)
            except tk.TclError:
                pass
        self.v[key].trace_add("write", paint)
        paint()
        return btn

    def _pick_color(self, key):
        from tkinter import colorchooser
        picked = colorchooser.askcolor(color=self.v[key].get(), parent=self,
                                       title="Box colour")[1]
        if picked and re.fullmatch(r"#[0-9a-fA-F]{6}", picked):
            self.v[key].set(picked.lower())

    def box_filter(self, index, cw, ch):
        """drawbox for the picture of camera `index` (0 = main), or '' when boxes are off."""
        if not self.v["box_on"].get():
            return ""
        c = self.v[BOX_KEYS[min(index, 3)]].get()
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", c):
            c = "#ffffff"
        t = max(3, min(8, int(round(min(cw, ch) / 90))))
        return f"drawbox=x=0:y=0:w=iw:h=ih:color=0x{c[1:]}:t={t}"

    def _on_xgain(self, row, label, value):
        pct = int(round(float(value) / 5.0) * 5)
        if row["gain"].get() != pct:
            row["gain"].set(pct)
        label.config(text=f"{pct}%")

    def _extras_changed(self):
        if (self.v["layout"].get() == LAYOUT_TRACKS and self.extra_cams()
                and self.v["container"].get() != "mkv"):
            self.v["container"].set("mkv")  # several video tracks need Matroska
            self._log("Layout 'Separate video tracks' needs the mkv container: switched to mkv.")
        self._refresh_state()
        if self.preview_proc and not self.proc and not self.test_proc:
            self._schedule_preview_restart()

    def _detect_modes(self):
        if self.src_kind() != "camera":
            cw, ch, _x, _y = self.screen_geom()
            self.modes = {r: [30, 60, 25, 15, 10, 5] for r in screen_sizes(cw, ch)}
            self._log(f"Screen source: {self.v['device'].get()}")
            self.cb_res["values"] = list(self.modes)
            if self.v["res"].get() not in self.modes:
                self.v["res"].set(next(iter(self.modes)))
            self._update_fps_list()
            return
        modes = detect_modes(self.cam_path())
        if modes:
            self.modes = modes
            self._log(f"Detected {len(modes)} MJPEG modes on {self.v['device'].get()}")
        else:
            self.modes = dict(DEFAULT_MODES)
            self._log("Could not detect camera modes (is v4l2-ctl installed?). "
                      "Using the default list.")
        self.cb_res["values"] = list(self.modes)
        if self.v["res"].get() not in self.modes:
            self.v["res"].set(next(iter(self.modes)))
        self._update_fps_list()

    def _update_fps_list(self):
        fps_list = [str(f) for f in self.modes.get(self.v["res"].get(), [30, 15])]
        self.cb_fps["values"] = fps_list
        if self.v["fps"].get() not in fps_list and fps_list:
            self.v["fps"].set(fps_list[0])

    def _refresh_state(self):
        hw = self.v["hw"].get()
        self.chk_lp.state(["!disabled"] if hw else ["disabled"])
        self.ent_vaapi.state(["!disabled"] if hw else ["disabled"])
        self.lbl_q.config(text="Quality (QP, lower = better)" if hw
                          else "Quality (CRF, lower = better)")
        mic = bool(self.v["audio"].get())
        mon = bool(self.v["monitor"].get())
        self.ent_asrc.state(["!disabled"] if mic else ["disabled"])
        self.cb_ab.state(["!disabled"] if (mic or mon) else ["disabled"])
        busy = bool(self.proc or self.test_proc)  # the audio mix is fixed once ffmpeg starts
        self.sc_mic.state(["!disabled"] if (mic and not busy) else ["disabled"])
        self.chk_mic.state(["!disabled"] if not busy else ["disabled"])
        self.chk_mon.state(["!disabled"] if not busy else ["disabled"])
        self.sc_mon.state(["!disabled"] if (mon and not busy) else ["disabled"])
        free = (mic or mon) and not busy
        self.sp_delay.state(["!disabled"] if free else ["disabled"])
        self.chk_sync.state(["!disabled"] if free else ["disabled"])
        for i, row in enumerate(self.xcam):
            on = bool(row["on"].get())
            self.xcam_chk[i].state(["!disabled"] if not busy else ["disabled"])
            self.xcam_cb[i].state(["!disabled", "readonly"] if (on and not busy) else ["disabled"])
        for i, row in enumerate(self.xmic):
            on = bool(row["on"].get())
            self.xmic_chk[i].state(["!disabled"] if not busy else ["disabled"])
            self.xmic_cb[i].state(["!disabled", "readonly"] if (on and not busy) else ["disabled"])
            self.xmic_sc[i].state(["!disabled"] if (on and not busy) else ["disabled"])
        any_cam = any(r["on"].get() for r in self.xcam)
        lay = self.v["layout"].get()
        joined = any_cam and lay not in SPLIT_LAYOUTS
        self.cb_layout.state(["!disabled", "readonly"] if (any_cam and not busy) else ["disabled"])
        self.chk_box.state(["!disabled"] if (joined and not busy) else ["disabled"])
        for _k, btn in self.swatches:
            btn.config(state="normal" if (joined and not busy) else "disabled")
        tracks = any_cam and lay == LAYOUT_TRACKS
        self.cb_container.state(["disabled"] if (tracks or busy) else ["!disabled", "readonly"])
        self.lbl_container_note.config(
            text="mkv is required: one file with several video tracks" if tracks else "")
        if any_cam:
            if lay == LAYOUT_SEP:
                note = ("Each camera is saved in its own file (…_cam2, …_cam3). Only the main file "
                        "gets the sound; the preview shows the main camera.")
            elif lay == LAYOUT_TRACKS:
                note = ("All cameras are saved in ONE file, each as its own video track, so the "
                        "container must be mkv (mp4 is not used for this; the container is switched "
                        "to mkv). Most players play only the first track: in VLC choose "
                        "Video > Video Track. The preview shows the main camera.")
            else:
                note = ("All cameras are joined into one picture of the selected resolution, each "
                        "inside a box of the colour chosen above. Zoom, pan, flip and image "
                        "controls apply to the main camera only.")
            self.lbl_multi_note.config(text=note)
        else:
            self.lbl_multi_note.config(text="Tick Camera 2, 3 or 4 to record more than one camera "
                                            "at the same time.")
        name = render_name(self.v["template"].get(), self.v["res"].get(),
                           self.v["fps"].get())
        self.lbl_preview.config(text=f"→ {name}.{self.v['container'].get()}")

    def clear_log(self):
        """Empty the log window (works at any time, also while recording)."""
        self.log.config(state="normal")
        self.log.delete("1.0", "end")
        self.log.config(state="disabled")

    def _drain_lines(self):
        try:
            while True:
                self.lines.get_nowait()
        except queue.Empty:
            pass

    def _is_noise(self, line):
        """Hide the harmless 'unable to decode APP fields' warnings that some cameras cause, and
        the 'Last message repeated N times' line that follows them; say so once in the log."""
        if APP_NOISE.search(line):
            self._noise_seen = True
            if not self._noise_noted:
                self._noise_noted = True
                self._log("Note: this camera sends MJPEG frames with extra data ffmpeg can't read "
                          "('unable to decode APP fields'). It is harmless and hidden from this log.")
            return True
        if self._noise_seen and REPEAT_NOISE.match(line):
            return True
        self._noise_seen = False
        return False

    def _track_start(self, line):
        """Remember the 'start:' time ffmpeg prints for each input (used for the sync check)."""
        m = re.match(r"\s*Input #(\d+),", line)
        if m:
            self._cur_in = int(m.group(1))
            return
        m = re.search(r"Duration:.*start:\s*(-?[\d.]+)", line)
        if m and self._cur_in is not None:
            self._starts[self._cur_in] = float(m.group(1))
            self._cur_in = None

    def _log(self, text):
        self.log.config(state="normal")
        self.log.insert("end", text.rstrip() + "\n")
        self.log.see("end")
        self.log.config(state="disabled")

    def _save_config(self):
        try:
            os.makedirs(os.path.dirname(CONFIG_FILE), exist_ok=True)
            data = {}
            for k, var in self.v.items():
                try:
                    data[k] = var.get()
                except tk.TclError:  # e.g. a spinbox left empty or non-numeric
                    data[k] = DEFAULTS[k] if DEFAULTS[k] != "" else ""
            data["zoom_mode"] = self._zoom_pref  # save the wish, not a temporary fallback
            data["xcams"] = json.dumps([{"on": bool(r["on"].get()), "dev": r["dev"].get()}
                                        for r in self.xcam])
            xm = []
            for r in self.xmic:
                try:
                    g = int(r["gain"].get())
                except (tk.TclError, ValueError):
                    g = 100
                xm.append({"on": bool(r["on"].get()), "src": r["src"].get(), "gain": g})
            data["xmics"] = json.dumps(xm)
            with open(CONFIG_FILE, "w") as f:
                json.dump(data, f, indent=2)
        except Exception:
            pass

    # ------------------------------------------- cameras and microphones
    def _scan_devices(self):
        cams = list_cameras()
        screens = list_screens(self.session, (self.winfo_screenwidth(), self.winfo_screenheight()))
        self.cam_map = dict(cams + screens) or {"/dev/video0": "/dev/video0"}
        self.mic_map = dict(list_microphones())
        self.cam_labels = list(self.cam_map)
        self.mic_labels = list(self.mic_map)

    def cam_path(self):
        label = self.v["device"].get()
        return self.cam_map.get(label, label)

    def mic_source(self):
        label = self.v["asource"].get()
        return self.mic_map.get(label, label)

    def _rescan(self):
        """Look for cameras and microphones again (after plugging something in)."""
        cam = self.v["device"].get()
        self._scan_devices()
        self.cb_device["values"] = self.cam_labels
        self.v["device"].set(match_label(cam, self.cam_map, self.cam_labels[0]))
        self._log("Cameras: " + ", ".join(self.cam_labels))
        self._modes_cache.clear()
        names = self._camera_labels()
        for row, cb in zip(self.xcam, self.xcam_cb):
            cb["values"] = names
            if row["dev"].get() not in names:
                row["dev"].set(names[0] if names else "")
        self._refresh_mics(log=True)
        self._on_camera_change()

    def _on_gain(self, key, label, value):
        """Volume slider moved: snap to steps of 5 %, store, and show it."""
        pct = int(round(float(value) / 5.0) * 5)
        if self.v[key].get() != pct:
            self.v[key].set(pct)
        label.config(text=f"{pct}%")

    def _refresh_mics(self, log=False):
        """Re-read the microphone list. Also runs every time the dropdown is opened, so a
        headset that was connected after the app started shows up without a rescan."""
        sel = self.v["asource"].get()
        self.mic_map = dict(list_microphones())
        self.mic_labels = list(self.mic_map)
        self.ent_asrc["values"] = self.mic_labels
        new = match_label(sel, self.mic_map, DEFAULT_MIC)
        if new != sel:
            self.v["asource"].set(new)
        for row, cb in zip(self.xmic, self.xmic_cb):
            cb["values"] = self.mic_labels
            cur = row["src"].get()
            fixed = match_label(cur, self.mic_map, DEFAULT_MIC)
            if fixed != cur:
                row["src"].set(fixed)
        if log:
            names = self.mic_labels[1:]
            self._log("Microphones: " + (", ".join(names) if names else "none found besides the default"))

    def _on_camera_change(self):
        self._detect_modes()
        self._detect_zoom()
        self._restart_preview()

    # ------------------------------------------------------------------ zoom
    def digital_zoom(self):
        """Zoom factor applied by an ffmpeg crop filter (1.0 = none)."""
        if self.v["zoom_mode"].get() == ZOOM_CAMERA and self.hw_zoom:
            return 1.0
        try:
            z = float(self.v["zoom_digital"].get())
        except (tk.TclError, ValueError):
            return 1.0
        return min(z, 8.0) if z > 1.0 else 1.0

    def digital_pan(self):
        """(x, y) pan of the digital zoom, each -1..1 (0 = centre)."""
        out = []
        for k in ("pan_x", "pan_y"):
            try:
                out.append(max(-1.0, min(1.0, float(self.v[k].get()))))
            except (tk.TclError, ValueError):
                out.append(0.0)
        return tuple(out)

    def _crop_filter(self):
        px, py = self.digital_pan()
        return zoom_crop(self.digital_zoom(), px, py)

    def _hw_mode(self):
        return self.v["zoom_mode"].get() == ZOOM_CAMERA and bool(self.hw_zoom)

    HW_FLIP_CTRL = {"flip_h": "horizontal_flip", "flip_v": "vertical_flip"}

    def _flip_on(self, key):
        try:
            return bool(self.v[key].get())
        except tk.TclError:
            return False

    def _flip_filter(self):
        """ffmpeg flips, only for the directions the camera cannot flip by itself."""
        parts = []
        if self._flip_on("flip_h") and not self.hw_flip["flip_h"]:
            parts.append("hflip")
        if self._flip_on("flip_v") and not self.hw_flip["flip_v"]:
            parts.append("vflip")
        return ",".join(parts)

    def _view_filter(self):
        """Flip first, then the digital zoom crop, so the pan sliders match what is shown."""
        return ",".join(p for p in (self._flip_filter(), self._crop_filter()) if p)

    def _apply_flip(self):
        """Tell the camera to flip, for the directions it can do itself (both on and off, so
        a flip left over from another program is cleared)."""
        ctrls = [(c, int(self._flip_on(k))) for k, c in self.HW_FLIP_CTRL.items() if self.hw_flip[k]]
        if ctrls:
            self._send_hw(ctrls)

    # ----------------------------------------------------- image adjustments
    def _img_saved(self):
        try:
            d = json.loads(self.v["image"].get() or "{}")
            return d if isinstance(d, dict) else {}
        except (ValueError, tk.TclError):
            return {}

    def _img_store(self, name, val):
        d = self._img_saved()
        d[name] = int(val)
        self.v["image"].set(json.dumps(d))

    def _apply_image(self):
        """Send the image settings the user has changed (nothing else is touched)."""
        saved = self._img_saved()
        if not saved:
            return
        ctrls = []
        wb_auto = next((n for n in WB_AUTO_NAMES if n in saved), None)
        if wb_auto:
            ctrls.append((wb_auto, saved[wb_auto]))
        for name, val in saved.items():
            if name in WB_AUTO_NAMES:
                continue
            if name == WB_TEMP and wb_auto and saved[wb_auto]:
                continue  # automatic white balance is on: the temperature is not used
            ctrls.append((name, val))
        if ctrls:
            self._send_hw(ctrls)

    def _close_image_dialog(self):
        w, self.img_win = self.img_win, None
        if w is not None:
            try:
                w.destroy()
            except tk.TclError:
                pass

    def open_image_dialog(self):
        if self.img_win is not None:
            self.img_win.lift()
            return
        dev = self.cam_path()
        ctrls = list_ctrls(dev)  # fresh: gives the camera's current values
        saved = self._img_saved()
        win = tk.Toplevel(self)
        win.title("Image adjustments")
        win.transient(self)
        win.resizable(False, False)
        win.protocol("WM_DELETE_WINDOW", self._close_image_dialog)
        self.img_win = win
        fr = ttk.Frame(win, padding=14)
        fr.pack(fill="both", expand=True)
        fr.columnconfigure(1, weight=1)
        rows = {}     # name -> (scale, value label, info)
        after_ids = {}
        busy = [False]

        def current(name):
            c = ctrls[name]
            return saved.get(name, c["value"])

        def send(name, val):
            self._img_store(name, val)
            saved[name] = int(val)
            self._send_hw([(name, int(val))])

        def make_slider(r, name, label):
            ttk.Label(fr, text=label).grid(row=r, column=0, sticky="w", pady=4)
            sc = ttk.Scale(fr, from_=0, to=1, orient="horizontal", length=260)
            sc.grid(row=r, column=1, sticky="ew", padx=10, pady=4)
            lv = ttk.Label(fr, text="n/a", width=7, anchor="e")
            lv.grid(row=r, column=2, pady=4)
            c = ctrls.get(name)
            if not c or c["type"] != "int":
                sc.state(["disabled"])
                rows[name] = (sc, lv, None)
                return
            sc.config(from_=c["min"], to=c["max"])
            busy[0] = True
            sc.set(current(name))
            busy[0] = False
            lv.config(text=str(int(current(name))))

            def changed(val, name=name, c=c, lv=lv):
                if busy[0]:
                    return
                raw = int(round(float(val) / c["step"])) * c["step"]
                raw = max(c["min"], min(c["max"], raw))
                lv.config(text=str(raw))
                if raw == saved.get(name, c["value"]) and name not in saved:
                    return
                if name in after_ids:
                    win.after_cancel(after_ids[name])
                after_ids[name] = win.after(80, lambda: send(name, raw))
            sc.config(command=changed)
            rows[name] = (sc, lv, c)

        r = 0
        for name, label in IMAGE_CTRLS:
            make_slider(r, name, label)
            r += 1
        # white balance: automatic switch + temperature
        wb_auto = next((n for n in WB_AUTO_NAMES if n in ctrls), None)
        auto_var = tk.BooleanVar(value=bool(current(wb_auto)) if wb_auto else False)
        chk = ttk.Checkbutton(fr, text="Automatic white balance", variable=auto_var)
        chk.grid(row=r, column=0, columnspan=3, sticky="w", pady=(10, 0))
        r += 1
        make_slider(r, WB_TEMP, "White balance")
        r += 1

        def sync_wb():
            sc, lv, c = rows[WB_TEMP]
            on = c is not None and not (wb_auto and auto_var.get())
            sc.state(["!disabled"] if on else ["disabled"])

        def on_auto():
            if wb_auto:
                self._img_store(wb_auto, int(auto_var.get()))
                saved[wb_auto] = int(auto_var.get())
                if auto_var.get():
                    self._send_hw([(wb_auto, 1)])
                else:
                    t = [(wb_auto, 0)]
                    if WB_TEMP in ctrls:
                        v = int(rows[WB_TEMP][0].get())
                        self._img_store(WB_TEMP, v)
                        saved[WB_TEMP] = v
                        t.append((WB_TEMP, v))
                    self._send_hw(t)
            sync_wb()
        chk.config(command=on_auto)
        if not wb_auto:
            chk.state(["disabled"])
        sync_wb()

        have = [n for n, *_ in IMAGE_CTRLS if n in ctrls] + ([WB_TEMP] if WB_TEMP in ctrls else []) + ([wb_auto] if wb_auto else [])
        note = ttk.Label(fr, foreground="#b45309" if not have else "gray", wraplength=380, justify="left",
                         text=("This camera does not offer any image controls, so they are disabled."
                               if not have else
                               "Greyed-out controls are not offered by this camera. Changes apply live, "
                               "also while recording, and are remembered."))
        note.grid(row=r, column=0, columnspan=3, sticky="w", pady=(10, 0))
        r += 1

        def reset_all():
            busy[0] = True
            out = []
            for name, (sc, lv, c) in rows.items():
                if c:
                    sc.set(c["default"])
                    lv.config(text=str(c["default"]))
                    out.append((name, c["default"]))
            if wb_auto:
                auto_var.set(bool(ctrls[wb_auto]["default"]))
                out.insert(0, (wb_auto, ctrls[wb_auto]["default"]))
            busy[0] = False
            saved.clear()
            self.v["image"].set("{}")
            sync_wb()
            if out:
                self._send_hw(out)
        bf = ttk.Frame(fr)
        bf.grid(row=r, column=0, columnspan=3, sticky="e", pady=(12, 0))
        ttk.Button(bf, text="Reset all", command=reset_all).pack(side="left", padx=(0, 8))
        ttk.Button(bf, text="Close", command=self._close_image_dialog).pack(side="left")
        if not have:
            for w in (chk,):
                w.state(["disabled"])

    _focus_busy = False

    def _af_on(self):
        try:
            return bool(self.v["autofocus"].get())
        except tk.TclError:
            return True

    def _apply_focus(self):
        """Send auto-focus on/off and, when it is off, the manual focus position."""
        self._focus_after = None
        ctrls = []
        if self.hw_af:
            ctrls.append((self.hw_af, int(self._af_on())))
        if self.hw_focus and not (self.hw_af and self._af_on()):
            try:
                ctrls.append(("focus_absolute", int(self.v["focus"].get())))
            except (tk.TclError, ValueError):
                pass
        if ctrls:
            self._send_hw(ctrls)

    def _on_autofocus(self):
        self._apply_focus()
        self._refresh_zoom_state()

    def _on_focus(self, value):
        if self._focus_busy or not self.hw_focus:
            return
        step = self.hw_focus[2]
        raw = max(self.hw_focus[0], min(self.hw_focus[1], int(round(float(value) / step)) * step))
        if raw == self.v["focus"].get():
            return
        self.v["focus"].set(raw)
        self.lbl_focus.config(text=str(raw))
        if self._focus_after:
            self.after_cancel(self._focus_after)
        self._focus_after = self.after(80, self._apply_focus)

    def _on_flip(self):
        self._apply_flip()
        if self._flip_filter() or self.preview_proc:
            self._schedule_preview_restart()
        self._refresh_zoom_state()

    HW_PAN_VAR = {"pan_x": "hw_pan", "pan_y": "hw_tilt"}
    HW_PAN_CTRL = {"pan_x": "pan_absolute", "pan_y": "tilt_absolute"}

    def _on_pan(self, key, value):
        if self._zoom_busy:
            return
        if self._hw_mode():
            rng = self.hw_pan.get(key)
            if not rng:
                return
            step = rng[2]
            raw = int(round(float(value) / step)) * step
            raw = max(rng[0], min(rng[1], raw))
            var = self.v[self.HW_PAN_VAR[key]]
            if raw == var.get():
                return
            var.set(raw)
            self._show_pan_labels()
            if self._hw_after:
                self.after_cancel(self._hw_after)
            self._hw_after = self.after(80, self._apply_hw_zoom)
            return
        x = round(float(value), 2)
        if abs(x) < 0.04:
            x = 0.0  # snap to the centre
        if x == round(float(self.v[key].get()), 2):
            return
        self.v[key].set(x)
        self._show_pan_labels()
        self._schedule_preview_restart()

    def _show_pan_labels(self):
        for key, _lb, _sc, lv in self.pan_widgets:
            if self._hw_mode():
                if self.hw_pan.get(key):
                    lv.config(text=str(self.v[self.HW_PAN_VAR[key]].get()))
                else:
                    lv.config(text="n/a")
                continue
            p = float(self.v[key].get())
            names = ("left", "right") if key == "pan_x" else ("top", "bottom")
            lv.config(text="centre" if abs(p) < 0.005 else f"{abs(p) * 100:.0f}% {names[0] if p < 0 else names[1]}")

    def _detect_zoom(self):
        dev = self.cam_path()
        scr = self.src_kind() != "camera"  # a screen has no camera controls
        self.hw_zoom = None if scr else detect_hw_zoom(dev)
        self.hw_pan = {k: (detect_hw_ctrl(dev, c) if self.hw_zoom else None)
                       for k, c in self.HW_PAN_CTRL.items()}
        self.hw_flip = {k: (False if scr else detect_hw_bool(dev, c)) for k, c in self.HW_FLIP_CTRL.items()}
        self.hw_af, self.hw_focus = (None, None) if scr else detect_hw_focus(dev)
        if self.img_win is not None:  # it belongs to the previous camera
            self._close_image_dialog()
        if self.hw_focus:
            lo, hi, _st, dflt = self.hw_focus
            try:
                cur = int(self.v["focus"].get())
            except (tk.TclError, ValueError):
                cur = lo - 1
            self.v["focus"].set(cur if lo <= cur <= hi else dflt)
            self._focus_busy = True
            try:
                self.focus_scale.config(from_=lo, to=hi)
                self.focus_scale.set(self.v["focus"].get())
            finally:
                self._focus_busy = False
        for k, rng in self.hw_pan.items():
            var = self.v[self.HW_PAN_VAR[k]]
            try:
                cur = int(var.get())
            except (tk.TclError, ValueError):
                cur = 0
            if rng:
                var.set(cur if rng[0] <= cur <= rng[1] else rng[3])
        modes = [ZOOM_DIGITAL] + ([ZOOM_CAMERA] if self.hw_zoom else [])
        self.cb_zoom_mode["values"] = modes
        want = self._zoom_pref if self._zoom_pref in modes else ZOOM_DIGITAL
        self.v["zoom_mode"].set(want)
        if self.hw_zoom:
            lo, hi, _step, dflt = self.hw_zoom
            try:
                cur = int(self.v["zoom_hw"].get())
            except (tk.TclError, ValueError):
                cur = lo - 1
            if not lo <= cur <= hi:
                self.v["zoom_hw"].set(dflt)
        self._sync_zoom_ui()

    def _sync_zoom_ui(self):
        """Point the slider at the active zoom type (camera control or digital)."""
        self._zoom_busy = True
        try:
            if self._hw_mode():
                lo, hi, _step, _dflt = self.hw_zoom
                self.zoom_scale.config(from_=lo, to=hi)
                self.zoom_scale.set(self.v["zoom_hw"].get())
            else:
                self.zoom_scale.config(from_=1.0, to=4.0)
                self.zoom_scale.set(self.v["zoom_digital"].get())
            for key, lb, sc, lv in self.pan_widgets:
                if self._hw_mode():
                    rng = self.hw_pan.get(key)
                    if rng:
                        sc.config(from_=rng[0], to=rng[1])
                        sc.set(self.v[self.HW_PAN_VAR[key]].get())
                    else:
                        sc.config(from_=-1.0, to=1.0)
                        sc.set(0.0)
                else:
                    sc.config(from_=-1.0, to=1.0)
                    sc.set(self.v[key].get())
        finally:
            self._zoom_busy = False
        self._show_zoom_label()
        self._show_pan_labels()
        self._refresh_zoom_state()

    def _show_zoom_label(self):
        if self._hw_mode():
            raw = int(self.v["zoom_hw"].get())
            lo = self.hw_zoom[0]
            self.lbl_zoom.config(text=f"{raw} (×{raw / lo:.1f})" if lo > 0 else str(raw))
        else:
            self.lbl_zoom.config(text=f"×{float(self.v['zoom_digital'].get()):.1f}")

    def _refresh_zoom_state(self):
        recording, testing = bool(self.proc), bool(self.test_proc)
        locked = testing or (recording and not self._hw_mode())
        self.zoom_scale.state(["disabled"] if locked else ["!disabled"])
        for key, _lb, sc, _lv in self.pan_widgets:
            if self._hw_mode():
                pan_locked = testing or not self.hw_pan.get(key)
            else:
                pan_locked = testing or recording or self.digital_zoom() <= 1.0
            sc.state(["disabled"] if pan_locked else ["!disabled"])
        if self._hw_mode() and not (self.hw_pan["pan_x"] or self.hw_pan["pan_y"]):
            self.lbl_pan_note.config(text="No pan/tilt controls on this camera (use Digital zoom to pan).")
        elif self._hw_mode() and not (self.hw_pan["pan_x"] and self.hw_pan["pan_y"]):
            self.lbl_pan_note.config(text="This camera offers only one of pan and tilt.")
        else:
            self.lbl_pan_note.config(text="")
        self.cb_zoom_mode.state(["disabled"] if (recording or testing) else ["!disabled"])
        for k, chk in (("flip_h", self.chk_flip_h), ("flip_v", self.chk_flip_v)):
            soft_locked = recording and not self.hw_flip[k]  # an ffmpeg flip is fixed while recording
            chk.state(["disabled"] if (testing or soft_locked) else ["!disabled"])
        self.chk_af.state(["!disabled"] if (self.hw_af and not testing) else ["disabled"])
        manual_ok = bool(self.hw_focus) and not testing and not (self.hw_af and self._af_on())
        self.focus_scale.state(["!disabled"] if manual_ok else ["disabled"])
        self.lbl_focus.config(text=str(self.v["focus"].get()) if self.hw_focus else "n/a")
        if not self.hw_af and not self.hw_focus:
            self.lbl_focus_note.config(text="This camera has no focus controls (fixed focus).")
        elif not self.hw_af:
            self.lbl_focus_note.config(text="No auto-focus switch; manual focus only.")
        elif not self.hw_focus:
            self.lbl_focus_note.config(text="No manual focus position on this camera.")
        else:
            self.lbl_focus_note.config(text="Untick auto-focus to focus by hand.")
        if self.hw_flip["flip_h"] and self.hw_flip["flip_v"]:
            self.lbl_flip_note.config(text="Flipped by the camera itself, live.")
        elif self.hw_flip["flip_h"] or self.hw_flip["flip_v"]:
            self.lbl_flip_note.config(text="One direction by the camera, the other by ffmpeg.")
        else:
            self.lbl_flip_note.config(text="Flipped by ffmpeg (fixed once recording starts).")
        if self._hw_mode():
            hint = ("Done by the camera, live. Pan/tilt only act when zoomed in. The preview uses "
                    "the recording resolution; cameras may zoom less at 4K ('Check zoom').")
        elif recording:
            hint = "Digital zoom is fixed while recording; it applies the next time you start."
        else:
            hint = ("Digital zoom is done by ffmpeg on the CPU and is fixed once recording "
                    "starts. Zoom in, then use the pan sliders to move to another part of "
                    "the picture. It is heavy at 4K, so check the speed with 'Test camera'."
                    + ("" if self.hw_zoom else " (This camera has no zoom control of its own.)"))
        self.lbl_zoom_hint.config(text=hint)
        can_check = self._hw_mode() and not (recording or testing or self.zcheck)
        self.btn_zcheck.state(["!disabled"] if can_check else ["disabled"])
        if self.src_kind() != "camera":
            self.lbl_pan_note.config(text="")
            self.lbl_focus_note.config(text="Not available for a screen.")
            self.lbl_zoom_hint.config(text=("Digital zoom crops the screen picture; use the pan "
                                            "sliders to choose the area. Fixed once recording starts."
                                            if not recording else
                                            "Digital zoom is fixed while recording."))
            self.btn_image.state(["disabled"])
        else:
            self.btn_image.state(["!disabled"])
        can_pick = (self.src_kind() == "wayland" and not (recording or testing or self._feed_job))
        self.btn_reselect.state(["!disabled"] if can_pick else ["disabled"])
        self._refresh_state()  # runs at the same moments (start/stop/test), so the audio
                               # controls lock and unlock together with the zoom

    def _on_zoom(self, value):
        if self._zoom_busy:
            return
        x = float(value)
        if self._hw_mode():
            raw = int(round(x))
            if raw == self.v["zoom_hw"].get():
                return
            self.v["zoom_hw"].set(raw)
            self._show_zoom_label()
            if self._hw_after:
                self.after_cancel(self._hw_after)
            self._hw_after = self.after(80, self._apply_hw_zoom)
        else:
            z = round(x, 1)
            if z == round(float(self.v["zoom_digital"].get()), 1):
                return
            self.v["zoom_digital"].set(z)
            self._show_zoom_label()
            self._refresh_zoom_state()
            self._schedule_preview_restart()

    def _on_zoom_mode(self):
        new = self.v["zoom_mode"].get()
        changed = new != self._zoom_pref
        self._zoom_pref = new
        if changed:
            # Switching type starts from "no zoom": the camera goes back to its widest view
            # (even when the new type is digital) and the digital zoom and pan are cleared.
            if self.hw_zoom:
                self._send_hw(self._hw_defaults())
            self.v["zoom_digital"].set(1.0)
            self.v["pan_x"].set(0.0)
            self.v["pan_y"].set(0.0)
        self._sync_zoom_ui()
        if not changed:
            self._apply_hw_zoom()
        self._schedule_preview_restart()

    def _zoom_reset(self):
        if self._hw_mode():
            self._send_hw(self._hw_defaults())  # widest view and centred pan/tilt
        else:
            self.v["zoom_digital"].set(1.0)
            self.v["pan_x"].set(0.0)
            self.v["pan_y"].set(0.0)
        self._sync_zoom_ui()
        self._schedule_preview_restart()

    def _schedule_preview_restart(self):
        """A running preview must restart to pick up a different digital zoom."""
        if self._restart_after:
            self.after_cancel(self._restart_after)
        self._restart_after = self.after(400, self._restart_preview)

    def _hw_defaults(self):
        """Put the camera values back to 'no zoom, centred'; returns what must be sent."""
        out = []
        if self.hw_zoom:
            self.v["zoom_hw"].set(self.hw_zoom[3])
            out.append(("zoom_absolute", self.hw_zoom[3]))
        for k, rng in self.hw_pan.items():
            if rng:
                self.v[self.HW_PAN_VAR[k]].set(rng[3])
                out.append((self.HW_PAN_CTRL[k], rng[3]))
        return out

    def _apply_hw_zoom(self):
        """Set the camera's own zoom (and pan/tilt) through V4L2; works while the camera is
        streaming. Anything v4l2-ctl complains about is shown in the log."""
        self._hw_after = None
        if not self._hw_mode():
            return
        try:
            val = int(self.v["zoom_hw"].get())
        except (tk.TclError, ValueError):
            return
        ctrls = [("zoom_absolute", val)]
        if val > self.hw_zoom[0]:  # pan and tilt do nothing at the widest view
            for k, rng in self.hw_pan.items():
                if rng:
                    try:
                        ctrls.append((self.HW_PAN_CTRL[k], int(self.v[self.HW_PAN_VAR[k]].get())))
                    except (tk.TclError, ValueError):
                        pass
        self._send_hw(ctrls)

    def _send_hw_zoom(self, val):
        self._send_hw([("zoom_absolute", val)])

    def _send_hw(self, ctrls):
        """Send camera controls one after the other (zoom first) in the background."""
        if self.src_kind() != "camera":
            return
        dev = self.cam_path()

        def run():
            for name, val in ctrls:
                try:
                    r = subprocess.run(["v4l2-ctl", "-d", dev, "-c", f"{name}={val}"],
                                       capture_output=True, text=True, timeout=5)
                    err = (r.stderr or "").strip()
                    if r.returncode != 0 or err:
                        self.lines.put(f"Camera {name}: v4l2-ctl said: {err or 'exit code %s' % r.returncode}")
                except Exception as e:
                    self.lines.put(f"Camera {name}: could not run v4l2-ctl ({e})")
        threading.Thread(target=run, daemon=True).start()

    def _prepare_camera(self):
        """Before the camera is opened. Many cameras forget their zoom whenever a stream
        starts, so _zoom_guard keeps re-applying it once the stream is running."""
        self._apply_hw_zoom()
        self._apply_flip()
        self._apply_focus()
        self._apply_image()

    ZOOM_RETRY_AT = (1.0, 3.0, 6.0)  # seconds after the camera is opened

    def _zoom_guard(self):
        """Some cameras reset their zoom when a stream starts. So the zoom is sent again a few
        times shortly after the camera is opened, spaced out. (Sending it continuously could keep
        restarting the camera's own zoom movement, so it is not done.)"""
        busy = bool(self.proc or self.preview_proc or self.test_proc)
        now = time.time()
        if not busy:
            self._busy_since = None
            self._zoom_sched = 0
        elif self._busy_since is None:
            self._busy_since = now
        if (busy and self._hw_mode() and self._zoom_sched < len(self.ZOOM_RETRY_AT)
                and now - self._busy_since >= self.ZOOM_RETRY_AT[self._zoom_sched]):
            self._zoom_sched += 1
            self._apply_hw_zoom()
            self._apply_flip()
            self._apply_focus()
            self._apply_image()
        self.after(200, self._zoom_guard)

    def check_zoom(self):
        """Find out whether the camera really applies hardware zoom at the selected resolution:
        take a picture at the widest zoom and one zoomed in, and compare them."""
        if (not self._hw_mode()) or self.proc or self.test_proc or self.zcheck:
            return
        self._stop_preview()
        lo, hi, _step, _dflt = self.hw_zoom
        try:
            cur = int(self.v["zoom_hw"].get())
        except (tk.TclError, ValueError):
            cur = lo
        target = cur if cur - lo >= (hi - lo) * 0.25 else lo + (hi - lo) // 2
        dev, res, fps = self.cam_path(), self.v["res"].get(), self.v["fps"].get()
        self.zcheck = {"done": False, "res": res}
        for b in (self.btn_start, self.btn_preview, self.btn_test):
            b.config(state="disabled")
        self._show_placeholder("Checking zoom…")
        self._set_result("info", f"Checking hardware zoom at {res} (about 15 seconds)…")
        self._refresh_zoom_state()
        threading.Thread(target=self._zoom_check_worker,
                         args=(self.zcheck, dev, res, fps, lo, target, cur), daemon=True).start()

    def _zoom_check_worker(self, job, dev, res, fps, lo, target, restore):
        level, msg = "error", "Zoom check failed."
        tmp = tempfile.mkdtemp(prefix="ffrec_zoom_")
        try:
            wide, near = os.path.join(tmp, "wide.png"), os.path.join(tmp, "zoomed.png")
            rc, err = grab_zoom_frame(dev, res, fps, wide, lo)
            if rc == 0:
                rc, err = grab_zoom_frame(dev, res, fps, near, target)
            if rc != 0 or not (os.path.exists(wide) and os.path.exists(near)):
                level, msg = "error", "✖ " + explain_error(err, False)
            else:
                sim = compare_frames(wide, near)
                if sim is None:
                    level, msg = "error", "✖ The two pictures could not be compared."
                elif sim >= 0.97:
                    level = "warn"
                    msg = (f"⚠ The camera ignored hardware zoom at {res}: the picture did not "
                           f"change (similarity {sim:.2f}). Many cameras disable zoom at 4K. Try "
                           "a lower resolution, or use Digital zoom. (If the camera was looking "
                           "at a plain wall, point it at something with detail and check again.)")
                else:
                    level = "ok"
                    msg = (f"✔ Hardware zoom works at {res}: the picture changes with the zoom "
                           f"(similarity {sim:.2f}).")
        except Exception as e:
            level, msg = "error", f"✖ Zoom check failed: {e}"
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
            try:  # put the camera back to the zoom the user had chosen
                subprocess.run(["v4l2-ctl", "-d", dev, "-c", f"zoom_absolute={restore}"],
                               capture_output=True, timeout=5)
            except Exception:
                pass
        job.update(level=level, msg=msg, done=True)

    # ----------------------------------------------- live preview and test
    def _show_placeholder(self, text):
        self._photo = None
        self.preview_label.config(image="", text=text)

    def _set_result(self, level, text):
        self.lbl_result.config(text=text,
                               foreground=STATUS_COLORS[bool(self.log_colors[3])][level])

    def _tick_preview(self):
        r = self.frame_reader
        if r:
            frame = r.take()
            if frame is not None:
                try:
                    photo = tk.PhotoImage(
                        data=b"P6 %d %d 255\n" % (r.w, r.h) + frame, format="PPM")
                    bw, bh = self._box_size
                    z, sub = rational_scale(min(bw / r.w, bh / r.h))
                    if z != 1:
                        photo = photo.zoom(z)
                    if sub != 1:
                        photo = photo.subsample(sub)
                    self._photo = photo
                    self.preview_label.config(image=self._photo, text="")
                except tk.TclError:
                    pass
        self.after(70, self._tick_preview)

    def _collect_stderr(self, proc, sink):
        """Collect ffmpeg's stderr lines into `sink` (last 400) in a background thread."""
        def run():
            fd = proc.stderr.fileno()
            buf = b""
            while True:
                chunk = os.read(fd, 4096)
                if not chunk:
                    break
                buf += chunk
                parts = re.split(rb"[\r\n]", buf)
                buf = parts.pop()
                for part in parts:
                    if part.strip():
                        sink.append(part.decode("utf-8", "replace"))
                del sink[:-400]
            if buf.strip():
                sink.append(buf.decode("utf-8", "replace"))
        t = threading.Thread(target=run, daemon=True)
        t.start()
        return t

    def toggle_preview(self):
        if self.preview_proc:
            self._stop_preview()
        else:
            self._start_preview()

    # ---- Wayland screen sharing: ask the portal, then feed the stream to ffmpeg
    def _with_feed(self, go):
        """Run go() now; on Wayland, first get the screen-sharing stream (it may need the user to
        answer a dialog, so this happens in a thread and go() runs when it is ready)."""
        if self.src_kind() != "wayland":
            go()
            return
        if self._feed_job:
            return
        self._stop_preview()
        self._feed_go = go
        self._feed_job = job = {"done": False}
        for b in (self.btn_start, self.btn_preview, self.btn_test):
            b.config(state="disabled")
        self.btn_reselect.state(["disabled"])
        self.lbl_status.config(text="Waiting for screen sharing permission…")
        self._show_placeholder("Choose what to share in the dialog…")
        threading.Thread(target=self._feed_worker, args=(job, self.v["portal_token"].get()),
                         daemon=True).start()

    def reselect_screen(self):
        """Forget the remembered Wayland sharing choice and show the system's picker again
        (the whole screen, one monitor, or a single window), by opening a preview."""
        if self.src_kind() != "wayland" or self.proc or self.test_proc or self._feed_job:
            return
        self._token_backup = self.v["portal_token"].get()
        self.v["portal_token"].set("")
        self._log("Choose what to share in the system dialog.")
        self._stop_preview()
        self._start_preview()

    def _feed_worker(self, job, token):
        try:
            if not shutil.which("gst-launch-1.0"):
                raise RuntimeError("GStreamer is missing. Install it with: sudo apt install "
                                   "gstreamer1.0-tools gstreamer1.0-pipewire python3-gi")
            insp = subprocess.run(["gst-inspect-1.0", "pipewiresrc"], capture_output=True,
                                  text=True, timeout=20)
            if insp.returncode != 0:
                raise RuntimeError("GStreamer's PipeWire plugin is missing. Install it with: "
                                   "sudo apt install gstreamer1.0-pipewire")
            portal = ScreenPortal()
            feed = portal.start(token)
            feed["portal"] = portal
            feed["keepalive"] = "keepalive-time" in insp.stdout
            if not feed["w"] or not feed["h"]:  # the portal did not say: use the desktop size
                feed["w"], feed["h"] = self.winfo_screenwidth(), self.winfo_screenheight()
            feed["w"] -= feed["w"] % 2
            feed["h"] -= feed["h"] % 2
            job["feed"] = feed
        except Exception as e:
            job["error"] = str(e)
        job["done"] = True

    def _feed_ready(self, job):
        self._feed_job = None
        go, self._feed_go = self._feed_go, None
        for b in (self.btn_start, self.btn_preview, self.btn_test):
            b.config(state="normal")
        backup, self._token_backup = self._token_backup, None
        self._refresh_zoom_state()
        if job.get("error"):
            if backup:  # cancelled: keep what was shared before
                self.v["portal_token"].set(backup)
            self._log("Screen capture: " + job["error"])
            self._set_result("error", "✖ " + job["error"])
            self.lbl_status.config(text="Idle")
            self._show_placeholder("Preview off")
            return
        feed = job["feed"]
        self.feed = feed
        self.last_screen = (feed["w"], feed["h"])
        self._keepalive = bool(feed.get("keepalive"))
        if feed.get("token"):
            self.v["portal_token"].set(feed["token"])
        self.lbl_status.config(text="Idle")
        self._log(f"Screen sharing granted: {feed['w']}x{feed['h']}")
        self._detect_modes()  # the real screen size is known now
        go()

    def _spawn(self, cmd, **kw):
        """Start ffmpeg. For a Wayland screen, also start the GStreamer process that feeds it."""
        feed, self.feed = self.feed, None
        if not feed:
            return subprocess.Popen(cmd, stdin=subprocess.DEVNULL, **kw)
        if self._feed_size:  # the size the command was built for (see _video_input)
            feed["w"], feed["h"] = self._feed_size
        g = subprocess.Popen(feeder_cmd(feed, self._feed_fps), stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                             pass_fds=(feed["fd"],))
        try:
            p = subprocess.Popen(cmd, stdin=g.stdout, **kw)
        except OSError:
            g.kill()
            feed["portal"].close()
            raise
        g.stdout.close()
        try:
            os.close(feed["fd"])  # the feeder has its own copy
        except OSError:
            pass
        p.feeder, p.portal = g, feed["portal"]
        threading.Thread(target=self._feeder_log, args=(g,), daemon=True).start()
        return p

    def _feeder_log(self, g):
        for raw in g.stderr:
            line = raw.decode("utf-8", "replace").strip()
            if line:
                self.lines.put("gst: " + line)

    def _release(self, p):
        """After ffmpeg has ended: stop the GStreamer feeder and close the sharing session."""
        if p is None:
            return
        g = getattr(p, "feeder", None)
        if g is not None and g.poll() is None:
            g.terminate()
            try:
                g.wait(timeout=2)
            except subprocess.TimeoutExpired:
                g.kill()
        portal = getattr(p, "portal", None)
        if portal is not None:
            threading.Thread(target=portal.close, daemon=True).start()
        p.feeder = p.portal = None

    def _start_preview(self):
        if self.proc or self.test_proc or self.preview_proc or self._feed_job:
            return
        if not shutil.which("ffmpeg"):
            messagebox.showerror("ffmpeg not found", "Install it with: sudo apt install ffmpeg")
            return
        self._with_feed(self._start_preview_go)

    def _start_preview_go(self):
        if self.proc or self.test_proc or self.preview_proc:
            return
        self._prepare_camera()
        cmd = self.build_preview_command()
        self._log("$ " + " ".join(shlex.quote(c) for c in cmd))
        try:
            p = self._spawn(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except OSError as e:
            messagebox.showerror("Failed to start ffmpeg", str(e))
            return
        pw, ph = self._preview_dims()
        self.preview_proc = p
        self.preview_err = []
        self.preview_err_thread = self._collect_stderr(p, self.preview_err)
        self.frame_reader = FrameReader(p.stdout, pw, ph)
        self.frame_reader.start()
        self.btn_preview.config(text="■ Stop preview")
        self._show_placeholder("Starting camera…")
        self._set_result("info", "")

    def _stop_preview(self):
        p, self.preview_proc = self.preview_proc, None
        if p and p.poll() is None:
            p.send_signal(signal.SIGINT)
            try:
                p.wait(timeout=3)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
        self._release(p)
        if p or self.frame_reader:
            self.frame_reader = None
            self._show_placeholder("Preview off")
        self.btn_preview.config(text="▶ Live preview")

    def _restart_preview(self):
        if self.preview_proc and not self.proc and not self.test_proc:
            self._stop_preview()
            self._start_preview()

    def test_camera(self):
        """Run the real recording pipeline for a few seconds and report what happened."""
        if self.proc or self.test_proc or self._feed_job:
            return
        if not shutil.which("ffmpeg"):
            messagebox.showerror("ffmpeg not found", "Install it with: sudo apt install ffmpeg")
            return
        vaapi = self.v["vaapi_device"].get()
        if self.v["hw"].get() and not os.path.exists(vaapi):
            self._set_result("error", f"✖ {vaapi} does not exist. Check `ls /dev/dri` or "
                                      "turn off hardware acceleration.")
            return
        self._stop_preview()
        self._with_feed(self._test_go)

    def _test_go(self):
        if self.proc or self.test_proc:
            return
        self._prepare_camera()
        cmd = self.build_command(None, preview=True, test=True)
        self._log("$ " + " ".join(shlex.quote(c) for c in cmd))
        try:
            p = self._spawn(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except OSError as e:
            messagebox.showerror("Failed to start ffmpeg", str(e))
            return
        pw, ph = self._preview_dims()
        self.test_proc = p
        self.test_err = []
        self.test_t0 = time.time()
        self.test_err_thread = self._collect_stderr(p, self.test_err)
        self.frame_reader = FrameReader(p.stdout, pw, ph)
        self.frame_reader.start()
        self.btn_test.config(state="disabled", text="Testing…")
        self.btn_preview.config(state="disabled")
        self.btn_start.config(state="disabled")
        self._show_placeholder("Starting camera…")
        self._set_result("info", "Testing camera…")
        self._refresh_zoom_state()

    def _test_finished(self, rc):
        self.test_err_thread.join(timeout=1)
        text = "\n".join(self.test_err)
        try:
            want = int(self.v["fps"].get())
        except ValueError:
            want = 30
        level, msg = analyze_test(rc, text, self.v["res"].get(), want,
                                  bool(self.v["audio"].get() or self.v["monitor"].get()),
                                  bool(self.v["hw"].get()),
                                  monitor=bool(self.v["monitor"].get()),
                                  mic=bool(self.v["audio"].get()))
        self._set_result(level, msg)
        self._log("Camera test: " + msg.replace("\n", " | "))
        if level == "error":
            for line in self.test_err[-6:]:
                self._log(line)
        self._release(self.test_proc)
        self.test_proc = None
        self.frame_reader = None  # the last picture stays on screen
        if self._photo is None:
            self._show_placeholder("No picture")
        self.btn_test.config(state="normal", text="✔ Test camera")
        self._refresh_zoom_state()
        self.btn_preview.config(state="normal")
        self.btn_start.config(state="normal")

    def _check_aux(self):
        """Called every 200 ms: notice when the preview or the test process has ended, and
        when a zoom check or a sync fix running in the background has finished."""
        self._tray_tick()
        j = self._feed_job
        if j and j.get("done"):
            self._feed_ready(j)
        z = self.zcheck
        if z and z.get("done"):
            self.zcheck = None
            self._set_result(z["level"], z["msg"])
            self._log("Zoom check: " + z["msg"])
            self._show_placeholder("Preview off")
            for b in (self.btn_start, self.btn_preview, self.btn_test):
                b.config(state="normal")
            self._refresh_zoom_state()
        f = self.fixing
        if f and f.get("done"):
            self.fixing = None
            self._log(f["msg"])
            self.btn_start.config(state="normal")
            self.lbl_status.config(text="Idle")
            self._set_open_enabled(True)
            if f["ok"]:
                self.lbl_saved.config(text="Saved: " + shorten(os.path.basename(f["path"]), 55)
                                      + f"  (sync {f['delta'] * 1000:+.0f} ms)")
        p = self.preview_proc
        if p and p.poll() is not None:  # preview died by itself, usually an error
            self.preview_err_thread.join(timeout=0.5)
            text = "\n".join(self.preview_err)
            for line in self.preview_err[-5:]:
                self._log(line)
            self._release(p)
            self.preview_proc = None
            self.frame_reader = None
            self.btn_preview.config(text="▶ Live preview")
            self._show_placeholder("Preview stopped")
            self._set_result("error", "✖ " + explain_error(text, False))
        t = self.test_proc
        if t:
            elapsed = time.time() - self.test_t0
            if t.poll() is None:
                if elapsed > TEST_SECONDS + 20:
                    t.kill()
                else:
                    self._set_result("info", f"Testing camera… {elapsed:.0f}s")
            else:
                self._test_finished(t.returncode)

    # ------------------------------------------------------------ command
    def _values(self):
        v = {}
        for k, var in self.v.items():
            try:
                v[k] = var.get()
            except tk.TclError:  # a spinbox left empty or non-numeric
                v[k] = DEFAULTS[k]
        return v

    def _primary_vf(self, v, kind):
        """Filters of the main picture: flip, digital zoom (crop + scale) or a plain scale."""
        # digital zoom: crop the centre, then scale back to the chosen size (none at 1.0x)
        wh = self.screen_out() if kind != "camera" else res_wh(v["res"])
        crop = self._crop_filter() if wh else ""
        # Crop the centre and scale back up to the chosen size on the CPU. (scale_vaapi would
        # do it on the GPU, but it needs video-processing support many drivers don't have.)
        flip = self._flip_filter()
        scale_only = ""
        src_wh = tuple(self._feed_size) if kind == "wayland" else tuple(self.screen_geom()[:2])
        if kind != "camera" and not crop and wh and tuple(wh) != src_wh:
            scale_only = f"scale={wh[0]}:{wh[1]}:flags=bilinear"  # a smaller (or even-sized) picture
        cfr = f"fps={v['fps']}" if (kind == "wayland" and not self._keepalive) else ""
        return ",".join(p for p in (cfr, flip, f"{crop},scale={wh[0]}:{wh[1]}:flags=bilinear" if crop else scale_only) if p)

    def _enc_opts(self, v):
        """Encoder options (after the frames have been uploaded for VAAPI)."""
        if v["hw"]:
            return (["-c:v", "h264_vaapi"] + (["-low_power", "1"] if v["lowpower"] else []) +
                    ["-qp", str(v["quality"])])
        return ["-c:v", "libx264", "-preset", "veryfast", "-crf", str(v["quality"])]

    def _compose_graph(self, pre0, cells, layout, W, H, fps, n, all_fps=False):
        """Filter chains [0:v]..[n-1:v] -> [m0]: every picture is scaled (keeping its shape) into
        its cell, then the cells are joined by the layout."""
        fc = []
        for i in range(n):
            parts = []
            if i > 0 or all_fps:
                parts.append(f"fps={fps}")
            if i == 0 and pre0:
                parts.append(pre0)
            cw, ch = cells[i]
            box = self.box_filter(i, cw, ch) if n > 1 else ""
            parts += [f"scale={cw}:{ch}:force_original_aspect_ratio=decrease", "format=yuv420p"]
            if box:
                parts.append(box)
            parts += [f"pad={cw}:{ch}:(ow-iw)/2:(oh-ih)/2:black", "setsar=1"]
            fc.append(f"[{i}:v]" + ",".join(parts) + f"[c{i}]")
        fc.append(layout_stack(layout, n, cells, W, H))
        return fc

    def _build_multi(self, v, out_path, preview, test):
        """Recording command with additional cameras and/or microphones."""
        kind = self.src_kind()
        cams = self.extra_cams()
        layout = v["layout"]
        separate = layout in SPLIT_LAYOUTS and bool(cams)
        tracks = layout == LAYOUT_TRACKS and bool(cams)
        try:
            fps = int(v["fps"])
        except (TypeError, ValueError):
            fps = 30
        cmd = ["ffmpeg", "-hide_banner"] + ([] if kind == "wayland" else ["-nostdin"])
        if v["hw"]:
            cmd += ["-vaapi_device", v["vaapi_device"]]
        delay = max(-5000, min(5000, int(v["audio_delay"]))) / 1000.0
        v_off = ["-itsoffset", f"{-delay:.3f}"] if delay < 0 else []
        a_off = ["-itsoffset", f"{delay:.3f}"] if delay > 0 else []
        g_mic = max(0, min(200, int(v["mic_gain"]))) / 100
        g_mon = max(0, min(200, int(v["mon_gain"]))) / 100
        asrc = []
        if v["audio"]:
            asrc.append((self.mic_source(), g_mic))
        if v["monitor"]:
            asrc.append((default_monitor(), g_mon))
        asrc += self.extra_mics()
        any_audio = bool(asrc)
        ts_opts = ["-ts", "mono2abs"] if (any_audio and v["auto_sync"]) else []

        # ---- video inputs: the main one, then the additional cameras
        if kind == "camera":
            cmd += (["-thread_queue_size", "1024"] + v_off + ["-f", "v4l2"] + ts_opts +
                    ["-input_format", "mjpeg", "-video_size", v["res"], "-framerate", str(v["fps"]),
                     "-i", self.cam_path()])
        else:
            cmd += self._video_input(v["fps"], v_off, want=self.screen_out())
        wh = self.screen_out() if kind != "camera" else res_wh(v["res"])
        W, H = wh or (1920, 1080)
        n = 1 + len(cams)
        cells = [(_even(W), _even(H))] * n if (separate or n == 1) else layout_cells(layout, W, H, n)
        for k, path in enumerate(cams, start=1):
            size, rate = pick_mode_for(self._modes_for(path), cells[k],
                                       exact_res=v["res"] if separate else None, fps=fps)
            cmd += (["-thread_queue_size", "1024"] + v_off + ["-f", "v4l2"] + ts_opts +
                    ["-input_format", "mjpeg", "-video_size", size, "-framerate", str(rate),
                     "-i", path])
        # ---- audio inputs
        base = n
        for src, _g in asrc:
            cmd += ["-thread_queue_size", "1024"] + a_off + ["-f", "pulse", "-i", src]

        # ---- filter graph
        zoom_vf = self._primary_vf(v, kind)
        fc = []
        if separate or n == 1:
            fc.append(f"[0:v]{zoom_vf or 'null'}[m0]")
        else:
            fc += self._compose_graph(zoom_vf, cells, layout, W, H, fps, n)
        if separate:
            for k in range(1, n):
                fc.append(f"[{k}:v]fps={fps},format=yuv420p[m{k}]")
        main = "m0"
        if preview:
            pw, ph = self._preview_dims()
            fc.append("[m0]split=2[r0][p0]")
            fc.append(f"[p0]fps={PREVIEW_FPS},scale={pw}:{ph},format=rgb24[vp]")
            main = "r0"
        encoded = {}
        for k in range(n if separate else 1):
            src_label = main if k == 0 else f"m{k}"
            if v["hw"]:
                fc.append(f"[{src_label}]format=nv12,hwupload[e{k}]")
                encoded[k] = f"e{k}"
            else:
                encoded[k] = src_label
        if any_audio:
            for j, (_src, g) in enumerate(asrc):
                chain = ([f"volume={g:.2f}"] if abs(g - 1) > 0.001 else []) + [
                    "aresample=async=1:first_pts=0"]
                fc.append(f"[{base + j}:a]{','.join(chain)}[a{j}]")
            tail = ",volumedetect" if test else ""
            if len(asrc) == 1:
                fc.append(f"[a0]anull{tail}[aout]")
            else:
                fc.append("".join(f"[a{j}]" for j in range(len(asrc))) +
                          f"amix=inputs={len(asrc)}:duration=longest:normalize=0,"
                          f"alimiter=limit=0.95:level=disabled{tail}[aout]")
        cmd += ["-filter_complex", ";".join(fc)]

        # ---- outputs
        enc = self._enc_opts(v)
        base_path, ext = os.path.splitext(out_path or "")
        self._out_extras = []
        if tracks:  # one file, one video track per camera
            o = []
            for k in range(n):
                o += ["-map", f"[{encoded[k]}]", f"-metadata:s:v:{k}", f"title=Camera {k + 1}"]
            if any_audio:
                o += ["-map", "[aout]", "-c:a", "aac", "-b:a", v["abitrate"]]
            else:
                o += ["-an"]
            o += enc
            o += ["-t", str(TEST_SECONDS), "-f", "null", "-"] if test else [out_path]
            cmd += o
        for k in range(0 if tracks else (n if separate else 1)):
            o = ["-map", f"[{encoded[k]}]"]
            if k == 0 and any_audio:
                o += ["-map", "[aout]", "-c:a", "aac", "-b:a", v["abitrate"]]
            else:
                o += ["-an"]
            o += enc
            if test:
                o += ["-t", str(TEST_SECONDS), "-f", "null", "-"]
            elif k == 0:
                o.append(out_path)
            else:
                extra = unique_path(f"{base_path}_cam{k + 1}{ext}")
                self._out_extras.append(extra)
                o.append(extra)
            cmd += o
        if preview:
            cmd += ["-map", "[vp]", "-an", "-pix_fmt", "rgb24"]
            if test:
                cmd += ["-t", str(TEST_SECONDS)]
            cmd += ["-f", "rawvideo", "pipe:1"]
        return cmd

    def build_command(self, out_path, preview=False, test=False):
        """Recording command. preview=True adds a second, tiny raw-video output on stdout for the
        live view; test=True runs TEST_SECONDS and discards the output (with a mic level check)."""
        v = self._values()
        self._out_extras = []
        if self.extra_cams() or self.extra_mics():
            return self._build_multi(v, out_path, preview, test)
        kind = self.src_kind()
        cmd = ["ffmpeg", "-hide_banner"] + ([] if kind == "wayland" else ["-nostdin"])
        if v["hw"]:
            cmd += ["-vaapi_device", v["vaapi_device"]]
        # manual audio/video offset: positive delays the audio, negative delays the video
        delay = max(-5000, min(5000, int(v["audio_delay"]))) / 1000.0
        v_off = ["-itsoffset", f"{-delay:.3f}"] if delay < 0 else []
        a_off = ["-itsoffset", f"{delay:.3f}"] if delay > 0 else []
        # absolute camera timestamps make the camera's start time comparable with the audio's
        mic, mon = bool(v["audio"]), bool(v["monitor"])  # independent: none, either, or both
        any_audio = mic or mon
        ts_opts = ["-ts", "mono2abs"] if (any_audio and v["auto_sync"]) else []
        if kind == "camera":
            cmd += (["-thread_queue_size", "1024"] + v_off + ["-f", "v4l2"] + ts_opts +
                    ["-input_format", "mjpeg", "-video_size", v["res"], "-framerate", str(v["fps"]),
                     "-i", self.cam_path()])
        else:  # the desktop: x11grab, or raw frames from the PipeWire feeder on stdin
            cmd += self._video_input(v["fps"], v_off, want=self.screen_out())
        mix = mic and mon
        if any_audio:
            if mic:
                cmd += (["-thread_queue_size", "1024"] + a_off +
                        ["-f", "pulse", "-i", self.mic_source()])
            if mon:  # the system sound: the monitor of the default output
                cmd += (["-thread_queue_size", "1024"] + a_off +
                        ["-f", "pulse", "-i", default_monitor()])
            g_mic = max(0, min(200, int(v["mic_gain"]))) / 100
            g_mon = max(0, min(200, int(v["mon_gain"]))) / 100
            tail = "aresample=async=1:first_pts=0"
            if not mix:
                g = g_mic if mic else g_mon
                chain = ([f"volume={g:.2f}"] if abs(g - 1) > 0.001 else []) + [tail]
                cmd += ["-af", ",".join(chain + (["volumedetect"] if test else []))]
            else:
                fc = (f"[1:a]volume={g_mic:.2f},{tail}[mic];"
                      f"[2:a]volume={g_mon:.2f},{tail}[sys];"
                      "[mic][sys]amix=inputs=2:duration=longest:normalize=0,"
                      "alimiter=limit=0.95:level=disabled"
                      + (",volumedetect" if test else "") + "[aout]")
                cmd += ["-filter_complex", fc, "-map", "0:v:0", "-map", "[aout]"]
        zoom_vf = self._primary_vf(v, kind)
        if v["hw"]:
            chain = [c for c in (zoom_vf, "format=nv12", "hwupload") if c]
            cmd += ["-vf", ",".join(chain), "-c:v", "h264_vaapi"]
            if v["lowpower"]:
                cmd += ["-low_power", "1"]
            cmd += ["-qp", str(v["quality"])]
        else:
            if zoom_vf:
                cmd += ["-vf", zoom_vf]
            cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", str(v["quality"])]
        if any_audio:
            cmd += ["-c:a", "aac", "-b:a", v["abitrate"]]
        else:
            cmd += ["-an"]
        if test:
            cmd += ["-t", str(TEST_SECONDS), "-f", "null", "-"]
        else:
            cmd.append(out_path)
        if preview:
            pw, ph = self._preview_dims()
            pz = self._view_filter()
            vf = f"fps={PREVIEW_FPS}," + (pz + "," if pz else "") + f"scale={pw}:{ph}"
            if mix:
                cmd += ["-map", "0:v:0"]
            cmd += ["-an", "-vf", vf, "-pix_fmt", "rgb24"]
            if test:
                cmd += ["-t", str(TEST_SECONDS)]
            cmd += ["-f", "rawvideo", "pipe:1"]
        return cmd

    def _video_input(self, fps, v_off=(), want=None):
        """ffmpeg input arguments for a screen source. `want` is the size of the final picture:
        without digital zoom the Wayland feeder already scales to it, so that only small
        frames travel through the pipe (a 4K desktop would otherwise move ~370 MB/s)."""
        cw, ch, x, y = self.screen_geom()
        if self.src_kind() == "wayland":
            if want and self.digital_zoom() <= 1.0:
                cw, ch = want
            # GStreamer pads every row of an I420 frame to a multiple of 4 bytes, and the chroma
            # rows are half as wide: only a width divisible by 8 gives frames without padding.
            # (Any other width reaches ffmpeg skewed, as diagonal stripes.)
            cw, ch = max(8, cw - cw % 8), max(2, ch - ch % 2)
            self._feed_size = (cw, ch)
        base = ["-thread_queue_size", "16"] + list(v_off)  # frames are big: keep the queue short
        if self.src_kind() == "x11":
            display = os.environ.get("DISPLAY") or ":0"
            return base + ["-f", "x11grab", "-framerate", str(fps), "-video_size", f"{cw}x{ch}",
                           "-draw_mouse", "1", "-i", f"{display}+{x},{y}"]
        self._feed_fps = int(fps)
        # The feeder delivers exactly `fps` frames per second (even for a still desktop), so the
        # frame count gives the timestamps. Only without that guarantee are arrival times used.
        wall = [] if self._keepalive else ["-use_wallclock_as_timestamps", "1"]
        return base + wall + ["-f", "rawvideo", "-pixel_format", "yuv420p",
                              "-video_size", f"{cw}x{ch}", "-framerate", str(fps), "-i", "pipe:0"]

    def _build_preview_multi(self, cams):
        """Live preview of several cameras joined as they will be recorded (small cheap modes)."""
        v = self._values()
        layout = v["layout"]
        kind = self.src_kind()
        pw, ph = self._preview_dims()
        n = 1 + len(cams)
        cells = layout_cells(layout, pw, ph, n)
        cmd = (["ffmpeg", "-hide_banner"] + ([] if kind == "wayland" else ["-nostdin"]) +
               ["-loglevel", "warning", "-fflags", "nobuffer"])
        if kind == "camera":
            try:
                fps = int(v["fps"])
            except (TypeError, ValueError):
                fps = 30
            mode_res, mode_fps = pick_preview_mode(self.modes, v["res"], fps)
            if self._hw_mode():
                mode_res, mode_fps = v["res"], fps
            cmd += ["-f", "v4l2", "-input_format", "mjpeg", "-video_size", mode_res,
                    "-framerate", str(mode_fps), "-i", self.cam_path()]
        else:
            cmd += self._video_input(PREVIEW_FPS, want=self._preview_dims())
        for k, path in enumerate(cams, start=1):
            size, rate = pick_mode_for(self._modes_for(path), cells[k], fps=PREVIEW_FPS)
            cmd += ["-f", "v4l2", "-input_format", "mjpeg", "-video_size", size,
                    "-framerate", str(rate), "-i", path]
        fc = self._compose_graph(self._view_filter(), cells, layout, pw, ph, PREVIEW_FPS, n,
                                 all_fps=True)
        fc.append(f"[m0]scale={pw}:{ph},format=rgb24[vp]")
        return cmd + ["-filter_complex", ";".join(fc), "-map", "[vp]", "-f", "rawvideo", "pipe:1"]

    def build_preview_command(self):
        """Standalone live preview: a cheap camera mode with the same aspect ratio."""
        cams = self.extra_cams()
        if cams and self.v["layout"].get() not in SPLIT_LAYOUTS:
            return self._build_preview_multi(cams)
        if self.src_kind() != "camera":
            pw, ph = self._preview_dims()
            pz = self._view_filter()
            vf = f"fps={PREVIEW_FPS}," + (pz + "," if pz else "") + f"scale={pw}:{ph}"
            return (["ffmpeg", "-hide_banner"] + ([] if self.src_kind() == "wayland" else ["-nostdin"])
                    + ["-loglevel", "warning", "-fflags", "nobuffer"]
                    + self._video_input(PREVIEW_FPS, want=self._preview_dims())
                    + ["-vf", vf, "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"])
        try:
            fps = int(self.v["fps"].get())
        except ValueError:
            fps = 30
        res = self.v["res"].get()
        mode_res, mode_fps = pick_preview_mode(self.modes, res, fps)
        if self._hw_mode():
            # The camera's own zoom is not the same amount in every camera mode (many cameras
            # limit or change it at higher resolutions). So with camera zoom the preview opens
            # the exact mode that will be recorded, and shows the zoom you will really get.
            mode_res, mode_fps = res, fps
        pw, ph = preview_size(res, self._box())
        pz = self._view_filter()
        vf = f"fps={PREVIEW_FPS}," + (pz + "," if pz else "") + f"scale={pw}:{ph}"
        return ["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "warning",
                "-fflags", "nobuffer", "-f", "v4l2", "-input_format", "mjpeg",
                "-video_size", mode_res, "-framerate", str(mode_fps),
                "-i", self.cam_path(),
                "-vf", vf, "-pix_fmt", "rgb24",
                "-f", "rawvideo", "pipe:1"]

    # ---------------------------------------------------------- recording
    def start(self):
        if self.proc or self.test_proc or self.zcheck or self.fixing or self._feed_job:
            return
        if not shutil.which("ffmpeg"):
            messagebox.showerror("ffmpeg not found", "Install it with: sudo apt install ffmpeg")
            return
        folder = os.path.expanduser(self.v["folder"].get())
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError as e:
            messagebox.showerror("Folder error", str(e))
            return
        if self.v["hw"].get() and not os.path.exists(self.v["vaapi_device"].get()):
            messagebox.showerror("VAAPI device missing",
                                 f"{self.v['vaapi_device'].get()} does not exist.\n"
                                 "Check `ls /dev/dri` or turn off hardware acceleration.")
            return

        self._extras_changed()  # (this also switches to mkv for separate video tracks)
        name = render_name(self.v["template"].get(), self.v["res"].get(),
                           self.v["fps"].get())
        self.out_path = unique_path(os.path.join(
            folder, f"{name}.{self.v['container'].get()}"))
        self._stop_preview()  # release the camera before recording
        self._with_feed(self._start_go)

    # ---- system tray while recording the desktop
    def _tray_start(self):
        """Start the tray icon; the window is hidden as soon as the icon is confirmed to be there."""
        self._tray_stop()
        icon_dir = os.path.join(tempfile.gettempdir(), f"ffrec-tray-{os.getuid()}")
        try:
            write_tray_icon(icon_dir)
            p = subprocess.Popen([sys.executable, "-c", TRAY_CODE, icon_dir, "ffrec-rec"],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE)
        except OSError as e:
            self._log(f"System tray: could not start ({e}). The window stays open.")
            return
        self.tray, self.tray_ready, self._tray_t0 = p, False, time.time()
        threading.Thread(target=self._tray_reader, args=(p,), daemon=True).start()

    def _tray_reader(self, p):
        for raw in p.stdout:
            self.tray_events.put(raw.decode("utf-8", "replace").strip())

    def _tray_tick(self):
        """Called every 200 ms: handle what the tray helper said, and watch that it is alive."""
        p = self.tray
        try:
            while True:
                ev = self.tray_events.get_nowait()
                if p is None:
                    continue
                if ev == "READY":
                    self.tray_ready = True
                    if self.proc and not self.tray_hidden:
                        self.withdraw()
                        self.tray_hidden = True
                        self._log("Recording in the background: use the tray icon to stop.")
                elif ev.startswith("FAIL"):
                    self._log("System tray: " + ev[5:] + " The window stays open.")
                    self._tray_stop()
                    p = None
                elif ev == "stop":
                    self.stop()
                elif ev == "show":
                    self._tray_show_window()
        except queue.Empty:
            pass
        p = self.tray
        if not p:
            return
        if p.poll() is not None:  # the helper died: never leave the user without a Stop button
            err = [l for l in (p.stderr.read() or b"").decode("utf-8", "replace").strip().splitlines()
                   if l.strip() and "WARNING" not in l]
            self._log("System tray stopped" + (": " + err[-1] if err else "") + ". Window restored.")
            self._tray_stop()
        elif not self.tray_ready and time.time() - self._tray_t0 > 8:
            self._log("System tray did not start in time. The window stays open.")
            self._tray_stop()
        elif self.tray_ready and time.time() - self._tray_label_t >= 1.0:
            self._tray_label_t = time.time()
            try:
                p.stdin.write(("label " + self.lbl_status.cget("text").replace("\n", " ") + "\n").encode())
                p.stdin.flush()
            except (OSError, ValueError):
                pass

    def _tray_show_window(self):
        self.deiconify()
        self.lift()
        try:
            self.focus_force()
        except tk.TclError:
            pass

    def _tray_stop(self):
        """Remove the tray icon and bring the window back."""
        p, self.tray = self.tray, None
        self.tray_ready = False
        if p is not None:
            try:
                p.stdin.close()
            except (OSError, ValueError):
                pass
            try:
                p.wait(timeout=2)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
        if self.tray_hidden:
            self.tray_hidden = False
            self._tray_show_window()

    def _start_go(self):
        if self.proc or self.test_proc:
            return
        want_preview = bool(self.v["rec_preview"].get())
        cmd = self.build_command(self.out_path, preview=want_preview)
        self._save_config()
        self._prepare_camera()
        self._drain_lines()
        self.clear_log()  # every recording starts with a fresh log
        self._starts, self._cur_in = {}, None
        self._noise_seen = self._noise_noted = False
        self._log("$ " + " ".join(shlex.quote(c) for c in cmd))

        try:
            self.proc = self._spawn(
                cmd, stderr=subprocess.PIPE,
                stdout=subprocess.PIPE if want_preview else subprocess.DEVNULL)
        except OSError as e:
            messagebox.showerror("Failed to start ffmpeg", str(e))
            return
        if want_preview:
            pw, ph = self._preview_dims()
            self.frame_reader = FrameReader(self.proc.stdout, pw, ph)
            self.frame_reader.start()
            self._show_placeholder("Starting camera…")

        self.rec_screen = self.src_kind() != "camera"
        self.share_lost = None
        self._prog = (None, time.time())
        if self.v["tray_hide"].get() and self.rec_screen:
            self._tray_start()
        self.stopping = False
        self.lbl_saved.config(text="")
        self.start_time = time.time()
        threading.Thread(target=self._reader, args=(self.proc,), daemon=True).start()
        self.btn_start.config(state="disabled")
        self.btn_stop.config(state="normal")
        self._set_open_enabled(False)
        self.btn_preview.config(state="disabled")
        self.btn_test.config(state="disabled")
        for w in self.locked_widgets:
            w.state(["disabled"])
        self.btn_rescan.state(["disabled"])
        self._refresh_state()
        self._refresh_zoom_state()

    def _reader(self, proc):
        fd = proc.stderr.fileno()
        buf = b""
        while True:
            chunk = os.read(fd, 4096)
            if not chunk:
                break
            buf += chunk
            parts = re.split(rb"[\r\n]", buf)
            buf = parts.pop()
            for p in parts:
                if p.strip():
                    self.lines.put(p.decode("utf-8", "replace"))
        if buf.strip():
            self.lines.put(buf.decode("utf-8", "replace"))

    def stop(self):
        """Keep recording for the configured extra seconds, then stop gracefully."""
        if self.proc and self.proc.poll() is None and not self.stopping:
            self.stopping = True
            self.btn_stop.config(state="disabled")
            try:
                delay = max(0, min(60, int(self.v["stop_delay"].get())))
            except (tk.TclError, ValueError):
                delay = DEFAULTS["stop_delay"]
            self._countdown(delay)

    def _countdown(self, n):
        if not self.proc or self.proc.poll() is not None:
            return
        if n > 0:
            self.lbl_status.config(text=f"● REC  stopping in {n}s…")
            self.after(1000, lambda: self._countdown(n - 1))
            return
        # SIGINT makes ffmpeg flush and finalize the file (same as pressing q)
        self.lbl_status.config(text="Finalizing file…")
        self.proc.send_signal(signal.SIGINT)
        self.after(20000, self._force_kill)

    def open_video(self):
        if self.last_saved and os.path.exists(self.last_saved):
            subprocess.Popen(["xdg-open", self.last_saved], env=host_env(),
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def open_folder(self):
        """Open the folder of the last recording, with the file selected when the file
        manager supports it (GNOME Files, Nemo, Dolphin...); otherwise just open the folder."""
        if not self.last_saved or not os.path.exists(self.last_saved):
            return
        if shutil.which("gdbus"):
            try:
                uri = Path(self.last_saved).as_uri()
                r = subprocess.run(
                    ["gdbus", "call", "--session", "--dest", "org.freedesktop.FileManager1",
                     "--object-path", "/org/freedesktop/FileManager1",
                     "--method", "org.freedesktop.FileManager1.ShowItems", f"['{uri}']", ""],
                    capture_output=True, timeout=5, env=host_env())
                if r.returncode == 0:
                    return
            except Exception:
                pass
        subprocess.Popen(["xdg-open", os.path.dirname(self.last_saved)], env=host_env(),
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def _open_menu(self):
        b = self.btn_open_more
        try:
            self.open_menu.tk_popup(b.winfo_rootx(), b.winfo_rooty() + b.winfo_height())
        finally:
            self.open_menu.grab_release()

    def _set_open_enabled(self, on):
        state = "normal" if on else "disabled"
        self.btn_open.config(state=state)
        self.btn_open_more.config(state=state)


    def _force_kill(self):
        if self.proc and self.proc.poll() is None:
            self._log("ffmpeg did not exit in time, terminating.")
            self.proc.terminate()

    def _poll(self):
        last_stat = None
        try:
            while True:
                line = self.lines.get_nowait()
                if "time=" in line and "speed=" in line:
                    last_stat = line
                elif self._is_noise(line):
                    continue
                else:
                    self._track_start(line)
                    self._log(line)
        except queue.Empty:
            pass
        self._check_aux()

        if self.proc:
            if last_stat and not self.stopping:
                m_t = re.search(r"time=(\S+)", last_stat)
                m_s = re.search(r"speed=\s*(\S+)", last_stat)
                m_d = re.search(r"drop=\s*(\d+)", last_stat)
                m_f = re.search(r"fps=\s*([\d.]+)", last_stat)
                if m_t and m_t.group(1) != self._prog[0]:
                    self._prog = (m_t.group(1), time.time())
                txt = (f"● REC  {m_t.group(1) if m_t else ''}  "
                       f"{m_f.group(1) if m_f else '?'} fps  "
                       f"speed {m_s.group(1) if m_s else '?'}")
                if m_d and m_d.group(1) != "0":
                    txt += f"  dropped {m_d.group(1)}"
                self.lbl_status.config(text=txt)
            rc = self.proc.poll()
            if rc is not None:
                self._finished(rc)
            else:
                self._watch_share()
        self.after(200, self._poll)

    SHARE_STALL_SECONDS = 12

    def _watch_share(self):
        """While a desktop recording runs, notice when the screen sharing has ended."""
        if not self.rec_screen or self.stopping or self.share_lost:
            return
        p = self.proc
        portal = getattr(p, "portal", None)
        feeder = getattr(p, "feeder", None)
        if portal is not None and getattr(portal, "revoked", False):
            self._share_lost("the screen sharing was ended from the desktop")
        elif feeder is not None and feeder.poll() is not None:
            self._share_lost("the screen capture process ended")
        elif ((self.src_kind() == "x11" or self._keepalive)
              and time.time() - self._prog[1] > self.SHARE_STALL_SECONDS):
            self._share_lost(f"no new picture arrived for {self.SHARE_STALL_SECONDS} seconds")

    def _share_lost(self, why):
        """The desktop is no longer being captured: finish like a manual Stop (without the extra
        seconds, nothing more can arrive) so that the file is closed properly."""
        if self.share_lost or self.stopping:
            return
        self.share_lost = why
        self.stopping = True
        self.btn_stop.config(state="disabled")
        self._log(f"Desktop sharing stopped: {why}. Finishing the recording like a manual Stop.")
        feeder = getattr(self.proc, "feeder", None)
        if feeder is not None and feeder.poll() is None:
            feeder.terminate()  # closes ffmpeg's input so that it can finish
        self._countdown(0)

    def _share_alert(self, ok, rc):
        """Tell the user that the desktop recording ended by itself."""
        why = self.share_lost or f"ffmpeg ended by itself (exit code {rc})"
        if ok and (self.share_lost or rc == 0):
            tail = f"The video up to that moment was saved:\n{self.out_path}"
        elif ok:
            tail = ("The file may be incomplete or unplayable:\n" + str(self.out_path))
        else:
            tail = "No video file could be saved."
        msg = f"The desktop recording has stopped: {why}.\n\n{tail}"
        self._log("⚠ " + msg.replace("\n\n", " ").replace("\n", " "))
        self.lbl_status.config(text="Desktop recording stopped")
        if shutil.which("notify-send"):
            try:
                subprocess.Popen(["notify-send", "-u", "critical", "ffrec",
                                  "Desktop recording has stopped"], env=host_env(),
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                pass
        self.share_lost = None
        self.bell()
        self._tray_show_window()
        messagebox.showwarning("Desktop recording stopped", msg, parent=self)

    def _finished(self, rc):
        self._tray_stop()  # remove the tray icon, show the window again
        lost = self.rec_screen and (bool(self.share_lost) or not self.stopping)
        elapsed = time.time() - self.start_time
        ok = os.path.exists(self.out_path or "") and os.path.getsize(self.out_path) > 0
        if ok:
            self.last_saved = self.out_path
            self._set_open_enabled(True)
            self.lbl_status.config(text="Idle")
            self.lbl_saved.config(text="Saved: " + shorten(os.path.basename(self.out_path)))
            self._log(f"Finished ({elapsed:.0f}s). Saved to {self.out_path}")
            for extra in self._out_extras:
                if os.path.exists(extra):
                    self._log(f"Also saved: {extra}")
        else:
            self.lbl_status.config(text="Failed — see log")
            self._log(f"ffmpeg exited with code {rc}; no output file was written.")
        self._release(self.proc)
        self.proc = None
        self.frame_reader = None
        self._show_placeholder("Preview off")
        self.btn_preview.config(state="normal")
        self.btn_test.config(state="normal")
        self.btn_start.config(state="normal")
        self.btn_stop.config(state="disabled")
        self.cb_device.state(["!disabled"])
        self.btn_rescan.state(["!disabled"])
        self._refresh_zoom_state()
        self.cb_res.state(["!disabled", "readonly"])
        self.cb_fps.state(["!disabled", "readonly"])
        self._refresh_state()
        if ok:
            self._maybe_fix_sync()
        self.rec_screen = False
        if lost:  # the desktop sharing ended by itself
            self.after(150, lambda: self._share_alert(ok, rc))
        else:
            self.share_lost = None

    def _maybe_fix_sync(self):
        """Compare when ffmpeg got the first picture and the first sound. This is logged, and
        corrected afterwards (without re-encoding) when the auto-correct switch is on."""
        if not ((self.v["audio"].get() or self.v["monitor"].get()) and self.v["auto_sync"].get()):
            return
        v0, a0 = self._starts.get(0), self._starts.get(1)
        if v0 is None or a0 is None:
            self._log("Sync check: ffmpeg did not report the start time of the inputs.")
            return
        delta = a0 - v0
        if abs(delta) > 10:
            self._log("Sync check skipped: the camera and audio clocks cannot be compared here.")
            return
        self._log(f"Sync check: the audio started {delta * 1000:+.0f} ms after the video.")
        if abs(delta) < 0.02:
            return
        self.fixing = {"done": False, "path": self.out_path, "delta": delta}
        self.btn_start.config(state="disabled")
        self._set_open_enabled(False)
        self.lbl_status.config(text="Fixing audio/video sync…")
        threading.Thread(target=self._fix_worker, args=(self.fixing,), daemon=True).start()

    def _fix_worker(self, job):
        ok, msg = fix_sync(job["path"], job["delta"])
        job.update(ok=ok, msg=msg, done=True)

    def _on_close(self):
        if self.proc and self.proc.poll() is None:
            if not messagebox.askyesno("Recording in progress",
                                       "Stop the recording and quit?"):
                return
            self.proc.send_signal(signal.SIGINT)
            try:
                self.proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                self.proc.terminate()
        self._stop_preview()
        if self.test_proc and self.test_proc.poll() is None:
            self.test_proc.kill()
        self._release(self.test_proc)
        self._release(self.proc)
        self._tray_stop()
        self._save_config()
        self.destroy()


if __name__ == "__main__":
    App().mainloop()
