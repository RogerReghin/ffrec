"""Joins the window and the recording code.

The class Recorder of ffrec.py has everything that records: building the ffmpeg command, Start and Stop with the extra
seconds, the log reader, the live preview, the camera test, the zoom check, Wayland screen sharing, the tray, two-pass
and sync fixing, hardware zoom... `Host` runs its methods and gives them what they need from the window:

 * `Host.v` holds objects with get() and set() that read and write the settings of the tabs (`cfg`), so the methods
   see what the tabs show, and what they set shows on the tabs.
 * A method of `Recorder` is taken over on first use (`__getattr__`); what is defined here comes first.
 * The buttons and labels that the methods change (Start, Stop, the status line...) are small adapters over the
   widgets of the same name (`Wrap`). A widget that is not in the .ui file is ignored.
 * `after()` is a QTimer, and the message boxes are Qt message boxes (`Messages`)."""
import inspect
import json
import queue
import re
import threading
import time
import types

import shiboken6
from PySide6.QtCore import QEvent, QObject, QTimer, Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QAbstractButton, QApplication, QComboBox, QLabel, QMessageBox, QSlider,
                               QWidget)

from qtbase import AREA_UI, IMAGE_UI, regional, tr, widget_set
from windows import AreaDialog, ImageDialog, LabelAdapter, PictureWindow

# Settings that are not in `Host.v`: they are lists, see `xcam`, `xmic` and `cams`.
NOT_VARS = ("xmics", "xcams", "camcfg", "folded")


def normalise(core, cfg):
    """Clean up a preset when it is loaded: a setting that holds
    something the program does not know goes back to a value it does."""
    d = core.DEFAULTS

    def pick(key, allowed, default=None):
        if cfg.get(key) not in allowed:
            cfg[key] = d[key] if default is None else default

    for key in ("bg_arr", "device"):
        cfg[key] = core.US_SPELLING.get(cfg.get(key), cfg.get(key))
    for old, new in core.US_SPELLING.items():
        if isinstance(cfg.get("xcams"), str):
            cfg["xcams"] = cfg["xcams"].replace(json.dumps(old), json.dumps(new))

    def clamp(keys, lo, hi, kind=int, nd=None):
        for k in keys:
            try:
                val = kind(float(cfg[k]))
            except (TypeError, ValueError, KeyError):
                val = d[k]
            val = max(lo, min(hi, val))
            cfg[k] = round(val, nd) if nd is not None else val

    clamp(("preview_cam",), 0, 5)
    if not isinstance(cfg.get("folded"), list):
        cfg["folded"] = None
    pick("codec", core.VIDEO_CODECS, "H.264")
    pick("hwapi", core.HW_APIS, core.HW_APIS[0])
    pick("rc", core.RATE_MODES, core.RATE_MODES[0])
    pick("preset", core.ENC_PRESETS, "veryfast")
    pick("acodec", core.AUDIO_CODECS, "AAC")
    pick("bg_arr", core.BG_ARRANGEMENTS)
    pick("bg_size", core.BG_SIZES)
    clamp(("bg_gain",), 0, 200)
    clamp(("bg_delay",), 0, 5000)
    clamp(("bg_start", "bg_early"), 0, core.PART_MOST, float, 3)
    pick("stream_res", core.STREAM_RES)
    pick("layout", core.LAYOUTS, core.LAYOUTS[0])
    pick("save_sources", core.SAVE_SOURCES)
    pick("pip_grid", core.PIP_GRIDS, "3x3")
    for k in core.BOX_KEYS:
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", str(cfg.get(k, ""))):
            cfg[k] = "#ffffff"
    for k in core.BOXS_KEYS:
        pick(k, core.BOX_STYLES)
    clamp(core.VDELAY_KEYS, 0, 5000)
    for k in core.AUD_KEYS:
        old = core.AUDIO_OLD_NAMES.get(cfg.get(k), cfg.get(k))
        cfg[k] = old if old in core.AUDIO_CHOICES else d[k]
    for k in core.SHAPE_KEYS:
        pick(k, core.SHAPES)
    for k in core.ROUND_KEYS:                    # 0 was saved by mistake up to v1.63.0 (the field allowed nothing else)
        if cfg.get(k) == 0:
            cfg[k] = d[k]
    clamp(core.ROUND_KEYS, core.ROUND_MIN, core.ROUND_MAX, float, 2)
    for k in core.BSIZE_KEYS:
        cfg[k] = str(cfg.get(k)) if str(cfg.get(k)) in core.BSIZES else "Auto"
    clamp(core.MX_KEYS + core.MY_KEYS, -100, 100)
    n = int(cfg["pip_grid"][0])
    for k in core.POS_KEYS:
        cfg[k] = core.pip_code(cfg.get(k), n) or core.pip_code(d[k], n)
    cfg["fps"] = str(cfg.get("fps"))
    return cfg


# ---------------------------------------------------------------------------- stand-ins
class Dummy:
    """Stands in for a widget the .ui file does not have: every call does nothing."""

    def __init__(self, text=""):
        self._text = text

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *a, **k: self

    def __call__(self, *a, **k):
        return self

    def __bool__(self):
        return True

    def __getitem__(self, key):
        return ""

    def __setitem__(self, key, value):
        pass

    def get(self, *a):
        return self._text

    def cget(self, key):
        return self._text if key == "text" else ""

    def state(self, spec=None):
        return ()

    def config(self, **kw):
        if "text" in kw:
            self._text = kw["text"]

    configure = config


