#!/usr/bin/env python3
"""ffrec - small Tkinter GUI for recording a V4L2 webcam + PulseAudio with ffmpeg.

Requirements (Ubuntu / Zorin):
    sudo apt install ffmpeg v4l-utils python3-tk
Optional (nicer GNOME-like look, follows your light/dark setting):
    pip install sv-ttk      (inside a venv, or with --break-system-packages)
"""

import glob
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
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
    "ui_font": "System default",
    "ui_font_size": 10,
}
SYSTEM_FONT = "System default"


def default_videos_dir():
    try:
        out = subprocess.run(["xdg-user-dir", "VIDEOS"], capture_output=True,
                             text=True, timeout=3).stdout.strip()
        if out:
            return out
    except Exception:
        pass
    return os.path.expanduser("~/Videos")


def list_video_devices():
    return sorted(glob.glob("/dev/video*"),
                  key=lambda p: int(re.sub(r"\D", "", p) or 0)) or ["/dev/video0"]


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
PREVIEW_FPS = 10          # frames per second sent to the preview (cheap on the CPU)
TEST_SECONDS = 5          # length of the camera test

STATUS_COLORS = {
    False: {"ok": "#26a269", "warn": "#c64600", "error": "#c01c28", "info": "gray"},
    True: {"ok": "#8ff0a4", "warn": "#ffa348", "error": "#ff7b63", "info": "gray"},
}


def preview_size(res):
    """Even-sized (w, h) that fits PREVIEW_MAX and keeps the aspect ratio of `res`."""
    try:
        w, h = (int(x) for x in res.split("x"))
    except ValueError:
        return PREVIEW_MAX
    scale = min(PREVIEW_MAX[0] / w, PREVIEW_MAX[1] / h)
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
         "The camera rejected this resolution/FPS. Press 'Detect modes' and pick a listed mode."),
    ]
    for cond, msg in rules:
        if cond:
            return msg
    tail = [l for l in text.splitlines() if l.strip() and "speed=" not in l][-3:]
    return "ffmpeg failed:\n" + "\n".join(tail) if tail else "ffmpeg failed (no details)."


def analyze_test(rc, text, res, want_fps, with_audio, hw):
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
                warn(f"The microphone looks silent (peak {peak:.0f} dB). Check the Source, "
                     "the mute switch, and speak during the test.")
            else:
                extra.append(f"Microphone OK (peak {peak:.0f} dB)")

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

    # Slim flat scrollbar
    style.configure("Vertical.TScrollbar", background=THUMB, troughcolor=BG, bordercolor=BG,
                    lightcolor=THUMB, darkcolor=THUMB, arrowcolor=MUTED, gripcount=0,
                    relief="flat", arrowsize=12, borderwidth=0)
    active = [("active", THUMB_HOVER)]
    style.map("Vertical.TScrollbar", background=active, lightcolor=active, darkcolor=active)

    # Dropdown list of comboboxes
    root.option_add("*TCombobox*Listbox.background", FIELD)
    root.option_add("*TCombobox*Listbox.foreground", TEXT)
    root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
    root.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")
    root.option_add("*TCombobox*Listbox.relief", "flat")
    root.option_add("*TCombobox*Listbox.borderWidth", 0)


def font_choices():
    fams = sorted({f for f in tkfont.families() if not f.startswith("@")}, key=str.lower)
    return [SYSTEM_FONT] + fams


def set_ui_font(root, family, size):
    """Apply an interface font to the Tk/ttk named fonts (sv-ttk has its own named fonts)."""
    body = ("TkDefaultFont", "TkTextFont", "TkMenuFont",
            "SunValleyBodyFont", "SunValleyBodyStrongFont")
    for name in tkfont.names(root):
        if name.startswith("SunValley") or name in body + ("TkHeadingFont", "TkCaptionFont"):
            f = tkfont.nametofont(name, root)
            if family:
                f.configure(family=family)
            if size and name in body:
                f.configure(size=size)


def gnome_settings():
    """Return (dark, font_family, font_size) from GNOME settings. FFREC_THEME=light|dark overrides."""
    def gs(key):
        try:
            out = subprocess.run(["gsettings", "get", "org.gnome.desktop.interface", key],
                                 capture_output=True, text=True, timeout=2).stdout.strip()
            return out.strip("'")
        except Exception:
            return ""

    forced = os.environ.get("FFREC_THEME", "").lower()
    if forced in ("light", "dark"):
        dark = forced == "dark"
    else:
        dark = "dark" in gs("color-scheme") or "dark" in gs("gtk-theme").lower()
    family, size = "", 0
    m = re.match(r"(.+?)\s+(\d+(?:\.\d+)?)$", gs("font-name"))
    if m:
        family, size = m.group(1), int(float(m.group(2)))
    return dark, family, size


