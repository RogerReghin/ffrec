#!/usr/bin/env python3
"""ffrec: record cameras, the screen and sound with ffmpeg. This file is the recording part: the presets, the
devices, the ffmpeg commands, and in the class Recorder everything that happens while recording. The window is in qt/;
qt/host.py joins the two. Started as a program, this file opens the window.

Requirements (Ubuntu / Zorin), when it is not the AppImage: see README.md.
"""

APP_VERSION = "v1.67.0"

import atexit
import functools
import array
import base64
import collections
import copy
import glob
import io
import json
import math
import operator
import os
import re
import shlex
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import queue
import time
import urllib.parse
import warnings
from datetime import datetime
from fractions import Fraction

try:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")          # Python 3.12 says that it will be removed
        import audioop
except ImportError:                              # Python 3.13 and newer
    audioop = None

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:                        # qt/ and the tests load this file from other folders
    sys.path.append(_HERE)
from systems import (  # noqa: E402,F401         (the tests replace some of these with made-up devices)
    DEFAULT_MIC, audio_play, audio_stream, big_temp_dir, CAM_FORMAT, config_dir, current_modes, DEFAULT_CAMERA, default_monitor, default_videos_dir,
    desktop_modes, detect_caps, detect_modes, feeder_cmd, feeder_started, find_font, find_fonts, fullscreen_freezes, gpu_present, grab_zoom_frame, HIDDEN_CAMS, host_env,
    HW_APIS, HW_FLIP_CTRL_ALL, HW_PAN_CTRL_ALL, HW_TESTED, INSTALL_FFMPEG, kernel_modes, KNOWN_ERRORS, LACKS, Link, links_for, list_ctrls, list_loopbacks, list_microphones, list_screens, list_speakers,
    _list_v4l2_cameras, MENU_ENTRY, mic_stream, native, notify, open_path, probe_stream, PROGRAM, read_camera_control, real_size, SCREEN_APART, CAMERAS_UNEVEN, ScreenPortal, session_type,
    set_camera_control, show_in_folder, source_info, source_start, started, start_tray, STDIN, stop_ffmpeg, system_language, TEXT, TRAY_CODE, user_temp_dir)
from languages import tr  # noqa: E402       (only for what does not go through the window)

CONFIG_FILE = config_dir() + ".json"   # the single settings file of v31 and older
PRESETS_FILE = os.path.join(config_dir(), "presets.json")
DEFAULT_PRESET = "Default"


OLD_PROFILES_FILE = os.path.join(config_dir(), "profiles.json")  # v32 - v34 called them profiles


def _read_presets(path, key):
    try:
        with open(path, encoding="utf-8") as f:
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
            with open(CONFIG_FILE, encoding="utf-8") as f:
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
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(store, f, indent=2)
    os.replace(tmp, PRESETS_FILE)


def clock(seconds):
    """A time as it is shown: 0:37, 12:05 or 1:02:03. A part of a second counts as a whole one."""
    s = max(0, math.ceil(seconds - 0.001))
    return (f"{s // 3600}:{s // 60 % 60:02d}" if s >= 3600 else str(s // 60)) + f":{s % 60:02d}"


ENDED = ((660, 0.0, 0.25), (880, 0.16, 0.5))      # two soft notes, for a recording that has ended: (Hz, start and length in seconds)
ENDS_SOON = ((880, 0.0, 0.15),)                  # a little beep


def play_notes(device, notes):
    """Play one of the short sounds above. False: it could not be played."""
    rate, lasts, data = 48000, max(at + long for _hz, at, long in notes), array.array("h")
    for i in range(int(rate * lasts)):
        t = i / rate
        x = sum(math.sin(2 * math.pi * hz * (t - at)) * min(1, (t - at) / 0.005) * math.exp(-(t - at) * 9) for hz, at, long in notes if at <= t < at + long)
        data.extend([int(7000 * x)] * 2)
    if sys.byteorder == "big":
        data.byteswap()
    p = audio_stream(device, rate)
    if p is None:
        return False
    try:
        p.stdin.write(data.tobytes())
        time.sleep(lasts + 0.25)                 # (until it has been heard)
        return p.poll() is None
    except (OSError, ValueError):
        return False
    finally:
        p.kill()
        p.wait()
        try:
            p.stdin.close()
        except OSError:
            pass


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

DEFAULTS = {
    "cam1_on": True,           # Camera 1 (or the screen chosen there) is used; off: the additional cameras, or only sound
    "folded": None,     # the groups of the tabs that are closed in this preset (names in the .ui files); None: nobody closed or opened one yet
    "device": DEFAULT_CAMERA,
    "res": "3840x2160",
    "fps": "30",
    "hw": True,
    "lowpower": True,
    "vaapi_device": "/dev/dri/renderD128",
    "quality": 22,
    "codec": "H.264",          # H.264, H.265 (HEVC), AV1 or VP9
    "hwapi": HW_APIS[0],       # the hardware encoder family used when hw is on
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
    "afx_mic": "{}",           # JSON: sound effects per microphone {"0": [...], "1": [...]}; a list is for all of them (before v1.65.14)
    "afx_master": "[]",        # JSON: sound effects of everything that is recorded
    "fx_bypass": False,        # compare: switch all picture effects off for a moment
    "duck_on": False,          # lower the system sound while a microphone is speaking
    "duck_amt": 5,
    "audio": True,
    "abitrate": "192k",
    "asource": "default",
    "folder": "",
    "template": "rec_{res}_{fps}fps_{timestamp}",
    "container": "mp4",
    "stop_delay": 5,
    "rec_limit_on": False,     # stop by itself after rec_limit seconds, counted from when every source has started; stop_delay is added
    "rec_limit": 60,
    "rec_sound": False,        # a short sound when a recording has ended
    "keep1": False, "keep2": False, "keep3": False, "keep4": False,  # a network camera: after a pause it goes on from where it stopped, not live
    "rec_preview": True,       # (not used while tray_hide hides the windows)
    "preview_cam": 0,          # what the Preview tab shows: 0 the whole video, 1 to 4 that camera alone, 5 the background
    "listen": False,           # play the own sound of video files and network cameras, and the microphones with mic_hear, with the preview
    "listen_rec": False,       # ...and during a recording
    "listen_vol": 100,         # percent, only of what is played
    "listen_dev": "default",   # the device that plays it
    "stream_on": False,        # also stream live while recording
    "stream_url": "",          # rtmp://, rtmps://, srt:// or rtsp:// address
    "stream_key": "",          # stream key, added to the end of the address
    "stream_kbps": 4500,
    "stream_res": "Same as recording",
    "zoom_mode": ZOOM_CAMERA,   # falls back to digital when the camera has no zoom control
    "zoom_digital": 1.0,
    "zoom_hw": -1,
    "tray_hide": False,  # hide all windows in the system tray (or minimize them) before a recording starts; then it has no preview
    "area": "",         # only this part of the screen (or shared window): "x,y,w,h" in its pixels
    "area_res": "",     # the resolution that was chosen before there was an area
    "portal_token": "",  # lets the Wayland screen-sharing permission be remembered
    "image": "{}",      # JSON: image controls the user changed (brightness, ...) -> value
    "autofocus": True,  # camera auto-focus on/off
    "focus": -1,        # manual focus (raw camera units), used when auto-focus is off
    "flip_h": False,    # mirror left/right
    "flip_v": False,    # flip upside down
    "hw_pan": 0,        # camera pan_absolute (raw camera units)
    "hw_tilt": 0,       # camera tilt_absolute (raw camera units)
    "pan_x": 0.0,       # digital zoom pan: -1 = left edge, 0 = center, 1 = right edge
    "pan_y": 0.0,       # -1 = top, 0 = center, 1 = bottom
    "monitor": False,   # also record the system sound (follows the Sound box of the cameras in use)
    "audio_sys": False, # the same for recordings of only sound, which have no camera with a Sound box
    "mic_gain": 100,    # percent
    "mon_gain": 100,    # percent
    "mic_delay": 0,     # ms: delay of microphone 1
    "mic_hear": False,  # "Allow preview": "listen" plays microphone 1 too. (Near speakers it hears itself: it echoes or howls.)
    "mon_delay": 0,     # ms: delay of the system sound
    "audio_delay": 0,   # ms: positive delays the audio, negative delays the video
    "sound_tracks": False,  # after the mix, also a track for each of its sounds
    "auto_sync": True,  # put all sources on one clock (one camera: fix the sound after recording)
    "layout": "Picture-in-picture",  # how several cameras share the picture
    "save_sources": "No",      # see SAVE_SOURCES
    "save_bg": True,           # the background is one of these sources
    "look": 3,          # how the shapes and boxes are saved; presets up to v1.65.10 do not have it, up to v1.66.0 it is 2, see new_look
    "box_s1": "Transparent 60%", "box_s2": "Transparent 60%", "box_s3": "Transparent 60%", "box_s4": "Transparent 60%",
    "box_c1": "#ffffff", "box_c2": "#ffffff", "box_c3": "#ffffff", "box_c4": "#ffffff",
    "pos1": "full", "pos2": "br", "pos3": "bl", "pos4": "tr",   # picture-in-picture places
    "shape1": "None", "shape2": "None", "shape3": "None", "shape4": "None",    # None: the whole picture, without a box
    "frame1": "", "frame2": "", "frame3": "", "frame4": "",     # the files of the picture frames
    "round1": 18.0, "round2": 18.0, "round3": 18.0, "round4": 18.0,  # rounded rectangle: corner radius, % of the short side
    "bsize1": "Auto", "bsize2": "Auto", "bsize3": "Auto", "bsize4": "Auto",  # border thickness, px
    "mx1": 0, "mx2": 0, "mx3": 0, "mx4": 0,  # inset moved inside its place, % of its room there
    "my1": 0, "my2": 0, "my3": 0, "my4": 0,
    "free_move": False,  # mx and my can move an inset out of its place: 100 is the edge of the video
    "aud1": "Mix of selected microphones", "aud2": "None", "aud3": "None", "aud4": "None",  # sound per camera
    "vdelay1": 0, "vdelay2": 0, "vdelay3": 0, "vdelay4": 0,  # ms a video source is held back
    "sdelay1": 0, "sdelay2": 0, "sdelay3": 0, "sdelay4": 0,  # ms its own sound is moved against its picture (-: earlier)
    "pip_grid": "3x3",  # the places grid: 2x2, 3x3, 4x4 or 5x5
    "bg_image": "",     # background layout: the picture behind the cameras ('' = black)
    "bg_arr": "Camera 1 big, others on the right (1x3)",
    "bg_size": "1920x1080",  # background layout: the size of the recorded video
    "bg_margin": 4,     # % of the width: space between the table and the edge of the picture
    "bg_gap": 1,        # % of the width: space between the cells of the table
    "bg_on": False,     # background audio: a file that is mixed with the other sounds, like one more microphone, in every layout
    "bg_src": "",       # its name in the list of other sources, or BG_CLIP
    "bg_gain": 100,     # percent
    "bg_delay": 0,      # ms
    "bg_start": 0.0,    # seconds: the part of the file that is played it begins at bg_start,
    "bg_early": 0.0,    # and stops so many seconds before the end of the file
    "bg_blend": False,  # mix the end of that part into its start, where it is played again
    "bg_hear": True,    # "Allow preview", as for the microphones
    "camcfg": "{}",     # JSON: zoom, pan, flip, focus, image settings of cameras 2-4
    "xcams": "[]",      # JSON: the additional cameras [{"on": bool, "dev": label}]
    "xmics": "[]",      # JSON: the additional microphones [{"on": bool, "src": label, "gain": %, "delay": ms, "hear": bool}]
}

LAYOUTS = LAYOUT_SIDE, LAYOUT_STACK, LAYOUT_GRID, LAYOUT_PIP, LAYOUT_BG = (
    "Side by side", "Stacked", "Grid", "Picture-in-picture", "Background image")
BEHIND = "bg"                                    # the picture or video behind the cameras, where others have the number of a camera
# what is recorded besides the joined picture: every camera and the background, each by itself
SAVE_SOURCES = SAVE_NO, SAVE_FILES, SAVE_TRACKS = "No", "In separate files", "In separate tracks (mkv)"
OLD_LAYOUTS = {"Separate files": SAVE_FILES, "Separate video tracks (mkv)": SAVE_TRACKS}   # layouts up to v1.65.11, see old_layout
# the tables of the background layout: camera 1 big, the others in three small cells; or four cells of one size
BG_ARRANGEMENTS = ("Camera 1 in the center (1x1)", "Camera 1 big, others on the right (1x3)",
                   "Camera 1 big, others on the left (1x3)", "Camera 1 big, others on top (3x1)",
                   "Camera 1 big, others at the bottom (3x1)", "All cameras in the same size (2x2)")
BG_SIZES = ("3840x2160", "3440x1440", "2560x1600", "2560x1440", "2560x1080", "2048x1536",
            "2048x1152", "1920x1200", "1920x1080", "1680x1050", "1600x1200", "1600x900",
            "1440x900", "1400x1050", "1366x768", "1360x768", "1280x1024", "1280x800",
            "1280x720", "1152x864", "1024x768", "1024x600", "960x540", "854x480", "800x600",
            "800x480", "720x576", "640x480")  # 4K down to VGA, every common screen size between
BG_SIZES = tuple(sorted(BG_SIZES, key=lambda z: -int(z.split("x")[0]) * int(z.split("x")[1])))
BG_AUDIO = ("No background audio", "Use movie clip's audio", "Use alternative audio file")       # the choices up to v1.66.0, see old_background
BG_CLIP = "Sound of the background video"        # as the background audio (bg_src)
# what the file dialog shows; everything else that ffmpeg can read is under "All files"
SOUND_FILES = ("aac ac3 aif aifc aiff alac amr ape au caf dff dsf dts eac3 flac gsm m4a m4b mka mlp mp1 mp2 mp3 mpc oga ogg oma opus qcp ra rf64 "
               "shn snd spx tak thd tta voc w64 wav weba wma wv 3gp asf avi f4v flv m2ts m4v mkv mov mp4 mpeg mpg mts ogv rm ts vob webm wmv").split()
AUDIO_ONLY = SOUND_FILES[:SOUND_FILES.index("3gp")]      # the others can have a picture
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
                               capture_output=True, **TEXT, timeout=10)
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
BOX_KEYS = ("box_c1", "box_c2", "box_c3", "box_c4")
STOP_EXTRA_MAX = 60   # most seconds added after Stop because the encoder is behind
STREAM_RES = ("Same as recording", "1080p", "720p", "480p")
STREAM_HEIGHT = {"1080p": 1080, "720p": 720, "480p": 480}
STREAM_SCHEMES = ("rtmp://", "rtmps://", "srt://", "rtsp://")

# ---------------------------------------------------------------- encoders and outputs
VIDEO_CODECS = ("H.264", "H.265 (HEVC)", "AV1", "VP9")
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
HW_ENCODERS = {"vaapi": VAAPI_ENCODERS, "nvenc": NVENC_ENCODERS,       # one for each of HW_APIS, by the name of its engine
               "amf": {"H.264": "h264_amf", "H.265 (HEVC)": "hevc_amf"}, "qsv": {"H.264": "h264_qsv", "H.265 (HEVC)": "hevc_qsv"},
               "mf": {"H.264": "h264_mf", "H.265 (HEVC)": "hevc_mf"}}
HW_ENGINES = {"VAAPI": "vaapi", "NVENC": "nvenc", "AMD (AMF)": "amf", "Intel (Quick Sync)": "qsv", "NVIDIA (NVENC)": "nvenc",
              "Windows (Media Foundation)": "mf"}
HW_AUTO = "Automatic"                            # as one of HW_APIS: the first of the others that works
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
        out = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-" + kind], capture_output=True, **TEXT,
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
                                 capture_output=True, **TEXT, timeout=10).stdout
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
    ok = gpu_present("NVENC")
    found = {c for c, n in NVENC_ENCODERS.items() if ok and have_encoder(n)}
    _CAPS["nvenc"] = found
    return found


_TESTS = {}                                      # engine -> (thread, {codec: does it work?}), see tested_codecs


def test_encoders():
    """Find out which hardware encoders really work, all at the same time in the background: that ffmpeg has them says nothing about the
    computer, and one that does not work can even crash ffmpeg."""
    def work(engine, found):
        for codec, name in list(HW_ENCODERS[engine].items())[:2]:                # (AV1: no computer to try it on)
            if not have_encoder(name) or not found.get("H.264", codec == "H.264"):         # a card without H.264 has no H.265 either
                continue
            cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=0.5"] + video_encoder_args(
                {}, codec=codec, engine=engine) + ["-f", "null", "-"]
            try:
                r = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, **TEXT, timeout=20)
                found[codec] = r.returncode == 0 and bool(re.search(r"frame=\s*1[0-9]\b", r.stderr))
            except (OSError, subprocess.TimeoutExpired):
                pass
    for engine in [HW_ENGINES[a] for a in HW_APIS if a != HW_AUTO]:
        if engine not in _TESTS:
            found = {}
            _TESTS[engine] = (threading.Thread(target=work, args=(engine, found), daemon=True), found)
            _TESTS[engine][0].start()


def tested_codecs(engine):
    """The codecs that this engine can really encode here. The first time it waits a moment for the answer."""
    test_encoders()
    thread, found = _TESTS[engine]
    thread.join()
    return {codec for codec, works in found.items() if works}


def hw_codecs(api, v):
    """The codecs that the graphics card can encode in this way (one of HW_APIS)."""
    if api == HW_AUTO:
        return set().union(*(hw_codecs(a, v) for a in HW_APIS if a != HW_AUTO))
    if HW_TESTED:
        return tested_codecs(HW_ENGINES[api])
    return nvenc_codecs() if api == "NVENC" else vaapi_codecs(v.get("vaapi_device", "/dev/dri/renderD128"))


def effective_engine(v):
    """'sw', or one of HW_ENGINES ('vaapi', 'nvenc'...): what really encodes (the chosen hardware falls back to software
    when it cannot do the chosen codec)."""
    if not v.get("hw"):
        return "sw"
    codec = v.get("codec", "H.264")
    api = v.get("hwapi")
    api = api if api in HW_APIS else HW_APIS[0]
    apis = [a for a in HW_APIS if a != HW_AUTO] if api == HW_AUTO else [api]
    return next((HW_ENGINES[a] for a in apis if codec in hw_codecs(a, v)), "sw")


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
    if eng in ("amf", "qsv", "mf"):
        slow = ENC_PRESETS.index(preset)         # 0 to 6
        rates = ["-b:v", f"{kb}k", "-maxrate", f"{kb if rc == RATE_MODES[2] else int(kb * 1.5)}k", "-bufsize", f"{2 * kb}k"]
        by_quality = rc == RATE_MODES[0] and mode != "tee"
        a += ["-c:v", HW_ENCODERS[eng][codec]]
        if eng == "amf":
            a += ["-quality", "speed" if slow < 3 else "balanced" if slow < 5 else "quality"]
            a += (["-rc", "cqp", "-qp_i", str(q), "-qp_p", str(q)] if by_quality
                  else ["-rc", "cbr" if rc == RATE_MODES[2] else "vbr_peak"] + rates)
        elif eng == "qsv":
            a += ["-preset", preset if slow > 1 else "veryfast"] + (["-q:v", str(q)] if by_quality else rates)
        else:                                    # its quality goes from 0 to 100, the best
            a += ["-hw_encoding", "1"] + (["-rate_control", "quality", "-quality", str(max(1, min(100, 100 - 2 * q)))] if by_quality
                                          else ["-rate_control", "cbr" if rc == RATE_MODES[2] else "pc_vbr"] + rates[:4])
        if live:
            a += ["-g", str(gop)]
        return a + ["-pix_fmt", "nv12"]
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


def silence_level(path, seconds=900):
    """Loudest sample (dB) in the first `seconds` of the sound of a file; None if there is no sound
    track or it cannot be read. About -91 dB or lower means silence."""
    try:
        q = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-nostats", "-t", str(seconds), "-i", path, "-map", "0:a:0",
                            "-af", "volumedetect", "-f", "null", "-"], capture_output=True,
                           **TEXT, timeout=300).stderr
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = re.search(r"max_volume:\s*(-?[\d.]+|-inf) dB", q)
    if not m:
        return None
    return -999.0 if m.group(1) == "-inf" else float(m.group(1))


def post_encode(job, raw, final, v, more=()):
    """Convert a raw recording into the final file with the chosen encoders; the raw file goes
    away when that worked. `more`: other pairs of raw and final file, done after it. `job` gets pct while running and
    ok/msg/done at the end (ok is about the first file)."""
    pairs = [(raw, final), *more]
    results = [_encode_raw(job, *pair, v, k, len(pairs)) for k, pair in enumerate(pairs)]
    job.update(ok=results[0][0], msg="\n".join(msg for _ok, msg in results), done=True)


def _encode_raw(job, raw, final, v, k, n):
    """File k of the n files of post_encode. Returns (ok, message)."""
    try:
        dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                                    "csv=p=0", raw], capture_output=True, **TEXT, timeout=60).stdout.strip() or 0)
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
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **TEXT)
        for line in p.stdout:
            if line.startswith("out_time_ms=") and dur > 0:
                try:
                    job["pct"] = min(99, int((k * 100 + min(100, int(line.split("=")[1]) / 10000 / dur)) / n))
                except ValueError:
                    pass
        err = p.stderr.read()
        p.wait()
    except OSError as e:
        return False, f"Encoding after recording failed: {e}"
    if p.returncode or not os.path.exists(final):
        return False, ("Encoding after recording failed (the raw file was kept: %s): %s" %
                       (raw, (err.strip().splitlines() or ["?"])[-1]))
    os.remove(raw)
    return True, f"Encoded after recording: {final}"


def two_pass_encode(path, v):
    """Re-encode a finished recording with two passes at the chosen bitrate (software encoders).
    Returns (ok, message, new path)."""
    base, ext = os.path.splitext(path)
    out = unique_path(f"{base}_2pass{ext}")
    cv = dict(v, rc=RATE_MODES[1], engine="sw", hw=False)
    enc = video_encoder_args(cv, "rec", engine="sw")
    logbase = base + ".2pass"
    try:
        r1 = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-i", path, "-map", "0:v"]
                            + enc + ["-pass", "1", "-passlogfile", logbase, "-f", "null", os.devnull],
                            capture_output=True, **TEXT, timeout=7200)
        if r1.returncode:
            return False, "two-pass, first pass failed: " + (r1.stderr.strip().splitlines() or [""])[-1], ""
        r2 = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-i", path, "-map", "0"]
                            + enc + ["-pass", "2", "-passlogfile", logbase, "-c:a", "copy", out],
                            capture_output=True, **TEXT, timeout=7200)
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
    """A file name inside a filter option. ffmpeg reads it twice: as part of the graph, then as an option."""
    return _escape(_slashes(path), "\\':", "\\'[],;")


def _slashes(path):
    """A file name with / between the folders, which ffmpeg understands on every system."""
    return str(path).replace(os.sep, "/")


def _fonts():
    if "fonts" not in _CAPS:
        _CAPS["fonts"] = find_fonts()
    return _CAPS["fonts"]


def font_names():
    """The fonts that can be chosen for the text effects."""
    return sorted(_fonts(), key=str.casefold)


def _font_file(name=""):
    """The file of a font; without a name, or when it is not installed, of the bold font of the system."""
    if name and name in _fonts():
        return _fonts()[name]
    if "font" in _CAPS:
        return _CAPS["font"]
    found = find_font()
    _CAPS["font"] = found
    return found


def _text_file(text):
    """drawtext reads its text from a file: nothing to escape."""
    import hashlib
    d = user_temp_dir("text")
    os.makedirs(d, exist_ok=True)
    f = os.path.join(d, hashlib.sha1(text.encode("utf-8")).hexdigest()[:16] + ".txt")
    if not os.path.exists(f):
        with open(f, "w", encoding="utf-8") as fh:
            fh.write(text)
    return f


def _hex(c, default="ffffff"):
    c = str(c or "")
    return c[1:7] if re.fullmatch(r"#[0-9a-fA-F]{6}", c) else default


TEXT_POS = {"Top left": ("20", "20"), "Top center": ("(w-text_w)/2", "20"),
            "Top right": ("w-text_w-20", "20"), "Center": ("(w-text_w)/2", "(h-text_h)/2"),
            "Bottom left": ("20", "h-text_h-20"), "Bottom center": ("(w-text_w)/2", "h-text_h-20"),
            "Bottom right": ("w-text_w-20", "h-text_h-20"),
            "Lower third": ("w*0.06", "h*0.78")}
CORNERS = {"Top left": ("20", "20"), "Top right": ("W-w-20", "20"), "Bottom left": ("20", "H-h-20"),
           "Bottom right": ("W-w-20", "H-h-20"), "Center": ("(W-w)/2", "(H-h)/2")}


def _edge(c):
    """The 20 pixels between a text or logo and the edge of the picture, in one that is opened smaller for a preview (c["scale"])."""
    return max(1, round(20 * c.get("scale", 1)))


def _moved(p, w, h):
    """What the two "Move" settings add to a place (x, y); w and h are the names of the size of the video."""
    return tuple(f"+{side}*{_n(p[k] / 100.0, 4)}" if abs(p[k]) > 0.01 else "" for side, k in ((w, "mx"), (h, "my")))


def _drawtext(text, p, boxcol, c):
    """The words over the picture. The border of the box can only be a number of pixels, so it needs the height of the
    picture (c["real_h"]); near an edge it is the box that keeps its distance from it."""
    border = round(int(c.get("real_h") or c.get("h", 1080)) * p["border"] / 100.0) if p["box"] else 0
    x, y = (e.replace("20", str(_edge(c) + border)) + more for e, more in zip(TEXT_POS.get(p["pos"], TEXT_POS["Bottom left"]), _moved(p, "w", "h")))
    o = [f"textfile={_fpath(_text_file(text))}", "expansion=normal", f"x={x}", f"y={y}",
         f"fontsize=h*{_n(p['size'] / 100.0, 4)}", f"fontcolor=0x{_hex(p['colour'])}"]
    ff = _font_file(p["font"])
    if ff:
        o.insert(0, f"fontfile={_fpath(ff)}")
    if p["box"]:
        o += ["box=1", f"boxcolor=0x{_hex(boxcol, '000000')}@{_n(p['opacity'] / 100.0)}", f"boxborderw={border}"]
    return "drawtext=" + ":".join(o)


def _vfx_text(p, c):
    t = str(p.get("text", "")).strip()
    if "%{" not in t:                            # (with it, the text asks ffmpeg for something, such as the time)
        t = t.replace("\\", "\\\\").replace("%", "\\%")
    return _drawtext(t, p, p["boxcolour"], c) if t else ""


def _vfx_clock(p, c):
    fmt = {"Time (24 h)": r"%H\:%M\:%S", "Date and time": r"%Y-%m-%d  %H\:%M\:%S",
           "Date": "%Y-%m-%d", "Time (hh:mm)": r"%H\:%M"}[p["format"]]
    return _drawtext("%{localtime:" + fmt + "}", p, p["boxcolour"], c)


NO_WEBP = "An animated WebP cannot be used: ffmpeg cannot read it. Convert it to an animated PNG, a GIF, a MOV or a WebM."
_ANIMATIONS = {}          # path -> (stamp, what animation found)
_ANIMATION_LOCK = threading.Lock()


def _file_kind(path):
    """What a picture file is, from its first bytes: "still", "webp" (an animated one) or "" (ffprobe must look)."""
    with open(path, "rb") as fh:
        head = fh.read(65536)
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp" if head[12:16] == b"VP8X" and head[20] & 2 else "still"
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return "" if b"acTL" in head.split(b"IDAT")[0] else "still"
    return "still" if head[:2] == b"\xff\xd8" else ""


def animation(path):
    """{"file", "seconds", "error"} of a logo: the file to give to ffmpeg, how long an animation lasts (0: a still picture), and
    why it cannot be used. Kept until the file changes."""
    try:
        st = os.stat(path)
    except OSError:
        return {"file": path, "seconds": 0, "error": "The file was not found."}
    stamp = (st.st_mtime_ns, st.st_size)
    with _ANIMATION_LOCK:
        known, found = _ANIMATIONS.get(path, (None, None))
        if known != stamp or not os.path.exists(found["file"]):
            found = _read_animation(path, stamp)
            _ANIMATIONS[path] = stamp, found
        return found


def _read_animation(path, stamp):
    out = {"file": path, "seconds": 0, "error": ""}
    try:
        kind = _file_kind(path)
        if kind:
            return {**out, "error": NO_WEBP if kind == "webp" else ""}
        run = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts_time,duration_time:stream=codec_name:stream_tags=alpha_mode",
                              "-of", "json", "-i", path], capture_output=True, **TEXT, timeout=30)
        info = json.loads(run.stdout or "{}")
        stream, pics = (info.get("streams") or [None])[0], info.get("packets") or []
        if not stream or not pics:
            return {**out, "error": "ffmpeg finds no picture in this file."}
        if len(pics) > 1:
            times = [float(k.get("pts_time", 0)) for k in pics]
            out["seconds"] = max(t + float(k.get("duration_time", 0)) for t, k in zip(times, pics)) - min(times)
        tags = {k.lower(): v for k, v in (stream.get("tags") or {}).items()}
        if tags.get("alpha_mode") == "1" and stream.get("codec_name") in ("vp8", "vp9"):
            out["file"] = _with_transparency(path, stamp, stream["codec_name"])
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        return {**out, "seconds": 0, "error": f"This file cannot be read ({e.__class__.__name__})."}
    return out


def _with_transparency(path, stamp, codec):
    """A copy of a WebM that keeps its transparency: only the decoder of libvpx reads it, and a filter cannot choose the decoder."""
    import hashlib
    d = user_temp_dir("logo")
    os.makedirs(d, exist_ok=True)
    out = os.path.join(d, hashlib.sha1(f"{os.path.abspath(path)} {stamp}".encode("utf-8", "surrogateescape")).hexdigest()[:16] + ".mkv")
    if not os.path.exists(out):
        part = f"{out}.{os.getpid()}.part"
        try:
            subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-c:v", "libvpx-vp9" if codec == "vp9" else "libvpx", "-i", path, "-map", "0:v:0",
                            "-vf", "scale='min(1920,iw)':-2", "-pix_fmt", "yuva420p", "-c:v", "ffv1", "-g", "1", "-f", "matroska", part],
                           check=True, capture_output=True, timeout=120, **PROGRAM)
            os.replace(part, out)
        finally:
            if os.path.exists(part):
                os.remove(part)
    return out


