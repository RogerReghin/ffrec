#!/usr/bin/env python3
"""ffrec - small Tkinter GUI for recording a V4L2 webcam + PulseAudio with ffmpeg.

Requirements (Ubuntu / Zorin), when run as a plain script:
    sudo apt install ffmpeg v4l-utils python3-tk
Optional: python3-gi gir1.2-ayatanaappindicator3-0.1 gstreamer1.0-tools gstreamer1.0-pipewire
(Wayland screen capture and the system-tray stop button). The AppImage has all of this inside.
"""

APP_VERSION = "v1.63.0"

import glob
import json
import math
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

CONFIG_FILE = os.path.expanduser("~/.config/ffrec.json")   # the single settings file of v31 and older
PRESETS_FILE = os.path.expanduser("~/.config/ffrec/presets.json")
DEFAULT_PRESET = "Default"


OLD_PROFILES_FILE = os.path.expanduser("~/.config/ffrec/profiles.json")  # v32 - v34 called them profiles


def _read_presets(path, key):
    try:
        with open(path) as f:
            data = json.load(f)
        presets = data[key]
        if isinstance(presets, dict) and presets and all(isinstance(x, dict) for x in presets.values()):
            return {"current": str(data.get("current", "")), "presets": dict(presets)}
    except Exception:
        pass
    return None


def load_store():
    """{'current': name, 'presets': {name: settings dict}}. There is always at least one preset.
    The first time, the presets of v32-v34 (called profiles) or the older single settings file
    become the presets."""
    store = _read_presets(PRESETS_FILE, "presets") or _read_presets(OLD_PROFILES_FILE, "profiles")
    if store is None:
        old = {}
        try:
            with open(CONFIG_FILE) as f:
                old = json.load(f)
        except Exception:
            pass
        store = {"current": DEFAULT_PRESET,
                 "presets": {DEFAULT_PRESET: old if isinstance(old, dict) else {}}}
    if store["current"] not in store["presets"]:
        store["current"] = sorted_presets(store)[0]
    return store


def save_store(store):
    os.makedirs(os.path.dirname(PRESETS_FILE), exist_ok=True)
    tmp = PRESETS_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(store, f, indent=2)
    os.replace(tmp, PRESETS_FILE)


def sorted_presets(store):
    return sorted(store["presets"], key=lambda n: (n.casefold(), n))


def unique_preset_name(store, base):
    """base, or base followed by 2, 3, ... when that name is taken (compared without case)."""
    taken = {n.casefold() for n in store["presets"]}
    base = base[:PRESET_NAME_MAX - 6]
    if base.casefold() not in taken:
        return base
    k = 2
    while f"{base} {k}".casefold() in taken:
        k += 1
    return f"{base} {k}"

# Used when the camera modes can't be detected
DEFAULT_MODES = {
    "3840x2160": [30, 15],
    "2560x1440": [30, 15],
    "1920x1080": [60, 30, 15],
    "1280x720": [60, 30, 15],
    "640x480": [30, 15],
}
AUDIO_BITRATES = ["64k", "96k", "128k", "192k", "256k", "320k"]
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
    "codec": "H.264",          # H.264, H.265 (HEVC), AV1 or VP9
    "hwapi": "VAAPI",          # the hardware encoder family used when hw is on
    "rc": "Quality (CRF / QP)",  # quality (CRF/QP), VBR or CBR
    "preset": "veryfast",      # software encoders: speed against file size
    "vkbps": 8000,             # bitrate of the file for the bitrate modes
    "acodec": "AAC",
    "two_pass": False,         # re-encode the file with two passes after recording (bitrate modes)
    "one_encode": False,       # the file and the live outputs share one encode (tee muxer)
    "hls_on": False, "hls_dir": "", "hls_time": 2,
    "dash_on": False, "dash_dir": "",
    "whip_on": False, "whip_url": "", "whip_token": "",
    "vcam_on": False, "vcam_dev": "",
    "serve_on": False, "serve_port": 8080,
    "capture": "Encode while recording",   # see CAPTURE_MODES
    "vfx": "{}",               # JSON: picture effects per camera {"0": [...], "1": [...]}
    "afx_mic": "[]",           # JSON: sound effects of every microphone
    "afx_master": "[]",        # JSON: sound effects of everything that is recorded
    "fx_bypass": False,        # compare: switch all picture effects off for a moment
    "afx_bypass": False,
    "duck_on": False,          # lower the system sound while a microphone is speaking
    "duck_amt": 5,
    "audio": True,
    "abitrate": "192k",
    "asource": "default",
    "folder": "",
    "template": "rec_{res}_{fps}fps_{timestamp}",
    "container": "mp4",
    "stop_delay": 5,
    "rec_preview": True,
    "preview_all": False,      # separate files / tracks: show every camera in the preview
    "stream_on": False,        # also stream live while recording
    "stream_url": "",          # rtmp://, rtmps://, srt:// or rtsp:// address
    "stream_key": "",          # stream key, added to the end of the address
    "stream_kbps": 4500,
    "stream_res": "Same as recording",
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
    "mic_delay": 0,     # ms: delay of microphone 1
    "audio_delay": 0,   # ms: positive delays the audio, negative delays the video
    "auto_sync": False, # measure the audio/video offset and fix it after recording
    "layout": "Side by side",  # how several cameras share the picture (or separate files)
    "box_s1": "Solid", "box_s2": "Solid", "box_s3": "Solid", "box_s4": "Solid",
    "box_c1": "#ffffff", "box_c2": "#ffffff", "box_c3": "#ffffff", "box_c4": "#ffffff",
    "pos1": "full", "pos2": "br", "pos3": "bl", "pos4": "tr",   # picture-in-picture places
    "shape1": "Rectangle", "shape2": "Rectangle", "shape3": "Rectangle", "shape4": "Rectangle",
    "round1": 18.0, "round2": 18.0, "round3": 18.0, "round4": 18.0,  # rounded rectangle: corner radius, % of the short side
    "bsize1": "Auto", "bsize2": "Auto", "bsize3": "Auto", "bsize4": "Auto",  # border thickness, px
    "mx1": 0, "mx2": 0, "mx3": 0, "mx4": 0,  # inset moved inside its place, % of its room there
    "my1": 0, "my2": 0, "my3": 0, "my4": 0,
    "aud1": "Mix of all sources", "aud2": "None", "aud3": "None", "aud4": "None",  # sound per camera
    "vdelay1": 0, "vdelay2": 0, "vdelay3": 0, "vdelay4": 0,  # ms a video source is held back
    "box_touched": "",  # boxes (1-4) whose style or colour the user chose by hand
    "pip_grid": "3x3",  # the places grid: 2x2, 3x3, 4x4 or 5x5
    "bg_image": "",     # background layout: the picture behind the cameras ('' = black)
    "bg_arr": "Camera 1 big, others on the right (1x3)",
    "bg_size": "1920x1080",  # background layout: the size of the recorded video
    "bg_margin": 4,     # % of the width: space between the table and the edge of the picture
    "bg_gap": 1,        # % of the width: space between the cells of the table
    "camcfg": "{}",     # JSON: zoom, pan, flip, focus, image settings of cameras 2-4
    "xcams": "[]",      # JSON: the additional cameras [{"on": bool, "dev": label}]
    "xmics": "[]",      # JSON: the additional microphones [{"on": bool, "src": label, "gain": %}]
}

LAYOUT_SIDE, LAYOUT_STACK, LAYOUT_GRID, LAYOUT_PIP, LAYOUT_SEP, LAYOUT_TRACKS = (
    "Side by side", "Stacked", "Grid", "Picture-in-picture", "Separate files",
    "Separate video tracks (mkv)")
LAYOUT_BG = "Background image"
LAYOUTS = [LAYOUT_SIDE, LAYOUT_STACK, LAYOUT_GRID, LAYOUT_PIP, LAYOUT_BG, LAYOUT_SEP, LAYOUT_TRACKS]
# the five tables of the background layout: camera 1 big, the others in three small cells
BG_ARRANGEMENTS = ("Camera 1 in the centre (1x1)", "Camera 1 big, others on the right (1x3)",
                   "Camera 1 big, others on the left (1x3)", "Camera 1 big, others on top (3x1)",
                   "Camera 1 big, others at the bottom (3x1)")
BG_SIZES = ("3840x2160", "3440x1440", "2560x1600", "2560x1440", "2560x1080", "2048x1536",
            "2048x1152", "1920x1200", "1920x1080", "1680x1050", "1600x1200", "1600x900",
            "1440x900", "1400x1050", "1366x768", "1360x768", "1280x1024", "1280x800",
            "1280x720", "1152x864", "1024x768", "1024x600", "960x540", "854x480", "800x600",
            "800x480", "720x576", "640x480")  # 4K down to VGA, every common screen size between
BG_SIZES = tuple(sorted(BG_SIZES, key=lambda z: -int(z.split("x")[0]) * int(z.split("x")[1])))
BG_KEYS = ("bg_image", "bg_arr", "bg_margin", "bg_gap", "bg_size")


def pick_bg_size(iw, ih):
    """The smallest listed size that holds a picture of iw x ih (the next larger one); the biggest
    one when the picture is larger than all of them."""
    best = None
    for sz in BG_SIZES:
        w, h = (int(x) for x in sz.split("x"))
        if w >= iw and h >= ih and (best is None or w * h < best[0]):
            best = (w * h, sz)
    return best[1] if best else BG_SIZES[0]


def image_size(path):
    """(width, height) of a picture file, or None."""
    try:
        if shutil.which("ffprobe"):
            r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                                "stream=width,height", "-of", "csv=p=0:s=x", path],
                               capture_output=True, text=True, timeout=10)
            w, h = (int(x) for x in r.stdout.strip().split("x")[:2])
            return w, h
    except Exception:
        pass
    try:
        from PIL import Image
        with Image.open(path) as im:
            return im.size
    except Exception:
        return None
SPLIT_LAYOUTS = (LAYOUT_SEP, LAYOUT_TRACKS)  # the cameras are not joined into one picture
BOX_KEYS = ("box_c1", "box_c2", "box_c3", "box_c4")
STOP_EXTRA_MAX = 60   # most seconds added after Stop because the encoder is behind
STREAM_RES = ("Same as recording", "1080p", "720p", "480p")
STREAM_HEIGHT = {"1080p": 1080, "720p": 720, "480p": 480}
STREAM_SCHEMES = ("rtmp://", "rtmps://", "srt://", "rtsp://")

# ---------------------------------------------------------------- encoders and outputs
VIDEO_CODECS = ("H.264", "H.265 (HEVC)", "AV1", "VP9")
HW_APIS = ("VAAPI", "NVENC")
RATE_MODES = ("Quality (CRF / QP)", "Bitrate (VBR)", "Bitrate (CBR)")
ENC_PRESETS = ("ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow")
AUDIO_CODECS = ("AAC", "Opus", "FLAC", "MP3")
PRESET_NAME_MAX = 255
CONTAINERS = ["mp4", "mkv", "webm"]
CAPTURE_MODES = ["Encode while recording", "Raw to disk, no encoding", "Record raw, encode afterwards"]
SW_ENCODERS = {"H.264": ("libx264",), "H.265 (HEVC)": ("libx265",),
               "AV1": ("libsvtav1", "libaom-av1"), "VP9": ("libvpx-vp9",)}
VAAPI_ENCODERS = {"H.264": "h264_vaapi", "H.265 (HEVC)": "hevc_vaapi", "AV1": "av1_vaapi",
                  "VP9": "vp9_vaapi"}
NVENC_ENCODERS = {"H.264": "h264_nvenc", "H.265 (HEVC)": "hevc_nvenc", "AV1": "av1_nvenc"}
VAAPI_PROFILES = {"H.264": "VAProfileH264", "H.265 (HEVC)": "VAProfileHEVCMain",
                  "AV1": "VAProfileAV1Profile0", "VP9": "VAProfileVP9Profile0"}
AUDIO_ENCODERS = {"AAC": ("aac", "-b:a"), "Opus": ("libopus", "-b:a"), "FLAC": ("flac", None),
                  "MP3": ("libmp3lame", "-b:a")}
# quality number (the x264 CRF scale) -> the scale of each encoder, so that one number looks alike
QUALITY_OFFSET = {"libx264": 0, "libx265": 5, "libsvtav1": 10, "libaom-av1": 10, "libvpx-vp9": 12}
OUT_KINDS = ("stream", "hls", "dash")   # outputs that can share the recording's single encode

_CAPS = {}


def _ffmpeg_list(kind):
    """Names printed by `ffmpeg -encoders` / `-muxers` (cached)."""
    if kind in _CAPS:
        return _CAPS[kind]
    names = set()
    try:
        out = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-" + kind], capture_output=True, text=True,
                             timeout=15).stdout
        for line in out.splitlines():
            parts = line.split()
            if len(parts) >= 2 and re.fullmatch(r"[A-Z.]{5,6}|[DE.]{2,3}", parts[0]):
                names.update(parts[1].split(","))
    except Exception:
        pass
    _CAPS[kind] = names
    return names


def have_encoder(name):
    return name in _ffmpeg_list("encoders")


def have_muxer(name):
    return name in _ffmpeg_list("muxers")


def vaapi_codecs(device="/dev/dri/renderD128"):
    """Codecs the GPU can encode with VAAPI (from vainfo); H.264 only when vainfo is missing."""
    key = "vaapi:" + device
    if key in _CAPS:
        return _CAPS[key]
    found = set()
    if shutil.which("vainfo"):
        try:
            out = subprocess.run(["vainfo", "--display", "drm", "--device", device],
                                 capture_output=True, text=True, timeout=10).stdout
            for codec, prof in VAAPI_PROFILES.items():
                if re.search(re.escape(prof) + r"\w*\s*:\s*VAEntrypointEncSlice", out):
                    found.add(codec)
        except Exception:
            pass
    if not found:
        found = {"H.264"}
    _CAPS[key] = found
    return found


def nvenc_codecs():
    if "nvenc" in _CAPS:
        return _CAPS["nvenc"]
    ok = os.path.exists("/dev/nvidiactl")
    found = {c for c, n in NVENC_ENCODERS.items() if ok and have_encoder(n)}
    _CAPS["nvenc"] = found
    return found


def effective_engine(v):
    """'sw', 'vaapi' or 'nvenc': what really encodes (the chosen hardware falls back to software
    when it cannot do the chosen codec)."""
    if not v.get("hw"):
        return "sw"
    codec = v.get("codec", "H.264")
    api = v.get("hwapi", "VAAPI")
    if api == "NVENC":
        return "nvenc" if codec in nvenc_codecs() else "sw"
    return "vaapi" if codec in vaapi_codecs(v.get("vaapi_device", "/dev/dri/renderD128")) else "sw"


def sw_encoder(codec):
    for n in SW_ENCODERS[codec]:
        if have_encoder(n) or not _ffmpeg_list("encoders"):
            return n
    return SW_ENCODERS[codec][0]


def video_encoder_args(v, mode="rec", codec=None, engine=None):
    """ffmpeg options of the video encoder. mode: 'rec' (the file: the chosen rate control),
    'live' (own encode of a stream: constant bitrate, key frame every 2 s) or 'tee' (one encode for
    the file and the live outputs: the chosen rate control, capped by the stream bitrate)."""
    codec = codec or v.get("codec", "H.264")
    eng = engine or v.get("engine") or effective_engine(dict(v, codec=codec))
    try:
        fps = max(1, int(float(v.get("fps", 30))))
    except (TypeError, ValueError):
        fps = 30
    try:
        q = int(v.get("quality", 22))
    except (TypeError, ValueError):
        q = 22
    try:
        kb = int(v.get("vkbps", 8000))
    except (TypeError, ValueError):
        kb = 8000
    rc = v.get("rc", RATE_MODES[0])
    preset = v.get("preset", "veryfast")
    if preset not in ENC_PRESETS:
        preset = "veryfast"
    live_kb = 4500
    try:
        live_kb = max(500, min(50000, int(v.get("stream_kbps", 4500))))
    except (TypeError, ValueError):
        pass
    if mode == "live":
        rc, kb = RATE_MODES[2], live_kb
    elif mode == "tee":
        if rc == RATE_MODES[0]:  # the quality of the file, but never above the stream's bitrate
            kb = live_kb
        else:
            kb = min(kb, live_kb) if v.get("tee_cap", True) else kb
    kb = max(100, min(200000, kb))
    gop = fps * 2
    live = mode in ("live", "tee")
    a = []
    if eng == "vaapi":
        a += ["-c:v", VAAPI_ENCODERS[codec]]
        if v.get("lowpower") and codec in ("H.264", "H.265 (HEVC)"):
            a += ["-low_power", "1"]
        if rc == RATE_MODES[0] and mode != "tee":
            a += ["-qp", str(q)]
        elif rc == RATE_MODES[2] or mode == "live":
            a += ["-rc_mode", "CBR", "-b:v", f"{kb}k", "-maxrate", f"{kb}k"]
        else:
            a += ["-rc_mode", "VBR", "-b:v", f"{kb}k", "-maxrate", f"{int(kb * 1.5)}k"]
        if live:
            a += ["-g", str(gop)]
        return a
    if eng == "nvenc":
        a += ["-c:v", NVENC_ENCODERS[codec], "-preset", "p%d" % (1 + min(6, ENC_PRESETS.index(preset)))]
        if rc == RATE_MODES[0] and mode != "tee":
            a += ["-rc", "vbr", "-cq", str(q), "-b:v", "0"]
        elif rc == RATE_MODES[2] or mode == "live":
            a += ["-rc", "cbr", "-b:v", f"{kb}k", "-maxrate", f"{kb}k", "-bufsize", f"{2 * kb}k"]
        else:
            a += ["-rc", "vbr", "-b:v", f"{kb}k", "-maxrate", f"{int(kb * 1.5)}k",
                  "-bufsize", f"{2 * kb}k"]
        if live:
            a += ["-g", str(gop)]
        return a + ["-pix_fmt", "yuv420p"]
    enc = sw_encoder(codec)
    a += ["-c:v", enc, "-pix_fmt", "yuv420p"]
    quality = rc == RATE_MODES[0] and mode != "tee"
    if enc in ("libx264", "libx265"):
        a += ["-preset", preset]
    elif enc == "libsvtav1":
        a += ["-preset", str({"ultrafast": 12, "superfast": 11, "veryfast": 10, "faster": 9,
                              "fast": 8, "medium": 6, "slow": 4}[preset])]
    elif enc == "libaom-av1":
        a += ["-cpu-used", str({"ultrafast": 8, "superfast": 8, "veryfast": 7, "faster": 6,
                                "fast": 5, "medium": 4, "slow": 2}[preset]), "-row-mt", "1"]
    elif enc == "libvpx-vp9":
        cpu = {"ultrafast": 8, "superfast": 8, "veryfast": 7, "faster": 6, "fast": 5, "medium": 4,
               "slow": 2}[preset]
        a += ["-deadline", "realtime", "-cpu-used", str(min(cpu, 8)), "-row-mt", "1"]
    if quality:
        qq = max(0, min(63, q + QUALITY_OFFSET.get(enc, 0)))
        a += ["-crf", str(qq)]
        if enc in ("libvpx-vp9", "libaom-av1"):
            a += ["-b:v", "0"]
    elif (rc == RATE_MODES[2] or mode == "live") and enc == "libsvtav1":
        a += ["-b:v", f"{kb}k", "-svtav1-params", "rc=2"]
    elif rc == RATE_MODES[2] or mode == "live":
        a += ["-b:v", f"{kb}k", "-minrate", f"{kb}k", "-maxrate", f"{kb}k", "-bufsize", f"{2 * kb}k"]
        if enc == "libx264":
            a += ["-x264-params", "nal-hrd=cbr:force-cfr=1"]
        elif enc == "libx265":
            a += ["-x265-params", "strict-cbr=1"]
    else:
        a += ["-b:v", f"{kb}k", "-maxrate", f"{int(kb * 1.5)}k", "-bufsize", f"{2 * kb}k"]
    if live:
        a += ["-g", str(gop), "-keyint_min", str(gop)]
        if enc == "libx264":
            a += ["-sc_threshold", "0"]
    return a


def audio_encoder_args(v):
    if v.get("raw"):
        return ["-c:a", "pcm_s16le"]
    name, br = AUDIO_ENCODERS.get(v.get("acodec", "AAC"), AUDIO_ENCODERS["AAC"])
    a = ["-c:a", name]
    if br:
        a += [br, str(v.get("abitrate", "192k"))]
    return a


def container_fix(v):
    """(container, codec-or-None, audio codec, notes): the chosen settings made to fit together
    (webm only holds VP9/AV1 with Opus; an mp4 holds everything else)."""
    cont, codec, ac = v.get("container", "mp4"), v.get("codec", "H.264"), v.get("acodec", "AAC")
    notes = []
    if cont == "webm":
        if codec not in ("VP9", "AV1"):
            cont = "mkv"
            notes.append("webm only holds VP9 or AV1: saved as mkv")
        elif ac != "Opus":
            ac = "Opus"
            notes.append("webm needs Opus sound")
    return cont, codec, ac, notes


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
            info = subprocess.run(["v4l2-ctl", "-d", node, "--info"], capture_output=True, text=True,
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
            r = subprocess.run(["pactl", *args], capture_output=True, text=True, timeout=5)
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


def silence_level(path, seconds=900):
    """Loudest sample (dB) in the first `seconds` of the sound of a file; None if there is no sound
    track or it cannot be read. About -91 dB or lower means silence."""
    try:
        q = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-nostats", "-t", str(seconds), "-i", path, "-vn",
                            "-af", "volumedetect", "-f", "null", "-"], capture_output=True,
                           text=True, timeout=300).stderr
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = re.search(r"max_volume:\s*(-?[\d.]+|-inf) dB", q)
    if not m:
        return None
    return -999.0 if m.group(1) == "-inf" else float(m.group(1))


def post_encode(job, raw, final, v):
    """Convert a raw recording into the final file with the chosen encoders; the raw file goes
    away when that worked. `job` gets pct while running and ok/msg/done at the end."""
    try:
        dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                                    "csv=p=0", raw], capture_output=True, text=True, timeout=60).stdout.strip() or 0)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        dur = 0
    eng = v.get("engine", "sw")
    pre, vf = [], []
    if eng == "vaapi":
        pre = ["-vaapi_device", str(v.get("vaapi_device", "/dev/dri/renderD128"))]
        vf = ["-vf", "format=nv12,hwupload"]
    cmd = (["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-progress", "pipe:1"] + pre +
           ["-i", raw, "-map", "0"] + vf + video_encoder_args(v, "rec") +
           (["-tag:v", "hvc1"] if v.get("codec") == "H.265 (HEVC)" and v.get("container") == "mp4" else []) +
           audio_encoder_args(v) + [final])
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        for line in p.stdout:
            if line.startswith("out_time_ms=") and dur > 0:
                try:
                    job["pct"] = min(99, int(int(line.split("=")[1]) / 10000 / dur))
                except ValueError:
                    pass
        err = p.stderr.read()
        p.wait()
        if p.returncode or not os.path.exists(final):
            job["ok"], job["msg"] = False, ("Encoding after recording failed (the raw file was kept: %s): %s" %
                                           (raw, (err.strip().splitlines() or ["?"])[-1]))
        else:
            os.remove(raw)
            job["ok"], job["msg"] = True, f"Encoded after recording: {final}"
    except OSError as e:
        job["ok"], job["msg"] = False, f"Encoding after recording failed: {e}"
    job["done"] = True


def two_pass_encode(path, v):
    """Re-encode a finished recording with two passes at the chosen bitrate (software encoders).
    Returns (ok, message, new path)."""
    base, ext = os.path.splitext(path)
    out = unique_path(f"{base}_2pass{ext}")
    cv = dict(v, rc=RATE_MODES[1], engine="sw", hw=False)
    enc = video_encoder_args(cv, "rec", engine="sw")
    logbase = base + ".2pass"
    try:
        r1 = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-i", path, "-an"]
                            + enc + ["-pass", "1", "-passlogfile", logbase, "-f", "null", os.devnull],
                            capture_output=True, text=True, timeout=7200)
        if r1.returncode:
            return False, "two-pass, first pass failed: " + (r1.stderr.strip().splitlines() or [""])[-1], ""
        r2 = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-i", path, "-map", "0"]
                            + enc + ["-pass", "2", "-passlogfile", logbase, "-c:a", "copy", out],
                            capture_output=True, text=True, timeout=7200)
        if r2.returncode:
            return False, "two-pass, second pass failed: " + (r2.stderr.strip().splitlines() or [""])[-1], ""
        return True, f"Two-pass file saved: {out}", out
    except Exception as e:
        return False, f"two-pass failed: {e}", ""
    finally:
        for f in glob.glob(logbase + "*"):
            try:
                os.remove(f)
            except OSError:
                pass


class LiveServer:
    """A small web server for the HLS and DASH folders (so players and browsers can open them):
    http://localhost:PORT/hls/index.m3u8 and http://localhost:PORT/dash/manifest.mpd."""

    def __init__(self, port, folders):
        import http.server
        self.folders = {k: v for k, v in folders.items() if v}
        outer = self

        class H(http.server.SimpleHTTPRequestHandler):
            def translate_path(self, path):
                path = path.split("?", 1)[0].split("#", 1)[0]
                parts = [x for x in path.split("/") if x and x != ".."]
                if parts and parts[0] in outer.folders:
                    return os.path.join(outer.folders[parts[0]], *parts[1:])
                return os.devnull

            def end_headers(self):
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Cache-Control", "no-cache")
                super().end_headers()

            def log_message(self, *a):
                pass

        self.httpd = http.server.ThreadingHTTPServer(("0.0.0.0", int(port)), H)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def stop(self):
        try:
            self.httpd.shutdown()
            self.httpd.server_close()
        except Exception:
            pass


# ---------------------------------------------------------------- effects (picture and sound)
# A catalogue of ffmpeg filters, each with the few controls that matter. A stack is a list of
# {"f": id, "on": bool, "p": {param: value}} kept as JSON in the settings.
_FX_SEQ = [0]


def _n(x, d=3):
    return (f"{float(x):.{d}f}".rstrip("0").rstrip(".")) or "0"


def _fx_label(tag):
    _FX_SEQ[0] += 1
    return f"fx{_FX_SEQ[0]}{tag}"


def _fpath(path):
    """A file name inside a filter option."""
    out = str(path).replace("\\", "\\\\")
    for ch in ":',[];":
        out = out.replace(ch, "\\" + ch)
    return out


def _font_file():
    if "font" in _CAPS:
        return _CAPS["font"]
    found = ""
    try:
        r = subprocess.run(["fc-match", "-f", "%{file}", "sans:bold"], capture_output=True, text=True,
                           timeout=5)
        if r.returncode == 0 and os.path.exists(r.stdout.strip()):
            found = r.stdout.strip()
    except Exception:
        pass
    if not found:
        for cand in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                     "/usr/share/fonts/truetype/ubuntu/Ubuntu-B.ttf"):
            if os.path.exists(cand):
                found = cand
                break
    _CAPS["font"] = found
    return found


def _text_file(text):
    """drawtext reads its text from a file: nothing to escape."""
    import hashlib
    d = os.path.join(tempfile.gettempdir(), f"ffrec-text-{os.getuid()}")
    os.makedirs(d, exist_ok=True)
    f = os.path.join(d, hashlib.sha1(text.encode("utf-8")).hexdigest()[:16] + ".txt")
    if not os.path.exists(f):
        with open(f, "w", encoding="utf-8") as fh:
            fh.write(text)
    return f


def _hex(c, default="ffffff"):
    c = str(c or "")
    return c[1:7] if re.fullmatch(r"#[0-9a-fA-F]{6}", c) else default


TEXT_POS = {"Top left": ("20", "20"), "Top centre": ("(w-text_w)/2", "20"),
            "Top right": ("w-text_w-20", "20"), "Centre": ("(w-text_w)/2", "(h-text_h)/2"),
            "Bottom left": ("20", "h-text_h-20"), "Bottom centre": ("(w-text_w)/2", "h-text_h-20"),
            "Bottom right": ("w-text_w-20", "h-text_h-20"),
            "Lower third": ("w*0.06", "h*0.78")}
CORNERS = {"Top left": ("20", "20"), "Top right": ("W-w-20", "20"), "Bottom left": ("20", "H-h-20"),
           "Bottom right": ("W-w-20", "H-h-20"), "Centre": ("(W-w)/2", "(H-h)/2")}


def _drawtext(text, pos, size, colour, box, boxcol, c):
    x, y = TEXT_POS.get(pos, TEXT_POS["Bottom left"])
    o = [f"textfile={_fpath(_text_file(text))}", "expansion=normal", f"x={x}", f"y={y}",
         f"fontsize=h*{_n(size / 100.0, 4)}", f"fontcolor=0x{_hex(colour)}"]
    ff = _font_file()
    if ff:
        o.insert(0, f"fontfile={_fpath(ff)}")
    if box:
        o += ["box=1", f"boxcolor=0x{_hex(boxcol, '000000')}@0.55", "boxborderw=h*0.012"]
    return "drawtext=" + ":".join(o)


def _vfx_text(p, c):
    t = str(p.get("text", "")).strip()
    return _drawtext(t, p["pos"], p["size"], p["colour"], p["box"], p["boxcolour"], c) if t else ""


def _vfx_clock(p, c):
    fmt = {"Time (24 h)": r"%H\:%M\:%S", "Date and time": r"%Y-%m-%d  %H\:%M\:%S",
           "Date": "%Y-%m-%d", "Time (hh:mm)": r"%H\:%M"}[p["format"]]
    return _drawtext("%{localtime:" + fmt + "}", p["pos"], p["size"], p["colour"], p["box"], "#000000", c)


def _vfx_logo(p, c):
    f = str(p.get("file", "")).strip()
    if not f or not os.path.exists(f):
        return ""
    a, lg, lg2, a2 = _fx_label("a"), _fx_label("l"), _fx_label("m"), _fx_label("b")
    x, y = CORNERS[p["pos"]]
    return (f"null[{a}];movie={_fpath(f)},format=rgba,colorchannelmixer=aa={_n(p['opacity'] / 100.0)}[{lg}];"
            f"[{lg}][{a}]scale2ref=w=main_w*{_n(p['size'] / 100.0, 4)}:h=ow/a[{lg2}][{a2}];"
            f"[{a2}][{lg2}]overlay=x={x.replace('W', 'main_w').replace('H', 'main_h')}:"
            f"y={y.replace('W', 'main_w').replace('H', 'main_h')}:format=auto")


def _vfx_key(p, c):
    col = {"Green": "0x00ff00", "Blue": "0x0000ff", "Custom": "0x" + _hex(p["custom"], "00ff00")}[p["key"]]
    a, bg, bg2, a2, k = (_fx_label(t) for t in "abcdk")
    if p["bg"] == "Picture" and p.get("file") and os.path.exists(str(p["file"])):
        src = (f"movie={_fpath(p['file'])},loop=loop=-1:size=1,setpts=N/{max(1, int(c.get('fps', 30)))}/TB,"
               "format=yuv420p")
    else:
        src = f"color=c=0x{_hex(p['colour'], '000000')}:s=64x64:r={max(1, int(c.get('fps', 30)))},format=yuv420p"
    return (f"null[{a}];{src}[{bg}];[{bg}][{a}]scale2ref[{bg2}][{a2}];"
            f"[{a2}]chromakey={col}:{_n(p['similarity'])}:{_n(p['blend'])}[{k}];"
            f"[{bg2}][{k}]overlay=shortest=1:format=auto")


