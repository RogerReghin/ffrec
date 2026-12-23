#!/usr/bin/env python3
"""ffrec: record cameras, the screen and sound with ffmpeg. This file is the recording part: the presets, the
devices, the ffmpeg commands, and in the class Recorder everything that happens while recording. The window is in qt/;
qt/host.py joins the two. Started as a program, this file opens the window.

Requirements (Ubuntu / Zorin), when it is not the AppImage: see README.md.
"""

APP_VERSION = "v1.64.1"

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
from datetime import datetime
from pathlib import Path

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
    "cam1_on": True,           # Camera 1 (or the screen chosen there) is used; off: the additional cameras, or only sound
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
    "monitor": False,   # also record the system sound (follows the Sound box of the cameras in use)
    "audio_sys": False, # the same for recordings of only sound, which have no camera with a Sound box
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
# recordings of only sound: the file type of each codec
AUDIO_FILES = {"AAC": "m4a", "Opus": "opus", "FLAC": "flac", "MP3": "mp3"}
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
        # a steady bitrate works only without B-frames; SVT-AV1 1.7 chose that by itself, newer ones refuse to start
        a += ["-b:v", f"{kb}k", "-svtav1-params", "rc=2:pred-struct=1"]
    elif enc == "libsvtav1":
        a += ["-b:v", f"{kb}k"]                  # newer versions take no -maxrate together with a bitrate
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


def audio_only_template(template):
    """The file name of a recording of only sound: {res} becomes "audio", and {fps} goes away with the text that
    belongs to it (rec_{res}_{fps}fps_{timestamp} -> rec_audio_{timestamp})."""
    return re.sub(r"[ _-]?\{fps\}(fps)?", "", template).replace("{res}", "audio")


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

AUD_MICS = "Mix of selected microphones"                          # these two follow what is ticked on the Audio tab
AUD_MICS_SYS = "Mix of selected microphones + system sounds"
AUDIO_CHOICES = ("None", "Mix of all sources", AUD_MICS, AUD_MICS_SYS, "Microphone 1", "Microphone 2", "Microphone 3",
                 "Microphone 4", "System sound")