def _vfx_logo(p, c):
    f = str(p.get("file", "")).strip()
    if not f or not os.path.exists(f):
        return ""
    found = animation(f)
    if found["error"]:
        return ""                                # (with it, ffmpeg would not start)
    f, again, end = found["file"], "", ""
    if found["seconds"] and p["repeat"]:
        # Every repeat starts at 0 again: add the length of the ones before. An endless logo must not keep the video going after its end.
        again = f":loop=0,setpts='st(0,ld(0)+if(lt(PTS,PREV_INPTS),{_n(found['seconds'], 6)}/TB,0));PTS-STARTPTS+ld(0)'"
        end = ":shortest=1"
    a, lg, lg2, a2 = _fx_label("a"), _fx_label("l"), _fx_label("m"), _fx_label("b")
    x, y = (e.replace("20", str(_edge(c))).replace("W", "main_w").replace("H", "main_h") + more for e, more in zip(CORNERS[p["pos"]], _moved(p, "main_w", "main_h")))
    # in scale2ref, iw is the width of the video, and main_a the proportions of the logo
    return (f"null[{a}];movie={_fpath(f)}{again},format=rgba,colorchannelmixer=aa={_n(p['opacity'] / 100.0)}[{lg}];"
            f"[{lg}][{a}]scale2ref=w=iw*{_n(p['size'] / 100.0, 4)}:h=ow/main_a[{lg2}][{a2}];"
            f"[{a2}][{lg2}]overlay=x={x}:"
            f"y={y}:format=auto{end}")


def _vfx_key(p, c):
    col = {"Green": "0x00ff00", "Blue": "0x0000ff", "Custom": "0x" + _hex(p["custom"], "00ff00")}[p["key"]]
    a, bg, bg2, a2, k = (_fx_label(t) for t in "abcdk")
    if p["bg"] == "Picture" and p.get("file") and not animation(str(p["file"]))["error"]:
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
    c["real_h"], c["scale"] = c.get("h", 1080), 1                   # (it gives pictures of this size, whatever it gets)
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