def _vfx_zoom(p, c):
    fps = max(1, int(c.get("fps", 30)))
    dur = max(2.0, float(p["seconds"]))
    mz = max(1.01, float(p["max"]))
    return (f"zoompan=z='1+({_n(mz - 1)})*(0.5-0.5*cos(2*PI*on/({fps}*{_n(dur)})))':d=1:"
            f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={int(c.get('w', 1920))}x{int(c.get('h', 1080))}:fps={fps}")


def _vfx_look(p, c):
    return {"Black and white": "hue=s=0", "Negative": "negate",
            "Sepia": "colorchannelmixer=.393:.769:.189:0:.349:.686:.168:0:.272:.534:.131",
            "Faded film": "curves=preset=vintage"}[p["look"]]


def _vfx_balance(p, c):
    w, t = p["warmth"], p["tint"]
    return ("colorbalance=" + ":".join([f"rs={_n(w * .3)}", f"bs={_n(-w * .3)}", f"rm={_n(w * .3)}",
                                         f"bm={_n(-w * .3)}", f"rh={_n(w * .2)}", f"bh={_n(-w * .2)}",
                                         f"gs={_n(-t * .3)}", f"gm={_n(-t * .3)}", f"gh={_n(-t * .2)}"]))


def _N(key, label, lo, hi, default, step=0.01):
    return ("num", key, label, lo, hi, default, step)


def _C(key, label, choices, default):
    return ("choice", key, label, list(choices), default)


VFX = {
    "eq": {"label": "Brightness / contrast / saturation", "group": "Colour", "params": [
        _N("brightness", "Brightness", -1.0, 1.0, 0.0), _N("contrast", "Contrast", 0.0, 2.0, 1.0),
        _N("saturation", "Saturation", 0.0, 3.0, 1.0), _N("gamma", "Gamma", 0.1, 3.0, 1.0)],
        "build": lambda p, c: (f"eq=brightness={_n(p['brightness'])}:contrast={_n(p['contrast'])}:"
                               f"saturation={_n(p['saturation'])}:gamma={_n(p['gamma'])}")},
    "balance": {"label": "Warmth and tint", "group": "Colour", "params": [
        _N("warmth", "Warmth (cool - warm)", -1.0, 1.0, 0.2), _N("tint", "Tint (green - magenta)", -1.0, 1.0, 0.0)],
        "build": _vfx_balance},
    "hue": {"label": "Hue", "group": "Colour", "params": [
        _N("deg", "Hue shift (degrees)", -180, 180, 0, 1), _N("sat", "Saturation", 0.0, 3.0, 1.0)],
        "build": lambda p, c: f"hue=h={_n(p['deg'])}:s={_n(p['sat'])}"},
    "curves": {"label": "Colour curve", "group": "Colour", "params": [
        _C("preset", "Curve", ["lighter", "darker", "increase_contrast", "medium_contrast",
                               "strong_contrast", "vintage", "cross_process", "color_negative"], "medium_contrast")],
        "build": lambda p, c: f"curves=preset={p['preset']}"},
    "lut": {"label": "LUT (.cube colour grade)", "group": "Colour", "params": [
        ("file", "file", "LUT file", "", "*.cube *.3dl *.dat"), _C("interp", "Interpolation", ["tetrahedral", "trilinear", "nearest"], "tetrahedral")],
        "build": lambda p, c: (f"lut3d=file={_fpath(p['file'])}:interp={p['interp']}"
                               if p.get("file") and os.path.exists(str(p["file"])) else "")},
    "look": {"label": "Look (black and white, sepia, ...)", "group": "Colour", "params": [
        _C("look", "Look", ["Black and white", "Sepia", "Negative", "Faded film"], "Black and white")],
        "build": _vfx_look},
    "denoise": {"label": "Denoise (fast)", "group": "Clean-up", "params": [
        _N("strength", "Strength", 0.0, 20.0, 4.0, 0.5)],
        "build": lambda p, c: (f"hqdn3d={_n(p['strength'])}:{_n(p['strength'] * .75)}:"
                               f"{_n(p['strength'] * 1.5)}:{_n(p['strength'] * 1.1)}")},
    "nlmeans": {"label": "Denoise (best, slow)", "group": "Clean-up", "params": [
        _N("strength", "Strength", 1.0, 10.0, 3.0, 0.5)],
        "build": lambda p, c: f"nlmeans=s={_n(p['strength'])}:p=3:r=7", "heavy": True},
    "sharpen": {"label": "Sharpen / soften", "group": "Clean-up", "params": [
        _N("amount", "Amount (negative softens)", -2.0, 5.0, 0.8, 0.1)],
        "build": lambda p, c: f"unsharp=5:5:{_n(p['amount'])}:5:5:0"},
    "blur": {"label": "Blur (soft focus)", "group": "Clean-up", "params": [
        _N("sigma", "Blur", 0.0, 20.0, 2.0, 0.5)],
        "build": lambda p, c: f"gblur=sigma={_n(p['sigma'])}"},
    "deshake": {"label": "Stabilise (deshake)", "group": "Clean-up", "params": [
        _N("range", "Search range (px)", 4, 64, 16, 1)],
        "build": lambda p, c: f"deshake=rx={int(p['range'])}:ry={int(p['range'])}", "heavy": True},
    "lens": {"label": "Lens correction (wide-angle)", "group": "Clean-up", "params": [
        _N("k1", "Barrel / pincushion", -1.0, 1.0, -0.1), _N("k2", "Edges", -1.0, 1.0, 0.0)],
        "build": lambda p, c: f"lenscorrection=k1={_n(p['k1'])}:k2={_n(p['k2'])}"},
    "vignette": {"label": "Vignette", "group": "Look", "params": [
        _N("strength", "Strength", 0.1, 1.0, 0.4)],
        "build": lambda p, c: f"vignette=angle={_n(p['strength'] * 1.2)}"},
    "fadein": {"label": "Fade in at the start", "group": "Look", "params": [
        _N("seconds", "Seconds", 0.2, 10.0, 1.0, 0.1)],
        "build": lambda p, c: f"fade=t=in:st=0:d={_n(p['seconds'])}"},
    "zoompan": {"label": "Slow zoom in and out", "group": "Motion", "params": [
        _N("max", "Largest zoom", 1.05, 2.0, 1.2), _N("seconds", "Seconds per cycle", 2.0, 60.0, 12.0, 1.0)],
        "build": _vfx_zoom, "heavy": True},
    "text": {"label": "Text", "group": "Text and graphics", "params": [
        ("text", "text", "Text", "Your name"), _C("pos", "Place", list(TEXT_POS), "Lower third"),
        _N("size", "Size (% of height)", 2.0, 20.0, 5.0, 0.5), ("colour", "colour", "Colour", "#ffffff"),
        ("bool", "box", "Box behind the text", True), ("colour", "boxcolour", "Box colour", "#000000")],
        "build": _vfx_text},
    "clock": {"label": "Clock / date", "group": "Text and graphics", "params": [
        _C("format", "Show", ["Time (24 h)", "Time (hh:mm)", "Date and time", "Date"], "Time (24 h)"),
        _C("pos", "Place", list(TEXT_POS), "Top right"), _N("size", "Size (% of height)", 2.0, 20.0, 4.0, 0.5),
        ("colour", "colour", "Colour", "#ffffff"), ("bool", "box", "Box behind the text", True)],
        "build": _vfx_clock},
    "logo": {"label": "Logo / watermark", "group": "Text and graphics", "params": [
        ("file", "file", "Picture (PNG with transparency is best)", "", "*.png *.jpg *.jpeg *.webp"),
        _C("pos", "Place", list(CORNERS), "Bottom right"), _N("size", "Width (% of picture)", 3, 60, 15, 1),
        _N("opacity", "Opacity (%)", 5, 100, 90, 1)],
        "build": _vfx_logo},
    "key": {"label": "Green screen (replace the background)", "group": "Text and graphics", "params": [
        _C("key", "Key colour", ["Green", "Blue", "Custom"], "Green"), ("colour", "custom", "Custom key colour", "#00ff00"),
        _N("similarity", "Similarity", 0.01, 0.5, 0.15), _N("blend", "Edge blend", 0.0, 0.5, 0.05),
        _C("bg", "Replace with", ["Colour", "Picture"], "Colour"), ("colour", "colour", "Colour", "#000000"),
        ("file", "file", "Picture", "", "*.png *.jpg *.jpeg *.webp")],
        "build": _vfx_key, "heavy": True},
}
VFX_PRESETS = {
    "Natural": [("eq", {"contrast": 1.05, "saturation": 1.1}), ("sharpen", {"amount": 0.5})],
    "Warm and soft": [("balance", {"warmth": 0.35}), ("eq", {"brightness": 0.03, "saturation": 1.1}),
                      ("blur", {"sigma": 1.0})],
    "Cinematic": [("balance", {"warmth": 0.15, "tint": 0.1}), ("curves", {"preset": "medium_contrast"}),
                  ("vignette", {"strength": 0.5})],
    "Clean webcam": [("denoise", {"strength": 5.0}), ("sharpen", {"amount": 0.8}),
                     ("eq", {"contrast": 1.05, "saturation": 1.05})],
    "Black and white": [("look", {"look": "Black and white"}), ("curves", {"preset": "increase_contrast"})],
    "Clock in a corner": [("clock", {"pos": "Top right"})],
}


def _afx_gate(p, c):
    return f"agate=threshold={_n(10 ** (p['threshold'] / 20.0), 5)}:ratio={_n(p['ratio'])}:attack=10:release=250"


def _afx_comp(p, c):
    return (f"acompressor=threshold={_n(10 ** (p['threshold'] / 20.0), 5)}:ratio={_n(p['ratio'])}:"
            f"attack=20:release=250:makeup={_n(10 ** (p['makeup'] / 20.0))}")


def _afx_eq(p, c):
    parts = []
    for f, key in ((100, "bass"), (3000, "presence"), (10000, "air")):
        if abs(p[key]) > 0.05:
            parts.append(f"equalizer=f={f}:width_type=o:width=1.5:g={_n(p[key])}")
    return ",".join(parts) or "anull"


def _afx_rnn(p, c):
    f = str(p.get("file", "")).strip()
    return f"arnndn=m={_fpath(f)}:mix={_n(p['mix'])}" if f and os.path.exists(f) else ""


AFX = {
    "highpass": {"label": "Low cut (rumble, wind)", "group": "Clean-up", "params": [
        _N("freq", "Cut below (Hz)", 20, 500, 80, 5)], "build": lambda p, c: f"highpass=f={_n(p['freq'])}"},
    "lowpass": {"label": "High cut (hiss)", "group": "Clean-up", "params": [
        _N("freq", "Cut above (Hz)", 2000, 20000, 12000, 100)], "build": lambda p, c: f"lowpass=f={_n(p['freq'])}"},
    "afftdn": {"label": "Noise reduction (FFT)", "group": "Clean-up", "params": [
        _N("reduction", "Reduction (dB)", 0, 40, 12, 1), _N("floor", "Noise floor (dB)", -80, -20, -50, 1)],
        "build": lambda p, c: f"afftdn=nr={_n(p['reduction'])}:nf={_n(p['floor'])}"},
    "arnndn": {"label": "Noise reduction (RNN, needs a model file)", "group": "Clean-up", "params": [
        ("file", "file", "RNNoise model (.rnnn)", "", "*.rnnn"), _N("mix", "Mix", 0.0, 1.0, 1.0)],
        "build": _afx_rnn},
    "gate": {"label": "Noise gate", "group": "Dynamics", "params": [
        _N("threshold", "Opens above (dB)", -70, -10, -45, 1), _N("ratio", "Ratio", 1, 20, 3, 0.5)],
        "build": _afx_gate},
    "compressor": {"label": "Compressor", "group": "Dynamics", "params": [
        _N("threshold", "Threshold (dB)", -50, 0, -20, 1), _N("ratio", "Ratio", 1, 20, 3, 0.5),
        _N("makeup", "Make-up gain (dB)", 0, 24, 4, 0.5)], "build": _afx_comp},
    "limiter": {"label": "Limiter", "group": "Dynamics", "params": [
        _N("limit", "Ceiling (dB)", -12, 0, -1, 0.5)],
        "build": lambda p, c: f"alimiter=limit={_n(10 ** (p['limit'] / 20.0), 4)}:level=disabled"},
    "eq": {"label": "Equalizer (bass, presence, air)", "group": "Tone", "params": [
        _N("bass", "Bass 100 Hz (dB)", -12, 12, 0, 0.5), _N("presence", "Presence 3 kHz (dB)", -12, 12, 2, 0.5),
        _N("air", "Air 10 kHz (dB)", -12, 12, 0, 0.5)], "build": _afx_eq},
    "volume": {"label": "Volume", "group": "Tone", "params": [_N("db", "Gain (dB)", -30, 30, 0, 0.5)],
               "build": lambda p, c: f"volume={_n(p['db'])}dB"},
    "echo": {"label": "Echo / room", "group": "Tone", "params": [
        _N("delay", "Delay (ms)", 20, 1000, 120, 10), _N("decay", "Decay", 0.05, 0.9, 0.3)],
        "build": lambda p, c: f"aecho=0.8:0.9:{int(p['delay'])}:{_n(p['decay'])}"},
    "loudnorm": {"label": "Loudness (broadcast level)", "group": "Dynamics", "params": [
        _N("target", "Target (LUFS)", -30, -10, -16, 1), _N("peak", "Peak (dB)", -9, 0, -1.5, 0.5)],
        "build": lambda p, c: f"loudnorm=I={_n(p['target'])}:TP={_n(p['peak'])}:LRA=11"},
}
AFX_PRESETS = {
    "Clean voice": [("highpass", {"freq": 80}), ("afftdn", {"reduction": 10}), ("eq", {"presence": 2.5}),
                    ("compressor", {})],
    "Podcast": [("highpass", {"freq": 90}), ("gate", {}), ("compressor", {"ratio": 4}),
                ("eq", {"bass": 2, "presence": 3}), ("loudnorm", {})],
    "Streaming": [("highpass", {"freq": 100}), ("afftdn", {"reduction": 14}), ("compressor", {}),
                  ("limiter", {})],
    "Warm radio": [("highpass", {"freq": 70}), ("eq", {"bass": 4, "presence": 1, "air": 2}),
                   ("compressor", {"ratio": 4}), ("limiter", {})],
}


def fx_defaults(catalog, fid):
    out = {}
    for prm in catalog[fid]["params"]:
        kind, key = prm[0], prm[1]
        out[key] = prm[5] if kind == "num" else prm[4] if kind == "choice" else prm[3]
    return out


def fx_clean(catalog, stack):
    """A stack read from the settings, made safe: unknown filters dropped, values in range."""
    out = []
    if not isinstance(stack, list):
        return out
    for it in stack:
        if not isinstance(it, dict) or it.get("f") not in catalog:
            continue
        p = fx_defaults(catalog, it["f"])
        given = it.get("p") if isinstance(it.get("p"), dict) else {}
        for prm in catalog[it["f"]]["params"]:
            kind, key = prm[0], prm[1]
            if key not in given:
                continue
            val = given[key]
            if kind == "num":
                try:
                    val = max(prm[3], min(prm[4], float(val)))
                except (TypeError, ValueError):
                    continue
            elif kind == "choice":
                if val not in prm[3]:
                    continue
            elif kind == "bool":
                val = bool(val)
            else:
                val = str(val)
            p[key] = val
        out.append({"f": it["f"], "on": bool(it.get("on", True)), "p": p})
    return out


def fx_chain(catalog, stack, ctx=None):
    """The filter text of the enabled entries of a stack ('' when there is nothing to do)."""
    ctx = ctx or {}
    parts = []
    for it in fx_clean(catalog, stack):
        if not it["on"]:
            continue
        try:
            txt = catalog[it["f"]]["build"](it["p"], ctx)
        except Exception:
            txt = ""
        if txt:
            parts.append(txt)
    return ",".join(parts)


def tee_escape(text):
    """A value inside the tee muxer's [options]: it splits on : and | and treats ' [ ] \\ specially."""
    out = ""
    for ch in str(text):
        out += "\\" + ch if ch in "\\:'[]|, " else ch
    return out


def tee_member(fmt, target, **opts):
    parts = []
    for k, val in [("f", fmt)] + list(opts.items()):
        if k == "f":
            parts.append(f"f={val}")
        elif k == "select":  # a list of stream specifiers needs this exact quoting
            parts.append("select=\\'" + str(val).replace(",", "\\,") + "\\'")
        else:
            parts.append(f"{k}={tee_escape(val)}")
    return "[" + ":".join(parts) + "]" + target


def hls_member(folder, seg_time=2, list_size=6):
    folder = folder.rstrip("/")
    return ("hls", folder + "/index.m3u8", dict(
        hls_time=seg_time, hls_list_size=list_size, hls_flags="delete_segments+independent_segments",
        hls_segment_filename=folder + "/seg%05d.ts"))


def dash_member(folder, seg_time=2, window=6):
    folder = folder.rstrip("/")
    return ("dash", folder + "/manifest.mpd", dict(
        seg_duration=seg_time, window_size=window, extra_window_size=2, remove_at_exit=0,
        use_template=1, use_timeline=1))

AUDIO_CHOICES = ("None", "Mix of all sources", "Microphone 1", "Microphone 2", "Microphone 3",
                 "Microphone 4", "System sound")
AUDIO_KEYMAP = {"None": None, "Mix of all sources": "mix", "Microphone 1": "mic", "Microphone 2": "x0",
                "Microphone 3": "x1", "Microphone 4": "x2", "System sound": "sys"}
AUDIO_OLD_NAMES = {"Microphone": "Microphone 1", "Extra microphone 1": "Microphone 2",
                   "Extra microphone 2": "Microphone 3", "Extra microphone 3": "Microphone 4"}
AUD_KEYS = ("aud1", "aud2", "aud3", "aud4")
SHAPES = ("Rectangle", "Rounded rectangle", "Ellipse", "Circle")
SHAPE_KEYS = ("shape1", "shape2", "shape3", "shape4")
BSIZE_KEYS = ("bsize1", "bsize2", "bsize3", "bsize4")
ROUND_KEYS = ("round1", "round2", "round3", "round4")
ROUND_MIN, ROUND_MAX = 0.01, 50.0   # corner radius in % of the shorter side (50 = fully round ends), 2 decimals
MX_KEYS = ("mx1", "mx2", "mx3", "mx4")
MY_KEYS = ("my1", "my2", "my3", "my4")
BSIZES = ("Auto",) + tuple(str(x) for x in range(1, 41))
VDELAY_KEYS = ("vdelay1", "vdelay2", "vdelay3", "vdelay4")
BOXS_KEYS = ("box_s1", "box_s2", "box_s3", "box_s4")
BOX_STYLES = ("Solid", "Transparent", "None")
POS_KEYS = ("pos1", "pos2", "pos3", "pos4")
PIP_GRIDS = ("2x2", "3x3", "4x4", "5x5")  # how many places an inset can take
PIP_LEGACY = {"tl": (0, 0), "tc": (0, 1), "tr": (0, 2), "ml": (1, 0), "mc": (1, 1),
              "mr": (1, 2), "bl": (2, 0), "bc": (2, 1), "br": (2, 2)}  # old 3x3 names


def pip_code(code, n, old_n=None):
    """A place as 'row,col' (0-based, in an n x n grid) or 'full'. Accepts the old 3x3 names, and
    a place of another grid size old_n (moved to the matching place). Without old_n a 'row,col'
    place is already of this grid and is kept as it is."""
    if code == "full":
        return "full"
    if code in PIP_LEGACY:
        r, c = PIP_LEGACY[code]
        old_n = 3
    else:
        try:
            r, c = (int(x) for x in str(code).split(","))
        except ValueError:
            return None
    if old_n and old_n != n and old_n > 1:
        r, c = round(r * (n - 1) / (old_n - 1)), round(c * (n - 1) / (old_n - 1))
    return f"{max(0, min(n - 1, r))},{max(0, min(n - 1, c))}"


def pip_order(n):
    """Places in the order they are offered to a camera that needs a free one."""
    corners = [(n - 1, n - 1), (n - 1, 0), (0, n - 1), (0, 0)]
    rest = [(r, c) for r in range(n - 1, -1, -1) for c in range(n - 1, -1, -1)
            if (r, c) not in corners]
    return [f"{r},{c}" for r, c in corners + rest]
AUTO = "Auto"
PER_CAM_KEYS = ("zoom_mode", "zoom_digital", "zoom_hw", "hw_pan", "hw_tilt", "pan_x", "pan_y",
                "flip_h", "flip_v", "autofocus", "focus", "image")
HW_PAN_CTRL_ALL = {"pan_x": "pan_absolute", "pan_y": "tilt_absolute"}
HW_FLIP_CTRL_ALL = {"flip_h": "horizontal_flip", "flip_v": "vertical_flip"}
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


INPUTS_FILE = os.path.expanduser("~/.config/ffrec/inputs.json")
TEST_SOURCES = [("Test picture: colour bars", "lavfi:smptebars"),
                ("Test picture: moving test card", "lavfi:testsrc2"),
                ("Test picture: black", "lavfi:color=c=black")]
SOURCE_DEVICES = ("decklink", "dc1394", "iec61883", "openal", "kmsgrab")


def load_custom_inputs():
    """[{'label': , 'url': }] added by the user (network cameras, files, streams)."""
    try:
        with open(INPUTS_FILE) as f:
            d = json.load(f)
        return [x for x in d if isinstance(x, dict) and x.get("url") and x.get("label")]
    except (OSError, ValueError, TypeError):
        return []


def save_custom_inputs(items):
    os.makedirs(os.path.dirname(INPUTS_FILE), exist_ok=True)
    with open(INPUTS_FILE, "w") as f:
        json.dump(items, f, indent=1)


def detect_ffmpeg_sources():
    """Capture cards and other devices ffmpeg itself can read: [(label, 'dev:<device>:<name>')]."""
    found = []
    for dev in SOURCE_DEVICES[:3]:
        try:
            out = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-sources", dev], capture_output=True,
                                 text=True, timeout=8).stdout
        except (OSError, subprocess.TimeoutExpired):
            continue
        for line in out.splitlines():
            m = re.match(r"\s*\*?\s*(\S.*?)\s+\[(.+)\]\s*$", line)
            if m and "Auto-detected" not in line[:3]:
                found.append((f"{dev}: {m.group(2)}", f"dev:{dev}:{m.group(1)}"))
    return found


def list_extra_inputs():
    """Everything that is not a /dev/video camera: test pictures, capture cards, saved network
    cameras and files."""
    out = list(TEST_SOURCES) + detect_ffmpeg_sources()
    out += [(x["label"], "url:" + x["url"]) for x in load_custom_inputs()]
    return out


def rewrite_inputs(cmd):
    """Turn inputs that are not v4l2 devices ('lavfi:...', 'url:...', 'dev:...') into the ffmpeg
    options they need: the camera options in front of them (-f v4l2, -input_format, -video_size,
    -framerate) are dropped or replaced."""
    out, i = list(cmd), 0
    for k in range(len(out) - 1):          # cameras that have no MJPEG are read in their own format
        if out[k] == "-i" and out[k + 1] in CAM_FORMAT and CAM_FORMAT[out[k + 1]] != "mjpeg":
            for m in range(k - 1, -1, -1):
                if out[m] == "-i":
                    break
                if out[m] == "-input_format" and out[m + 1] == "mjpeg":
                    out[m + 1] = CAM_FORMAT[out[k + 1]]
                    break
    while i < len(out) - 1:
        if out[i] == "-i" and isinstance(out[i + 1], str) and re.match(r"(lavfi|url|dev):", out[i + 1]):
            kind, _, rest = out[i + 1].partition(":")
            j = i
            while j > 0 and out[j - 1] not in ("-i",) and not (j - 1 < i and out[j - 1].startswith("-map")):
                j -= 1
            seg = out[j:i]
            size = rate = None
            keep, k = [], 0
            while k < len(seg):
                o = seg[k]
                if o == "-f" and k + 1 < len(seg) and seg[k + 1] == "v4l2":
                    k += 2
                    continue
                if o in ("-input_format", "-ts"):
                    k += 2
                    continue
                if o == "-video_size":
                    size = seg[k + 1]
                    k += 2
                    continue
                if o == "-framerate":
                    rate = seg[k + 1]
                    k += 2
                    continue
                keep.append(o)
                k += 1
            size = size or "1280x720"
            rate = rate or "30"
            if kind == "lavfi":
                new = keep + ["-f", "lavfi", "-i", f"{rest},scale={size.replace('x', ':')},fps={rate},format=yuv420p"
                              if rest.startswith("color") or rest.startswith(("smpte", "testsrc"))
                              else rest]
                if rest.startswith("color"):
                    new[-1] = f"{rest}:size={size}:rate={rate},format=yuv420p"
                elif rest.startswith(("smpte", "testsrc")):
                    new[-1] = f"{rest}=size={size}:rate={rate},format=yuv420p"
            elif kind == "dev":
                dev, _, name = rest.partition(":")
                new = keep + ["-f", dev, "-framerate", rate, "-video_size", size, "-i", name]
            else:  # a network address or a file: the picture is brought to the size the layout expects
                pre = ["-rtsp_transport", "tcp"] if rest.lower().startswith("rtsp") else []
                if not re.match(r"\w+://", rest):
                    pre = ["-stream_loop", "-1", "-re"]
                new = keep + pre + ["-i", rest]
            out[j:i + 2] = new
            i = j + len(new)
            continue
        i += 1
    return out


HIDDEN_CAMS = set()   # /dev/videoN nodes ffrec writes to (virtual webcam output)


def natural_key(text):
    """Alphabetical order that ignores case and puts 'Cam 2' before 'Cam 10'."""
    return [int(t) if t.isdigit() else t.casefold() for t in re.split(r"(\d+)", str(text))]


def sorted_devices(pairs):
    """[(label, path)] in alphabetical order of the label (cameras and microphones lists)."""
    return sorted(pairs, key=lambda p: natural_key(p[0]))


def list_cameras():
    return _list_v4l2_cameras() + list_extra_inputs()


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
        if capture and node in HIDDEN_CAMS and is_loopback(node):
            capture = False  # the virtual camera ffrec itself writes to: not a camera to record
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
    cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-y"]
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
        r = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-i", a, "-i", b, "-lavfi", "ssim",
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

    cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-f", "v4l2",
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


V4L2_RAW_FORMATS = {"YUYV": "yuyv422", "NV12": "nv12", "YU12": "yuv420p", "UYVY": "uyvy422",
                    "YV12": "yuv420p", "RGB3": "rgb24", "BGR3": "bgr24", "H264": "h264"}
CAM_FORMAT = {}    # /dev/videoN -> the ffmpeg input_format that camera is read with


def detect_modes(device):
    """Return {'3840x2160': [30, 15], ...} for the MJPG format, or {} on failure."""
    try:
        out = subprocess.run(["v4l2-ctl", "-d", device, "--list-formats-ext"],
                             capture_output=True, text=True, timeout=10).stdout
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


def clean_part(text, limit=60):
    """A piece of text (camera, microphone or preset name) made safe for a file name."""
    text = re.sub(r"\s*\(/dev/[^)]*\)", "", str(text or ""))          # "(/dev/video0)" is noise
    text = re.sub(r'[\\/:*?"<>|%\x00-\x1f]+', "_", text)
    text = re.sub(r"\s+", " ", text).strip(" ._")
    return text[:limit].strip(" ._")


def render_name(template, res, fps, now=None, extra=None):
    """Tokens: {res} {fps} {timestamp} {date} {time} and, through `extra`, {preset} {cam1}..{cam4}
    {mic1}..{mic4}; strftime codes (%Y %m %d %H ...) also work."""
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
    for key, val in (extra or {}).items():   # after strftime: a name may contain a % sign
        s = s.replace("{" + key + "}", val)
    return s.replace("/", "_").strip()[:200] or "rec"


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
PREVIEW_CAP = (3840, 2160)  # a safety limit only: the preview follows the size of its area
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
    scale = min(box[0] / w, box[1] / h, 1.0)  # never larger than the picture itself
    return max(2, int(w * scale) // 2 * 2), max(2, int(h * scale) // 2 * 2)


def pick_preview_mode(modes, res, fps, want_w=640):
    """Camera mode for the live preview: the smallest mode with the same aspect ratio as the
    selected one (same field of view) that is at least as wide as the picture shown (want_w,
    and 640 at least), so a big preview area gets the detail it can show."""
    try:
        w, h = (int(x) for x in res.split("x"))
    except ValueError:
        return res, fps
    best = None
    for size, fps_list in modes.items():
        mw, mh = (int(x) for x in size.split("x"))
        if mw * h == mh * w and mw >= max(640, min(want_w, w)) and (best is None or mw * mh < best[0]):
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


def screen_sizes(w, h):
    """Output sizes offered for a screen of w x h: the real size and smaller ones of the same shape."""
    sizes = [f"{w - w % 2}x{h - h % 2}"]
    for ow in (3840, 2560, 1920, 1600, 1280, 1024, 854):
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
        g = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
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
                               capture_output=True, text=True, timeout=20)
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
    """GStreamer pipeline that reads the shared screen from PipeWire and writes raw BGRx frames
    of a fixed size and rate to stdout, for ffmpeg to read from a pipe."""
    cmd = ["gst-launch-1.0", "-q", "pipewiresrc", f"fd={feed['fd']}", f"path={feed['node']}",
           "do-timestamp=true"]
    if feed.get("keepalive"):
        cmd.append("keepalive-time=200")  # resend the last picture while the screen is static
    # I420 is 2.7x smaller than BGRx on the pipe and needs no colour conversion in ffmpeg.
    # The queues put reading, converting and writing in separate threads.
    q = ["queue", "max-size-buffers=4", "max-size-bytes=0", "max-size-time=0"]
    cmd += ["!"] + q + ["!", "videoconvert", "!"]
    l, t, r, b = feed.get("crop") or (0, 0, 0, 0)
    if l or t or r or b:  # only the window itself, not the empty frame around it
        cmd += ["videocrop", f"left={l}", f"top={t}", f"right={r}", f"bottom={b}", "!"]
    cmd += ["videoscale", "!", "videorate", "!",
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


PIP_INSET = 0.8  # an inset fills this much of its place, so it has room to be moved


def pip_margin(W):
    return max(4, round(W / 96))


def pip_cell(code, W, H, n):
    """The place 'row,col' of an n x n grid that fills the picture (inside a margin): its top-left
    corner and size. The places tile the picture, so nothing in one can reach another."""
    m = pip_margin(W)
    cw, ch = (W - 2 * m) / n, (H - 2 * m) / n
    r, c = (int(x) for x in code.split(","))
    return m + c * cw, m + r * ch, cw, ch


def bg_slots(arr, W, H, margin_pct=4, gap_pct=1):
    """The table of the background layout, inside a margin: (x, y, w, h) of the big cell (camera 1)
    followed by the small ones (cameras 2-4) in order. The big cell takes 4/5 of the table, the
    three small cells share the other 1/5."""
    m = W * max(0, min(20, margin_pct)) / 100.0
    g = W * max(0, min(10, gap_pct)) / 100.0
    tx, ty, tw, th = m, m, W - 2 * m, H - 2 * m
    if arr == BG_ARRANGEMENTS[0] or arr not in BG_ARRANGEMENTS:
        return [(tx, ty, tw, th)]
    if arr in BG_ARRANGEMENTS[1:3]:  # a column of three cells at the side
        mw, sw, sh = tw * 0.8 - g / 2, tw * 0.2 - g / 2, (th - 2 * g) / 3
        mx, sx = (tx, tx + mw + g) if arr == BG_ARRANGEMENTS[1] else (tx + sw + g, tx)
        return [(mx, ty, mw, th)] + [(sx, ty + j * (sh + g), sw, sh) for j in range(3)]
    mh, sh, sw = th * 0.8 - g / 2, th * 0.2 - g / 2, (tw - 2 * g) / 3  # a row of three cells
    my, sy = (ty + sh + g, ty) if arr == BG_ARRANGEMENTS[3] else (ty, ty + mh + g)
    return [(tx, my, tw, mh)] + [(tx + j * (sw + g), sy, sw, sh) for j in range(3)]


def layout_cells(layout, W, H, n, positions=None, pip_n=3, bg=None):
    """(w, h) of the cell of each of the n pictures, inside a canvas of W x H."""
    if layout == LAYOUT_BG:
        arr, mg, gp = (bg or (BG_ARRANGEMENTS[1], 4, 1))[:3]
        slots = bg_slots(arr, W, H, mg, gp)
        return [(_even(slots[i][2]), _even(slots[i][3])) if i < len(slots) else (2, 2)
                for i in range(n)]
    if layout == LAYOUT_PIP:
        m = pip_margin(W)
        small = (_even(PIP_INSET * (W - 2 * m) / pip_n), _even(PIP_INSET * (H - 2 * m) / pip_n))
        pos = positions or (["full"] + ["br"] * (n - 1))
        return [(_even(W), _even(H)) if pos[i] == "full" else small for i in range(n)]
    if layout == LAYOUT_STACK:
        return [(_even(W), _even(H / n))] * n
    if layout == LAYOUT_GRID and n > 2:
        return [(_even(W / 2), _even(H / 2))] * n
    return [(_even(W / n), _even(H))] * n  # side by side (and a grid of two)


def shape_sdf(shape, w, h, corner=18):
    """geq expression: signed distance (pixels, negative inside) to the edge of the shape in a w x h
    picture. Used for the cut-out (mask) and for the outline."""
    cx, cy = w / 2, h / 2
    if shape == "Rounded rectangle":
        r = max(1.0, min(round(min(w, h) * corner / 100.0, 2), min(w, h) / 2.0))
        r = f"{r:g}"
        qx = f"(abs(X+0.5-{cx})-{w / 2 - float(r)})"
        qy = f"(abs(Y+0.5-{cy})-{h / 2 - float(r)})"
        return f"(hypot(max({qx},0),max({qy},0))+min(max({qx},{qy}),0)-{r})"
    return f"((hypot((X+0.5-{cx})/{w / 2},(Y+0.5-{cy})/{h / 2})-1)*{min(w, h) / 2})"  # ellipse, circle


def shape_masks(label, shape, w, h, t, fps, colour, alpha=1.0, outline=True, corner=18):
    """Filter chains making the pictures [p] shaped: the cut-out and the outline are drawn once and
    repeated (a mask is the same in every frame). Returns (chains, name of the shaped picture)."""
    sdf = shape_sdf(shape, w, h, corner)
    src = f"nullsrc=s={w}x{h}:r={fps},trim=end_frame=1,format=gray"
    rep = f"loop=-1:1,setpts=N/{fps}/TB"
    ch = [f"{src},geq=lum='255*clip(0.5-{sdf},0,1)',{rep}[m{label}]",
          f"[p{label}][m{label}]alphamerge[q{label}]"]
    if not outline or t <= 0:
        return ch, f"q{label}"
    ring = f"255*{alpha}*clip(0.5-{sdf},0,1)*(1-clip(0.5-({sdf}+{t}),0,1))"
    ch += [f"{src},geq=lum='{ring}',{rep}[r{label}]",
           f"color=c=0x{colour}:s={w}x{h}:r={fps},format=yuv420p[k{label}]",
           f"[k{label}][r{label}]alphamerge[g{label}]",
           f"[q{label}][g{label}]overlay=format=auto[s{label}]"]
    return ch, f"s{label}"


def layout_stack(layout, n, cells, W, H, positions=None, fps=30, grid=3, offsets=None, bg=None):
    """Filter text that joins the pictures [c0]..[c{n-1}] into [m0]. bg: (arrangement, margin %,
    gap %, number of the input that holds the background picture or None) for LAYOUT_BG."""
    ins = "".join(f"[c{i}]" for i in range(n))
    if layout == LAYOUT_BG:
        arr, mg, gp, idx = bg or (BG_ARRANGEMENTS[1], 4, 1, None)
        out = []
        if idx is None:
            out.append(f"color=c=black:s={_even(W)}x{_even(H)}:r={fps}[bg]")
        else:  # a still picture: one frame, repeated
            out.append(f"[{idx}:v]scale={_even(W)}:{_even(H)}:force_original_aspect_ratio=increase,"
                       f"crop={_even(W)}:{_even(H)},format=yuv420p,loop=loop=-1:size=1,"
                       f"setpts=N/{fps}/TB,setsar=1[bg]")
        slots = bg_slots(arr, W, H, mg, gp)
        cur = "bg"
        used = [i for i in range(n) if i < len(slots)]
        for i in range(n):
            if i >= len(slots):  # this camera has no cell in this table
                out.append(f"[c{i}]nullsink")
        for j, i in enumerate(used):
            x0, y0, cw_, ch_ = slots[i]
            dst = "m0" if j == len(used) - 1 else f"o{j}"
            fx, fy = offsets[i] if offsets else (0.0, 0.0)
            out.append(f"[{cur}][c{i}]overlay=x=min(max(0\\,{x0:.2f}+({cw_:.2f}-w)*{(1 + fx) / 2:.4f})"
                       f"\\,main_w-w):y=min(max(0\\,{y0:.2f}+({ch_:.2f}-h)*{(1 + fy) / 2:.4f})"
                       f"\\,main_h-h)[{dst}]")
            cur = dst
        return ";".join(out)
    if n == 1:
        return "[c0]null[m0]"
    if layout == LAYOUT_PIP:
        pos = positions or (["full"] + ["br"] * (n - 1))
        out = []
        if "full" in pos:
            base = pos.index("full")
            cur = f"c{base}"
            rest = [i for i in range(n) if i != base]
        else:  # nobody fills the picture: the insets sit on black
            out.append(f"color=c=black:s={_even(W)}x{_even(H)}:r={fps}[bg]")
            cur, rest = "bg", list(range(n))
        for j, i in enumerate(rest):
            pw, ph = cells[i]
            x0, y0, cw_, ch_ = pip_cell(pos[i], W, H, grid)
            dst = "m0" if j == len(rest) - 1 else f"o{j}"
            # the picture is smaller than its place: centred in it, or moved by the user's
            # fraction (-1..1) of the room it has there, so it never leaves its place
            fx, fy = offsets[i] if offsets else (0.0, 0.0)
            out.append(f"[{cur}][c{i}]overlay=x=min(max(0\\,{x0:.2f}+({cw_:.2f}-w)*{(1 + fx) / 2:.4f})"
                       f"\\,main_w-w):y=min(max(0\\,{y0:.2f}+({ch_:.2f}-h)*{(1 + fy) / 2:.4f})"
                       f"\\,main_h-h)[{dst}]")
            cur = dst
        return ";".join(out)
    if layout == LAYOUT_STACK:
        return f"{ins}vstack=inputs={n}[m0]"
    if layout == LAYOUT_GRID and n > 2:
        pos = "0_0|w0_0|0_h0|w0_h0".split("|")[:n]
        return f"{ins}xstack=inputs={n}:layout={'|'.join(pos)}:fill=black[m0]"
    return f"{ins}hstack=inputs={n}[m0]"


def pick_mode_for(modes, cell, wanted=None, wanted_fps=None, fps=30, split=False):
    """(size, fps) of a camera mode. `wanted` / `wanted_fps` are the user's own choice (anything
    else, or 'Auto', lets the program choose): for a joined picture the smallest mode that is not
    enlarged to fill its cell; for a separate recording a modest one (about 1280 wide), because several
    cameras on one USB controller share its bandwidth."""
    if not modes:
        modes = DEFAULT_MODES
    size = wanted if wanted in modes else None
    if size is None:
        best = None
        for sz in modes:
            mw, mh = (int(x) for x in sz.split("x"))
            ok = (mw >= 1280) if split else (mw >= cell[0] or mh >= cell[1])  # no upscaling
            if ok and (best is None or mw * mh < best[0]):
                best = (mw * mh, sz)
        size = best[1] if best else next(iter(modes))
    rates = modes[size]
    try:
        w = int(wanted_fps)
        if w in rates:
            return size, w
    except (TypeError, ValueError):
        pass
    return size, min(rates, key=lambda f: abs(f - fps))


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
        ("no space left on device" in t and "video" in t,
         "Not enough USB bandwidth for all cameras: cameras on the same USB controller share it. "
         "Lower the resolution or FPS of the cameras (Video tab), or plug them into different "
         "USB ports (ideally on different controllers; 'lsusb -t' shows which share one)."),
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


def _loudness(path):
    q = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-nostats", "-i", path, "-af",
                        "ebur128=peak=true,silencedetect=n=-50dB:d=0.5", "-f", "null", "-"],
                       capture_output=True, text=True, timeout=60).stderr
    lufs = re.findall(r"I:\s+(-?[\d.]+|-inf) LUFS", q)
    peak = re.findall(r"Peak:\s+(-?[\d.]+|-inf) dBFS", q)
    return (lufs[-1] if lufs else "?", peak[-1] if peak else "?", len(re.findall(r"silence_start", q)))