def apply_theme(root):
    """Use sv-ttk (rounded, libadwaita-like) following the GNOME light/dark setting and system
    font; fall back to the built-in flat theme if sv-ttk is not installed.
    Returns (field_bg, text_fg, border, is_dark) for the plain tk widgets."""
    try:
        import sv_ttk
    except ImportError:
        apply_flat_theme(root)
        return FIELD, TEXT, BORDER, False

    dark, family, size = gnome_settings()
    sv_ttk.set_theme("dark" if dark else "light", root)
    if dark:
        bg, fg, field, border, danger = "#1c1c1c", "#fafafa", "#2a2a2a", "#3d3d3d", "#ff7b63"
    else:
        bg, fg, field, border, danger = "#fafafa", "#1c1c1c", "#ffffff", "#d5d5d5", "#c01c28"
    root.configure(bg=bg)

    root.system_font = family  # used when the font setting is "System default"

    ttk.Style(root).configure("Danger.TButton", foreground=danger)
    return field, fg, border, dark


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.log_colors = apply_theme(self)
        self.title("FFmpeg Webcam Recorder")
        self.resizable(False, False)

        self.proc = None
        self.out_path = None
        self.last_saved = None
        self.start_time = 0.0
        self.stopping = False
        self.lines = queue.Queue()
        self.modes = dict(DEFAULT_MODES)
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
            "ui_font": tk.StringVar(value=cfg["ui_font"]),
            "ui_font_size": tk.IntVar(value=cfg["ui_font_size"]),
        }
        self._apply_font()
        for key in ("ui_font", "ui_font_size"):
            self.v[key].trace_add("write", lambda *_: self._apply_font())

        self._build_ui()
        for var in self.v.values():
            var.trace_add("write", lambda *_: self._refresh_state())
        self._detect_modes()
        self._refresh_state()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(200, self._poll)
        self.after(100, self._tick_preview)

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        pad = {"padx": 8, "pady": 4}
        root = ttk.Frame(self, padding=10)
        root.grid(sticky="nsew")

        # Video
        vf = ttk.LabelFrame(root, text="Video")
        vf.grid(row=0, column=0, sticky="ew", **pad)
        vf.columnconfigure(1, weight=1)

        ttk.Label(vf, text="Camera").grid(row=0, column=0, sticky="w", **pad)
        self.cb_device = ttk.Combobox(vf, textvariable=self.v["device"],
                                      values=list_video_devices(), width=18)
        self.cb_device.grid(row=0, column=1, sticky="ew", **pad)
        self.cb_device.bind("<<ComboboxSelected>>",
                            lambda e: (self._detect_modes(), self._restart_preview()))
        ttk.Button(vf, text="Detect modes", command=self._detect_modes).grid(
            row=0, column=2, **pad)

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

        # Encoding
        ef = ttk.LabelFrame(root, text="Encoding")
        ef.grid(row=1, column=0, sticky="ew", **pad)
        ef.columnconfigure(1, weight=1)

        ttk.Checkbutton(ef, text="Hardware acceleration (VAAPI H.264)",
                        variable=self.v["hw"], style="Switch.TCheckbutton").grid(row=0, column=0, columnspan=3,
                                                    sticky="w", **pad)
        self.chk_lp = ttk.Checkbutton(ef, text="Low-power encoder (-low_power 1)",
                                      variable=self.v["lowpower"], style="Switch.TCheckbutton")
        self.chk_lp.grid(row=1, column=0, columnspan=3, sticky="w", padx=24, pady=2)
        ttk.Label(ef, text="VAAPI device").grid(row=2, column=0, sticky="w", **pad)
        self.ent_vaapi = ttk.Entry(ef, textvariable=self.v["vaapi_device"])
        self.ent_vaapi.grid(row=2, column=1, columnspan=2, sticky="ew", **pad)

        self.lbl_q = ttk.Label(ef, text="Quality (QP, lower = better)")
        self.lbl_q.grid(row=3, column=0, sticky="w", **pad)
        ttk.Spinbox(ef, from_=10, to=40, width=6, textvariable=self.v["quality"]).grid(
            row=3, column=1, sticky="w", **pad)

        ttk.Label(ef, text="Container").grid(row=4, column=0, sticky="w", **pad)
        ttk.Combobox(ef, textvariable=self.v["container"], values=CONTAINERS,
                     width=8, state="readonly").grid(row=4, column=1, sticky="w", **pad)

        # Audio
        af = ttk.LabelFrame(root, text="Audio")
        af.grid(row=2, column=0, sticky="ew", **pad)
        af.columnconfigure(1, weight=1)

        ttk.Checkbutton(af, text="Record audio", variable=self.v["audio"],
                        style="Switch.TCheckbutton").grid(
            row=0, column=0, columnspan=2, sticky="w", **pad)
        ttk.Label(af, text="Source").grid(row=1, column=0, sticky="w", **pad)
        self.ent_asrc = ttk.Entry(af, textvariable=self.v["asource"])
        self.ent_asrc.grid(row=1, column=1, sticky="ew", **pad)
        ttk.Label(af, text="Quality (AAC bitrate)").grid(row=2, column=0, sticky="w", **pad)
        self.cb_ab = ttk.Combobox(af, textvariable=self.v["abitrate"],
                                  values=AUDIO_BITRATES, width=8, state="readonly")
        self.cb_ab.grid(row=2, column=1, sticky="w", **pad)

        # Output
        of = ttk.LabelFrame(root, text="Output")
        of.grid(row=3, column=0, sticky="ew", **pad)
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

        # Controls
        cf = ttk.Frame(root)
        cf.grid(row=4, column=0, sticky="ew", **pad)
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
        self.lbl_status = ttk.Label(cf, text="Idle")
        self.lbl_status.pack(side="left", padx=12)

        # Right column: live preview, camera test and log
        rc = ttk.Frame(root)
        rc.grid(row=0, column=1, rowspan=5, sticky="nsew", padx=8, pady=4)

        pf = ttk.LabelFrame(rc, text="Camera preview")
        pf.pack(fill="x")
        box = tk.Frame(pf, width=PREVIEW_MAX[0], height=PREVIEW_MAX[1], bg="#111111")
        box.pack(padx=10, pady=10)
        box.pack_propagate(False)
        self.preview_label = tk.Label(box, text="Preview off", bg="#111111", fg="#8a8a8a", bd=0)
        self.preview_label.place(relx=0.5, rely=0.5, anchor="center")

        pb = ttk.Frame(pf)
        pb.pack(fill="x", padx=10)
        self.btn_preview = ttk.Button(pb, text="▶ Live preview", command=self.toggle_preview)
        self.btn_preview.pack(side="left", padx=(0, 6))
        self.btn_test = ttk.Button(pb, text="✔ Test camera", command=self.test_camera)
        self.btn_test.pack(side="left")
        ttk.Checkbutton(pf, text="Show preview while recording", variable=self.v["rec_preview"],
                        style="Switch.TCheckbutton").pack(anchor="w", padx=10, pady=(10, 0))
        self.lbl_result = ttk.Label(pf, text="", wraplength=PREVIEW_MAX[0], justify="left")
        self.lbl_result.pack(anchor="w", fill="x", padx=10, pady=10)

        apf = ttk.LabelFrame(rc, text="Appearance")
        apf.pack(fill="x", pady=(8, 0))
        apf.columnconfigure(1, weight=1)
        ttk.Label(apf, text="Font").grid(row=0, column=0, sticky="w", padx=(10, 6), pady=8)
        ttk.Combobox(apf, textvariable=self.v["ui_font"], values=font_choices(),
                     state="readonly", width=22).grid(row=0, column=1, sticky="ew", pady=8)
        ttk.Label(apf, text="Size").grid(row=0, column=2, padx=(10, 4))
        ttk.Spinbox(apf, from_=8, to=18, width=4, textvariable=self.v["ui_font_size"]).grid(
            row=0, column=3, padx=(0, 10))

        logf = ttk.Frame(rc)
        logf.pack(fill="both", expand=True, pady=(8, 0))
        self.log = tk.Text(logf, height=10, width=56, state="disabled", wrap="word",
                           font=("monospace", 9), relief="flat", borderwidth=0,
                           padx=8, pady=6, bg=self.log_colors[0], fg=self.log_colors[1],
                           insertbackground=self.log_colors[1], highlightthickness=1,
                           highlightbackground=self.log_colors[2],
                           highlightcolor=self.log_colors[2])
        sb = ttk.Scrollbar(logf, orient="vertical", command=self.log.yview)
        self.log.configure(yscrollcommand=sb.set)
        self.log.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        self.locked_widgets = [self.cb_device, self.cb_res, self.cb_fps]

    # ------------------------------------------------------------ helpers
    def _browse(self):
        d = filedialog.askdirectory(initialdir=self.v["folder"].get())
        if d:
            self.v["folder"].set(d)

    def _detect_modes(self):
        modes = detect_modes(self.v["device"].get())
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
        audio = self.v["audio"].get()
        self.ent_asrc.state(["!disabled"] if audio else ["disabled"])
        self.cb_ab.state(["!disabled"] if audio else ["disabled"])
        name = render_name(self.v["template"].get(), self.v["res"].get(),
                           self.v["fps"].get())
        self.lbl_preview.config(text=f"→ {name}.{self.v['container'].get()}")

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
            with open(CONFIG_FILE, "w") as f:
                json.dump(data, f, indent=2)
        except Exception:
            pass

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
                    self._photo = tk.PhotoImage(
                        data=b"P6 %d %d 255\n" % (r.w, r.h) + frame, format="PPM")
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

    def _start_preview(self):
        if self.proc or self.test_proc or self.preview_proc:
            return
        if not shutil.which("ffmpeg"):
            messagebox.showerror("ffmpeg not found", "Install it with: sudo apt install ffmpeg")
            return
        cmd = self.build_preview_command()
        self._log("$ " + " ".join(shlex.quote(c) for c in cmd))
        try:
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 stdin=subprocess.DEVNULL)
        except OSError as e:
            messagebox.showerror("Failed to start ffmpeg", str(e))
            return
        pw, ph = preview_size(self.v["res"].get())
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
        if self.proc or self.test_proc:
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
        cmd = self.build_command(None, preview=True, test=True)
        self._log("$ " + " ".join(shlex.quote(c) for c in cmd))
        try:
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 stdin=subprocess.DEVNULL)
        except OSError as e:
            messagebox.showerror("Failed to start ffmpeg", str(e))
            return
        pw, ph = preview_size(self.v["res"].get())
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

    def _test_finished(self, rc):
        self.test_err_thread.join(timeout=1)
        text = "\n".join(self.test_err)
        try:
            want = int(self.v["fps"].get())
        except ValueError:
            want = 30
        level, msg = analyze_test(rc, text, self.v["res"].get(), want,
                                  bool(self.v["audio"].get()), bool(self.v["hw"].get()))
        self._set_result(level, msg)
        self._log("Camera test: " + msg.replace("\n", " | "))
        if level == "error":
            for line in self.test_err[-6:]:
                self._log(line)
        self.test_proc = None
        self.frame_reader = None  # the last picture stays on screen
        if self._photo is None:
            self._show_placeholder("No picture")
        self.btn_test.config(state="normal", text="✔ Test camera")
        self.btn_preview.config(state="normal")
        self.btn_start.config(state="normal")

    def _check_aux(self):
        """Called every 200 ms: notice when the preview or the test process has ended."""
        p = self.preview_proc
        if p and p.poll() is not None:  # preview died by itself, usually an error
            self.preview_err_thread.join(timeout=0.5)
            text = "\n".join(self.preview_err)
            for line in self.preview_err[-5:]:
                self._log(line)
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
    def build_command(self, out_path, preview=False, test=False):
        """Recording command. preview=True adds a second, tiny raw-video output on stdout for the
        live view; test=True runs TEST_SECONDS and discards the output (with a mic level check)."""
        v = {k: var.get() for k, var in self.v.items()}
        cmd = ["ffmpeg", "-hide_banner", "-nostdin"]
        if v["hw"]:
            cmd += ["-vaapi_device", v["vaapi_device"]]
        cmd += ["-thread_queue_size", "1024", "-f", "v4l2", "-input_format", "mjpeg",
                "-video_size", v["res"], "-framerate", str(v["fps"]),
                "-i", v["device"]]
        if v["audio"]:
            af = "aresample=async=1:first_pts=0" + (",volumedetect" if test else "")
            cmd += ["-thread_queue_size", "1024", "-f", "pulse", "-i", v["asource"],
                    "-af", af]
        if v["hw"]:
            cmd += ["-vf", "format=nv12,hwupload", "-c:v", "h264_vaapi"]
            if v["lowpower"]:
                cmd += ["-low_power", "1"]
            cmd += ["-qp", str(v["quality"])]
        else:
            cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", str(v["quality"])]
        if v["audio"]:
            cmd += ["-c:a", "aac", "-b:a", v["abitrate"]]
        else:
            cmd += ["-an"]
        if test:
            cmd += ["-t", str(TEST_SECONDS), "-f", "null", "-"]
        else:
            cmd.append(out_path)
        if preview:
            pw, ph = preview_size(v["res"])
            cmd += ["-an", "-vf", f"fps={PREVIEW_FPS},scale={pw}:{ph}", "-pix_fmt", "rgb24"]
            if test:
                cmd += ["-t", str(TEST_SECONDS)]
            cmd += ["-f", "rawvideo", "pipe:1"]
        return cmd

    def build_preview_command(self):
        """Standalone live preview: a cheap camera mode with the same aspect ratio."""
        try:
            fps = int(self.v["fps"].get())
        except ValueError:
            fps = 30
        res = self.v["res"].get()
        mode_res, mode_fps = pick_preview_mode(self.modes, res, fps)
        pw, ph = preview_size(res)
        return ["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "warning",
                "-fflags", "nobuffer", "-f", "v4l2", "-input_format", "mjpeg",
                "-video_size", mode_res, "-framerate", str(mode_fps),
                "-i", self.v["device"].get(),
                "-vf", f"fps={PREVIEW_FPS},scale={pw}:{ph}", "-pix_fmt", "rgb24",
                "-f", "rawvideo", "pipe:1"]

    # ---------------------------------------------------------- recording
    def start(self):
        if self.proc or self.test_proc:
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

        name = render_name(self.v["template"].get(), self.v["res"].get(),
                           self.v["fps"].get())
        self.out_path = unique_path(os.path.join(
            folder, f"{name}.{self.v['container'].get()}"))
        want_preview = bool(self.v["rec_preview"].get())
        cmd = self.build_command(self.out_path, preview=want_preview)
        self._save_config()
        self._stop_preview()  # release the camera before recording
        self._log("$ " + " ".join(shlex.quote(c) for c in cmd))

        try:
            self.proc = subprocess.Popen(
                cmd, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE if want_preview else subprocess.DEVNULL)
        except OSError as e:
            messagebox.showerror("Failed to start ffmpeg", str(e))
            return
        if want_preview:
            pw, ph = preview_size(self.v["res"].get())
            self.frame_reader = FrameReader(self.proc.stdout, pw, ph)
            self.frame_reader.start()
            self._show_placeholder("Starting camera…")

        self.stopping = False
        self.start_time = time.time()
        threading.Thread(target=self._reader, args=(self.proc,), daemon=True).start()
        self.btn_start.config(state="disabled")
        self.btn_stop.config(state="normal")
        self._set_open_enabled(False)
        self.btn_preview.config(state="disabled")
        self.btn_test.config(state="disabled")
        for w in self.locked_widgets:
            w.state(["disabled"])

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
            subprocess.Popen(["xdg-open", self.last_saved],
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
                    capture_output=True, timeout=5)
                if r.returncode == 0:
                    return
            except Exception:
                pass
        subprocess.Popen(["xdg-open", os.path.dirname(self.last_saved)],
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

    def _apply_font(self):
        family = self.v["ui_font"].get()
        if family == SYSTEM_FONT:
            family = getattr(self, "system_font", "")
        try:
            size = int(self.v["ui_font_size"].get())
        except (tk.TclError, ValueError):
            return
        set_ui_font(self, family, max(7, min(24, size)))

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
                else:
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
                txt = (f"● REC  {m_t.group(1) if m_t else ''}  "
                       f"{m_f.group(1) if m_f else '?'} fps  "
                       f"speed {m_s.group(1) if m_s else '?'}")
                if m_d and m_d.group(1) != "0":
                    txt += f"  dropped {m_d.group(1)}"
                self.lbl_status.config(text=txt)
            rc = self.proc.poll()
            if rc is not None:
                self._finished(rc)
        self.after(200, self._poll)

    def _finished(self, rc):
        elapsed = time.time() - self.start_time
        ok = os.path.exists(self.out_path or "") and os.path.getsize(self.out_path) > 0
        if ok:
            self.last_saved = self.out_path
            self._set_open_enabled(True)
            self.lbl_status.config(text=f"Saved: {os.path.basename(self.out_path)}")
            self._log(f"Finished ({elapsed:.0f}s). Saved to {self.out_path}")
        else:
            self.lbl_status.config(text="Failed — see log")
            self._log(f"ffmpeg exited with code {rc}; no output file was written.")
        self.proc = None
        self.frame_reader = None
        self._show_placeholder("Preview off")
        self.btn_preview.config(state="normal")
        self.btn_test.config(state="normal")
        self.btn_start.config(state="normal")
        self.btn_stop.config(state="disabled")
        self.cb_device.state(["!disabled"])
        self.cb_res.state(["!disabled", "readonly"])
        self.cb_fps.state(["!disabled", "readonly"])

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
        self._save_config()
        self.destroy()


if __name__ == "__main__":
    App().mainloop()