class Wrap(Dummy):
    """What the recording code expects of a button, label or list (state, config(text=...), cget), over a Qt widget."""

    def __init__(self, getter):
        super().__init__()
        self._getter = getter

    @property
    def w(self):
        return self._getter()

    def state(self, spec=None):
        w = self.w
        if w is None:
            return ()
        if spec is None:
            return ("disabled",) if not w.isEnabled() else ()
        for s in spec:
            if s == "disabled":
                w.setEnabled(False)
            elif s == "!disabled":
                w.setEnabled(True)
        return ()

    def config(self, **kw):
        w = self.w
        if "text" in kw:
            self._text = kw["text"]
            if isinstance(w, (QLabel, QAbstractButton)):
                w.setText(tr(kw["text"]))
        if ("from_" in kw or "to" in kw) and isinstance(w, QSlider) and not w.property("divisor"):
            w.blockSignals(True)
            w.setRange(int(kw.get("from_", w.minimum())), int(kw.get("to", w.maximum())))
            w.blockSignals(False)
        if "state" in kw and w is not None:
            w.setEnabled(kw["state"] not in ("disabled",))
        if "foreground" in kw and isinstance(w, QLabel):
            w.setStyleSheet(f"color: {kw['foreground']};")
        if "image" in kw and kw["image"] == "" and isinstance(w, QLabel):
            w.clear()

    configure = config

    def cget(self, key):
        w = self.w
        if key == "text" and isinstance(w, (QLabel, QAbstractButton)):
            return w.text()
        if key == "state" and w is not None:
            return "normal" if w.isEnabled() else "disabled"
        return ""

    def get(self, *a):
        w = self.w
        if isinstance(w, QComboBox):
            return w.currentText()
        return self.cget("text")

    def set(self, value):
        w = self.w
        if w is not None:
            widget_set(w, value)

    def grid(self, *a, **k):
        if self.w is not None:
            self.w.setVisible(True)

    def grid_remove(self, *a, **k):
        if self.w is not None:
            self.w.setVisible(False)

    def __setitem__(self, key, value):
        w = self.w
        if key == "values" and isinstance(w, QComboBox):
            cur = w.currentText()
            w.blockSignals(True)
            w.clear()
            w.addItems([str(x) for x in value])
            i = w.findText(cur)
            w.setCurrentIndex(max(0, i))
            w.blockSignals(False)
        elif key == "state" and w is not None:
            w.setEnabled(value != "disabled")
        elif key == "text":
            self.config(text=value)

    def __getitem__(self, key):
        return self.cget(key)


class RecordWrap(Wrap):
    """`btn_start` or `btn_stop` of the recording code: one button on the screen, which is Stop once a recording has begun. Each of the two
    remembers if it can be used, and the button shows the one that counts now."""

    def __init__(self, getter, host, name):
        super().__init__(getter)
        self.host = host
        self.on = name == "btn_start"

    def config(self, **kw):
        if "state" in kw:
            self.on = kw["state"] != "disabled"
        self.host.show_record_button()

    configure = config


class PreviewWrap(Wrap):
    """The button that starts and stops the preview. While it cannot (`on` is false), its arrow can still choose what is shown in a recording."""
    on = True

    def __init__(self, getter, host):
        super().__init__(getter)
        self.host = host

    def config(self, **kw):
        if "state" in kw:
            self.on = kw.pop("state") != "disabled"
        super().config(**kw)
        pv = self.host.page("preview")
        if pv is not None:
            pv.show_preview_button()

    configure = config


class NumberWrap(Wrap):
    """A label with a decimal number, shown with the decimal sign of the regional settings."""

    def config(self, **kw):
        if "text" in kw:
            kw["text"] = regional(kw["text"])
        super().config(**kw)

    configure = config


def coerce(raw, default):
    """`raw` as a value of the type of `default`, or `default` when that is not possible."""
    try:
        if isinstance(default, bool):
            if isinstance(raw, str):
                return raw.strip().lower() in ("1", "true", "yes", "on")
            return bool(raw)
        if isinstance(default, int):
            return int(float(raw))
        if isinstance(default, float):
            return float(raw)
        return str(raw)
    except (TypeError, ValueError):
        return default


class Var:
    """One setting: get() and set() over the settings of the tabs."""

    def __init__(self, host, key):
        self.host, self.key = host, key

    def get(self):
        return coerce(self.host.read(self.key), self.host.core.DEFAULTS[self.key])

    def set(self, value):
        self.host.write(self.key, value)


class Minimized(QObject):
    """Knows which of these windows are still minimized: the person opens one by making it active."""

    def __init__(self, windows):
        super().__init__()
        self.windows, self.since = set(windows), time.time()
        for w in windows:
            w.installEventFilter(self)

    def eventFilter(self, w, ev):
        if ev.type() == QEvent.WindowActivate and time.time() - self.since > 0.3:      # (not the change of focus while they go)
            self.windows.discard(w)
        return False


class RowVar:
    """One field (on, dev, res, fps, src, gain, delay, hear) of an additional camera or microphone."""

    def __init__(self, host, kind, n, field):
        self.host, self.kind, self.n, self.field = host, kind, n, field

    def get(self):
        row = self.host.extras(self.kind)[self.n]
        default = self.host.settings_page().extra_defaults(self.kind)[self.field]
        return coerce(row.get(self.field, default), default)

    def set(self, value):
        self.host.write(f"{self.kind}{self.n + 2}_{self.field}", value)