def audio_record(inputs, seconds=5):
    """Record from an ffmpeg audio input into a temporary wav. Returns (path, message)."""
    import tempfile
    d = tempfile.mkdtemp(prefix="ffrec_atest_")
    raw = os.path.join(d, "raw.wav")
    try:
        r = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-y"] + inputs +
                           ["-t", str(seconds), "-ac", "2", "-ar", "48000", raw],
                           capture_output=True, text=True, timeout=seconds + 25)
    except (OSError, subprocess.TimeoutExpired) as e:
        return None, str(e)
    if r.returncode or not os.path.exists(raw):
        return None, "Could not record: " + (r.stderr.strip().splitlines() or ["?"])[-1]
    return raw, ""


def audio_apply(raw, filters, name="proc.wav"):
    """Run the recorded sound through the filters (as many times as wanted). Returns a dict with
    ok, msg, proc and the levels before/after."""
    proc = os.path.join(os.path.dirname(raw), name)
    af = filters or "anull"
    try:
        r = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-i", raw, "-af", af, proc],
                           capture_output=True, text=True, timeout=60)
        if r.returncode:
            return {"ok": False, "msg": "The effects failed: " + (r.stderr.strip().splitlines() or ["?"])[-1]}
        a, b = _loudness(raw), _loudness(proc)
    except (OSError, subprocess.TimeoutExpired) as e:
        return {"ok": False, "msg": str(e)}
    msg = (f"Original: {a[0]} LUFS, peak {a[1]} dBFS, {a[2]} silent parts.   "
           f"With effects: {b[0]} LUFS, peak {b[1]} dBFS, {b[2]} silent parts.")
    return {"ok": True, "msg": msg, "raw": raw, "proc": proc, "before": a, "after": b, "filters": filters}


def audio_test_run(inputs, filters, seconds=5):
    raw, err = audio_record(inputs, seconds)
    if not raw:
        return {"ok": False, "msg": err}
    return audio_apply(raw, filters)


def audio_play(path):
    """Start playing a wav; returns the process (so it can be stopped) or None."""
    for cmd in (["paplay", path], ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", path]):
        if shutil.which(cmd[0]):
            try:
                return subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                return None
    return None


class EffectStack(ttk.Frame):
    """The list of effects of one chain: add, remove, reorder, switch on and off, edit each one's
    few controls. `load()` returns the stack (list of dicts), `save(stack)` stores it."""

    def __init__(self, parent, catalog, presets, load, save, on_change=None, height=6):
        super().__init__(parent)
        self.catalog, self.presets = catalog, presets
        self._load, self._save, self.on_change = load, save, on_change
        self.stack = []
        self.sel = None
        self._pvars = {}
        self.columnconfigure(0, weight=1)
        top = ttk.Frame(self)
        top.grid(row=0, column=0, sticky="ew")
        top.columnconfigure(0, weight=1)
        self.tree = ttk.Treeview(top, columns=("on", "name"), show="headings", height=height,
                                 selectmode="browse")
        self.tree.heading("on", text="On")
        self.tree.heading("name", text="Effect (top to bottom)")
        self.tree.column("on", width=40, anchor="center", stretch=False)
        self.tree.column("name", width=300)
        self.tree.grid(row=0, column=0, sticky="nsew")
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._select())
        self.tree.bind("<Button-1>", self._click)
        bf = ttk.Frame(top)
        bf.grid(row=0, column=1, sticky="n", padx=(8, 0))
        self.mb_add = ttk.Menubutton(bf, text="Add ▾", width=9)
        self.menu_add = tk.Menu(self.mb_add, tearoff=0)
        groups = {}
        for fid, spec in catalog.items():
            groups.setdefault(spec["group"], []).append(fid)
        for g, ids in groups.items():
            sub = tk.Menu(self.menu_add, tearoff=0)
            for fid in ids:
                sub.add_command(label=catalog[fid]["label"], command=lambda f=fid: self.add(f))
            self.menu_add.add_cascade(label=g, menu=sub)
        self.mb_add["menu"] = self.menu_add
        self.mb_add.pack(fill="x", pady=1)
        self.mb_pre = ttk.Menubutton(bf, text="Presets ▾", width=9)
        self.menu_pre = tk.Menu(self.mb_pre, tearoff=0)
        for name in presets:
            self.menu_pre.add_command(label=name, command=lambda n=name: self.preset(n))
        self.mb_pre["menu"] = self.menu_pre
        self.mb_pre.pack(fill="x", pady=1)
        self.btns = []
        for text, cmd in (("Remove", self.remove), ("▲ Up", lambda: self.move(-1)),
                          ("▼ Down", lambda: self.move(1)), ("Reset values", self.reset_sel),
                          ("Clear all", self.clear)):
            b = ttk.Button(bf, text=text, width=11, command=cmd)
            b.pack(fill="x", pady=1)
            self.btns.append(b)
        self.pf = ttk.LabelFrame(self, text="Settings of the selected effect")
        self.pf.grid(row=1, column=0, sticky="ew", pady=(6, 0))
        self.pf.columnconfigure(1, weight=1)
        self.lbl_note = ttk.Label(self, text="", foreground="#b45309", wraplength=560, justify="left")
        self.lbl_note.grid(row=2, column=0, sticky="w")
        self.reload()

    # ---- the data
    def reload(self):
        self.stack = fx_clean(self.catalog, self._load())
        self._fill()

    def _changed(self, notify=True):
        self._save(self.stack)
        if notify and self.on_change:
            self.on_change()

    def _fill(self, keep=None):
        self.tree.delete(*self.tree.get_children())
        for n, it in enumerate(self.stack):
            self.tree.insert("", "end", iid=str(n), values=(
                "☑" if it["on"] else "☐", self.catalog[it["f"]]["label"]))
        if self.stack:
            k = min(max(0, keep if keep is not None else 0), len(self.stack) - 1)
            self.tree.selection_set(str(k))
        else:
            self._select()
        heavy = [self.catalog[it["f"]]["label"] for it in self.stack if it["on"] and self.catalog[it["f"]].get("heavy")]
        self.lbl_note.config(text=("Heavy on the CPU: " + ", ".join(heavy)) if heavy else "")

    def _index(self):
        sel = self.tree.selection()
        return int(sel[0]) if sel else None

    def add(self, fid):
        self.stack.append({"f": fid, "on": True, "p": fx_defaults(self.catalog, fid)})
        self._changed()
        self._fill(len(self.stack) - 1)

    def remove(self):
        i = self._index()
        if i is None:
            return
        del self.stack[i]
        self._changed()
        self._fill(i)

    def move(self, d):
        i = self._index()
        if i is None or not 0 <= i + d < len(self.stack):
            return
        self.stack[i], self.stack[i + d] = self.stack[i + d], self.stack[i]
        self._changed()
        self._fill(i + d)

    def clear(self):
        self.stack = []
        self._changed()
        self._fill()

    def preset(self, name):
        self.stack = fx_clean(self.catalog, [{"f": f, "on": True, "p": pp} for f, pp in self.presets[name]])
        self._changed()
        self._fill()

    def reset_sel(self):
        i = self._index()
        if i is not None:
            self.stack[i]["p"] = fx_defaults(self.catalog, self.stack[i]["f"])
            self._changed()
            self._select()

    def toggle(self, i):
        self.stack[i]["on"] = not self.stack[i]["on"]
        self._changed()
        self._fill(i)

    def _click(self, event):
        if self.tree.identify_region(event.x, event.y) == "cell" and self.tree.identify_column(event.x) == "#1":
            row = self.tree.identify_row(event.y)
            if row:
                self.after(1, lambda r=int(row): self.toggle(r))

    def set_enabled(self, on):
        st = ["!disabled"] if on else ["disabled"]
        for w in self.btns + [self.mb_add, self.mb_pre]:
            w.state(st)

    # ---- the controls of the selected effect
    def _select(self):
        for w in self.pf.winfo_children():
            w.destroy()
        self._pvars = {}
        i = self._index()
        if i is None or i >= len(self.stack):
            ttk.Label(self.pf, text="Add an effect, or pick a preset.", foreground="gray").grid(
                row=0, column=0, padx=8, pady=8, sticky="w")
            return
        it = self.stack[i]
        for r, prm in enumerate(self.catalog[it["f"]]["params"]):
            kind, key, label = prm[0], prm[1], prm[2]
            ttk.Label(self.pf, text=label).grid(row=r, column=0, sticky="w", padx=8, pady=3)
            val = it["p"][key]
            if kind == "num":
                var = tk.DoubleVar(value=val)
                lbl = ttk.Label(self.pf, width=7, anchor="e", text=_n(val, 2))
                sc = ttk.Scale(self.pf, from_=prm[3], to=prm[4], variable=var, orient="horizontal",
                               command=lambda x, k=key, st=prm[6], lb=lbl, v=var, ii=i: self._num(ii, k, st, lb, v))
                sc.grid(row=r, column=1, sticky="ew", padx=4)
                lbl.grid(row=r, column=2, padx=(0, 8))
                sc.bind("<ButtonRelease-1>", lambda e: self._changed())
                sc.bind("<KeyRelease>", lambda e: self._changed())
            elif kind == "choice":
                var = tk.StringVar(value=val)
                cb = ttk.Combobox(self.pf, textvariable=var, values=prm[3], state="readonly", width=24)
                cb.grid(row=r, column=1, sticky="w", padx=4)
                cb.bind("<<ComboboxSelected>>", lambda e, k=key, v=var, ii=i: self._set(ii, k, v.get()))
            elif kind == "bool":
                var = tk.BooleanVar(value=val)
                ttk.Checkbutton(self.pf, variable=var, command=lambda k=key, v=var, ii=i: self._set(ii, k, v.get())
                                ).grid(row=r, column=1, sticky="w", padx=4)
            elif kind == "colour":
                var = tk.StringVar(value=val)
                b = tk.Button(self.pf, width=8, bg=_hex_or(val), relief="flat", bd=1,
                              command=lambda k=key, v=var, ii=i: self._pick_colour(ii, k, v))
                b.grid(row=r, column=1, sticky="w", padx=4)
                var._btn = b
            else:  # text, file
                var = tk.StringVar(value=val)
                ent = ttk.Entry(self.pf, textvariable=var)
                ent.grid(row=r, column=1, sticky="ew", padx=4)
                ent.bind("<FocusOut>", lambda e, k=key, v=var, ii=i: self._set(ii, k, v.get()))
                ent.bind("<Return>", lambda e, k=key, v=var, ii=i: self._set(ii, k, v.get()))
                if kind == "file":
                    ttk.Button(self.pf, text="…", width=3, command=lambda k=key, v=var, ii=i, pt=prm[4]: self._pick_file(ii, k, v, pt)
                               ).grid(row=r, column=2, padx=(0, 8))
            self._pvars[key] = var

    def _num(self, i, key, step, lbl, var):
        v = round(round(float(var.get()) / step) * step, 4)
        self.stack[i]["p"][key] = v
        lbl.config(text=_n(v, 2))

    def _set(self, i, key, val):
        if i < len(self.stack):
            self.stack[i]["p"][key] = val
            self._changed()

    def _pick_colour(self, i, key, var):
        from tkinter import colorchooser
        c = colorchooser.askcolor(color=var.get(), parent=self)[1]
        if c:
            var.set(c)
            var._btn.config(bg=c)
            self._set(i, key, c)

    def _pick_file(self, i, key, var, patterns):
        f = filedialog.askopenfilename(parent=self, filetypes=[("Files", patterns), ("All files", "*")])
        if f:
            var.set(f)
            self._set(i, key, f)


def _hex_or(c, default="#ffffff"):
    return c if re.fullmatch(r"#[0-9a-fA-F]{6}", str(c or "")) else default