_FONT = ("font", "font", "Font", "")
_MOVE = (_N("mx", "Move left / right (% of width)", -100, 100, 0, 0.1), _N("my", "Move up / down (% of height)", -100, 100, 0, 0.1))
_BOX_LOOK = (_N("border", "Border around the text (% of height)", 0.0, 10.0, 1.2, 0.1), _N("opacity", "Box opacity (%)", 0, 100, 55, 5))
VFX = {
    "eq": {"label": "Brightness / contrast / saturation", "group": "Color", "params": [
        _N("brightness", "Brightness", -1.0, 1.0, 0.0), _N("contrast", "Contrast", 0.0, 2.0, 1.0),
        _N("saturation", "Saturation", 0.0, 3.0, 1.0), _N("gamma", "Gamma", 0.1, 3.0, 1.0)],
        "build": lambda p, c: (f"eq=brightness={_n(p['brightness'])}:contrast={_n(p['contrast'])}:"
                               f"saturation={_n(p['saturation'])}:gamma={_n(p['gamma'])}")},
    "balance": {"label": "Warmth and tint", "group": "Color", "params": [
        _N("warmth", "Warmth (cool - warm)", -1.0, 1.0, 0.2), _N("tint", "Tint (green - magenta)", -1.0, 1.0, 0.0)],
        "build": _vfx_balance},
    "hue": {"label": "Hue", "group": "Color", "params": [
        _N("deg", "Hue shift (degrees)", -180, 180, 0, 1), _N("sat", "Saturation", 0.0, 3.0, 1.0)],
        "build": lambda p, c: f"hue=h={_n(p['deg'])}:s={_n(p['sat'])}"},
    "curves": {"label": "Color curve", "group": "Color", "params": [
        _C("preset", "Curve", ["lighter", "darker", "increase_contrast", "medium_contrast",
                               "strong_contrast", "vintage", "cross_process", "color_negative"], "medium_contrast")],
        "build": lambda p, c: f"curves=preset={p['preset']}"},
    "lut": {"label": "LUT (.cube color grade)", "group": "Color", "params": [
        ("file", "file", "LUT file", "", "*.cube *.3dl *.dat"), _C("interp", "Interpolation", ["tetrahedral", "trilinear", "nearest"], "tetrahedral")],
        "build": lambda p, c: (f"lut3d=file={_fpath(p['file'])}:interp={p['interp']}"
                               if p.get("file") and os.path.exists(str(p["file"])) else "")},
    "look": {"label": "Look (black and white, sepia, ...)", "group": "Color", "params": [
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
    "deshake": {"label": "Stabilize (deshake)", "group": "Clean-up", "params": [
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
        *_MOVE, _FONT, _N("size", "Size (% of height)", 2.0, 20.0, 5.0, 0.5), ("colour", "colour", "Color", "#ffffff"),
        ("bool", "box", "Box behind the text", True), ("colour", "boxcolour", "Box color", "#000000"), *_BOX_LOOK],
        "build": _vfx_text},
    "clock": {"label": "Clock / date", "group": "Text and graphics", "params": [
        _C("format", "Show", ["Time (24 h)", "Time (hh:mm)", "Date and time", "Date"], "Time (24 h)"),
        _C("pos", "Place", list(TEXT_POS), "Top right"), *_MOVE, _FONT, _N("size", "Size (% of height)", 2.0, 20.0, 4.0, 0.5),
        ("colour", "colour", "Color", "#ffffff"), ("bool", "box", "Box behind the text", True), ("colour", "boxcolour", "Box color", "#000000"), *_BOX_LOOK],
        "build": _vfx_clock},
    "logo": {"label": "Logo / watermark", "group": "Text and graphics", "params": [
        ("file", "file", "Picture or animation", "", "*.png *.apng *.jpg *.jpeg *.webp *.gif *.mov *.webm"),
        ("bool", "repeat", "Repeat the animation", True),
        _C("pos", "Place", list(CORNERS), "Bottom right"), *_MOVE, _N("size", "Width (% of picture)", 3, 100, 15, 1),
        _N("opacity", "Opacity (%)", 5, 100, 90, 1)],
        "build": _vfx_logo},
    "key": {"label": "Green screen (replace the background)", "group": "Text and graphics", "params": [
        _C("key", "Key color", ["Green", "Blue", "Custom"], "Green"), ("colour", "custom", "Custom key color", "#00ff00"),
        _N("similarity", "Similarity", 0.01, 0.5, 0.15), _N("blend", "Edge blend", 0.0, 0.5, 0.05),
        _C("bg", "Replace with", ["Color", "Picture"], "Color"), ("colour", "colour", "Color", "#000000"),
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


RNN_BD, RNN_LQ, RNN_FILE = "Voice, noise of a recording (bd)", "Voice, noise of any kind (lq)", "Another file…"
RNN_MODELS = {RNN_BD: "bd.rnnn", RNN_LQ: "lq.rnnn"}              # in the folder "models" of the program


def _afx_rnn(p, c):
    name = RNN_MODELS.get(p["model"])
    f = os.path.join(_HERE, "models", name) if name else str(p["file"]).strip()
    return f"arnndn=m={_fpath(f)}:mix={_n(p['mix'])}" if f and os.path.exists(f) else ""


def _rnn_before(given):
    """The effect in presets from before the included models: it had a file, or did nothing."""
    return given if "model" in given or "file" not in given else {**given, "model": RNN_FILE}


NOISE_OWN = "Learned, or own values"
NOISE_TYPES = {"White (the same everywhere)": "white", "Vinyl": "vinyl", "Shellac": "shellac", NOISE_OWN: "custom"}
NOISE_OUT = {"The cleaned sound": "output", "Only what is removed (to check)": "noise", "The original sound": "input"}
NOISE_LINK = {"Lowest": "min", "Highest": "max", "Average": "average", "Each its own": "none"}


def noise_bands(text):
    """The noise of up to 15 bands in dB, as ffmpeg reads them, from what is in the field."""
    found = re.findall(r"[-+]?\d+(?:\.\d+)?", str(text))[:15]
    return "|".join(_n(max(-24.0, min(24.0, float(x))), 1) for x in found)


def _afx_fft(p, c):
    out = [f"afftdn=nr={_n(max(0.01, p['reduction']))}", f"nf={_n(p['floor'])}"]
    kind, bands = NOISE_TYPES[p["type"]], noise_bands(p["bands"])
    if kind == "custom" and bands:
        out += ["nt=custom", f"bn={bands}"]
    elif kind != "custom":
        out += [f"nt={kind}"] if kind != "white" else []
    for key, option, usual in (("residual", "rf", -38), ("adapt", "ad", 0.5), ("offset", "fo", 1), ("width", "bm", 1.25), ("smooth", "gs", 0)):
        if abs(p[key] - usual) > 1e-6:
            out.append(f"{option}={_n(p[key])}")
    out += [f"{option}=1" for key, option in (("track", "tn"), ("track_res", "tr")) if p[key]]
    for key, option, names, usual in (("link", "nl", NOISE_LINK, "min"), ("output", "om", NOISE_OUT, "output")):
        if names[p[key]] != usual:
            out.append(f"{option}={names[p[key]]}")
    return ":".join(out)


AFX = {
    "highpass": {"label": "Low cut (rumble, wind)", "group": "Clean-up", "params": [
        _N("freq", "Cut below (Hz)", 20, 500, 80, 5)], "build": lambda p, c: f"highpass=f={_n(p['freq'])}"},
    "lowpass": {"label": "High cut (hiss)", "group": "Clean-up", "params": [
        _N("freq", "Cut above (Hz)", 2000, 20000, 12000, 100)], "build": lambda p, c: f"lowpass=f={_n(p['freq'])}"},
    "afftdn": {"label": "Noise reduction (FFT, can learn the noise)", "group": "Clean-up", "learn": True, "only": {"bands": ("type", NOISE_OWN)}, "params": [
        _N("reduction", "Reduction (dB)", 0, 97, 12, 1), _N("floor", "Noise floor (dB)", -80, -20, -50, 1),
        _C("type", "Kind of noise", NOISE_TYPES, "White (the same everywhere)"), ("text", "bands", "Noise of the 15 bands (dB)", ""),
        _N("smooth", "Smoothing", 0, 50, 0, 1), _N("adapt", "Adaptivity", 0, 1, 0.5), ("bool", "track", "Follow the noise", False),
        _N("offset", "Offset of the followed floor", -2, 2, 1, 0.05), ("bool", "track_res", "Follow the rest of the noise", False),
        _N("residual", "Floor of the rest (dB)", -80, -20, -38, 1), _N("width", "Width of the bands", 0.2, 5, 1.25, 0.05),
        _C("link", "Noise floor of the channels", NOISE_LINK, "Lowest"), _C("output", "Result", NOISE_OUT, "The cleaned sound")],
        "tips": {
            "reduction": "How much quieter the noise becomes. High values take a part of the voice too.",
            "floor": "How loud the noise is. Sound below it counts as noise: too low, and nothing is removed. \"Learn the noise\" finds it.",
            "type": "How the noise is divided over low and high tones.",
            "bands": "From low to high tones, -24 to 24 dB each, with | between them. \"Learn the noise\" fills them in.",
            "smooth": "Evens out the reduction of tones that are close to each other: fewer metallic sounds, but a less clear voice.",
            "adapt": "How slowly the reduction follows the sound: 0 at once, 1 very slowly.",
            "track": "Measures the noise floor again and again during the recording, for noise that changes.",
            "offset": "Only for \"Follow the noise\": raises or lowers the floor that it finds.",
            "track_res": "Reduces the noise down to the \"Floor of the rest\" instead of by \"Reduction\".",
            "residual": "Only for \"Follow the rest of the noise\": how loud the noise that stays may be.",
            "width": "How far a tone hides the noise next to it.",
            "link": "Which floor counts when the left and the right channel differ (only with \"Follow the noise\").",
            "output": "\"Only what is removed\" lets you hear what is taken away. Do not record with it."},
        "build": _afx_fft},
    "arnndn": {"label": "Noise reduction (RNN, for voices)", "group": "Clean-up", "only": {"file": ("model", RNN_FILE)}, "before": _rnn_before,
        "note": ("More models, and newer versions of these, can be found on", "https://github.com/GregorR/rnnoise-models"), "params": [
        _C("model", "Model", [*RNN_MODELS, RNN_FILE], RNN_BD), ("file", "file", "RNNoise model (.rnnn)", "", "*.rnnn"),
        _N("mix", "Mix", -1.0, 1.0, 1.0)],
        "tips": {"mix": "1: only the cleaned sound. Lower: some of the original stays, which sounds more natural. Below 0: only a part of the removed noise."},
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


# Names in presets of up to v1.66.0, which had some British spelling
US_SPELLING = {"Top centre": "Top center", "Centre": "Center", "Bottom centre": "Bottom center", "Colour": "Color",
               "Camera 1 in the centre (1x1)": "Camera 1 in the center (1x1)", "Test picture: colour bars": "Test picture: color bars"}


def fx_clean(catalog, stack):
    """A stack read from the settings, made safe: unknown filters dropped, values in range."""
    out = []
    if not isinstance(stack, list):
        return out
    for it in stack:
        if not isinstance(it, dict) or it.get("f") not in catalog:
            continue
        p = fx_defaults(catalog, it["f"])
        given = catalog[it["f"]].get("before", dict)(it.get("p") if isinstance(it.get("p"), dict) else {})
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
                val = US_SPELLING.get(val, val) if isinstance(val, str) else val
                if val not in prm[3]:
                    continue
            elif kind == "bool":
                val = bool(val)
            else:
                val = str(val)
            p[key] = val
        out.append({"f": it["f"], "on": bool(it.get("on", True)), "p": p})
    return out


def mic_stacks(text):
    """The sound effects of the microphones 1 to 4 and of the background audio: {"0": stack, ... "3": stack, "bg": stack}. Presets from
    before v1.65.14 have one list for all microphones."""
    try:
        d = json.loads(text or "{}")
    except ValueError:
        d = {}
    if isinstance(d, list):
        return {**{str(i): copy.deepcopy(d) for i in range(4)}, "bg": []}
    return {k: d.get(k, []) if isinstance(d, dict) else [] for k in ("0", "1", "2", "3", "bg")}


def fx_chain(catalog, stack, ctx=None):
    """The filter text of the enabled entries of a stack ('' when there is nothing to do)."""
    ctx = {} if ctx is None else ctx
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


def _escape(text, *turns):
    """The text with \\ before special characters, once for each time that ffmpeg reads it (what is special then)."""
    for special in turns:
        text = "".join("\\" + ch if ch in special else ch for ch in str(text))
    return text


def tee_escape(text):
    """A value inside the tee muxer's [options]: ffmpeg divides the text into outputs first, then into options."""
    return _escape(text, "\\':]", "\\'|")


def tee_member(fmt, target, **opts):
    parts = []
    for k, val in [("f", fmt)] + list(opts.items()):
        if k == "f":
            parts.append(f"f={val}")
        elif k == "select":  # a list of stream specifiers needs this exact quoting
            parts.append("select=\\'" + str(val).replace(",", "\\,") + "\\'")
        else:
            parts.append(f"{k}={tee_escape(val)}")
    return "[" + ":".join(parts) + "]" + _escape(_slashes(target), "\\'|")


def hls_member(folder, seg_time=2, list_size=6):
    folder = _slashes(folder).rstrip("/")
    return ("hls", folder + "/index.m3u8", dict(
        hls_time=seg_time, hls_list_size=list_size, hls_flags="delete_segments+independent_segments",
        hls_segment_filename=folder + "/seg%05d.ts"))


def dash_member(folder, seg_time=2, window=6):
    folder = _slashes(folder).rstrip("/")
    return ("dash", folder + "/manifest.mpd", dict(
        seg_duration=seg_time, window_size=window, extra_window_size=2, remove_at_exit=0,
        use_template=1, use_timeline=1))

AUD_MICS = "Mix of selected microphones"                          # these two follow what is ticked on the Audio tab
AUD_MICS_SYS = "Mix of selected microphones + system sounds"
AUD_OWN = "Sound of this source"                                  # of a video file or a network camera
AUDIO_CHOICES = ("None", "Mix of all sources", AUD_MICS, AUD_MICS_SYS, "Microphone 1", "Microphone 2", "Microphone 3",
                 "Microphone 4", "System sound", "Background audio", AUD_OWN)
AUDIO_KEYMAP = {"None": None, "Mix of all sources": "mix", AUD_MICS: "mics", AUD_MICS_SYS: "mix", "Microphone 1": "mic", "Microphone 2": "x0",
                "Microphone 3": "x1", "Microphone 4": "x2", "System sound": "sys", "Background audio": "bg", AUD_OWN: "own"}


def is_mic(key):
    """Is this sound a microphone? The others are the system sound ('sys'), the own sound of camera 1 to 4 ('c0'...) and
    the background audio ('bg')."""
    return key == "mic" or key[:1] == "x"


def is_own(key):
    return bool(re.fullmatch(r"c\d", key))


AUDIO_OLD_NAMES = {"Microphone": "Microphone 1", "Extra microphone 1": "Microphone 2",
                   "Extra microphone 2": "Microphone 3", "Extra microphone 3": "Microphone 4"}
AUD_KEYS = ("aud1", "aud2", "aud3", "aud4")
FRAME = "Picture frame"         # a picture with a transparent opening, where the camera is seen
SHAPES = ("None", "Rectangle", "Rounded rectangle", "Ellipse", "Circle", FRAME)
SHAPE_KEYS = ("shape1", "shape2", "shape3", "shape4")
FRAME_KEYS = ("frame1", "frame2", "frame3", "frame4")
BSIZE_KEYS = ("bsize1", "bsize2", "bsize3", "bsize4")
ROUND_KEYS = ("round1", "round2", "round3", "round4")
ROUND_MIN, ROUND_MAX = 0.01, 50.0   # corner radius in % of the shorter side (50 = fully round ends), 2 decimals
MX_KEYS = ("mx1", "mx2", "mx3", "mx4")
MY_KEYS = ("my1", "my2", "my3", "my4")
BSIZES = ("Auto",) + tuple(str(x) for x in range(1, 41))
VDELAY_KEYS = ("vdelay1", "vdelay2", "vdelay3", "vdelay4")
SDELAY_KEYS = ("sdelay1", "sdelay2", "sdelay3", "sdelay4")
BOXS_KEYS = ("box_s1", "box_s2", "box_s3", "box_s4")
BOX_STYLES = ("None",) + tuple(f"Transparent {x}%" for x in range(90, 0, -10)) + ("Solid",)      # from invisible to solid


def box_opacity(style):
    """1.0 for a solid box, 0.4 for "Transparent 60%", 0 for "None"."""
    if style == "None":
        return 0
    m = re.fullmatch(r"Transparent (\d+)%", str(style))
    return round(1 - int(m.group(1)) / 100, 2) if m else 1.0


def new_look(preset):
    """The shape and box settings of a preset as they are since v1.65.11, when it is older: {setting: value}. Until then there was no
    shape "None", and the box of a camera alone in its picture was only drawn after it was changed by hand ("box_touched").
    What was seen stays: a camera without a visible box gets the shape None.
    Up to v1.66.0 (look 2) the number of a transparent box was its opacity: "Transparent 20%" is "Transparent 80%" now."""
    if preset.get("look") == DEFAULTS["look"]:
        return {}
    if preset.get("look") == 2:
        turn = lambda m: f"Transparent {100 - int(m.group(1))}%"
        return {"look": DEFAULTS["look"], **{k: re.sub(r"^Transparent (\d+)%$", turn, str(preset[k])) for k in BOXS_KEYS if k in preset}}
    try:
        rows = json.loads(preset.get("xcams") or "[]")
        used = [bool(preset.get("cam1_on", True))] + [bool(r.get("on")) for r in rows]
    except (TypeError, ValueError, AttributeError):
        used = [bool(preset.get("cam1_on", True))]
    layout = preset.get("layout")
    joined = layout == LAYOUT_BG or (sum(used) > 1 and layout not in OLD_LAYOUTS)
    touched, out = str(preset.get("box_touched", "")).split(","), {"look": DEFAULTS["look"]}
    for i in range(4):
        shape, style = preset.get(SHAPE_KEYS[i], "Rectangle"), preset.get(BOXS_KEYS[i], "Solid")
        seen = style != "None" and (str(i) in touched or (joined and i < len(used) and used[i]))
        if shape not in SHAPES[2:]:
            shape = "Rectangle" if seen else "None"
        out[SHAPE_KEYS[i]] = shape
        out[BOXS_KEYS[i]] = DEFAULTS["box_s1"] if shape == "None" or style == "Transparent" else "None" if style == "None" else "Solid"
    return out


def old_layout(preset):
    """Up to v1.65.11 "Separate files" and "Separate video tracks (mkv)" were layouts, without a joined picture. Now that
    is a setting of its own: {setting: value} for a preset that has one of them."""
    save = OLD_LAYOUTS.get(preset.get("layout"))
    return {"layout": LAYOUT_SIDE, "save_sources": save} if save else {}


def old_background(preset):
    """Up to v1.66.0 the background audio was a part of the background layout, with a file that was chosen there. Now it is a source like
    a microphone: {setting: value} for a preset from before that has one."""
    if "bg_on" in preset or preset.get("bg_audio") not in BG_AUDIO[1:]:
        return {}
    on, path = preset.get("layout") == LAYOUT_BG, os.path.expanduser(str(preset.get("bg_audio_file") or "").strip())
    if preset["bg_audio"] == BG_AUDIO[1]:
        return {"bg_on": on, "bg_src": BG_CLIP}
    if not path:
        return {"bg_on": False, "bg_src": ""}
    return {"bg_on": on, "bg_src": next((x["label"] for x in load_custom_inputs() if x["url"] == path), "url:" + path)}


def wants_system_sound(settings, cams):
    """Is the system sound recorded with these settings? `cams`: the cameras in use, 0 to 3."""
    if "system sound" in LACKS:
        return False
    return any(settings.get(AUD_KEYS[i]) in ("System sound", AUD_MICS_SYS) for i in cams) if cams else bool(settings.get("audio_sys"))


def preset_facts(preset, screens=None):
    """What the list of presets says about one: {"layout", "res", "cameras", "mics", "screen", "remote", "bg", "sys"}. `preset`: its settings, as they
    are saved. `screens`: the names that are a screen now; another one that starts with "Screen" is one that is not connected."""
    s = {**DEFAULTS, **preset, **new_look(preset), **old_layout(preset), **old_background(preset)}

    def rows(key):
        try:
            data = json.loads(s.get(key) or "[]")
        except (TypeError, ValueError):
            data = []
        return [r if isinstance(r, dict) else {} for r in data][:3] if isinstance(data, list) else []
    cams = [(0, s["device"], s["res"])] if s["cam1_on"] else []
    cams += [(i + 1, r.get("dev", ""), r.get("res", AUTO)) for i, r in enumerate(rows("xcams")) if r.get("on")]
    others = {x["label"] for x in load_custom_inputs()}
    remote = [name in others or is_source(str(name)) for _i, name, _r in cams]       # (network cameras, and video files too: the user)
    seen = [name in (screens or ()) or str(name).startswith("Screen") and name not in others for _i, name, _r in cams]
    return {"layout": str(s["layout"]) if len(cams) > 1 or cams and s["layout"] == LAYOUT_BG else "", "res": "" if not cams else str(s["bg_size"] if s["layout"] == LAYOUT_BG else cams[0][2]),
            "cameras": seen.count(False), "mics": bool(s["audio"]) + sum(bool(r.get("on")) for r in rows("xmics")), "screen": any(seen), "remote": any(remote),
            "bg": bool(s["bg_on"] and s["bg_src"]), "sys": wants_system_sound(s, [c[0] for c in cams])}


def list_old_backgrounds(presets):
    """The files that old presets have as their background audio go into the list of other sources, where they are chosen now."""
    for preset in presets.values():
        src = old_background(preset).get("bg_src", "")
        if is_source(src) and os.path.isfile(src[4:]):
            add_source(src[4:])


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
MAX_EXTRA_CAMS = 3
MAX_EXTRA_MICS = 3


INPUTS_FILE = os.path.join(config_dir(), "inputs.json")
TEST_SOURCES = [("Test picture: color bars", "lavfi:smptebars"),
                ("Test picture: moving test card", "lavfi:testsrc2"),
                ("Test picture: black", "lavfi:color=c=black")]
SOURCE_DEVICES = ("decklink", "dc1394", "iec61883", "openal", "kmsgrab")


def load_custom_inputs():
    """[{'label': , 'url': }] added by the user (network cameras, files, streams)."""
    try:
        with open(INPUTS_FILE, encoding="utf-8") as f:
            d = json.load(f)
        return [x for x in d if isinstance(x, dict) and x.get("url") and x.get("label")]
    except (OSError, ValueError, TypeError):
        return []


def save_custom_inputs(items):
    os.makedirs(os.path.dirname(INPUTS_FILE), exist_ok=True)
    with open(INPUTS_FILE, "w", encoding="utf-8") as f:
        json.dump(items, f, indent=1)


FIRST_SOURCES = [      # what the list of other sources has when ffrec is used for the first time
    ("Network: Real live camera (University of Minnesota campus)", "https://csea-me-webcam.cse.umn.edu/mjpg/video.mjpg"),
    ("Network: Real live camera (Iowa highway I-80)", "https://video.iowadot.gov/hls/councilbluffs/80tv040lb/playlist.m3u8"),
    ("Network: Live TV (Deutsche Welle)", "https://dwamdstream102.akamaized.net/hls/live/2015525/dwstream102/index.m3u8"),
    ("Network: Test pattern with beeps (Apple's sample)", "https://devstreaming-cdn.apple.com/videos/streaming/examples/bipbop_4x3/gear4/prog_index.m3u8"),
    ("Network: Test video (Mux)", "https://test-streams.mux.dev/x36xhzz/url_0/193039199_mp4_h264_aac_hd_7.m3u8")]


def first_run():
    """Before the window opens. Without a file of presets this is the first time: the list of other sources gets some network
    cameras. The file is written at once, so a camera that is deleted from the list does not come back."""
    if os.path.exists(PRESETS_FILE):
        return
    try:
        items = load_custom_inputs()
        names, urls = {x["label"] for x in items}, {x["url"] for x in items}
        save_custom_inputs(items + [{"label": label, "url": url} for label, url in FIRST_SOURCES if label not in names and url not in urls])
        save_store(load_store())
    except OSError:                              # (the window says it when something cannot be saved)
        pass


def clean_source(text):
    """The address or the path as it was typed, dropped or pasted: without quotes, file:// and ~."""
    text = str(text or "").strip()
    if len(text) > 1 and text[0] == text[-1] and text[0] in "'\"":
        text = text[1:-1].strip()
    if text.lower().startswith("file://"):
        text = urllib.parse.unquote(text[7:])
    return text if is_network(text) else os.path.expanduser(text)


def is_network(url):
    return bool(re.match(r"\w+://", url))


def is_audio_file(url):
    """Is this source a file with only sound? (Its name tells.) It is for the background audio, not a camera."""
    return not is_network(url) and os.path.splitext(str(url))[1][1:].lower() in AUDIO_ONLY


def hide_password(url):
    """An address to show: rtsp://user:•••@host/stream."""
    return re.sub(r"^(\w+://[^/:@]*):[^/]*@", r"\1:•••@", url)


def source_label(url, taken=()):
    """The name of an extra source in the camera lists, different from those in `taken`."""
    if is_network(url):
        base = "Network: " + re.sub(r"//[^/]*@", "//", url)[:48]
    else:
        base = ("Audio: " if is_audio_file(url) else "File: ") + shorten(os.path.basename(url) or url, 60)
    label, n = base, 2
    while label in taken:
        label, n = f"{base} ({n})", n + 1
    return label


def add_source(url):
    """Save a network camera, a video file or an audio file. Returns its name in the lists."""
    items = load_custom_inputs()
    label = source_label(url, {x["label"] for x in items})
    save_custom_inputs(items + [{"label": label, "url": url}])
    return label


ORIGINAL = "Original"     # the resolution or FPS of a source as it is
SOURCE_RATES = (60, 50, 30, 25, 24, 15, 10)
_PROBES = {}              # address or path -> {"stamp", "time", "thread", "info", "error"}


class SourceError(Exception):
    """Why a video file or network camera cannot be used, in a few words or as the number of an HTTP or RTSP answer."""


def source_error(text, url):
    """The reason in what ffprobe wrote. The address is taken out: it can have a password."""
    text = re.sub(r"//[^/\s]*@", "//", text.replace(url, ""))
    codes = re.findall(r"(?:HTTP error|failed:|returned) ([345]\d\d)\b", text)
    if codes:
        return codes[-1]
    for words, reason in (("Name or service not known|name resolution|No address associated|resolve hostname", "Unknown host"),
                          ("Connection refused", "Connection refused"), ("timed out", "No answer"),
                          ("No route to host|Network is unreachable", "Network unreachable"), ("Permission denied", "Permission denied"),
                          ("Protocol not found", "Unknown protocol"), ("Invalid data found|Failed to read frame size", "Not a video")):
        if re.search(words, text):
            return reason
    lines = text.strip().splitlines()
    return shorten(re.sub(r"^\[[^\]]*\]\s*", "", lines[-1]).split(": ")[-1].strip(" .:"), 40) if lines else "No answer"


def is_source(path):
    """Is it a network camera or a video file?"""
    return str(path).startswith("url:")


def probe_source(url):
    """{"w", "h", "fps", "exact", "sar", "audio", "start"} of a video file or network camera; SourceError when
    it cannot be used. The size is the one to look at: turned like the picture of a phone, with square pixels and even numbers ("exact": it already comes like that)."""
    cmd = ["ffprobe", "-v", "warning"] + (["-rtsp_transport", "tcp"] if url.lower().startswith("rtsp") else []) + [
        "-show_streams", "-show_format", "-of", "json", "-i", url]
    try:
        run = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, **TEXT, timeout=10,
                             env=dict(os.environ, LC_ALL="C"))
    except subprocess.TimeoutExpired:
        raise SourceError("No answer") from None
    except OSError:
        raise SourceError("ffprobe not found") from None
    try:
        got = json.loads(run.stdout)
        kinds = got["streams"]
    except (ValueError, KeyError):
        raise SourceError(source_error(run.stderr, url).replace("Not a video", "Not a sound" if is_audio_file(url) else "Not a video")) from None
    if is_audio_file(url) and not any(x.get("codec_type") == "audio" for x in kinds):
        raise SourceError("No sound")
    if is_audio_file(url):                       # (the size is that of a source without a picture, which is never used)
        return {"w": 1280, "h": 720, "fps": 30.0, "exact": False, "sar": 1.0, "audio": True, "start": (sound_info(url) or {"start": 0})["start"], "mono": False, "blocks": False, "still": True}
    try:
        st = next(x for x in kinds if x.get("codec_type") == "video" and not x.get("disposition", {}).get("attached_pic"))
        w, h = int(st["width"]), int(st["height"])
        if min(w, h) < 1:
            raise ValueError
    except (ValueError, KeyError, StopIteration):
        raise SourceError("No video") from None

    def ratio(text, sep="/"):
        try:
            a, b = str(text).split(sep)
            return float(a) / float(b)
        except (ValueError, ZeroDivisionError):
            return 0.0
    sar = ratio(st.get("sample_aspect_ratio"), ":") or 1.0
    turn = next((int(float(d["rotation"])) for d in st.get("side_data_list", []) if "rotation" in d), 0)
    if turn % 180:
        w, h, sar = h, w, 1 / sar
    fps = ratio(st.get("avg_frame_rate")) or ratio(st.get("r_frame_rate"))
    try:
        start = float(got.get("format", {}).get("start_time") or 0)
    except ValueError:
        start = 0.0
    ew, eh = _even(round(w * sar)), _even(h)
    return {"w": ew, "h": eh, "fps": fps if 1 <= fps <= 240 else 30.0, "exact": (ew, eh) == (w, h) and abs(sar - 1) < 0.001,
            "sar": sar, "audio": any(x.get("codec_type") == "audio" for x in kinds), "start": start,
            "mono": next((x.get("channels") == 1 for x in kinds if x.get("codec_type") == "audio"), False),
            "blocks": bool(re.match("hls|dash", str(got.get("format", {}).get("format_name")))),
            "still": bool(re.search("_pipe$|^image2", str(got.get("format", {}).get("format_name"))))}      # a picture


def in_blocks(url):
    """Does this network camera send several seconds of video at once (HLS or DASH)? The time at which its pictures arrive
    says nothing then: they are played at their own pace, like a file."""
    info = media_info("url:" + url, wait=False, ask=False)
    return is_network(url) and (info.get("blocks", False) if info else bool(re.search(r"\.(m3u8|mpd)\b", url.lower())))


def _ask_source(url, stamp, info=None):
    """Start probe_source. `info`: what is known already, kept when there is no answer this time."""
    p = _PROBES[url] = {"stamp": stamp, "time": time.time(), "info": info, "error": ""}

    def ask():
        try:
            got = probe_source(url)
            p.update(info=got or p["info"], error="" if got else "No answer")
        except SourceError as e:
            p["error"] = str(e)
    p["thread"] = threading.Thread(target=ask, daemon=True)
    p["thread"].start()
    return p


def source_status(url, test=False):
    """What the list of extra sources says about one: "OK", "404 error", "Testing…", or "Not tested". A video file is looked
    at by itself; a network camera only with `test`, or when it is used as a camera. This does not wait for the answer."""
    stamp = None
    if not is_network(url):
        try:
            st = os.stat(url)
            stamp = (st.st_mtime_ns, st.st_size)
            wrong = "" if os.path.isfile(url) and os.access(url, os.R_OK) else "Permission denied" if os.path.isfile(url) else "Not a file"
        except FileNotFoundError:
            wrong = "File not found"
        except PermissionError:
            wrong = "Permission denied"
        except OSError:
            wrong = "Cannot read the file"
        if wrong:
            return wrong + " error"
    p = _PROBES.get(url)
    if not (p and p["thread"].is_alive()) and (test or stamp and not (p and p["stamp"] == stamp)):
        p = _ask_source(url, stamp, p["info"] if p and p["stamp"] == stamp else None)
    if not p:
        return "Not tested"
    if p["thread"].is_alive():
        return "Testing…"
    return p["error"] + " error" if p["error"] else "OK"


def media_info(path, wait=True, ask=True):
    """What probe_source found, kept until the file changes. A network camera can take seconds: wait=False gives None until it
    has answered, ask=False does not even connect to it."""
    url = str(path)[4:]
    net, stamp = is_network(url), None
    if not net:
        try:
            st = os.stat(url)
            stamp = (st.st_mtime_ns, st.st_size)
        except OSError:
            return None
    p = _PROBES.get(url)
    if not (p and p["stamp"] == stamp and (p["info"] or p["thread"].is_alive() or time.time() - p["time"] < 60)):
        if net and not ask:
            return None
        p = _ask_source(url, stamp)
    if wait or not net:
        p["thread"].join(12)
    return p["info"]


_SOUNDS = {}              # path -> (stamp, what sound_info found)


def sound_info(path):
    """{"start": second, "length": seconds (0: not known)} of a file with sound, or None. Kept until the file changes."""
    try:
        st = os.stat(path)
        stamp = (st.st_mtime_ns, st.st_size)
        if _SOUNDS.get(path, (None,))[0] != stamp:
            run = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=codec_type:format=start_time,duration", "-of", "json", "-i", path],
                                 stdin=subprocess.DEVNULL, capture_output=True, **TEXT, timeout=10)
            got = json.loads(run.stdout or "{}")
            head = got.get("format", {})
            _SOUNDS[path] = (stamp, {"start": float(head.get("start_time") or 0), "length": float(head.get("duration") or 0)} if got.get("streams") else None)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return _SOUNDS[path][1]


PART_LEAST = 0.1      # seconds of sound that can be played again and again
PART_MOST = 359999.0
BLEND = 0.01          # seconds of the end that are mixed into the start: enough against a click, and too short to be heard as a blend
BLEND_MOVE = 0.05     # so much earlier the end can be for the blend, where its waves fit those of the start (see best_end)
_parts, _parts_dir = {}, []


def part_of(path, start, early):
    """(start, early, why not) of the part of a sound file to play: from `start` until `early` seconds before its end. (0, 0, why) when
    nothing is left then: all of it is played."""
    length = (sound_info(path) or {"length": 0})["length"]
    start, early = max(0.0, float(start)), max(0.0, float(early))
    if (length or math.inf) - early - start < PART_LEAST:
        return 0.0, 0.0, "No sound is left with these times: the whole file is played."
    return start, early, ""


def _clear_parts():
    for job in _parts.values():
        _stop_part(job)
    for d in _parts_dir:
        shutil.rmtree(d, ignore_errors=True)


def _stop_part(job):
    job["stop"] = True
    if job["proc"] is not None and job["proc"].poll() is None:
        job["proc"].kill()


def sound_part(path, start, early, blend):
    """Make a sound file of a part of another one. ffmpeg can repeat a file only as a whole, and a compressed one only from a packet on;
    this one is repeated without a gap. Returns the job: {"done": Event, "file": its path, "error": text}. It works by itself, and its
    file stays until the program ends or several other parts were asked for."""
    st = os.stat(path)
    key = (path, st.st_mtime_ns, st.st_size, round(start, 3), round(early, 3), bool(blend))
    job = _parts.pop(key, None)
    if job is None or (job["done"].is_set() and not job["error"] and not os.path.exists(job["file"])):
        for other in _parts.values():            # (nobody waits for it any more)
            _stop_part(other)
        if not _parts_dir:
            _parts_dir.append(tempfile.mkdtemp(prefix="ffrec_part_"))
            atexit.register(_clear_parts)
        os.makedirs(_parts_dir[0], exist_ok=True)
        fd, out = tempfile.mkstemp(suffix=".flac", dir=_parts_dir[0])
        os.close(fd)
        job = {"done": threading.Event(), "file": out, "error": "", "proc": None, "stop": False}
        threading.Thread(target=_make_part, args=(job, path, start, early, blend), daemon=True).start()
    _parts[key] = job                            # the last one asked for is the last one here
    for old in [k for k, j in _parts.items() if j["done"].is_set()][:-4]:
        try:
            os.remove(_parts[old]["file"])
        except OSError:                          # (Windows: it is being played)
            continue
        del _parts[old]
    return job


def best_end(head, tail):
    """(how many samples earlier the end must be, do the waves fit then?) for a blend of the end into the start. `head`: the samples of
    the start that are mixed, `tail`: its last ones, with BLEND_MOVE more. A tone that starts again in the middle of a wave makes a bump, and mixing two
    waves that do not fit only makes it longer. Of the ends that fit, the last one is taken. Most music has none: its end stays."""
    n = len(head)
    power = lambda a: math.sqrt(sum(x * x for x in a))
    own = power(head)
    if not own or len(tail) < n:
        return 0, False
    fit = []
    for k in range(len(tail) - n + 1):
        part = tail[len(tail) - n - k:len(tail) - k]
        fit.append(sum(map(operator.mul, head, part)) / (own * power(part) or 1))
    best = max(fit)
    if best < 0.7:
        return 0, False
    k = next(k for k, x in enumerate(fit) if x >= best - 0.02)
    while k + 1 < len(fit) and fit[k + 1] > fit[k]:              # to the top of this wave
        k += 1
    return k, True


def _make_part(job, path, start, early, blend):
    rate = SoundPlayer.RATE
    even = f"aresample={rate},asetpts=N/SR/TB"   # (no holes, and the first sample is at 0)
    cut = lambda a, b: f"{even},atrim=start_sample={a}" + (f":end_sample={b}" if b else "") + ",asetpts=N/SR/TB"
    first, end, fits = round(start * rate), 0, False

    def run(*args, **how):
        job["proc"] = subprocess.Popen(["ffmpeg", "-v", "error", "-nostdin", "-y", *args], stdin=subprocess.DEVNULL, **how)
        if job["stop"]:
            job["proc"].kill()
        return job["proc"]

    def listen():
        """(samples of the file, the first ones of the part, the last ones of it). They are counted: the length that a file says it has can
        be wrong (mp3, aac)."""
        look, back = round(BLEND * rate) * 2, round((early + BLEND_MOVE + BLEND) * rate) * 2
        p, count, head, tail = run("-i", path, "-map", "0:a:0", "-af", even, "-ac", "1", "-f", "s16le", "-", stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **PROGRAM), 0, b"", bytearray()
        with p.stdout:
            while data := p.stdout.read(2 ** 18):
                if len(head) < look and count + len(data) > first * 2:
                    head += data[max(0, first * 2 - count):][:look - len(head)]
                count += len(data)
                tail += data
                if len(tail) > back + 2 ** 22:
                    del tail[:-back]
        p.wait()
        stop = count // 2 - round(early * rate)
        tail = tail[:len(tail) - round(early * rate) * 2] if early else tail
        room = max(0, min(back - round(early * rate) * 2, (stop - first) * 2 - look))         # (not before the part)
        return stop, array.array("h", head), array.array("h", bytes(tail[len(tail) - room:]))
    try:
        if early or blend:
            end, head, tail = listen()
            if end - first < PART_LEAST * rate:
                job["error"] = "No sound is left with these times."
            elif blend:
                earlier, fits = best_end(head, tail)
                end -= earlier
        inputs, graph = ["-i", path], f"[0:a:0]{cut(first, end)}[out]"
        if blend:        # the first 10 ms are taken away and come back at the end, over the last 10 ms
            n, curve = round(BLEND * rate), "tri" if fits else "qsin"          # (two different sounds would be quieter in the middle with "tri")
            inputs += ["-i", path]
            graph = f"[0:a:0]{cut(first + n, end)}[body];[1:a:0]{cut(first, first + n)}[head];[body][head]acrossfade=ns={n}:c1={curve}:c2={curve}[out]"
        if not job["error"]:
            p = run(*inputs, "-filter_complex", graph, "-map", "[out]", "-ac", "2", "-c:a", "flac", "-sample_fmt", "s16", job["file"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, **TEXT)
            said = p.communicate()[1].strip().splitlines()
            if p.returncode:
                job["error"] = (said or ["ffmpeg stopped"])[-1]
    except (OSError, ValueError) as e:
        job["error"] = str(e)
    job["done"].set()


def sound_ends(path):
    """Look for silence (below -50 dB) at the two ends of a sound file: {"start": s, "early": s}, how long it is at the beginning and at the end,
    in whole milliseconds; or {"error": text}. Silence between two sounds is part of the music: it is left alone."""
    try:
        run = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-nostdin", "-i", path, "-map", "0:a:0", "-af",
                              f"aresample={SoundPlayer.RATE},asetpts=N/SR/TB,apad=pad_dur=1,silencedetect=noise=-50dB:d=0.001", "-f", "null", "-"],
                             stdin=subprocess.DEVNULL, capture_output=True, **TEXT)
    except OSError as e:
        return {"error": str(e)}
    found = [float(x) for x in re.findall(r"silence_(?:start|end): (-?[\d.]+(?:e-?\d+)?)", run.stderr)]
    lasts = re.findall(r"silence_duration: ([\d.]+)", run.stderr)
    if run.returncode or len(found) < 2 or len(found) % 2 or not lasts:
        return {"error": "The file cannot be read."}
    # A second of silence was added, so the last silence is always the one at the end. (Its length: ffmpeg 6.1 writes only 6 digits, which are
    # too few for the time in a long file.)
    length, after = found[-1] - 1, max(0.0, float(lasts[-1]) - 1)
    before = found[1] if found[0] < 0.0005 else 0.0
    if length - after - before < PART_LEAST:
        return {"error": "There is only silence in this file." if before > length else "The sound in this file is too short."}
    return {"start": math.floor(before * 1000 + 0.001) / 1000, "early": math.floor(after * 1000 + 0.001) / 1000}


def bg_sound(src, layout, clip):
    """(the file that is the background audio, why there is none) for the settings bg_src, layout and bg_image."""
    if src == BG_CLIP:
        path, what = os.path.expanduser(str(clip).strip()), "background video"
        if layout != LAYOUT_BG:
            return None, "The sound of the background video is only there with the layout \"Background image\" (Video tab)."
    else:
        path, what = named_source(str(src)).removeprefix("url:"), "file"
        if path and not is_network(path) and path == src and not os.path.isabs(path):
            return None, "This source is not in the list of Other Sources any more."
    if not path:
        return None, f"No {what} is chosen."
    if is_network(path):
        return None, "A network camera cannot be the background audio."
    if not os.path.isfile(path):
        return None, f"The {what} was not found."
    if src == BG_CLIP and (media_info("url:" + path) or {"still": True})["still"]:
        return None, "The background is a picture: it has no sound."
    return (path, "") if sound_info(path) else (None, f"The {what} has no sound.")


def source_waiting(path):
    """Has a network camera been asked, without an answer yet?"""
    p = _PROBES.get(str(path)[4:])
    return bool(p and p["thread"].is_alive())


def source_pick(path, res, fps, ask=True):
    """(resolution, fps) as numbers, both texts, for what is chosen for a video file or network camera."""
    info = media_info(path, wait=False, ask=ask) or {"w": 1280, "h": 720, "fps": 30}
    if not res_wh(str(res)):
        res = f"{info['w']}x{info['h']}"
    return str(res), str(fps) if str(fps).isdigit() else str(max(1, round(info["fps"])))


def source_modes(path, ask=True):
    """{size: [rates]} like detect_modes: a source can be scaled to all of them."""
    res, fps = source_pick(path, ORIGINAL, ORIGINAL, ask)
    rates = sorted({*SOURCE_RATES, int(fps)}, reverse=True)
    sizes = sorted({*DEFAULT_MODES, res}, key=lambda z: -res_wh(z)[0] * res_wh(z)[1])
    return {z: list(rates) for z in sizes}


def named_source(label):
    """The path ("url:...") of the extra source with this name, or the label itself."""
    return next(("url:" + x["url"] for x in load_custom_inputs() if x["label"] == label), label)


def source_fit(path, size, rate):
    """Filters that bring a video file or network camera to `size` (black beside a picture of another shape) and to `rate`
    (None: as it comes); "" when it already is like that."""
    info, (w, h) = media_info(path), res_wh(size)
    out = []
    if not info or not info["exact"] or (info["w"], info["h"]) != (w, h):
        if info and abs(info["sar"] - 1) >= 0.001:
            out.append("scale=iw*sar:ih")
        out.append(f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,setsar=1")
    if rate and (not info or round(info["fps"]) != int(rate)):
        out.append(f"fps={rate}")
    return ",".join(out)


def change_source(old, new, name=None):
    """Give the extra source `old` the address `new` and maybe a `name` ("": the automatic one), or delete it (new = None).
    A name that was typed stays with a new address. Returns its (old name, new name)."""
    items = load_custom_inputs()
    was = next((x["label"] for x in items if x["url"] == old), source_label(old))
    now = None
    if new is not None:
        auto = re.sub(r" \(\d+\)$", "", was) in (source_label(old), "Network: " + old[:48])      # (all were "Network: " once)
        keep = not auto or source_label(old) == source_label(new)                               # (only the password, for example)
        now = name or (was if keep and name is None else source_label(new, {x["label"] for x in items if x["url"] != old}))
    save_custom_inputs([{"label": now, "url": new} if x["url"] == old else x for x in items
                        if x["url"] != old or new is not None])
    return was, now


def is_background(settings, path):
    """Is this file the picture or video behind the cameras in these settings?"""
    return bool(path) and os.path.expanduser(str(settings.get("bg_image") or "").strip()) == path


def follow_source(settings, names, new, change=True):
    """What uses an extra source in one preset: the cameras (1 to 4) and "bg", the background audio. The source is known by its `names`
    (name and path). With `change` they use it under its new name; when it was deleted (None), cameras 2 to 4 and the background audio
    are switched off."""
    used, sound = [], {**settings, **old_background(settings)}
    if sound.get("bg_src") and sound["bg_src"] in names:
        if sound.get("bg_on"):
            used.append("bg")
        if change:
            settings.update({"bg_on": bool(sound.get("bg_on")), "bg_src": new} if new else {"bg_on": False, "bg_src": ""})
    if settings.get("device") in names:
        used.insert(0, 1)
        if change and new:
            settings["device"] = new
    try:
        raw = settings.get("xcams") or "[]"
        rows = json.loads(raw) if isinstance(raw, str) else raw
        mine = [i for i, row in enumerate(rows) if isinstance(row, dict) and row.get("dev") in names]
    except (TypeError, ValueError):
        return used
    for i in mine:
        if rows[i].get("on"):
            used.insert(len(used) - ("bg" in used), i + 2)
        if change:
            rows[i].update({"dev": new} if new else {"on": False, "dev": ""})
    if mine and change:
        settings["xcams"] = json.dumps(rows)
    return used


def detect_ffmpeg_sources():
    """Capture cards and other devices ffmpeg itself can read: [(label, 'dev:<device>:<name>')]."""
    found = []
    for dev in SOURCE_DEVICES[:3]:
        try:
            out = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-sources", dev], capture_output=True,
                                 **TEXT, timeout=8).stdout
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
    out += [(x["label"], "url:" + x["url"]) for x in load_custom_inputs() if not is_audio_file(x["url"])]
    return out


def filter_input(cmd, n, chain):
    """The command with `chain` in front of everything that is done with the picture of input n."""
    out, at = list(cmd), f"[{n}:v]"
    graphs = [k + 1 for k, a in enumerate(out[:-1]) if a == "-filter_complex"]
    if any(at in out[k] for k in graphs):
        for k in graphs:
            out[k] = out[k].replace(at, f"{at}{chain},")
    elif n == 0:
        for k, a in enumerate(cmd[:-1]):
            if a == "-vf":
                out[k + 1] = f"{chain},{out[k + 1]}"
    return out


def even_cameras(cmd):
    """The pictures of a camera on Windows have the time at which they arrive (see _input in systems/windows.py), a few ms sooner or later than
    the next one should. When two of them come into the same 1/30 s, the filter "fps" leaves one out and shows another one twice: of 30 pictures
    per second only 23 could be left. Here each one gets the time that fits the ones before it (0: its time, 1: from one to the next, 2: how
    much it is off). After a pause, and when the camera changes its speed, the time of arrival counts again."""
    if not CAMERAS_UNEVEN:
        return cmd
    n, seg, out = 0, [], cmd
    for a in cmd:
        if a == "-i":
            if "v4l2" in seg:
                rate = float(seg[seg.index("-framerate") + 1]) if "-framerate" in seg else 30
                out = filter_input(out, n, f"setpts='st(2,T-ld(0)-ld(1));st(0,if(eq(N,0)+gt(abs(ld(2)),0.6*ld(1)),max(T,if(N,ld(0)+0.001,T)),ld(0)+ld(1)+0.05*ld(2)));"
                                           f"st(1,if(eq(N,0),{1 / rate:.6f},clip(ld(1)+if(gt(abs(ld(2)),0.6*ld(1)),0.05,0.001)*ld(2),0.002,1)));ld(0)/TB'")
            seg, n = [], n + 1
        seg.append(a)
    return out


def rewrite_inputs(cmd, rates=True, feed=False, most=None):
    """Turn inputs that are not v4l2 devices ('lavfi:...', 'url:...', 'dev:...') into the ffmpeg
    options they need: the camera options in front of them (-f v4l2, -input_format, -video_size,
    -framerate) are dropped or replaced. A network camera or file cannot be opened in another size: filters give it
    the size and, with `rates`, the FPS that were asked for. With `feed` it comes through a SourceFeed, which does that itself (and
    gives not more than `most` pictures per second)."""
    fits = {}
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
            elif feed:  # a network address or a file that can be paused
                info = media_info("url:" + rest, wait=False)
                rate = rate if rates else most if most and info and info["fps"] > most else None
                if "nobuffer" in keep:
                    k = keep.index("nobuffer")
                    del keep[k - 1:k + 1]
                new = keep + ["-f", "matroska", "-i", feed_name(rest, size, rate)]
            else:  # a network address or a file
                chain = source_fit("url:" + rest, size, rate if rates else None)
                if chain:
                    fits[out[:j].count("-i")] = chain
                pre = ["-rtsp_transport", "tcp"] if rest.lower().startswith("rtsp") else []
                if (not is_network(rest) or in_blocks(rest)) and "nobuffer" in keep:
                    k = keep.index("nobuffer")               # (it throws away what was read to find out the format: the start of
                    del keep[k - 1:k + 1]                    # a file, or a whole block)
                if not re.match(r"\w+://", rest):
                    pre = ["-stream_loop", "-1", "-re"]
                elif in_blocks(rest):
                    pre = ["-re"]
                new = keep + pre + ["-i", rest]
            out[j:i + 2] = new
            i = j + len(new)
            continue
        i += 1
    for n, chain in fits.items():
        out = filter_input(out, n, chain)
    return out


FEED = "@feed:"   # in a command: a video file or network camera that comes through a SourceFeed, known when it starts


def feed_name(url, size, rate=None):
    """What stands in a command for a SourceFeed: its picture size, its FPS ("": those of the source) and the address."""
    return f"{FEED}{size}:{rate or ''}:{url}"


class Tape:
    """What a network camera sends while it is not shown: bytes that are added at the end and taken from the start. A little of it waits
    in the memory, more in files without a name, which disappear with the program."""
    PART, MEMORY = 64 * 2 ** 20, 4 * 2 ** 20     # a file that has been read is deleted; what is less than MEMORY is not written
    MOST, SPARE = 4 * 2 ** 30, 2 ** 30           # the most that is kept, and what stays free on the disk

    def __init__(self):
        self.parts, self.size = collections.deque(), 0              # [file, place of reading, its end]
        self.ready, self.ended = threading.Condition(), False

    def add(self, data):
        """Returns False when there is no room for it."""
        with self.ready:
            if self.ended:
                return True
            try:
                if self.size + len(data) > self.MOST or self.size > self.MEMORY and shutil.disk_usage(big_temp_dir()).free < self.SPARE:
                    return False
                if not self.parts or self.parts[-1][2] >= self.PART:
                    self.parts.append([tempfile.SpooledTemporaryFile(self.MEMORY, dir=big_temp_dir()), 0, 0])
                part = self.parts[-1]
                part[0].seek(part[2])
                part[0].write(data)
            except OSError:
                return False
            part[2] += len(data)
            self.size += len(data)
            self.ready.notify_all()
        return True

    def take(self, most=65536):
        """The next bytes. It waits for them; b"" is the end."""
        with self.ready:
            while not self.size and not self.ended:
                self.ready.wait(0.5)
            if not self.size:
                return b""
            part = self.parts[0]
            part[0].seek(part[1])
            data = part[0].read(most)
            part[1] += len(data)
            self.size -= len(data)
            if part[1] >= part[2]:
                self.parts.popleft()[0].close()
            return data

    def end(self):
        """Nothing more comes; what is there can still be taken."""
        with self.ready:
            self.ended = True
            self.ready.notify_all()

    def close(self):
        with self.ready:
            self.ended, self.size = True, 0
            while self.parts:
                self.parts.popleft()[0].close()
            self.ready.notify_all()


class SourceFeed:
    """A video file or network camera on its way to ffmpeg, which cannot pause one of its inputs. An ffmpeg of its own decodes
    the source; its pictures and sound are passed on here, at an even pace, as a Matroska stream in a pipe. While it is
    paused the last picture is repeated, without sound. A file waits meanwhile; a camera goes on, unseen, so that it is
    live when it comes back. With `keep` another ffmpeg gets what the camera sends, as it is, and a Tape is between the two:
    the camera waits too, and is `behind` (seconds) from then on, until go_live. A camera that stops answering keeps its last picture until it can be opened again."""
    SOUND = 48000
    WAIT = 10                                    # seconds to wait for the first picture; then it is black until there is one
    AGAIN = 3                                    # seconds before a source that ended is opened again

    def __init__(self, name, log=None, keep=False):
        size, rate, self.url = name[len(FEED):].split(":", 2)
        self.w, self.h = res_wh(size)
        self.log, self.live = log or (lambda text: None), is_network(self.url)
        self.keep, self.behind, self.again = keep and self.live, 0.0, False       # (again: open it again, as soon as possible)
        self.cam = self.tape = None
        info = media_info("url:" + self.url, wait=False) or {"fps": 30.0, "audio": False}
        self.chain = source_fit("url:" + self.url, size, None)
        own = Fraction(info["fps"]).limit_denominator(1001)
        self.rate = own if not rate or round(own) == int(rate) else Fraction(int(rate))
        self.sound, self.size = bool(info["audio"]), self.w * self.h * 3 // 2
        self.channels = 1 if info.get("mono") else 2          # (as two, one channel would be 3 dB quieter)
        self.second = self.SOUND * 2 * self.channels           # bytes
        self.few = max(4, min(int(self.rate), 96 * 2 ** 20 // self.size))         # pictures that wait here; and when their sound
        self.most = max(self.few, int(self.rate * 1.3) + 1)                       # is not there yet (it can be a second behind in a file)
        self.paused = self.stopped = False
        self.ready, self.dec, self.why = threading.Condition(), None, ""
        self.black = b"\x10" * (self.w * self.h) + b"\x80" * (self.size - self.w * self.h)
        self._open()
        self.link = Link(to_program=True, large=True)              # to the ffmpeg that uses it

    # ---- the source
    def _open(self):
        """Start the ffmpeg that decodes the source, from its beginning (or live)."""
        self.pics, self.pcm, self.took = collections.deque(), bytearray(), 0
        self.late_pics = self.late_pcm = 0       # what was replaced because it was missing, and is left out when it comes
        self.opened, self.no_more, self.behind, self.again = time.monotonic(), False, 0.0, False
        url = self.url
        how = ["-rtsp_transport", "tcp"] if url.lower().startswith("rtsp") else []
        if not self.live:
            how += ["-stream_loop", "-1"]
        elif not in_blocks(url):
            how += ["-use_wallclock_as_timestamps", "1"]
        links = [Link(large=True)] + ([Link()] if self.sound else [])
        chain = ",".join(x for x in (self.chain, f"fps={self.rate.numerator}/{self.rate.denominator}:start_time=0", "format=yuv420p") if x)
        quiet = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error"]
        get = [*quiet, *how, "-i", url, "-map", "0:V:0", *(["-map", "0:a:0"] if self.sound else []), "-c", "copy", "-max_interleave_delta", "500000",
               "-flush_packets", "1", "-f", "nut", "pipe:1"]
        cmd = [*(["ffmpeg", *quiet[2:], "-f", "nut", "-i", "pipe:0"] if self.keep else [*quiet, *how, "-i", url]),
               "-map", "0:V:0", "-vf", chain, "-f", "rawvideo", links[0].address]
        if self.sound:                           # (a file has a few ms without sound where it starts again: see _sound_graph)
            fill = "aresample=async=1:first_pts=0" + ("" if self.live else ":min_hard_comp=0.005")
            cmd += ["-map", "0:a:0", "-af", fill, "-ac", str(self.channels), "-ar", str(self.SOUND), "-f", "s16le", links[1].address]
        try:
            self.cam = subprocess.Popen(get, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **PROGRAM) if self.keep else None
            self.dec = subprocess.Popen(cmd, stdin=subprocess.PIPE if self.keep else subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                        **PROGRAM, **links_for(links))
        except OSError as e:
            self.dec, self.why = None, str(e)
        started(self.dec, links)
        for work, link in zip((self._read_pics, self._read_sound), links):
            threading.Thread(target=work, args=(link.open(0), self.dec), daemon=True).start()
        if self.dec:
            threading.Thread(target=self._read_errors, args=(self.dec, not self.keep), daemon=True).start()
        if self.cam:
            self.tape = Tape()
            threading.Thread(target=self._read_errors, args=(self.cam, True), daemon=True).start()
            threading.Thread(target=self._store, args=(self.cam, self.tape), daemon=True).start()
        if self.cam and self.dec:
            threading.Thread(target=self._give, args=(self.tape, self.dec), daemon=True).start()

    def _read_errors(self, proc, tell):
        for line in proc.stderr:
            if tell:
                self.why = source_error(line.decode("utf-8", "replace"), self.url)

    def _store(self, cam, tape):
        """From the camera to the tape."""
        while data := cam.stdout.read1(65536):
            if not tape.add(data):
                self.log(f"⚠ There is no more room for what {self.label()} sends during its pause. What is there will be shown; then it is live again.")
                cam.kill()
                break
        tape.end()

    def _give(self, tape, dec):
        """From the tape to the ffmpeg that decodes it, as fast as it can take it: it waits while nobody takes its pictures."""
        try:
            while data := tape.take():
                dec.stdin.write(data)
                dec.stdin.flush()
        except (OSError, ValueError):            # it has ended
            pass
        try:
            dec.stdin.close()
        except OSError:
            pass

    def _read_pics(self, f, dec):
        with f:
            while True:
                pic, got = bytearray(self.size), 0
                while got < self.size:
                    n = f.readinto(memoryview(pic)[got:])
                    if not n:
                        return
                    got += n
                with self.ready:
                    if dec is not self.dec:
                        return
                    if self.late_pics:
                        self.late_pics -= 1
                        continue
                    self.pics.append(pic)
                    self.ready.notify_all()
                    while len(self.pics) >= (self.few if self._heard() else self.most) and dec is self.dec and not self.stopped:
                        self.ready.wait(0.5)

    def _read_sound(self, f, dec):
        with f:
            while data := f.read(7680):
                with self.ready:
                    if dec is not self.dec:
                        return
                    if self.late_pcm:
                        cut = min(self.late_pcm, len(data))
                        self.late_pcm, data = self.late_pcm - cut, data[cut:]
                    self.pcm += data
                    self.ready.notify_all()
                    while len(self.pcm) > self.second * 3 and dec is self.dec and not self.stopped:
                        self.ready.wait(0.5)
        with self.ready:
            if dec is self.dec:
                self.no_more = True
                self.ready.notify_all()

    def _bytes(self, n):
        """The bytes of sound that belong to picture n."""
        at = lambda k: k * self.SOUND * self.rate.denominator // self.rate.numerator
        return (at(n + 1) - at(n)) * 2 * self.channels

    def _heard(self):
        """Is there sound for the next picture (or will there be none, as the source has ended)?"""
        return not self.sound or self.no_more or len(self.pcm) >= self._bytes(self.took)

    def _next(self):
        """The next picture of the source with its sound, or None when it has not come yet. (Inside `ready`.)"""
        need = self._bytes(self.took) if self.sound else 0
        if self.pics and (self._heard() or len(self.pics) >= self.most - 1):         # no sound for so long: this part has none
            pic = self.pics.popleft()
        elif not self.pics and self.sound and len(self.pcm) > self.second * 2:       # nor pictures: the last one stays
            pic = None
            self.late_pics += 1
        else:
            return None
        pcm = bytes(self.pcm[:need])
        del self.pcm[:need]
        if len(pcm) < need:
            self.late_pcm += need - len(pcm)
            pcm += bytes(need - len(pcm))
        self.took += 1
        self.ready.notify_all()
        return pic, pcm

    # ---- what ffmpeg gets
    def start(self, zero):
        """ffmpeg runs: pass everything on. `zero` is the time of day that is second 0 of its clock."""
        self.out = self.link.open(0)
        threading.Thread(target=self._work, args=(zero,), daemon=True).start()

    def _send(self, data):
        view = memoryview(data)
        while view:
            view = view[self.out.write(view):]

    def _work(self, zero):
        try:
            self._send(self._head())
            first = self._wait_first()
            if not self.stopped:
                self._run(first, zero)
        except OSError:                          # ffmpeg has ended
            pass
        finally:
            self.stop()
            self.out.close()

    def _wait_first(self):
        end = time.monotonic() + self.WAIT
        with self.ready:
            while not self.stopped and time.monotonic() < end:
                got = self._next()
                if got and got[0]:
                    return got
                if self.dec is None or (self.dec.poll() is not None and not self.pics and time.monotonic() - self.opened > 0.5):
                    break
                self.ready.wait(0.2)
        return None

    def _run(self, first, zero):
        lost = first is None
        if lost:
            self._say_lost("has no picture yet")
        shown, sound = first or (self.black, bytes(self._bytes(0)))
        begin, n, held, clock = time.monotonic(), 0, False, max(0.0, time.time() - zero)
        while not self.stopped:
            self._send_part(clock + float(n / self.rate), shown, sound)
            n += 1
            wait = begin + float(n / self.rate) - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            sound = bytes(self._bytes(n))
            with self.ready:
                paused, got = self.paused, None
                if self.again:
                    self._end()
                    self._open()
                if not paused or not held or (self.live and not self.keep):
                    got = self._next()
                    while self.live and not self.behind and got and not in_blocks(self.url) and len(self.pics) > max(2, float(self.rate) / 2):
                        got = self._next() or got          # it was slow for a moment: back to live
            if self.keep and not got and (paused or self.behind):
                self.behind += float(1 / self.rate)
            if got:
                if lost:
                    lost = False
                    self.log(f"{self.label()} is back.")
                if not held or not paused:
                    shown = got[0] or shown
                    sound = got[1][:len(sound)].ljust(len(sound), b"\0")
                    if paused != held:                      # without a click
                        sound = self._fade(sound, into=held)
            elif not lost and self.dec is not None and self.dec.poll() is not None and not self.pics:
                lost = True
                self._say_lost("stopped: its last picture stays")
            held = paused
            if lost and time.monotonic() - self.opened > self.AGAIN and (self.dec is None or self.dec.poll() is not None):
                with self.ready:
                    if not self.stopped:
                        self._end()
                        self._open()

    def label(self):
        return shorten(hide_password(self.url), 70)

    def _say_lost(self, what):
        self.log(f"⚠ {self.label()} {what}{' (' + self.why + ')' if self.why else ''}. It is tried again until it answers.")

    @staticmethod
    def _fade(pcm, into):
        a = array.array("h", pcm)
        for k, x in enumerate(a):
            a[k] = int(x * (k if into else len(a) - k) / len(a))
        return a.tobytes()

    def pause(self, on):
        self.paused = bool(on)

    def go_live(self):
        """Leave out what is still to be shown. (The last picture stays until the camera has answered.)"""
        self.paused, self.behind, self.again = False, 0.0, self.keep

    def set_keep(self, on):
        if self.live and self.keep != bool(on):
            self.keep, self.again = bool(on), True

    def _end(self):
        """End the programs that get and decode the source."""
        procs, self.dec, self.cam = [p for p in (self.cam, self.dec) if p], None, None
        self.ready.notify_all()
        for p in procs:
            if p.poll() is None:
                p.kill()
        if self.tape:
            self.tape.close()
            self.tape = None
        for p in procs:
            p.wait()

    def stop(self):
        with self.ready:
            self.stopped = True
            self._end()

    def close(self):
        """ffmpeg could not be started."""
        self.stop()
        self.link.close()

    # ---- Matroska: https://www.matroska.org/technical/elements.html
    TICK = 10000                                 # ns: the unit of the times
    OPEN = b"\x01" + b"\xff" * 7                 # an element without a known end

    @staticmethod
    def _el(code, data):
        if isinstance(data, int):
            data = data.to_bytes(8, "big")
        return bytes.fromhex(code) + (1 << 56 | len(data)).to_bytes(8, "big") + data

    def _head(self):
        el = self._el
        tracks = el("ae", el("d7", 1) + el("73c5", 1) + el("83", 1) + el("86", b"V_UNCOMPRESSED") + el("23e383", round(10 ** 9 / self.rate))
                    + el("e0", el("b0", self.w) + el("ba", self.h) + el("2eb524", b"I420")))
        if self.sound:
            tracks += el("ae", el("d7", 2) + el("73c5", 2) + el("83", 2) + el("86", b"A_PCM/INT/LIT")
                         + el("e1", el("b5", struct.pack(">d", self.SOUND)) + el("9f", self.channels) + el("6264", 16)))
        return (el("1a45dfa3", el("4282", b"matroska") + el("4287", 4) + el("4285", 2)) + bytes.fromhex("18538067") + self.OPEN
                + el("1549a966", el("2ad7b1", self.TICK)) + el("1654ae6b", tracks))

    def _send_part(self, when, pic, pcm):
        self._send(bytes.fromhex("1f43b675") + self.OPEN + self._el("e7", round(when * 1e9 / self.TICK))
                   + (self._el("a3", b"\x82\0\0\x80" + pcm) if self.sound else b"")
                   + b"\xa3" + (1 << 56 | self.size + 4).to_bytes(8, "big") + b"\x81\0\0\x80")
        self._send(pic)


def louder(data, percent):
    """Sound (16 bits) with another volume. This runs all the time while something is played: audioop needs far less of the CPU, but
    Python 3.13 and newer do not have it."""
    if audioop:
        return audioop.mul(data, 2, percent / 100)
    x = array.array("h", data)
    return array.array("h", [y * percent // 100 for y in x] if percent <= 100 else [max(-32768, min(32767, y * percent // 100)) for y in x]).tobytes()


class SoundPlayer:
    """Plays sound from a link with ffmpeg (`source`, not buffered). It is always read at once, so a device that stalls or disappears never
    holds up ffmpeg (a recording); what cannot be played in time is left out, so that the sound stays with the picture."""
    RATE, SECOND = 48000, 48000 * 4
    WAIT = 0.25                                  # seconds of sound that may wait here
    KEEP = 1.0                                   # and of a file with its own ffmpeg, see play_file

    def __init__(self, source, device="default", volume=100, delay=0.0, log=None, room=0, steady=False, since=None):
        """`room`: seconds that can come at once, for a file that ffmpeg reads ahead. `steady`: it gives sound as fast as it is
        read, so it is read as fast as it is played, and nothing is left out. `since`: the time of day when it should have begun."""
        self.steady, self.since = steady, since
        self.device, self.volume, self.on, self.log = device, volume, True, log or (lambda text: None)
        self.delay, self.room = max(0.0, delay), room
        self.behind = False                                      # is it the background audio?
        self.gain = 1.0                                          # the volume of a microphone, which can be over 100%
        self.source, self.proc, self.ended, self.dropped = source, None, False, 0
        self.parts, self.size, self.ready = [], 0, threading.Condition()
        for work in (self._read, self._write):
            threading.Thread(target=work, daemon=True).start()

    def _read(self):
        self._add(bytes(int(self.delay * self.RATE) * 4))        # a sound that is held back
        most, left = int((self.WAIT + self.delay + self.room) * self.SECOND), b""
        late = None                                              # bytes to skip
        while True:
            if self.steady:
                with self.ready:
                    while self.size > (self.KEEP + self.delay) * self.SECOND and not self.ended:
                        self.ready.wait(0.1)
            try:
                data = b"" if self.ended else self.source.read(7680)
            except OSError:
                data = b""
            if not data:
                break
            data = left + data
            left, data = data[len(data) - len(data) % 4:], data[:len(data) - len(data) % 4]
            if self.since is not None:
                if late is None:
                    late = max(0, int((time.time() - self.since) * self.RATE) * 4)
                late, data = max(0, late - len(data)), data[late:]
                if not data:
                    continue
            self._add(data, None if self.steady else most)
        self.source.close()
        self.ended = True
        with self.ready:
            self.ready.notify()
        self._end_player()

    def _add(self, data, most=None):
        with self.ready:
            self.parts.append(data)
            self.size += len(data)
            if most and self.size > most:                        # too late already: go on with the newest
                while self.size > most - int(0.15 * self.SECOND) and len(self.parts) > 1:
                    old = self.parts.pop(0)
                    self.size -= len(old)
                    self.dropped += len(old)
            self.ready.notify()

    def set_device(self, device):
        if device != self.device:
            self.device = device
            self._end_player()                                   # (_write starts another one)

    def _end_player(self):
        p = self.proc
        if p and p.poll() is None:
            p.kill()

    def end(self):
        self.ended = True
        with self.ready:
            self.ready.notify_all()
        self._end_player()

    def _write(self):
        told = False
        while not self.ended:
            device = self.device
            self.proc = p = audio_stream(device, self.RATE)
            if self.ended or device != self.device:
                self._end_player()
                continue
            began = time.time()
            while p and not self.ended:
                with self.ready:
                    while not self.parts and not self.ended:
                        self.ready.wait(1)
                    data = self.parts.pop(0) if self.parts else b""
                    self.size -= len(data)
                part = 100 if not data else int(max(0, min(100, int(self.volume))) * self.gain) if self.on else 0
                if part != 100:
                    data = louder(data, part)
                try:
                    p.stdin.write(data)
                except (OSError, ValueError):
                    break
            if p:
                p.kill()
                p.wait()
                try:
                    p.stdin.close()
                except OSError:
                    pass
            if not self.ended and device == self.device:
                if not told:
                    self.log(LogLine("The sound cannot be played on the chosen device. Trying again" + (
                        "." if device == "default" else " on the default one."), "warning"))
                    told = True
                if time.time() - began < 1:
                    time.sleep(1)
                if device == self.device:
                    self.device = "default"


def play_file(path, gain, owner, since=None, **kw):
    """Play a sound file again and again until the process `owner` ends. It has an ffmpeg of its own: that of a preview or recording gives
    such a sound only together with the pictures, and it had gaps whenever they were a little late. None: it could not be started."""
    try:
        p = subprocess.Popen(["ffmpeg", "-v", "error", "-nostdin", "-threads", "1", "-stream_loop", "-1", "-i", path, "-map", "0:a:0", "-af",
                              f"volume={gain:.2f},aresample=async=1:min_hard_comp=0.005", "-ac", "2", "-ar", str(SoundPlayer.RATE), "-f", "s16le", "pipe:1"],
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0, **PROGRAM)
    except OSError:
        return None
    player = SoundPlayer(p.stdout, steady=True, since=since, **kw)

    def watch():
        while owner.poll() is None and not player.ended:
            time.sleep(0.1)
        player.end()
        p.kill()
        p.wait()

    threading.Thread(target=watch, daemon=True).start()
    return player


# ffmpeg works first on the output that is behind the others. The played sound must never be that one, or the pictures wait for it:
# its times (which nobody uses) are an hour ahead.
AHEAD_BY = 3600
AHEAD = f"asetpts=PTS+{AHEAD_BY}/TB"


def input_address(src):
    """The address of an input of a command, also when it is in a list made by from_zero."""
    if str(src).startswith(FEED):
        return str(src)[len(FEED):].split(":", 2)[2]
    if not str(src).startswith("data:text/plain;base64,"):
        return str(src)
    text = base64.b64decode(src.partition(",")[2]).decode()
    return text.split("file '", 1)[1].rstrip("'\n").replace("'\\''", "'")


def from_zero(url):
    """Input options and address that make ffmpeg count the times of a network camera from 0, for a command with -copyts
    (picture and sound together: a list with one entry does that)."""
    text = "ffconcat version 1.0\nfile '" + url.replace("'", "'\\''") + "'\n"
    return (["-f", "concat", "-safe", "0", "-protocol_whitelist", "file,http,https,tcp,tls,crypto,data"],
            "data:text/plain;base64," + base64.b64encode(text.encode()).decode())


CLOCK = "@clock"   # in a command: the moment that is second 0 of the recording, known when it starts


SCREEN = "@screen"   # in a command: the screen that comes through a ScreenFeed, and in the command of that: where its pictures go


def screen_apart(cmd):
    """(the command, the command of the ffmpeg that records only the screen), or (the command, None) when it stays in one: see ScreenFeed.
    The screen keeps the time of day of each picture. When the first thing that is done with it is to make it smaller, that is done there."""
    if cmd.count("-i") < 2 or "x11grab" not in cmd or ffmpeg_number() < SCREEN_APART:
        return cmd, None
    n, first = 0, cmd.index("-hide_banner") + 1
    for i, a in enumerate(cmd):
        if a != "-i":
            continue
        seg = cmd[first:i]
        if "x11grab" in seg:
            break
        n, first = n + 1, i + 2
    else:
        return cmd, None
    kept, grab, k = [], [], 0
    while k < len(seg):
        if seg[k] in ("-f", "-framerate", "-video_size", "-draw_mouse"):
            grab += seg[k:k + 2]
        elif seg[k] in ("-nostdin", "-copyts", "-y"):
            kept.append(seg[k])
            k -= 1
        elif seg[k] not in ("-thread_queue_size", "-fflags"):    # (of no use here; "nobuffer" throws away the first pictures)
            kept += seg[k:k + 2]
        k += 2
    chain, rest = "format=yuv420p", list(cmd[i + 2:])
    for j, a in enumerate(rest):
        m = re.search(rf"\[{n}:v\](scale=\d+:\d+:flags=bilinear)(?:,format=yuv420p)?(,|(?=\[))", str(a))
        if m and rest[j - 1] == "-filter_complex" and str(a).count(f"[{n}:v]") == 1:
            chain, rest[j] = m.group(1) + ",format=yuv420p", a.replace(m.group(0), f"[{n}:v]" + ("" if m.group(2) else "null"))
        elif n == 0 and rest[j - 1] == "-vf" and (m := re.match(r"(scale=\d+:\d+:flags=bilinear)(,|$)", str(a))):
            chain, rest[j] = m.group(1) + ",format=yuv420p", a[m.end():] or "null"
    alone = ["ffmpeg", "-hide_banner", "-nostdin", "-nostats", "-loglevel", "warning", "-copyts", *grab, "-i", cmd[i + 1], "-vf", chain, "-fps_mode", "passthrough",
             "-enc_time_base", "1:1000000", "-c:v", "rawvideo", "-f", "nut", "-flush_packets", "1", SCREEN]
    return [*cmd[:first], *kept, "-f", "nut", "-i", SCREEN, *rest], alone


class ScreenFeed:
    """The screen on its way to ffmpeg, from an ffmpeg of its own. ffmpeg 7 and newer let only the input run that they wait
    for. Cameras and microphones keep their data meanwhile, but a screen that is not asked loses its pictures: with a camera that is half a
    second late, 3 per second were left. Here they wait for their turn, with the time of day of each. (With ffmpeg 6 on Linux it is not needed.)"""
    SECONDS = 2                                  # what waits here at most: if ffmpeg is too slow, the screen has to wait after all

    def __init__(self, cmd, log=None):
        self.cmd, self.log, self.url = cmd, log or (lambda text: None), None
        value = lambda name: cmd[cmd.index(name) + 1]
        w, h = res_wh(value("-video_size"))
        m = re.match(r"scale=(\d+):(\d+)", value("-vf"))
        w, h = (int(m.group(1)), int(m.group(2))) if m else (w, h)
        self.most = max(4, int(value("-framerate")) * self.SECONDS) * w * h * 3 // 2
        self.ready, self.waiting, self.size, self.ended = threading.Condition(), collections.deque(), 0, False
        self.paused, self.stopped, self.behind = False, False, 0     # (a screen is not paused)
        self.dec = None
        self.link = Link(to_program=True, large=True)              # to the ffmpeg that uses it

    def start(self, _zero=None):
        """ffmpeg runs: record the screen for it."""
        out, came = self.link.open(0), Link(large=True)
        try:
            self.dec = subprocess.Popen(native([came.address if a == SCREEN else a for a in self.cmd]), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.PIPE, **PROGRAM, **links_for([came]))
        except OSError as e:
            self.log(LogLine(f"The screen: {e}", "error"))
        started(self.dec, [came])
        threading.Thread(target=self._read, args=(came.open(0),), daemon=True).start()
        threading.Thread(target=self._write, args=(out,), daemon=True).start()
        if self.dec:
            threading.Thread(target=self._read_errors, args=(self.dec,), daemon=True).start()

    def _read_errors(self, dec):
        for raw in dec.stderr:
            line = raw.decode("utf-8", "replace").strip()
            if line and not self.stopped:
                self.log(LogLine("screen: " + line, "tool"))

    def _read(self, f):
        room = bytearray(2 ** 20)
        with f:
            while n := f.readinto(room):
                with self.ready:
                    self.waiting.append(room[:n])
                    self.size += n
                    self.ready.notify_all()
                    while self.size > self.most and not self.stopped:
                        self.ready.wait(0.5)
                    if self.stopped:
                        break
        with self.ready:
            self.ended = True
            self.ready.notify_all()

    def _write(self, out):
        try:
            while True:
                with self.ready:
                    while not self.waiting and not self.ended and not self.stopped:
                        self.ready.wait(0.5)
                    if self.stopped or not self.waiting:
                        break
                    data = self.waiting.popleft()
                    self.size -= len(data)
                    self.ready.notify_all()
                view = memoryview(data)
                while view:
                    view = view[out.write(view):]
        except OSError:                          # ffmpeg has ended
            pass
        finally:
            self.stop()
            try:
                out.close()
            except OSError:
                pass

    def stop(self):
        with self.ready:
            self.stopped = True
            dec, self.dec = self.dec, None
            self.ready.notify_all()
        if dec:
            if dec.poll() is None:
                dec.kill()
            dec.wait()

    def close(self):
        """ffmpeg could not be started."""
        self.stop()
        self.link.close()


def one_clock(cmd, delays=()):
    """Put the inputs of a recording on one clock. Cameras, microphones and X11 screens give every frame the
    time of day; without this, ffmpeg starts each of them at 0, although they open one after the other.
    `delays` are seconds to hold back each input, for a command that does not have them yet.
    Returns (command, {number of the input: its source}); see set_clock."""
    out, seg, timed, n = [], [], {}, 0
    head = cmd.index("-hide_banner") + 1
    i = head
    while i < len(cmd):
        if cmd[i] != "-i":
            if cmd[i] in ("-filter_complex", "-map", "-af", "-vf"):   # the inputs end here
                break
            seg.append(cmd[i])
            i += 1
            continue
        src = str(cmd[i + 1])
        fmt = seg[seg.index("-f") + 1] if "-f" in seg else ""
        real = fmt in ("v4l2", "pulse", "x11grab") or "-use_wallclock_as_timestamps" in seg
        paced = not real and not fmt and "-re" in seg and is_network(src)         # see in_blocks
        if paced:
            opts, src = from_zero(src)
            seg += opts
        if not real and not paced and "-stream_loop" not in seg and not src.startswith(FEED) and ("://" in src or fmt in SOURCE_DEVICES):
            seg += ["-use_wallclock_as_timestamps", "1"]              # it has a time of its own: use the arrival
            real = True
        more = delays[n] if n < len(delays) else 0.0
        if "-stream_loop" in seg:
            # A file keeps its own times, from second 0. (With the time of day, ffmpeg adds the length of the file to it at
            # every repeat: the clock jumped ahead and the other sources waited for it, up to that long.)
            more -= (media_info("url:" + src) or sound_info(src) or {"start": 0})["start"]
            if "-itsoffset" in seg:
                k = seg.index("-itsoffset")
                more += float(seg[k + 1])
                del seg[k:k + 2]
        if abs(more) > 0.0005 and not real:
            seg += ["-itsoffset", f"{more:.3f}"]
        if real:
            held = more
            if "-itsoffset" in seg:
                k = seg.index("-itsoffset")
                held += float(seg[k + 1])
                del seg[k:k + 2]
            seg += ["-itsoffset", f"{CLOCK}{held:+.3f}"]
            if fmt == "v4l2" and "-ts" not in seg:
                seg += ["-ts", "mono2abs"]
            timed[n] = src
        out += seg + ["-i", src]
        seg, n = [], n + 1
        i += 2
    return cmd[:head] + ["-copyts"] + out + seg + cmd[i:], timed


HEAD_START = 0.5  # seconds that ffmpeg is ahead when it reads a file with -re
READ_AHEAD = 6    # seconds. (With more, all that a live camera has is read, and at the end ffmpeg waits for its next part.)


STILL_NOTE = ("A video in full screen will be a still picture in the recording. This is an error of GNOME before version 50.5. "
              "The extension \"Disable unredirect fullscreen windows\" prevents it.")
STILL_HELP = "https://extensions.gnome.org/extension/1873/disable-unredirect-fullscreen-windows/"


class LogLine(str):
    """A message for the log that knows what it is: "error", "warning", "command", "tool" (what ffmpeg or GStreamer says) or ""."""

    def __new__(cls, text, kind=""):
        self = super().__new__(cls, text)
        self.kind = kind
        return self


def log_line(text):
    """The message as a LogLine. One that does not say what it is, is known by its sign."""
    if isinstance(text, LogLine):
        return text
    text = str(text)
    first = text.lstrip()[:2]
    return LogLine(text, "command" if first == "$ " else "warning" if "⚠" in text else "error" if "✖" in text else "")


# With this, ffmpeg colors its messages as in a terminal of 16 colors: warnings yellow (33), errors red (31).
FFMPEG_COLORS = {"AV_LOG_FORCE_COLOR": "1", "TERM": "xterm"}
COLOR_CODE = re.compile(r"\x1b\[[\d;]*m")
FFMPEG_NAME = re.compile(r"\x1b\[[\d;]*m(\[[^\]]*\] )\x1b\[0m")      # [the part of ffmpeg that speaks], in a color of its own


def ffmpeg_env():
    env = dict(os.environ, **FFMPEG_COLORS)
    env.pop("NO_COLOR", None)
    env.pop("AV_LOG_FORCE_NOCOLOR", None)
    return env


def ffmpeg_line(raw):
    """What ffmpeg wrote (bytes) as a LogLine without the colors, or None for nothing."""
    text = FFMPEG_NAME.sub(r"\1", raw.decode("utf-8", "replace"))
    colors = re.findall(r"\x1b\[\d;(\d+)m", text)
    text = COLOR_CODE.sub("", text)
    return LogLine(text, "error" if "31" in colors else "warning" if "33" in colors else "tool") if text.strip() else None


@functools.lru_cache(None)
def ffmpeg_in_use():
    """For the log: the version of ffmpeg and where it comes from."""
    path, bundle = shutil.which("ffmpeg"), os.environ.get("FFREC_BUNDLE")
    if not path:
        return "ffmpeg was not found."
    try:
        out = subprocess.run([path, "-version"], capture_output=True, **TEXT, timeout=10).stdout.split()
    except (OSError, subprocess.SubprocessError):
        out = []
    version = out[2] if out[:2] == ["ffmpeg", "version"] and len(out) > 2 else "of an unknown version"
    if bundle and path.startswith(bundle.rstrip("/") + "/"):
        asked = os.environ.get("FFREC_USE_SYSTEM_TOOLS", "0") not in ("", "0")
        return f"ffmpeg {version}, of the AppImage" + (". (FFREC_USE_SYSTEM_TOOLS is set, but this computer does not have both ffmpeg and ffprobe.)" if asked else "")
    return f"ffmpeg {version}, of this computer ({os.readlink(path) if bundle and os.path.islink(path) else path})"


@functools.lru_cache(None)
def ffmpeg_number():
    """8 for ffmpeg 8.1.4. One without a number was compiled from the newest source code: 99."""
    m = re.match(r"ffmpeg n?(\d+)\.", ffmpeg_in_use())
    return int(m.group(1)) if m else 99


@functools.lru_cache(None)
def can_read_ahead(option="readrate_initial_burst"):
    """ffmpeg 6.1 and newer can. (readrate_catchup: ffmpeg 8.)"""
    try:
        return option in subprocess.run(["ffmpeg", "-hide_banner", "-h", "long"], capture_output=True, **TEXT, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return False


def read_ahead(cmd):
    """For a recording, after one_clock: files and network cameras that are played at their own pace count from second 0, but
    their first picture comes when ffmpeg has opened all the sources, seconds later. The whole recording was that late, up
    to its end. Now their first seconds are read at once, which also covers a short break of the network."""
    if "-re" not in cmd or not can_read_ahead():
        return cmd
    out = []
    for a in cmd:
        out += ["-readrate", "1", "-readrate_initial_burst", str(READ_AHEAD)] if a == "-re" else [a]
    return out


def catch_up(cmd):
    """For sound that is played: when ffmpeg was busy for a moment, it reads the files faster until it is in time again. ffmpeg 8 does
    that with only 5% more speed if it is not told otherwise (older versions as fast as they can): the player had nothing for seconds."""
    if not can_read_ahead("readrate_catchup"):
        return cmd
    return [b for a in cmd for b in ([a, "-readrate_catchup", "4"] if a == "-re" else [a])]


def set_clock(cmd, t0):
    """The command of one_clock with t0 (the time of day) as second 0."""
    return [f"{float(a[len(CLOCK):]) - t0:.6f}" if str(a).startswith(CLOCK) else str(a).replace(CLOCK, f"{t0:.6f}") for a in cmd]


def files_live(cmd, delays=()):
    """For the preview, after one_clock: a file starts when its first picture arrives. It is at second 0 otherwise, but
    ffmpeg opens the cameras first, and all the others would be shown that much later."""
    n, seg, out = 0, [], cmd
    for a in cmd:
        if a == "-i":
            if "-stream_loop" in seg or "concat" in seg:
                hold = delays[n] if n < len(delays) else 0.0
                out = filter_input(out, n, f"setpts='st(0,if(eq(N,0),(RTCTIME/1000000-{CLOCK}+{hold:.3f})/TB-PTS,ld(0)));PTS+ld(0)'")
            seg, n = [], n + 1
        seg.append(a)
    return out


def natural_key(text):
    """Alphabetical order that ignores case and puts 'Cam 2' before 'Cam 10'."""
    return [int(t) if t.isdigit() else t.casefold() for t in re.split(r"(\d+)", str(text))]


def sorted_devices(pairs):
    """[(label, path)] in alphabetical order of the label (cameras and microphones lists)."""
    return sorted(pairs, key=lambda p: natural_key(p[0]))


CAMERA_PREFIX = "Camera: "                       # so that the real cameras stay together in the lists, like "File: " and "Network: "


def list_cameras():
    return [(CAMERA_PREFIX + label, path) for label, path in _list_v4l2_cameras()] + list_extra_inputs()


def plain_camera(label):
    """The name of a camera where it is already said that it is one."""
    return str(label or "").removeprefix(CAMERA_PREFIX)


def plain_source(label):
    """The name of a network camera or file where it is already said that it is one."""
    return re.sub(r"^(Network|File): ", "", str(label or ""))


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
        r = subprocess.run(cmd, capture_output=True, **TEXT, timeout=600)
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
                            "-f", "null", "-"], capture_output=True, **TEXT, timeout=30)
    except Exception:
        return None
    m = re.search(r"All:([\d.]+)", r.stderr)
    return float(m.group(1)) if m else None


def shorten(text, n=70):
    """Shorten a long file name in the middle, keeping the start and the extension."""
    if len(text) <= n:
        return text
    head = n // 2 - 1
    return text[:head] + "…" + text[-(n - head - 1):]


def match_label(current, mapping, default_label):
    """Map a saved or previous value (a label, a device path or a source name) to a label."""
    if current in mapping:
        return current
    for label, value in mapping.items():
        if value == current:
            return label
    if f"{CAMERA_PREFIX}{current}" in mapping:       # saved up to v1.66.0
        return f"{CAMERA_PREFIX}{current}"
    return default_label


IMAGE_CTRLS = [("brightness", "Brightness"), ("contrast", "Contrast"),
               ("saturation", "Saturation"), ("hue", "Hue"), ("gamma", "Gamma"),
               ("gain", "Gain"), ("sharpness", "Sharpness")]
WB_AUTO_NAMES = ("white_balance_automatic", "white_balance_temperature_auto")
WB_TEMP = "white_balance_temperature"


def res_wh(res):
    try:
        w, h = (int(x) for x in res.split("x"))
        return w, h
    except ValueError:
        return None


def zoom_crop(z, px=0.0, py=0.0):
    """ffmpeg crop filter keeping 1/z of the picture ('' when there is no zoom).
    px/py move the kept area: -1 = against the left/top edge, 0 = center, 1 = right/bottom."""
    if z <= 1.001:
        return ""
    fx = (max(-1.0, min(1.0, px)) + 1) / 2
    fy = (max(-1.0, min(1.0, py)) + 1) / 2
    return (f"crop=trunc(iw/{z:.3f}/2)*2:trunc(ih/{z:.3f}/2)*2:"
            f"trunc((iw-ow)*{fx:.4f}/2)*2:trunc((ih-oh)*{fy:.4f}/2)*2")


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
STILL_FPS = 10            # at which a screen is read for one picture of it
TEST_SECONDS = 5          # length of the camera test


def preview_size(res, box=PREVIEW_MAX):
    """Even-sized (w, h) that fits the box and keeps the aspect ratio of `res`."""
    try:
        w, h = (int(x) for x in res.split("x"))
    except ValueError:
        return box
    scale = min(box[0] / w, box[1] / h, 1.0)  # never larger than the picture itself
    return max(2, int(w * scale) // 2 * 2), max(2, int(h * scale) // 2 * 2)


def preview_rates(modes, res):
    """The rates a camera can give to a preview of resolution `res`, highest first: those of `res` and of the modes
    of the same shape that pick_preview_mode can use instead."""
    wh, out = res_wh(res), set(modes.get(res, ()))
    for size, fps_list in modes.items():
        mw, mh = res_wh(size)
        if wh and mw * wh[1] == mh * wh[0] and mw >= 640:
            out.update(fps_list)
    return sorted(out, reverse=True)


def pick_preview_mode(modes, res, fps, want_w=640):
    """Camera mode for the live preview: one with the same aspect ratio as the selected one (same field of view) that is fast enough for `fps`.
    Of these, the smallest that is at least as wide as the picture shown (want_w, and 640 at least), so a big preview area gets the
    detail it can show."""
    same = [(-min(max(modes[m]), fps), res_wh(m)[0] < min(want_w, (res_wh(res) or (want_w,))[0]), res_wh(m)[0], m) for m in modes
            if preview_rates({m: modes[m]}, res)]
    if not same:
        return res, fps
    size = min(same)[3]
    fast = [f for f in modes[size] if f >= fps] or [max(modes[size])]
    return size, min(fast, key=lambda f: abs(f - 30))


def screen_sizes(w, h):
    """Output sizes offered for a screen of w x h: the real size and smaller ones of the same shape."""
    sizes = [f"{w - w % 2}x{h - h % 2}"]
    for ow in (3840, 2560, 1920, 1600, 1280, 1024, 854):
        if ow < w:
            oh = int(round(ow * h / w))
            oh -= oh % 2
            sizes.append(f"{ow}x{oh}")
    return list(dict.fromkeys(sizes))


AREA_MIN = 128            # pixels: smaller pictures are refused by some hardware encoders


def fit_area(rect, W, H, ratio=None):
    """(x, y, w, h) made to fit a screen of W x H: inside it, not too small, with a width in 8s (Wayland frames need
    that) and the rest even. `ratio` = w / h, when the shape is fixed."""
    x, y, w, h = (int(round(float(v))) for v in rect)
    w, h = max(AREA_MIN, min(W, w)), max(AREA_MIN, min(H, h))
    if ratio:
        w = max(w, AREA_MIN * ratio)
        w = min(w, W, H * ratio)
        h = w / ratio
    w = max(8, int(w) // 8 * 8)
    h = max(2, min(H, int(round(w / ratio)) if ratio else int(h)) // 2 * 2)
    return max(0, min(W - w, x)) // 2 * 2, max(0, min(H - h, y)) // 2 * 2, w, h


def read_area(text):
    """The setting "area" as four numbers, or None."""
    m = re.fullmatch(r"(\d+),(\d+),(\d+),(\d+)", str(text or ""))
    return tuple(int(v) for v in m.groups()) if m else None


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
    three small cells share the other 1/5. In the last table all four have the same size: Camera 1 top left, 2 top right,
    3 bottom left, 4 bottom right."""
    m = W * max(0, min(20, margin_pct)) / 100.0
    g = W * max(0, min(10, gap_pct)) / 100.0
    tx, ty, tw, th = m, m, W - 2 * m, H - 2 * m
    if arr == BG_ARRANGEMENTS[0] or arr not in BG_ARRANGEMENTS:
        return [(tx, ty, tw, th)]
    if arr == BG_ARRANGEMENTS[5]:
        cw, ch = (tw - g) / 2, (th - g) / 2
        return [(tx + c * (cw + g), ty + r * (ch + g), cw, ch) for r in (0, 1) for c in (0, 1)]
    if arr in BG_ARRANGEMENTS[1:3]:  # a column of three cells at the side
        mw, sw, sh = tw * 0.8 - g / 2, tw * 0.2 - g / 2, (th - 2 * g) / 3
        mx, sx = (tx, tx + mw + g) if arr == BG_ARRANGEMENTS[1] else (tx + sw + g, tx)
        return [(mx, ty, mw, th)] + [(sx, ty + j * (sh + g), sw, sh) for j in range(3)]
    mh, sh, sw = th * 0.8 - g / 2, th * 0.2 - g / 2, (tw - 2 * g) / 3  # a row of three cells
    my, sy = (ty + sh + g, ty) if arr == BG_ARRANGEMENTS[3] else (ty, ty + mh + g)
    return [(tx, my, tw, mh)] + [(tx + j * (sw + g), sy, sw, sh) for j in range(3)]


def bg_cells(arr, W, H, margin_pct, gap_pct, ids):
    """The cell of bg_slots for each camera in use (`ids`: 0 = Camera 1), or None. Every camera has its own, also when another one is not in
    use. Only the table with one cell shows the first camera that is in use."""
    slots = bg_slots(arr, W, H, margin_pct, gap_pct)
    if len(slots) == 1:
        return slots + [None] * (len(ids) - 1)
    return [slots[i] for i in ids]


def layout_cells(layout, W, H, n, positions=None, pip_n=3, bg=None, ids=()):
    """(w, h) of the cell of each of the n pictures, inside a canvas of W x H. `ids`: the numbers of their cameras (0 = Camera 1)."""
    if layout == LAYOUT_BG:
        arr, mg, gp = (bg or (BG_ARRANGEMENTS[1], 4, 1))[:3]
        return [(_even(c[2]), _even(c[3])) if c else (2, 2) for c in bg_cells(arr, W, H, mg, gp, ids or range(n))]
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


def shape_masks(label, shape, w, h, t, fps, colour, alpha=1.0, corner=18):
    """Filter chains making the pictures [p] shaped: the cut-out and the outline are drawn once and
    repeated (a mask is the same in every frame). Returns (chains, name of the shaped picture)."""
    sdf = shape_sdf(shape, w, h, corner)
    src = f"nullsrc=s={w}x{h}:r={fps},trim=end_frame=1,format=gray"
    rep = f"loop=-1:1,setpts=N/{fps}/TB"
    ch = [f"{src},geq=lum='255*clip(0.5-{sdf},0,1)',{rep}[m{label}]",
          f"[p{label}][m{label}]alphamerge[q{label}]"]
    if t <= 0 or alpha <= 0:                     # no box: only the cut-out
        return ch, f"q{label}"
    ring = f"255*{alpha}*clip(0.5-{sdf},0,1)*(1-clip(0.5-({sdf}+{t}),0,1))"
    ch += [f"{src},geq=lum='{ring}',{rep}[r{label}]",
           f"color=c=0x{colour}:s={w}x{h}:r={fps},format=yuv420p[k{label}]",
           f"[k{label}][r{label}]alphamerge[g{label}]",
           f"[q{label}][g{label}]overlay=format=auto[s{label}]"]
    return ch, f"s{label}"


_FRAMES = {}              # path -> (stamp, what frame_look found)
FRAME_MOST = 1920         # pixels: a larger frame is looked at in this size


def frame_look(path):
    """A picture frame: {"size": (w, h), "box": the opening as parts of it (left, top, right, bottom), "mask": the file that says
    where the camera is seen, "error": why it cannot be used}. Kept until the file changes."""
    out = {"size": (0, 0), "box": (0, 0, 1, 1), "mask": "", "error": ""}
    path = os.path.expanduser(str(path).strip())
    if not path:
        return {**out, "error": "Choose the picture of a frame."}
    try:
        st = os.stat(path)
    except OSError:
        return {**out, "error": "The file was not found."}
    stamp = (st.st_mtime_ns, st.st_size)
    with _ANIMATION_LOCK:
        known, found = _FRAMES.get(path, (None, None))
        if known != stamp or (found["mask"] and not os.path.exists(found["mask"])):
            try:
                found = {**out, **_read_frame(path, stamp)}
            except (OSError, ValueError, subprocess.SubprocessError) as e:
                found = {**out, "error": f"This file cannot be read ({e.__class__.__name__})."}
            _FRAMES[path] = stamp, found
        return found


def _read_frame(path, stamp):
    import hashlib
    if _file_kind(path) == "webp":
        return {"error": NO_WEBP}
    size = image_size(path)
    if not size or not min(size):
        return {"error": "ffmpeg finds no picture in this file."}
    k = min(1.0, FRAME_MOST / max(size))
    w, h = max(2, round(size[0] * k)), max(2, round(size[1] * k))
    alpha = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", path, "-frames:v", "1", "-vf", f"scale={w}:{h},format=rgba,alphaextract",
                            "-f", "rawvideo", "-pix_fmt", "gray", "pipe:1"], capture_output=True, timeout=30, **PROGRAM).stdout
    if len(alpha) < w * h:
        return {"error": "ffmpeg finds no picture in this file."}
    # The opening is what is transparent and does not reach the edge of the picture. Its soft edge belongs to it, so everything that
    # is not solid is looked at first; a frame that is nowhere solid needs a lower limit, or the opening and the outside are one.
    for limit in (255, 192, 128, 64):
        outside, inside = _openings(alpha, w, h, limit)
        if inside:
            break
    else:
        return {"error": "This picture has no transparent opening with the frame all around it. Use a PNG with one."
                if min(alpha) < 128 else "This picture has no transparent part for the camera. Use a PNG with a transparent opening."}
    # a little under the frame too, so that nothing shows between the two when they are made smaller
    more, mask = max(2, round(max(w, h) / 300)), bytearray(w * h)
    for y, a, b in inside:
        a, b = max(0, a - more), min(w, b + more)
        for row in range(max(0, y - more), min(h, y + more + 1)):
            mask[row * w + a:row * w + b] = b"\xff" * (b - a)
    for y, a, b in outside:
        mask[y * w + a:y * w + b] = bytes(b - a)
    d = user_temp_dir("frames")
    os.makedirs(d, exist_ok=True)
    out = os.path.join(d, hashlib.sha1(f"{os.path.abspath(path)} {stamp}".encode("utf-8", "surrogateescape")).hexdigest()[:16] + ".pgm")
    with open(f"{out}.{os.getpid()}", "wb") as fh:
        fh.write(b"P5 %d %d 255\n" % (w, h) + mask)
    os.replace(f"{out}.{os.getpid()}", out)
    return {"size": size, "mask": out, "box": (max(0, min(a for _y, a, _b in inside) - more) / w, max(0, min(y for y, _a, _b in inside) - more) / h,
                                               min(w, max(b for _y, _a, b in inside) + more) / w, min(h, max(y for y, _a, _b in inside) + 1 + more) / h)}


def _openings(alpha, w, h, limit):
    """The parts of a picture with less than `limit` of opacity, as rows (y, from, to): (those that reach its edge, the openings)."""
    low = alpha.translate(bytes(a < limit for a in range(256)))
    clear = alpha.translate(bytes(a < 128 for a in range(256)))
    runs, boss, above = [], [], []

    def leader(i):
        while boss[i] != i:
            boss[i] = boss[boss[i]]
            i = boss[i]
        return i
    for y in range(h):
        row, k = [], 0
        for m in re.finditer(b"\x01+", low[y * w:(y + 1) * w]):
            a, b = m.span()
            n = len(runs)
            runs.append((y, a, b))
            boss.append(n)
            row.append(n)
            while k < len(above) and runs[above[k]][2] <= a:
                k += 1
            j = k
            while j < len(above) and runs[above[j]][1] < b:
                boss[leader(above[j])] = leader(n)
                j += 1
        above = row
    area, edge = {}, set()
    for i, (y, a, b) in enumerate(runs):
        t = leader(i)
        area[t] = area.get(t, 0) + clear.count(1, y * w + a, y * w + b)
        if y in (0, h - 1) or a == 0 or b == w:
            edge.add(t)
    most = max((n for t, n in area.items() if t not in edge), default=0)
    if most < w * h / 100:
        most = 0
    good = {t for t, n in area.items() if t not in edge and most and n >= most / 50}      # (not the small holes of an ornament)
    return [r for i, r in enumerate(runs) if leader(i) in edge], [r for i, r in enumerate(runs) if leader(i) in good]


def frame_chains(label, source, parts, path, cw, ch, fps):
    """Filter chains that put the picture [source] (first `parts`, a list of filters) into the opening of a picture frame, as large as fits
    into cw x ch: its edges are cut when the opening has other proportions. Returns (chains, name of the result, (w, h)); outside the frame it is transparent."""
    look = frame_look(path)
    fw, fh = look["size"]
    k = min(cw / fw, ch / fh)
    w, h = max(2, min(_even(fw * k), _even(cw))), max(2, min(_even(fh * k), _even(ch)))
    x0, y0, x1, y1 = look["box"]
    x, y = int(x0 * w) // 2 * 2, int(y0 * h) // 2 * 2
    bw, bh = max(2, min(w - x, math.ceil((x1 * w - x) / 2) * 2)), max(2, min(h - y, math.ceil((y1 * h - y) / 2) * 2))
    rep = f"trim=end_frame=1,loop=-1:1,setpts=N/{fps}/TB"
    parts = parts + [f"scale={bw}:{bh}:force_original_aspect_ratio=increase", f"crop={bw}:{bh}", f"pad={w}:{h}:{x}:{y}:black", "format=yuv420p", "setsar=1"]
    return [f"[{source}]" + ",".join(parts) + f"[p{label}]",
            f"movie={_fpath(look['mask'])},scale={w}:{h},format=gray,setsar=1,{rep}[m{label}]",
            f"[p{label}][m{label}]alphamerge=shortest=1[q{label}]",
            f"movie={_fpath(os.path.expanduser(str(path).strip()))},scale={w}:{h},format=rgba,setsar=1,{rep}[g{label}]",
            f"[q{label}][g{label}]overlay=format=auto:shortest=1[s{label}]"], f"s{label}", (w, h)


def _place(start, room, side, move, free):
    """Where the overlay filter puts a picture, in one direction (`side`: "w" or "h"): inside its place, which begins at `start` and is `room`
    long, moved by the fraction `move` (-1..1) of what is left there; with `free`, of the way to the edge of the video."""
    if not free or not move:
        at = f"{start:.2f}+({room:.2f}-{side})*{(1 + move) / 2:.4f}"
    else:
        middle = f"({start:.2f}+({room:.2f}-{side})*0.5)"
        at = f"{middle}*{1 + move:.4f}" if move < 0 else f"{middle}*{1 - move:.4f}+(main_{side}-{side})*{move:.4f}"
    return f"min(max(0\\,{at})\\,main_{side}-{side})"


def layout_stack(layout, n, cells, W, H, positions=None, fps=30, grid=3, offsets=None, bg=None, ids=(), free=False):
    """Filter text that joins the pictures [c0]..[c{n-1}] into [m0]; `ids` are the numbers of their cameras (0 = Camera 1). bg: (arrangement, margin %,
    gap %, number of the input that holds the background picture or None) for LAYOUT_BG. free: `offsets` can move a picture out of its place."""
    ins = "".join(f"[c{i}]" for i in range(n))
    if layout == LAYOUT_BG:
        arr, mg, gp, idx, *video = bg or (BG_ARRANGEMENTS[1], 4, 1, None)
        out = []
        if idx is None:
            out.append(f"color=c=black:s={_even(W)}x{_even(H)}:r={fps}[bg]")
        elif video and video[0]:                # a video: made as large as needed to cover everything, and cut
            vw, vh = video[0]
            k = max(_even(W) / vw, _even(H) / vh)
            out.append(f"[{idx}:v]fps={fps},scale={max(_even(W), _even(math.ceil(vw * k)))}:{max(_even(H), _even(math.ceil(vh * k)))},"
                       f"crop={_even(W)}:{_even(H)},format=yuv420p,setsar=1[bg]")
        else:  # a still picture: one frame, on black, which gives it the FPS and repeats it. (With the loop filter the
            # recording did not end at Stop with ffmpeg 8.)
            out.append(f"[{idx}:v]scale={_even(W)}:{_even(H)}:force_original_aspect_ratio=increase,"
                       f"crop={_even(W)}:{_even(H)},format=yuv420p,setsar=1[pic]")
            out.append(f"color=c=black:s={_even(W)}x{_even(H)}:r={fps}[base]")
            out.append("[base][pic]overlay[bg]")
        slots = bg_cells(arr, W, H, mg, gp, ids or range(n))
        cur = "bg"
        used = [i for i in range(n) if slots[i]]
        for i in range(n):
            if not slots[i]:  # this camera has no cell in this table
                out.append(f"[c{i}]nullsink")
        for j, i in enumerate(used):
            x0, y0, cw_, ch_ = slots[i]
            dst = "m0" if j == len(used) - 1 else f"o{j}"
            fx, fy = offsets[i] if offsets else (0.0, 0.0)
            out.append(f"[{cur}][c{i}]overlay=x={_place(x0, cw_, 'w', fx, free)}:y={_place(y0, ch_, 'h', fy, free)}[{dst}]")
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
            # the picture is smaller than its place: centered in it, or moved by the user's
            # fraction (-1..1) of the room it has there, so it never leaves its place
            fx, fy = offsets[i] if offsets else (0.0, 0.0)
            out.append(f"[{cur}][c{i}]overlay=x={_place(x0, cw_, 'w', fx, free)}:y={_place(y0, ch_, 'h', fy, free)}[{dst}]")
            cur = dst
        return ";".join(out)
    if layout == LAYOUT_STACK:
        return f"{ins}vstack=inputs={n}[m0]"
    if layout == LAYOUT_GRID and n > 2:
        pos = "0_0|w0_0|0_h0|w0_h0".split("|")[:n]
        return f"{ins}xstack=inputs={n}:layout={'|'.join(pos)}:fill=black[m0]"
    return f"{ins}hstack=inputs={n}[m0]"


def pick_mode_for(modes, cell, wanted=None, wanted_fps=None, fps=30, whole=False):
    """(size, fps) of a camera mode. `wanted` / `wanted_fps` are the user's own choice (anything
    else, or 'Auto', lets the program choose): the smallest mode that is not enlarged to fill its cell in the joined
    picture and is fast enough. (Many cameras have only 5 or 10 fps in some sizes.) `whole`: the camera is also saved by
    itself, so at least 1280 wide (not the biggest one, because several cameras on one USB controller share its bandwidth)."""
    if not modes:
        modes = DEFAULT_MODES
    try:
        own = int(wanted_fps)
    except (TypeError, ValueError):
        own = None
    if wanted in modes:
        rates = modes[wanted]
        return wanted, own if own in rates else min(rates, key=lambda f: abs(f - fps))
    goal = own or fps

    def area(size):
        w, h = res_wh(size)
        return w * h

    def fills(size):                                 # no upscaling
        w, h = res_wh(size)
        return (w >= cell[0] or h >= cell[1]) and (w >= 1280 or not whole)
    big = [s for s in modes if fills(s)]
    fluid = min(goal, 24)                            # (a bit enlarged is better than jerky, but 30 fps instead of 60 is not jerky)
    size = (min((s for s in big if own in modes[s]), key=area, default=None)
            or max((s for s in modes if own in modes[s]), key=area, default=None)
            or min((s for s in big if max(modes[s]) >= goal), key=area, default=None)
            or min((s for s in big if max(modes[s]) >= fluid), key=area, default=None)
            or max((s for s in modes if max(modes[s]) >= fluid), key=area, default=None)
            or min(big, key=area, default=None) or next(iter(modes)))
    return size, min(modes[size], key=lambda f: abs(f - goal))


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
    for pattern, msg in KNOWN_ERRORS:            # those of this system
        if re.search(pattern, t):
            return msg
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
                elif not mic and not monitor:
                    what, hint = "The sound of the source", "Its first seconds may have no sound."
                elif monitor:
                    what, hint = "The system sound", "Play something during the test."
                else:
                    what, hint = "The microphone", "Check the microphone choice and the mute switch, and speak during the test."
                warn(f"{what} looks silent (peak {peak:.0f} dB). {hint}")
            else:
                extra.append(f"{'Audio' if (mic and monitor) else 'System sound' if monitor else 'Microphone' if mic else 'Sound of the source'} OK (peak {peak:.0f} dB)")

    head = "✔ Camera works" if level == "ok" else "⚠ Camera works, with warnings"
    stat = f"Received {got:.1f} fps"
    if speed is not None:
        stat += f" · encoder speed {speed:.2f}x"
    return level, "\n".join([f"{head}: {res} @ {want_fps} fps", stat] + extra + notes)


# ---------------------------------------------------------------- sound test
def _loudness(path):
    q = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-nostats", "-i", path, "-af",
                        "ebur128=peak=true,silencedetect=n=-50dB:d=0.5", "-f", "null", "-"],
                       capture_output=True, **TEXT, timeout=60).stderr
    lufs = re.findall(r"I:\s+(-?[\d.]+|-inf) LUFS", q)
    peak = re.findall(r"Peak:\s+(-?[\d.]+|-inf) dBFS", q)
    return (lufs[-1] if lufs else "?", peak[-1] if peak else "?", len(re.findall(r"silence_start", q)))


def audio_record(inputs, seconds=5):
    """Record from an ffmpeg audio input into a temporary wav. Returns (path, message)."""
    import tempfile
    d = tempfile.mkdtemp(prefix="ffrec_atest_")
    raw = os.path.join(d, "raw.wav")
    try:
        r = subprocess.run(native(["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-y"] + inputs +
                                  ["-t", str(seconds), "-ac", "2", "-ar", "48000", raw]), stdin=subprocess.DEVNULL,
                           capture_output=True, **TEXT, timeout=seconds + 25)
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
                           capture_output=True, **TEXT, timeout=60)
        if r.returncode:
            return {"ok": False, "msg": "The effects failed: " + (r.stderr.strip().splitlines() or ["?"])[-1]}
        a, b = _loudness(raw), _loudness(proc)
    except (OSError, subprocess.TimeoutExpired) as e:
        return {"ok": False, "msg": str(e)}
    msg = (f"Original: {a[0]} LUFS, peak {a[1]} dBFS, {a[2]} silent parts.   "
           f"With effects: {b[0]} LUFS, peak {b[1]} dBFS, {b[2]} silent parts.")
    return {"ok": True, "msg": msg, "raw": raw, "proc": proc, "before": a, "after": b, "filters": filters}


LEARN_SECONDS = 3                # the first one is not used: the click on the button, and the microphone that starts


def learn_noise(raw, before=""):
    """What afftdn has to know about the noise in a recorded silence. `before`: the filters that the sound goes through first.
    Returns a dict with ok, msg, and the settings "floor" and "bands"."""
    def run(source, filters, *output):
        r = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-nostats", "-y", "-i", source, "-af", filters, *(output or ("-f", "null", "-"))],
                           capture_output=True, **TEXT, timeout=60)
        if r.returncode:
            raise ValueError("The silence could not be examined: " + (r.stderr.strip().splitlines() or ["?"])[-1])
        return r.stderr

    def level(filters, what="RMS level dB"):
        found = re.findall(what + r": (\S+)", run(quiet, filters + "atrim=start=0.3,astats"))
        return float(found[-1]) if found else float("-inf")            # (the last one is of all channels)
    quiet, last = os.path.join(os.path.dirname(raw), "quiet.wav"), LEARN_SECONDS - 1
    try:
        run(raw, (before + "," if before else "") + "atrim=start=1,asetpts=PTS-STARTPTS", "-c:a", "pcm_f32le", quiet)
        loud, peak = level(""), level("", "RMS peak dB")
        if not loud > -100:
            return {"ok": False, "msg": "There is no sound at all in the recording, so there is no noise to learn. Is the microphone muted?"}
        text = run(quiet, f"asendcmd=c='0.0 afftdn sn start; {last - 0.2:.1f} afftdn sn stop',afftdn")
        channels = [[float(x) for x in line.split()] for line in re.findall(r"bn=([-\d. ]+)", text)]
        channels = [c for c in channels if len(c) == 15]               # (a silent channel has "nan")
        if not channels:
            return {"ok": False, "msg": "ffmpeg found no noise in the recording."}
        bands = noise_bands("|".join(f"{sum(c) / len(channels):.1f}" for c in zip(*channels)))
        # the lowest floor with which (almost) all of this noise is reduced: a higher one would only take more of the voice
        low, high = -80, -20
        while low < high:
            mid = (low + high) // 2
            if loud - level(f"afftdn=nr=20:nf={mid}:nt=custom:bn={bands},") >= 18:
                high = mid
            else:
                low = mid + 1
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        return {"ok": False, "msg": str(e)}
    msg = f"Learned: noise of {loud:.0f} dB, noise floor {low} dB."
    if peak - loud > 6:
        msg += " But it was not steady: if somebody spoke or something moved, learn it again."
    return {"ok": True, "msg": msg, "floor": float(low), "bands": bands, "steady": peak - loud <= 6}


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

    def _mode_of(self, i):
        """(resolution, fps) chosen for camera i, as texts. "Original" of a video file or network camera is its real one."""
        row = self.v if i == 0 else self.xcam[i - 1]
        res, fps, path = row["res"].get(), row["fps"].get(), self._path_of(i)
        return source_pick(path, res, fps) if is_source(path) else (res, fps)

    def _know_sources(self):
        """Before a command is made: wait until the network cameras in use have told their size."""
        for i in self._ctl_ids():
            path = self._path_of(i)
            if is_source(path) and media_info(path) is None:
                self._log(f"⚠ Camera {i + 1}: {hide_password(path[4:])} does not answer or has no picture. Its size is not known: 1280x720 is used.")

    def main_mode(self):
        """(resolution, fps) the main camera is set to, as texts. An additional camera on Auto uses its biggest mode."""
        m = self.main_cam()
        if not m:
            return self._mode_of(0)
        modes = self._modes_for(self._path_of(m))
        res, fps = self._mode_of(m)
        if res not in modes:
            res = max(modes, key=lambda x: int(x.split("x")[0]) * int(x.split("x")[1]))
        try:
            fps = int(fps)
        except (TypeError, ValueError):
            fps = min(modes[res], key=lambda f: abs(f - 30))
        return res, str(fps)

    def any_sound(self):
        """Is at least one microphone, or the system sound, recorded?"""
        return bool(self.sounds_in_use())

    def sounds_ticked(self):
        """Keys of the sounds selected on the Audio tab: 'mic', 'sys', 'x0'..."""
        return (["mic"] if self.v["audio"].get() else []) + (["sys"] if self.v["monitor"].get() and "system sound" not in LACKS else []) + [
            f"x{i}" for i, r in enumerate(self.xmic) if r["on"].get()]

    def sounds_in_use(self):
        """The selected sounds that are recorded: those that the Sound box of a camera in use asks for, and the background audio,
        which is always in the mix. All of them when only sound is recorded, because there is no Sound box then."""
        keys, ids, behind = self.sounds_ticked(), self._ctl_ids(), ["bg"] if self._bg_sound() else []
        if not ids:
            return keys + behind
        want = {AUDIO_KEYMAP.get(self.v[AUD_KEYS[min(i, 3)]].get()) for i in ids}
        return [k for k in keys if k in want or "mix" in want or ("mics" in want and k != "sys")] + [
            f"c{i}" for i in ids if self._own_sound(i)] + behind

    def _bg_sound(self):
        """The file that is the background audio of the recording, or None."""
        return self._bg_found()[0]

    def _bg_found(self):
        """(the file, why there is none) of the background audio; (None, "") when it is not used."""
        if self._solo is not None or not self.v["bg_on"].get():
            return None, ""
        return bg_sound(*(self.v[k].get() for k in ("bg_src", "layout", "bg_image")))

    def _bg_part(self):
        """The job that makes the chosen part of the background audio (see sound_part), or None: the file is played as it is. The sound of
        the background video always is: it belongs to its picture."""
        path = self._bg_sound()
        if not path or self.v["bg_src"].get() == BG_CLIP:
            return None
        start, early, _why = part_of(path, self.v["bg_start"].get(), self.v["bg_early"].get())
        try:
            return sound_part(path, start, early, self.v["bg_blend"].get()) if start or early or self.v["bg_blend"].get() else None
        except OSError:
            return None

    def _bg_played(self):
        """The file to play again and again: the background audio, or the chosen part of it."""
        job = self._bg_part()
        if job is None:
            return self._bg_sound()
        job["done"].wait()
        if job["error"]:
            self._log("⚠ Background audio: the whole file is played. Its part could not be made: " + job["error"])
            return self._bg_sound()
        return job["file"]

    def _bg_part_text(self):
        """What the log says about the chosen part of the background audio."""
        if self.v["bg_src"].get() == BG_CLIP:
            return ""
        start, early, _why = part_of(self._bg_sound(), self.v["bg_start"].get(), self.v["bg_early"].get())
        return (f", without its first {start:.3f} s and its last {early:.3f} s" if start or early else "") + (", its end blended into its start" if self.v["bg_blend"].get() else "")

    def _bg_wait(self, then):
        """Is the chosen part of the background audio still being made? (A long file takes some seconds.) `then` is called when it is there."""
        job = self._bg_part()
        if job is None or job["done"].is_set():
            return False
        if then.__name__ not in self._bg_waits:
            self._bg_waits.add(then.__name__)

            def again():
                self._bg_waits.discard(then.__name__)
                then()
            self.after(50, again)
        return True

    def _bg_gain(self):
        return max(0, min(200, int(self.v["bg_gain"].get()))) / 100

    def _bg_delay(self):
        """Seconds that the background audio is held back."""
        return self._mic_delay_s({"bg_delay": self.v["bg_delay"].get()}, "bg_delay")

    @staticmethod
    def _bg_sound_input(path):
        return ["-thread_queue_size", "1024", "-stream_loop", "-1", "-re", "-i", path]

    def _own_sound(self, i):
        """Is the sound of camera i that of the video file or network camera itself?"""
        path = self._path_of(i)
        return (self.v[AUD_KEYS[min(i, 3)]].get() == AUD_OWN and is_source(path)
                and (media_info(path, wait=False) or {"audio": False})["audio"])

    def src_kind(self):
        """'camera', 'x11' (a screen that ffmpeg reads itself: X11, and Windows, see native) or 'wayland' (PipeWire portal) for the
        main source."""
        p = self.cam_path()
        if p.startswith("screen:wayland"):
            return "wayland"
        if p.startswith("screen:x11:"):
            return "x11"
        return "camera"

    def screen_geom(self):
        """(w, h, x, y) of the part of the screen being captured."""
        if self.src_kind() == "wayland" and self.feed and self.feed.get("w"):
            return (self.feed["w"], self.feed["h"], 0, 0)        # cut out already, see _feed_ready
        w, h, x, y = self.whole_screen()
        area = self.screen_area(w, h)
        return (area[2], area[3], x + area[0], y + area[1]) if area else (w, h, x, y)

    def whole_screen(self):
        """(w, h, x, y) of the screen, or of the window that is shared (what an area is a part of)."""
        p = self.cam_path()
        if p.startswith("screen:x11:"):
            m = re.match(r"(\d+)x(\d+)\+(-?\d+)\+(-?\d+)", p[len("screen:x11:"):])
            if m:
                return tuple(int(g) for g in m.groups())
        return (*(self.last_screen or self.screen_pixels()), 0, 0)

    def screen_area(self, w, h):
        """The selected area (x, y, w, h) as it fits a screen of w x h; None = the whole screen."""
        area = read_area(self.v["area"].get())
        if not area or self._whole:
            return None
        area = fit_area(area, w, h)
        return None if area == (0, 0, w, h) else area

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
        """(number of the camera or BEHIND, text) of the menu of the detach button: every picture of `parts`.
        (The preview is what the button itself is for.)"""
        return [(i, ("Attach" if i in self.cam_win else "Detach") + (" background" if i == BEHIND else f" camera {i + 1}")) for i in self.parts()]

    def parts(self):
        """The pictures of the whole video that can be shown alone: each camera in use (0 = Camera 1), and BEHIND for the picture or video of the
        "Background image" layout. None when there is only one: that is the whole video."""
        ids = self._ctl_ids()
        out = ids + ([BEHIND] if ids and self.v["layout"].get() == LAYOUT_BG and self._bg_file() else [])
        return out if len(out) >= 2 else []

    def view_cam(self):
        """The one of `parts` that the Preview tab shows alone, or None: the whole video."""
        i = self.v["preview_cam"].get() - 1
        i = BEHIND if i == 4 else i
        return i if i in self.parts() else None

    def _cam_box_settled(self, i):
        info = self.cam_win.get(i)
        if info:
            info["after"] = None
        elif i is None or i != self.view_cam():
            return
        sz = self._cam_sizes.get(i)
        if sz and self.preview_proc and not self.proc and not self.test_proc:
            w, h = self._cam_tap_size(i)
            if abs(w - sz[0]) > 0.05 * sz[0] or abs(h - sz[1]) > 0.05 * sz[1]:
                self._restart_preview()

    def _cam_windows_changed(self):
        """A window was opened or closed, or the tab shows another camera: a running live preview restarts to feed it."""
        if self.preview_proc and not self.proc and not self.test_proc:
            self._restart_preview()

    def _cam_tap_size(self, i):
        """Size of the picture ffmpeg makes of camera i alone (that camera's proportions), for its window and for the Preview tab: one picture
        for both, of the larger size."""
        if i == BEHIND:
            info = media_info("url:" + self._bg_file()) if self._bg_file() else None
            res = "%dx%d" % ((info["w"], info["h"]) if info else self._bg_size())
        elif i == 0:
            res = self._mode_of(0)[0] if self.src_kind() == "camera" else "%dx%d" % self.screen_out()
        else:
            res = self._mode_of(i)[0]
            if "x" not in str(res):
                modes = self._modes_for(self._path_of(i))
                res = max(modes, key=lambda m: int(m.split("x")[0]) * int(m.split("x")[1]))
        boxes = ([self.cam_win[i]["size"]] if i in self.cam_win else []) + ([self._main_box] if i not in self.cam_win or i == self.view_cam() else [])
        bw, bh = (max(side) for side in zip(*boxes))
        return preview_size(res, (min(PREVIEW_CAP[0], max(PREVIEW_MIN[0], bw)),
                                  min(PREVIEW_CAP[1], max(PREVIEW_MIN[1], bh))))

    def _prepare_cam_taps(self, panel=True):
        """Before starting ffmpeg: one link for each camera that has its own window, and for the one that the Preview tab shows (`panel`: when
        it shows anything)."""
        self._close_cam_taps()
        if self.tray_hidden:
            return
        for i in self.parts():
            if i in self.cam_win or (panel and i == self.view_cam()):
                still = i == BEHIND and not self._bg_video()         # one picture: ffmpeg 6.1 would keep it back, see _attach_cam_readers
                self._cam_taps[i] = {"link": None if still else Link(), "size": self._cam_tap_size(i)}

    def _close_cam_taps(self):
        for link in self._spawn_taps():
            link.close()
        self._cam_taps = {}

    def _spawn_taps(self):
        """The links made by _prepare_cam_taps."""
        return [t["link"] for t in self._cam_taps.values() if t["link"]]

    def _attach_cam_readers(self):
        """After ffmpeg started: read the pictures."""
        for i, old in list(self._cam_readers.items()):
            try:
                old.stream.close()
            except Exception:
                pass
        self._cam_readers = {}
        for i, t in self._cam_taps.items():
            if t["link"]:
                stream = t["link"].open()
            else:
                stream = subprocess.Popen(["ffmpeg", "-nostdin", "-v", "error", "-i", self._bg_file(), "-vf", "scale=%d:%d" % t["size"], "-frames:v", "1", "-pix_fmt", "rgb24",
                                           "-f", "rawvideo", "pipe:1"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                          env=ffmpeg_env(), **PROGRAM).stdout
            rd = FrameReader(stream, *t["size"])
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
            else:
                self._cam_box_settled(self.view_cam())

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
        """[(pulse source, gain 0..2)] of the additional microphones that are recorded."""
        out, used = [], self.sounds_in_use()
        for i, row in enumerate(self.xmic):
            if f"x{i}" not in used:
                continue
            try:
                gain = max(0, min(200, int(row["gain"].get()))) / 100
            except ValueError:
                gain = 1.0
            label = row["src"].get()
            out.append((self.mic_map.get(label, label), gain))
        return out

    def _saving(self):
        """How each source is saved besides the joined picture: SAVE_FILES, SAVE_TRACKS, or "" when it is not (or when there
        is no joined picture)."""
        if self._solo is not None or (len(self._ctl_ids()) < 2 and self.v["layout"].get() != LAYOUT_BG) or self.main_cam() is None:
            return ""
        how = self.v["save_sources"].get()
        return how if how in (SAVE_FILES, SAVE_TRACKS) else ""

    @staticmethod
    def _sound_group(kind, akeys):
        """The sounds in a mix: "mix" has all of them, "mics" the microphones, and "chosen" what can be chosen for a camera (not
        the own sound of a file, which belongs to its camera, and not the background audio)."""
        return [a for a in akeys if kind == "mix" or is_mic(a) or (kind == "chosen" and a == "sys")]

    def _camera_sound(self, i, akeys):
        """What the Sound box of camera i asks for, as the sound of a file or track of its own: a key of akeys, a mix, or None."""
        if f"c{i}" in akeys:
            return f"c{i}"
        key = AUDIO_KEYMAP.get(self.v[AUD_KEYS[min(i, 3)]].get())
        if key not in ("mix", "mics"):
            return key if key in akeys else None
        group = self._sound_group("chosen" if key == "mix" else "mics", akeys)
        if len(group) < 2:
            return group[0] if group else None
        return next(kind for kind in ("mix", "mics", "chosen") if self._sound_group(kind, akeys) == group)

    def _audio_title(self, cam, key):
        what = {"mix": "mix of all sources", "chosen": "mix of all sources", "mics": "mix of the microphones", "mic": "microphone 1",
                "sys": "system sound", "x0": "microphone 2", "x1": "microphone 3", "x2": "microphone 4", "bg": "background audio"}
        return f"Camera {cam + 1} sound ({'its own' if is_own(key) else what.get(key, key)})"

    def _with_own_tracks(self, outs, akeys):
        """What one file gets when each sound is also wanted in its own track: the same, then every sound of its mixes
        that has no track yet ('own:mic'...). A mix of one sound is that sound already."""
        parts = [a for a in akeys if any(a in self._sound_group(kind, akeys) for kind in outs if kind in ("mix", "mics", "chosen"))]
        return outs + [f"own:{a}" for a in parts if a not in outs and len(parts) > 1]

    def _sound_name(self, key):
        """The name of a sound track in the file."""
        key = key.removeprefix("own:")
        if key in ("mix", "mics", "chosen"):
            return "Mix of the microphones" if key == "mics" else "Mix"
        if key == "sys":
            return "System sound"
        if key == "bg":
            return "Background audio"
        if is_own(key):
            i = int(key[1:])
            return f"Camera {i + 1}: {(self.v['device'] if i == 0 else self.xcam[i - 1]['dev']).get()}"
        n = 1 if key == "mic" else int(key[1:]) + 2
        label = (self.v["asource"] if key == "mic" else self.xmic[n - 2]["src"]).get()
        return f"Microphone {n}: {label}"

    def _name_tracks(self, outs, titles=()):
        """ffmpeg options that name the sound tracks of a file: Matroska keeps the title, mp4 the handler name. `titles` are
        names for the first tracks; the others have the name of their sound."""
        names = [*titles, *(self._sound_name(key) for key in outs[len(titles):])]
        return [x for t, name in enumerate(names) for tag in ("title", "handler_name") for x in (f"-metadata:s:a:{t}", f"{tag}={name}")]

    @staticmethod
    def _mic_delay_s(v, key="mic_delay"):
        try:
            return max(0, min(5000, int(v[key]))) / 1000.0
        except (TypeError, ValueError):
            return 0.0

    def extra_mic_delays(self):
        """Seconds each of these microphones is held back (same order as extra_mics)."""
        out, used = [], self.sounds_in_use()
        for i, row in enumerate(self.xmic):
            if f"x{i}" not in used:
                continue
            try:
                out.append(max(0, min(5000, int(row["delay"].get()))) / 1000.0)
            except ValueError:
                out.append(0.0)
        return out

    def _modes_for(self, path):
        if path == self._path_of(0) and self._kind_of(0) == "camera":
            return self.modes
        if is_source(path):
            return source_modes(path)
        if path not in self._modes_cache:
            self._modes_cache[path] = detect_modes(path) or dict(DEFAULT_MODES)
        return self._modes_cache[path]

    def _vdelay(self, idx):
        """Seconds the video source idx (0 = main) is held back."""
        try:
            return max(0, min(5000, int(self.v[VDELAY_KEYS[min(idx, 3)]].get()))) / 1000.0
        except ValueError:
            return 0.0

    def _sdelay(self, idx):
        """Seconds the own sound of source idx is moved against its picture."""
        try:
            return max(-5000, min(5000, int(self.v[SDELAY_KEYS[min(idx, 3)]].get()))) / 1000.0
        except ValueError:
            return 0.0

    def _shape_of(self, idx):
        """(A frame that cannot be used is like no shape.)"""
        shape = self.v[SHAPE_KEYS[min(idx, 3)]].get()
        return "None" if shape == FRAME and frame_look(self._frame_of(idx))["error"] else shape

    def _frame_of(self, idx):
        return self.v[FRAME_KEYS[min(idx, 3)]].get()

    def _deco_on(self, idx):
        """Has the picture of this camera a shape or a box? (A rectangle without a box is the whole picture.)"""
        shape = self._shape_of(idx)
        return shape != "None" and (shape != "Rectangle" or self.v[BOXS_KEYS[min(idx, 3)]].get() != "None")

    def _deco(self, src, dst, idx, w, h, fps, k=1.0):
        """Filter chains giving the picture [src] (exactly w x h) the shape and box of camera idx, as
        [dst]. Returns (chains, (w, h) of the result: a circle is cut to its middle square, a frame has its own proportions)."""
        shape = self._shape_of(idx)
        tag = f"d{dst}"
        if shape in ("None", "Rectangle"):
            box = self.box_filter(idx, w, h, k)
            return [f"[{src}]{box or 'null'}[{dst}]"], (w, h)
        if shape == FRAME:
            fc, last, (w, h) = frame_chains(tag, src, [], self._frame_of(idx), w, h, fps)
            return fc + [f"color=c=black:s={w}x{h}:r={fps}[bk{tag}]", f"[bk{tag}][{last}]overlay=0:0:shortest=1,format=yuv420p[{dst}]"], (w, h)
        parts = []
        if shape == "Circle":
            w = h = _even(min(w, h))
            parts.append(f"crop={w}:{h}")
        parts += ["format=yuv420p", "setsar=1"]
        colour = self.v[BOX_KEYS[min(idx, 3)]].get()
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", colour):
            colour = "#ffffff"
        fc = [f"[{src}]" + ",".join(parts) + f"[p{tag}]"]
        chain, last = shape_masks(tag, shape, w, h, self._border_px(idx, w, h, k), fps, colour[1:],
                                  alpha=box_opacity(self.v[BOXS_KEYS[min(idx, 3)]].get()), corner=self._corner_of(idx))
        fc += chain
        fc.append(f"color=c=black:s={w}x{h}:r={fps}[bk{tag}]")
        fc.append(f"[bk{tag}][{last}]overlay=0:0:shortest=1,format=yuv420p[{dst}]")
        return fc, (w, h)

    def preview_fps(self, recorded=None):
        """Pictures per second of the preview: those of the recording (`recorded`, while there is one), so the FPS selected for the main camera."""
        for rate in (recorded, self.main_mode()[1]):
            try:
                return max(1, int(rate))
            except (TypeError, ValueError):
                pass
        return 30

    def _pv_one(self, idx, pre, pw, ph, rec_w):
        """filter_complex for a preview of one picture [0:v]: `pre` (flip, zoom, scale to pw x ph)
        and then its shape and box, the border sized as in a recording rec_w wide."""
        fc = [f"[0:v]{pre}[b0]"]
        chains, _sz = self._deco("b0", "m0", idx, _even(pw), _even(ph), self.preview_fps(),
                                 k=pw / float(max(1, rec_w)))
        fc += chains
        fc.append(self._pv_tail("m0", pw, ph))
        return ["-filter_complex", ";".join(fc), "-map", "[vp]", "-f", "rawvideo", "pipe:1"]

    def _pv_tail(self, label, pw, ph):
        """Last steps of a preview picture: any size, fitted into the preview's pw x ph."""
        return (f"[{label}]fps={self.preview_fps()},scale={pw}:{ph}:force_original_aspect_ratio=decrease,"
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
        (0 = centered, +-1 = against the edge of the place)."""
        try:
            fx = max(-100, min(100, int(self.v[MX_KEYS[min(idx, 3)]].get()))) / 100.0
            fy = max(-100, min(100, int(self.v[MY_KEYS[min(idx, 3)]].get()))) / 100.0
        except ValueError:
            return 0.0, 0.0
        return fx, fy

    def box_filter(self, idx, cw, ch, k=1.0):
        """drawbox for the picture of camera number idx (0 = main); '' without a shape or a box."""
        if not self._deco_on(idx):
            return ""
        c = self.v[BOX_KEYS[min(idx, 3)]].get()
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", c):
            c = "#ffffff"
        opacity = box_opacity(self.v[BOXS_KEYS[min(idx, 3)]].get())
        alpha = f"@{opacity:g}" if opacity < 1 else ""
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
                wh = self.screen_out() if self.src_kind() != "camera" else res_wh(self._mode_of(0)[0])
            elif i == self.main_cam():
                wh = res_wh(self.main_mode()[0])
            else:
                wh = res_wh(self._mode_of(i)[0])
        except Exception:
            wh = None
        return wh or (1920, 1080)

    def _fx_ctx(self, i, size=None):
        """What the picture effects of camera i need to know. `size` is the size of its picture where they act, when it is not
        the recorded one: a preview often asks the camera for a smaller one."""
        w, h = self._cam_size(i)
        try:
            fps = int(float(self.main_mode()[1]))
        except ValueError:
            fps = 30
        return {"w": w, "h": h, "fps": fps, "real_h": (size or (w, h))[1], "scale": (size or (w, h))[1] / h}

    def _bad_pictures(self):
        """What the log says about the frames, and the files of picture effects that are on, that cannot be used: they are left out."""
        out = [f"⚠ Camera {i + 1}: its picture frame is not used. {frame_look(self._frame_of(i))['error']}" for i in self._ctl_ids()
               if self.v[SHAPE_KEYS[i]].get() == FRAME and frame_look(self._frame_of(i))["error"]]
        if self.v["fx_bypass"].get():
            return out
        for stack in self._vfx_dict().values():
            for it in fx_clean(VFX, stack):
                f = str(it["p"].get("file", "")).strip()
                if it["on"] and f and (it["f"] == "logo" or it["f"] == "key" and it["p"]["bg"] == "Picture") and animation(f)["error"]:
                    out.append(f"⚠ {VFX[it['f']]['label']}: {os.path.basename(f)} is not used. {animation(f)['error']}")
        return list(dict.fromkeys(out))

    def _cam_fx(self, i, ctx=None):
        """Filters of the picture effects of camera i ('' when none or when comparing)."""
        try:
            if self.v["fx_bypass"].get():
                return ""
            stack = self._vfx_dict().get(str(min(i, 3)))
        except ValueError:
            return ""
        return fx_chain(VFX, stack, ctx or self._fx_ctx(i)) if stack else ""

    def _whole_fx(self, w, h, fps=None, real_h=None, scale=1):
        """Filters of the effects that act on the finished picture (the complete layout)."""
        try:
            if self.v["fx_bypass"].get():
                return ""
            stack = self._vfx_dict().get("all")
            fps = fps or int(float(self.main_mode()[1]))
        except ValueError:
            return ""
        return fx_chain(VFX, stack, {"w": int(w), "h": int(h), "fps": fps, "real_h": real_h or int(h), "scale": scale}) if stack else ""

    def _view_final(self, i, size=None):
        """The camera's own view plus the whole-video effects: for pictures that are the final
        picture all by themselves (one camera)."""
        ctx = self._fx_ctx(i, size)
        view = self._cam_view(i, ctx=ctx)
        return ",".join(p for p in (view, self._whole_fx(ctx["w"], ctx["h"], real_h=ctx["real_h"], scale=ctx["scale"])) if p)

    def _wrap_whole(self, fc, w, h, fps=None, scale=1):
        """Put the whole-video effects after the finished picture [m0] of the graph."""
        fx = self._whole_fx(w, h, fps, scale=scale)
        return [x.replace("[m0]", "[m0pre]") for x in fc] + [f"[m0pre]{fx}[m0]"] if fx else fc

    def _mic_fx(self, key="mic"):
        """Filters of the sound effects of a microphone ('mic' is number 1, 'x0' is number 2...) or of the background audio."""
        return fx_chain(AFX, mic_stacks(self.v["afx_mic"].get())["0" if key == "mic" else "bg" if key == "bg" else str(int(key[1:]) + 1)])

    def _master_fx(self):
        try:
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
        more = [(x, x.removesuffix(".raw.mkv") + os.path.splitext(final)[1]) for x in self._out_extras if os.path.exists(x)]
        self.post_final = None
        self.postjob = {"done": False, "pct": 0, "final": final}
        self.lbl_status.config(text="Encoding the recording… 0%")
        self.btn_start.config(state="disabled")
        threading.Thread(target=post_encode, args=(self.postjob, raw, final, pv, more), daemon=True).start()

    def _name_tokens(self):
        """{preset}, {cam1}..{cam4} and {mic1}..{mic4} for the file name; a camera or microphone
        that is not in use gives an empty text."""
        t = {"preset": clean_part(self.preset)}
        cams = {1: self.v["device"].get() if self.v["cam1_on"].get() else ""}
        for k, row in enumerate(self.xcam):
            cams[k + 2] = row["dev"].get() if row["on"].get() else ""
        used = self.sounds_in_use()
        mics = {1: self.v["asource"].get() if "mic" in used else ""}
        for k, row in enumerate(self.xmic):
            mics[k + 2] = row["src"].get() if f"x{k}" in used else ""
        for n in range(1, 5):
            t[f"cam{n}"] = clean_part(plain_camera(cams.get(n, "")))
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
        """Remember the 'start:' time ffmpeg prints for each input (used for the sync check), and its outputs (see _watch_begin)."""
        if re.match(r"\s*Output #\d+, ", line):
            self._outputs.append(line)
        m = re.match(r"\s*Input #(\d+), (.*?), from ", line)
        if m:
            self._cur_in, self._cur_fmt = int(m.group(1)), m.group(2)
            return
        m = re.search(r"Duration:.*start:\s*(-?[\d.]+)", line)
        if m and self._cur_in is not None:
            self._starts[self._cur_in] = source_start(self._cur_fmt, float(m.group(1)))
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

    def _cam_view(self, i, size=None, ctx=None):
        """Flip first, then the digital zoom crop, so the pan sliders match what is shown. `size`: see _fx_ctx."""
        ctx, crop = ctx or self._fx_ctx(i, size), self._cam_crop(i)
        if crop:
            ctx["real_h"] /= self._cam_dzoom(i)
            ctx["scale"] /= self._cam_dzoom(i)
        return ",".join(p for p in (self._cam_flip(i), crop, self._cam_fx(i, ctx)) if p)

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
            lv.config(text="center" if abs(p) < 0.005 else f"{abs(p) * 100:.0f}% {names[0] if p < 0 else names[1]}")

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
        """A screen share has no zoom, pan, flip or focus: all off, and grayed out."""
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
            wh = res_wh(self._mode_of(i)[0])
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
            self._send_hw(self._hw_defaults())  # widest view and centered pan/tilt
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
        """Put the camera values back to 'no zoom, centered'; returns what must be sent."""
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
        """Set the camera's own zoom (and pan/tilt); works while the camera is
        streaming. What goes wrong is shown in the log."""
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
                    r = set_camera_control(dev, name, val)
                    err = (r.stderr or "").strip()
                    if r.returncode != 0 or err:
                        self.lines.put(LogLine(f"Camera {name} on {dev}: it was not set: {err or 'exit code %s' % r.returncode}", "warning"))
                    else:  # read it back: some cameras accept the command and ignore it
                        now = read_camera_control(dev, name)
                        if now is not None and now != int(val):
                            self.lines.put(LogLine(f"Camera {name} on {dev}: sent {val} but the camera reports "
                                                   f"{now} (it did not accept the value).", "warning"))
                except Exception as e:
                    self.lines.put(LogLine(f"Camera {name}: it could not be set ({e})", "error"))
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
        dev, (res, fps) = self._path_of(self.ctl), self._mode_of(0)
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
                set_camera_control(dev, "zoom_absolute", restore)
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
                    line = ffmpeg_line(part)
                    if line:
                        sink.append(line)
                del sink[:-400]
            line = ffmpeg_line(buf)
            if line:
                sink.append(line)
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
            if self._still:                      # the note was about the screen that was shared before
                self._still = False
                self._set_result("info", "")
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

    # ---- a part of the screen
    @staticmethod
    def area_text(area):
        return f"{area[2]}x{area[3]} at {area[0]}, {area[1]}"

    def _log_area(self, area):
        if area:
            self._log("Only an area of the screen is captured: " + self.area_text(area) + "."
                      + ("" if area == read_area(self.v["area"].get()) else " (The selected area does not fit any more: it was moved or made smaller.)"))

    def grab_screen(self, done):
        """Get one picture of the whole screen (or shared window), the way a recording gets it, to select an area on.
        done(w, h, rgb) is called when it is there, or done(0, 0, message) when it failed. False: not possible now."""
        if self.proc or self.test_proc or self._feed_job or self._hide_then or self._whole or self.src_kind() == "camera":
            return False
        self._whole, self._whole_done, was_on = True, done, bool(self.preview_proc)
        self._stop_preview()

        def go():
            self._whole_done = None
            try:
                w, h = self.whole_screen()[:2]
                src = self._video_input(STILL_FPS)
                pw, ph = self._feed_size if self.src_kind() == "wayland" else (w, h)
                cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error"] + src + [
                    "-vf", "select=gte(n\\,4)", "-frames:v", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"]
                p = self._spawn(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)      # (the first pictures can be empty)
            except OSError as e:
                self._whole = False
                done(0, 0, str(e))
                return
            finally:
                self.feed = None
            got = {}

            def read():
                got["out"] = p.communicate()
            t = threading.Thread(target=read, daemon=True)
            t.start()
            ends = time.time() + 15

            def wait():
                if t.is_alive() and time.time() < ends:
                    self.after(50, wait)
                    return
                if p.poll() is None:
                    p.kill()
                self._release(p)
                self._whole = False
                rgb, err = got.get("out", (b"", b""))
                if was_on:
                    self._start_preview()
                if len(rgb) == pw * ph * 3:
                    done(pw, ph, rgb)
                else:
                    done(0, 0, "No picture of the screen arrived. " + COLOR_CODE.sub("", err.decode("utf-8", "replace")).strip()[-200:])
            wait()
        self._with_feed(go)
        return True

    def _feed_worker(self, job, token):
        try:
            if not shutil.which("gst-launch-1.0"):
                raise RuntimeError("GStreamer is missing. Install it with: sudo apt install "
                                   "gstreamer1.0-tools gstreamer1.0-pipewire python3-gi")
            insp = subprocess.run(["gst-inspect-1.0", "pipewiresrc"], capture_output=True,
                                  **TEXT, timeout=20)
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
            job["still"] = fullscreen_freezes()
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
            self._whole, done, self._whole_done = False, self._whole_done, None
            if done:                             # the picture to select an area on
                done(0, 0, job["error"])
            self._log(LogLine("Screen capture: " + job["error"], "error"))
            self._set_result("error", "✖ " + job["error"])
            self.lbl_status.config(text="Idle")
            self._show_placeholder("Preview off")
            return
        feed = job["feed"]
        self.feed = feed
        w, h = self.last_screen = (feed["w"], feed["h"])
        window = any(feed.get("crop") or ())
        if backup is not None and self.v["area"].get():
            self._log("Something else can be shared now: the selected area is off.")
            self.set_area(None)
        area = self.screen_area(w, h)
        if area:                                 # cut it out before the pictures reach ffmpeg
            x, y, aw, ah = area
            left, top, right, bottom = feed.get("crop") or (0, 0, 0, 0)
            feed["crop"] = (left + x, top + y, right + w - x - aw, bottom + h - y - ah)
            feed["w"], feed["h"] = aw, ah
        self._keepalive = bool(feed.get("keepalive"))
        if feed.get("token"):
            self.v["portal_token"].set(feed["token"])
        self.lbl_status.config(text="Idle")
        self._log(f"Screen sharing granted: {w}x{h}" + (" (window, cut out of a bigger frame)" if window else ""))
        self._log_area(area)
        self._still = bool(job.get("still"))
        if not self._whole:
            self._detect_modes()  # the real screen size is known now
            self._note_still()
        go()

    def _note_still(self):
        """Say that GNOME gives no pictures of a full screen, when that is so."""
        if self._still:
            self._log(LogLine(f"⚠ {STILL_NOTE} {STILL_HELP}", "warning"))
            self._set_result("warn", "⚠ " + STILL_NOTE)

    def _spawn(self, cmd, links=(), **kw):
        """Start ffmpeg, and what it needs to get video files and network cameras (see SourceFeed). `links`: those of its command."""
        (cmd, screen), feeds = screen_apart(list(cmd)), {}
        try:
            if screen:
                k = cmd.index(SCREEN)
                feeds[k] = ScreenFeed(screen, self.lines.put)
                cmd[k] = feeds[k].link.address
            for k, a in enumerate(cmd):
                if str(a).startswith(FEED):
                    feeds[k] = SourceFeed(a, self.lines.put, self._keeps(a))
                    cmd[k] = feeds[k].link.address
            now = time.time()
            clocked = any(str(a).startswith(CLOCK) for a in cmd)
            links = [*links, *(f.link for f in feeds.values())]
            p = self._spawn_ffmpeg(cmd, **PROGRAM, **links_for(links), **kw)
            started(p, links)
        except OSError:
            for f in feeds.values():
                f.close()
            raise
        p.feeds = list(feeds.values())
        for f in p.feeds:
            f.start(self._clock_t0 if clocked else now)
        return p

    def _log_command(self, cmd):
        cmd, screen = screen_apart(cmd)
        self._log("$ " + " ".join(shlex.quote(c) for c in native(cmd, keys=True)))
        if screen:
            self._log("$ " + " ".join(shlex.quote(c) for c in native(screen)))
            self._log(f"The second command records the screen. Its pictures go to the first one ({SCREEN}).")

    # ---- pausing them
    def feed_of(self, i):
        """The SourceFeed of camera i in the preview or recording that runs, or None."""
        p = self.proc or self.preview_proc
        url = self._path_of(i)[4:] if self._path_of(i).startswith("url:") else None
        return next((f for f in getattr(p, "feeds", ()) if url and f.url == url and not f.stopped), None)

    def _keeps(self, name):
        """Does the network camera of this feed_name go on from where it was paused?"""
        return any(self.v[f"keep{i + 1}"].get() and self._path_of(i) == "url:" + name[len(FEED):].split(":", 2)[2] for i in self._ctl_ids())

    def pause_source(self, i, on):
        f = self.feed_of(i)
        if f is None or f.paused == bool(on):
            return
        f.pause(on)
        if self.proc:
            self._log(f"Camera {i + 1} {'paused' if on else 'goes on'} at {self._at()}{', ' + clock(f.behind) + ' behind live' if f.behind and not on else ''}.")

    def source_live(self, i):
        """A network camera that is behind since its pause is shown live again."""
        f = self.feed_of(i)
        if f is None or not f.keep or not (f.paused or f.behind):
            return
        if self.proc:
            self._log(f"Camera {i + 1} goes back to live at {self._at()}; {clock(f.behind)} of it is left out.")
        f.go_live()

    def _at(self):
        past = int(time.time() - self.start_time)
        return f"{past // 60}:{past % 60:02d}"

    def _spawn_ffmpeg(self, cmd, **kw):
        """Start ffmpeg. For a Wayland screen, also start the GStreamer process that feeds it."""
        feed, self.feed = self.feed, None
        clocked = any(str(a).startswith(CLOCK) for a in cmd)
        if not feed:
            self._screen_t0 = None
            if clocked:
                self._clock_t0 = time.time()
                cmd = set_clock(cmd, self._clock_t0)
            return subprocess.Popen(native(cmd, keys=True), stdin=STDIN, env=ffmpeg_env(), **kw)
        self._screen_t0 = None
        if self._feed_size:  # the size the command was built for (see _video_input)
            feed["w"], feed["h"] = self._feed_size
        frames, feed["out"] = os.pipe()
        try:
            g = subprocess.Popen(feeder_cmd(feed, self._feed_fps), stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                                 pass_fds=(feed["fd"], feed["out"]), env=dict(os.environ, LC_ALL="C"))
        except OSError:
            os.close(frames)
            raise
        finally:
            os.close(feed["out"])
        self._feeder = g
        threading.Thread(target=self._feeder_clock, args=(g,), daemon=True).start()
        if clocked:                    # second 0 is the first frame of the screen
            self._clock_t0 = time.time()
            if self._keepalive:
                while self._screen_t0 is None and g.poll() is None and time.time() - self._clock_t0 < 5:
                    time.sleep(0.005)
                self._clock_t0 = self._screen_t0 or time.time()
            cmd = set_clock(cmd, self._clock_t0)
        try:
            p = subprocess.Popen(cmd, stdin=frames, env=ffmpeg_env(), **kw)
        except OSError:
            g.kill()
            feed["portal"].close()
            raise
        finally:
            os.close(frames)
        try:
            os.close(feed["fd"])  # the feeder has its own copy
        except OSError:
            pass
        p.feeder, p.portal = g, feed["portal"]
        threading.Thread(target=self._feeder_log, args=(g,), daemon=True).start()
        return p

    def _feeder_clock(self, g):
        """Note when the first frame of the screen was made (for the sync check), and read the other
        messages, so that GStreamer never waits for them."""
        for raw in g.stdout:
            if feeder_started(raw.decode("utf-8", "replace")) and g is self._feeder and self._screen_t0 is None:
                self._screen_t0 = time.time()

    def _feeder_log(self, g):
        for raw in g.stderr:
            line = raw.decode("utf-8", "replace").strip()
            if line:
                self.lines.put(LogLine("gst: " + line, "error" if "ERROR" in line else "warning" if "WARN" in line else "tool"))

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
        for f in getattr(p, "feeds", ()):
            f.stop()

    # ---- hearing the video files and network cameras
    def _add_players(self, cmd, multi, recording=False):
        """The command with one more output for each video file or network camera that is used with its own sound; see
        _start_players. `multi`: the command holds the sources back by their Delay."""
        self._player_room, self._player_file, self._player_bg = {}, None, None
        self._player_links, n, ids, more = [], -1, self._ctl_ids(), []
        held = max(0, -int(self._values()["audio_delay"])) / 1000.0 if recording else 0      # the pictures are later: see _build_multi
        for k in [k for k, a in enumerate(cmd) if a == "-i"]:
            n += 1
            src = cmd[k + 1]
            i = next((i for i in ids if self._own_sound(i) and self._path_of(i) == "url:" + input_address(src)), None)
            if i is not None:
                link = Link()
                # ffmpeg decodes several pictures at once, so they come later than the sound: not for a preview, unless it is very
                # large. Else the sound waits for them.
                info = media_info(self._path_of(i), wait=False) or {"w": 0, "h": 0, "fps": 30}
                wait = 0.0
                if str(src).startswith(FEED):    # its pictures are decoded already, but three are kept on the way (reading, rate, joining), and two more in a
                    wait = (5 if recording and len(self._ctl_ids()) > 1 else 3) / info["fps"]      # recording of several (measured)
                elif recording or info["w"] * info["h"] > 2560 * 1440:
                    wait = min(os.cpu_count() or 1, 15) / info["fps"]
                else:
                    more.append(k)
                fill = "aresample=async=1" + ("" if is_network(self._path_of(i)[4:]) else ":min_hard_comp=0.005")     # see _sound_graph
                self._player_links.append((link, (self._vdelay(i) if multi else 0) + self._sdelay(i) + wait + held))
                ids = [x for x in ids if x != i]            # (the same file can also be the background)
                cmd = cmd + ["-map", f"{n}:a:0", "-af", f"{fill},{AHEAD}", "-ac", "2", "-ar", str(SoundPlayer.RATE), "-f", "s16le", link.address]
        path = self._bg_sound()
        if path:
            n = max((n for n, k in enumerate(k for k, a in enumerate(cmd) if a == "-i") if cmd[k + 1] == path), default=None)
            if n is None or self.v["bg_src"].get() != BG_CLIP:         # it belongs to no picture: see play_file
                self._player_file, path = (self._bg_played(), held + self._bg_delay(), recording), None
        if path:
            link = Link()
            self._player_links.append((link, held + self._bg_delay()))
            self._player_bg = link
            # What comes ahead must wait in the player: it is what is played while ffmpeg is busy with something else for a moment.
            self._player_room[link] = READ_AHEAD + 1 if "-readrate_initial_burst" in cmd else HEAD_START
            cmd = cmd + ["-map", f"{n}:a:0", "-af", f"volume={self._bg_gain():.2f},aresample=async=1:min_hard_comp=0.005,{AHEAD}", "-ac", "2", "-ar", str(SoundPlayer.RATE),
                         "-f", "s16le", link.address]
        for k in reversed(more):
            cmd = cmd[:k] + ["-thread_type", "slice"] + cmd[k:]
        return catch_up(cmd) if self._player_links else cmd

    def _start_players(self, started):
        """After ffmpeg was started (or could not be: None): the sound is played."""
        self._players = []
        for link, delay in self._player_links:
            if started:
                self._players.append(SoundPlayer(link.open(0), self.v["listen_dev"].get(), self.v["listen_vol"].get(), delay, self.lines.put,
                                                 self._player_room.get(link, 0)))
                self._players[-1].behind = link is self._player_bg
            else:
                link.close()
        self._player_links, more, self._player_file = [], self._player_file, None
        if started and more:
            path, delay, recording = more
            p = play_file(path, self._bg_gain(), started, self._clock_t0 if recording else None, device=self.v["listen_dev"].get(),
                          volume=self.v["listen_vol"].get(), delay=delay, log=self.lines.put)
            if p:
                p.behind = True
                self._players.append(p)
        self._mute_background()

    def _mute_background(self):
        """The background audio is only heard with its "Allow preview", which can be changed while it plays."""
        for p in self._players:
            p.on = bool(self.v["listen"].get() and (self.v["bg_hear"].get() or not p.behind))

    def files_to_hear(self):
        """Is there a sound of a video file, of a network camera or behind the recording that "listen" plays?"""
        return any(is_own(k) or (k == "bg" and self.v["bg_hear"].get()) for k in self.sounds_in_use())

    def mics_to_hear(self):
        """{key: (source, gain 0..2, seconds of delay)} of the microphones that "listen" plays: allowed on the Audio tab, and used."""
        v = {k: self.v[k].get() for k in ("mic_hear", "mic_gain", "mic_delay")}
        rows = [("mic", v["mic_hear"], self.v["asource"].get(), v["mic_gain"], v["mic_delay"])]
        rows += [(f"x{i}", *(r[f].get() for f in ("hear", "src", "gain", "delay"))) for i, r in enumerate(self.xmic)]
        if not any(r[1] for r in rows):
            return {}
        used = self.sounds_in_use()
        return {k: (self.mic_map.get(src, src), max(0, min(200, int(gain))) / 100, max(0, min(5000, int(delay))) / 1000)
                for k, hear, src, gain, delay in rows if hear and k in used}

    def mic_rows(self):
        """[{"on", "hear"}] of the microphones 1 to 4, as they are ticked."""
        return [{"on": self.v["audio"].get(), "hear": self.v["mic_hear"].get()}] + [{f: r[f].get() for f in ("on", "hear")} for r in self.xmic]

    def _follow_mics(self):
        """Start and stop the players of the microphones, so that they are what the settings say now. Each has its own small program that
        reads the microphone: the ffmpeg of the preview or recording has nothing to do with it."""
        on = self.v["listen"].get() and (self.v["listen_rec"].get() if self.proc else self.preview_proc and not self.test_proc)
        want = self.mics_to_hear() if on else {}
        for key, m in list(self._mics.items()):
            if key not in want or (m["src"], m["delay"]) != (want[key][0], want[key][2]):
                self._end_mic(key)
            elif m["proc"] is not None and m["proc"].poll() is not None and time.time() - m["since"] > 2:      # unplugged: until it is back
                told = m["told"]
                self._end_mic(key)
                self._mics[key] = {**self._hear_mic(*want[key]), "told": True}
                if not told:
                    self._log(LogLine(f"Listen: {self._mic_name(key)} gives no sound. Trying again.", "warning"))
        for key, (src, gain, delay) in want.items():
            if key not in self._mics:
                self._mics[key] = self._hear_mic(src, gain, delay)
                self._log(f"Listen: playing {self._mic_name(key)}.")
            p = self._mics[key]["player"]
            p.gain, p.volume = gain, self.v["listen_vol"].get()
            p.set_device(self.v["listen_dev"].get())

    def _mic_name(self, key):
        n = 1 if key == "mic" else int(key[1:]) + 2
        return f"Microphone {n} ({(self.v['asource'] if n == 1 else self.xmic[n - 2]['src']).get()})"

    def _hear_mic(self, src, gain, delay):
        p = mic_stream(src, SoundPlayer.RATE)
        player = SoundPlayer(p.stdout if p else io.BytesIO(), self.v["listen_dev"].get(), self.v["listen_vol"].get(), delay, self.lines.put)
        player.gain = gain
        return {"src": src, "delay": delay, "proc": p, "player": player, "since": time.time(), "told": False}

    def _end_mic(self, key):
        m = self._mics.pop(key)
        m["player"].ended = True
        m["player"]._end_player()
        if m["proc"] is not None:
            m["proc"].kill()
            m["proc"].wait()

    def _end_mics(self):
        for key in list(self._mics):
            self._end_mic(key)

    def records_what_plays(self):
        """Is what ffrec plays also recorded, as part of the system sound?"""
        dev = self.v["listen_dev"].get()
        return "sys" in self.sounds_in_use() and (dev == "default" or dev + ".monitor" == default_monitor())

    def heard_twice(self):
        """Is the sound of the preview also recorded as part of the system sound?"""
        return self.records_what_plays() and (self.files_to_hear() or self.mics_to_hear())

    def _start_preview(self):
        if self.proc or self.test_proc or self.preview_proc or self._feed_job or self._hide_then:
            return
        if not shutil.which("ffmpeg"):
            messagebox.showerror("ffmpeg not found", INSTALL_FFMPEG)
            return
        if self.main_cam() is None:
            self._set_result("info", NO_PICTURE)
            return
        self._with_feed(self._start_preview_go)

    def _start_preview_go(self):
        if self.proc or self.test_proc or self.preview_proc or (self.v["listen"].get() and self._bg_wait(self._start_preview_go)):
            return
        self._prepare_camera()
        self._prepare_cam_taps()
        cmd = self.build_preview_command()
        if self.v["listen"].get():
            cmd = self._add_players(cmd, any(str(a).startswith(CLOCK) for a in cmd))
        self._log_command(cmd)
        try:
            p = self._spawn(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            links=self._spawn_taps() + [x for x, _delay in self._player_links])
        except OSError as e:
            self._start_players(None)
            self._close_cam_taps()
            messagebox.showerror("Failed to start ffmpeg", str(e))
            return
        self._start_players(p)
        self._attach_cam_readers()
        pw, ph = self._preview_dims()
        self.preview_proc = p
        self.preview_err = []
        self.preview_err_thread = self._collect_stderr(p, self.preview_err)
        self.frame_reader = FrameReader(p.stdout, pw, ph)
        self.frame_reader.start()
        self.btn_preview.config(text="■ Stop preview")
        self._show_placeholder("Starting camera…")
        if self._still:
            self._set_result("warn", "⚠ " + STILL_NOTE)
        else:
            self._set_result("info", "")

    def _stop_preview(self):
        p, self.preview_proc = self.preview_proc, None
        if p and p.poll() is None:
            stop_ffmpeg(p)
            try:
                p.wait(timeout=3)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
        self._release(p)
        if p or self.frame_reader:
            self.frame_reader = None
            self._show_placeholder("Preview off")
        self.btn_preview.config(text="▶ Start preview")

    def _restart_preview(self):
        if self.preview_proc and not self.proc and not self.test_proc:
            self._stop_preview()
            self._start_preview()

    def test_camera(self):
        """Run the real recording pipeline for a few seconds and report what happened."""
        if self.proc or self.test_proc or self._feed_job or self._hide_then:
            return
        if not shutil.which("ffmpeg"):
            messagebox.showerror("ffmpeg not found", INSTALL_FFMPEG)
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
        self._know_sources()
        return rewrite_inputs(self._build_test_cam_raw(i))

    def _build_test_cam_raw(self, i):
        """Test run of additional camera i on its own: its recorded mode, its zoom, flip, shape and
        box, encoded and thrown away, with a small live picture."""
        v = self._values()
        dev = self._path_of(i)
        want, want_fps = (self.xcam[i - 1][k].get() for k in ("res", "fps"))
        if is_source(dev):
            want, want_fps = source_pick(dev, want, want_fps)
        try:
            base_fps = int(v["fps"])
        except (TypeError, ValueError):
            base_fps = 30
        size, rate = pick_mode_for(self._modes_for(dev), (0, 0), wanted=want, wanted_fps=want_fps, fps=base_fps)
        self._solo_size, self._solo_rate = size, int(rate)
        sw, sh = res_wh(size)
        cmd = ["ffmpeg", "-hide_banner", "-nostdin"]
        if v["hw"]:
            cmd += ["-vaapi_device", v["vaapi_device"]]
        cmd += ["-thread_queue_size", "1024", "-f", "v4l2", "-input_format", "mjpeg",
                "-video_size", size, "-framerate", str(rate), "-i", dev]
        chain = []
        view = self._cam_view(i, (sw, sh))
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
                used = self.sounds_in_use()
                info = {"res": self._res_label(), "fps": want, "mic": any(is_mic(k) for k in used), "mon": "sys" in used}
                info["audio"] = bool(used)
            pw, ph = self._preview_dims()
        finally:
            self._solo = None
        self._test_info = info
        self._log_command(cmd)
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
        self._log(LogLine("Camera test: " + msg.replace("\n", " | "), {"error": "error", "warn": "warning"}.get(level, "")))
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
            self._log(LogLine("Zoom check: " + z["msg"], {"error": "error", "warn": "warning"}.get(z["level"], "")))
            self._show_placeholder("Preview off")
            for b in (self.btn_start, self.btn_preview, self.btn_test):
                b.config(state="normal")
            self._refresh_zoom_state()
        pj = self.postjob
        if pj:
            if pj.get("done"):
                self.postjob = None
                self._log(LogLine(pj["msg"], "" if pj["ok"] else "error"))
                self.lbl_status.config(text="Idle")
                self.btn_start.config(state="normal")
                if pj["ok"]:
                    self.out_path = self.last_saved = pj["final"]
                    self.lbl_saved.config(text="Saved: " + shorten(os.path.basename(pj["final"]), 55))
            else:
                self.lbl_status.config(text=f"Encoding the recording… {pj['pct']}%")
        tp = getattr(self, "twopass", None)
        if tp and tp.get("done"):
            self.twopass = None
            self._log(LogLine(tp["msg"], "" if tp["ok"] else "error"))
            self.lbl_status.config(text="Idle")
            self.btn_start.config(state="normal")
            if tp["ok"]:
                self.lbl_saved.config(text="Saved: " + shorten(os.path.basename(tp["path"]), 55))
        f = self.fixing
        if f and f.get("done"):
            self.fixing = None
            self._log(LogLine(f["msg"], "" if f["ok"] else "error"))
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
            self.btn_preview.config(text="▶ Start preview")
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
        used = self.sounds_in_use()              # a selected sound that no camera asks for is not recorded
        v["audio"], v["monitor"] = "mic" in used, "sys" in used
        # what really encodes, and settings that have to fit together (webm, hardware limits)
        v["vcam_dev"] = self._vcam_node() if hasattr(self, "vcam_map") else v["vcam_dev"]
        v["vcam_on"] = v["vcam_on"] and "virtual webcam" not in LACKS       # (a preset from another system can have it on)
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
        # digital zoom: crop the center, then scale back to the chosen size (none at 1.0x)
        wh = self.screen_out() if kind != "camera" else res_wh(v["res"])
        main = self.main_cam() or 0
        crop = self._cam_crop(main) if wh else ""
        # Crop the center and scale back up to the chosen size on the CPU. (scale_vaapi would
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
                plan["why"] = "this ffmpeg has no WHIP output (it needs ffmpeg 8.0 or newer)"
        dev = str(v.get("vcam_dev", "")).strip()
        if v.get("vcam_on") and dev.startswith("/dev/video"):
            plan["vcam"] = dev
        if plan["nets"] and v.get("one_encode"):
            codec = v.get("codec")
            if tracks:
                plan["why"] = "one encode is not used with a separate track for each source"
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
        """(arrangement, margin %, gap %, input number of the background picture, its size when it is a
        video) of the background layout."""
        try:
            mg = max(0, min(20, int(self.v["bg_margin"].get())))
        except ValueError:
            mg = 4
        try:
            gp = max(0, min(10, int(self.v["bg_gap"].get())))
        except ValueError:
            gp = 1
        return (self.v["bg_arr"].get(), mg, gp, idx, self._bg_video() if idx is not None else None)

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

    def _bg_video(self):
        """(width, height) of the background when it is a video, not a picture."""
        path = self._bg_file()
        info = media_info("url:" + path) if path else None
        return (info["w"], info["h"]) if info and not info.get("still") else None

    def _bg_input(self):
        """ffmpeg input of the background; a video starts again at its end."""
        return (["-thread_queue_size", "1024", "-stream_loop", "-1", "-re"] if self._bg_video() else []) + ["-i", self._bg_file()]

    def _compose_graph(self, pres, cells, layout, W, H, fps, ids, positions, all_fps=False,
                       srcs=None, ref_w=None, bg_idx=None, ready=None):
        """Filter chains [0:v]..[n-1:v] (or the pictures `ready`, which have their flip/zoom already) -> [m0]: every picture gets its own flip/zoom (`pres`),
        is scaled (keeping its shape) into its cell, cut to its shape and boxed, then the cells
        are joined. srcs: the (width, height) each input comes in (only its proportions count);
        ref_w: the width of the real picture when this one is a smaller preview."""
        n = len(ids)
        k = (W / ref_w) if ref_w else 1.0
        fc = []
        offsets = []
        for i in range(n):
            parts, source = [], ready[i] if ready else f"{i}:v"
            if (i > 0 or all_fps) and not ready:
                parts.append(f"fps={fps}")
            if pres[i] and not ready:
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
            shape = self._shape_of(ids[i]) if multi else "None"
            if shape in ("None", "Rectangle"):
                if noup:
                    parts += [f"scale=min(iw\\,{cw}):min(ih\\,{ch}):force_original_aspect_ratio=decrease",
                              "format=yuv420p"]
                else:
                    parts += [f"scale={cw}:{ch}:force_original_aspect_ratio=decrease", "format=yuv420p"]
                box = self.box_filter(ids[i], cw, ch, k) if multi else ""
                if box:
                    parts.append(box)
                if not inset:  # (an inset is overlaid centered in its cell instead: no black bars)
                    parts.append(f"pad={cw}:{ch}:(ow-iw)/2:(oh-ih)/2:black")
                parts.append("setsar=1")
                fc.append(f"[{source}]" + ",".join(parts) + f"[c{i}]")
                continue
            if shape == FRAME:
                chain, last, _size = frame_chains(i, source, parts, self._frame_of(ids[i]), cw, ch, fps)
                fc += chain
                self._place_shaped(fc, last, i, cw, ch, fps, inset)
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
            fc.append(f"[{source}]" + ",".join(parts) + f"[p{i}]")
            colour = self.v[BOX_KEYS[min(ids[i], 3)]].get()
            if not re.fullmatch(r"#[0-9a-fA-F]{6}", colour):
                colour = "#ffffff"
            chain, last = shape_masks(
                i, shape, w, h, self._border_px(ids[i], w, h, k), fps, colour[1:],
                alpha=box_opacity(self.v[BOXS_KEYS[min(ids[i], 3)]].get()),
                corner=self._corner_of(ids[i]))
            fc += chain
            self._place_shaped(fc, last, i, cw, ch, fps, inset)
        fc.append(layout_stack(layout, n, cells, W, H, positions, fps, self._pip_n(), offsets,
                               bg=self._bg_params(bg_idx), ids=ids, free=bool(self.v["free_move"].get())))
        return fc

    @staticmethod
    def _place_shaped(fc, last, i, cw, ch, fps, inset):
        if inset:
            fc.append(f"[{last}]null[c{i}]")
        else:  # a cell of the joined picture: the shaped picture on black
            fc.append(f"color=c=black:s={_even(cw)}x{_even(ch)}:r={fps}[b{i}]")
            fc.append(f"[b{i}][{last}]overlay=(main_w-overlay_w)/2:(main_h-overlay_h)/2"
                      f":shortest=1[c{i}]")

    def _extra_modes(self, ids, cams, cells, fps):
        """(size, fps) each additional camera is recorded at: its own choice, or automatic."""
        out, whole = [], bool(self._saving())
        for k, path in enumerate(cams, start=1):
            res, rate = self._mode_of(ids[k])
            out.append(pick_mode_for(self._modes_for(path), cells[k], wanted=res, wanted_fps=rate, fps=fps, whole=whole))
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
            adel.append(self._mic_delay_s(v, "mon_delay"))
        asrc += self.extra_mics()
        adel += self.extra_mic_delays()
        keys = self.sounds_in_use()                   # (in the same order as asrc)
        own = [k for k in keys if is_own(k)]          # these come with the picture: no input of their own
        behind = ["bg"] if "bg" in keys else []       # (always the last one)
        return asrc + [(None, 1.0)] * len(own) + [(None, self._bg_gain()) for _ in behind], adel + [0.0] * len(own + behind), keys

    def _sound_graph(self, v, asrc, akeys, nums, plan, test=False):
        """Filter chains from the sound inputs (their input numbers are `nums`) to what `plan` asks for: a list of
        sounds and mixes for every output. Volumes, effects, ducking and mix. Returns (chains, {key: labels, one for every use}).
        A sound in its own track ('own:mic') has its volume and microphone effects, but no ducking and master effects."""
        fc = []
        mixes = {kind: self._sound_group(kind, akeys) for kind in ("mix", "mics", "chosen") if any(kind in outs for outs in plan)}
        direct = {}
        for outs in plan:
            for key in outs:
                if key not in mixes and not key.startswith("own:"):
                    direct[key] = direct.get(key, 0) + 1
        pools, labels = {}, {}  # labels: key -> labels, one for every output that uses it
        master_fx = self._master_fx()
        duck = (bool(v["duck_on"]) and "mic" in akeys and "sys" in akeys
                and ("mix" in mixes or "chosen" in mixes or direct.get("sys", 0) > 0))
        if duck:
            jm, js = akeys.index("mic"), akeys.index("sys")
        for j, (_src, g) in enumerate(asrc):
            users = sum(akeys[j] in group for group in mixes.values()) + direct.get(akeys[j], 0)
            pools[j] = []
            if duck and j == jm:
                users += 1                    # one more copy steers the ducking
            own = sum(outs.count(f"own:{akeys[j]}") for outs in plan)
            if users + own == 0:
                continue  # nobody uses this source: leave the input unconnected
            chain = ([f"volume={g:.2f}"] if abs(g - 1) > 0.001 else []) + ["aresample=async=1:first_pts=0"]
            if is_own(akeys[j]) and not is_network(self._path_of(int(akeys[j][1:]))[4:]):
                # a file has a few ms without sound where it starts again: fill them each time, not when they add up to 0.1 s
                chain = ["aresample=async=1:first_pts=0:min_hard_comp=0.005"]
            if is_own(akeys[j]):
                # its own delay and the one of all sounds. (Below 0 the pictures are held back, and this sound comes with one.)
                moved = self._sdelay(int(akeys[j][1:])) + max(-5000, min(5000, int(v["audio_delay"]))) / 1000.0
                if abs(moved) > 0.0005:
                    chain.insert(-1, f"asetpts=PTS+({moved:.3f})/TB")
            if akeys[j] == "bg":
                chain[-1] += ":min_hard_comp=0.005"               # (it starts again too)
                late = max(0, min(5000, int(v["audio_delay"]))) / 1000.0 + self._bg_delay()
                if late:
                    chain.insert(-1, f"asetpts=PTS+({late:.3f})/TB")
            if (is_mic(akeys[j]) or akeys[j] == "bg") and self._mic_fx(akeys[j]):
                chain.append(self._mic_fx(akeys[j]))
            if own:                           # its own track is taken before the ducking
                fc.append(f"[{nums[j]}:a]{','.join(chain)},asplit={own + 1}[i{j}]" + "".join(f"[own{j}_{t}]" for t in range(own)))
                labels[f"own:{akeys[j]}"] = [f"own{j}_{t}" for t in range(own)]
                source, chain = f"[i{j}]", ["anull"]
            else:
                source = f"[{nums[j]}:a]"
            if duck and j == js:
                amt = max(1, min(10, int(v["duck_amt"])))
                fc.append(f"{source}{','.join(chain)}[sraw]")
                fc.append(f"[sraw][duckkey]sidechaincompress=threshold=0.02:ratio={2 + amt * 2}:"
                          f"attack=20:release=400:makeup=1[s{j}]")
            else:
                fc.append(f"{source}{','.join(chain)}[s{j}]")
            if users == 1:
                pools[j] = [f"s{j}"]
            else:
                pools[j] = [f"s{j}_{t}" for t in range(users)]
                fc.append(f"[s{j}]asplit={users}" + "".join(f"[{nm}]" for nm in pools[j]))
            if duck and j == jm:
                keyl = pools[j].pop()
                fc.append(f"[{keyl}]anull[duckkey]")
        tail = ",volumedetect" if test else ""
        for name, group in mixes.items():
            out = {"mix": "aout", "mics": "amics", "chosen": "achosen"}[name]
            m = sum(outs.count(name) for outs in plan)
            ins = [pools[j].pop(0) for j in range(len(asrc)) if akeys[j] in group]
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
        """Recording command without a picture: the mix of the microphones (and the system sound) in a sound file.
        With a track for each sound, only the .m4a file holds them all; the other types get a file for each sound."""
        asrc, adel, akeys = self._sound_sources(v)
        cmd = ["ffmpeg", "-hide_banner", "-nostdin"]
        for (src, _g), d in zip(asrc, adel):
            cmd += self._bg_sound_input(self._bg_played()) if src is None else (
                ["-thread_queue_size", "1024"] + (["-itsoffset", f"{d:.3f}"] if d > 0 else []) + ["-f", "pulse", "-i", src])
        outs = self._with_own_tracks(["mix"], akeys) if v["sound_tracks"] else ["mix"]
        fc, labels = self._sound_graph({**v, "audio_delay": 0}, asrc, akeys, range(len(asrc)), [outs])      # (that one is for recordings with a picture)
        enc = audio_encoder_args({"acodec": self.v["acodec"].get(), "abitrate": v["abitrate"]})
        cmd += ["-filter_complex", ";".join(fc)]
        base_path, ext = os.path.splitext(out_path)
        if len(outs) > 1 and ext == ".m4a":
            return cmd + [x for key in outs for x in ("-map", f"[{labels[key][0]}]")] + self._name_tracks(outs) + enc + [out_path]
        for key in outs:
            target = out_path
            if key != "mix":
                k = key.removeprefix("own:")
                target = unique_path(f"{base_path}_{'system' if k == 'sys' else 'background' if k == 'bg' else 'mic1' if k == 'mic' else f'mic{int(k[1:]) + 2}'}{ext}")
                self._out_extras.append(target)
            cmd += ["-map", f"[{labels[key][0]}]"] + enc + [target]
        return cmd

    def _build_multi(self, v, out_path, preview, test):
        """Recording command with additional cameras and/or microphones."""
        kind = self.src_kind()
        cams = self.extra_cams()
        ids = self._ctl_ids()  # camera numbers: 0 = main, then the additional ones in use
        layout, saving = v["layout"], self._saving()
        try:
            fps = int(v["fps"])
        except (TypeError, ValueError):
            fps = 30
        cmd = ["ffmpeg", "-hide_banner"] + ([] if kind == "wayland" else ["-nostdin"])
        if v["hw"]:
            cmd += ["-vaapi_device", v["vaapi_device"]]
        delay = max(-5000, min(5000, int(v["audio_delay"]))) / 1000.0
        v_off = ["-itsoffset", f"{-delay:.3f}"] if delay < 0 else []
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
        cells = [(_even(W), _even(H))] if n == 1 and not bgl else layout_cells(
            layout, W, H, n, positions, self._pip_n(), self._bg_params(), ids)
        modes = self._extra_modes(ids, cams, cells, fps)
        sizes = {}
        for k, path in enumerate(cams, start=1):
            size, rate = modes[k - 1]
            sizes[k] = size
            cmd += (["-thread_queue_size", "1024"] + offs(k) + ["-f", "v4l2"] + ts_opts +
                    ["-input_format", "mjpeg", "-video_size", size, "-framerate", str(rate),
                     "-i", path])
        bg_idx = None
        if bgl and self._bg_file():
            bg_idx = n  # the background picture is the input after the cameras
            cmd += self._bg_input()
        # ---- audio inputs
        base = n + (1 if bg_idx is not None else 0)
        behind = bg_idx                               # the background audio: of the clip that is an input already, or of another file
        if "bg" in akeys and v["bg_src"] != BG_CLIP:
            behind, base = base, base + 1
            cmd += self._bg_sound_input(self._bg_played())
        for (src, _g), d in zip(asrc, adel):
            if src is None:
                continue
            tot = max(0.0, delay) + d  # the audio delay (positive) + this microphone's Delay
            cmd += (["-thread_queue_size", "1024"] + (["-itsoffset", f"{tot:.3f}"] if tot > 0 else [])
                    + ["-f", "pulse", "-i", src])
        nums = [ids.index(int(a[1:])) if is_own(a) else behind if a == "bg" else base + j for j, a in enumerate(akeys)]

        # ---- filter graph
        zoom_vf = self._primary_vf(v, kind)
        fc = []
        alone = []                                    # the sources saved by themselves: (name of the file, title, picture, sound)
        if n == 1 and not bgl:
            if self._deco_on(ids[0]):  # shape and box of a picture that is not joined
                fc.append(f"[0:v]{zoom_vf or 'null'}[b0]")
                chains, _sz = self._deco("b0", "m0", ids[0], _even(W), _even(H), fps)
                fc += chains
            else:
                fc.append(f"[0:v]{zoom_vf or 'null'}[m0]")
        else:
            srcs = [src0] + [tuple(int(x) for x in sizes[k].split("x")) for k in range(1, n)]
            if zoom_vf.endswith(":flags=bilinear"):    # Resized once: this scale makes the format of the layout too, or the scale of
                zoom_vf += ",format=yuv420p"           # the layout does all the work again for it, with the size already right.
            pres = [zoom_vf] + [self._cam_view(ids[k], srcs[k]) for k in range(1, n)]
            behind_too = bool(saving and bgl and v["save_bg"] and (bg_idx is not None or "bg" in akeys))
            if saving:                                # a second copy of every picture, before it gets its place, shape and box
                for k, i in enumerate(ids):
                    chain = ([f"fps={fps}"] if k else []) + ([pres[k]] if pres[k] else [])
                    fc.append(f"[{k}:v]{','.join(chain + ['split=2'])}[mix{k}][whole{k}]")
                    (sw, sh), even = srcs[k], tuple(map(_even, srcs[k]))
                    back = f"scale={even[0]}:{even[1]},setsar=1," if (k and self._cam_crop(i)) or (sw, sh) != even else ""   # (a zoom cuts)
                    fc.append(f"[whole{k}]{back}format=yuv420p[alone{k}]")
                    alone.append((f"cam{i + 1}", f"Camera {i + 1}", f"alone{k}", self._camera_sound(i, akeys)))
            joined = self._compose_graph(pres, cells, layout, W, H, fps, ids, positions, srcs=srcs,
                                         bg_idx=bg_idx, ready=[f"mix{k}" for k in range(n)] if saving else None)
            if behind_too:
                joined[-1] = joined[-1].replace("[bg]", ",split=2[bg][alonebg]", 1)          # (the first one is where it is made)
                alone.append(("background", "Background", "alonebg", "bg" if "bg" in akeys else None))
            fc += joined
            if any(is_own(a) or a == "bg" for a in akeys):
                # The joined picture changes whenever one of its sources does, up to twice per frame, and the encoder then
                # runs two frames late: too much beside the sound of the same file.
                fc = [f.replace("[m0]", "[j0]") for f in fc] + [f"[j0]fps={fps}[m0]"]
        fc = self._wrap_whole(fc, W, H, fps)
        if preview:
            pw, ph = self._preview_dims()
            fc.append("[m0]split=2[r0][p0]")
            fc.append(f"[p0]fps={self.preview_fps(fps)},scale={pw}:{ph}:force_original_aspect_ratio=decrease,"
                      f"pad={pw}:{ph}:(ow-iw)/2:(oh-ih)/2:black,format=rgb24[vp]")
        op = self._out_plan(v, saving == SAVE_TRACKS, test)
        nets, share, whip, vcam = op["nets"], op["share"], op["whip"], op["vcam"]
        own_net = bool(nets) and not share           # live outputs with an encode of their own
        picture = "r0" if preview else "m0"
        if own_net or whip or vcam:
            names = ["sf0"] + (["ss0"] if own_net else []) + (["sw0"] if whip else []) + (["sc0"] if vcam else [])
            fc.append(f"[{picture}]split={len(names)}" + "".join(f"[{x}]" for x in names))
            picture = "sf0"
            if own_net:
                sc = f"scale=-2:{STREAM_HEIGHT[v['stream_res']]}," if v["stream_res"] in STREAM_HEIGHT else ""
                fc.append(f"[ss0]{sc}format=nv12,hwupload[sv]" if v["hw"]
                          else f"[ss0]{sc}format=yuv420p[sv]")
            if whip:  # WebRTC wants H.264 and Opus, at most 720p is sent
                fc.append("[sw0]scale=-2:'min(720,ih)',format=nv12,hwupload[wv]" if v["hw"] else
                          "[sw0]scale=-2:'min(720,ih)',format=yuv420p[wv]")
            if vcam:
                fc.append("[sc0]format=yuv420p[vc]")
        pictures = [picture] + [pic for _name, _title, pic, _key in alone]
        if v["hw"]:
            fc += [f"[{pic}]format=nv12,hwupload[e{k}]" for k, pic in enumerate(pictures)]
            pictures = [f"e{k}" for k in range(len(pictures))]
        # ---- sound: the mix of all of them, and for a source by itself the sound that was chosen for it (the camera test does without)
        plan = [["mix"] if any_audio else []] + [[key] if key and not test else [] for *_what, key in alone]
        titles = []
        if saving == SAVE_TRACKS:                     # everything in one file
            titles = ["Mix"] * len(plan[0]) + ["Background audio" if key == "bg" else self._audio_title(int(name[3:]) - 1, key)
                                               for name, _title, _pic, key in alone if key and not test]
            plan = [sum(plan, [])]
        own_tracks = v["sound_tracks"] and not test
        if own_tracks:
            plan = [self._with_own_tracks(outs, akeys) for outs in plan]
        n_extra_mix = (1 if own_net else 0) + (1 if whip else 0)
        if any_audio:
            chains, labels = self._sound_graph(v, asrc, akeys, nums, plan + [["mix"]] * n_extra_mix, test)  # (the live outputs get the mix)
            fc += chains
        tap_out = []
        if not test:
            opened = [src0 if kind == "camera" else self._screen_in()] + [res_wh(sizes[k]) for k in range(1, n)]
            fc, tap_out = self._tap_graph(fc, ids, fps, opened)
        cmd += ["-filter_complex", ";".join(fc)]

        # ---- outputs
        enc = self._enc_opts(v, "tee" if share else "rec")
        base_path, ext = os.path.splitext(out_path or "")
        if v["raw"] and base_path.endswith(".raw"):   # (it is encoded afterwards)
            base_path, ext = base_path[:-4], ".raw" + ext
        self._out_extras = []

        def sound(outs):
            """-map options of the sound streams of one output file (or -an)."""
            o = [x for key in outs for x in ("-map", f"[{labels[key].pop(0)}]")]
            return o + (audio_encoder_args(v) if outs else ["-an"])

        for k, outs in enumerate(plan):               # the file of the recording, then those of its sources
            if saving == SAVE_TRACKS:
                o = [x for t, (pic, title) in enumerate(zip(pictures, ["Mix"] + [a[1] for a in alone]))
                     for x in ("-map", f"[{pic}]", f"-metadata:s:v:{t}", f"title={title}")]
            else:
                o = ["-map", f"[{pictures[k]}]"]
            o += sound(outs)
            if titles or (own_tracks and len(outs) > 1):
                o += self._name_tracks(outs, titles)
            o += enc
            target = out_path
            if test:
                o += ["-t", str(TEST_SECONDS), "-f", "null", "-"]
            elif k:
                target = f"{base_path}_{alone[k - 1][0]}{ext}"
                self._out_extras.append(target)
                o.append(target)
            else:
                if outs:
                    self._sync_plan.append((target, 0, nums[0]))
                if share:  # one encode: the file and the live outputs from the same packets
                    members = [tee_member(self._file_fmt(v), target)] + [
                        tee_member(fmt, tgt, onfail="ignore", **({"select": "v:0,a:0"} if outs else {}), **opt)
                        for _kind, fmt, tgt, opt in nets]
                    o += ["-flags", "+global_header", "-f", "tee", "|".join(members)]
                else:
                    o.append(target)
            cmd += o
        if own_net:  # the live outputs get an encode of their own: constant bitrate, key frame every 2 s
            cmd += ["-map", "[sv]"] + self._stream_enc(v)
            if any_audio:
                cmd += sound(["mix"]) + ["-ar", "44100"]
            else:
                cmd += ["-an"]
            if len(nets) == 1:
                _kind, fmt, tgt, opt = nets[0]
                cmd += ["-f", fmt] + [x for kv in opt.items() for x in ("-" + kv[0], str(kv[1]))] + [tgt]
            else:
                cmd += ["-flags", "+global_header", "-f", "tee", "|".join(
                    tee_member(fmt, tgt, onfail="ignore", **opt) for _kind, fmt, tgt, opt in nets)]
        if whip:  # WebRTC: H.264 + Opus, to a WHIP server
            cmd += ["-map", "[wv]"] + video_encoder_args(v, "live", codec="H.264")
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
        self._know_sources()
        cmd = rewrite_inputs(self._build_command_raw(out_path, preview, test), feed=not test)
        self._timed = {}
        if (not test and self.v["auto_sync"].get() and self.main_cam() is not None
                and (self.src_kind() != "camera" or self.extra_cams() or self._bg_sound() or self._saving())):
            cmd, self._timed = one_clock(cmd)
            cmd = read_ahead(cmd)
        return even_cameras(cmd)     # (one camera with its sound is corrected afterwards: see _maybe_fix_sync)

    def _build_command_raw(self, out_path, preview=False, test=False):
        """Recording command. preview=True adds a second, tiny raw-video output on stdout for the
        live view; test=True runs TEST_SECONDS and discards the output (with a mic level check)."""
        v = self._values()
        self._out_extras = []
        self._sync_plan = []
        if self.main_cam() is None:
            return self._build_audio_only(v, out_path)
        if (self.extra_cams() or self.extra_mics() or v["layout"] == LAYOUT_BG or self._bg_sound()
                or self._deco_on(self.main_cam() or 0) or any(is_own(k) for k in self.sounds_in_use())
                or (v["sound_tracks"] and not test and len(self.sounds_in_use()) > 1) or (not test and (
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
                tot = max(0.0, delay) + self._mic_delay_s(v, "mon_delay")
                cmd += (["-thread_queue_size", "1024"] +
                        (["-itsoffset", f"{tot:.3f}"] if tot > 0 else []) +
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
        if not zoom_vf and is_source(self.cam_path()) and source_fit(self.cam_path(), v["res"], v["fps"]):
            zoom_vf = "null"                         # (rewrite_inputs puts the scaling in front of it)
        if v["hw"]:
            chain = [c for c in (zoom_vf, "format=nv12", "hwupload") if c]
            cmd += ["-vf", ",".join(chain)]
        elif zoom_vf:
            cmd += ["-vf", zoom_vf]
        # (a screen that ffmpeg reads itself has a kind of pixels that an mkv cannot hold)
        self._raw_copy = bool(v.get("raw")) and not zoom_vf and not v["hw"] and kind != "x11"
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
            vf = f"fps={self.preview_fps(v['fps'])}," + (pz + "," if pz else "") + f"scale={pw}:{ph}"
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

    def _screen_in(self):
        """(w, h) of the pictures that _video_input just asked for."""
        return tuple(self._feed_size) if self.src_kind() == "wayland" else tuple(self.screen_geom()[:2])

    def _tap_graph(self, fc, ids, recorded=None, sizes=None):
        """Cameras that are shown alone (in their own preview window, or in the Preview tab) get their own picture out of ffmpeg: the input
        is split, one copy feeds the normal graph, the other goes to a pipe of its own.
        Returns (filter chains, extra output arguments)."""
        taps = {i: t for i, t in self._cam_taps.items() if t["link"] and (i in ids or i == BEHIND)}
        number = {**{i: k for k, i in enumerate(ids)}, BEHIND: len(ids)}        # of the input: the background comes after the cameras
        if not taps:
            return fc, []
        extra = []
        for i in taps:
            k = number[i]
            fc = [f.replace(f"[{k}:v]", f"[x{k}a]") for f in fc]
        for i, t in taps.items():
            k = number[i]
            w, h = t["size"]
            view = "" if i == BEHIND else self._cam_view(i, sizes[k] if sizes else None)
            used = any(f"[x{k}a]" in f for f in fc)  # does the normal graph still use this input?
            if used:
                fc.append(f"[{k}:v]split=2[x{k}a][x{k}b]")
            fc.append((f"[x{k}b]" if used else f"[{k}:v]") + (view + "," if view else "") +
                      f"fps={self.preview_fps(recorded)},scale={w}:{h}:force_original_aspect_ratio=decrease,"
                      f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,format=rgb24[cp{k}]")
            extra += ["-map", f"[cp{k}]", "-an", "-f", "rawvideo", "-pix_fmt", "rgb24", t["link"].address]
        return fc, extra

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
        cells = layout_cells(layout, pw, ph, n, positions, self._pip_n(), bgp, ids)
        try:
            fps = int(v["fps"])
        except (TypeError, ValueError):
            fps = 30
        wh = self.screen_out() if kind != "camera" else res_wh(v["res"])
        W, H = wh or (1920, 1080)
        src0 = (W, H)
        if layout == LAYOUT_BG:
            W, H = self._bg_size()
        rec_cells = layout_cells(layout, W, H, n, positions, self._pip_n(), bgp, ids)
        rec_modes = self._extra_modes(ids, cams, rec_cells, fps)
        cmd = (["ffmpeg", "-hide_banner"] + ([] if kind == "wayland" else ["-nostdin"]) +
               ["-loglevel", "warning", "-fflags", "nobuffer"])
        if kind == "camera":
            mode_res, mode_fps = pick_preview_mode(self._modes_for(self.cam_path()), v["res"], fps, cells[0][0])
            if self._cam_hw(ids[0]):  # the camera's zoom depends on the mode: use the recorded one
                mode_res, mode_fps = v["res"], fps
            cmd += ["-f", "v4l2", "-input_format", "mjpeg", "-video_size", mode_res,
                    "-framerate", str(mode_fps), "-i", self.cam_path()]
        else:
            cmd += self._video_input(self.preview_fps(), want=self._preview_dims())
        opened = [res_wh(mode_res) if kind == "camera" else self._screen_in()]
        for k, path in enumerate(cams, start=1):
            size, rate = rec_modes[k - 1]
            if not self._cam_hw(ids[k]):
                size, rate = pick_preview_mode(self._modes_for(path), size, rate, cells[k][0])
            opened.append(res_wh(size))
            cmd += ["-f", "v4l2", "-input_format", "mjpeg", "-video_size", size,
                    "-framerate", str(rate), "-i", path]
        bg_idx = None
        if layout == LAYOUT_BG and self._bg_file():
            bg_idx = n
            cmd += self._bg_input()
        pres = [self._cam_view(ids[k], opened[k]) for k in range(n)]
        srcs = [src0] + [tuple(int(x) for x in rec_modes[k][0].split("x")) for k in range(n - 1)]
        fc = self._compose_graph(pres, cells, layout, pw, ph, self.preview_fps(), ids, positions,
                                 all_fps=True, srcs=srcs, ref_w=W, bg_idx=bg_idx)
        fc = self._wrap_whole(fc, pw, ph, self.preview_fps(), ph / H)
        fc.append(f"[m0]scale={pw}:{ph},format=rgb24[vp]")
        fc, extra = self._tap_graph(fc, ids, sizes=opened)
        return cmd + ["-filter_complex", ";".join(fc), "-map", "[vp]", "-f", "rawvideo", "pipe:1"] + extra

    def build_preview_command(self):
        self._know_sources()
        cmd = rewrite_inputs(self._build_preview_command_raw(), rates=False, feed=True, most=self.preview_fps())     # (the graph has the rate of the preview)
        if self.v["auto_sync"].get() and self.extra_cams() and cmd.count("-i") > 1:     # as in a recording: see build_command
            delays = [self._vdelay(i) for i in self._ctl_ids()]
            cmd, timed = one_clock(cmd, delays)
            if timed:
                cmd = files_live(cmd, delays)
        return even_cameras(cmd)

    def _build_preview_command_raw(self):
        """Standalone live preview: a cheap camera mode with the same aspect ratio."""
        cams = self.extra_cams()
        if cams or self.v["layout"].get() == LAYOUT_BG:
            return self._build_preview_multi(cams)
        main = self.main_cam() or 0
        if self.src_kind() != "camera":
            pw, ph = self._preview_dims()
            head = (["ffmpeg", "-hide_banner"] + ([] if self.src_kind() == "wayland" else ["-nostdin"])
                    + ["-loglevel", "warning", "-fflags", "nobuffer"]
                    + self._video_input(self.preview_fps(), want=self._preview_dims()))
            pz = self._view_final(0, self._screen_in())
            vf = f"fps={self.preview_fps()}," + (pz + "," if pz else "") + f"scale={pw}:{ph}"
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
        pz = self._view_final(main, res_wh(mode_res))
        vf = f"fps={self.preview_fps()}," + (pz + "," if pz else "") + f"scale={pw}:{ph}"
        head = ["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "warning",
                "-fflags", "nobuffer", "-f", "v4l2", "-input_format", "mjpeg",
                "-video_size", mode_res, "-framerate", str(mode_fps),
                "-i", self.cam_path()]
        if self._deco_on(main):
            return head + self._pv_one(main, vf, pw, ph, res_wh(res)[0])
        return head + ["-vf", vf, "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"]

    # ---------------------------------------------------------- recording
    def start(self):
        if self.proc or self.test_proc or self.zcheck or self.fixing or self._feed_job or self._hide_then:
            return
        if not shutil.which("ffmpeg"):
            messagebox.showerror("ffmpeg not found", INSTALL_FFMPEG)
            return
        folder = os.path.expanduser(self.v["folder"].get())
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError as e:
            messagebox.showerror("Folder error", str(e))
            return
        self._extras_changed()  # (this also switches to mkv for a track for each source)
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
        if self._bg_wait(self.start):
            return
        name = self._file_name()
        self._own_folder = None
        if self._saving() == SAVE_FILES:              # all of its files go in a folder with the name of the recording
            first, n = name, 1
            while os.path.exists(os.path.join(folder, name)):
                name, n = f"{first}_{n}", n + 1
            folder = self._own_folder = os.path.join(folder, name)      # (made when ffmpeg starts)
        self.out_path = unique_path(os.path.join(
            folder, f"{name}.{self._container()}"))
        self.post_final = None
        self.rec_sound_only = sound_only
        if self.v["capture"].get() == CAPTURE_MODES[2] and not sound_only:
            pv = self._values()["post"]
            self.post_final = unique_path(os.path.join(folder, f"{name}.{pv['container']}"))
            self.out_path = unique_path(os.path.join(folder, f"{name}.raw.mkv"))
        self._stop_preview()  # release the camera before recording

        def go():
            self._warn_still()
            self._hide_first(self._start_go)
        self._with_feed(go)

    # ---- system tray while recording
    HIDE_TIME = 400                              # ms: the desktop takes a moment to make a window disappear

    def _hide_first(self, go):
        """go() after all windows are hidden, when that is chosen: so they are not in the first pictures of a screen. They are only
        minimized when there is no tray icon to stop the recording with."""
        if "tray" in LACKS or not self.v["tray_hide"].get():       # (a preset from another system can have it on)
            go()
            return
        self._hide_then = go
        self.lbl_status.config(text="Hiding the windows…")
        for b in (self.btn_start, self.btn_preview, self.btn_test):
            b.config(state="disabled")
        self._tray_start()

    def _no_tray(self, why):
        """There is no tray icon. Before a recording, the windows go to the taskbar or the dock; `why` is written in its log, which starts empty."""
        self._tray_stop()
        if not self._hide_then:
            self._log(f"{why} The windows are open again.")
        else:
            self._tray_why = f"{why} The windows are minimized."
            self.minimize()
            self.tray_hidden = True
            self.after(self.HIDE_TIME, self._hidden_go)

    def _hidden_go(self):
        go, self._hide_then = self._hide_then, None
        if go:
            for b in (self.btn_start, self.btn_preview, self.btn_test):
                b.config(state="normal")
            self.lbl_status.config(text="Idle")
            go()

    def _tray_start(self):
        """Start the tray icon; the windows are hidden as soon as the icon is confirmed to be there."""
        self._tray_stop()
        try:
            p = start_tray(TRAY_CODE)
        except OSError as e:
            self._no_tray(f"System tray: could not start ({e}).")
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
                    if self._hide_then and not self.tray_hidden:
                        self.withdraw()
                        self.tray_hidden = True
                        self.after(self.HIDE_TIME, self._hidden_go)
                elif ev.startswith("FAIL"):
                    p = None
                    self._no_tray("System tray: " + ev[5:])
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
            self._no_tray("System tray stopped" + (": " + err[-1] if err else "") + ".")
        elif not self.tray_ready and time.time() - self._tray_t0 > 5:
            self._no_tray("System tray did not start in time.")
        elif self.tray_ready and time.time() - self._tray_label_t >= 1.0:
            self._tray_label_t = time.time()
            self._tray_tell("label " + self.lbl_status.cget("text").replace("\n", " "))

    def _tray_tell(self, text):
        try:
            self.tray.stdin.write((text + "\n").encode())
            self.tray.stdin.flush()
        except (OSError, ValueError):
            pass

    def tray_flash(self, on):
        """The Stop button is orange now, or red again: the tray icon too."""
        if self.tray and self.tray_ready:
            self._tray_tell(f"flash {int(on)}")

    def _tray_show_window(self):
        self.deiconify()
        self.lift()
        try:
            self.focus_force()
        except ValueError:
            pass

    def _tray_stop(self):
        """Remove the tray icon and bring the windows back."""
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
        want_preview = bool(self.v["rec_preview"].get()) and not self.rec_sound_only and not self.tray_hidden
        self._prepare_cam_taps(panel=want_preview)
        cmd = self.build_command(self.out_path, preview=want_preview)
        if self.v["listen"].get() and self.v["listen_rec"].get():
            cmd = self._add_players(cmd, True, recording=True)
        self._save_config()
        self._prepare_camera()
        self._drain_lines()
        self.clear_log()  # every recording starts with a fresh log
        if self.main_cam() == 0 and self.src_kind() != "camera":
            self._log_area(self.screen_area(*self.whole_screen()[:2]))
            self._note_still()
        self._starts, self._cur_in, self._screen_t0 = {}, None, None
        self._enc_hist, self._rec_t0, self._lag_min, self._stop_target = [], time.time(), None, None
        self._noise_seen = self._noise_noted = False
        self._log(ffmpeg_in_use())
        self._log_command(cmd)
        if self.tray_hidden:
            if self.tray is None:
                self._log(self._tray_why)
            self._log("Recording in the background: " + ("use the tray icon" if self.tray else "open the minimized window") + " to stop. There is no preview.")
            self._show_placeholder("No preview: ffrec was hidden when the recording started")
        self._log_audio_sources()
        if self.v["listen"].get() and self.v["listen_rec"].get() and self.heard_twice():
            self._log("Note: what you listen to is also part of the system sound, so the recording has it twice.")
        if self.rec_sound_only:
            self._log("No camera or screen is in use: only the sound is recorded.")
            if any(self.v[k].get() for k in ("stream_on", "hls_on", "dash_on", "whip_on", "vcam_on")):
                self._log("Note: the live outputs need a picture, so they are not used in this recording.")
        else:
            for line in self._bad_pictures():
                self._log(line)
            if self._stream_target(self._values()):
                self._log("Live stream on (the key is hidden in this log).")
            self._start_live_server(self._values())
            op = self._out_plan(self._values(), self._saving() == SAVE_TRACKS)
            if op["why"]:
                self._log("Note: " + op["why"] + ".")
            if op["share"]:
                self._log("One encode feeds the file and the live outputs (tee).")

        try:
            if self._own_folder:
                os.makedirs(self._own_folder)
            self.proc = self._spawn(
                cmd, stderr=subprocess.PIPE,
                stdout=subprocess.PIPE if want_preview else subprocess.DEVNULL,
                links=self._spawn_taps() + [x for x, _delay in self._player_links])
        except OSError as e:
            self._start_players(None)
            self._close_cam_taps()
            self._drop_empty_folder()
            self._tray_stop()
            messagebox.showerror("Failed to start ffmpeg", str(e))
            return
        self._start_players(self.proc)
        self._attach_cam_readers()
        if want_preview:
            pw, ph = self._preview_dims()
            self.frame_reader = FrameReader(self.proc.stdout, pw, ph)
            self.frame_reader.start()
            self._show_placeholder("Starting camera…")

        self.rec_screen = self.src_kind() != "camera"
        self.share_lost = None
        self._prog = (None, time.time())
        self.stopping = False
        self.rec_begun, self._stop_asked, self._outputs = False, False, []
        self.lbl_saved.config(text="")
        self.lbl_status.config(text="Starting…")
        self.start_time = time.time()
        threading.Thread(target=self._reader, args=(self.proc,), daemon=True).start()
        self.btn_start.config(state="disabled")      # (Stop can be used when it has begun, see _watch_begin)
        self.btn_stop.config(state="disabled")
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
                line = ffmpeg_line(p)
                if line:
                    self.lines.put(line)
        line = ffmpeg_line(buf)
        if line:
            self.lines.put(line)

    # ---- how long to keep recording after Stop, from the encoder's speed
    def _true_progress(self, line):
        """ffmpeg's progress line has the time of the output that is furthest. That is the sound that is played, when there is
        one (see AHEAD): the line with the time and speed of the recording."""
        m = re.search(r"time=(\d+):(\d+):([\d.]+)", line)
        past = time.time() - self._rec_t0
        if not m:
            return line
        out = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
        if out < past + AHEAD_BY / 2:
            return line
        out = max(0.0, out - AHEAD_BY)
        line = line.replace(m.group(0), f"time={int(out // 3600):02d}:{int(out // 60 % 60):02d}:{out % 60:05.2f}")
        return re.sub(r"speed=\s*[\d.e+]+x", f"speed={out / max(0.1, past):.3g}x", line)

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
        # the time before the first picture is no measure of the speed, unless the encoder is far behind by now
        begun = [x for x in recent if x[1] > 0]
        if begun and (t1 - begun[0][0] >= 1.0 or (t1 - self._rec_t0) - o1 < 1.0):
            recent = begun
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
        if at_press - out < 0.7:      # not behind: a speed below 1 is only the uneven pace of the sources. If something is
            return 0.0, target        # still missing after the delay, it is waited for (see _caught_up)
        need = max(0.0, target - out) / min(speed, 4.0)
        extra = max(0.0, need - delay)
        if extra > 0:
            extra += 1.0  # a little margin
        return min(extra, STOP_EXTRA_MAX), target

    BEGIN_WAIT = 10                              # seconds: a source that gives nothing must not take the Stop button away for ever

    def _watch_begin(self, stat):
        """Notice when the recording has really begun, which is when it can be stopped. ffmpeg writes "Output #..." for a file once every
        source of it has given its first picture or sound; the cameras can need a second or more for that."""
        names = [os.path.basename(p) for p in (self.out_path, *self._out_extras) if p]
        begun = all(any(n in line for line in self._outputs) for n in names)
        if not begun and stat:                   # (a name can be written in another way there)
            begun = re.search(r"time=[\d:.]*[1-9]" if self.rec_sound_only else r"frame=\s*[1-9]", stat) is not None
        if not begun:
            if time.time() - self.start_time < self.BEGIN_WAIT:
                return
            self._log(f"Note: the recording has not begun after {self.BEGIN_WAIT} seconds. Stop can be used now.")
        self.rec_begun, self._begun_at = True, time.monotonic()
        self.rec_limit, self._soon_told = None, False
        if self.v["rec_limit_on"].get():
            self.rec_limit = max(1, int(self.v["rec_limit"].get()))
            self._log(f"The recording stops by itself after {clock(self.rec_limit)}, counted from now. The extra time after Stop is added.")
        self.btn_stop.config(state="normal")
        if self._stop_asked:
            self.stop()

    rec_limit = None                             # seconds: the chosen time of the recording that runs

    def time_left(self):
        """Seconds until this recording stops by itself, or None."""
        return None if self.rec_limit is None or not self.rec_begun else max(0.0, self.rec_limit - (time.monotonic() - self._begun_at))

    def ends_soon(self):
        """Is it the last minute of the chosen time? For a minute or less: the last 10 seconds."""
        left = self.time_left()
        return left is not None and not self.stopping and left <= (60 if self.rec_limit > 60 else 10)

    def _play(self, notes):
        threading.Thread(target=play_notes, args=(self.v["listen_dev"].get(), notes), daemon=True).start()

    def _watch_limit(self):
        """Stop when the chosen time is over. It can be switched off during the recording, which then goes on until Stop."""
        if self.time_left() is None or self.stopping:
            return
        if not self.v["rec_limit_on"].get():
            self.rec_limit = None
            self._log("The recording time was switched off: the recording goes on until Stop.")
            self.show_record_button()
        elif self.time_left() <= 0:
            self._log(f"The chosen time of {clock(self.rec_limit)} is over: stopping.")
            self.stop()
        elif self.ends_soon() and not self._soon_told:
            self._soon_told = True
            if self.v["rec_sound"].get():
                if self.records_what_plays():
                    self._log("No beep before the end: it would be in the recording, which has the system sound.")
                else:
                    self._play(ENDS_SOON)

    def stop(self):
        """Keep recording for the configured extra seconds (plus the time the encoder still needs to
        catch up), then stop gracefully."""
        if self.proc and not self.rec_begun:     # from the tray icon: as soon as there is something to stop
            self._stop_asked = True
            return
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
        self.lbl_status.config(text="Finalizing file…")
        for i in range(4):
            f = self.feed_of(i)
            if f is not None and f.behind >= 1:
                self._log(f"Camera {i + 1} was {clock(f.behind)} behind live at the end: what it sent in that time is not in the video.")
        for p in self._players:
            if p.steady:                         # (the others end with ffmpeg)
                p.end()
        stop_ffmpeg(self.proc)
        self.after(20000, self._force_kill)

    def open_video(self):
        if self.last_saved and os.path.exists(self.last_saved):
            open_path(self.last_saved)

    def open_folder(self):
        """Open the folder of the last recording, with the file selected when the file
        manager supports it (GNOME Files, Nemo, Dolphin...); otherwise just open the folder."""
        if not self.last_saved or not os.path.exists(self.last_saved):
            return
        show_in_folder(self.last_saved)

    def _force_kill(self):
        if self.proc and self.proc.poll() is None:
            self._log(LogLine("ffmpeg did not exit in time, terminating.", "warning"))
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
                last_stat = self._true_progress(last_stat)
                self._note_progress(last_stat)
            if not self.rec_begun and not self.stopping:
                self._watch_begin(last_stat)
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
                if self.time_left() is not None:
                    txt += f"  stops in {clock(self.time_left())}"
                if self.rec_begun:
                    self.lbl_status.config(text=txt)
            self._watch_limit()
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
        self._log(LogLine(f"Desktop sharing stopped: {why}. Finishing the recording like a manual Stop.", "warning"))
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
        notify(tr("Desktop recording has stopped"))
        self.share_lost = None
        self.bell()
        self._tray_show_window()
        messagebox.showwarning("Desktop recording stopped", msg, parent=self)

    def _log_audio_sources(self):
        """Say which device each microphone really is, and warn when it is muted or at 0%."""
        used, labels, unused = self.sounds_in_use(), [], []
        rows = [("mic", self.v["asource"])] + [(f"x{k}", r["src"]) for k, r in enumerate(self.xmic)]
        for n, (key, src) in enumerate(rows, start=1):
            if key in used:
                labels.append((f"Microphone {n}", src.get()))
            elif key in self.sounds_ticked():
                unused.append(f"Microphone {n}")
        if unused:
            self._log("Sound: not recorded, because no camera in use has it in its Sound box (Video tab): "
                      + ", ".join(unused) + ".")
            if not used:
                self._log("⚠ This recording has no sound.")
        for key in used:
            if is_own(key):
                self._log("Sound: " + self._sound_name(key) + ", its own sound.")
            elif key == "bg":
                self._log(f"Sound: background audio: {os.path.basename(self._bg_sound())}, volume {self._bg_gain() * 100:.0f}%{self._bg_part_text()}.")
        if self._bg_found()[1]:
            self._log("⚠ No background audio: " + self._bg_found()[1])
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

    def _drop_empty_folder(self):
        """The recording failed: the folder that was made for its files goes away, unless one of them has something in it."""
        if not self._own_folder:
            return
        try:
            for path in (self.out_path, *self._out_extras):
                if os.path.exists(path) and not os.path.getsize(path):
                    os.remove(path)
            os.rmdir(self._own_folder)
        except OSError:
            pass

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
            if any(is_mic(k) for k in self.sounds_in_use()):
                self._check_silence(self.out_path)
            for extra in self._out_extras:
                if os.path.exists(extra):
                    self._log(f"Also saved: {extra}")
        else:
            self.lbl_status.config(text="Failed — see log")
            self._log(LogLine(f"ffmpeg exited with code {rc}; no output file was written.", "error"))
            self._drop_empty_folder()
        self._release(self.proc)
        self.proc, self.rec_begun, self.rec_limit = None, False, None
        if ok and self.v["rec_sound"].get():
            self._play(ENDED)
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
            self._log(LogLine(f"Could not start the web server on port {v['serve_port']}: {e}", "error"))

    def _maybe_two_pass(self):
        v = self._values()
        if self.rec_sound_only or not (v["two_pass"] and v["rc"] != RATE_MODES[0] and v["engine"] == "sw"
                and v["codec"] != "AV1" and self.out_path):
            return
        self.twopass = {"done": False}
        self.lbl_status.config(text="Re-encoding with two passes…")
        self.btn_start.config(state="disabled")

        def work(job, paths, vals):
            done = [two_pass_encode(path, vals) for path in paths]
            job["ok"], _msg, job["path"] = done[0]
            job["msg"] = "\n".join(msg for _ok, msg, _path in done)
            job["done"] = True
        paths = [self.out_path] + [x for x in self._out_extras if os.path.exists(x)]
        threading.Thread(target=work, args=(self.twopass, paths, v), daemon=True).start()

    def _maybe_fix_sync(self):
        """Compare when ffmpeg got the first picture and the first sound. This is logged, and
        corrected afterwards (without re-encoding) when the auto-correct switch is on. A recording with
        a screen or several cameras is already on one clock: only the times are logged."""
        if self._timed:
            self._report_clock()
            return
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

    def _report_clock(self):
        """Log when each source of a recording on one clock really started."""
        ids, parts, bad = self._ctl_ids(), [], []
        monitor = default_monitor()
        for n, src in self._timed.items():
            name = (("screen" if self._kind_of(ids[n]) != "camera" else f"camera {ids[n] + 1}") if n < len(ids)
                    else "system sound" if src == monitor else "microphone")
            late = self._starts.get(n, 0) - self._clock_t0
            if abs(late) > 60:
                bad.append(name)
            else:
                parts.append(f"{name} {late * 1000:.0f} ms")
        self._log("Sync: all sources are on one clock. They started after: " + ", ".join(parts) + ".")
        v = self._values()
        held = [(f"Camera {i + 1}", self._vdelay(i)) for i in ids]
        held += [(n, self._mic_delay_s(v, k)) for n, k, on in (("Microphone 1", "mic_delay", "audio"), ("System sound", "mon_delay", "monitor"), ("Background audio", "bg_delay", "bg_on")) if v[on]]
        held += [(f"sound of camera {i + 1}", self._sdelay(i)) for i in ids if self._own_sound(i)]
        held = [f"{n} {s * 1000:.0f} ms" for n, s in held if s]
        if held:
            self._log("Sync: delays set by hand, added to that: " + ", ".join(held) + ". Set them to 0 if they were for the start times.")
        if bad:
            self._log("Sync: no start time from ffmpeg for: " + ", ".join(bad) + ".")

    def _fix_worker(self, job):
        done = [fix_sync(path, delta) for path, delta in job["jobs"]]
        job.update(ok=all(ok for ok, _msg in done), msg="\n".join(msg for _ok, msg in done), done=True)


if __name__ == "__main__":
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "qt"))
    import ffrec_qt
    sys.exit(ffrec_qt.main())