AUDIO_KEYMAP = {"None": None, "Mix of all sources": "mix", AUD_MICS: "mics", AUD_MICS_SYS: "mix", "Microphone 1": "mic", "Microphone 2": "x0",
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
    cmd += ["-map", "0:v", "-map", "1:a", "-map_metadata", "0", "-c", "copy", tmp]   # every track, also of several cameras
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
# The tray icon lives in its own small process (GTK + AppIndicator), because GTK and Qt do not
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


# ---------------------------------------------------------------- sound test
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


def audio_play(path):
    """Start playing a wav; returns the process (so it can be stopped) or None."""
    for cmd in (["paplay", path], ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", path]):
        if shutil.which(cmd[0]):
            try:
                return subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                return None
    return None


NO_PICTURE = "No camera or screen is in use (Video tab): only sound is recorded, so there is no picture to show."

messagebox = None        # question and message boxes: the window puts its own here (Messages in qt/host.py)


class Recorder:
    """Everything that records. It has no window of its own: qt/host.py runs these methods and gives them the settings
    (self.v), the cameras and microphones, the buttons and labels they change, and timers (self.after)."""

    # ------------------------------------------------------------ helpers

    def main_cam(self):
        """Number of the camera that gives the main picture: Camera 1 (0), or the first additional camera in use
        when Camera 1 is off. None: no camera and no screen, only sound is recorded."""
        if self.v["cam1_on"].get():
            return 0
        for i, row in enumerate(self.xcam):
            pth = self.cam_map.get(row["dev"].get(), row["dev"].get())
            if row["on"].get() and pth and not str(pth).startswith("screen:"):
                return i + 1
        return None

    def main_mode(self):
        """(resolution, fps) the main camera is set to, as texts. An additional camera on Auto uses its biggest mode."""
        m = self.main_cam()
        if not m:
            return self.v["res"].get(), self.v["fps"].get()
        row = self.xcam[m - 1]
        modes = self._modes_for(self._path_of(m))
        res, fps = row["res"].get(), row["fps"].get()
        if res not in modes:
            res = max(modes, key=lambda x: int(x.split("x")[0]) * int(x.split("x")[1]))
        try:
            fps = int(fps)
        except (TypeError, ValueError):
            fps = min(modes[res], key=lambda f: abs(f - 30))
        return res, str(fps)

    def any_sound(self):
        """Is at least one microphone, or the system sound, recorded?"""
        return bool(self.v["audio"].get() or self.v["monitor"].get() or any(r["on"].get() for r in self.xmic))

    def src_kind(self):
        """'camera', 'x11' (ffmpeg x11grab) or 'wayland' (PipeWire portal) for the main source."""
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
        return (*self.screen_pixels(), 0, 0)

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
        if self._solo is not None and self._solo != self.main_cam():
            return preview_size(self._solo_size, self._box())
        if self.v["layout"].get() == LAYOUT_BG and self._solo is None:
            return preview_size("%dx%d" % self._bg_size(), self._box())
        if self.src_kind() == "camera":
            return preview_size(self.main_mode()[0], self._box())
        return preview_size("%dx%d" % self.screen_out(), self._box())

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

    def _box_settled(self):
        self._box_after = None
        r = self.frame_reader
        if self.preview_proc and not self.proc and not self.test_proc and r:
            pw, ph = self._preview_dims()
            if abs(pw - r.w) > 0.05 * r.w or abs(ph - r.h) > 0.05 * r.h:
                self._restart_preview()

    def extra_cams(self):
        """Device paths of the cameras in use besides the main one (no duplicates, no screens)."""
        if self._solo is not None:
            return []
        seen = {self.cam_path()}
        out = []
        for i, row in enumerate(self.xcam):
            if not row["on"].get() or i + 1 == self.main_cam():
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
            if not row["on"].get() or i + 1 == self.main_cam():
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
            except ValueError:
                gain = 1.0
            label = row["src"].get()
            out.append((self.mic_map.get(label, label), gain))
        return out

    def audio_plan(self, v, ids, n, separate, tracks, test, any_audio, akeys):
        """Which sound goes where: a list of source keys ('mix', 'mics', 'mic', 'sys', 'x0'..) for every
        output file ([[...]] for one file). A joined picture always gets the mix; with separate files
        every file gets what its camera's Audio choice says, and with video tracks every camera
        whose choice is not None adds a sound track."""
        self._plan_cams = []
        if not any_audio:
            return [[] for _ in range(n if separate else 1)]

        def choice(k):
            key = AUDIO_KEYMAP.get(self.v[AUD_KEYS[min(ids[k], 3)]].get())
            if key == "mics":                      # every microphone, without the system sound
                mics = [a for a in akeys if a != "sys"]
                if "sys" in akeys:
                    return "mics" if len(mics) > 1 else mics[0] if mics else None
                key = "mix"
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
        what = {"mix": "mix of all sources", "mics": "mix of the microphones", "mic": "microphone 1", "sys": "system sound",
                "x0": "microphone 2", "x1": "microphone 3", "x2": "microphone 4"}
        return f"Camera {cam + 1} sound ({what.get(key, key)})"

    @staticmethod
    def _mic_delay_s(v):
        try:
            return max(0, min(5000, int(v["mic_delay"]))) / 1000.0
        except (TypeError, ValueError):
            return 0.0

    def extra_mic_delays(self):
        """Seconds each enabled additional microphone is held back (same order as extra_mics)."""
        out = []
        for row in self.xmic:
            if not row["on"].get():
                continue
            try:
                out.append(max(0, min(5000, int(row["delay"].get()))) / 1000.0)
            except ValueError:
                out.append(0.0)
        return out

    def _modes_for(self, path):
        if path == self._path_of(0) and self._kind_of(0) == "camera":
            return self.modes
        if path not in self._modes_cache:
            self._modes_cache[path] = detect_modes(path) or dict(DEFAULT_MODES)
        return self._modes_cache[path]

    def _vdelay(self, idx):
        """Seconds the video source idx (0 = main) is held back."""
        try:
            return max(0, min(5000, int(self.v[VDELAY_KEYS[min(idx, 3)]].get()))) / 1000.0
        except ValueError:
            return 0.0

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

    def _corner_of(self, idx):
        try:
            return round(max(ROUND_MIN, min(ROUND_MAX, float(self.v[ROUND_KEYS[min(idx, 3)]].get()))), 2)
        except ValueError:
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
        except ValueError:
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

    # ---- effects: storage, chains, tests
    def _vfx_dict(self):
        try:
            d = json.loads(self.v["vfx"].get() or "{}")
            return d if isinstance(d, dict) else {}
        except ValueError:
            return {}

    WHOLE_LABEL = "Whole video (the complete layout)"

    def _cam_size(self, i):
        try:
            if i == 0:
                wh = self.screen_out() if self.src_kind() != "camera" else res_wh(self.v["res"].get())
            elif i == self.main_cam():
                wh = res_wh(self.main_mode()[0])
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
        except ValueError:
            return ""
        if not stack:
            return ""
        w, h = self._cam_size(i)
        try:
            fps = int(float(self.main_mode()[1]))
        except ValueError:
            fps = 30
        return fx_chain(VFX, stack, {"w": w, "h": h, "fps": fps})

    def _whole_fx(self, w, h, fps=None):
        """Filters of the effects that act on the finished picture (the complete layout)."""
        try:
            if self.v["fx_bypass"].get():
                return ""
            stack = self._vfx_dict().get("all")
            fps = fps or int(float(self.main_mode()[1]))
        except ValueError:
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
        except ValueError:
            return ""

    def _master_fx(self):
        try:
            if self.v["afx_bypass"].get():
                return ""
            return fx_chain(AFX, json.loads(self.v["afx_master"].get() or "[]"))
        except ValueError:
            return ""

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

    def _name_tokens(self):
        """{preset}, {cam1}..{cam4} and {mic1}..{mic4} for the file name; a camera or microphone
        that is not in use gives an empty text."""
        t = {"preset": clean_part(self.preset)}
        cams = {1: self.v["device"].get() if self.v["cam1_on"].get() else ""}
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
        template = self.v["template"].get()
        if self.main_cam() is None:
            template = audio_only_template(template)
        res, fps = self.main_mode()
        return render_name(template, self._res_label(), fps, extra=self._name_tokens())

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

    # ------------------------------------------- cameras and microphones

    def cam_path(self):
        """The device (or screen) of the main picture; "" when only sound is recorded."""
        m = self.main_cam()
        return "" if m is None else self._path_of(m)

    def mic_source(self):
        label = self.v["asource"].get()
        return self.mic_map.get(label, label)

    # ------------------------------------------------------------------ zoom
    # Every camera has its own zoom, pan, flip, focus and image settings. The variables in self.v
    # hold those of the camera chosen under "Controls for" (self.ctl); the others are kept in
    # self.cams. The functions below read any camera's settings, whichever is selected.
    def _path_of(self, i):
        label = self.v["device"].get() if i == 0 else self.xcam[i - 1]["dev"].get()
        return self.cam_map.get(label, label)

    def _kind_of(self, i):
        p = str(self._path_of(i)) if i == 0 else ""
        return "wayland" if p.startswith("screen:wayland") else "x11" if p.startswith("screen:x11:") else "camera"

    def _cfg(self, i):
        """Control settings of camera i (a dict)."""
        if i != self.ctl:
            return self.cams[i]["cfg"]
        out = {}
        for k in PER_CAM_KEYS:
            try:
                out[k] = self.v[k].get()
            except ValueError:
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

    def _hw_mode(self):
        return self._cam_hw(self.ctl)

    HW_FLIP_CTRL = HW_FLIP_CTRL_ALL

    def _flip_on(self, key):
        try:
            return bool(self.v[key].get())
        except ValueError:
            return False

    def _flip_filter(self):
        return self._cam_flip(self.ctl)

    def _view_filter(self):
        return self._cam_view(self.ctl)

    # ---- choosing the camera whose controls are shown
    def _ctl_ids(self):
        """The numbers of the cameras in use, the main one first."""
        m = self.main_cam()
        return [] if m is None else [m] + [r + 1 for r in self.extra_cam_indices()]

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
        except ValueError:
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

    _focus_busy = False

    def _af_on(self):
        try:
            return bool(self.v["autofocus"].get())
        except ValueError:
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
            except ValueError:
                pass
        if ctrls:
            self._send_hw(ctrls)

    def _on_autofocus(self):
        self._apply_focus()
        self._refresh_zoom_state()

    def _on_flip(self):
        self._apply_flip()
        if self._flip_filter() or self.preview_proc:
            self._schedule_preview_restart()
        self._refresh_zoom_state()

    HW_PAN_VAR = {"pan_x": "hw_pan", "pan_y": "hw_tilt"}
    HW_PAN_CTRL = {"pan_x": "pan_absolute", "pan_y": "tilt_absolute"}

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
            except ValueError:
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
            except ValueError:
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
            except ValueError:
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
        except (IndexError, KeyError):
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
        can_pick = shared and not (recording or testing or self._feed_job)
        self.btn_reselect.state(["!disabled"] if can_pick else ["disabled"])
        if self._kind_of(self.ctl) != "camera":
            self._screen_controls_off(recording or testing)
        self._refresh_state()  # runs at the same moments (start/stop/test), so the audio
                               # controls lock and unlock together with the zoom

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
        except ValueError:
            return
        ctrls = [("zoom_absolute", val)]
        if val > self.hw_zoom[0]:  # pan and tilt do nothing at the widest view
            for k, rng in self.hw_pan.items():
                if rng:
                    try:
                        ctrls.append((self.HW_PAN_CTRL[k], int(self.v[self.HW_PAN_VAR[k]].get())))
                    except ValueError:
                        pass
        self._send_hw(ctrls)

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
            return [(self._solo, self._path_of(self._solo))] if self._kind_of(self._solo) == "camera" else []
        m = self.main_cam()
        if m is None:
            return []
        out = [(m, self.cam_path())] if self.src_kind() == "camera" else []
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
        except ValueError:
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
                feed["w"], feed["h"] = self.screen_pixels()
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
        if self.main_cam() is None:
            self._set_result("info", NO_PICTURE)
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
        if self.main_cam() is None:
            self._set_result("info", NO_PICTURE)
            return
        vaapi = self.v["vaapi_device"].get()
        if self._values()["engine"] == "vaapi" and not os.path.exists(vaapi):
            self._set_result("error", f"✖ {vaapi} does not exist. Check `ls /dev/dri` or "
                                      "turn off hardware acceleration.")
            return
        self._stop_preview()
        self._test_idx = self.ctl if self.ctl in self._ctl_ids() else self.main_cam()  # the camera in "Controls for"
        if self._test_idx != self.main_cam():  # an additional camera is always a v4l2 device: no screen feed needed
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
            if idx != self.main_cam():
                cmd = self._build_test_cam(idx)
                info = {"res": self._solo_size, "fps": self._solo_rate, "audio": False,
                        "mic": False, "mon": False}
            else:
                cmd = self.build_command(None, preview=True, test=True)
                try:
                    want = int(self.main_mode()[1])
                except ValueError:
                    want = 30
                info = {"res": self._res_label(), "fps": want, "mic": bool(self.v["audio"].get() or self.extra_mics()),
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
            except ValueError:  # a spinbox left empty or non-numeric
                v[k] = DEFAULTS[k]
        if self._solo is not None:  # one camera on its own: no joining, no background, no stream
            v["layout"] = LAYOUT_SIDE
            v["stream_on"] = v["hls_on"] = v["dash_on"] = v["whip_on"] = v["vcam_on"] = False
        v["res"], v["fps"] = self.main_mode()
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
        main = self.main_cam() or 0
        crop = self._cam_crop(main) if wh else ""
        # Crop the centre and scale back up to the chosen size on the CPU. (scale_vaapi would
        # do it on the GPU, but it needs video-processing support many drivers don't have.)
        flip = self._cam_flip(main)
        scale_only = ""
        src_wh = tuple(self._feed_size) if kind == "wayland" else tuple(self.screen_geom()[:2])
        if kind != "camera" and not crop and wh and tuple(wh) != src_wh:
            scale_only = f"scale={wh[0]}:{wh[1]}:flags=bilinear"  # a smaller (or even-sized) picture
        cfr = f"fps={v['fps']}" if (kind == "wayland" and not self._keepalive) else ""
        return ",".join(p for p in (cfr, flip, f"{crop},scale={wh[0]}:{wh[1]}:flags=bilinear" if crop else scale_only,
                                    self._cam_fx(main)) if p)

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
        if self.main_cam() is None:
            return AUDIO_FILES.get(self.v["acodec"].get(), "m4a")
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
        except ValueError:
            mg = 4
        try:
            gp = max(0, min(10, int(self.v["bg_gap"].get())))
        except ValueError:
            gp = 1
        return (self.v["bg_arr"].get(), mg, gp, idx)

    def _bg_size(self):
        """(w, h) of the recorded picture in the background layout."""
        try:
            w, h = (int(x) for x in self.v["bg_size"].get().split("x"))
            return w, h
        except ValueError:
            return 1920, 1080

    def _res_label(self):
        """The resolution the video is recorded at (for the file name)."""
        if self.v["layout"].get() == LAYOUT_BG and self._solo is None:
            return "%dx%d" % self._bg_size()
        if self.src_kind() != "camera":
            return "%dx%d" % self.screen_out()
        return self.main_mode()[0]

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

    def _sound_sources(self, v):
        """The sound inputs: [(pulse source, volume)], the seconds each one is held back, and the key of each one
        ('mic', 'sys', 'x0'...), all in the same order."""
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
        return asrc, adel, akeys

    def _sound_graph(self, v, asrc, akeys, base, plan, test=False):
        """Filter chains from the sound inputs (the first one is input number `base`) to what `plan` asks for (see
        audio_plan): volumes, effects, ducking and mix. Returns (chains, {key: labels, one for every use})."""
        fc = []
        mix_needed = any("mix" in outs for outs in plan)
        mics_needed = any("mics" in outs for outs in plan)      # a second mix, without the system sound
        direct = {}
        for outs in plan:
            for key in outs:
                if key not in ("mix", "mics"):
                    direct[key] = direct.get(key, 0) + 1
        pools = {}
        mic_fx, master_fx = self._mic_fx(), self._master_fx()
        duck = (bool(v["duck_on"]) and "mic" in akeys and "sys" in akeys
                and (mix_needed or direct.get("sys", 0) > 0))
        if duck:
            jm, js = akeys.index("mic"), akeys.index("sys")
        for j, (_src, g) in enumerate(asrc):
            users = (1 if mix_needed else 0) + (1 if mics_needed and akeys[j] != "sys" else 0) + direct.get(akeys[j], 0)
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
        for name, out, needed in (("mix", "aout", mix_needed), ("mics", "amics", mics_needed)):
            if not needed:
                continue
            m = sum(outs.count(name) for outs in plan)
            ins = [pools[j].pop(0) for j in range(len(asrc)) if name == "mix" or akeys[j] != "sys"]
            if len(ins) == 1:
                mixed = f"[{ins[0]}]anull"
            else:
                mixed = ("".join(f"[{nm}]" for nm in ins) +
                         f"amix=inputs={len(ins)}:duration=longest:normalize=0,"
                         f"alimiter=limit=0.95:level=disabled")
            if master_fx:
                mixed += "," + master_fx
            mixed += tail
            if m == 1:
                fc.append(mixed + f"[{out}]")
                labels[name] = [out]
            else:
                fc.append(mixed + f",asplit={m}" + "".join(f"[{out}_{t}]" for t in range(m)))
                labels[name] = [f"{out}_{t}" for t in range(m)]
        for key in direct:
            j = akeys.index(key)
            labels[key] = [pools[j].pop(0) for _ in range(direct[key])]
            if master_fx:
                for t, lb in enumerate(labels[key]):
                    fc.append(f"[{lb}]{master_fx}[{lb}_m]")
                    labels[key][t] = f"{lb}_m"
        return fc, labels

    def _build_audio_only(self, v, out_path):
        """Recording command without a picture: the mix of the microphones (and the system sound) in a sound file."""
        asrc, adel, akeys = self._sound_sources(v)
        cmd = ["ffmpeg", "-hide_banner", "-nostdin"]
        for (src, _g), d in zip(asrc, adel):
            cmd += (["-thread_queue_size", "1024"] + (["-itsoffset", f"{d:.3f}"] if d > 0 else [])
                    + ["-f", "pulse", "-i", src])
        fc, labels = self._sound_graph(v, asrc, akeys, 0, [["mix"]])
        enc = audio_encoder_args({"acodec": self.v["acodec"].get(), "abitrate": v["abitrate"]})
        return cmd + ["-filter_complex", ";".join(fc), "-map", f"[{labels['mix'][0]}]"] + enc + [out_path]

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
        asrc, adel, akeys = self._sound_sources(v)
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
            chains, labels = self._sound_graph(v, asrc, akeys, base, plan, test)
            fc += chains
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

        def first_input(key):                      # the sound input whose start counts for the sync
            if key == "mics":
                return base + next(j for j, a in enumerate(akeys) if a != "sys")
            return base + (0 if key == "mix" else akeys.index(key))

        if tracks:  # one file, one video track per camera, and sound tracks
            o = []
            for k in range(n):
                o += ["-map", f"[{encoded[k]}]", f"-metadata:s:v:{k}", f"title=Camera {ids[k] + 1}"]
            outs = plan[0]
            o += sound(outs)
            if outs and not test:
                self._sync_plan.append((out_path, 0, first_input(outs[0])))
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
                if plan[k]:
                    self._sync_plan.append((target, k, first_input(plan[k][0])))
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
        self._sync_plan = []
        if self.main_cam() is None:
            return self._build_audio_only(v, out_path)
        if (self.extra_cams() or self.extra_mics() or v["layout"] == LAYOUT_BG
                or self._deco_on(self.main_cam() or 0) or (not test and (
                    self._stream_target(v) or v["hls_on"] or v["dash_on"] or v["whip_on"]
                    or v["vcam_on"]))):
            return self._build_multi(v, out_path, preview, test)
        kind = self.src_kind()
        main = self.main_cam()
        cmd = ["ffmpeg", "-hide_banner"] + ([] if kind == "wayland" else ["-nostdin"])
        if v["hw"]:
            cmd += ["-vaapi_device", v["vaapi_device"]]
        # manual audio/video offset: positive delays the audio, negative delays the video
        delay = max(-5000, min(5000, int(v["audio_delay"]))) / 1000.0
        v_hold = max(0.0, -delay) + self._vdelay(main)  # the audio delay (negative) + the Delay box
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
        zoom_vf = ",".join(p for p in (self._primary_vf(v, kind), self._whole_fx(*self._cam_size(main))) if p)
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
            if any_audio:
                self._sync_plan = [(out_path, 0, 1)]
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
            mode_res, mode_fps = pick_preview_mode(self._modes_for(self.cam_path()), v["res"], fps, cells[0][0])
            if self._cam_hw(ids[0]):  # the camera's zoom depends on the mode: use the recorded one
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
        main = self.main_cam() or 0
        if cams and self.ctl in self._ctl_ids() and self.ctl != main:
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
            fps = int(self.main_mode()[1])
        except ValueError:
            fps = 30
        res = self.main_mode()[0]
        mode_res, mode_fps = pick_preview_mode(self._modes_for(self.cam_path()), res, fps, self._preview_dims()[0])
        if self._cam_hw(main):
            # The camera's own zoom is not the same amount in every camera mode (many cameras
            # limit or change it at higher resolutions). So with camera zoom the preview opens
            # the exact mode that will be recorded, and shows the zoom you will really get.
            mode_res, mode_fps = res, fps
        pw, ph = preview_size(res, self._box())
        pz = self._view_final(main)
        vf = f"fps={PREVIEW_FPS}," + (pz + "," if pz else "") + f"scale={pw}:{ph}"
        head = ["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "warning",
                "-fflags", "nobuffer", "-f", "v4l2", "-input_format", "mjpeg",
                "-video_size", mode_res, "-framerate", str(mode_fps),
                "-i", self.cam_path()]
        if self._deco_on(main):
            return head + self._pv_one(main, vf, pw, ph, res_wh(res)[0])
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
        self._extras_changed()  # (this also switches to mkv for separate video tracks)
        sound_only = self.main_cam() is None
        if sound_only and not self.any_sound():
            messagebox.showwarning("Nothing to record",
                                   "No input is selected. To start a recording, select at least one of these:\n\n"
                                   "• one video and one audio input\n• one video input (Video tab)\n"
                                   "• one audio input (Audio tab)")
            return
        if not sound_only and self._values()["engine"] == "vaapi" and not os.path.exists(self.v["vaapi_device"].get()):
            messagebox.showerror("VAAPI device missing",
                                 f"{self.v['vaapi_device'].get()} does not exist.\n"
                                 "Check `ls /dev/dri` or turn off hardware acceleration.")
            return

        if not sound_only and self.v["stream_on"].get() and not self._stream_target(self._values()):
            messagebox.showerror("Live streaming",
                                 "Streaming is on, but the server address is missing or does not "
                                 "start with rtmp://, rtmps://, srt:// or rtsp://.")
            return
        name = self._file_name()
        self.out_path = unique_path(os.path.join(
            folder, f"{name}.{self._container()}"))
        self.post_final = None
        self.rec_sound_only = sound_only
        if self.v["capture"].get() == CAPTURE_MODES[2] and not sound_only:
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
        except ValueError:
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
        want_preview = bool(self.v["rec_preview"].get()) and not self.rec_sound_only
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
        if self.rec_sound_only:
            self._log("No camera or screen is in use: only the sound is recorded.")
            if any(self.v[k].get() for k in ("stream_on", "hls_on", "dash_on", "whip_on", "vcam_on")):
                self._log("Note: the live outputs need a picture, so they are not used in this recording.")
        else:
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
            except ValueError:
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
                       + ("" if self.rec_sound_only else f"{m_f.group(1) if m_f else '?'} fps  ") +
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
        if self.rec_sound_only or not (v["two_pass"] and v["rc"] != RATE_MODES[0] and v["engine"] == "sw"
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
        if self.rec_sound_only or not (self.any_sound() and self.v["auto_sync"].get()):
            return
        jobs = []
        for path, vid, aud in self._sync_plan:     # one file, or one for every camera that has sound
            who = f" ({os.path.basename(path)})" if len(self._sync_plan) > 1 else ""
            v0, a0 = self._starts.get(vid), self._starts.get(aud)
            if v0 is None or a0 is None:
                self._log(f"Sync check{who}: ffmpeg did not report the start time of the inputs.")
                continue
            delta = a0 - v0
            if abs(delta) > 10:
                self._log(f"Sync check{who} skipped: the camera and audio clocks cannot be compared here.")
                continue
            self._log(f"Sync check{who}: the audio started {delta * 1000:+.0f} ms after the video.")
            if abs(delta) >= 0.02 and os.path.exists(path):
                jobs.append((path, delta))
        if not jobs:
            return
        self.fixing = {"done": False, "path": jobs[0][0], "delta": jobs[0][1], "jobs": jobs}
        self.btn_start.config(state="disabled")
        self._set_open_enabled(False)
        self.lbl_status.config(text="Fixing audio/video sync…")
        threading.Thread(target=self._fix_worker, args=(self.fixing,), daemon=True).start()

    def _fix_worker(self, job):
        done = [fix_sync(path, delta) for path, delta in job["jobs"]]
        job.update(ok=all(ok for ok, _msg in done), msg="\n".join(msg for _ok, msg in done), done=True)


if __name__ == "__main__":
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "qt"))
    import ffrec_qt
    sys.exit(ffrec_qt.main())
