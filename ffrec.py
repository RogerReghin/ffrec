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
}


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
    Returns (field_bg, text_fg, border) colors for the plain tk log widget."""
    try:
        import sv_ttk
    except ImportError:
        apply_flat_theme(root)
        return FIELD, TEXT, BORDER

    dark, family, size = gnome_settings()
    sv_ttk.set_theme("dark" if dark else "light", root)
    if dark:
        bg, fg, field, border, danger = "#1c1c1c", "#fafafa", "#2a2a2a", "#3d3d3d", "#ff7b63"
    else:
        bg, fg, field, border, danger = "#fafafa", "#1c1c1c", "#ffffff", "#d5d5d5", "#c01c28"
    root.configure(bg=bg)

    if family:
        body = size and max(9, size - 1)
        for name in tkfont.names(root):
            if name.startswith("SunValley") or name in (
                    "TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont",
                    "TkCaptionFont"):
                f = tkfont.nametofont(name, root)
                f.configure(family=family)
                if body and name in ("TkDefaultFont", "TkTextFont", "TkMenuFont",
                                     "SunValleyBodyFont", "SunValleyBodyStrongFont"):
                    f.configure(size=body)

    ttk.Style(root).configure("Danger.TButton", foreground=danger)
    return field, fg, border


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
        }

        self._build_ui()
        for var in self.v.values():
            var.trace_add("write", lambda *_: self._refresh_state())
        self._detect_modes()
        self._refresh_state()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(200, self._poll)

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
        self.cb_device.bind("<<ComboboxSelected>>", lambda e: self._detect_modes())
        ttk.Button(vf, text="Detect modes", command=self._detect_modes).grid(
            row=0, column=2, **pad)

        ttk.Label(vf, text="Resolution").grid(row=1, column=0, sticky="w", **pad)
        self.cb_res = ttk.Combobox(vf, textvariable=self.v["res"], width=18,
                                   state="readonly")
        self.cb_res.grid(row=1, column=1, sticky="ew", **pad)
        self.cb_res.bind("<<ComboboxSelected>>", lambda e: self._update_fps_list())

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
        self.btn_open = ttk.Button(cf, text="▶ Open video", command=self.open_video,
                                   state="disabled")
        self.btn_open.pack(side="left", padx=4)
        self.lbl_status = ttk.Label(cf, text="Idle")
        self.lbl_status.pack(side="left", padx=12)

        logf = ttk.Frame(root)
        logf.grid(row=5, column=0, sticky="ew", **pad)
        self.log = tk.Text(logf, height=8, width=80, state="disabled", wrap="word",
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

    # ------------------------------------------------------------ command
    def build_command(self, out_path):
        v = {k: var.get() for k, var in self.v.items()}
        cmd = ["ffmpeg", "-hide_banner", "-nostdin"]
        if v["hw"]:
            cmd += ["-vaapi_device", v["vaapi_device"]]
        cmd += ["-thread_queue_size", "1024", "-f", "v4l2", "-input_format", "mjpeg",
                "-video_size", v["res"], "-framerate", str(v["fps"]),
                "-i", v["device"]]
        if v["audio"]:
            cmd += ["-thread_queue_size", "1024", "-f", "pulse", "-i", v["asource"],
                    "-af", "aresample=async=1:first_pts=0"]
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
        cmd.append(out_path)
        return cmd

    # ---------------------------------------------------------- recording
    def start(self):
        if self.proc:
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
        cmd = self.build_command(self.out_path)
        self._save_config()
        self._log("$ " + " ".join(shlex.quote(c) for c in cmd))

        try:
            self.proc = subprocess.Popen(cmd, stderr=subprocess.PIPE,
                                         stdout=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
        except OSError as e:
            messagebox.showerror("Failed to start ffmpeg", str(e))
            return

        self.stopping = False
        self.start_time = time.time()
        threading.Thread(target=self._reader, args=(self.proc,), daemon=True).start()
        self.btn_start.config(state="disabled")
        self.btn_stop.config(state="normal")
        self.btn_open.config(state="disabled")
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
            self.btn_open.config(state="normal")
            self.lbl_status.config(text=f"Saved: {os.path.basename(self.out_path)}")
            self._log(f"Finished ({elapsed:.0f}s). Saved to {self.out_path}")
        else:
            self.lbl_status.config(text="Failed — see log")
            self._log(f"ffmpeg exited with code {rc}; no output file was written.")
        self.proc = None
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
        self._save_config()
        self.destroy()


if __name__ == "__main__":
    App().mainloop()