class Messages:
    """The message boxes of the recording code, made with Qt. `calls` records what was asked (the tests read it and
    set `answers` so that nothing opens)."""

    def __init__(self, parent=None):
        self.parent = parent
        self.calls = []
        self.answers = None          # None: really ask; otherwise the answer given to questions
        self.silent = False

    def _show(self, kind, title, text, icon, buttons=QMessageBox.Ok, parent=None):
        self.calls.append((kind, title, text))
        if self.silent:
            return True if self.answers is None else self.answers
        box = QMessageBox(icon, tr(title), tr(text), buttons, parent if isinstance(parent, QWidget) else self.parent)
        box.setTextInteractionFlags(Qt.TextSelectableByMouse)       # (an address in it can be copied)
        r = box.exec()
        return r in (QMessageBox.Yes, QMessageBox.Ok)

    def showerror(self, title, text, **kw):
        return self._show("error", title, text, QMessageBox.Critical)

    def showwarning(self, title, text, **kw):
        return self._show("warning", title, text, QMessageBox.Warning)

    def showinfo(self, title, text, **kw):
        return self._show("info", title, text, QMessageBox.Information, parent=kw.get("parent"))

    def askyesno(self, title, text, **kw):
        return bool(self._show("yesno", title, text, QMessageBox.Question,
                               QMessageBox.Yes | QMessageBox.No))

    def askokcancel(self, title, text, **kw):
        return bool(self._show("okcancel", title, text, QMessageBox.Question,
                               QMessageBox.Ok | QMessageBox.Cancel))