class ScrollFrame(ttk.Frame):
    """A frame with a vertical scrollbar: put the content in `.inner`."""

    def __init__(self, parent):
        super().__init__(parent)
        self.canvas = tk.Canvas(self, bg=BG, highlightthickness=0, bd=0)
        self.vsb = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.vsb.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.vsb.grid(row=0, column=1, sticky="ns")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.inner = ttk.Frame(self.canvas)
        self._win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>",
                        lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self._win, width=e.width))
        root = self.winfo_toplevel()
        if not getattr(root, "_scroll_wheel_installed", False):
            root._scroll_wheel_installed = True
            root.bind_all("<Button-4>", lambda e: ScrollFrame.dispatch(e, -1), add="+")
            root.bind_all("<Button-5>", lambda e: ScrollFrame.dispatch(e, 1), add="+")
            root.bind_all("<MouseWheel>", lambda e: ScrollFrame.dispatch(e, -1 if e.delta > 0 else 1), add="+")

    @staticmethod
    def dispatch(event, direction):
        """The wheel scrolls the page the pointer is on, unless the pointer is over a widget that
        scrolls by itself (a text, a list)."""
        w = event.widget
        if isinstance(w, str):
            return
        while w is not None:
            if w.winfo_class() in ("Text", "Listbox", "Treeview", "TCombobox"):
                return
            if isinstance(w, ScrollFrame):
                w._wheel(direction)
                return
            w = w.master

    def _wheel(self, direction):
        if self.inner.winfo_reqheight() > self.canvas.winfo_height():
            self.canvas.yview_scroll(direction * 3, "units")


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        apply_flat_theme(self)
        self.log_colors = (FIELD, TEXT, BORDER, False)  # colors for the plain tk widgets
        self.title(f"FFmpeg Webcam Recorder {APP_VERSION}")
        self.minsize(900, 640)
        self._box_size = PREVIEW_MAX   # size of the preview area on screen
        self._main_box = PREVIEW_MAX   # ... of the preview area inside the window
        self._pv_win = self._pv_label_d = None  # the detached preview window
        self.cam_win = {}      # camera number -> its own preview window {win, label, box, size}
        self._cam_taps = {}    # camera number -> {"fd": pipe to write to, "size": (w, h)}
        self._cam_readers = {}  # camera number -> FrameReader
        self._cam_sizes = {}
        self._enc_hist = []    # (wall time, encoded seconds) from ffmpeg's progress lines
        self._rec_t0 = 0.0
        self._lag_min = None   # smallest (wall - encoded) seen: the normal start-up latency
        self._stop_target = None
        self._cam_photos = {}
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
        self.twopass = None          # a running two-pass re-encode after recording
        self.post_final = None       # the file made after a raw recording
        self.postjob = None
        self.live_server = None      # the web server for the HLS / DASH folders
        self._starts, self._cur_in = {}, None   # first-timestamp of each ffmpeg input (from its log)
        self._noise_seen = self._noise_noted = False
        # live preview / camera test state
        self.frame_reader = None
        self._photo = None
        self.preview_proc = None
        self.preview_err = []
        self.preview_err_thread = None
        self.test_proc = None
        self._solo = None           # camera number, only while a command for that camera alone is made
        self._test_idx = 0          # the camera the running (or last) test looks at
        self._test_info = {}
        self.test_err = []
        self.test_err_thread = None
        self.test_t0 = 0.0

        cfg = dict(DEFAULTS)
        self.store = load_store()
        self.preset = self.store["current"]
        cfg.update(self.store["presets"][self.preset])
        try:
            save_store(self.store)  # (the first run turns the old settings file into 'Default')
        except OSError:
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
            "capture": tk.StringVar(value=cfg["capture"]),
            "vfx": tk.StringVar(value=cfg["vfx"]),
            "afx_mic": tk.StringVar(value=cfg["afx_mic"]),
            "afx_master": tk.StringVar(value=cfg["afx_master"]),
            "fx_bypass": tk.BooleanVar(value=cfg["fx_bypass"]),
            "afx_bypass": tk.BooleanVar(value=cfg["afx_bypass"]),
            "duck_on": tk.BooleanVar(value=cfg["duck_on"]),
            "duck_amt": tk.IntVar(value=cfg["duck_amt"]),
            "codec": tk.StringVar(value=cfg["codec"] if cfg["codec"] in VIDEO_CODECS else "H.264"),
            "hwapi": tk.StringVar(value=cfg["hwapi"] if cfg["hwapi"] in HW_APIS else "VAAPI"),
            "rc": tk.StringVar(value=cfg["rc"] if cfg["rc"] in RATE_MODES else RATE_MODES[0]),
            "preset": tk.StringVar(value=cfg["preset"] if cfg["preset"] in ENC_PRESETS else "veryfast"),
            "vkbps": tk.IntVar(value=cfg["vkbps"]),
            "acodec": tk.StringVar(value=cfg["acodec"] if cfg["acodec"] in AUDIO_CODECS else "AAC"),
            "two_pass": tk.BooleanVar(value=cfg["two_pass"]),
            "one_encode": tk.BooleanVar(value=cfg["one_encode"]),
            "hls_on": tk.BooleanVar(value=cfg["hls_on"]),
            "hls_dir": tk.StringVar(value=cfg["hls_dir"]),
            "hls_time": tk.IntVar(value=cfg["hls_time"]),
            "dash_on": tk.BooleanVar(value=cfg["dash_on"]),
            "dash_dir": tk.StringVar(value=cfg["dash_dir"]),
            "whip_on": tk.BooleanVar(value=cfg["whip_on"]),
            "whip_url": tk.StringVar(value=cfg["whip_url"]),
            "whip_token": tk.StringVar(value=cfg["whip_token"]),
            "vcam_on": tk.BooleanVar(value=cfg["vcam_on"]),
            "vcam_dev": tk.StringVar(value=cfg["vcam_dev"]),
            "serve_on": tk.BooleanVar(value=cfg["serve_on"]),
            "serve_port": tk.IntVar(value=cfg["serve_port"]),
            "audio": tk.BooleanVar(value=cfg["audio"]),
            "abitrate": tk.StringVar(value=cfg["abitrate"]),
            "asource": tk.StringVar(value=cfg["asource"]),
            "folder": tk.StringVar(value=cfg["folder"]),
            "template": tk.StringVar(value=cfg["template"]),
            "container": tk.StringVar(value=cfg["container"]),
            "stop_delay": tk.IntVar(value=cfg["stop_delay"]),
            "rec_preview": tk.BooleanVar(value=cfg["rec_preview"]),
            "preview_all": tk.BooleanVar(value=cfg["preview_all"]),
            "bg_image": tk.StringVar(value=cfg["bg_image"]),
            "bg_arr": tk.StringVar(value=cfg["bg_arr"] if cfg["bg_arr"] in BG_ARRANGEMENTS
                                   else DEFAULTS["bg_arr"]),
            "bg_margin": tk.IntVar(value=cfg["bg_margin"]),
            "bg_size": tk.StringVar(value=cfg["bg_size"] if cfg["bg_size"] in BG_SIZES
                                    else DEFAULTS["bg_size"]),
            "bg_gap": tk.IntVar(value=cfg["bg_gap"]),
            "stream_on": tk.BooleanVar(value=cfg["stream_on"]),
            "stream_url": tk.StringVar(value=cfg["stream_url"]),
            "stream_key": tk.StringVar(value=cfg["stream_key"]),
            "stream_kbps": tk.IntVar(value=cfg["stream_kbps"]),
            "stream_res": tk.StringVar(value=cfg["stream_res"] if cfg["stream_res"] in STREAM_RES
                                       else DEFAULTS["stream_res"]),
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
            "mic_delay": tk.IntVar(value=cfg["mic_delay"]),
            "mon_gain": tk.IntVar(value=cfg["mon_gain"]),
            "audio_delay": tk.IntVar(value=cfg["audio_delay"]),
            "auto_sync": tk.BooleanVar(value=cfg["auto_sync"]),
            "layout": tk.StringVar(value=cfg["layout"] if cfg["layout"] in LAYOUTS else LAYOUTS[0]),
        }
        for k in BOX_KEYS:
            c = str(cfg[k])
            self.v[k] = tk.StringVar(value=c if re.fullmatch(r"#[0-9a-fA-F]{6}", c) else "#ffffff")
        for k in BOXS_KEYS:
            self.v[k] = tk.StringVar(value=cfg[k] if cfg[k] in BOX_STYLES else "Solid")
        for k in VDELAY_KEYS:
            try:
                d = int(cfg[k])
            except (TypeError, ValueError):
                d = 0
            self.v[k] = tk.IntVar(value=max(0, min(5000, d)))
        for k in AUD_KEYS:
            old = AUDIO_OLD_NAMES.get(cfg[k], cfg[k])
            self.v[k] = tk.StringVar(value=old if old in AUDIO_CHOICES else DEFAULTS[k])
        for k in SHAPE_KEYS:
            self.v[k] = tk.StringVar(value=cfg[k] if cfg[k] in SHAPES else "Rectangle")
        for k in ROUND_KEYS:
            try:
                d = float(cfg[k])
            except (TypeError, ValueError):
                d = DEFAULTS[k]
            self.v[k] = tk.DoubleVar(value=round(max(ROUND_MIN, min(ROUND_MAX, d)), 2))
        for k in BSIZE_KEYS:
            self.v[k] = tk.StringVar(value=str(cfg[k]) if str(cfg[k]) in BSIZES else "Auto")
        for k in MX_KEYS + MY_KEYS:
            try:
                d = int(cfg[k])
            except (TypeError, ValueError):
                d = 0
            self.v[k] = tk.IntVar(value=max(-100, min(100, d)))
        self.v["box_touched"] = tk.StringVar(value=str(cfg["box_touched"]))
        grid_txt = cfg["pip_grid"] if cfg["pip_grid"] in PIP_GRIDS else "3x3"
        self.v["pip_grid"] = tk.StringVar(value=grid_txt)
        self._pip_prev = int(grid_txt[0])
        for k in POS_KEYS:
            self.v[k] = tk.StringVar(value=pip_code(cfg[k], self._pip_prev)
                                     or pip_code(DEFAULTS[k], self._pip_prev))
        # settings of each camera (zoom, pan, flip, focus, image); the variables above always
        # hold the camera selected under "Controls for", the others wait in self.cams
        self.ctl = 0
        self._caps_cache = {}
        try:
            saved_cams = json.loads(cfg["camcfg"]) if isinstance(cfg["camcfg"], str) else cfg["camcfg"]
        except ValueError:
            saved_cams = {}
        if not isinstance(saved_cams, dict):
            saved_cams = {}
        self.cams = [{"cfg": {k: cfg[k] for k in PER_CAM_KEYS}}]
        for i in range(1, 4):
            base = {k: DEFAULTS[k] for k in PER_CAM_KEYS}
            got = saved_cams.get(str(i))
            if isinstance(got, dict):
                base.update({k: got[k] for k in PER_CAM_KEYS if k in got})
            self.cams.append({"cfg": base})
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
                              "dev": tk.StringVar(value=dev),
                              "res": tk.StringVar(value=str(d.get("res", AUTO))),
                              "fps": tk.StringVar(value=str(d.get("fps", AUTO)))})
        for i in range(MAX_EXTRA_MICS):
            d = xm[i] if i < len(xm) and isinstance(xm[i], dict) else {}
            src = match_label(d.get("src", ""), self.mic_map, DEFAULT_MIC)
            try:
                gain = int(d.get("gain", 100))
            except (TypeError, ValueError):
                gain = 100
            try:
                mdelay = int(d.get("delay", 0))
            except (TypeError, ValueError):
                mdelay = 0
            self.xmic.append({"on": tk.BooleanVar(value=bool(d.get("on"))),
                              "src": tk.StringVar(value=src),
                              "gain": tk.IntVar(value=max(0, min(200, gain))),
                              "delay": tk.IntVar(value=max(0, min(5000, mdelay)))})

        self.report_callback_exception = self._callback_error
        self._build_ui()
        for var in self.v.values():
            var.trace_add("write", lambda *_: self._refresh_state())
        for row in self.xcam + self.xmic:
            for var in row.values():
                var.trace_add("write", lambda *_: self._extras_changed())
        for k in ("layout",) + BG_KEYS + BOX_KEYS + BOXS_KEYS + POS_KEYS + SHAPE_KEYS + ROUND_KEYS + BSIZE_KEYS + MX_KEYS + MY_KEYS + AUD_KEYS:
            self.v[k].trace_add("write", lambda *_: self._extras_changed())
        self.v["pip_grid"].trace_add("write", lambda *_: self._pip_grid_changed())
        self.v["preview_all"].trace_add("write", lambda *_: self._restart_preview())
        self.v["bg_image"].trace_add("write", lambda *_: self._bg_image_changed())
        self.v["audio"].trace_add("write", lambda *_: self._refresh_sound_lists())
        self.v["asource"].trace_add("write", lambda *_: self._refresh_sound_lists())
        for row in self.xmic:
            row["on"].trace_add("write", lambda *_: self._refresh_sound_lists())
            row["src"].trace_add("write", lambda *_: self._refresh_sound_lists())
        for i, row in enumerate(self.xcam):
            row["dev"].trace_add("write", lambda *_, i=i: self._cam_device_changed(i))
            row["res"].trace_add("write", lambda *_, i=i: self._fill_cam_modes(i, fps_only=True))
            row["res"].trace_add("write", lambda *_: self._refresh_zoom_state())
        self._detect_modes()
        self._auto_box()
        self._detect_zoom()
        self._refresh_ctl_list()  # the cameras of the saved settings, under "Controls for"
        self._extras_changed()    # (also settles places, duplicates and the state of every control)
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
        self.rowconfigure(1, weight=1)

        # ---- the preset in use, always visible at the top
        hdr = ttk.Frame(self, style="Status.TFrame", padding=(14, 7))  # same colour as the status bar
        hdr.grid(row=0, column=0, sticky="ew")
        self.lbl_preset = ttk.Label(hdr, text="", style="Status.TLabel", font=self._bold_font)
        self.lbl_preset.pack(side="left")
        ttk.Separator(self, orient="horizontal").grid(row=0, column=0, sticky="sew")
        self._show_preset_name()

        # ---- tabs: Preview (main), Video (with Encoding), Audio, Output, Presets, Log
        self.nb = ttk.Notebook(self)
        self.nb.grid(row=1, column=0, sticky="nsew", padx=10, pady=(6, 0))
        tabs = {}
        for key, title in (("preview", "Preview"), ("video", "Video"), ("audio", "Audio"),
                           ("effects", "Effects"), ("output", "Output"), ("presets", "Presets"), ("log", "Log")):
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
        self.preview_box = tk.Frame(left, width=640, height=400, bg="#111111")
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
        detf = ttk.Frame(pb)  # like "Open video": the main action, and a menu with the other windows
        detf.pack(side="left", padx=(6, 0))
        self.btn_detach = ttk.Button(detf, text="⧉ Detach preview", command=self.toggle_detach)
        self.btn_detach.pack(side="left")
        self.btn_detach_more = ttk.Button(detf, text="▾", width=2, command=self._detach_menu)
        self.btn_detach_more.pack(side="left", padx=(2, 0))
        optf = ttk.Frame(left)
        optf.grid(row=2, column=0, sticky="w", pady=(8, 0))
        ttk.Checkbutton(optf, text="Show preview while recording",
                        variable=self.v["rec_preview"]).pack(side="left")
        self.chk_prev_all = ttk.Checkbutton(
            optf, text="Show all cameras (separate files / tracks)",
            variable=self.v["preview_all"])
        self.chk_prev_all.pack(side="left", padx=(16, 0))
        self.lbl_result = ttk.Label(left, text="", wraplength=600, justify="left")
        self.lbl_result.grid(row=4, column=0, sticky="ew", pady=(8, 0))
        left.bind("<Configure>", lambda e: self.lbl_result.config(wraplength=max(200, e.width - 10)))

        side = ttk.LabelFrame(pt, text="Camera controls")
        side.grid(row=0, column=1, sticky="ns", padx=(12, 0))
        ctlf = ttk.Frame(side)
        ctlf.pack(fill="x", padx=10, pady=(8, 0))
        ttk.Label(ctlf, text="Controls for").pack(side="left")
        self.ctl_var = tk.StringVar(value=self._ctl_label(0))
        self.cb_ctl = ttk.Combobox(ctlf, textvariable=self.ctl_var, state="readonly", width=26)
        self.cb_ctl.pack(side="left", padx=(8, 0), fill="x", expand=True)
        self.cb_ctl.bind("<<ComboboxSelected>>", lambda e: self._on_ctl_pick())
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
        zbf = ttk.Frame(zf)
        zbf.grid(row=1, column=2, sticky="e", pady=(6, 0))
        self.btn_zreset = ttk.Button(zbf, text="Reset", width=6, command=self._zoom_reset)
        self.btn_zreset.pack(side="left")
        self.btn_zcheck = ttk.Button(zbf, text="⌕ Check zoom", command=self.check_zoom)
        self.btn_zcheck.pack(side="left", padx=(4, 0))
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
        self.row_reselect = row12
        self.btn_reselect = ttk.Button(row12, text="🖵 Choose what to share…",
                                       command=self.reselect_screen)
        self.btn_reselect.pack(side="left")
        row13 = ttk.Frame(zf)  # the checks of the camera chosen under "Controls for"
        row13.grid(row=13, column=0, columnspan=3, sticky="w", pady=(10, 0))
        self.btn_test = ttk.Button(row13, text="✔ Test camera", command=self.test_camera)
        self.btn_test.pack(side="left")

        # ================= Video tab: source, additional cameras, and Encoding as a sub group
        tabs["video"].columnconfigure(0, weight=1)
        tabs["video"].rowconfigure(0, weight=1)
        sf_video = ScrollFrame(tabs["video"])
        sf_video.grid(row=0, column=0, sticky="nsew")
        vt = sf_video.inner
        vt.columnconfigure(0, weight=1)
        # The Video tab has four pages: Sources (what is recorded), Layout (how the pictures are
        # joined and placed), Appearance (the look of each picture) and Encoding.
        vnb = ttk.Notebook(vt)
        pg_src, pg_lay, pg_app, pg_enc = (ttk.Frame(vnb, padding=6) for _ in range(4))
        for pg, title in ((pg_src, "Sources"), (pg_lay, "Layout"), (pg_app, "Appearance"),
                          (pg_enc, "Encoding")):
            pg.columnconfigure(0, weight=1)
            vnb.add(pg, text=title)
        self.video_nb = vnb

        # ---- Sources: four cameras laid out the same way, each with its own sound
        vnb.grid(row=0, column=0, sticky="nsew", **pad)
        rbar = ttk.Frame(pg_src)
        rbar.grid(row=0, column=0, sticky="e", padx=8, pady=(0, 2))
        self.btn_addnet = ttk.Button(rbar, text="Add network camera or file…", command=self._add_network_input)
        self.btn_addnet.pack(side="left", padx=(0, 6))
        self.btn_rescan = ttk.Button(rbar, text="Rescan cameras", command=self._rescan)
        self.btn_rescan.pack(side="left")
        self.cb_device = None  # created with the Camera 1 row below
        self.swatches = []
        self.xcam_chk, self.xcam_cb, self.xcam_res, self.xcam_fps = [], [], [], []
        self.cb_boxstyle, self.btn_boxcolor, self.sp_vdelay = [], [], []
        self.sp_round = []
        self.cb_shape, self.cb_bsize, self.sc_move, self.btn_moverst = [], [], [], []
        self.cb_cam_audio = []
        self.aud_disp = []
        self.main_use = tk.BooleanVar(value=True)
        for c in range(4):
            cfm = ttk.LabelFrame(pg_src, text=f"Camera {c + 1}")
            cfm.grid(row=1 + c, column=0, sticky="ew", padx=8, pady=4)
            cfm.columnconfigure(1, weight=1)
            if c == 0:
                chk = ttk.Checkbutton(cfm, text="Use", variable=self.main_use)
                chk.state(["disabled"])  # camera 1 is always recorded
                chk.grid(row=0, column=0, sticky="w", **pad)
                self.cb_device = ttk.Combobox(cfm, textvariable=self.v["device"],
                                              values=self.cam_labels, state="readonly")
                self.cb_device.grid(row=0, column=1, sticky="ew", **pad)
                self.cb_device.bind("<<ComboboxSelected>>", lambda e: self._on_camera_change())
                line = ttk.Frame(cfm)
                line.grid(row=1, column=0, columnspan=2, sticky="w", padx=8, pady=(0, 6))
                ttk.Label(line, text="Resolution").pack(side="left")
                self.cb_res = ttk.Combobox(line, textvariable=self.v["res"], width=11,
                                           state="readonly")
                self.cb_res.pack(side="left", padx=(6, 14))
                self.cb_res.bind("<<ComboboxSelected>>",
                                 lambda e: (self._update_fps_list(), self._refresh_zoom_state(),
                                            self._restart_preview()))
                ttk.Label(line, text="FPS").pack(side="left")
                self.cb_fps = ttk.Combobox(line, textvariable=self.v["fps"], width=6,
                                           state="readonly")
                self.cb_fps.pack(side="left", padx=(6, 14))
            else:
                row = self.xcam[c - 1]
                chk = ttk.Checkbutton(cfm, text="Use", variable=row["on"])
                chk.grid(row=0, column=0, sticky="w", **pad)
                cb = ttk.Combobox(cfm, textvariable=row["dev"], values=self._camera_labels(),
                                  state="readonly")
                cb.grid(row=0, column=1, sticky="ew", **pad)
                self.xcam_chk.append(chk)
                self.xcam_cb.append(cb)
                line = ttk.Frame(cfm)
                line.grid(row=1, column=0, columnspan=2, sticky="w", padx=8, pady=(0, 6))
                ttk.Label(line, text="Resolution").pack(side="left")
                cbr = ttk.Combobox(line, textvariable=row["res"], values=[AUTO], width=11,
                                   state="readonly",
                                   postcommand=lambda i=c - 1: self._fill_cam_modes(i))
                cbr.pack(side="left", padx=(6, 14))
                ttk.Label(line, text="FPS").pack(side="left")
                cbf = ttk.Combobox(line, textvariable=row["fps"], values=[AUTO], width=6,
                                   state="readonly",
                                   postcommand=lambda i=c - 1: self._fill_cam_modes(i, fps_only=True))
                cbf.pack(side="left", padx=(6, 14))
                self.xcam_res.append(cbr)
                self.xcam_fps.append(cbf)
            ttk.Label(line, text="Delay (ms)").pack(side="left")
            spd = ttk.Spinbox(line, from_=0, to=5000, increment=50, width=6,
                              textvariable=self.v[VDELAY_KEYS[c]])
            spd.pack(side="left", padx=(6, 14))
            self.sp_vdelay.append(spd)
            ttk.Label(line, text="Sound").pack(side="left")
            dv = tk.StringVar(value=self.v[AUD_KEYS[c]].get())
            self.aud_disp.append(dv)
            cba = ttk.Combobox(line, textvariable=dv, values=list(AUDIO_CHOICES),
                               width=30, state="readonly")
            cba.pack(side="left", padx=(6, 0))
            cba.bind("<<ComboboxSelected>>", lambda e, c=c: self._aud_picked(c))
            self.v[AUD_KEYS[c]].trace_add("write", lambda *_: self._refresh_sound_lists())
            self.cb_cam_audio.append(cba)
        self.lbl_multi_note = ttk.Label(
            pg_src, text="", foreground="gray", wraplength=700, justify="left")
        self.lbl_multi_note.grid(row=5, column=0, sticky="w", **pad)
        pg_src.bind("<Configure>", lambda e: self.lbl_multi_note.config(wraplength=max(200, e.width - 30)))
        ttk.Label(pg_src, text="Sound per camera: with Separate files each file gets the sound chosen for "
                               "its camera; with Video tracks (mkv) every camera with a sound adds a "
                               "titled audio track. A joined picture (or one camera) has one sound track: the "
                               "microphones ticked in the Audio tab, plus the system sound when a camera "
                               "chooses it.",
                  foreground="gray", wraplength=700, justify="left").grid(row=6, column=0, sticky="w", **pad)

        # ---- Layout: how the cameras are joined, and (picture-in-picture) where each one sits
        top = ttk.Frame(pg_lay)
        top.grid(row=0, column=0, sticky="ew", **pad)
        ttk.Label(top, text="Layout").pack(side="left")
        self.cb_layout = ttk.Combobox(top, textvariable=self.v["layout"], values=LAYOUTS,
                                      width=30, state="readonly")
        self.cb_layout.pack(side="left", padx=(8, 0))
        # ---- background layout: a picture behind a table of cells
        bgf = ttk.LabelFrame(pg_lay, text="Background image layout")
        bgf.grid(row=1, column=0, sticky="ew", **pad)
        self.grp_bg = bgf
        bgf.columnconfigure(1, weight=1)
        ttk.Label(bgf, text="Background image").grid(row=0, column=0, sticky="w", **pad)
        self.ent_bg = ttk.Entry(bgf, textvariable=self.v["bg_image"])
        self.ent_bg.grid(row=0, column=1, sticky="ew", **pad)
        bgb = ttk.Frame(bgf)
        bgb.grid(row=0, column=2, padx=(0, 8))
        self.btn_bg_browse = ttk.Button(bgb, text="Browse…", command=self._browse_bg)
        self.btn_bg_browse.pack(side="left")
        self.btn_bg_clear = ttk.Button(bgb, text="Clear", command=lambda: self.v["bg_image"].set(""))
        self.btn_bg_clear.pack(side="left", padx=(4, 0))
        ttk.Label(bgf, text="Video size").grid(row=2, column=0, sticky="w", **pad)
        szf = ttk.Frame(bgf)
        szf.grid(row=2, column=1, columnspan=2, sticky="w", **pad)
        self.cb_bg_size = ttk.Combobox(szf, textvariable=self.v["bg_size"], values=list(BG_SIZES),
                                       state="readonly", width=12)
        self.cb_bg_size.pack(side="left")
        ttk.Label(szf, text="the recording resolution; a picture picks the next larger size, "
                            "stretched to fill it (aspect kept)", foreground="gray").pack(
            side="left", padx=(10, 0))
        ttk.Label(bgf, text="Table").grid(row=1, column=0, sticky="w", **pad)
        self.cb_bg_arr = ttk.Combobox(bgf, textvariable=self.v["bg_arr"], values=list(BG_ARRANGEMENTS),
                                      state="readonly", width=44)
        self.cb_bg_arr.grid(row=1, column=1, columnspan=2, sticky="w", **pad)
        bgm = ttk.Frame(bgf)
        bgm.grid(row=3, column=0, columnspan=3, sticky="w", padx=8, pady=(0, 4))
        ttk.Label(bgm, text="Margin (% of width)").pack(side="left")
        self.sp_bg_margin = ttk.Spinbox(bgm, from_=0, to=20, width=4, textvariable=self.v["bg_margin"])
        self.sp_bg_margin.pack(side="left", padx=(6, 16))
        ttk.Label(bgm, text="Gap between cells (%)").pack(side="left")
        self.sp_bg_gap = ttk.Spinbox(bgm, from_=0, to=10, width=4, textvariable=self.v["bg_gap"])
        self.sp_bg_gap.pack(side="left", padx=(6, 0))
        ttk.Label(bgf, foreground="gray", wraplength=640, justify="left",
                  text="Camera 1 takes 4/5 of the table; cameras 2-4 take the three small cells in the "
                       "other 1/5. Use the sliders below to move a camera inside its cell.").grid(
            row=4, column=0, columnspan=3, sticky="w", padx=8, pady=(0, 6))
        pf = ttk.LabelFrame(pg_lay, text="Picture-in-picture places / position inside the cell")
        pf.grid(row=2, column=0, sticky="ew", **pad)
        self.grp_pip = pf
        gl = ttk.Frame(pf)
        self.pip_gl = gl
        gl.grid(row=0, column=0, columnspan=4, sticky="w", padx=8, pady=(8, 0))
        ttk.Label(gl, text="Places grid").pack(side="left")
        self.cb_pipgrid = ttk.Combobox(gl, textvariable=self.v["pip_grid"], values=list(PIP_GRIDS),
                                       width=6, state="readonly")
        self.cb_pipgrid.pack(side="left", padx=(8, 0))
        self.pos_btns, self.pos_cols = {}, {}
        for c in range(4):
            col = ttk.Frame(pf)
            col.grid(row=1, column=c, padx=10, pady=8, sticky="n")
            self.pos_cols[c] = col
            # where an inset sits inside its place
            mv = ttk.Frame(pf)
            mv.grid(row=2, column=c, padx=10, pady=(0, 6), sticky="n")
            scs = []
            for axis, keys in (("← →", MX_KEYS), ("↑ ↓", MY_KEYS)):
                rowf = ttk.Frame(mv)
                rowf.pack(fill="x")
                ttk.Label(rowf, text=axis, width=4).pack(side="left")
                val = ttk.Label(rowf, width=5, anchor="e")
                sc = ttk.Scale(rowf, from_=-100, to=100, length=110, orient="horizontal",
                               command=lambda x, kk=keys[c], lb=val: self._on_move(kk, lb, x))
                sc.set(self.v[keys[c]].get())
                sc.pack(side="left", padx=(2, 2))
                val.pack(side="left")
                self._on_move(keys[c], val, self.v[keys[c]].get(), quiet=True)
                scs.append(sc)
            rst = ttk.Button(mv, text="Centre", command=lambda i=c: self._move_reset(i))
            rst.pack(pady=(4, 0))
            self.sc_move.append(scs)
            self.btn_moverst.append(rst)
        self._build_pos_grids()
        self.pip_note = ttk.Label(pf, text="", foreground="gray", wraplength=640, justify="left")
        self.pip_note.grid(row=3, column=0, columnspan=4, sticky="w", padx=8, pady=(0, 6))

        # ---- Appearance: shape, box, colour and border of each picture, one line per camera
        af2 = ttk.LabelFrame(pg_app, text="Pictures")
        af2.grid(row=0, column=0, sticky="ew", **pad)
        for j, h in enumerate(("Camera", "Shape", "Corner (%)", "Box", "Colour", "Border (px)")):
            ttk.Label(af2, text=h, foreground="gray").grid(row=0, column=j, sticky="w", padx=8,
                                                           pady=(6, 2))
        for c in range(4):
            r = 1 + c
            ttk.Label(af2, text="1 (main)" if c == 0 else str(c + 1)).grid(
                row=r, column=0, sticky="w", padx=8, pady=4)
            cbh = ttk.Combobox(af2, textvariable=self.v[SHAPE_KEYS[c]], values=list(SHAPES),
                               width=16, state="readonly")
            cbh.grid(row=r, column=1, sticky="w", padx=8, pady=4)
            spr = ttk.Spinbox(af2, from_=ROUND_MIN, to=ROUND_MAX, increment=0.5, format="%.2f",
                              width=6, textvariable=self.v[ROUND_KEYS[c]])
            spr.grid(row=r, column=2, sticky="w", padx=8, pady=4)
            self.sp_round.append(spr)
            cbs = ttk.Combobox(af2, textvariable=self.v[BOXS_KEYS[c]], values=list(BOX_STYLES),
                               width=11, state="readonly")
            cbs.grid(row=r, column=3, sticky="w", padx=8, pady=4)
            cbs.bind("<<ComboboxSelected>>", lambda e, i=c: self._box_touch(i))
            colf = ttk.Frame(af2)
            colf.grid(row=r, column=4, sticky="w", padx=8, pady=4)
            self._make_swatch(colf, BOX_KEYS[c]).pack(side="left")
            bcol = ttk.Button(colf, text="Colour…", command=lambda k=BOX_KEYS[c]: self._pick_color(k))
            bcol.pack(side="left", padx=(6, 0))
            cbz = ttk.Combobox(af2, textvariable=self.v[BSIZE_KEYS[c]], values=list(BSIZES),
                               width=5, state="readonly")
            cbz.grid(row=r, column=5, sticky="w", padx=8, pady=4)
            cbz.bind("<<ComboboxSelected>>", lambda e, i=c: self._box_touch(i))
            self.cb_shape.append(cbh)
            self.cb_boxstyle.append(cbs)
            self.btn_boxcolor.append(bcol)
            self.cb_bsize.append(cbz)
        ttk.Label(pg_app, text="A shape and a border can be set for every camera, in any layout. In a "
                               "single camera or in separate files a look is only drawn once you "
                               "choose one. A circle crops the picture to its middle square (the "
                               "recorded video is then square); Corner is the rounding in % of the "
                               "short side, with decimals; Auto border follows the picture size.", foreground="gray",
                  wraplength=700, justify="left").grid(row=1, column=0, sticky="w", **pad)

        # ---- Encoding
        cmf = ttk.LabelFrame(pg_enc, text="When to encode")
        cmf.grid(row=0, column=0, sticky="ew", **pad)
        self.cb_capture = ttk.Combobox(cmf, textvariable=self.v["capture"], values=CAPTURE_MODES,
                                       width=32, state="readonly")
        self.cb_capture.grid(row=0, column=0, sticky="w", padx=8, pady=6)
        self.cb_capture.bind("<<ComboboxSelected>>", lambda e: self._refresh_state())
        self.lbl_capture = ttk.Label(cmf, text="", foreground="gray", wraplength=640, justify="left")
        self.lbl_capture.grid(row=1, column=0, sticky="w", padx=8, pady=(0, 6))
        ef = ttk.LabelFrame(pg_enc, text="Encoding")
        ef.grid(row=1, column=0, sticky="ew", **pad)
        self.enc_frame = ef
        self._enc_locked = False
        ef.columnconfigure(1, weight=1)

        ttk.Label(ef, text="Video codec").grid(row=0, column=0, sticky="w", **pad)
        cdf = ttk.Frame(ef)
        cdf.grid(row=0, column=1, columnspan=2, sticky="w", **pad)
        self.cb_codec = ttk.Combobox(cdf, textvariable=self.v["codec"], values=list(VIDEO_CODECS),
                                     width=14, state="readonly")
        self.cb_codec.pack(side="left")
        ttk.Label(cdf, text="Speed").pack(side="left", padx=(16, 6))
        self.cb_preset = ttk.Combobox(cdf, textvariable=self.v["preset"], values=list(ENC_PRESETS),
                                      width=10, state="readonly")
        self.cb_preset.pack(side="left")
        hwf = ttk.Frame(ef)
        hwf.grid(row=1, column=0, columnspan=3, sticky="w", **pad)
        self.chk_hw = ttk.Checkbutton(hwf, text="Hardware acceleration", variable=self.v["hw"])
        self.chk_hw.pack(side="left")
        self.cb_hwapi = ttk.Combobox(hwf, textvariable=self.v["hwapi"], values=list(HW_APIS),
                                     width=8, state="readonly")
        self.cb_hwapi.pack(side="left", padx=(8, 0))
        self.chk_lp = ttk.Checkbutton(ef, text="Low-power encoder (-low_power 1)",
                                      variable=self.v["lowpower"])
        self.chk_lp.grid(row=2, column=0, columnspan=3, sticky="w", padx=24, pady=2)
        ttk.Label(ef, text="VAAPI device").grid(row=3, column=0, sticky="w", **pad)
        self.ent_vaapi = ttk.Entry(ef, textvariable=self.v["vaapi_device"])
        self.ent_vaapi.grid(row=3, column=1, columnspan=2, sticky="ew", **pad)

        ttk.Label(ef, text="Rate control").grid(row=4, column=0, sticky="w", **pad)
        rcf = ttk.Frame(ef)
        rcf.grid(row=4, column=1, columnspan=2, sticky="w", **pad)
        self.cb_rc = ttk.Combobox(rcf, textvariable=self.v["rc"], values=list(RATE_MODES),
                                  width=20, state="readonly")
        self.cb_rc.pack(side="left")
        self.lbl_q = ttk.Label(rcf, text="Quality (lower = better)")
        self.lbl_q.pack(side="left", padx=(16, 6))
        self.sp_quality = ttk.Spinbox(rcf, from_=10, to=40, width=6, textvariable=self.v["quality"])
        self.sp_quality.pack(side="left")
        self.lbl_kb = ttk.Label(rcf, text="Bitrate (kbit/s)")
        self.lbl_kb.pack(side="left", padx=(16, 6))
        self.sp_vkbps = ttk.Spinbox(rcf, from_=500, to=200000, increment=500, width=8,
                                    textvariable=self.v["vkbps"])
        self.sp_vkbps.pack(side="left")
        self.chk_2pass = ttk.Checkbutton(
            ef, text="After recording, re-encode the file with two passes (bitrate modes, software "
                     "encoders): smaller or better than a live encode", variable=self.v["two_pass"])
        self.chk_2pass.grid(row=5, column=0, columnspan=3, sticky="w", **pad)

        ttk.Label(ef, text="Container").grid(row=6, column=0, sticky="w", **pad)
        cf2 = ttk.Frame(ef)
        cf2.grid(row=6, column=1, columnspan=2, sticky="w", **pad)
        self.cb_container = ttk.Combobox(cf2, textvariable=self.v["container"], values=CONTAINERS,
                                         width=8, state="readonly")
        self.cb_container.pack(side="left")
        self.lbl_container_note = ttk.Label(cf2, text="", foreground="#b45309")
        self.lbl_container_note.pack(side="left", padx=(10, 0))
        self.lbl_enc_note = ttk.Label(ef, text="", foreground="gray", wraplength=640, justify="left")
        self.lbl_enc_note.grid(row=7, column=0, columnspan=3, sticky="w", padx=8, pady=(2, 6))

        # ================= Audio tab
        at = tabs["audio"]
        at.columnconfigure(0, weight=1)
        self.btn_rescan_mics = ttk.Button(at, text="Rescan microphones",
                                          command=lambda: self._refresh_mics(log=True))
        self.btn_rescan_mics.grid(row=0, column=0, sticky="e", padx=8, pady=(8, 0))
        af = ttk.LabelFrame(at, text="Audio")
        af.grid(row=1, column=0, sticky="ew", **pad)
        af.columnconfigure(1, weight=1)

        ttk.Label(af, text="System sound volume").grid(row=0, column=0, sticky="w", **pad)
        self.sc_mon = ttk.Scale(af, from_=0, to=200, orient="horizontal",
                                command=lambda val: self._on_gain("mon_gain", self.lbl_mon_gain, val))
        self.sc_mon.grid(row=0, column=1, sticky="ew", **pad)
        self.lbl_mon_gain = ttk.Label(af, text="100%", width=6, anchor="e")
        self.lbl_mon_gain.grid(row=0, column=2, **pad)
        self.sc_mon.set(self.v["mon_gain"].get())

        ttk.Label(af, text="Sound codec / bitrate").grid(row=1, column=0, sticky="w", **pad)
        qf = ttk.Frame(af)
        qf.grid(row=1, column=1, columnspan=2, sticky="w", **pad)
        self.cb_acodec = ttk.Combobox(qf, textvariable=self.v["acodec"], values=list(AUDIO_CODECS),
                                      width=7, state="readonly")
        self.cb_acodec.pack(side="left", padx=(0, 6))
        self.cb_ab = ttk.Combobox(qf, textvariable=self.v["abitrate"],
                                  values=AUDIO_BITRATES, width=8, state="readonly")
        self.cb_ab.pack(side="left")
        ttk.Label(qf, text="Audio delay (ms)").pack(side="left", padx=(18, 6))
        self.sp_delay = ttk.Spinbox(qf, from_=-2000, to=2000, increment=10, width=6,
                                    textvariable=self.v["audio_delay"])
        self.sp_delay.pack(side="left")
        self.chk_sync = ttk.Checkbutton(af, text="Auto-correct audio/video sync after recording",
                                        variable=self.v["auto_sync"])
        self.chk_sync.grid(row=2, column=0, columnspan=3, sticky="w", **pad)

        # microphones (1 to 4), mixed together; the system sound is chosen per camera (Video > Sources)
        mf = ttk.LabelFrame(at, text="Microphones (mixed together)")
        mf.grid(row=2, column=0, sticky="ew", **pad)
        mf.columnconfigure(1, weight=1)
        self.xmic_chk, self.xmic_cb, self.xmic_sc, self.xmic_lbl = [], [], [], []
        self.xmic_dl = []
        # Microphone 1 (the main one) has the same rows as the others, without a Delay box
        self.chk_mic = ttk.Checkbutton(mf, text="Microphone 1", variable=self.v["audio"])
        self.chk_mic.grid(row=0, column=0, sticky="w", **pad)
        self.ent_asrc = ttk.Combobox(mf, textvariable=self.v["asource"], values=self.mic_labels,
                                     state="readonly", postcommand=self._refresh_mics)
        self.ent_asrc.grid(row=0, column=1, columnspan=2, sticky="ew", **pad)
        ttk.Label(mf, text="Volume").grid(row=1, column=0, sticky="e", padx=(8, 8), pady=(0, 4))
        self.sc_mic = ttk.Scale(mf, from_=0, to=200, orient="horizontal",
                                command=lambda val: self._on_gain("mic_gain", self.lbl_mic_gain, val))
        self.sc_mic.grid(row=1, column=1, sticky="ew", padx=8, pady=(0, 4))
        self.lbl_mic_gain = ttk.Label(mf, text="100%", width=6, anchor="e")
        self.lbl_mic_gain.grid(row=1, column=2, padx=8, pady=(0, 4))
        dl0 = ttk.Frame(mf)
        dl0.grid(row=1, column=3, padx=(0, 8), pady=(0, 4))
        ttk.Label(dl0, text="Delay (ms)").pack(side="left", padx=(0, 6))
        self.sp_mic_delay = ttk.Spinbox(dl0, from_=0, to=5000, increment=50, width=6,
                                        textvariable=self.v["mic_delay"])
        self.sp_mic_delay.pack(side="left")
        self.sc_mic.set(self.v["mic_gain"].get())
        for i, row in enumerate(self.xmic):
            r0 = 2 + 2 * i
            chk = ttk.Checkbutton(mf, text=f"Microphone {i + 2}", variable=row["on"])
            chk.grid(row=r0, column=0, sticky="w", **pad)
            cb = ttk.Combobox(mf, textvariable=row["src"], values=self.mic_labels,
                              state="readonly", postcommand=self._refresh_mics)
            cb.grid(row=r0, column=1, columnspan=2, sticky="ew", **pad)
            ttk.Label(mf, text="Volume").grid(row=r0 + 1, column=0, sticky="e", padx=(8, 8), pady=(0, 4))
            lbl = ttk.Label(mf, text="100%", width=6, anchor="e")
            sc = ttk.Scale(mf, from_=0, to=200, orient="horizontal",
                           command=lambda val, r=row, l=lbl: self._on_xgain(r, l, val))
            sc.grid(row=r0 + 1, column=1, sticky="ew", padx=8, pady=(0, 4))
            lbl.grid(row=r0 + 1, column=2, padx=8, pady=(0, 4))
            sc.set(row["gain"].get())
            lbl.config(text=f"{row['gain'].get()}%")
            dl = ttk.Frame(mf)
            dl.grid(row=r0 + 1, column=3, padx=(0, 8), pady=(0, 4))
            ttk.Label(dl, text="Delay (ms)").pack(side="left", padx=(0, 6))
            spm = ttk.Spinbox(dl, from_=0, to=5000, increment=50, width=6, textvariable=row["delay"])
            spm.pack(side="left")
            self.xmic_dl.append(spm)
            self.xmic_chk.append(chk)
            self.xmic_cb.append(cb)
            self.xmic_sc.append(sc)
            self.xmic_lbl.append(lbl)

        # ================= Effects tab: picture effects per camera, sound effects
        et = tabs["effects"]
        et.columnconfigure(0, weight=1)
        et.rowconfigure(0, weight=1)
        enb = ttk.Notebook(et)
        enb.grid(row=0, column=0, sticky="nsew")
        self.fx_nb = enb
        sfp, sfs = ScrollFrame(enb), ScrollFrame(enb)
        fpic, fsnd = sfp.inner, sfs.inner
        fpic.configure(padding=8)
        fsnd.configure(padding=8)
        enb.add(sfp, text="Picture")
        enb.add(sfs, text="Sound")
        fpic.columnconfigure(0, weight=1)
        ph = ttk.Frame(fpic)
        ph.grid(row=0, column=0, sticky="ew")
        ttk.Label(ph, text="Apply to").pack(side="left")
        self.fx_cam_var = tk.StringVar()
        self.cb_fxcam = ttk.Combobox(ph, textvariable=self.fx_cam_var, state="readonly", width=38)
        self.cb_fxcam.pack(side="left", padx=(6, 12))
        self.cb_fxcam.bind("<<ComboboxSelected>>", lambda e: self._fx_cam_pick())
        ttk.Checkbutton(ph, text="Compare: show without effects", variable=self.v["fx_bypass"]).pack(side="left")
        self.btn_fx_prev = ttk.Button(ph, text="Start / stop preview", command=self.toggle_preview)
        self.btn_fx_prev.pack(side="left", padx=(12, 0))
        body = ttk.Frame(fpic)
        body.grid(row=1, column=0, sticky="ew", pady=(6, 0))
        self.fx_video = EffectStack(body, VFX, VFX_PRESETS, self._vfx_load, self._vfx_save,
                                    on_change=self._fx_changed)
        self.fx_video.grid(row=0, column=0, sticky="nw")
        self.fx_mini = ttk.Label(body, text="Start the preview to see the effects here", foreground="gray",
                                 anchor="center", width=46)
        self.fx_mini.grid(row=0, column=1, sticky="n", padx=(14, 0))
        body.columnconfigure(1, weight=1)
        self._fx_mini_photo = None
        ttk.Label(fpic, foreground="gray", wraplength=720, justify="left",
                  text="Effects are applied to the camera chosen above, in the order of the list, in the "
                       "preview and in the recording. Tick/untick to try them, drag nothing: use the arrows to "
                       "reorder. Text, clocks and logos scale with the picture. A green screen replaces the "
                       "background with a colour or a picture (best with even lighting).").grid(
            row=2, column=0, sticky="w", pady=(6, 0))

        fsnd.columnconfigure(0, weight=1)
        sh = ttk.Frame(fsnd)
        sh.grid(row=0, column=0, sticky="ew")
        self.afx_which = tk.StringVar(value="mic")
        ttk.Radiobutton(sh, text="Microphones (each one)", variable=self.afx_which, value="mic",
                        command=self._afx_switch).pack(side="left")
        ttk.Radiobutton(sh, text="Everything recorded (final mix)", variable=self.afx_which, value="master",
                        command=self._afx_switch).pack(side="left", padx=(14, 0))
        ttk.Checkbutton(sh, text="Compare: without effects", variable=self.v["afx_bypass"]).pack(side="left", padx=(20, 0))
        self.fx_sound = EffectStack(fsnd, AFX, AFX_PRESETS, self._afx_load, self._afx_save,
                                    on_change=self._fx_changed)
        self.fx_sound.grid(row=1, column=0, sticky="nw", pady=(6, 0))
        dk = ttk.LabelFrame(fsnd, text="Ducking")
        dk.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        ttk.Checkbutton(dk, text="Lower the system sound while a microphone is speaking",
                        variable=self.v["duck_on"]).pack(side="left", padx=8, pady=6)
        ttk.Label(dk, text="Strength").pack(side="left", padx=(12, 4))
        ttk.Spinbox(dk, from_=1, to=10, width=4, textvariable=self.v["duck_amt"]).pack(side="left")
        tf = ttk.LabelFrame(fsnd, text="Test the sound")
        tf.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        tf.columnconfigure(1, weight=1)
        ttk.Label(tf, text="Sound to test").grid(row=0, column=0, sticky="w", padx=8, pady=(6, 2))
        self.atest_src = tk.StringVar(value=self.v["asource"].get())
        self.cb_atest_src = ttk.Combobox(tf, textvariable=self.atest_src, state="readonly", width=48,
                                         postcommand=self._atest_sources)
        self.cb_atest_src.grid(row=0, column=1, sticky="w", padx=4, pady=(6, 2))
        row2 = ttk.Frame(tf)
        row2.grid(row=1, column=0, columnspan=2, sticky="w", padx=8, pady=4)
        self.btn_atest = ttk.Button(row2, text="● 1. Record 5 s", command=self.audio_test)
        self.btn_atest.pack(side="left")
        self.btn_aplay_o = ttk.Button(row2, text="▶ 2. Original", command=lambda: self._audio_play("raw"), state="disabled")
        self.btn_aplay_o.pack(side="left", padx=(10, 6))
        self.btn_aplay_e = ttk.Button(row2, text="▶ 3. With the effects now in the list",
                                      command=lambda: self._audio_play("proc"), state="disabled")
        self.btn_aplay_e.pack(side="left")
        self.btn_astop = ttk.Button(row2, text="■ Stop", command=self._audio_stop, state="disabled")
        self.btn_astop.pack(side="left", padx=(10, 0))
        ttk.Label(tf, foreground="gray", wraplength=700, justify="left",
                  text="Record once. The recording is kept: change the effects as often as you like and "
                       "press step 3 again, it is processed again every time from the same recording "
                       "(microphone effects and final-mix effects both apply, unless the Compare box is "
                       "ticked). Speak or play something while it records.").grid(
            row=2, column=0, columnspan=2, sticky="w", padx=8, pady=(0, 6))
        self.lbl_atest = ttk.Label(fsnd, text="", foreground="gray", wraplength=720, justify="left")
        self.lbl_atest.grid(row=4, column=0, sticky="w", pady=(4, 0))
        self._atest = {}
        self._aplayer = None
        self._fx_refresh_cams()

        # ================= Output tab
        tabs["output"].columnconfigure(0, weight=1)
        tabs["output"].rowconfigure(0, weight=1)
        sf_out = ScrollFrame(tabs["output"])
        sf_out.grid(row=0, column=0, sticky="nsew")
        ot = sf_out.inner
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
        ttk.Label(of, text="Tokens: {res} {fps} {timestamp} {date} {time} {preset} "
                           "{cam1}…{cam4} {mic1}…{mic4} — strftime codes like %Y-%m-%d also work",
                  foreground="gray", wraplength=640, justify="left").grid(row=2, column=0, columnspan=3,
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

        # ---- live streaming (in addition to the file)
        stf = ttk.LabelFrame(ot, text="Live streaming")
        stf.grid(row=1, column=0, sticky="ew", **pad)
        stf.columnconfigure(1, weight=1)
        self.chk_stream = ttk.Checkbutton(stf, text="Also stream live while recording",
                                          variable=self.v["stream_on"])
        self.chk_stream.grid(row=0, column=0, columnspan=3, sticky="w", **pad)
        ttk.Label(stf, text="Server address").grid(row=1, column=0, sticky="w", **pad)
        self.ent_surl = ttk.Entry(stf, textvariable=self.v["stream_url"])
        self.ent_surl.grid(row=1, column=1, columnspan=2, sticky="ew", **pad)
        ttk.Label(stf, text="Stream key").grid(row=2, column=0, sticky="w", **pad)
        self.ent_skey = ttk.Entry(stf, textvariable=self.v["stream_key"], show="•")
        self.ent_skey.grid(row=2, column=1, sticky="ew", **pad)
        self.var_showkey = tk.BooleanVar(value=False)
        ttk.Checkbutton(stf, text="Show", variable=self.var_showkey,
                        command=lambda: self.ent_skey.config(
                            show="" if self.var_showkey.get() else "•")).grid(row=2, column=2, **pad)
        sf2 = ttk.Frame(stf)
        sf2.grid(row=3, column=0, columnspan=3, sticky="w", padx=8, pady=4)
        ttk.Label(sf2, text="Video bitrate (kbit/s)").pack(side="left")
        self.sp_skbps = ttk.Spinbox(sf2, from_=500, to=50000, increment=500, width=7,
                                    textvariable=self.v["stream_kbps"])
        self.sp_skbps.pack(side="left", padx=(6, 16))
        ttk.Label(sf2, text="Stream size").pack(side="left")
        self.cb_sres = ttk.Combobox(sf2, textvariable=self.v["stream_res"], values=list(STREAM_RES),
                                    width=18, state="readonly")
        self.cb_sres.pack(side="left", padx=(6, 0))
        self.stream_widgets = [self.chk_stream, self.ent_surl, self.ent_skey, self.sp_skbps]
        ttk.Label(stf, foreground="gray", justify="left", wraplength=620,
                  text="Addresses: rtmp:// or rtmps:// (YouTube, Twitch, …; the key is added to the end), "
                       "srt:// or rtsp://. The stream carries one picture: the joined picture, or the "
                       "camera chosen in Controls for when the cameras are recorded separately. It has "
                       "its own encoder (constant bitrate, a key frame every 2 s) and the mix of the "
                       "microphones and system sound. The key is kept in your preset and hidden in "
                       "the log. If the server drops the connection, the recording stops too."
                  ).grid(row=4, column=0, columnspan=3, sticky="w", padx=8, pady=(0, 6))

        # ---- more outputs: one encode for everything, HLS, DASH, WebRTC, a virtual webcam
        mo = ttk.LabelFrame(ot, text="More outputs")
        mo.grid(row=2, column=0, sticky="ew", **pad)
        mo.columnconfigure(1, weight=1)
        self.mo_widgets = []

        def row_of(r, check, var_on, var_text=None, browse=False, width=None):
            c = ttk.Checkbutton(mo, text=check, variable=var_on)
            c.grid(row=r, column=0, sticky="w", **pad)
            ent = None
            if var_text is not None:
                ent = ttk.Entry(mo, textvariable=var_text)
                ent.grid(row=r, column=1, sticky="ew", **pad)
                if browse:
                    b = ttk.Button(mo, text="…", width=3, command=lambda e=var_text: self._pick_dir(e))
                    b.grid(row=r, column=2, **pad)
                    self.mo_widgets.append(b)
            self.mo_widgets += [c] + ([ent] if ent else [])
            return c, ent

        self.chk_one = ttk.Checkbutton(
            mo, text="Use ONE encode for the file and the live outputs (tee): half the CPU/GPU work, "
                     "the same picture everywhere", variable=self.v["one_encode"])
        self.chk_one.grid(row=0, column=0, columnspan=3, sticky="w", **pad)
        self.lbl_one_note = ttk.Label(mo, text="", foreground="#b45309", wraplength=640, justify="left")
        self.lbl_one_note.grid(row=1, column=0, columnspan=3, sticky="w", padx=24)
        _c, self.ent_hls = row_of(2, "HLS (folder)", self.v["hls_on"], self.v["hls_dir"], True)
        _c, self.ent_dash = row_of(3, "DASH (folder)", self.v["dash_on"], self.v["dash_dir"], True)
        hf2 = ttk.Frame(mo)
        hf2.grid(row=4, column=0, columnspan=3, sticky="w", padx=24, pady=2)
        ttk.Label(hf2, text="Segment length (s)").pack(side="left")
        self.sp_hlst = ttk.Spinbox(hf2, from_=1, to=10, width=4, textvariable=self.v["hls_time"])
        self.sp_hlst.pack(side="left", padx=(6, 18))
        self.chk_serve = ttk.Checkbutton(hf2, text="Serve the folders over HTTP, port",
                                         variable=self.v["serve_on"])
        self.chk_serve.pack(side="left")
        self.sp_port = ttk.Spinbox(hf2, from_=1024, to=65535, width=6, textvariable=self.v["serve_port"])
        self.sp_port.pack(side="left", padx=(6, 0))
        self.lbl_serve = ttk.Label(mo, text="", foreground="gray")
        self.lbl_serve.grid(row=5, column=0, columnspan=3, sticky="w", padx=24)
        _c, self.ent_whip = row_of(6, "WebRTC (WHIP)", self.v["whip_on"], self.v["whip_url"])
        wf = ttk.Frame(mo)
        wf.grid(row=7, column=0, columnspan=3, sticky="ew", padx=24, pady=2)
        wf.columnconfigure(1, weight=1)
        ttk.Label(wf, text="Bearer token").grid(row=0, column=0, sticky="w")
        self.ent_wtok = ttk.Entry(wf, textvariable=self.v["whip_token"], show="•")
        self.ent_wtok.grid(row=0, column=1, sticky="ew", padx=(6, 0))
        self.lbl_whip = ttk.Label(mo, text="", foreground="#b45309", wraplength=640, justify="left")
        self.lbl_whip.grid(row=8, column=0, columnspan=3, sticky="w", padx=24)
        self.chk_vcam = ttk.Checkbutton(mo, text="Virtual webcam", variable=self.v["vcam_on"])
        self.chk_vcam.grid(row=9, column=0, sticky="w", **pad)
        vf = ttk.Frame(mo)
        vf.grid(row=9, column=1, columnspan=2, sticky="ew", **pad)
        self.cb_vcam = ttk.Combobox(vf, textvariable=self.v["vcam_dev"], width=38)
        self.cb_vcam.pack(side="left")
        ttk.Button(vf, text="Rescan", command=self._refresh_vcams).pack(side="left", padx=(6, 0))
        self.lbl_vcam = ttk.Label(mo, text="", foreground="gray", wraplength=640, justify="left")
        self.lbl_vcam.grid(row=10, column=0, columnspan=3, sticky="w", padx=24, pady=(0, 6))
        self.mo_widgets += [self.chk_one, self.sp_hlst, self.chk_serve, self.sp_port, self.ent_wtok,
                            self.chk_vcam, self.cb_vcam]
        self._refresh_vcams()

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
        self._build_presets_tab(tabs["presets"])

        # ================= Controls, always visible under the tabs
        cf = ttk.Frame(self)
        cf.grid(row=2, column=0, sticky="ew", padx=12, pady=8)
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
        ttk.Separator(self, orient="horizontal").grid(row=3, column=0, sticky="ew")
        bar = ttk.Frame(self, style="Status.TFrame", padding=(14, 7))
        bar.grid(row=4, column=0, sticky="ew")
        self.lbl_status = ttk.Label(bar, text="Idle", style="Status.TLabel")
        self.lbl_status.pack(side="left")
        self.lbl_saved = ttk.Label(bar, text="", style="StatusMuted.TLabel")
        self.lbl_saved.pack(side="right")

        # (no geometry call anywhere: the first size follows from the widgets, and where the
        # window goes, and where it comes back after the tray, is up to the desktop)

    # ------------------------------------------------------------ helpers
    def _callback_error(self, exc, val, tb):
        import traceback
        text = "".join(traceback.format_exception(exc, val, tb))
        try:
            self._log("Internal error (please report):\n" + text)
        except Exception:
            pass
        sys.stderr.write(text)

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
        wh = res_wh(self.v["res"].get())
        if wh is None:  # Auto: the size of what is shared (a screen or a window)
            step = 8 if self.src_kind() == "wayland" else 2  # (Wayland frames: width in 8s)
            ow = max(step, cw - cw % step)
            oh = max(2, int(round(ow * ch / cw)))
            return ow, oh - oh % 2
        ow = wh[0] - wh[0] % 2
        oh = int(round(ow * ch / cw))
        return ow, oh - oh % 2

    def _box(self):
        """Size of the picture asked of ffmpeg for the preview: the preview area, within limits."""
        w, h = self._box_size
        return (min(PREVIEW_CAP[0], max(PREVIEW_MIN[0], w)),
                min(PREVIEW_CAP[1], max(PREVIEW_MIN[1], h)))

    def _preview_dims(self):
        if self._solo is not None and self._solo > 0:
            return preview_size(self._solo_size, self._box())
        if self.v["layout"].get() == LAYOUT_BG and self._solo is None:
            return preview_size("%dx%d" % self._bg_size(), self._box())
        if self.src_kind() == "camera":
            return preview_size(self.v["res"].get(), self._box())
        return preview_size("%dx%d" % self.screen_out(), self._box())

    def _on_box_resize(self, event):
        """The preview area changed size (window resized): after it settles, restart a running
        live preview so ffmpeg delivers pictures of the new size."""
        size = (max(1, event.width), max(1, event.height))
        if event.widget is self.preview_box:
            self._main_box = size
            if self._pv_win:  # the picture is in its own window: that one sets the size
                return
        self._box_size = size
        if self._box_after:
            self.after_cancel(self._box_after)
        self._box_after = self.after(600, self._box_settled)

    # ---- one preview window per camera
    def detach_menu_items(self):
        """(key, text) of the menu of the detach button: the preview, then each camera when two or
        more cameras are in use. key is "preview" or the camera number."""
        items = [("preview", "Attach preview" if self._pv_win else "Detach preview")]
        ids = self._ctl_ids()
        if len(ids) >= 2:
            items += [(i, ("Attach" if i in self.cam_win else "Detach") + f" camera {i + 1}")
                      for i in ids]
        return items

    def _detach_menu(self):
        field, fg, _border, _dark = self.log_colors
        menu = tk.Menu(self, tearoff=0, bg=field, fg=fg, bd=0, relief="flat",
                       activebackground="#3584e4", activeforeground="#ffffff")
        for key, text in self.detach_menu_items():
            menu.add_command(label=text, command=(
                self.toggle_detach if key == "preview" else (lambda i=key: self.toggle_cam_window(i))))
        b = self.btn_detach_more
        try:
            menu.tk_popup(b.winfo_rootx(), b.winfo_rooty() + b.winfo_height())
        finally:
            menu.grab_release()

    def _refresh_cam_buttons(self):
        """Close the window of a camera that is no longer in use."""
        ids = self._ctl_ids()
        for i in list(self.cam_win):
            if i not in ids or len(ids) < 2:
                self._close_cam_window(i, restart=False)

    def toggle_cam_window(self, i):
        if i in self.cam_win:
            self._close_cam_window(i)
            return
        win = tk.Toplevel(self)
        win.title(f"ffrec – camera {i + 1}")
        box = tk.Frame(win, width=480, height=300, bg="#111111")
        box.pack(fill="both", expand=True)
        box.pack_propagate(False)
        label = tk.Label(box, text="Preview off", bg="#111111", fg="#8a8a8a", bd=0)
        label.place(relx=0.5, rely=0.5, anchor="center")
        info = {"win": win, "label": label, "box": box, "size": (480, 300), "after": None}
        self.cam_win[i] = info
        box.bind("<Configure>", lambda e, i=i: self._on_cam_box(i, e))
        win.protocol("WM_DELETE_WINDOW", lambda i=i: self._close_cam_window(i))
        if self.proc or self.test_proc:
            label.config(text="Shown from the next preview or recording")
        self._cam_windows_changed()

    def _close_cam_window(self, i, restart=True):
        info = self.cam_win.pop(i, None)
        if info:
            if info.get("after"):
                try:
                    self.after_cancel(info["after"])
                except (ValueError, tk.TclError):
                    pass
            try:
                info["win"].destroy()
            except tk.TclError:
                pass
        self._cam_photos.pop(i, None)
        if restart:
            self._cam_windows_changed()

    def _on_cam_box(self, i, event):
        info = self.cam_win.get(i)
        if not info:
            return
        info["size"] = (max(1, event.width), max(1, event.height))
        if info.get("after"):
            self.after_cancel(info["after"])
        info["after"] = self.after(600, lambda: self._cam_box_settled(i))

    def _cam_box_settled(self, i):
        info = self.cam_win.get(i)
        if not info:
            return
        info["after"] = None
        sz = self._cam_sizes.get(i)
        if sz and self.preview_proc and not self.proc and not self.test_proc:
            w, h = self._cam_tap_size(i)
            if abs(w - sz[0]) > 0.05 * sz[0] or abs(h - sz[1]) > 0.05 * sz[1]:
                self._restart_preview()

    def _cam_windows_changed(self):
        """A window was opened or closed: a running live preview restarts to feed it."""
        if self.preview_proc and not self.proc and not self.test_proc:
            self._restart_preview()

    def _cam_tap_size(self, i):
        """Size of the picture ffmpeg makes for camera i's window (that camera's proportions)."""
        if i == 0:
            res = self.v["res"].get() if self.src_kind() == "camera" else "%dx%d" % self.screen_out()
        else:
            res = self.xcam[i - 1]["res"].get()
            if "x" not in str(res):
                modes = self._modes_for(self._path_of(i))
                res = max(modes, key=lambda m: int(m.split("x")[0]) * int(m.split("x")[1]))
        bw, bh = self.cam_win[i]["size"]
        return preview_size(res, (min(PREVIEW_CAP[0], max(PREVIEW_MIN[0], bw)),
                                  min(PREVIEW_CAP[1], max(PREVIEW_MIN[1], bh))))

    def _prepare_cam_taps(self):
        """Before starting ffmpeg: one pipe for each camera that has its own window."""
        self._close_cam_taps()
        ids = self._ctl_ids()
        if len(ids) < 2:
            return
        for i in ids:
            if i in self.cam_win:
                r, w = os.pipe()
                self._cam_taps[i] = {"fd": w, "rfd": r, "size": self._cam_tap_size(i)}

    def _close_cam_taps(self):
        for t in self._cam_taps.values():
            for k in ("fd", "rfd"):
                if t.get(k) is not None:
                    try:
                        os.close(t[k])
                    except OSError:
                        pass
        self._cam_taps = {}

    def _spawn_taps(self):
        """(pass_fds, after-spawn function) for the pipes made by _prepare_cam_taps."""
        return tuple(t["fd"] for t in self._cam_taps.values())

    def _attach_cam_readers(self):
        """After ffmpeg started: close our copy of the write ends, read the pictures."""
        for i, old in list(self._cam_readers.items()):
            try:
                old.stream.close()
            except Exception:
                pass
        self._cam_readers = {}
        for i, t in self._cam_taps.items():
            try:
                os.close(t["fd"])
            except OSError:
                pass
            t["fd"] = None
            rd = FrameReader(os.fdopen(t["rfd"], "rb"), *t["size"])
            t["rfd"] = None
            rd.start()
            self._cam_readers[i] = rd
            if i in self.cam_win:
                self.cam_win[i]["label"].config(image="", text="Starting camera…")
        self._cam_sizes = {i: t["size"] for i, t in self._cam_taps.items()}
        self._cam_taps = {}

    def _tick_cam_windows(self):
        for i, rd in list(self._cam_readers.items()):
            info = self.cam_win.get(i)
            if not info:
                continue
            frame = rd.take()
            if frame is None:
                continue
            try:
                photo = tk.PhotoImage(data=b"P6 %d %d 255\n" % (rd.w, rd.h) + frame, format="PPM")
                bw, bh = info["size"]
                z, sub = rational_scale(min(bw / rd.w, bh / rd.h))
                if z != 1:
                    photo = photo.zoom(z)
                if sub != 1:
                    photo = photo.subsample(sub)
                self._cam_photos[i] = photo
                info["label"].config(image=photo, text="")
            except tk.TclError:
                pass

    def _browse_bg(self):
        path = filedialog.askopenfilename(
            title="Background image",
            filetypes=[("Pictures", "*.png *.jpg *.jpeg *.webp *.bmp *.gif"), ("All files", "*.*")])
        if path:
            self.v["bg_image"].set(path)

    def toggle_detach(self):
        """Move the live picture into its own resizable window, or back into the tab."""
        if self._pv_win:
            self._attach_preview()
            return
        win = tk.Toplevel(self)
        win.title("ffrec preview")
        box = tk.Frame(win, width=640, height=400, bg="#111111")
        box.pack(fill="both", expand=True)
        box.pack_propagate(False)
        label = tk.Label(box, text="Preview off", bg="#111111", fg="#8a8a8a", bd=0)
        label.place(relx=0.5, rely=0.5, anchor="center")
        box.bind("<Configure>", self._on_box_resize)
        win.protocol("WM_DELETE_WINDOW", self._attach_preview)
        self._pv_win, self._pv_label_d, self._pv_box_d = win, label, box
        self.preview_label.config(image="", text="The preview is in its own window.")
        self.btn_detach.config(text="⧈ Attach preview")
        self._box_size = (640, 400)
        self._photo = None
        label.config(text="Preview off" if not self.preview_proc else "Starting camera…")
        if self.preview_proc or self.proc or self.test_proc:
            self._box_after = self.after(600, self._box_settled)

    def _attach_preview(self):
        win, self._pv_win, self._pv_label_d = self._pv_win, None, None
        if win:
            try:
                win.destroy()
            except tk.TclError:
                pass
        self.btn_detach.config(text="⧉ Detach preview")
        self._box_size = self._main_box
        self._photo = None
        self.preview_label.config(image="", text="Preview off" if not (
            self.preview_proc or self.proc or self.test_proc) else "Starting camera…")
        if self.preview_proc or self.proc or self.test_proc:
            self._box_after = self.after(600, self._box_settled)

    def _box_settled(self):
        self._box_after = None
        r = self.frame_reader
        if self.preview_proc and not self.proc and not self.test_proc and r:
            pw, ph = self._preview_dims()
            if abs(pw - r.w) > 0.05 * r.w or abs(ph - r.h) > 0.05 * r.h:
                self._restart_preview()

    # ---- additional cameras and microphones
    def _camera_labels(self):
        """Names of the real cameras (screens cannot be an additional camera)."""
        return [l for l, pth in self.cam_map.items() if not str(pth).startswith("screen:")]

    def extra_cams(self):
        """Device paths of the enabled additional cameras (no duplicates, no screens)."""
        if self._solo is not None:
            return []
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
        if self._solo is not None:
            return []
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
        if self._solo is not None:
            return []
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

    def audio_plan(self, v, ids, n, separate, tracks, test, any_audio, akeys):
        """Which sound goes where: a list of source keys ('mix', 'mic', 'sys', 'x0'..) for every
        output file ([[...]] for one file). A joined picture always gets the mix; with separate files
        every file gets what its camera's Audio choice says, and with video tracks every camera
        whose choice is not None adds a sound track."""
        self._plan_cams = []
        if not any_audio:
            return [[] for _ in range(n if separate else 1)]

        def choice(k):
            key = AUDIO_KEYMAP.get(self.v[AUD_KEYS[min(ids[k], 3)]].get())
            return key if (key == "mix" or key in akeys) else None

        if tracks:
            if test:
                self._plan_cams = [0]
                return [["mix"]]
            picks = [(k, choice(k)) for k in range(n)]
            picks = [(k, key) for k, key in picks if key]
            self._plan_cams = [ids[k] for k, _key in picks]
            return [[key for _k, key in picks]]
        if separate:
            plan = [[] for _ in range(n)]
            for k in range(n):
                key = "mix" if (test and k == 0) else (None if test else choice(k))
                plan[k] = [key] if key else []
            return plan
        return [["mix"]]

    def _audio_title(self, cam, key):
        what = {"mix": "mix of all sources", "mic": "microphone 1", "sys": "system sound",
                "x0": "microphone 2", "x1": "microphone 3", "x2": "microphone 4"}
        return f"Camera {cam + 1} sound ({what.get(key, key)})"

    @staticmethod
    def _mic_delay_s(v):
        try:
            return max(0, min(5000, int(v["mic_delay"]))) / 1000.0
        except (TypeError, ValueError, tk.TclError):
            return 0.0

    def _sys_wanted(self):
        """True when a camera in use takes the system sound as its sound source."""
        for i in range(4):
            if i > 0 and not self.xcam[i - 1]["on"].get():
                continue
            if self.v[AUD_KEYS[i]].get() == "System sound":
                return True
        return False

    def _sound_choices(self):
        """What a camera's Sound box offers: only the microphones ticked in the Audio tab."""
        out = ["None", "Mix of all sources"]
        if self.v["audio"].get():
            out.append("Microphone 1")
        out += [f"Microphone {i + 2}" for i, r in enumerate(self.xmic) if r["on"].get()]
        return out + ["System sound"]

    def _aud_label(self, choice):
        """What the Sound box shows for a choice: microphones carry their real name."""
        m = re.fullmatch(r"Microphone (\d)", choice)
        if not m:
            return choice
        n = int(m.group(1))
        try:
            if n == 1:
                name = self.v["asource"].get()
            else:
                name = self.xmic[n - 2]["src"].get()
        except (IndexError, tk.TclError):
            name = ""
        return f"Mic {n}: {name}" if name else choice

    def _aud_picked(self, i):
        shown = self.aud_disp[i].get()
        for ch in self._sound_choices():
            if self._aud_label(ch) == shown:
                self.v[AUD_KEYS[i]].set(ch)
                return

    def _refresh_sound_lists(self, *_a):
        vals = self._sound_choices()
        labels = [self._aud_label(c) for c in vals]
        for i, cb in enumerate(self.cb_cam_audio):
            cb["values"] = labels
            if self.v[AUD_KEYS[i]].get() not in vals:
                self.v[AUD_KEYS[i]].set("None")  # that microphone was unticked
            self.aud_disp[i].set(self._aud_label(self.v[AUD_KEYS[i]].get()))

    def _sync_monitor(self, *_a):
        want = self._sys_wanted()
        if bool(self.v["monitor"].get()) != want:
            self.v["monitor"].set(want)

    def extra_mic_delays(self):
        """Seconds each enabled additional microphone is held back (same order as extra_mics)."""
        if self._solo is not None:
            return []
        out = []
        for row in self.xmic:
            if not row["on"].get():
                continue
            try:
                out.append(max(0, min(5000, int(row["delay"].get()))) / 1000.0)
            except (tk.TclError, ValueError):
                out.append(0.0)
        return out

    def _modes_for(self, path):
        if path == self.cam_path() and self.src_kind() == "camera":
            return self.modes
        if path not in self._modes_cache:
            self._modes_cache[path] = detect_modes(path) or dict(DEFAULT_MODES)
        return self._modes_cache[path]

    def _on_move(self, key, label, value, quiet=False):
        pct = int(round(float(value) / 5.0) * 5)
        label.config(text=f"{pct}%")
        if not quiet and self.v[key].get() != pct:
            self.v[key].set(pct)

    def _move_reset(self, i):
        for keys, sc in zip((MX_KEYS, MY_KEYS), self.sc_move[i]):
            self.v[keys[i]].set(0)
            sc.set(0)

    def _make_swatch(self, parent, key):
        """A coloured square that shows (and opens the chooser for) one camera's box colour."""
        lab = tk.Label(parent, width=3, relief="solid", bd=1, cursor="hand2")
        self.swatches.append((key, lab))

        def paint(*_):
            try:
                lab.config(bg=self.v[key].get())
            except tk.TclError:
                pass
        self.v[key].trace_add("write", paint)
        lab.bind("<Button-1>", lambda e: self._pick_color(key))
        paint()
        return lab

    def _pick_color(self, key):
        from tkinter import colorchooser
        picked = colorchooser.askcolor(color=self.v[key].get(), parent=self,
                                       title="Box colour")[1]
        if picked and re.fullmatch(r"#[0-9a-fA-F]{6}", picked):
            self.v[key].set(picked.lower())
            if key in BOX_KEYS:
                self._box_touch(BOX_KEYS.index(key))

    def _vdelay(self, idx):
        """Seconds the video source idx (0 = main) is held back."""
        try:
            return max(0, min(5000, int(self.v[VDELAY_KEYS[min(idx, 3)]].get()))) / 1000.0
        except (tk.TclError, ValueError):
            return 0.0

    def _box_touch(self, idx):
        """The user chose this box by hand: the automatic default no longer applies to it."""
        t = set(self.v["box_touched"].get().split(","))
        t.add(str(idx))
        self.v["box_touched"].set(",".join(sorted(x for x in t if x)))

    def _auto_box(self):
        """A shared desktop gets no box unless one was asked for; cameras keep the 'Solid' default."""
        if "0" in self.v["box_touched"].get().split(","):
            return
        want = "None" if self._kind_of(0) != "camera" else "Solid"
        if self.v["box_s1"].get() in ("Solid", "None") and self.v["box_s1"].get() != want:
            self.v["box_s1"].set(want)

    def _shape_of(self, idx):
        return self.v[SHAPE_KEYS[min(idx, 3)]].get()

    def _deco_on(self, idx):
        """Is the look (shape, box) of a picture that is not part of a joined picture wanted? Not
        until the user chose one: a shape, or a box style/colour/size by hand."""
        if self._shape_of(idx) != "Rectangle":
            return True
        return (str(min(idx, 3)) in self.v["box_touched"].get().split(",")
                and self.v[BOXS_KEYS[min(idx, 3)]].get() != "None")

    def _deco(self, src, dst, idx, w, h, fps, k=1.0):
        """Filter chains giving the picture [src] (exactly w x h) the shape and box of camera idx, as
        [dst]. Returns (chains, (w, h) of the result: a circle is cut to its middle square)."""
        shape = self._shape_of(idx)
        tag = f"d{dst}"
        if shape == "Rectangle":
            box = self.box_filter(idx, w, h, k)
            return [f"[{src}]{box or 'null'}[{dst}]"], (w, h)
        parts = []
        if shape == "Circle":
            w = h = _even(min(w, h))
            parts.append(f"crop={w}:{h}")
        parts += ["format=yuv420p", "setsar=1"]
        style = self.v[BOXS_KEYS[min(idx, 3)]].get()
        colour = self.v[BOX_KEYS[min(idx, 3)]].get()
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", colour):
            colour = "#ffffff"
        fc = [f"[{src}]" + ",".join(parts) + f"[p{tag}]"]
        chain, last = shape_masks(tag, shape, w, h, self._border_px(idx, w, h, k), fps, colour[1:],
                                  alpha=0.4 if style == "Transparent" else 1.0,
                                  outline=style != "None", corner=self._corner_of(idx))
        fc += chain
        fc.append(f"color=c=black:s={w}x{h}:r={fps}[bk{tag}]")
        fc.append(f"[bk{tag}][{last}]overlay=0:0:shortest=1,format=yuv420p[{dst}]")
        return fc, (w, h)

    def _pv_one(self, idx, pre, pw, ph, rec_w):
        """filter_complex for a preview of one picture [0:v]: `pre` (flip, zoom, scale to pw x ph)
        and then its shape and box, the border sized as in a recording rec_w wide."""
        fc = [f"[0:v]{pre}[b0]"]
        chains, _sz = self._deco("b0", "m0", idx, _even(pw), _even(ph), PREVIEW_FPS,
                                 k=pw / float(max(1, rec_w)))
        fc += chains
        fc.append(self._pv_tail("m0", pw, ph))
        return ["-filter_complex", ";".join(fc), "-map", "[vp]", "-f", "rawvideo", "pipe:1"]

    def _pv_tail(self, label, pw, ph):
        """Last steps of a preview picture: any size, fitted into the preview's pw x ph."""
        return (f"[{label}]fps={PREVIEW_FPS},scale={pw}:{ph}:force_original_aspect_ratio=decrease,"
                f"pad={pw}:{ph}:(ow-iw)/2:(oh-ih)/2:black,format=rgb24[vp]")

    def _show_layout_groups(self, lay):
        """The Background image group only with that layout; the places grid only with
        picture-in-picture (the sliders that move a camera inside its cell also serve the
        background layout, so that layout keeps the group, without the grid)."""
        if lay == LAYOUT_BG:
            self.grp_bg.grid()
        else:
            self.grp_bg.grid_remove()
        if lay in (LAYOUT_PIP, LAYOUT_BG):
            self.grp_pip.grid()
            pip = lay == LAYOUT_PIP
            for w in [self.pip_gl] + list(self.pos_cols.values()):
                if pip:
                    w.grid()
                else:
                    w.grid_remove()
            self.grp_pip.config(text="Picture-in-picture places / position inside the cell" if pip
                                else "Position inside the cell")
            self.pip_note.config(text=(
                "One camera can fill the picture; the others sit on it as small insets. Two cameras "
                "cannot share a place. The sliders move a camera inside its place." if pip else
                "The sliders move a camera inside its cell of the table."))
        else:
            self.grp_pip.grid_remove()

    def _corner_of(self, idx):
        try:
            return round(max(ROUND_MIN, min(ROUND_MAX, float(self.v[ROUND_KEYS[min(idx, 3)]].get()))), 2)
        except (tk.TclError, ValueError):
            return DEFAULTS["round1"]

    def _border_px(self, idx, cw, ch, k=1.0):
        """Border thickness in pixels of camera idx: its own number, or automatic by the size.
        k scales a chosen size for a smaller picture (the preview)."""
        txt = self.v[BSIZE_KEYS[min(idx, 3)]].get()
        if txt in BSIZES and txt != "Auto":
            return max(1, int(round(int(txt) * k)))
        return max(3, min(8, int(round(min(cw, ch) / 90))))

    def _move_frac(self, idx):
        """Where an inset sits inside its place, as fractions -1..1 of the room it has there
        (0 = centred, +-1 = against the edge of the place)."""
        try:
            fx = max(-100, min(100, int(self.v[MX_KEYS[min(idx, 3)]].get()))) / 100.0
            fy = max(-100, min(100, int(self.v[MY_KEYS[min(idx, 3)]].get()))) / 100.0
        except (tk.TclError, ValueError):
            return 0.0, 0.0
        return fx, fy

    def box_filter(self, idx, cw, ch, k=1.0):
        """drawbox for the picture of camera number idx (0 = main); '' for 'None'."""
        style = self.v[BOXS_KEYS[min(idx, 3)]].get()
        if style == "None":
            return ""
        c = self.v[BOX_KEYS[min(idx, 3)]].get()
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", c):
            c = "#ffffff"
        alpha = "@0.4" if style == "Transparent" else ""
        t = self._border_px(idx, cw, ch, k)
        return f"drawbox=x=0:y=0:w=iw:h=ih:color=0x{c[1:]}{alpha}:t={t}"

    # ---- picture-in-picture places: one 3x3 grid per camera, no two cameras on the same place
    def _pos_of(self, idx):
        return self.v[POS_KEYS[min(idx, 3)]].get()

    def _pip_n(self):
        try:
            return int(self.v["pip_grid"].get()[0])
        except (ValueError, IndexError):
            return 3

    def _build_pos_grids(self):
        """One n x n grid of places (plus 'Full picture') for each camera."""
        n = self._pip_n()
        cw, chh = {2: (84, 36), 3: (50, 32), 4: (48, 30), 5: (38, 26)}[n]  # a cell, in pixels
        if not hasattr(self, "_pip_blank"):
            self._pip_blank = tk.PhotoImage(width=1, height=1)  # makes width/height count pixels
        xfont = tkfont.Font(family="TkDefaultFont", size=-(chh - 2), weight="bold")
        self._pip_xfont = xfont
        for c, col in self.pos_cols.items():
            for w in col.winfo_children():
                w.destroy()
            ttk.Label(col, text=f"Camera {c + 1}").pack()
            grid = tk.Frame(col, bg=BG)
            grid.pack(pady=(4, 4))
            btns = {}
            for r in range(n):
                for k in range(n):
                    code = f"{r},{k}"
                    b = tk.Button(grid, image=self._pip_blank, compound="center", width=cw,
                                  height=chh, relief="flat", bd=0, text="", font=xfont, padx=0,
                                  pady=0, disabledforeground="#aab0ba",
                                  command=lambda i=c, q=code: self._set_pos(i, q))
                    b.grid(row=r, column=k, padx=2, pady=2)
                    btns[code] = b
            full = tk.Button(col, text="Full picture", relief="flat", bd=0, padx=8, pady=2,
                             command=lambda i=c: self._set_pos(i, "full"))
            full.pack(fill="x")
            btns["full"] = full
            self.pos_btns[c] = btns

    def _pip_grid_changed(self):
        """A different grid: every camera keeps the matching place, then clashes are resolved."""
        n, old = self._pip_n(), self._pip_prev
        if n == old:
            return
        self._pip_prev = n
        self._fixing_pos = True
        try:
            for k in POS_KEYS:
                self.v[k].set(pip_code(self.v[k].get(), n, old) or "full")
        finally:
            self._fixing_pos = False
        self._build_pos_grids()
        self._extras_changed()

    def _fix_positions(self):
        """Give every camera in use a place of its own (the first free one when it is taken)."""
        if getattr(self, "_fixing_pos", False):
            return
        self._fixing_pos = True
        try:
            used = set()
            for idx in self._ctl_ids():
                code = pip_code(self._pos_of(idx), self._pip_n(), self._pip_n())
                if code is None or code in used:
                    code = "full" if ("full" not in used and idx == 0) else next(
                        (q for q in pip_order(self._pip_n()) if q not in used), "full")
                if code != self._pos_of(idx):
                    self.v[POS_KEYS[idx]].set(code)
                used.add(code)
        finally:
            self._fixing_pos = False

    def _set_pos(self, idx, code):
        taken = {self._pos_of(i) for i in self._ctl_ids() if i != idx}
        if code in taken or idx not in self._ctl_ids():
            return
        self.v[POS_KEYS[idx]].set(code)

    def _refresh_pos_buttons(self, enabled):
        ids = self._ctl_ids()
        for idx, btns in self.pos_btns.items():
            mine = self._pos_of(idx)
            others = {self._pos_of(i) for i in ids if i != idx}
            used = idx == 0 or bool(self.xcam[idx - 1]["on"].get())  # is this camera in use at all?
            active = enabled and used
            for code, b in btns.items():
                cell = code != "full"
                if not used:  # a camera that is not selected shows no place at all
                    b.config(bg=DISABLED_BG, activebackground=DISABLED_BG, fg=DISABLED_FG,
                             state="disabled", **({"text": ""} if cell else {}))
                elif code == mine:
                    b.config(bg=ACCENT, activebackground=ACCENT, fg="#ffffff",
                             state="normal" if active else "disabled", **({"text": ""} if cell else {}))
                elif code in others:  # taken by another camera: crossed out
                    b.config(bg=BG, activebackground=BG, fg="#aab0ba",  # the window's colour
                             state="disabled", **({"text": "✕"} if cell else {}))
                elif not active:
                    b.config(bg=DISABLED_BG, activebackground=DISABLED_BG, fg=DISABLED_FG,
                             state="disabled", **({"text": ""} if cell else {}))
                else:
                    b.config(bg=BTN, activebackground=BTN_HOVER, fg=TEXT, state="normal",
                             **({"text": ""} if cell else {}))

    def _on_xgain(self, row, label, value):
        pct = int(round(float(value) / 5.0) * 5)
        if row["gain"].get() != pct:
            row["gain"].set(pct)
        label.config(text=f"{pct}%")

    def _resolve_duplicates(self):
        """One device cannot be two inputs. A ticked camera that is the same device as the main
        one (or as another ticked camera) is switched to a free camera, or unticked when there
        is none; this is said in the log instead of silently dropping the camera."""
        if getattr(self, "_resolving", False):
            return
        self._resolving = True
        try:
            labels = self._camera_labels()
            path_of = lambda lab: self.cam_map.get(lab, lab)
            used = {self.cam_path()}
            for i, row in enumerate(self.xcam):
                if not row["on"].get():
                    continue
                if path_of(row["dev"].get()) in used:
                    claimed = set(used) | {path_of(r["dev"].get()) for j, r in enumerate(self.xcam)
                                           if r["on"].get() and j != i}
                    free = next((l for l in labels if path_of(l) not in claimed), None)
                    if free:
                        row["dev"].set(free)
                        self._log(f"Camera {i + 2} was the same device as another input; "
                                  f"switched to {free}.")
                    else:
                        row["on"].set(False)
                        self._log(f"Camera {i + 2} was the same device as another input and "
                                  f"there is no other camera: switched off.")
                        continue
                used.add(path_of(row["dev"].get()))
        finally:
            self._resolving = False

    def _extras_changed(self):
        if hasattr(self, "btn_detach_more"):
            self._refresh_cam_buttons()
        self._refresh_sound_lists()
        self._sync_monitor()
        self._resolve_duplicates()
        if (self.v["layout"].get() == LAYOUT_TRACKS and self.extra_cams()
                and self.v["container"].get() != "mkv"):
            self.v["container"].set("mkv")  # several video tracks need Matroska
            self._log("Layout 'Separate video tracks' needs the mkv container: switched to mkv.")
        self._fix_positions()
        self._refresh_ctl_list()
        self._refresh_state()
        if self.preview_proc and not self.proc and not self.test_proc:
            self._schedule_preview_restart()

    def _fill_cam_modes(self, i, fps_only=False):
        """Fill the resolution and FPS lists of additional camera i from what it supports."""
        row, cb_res, cb_fps = self.xcam[i], self.xcam_res[i], self.xcam_fps[i]
        path = self._path_of(i + 1)
        if not path:
            return
        modes = self._modes_for(path)
        if not fps_only:
            cb_res["values"] = [AUTO] + list(modes)
            if row["res"].get() not in cb_res["values"]:
                row["res"].set(AUTO)
        rates = modes.get(row["res"].get())
        cb_fps["values"] = [AUTO] + [str(f) for f in (rates or [])]
        if row["fps"].get() not in cb_fps["values"]:
            row["fps"].set(AUTO)

    def _detect_modes(self):
        if self.src_kind() != "camera":
            cw, ch, _x, _y = self.screen_geom()
            self.modes = {r: [30, 60, 25, 15, 10, 5] for r in screen_sizes(cw, ch)}
            self._log(f"Screen source: {self.v['device'].get()}")
            self.cb_res["values"] = [AUTO] + list(self.modes)  # Auto = the size of the share
            if self.v["res"].get() not in self.cb_res["values"]:
                self.v["res"].set(AUTO)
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
        rates = self.modes.get(self.v["res"].get())
        if rates is None and self.src_kind() != "camera":  # Auto (the size of the share)
            rates = next(iter(self.modes.values()), [30, 15])
        fps_list = [str(f) for f in (rates or [30, 15])]
        self.cb_fps["values"] = fps_list
        if self.v["fps"].get() not in fps_list and fps_list:
            self.v["fps"].set(fps_list[0])

    # ---- effects: storage, chains, tests
    def _vfx_dict(self):
        try:
            d = json.loads(self.v["vfx"].get() or "{}")
            return d if isinstance(d, dict) else {}
        except (ValueError, tk.TclError):
            return {}

    WHOLE_LABEL = "Whole video (the complete layout)"

    def _fx_cam(self):
        """The target of the list on screen: a camera number (0-3) or "all" for the whole video."""
        t = getattr(self, "_fx_cam_idx", 0)
        if t == "all":
            return "all"
        try:
            return int(t)
        except (TypeError, ValueError):
            return 0

    def _fx_key(self):
        t = self._fx_cam()
        return "all" if t == "all" else str(min(t, 3))

    def _vfx_load(self):
        return self._vfx_dict().get(self._fx_key(), [])

    def _vfx_save(self, stack):
        d = self._vfx_dict()
        d[self._fx_key()] = stack
        self.v["vfx"].set(json.dumps(d))

    def _fx_targets(self):
        ids = self._ctl_ids()
        return [("all", self.WHOLE_LABEL)] + [(i, self._ctl_label(i)) for i in ids]

    def _fx_refresh_cams(self):
        if not hasattr(self, "cb_fxcam"):
            return
        tg = self._fx_targets()
        self.cb_fxcam["values"] = [l for _, l in tg]
        if self._fx_cam() not in [t for t, _ in tg]:
            self._fx_cam_idx = 0
            self.fx_video.reload()
        self.fx_cam_var.set(dict(tg)[self._fx_cam()])

    def _fx_cam_pick(self):
        for t, l in self._fx_targets():
            if l == self.fx_cam_var.get():
                self._fx_cam_idx = t
                break
        self.fx_video.reload()
        self._fx_changed()

    def _afx_load(self):
        try:
            d = json.loads(self.v["afx_" + self.afx_which.get()].get() or "[]")
            return d if isinstance(d, list) else []
        except (ValueError, tk.TclError):
            return []

    def _afx_save(self, stack):
        self.v["afx_" + self.afx_which.get()].set(json.dumps(stack))

    def _afx_switch(self):
        self.fx_sound.reload()

    def _fx_changed(self):
        if self.preview_proc and not self.proc and not self.test_proc:
            if getattr(self, "_fx_after", None):
                self.after_cancel(self._fx_after)
            self._fx_after = self.after(450, self._restart_preview)

    def _cam_size(self, i):
        try:
            if i == 0:
                wh = self.screen_out() if self.src_kind() != "camera" else res_wh(self.v["res"].get())
            else:
                wh = res_wh(self.xcam[i - 1]["res"].get())
        except Exception:
            wh = None
        return wh or (1920, 1080)

    def _cam_fx(self, i):
        """Filters of the picture effects of camera i ('' when none or when comparing)."""
        try:
            if self.v["fx_bypass"].get():
                return ""
            stack = self._vfx_dict().get(str(min(i, 3)))
        except tk.TclError:
            return ""
        if not stack:
            return ""
        w, h = self._cam_size(i)
        try:
            fps = int(float(self.v["fps"].get()))
        except (ValueError, tk.TclError):
            fps = 30
        return fx_chain(VFX, stack, {"w": w, "h": h, "fps": fps})

    def _whole_fx(self, w, h, fps=None):
        """Filters of the effects that act on the finished picture (the complete layout)."""
        try:
            if self.v["fx_bypass"].get():
                return ""
            stack = self._vfx_dict().get("all")
            fps = fps or int(float(self.v["fps"].get()))
        except (tk.TclError, ValueError):
            return ""
        return fx_chain(VFX, stack, {"w": int(w), "h": int(h), "fps": fps}) if stack else ""

    def _view_final(self, i):
        """The camera's own view plus the whole-video effects: for pictures that are the final
        picture all by themselves (one camera, or separate files)."""
        w, h = self._cam_size(i)
        return ",".join(p for p in (self._cam_view(i), self._whole_fx(w, h)) if p)

    def _wrap_whole(self, fc, ks, w, h, fps=None):
        """Put the whole-video effects after the finished picture(s) [m<k>] of the graph."""
        fx = self._whole_fx(w, h, fps)
        if not fx:
            return fc
        for k in ks:
            pat = re.compile(r"\[m%d\]" % k)
            fc = [pat.sub(f"[m{k}pre]", x) for x in fc]
            fc.append(f"[m{k}pre]{fx}[m{k}]")
        return fc

    def _mic_fx(self):
        try:
            if self.v["afx_bypass"].get():
                return ""
            return fx_chain(AFX, json.loads(self.v["afx_mic"].get() or "[]"))
        except (ValueError, tk.TclError):
            return ""

    def _master_fx(self):
        try:
            if self.v["afx_bypass"].get():
                return ""
            return fx_chain(AFX, json.loads(self.v["afx_master"].get() or "[]"))
        except (ValueError, tk.TclError):
            return ""

    def _atest_sources(self):
        names = list(self.mic_map) + ["System sound (what the computer is playing)"]
        self.cb_atest_src["values"] = names

    def _atest_input(self):
        label = self.atest_src.get()
        if label.startswith("System sound"):
            return ["-f", "pulse", "-i", default_monitor()], "the system sound"
        return ["-f", "pulse", "-i", self.mic_map.get(label, "default")], label

    def audio_test(self):
        """Step 1: record a few seconds from the chosen source; it is kept for steps 2 and 3."""
        if self.proc or self.test_proc:
            self.lbl_atest.config(text="Stop the recording first: the sound device is in use.", foreground="#b45309")
            return
        self._audio_stop()
        inputs, shown = self._atest_input()
        self.btn_atest.config(state="disabled")
        for b in (self.btn_aplay_o, self.btn_aplay_e):
            b.config(state="disabled")
        self.lbl_atest.config(text=f"Recording 5 seconds from {shown}: speak or play something now…",
                              foreground="#b45309")
        job = self._atest = {"done": False}

        def work():
            job["raw"], job["err"] = audio_record(inputs, 5)
            job["done"] = True
        threading.Thread(target=work, daemon=True).start()
        self.after(300, self._audio_test_poll)

    def _audio_test_poll(self):
        job = self._atest
        if not job.get("done"):
            self.after(300, self._audio_test_poll)
            return
        self.btn_atest.config(state="normal")
        if not job.get("raw"):
            self.lbl_atest.config(text="✖ " + job.get("err", "?"), foreground="#b91c1c")
            return
        for b in (self.btn_aplay_o, self.btn_aplay_e):
            b.config(state="normal")
        self.lbl_atest.config(text="Recorded. Press ▶ Original, or ▶ With the effects to hear them.",
                              foreground="gray")

    def _audio_filters(self):
        parts = [x for x in (self._mic_fx(), self._master_fx()) if x]
        return ",".join(parts)

    def _audio_play(self, which):
        raw = self._atest.get("raw")
        if not raw:
            return
        self._audio_stop()
        path = raw
        if which == "proc":
            filters = self._audio_filters()
            if not filters:
                self.lbl_atest.config(
                    text="No sound effect is switched on (or Compare is ticked): this is the same as the original.",
                    foreground="#b45309")
            res = audio_apply(raw, filters)
            if not res["ok"]:
                self.lbl_atest.config(text="✖ " + res["msg"], foreground="#b91c1c")
                return
            path = res["proc"]
            names = [AFX[x["f"]]["label"] for stack in (self._json_list("afx_mic"), self._json_list("afx_master"))
                     for x in stack if x.get("on") and x.get("f") in AFX]
            self.lbl_atest.config(text=("Applied: " + (", ".join(names) or "nothing") + ".   " + res["msg"]),
                                  foreground="gray")
        self._aplayer = audio_play(path)
        self.btn_astop.config(state="normal" if self._aplayer else "disabled")
        if not self._aplayer:
            self.lbl_atest.config(text="Nothing to play the sound with (ffplay or paplay is needed).",
                                  foreground="#b91c1c")

    def _json_list(self, key):
        try:
            d = json.loads(self.v[key].get() or "[]")
            return d if isinstance(d, list) else []
        except (ValueError, tk.TclError):
            return []

    def _audio_stop(self):
        p = getattr(self, "_aplayer", None)
        if p and p.poll() is None:
            p.terminate()
        self._aplayer = None
        if hasattr(self, "btn_astop"):
            self.btn_astop.config(state="disabled")

    def _pick_dir(self, var):
        d = filedialog.askdirectory(initialdir=var.get() or self.v["folder"].get())
        if d:
            var.set(d)

    def _refresh_vcams(self):
        found = list_loopbacks()
        self.vcam_map = {lbl: node for lbl, node in found}
        self.cb_vcam["values"] = list(self.vcam_map)
        cur = self.v["vcam_dev"].get()
        if found and cur not in self.vcam_map and cur not in [n for _l, n in found]:
            self.v["vcam_dev"].set(found[0][0])
        if found:
            self.lbl_vcam.config(text="The composed picture is sent to this device; pick it as the camera "
                                      "in Zoom, Meet, a browser, …")
        else:
            self.lbl_vcam.config(text="No virtual camera device found. Create one with: sudo modprobe "
                                      "v4l2loopback exclusive_caps=1 card_label=ffrec "
                                      "(package v4l2loopback-dkms), then press Rescan.")

    def _vcam_node(self):
        val = self.v["vcam_dev"].get().strip()
        return getattr(self, "vcam_map", {}).get(val, val)

    def _refresh_outputs(self, busy):
        for w in self.mo_widgets:
            try:
                w.state(["disabled"] if busy else ["!disabled"])
            except tk.TclError:
                pass
        v = self._values()
        op = self._out_plan(v, v["layout"] == LAYOUT_TRACKS and bool(self.extra_cams()), False, False) \
            if not busy else {"why": "", "share": False}
        want_one = bool(self.v["one_encode"].get())
        self.lbl_one_note.config(text=("Not used: " + op["why"]) if (want_one and op["why"] and not op["share"]) else "")
        if not have_muxer("whip"):
            self.lbl_whip.config(text="This ffmpeg has no WHIP output (needs ffmpeg 7.1 or newer), so "
                                      "WebRTC is not available here.")
            self.ent_whip.state(["disabled"])
            self.ent_wtok.state(["disabled"])
        else:
            self.lbl_whip.config(text="")
        if not have_muxer("dash"):
            self.ent_dash.state(["disabled"])
        if not have_muxer("v4l2"):
            self.chk_vcam.state(["disabled"])
        urls = []
        if self.v["serve_on"].get():
            if self.v["hls_on"].get():
                urls.append(f"http://localhost:{self.v['serve_port'].get()}/hls/index.m3u8")
            if self.v["dash_on"].get():
                urls.append(f"http://localhost:{self.v['serve_port'].get()}/dash/manifest.mpd")
        self.lbl_serve.config(text="Open: " + "   ".join(urls) if urls else "")

    def _lock_widgets(self, w, lock):
        for c in w.winfo_children():
            try:
                c.state(["disabled"] if lock else ["!disabled"])
            except (tk.TclError, AttributeError):
                pass
            self._lock_widgets(c, lock)

    def _maybe_post_encode(self):
        """After a raw recording: convert it with the chosen encoder."""
        if not (self.post_final and self.out_path and os.path.exists(self.out_path)):
            self.post_final = None
            return
        v = self._values()
        pv = dict(v, **v["post"], raw=False)
        raw, final = self.out_path, self.post_final
        self.post_final = None
        self.postjob = {"done": False, "pct": 0, "final": final}
        self.lbl_status.config(text="Encoding the recording… 0%")
        self.btn_start.config(state="disabled")
        threading.Thread(target=post_encode, args=(self.postjob, raw, final, pv), daemon=True).start()

    def _refresh_encoding(self):
        """Encoding page: what is available, what is used, which boxes matter."""
        busy = bool(self.proc or self.test_proc)
        if self._enc_locked:
            self._lock_widgets(self.enc_frame, False)
            self._enc_locked = False
        self._refresh_outputs(busy)
        v = self._values()
        if v.get("post"):
            v = dict(v, **v["post"])        # the page shows what will be used afterwards
        eng = v["engine"]
        raw_hw = bool(self.v["hw"].get())
        apis = [a for a, found in (("VAAPI", vaapi_codecs(v["vaapi_device"])), ("NVENC", nvenc_codecs()))
                if found and os.path.exists("/dev/dri" if a == "VAAPI" else "/dev/nvidiactl")]
        self.cb_hwapi["values"] = apis or list(HW_APIS)
        self.chk_hw.state(["!disabled"] if (apis and not busy) else ["disabled"])
        self.cb_hwapi.state(["!disabled", "readonly"] if (raw_hw and apis and not busy) else ["disabled"])
        self.chk_lp.state(["!disabled"] if (eng == "vaapi" and not busy) else ["disabled"])
        self.ent_vaapi.state(["!disabled"] if (raw_hw and self.v["hwapi"].get() == "VAAPI") else ["disabled"])
        quality = self.v["rc"].get() == RATE_MODES[0]
        self.sp_quality.state(["!disabled"] if (quality and not busy) else ["disabled"])
        self.sp_vkbps.state(["!disabled"] if (not quality and not busy) else ["disabled"])
        self.cb_preset.state(["!disabled", "readonly"] if (eng != "vaapi" and not busy) else ["disabled"])
        for w in (self.cb_codec, self.cb_rc):
            w.state(["!disabled", "readonly"] if not busy else ["disabled"])
        two_ok = (not quality) and eng == "sw" and v["codec"] != "AV1"
        self.chk_2pass.state(["!disabled"] if (two_ok and not busy) else ["disabled"])
        name = {"vaapi": VAAPI_ENCODERS, "nvenc": NVENC_ENCODERS}.get(eng, {}).get(v["codec"]) or sw_encoder(v["codec"])
        note = f"Encoding with {name} ({'GPU' if eng != 'sw' else 'CPU'})."
        if raw_hw and eng == "sw":
            note += (f" The {self.v['hwapi'].get()} hardware cannot encode {v['codec']} here: "
                     "the CPU does it.")
        self.lbl_enc_note.config(text=note)
        mode = self.v["capture"].get()
        self.lbl_capture.config(text={
            CAPTURE_MODES[0]: "Encoded as it is recorded, with the settings below. Allows live outputs.",
            CAPTURE_MODES[1]: "Nothing is encoded: the camera's own picture (MJPEG) is stored as it is, "
                              "or raw frames when the picture is edited (layouts, zoom, effects): raw "
                              "frames are enormous (1080p30 is about 90 MB/s) and sound is stored as PCM. "
                              "Written to .mkv. No live outputs.",
            CAPTURE_MODES[2]: "Recorded like the previous choice (light on the CPU), then converted with "
                              "the settings below when recording stops; the temporary raw file is deleted "
                              "when the conversion succeeds. No live outputs.",
        }.get(mode, ""))
        if mode == CAPTURE_MODES[1]:
            self._lock_widgets(self.enc_frame, True)
            self._enc_locked = True
        self.cb_capture.state(["disabled"] if busy else ["!disabled", "readonly"])
        cont = container_fix({"container": self.v["container"].get(), "codec": self.v["codec"].get(),
                              "acodec": self.v["acodec"].get()})
        self._enc_container_note = "; ".join(cont[3])

    def _refresh_state(self):
        self._refresh_encoding()
        mic = bool(self.v["audio"].get())
        mon = bool(self.v["monitor"].get())
        self.ent_asrc.state(["!disabled"] if mic else ["disabled"])
        self.cb_ab.state(["!disabled"] if (mic or mon) else ["disabled"])
        busy = bool(self.proc or self.test_proc)  # the audio mix is fixed once ffmpeg starts
        self.sc_mic.state(["!disabled"] if (mic and not busy) else ["disabled"])
        self.sp_mic_delay.state(["!disabled"] if (mic and not busy) else ["disabled"])
        self.chk_mic.state(["!disabled"] if not busy else ["disabled"])
        self.sc_mon.state(["!disabled"] if not busy else ["disabled"])
        self.chk_prev_all.state(["!disabled"] if self.v["layout"].get() in SPLIT_LAYOUTS else ["disabled"])
        for w in self.stream_widgets:
            w.state(["!disabled"] if not busy else ["disabled"])
        self.cb_sres.state(["!disabled", "readonly"] if not busy else ["disabled"])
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
            self.xmic_dl[i].state(["!disabled"] if (on and not busy) else ["disabled"])
        any_cam = any(r["on"].get() for r in self.xcam)
        lay = self.v["layout"].get()
        joined = (any_cam or lay == LAYOUT_BG) and lay not in SPLIT_LAYOUTS
        self.cb_layout.state(["!disabled", "readonly"] if not busy else ["disabled"])
        self._show_layout_groups(lay)
        bg_on = lay == LAYOUT_BG and not busy
        for w in (self.ent_bg, self.btn_bg_browse, self.btn_bg_clear, self.sp_bg_margin, self.sp_bg_gap):
            w.state(["!disabled"] if bg_on else ["disabled"])
        self.cb_bg_arr.state(["!disabled", "readonly"] if bg_on else ["disabled"])
        self.cb_bg_size.state(["!disabled", "readonly"] if bg_on else ["disabled"])
        for i in range(4):
            exists = i == 0 or bool(self.xcam[i - 1]["on"].get())
            on = not busy and exists  # the look of a picture can be set in every layout
            self.cb_boxstyle[i].state(["!disabled", "readonly"] if on else ["disabled"])
            self.sp_vdelay[i].state(["!disabled"] if (exists and not busy) else ["disabled"])
            self.btn_boxcolor[i].state(["!disabled"] if on else ["disabled"])
            self.cb_cam_audio[i].state(["!disabled", "readonly"] if (
                exists and not busy) else ["disabled"])
            self.cb_shape[i].state(["!disabled", "readonly"] if on else ["disabled"])
            self.cb_bsize[i].state(["!disabled", "readonly"] if on else ["disabled"])
            self.sp_round[i].state(["!disabled"] if (on and self.v[SHAPE_KEYS[i]].get()
                                                     == "Rounded rectangle") else ["disabled"])
            movable = on and joined and ((lay == LAYOUT_PIP and self._pos_of(i) != "full")
                              or (lay == LAYOUT_BG and (i == 0 or exists)))
            for sc in self.sc_move[i]:
                sc.state(["!disabled"] if movable else ["disabled"])
            self.btn_moverst[i].state(["!disabled"] if movable else ["disabled"])
        for i, row in enumerate(self.xcam):
            on = bool(row["on"].get()) and not busy
            self.xcam_res[i].state(["!disabled", "readonly"] if on else ["disabled"])
            self.xcam_fps[i].state(["!disabled", "readonly"] if on else ["disabled"])
        pip_on = lay == LAYOUT_PIP and any_cam and not busy
        self.cb_pipgrid.state(["!disabled", "readonly"] if pip_on else ["disabled"])
        try:
            self._refresh_pos_buttons(pip_on)
        except tk.TclError:
            pass
        tracks = any_cam and lay == LAYOUT_TRACKS
        self.cb_container.state(["disabled"] if (tracks or busy) else ["!disabled", "readonly"])
        self.lbl_container_note.config(
            text="mkv is required: one file with several video tracks" if tracks
            else getattr(self, "_enc_container_note", ""))
        if lay == LAYOUT_BG:
            self.lbl_multi_note.config(text=(
                "Background image layout: the cameras sit on the picture in a table (see the Layout "
                "tab). Camera 1 is the big one. " if any_cam else
                "Background image layout: camera 1 sits in the centre of the table on the picture "
                "(see the Layout tab). Tick Use on Camera 2, 3 or 4 to add more cameras. ") +
                "Cameras on the same USB controller share its bandwidth.")
        elif any_cam:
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
                        "(Auto resolution = the smallest camera mode that is not enlarged to fill "
                        "its box.) "
                        "inside its own box (colour and style per camera). Zoom, pan, flip, focus "
                        "and image settings are per camera: pick the camera under 'Controls for' "
                        "on the Preview tab.")
            self.lbl_multi_note.config(text=note + "  Cameras on the same USB controller share its "
                                       "bandwidth: if one fails with 'No space left on device', "
                                       "lower its resolution or FPS above or use another USB port.")
        else:
            self.lbl_multi_note.config(text="Tick Use on Camera 2, 3 or 4 to record more than one "
                                            "camera at the same time.")
        name = self._file_name()
        self.lbl_preview.config(text=f"→ {name}.{self._container()}")

    def _name_tokens(self):
        """{preset}, {cam1}..{cam4} and {mic1}..{mic4} for the file name; a camera or microphone
        that is not in use gives an empty text."""
        t = {"preset": clean_part(self.preset)}
        cams = {1: self.v["device"].get()}
        for k, row in enumerate(self.xcam):
            cams[k + 2] = row["dev"].get() if row["on"].get() else ""
        mics = {1: self.v["asource"].get() if self.v["audio"].get() else ""}
        for k, row in enumerate(self.xmic):
            mics[k + 2] = row["src"].get() if row["on"].get() else ""
        for n in range(1, 5):
            t[f"cam{n}"] = clean_part(cams.get(n, ""))
            t[f"mic{n}"] = clean_part(mics.get(n, ""))
        return t

    def _file_name(self):
        return render_name(self.v["template"].get(), self._res_label(), self.v["fps"].get(),
                           extra=self._name_tokens())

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
        for name in ("stream_key", "whip_token"):
            try:
                key = self.v[name].get().strip()
            except (tk.TclError, KeyError):
                key = ""
            if len(key) >= 3:
                text = text.replace(key, "****")  # never write a stream key or token in the log
        self.log.config(state="normal")
        self.log.insert("end", text.rstrip() + "\n")
        self.log.see("end")
        self.log.config(state="disabled")

    def _save_config(self):
        try:
            data = {}
            for k, var in self.v.items():
                try:
                    data[k] = var.get()
                except tk.TclError:  # e.g. a spinbox left empty or non-numeric
                    data[k] = DEFAULTS[k] if DEFAULTS[k] != "" else ""
            self._store_ctl()
            for k in PER_CAM_KEYS:  # the main camera's settings (the variables may show another)
                data[k] = self.cams[0]["cfg"][k]
            data["camcfg"] = json.dumps({str(i): {k: self.cams[i]["cfg"][k] for k in PER_CAM_KEYS}
                                         for i in range(1, 4)})
            data["xcams"] = json.dumps([{"on": bool(r["on"].get()), "dev": r["dev"].get(),
                                         "res": r["res"].get(), "fps": r["fps"].get()}
                                        for r in self.xcam])
            xm = []
            for r in self.xmic:
                try:
                    g = int(r["gain"].get())
                except (tk.TclError, ValueError):
                    g = 100
                try:
                    dl = int(r["delay"].get())
                except (tk.TclError, ValueError):
                    dl = 0
                xm.append({"on": bool(r["on"].get()), "src": r["src"].get(), "gain": g,
                           "delay": dl})
            data["xmics"] = json.dumps(xm)
            # only this preset's part of the file changes (the file is read again: it may have
            # been changed by preset actions meanwhile)
            store = load_store()
            store["presets"][self.preset] = data
            store["current"] = self.preset
            self.store = store
            save_store(store)
        except Exception:
            pass

    # ------------------------------------------------------------------ presets
    def _show_preset_name(self):
        self.lbl_preset.config(text="Current preset: " + shorten(self.preset, 90))

    def _build_presets_tab(self, pt):
        pt.columnconfigure(0, weight=1)
        pt.rowconfigure(1, weight=1)
        top = ttk.Frame(pt)
        top.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        top.columnconfigure(0, weight=1)
        ttk.Label(top, text="Presets keep a complete set of settings under a name.",
                  foreground="gray").grid(row=0, column=0, sticky="w")
        self.btn_newprof = ttk.Button(top, text="＋ Create new preset",
                                      command=self._preset_new)
        self.btn_newprof.grid(row=0, column=1, sticky="e")
        box = ttk.Frame(pt)
        box.grid(row=1, column=0, sticky="nsew")
        box.columnconfigure(0, weight=1)
        box.rowconfigure(0, weight=1)
        st = ttk.Style(self)
        st.configure("Prof.Treeview", rowheight=30, background=FIELD, fieldbackground=FIELD,
                     foreground=TEXT, bordercolor=BORDER)
        st.configure("Prof.Treeview.Heading", background=BG, foreground=TEXT)
        st.map("Prof.Treeview", background=[("selected", "#dbe7fd")],
               foreground=[("selected", TEXT)])
        self.prof_tree = ttk.Treeview(box, style="Prof.Treeview", columns=("name", "menu"),
                                      show="headings", selectmode="browse")
        self.prof_tree.heading("name", text="Preset", anchor="w")
        self.prof_tree.heading("menu", text="")
        self.prof_tree.column("name", anchor="w", stretch=True, minwidth=160)
        self.prof_tree.column("menu", anchor="center", width=56, stretch=False, minwidth=56)
        self.prof_tree.tag_configure("current", font=self._bold_font)
        sb = ttk.Scrollbar(box, orient="vertical", command=self.prof_tree.yview)
        self.prof_tree.configure(yscrollcommand=sb.set)
        self.prof_tree.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")
        self.prof_tree.bind("<Button-1>", self._prof_click)
        self.prof_tree.bind("<Double-Button-1>", self._prof_double)
        self.prof_tree.bind("<Return>", lambda e: self._preset_load())
        self.prof_tree.bind("<F2>", lambda e: self._prof_rename_selected())
        ttk.Label(pt, text="Double-click a preset to load it (the app restarts with it). "
                           "Click ⋮ for Rename, Clone and Delete.",
                  foreground="gray").grid(row=2, column=0, sticky="w", pady=(8, 0))
        self.prof_menu = tk.Menu(self, tearoff=0)
        self.prof_menu.add_command(label="Rename", command=self._prof_rename_selected)
        self.prof_menu.add_command(label="Clone", command=self._preset_clone)
        self.prof_menu.add_command(label="Delete", command=self._preset_delete)
        self._prof_edit = None
        self._prof_refresh()

    def _prof_refresh(self, select=None):
        self._prof_cancel_edit()
        t = self.prof_tree
        t.delete(*t.get_children())
        self.store = load_store()
        for name in sorted_presets(self.store):
            cur = name == self.preset
            t.insert("", "end", iid=name, values=((f"{name}   (in use)" if cur else name), "⋮"),
                     tags=("current",) if cur else ())
        pick = select if select in self.store["presets"] else self.preset
        if t.exists(pick):
            t.selection_set(pick)
            t.see(pick)

    def _prof_busy(self):
        return bool(self.proc and self.proc.poll() is None)

    def _prof_click(self, e):
        t = self.prof_tree
        row = t.identify_row(e.y)
        if self._prof_edit:
            self._prof_commit()
        if not row or t.identify_region(e.x, e.y) != "cell":
            return
        t.selection_set(row)
        if t.identify_column(e.x) == "#2":
            self._prof_popup(row, e.x_root, e.y_root)
            return "break"

    def _prof_popup(self, name, x, y):
        only = len(self.store["presets"]) < 2  # the last preset cannot be deleted
        self.prof_menu.entryconfigure(
            "Delete", state="disabled" if (only or name == self.preset) else "normal")
        try:
            self.prof_menu.tk_popup(x, y)
        finally:
            self.prof_menu.grab_release()

    def _prof_double(self, e):
        row = self.prof_tree.identify_row(e.y)
        if row and self.prof_tree.identify_column(e.x) == "#1":
            self.prof_tree.selection_set(row)
            self._preset_load()
            return "break"

    def _prof_selected(self):
        sel = self.prof_tree.selection()
        return sel[0] if sel else None

    # ---- create / clone
    def _preset_new(self):
        store = load_store()
        name = unique_preset_name(store, "New preset")
        store["presets"][name] = {}  # empty: every setting at its default
        save_store(store)
        self._prof_refresh(select=name)
        self._prof_rename(name)  # let the user type the real name right away

    def _preset_clone(self):
        src = self._prof_selected()
        if not src:
            return
        if src == self.preset:
            self._save_config()  # the clone gets what is on screen now
        store = load_store()
        name = unique_preset_name(store, f"Clone of {src}")
        store["presets"][name] = json.loads(json.dumps(store["presets"][src]))
        save_store(store)
        self._prof_refresh(select=name)

    # ---- delete
    def _preset_delete(self):
        name = self._prof_selected()
        if not name:
            return
        if len(load_store()["presets"]) < 2:
            messagebox.showinfo("Delete preset", "The last preset cannot be deleted.")
            return
        if name == self.preset:
            messagebox.showinfo("Delete preset", "This preset is in use. Load another preset "
                                "first, then delete it.")
            return
        if not messagebox.askyesno("Delete preset",
                                   f"Delete the preset \"{name}\" and all its settings?\n\n"
                                   "This cannot be undone.", icon="warning", default="no"):
            return
        store = load_store()
        store["presets"].pop(name, None)
        save_store(store)
        self._prof_refresh()

    # ---- rename, in the list itself
    def _prof_rename_selected(self):
        name = self._prof_selected()
        if name:
            self._prof_rename(name)

    def _prof_rename(self, name):
        self._prof_cancel_edit()
        t = self.prof_tree
        t.see(name)
        t.update_idletasks()
        bb = t.bbox(name, "name")
        if not bb:
            return
        x, y, w, h = bb
        var = tk.StringVar(value=name)
        ent = tk.Entry(t, textvariable=var, relief="solid", bd=1)
        ent.place(x=x, y=y, width=w, height=h)
        ent.focus_set()
        ent.select_range(0, "end")
        ent.icursor("end")
        ent.bind("<Return>", lambda e: self._prof_commit())
        ent.bind("<Escape>", lambda e: self._prof_cancel_edit())
        ent.bind("<FocusOut>", lambda e: self.after(50, self._prof_commit))
        self._prof_edit = {"old": name, "entry": ent, "var": var}

    def _prof_cancel_edit(self):
        ed = getattr(self, "_prof_edit", None)
        if ed:
            self._prof_edit = None
            try:
                ed["entry"].destroy()
            except tk.TclError:
                pass

    def _prof_commit(self):
        ed = self._prof_edit
        if not ed:
            return
        old, new = ed["old"], ed["var"].get().strip()
        self._prof_edit = None  # (the entry is closed before any dialog, so none loops)
        try:
            ed["entry"].destroy()
        except tk.TclError:
            pass
        if new == old:
            return
        store = load_store()
        clash = any(n.casefold() == new.casefold() and n != old for n in store["presets"])
        if not new or len(new) > PRESET_NAME_MAX or clash:
            messagebox.showwarning(
                "Rename preset",
                "The name cannot be empty." if not new else
                f"That name is too long ({PRESET_NAME_MAX} characters at most)." if len(new) > PRESET_NAME_MAX else
                f"A preset named \"{new}\" already exists.")
            self._prof_refresh(select=old)
            self._prof_rename(old)
            return
        if old == self.preset:
            self._save_config()  # what is on screen goes under the new name
            store = load_store()
        store["presets"][new] = store["presets"].pop(old)
        if store["current"] == old:
            store["current"] = new
        save_store(store)
        if old == self.preset:
            self.preset = new
            self._show_preset_name()
        self._prof_refresh(select=new)

    # ---- load: the app restarts with the chosen preset
    def _preset_load(self):
        name = self._prof_selected()
        if not name:
            return
        if name == self.preset:
            return
        if self._prof_busy() or self.test_proc and self.test_proc.poll() is None:
            messagebox.showinfo("Load preset", "Stop the recording or test first, then load "
                                "the preset.")
            return
        self._save_config()  # the preset being left keeps its latest settings
        store = load_store()
        if name not in store["presets"]:
            self._prof_refresh()
            return
        store["current"] = name
        save_store(store)
        self._restart()

    def _restart(self):
        """Close everything, then start the program again (it opens the preset now marked current)."""
        self._stop_preview()
        if self.test_proc and self.test_proc.poll() is None:
            self.test_proc.kill()
        self._release(self.test_proc)
        self._release(self.proc)
        self._tray_stop()
        self.destroy()
        args = [sys.executable] + sys.argv
        try:
            os.execv(sys.executable, args)
        except OSError:
            subprocess.Popen(args)
            os._exit(0)

    # ------------------------------------------- cameras and microphones
    def _scan_devices(self):
        HIDDEN_CAMS.clear()
        try:
            if getattr(self, "v", None) and self.v["vcam_on"].get() and self._vcam_node():
                HIDDEN_CAMS.add(self._vcam_node())
        except (tk.TclError, KeyError, AttributeError):
            pass
        cams = list_cameras()
        screens = list_screens(self.session, (self.winfo_screenwidth(), self.winfo_screenheight()))
        self.cam_map = dict(sorted_devices(cams + screens)) or {"/dev/video0": "/dev/video0"}
        self.mic_map = dict(sorted_devices(list_microphones()))
        self.cam_labels = list(self.cam_map)
        self.mic_labels = list(self.mic_map)

    def cam_path(self):
        label = self.v["device"].get()
        return self.cam_map.get(label, label)

    def mic_source(self):
        label = self.v["asource"].get()
        return self.mic_map.get(label, label)

    def _add_network_input(self, url=None, label=None):
        """Remember a network camera (rtsp://, http://, srt://…) or a video file as a camera."""
        from tkinter import simpledialog
        if url is None:
            url = simpledialog.askstring("Add a camera", "Address (rtsp://user:pass@host/stream, http://…, "
                                         "srt://… or the path of a video file):", parent=self)
        url = (url or "").strip()
        if not url:
            return
        label = label or "Network: " + re.sub(r"//[^@/]*@", "//", url)[:48]
        items = [x for x in load_custom_inputs() if x["url"] != url] + [{"label": label, "url": url}]
        save_custom_inputs(items)
        self._rescan()

    def _rescan(self):
        """Look for cameras and microphones again (after plugging something in)."""
        cam = self.v["device"].get()
        self._scan_devices()
        self.cb_device["values"] = self.cam_labels
        self.v["device"].set(match_label(cam, self.cam_map, self.cam_labels[0]))
        self._log("Cameras: " + ", ".join(self.cam_labels))
        self._modes_cache.clear()
        self._caps_cache.clear()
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
        self.mic_map = dict(sorted_devices(list_microphones()))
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
            names = [m for m in self.mic_labels if m != DEFAULT_MIC]
            self._log("Microphones: " + (", ".join(names) if names else "none found besides the default"))

    def _on_camera_change(self):
        self._auto_box()
        self._resolve_duplicates()
        self._detect_modes()
        if self.ctl == 0:
            self._detect_zoom()
        self._refresh_ctl_list()
        self._restart_preview()

    # ------------------------------------------------------------------ zoom
    # Every camera has its own zoom, pan, flip, focus and image settings. The variables in self.v
    # hold those of the camera chosen under "Controls for" (self.ctl); the others are kept in
    # self.cams. The functions below read any camera's settings, whichever is selected.
    def _path_of(self, i):
        if i == 0:
            return self.cam_path()
        row = self.xcam[i - 1]
        label = row["dev"].get()
        return self.cam_map.get(label, label)

    def _kind_of(self, i):
        return self.src_kind() if i == 0 else "camera"

    def _cfg(self, i):
        """Control settings of camera i (a dict)."""
        if i != self.ctl:
            return self.cams[i]["cfg"]
        out = {}
        for k in PER_CAM_KEYS:
            try:
                out[k] = self.v[k].get()
            except tk.TclError:
                out[k] = DEFAULTS[k]
        return out

    def _caps(self, i):
        """What camera i can do by itself (zoom, pan/tilt, flip, focus)."""
        if i == self.ctl:
            return {"hw_zoom": self.hw_zoom, "hw_pan": self.hw_pan, "hw_flip": self.hw_flip,
                    "hw_af": self.hw_af, "hw_focus": self.hw_focus}
        screen = self._kind_of(i) != "camera"
        key = (self._path_of(i), screen)
        if key not in self._caps_cache:
            self._caps_cache[key] = detect_caps(key[0], screen)
        return self._caps_cache[key]

    def _store_ctl(self):
        """Keep the live values of the selected camera in self.cams."""
        c = self._cfg(self.ctl)
        c["zoom_mode"] = self._zoom_pref
        self.cams[self.ctl]["cfg"] = c

    def _cam_hw(self, i):
        if self._kind_of(i) != "camera":
            return False
        return self._cfg(i)["zoom_mode"] == ZOOM_CAMERA and bool(self._caps(i)["hw_zoom"])

    def _cam_dzoom(self, i):
        """Zoom factor of the ffmpeg crop filter for camera i (1.0 = none)."""
        if self._cam_hw(i) or self._kind_of(i) != "camera":
            return 1.0
        try:
            z = float(self._cfg(i)["zoom_digital"])
        except (ValueError, TypeError):
            return 1.0
        return min(z, 8.0) if z > 1.0 else 1.0

    def _cam_dpan(self, i):
        if self._kind_of(i) != "camera":
            return (0.0, 0.0)
        c = self._cfg(i)
        out = []
        for k in ("pan_x", "pan_y"):
            try:
                out.append(max(-1.0, min(1.0, float(c[k]))))
            except (ValueError, TypeError):
                out.append(0.0)
        return tuple(out)

    def _cam_crop(self, i):
        px, py = self._cam_dpan(i)
        return zoom_crop(self._cam_dzoom(i), px, py)

    def _cam_flip(self, i):
        """ffmpeg flips of camera i, only for the directions the camera cannot flip itself."""
        if self._kind_of(i) != "camera":
            return ""
        c, caps = self._cfg(i), self._caps(i)
        parts = []
        if c["flip_h"] and not caps["hw_flip"]["flip_h"]:
            parts.append("hflip")
        if c["flip_v"] and not caps["hw_flip"]["flip_v"]:
            parts.append("vflip")
        return ",".join(parts)

    def _cam_view(self, i):
        """Flip first, then the digital zoom crop, so the pan sliders match what is shown."""
        return ",".join(p for p in (self._cam_flip(i), self._cam_crop(i), self._cam_fx(i)) if p)

    # the same, for the camera selected under "Controls for"
    def digital_zoom(self):
        return self._cam_dzoom(self.ctl)

    def digital_pan(self):
        return self._cam_dpan(self.ctl)

    def _crop_filter(self):
        return self._cam_crop(self.ctl)

    def _hw_mode(self):
        return self._cam_hw(self.ctl)

    HW_FLIP_CTRL = HW_FLIP_CTRL_ALL

    def _flip_on(self, key):
        try:
            return bool(self.v[key].get())
        except tk.TclError:
            return False

    def _flip_filter(self):
        return self._cam_flip(self.ctl)

    def _view_filter(self):
        return self._cam_view(self.ctl)

    # ---- choosing the camera whose controls are shown
    def _ctl_ids(self):
        return [0] + [r + 1 for r in self.extra_cam_indices()]

    def _ctl_label(self, i):
        name = self.v["device"].get() if i == 0 else self.xcam[i - 1]["dev"].get()
        return f"Camera {i + 1} – {name}"

    def _refresh_ctl_list(self):
        ids = self._ctl_ids()
        self.cb_ctl["values"] = [self._ctl_label(i) for i in ids]
        if self.ctl not in ids:
            self._select_ctl(0)
        self.ctl_var.set(self._ctl_label(self.ctl))
        self._fx_refresh_cams()
        self.cb_ctl.state(["!disabled", "readonly"] if len(ids) > 1 else ["disabled"])

    def _on_ctl_pick(self):
        text = self.ctl_var.get()
        for i in self._ctl_ids():
            if self._ctl_label(i) == text:
                self._select_ctl(i)
                return

    def _select_ctl(self, i):
        if i == self.ctl:
            return
        self._store_ctl()
        self.ctl = i
        cfg = self.cams[i]["cfg"]
        for k in PER_CAM_KEYS:
            if k != "zoom_mode":
                self.v[k].set(cfg[k])
        self._zoom_pref = cfg["zoom_mode"]
        self._detect_zoom()
        self.ctl_var.set(self._ctl_label(i))
        if self.v["layout"].get() in SPLIT_LAYOUTS and self.extra_cams():
            self._restart_preview()  # the preview follows the selected camera

    def _cam_device_changed(self, i):
        """The device of an additional camera was changed."""
        if self.ctl == i + 1:
            self._detect_zoom()
        self._fill_cam_modes(i)
        self._refresh_ctl_list()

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

    def _image_ctrls(self, saved):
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
        return ctrls

    def _apply_image(self):
        """Send the image settings the user has changed (nothing else is touched)."""
        saved = self._img_saved()
        ctrls = self._image_ctrls(saved) if saved else []
        if ctrls:
            self._send_hw(ctrls)

    def _apply_cam_hw(self, i):
        """Send all camera-side settings (zoom, pan/tilt, flip, focus, image) of camera i."""
        if self._kind_of(i) != "camera":
            return
        cfg, caps, dev = self._cfg(i), self._caps(i), self._path_of(i)
        ctrls = []
        z = caps["hw_zoom"]
        if cfg["zoom_mode"] == ZOOM_CAMERA and z:
            try:
                val = int(cfg["zoom_hw"])
            except (TypeError, ValueError):
                val = z[3]
            if not z[0] <= val <= z[1]:
                val = z[3]
            ctrls.append(("zoom_absolute", val))
            if val > z[0]:
                for k, rng in caps["hw_pan"].items():
                    if rng:
                        try:
                            pv = int(cfg["hw_pan" if k == "pan_x" else "hw_tilt"])
                        except (TypeError, ValueError):
                            pv = rng[3]
                        ctrls.append((HW_PAN_CTRL_ALL[k], pv if rng[0] <= pv <= rng[1] else rng[3]))
        for k, ctl_name in HW_FLIP_CTRL_ALL.items():
            if caps["hw_flip"][k]:
                ctrls.append((ctl_name, int(bool(cfg[k]))))
        if caps["hw_af"]:
            ctrls.append((caps["hw_af"], int(bool(cfg["autofocus"]))))
        if caps["hw_focus"] and not (caps["hw_af"] and cfg["autofocus"]):
            lo, hi, _st, dflt = caps["hw_focus"]
            try:
                fv = int(cfg["focus"])
            except (TypeError, ValueError):
                fv = dflt
            ctrls.append(("focus_absolute", fv if lo <= fv <= hi else dflt))
        try:
            saved = json.loads(cfg["image"] or "{}")
        except (ValueError, TypeError):
            saved = {}
        if isinstance(saved, dict) and saved:
            ctrls += self._image_ctrls(saved)
        if ctrls:
            self._send_hw_to(dev, ctrls)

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
        dev = self._path_of(self.ctl)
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
        dev = self._path_of(self.ctl)
        scr = self._kind_of(self.ctl) != "camera"  # a screen has no camera controls
        caps = detect_caps(dev, scr)
        self._caps_cache[(dev, scr)] = caps
        self.hw_zoom, self.hw_pan, self.hw_flip = caps["hw_zoom"], caps["hw_pan"], caps["hw_flip"]
        self.hw_af, self.hw_focus = caps["hw_af"], caps["hw_focus"]
        if self.img_win is not None:  # it belongs to the previous camera
            self._close_image_dialog()
        if scr:
            self._reset_screen_values()  # selecting a screen share turns all of these off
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

    def _screen_controls_off(self, _busy=False):
        """A screen share has no zoom, pan, flip or focus: all off, and greyed out."""
        self.zoom_scale.state(["disabled"])
        self.cb_zoom_mode.state(["disabled"])
        self.btn_zreset.state(["disabled"])
        for _key, _lb, sc, _lv in self.pan_widgets:
            sc.state(["disabled"])
        self.chk_flip_h.state(["disabled"])
        self.chk_flip_v.state(["disabled"])
        self.chk_af.state(["disabled"])
        self.focus_scale.state(["disabled"])
        self.btn_zcheck.state(["disabled"])
        self.lbl_zoom_hint.config(text="Zoom, pan, flip and focus are off for a screen share.")
        self.lbl_flip_note.config(text="")

    def _reset_screen_values(self):
        self._zoom_pref = ZOOM_DIGITAL
        self.v["zoom_mode"].set(ZOOM_DIGITAL)
        for k, val in (("zoom_digital", 1.0), ("pan_x", 0.0), ("pan_y", 0.0), ("hw_pan", 0),
                       ("hw_tilt", 0), ("flip_h", False), ("flip_v", False),
                       ("autofocus", False)):
            self.v[k].set(val)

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

    def _high_res(self, i):
        """True when camera i is set above 1080p, where cameras often stop zooming."""
        try:
            label = self.v["res"].get() if i == 0 else self.xcam[i - 1]["res"].get()
            wh = res_wh(label)
        except (tk.TclError, IndexError, KeyError):
            return False
        return bool(wh) and (wh[0] > 1920 or wh[1] > 1080)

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
        high = self._hw_mode() and self._high_res(self.ctl)
        self.lbl_zoom_hint.config(foreground="#b45309" if high else "gray")
        if high:
            hint = ("⚠ Many cameras ignore their own zoom at high resolutions such as 4K: the value "
                    "changes but the picture does not. If nothing happens, lower this camera's "
                    "resolution (1080p or 720p often works), or use Digital zoom. 'Check zoom' tests "
                    "the camera at this resolution.")
        elif self._hw_mode():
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
        self.btn_zreset.state(["disabled"] if self._kind_of(self.ctl) != "camera" else ["!disabled"])
        can_check = self._hw_mode() and not (recording or testing or self.zcheck)
        self.btn_zcheck.state(["!disabled"] if can_check else ["disabled"])
        if self._kind_of(self.ctl) != "camera":
            self.lbl_pan_note.config(text="")
            self.lbl_focus_note.config(text="Not available for a screen.")
            self.btn_image.state(["disabled"])
        else:
            self.btn_image.state(["!disabled"])
        shared = self.ctl == 0 and self.src_kind() == "wayland"  # the only case with a chooser
        if shared:
            self.row_reselect.grid()
        else:
            self.row_reselect.grid_remove()
        can_pick = shared and not (recording or testing or self._feed_job)
        self.btn_reselect.state(["!disabled"] if can_pick else ["disabled"])
        if self._kind_of(self.ctl) != "camera":
            self._screen_controls_off(recording or testing)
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
        """Send controls to the camera selected under 'Controls for'."""
        if self._kind_of(self.ctl) != "camera":
            return
        self._send_hw_to(self._path_of(self.ctl), ctrls)

    def _send_hw_to(self, dev, ctrls):
        """Send camera controls one after the other (zoom first) in the background."""

        def run():
            for name, val in ctrls:
                try:
                    r = subprocess.run(["v4l2-ctl", "-d", dev, "-c", f"{name}={val}"],
                                       capture_output=True, text=True, timeout=5)
                    err = (r.stderr or "").strip()
                    if r.returncode != 0 or err:
                        self.lines.put(f"Camera {name} on {dev}: v4l2-ctl said: {err or 'exit code %s' % r.returncode}")
                    else:  # read it back: some cameras accept the command and ignore it
                        g = subprocess.run(["v4l2-ctl", "-d", dev, "-C", name], capture_output=True,
                                           text=True, timeout=5).stdout
                        m = re.search(rf"{name}\s*[:=]\s*(-?\d+)", g)
                        if m and int(m.group(1)) != int(val):
                            self.lines.put(f"Camera {name} on {dev}: sent {val} but the camera reports "
                                           f"{m.group(1)} (it did not accept the value).")
                except Exception as e:
                    self.lines.put(f"Camera {name}: could not run v4l2-ctl ({e})")
        threading.Thread(target=run, daemon=True).start()

    def _prepare_camera(self):
        """Before the camera is opened. Many cameras forget their zoom whenever a stream
        starts, so _zoom_guard keeps re-applying it once the stream is running."""
        self._store_ctl()
        for i, _path in self._active_cams():
            self._apply_cam_hw(i)

    def _active_cams(self):
        """[(camera number, device path)] of the cameras a recording opens (screens excluded)."""
        if self._solo is not None:
            if self._solo > 0:
                return [(self._solo, self._path_of(self._solo))]
            return [(0, self.cam_path())] if self.src_kind() == "camera" else []
        out = [(0, self.cam_path())] if self.src_kind() == "camera" else []
        return out + [(r + 1, pth) for r, pth in zip(self.extra_cam_indices(), self.extra_cams())]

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
        if (busy and self._zoom_sched < len(self.ZOOM_RETRY_AT)
                and now - self._busy_since >= self.ZOOM_RETRY_AT[self._zoom_sched]):
            self._zoom_sched += 1
            self._store_ctl()
            for i, _path in self._active_cams():
                self._apply_cam_hw(i)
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
        dev, res, fps = self._path_of(self.ctl), self.v["res"].get(), self.v["fps"].get()
        if self.ctl > 0:
            row = self.xcam[self.ctl - 1]
            size, rate = pick_mode_for(self._modes_for(dev), (0, 0), wanted=row["res"].get(),
                                       wanted_fps=row["fps"].get(), fps=int(fps or 30))
            res, fps = size, str(rate)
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
    def _pv_label(self):
        """The label the picture goes to: the one in the detached window, if there is one."""
        return self._pv_label_d if self._pv_win else self.preview_label

    def _show_placeholder(self, text):
        self._photo = None
        self._pv_label().config(image="", text=text)
        for i, info in self.cam_win.items():
            self._cam_photos.pop(i, None)
            info["label"].config(image="", text=text)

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
                    self._pv_label().config(image=self._photo, text="")
                except tk.TclError:
                    pass
        self._tick_cam_windows()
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
            pr = probe_stream(portal, feed, feed["keepalive"])
            if pr:  # the real frames: the window's own size if it is smaller than the frame
                fw, fh, crop = pr
                feed["crop"] = crop
                feed["w"], feed["h"] = fw - crop[0] - crop[2], fh - crop[1] - crop[3]
            elif not feed["w"] or not feed["h"]:  # unknown: use the desktop size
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
        self._log(f"Screen sharing granted: {feed['w']}x{feed['h']}"
                  + (" (window, cut out of a bigger frame)" if any(feed.get("crop") or ()) else ""))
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
        self._prepare_cam_taps()
        cmd = self.build_preview_command()
        self._log("$ " + " ".join(shlex.quote(c) for c in cmd))
        try:
            p = self._spawn(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            pass_fds=self._spawn_taps())
        except OSError as e:
            self._close_cam_taps()
            messagebox.showerror("Failed to start ffmpeg", str(e))
            return
        self._attach_cam_readers()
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
        if self._values()["engine"] == "vaapi" and not os.path.exists(vaapi):
            self._set_result("error", f"✖ {vaapi} does not exist. Check `ls /dev/dri` or "
                                      "turn off hardware acceleration.")
            return
        self._stop_preview()
        self._test_idx = self.ctl if self.ctl in self._ctl_ids() else 0  # the camera in "Controls for"
        if self._test_idx > 0:  # an additional camera is always a v4l2 device: no screen feed needed
            self._test_go()
        else:
            self._with_feed(self._test_go)

    def _build_test_cam(self, i):
        return rewrite_inputs(self._build_test_cam_raw(i))

    def _build_test_cam_raw(self, i):
        """Test run of additional camera i on its own: its recorded mode, its zoom, flip, shape and
        box, encoded and thrown away, with a small live picture."""
        v = self._values()
        row = self.xcam[i - 1]
        dev = self._path_of(i)
        try:
            base_fps = int(v["fps"])
        except (TypeError, ValueError):
            base_fps = 30
        size, rate = pick_mode_for(self._modes_for(dev), (0, 0), wanted=row["res"].get(),
                                   wanted_fps=row["fps"].get(), fps=base_fps)
        self._solo_size, self._solo_rate = size, int(rate)
        sw, sh = res_wh(size)
        cmd = ["ffmpeg", "-hide_banner", "-nostdin"]
        if v["hw"]:
            cmd += ["-vaapi_device", v["vaapi_device"]]
        cmd += ["-thread_queue_size", "1024", "-f", "v4l2", "-input_format", "mjpeg",
                "-video_size", size, "-framerate", str(rate), "-i", dev]
        chain = []
        view = self._cam_view(i)
        if view:
            chain.append(view)
            if self._cam_crop(i):
                chain.append(f"scale={sw}:{sh}")
        chain.append("format=yuv420p")
        fc = [f"[0:v]{','.join(chain)}[b0]"]
        if self._deco_on(i):
            chains, _sz = self._deco("b0", "m0", i, _even(sw), _even(sh), int(rate))
            fc += chains
        else:
            fc.append("[b0]null[m0]")
        pw, ph = self._preview_dims()
        fc.append("[m0]split=2[r0][p0]")
        fc.append(self._pv_tail("p0", pw, ph).replace("[p0]fps", "[p0]fps", 1))
        if v["hw"]:
            fc.append("[r0]format=nv12,hwupload[e0]")
            enc = ["-map", "[e0]"] + self._enc_opts(v)
        else:
            enc = ["-map", "[r0]"] + self._enc_opts(v)
        return cmd + ["-filter_complex", ";".join(fc)] + enc + [
            "-an", "-t", str(TEST_SECONDS), "-f", "null", "-",
            "-map", "[vp]", "-an", "-pix_fmt", "rgb24", "-t", str(TEST_SECONDS),
            "-f", "rawvideo", "pipe:1"]

    def _test_go(self):
        if self.proc or self.test_proc:
            return
        idx = self._test_idx
        self._solo = idx  # while the command is made, the others are left out
        try:
            self._prepare_camera()
            if idx:
                cmd = self._build_test_cam(idx)
                info = {"res": self._solo_size, "fps": self._solo_rate, "audio": False,
                        "mic": False, "mon": False}
            else:
                cmd = self.build_command(None, preview=True, test=True)
                try:
                    want = int(self.v["fps"].get())
                except ValueError:
                    want = 30
                info = {"res": self._res_label(), "fps": want, "mic": bool(self.v["audio"].get()),
                        "mon": bool(self.v["monitor"].get())}
                info["audio"] = info["mic"] or info["mon"]
            pw, ph = self._preview_dims()
        finally:
            self._solo = None
        self._test_info = info
        self._log("$ " + " ".join(shlex.quote(c) for c in cmd))
        try:
            p = self._spawn(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except OSError as e:
            messagebox.showerror("Failed to start ffmpeg", str(e))
            return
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
        self._set_result("info", f"Testing camera {self._test_idx + 1}…")
        self._refresh_zoom_state()

    def _test_finished(self, rc):
        self.test_err_thread.join(timeout=1)
        text = "\n".join(self.test_err)
        t = self._test_info
        level, msg = analyze_test(rc, text, t["res"], t["fps"], t["audio"], bool(self.v["hw"].get()),
                                  monitor=t["mon"], mic=t["mic"])
        if len(self._ctl_ids()) > 1:
            msg = f"Camera {self._test_idx + 1}: " + msg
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
        pj = self.postjob
        if pj:
            if pj.get("done"):
                self.postjob = None
                self._log(pj["msg"])
                self.lbl_status.config(text="Idle")
                self.btn_start.config(state="normal")
                if pj["ok"]:
                    self.out_path = pj["final"]
                    self.lbl_saved.config(text="Saved: " + shorten(os.path.basename(pj["final"]), 55))
            else:
                self.lbl_status.config(text=f"Encoding the recording… {pj['pct']}%")
        tp = getattr(self, "twopass", None)
        if tp and tp.get("done"):
            self.twopass = None
            self._log(tp["msg"])
            self.lbl_status.config(text="Idle")
            self.btn_start.config(state="normal")
            if tp["ok"]:
                self.lbl_saved.config(text="Saved: " + shorten(os.path.basename(tp["path"]), 55))
        f = self.fixing
        if f and f.get("done"):
            self.fixing = None
            self._log(f["msg"])
            self.btn_start.config(state="normal")
            self.lbl_status.config(text="Idle")
            if self.post_final:
                self._maybe_post_encode()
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
        if self._solo is not None:  # one camera on its own: no joining, no background, no stream
            v["layout"] = LAYOUT_SIDE
            v["stream_on"] = v["hls_on"] = v["dash_on"] = v["whip_on"] = v["vcam_on"] = False
        # what really encodes, and settings that have to fit together (webm, hardware limits)
        v["vcam_dev"] = self._vcam_node() if hasattr(self, "vcam_map") else v["vcam_dev"]
        v["hw_raw"] = bool(v["hw"])
        v["engine"] = effective_engine(v)
        v["hw"] = v["engine"] == "vaapi"
        v["container"], v["codec"], v["acodec"], _notes = container_fix(v)
        v["capture"] = v["capture"] if v["capture"] in CAPTURE_MODES else CAPTURE_MODES[0]
        v["raw"] = v["capture"] != CAPTURE_MODES[0]
        v["post"] = None
        if v["raw"]:
            # nothing is encoded while recording: the settings chosen above are kept for afterwards
            v["post"] = {k: v[k] for k in ("engine", "hw", "container", "codec", "acodec", "abitrate", "rc",
                                           "quality", "vkbps", "preset", "hwapi", "low_power", "vaapi_device")
                         if k in v}
            v["engine"], v["hw"], v["container"], v["two_pass"] = "sw", False, "mkv", False
            v["stream_on"] = v["hls_on"] = v["dash_on"] = v["whip_on"] = False
        if (v["one_encode"] and v["container"] != "webm" and v["acodec"] != "AAC" and
                (self._stream_target(v) or v["hls_on"] or v["dash_on"])):
            v["acodec"] = "AAC"  # RTMP, HLS and DASH carry AAC: the shared encode uses it
        return v

    def _primary_vf(self, v, kind):
        """Filters of the main picture: flip, digital zoom (crop + scale) or a plain scale."""
        # digital zoom: crop the centre, then scale back to the chosen size (none at 1.0x)
        wh = self.screen_out() if kind != "camera" else res_wh(v["res"])
        crop = self._cam_crop(0) if wh else ""
        # Crop the centre and scale back up to the chosen size on the CPU. (scale_vaapi would
        # do it on the GPU, but it needs video-processing support many drivers don't have.)
        flip = self._cam_flip(0)
        scale_only = ""
        src_wh = tuple(self._feed_size) if kind == "wayland" else tuple(self.screen_geom()[:2])
        if kind != "camera" and not crop and wh and tuple(wh) != src_wh:
            scale_only = f"scale={wh[0]}:{wh[1]}:flags=bilinear"  # a smaller (or even-sized) picture
        cfr = f"fps={v['fps']}" if (kind == "wayland" and not self._keepalive) else ""
        return ",".join(p for p in (cfr, flip, f"{crop},scale={wh[0]}:{wh[1]}:flags=bilinear" if crop else scale_only,
                                    self._cam_fx(0)) if p)

    @staticmethod
    def _stream_target(v):
        """The full address to stream to (address + key), or None when streaming is off."""
        if not v.get("stream_on"):
            return None
        url = str(v.get("stream_url", "")).strip()
        if not url.lower().startswith(STREAM_SCHEMES):
            return None
        key = str(v.get("stream_key", "")).strip()
        return url.rstrip("/") + "/" + key if key and url.lower().startswith(("rtmp", "rtsp")) else (
            url + ("?streamid=" + key if key and url.lower().startswith("srt") else ""))

    @staticmethod
    def _stream_mux(target):
        t = target.lower()
        if t.startswith("rtmp"):
            return ["-f", "flv"]
        if t.startswith("rtsp"):
            return ["-f", "rtsp"]
        return ["-f", "mpegts"]

    def _stream_enc(self, v):
        """Constant-bitrate H.264 for a live stream, with a keyframe every 2 seconds."""
        return video_encoder_args(v, "live", codec="H.264")

    def _enc_opts(self, v, mode="rec"):
        """Encoder options (after the frames have been uploaded for VAAPI)."""
        if v.get("raw"):
            return ["-c:v", "copy"] if getattr(self, "_raw_copy", False) else [
                "-c:v", "rawvideo", "-pix_fmt", "yuv420p"]
        a = video_encoder_args(v, mode)
        if v.get("codec") == "H.265 (HEVC)" and v.get("container") in ("mp4", "mov"):
            a += ["-tag:v", "hvc1"]  # players expect this tag in an mp4
        return a

    def _container(self):
        """The file type that is really written (the chosen one made to fit the codec)."""
        if self.v["capture"].get() != CAPTURE_MODES[0]:
            return "mkv"
        return container_fix({"container": self.v["container"].get(), "codec": self.v["codec"].get(),
                              "acodec": self.v["acodec"].get()})[0]

    @staticmethod
    def _file_fmt(v):
        return {"mkv": "matroska", "webm": "webm"}.get(v.get("container"), "mp4")

    def _out_plan(self, v, tracks=False, test=False, make=True):
        """What goes out besides the file: the live outputs (list of (kind, muxer, target,
        options)), whether they share the file's encode, the WHIP target and the virtual webcam."""
        plan = {"nets": [], "share": False, "whip": None, "vcam": None, "why": ""}
        if test:
            return plan
        t = self._stream_target(v)
        if t:
            plan["nets"].append(("stream", self._stream_mux(t)[1], t, {}))
        base = str(v.get("folder") or default_videos_dir())
        if v.get("hls_on"):
            folder = (str(v.get("hls_dir")).strip() or os.path.join(base, "live_hls"))
            fmt, tgt, opt = hls_member(folder, max(1, int(v.get("hls_time") or 2)))
            plan["nets"].append(("hls", fmt, tgt, opt))
            if make:
                os.makedirs(folder, exist_ok=True)
        if v.get("dash_on") and have_muxer("dash"):
            folder = (str(v.get("dash_dir")).strip() or os.path.join(base, "live_dash"))
            fmt, tgt, opt = dash_member(folder, max(1, int(v.get("hls_time") or 2)))
            plan["nets"].append(("dash", fmt, tgt, opt))
            if make:
                os.makedirs(folder, exist_ok=True)
        url = str(v.get("whip_url", "")).strip()
        if v.get("whip_on") and url.lower().startswith(("http://", "https://")):
            if have_muxer("whip"):
                plan["whip"] = (url, str(v.get("whip_token", "")).strip())
            else:
                plan["why"] = "this ffmpeg has no WHIP output (it needs ffmpeg 7.1 or newer)"
        dev = str(v.get("vcam_dev", "")).strip()
        if v.get("vcam_on") and dev.startswith("/dev/video"):
            plan["vcam"] = dev
        if plan["nets"] and v.get("one_encode"):
            codec = v.get("codec")
            if tracks:
                plan["why"] = "one encode is not used with video tracks"
            elif v.get("container") == "webm":
                plan["why"] = "one encode needs an mp4 or mkv file"
            elif codec not in ("H.264", "H.265 (HEVC)"):
                plan["why"] = "one encode only works with H.264 or H.265"
            elif codec != "H.264" and any(m == "flv" for _k, m, _t, _o in plan["nets"]):
                plan["why"] = "RTMP can only carry H.264"
            else:
                plan["share"] = True
        return plan

    def _bg_params(self, idx=None):
        """(arrangement, margin %, gap %, input number of the background picture) of the
        background layout."""
        try:
            mg = max(0, min(20, int(self.v["bg_margin"].get())))
        except (tk.TclError, ValueError):
            mg = 4
        try:
            gp = max(0, min(10, int(self.v["bg_gap"].get())))
        except (tk.TclError, ValueError):
            gp = 1
        return (self.v["bg_arr"].get(), mg, gp, idx)

    def _bg_size(self):
        """(w, h) of the recorded picture in the background layout."""
        try:
            w, h = (int(x) for x in self.v["bg_size"].get().split("x"))
            return w, h
        except (ValueError, tk.TclError):
            return 1920, 1080

    def _res_label(self):
        """The resolution the video is recorded at (for the file name)."""
        if self.v["layout"].get() == LAYOUT_BG and self._solo is None:
            return "%dx%d" % self._bg_size()
        if self.src_kind() != "camera":
            return "%dx%d" % self.screen_out()
        return self.v["res"].get()

    def _bg_image_changed(self):
        """A new background picture: use the next larger listed size for the video."""
        path = self._bg_file()
        if not path:
            return
        wh = image_size(path)
        if not wh:
            return
        size = pick_bg_size(*wh)
        if self.v["bg_size"].get() != size:
            self.v["bg_size"].set(size)
        self._log(f"Background image {wh[0]}x{wh[1]}: video size set to {size}.")

    def _bg_file(self):
        """Path of the background picture, or None (black background)."""
        path = os.path.expanduser(str(self.v["bg_image"].get()).strip())
        return path if path and os.path.isfile(path) else None

    def _compose_graph(self, pres, cells, layout, W, H, fps, ids, positions, all_fps=False,
                       srcs=None, ref_w=None, bg_idx=None):
        """Filter chains [0:v]..[n-1:v] -> [m0]: every picture gets its own flip/zoom (`pres`),
        is scaled (keeping its shape) into its cell, cut to its shape and boxed, then the cells
        are joined. srcs: the (width, height) each input comes in (only its proportions count);
        ref_w: the width of the real picture when this one is a smaller preview."""
        n = len(ids)
        k = (W / ref_w) if ref_w else 1.0
        fc = []
        offsets = []
        for i in range(n):
            parts = []
            if i > 0 or all_fps:
                parts.append(f"fps={fps}")
            if pres[i]:
                parts.append(pres[i])
            cw, ch = cells[i]
            bgl = layout == LAYOUT_BG  # every camera sits in its cell of the table
            # a screen or window share of automatic size is not enlarged: it sits in the middle of its
            # cell at its own size (and is only made smaller when it does not fit)
            noup = (bgl and ids[i] == 0 and self.src_kind() != "camera"
                    and res_wh(self.v["res"].get()) is None)
            multi = n > 1 or bgl
            inset = bgl or (layout == LAYOUT_PIP and n > 1 and positions[i] != "full")
            offsets.append(self._move_frac(ids[i]) if inset else (0.0, 0.0))
            shape = self._shape_of(ids[i]) if multi else "Rectangle"
            if shape == "Rectangle":
                if noup:
                    parts += [f"scale=min(iw\\,{cw}):min(ih\\,{ch}):force_original_aspect_ratio=decrease",
                              "format=yuv420p"]
                else:
                    parts += [f"scale={cw}:{ch}:force_original_aspect_ratio=decrease", "format=yuv420p"]
                box = self.box_filter(ids[i], cw, ch, k) if multi else ""
                if box:
                    parts.append(box)
                if not inset:  # (an inset is overlaid centred in its cell instead: no black bars)
                    parts.append(f"pad={cw}:{ch}:(ow-iw)/2:(oh-ih)/2:black")
                parts.append("setsar=1")
                fc.append(f"[{i}:v]" + ",".join(parts) + f"[c{i}]")
                continue
            # a shaped picture: exactly w x h (a circle is cut from the middle square)
            sw, sh = (srcs[i] if srcs and srcs[i] else (cw, ch))
            if shape == "Circle":
                parts.append("crop=w=min(iw\\,ih):h=min(iw\\,ih)")
                sw = sh = min(sw, sh)
            sc = min(cw / sw, ch / sh)
            if noup:
                sc = min(sc, 1.0)
            w, h = min(_even(sw * sc), _even(cw)), min(_even(sh * sc), _even(ch))
            parts += [f"scale={w}:{h}:force_original_aspect_ratio=increase", f"crop={w}:{h}",
                      "format=yuv420p", "setsar=1"]
            fc.append(f"[{i}:v]" + ",".join(parts) + f"[p{i}]")
            style = self.v[BOXS_KEYS[min(ids[i], 3)]].get()
            colour = self.v[BOX_KEYS[min(ids[i], 3)]].get()
            if not re.fullmatch(r"#[0-9a-fA-F]{6}", colour):
                colour = "#ffffff"
            chain, last = shape_masks(
                i, shape, w, h, self._border_px(ids[i], w, h, k), fps, colour[1:],
                alpha=0.4 if style == "Transparent" else 1.0, outline=style != "None",
                corner=self._corner_of(ids[i]))
            fc += chain
            if inset:
                fc.append(f"[{last}]null[c{i}]")
            else:  # a cell of the joined picture: the shaped picture on black
                fc.append(f"color=c=black:s={_even(cw)}x{_even(ch)}:r={fps}[b{i}]")
                fc.append(f"[b{i}][{last}]overlay=(main_w-overlay_w)/2:(main_h-overlay_h)/2"
                          f":shortest=1[c{i}]")
        fc.append(layout_stack(layout, n, cells, W, H, positions, fps, self._pip_n(), offsets,
                               bg=self._bg_params(bg_idx)))
        return fc

    def _extra_modes(self, ids, cams, cells, fps, split):
        """(size, fps) each additional camera is recorded at: its own choice, or automatic."""
        out = []
        for k, path in enumerate(cams, start=1):
            row = self.xcam[ids[k] - 1]
            out.append(pick_mode_for(self._modes_for(path), cells[k], wanted=row["res"].get(),
                                     wanted_fps=row["fps"].get(), fps=fps, split=split))
        return out

    def _build_multi(self, v, out_path, preview, test):
        """Recording command with additional cameras and/or microphones."""
        kind = self.src_kind()
        cams = self.extra_cams()
        ids = self._ctl_ids()  # camera numbers: 0 = main, then the additional ones in use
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
        adel = []  # each microphone's own Delay box
        if v["audio"]:
            adel.append(self._mic_delay_s(v))
        if v["monitor"]:
            adel.append(0.0)
        asrc += self.extra_mics()
        adel += self.extra_mic_delays()
        akeys = (["mic"] if v["audio"] else []) + (["sys"] if v["monitor"] else []) + [
            f"x{i}" for i, r in enumerate(self.xmic) if r["on"].get()]  # same order as asrc
        any_audio = bool(asrc)
        ts_opts = ["-ts", "mono2abs"] if (any_audio and v["auto_sync"]) else []

        # ---- video inputs: the main one, then the additional cameras. Each source can also be
        # held back (Delay), e.g. the camera, to line it up with a screen share that arrives late.
        def offs(k):
            extra = self._vdelay(ids[k])
            base_off = -delay if delay < 0 else 0.0
            tot = base_off + extra
            return ["-itsoffset", f"{tot:.3f}"] if tot > 0 else []

        n_inputs = 1 + len(cams)
        if kind == "camera":
            cmd += (["-thread_queue_size", "1024"] + offs(0) + ["-f", "v4l2"] + ts_opts +
                    ["-input_format", "mjpeg", "-video_size", v["res"], "-framerate", str(v["fps"]),
                     "-i", self.cam_path()])
        else:
            cmd += self._video_input(v["fps"], offs(0), want=self.screen_out())
        wh = self.screen_out() if kind != "camera" else res_wh(v["res"])
        W, H = wh or (1920, 1080)
        src0 = (W, H)  # the size camera 1 comes in
        bgl = layout == LAYOUT_BG
        if bgl:
            W, H = self._bg_size()  # the video has the size chosen for the background
        n = 1 + len(cams)
        positions = [self._pos_of(i) for i in ids]
        cells = [(_even(W), _even(H))] * n if (separate or (n == 1 and not bgl)) else layout_cells(
            layout, W, H, n, positions, self._pip_n(), self._bg_params())
        modes = self._extra_modes(ids, cams, cells, fps, separate)
        sizes = {}
        for k, path in enumerate(cams, start=1):
            size, rate = modes[k - 1]
            sizes[k] = size
            cmd += (["-thread_queue_size", "1024"] + offs(k) + ["-f", "v4l2"] + ts_opts +
                    ["-input_format", "mjpeg", "-video_size", size, "-framerate", str(rate),
                     "-i", path])
        bg_idx = None
        if bgl and not separate and self._bg_file():
            bg_idx = n  # the background picture is the input after the cameras
            cmd += ["-i", self._bg_file()]
        # ---- audio inputs
        base = n + (1 if bg_idx is not None else 0)
        for (src, _g), d in zip(asrc, adel):
            tot = max(0.0, delay) + d  # the audio delay (positive) + this microphone's Delay
            cmd += (["-thread_queue_size", "1024"] + (["-itsoffset", f"{tot:.3f}"] if tot > 0 else [])
                    + ["-f", "pulse", "-i", src])

        # ---- filter graph
        zoom_vf = self._primary_vf(v, kind)
        fc = []
        if separate or (n == 1 and not bgl):
            if self._deco_on(ids[0]):  # shape and box of a picture that is not joined
                fc.append(f"[0:v]{zoom_vf or 'null'}[b0]")
                chains, _sz = self._deco("b0", "m0", ids[0], _even(W), _even(H), fps)
                fc += chains
            else:
                fc.append(f"[0:v]{zoom_vf or 'null'}[m0]")
        else:
            pres = [zoom_vf] + [self._cam_view(ids[k]) for k in range(1, n)]
            srcs = [src0] + [tuple(int(x) for x in sizes[k].split("x")) for k in range(1, n)]
            fc += self._compose_graph(pres, cells, layout, W, H, fps, ids, positions, srcs=srcs,
                                      bg_idx=bg_idx)
        if separate:
            for k in range(1, n):
                chain = [f"fps={fps}"]
                view = self._cam_view(ids[k])
                if view:
                    chain.append(view)
                    if self._cam_crop(ids[k]):  # the crop makes it smaller: scale back
                        sw, sh = res_wh(sizes[k])
                        chain.append(f"scale={sw}:{sh}")
                chain.append("format=yuv420p")
                if self._deco_on(ids[k]):
                    fc.append(f"[{k}:v]{','.join(chain)}[b{k}]")
                    sw, sh = res_wh(sizes[k])
                    chains, _sz = self._deco(f"b{k}", f"m{k}", ids[k], _even(sw), _even(sh), fps)
                    fc += chains
                else:
                    fc.append(f"[{k}:v]{','.join(chain)}[m{k}]")
        fc = self._wrap_whole(fc, range(n) if (separate or tracks) else [0], W, H, fps)
        # the preview shows camera "Controls for" when the cameras are recorded separately, or all
        # of them in a grid
        ksel = ids.index(self.ctl) if ((separate or tracks) and self.ctl in ids) else 0
        grid = bool(preview and (separate or tracks) and n > 1 and v["preview_all"])
        taps = set(range(n)) if grid else {ksel}
        if preview:
            pw, ph = self._preview_dims()
            if grid:
                for k in range(n):
                    fc.append(f"[m{k}]split=2[r{k}][t{k}]")
                fc += self._grid_filters([f"t{k}" for k in range(n)], pw, ph)
            else:
                fc.append(f"[m{ksel}]split=2[r{ksel}][p0]")
                fc.append(f"[p0]fps={PREVIEW_FPS},scale={pw}:{ph}:force_original_aspect_ratio=decrease,"
                          f"pad={pw}:{ph}:(ow-iw)/2:(oh-ih)/2:black,format=rgb24[vp]")
        # live stream: one picture, the joined one or the camera "Controls for"
        op = self._out_plan(v, tracks, test)
        nets, share, whip, vcam = op["nets"], op["share"], op["whip"], op["vcam"]
        own_net = bool(nets) and not share           # live outputs with an encode of their own
        stream = own_net or bool(whip)
        any_net_branch = own_net or bool(whip) or bool(vcam)
        sv = wv = None
        encoded = {}
        kst = ksel if (separate or tracks) else 0     # the picture the live outputs carry
        for k in range(n if (separate or tracks) else 1):
            src_label = f"r{k}" if (preview and k in taps) else f"m{k}"
            if any_net_branch and k == kst:
                names = [f"sf{k}"] + (["ss%d" % k] if own_net else []) + (["sw%d" % k] if whip else []) + (
                    ["sc%d" % k] if vcam else [])
                fc.append(f"[{src_label}]split={len(names)}" + "".join(f"[{x}]" for x in names))
                src_label = f"sf{k}"
                if own_net:
                    sc = f"scale=-2:{STREAM_HEIGHT[v['stream_res']]}," if v["stream_res"] in STREAM_HEIGHT else ""
                    fc.append(f"[ss{k}]{sc}format=nv12,hwupload[sv]" if v["hw"]
                              else f"[ss{k}]{sc}format=yuv420p[sv]")
                    sv = "sv"
                if whip:  # WebRTC wants H.264 and Opus, at most 720p is sent
                    fc.append(f"[sw{k}]scale=-2:'min(720,ih)',format=nv12,hwupload[wv]" if v["hw"] else
                              f"[sw{k}]scale=-2:'min(720,ih)',format=yuv420p[wv]")
                    wv = "wv"
                if vcam:
                    fc.append(f"[sc{k}]format=yuv420p[vc]")
            if v["hw"]:
                fc.append(f"[{src_label}]format=nv12,hwupload[e{k}]")
                encoded[k] = f"e{k}"
            else:
                encoded[k] = src_label
        # ---- sound: which output gets which source (see audio_plan)
        plan = self.audio_plan(v, ids, n, separate, tracks, test, any_audio, akeys)
        if share and any_audio and not plan[kst if (separate and kst < len(plan)) else 0]:
            plan[kst if (separate and kst < len(plan)) else 0] = ["mix"]
        n_extra_mix = (1 if own_net else 0) + (1 if whip else 0)
        if n_extra_mix and any_audio:
            plan = plan + [["mix"]] * n_extra_mix  # the live outputs get the mix of the sources
        if any_audio:
            mix_needed = any("mix" in outs for outs in plan)
            direct = {}
            for outs in plan:
                for key in outs:
                    if key != "mix":
                        direct[key] = direct.get(key, 0) + 1
            pools = {}
            mic_fx, master_fx = self._mic_fx(), self._master_fx()
            duck = (bool(v["duck_on"]) and "mic" in akeys and "sys" in akeys
                    and (mix_needed or direct.get("sys", 0) > 0))
            if duck:
                jm, js = akeys.index("mic"), akeys.index("sys")
            for j, (_src, g) in enumerate(asrc):
                users = (1 if mix_needed else 0) + direct.get(akeys[j], 0)
                pools[j] = []
                if duck and j == jm:
                    users += 1                    # one more copy steers the ducking
                if users == 0:
                    continue  # nobody uses this source: leave the input unconnected
                chain = ([f"volume={g:.2f}"] if abs(g - 1) > 0.001 else []) + [
                    "aresample=async=1:first_pts=0"]
                if mic_fx and akeys[j] != "sys":
                    chain.append(mic_fx)
                if duck and j == js:
                    amt = max(1, min(10, int(v["duck_amt"])))
                    fc.append(f"[{base + j}:a]{','.join(chain)}[sraw]")
                    fc.append(f"[sraw][duckkey]sidechaincompress=threshold=0.02:ratio={2 + amt * 2}:"
                              f"attack=20:release=400:makeup=1[s{j}]")
                else:
                    fc.append(f"[{base + j}:a]{','.join(chain)}[s{j}]")
                if users == 1:
                    pools[j] = [f"s{j}"]
                else:
                    pools[j] = [f"s{j}_{t}" for t in range(users)]
                    fc.append(f"[s{j}]asplit={users}" + "".join(f"[{nm}]" for nm in pools[j]))
                if duck and j == jm:
                    keyl = pools[j].pop()
                    fc.append(f"[{keyl}]anull[duckkey]")
            tail = ",volumedetect" if test else ""
            labels = {}  # key -> labels, one for every output that uses it
            if mix_needed:
                m = sum(outs.count("mix") for outs in plan)
                ins = [pools[j].pop(0) for j in range(len(asrc))]
                if len(asrc) == 1:
                    mixed = f"[{ins[0]}]anull"
                else:
                    mixed = ("".join(f"[{nm}]" for nm in ins) +
                             f"amix=inputs={len(asrc)}:duration=longest:normalize=0,"
                             f"alimiter=limit=0.95:level=disabled")
                if master_fx:
                    mixed += "," + master_fx
                mixed += tail
                if m == 1:
                    fc.append(mixed + "[aout]")
                    labels["mix"] = ["aout"]
                else:
                    fc.append(mixed + f",asplit={m}" + "".join(f"[aout_{t}]" for t in range(m)))
                    labels["mix"] = [f"aout_{t}" for t in range(m)]
            for key in direct:
                j = akeys.index(key)
                labels[key] = [pools[j].pop(0) for _ in range(direct[key])]
                if master_fx:
                    for t, lb in enumerate(labels[key]):
                        fc.append(f"[{lb}]{master_fx}[{lb}_m]")
                        labels[key][t] = f"{lb}_m"
        tap_out = []
        if not test:
            fc, tap_out = self._tap_graph(fc, ids)
        cmd += ["-filter_complex", ";".join(fc)]

        # ---- outputs
        enc = self._enc_opts(v, "tee" if share else "rec")
        base_path, ext = os.path.splitext(out_path or "")
        self._out_extras = []
        def sound(outs, first_audio_index=0):
            """-map options of the sound streams of one output file (or -an)."""
            o, idx = [], first_audio_index
            for key in outs:
                o += ["-map", f"[{labels[key].pop(0)}]"]
                idx += 1
            return o + (audio_encoder_args(v) if outs else ["-an"])

        if tracks:  # one file, one video track per camera, and sound tracks
            o = []
            for k in range(n):
                o += ["-map", f"[{encoded[k]}]", f"-metadata:s:v:{k}", f"title=Camera {ids[k] + 1}"]
            outs = plan[0]
            o += sound(outs)
            for t in range(len(outs)):
                o += [f"-metadata:s:a:{t}", f"title={self._audio_title(self._plan_cams[t], outs[t])}"]
            o += enc
            o += ["-t", str(TEST_SECONDS), "-f", "null", "-"] if test else [out_path]
            cmd += o
        n_files = 0 if tracks else (n if separate else 1)
        for k in range(n_files):
            o = ["-map", f"[{encoded[k]}]"]
            o += sound(plan[k])
            o += enc
            if test:
                o += ["-t", str(TEST_SECONDS), "-f", "null", "-"]
            else:
                if k == 0:
                    target = out_path
                else:
                    target = unique_path(f"{base_path}_cam{ids[k] + 1}{ext}")
                    self._out_extras.append(target)
                if share and k == kst:  # one encode: the file and the live outputs from the same packets
                    members = [tee_member(self._file_fmt(v), target)] + [
                        tee_member(fmt, tgt, onfail="ignore", **({"select": "v:0,a:0"} if plan[k] else {}), **opt)
                        for _kind, fmt, tgt, opt in nets]
                    o += ["-flags", "+global_header", "-f", "tee", "|".join(members)]
                else:
                    o.append(target)
            cmd += o
        if own_net:  # the live outputs get an encode of their own: constant bitrate, key frame every 2 s
            cmd += ["-map", f"[{sv}]"] + self._stream_enc(v)
            if any_audio:
                cmd += sound(plan[-n_extra_mix]) + ["-ar", "44100"]
            else:
                cmd += ["-an"]
            if len(nets) == 1:
                _kind, fmt, tgt, opt = nets[0]
                cmd += ["-f", fmt] + [x for kv in opt.items() for x in ("-" + kv[0], str(kv[1]))] + [tgt]
            else:
                cmd += ["-flags", "+global_header", "-f", "tee", "|".join(
                    tee_member(fmt, tgt, onfail="ignore", **opt) for _kind, fmt, tgt, opt in nets)]
        if whip:  # WebRTC: H.264 + Opus, to a WHIP server
            cmd += ["-map", f"[{wv}]"] + video_encoder_args(v, "live", codec="H.264")
            cmd += ["-bf", "0"]
            if any_audio:
                cmd += ["-map", f"[{labels['mix'].pop(0)}]", "-c:a", "libopus", "-b:a", "128k", "-ar", "48000"]
            else:
                cmd += ["-an"]
            cmd += (["-authorization", whip[1]] if whip[1] else []) + ["-f", "whip", whip[0]]
        if vcam:  # a virtual webcam: raw frames to the v4l2loopback device
            cmd += ["-map", "[vc]", "-an", "-pix_fmt", "yuv420p", "-f", "v4l2", vcam]
        if preview:
            cmd += ["-map", "[vp]", "-an", "-pix_fmt", "rgb24"]
            if test:
                cmd += ["-t", str(TEST_SECONDS)]
            cmd += ["-f", "rawvideo", "pipe:1"]
        cmd += tap_out
        return cmd

    def build_command(self, out_path, preview=False, test=False):
        return rewrite_inputs(self._build_command_raw(out_path, preview, test))

    def _build_command_raw(self, out_path, preview=False, test=False):
        """Recording command. preview=True adds a second, tiny raw-video output on stdout for the
        live view; test=True runs TEST_SECONDS and discards the output (with a mic level check)."""
        v = self._values()
        self._out_extras = []
        if (self.extra_cams() or self.extra_mics() or v["layout"] == LAYOUT_BG
                or self._deco_on(0) or (not test and (
                    self._stream_target(v) or v["hls_on"] or v["dash_on"] or v["whip_on"]
                    or v["vcam_on"]))):
            return self._build_multi(v, out_path, preview, test)
        kind = self.src_kind()
        cmd = ["ffmpeg", "-hide_banner"] + ([] if kind == "wayland" else ["-nostdin"])
        if v["hw"]:
            cmd += ["-vaapi_device", v["vaapi_device"]]
        # manual audio/video offset: positive delays the audio, negative delays the video
        delay = max(-5000, min(5000, int(v["audio_delay"]))) / 1000.0
        v_hold = max(0.0, -delay) + self._vdelay(0)  # the audio delay (negative) + the Delay box
        v_off = ["-itsoffset", f"{v_hold:.3f}"] if v_hold > 0 else []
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
                tot = max(0.0, delay) + self._mic_delay_s(v)
                cmd += (["-thread_queue_size", "1024"] +
                        (["-itsoffset", f"{tot:.3f}"] if tot > 0 else []) +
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
                chain += [x for x in ((self._mic_fx() if mic else ""), self._master_fx()) if x]
                cmd += ["-af", ",".join(chain + (["volumedetect"] if test else []))]
            else:
                mfx, xfx = self._mic_fx(), self._master_fx()
                fc = (f"[1:a]volume={g_mic:.2f},{tail}" + (f",{mfx}" if mfx else "") + "[mic];"
                      f"[2:a]volume={g_mon:.2f},{tail}[sys];"
                      "[mic][sys]amix=inputs=2:duration=longest:normalize=0,"
                      "alimiter=limit=0.95:level=disabled"
                      + (f",{xfx}" if xfx else "")
                      + (",volumedetect" if test else "") + "[aout]")
                cmd += ["-filter_complex", fc, "-map", "0:v:0", "-map", "[aout]"]
        zoom_vf = ",".join(p for p in (self._primary_vf(v, kind), self._whole_fx(*self._cam_size(0))) if p)
        if v["hw"]:
            chain = [c for c in (zoom_vf, "format=nv12", "hwupload") if c]
            cmd += ["-vf", ",".join(chain)]
        elif zoom_vf:
            cmd += ["-vf", zoom_vf]
        self._raw_copy = bool(v.get("raw")) and not zoom_vf and not v["hw"]
        cmd += self._enc_opts(v)
        self._raw_copy = False
        if any_audio:
            cmd += audio_encoder_args(v)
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
            if want and self._cam_dzoom(0) <= 1.0:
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

    def _tap_graph(self, fc, ids):
        """Cameras that have their own preview window get their own picture out of ffmpeg: the input
        is split, one copy feeds the normal graph, the other goes to a pipe of its own.
        Returns (filter chains, extra output arguments)."""
        taps = {i: t for i, t in self._cam_taps.items() if i in ids}
        if not taps:
            return fc, []
        extra = []
        for i in taps:
            k = ids.index(i)
            fc = [f.replace(f"[{k}:v]", f"[x{k}a]") for f in fc]
        for i, t in taps.items():
            k = ids.index(i)
            w, h = t["size"]
            view = self._cam_view(i)
            used = any(f"[x{k}a]" in f for f in fc)  # does the normal graph still use this input?
            if used:
                fc.append(f"[{k}:v]split=2[x{k}a][x{k}b]")
            fc.append((f"[x{k}b]" if used else f"[{k}:v]") + (view + "," if view else "") +
                      f"fps={PREVIEW_FPS},scale={w}:{h}:force_original_aspect_ratio=decrease,"
                      f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,format=rgb24[cp{k}]")
            extra += ["-map", f"[cp{k}]", "-an", "-f", "rawvideo", "-pix_fmt", "rgb24", f"pipe:{t['fd']}"]
        return fc, extra

    def _grid_filters(self, labels, pw, ph):
        """Tiles (one per label) joined into one pw x ph picture [vp]: every camera in its own
        cell, side by side for two, 2 columns for more."""
        n = len(labels)
        cols = n if n <= 2 else 2
        rows = -(-n // cols)
        tw, th = (pw // cols) // 2 * 2, (ph // rows) // 2 * 2
        fc = []
        for k, lab in enumerate(labels):
            fc.append(f"[{lab}]fps={PREVIEW_FPS},scale={tw}:{th}:force_original_aspect_ratio=decrease,"
                      f"pad={tw}:{th}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,format=yuv420p[g{k}]")
        if n == 1:
            joined = "g0"
        else:
            lay = "|".join(f"{(k % cols) * tw}_{(k // cols) * th}" for k in range(n))
            fc.append("".join(f"[g{k}]" for k in range(n)) + f"xstack=inputs={n}:layout={lay}[xg]")
            joined = "xg"
        fc.append(f"[{joined}]pad={pw}:{ph}:(ow-iw)/2:(oh-ih)/2:black,format=rgb24[vp]")
        return fc

    def _build_preview_grid(self):
        """Live preview of every camera at once, each in its own cell (separate files / tracks)."""
        v = self._values()
        kind = self.src_kind()
        ids = self._ctl_ids()
        n = len(ids)
        pw, ph = self._preview_dims()
        cols = n if n <= 2 else 2
        tw = pw // cols
        cmd = (["ffmpeg", "-hide_banner"] + ([] if kind == "wayland" else ["-nostdin"]) +
               ["-loglevel", "warning", "-fflags", "nobuffer"])
        fc = []
        src_wh = {}  # k -> (size of the input, width of the recorded picture)
        for k, i in enumerate(ids):
            if i == 0 and kind != "camera":
                cmd += self._video_input(PREVIEW_FPS, want=self._preview_dims())
                src_wh[k] = (self._preview_dims(), self.screen_out()[0])
            else:
                path = self._path_of(i)
                modes = self._modes_for(path)
                if i == 0:
                    res, fps = v["res"], v["fps"]
                else:
                    row = self.xcam[i - 1]
                    res, fps = row["res"].get(), row["fps"].get()
                if res not in modes:
                    res = max(modes, key=lambda m: int(m.split("x")[0]) * int(m.split("x")[1]))
                try:
                    fps = int(fps)
                except (TypeError, ValueError):
                    fps = min(modes[res], key=lambda f: abs(f - 30))
                mode_res, mode_fps = pick_preview_mode(modes, res, fps, tw)
                if self._cam_hw(i):
                    mode_res, mode_fps = res, fps
                cmd += ["-f", "v4l2", "-input_format", "mjpeg", "-video_size", mode_res,
                        "-framerate", str(mode_fps), "-i", path]
                src_wh[k] = (res_wh(mode_res), res_wh(res)[0])
            view = self._view_final(i)
            if v["preview_all"] or n == 1 or k == (ids.index(self.ctl) if self.ctl in ids else 0):
                if self._deco_on(i) and src_wh.get(k) and src_wh[k][0]:
                    (sw, sh), rw = src_wh[k]
                    fc.append(f"[{k}:v]{view or 'null'}[u{k}]")
                    chains, _sz = self._deco(f"u{k}", f"t{k}", i, _even(sw), _even(sh),
                                             PREVIEW_FPS, k=sw / float(max(1, rw)))
                    fc += chains
                else:
                    fc.append(f"[{k}:v]{view or 'null'}[t{k}]")
        if v["preview_all"] or n == 1:
            fc += self._grid_filters([f"t{k}" for k in range(n)], pw, ph)
        else:  # only the selected camera in the main picture (the others go to their windows)
            ks = ids.index(self.ctl) if self.ctl in ids else 0
            fc.append(f"[t{ks}]fps={PREVIEW_FPS},scale={pw}:{ph}:force_original_aspect_ratio=decrease,"
                      f"pad={pw}:{ph}:(ow-iw)/2:(oh-ih)/2:black,format=rgb24[vp]")
        fc, extra = self._tap_graph(fc, ids)
        return cmd + ["-filter_complex", ";".join(fc), "-map", "[vp]", "-f", "rawvideo", "pipe:1"] + extra

    def _build_preview_single(self, c):
        """Live preview of one additional camera (the one chosen in "Controls for")."""
        path = self._path_of(c)
        modes = self._modes_for(path)
        row = self.xcam[c - 1]
        res, fps = row["res"].get(), row["fps"].get()
        if res not in modes:  # Auto: the biggest mode the camera has
            res = max(modes, key=lambda m: int(m.split("x")[0]) * int(m.split("x")[1]))
        try:
            fps = int(fps)
        except (TypeError, ValueError):
            fps = min(modes[res], key=lambda f: abs(f - 30))
        pw, ph = self._preview_dims()
        mode_res, mode_fps = pick_preview_mode(modes, res, fps, pw)
        if self._cam_hw(c):  # the camera's own zoom depends on the mode: use the recorded one
            mode_res, mode_fps = res, fps
        pw, ph = preview_size(res, self._box())
        pz = self._view_final(c)
        vf = f"fps={PREVIEW_FPS}," + (pz + "," if pz else "") + f"scale={pw}:{ph}"
        head = ["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "warning",
                "-fflags", "nobuffer", "-f", "v4l2", "-input_format", "mjpeg",
                "-video_size", mode_res, "-framerate", str(mode_fps), "-i", path]
        if self._deco_on(c):
            return head + self._pv_one(c, vf, pw, ph, res_wh(res)[0])
        return head + ["-vf", vf, "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"]

    def _build_preview_multi(self, cams):
        """Live preview of several cameras joined as they will be recorded (small cheap modes)."""
        v = self._values()
        layout = v["layout"]
        kind = self.src_kind()
        ids = self._ctl_ids()
        n = 1 + len(cams)
        positions = [self._pos_of(i) for i in ids]
        pw, ph = self._preview_dims()
        bgp = self._bg_params()
        cells = layout_cells(layout, pw, ph, n, positions, self._pip_n(), bgp)
        try:
            fps = int(v["fps"])
        except (TypeError, ValueError):
            fps = 30
        wh = self.screen_out() if kind != "camera" else res_wh(v["res"])
        W, H = wh or (1920, 1080)
        src0 = (W, H)
        if layout == LAYOUT_BG:
            W, H = self._bg_size()
        rec_cells = layout_cells(layout, W, H, n, positions, self._pip_n(), bgp)
        rec_modes = self._extra_modes(ids, cams, rec_cells, fps, False)
        cmd = (["ffmpeg", "-hide_banner"] + ([] if kind == "wayland" else ["-nostdin"]) +
               ["-loglevel", "warning", "-fflags", "nobuffer"])
        if kind == "camera":
            mode_res, mode_fps = pick_preview_mode(self.modes, v["res"], fps, cells[0][0])
            if self._cam_hw(0):  # the camera's zoom depends on the mode: use the recorded one
                mode_res, mode_fps = v["res"], fps
            cmd += ["-f", "v4l2", "-input_format", "mjpeg", "-video_size", mode_res,
                    "-framerate", str(mode_fps), "-i", self.cam_path()]
        else:
            cmd += self._video_input(PREVIEW_FPS, want=self._preview_dims())
        for k, path in enumerate(cams, start=1):
            size, rate = rec_modes[k - 1]
            if not self._cam_hw(ids[k]):
                size, rate = pick_preview_mode(self._modes_for(path), size, rate, cells[k][0])
            cmd += ["-f", "v4l2", "-input_format", "mjpeg", "-video_size", size,
                    "-framerate", str(rate), "-i", path]
        bg_idx = None
        if layout == LAYOUT_BG and self._bg_file():
            bg_idx = n
            cmd += ["-i", self._bg_file()]
        pres = [self._cam_view(ids[k]) for k in range(n)]
        srcs = [src0] + [tuple(int(x) for x in rec_modes[k][0].split("x")) for k in range(n - 1)]
        fc = self._compose_graph(pres, cells, layout, pw, ph, PREVIEW_FPS, ids, positions,
                                 all_fps=True, srcs=srcs, ref_w=W, bg_idx=bg_idx)
        fc = self._wrap_whole(fc, [0], pw, ph, PREVIEW_FPS)
        fc.append(f"[m0]scale={pw}:{ph},format=rgb24[vp]")
        fc, extra = self._tap_graph(fc, ids)
        return cmd + ["-filter_complex", ";".join(fc), "-map", "[vp]", "-f", "rawvideo", "pipe:1"] + extra

    def build_preview_command(self):
        return rewrite_inputs(self._build_preview_command_raw())

    def _build_preview_command_raw(self):
        """Standalone live preview: a cheap camera mode with the same aspect ratio."""
        cams = self.extra_cams()
        if (cams or self.v["layout"].get() == LAYOUT_BG) and self.v["layout"].get() not in SPLIT_LAYOUTS:
            return self._build_preview_multi(cams)
        if cams and (self.v["preview_all"].get() or (self._cam_taps and
                                                      self.v["layout"].get() in SPLIT_LAYOUTS)):
            return self._build_preview_grid()
        if cams and self.ctl in self._ctl_ids() and self.ctl != 0:
            return self._build_preview_single(self.ctl)  # separate files / tracks: the selected camera
        if self.src_kind() != "camera":
            pw, ph = self._preview_dims()
            pz = self._view_final(0)
            vf = f"fps={PREVIEW_FPS}," + (pz + "," if pz else "") + f"scale={pw}:{ph}"
            head = (["ffmpeg", "-hide_banner"] + ([] if self.src_kind() == "wayland" else ["-nostdin"])
                    + ["-loglevel", "warning", "-fflags", "nobuffer"]
                    + self._video_input(PREVIEW_FPS, want=self._preview_dims()))
            if self._deco_on(0):
                return head + self._pv_one(0, vf, pw, ph, self.screen_out()[0])
            return head + ["-vf", vf, "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"]
        try:
            fps = int(self.v["fps"].get())
        except ValueError:
            fps = 30
        res = self.v["res"].get()
        mode_res, mode_fps = pick_preview_mode(self.modes, res, fps, self._preview_dims()[0])
        if self._cam_hw(0):
            # The camera's own zoom is not the same amount in every camera mode (many cameras
            # limit or change it at higher resolutions). So with camera zoom the preview opens
            # the exact mode that will be recorded, and shows the zoom you will really get.
            mode_res, mode_fps = res, fps
        pw, ph = preview_size(res, self._box())
        pz = self._view_final(0)
        vf = f"fps={PREVIEW_FPS}," + (pz + "," if pz else "") + f"scale={pw}:{ph}"
        head = ["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "warning",
                "-fflags", "nobuffer", "-f", "v4l2", "-input_format", "mjpeg",
                "-video_size", mode_res, "-framerate", str(mode_fps),
                "-i", self.cam_path()]
        if self._deco_on(0):
            return head + self._pv_one(0, vf, pw, ph, res_wh(res)[0])
        return head + ["-vf", vf, "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"]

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
        if self._values()["engine"] == "vaapi" and not os.path.exists(self.v["vaapi_device"].get()):
            messagebox.showerror("VAAPI device missing",
                                 f"{self.v['vaapi_device'].get()} does not exist.\n"
                                 "Check `ls /dev/dri` or turn off hardware acceleration.")
            return

        if self.v["stream_on"].get() and not self._stream_target(self._values()):
            messagebox.showerror("Live streaming",
                                 "Streaming is on, but the server address is missing or does not "
                                 "start with rtmp://, rtmps://, srt:// or rtsp://.")
            return
        self._extras_changed()  # (this also switches to mkv for separate video tracks)
        name = self._file_name()
        self.out_path = unique_path(os.path.join(
            folder, f"{name}.{self._container()}"))
        self.post_final = None
        if self.v["capture"].get() == CAPTURE_MODES[2]:
            pv = self._values()["post"]
            self.post_final = unique_path(os.path.join(folder, f"{name}.{pv['container']}"))
            self.out_path = unique_path(os.path.join(folder, f"{name}.raw.mkv"))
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
        self._prepare_cam_taps()
        cmd = self.build_command(self.out_path, preview=want_preview)
        self._save_config()
        self._prepare_camera()
        self._drain_lines()
        self.clear_log()  # every recording starts with a fresh log
        self._starts, self._cur_in = {}, None
        self._enc_hist, self._rec_t0, self._lag_min, self._stop_target = [], time.time(), None, None
        self._noise_seen = self._noise_noted = False
        self._log("$ " + " ".join(shlex.quote(c) for c in cmd))
        self._log_audio_sources()
        if self._stream_target(self._values()):
            self._log("Live stream on (the key is hidden in this log).")
        self._start_live_server(self._values())
        op = self._out_plan(self._values(), self.v["layout"].get() == LAYOUT_TRACKS and bool(self.extra_cams()))
        if op["why"]:
            self._log("Note: " + op["why"] + ".")
        if op["share"]:
            self._log("One encode feeds the file and the live outputs (tee).")

        try:
            self.proc = self._spawn(
                cmd, stderr=subprocess.PIPE,
                stdout=subprocess.PIPE if want_preview else subprocess.DEVNULL,
                pass_fds=self._spawn_taps())
        except OSError as e:
            self._close_cam_taps()
            messagebox.showerror("Failed to start ffmpeg", str(e))
            return
        self._attach_cam_readers()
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

    # ---- how long to keep recording after Stop, from the encoder's speed
    def _note_progress(self, line):
        """Remember how far the encoder has got (the 'time=' of ffmpeg's progress line)."""
        m = re.search(r"time=(\d+):(\d+):([\d.]+)", line)
        if not m:
            return
        out = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
        now = time.time()
        self._enc_hist.append((now, out))
        del self._enc_hist[:-12]
        lag = (now - self._rec_t0) - out
        if out > 0.1 and (self._lag_min is None or lag < self._lag_min):
            self._lag_min = lag  # the lowest lag seen is the normal start-up latency

    def _encoder_speed(self):
        """Seconds of video the encoder finishes per second of real time, over the last seconds."""
        h = self._enc_hist
        if len(h) < 2:
            return None
        t1, o1 = h[-1]
        recent = [x for x in h if x[0] >= t1 - 4.0]  # the last 4 seconds only
        (t0, o0) = recent[0]
        if t1 - t0 < 1.0:
            return None
        return max(0.05, (o1 - o0) / (t1 - t0))

    def plan_stop(self, delay, now=None):
        """(extra seconds, target) for a Stop pressed now. The file must hold the picture up to the
        moment of Stop plus `delay` seconds. The encoder is at `out` seconds and does `speed`
        seconds per second, so it needs (target - out) / speed seconds of real time; whatever is
        more than `delay` is the extra time to add. Without progress information: no extra."""
        now = time.time() if now is None else now
        h = self._enc_hist
        speed = self._encoder_speed()
        if not h or speed is None or self._lag_min is None:
            return 0.0, None
        out = h[-1][1]
        at_press = (now - self._rec_t0) - self._lag_min  # media time of the moment of Stop
        target = at_press + delay
        need = max(0.0, target - out) / min(speed, 4.0)
        extra = max(0.0, need - delay)
        if extra > 0:
            extra += 1.0  # a little margin
        return min(extra, STOP_EXTRA_MAX), target

    def stop(self):
        """Keep recording for the configured extra seconds (plus the time the encoder still needs to
        catch up), then stop gracefully."""
        if self.proc and self.proc.poll() is None and not self.stopping:
            self.stopping = True
            self.btn_stop.config(state="disabled")
            try:
                delay = max(0, min(60, int(self.v["stop_delay"].get())))
            except (tk.TclError, ValueError):
                delay = DEFAULTS["stop_delay"]
            extra, self._stop_target = self.plan_stop(delay)
            self._stop_extra = int(math.ceil(extra))
            if self._stop_extra:
                self._log(f"The encoder is behind (speed {self._encoder_speed() or 0:.2f}x): "
                          f"adding {self._stop_extra} s to the {delay} s so the end is not cut.")
            self._stop_waited = 0
            self._countdown(delay + self._stop_extra)

    def _caught_up(self):
        """True when the encoder has reached the end of what must be recorded."""
        if self._stop_target is None or not self._enc_hist:
            return True
        return self._enc_hist[-1][1] >= self._stop_target - 0.7

    def _countdown(self, n):
        if not self.proc or self.proc.poll() is not None:
            return
        if n > 0:
            extra = f" (+{self._stop_extra} s for the encoder)" if getattr(self, "_stop_extra", 0) else ""
            self.lbl_status.config(text=f"● REC  stopping in {n}s{extra}…")
            self.after(1000, lambda: self._countdown(n - 1))
            return
        # still behind after the planned time (the speed changed): wait a little longer, but not forever
        if (not self._caught_up() and getattr(self, "_stop_waited", 0) < STOP_EXTRA_MAX
                and not self.share_lost):
            self._stop_waited = getattr(self, "_stop_waited", 0) + 1
            self.lbl_status.config(text="● REC  the encoder is catching up…")
            self.after(1000, lambda: self._countdown(0))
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
            if last_stat:
                self._note_progress(last_stat)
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

    def _log_audio_sources(self):
        """Say which device each microphone really is, and warn when it is muted or at 0%."""
        if not self.v["audio"].get() and not any(r["on"].get() for r in self.xmic):
            return
        labels = []
        if self.v["audio"].get():
            labels.append(("Microphone 1", self.v["asource"].get()))
        for k, r in enumerate(self.xmic):
            if r["on"].get():
                labels.append((f"Microphone {k + 2}", r["src"].get()))
        for who, label in labels:
            src = self.mic_map.get(label, label)
            info = source_info(src)
            bits = [f"{who}: {label} → {info['name']}"]
            if info["mute"]:
                bits.append("MUTED")
            if info["volume"] is not None:
                bits.append(f"volume {info['volume']}%")
            self._log("Sound: " + ", ".join(bits))
            if info["mute"] or info["volume"] == 0:
                self._log(f"⚠ {who} is {'muted' if info['mute'] else 'at 0%'} in the sound system: the recording "
                          "will be silent. Unmute it (pavucontrol or: pactl set-source-mute "
                          f"{info['name']} 0).")

    def _check_silence(self, path):
        """After a recording: say in the log when the sound track has nothing in it."""
        def work():
            lvl = silence_level(path)
            if lvl is None:
                return
            if lvl <= -80:
                self.lines.put("⚠ The recording has NO SOUND (the loudest sample is silence). Check which "
                               "microphone is chosen, that it is not muted, and its volume: see the 'Sound:' "
                               "line at the top of this log.")
            elif lvl <= -50:
                self.lines.put(f"⚠ The sound is very quiet (loudest sample {lvl:.0f} dB): check the microphone volume.")
        threading.Thread(target=work, daemon=True).start()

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
            if self.v["audio"].get() or any(r["on"].get() for r in self.xmic):
                self._check_silence(self.out_path)
            for extra in self._out_extras:
                if os.path.exists(extra):
                    self._log(f"Also saved: {extra}")
        else:
            self.lbl_status.config(text="Failed — see log")
            self._log(f"ffmpeg exited with code {rc}; no output file was written.")
        self._release(self.proc)
        self.proc = None
        self._stop_live_server()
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
            if not self.fixing:
                if self.post_final:
                    self._maybe_post_encode()
                else:
                    self._maybe_two_pass()
        self.rec_screen = False
        if lost:  # the desktop sharing ended by itself
            self.after(150, lambda: self._share_alert(ok, rc))
        else:
            self.share_lost = None

    def _stop_live_server(self):
        srv = getattr(self, "live_server", None)
        if srv:
            srv.stop()
            self.live_server = None

    def _start_live_server(self, v):
        self._stop_live_server()
        if not v["serve_on"]:
            return
        base = str(v.get("folder") or default_videos_dir())
        folders = {}
        if v["hls_on"]:
            folders["hls"] = str(v["hls_dir"]).strip() or os.path.join(base, "live_hls")
        if v["dash_on"]:
            folders["dash"] = str(v["dash_dir"]).strip() or os.path.join(base, "live_dash")
        if not folders:
            return
        try:
            self.live_server = LiveServer(v["serve_port"], folders)
            for k in folders:
                self._log(f"Serving {k}: http://localhost:{self.live_server.port}/{k}/"
                          + ("index.m3u8" if k == "hls" else "manifest.mpd"))
        except OSError as e:
            self._log(f"Could not start the web server on port {v['serve_port']}: {e}")

    def _maybe_two_pass(self):
        v = self._values()
        if not (v["two_pass"] and v["rc"] != RATE_MODES[0] and v["engine"] == "sw"
                and v["codec"] != "AV1" and self.out_path):
            return
        self.twopass = {"done": False}
        self.lbl_status.config(text="Re-encoding with two passes…")
        self.btn_start.config(state="disabled")

        def work(job, path, vals):
            job["ok"], job["msg"], job["path"] = two_pass_encode(path, vals)
            job["done"] = True
        threading.Thread(target=work, args=(self.twopass, self.out_path, v), daemon=True).start()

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