# ---------------------------------------------------------------------------- the host
class Host(QObject):
    """The object the methods of `Recorder` run on. `window` is the Qt window (it has the tabs)."""

    # names in the recording code -> (page, object name) of the widget
    WIDGETS = {
        "btn_start": ("controls", "btn_start"), "btn_stop": ("controls", "btn_start"),      # (one button, see RecordWrap)
        "btn_open": ("controls", "btn_open"),
        "lbl_status": ("controls", "lbl_state"), "lbl_saved": ("controls", "lbl_saved"),
        "btn_preview": ("preview", "btn_preview"), "btn_detach": ("preview", "btn_detach"), "btn_test": ("preview", "btn_test"),
        "btn_reselect": ("preview", "btn_reselect"), "lbl_result": ("preview", "lbl_result"),
        "preview_label": ("preview", "lbl_picture"),
        "btn_rescan": ("video", "btn_rescan"), "cb_device": ("video", "cfg_device"),
        "cb_res": ("video", "cfg_res"), "cb_fps": ("video", "cfg_fps"),
        "focus_scale": ("preview", "cfg_focus"), "lbl_focus": ("preview", "val_focus"),
        "cb_zoom_mode": ("preview", "cfg_zoom_mode"), "lbl_focus_note": ("preview", "lbl_focus_note"),
        "lbl_pan_note": ("preview", "lbl_pan_note"), "lbl_flip_note": ("preview", "lbl_flip_note"),
        "lbl_zoom_hint": ("preview", "lbl_zoom_hint"), "btn_zreset": ("preview", "btn_zreset"),
        "btn_zcheck": ("preview", "btn_zcheck"), "btn_image": ("preview", "btn_image"),
        "chk_flip_h": ("preview", "cfg_flip_h"), "chk_flip_v": ("preview", "cfg_flip_v"),
        "chk_af": ("preview", "cfg_autofocus"), "cb_ctl": ("preview", "cb_ctl"),
    }
    def __init__(self, core, window):
        super().__init__(window)
        self.core, self.window = core, window
        self.messagebox = Messages(window)
        core.messagebox = self.messagebox
        self._timers = {}
        self._timer_id = 0
        self._wraps = {}
        self.v = {k: Var(self, k) for k in core.DEFAULTS if k not in NOT_VARS}
        self.xcam = [{f: RowVar(self, "cam", i, f) for f in ("on", "dev", "res", "fps")} for i in range(3)]
        self.xmic = [{f: RowVar(self, "mic", i, f) for f in ("on", "src", "gain", "delay", "hear")} for i in range(3)]
        self._init_state()

    # ------------------------------------------------------------------ state
    def _init_state(self):
        core = self.core
        self._box_size = core.PREVIEW_MAX
        self._main_box = core.PREVIEW_MAX
        self._pv_win = self._pv_label_d = None
        self._tested = None                      # the camera of the test whose picture is on the Preview tab
        self.cam_win, self._cam_taps, self._cam_readers, self._cam_sizes = {}, {}, {}, {}
        self._players, self._player_links = [], []   # the sound that is played (SoundPlayer)
        self._bg_waits = set()                       # what starts when the chosen part of the background audio is there (_bg_wait)
        self._player_file = self._player_bg = None   # the background audio that play_file will play, or its link with ffmpeg
        self._mics, self._mics_seen = {}, 0          # the microphones that are played, see _follow_mics
        self._enc_hist, self._rec_t0, self._lag_min, self._stop_target = [], 0.0, None, None
        self._cam_photos, self._box_after, self._modes_cache, self._out_extras = {}, None, {}, []
        self._own_folder = None                      # of the files of this recording, when each source is saved
        self.proc = self.out_path = self.last_saved = None
        self._fps_of = (None, None)                  # see recorded_fps
        self._feeds_seen = []                        # see _tick_preview
        self.start_time = 0.0
        self.stopping = False
        self.lines = queue.Queue()
        self.session = core.session_type()
        self._feed_size = None
        self.rec_screen = False
        self.share_lost = None
        self._prog = (None, 0.0)
        self.rec_begun, self._stop_asked, self._outputs = False, False, []      # see _watch_begin
        self._tray_why = ""
        self._down = None                            # see minimize
        self.tray = self._hide_then = None           # _hide_then: what starts when the windows are hidden
        self._hidden_windows = []
        self.tray_ready = self.tray_hidden = False
        self.tray_events = queue.Queue()
        self._tray_t0 = self._tray_label_t = 0.0
        self._keepalive = False
        self._token_backup = None
        self._still = False                       # does GNOME give no pictures of a full screen? See fullscreen_freezes in systems/
        self._whole = False                      # True while a picture of the whole screen is taken, to select an area on
        self._whole_done = self.area_win = None
        self.feed = None
        self.last_screen = None
        self._screens_seen = None
        self._feed_job = self._feed_go = None
        self._feed_fps = 30
        self.img_win = None
        self.hw_af = self.hw_focus = self.hw_zoom = None
        self._focus_after = self._hw_after = self._restart_after = None
        self._pv_state = None                # what the running preview was started with
        self.hw_flip = {"flip_h": False, "flip_v": False}
        self.hw_pan = {"pan_x": None, "pan_y": None}
        self._zoom_busy = self._guard_running = False
        self._busy_since = None
        self._last_zoom_apply = 0.0
        self._zoom_sched = 0
        self.zcheck = self.fixing = self.twopass = self.post_final = self.postjob = None
        self.live_server = None
        self._starts, self._cur_in, self._cur_fmt = {}, None, ""
        self._timed, self._clock_t0, self._screen_t0 = {}, None, None   # recordings on one clock
        self._noise_seen = self._noise_noted = False
        self.frame_reader = None
        self._photo = None
        self.preview_proc = None
        self.preview_err = []
        self.preview_err_thread = None
        self.test_proc = None
        self._solo = None
        self._test_idx = 0
        self._test_info = {}
        self.test_err = []
        self.test_err_thread = None
        self.test_t0 = 0.0
        self._caps_cache = {}
        self._zoom_pref = self.core.DEFAULTS["zoom_mode"]
        self.locked_widgets = []
        self.stopped_by_user = False
        self._fx_after = None
        self._fx_cam_idx = 0
        self._plan_cams = []
        self._pv_box_d = None
        self._raw_copy = False
        self.rec_sound_only = False          # the running recording has no picture
        self._sync_plan = []                 # [(file, its video input, its sound input)] of the last command
        self._close_note = None
        self._solo_rate = self._solo_size = None
        self._stop_extra = self._stop_waited = 0
        self._focus_busy = False

    # ------------------------------------------------------------------ the pages
    @property
    def cfg(self):
        return self.window.cfg

    @property
    def preset(self):
        return self.window.preset

    @property
    def store(self):
        return self.core.load_store()

    def page(self, name):
        if name == "controls":
            return self.window.controls
        return self.window.pages.get(name)

    def settings_page(self):
        for p in self.window.pages.values():
            if hasattr(p, "extra_defaults"):
                return p
        first = getattr(self.window, "building", None)        # the first tab is being made: it knows the settings already
        if first is None:
            raise RuntimeError("no settings page")
        return first

    def extras(self, kind):
        return self.settings_page().extras(kind)

    def read(self, key):
        pv = self.page("preview")
        if pv is not None and key in self.core.PER_CAM_KEYS:
            return pv.get_setting(key)
        return self.cfg.get(key, self.core.DEFAULTS[key])

    def write(self, key, value):
        """A setting changed by the program: the cfg and the widget, then the same follow-up as when
        the person changes it."""
        pv = self.page("preview")
        owner = None
        for p in (*self.window.pages.values(), self.window.controls):
            if key in getattr(p, "bound", {}):
                owner = p
                if key in self.core.PER_CAM_KEYS and p is not pv:
                    continue
                break
        if owner is not None:
            owner.set_value(key, value)
        elif pv is not None and key in self.core.PER_CAM_KEYS:
            pv.put_setting(key, value)
        else:
            self.cfg[key] = value

    # per-camera settings, the way the recording code reads them
    @property
    def ctl(self):
        pv = self.page("preview")
        return getattr(pv, "ctl", 0) if pv is not None else 0

    @ctl.setter
    def ctl(self, value):
        pv = self.page("preview")
        if pv is not None:
            pv.ctl = value

    @property
    def cams(self):
        pv = self.page("preview")
        out = []
        for i in range(4):
            out.append({"cfg": {k: (pv.cam_value(i, k) if pv is not None else self.core.DEFAULTS[k])
                                for k in self.core.PER_CAM_KEYS}})
        return out

    @property
    def cam_map(self):
        v = self.page("video")
        return v.cam_map if v is not None else {}

    @property
    def cam_labels(self):
        return list(self.cam_map)

    @property
    def mic_map(self):
        a = self.page("audio")
        return a.mic_map if a is not None else {}

    @property
    def mic_labels(self):
        return list(self.mic_map)

    @property
    def vcam_map(self):
        o = self.page("output")
        return getattr(o, "vcam_map", {}) if o is not None else {}

    @property
    def modes(self):
        v = self.page("video")
        return v.main_modes()[0] if v is not None else dict(self.core.DEFAULT_MODES)

    def _vcam_node(self):
        val = str(self.v["vcam_dev"].get()).strip()
        return self.vcam_map.get(val, val)

    # ------------------------------------------------------------------ timers and the window
    def after(self, ms, fn=None, *args):
        if fn is None:
            return None
        self._timer_id += 1
        tid = f"after#{self._timer_id}"
        t = QTimer(self)
        t.setSingleShot(True)
        self._timers[tid] = t

        def fire():
            self._timers.pop(tid, None)
            t.deleteLater()
            try:
                fn(*args)
            except Exception as e:                          # a failing timer must not stop the others
                self._log(self.core.LogLine(f"Internal error in {getattr(fn, '__name__', fn)}: {e!r}", "error"))
                import traceback
                traceback.print_exc()
        t.timeout.connect(fire)
        t.start(max(0, int(ms)))
        return tid

    def after_idle(self, fn, *args):
        return self.after(0, fn, *args)

    def after_cancel(self, tid):
        t = self._timers.pop(tid, None)
        if t is not None:
            t.stop()
            t.deleteLater()

    def update(self):
        QApplication.processEvents()

    update_idletasks = update

    def screen_pixels(self):
        """(w, h) of the largest screen in real pixels (Qt gives sizes after the desktop's scaling)."""
        seen = tuple((s.name(), s.size().width(), s.size().height(), s.devicePixelRatio()) for s in QApplication.screens())
        if self._screens_seen != seen:                       # asked again only when a screen has changed
            desktop = self.core.desktop_modes()
            sizes = [self.core.real_size(*one, desktop) for one in seen]
            self._screens_seen, self._screens_size = seen, max(sizes, key=lambda wh: wh[0] * wh[1], default=(1920, 1080))
        return self._screens_size

    def withdraw(self):
        """Hide every window: the detached previews and the dialogs too."""
        self._hidden_windows = self._open_windows()
        for w in (*self._hidden_windows, self.window):
            w.hide()

    def _open_windows(self):
        return [w for w in QApplication.topLevelWidgets() if w.isVisible() and w is not self.window]

    def minimize(self):
        """The same without a system tray: every window goes to the taskbar or the dock."""
        self._hidden_windows = self._open_windows()
        for w in (*self._hidden_windows, self.window):
            w.showMinimized()
        self._down = Minimized([self.window, *self._hidden_windows])

    def deiconify(self):
        down, self._down = self._down, None
        for w in (self.window, *self._hidden_windows):
            if not shiboken6.isValid(w):         # (it can have been closed for good)
                continue
            if down is not None and w in down.windows:
                # On Wayland a program cannot raise a minimized window, and Qt does not know that it is one: it is opened again.
                w.hide()
                w.setWindowState(w.windowState() & ~Qt.WindowMinimized)
            w.setAttribute(Qt.WA_Resized)        # it has a size: without this Qt gives it a new one, also when it is maximized
            w.show()
        self._hidden_windows = []

    def lift(self):
        self.window.raise_()

    def focus_force(self):
        self.window.activateWindow()

    def bell(self):
        QApplication.beep()

    # ------------------------------------------------------------------ widgets
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        if name in self.WIDGETS:
            if name not in self._wraps:
                page, obj = self.WIDGETS[name]
                get = (lambda p=page, o=obj: self._qt_widget(p, o))
                self._wraps[name] = RecordWrap(get, self, name) if obj == "btn_start" else PreviewWrap(get, self) if obj == "btn_preview" else Wrap(get)
            return self._wraps[name]
        raw = inspect.getattr_static(self.core.Recorder, name)     # (AttributeError when there is no such name)
        if isinstance(raw, staticmethod):
            return raw.__func__
        if inspect.isfunction(raw):
            bound = types.MethodType(raw, self)
            setattr(self, name, bound)
            return bound
        return raw

    # the zoom slider and the pan sliders: the digital ones or the camera's own, whichever is in use
    def _zoom_names(self):
        hw = self._hw_mode()
        return ("cfg_zoom_hw", "val_zoom_hw") if hw else ("cfg_zoom_digital", "val_zoom_digital")

    @property
    def zoom_scale(self):
        return Wrap(lambda: self._qt_widget("preview", self._zoom_names()[0]))

    @property
    def lbl_zoom(self):
        return NumberWrap(lambda: self._qt_widget("preview", self._zoom_names()[1]))

    @property
    def pan_widgets(self):
        hw = self._hw_mode()
        out = []
        for key, hwkey in (("pan_x", "hw_pan"), ("pan_y", "hw_tilt")):
            k = hwkey if hw else key
            out.append((key, None, Wrap(lambda k=k: self._qt_widget("preview", "cfg_" + k)),
                        Wrap(lambda k=k: self._qt_widget("preview", "val_" + k))))
        return out

    def _qt_widget(self, page, obj):
        p = self.page(page)
        if p is None:
            return None
        w = p.w.get(obj) if hasattr(p, "w") else None
        return w

    # ------------------------------------------------------------------ what the tabs do for the recording code
    def _log(self, text):
        self.window.log(text)

    def clear_log(self):
        lg = self.window.pages.get("log")
        if lg is not None:
            lg.on_clear()
        self.window.log_lines.clear()

    def _save_config(self):
        self.window.save_current(quiet=True)

    def _store_ctl(self):
        pass

    def _scan_devices(self):
        v = self.page("video")
        if v is not None:
            v.scan_cameras()

    def _refresh_state(self, *a):
        self.window.refresh_all()

    def _refresh_encoding(self, *a):
        v = self.page("video")
        if v is not None:
            v.refresh()

    def _extras_changed(self, *a):
        v = self.page("video")
        if v is not None:
            v.settle()

    def _refresh_sound_lists(self, *a):
        v = self.page("video")
        if v is not None:
            v.fill_sound()

    def _refresh_ctl_list(self, *a):
        pv = self.page("preview")
        if pv is not None:
            pv.refresh_ctl_list()

    def _detect_modes(self):
        v = self.page("video")
        if v is not None:
            v.fill_modes()

    def _update_fps_list(self):
        self._detect_modes()

    def _after_widgets(self):
        """After the tabs are built."""
        self._detect_zoom()
        if self._pv_win is not None:             # the tab was rebuilt while the preview is detached
            self.btn_detach.config(text="⧈ Attach preview")
            if self.panel_cam() is None:
                self.page("preview").show_text("The preview is in its own window.")

    def _fill_cam_modes(self, i, fps_only=False):
        v = self.page("video")
        if v is not None:
            v.fill_extra_modes(i + 2, fps_only)

    def _cam_device_changed(self, i):
        """Another device for additional camera i: its zoom and focus are read again when they are on screen."""
        if self.ctl == i + 1:
            self._detect_zoom()
        self._refresh_ctl_list()

    def show_record_button(self):
        bar = self.page("controls")
        if bar is not None:
            recording = self.proc is not None and self.rec_begun
            bar.show_recording(recording, (self.btn_stop if recording else self.btn_start).on)

    def _set_open_enabled(self, on):
        self.btn_open.config(state="normal" if on else "disabled")

    def _open_menu(self):
        pass

    def _lock_widgets(self, busy):
        self.window.set_busy(bool(busy))

    # the running preview follows the settings
    def preview_state(self):
        """Every setting that changes the picture of the live preview."""
        c = self.core
        keys = (("cam1_on", "device", "area", "res", "fps", "layout", "pip_grid", "free_move", "fx_bypass", "vfx") + c.BG_KEYS
                + c.BOX_KEYS + c.BOXS_KEYS + c.POS_KEYS + c.SHAPE_KEYS + c.FRAME_KEYS + c.ROUND_KEYS + c.BSIZE_KEYS
                + c.MX_KEYS + c.MY_KEYS)
        if self.v["listen"].get():               # also what is heard
            keys += ("listen",) + c.AUD_KEYS + c.SDELAY_KEYS + c.VDELAY_KEYS + ("bg_on", "bg_src", "bg_gain", "bg_delay", "bg_start", "bg_early", "bg_blend")
        view = ("zoom_mode", "zoom_digital", "pan_x", "pan_y", "flip_h", "flip_v")
        return ([self.v[k].get() for k in keys], [r for r in self.extras("cam") if r["on"]],
                [[cam["cfg"][k] for k in view] for cam in self.cams])

    def settings_changed(self):
        """A setting changed on any tab: a running preview restarts when its picture depends on it, and the window
        of a camera that is no longer in use is closed."""
        for i in list(self.cam_win):
            if i not in self.parts():
                self._close_cam_window(i, restart=False)
        self._mics_seen = 0                      # (the microphones that are played: at the next tick)
        self._mute_background()
        if (self.preview_proc and not self.proc and not self.test_proc
                and (self.preview_state() != self._pv_state or self.view_cam() not in (None, *self._cam_readers))):
            self._schedule_preview_restart()

    def _start_preview_go(self):
        self.core.Recorder._start_preview_go(self)
        self._pv_state = self.preview_state()

    # the preview picture (in the tab, or in its own window)
    def panel_cam(self):
        """The camera whose own picture is on the Preview tab now, or None: the whole video, or the picture of a camera test."""
        return None if self._tested is not None else self.view_cam()

    def can_view(self, i):
        """During a recording nothing can be added to ffmpeg: only a camera whose picture it already makes can be shown alone."""
        return i is None or not self.proc or i in self._cam_readers

    def show_view(self):
        """The Preview tab changes to what is chosen there: at once when that picture is being made, otherwise the live preview restarts."""
        self._tested = None
        i, pv = self.view_cam(), self.page("preview")
        here = i is not None or self._pv_win is None
        img = self._photo if i is None else self._cam_photos.get(i)
        if not here:
            pv.show_text("The preview is in its own window.")
        elif img is not None:
            pv.show_frame(img)
        else:
            pv.show_text("Starting camera…" if self.preview_proc or self.proc else "Preview off")
        pv.tell_view()
        if i is not None and i not in self._cam_readers:
            self._cam_windows_changed()

    def _pv_label(self):
        return self.preview_label

    def _show_placeholder(self, text):
        self._photo = None
        self._cam_photos.clear()
        self._tested = self._test_idx if self.test_proc else None
        if self._pv_win is not None:
            self._pv_win.show_text(text)
        pv = self.page("preview")
        if pv is not None:
            pv.show_text(text if self._pv_win is None or self.panel_cam() is not None else "The preview is in its own window.")
            pv.tell_view()
        for info in list(self.cam_win.values()):
            info["win"].show_text(text)

    def _set_result(self, level, text):
        pv = self.page("preview")
        if pv is not None:
            pv.show_result(level, text)

    def _warn_still(self):
        """Before the first recording that it can spoil, on this computer: later, the note on the Preview tab and in the log is enough."""
        if self._still and not self.window._look().get("told_still"):
            self.window.keep_look(told_still=True)
            self.messagebox.showwarning("Videos in full screen", self.core.STILL_NOTE + "\n\n" + self.core.STILL_HELP + "\n\nThe recording starts when you close this message. It is shown only once.")

    def recorded_fps(self):
        """The rate of the recording, camera test or preview that runs, or None."""
        p = self.proc or self.test_proc or self.preview_proc
        if p is not self._fps_of[0]:             # (asked for every picture: not looked up each time)
            self._fps_of = (p, self.main_mode()[1] if p else None)
        return self._fps_of[1]

    def _tick_preview(self):
        r = self.frame_reader
        if r:
            frame = r.take()
            if frame is not None:
                img = QImage(frame, r.w, r.h, r.w * 3, QImage.Format_RGB888).copy()
                self._photo = img
                if self._pv_win is not None:
                    self._pv_win.show_frame(img)
                elif self.panel_cam() is None:
                    pv = self.page("preview")
                    if pv is not None:
                        pv.show_frame(img)
        self._tick_cam_windows()
        if time.time() - self._mics_seen > 0.25:
            self._mics_seen = time.time()
            self._follow_mics()
        running = getattr(self.proc or self.preview_proc, "feeds", None) or ()
        now = [(id(f), f.paused, f.stopped, f.behind > 0, int(f.behind)) for f in running] + [bool(self.test_proc), bool(self._players)]
        if now != self._feeds_seen:              # the buttons that pause them, and the choice of the picture
            self._feeds_seen = now
            pv = self.page("preview")
            if pv is not None:
                pv.refresh_pause(self)
                pv.refresh_listen(self)
                pv.tell_view()
        self.after(max(5, min(70, 700 // self.preview_fps(self.recorded_fps() or 10))), self._tick_preview)     # more often than pictures arrive

    def _tick_cam_windows(self):
        """The pictures of single cameras: for their windows, and for the Preview tab when it shows one."""
        if not (self.preview_proc or self.proc):
            return                               # (a last picture would hide what is said there)
        for i, rd in list(self._cam_readers.items()):
            frame = rd.take()
            if frame is None:
                continue
            img = QImage(frame, rd.w, rd.h, rd.w * 3, QImage.Format_RGB888).copy()
            self._cam_photos[i] = img
            if i in self.cam_win:
                self.cam_win[i]["win"].show_frame(img)
            if i == self.panel_cam() and self.page("preview") is not None:
                self.page("preview").show_frame(img)

    # detached preview and one window per camera
    def window_locked(self, key):
        """A preview window that is open ("preview", or the number of a camera) stays open while a recording runs."""
        return bool(self.proc) and (self._pv_win is not None if key == "preview" else key in self.cam_win)

    def _may_close(self, win):
        """The person closes a preview window: not while a recording runs, and it is said why."""
        if not self.proc:
            return True
        if self._close_note is None:
            self._close_note = self.after(0, lambda: self._say_locked(win))
        return False

    def _say_locked(self, win):
        try:
            self.messagebox.showinfo("Recording in progress", "This preview window stays open until the recording ends. "
                                     "Stop the recording first, then close it.", parent=win)
        finally:
            self._close_note = None

    def toggle_detach(self):
        """Move the live picture into its own resizable window, or back into the tab."""
        if self.window_locked("preview"):
            self._may_close(self._pv_win)
            return
        if self._pv_win is not None:
            self._attach_preview()
            return
        win = PictureWindow("ffrec preview", (640, 400), self._attach_preview, self._pv_resized)
        win.may_close = lambda: self._may_close(win)
        self._pv_win = win
        self._pv_label_d = LabelAdapter(win)
        self.btn_detach.config(text="⧈ Attach preview")
        self._box_size = (640, 400)
        self._photo = None
        win.show_text("Preview off" if not self.preview_proc else "Starting camera…")
        pv = self.page("preview")
        if pv is not None and self.panel_cam() is None:
            pv.show_text("The preview is in its own window.")
        win.show()
        if self.preview_proc or self.proc or self.test_proc:
            self._box_after = self.after(600, self._box_settled)

    def _pv_resized(self, w, h):
        self._box_size = (max(1, w), max(1, h))
        if self._box_after:
            self.after_cancel(self._box_after)
        self._box_after = self.after(600, self._box_settled)

    def _attach_preview(self):
        win, self._pv_win, self._pv_label_d = self._pv_win, None, None
        if win is not None:
            win.closed_by_user = False
            win.close()
            win.deleteLater()
        self.btn_detach.config(text="⧉ Detach preview")
        self._box_size = self._main_box
        self._photo = None
        busy = self.preview_proc or self.proc or self.test_proc
        pv = self.page("preview")
        if pv is not None and self.panel_cam() is None:
            pv.show_text("Starting camera…" if busy else "Preview off")
        if busy:
            self._box_after = self.after(600, self._box_settled)

    def all_detached(self):
        """Has every camera a window of its own?"""
        return all(i in self.cam_win for i in self._ctl_ids())

    def toggle_all_windows(self):
        """A window for every camera that has none, or all of them closed when every camera has one. The preview restarts once."""
        close = self.all_detached()
        if close and self.proc:
            self._may_close(self.cam_win[self._ctl_ids()[0]]["win"])
            return
        for i in self._ctl_ids():
            if close:
                self._close_cam_window(i, restart=False)
            elif i not in self.cam_win:
                self._open_cam_window(i)
        self._cam_windows_changed()

    def toggle_cam_window(self, i):
        if self.window_locked(i):
            self._may_close(self.cam_win[i]["win"])
            return
        if i in self.cam_win:
            self._close_cam_window(i)
            return
        self._open_cam_window(i)
        self._cam_windows_changed()

    def _open_cam_window(self, i):
        """The window of one picture: of a camera, or of the background."""
        win = PictureWindow("ffrec – background" if i == self.core.BEHIND else f"ffrec – camera {i + 1}", (480, 300), lambda i=i: self._close_cam_window(i),
                            lambda w, h, i=i: self._cam_resized(i, w, h))
        win.may_close = lambda: self._may_close(win)
        info = {"win": win, "label": LabelAdapter(win), "box": None, "size": (480, 300), "after": None}
        self.cam_win[i] = info
        if self.proc or self.test_proc:
            win.show_text("Shown from the next preview or recording")
        win.show()

    def show_detached(self, target):
        """The window with the picture of a camera (its number) or of the whole video ("all"): opened, or brought to the front when it is open.
        The only camera has no window of its own: the detached preview shows it."""
        one = target in [key for key, _text in self.detach_menu_items()]
        if one and target not in self.cam_win:
            self.toggle_cam_window(target)
        elif not one and self._pv_win is None:
            self.toggle_detach()
        else:
            win = self.cam_win[target]["win"] if one else self._pv_win
            win.setWindowState(win.windowState() & ~Qt.WindowMinimized)
            win.show()
            win.raise_()
            win.activateWindow()

    def _cam_resized(self, i, w, h):
        info = self.cam_win.get(i)
        if not info:
            return
        info["size"] = (max(1, w), max(1, h))
        if info.get("after"):
            self.after_cancel(info["after"])
        info["after"] = self.after(600, lambda: self._cam_box_settled(i))

    def _close_cam_window(self, i, restart=True):
        info = self.cam_win.pop(i, None)
        if info:
            if info.get("after"):
                self.after_cancel(info["after"])
            info["win"].closed_by_user = False
            info["win"].close()
            info["win"].deleteLater()
        self._cam_photos.pop(i, None)
        if restart:
            self._cam_windows_changed()

    # a part of the screen
    def set_area(self, area):
        """Capture only area (x, y, w, h), or the whole screen (None). The resolution becomes Auto, the size of the
        area; the whole screen gets the resolution back that it had before."""
        if self.proc:
            self._log("Select area: it cannot change during a recording.")
            return
        had = bool(self.v["area"].get())
        if area is None and not had:
            return
        if area is not None and not had:
            self.v["area_res"].set(self.v["res"].get())
        self.v["area"].set(",".join(str(int(n)) for n in area) if area else "")
        self.v["res"].set(self.core.AUTO if area else self.v["area_res"].get() or self.core.AUTO)
        if not area:
            self.v["area_res"].set("")
        self._detect_modes()
        self.window.refresh_all()
        self.settings_changed()

    def open_area_dialog(self):
        if self.area_win is not None:
            self.area_win.widget.raise_()
            self.area_win.widget.activateWindow()
            return
        self.grab_screen(self._area_picture)

    def _area_picture(self, w, h, rgb):
        """The picture of the screen arrived: show it in the dialog, or say why there is none."""
        self.window.refresh_all()
        if not w:
            self._set_result("error", "✖ " + rgb)
            self._log("Select area: " + rgb)
            if self.area_win is not None:
                self.area_win.picture_failed(rgb)
            return
        img = QImage(rgb, w, h, w * 3, QImage.Format_RGB888).copy()
        if self.area_win is None:
            dlg = AreaDialog(self.core, self, self.window.ui_dir / AREA_UI.name, self.window)
            for msg in dlg.problems:
                self._log("area_dialog.ui: " + msg)
            self.area_win = dlg
            dlg.widget.setParent(self.window, Qt.Dialog)
            dlg.widget.show()
        self.area_win.show_picture(img, *self.whole_screen()[:2])

    # the image adjustments
    def open_image_dialog(self):
        if self.img_win is not None:
            self.img_win.raise_()
            self.img_win.activateWindow()
            return
        dlg = ImageDialog(self.core, self, self.window.ui_dir / IMAGE_UI.name, self.window)
        for msg in dlg.problems:
            self._log("image_dialog.ui: " + msg)
        self.img_win = dlg.widget
        self._image_page = dlg
        dlg.widget.setParent(self.window, Qt.Dialog)
        dlg.widget.show()

    def _close_image_dialog(self):
        w, self.img_win = self.img_win, None
        if w is not None:
            w.close()
            w.deleteLater()

    def box_resized(self, w, h):
        """The picture area changed size: after it settles, a running preview is restarted so that
        ffmpeg delivers pictures of the new size."""
        self._main_box = (max(1, w), max(1, h))
        if self._pv_win is None:                 # (the whole video has the size of its own window otherwise)
            self._box_size = self._main_box
        if self._box_after:
            self.after_cancel(self._box_after)
        self._box_after = self.after(600, self._box_settled)

    def start_loops(self):
        """The timers that run as long as the window is open."""
        self.after(200, self._poll)
        self.after(100, self._tick_preview)
        self.after(500, self._zoom_guard)

    # closing
    def shutdown(self):
        """Stop what runs (recording finishes properly) before the window closes. True when closed."""
        if self.proc and self.proc.poll() is None:
            if not self.messagebox.askyesno("Recording in progress", "Stop the recording and quit?"):
                return False
            self.core.stop_ffmpeg(self.proc)
            try:
                self.proc.wait(timeout=15)
            except Exception:
                self.proc.kill()
                self.proc.wait()
        self._hide_then = None
        self._stop_preview()
        self._end_mics()
        if self.test_proc and self.test_proc.poll() is None:
            self.test_proc.kill()
        self._release(self.test_proc)
        self._release(self.proc)
        # the detached windows go too: Qt keeps the program running while one of them is open
        if self._pv_win is not None:
            self._attach_preview()
        for i in list(self.cam_win):
            self._close_cam_window(i, restart=False)
        if self.area_win is not None:
            self.area_win.widget.close()
        self._tray_stop()
        self._stop_live_server()
        return True
