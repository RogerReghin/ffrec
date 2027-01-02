"""The Video tab (Sources, Layout, Appearance, Encoding) and the Preview tab's camera controls.
The windows are in ui/video_tab.ui and ui/preview_tab.ui; this file connects them to ffrec's settings
and to what ffrec knows about cameras, modes and encoders."""
import json
import os
import re

from PySide6.QtCore import QEvent, QPoint, Qt, QTimer
from PySide6.QtGui import QActionGroup, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import QCheckBox, QLabel, QMenu, QSizePolicy, QSplitter, QToolButton
import volume
from qtbase import (TabScroll, QComboBox, QFileDialog, QGridLayout, QPushButton, QSlider, QVBoxLayout, control_height,
                    QWidget, SettingsPage, VIDEO_UI, PREVIEW_UI, OpenFilter, button_width, file_kinds, least_width, set_arrow, tr, widget_get, widget_set)


def fill_combo(cb, items, data=None):
    """Replace the list of a combo box without sending change signals. `data` = list of the data
    values (when the box works with data instead of text)."""
    cb.blockSignals(True)
    cb.clear()
    for i, text in enumerate(items):
        cb.addItem(text, data[i] if data is not None else None)
    cb.blockSignals(False)


def items_of(cb):
    return [cb.itemText(i) for i in range(cb.count())]


class EnginePage(SettingsPage):
    """A settings page that can reach the recording engine of the window."""

    def engine(self):
        return getattr(self.host, "engine", None) if self.host is not None else None


class VideoPage(EnginePage):
    """Sources, Layout, Appearance and Encoding."""
    NO_BG = "No background (black)"
    STATIC = (("layout", "LAYOUTS"), ("save_sources", "SAVE_SOURCES"), ("bg_arr", "BG_ARRANGEMENTS"), ("bg_size", "BG_SIZES"),
              ("pip_grid", "PIP_GRIDS"), ("capture", "CAPTURE_MODES"), ("codec", "VIDEO_CODECS"),
              ("preset", "ENC_PRESETS"), ("hwapi", "HW_APIS"), ("rc", "RATE_MODES"),
              ("container", "CONTAINERS"))
    PER_PICTURE = (("shape", "SHAPES"), ("box_s", "BOX_STYLES"), ("bsize", "BSIZES"))

    def __init__(self, core, cfg, preset, ui_path=VIDEO_UI, host=None, parent=None):
        self.host = host
        self.cam_map = {}            # label -> path (cameras and screens)
        self.cam_labels = []
        self._modes = {}             # device path -> {"1920x1080": [30, 15], ...}
        self._resolving = False
        self._pip_prev = 3
        self.pos_btns = {}
        self.answer = QTimer(singleShot=True)        # runs while a network camera is asked for its size
        self.answer.timeout.connect(self.network_answered)
        super().__init__(core, cfg, preset, ui_path, parent)

    def _bind(self):
        super()._bind()
        use = self.get("chk_cam1_use")               # (its name is from when Camera 1 was always in use)
        if isinstance(use, QCheckBox):
            use.setEnabled(True)
            self.bound["cam1_on"] = use

    def log(self, text):
        if self.host is not None:
            self.host.log(text)

    def reload_from_cfg(self):
        self.settle_cameras()
        self.fill_modes()
        self.fill_sound()
        self.fill_bg_picture()
        super().reload_from_cfg()
        self._pip_prev = self.pip_n()
        self.build_pos_grids()
        self.refresh()

    # ------------------------------------------------------------ lists that come from ffrec
    def choices(self):
        core = self.core
        for key, const in self.STATIC:
            cb = self.bound.get(key)
            if isinstance(cb, QComboBox) and cb.count() == 0:
                cb.addItems([str(x) for x in getattr(core, const)])
        for n in (1, 2, 3, 4):
            for stem, const in self.PER_PICTURE:
                cb = self.bound.get(f"{stem}{n}")
                if isinstance(cb, QComboBox) and cb.count() == 0:
                    cb.addItems([str(x) for x in getattr(core, const)])
            pre = f"cam{n}_" if n > 1 else ""
            for key in (f"aud{n}", pre + "res", pre + "fps"):       # (the texts can say more than the value)
                if isinstance(self.bound.get(key), QComboBox):
                    self.bound[key].setProperty("by_data", True)
        self.scan_cameras()
        self.fill_sound()
        self.fill_bg_picture()

    def after_fill(self):
        core = self.core
        self.settle_cameras()
        self.fill_modes()
        self._pip_prev = self.pip_n()
        self.build_pos_grids()
        self.settle()
        cb = self.bound.get("bg_image")
        if isinstance(cb, QComboBox):            # (only a choice in the list: the lists are filled without signals)
            cb.currentIndexChanged.connect(lambda _i: self.fit_to_background(self.cfg.get("bg_image")))
        self.remember_folds()
        self._filters = []
        for n in (2, 3, 4):                       # the modes of an additional camera are read when its list opens
            for part in ("res", "fps"):
                cb = self.bound.get(f"cam{n}_{part}")
                if isinstance(cb, QComboBox):
                    f = OpenFilter(lambda n=n: self.fill_extra_modes(n), cb)
                    cb.installEventFilter(f)
                    self._filters.append(f)

    # ---- cameras and screens
    def scan_cameras(self):
        core = self.core
        eng = self.engine()
        session = eng.session if eng is not None else core.session_type()
        size = eng.screen_pixels() if eng is not None else (1920, 1080)
        core.HIDDEN_CAMS.clear()                     # a virtual camera we feed is not a camera to record
        try:
            if self.cfg.get("vcam_on") and eng is not None and eng._vcam_node():
                core.HIDDEN_CAMS.add(eng._vcam_node())
        except Exception:
            pass
        cams = core.list_cameras()
        try:
            screens = core.list_screens(session, size)
        except Exception:
            screens = []
        self.cam_map = dict(core.sorted_devices(cams + screens)) or {core.DEFAULT_CAMERA: core.DEFAULT_CAMERA}
        self.cam_labels = list(self.cam_map)
        for key in ("device", "cam2_dev", "cam3_dev", "cam4_dev"):
            cb = self.bound.get(key)
            if isinstance(cb, QComboBox):
                fill_combo(cb, self.cam_labels if key == "device" else self.camera_labels())

    def camera_labels(self):
        """Names of the real cameras (a screen cannot be an additional camera)."""
        return [lab for lab, pth in self.cam_map.items() if not str(pth).startswith("screen:")]

    def path_of(self, label):
        return self.cam_map.get(label, label)

    def settle_cameras(self):
        """Saved names or paths become labels; an additional camera without a valid choice gets one."""
        core = self.core
        first = next((x for x in self.cam_labels if not core.is_network(str(self.path_of(x)).removeprefix("url:"))), self.cam_labels[0])
        main = core.match_label(self.cfg.get("device", ""), self.cam_map, first)     # (no network camera is opened that nobody chose)
        self.put_setting("device", main)
        widget_set(self.bound["device"], main) if "device" in self.bound else None
        cams = self.camera_labels()
        for n in (2, 3, 4):
            dev = core.match_label(self.get_setting(f"cam{n}_dev"), self.cam_map, "")
            if not dev or dev not in cams:
                dev = cams[min(n - 1, len(cams) - 1)] if cams else ""
            self.put_setting(f"cam{n}_dev", dev)
            if f"cam{n}_dev" in self.bound:
                widget_set(self.bound[f"cam{n}_dev"], dev)

    def rescan(self):
        self.scan_cameras()
        self._modes.clear()
        self.settle_cameras()
        self.fill_modes()
        for key in ("device", "cam2_dev", "cam3_dev", "cam4_dev"):
            if key in self.bound:
                widget_set(self.bound[key], self.get_setting(key))
        names = ", ".join(self.cam_labels)
        self.log("Cameras: " + names)
        self.changed.emit()
        self.refresh()

    def on_cam1_use(self, checked=True):
        pass        # the box is bound to the setting cam1_on, see _bind

    def on_rescan(self):
        self.rescan()

    # ---- resolution and fps
    def screen_size(self, path):
        """(w, h) of a screen source, or of the area selected on it. A Wayland source has no size in its name: it is the size of what was
        shared last, or of the screen before anything was shared (ffrec's screen_geom)."""
        eng, m = self.engine(), re.match(r"screen:x11:(\d+)x(\d+)", str(path))
        if m and (eng is None or eng.cam_path() != path):
            return int(m.group(1)), int(m.group(2))
        if eng is None:
            return 1920, 1080
        return tuple(eng.screen_geom()[:2])

    def is_screen(self, path):
        return str(path).startswith("screen:")

    def modes_for(self, path, used=True):
        """{size: [rates]} of a camera. A network camera that is not in use is not connected to."""
        if self.core.is_source(path):
            modes = self.core.source_modes(path, ask=used)
            if self.core.source_waiting(path) and not self.answer.isActive():
                self.answer.start(300)
            return modes
        if path not in self._modes:
            self._modes[path] = self.core.detect_modes(path) or dict(self.core.DEFAULT_MODES)
        return self._modes[path]

    def network_answered(self):
        """A network camera needs a moment to tell its size: then it is written in the lists."""
        if any(self.core.source_waiting(self.path_of(lab)) for lab in self.cam_labels):
            self.answer.start(300)
            return
        self.fill_modes()
        self.refresh()
        self.changed.emit()

    def main_modes(self):
        """{res: [fps]} of the main source: the camera's modes, or the sizes a screen is offered."""
        path = self.path_of(self.cfg.get("device", ""))
        if self.is_screen(path):
            return {r: [30, 60, 25, 15, 10, 5] for r in self.core.screen_sizes(*self.screen_size(path))}, True
        return self.modes_for(path, bool(self.cfg.get("cam1_on", True))), False

    def fill_choice(self, key, first, rest):
        """The Resolution or FPS list of a camera: `first` as [(text, value)], then the numbers. A saved value that
        is not there becomes the first one of the list."""
        cb = self.bound.get(key)
        if not isinstance(cb, QComboBox):
            return
        texts, data = [t for t, _v in first] + [str(x) for x in rest], [v for _t, v in first] + [str(x) for x in rest]
        fill_combo(cb, texts, data)
        cur = str(self.get_setting(key))
        if cur not in data and data:
            cur = data[0]
        widget_set(cb, cur)
        cb.setToolTip(tr(cb.currentText()))              # (it can be cut off in a narrow window)
        self.put_setting(key, cur)

    def fill_source_modes(self, key, path, modes, fps_only=False):
        """The lists of a video file or network camera: its real resolution and FPS first, marked as the original."""
        core = self.core
        info = core.media_info(path, wait=False, ask=False)
        size = f"{info['w']}x{info['h']}" if info else ""
        rate = round(info["fps"]) if info else 0
        if not fps_only:
            self.fill_choice(key + "res", [(f"{size} (original)" if info else core.ORIGINAL, core.ORIGINAL)], [m for m in modes if m != size])
        self.fill_choice(key + "fps", [(f"{info['fps']:.5g} (original)" if info else core.ORIGINAL, core.ORIGINAL)],
                         [f for f in next(iter(modes.values())) if f != rate])

    def fill_modes(self):
        """The Resolution and FPS lists of Camera 1, and the additional cameras' lists."""
        core = self.core
        modes, screen = self.main_modes()
        path = self.path_of(self.cfg.get("device", ""))
        if core.is_source(path):
            self.fill_source_modes("", path, modes)
        else:
            self.fill_choice("res", [(core.AUTO, core.AUTO)] if screen else [], modes)
            rates = modes.get(str(self.cfg.get("res")))
            if rates is None and screen:
                rates = next(iter(modes.values()), [30, 15])
            self.fill_choice("fps", [], rates or [30, 15])
        for n in (2, 3, 4):
            self.fill_extra_modes(n)

    def fill_extra_modes(self, n, fps_only=False):
        """Resolution and FPS lists of additional camera n from what that camera supports."""
        core, key = self.core, f"cam{n}_"
        path = self.path_of(self.get_setting(key + "dev"))
        if not path or key + "res" not in self.bound or key + "fps" not in self.bound:
            return
        modes = self.modes_for(path, bool(self.get_setting(key + "on")))
        if core.is_source(path):
            self.fill_source_modes(key, path, modes, fps_only)
            return
        if not fps_only:
            self.fill_choice(key + "res", [(core.AUTO, core.AUTO)], modes)
        rates = modes.get(str(self.get_setting(key + "res")))
        if rates is None:                            # Auto: what it has in any size, see pick_mode_for
            rates = sorted({r for some in modes.values() for r in some}, reverse=True)
        self.fill_choice(key + "fps", [(core.AUTO, core.AUTO)], rates)

    def as_original(self, key):
        """Another video file or network camera was chosen: it starts with its own resolution and FPS."""
        if self.core.is_source(self.path_of(self.get_setting(key + "dev" if key else "device"))):
            self.put_setting(key + "res", self.core.ORIGINAL)
            self.put_setting(key + "fps", self.core.ORIGINAL)

    # ---- the sound of each camera
    def own_sound(self, n):
        """The text for the own sound of camera n (a video file or network camera that has one), or ""."""
        core, path = self.core, self.path_of(self.get_setting(f"cam{n}_dev" if n > 1 else "device"))
        if not core.is_source(path):
            return ""
        net = core.is_network(path[4:])
        info = core.media_info(path, wait=False, ask=False)
        if info and not info["audio"] or not info and not net:
            return ""
        return "Sound of the network camera" if net else "Sound of the video file"

    def use_own_sound(self, n):
        """Camera n is another video file or network camera now, or one that is used from now on: it is recorded with its
        own sound, if it has one."""
        if self.own_sound(n):
            self.put_setting(f"aud{n}", self.core.AUD_OWN)

    def sound_choices(self):
        """What a camera's Sound box offers: the mixes, and the microphones ticked in the Audio tab."""
        system = "system sound" not in self.core.LACKS
        out = ["None", "Mix of all sources", self.core.AUD_MICS] + ([self.core.AUD_MICS_SYS] if system else [])
        if self.cfg.get("audio"):
            out.append("Microphone 1")
        out += [f"Microphone {i + 2}" for i, r in enumerate(self.extras("mic")) if r["on"]]
        return out + (["System sound"] if system else []) + (["Background audio"] if self.cfg.get("bg_on") else [])

    def sound_label(self, choice):
        m = re.fullmatch(r"Microphone (\d)", choice)
        if choice == "Background audio" and self.cfg.get("bg_src"):
            return f"Background audio: {self.mic_name('bg')}"
        if not m:
            return choice
        n = int(m.group(1))
        name = self.cfg.get("asource", "") if n == 1 else self.extras("mic")[n - 2]["src"]
        return f"Mic {n}: {name}" if name else choice

    def fill_sound(self):
        vals = self.sound_choices()
        labels = [self.sound_label(c) for c in vals]
        common = (vals, labels)
        for n in (1, 2, 3, 4):
            cb = self.bound.get(f"aud{n}")
            if not isinstance(cb, QComboBox):
                continue
            own = self.own_sound(n)
            vals, labels = (common[0] + [self.core.AUD_OWN], common[1] + [own]) if own else common
            if self.cfg.get(f"aud{n}") not in vals:
                # that microphone was unticked, or the file with the sound is not used any more
                self.put_setting(f"aud{n}", self.core.DEFAULTS[f"aud{n}"] if self.cfg.get(f"aud{n}") == self.core.AUD_OWN else "None")
            if items_of(cb) != labels:
                fill_combo(cb, labels, vals)
            widget_set(cb, self.cfg.get(f"aud{n}"))
            cb.setToolTip(tr(cb.currentText()))          # a long microphone name does not fit in the box
            cb.view().setMinimumWidth(cb.view().sizeHintForColumn(0) + 24)

    # ------------------------------------------------------------ what changes what
    def on_changed(self, key):
        self.after_change(key)
        self.settle()

    def settle(self):
        """Settings that have to fit together (ffrec's _extras_changed)."""
        core = self.core
        self.resolve_duplicates()
        self.fill_sound()
        ids = self.camera_ids()
        want_sys = core.wants_system_sound(self.cfg, ids)
        if bool(self.cfg.get("monitor")) != want_sys:
            eng = self.engine()
            if eng is not None and eng.page("audio") is not None and "monitor" in eng.page("audio").bound:
                eng.page("audio").set_value("monitor", want_sys)
            else:
                self.cfg["monitor"] = want_sys
        if self.in_tracks() and self.cfg.get("container") != "mkv":
            self.put_setting("container", "mkv")      # several video tracks need Matroska
            widget_set(self.bound["container"], "mkv") if "container" in self.bound else None
            self.log("A track for each source needs the mkv container: switched to mkv.")
        self.fix_positions()

    def joined(self):
        """Is the recording a picture that is made of several (or of one on a background)?"""
        n = len(self.camera_ids())
        return n >= 2 or (n == 1 and self.cfg.get("layout") == self.core.LAYOUT_BG)

    def in_tracks(self):
        return self.joined() and self.cfg.get("save_sources") == self.core.SAVE_TRACKS

    def resolve_duplicates(self):
        """One device cannot be two inputs: a ticked camera that is the same device as another input
        is switched to a free camera, or unticked when there is none (and it is said in the log)."""
        if self._resolving:
            return
        self._resolving = True
        try:
            labels = self.camera_labels()
            used = {self.path_of(self.cfg.get("device", ""))} if self.cfg.get("cam1_on", True) else set()
            rows = self.extras("cam")
            for i, row in enumerate(rows):
                n = i + 2
                if not row["on"]:
                    continue
                if self.path_of(row["dev"]) in used:
                    claimed = set(used) | {self.path_of(r["dev"]) for j, r in enumerate(rows)
                                           if r["on"] and j != i}
                    free = next((lab for lab in labels if self.path_of(lab) not in claimed), None)
                    if free:
                        self.put_setting(f"cam{n}_dev", free)
                        widget_set(self.bound[f"cam{n}_dev"], free) if f"cam{n}_dev" in self.bound else None
                        self.log(f"Camera {n} was the same device as another input; switched to {free}.")
                        row["dev"] = free
                        self.as_original(f"cam{n}_")
                        self.fill_extra_modes(n)
                        self.use_own_sound(n)
                    else:
                        self.put_setting(f"cam{n}_on", False)
                        widget_set(self.bound[f"cam{n}_on"], False) if f"cam{n}_on" in self.bound else None
                        self.log(f"Camera {n} was the same device as another input and there is no other "
                                 "camera: switched off.")
                        continue
                used.add(self.path_of(row["dev"]))
        finally:
            self._resolving = False

    def changes(self):
        return {**super().changes(), **{k: self.cfg[k] for k in self.core.POS_KEYS if k in self.cfg}}      # (their buttons are no cfg_ fields)

    def keep_sound(self):
        """Camera 1 is off and no camera in use has a sound: the first one takes over the Sound choice of Camera 1, so
        that a microphone (or the system sound) that was recorded still is."""
        ids = self.camera_ids()
        if ids and 0 not in ids and all(self.cfg.get(f"aud{i + 1}") == "None" for i in ids):
            self.put_setting(f"aud{ids[0] + 1}", self.cfg.get("aud1"))

    def after_change(self, key):
        eng = self.engine()
        if re.fullmatch(r"cam[2-4]_on", key):
            self.fill_extra_modes(int(key[3]))       # (a network camera is asked now that it is used)
            if self.cfg.get(f"aud{key[3]}") == "None" and self.get_setting(key):
                self.use_own_sound(int(key[3]))
        if key in ("cam1_on", "cam2_on", "cam3_on", "cam4_on"):
            self.keep_sound()
        if key == "device":
            self.as_original("")
            self.fill_modes()
            self.use_own_sound(1)
            if eng is not None:                      # what a new Camera 1 needs
                eng._modes_cache.pop(eng.cam_path(), None)
                if eng.ctl == 0:
                    eng._detect_zoom()
                eng._refresh_ctl_list()
                eng._restart_preview()
        elif key == "cam1_on" and eng is not None:
            eng._refresh_ctl_list()
            eng._restart_preview()
        elif key == "res":
            self.fill_modes()
            if eng is not None:
                eng._refresh_zoom_state()
                eng._restart_preview()
        elif key in ("cam2_dev", "cam3_dev", "cam4_dev"):
            self.as_original(key[:5])
            self.fill_extra_modes(int(key[3]))
            self.use_own_sound(int(key[3]))
            if eng is not None:
                eng._cam_device_changed(int(key[3]) - 2)
        elif key in ("cam2_res", "cam3_res", "cam4_res"):
            self.fill_extra_modes(int(key[3]), fps_only=True)
            if eng is not None:
                eng._refresh_zoom_state()
        elif key == "pip_grid":
            self.pip_grid_changed()

    # ------------------------------------------------------------ picture-in-picture places
    def pip_n(self):
        try:
            return int(str(self.cfg.get("pip_grid", "3x3"))[0])
        except (ValueError, IndexError):
            return 3

    def pos_of(self, idx):
        return self.cfg.get(f"pos{min(idx, 3) + 1}", "full")

    def ctl_ids(self):
        return self.camera_ids()

    def build_pos_grids(self):
        """One n x n grid of places (plus 'Full picture') for each camera, in the host_pos<N> boxes."""
        n = self.pip_n()
        self.pos_btns = {}
        for c in range(4):
            host = self.get(f"host_pos{c + 1}")
            if host is None:
                continue
            old = host.layout()
            if old is None:
                QVBoxLayout(host).setContentsMargins(0, 0, 0, 0)
            else:
                while old.count():
                    it = old.takeAt(0)
                    if it.widget():
                        it.widget().deleteLater()
            grid_w = QWidget()
            grid = QGridLayout(grid_w)
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setSpacing(3)
            btns = {}
            for r in range(n):
                for k in range(n):
                    code = f"{r},{k}"
                    b = QPushButton("")
                    b.setFixedSize({2: 56, 3: 38, 4: 30, 5: 24}[n], 22)
                    b.setProperty("place", True)
                    b.clicked.connect(lambda _c=False, i=c, q=code: self.set_pos(i, q))
                    grid.addWidget(b, r, k)
                    btns[code] = b
            host.layout().addWidget(grid_w)
            full = QPushButton(tr("Full picture"))
            full.setProperty("place", True)
            full.setFixedHeight(control_height())
            full.clicked.connect(lambda _c=False, i=c: self.set_pos(i, "full"))
            host.layout().addWidget(full)
            btns["full"] = full
            self.pos_btns[c] = btns

    def pip_grid_changed(self):
        """A different grid: every camera keeps the matching place, then clashes are resolved."""
        n, old = self.pip_n(), self._pip_prev
        if n == old:
            return
        self._pip_prev = n
        for i in range(4):
            self.put_setting(f"pos{i + 1}", self.core.pip_code(self.cfg.get(f"pos{i + 1}"), n, old) or "full")
        self.build_pos_grids()
        self.fix_positions()

    def fix_positions(self):
        """Give every camera in use a place of its own (the first free one when it is taken)."""
        core, used = self.core, set()
        n = self.pip_n()
        for idx in self.ctl_ids():
            code = core.pip_code(self.pos_of(idx), n, n)
            if code is None or code in used:
                code = "full" if ("full" not in used and not used) else next(
                    (q for q in core.pip_order(n) if q not in used), "full")
            if code != self.pos_of(idx):
                self.put_setting(f"pos{idx + 1}", code)
            used.add(code)

    def set_pos(self, idx, code):
        taken = {self.pos_of(i) for i in self.ctl_ids() if i != idx}
        if code in taken or idx not in self.ctl_ids():
            return
        self.put_setting(f"pos{idx + 1}", code)
        self.refresh()
        self.changed.emit()

    def refresh_pos_buttons(self, enabled):
        ids = self.ctl_ids()
        for idx, btns in self.pos_btns.items():
            mine = self.pos_of(idx)
            others = {self.pos_of(i) for i in ids if i != idx}
            used = idx in ids
            active = enabled and used
            for code, b in btns.items():
                cell = code != "full"
                if not used:
                    b.setEnabled(False)
                    b.setText("" if cell else tr("Full picture"))
                    b.setStyleSheet("")
                    continue
                if code == mine:
                    b.setStyleSheet("background-color: #3b82f6; color: white;")
                    b.setText("" if cell else tr("Full picture"))
                    b.setEnabled(active)
                elif code in others:
                    b.setStyleSheet("")
                    b.setText("✕" if cell else tr("Full picture"))
                    b.setEnabled(False)
                else:
                    b.setStyleSheet("")
                    b.setText("" if cell else tr("Full picture"))
                    b.setEnabled(active)

    # ---- buttons of the Layout tab
    def on_bg_browse(self):
        path, _f = QFileDialog.getOpenFileName(self.widget, tr("Background picture or video"), self.cfg.get("bg_image", ""),
                                               "Pictures and videos (*.png *.jpg *.jpeg *.bmp *.webp *.mp4 *.mkv *.mov *.webm *.avi *.m4v *.gif);;"
                                               "Pictures (*.png *.jpg *.jpeg *.bmp *.webp);;All files (*)")
        if path and "bg_image" in self.bound:
            self.set_value("bg_image", path)
            self.fit_to_background(path)

    def fit_to_background(self, path):
        """A new background picture: record in the next larger size of the list."""
        if not path:
            return
        info = self.core.media_info("url:" + path)
        wh = (info["w"], info["h"]) if info and not info.get("still") else self.core.image_size(path)
        if wh and "bg_size" in self.bound:
            size = self.core.pick_bg_size(*wh)
            self.set_value("bg_size", size)
            self.log(f"Background {wh[0]}x{wh[1]}: video size set to {size}.")

    def _browse_frame(self, n):
        path, _f = QFileDialog.getOpenFileName(self.widget, tr("Picture frame of camera {}", n), self.cfg.get(f"frame{n}") or "",
                                               "Pictures with transparency (*.png *.webp *.gif *.apng);;All files (*)")
        if path and f"frame{n}" in self.bound:
            self.bound[f"frame{n}"].setText(path)

    def on_frame1(self):
        self._browse_frame(1)

    def on_frame2(self):
        self._browse_frame(2)

    def on_frame3(self):
        self._browse_frame(3)

    def on_frame4(self):
        self._browse_frame(4)

    def on_bg_clear(self):
        if "bg_image" in self.bound:
            self.set_value("bg_image", "")

    def on_manage_src(self):
        if self.host is not None:
            self.host.show_tab("sources")

    def fill_bg_picture(self):
        """What can be behind the cameras: nothing, the video files of Other Sources, and the file that was chosen with Browse. The
        setting is the path of the file, so a file that is taken off Other Sources stays the background."""
        core, cb = self.core, self.bound.get("bg_image")
        if not isinstance(cb, QComboBox):
            return
        now = os.path.expanduser(str(self.cfg.get("bg_image") or "").strip())
        files = [(x["label"], x["url"]) for x in sorted(core.load_custom_inputs(), key=lambda x: core.natural_key(x["label"]))
                 if not core.is_network(x["url"]) and not core.is_audio_file(x["url"])]
        if now and now not in [path for _label, path in files]:
            files.append((os.path.basename(now) or now, now))
        names, paths = [self.NO_BG] + [x for x, _p in files], [""] + [p for _x, p in files]
        if items_of(cb) != names or [cb.itemData(i) for i in range(cb.count())] != paths:
            fill_combo(cb, names, paths)
        cb.setProperty("by_data", True)
        widget_set(cb, now)
        if cb.property("help") is None:
            cb.setProperty("help", cb.toolTip())
        cb.setToolTip(cb.property("help") + (f"\n\n{now}" if now else ""))

    def _centre(self, n):
        for key in (f"mx{n}", f"my{n}"):
            self.put_setting(key, 0)         # also when the slider already shows 0 and sends nothing
            if key in self.bound:
                widget_set(self.bound[key], 0)
        self.refresh()
        self.changed.emit()

    def on_centre1(self):
        self._centre(1)

    def on_centre2(self):
        self._centre(2)

    def on_centre3(self):
        self._centre(3)

    def on_centre4(self):
        self._centre(4)

    # ------------------------------------------------------------ what is usable when, and the notes
    def show(self, name, on):
        wd = self.get(name)
        if wd is not None:
            wd.setVisible(bool(on))

    def refresh(self):
        super().refresh()
        self.fill_sound()
        core, cfg = self.core, self.cfg
        for n in (1, 2, 3, 4):
            self.tell_fold(f"grp_cam{n}", self.get_setting(f"cam{n}_on"), core.plain_camera(self.get_setting(f"cam{n}_dev" if n > 1 else "device")))
        rows = self.extras("cam")
        ids = self.camera_ids()
        any_cam = len(ids) >= 2                      # more than one camera at the same time
        for name in ("cfg_device", "cfg_res", "cfg_fps"):
            self.enable(name, 0 in ids)
        lay = cfg.get("layout")
        joined = any_cam or lay == core.LAYOUT_BG
        # sources
        for n, row in zip((2, 3, 4), rows):
            for f in ("dev", "res", "fps"):
                self.enable(f"cfg_cam{n}_{f}", row["on"])
        frames = []
        for i in range(4):
            exists = i in ids
            on = bool(exists)
            self.enable(f"cfg_vdelay{i + 1}", on)
            self.enable(f"cfg_sdelay{i + 1}", on and cfg.get(f"aud{i + 1}") == core.AUD_OWN and bool(self.own_sound(i + 1)))
            self.enable(f"cfg_aud{i + 1}", on)
            self.enable(f"cfg_shape{i + 1}", on)
            shaped = on and cfg.get(f"shape{i + 1}") != "None"
            framed = shaped and cfg.get(f"shape{i + 1}") == core.FRAME        # the frame is there instead of a box
            for name in (f"label_frame{i + 1}", f"cfg_frame{i + 1}", f"btn_frame{i + 1}"):
                self.show(name, framed)
            if framed:
                frames.append((i + 1, core.frame_look(cfg.get(f"frame{i + 1}"))["error"]))
            shaped = shaped and not framed
            self.enable(f"cfg_box_s{i + 1}", shaped)
            for part in ("box_c", "bsize"):
                self.enable(f"cfg_{part}{i + 1}", shaped and cfg.get(f"box_s{i + 1}") != "None")
            self.enable(f"cfg_round{i + 1}", on and cfg.get(f"shape{i + 1}") == "Rounded rectangle")
            movable = on and joined and ((lay == core.LAYOUT_PIP and self.pos_of(i) != "full")
                                         or (lay == core.LAYOUT_BG and (i == 0 or exists)))
            for key in (f"cfg_mx{i + 1}", f"cfg_my{i + 1}", f"btn_centre{i + 1}"):
                self.enable(key, movable)
        self.show("grp_frames", bool(frames))
        self.say("lbl_frame_note", "\n".join(f"⚠ Camera {n}: {why}" for n, why in frames if why))
        self.show("lbl_frame_note", any(why for _n, why in frames))
        # layout page
        saving = cfg.get("save_sources")
        self.enable("cfg_save_sources", self.joined())
        self.enable("cfg_save_bg", self.joined())
        self.show("cfg_save_bg", saving != core.SAVE_NO and lay == core.LAYOUT_BG)
        self.say("lbl_save_note", self.save_note(saving) if saving != core.SAVE_NO else "")
        self.show("grp_bg", lay == core.LAYOUT_BG)
        pip = lay == core.LAYOUT_PIP
        self.show("grp_pip", lay in (core.LAYOUT_PIP, core.LAYOUT_BG))
        self.show("box_places", pip)
        for n in (1, 2, 3, 4):
            self.show(f"host_pos{n}", pip)
        free = bool(cfg.get("free_move"))
        title = self.heads.get("grp_pip")
        if title is not None:
            title.rename(tr(("Picture-in-picture places / position" if free else "Picture-in-picture places / position inside the cell") if pip else
                            "Position" if free else "Position inside the cell"))
        self.say("lbl_pip_note", (
            "One camera can fill the picture; the others sit on it as small insets. Two cameras cannot share a place. " if pip else "") + (
            "The sliders move a camera to any place in the video. At 0% it is in the middle of its own place." if free else
            "The sliders move a camera inside its place. One that is as wide or as high as its place cannot move that way."))
        bg_on = lay == core.LAYOUT_BG
        self.say("lbl_bg_help", "Every camera has its own cell: Camera 1 top left, Camera 2 top right, Camera 3 bottom left, Camera 4 bottom right."
                 if cfg.get("bg_arr") == core.BG_ARRANGEMENTS[5] else
                 "Camera 1 takes 4/5 of the table; cameras 2-4 take the three small cells in the other 1/5.")
        for name in ("cfg_bg_image", "btn_bg_browse", "btn_bg_clear", "cfg_bg_margin", "cfg_bg_gap",
                     "cfg_bg_arr", "cfg_bg_size"):
            self.enable(name, bg_on)
        self.fill_bg_picture()
        self.enable("cfg_pip_grid", pip and any_cam)
        self.refresh_pos_buttons(pip and any_cam)
        # notes
        tracks = self.in_tracks()
        self.enable("cfg_container", not tracks)
        self.say("lbl_multi_note", self.multi_note(lay, any_cam))
        self.refresh_encoding(tracks)

    def save_note(self, saving):
        """What is written besides the joined picture."""
        if not self.joined():
            return "Only used when more than one camera is in use, or with the Background image layout."
        where = ("The recording gets a folder with its name. In it are the joined video, as always, and a file for each source "
                 "(…_cam1, …_cam2, …_background)." if saving == self.core.SAVE_FILES else
                 "The recording is one mkv file. Its first tracks are the joined video and its sound, as always, and after them come the "
                 "tracks of each source. Most players play only the first ones: in VLC choose Video > Video Track.")
        return where + (" A camera is saved at its full size with its zoom, flip and effects, without shape, box and position, and with "
                        "the sound chosen for it on the Sources page. Every source is one more video to encode at the same time.")

    def multi_note(self, lay, any_cam):
        core = self.core
        bw = "Cameras on the same USB controller share its bandwidth."
        if lay == core.LAYOUT_BG:
            return (("Background image layout: the cameras sit on the picture in a table (see the Layout "
                     "tab). Camera 1 is the big one. " if any_cam and self.cfg.get("bg_arr") != core.BG_ARRANGEMENTS[5] else
                     "Background image layout: the cameras sit on the picture in a table (see the Layout tab). " if any_cam else
                     "Background image layout: camera 1 sits in the center of the table on the picture "
                     "(see the Layout tab). Tick Use on Camera 2, 3 or 4 to add more cameras. ") + bw)
        if not self.camera_ids():
            kind = core.AUDIO_FILES.get(self.cfg.get("acodec"), "m4a")
            return ("No camera or screen is in use: only sound is recorded, in a ." + kind + " file. Choose the "
                    "microphones, the sound codec and the bitrate on the Audio tab.")
        if not any_cam:
            return "Tick Use on Camera 2, 3 or 4 to record more than one camera at the same time."
        note = ("All cameras are joined into one picture of the selected resolution, each (Auto "
                "resolution = the smallest camera mode that is not enlarged to fill its box.) inside "
                "its own box (color and style per camera). Zoom, pan, flip, focus and image settings "
                "are per camera: pick the camera under 'Controls for' on the Preview tab. To save each camera "
                "by itself too, see the Layout page.")
        return (note + "  Cameras on the same USB controller share its bandwidth: if one fails with 'No "
                       "space left on device', lower its resolution or FPS above or use another USB port.")

    def refresh_encoding(self, tracks=False):
        core, cfg = self.core, self.cfg
        v = dict(core.DEFAULTS)
        v.update(cfg)
        eng = core.effective_engine(v)
        raw_hw = bool(cfg.get("hw"))
        apis = [a for a in core.HW_APIS if core.hw_codecs(a, v) and core.gpu_present(a)]
        cb = self.get("cfg_hwapi")
        if isinstance(cb, QComboBox):
            want = apis or list(core.HW_APIS)
            if items_of(cb) != want:
                fill_combo(cb, want)
                widget_set(cb, cfg.get("hwapi"))
        quality = cfg.get("rc") == core.RATE_MODES[0]
        locked = cfg.get("capture") == core.CAPTURE_MODES[1]      # nothing is encoded: the page is locked
        rules = {
            "cfg_hw": bool(apis), "cfg_hwapi": raw_hw and bool(apis), "cfg_lowpower": eng == "vaapi",
            "cfg_vaapi_device": raw_hw and cfg.get("hwapi") == "VAAPI",
            "cfg_quality": quality, "cfg_vkbps": not quality, "cfg_preset": eng != "vaapi",
            "cfg_codec": True, "cfg_rc": True,
            "cfg_two_pass": (not quality) and eng == "sw" and v["codec"] != "AV1",
            "cfg_container": not tracks,
        }
        for name, on in rules.items():
            self.enable(name, on and not locked)
        self.enable("cfg_capture", True)
        enc = core.HW_ENCODERS.get(eng, {}).get(v["codec"]) \
            or core.sw_encoder(v["codec"])
        note = f"Encoding with {enc} ({'GPU' if eng != 'sw' else 'CPU'})."
        if raw_hw and eng == "sw":
            note += (" The graphics card" if cfg.get("hwapi") == core.HW_AUTO else f" The {cfg.get('hwapi')} hardware") + f" cannot encode {v['codec']} here: the CPU does it."
        self.say("lbl_enc_note", note)
        modes = core.CAPTURE_MODES
        self.say("lbl_capture", {
            modes[0]: "Encoded as it is recorded, with the settings below. Allows live outputs.",
            modes[1]: "Nothing is encoded: the camera's own picture (MJPEG) is stored as it is, or raw frames "
                      "when the picture is edited (layouts, zoom, effects): raw frames are enormous (1080p30 "
                      "is about 90 MB/s) and sound is stored as PCM. Written to .mkv. No live outputs.",
            modes[2]: "Recorded like the previous choice (light on the CPU), then converted with the "
                      "settings below when recording stops; the temporary raw file is deleted when the "
                      "conversion succeeds. No live outputs.",
        }.get(cfg.get("capture"), ""))
        cont = core.container_fix({"container": cfg.get("container"), "codec": cfg.get("codec"),
                                   "acodec": cfg.get("acodec", "AAC")})
        self.say("lbl_container_note", "mkv is required: one file with several video tracks" if tracks
                 else "; ".join(cont[3]))


class PreviewPage(EnginePage):
    """The Preview tab: the picture area and the camera controls (zoom, pan, flip, focus) of the camera
    chosen under "Controls for". Each camera has its own values: Camera 1 in the settings themselves,
    cameras 2 to 4 inside "camcfg"."""

    def __init__(self, core, cfg, preset, ui_path=PREVIEW_UI, host=None, parent=None):
        self.host = host
        self.ctl = 0                 # the camera the controls belong to (0 = Camera 1)
        self.shape = (16, 9)         # the proportions of the picture area
        self.placed = False          # is the resize bar where it was the last time?
        self.keep_later = QTimer(singleShot=True)
        self.keep_later.timeout.connect(self.keep_bar)
        super().__init__(core, cfg, preset, ui_path, parent)
        if self.get("btn_ctl_panel") is not None:        # (the row does not move when it changes, see button_width)
            self.get("btn_ctl_panel").setProperty("texts", [tr("Hide camera controls"), tr("Show camera controls")])

    # ---- per-camera storage
    def camcfg(self):
        try:
            d = json.loads(self.cfg.get("camcfg") or "{}")
            return d if isinstance(d, dict) else {}
        except ValueError:
            return {}

    def get_setting(self, key):
        if key in self.core.PER_CAM_KEYS and self.ctl > 0:
            return self.camcfg().get(str(self.ctl), {}).get(key, self.core.DEFAULTS[key])
        return super().get_setting(key)

    def put_setting(self, key, value):
        if key in self.core.PER_CAM_KEYS and self.ctl > 0:
            d = self.camcfg()
            d.setdefault(str(self.ctl), {})[key] = value
            self.cfg["camcfg"] = json.dumps(d)
        else:
            super().put_setting(key, value)

    def changes(self):
        out = super().changes()
        if any(k in self.core.PER_CAM_KEYS for k in self.bound):
            out["camcfg"] = self.cfg.get("camcfg", "{}")
        out["preview_cam"] = self.cfg.get("preview_cam", 0)
        return out

    def choices(self):
        self.fill_speakers()

    # ---- hearing the video files and network cameras
    def fill_speakers(self):
        """The devices that can play sound now. A saved one that is not connected stays in the list."""
        cb = self.bound.get("listen_dev")
        if not isinstance(cb, QComboBox):
            return
        cb.setProperty("by_data", True)
        found = sorted(self.core.list_speakers(), key=lambda x: self.core.natural_key(x[0]))
        cur = self.cfg.get("listen_dev", "default")
        if cur != "default" and cur not in [n for _t, n in found]:
            found.append((f"Not connected: {cur}", cur))
        texts, data = ["System default"] + [t for t, _n in found], ["default"] + [n for _t, n in found]
        if [cb.itemData(i) for i in range(cb.count())] != data:
            fill_combo(cb, texts, data)
        widget_set(cb, cur)

    # ---- pausing network cameras and video files
    PAUSE, RESUME = "⏸ Pause", "▶ Resume"

    def refresh_pause(self, eng):
        """A line for each camera that is a file or a network camera; its button works while there is a preview or recording of it. That of a
        network camera has a menu: what it does after the pause."""
        used, shown = self.camera_ids() if eng is not None else [], False
        for i in range(4):
            wd = self.get(f"btn_pause{i + 1}")
            if wd is None:
                continue
            path = str(eng._path_of(i)) if i in used else ""
            feed = eng.feed_of(i) if self.core.is_source(path) else None
            paused = feed is not None and feed.paused
            net = self.core.is_source(path) and self.core.is_network(path[4:])
            keep = net and bool(self.cfg.get(f"keep{i + 1}"))
            behind = getattr(feed, "behind", 0)
            late = self.core.clock(int(behind)) if behind >= 1 else ""
            name = self.core.plain_source(self.camera_source(i)) if self.core.is_source(path) else ""
            self.feeds[i] = ("", "") if not self.core.is_source(path) else (("Paused: {} ({} behind)", name, late) if paused else ("Playing: {} ({} behind)", name, late)) if late else (
                "Not playing: {}" if feed is None else "Paused: {}" if paused else "Playing: {}", name)
            self.show_feed(i)
            self.mark_paused(i, paused)
            if self.get(f"btn_live{i + 1}") is not None:
                self.get(f"btn_live{i + 1}").setVisible(keep)
                self.get(f"btn_live{i + 1}").setEnabled(keep and feed is not None and (paused or behind > 0))
            self.enable(f"cfg_keep{i + 1}", eng is None or eng.proc is None)
            menu = self.pause_menus.get(i)
            if menu is not None:
                menu.sync()
                wd.setPopupMode(QToolButton.MenuButtonPopup if net else QToolButton.DelayedPopup)      # (no arrow for a file)
                set_arrow(wd, menu if net else None, half=net and feed is None)
            for name in (f"box_feed{i + 1}", f"label_feed{i + 1}", f"lbl_feed{i + 1}", f"btn_pause{i + 1}"):
                if self.get(name) is not None:
                    self.get(name).setVisible(self.core.is_source(path))
            shown = shown or self.core.is_source(path)
            wd.setEnabled(feed is not None or net and menu is not None)
            wd.setText(tr(self.RESUME if paused else self.PAUSE))
            wd.setToolTip(tr("Its picture stands still, without sound. " + ("When it goes on, it is live again." if net and not keep
                                                                         else "It goes on from the same point, and is behind live then." if net
                                                                         else "The video goes on from the same point.")))
        if self.get("grp_playback") is not None:
            self.get("grp_playback").setVisible(shown)

    def show_feed(self, i):
        """What camera i does, with its name, which is cut when there is no room: the time behind it is always shown."""
        lbl = self.get(f"lbl_feed{i + 1}")
        if not isinstance(lbl, QLabel):
            return
        text, name, *late = self.feeds[i]
        if not text:                                 # (neither a network camera nor a file: the line is hidden)
            lbl.setText("")
            return
        room = lbl.width() - lbl.indent() - lbl.fontMetrics().horizontalAdvance(tr(text, "", *late)) - 2
        lbl.setText(tr(text, lbl.fontMetrics().elidedText(name, Qt.ElideRight, max(room, lbl.fontMetrics().horizontalAdvance("…"))), *late))
        lbl.setToolTip(tr(text, name, *late))

    def mark_paused(self, i, paused):
        """The line of a paused camera is yellow."""
        box = self.get(f"box_feed{i + 1}")
        if box is not None and bool(box.property("paused")) != paused:
            box.setProperty("paused", paused)
            for wd in (box, *box.findChildren(QLabel)):
                wd.style().unpolish(wd)
                wd.style().polish(wd)

    def toggle_pause(self, i):
        eng = self.engine()
        feed = eng.feed_of(i) if eng is not None else None
        if feed is not None:
            eng.pause_source(i, not feed.paused)
        self.refresh_pause(eng)

    def go_live(self, i):
        eng = self.engine()
        if eng is not None:
            eng.source_live(i)
        self.refresh_pause(eng)

    def on_live1(self):
        self.go_live(0)

    def on_live2(self):
        self.go_live(1)

    def on_live3(self):
        self.go_live(2)

    def on_live4(self):
        self.go_live(3)

    def on_pause1(self):
        self.toggle_pause(0)

    def on_pause2(self):
        self.toggle_pause(1)

    def on_pause3(self):
        self.toggle_pause(2)

    def on_pause4(self):
        self.toggle_pause(3)

    speaker = options = None
    pause_menus = {}

    def add_preview_options(self):
        """"Preview options" and the speaker, see volume.py. The widgets in box_preview_opt are shown as menus."""
        self.pause_menus = {}
        self.feeds = [("Not playing: {}", "")] * 4
        for n in range(1, 5):
            if self.get(f"lbl_feed{n}") is not None:
                self.get(f"lbl_feed{n}").setTextFormat(Qt.PlainText)
                self.get(f"lbl_feed{n}").installEventFilter(self)
            btn, box = self.get(f"btn_pause{n}"), self.get(f"cfg_keep{n}")
            if btn is None:
                continue
            btn.setProperty("texts", [tr(self.PAUSE), tr(self.RESUME)])
            btn.setProperty("own_width", True)
            btn.setMinimumWidth(button_width(btn))
            if isinstance(btn, QToolButton) and box is not None:
                self.pause_menus[n - 1] = volume.BoxMenu(btn, [box])
                QShortcut(QKeySequence("Alt+Down"), btn, activated=btn.showMenu, context=Qt.WidgetShortcut)
        btn, name = self.get("btn_preview_opt"), self.get("label_listen_dev")
        boxes = [self.get(n) for n in ("cfg_rec_preview", "cfg_listen", "cfg_listen_rec")]
        if None not in boxes + [btn, name, self.get("cfg_listen_dev"), self.get("box_preview_opt")]:
            self.get("box_preview_opt").hide()
            self.options = volume.OptionsMenu(btn, [boxes[0], None, *boxes[1:]], self.get("cfg_listen_dev"), name.text(), self.fill_speakers)
        if self.get("btn_speaker") is not None and self.get("cfg_listen_vol") is not None:
            self.speaker = volume.Speaker(self.get("btn_speaker"), self.get("cfg_listen_vol"), self.get("lbl_view"), lambda: self.get("cfg_listen").setChecked(True))

    def on_preview_opt(self):
        pass                                         # its menu opens

    def on_speaker(self):
        if self.speaker is not None:
            self.speaker.click()

    def refresh_listen(self, eng):
        on, rec = bool(self.cfg.get("listen")), bool(eng is not None and eng.proc)
        for name in ("cfg_listen_vol", "cfg_listen_dev", "label_listen_dev"):
            self.enable(name, on)
        self.enable("cfg_listen_rec", on and not rec)
        ready = eng is not None and eng.page("video") is not None and eng.page("audio") is not None
        mics = ready and bool(eng.mics_to_hear())
        can = not rec or bool(eng._players) or bool(mics and self.cfg.get("listen_rec"))
        self.enable("cfg_listen", can)
        if self.speaker is not None:
            self.speaker.show(on and can)
            self.enable("btn_speaker", can)
        if self.options is not None:
            self.options.sync()
        twice = on and self.cfg.get("listen_rec") and eng is not None and eng.page("video") is not None and eng.heard_twice()
        notes = []
        if on and mics:
            notes.append("A microphone is played too. Use headphones: near speakers it hears itself, and it echoes or howls. "
                         "If it does, untick its \"Allow preview\" on the Audio tab.")
        elif on and ready and not eng.files_to_hear():
            allowed = any(r["on"] and r["hear"] for r in eng.mic_rows())
            notes.append("There is nothing to play: no camera has this microphone in its Sound box (Video tab, Sources)." if allowed else
                         "There is nothing to play. For a microphone or a capture card, tick \"Allow preview\" on the Audio tab.")
        if twice:
            notes.append("The system sound is recorded too, so the recording will have this sound twice. "
                         "Play it on another device, or record it only once.")
        self.say("lbl_listen_note", " ".join(notes))
        note = self.get("lbl_listen_note")
        if note is not None:
            note.setVisible(bool(notes))

    # ---- the list "Controls for"
    def after_fill(self):
        cb = self.get("cb_ctl")
        if isinstance(cb, QComboBox):
            cb.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)      # a long name does not make the window wider
            cb.setMinimumContentsLength(16)
            self.refresh_ctl_list()
            cb.currentIndexChanged.connect(lambda _i: self.pick_camera())
        self.add_detach_menu()
        self.add_view_menu()
        lbl = self.picture()
        if lbl is not None:
            lbl.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)   # a picture never resizes the window
            lbl.setMinimumSize(160, 90)
            self.look = lbl.styleSheet()             # of the messages; a picture has no background around it
            lbl.installEventFilter(self)
            self.fit_picture()
        self.add_preview_options()
        split = self.get("split_preview")
        if isinstance(split, QSplitter):
            split.setStretchFactor(0, 1)             # a wider window makes the picture wider
            split.setStretchFactor(1, 0)
            split.splitterMoved.connect(lambda *_a: self.keep_later.start(300))
            split.installEventFilter(self)
            self.get("grp_ctl").installEventFilter(self)
            split.widget(0).installEventFilter(self)
            self.show_controls(not self.look_of_window().get("controls_hidden"))
        self.remember_folds()

    def refresh_ctl_list(self):
        cb = self.get("cb_ctl")
        if not isinstance(cb, QComboBox):
            return
        ids = self.camera_ids()
        labels = [self.camera_label(i) for i in ids]
        if self.ctl not in ids and self.ctl != (ids[0] if ids else 0):
            self.ctl = ids[0] if ids else 0          # its camera is not in use any more: the first one that is
            self.reload_values()
            eng = self.engine()
            if eng is not None and eng.page("preview") is self:
                eng._zoom_pref = self.get_setting("zoom_mode")
                eng._detect_zoom()
        if items_of(cb) != labels:
            fill_combo(cb, labels, ids)
        cb.blockSignals(True)
        cb.setCurrentIndex(max(0, cb.findData(self.ctl)))
        cb.blockSignals(False)
        cb.setToolTip(tr(cb.currentText()))

    def pick_camera(self):
        cb = self.get("cb_ctl")
        idx = cb.currentData() if cb is not None else None
        if idx is None or idx == self.ctl:
            return
        self.collect()                 # what is shown now belongs to the camera that was chosen
        self.ctl = int(idx)
        self.reload_values()
        eng = self.engine()
        if eng is not None:
            eng._zoom_pref = self.get_setting("zoom_mode")
            eng._detect_zoom()         # what this camera can do by itself
        self.refresh()

    def reload_values(self):
        for key, wd in self.bound.items():
            if key in self.core.PER_CAM_KEYS:
                widget_set(wd, self.get_setting(key))

    def reload_from_cfg(self):
        self.ctl = 0
        super().reload_from_cfg()
        eng = self.engine()
        if eng is not None:
            eng._zoom_pref = self.cfg.get("zoom_mode", self.core.DEFAULTS["zoom_mode"])
            eng._detect_zoom()

    # ---- per-camera values, for the recording code
    def cam_value(self, i, key):
        """The stored value of `key` for camera i (0 = Camera 1), whichever camera is shown."""
        if i == 0:
            return self.cfg.get(key, self.core.DEFAULTS[key])
        return self.camcfg().get(str(i), {}).get(key, self.core.DEFAULTS[key])

    # ---- the resize bar between the picture and the camera controls, and the button that hides the controls
    def look_of_window(self):
        """What is remembered of the window itself, the same for every preset."""
        return self.host._look() if hasattr(self.host, "_look") else {}

    def keep_look(self, **new):
        if hasattr(self.host, "keep_look"):
            self.host.keep_look(**new)

    def keep_bar(self):
        split, box = self.get("split_preview"), self.get("grp_ctl")
        if split is not None and box is not None and not box.isHidden():
            self.keep_look(controls_width=split.sizes()[1])

    def place_bar(self):
        """Once the size of the tab is known: the controls as wide as the last time, or as narrow as they can be."""
        split, box = self.get("split_preview"), self.get("grp_ctl")
        self.placed = True
        try:
            width = int(self.look_of_window().get("controls_width", 0))
        except (TypeError, ValueError):
            width = 0
        width = max(width, box.minimumSizeHint().width())
        split.setSizes([max(1, split.width() - split.handleWidth() - width), width])

    def keep_room(self):
        """The window is never too narrow for the camera controls, also while they are hidden: it does not get wider when they are shown."""
        split, box = self.get("split_preview"), self.get("grp_ctl")
        for head in self.folds.values():
            head.keep_width()
        width = least_width(split.widget(0)) + split.handleWidth() + least_width(box)
        if split.minimumWidth() != width:
            split.setMinimumWidth(width)

    def show_controls(self, on):
        box, btn = self.get("grp_ctl"), self.get("btn_ctl_panel")
        if box is None:
            return
        box.setVisible(bool(on))
        self.keep_room()
        if btn is not None:
            btn.setText(tr("Hide camera controls" if on else "Show camera controls"))

    def on_ctl_panel(self):
        on = self.get("grp_ctl").isHidden()
        self.keep_later.stop()
        self.keep_bar()                              # (the bar may have been moved just now)
        self.show_controls(on)
        self.keep_look(controls_hidden=not on)
        if on:
            self.place_bar()

    # ---- the picture
    def picture(self):
        lbl = self.get("lbl_picture")
        return lbl if isinstance(lbl, QLabel) else None

    def show_text(self, text):
        lbl = self.picture()
        if lbl is not None:
            lbl.setPixmap(QPixmap())
            lbl.setText(tr(text))
            lbl.setAlignment(Qt.AlignCenter)
            lbl.setStyleSheet(self.look)
            self.fit_picture()

    def fit_picture(self, size=None):
        """The picture area is as wide as the panel and exactly as high as the picture needs. `size` is that of the
        picture shown; without one, what the preview will have."""
        lbl, eng = self.picture(), self.engine()
        if size is None and eng is not None and hasattr(eng, "_box_size") and eng.main_cam() is not None:
            i = eng.panel_cam() if eng.page("video") is not None else None      # (the cameras are read by the Video tab)
            size = eng._preview_dims() if i is None else eng._cam_tap_size(i)
            if size and abs(size[1] / size[0] - self.shape[1] / self.shape[0]) * lbl.width() < 4:
                size = None                          # (rounded from the size of this area: following it, the area would change each time)
        if size:
            self.shape = size
        w, h = self.shape
        high = max(lbl.minimumHeight(), min(-(-lbl.width() * h // w), self.room_above_playback()))
        if lbl.maximumHeight() != high:
            lbl.setMaximumHeight(high)

    def room_above_playback(self):
        """How high the picture can be so that the group below it (pausing the remote cameras and videos) is never cut off. The window does not
        get lower than what both need at least."""
        box, lbl, tab = self.get("grp_playback"), self.picture(), self.tab_scroll()
        if tab is None:
            return 10000
        shown = box is not None and not box.isHidden()
        other = lbl.mapTo(tab.widget(), QPoint(0, 0)).y() + lbl.parentWidget().layout().spacing() + box.sizeHint().height() + 2 if shown else 0
        least = other + lbl.minimumHeight() if shown else 0
        if tab.minimumHeight() != least:
            tab.setMinimumHeight(least)
        return tab.viewport().height() - other if shown else 10000

    def tab_scroll(self):
        """What this tab scrolls in, or None while the window is being built."""
        wd = self.picture()
        while wd is not None and not isinstance(wd, TabScroll):
            wd = wd.parentWidget()
        if wd is not None and not self.watches_room:
            self.watches_room = True
            wd.viewport().installEventFilter(self)
            if self.get("grp_playback") is not None:
                self.get("grp_playback").installEventFilter(self)
        return wd
    watches_room = False

    def show_frame(self, img):
        lbl = self.picture()
        if lbl is None:
            return
        if (img.width(), img.height()) != self.shape:
            self.fit_picture((img.width(), img.height()))
        if lbl.pixmap().isNull():                    # until now there was a message
            lbl.setAlignment(Qt.AlignLeft | Qt.AlignTop)
            lbl.setStyleSheet("background: transparent;")
        pm = QPixmap.fromImage(img)
        if lbl.width() > 8 and lbl.height() > 8:
            pm = pm.scaled(lbl.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        lbl.setText("")
        lbl.setPixmap(pm)

    def show_result(self, level, text):
        colours = {"error": "#c0392b", "ok": "#1e8449", "warn": "#b9770e", "info": ""}
        lbl = self.get("lbl_result")
        if isinstance(lbl, QLabel):
            lbl.setText(tr(text))
            lbl.setStyleSheet(f"color: {colours.get(level, '')};" if colours.get(level) else "")
            lbl.setVisible(bool(text))

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Show and not self.placed and obj is self.get("split_preview"):
            self.keep_room()
            self.place_bar()
        if ev.type() in (QEvent.Resize, QEvent.LayoutRequest) and obj is self.get("grp_ctl"):
            high = obj.heightForWidth(obj.width())   # a QSplitter does not ask how high the wrapped texts are
            if high <= 0:                            # (none is shown)
                high = obj.minimumSizeHint().height()
            if obj.minimumHeight() != high:
                obj.setMinimumHeight(high)
        if ev.type() == QEvent.LayoutRequest and obj in (self.get("grp_ctl"), self.get("split_preview").widget(0) if self.get("split_preview") else None):
            self.keep_room()
        if ev.type() == QEvent.Resize and obj.objectName().startswith("lbl_feed"):
            self.show_feed(int(obj.objectName()[-1]) - 1)
        if self.watches_room and (ev.type() == QEvent.Resize and obj is self.tab_scroll().viewport()
                                  or ev.type() in (QEvent.Show, QEvent.Hide, QEvent.LayoutRequest) and obj is self.get("grp_playback")):
            self.fit_picture(self.shape)
        if obj is self.get("lbl_view") and ev.type() == QEvent.Resize:
            self.tell_view()
        if obj is self.picture() and ev.type() == QEvent.Resize and self.engine() is not None:
            self.fit_picture(self.shape)
            self.engine().box_resized(ev.size().width(), ev.size().height())
        return False

    # ---- buttons
    def on_zreset(self):
        eng = self.engine()
        if eng is not None:
            eng._zoom_reset()
            return
        for key, val in (("zoom_digital", 1.0), ("pan_x", 0.0), ("pan_y", 0.0)):
            if key in self.bound:
                widget_set(self.bound[key], val)
                self.put_setting(key, val)
        self.refresh()
        self.changed.emit()

    def not_yet(self, what):
        msg = f"{what} is not available here."
        self.say("lbl_result", msg)
        if self.host is not None:
            self.host.log(msg)

    def run(self, method, what, *args):
        eng = self.engine()
        if eng is None:
            self.not_yet(what)
        else:
            getattr(eng, method)(*args)

    def on_preview(self):
        eng = self.engine()
        if eng is None or eng.btn_preview.on:
            self.run("toggle_preview", "The live preview")

    def on_detach(self):
        self.run("toggle_detach", "Detaching the preview")

    def add_detach_menu(self):
        """The arrow of the Detach button (or Alt+Down): all cameras at once, each camera, and the background. With one picture nothing opens, see refresh."""
        btn = self.get("btn_detach")
        if not isinstance(btn, QToolButton):
            return
        self.detach_menu = menu = QMenu(btn)
        menu.aboutToShow.connect(lambda: self.fill_detach_menu(menu))
        QShortcut(QKeySequence("Alt+Down"), btn, activated=btn.showMenu, context=Qt.WidgetShortcut)

    # ---- what the panel shows: the whole video, one camera or the background
    def add_view_menu(self):
        btn, lbl = self.get("btn_preview"), self.get("lbl_view")
        if isinstance(btn, QToolButton):
            self.view_menu = menu = QMenu(btn)
            menu.setToolTipsVisible(True)
            menu.setProperty("boxes", True)          # (round ones, for one choice: style.py)
            self.view_group = QActionGroup(menu)
            menu.aboutToShow.connect(lambda: self.fill_view_menu(menu))
            QShortcut(QKeySequence("Alt+Down"), btn, activated=btn.showMenu, context=Qt.WidgetShortcut)
        if isinstance(lbl, QLabel):
            lbl.installEventFilter(self)

    def show_preview_button(self):
        """Start preview, and its arrow: what the panel shows can also be chosen during a recording, when the preview cannot be started."""
        btn, eng = self.get("btn_preview"), self.engine()
        if btn is None or eng is None:
            return
        on = eng.btn_preview.on
        pick = bool(eng.parts()) and not eng.test_proc and (on or eng.proc is not None)
        btn.setEnabled(on or pick)
        if isinstance(btn, QToolButton):
            set_arrow(btn, self.view_menu if pick else None, half=pick and not on)

    def fill_view_menu(self, menu):
        menu.clear()
        eng = self.engine()
        if eng is None:
            return
        for i in [None] + eng.parts():
            act = menu.addAction(tr(self.view_label(i)).replace("&", "&&"))
            act.setCheckable(True)
            self.view_group.addAction(act)
            act.setChecked(i == eng.view_cam())
            act.setEnabled(eng.can_view(i))
            if not act.isEnabled():
                act.setToolTip(tr("Shown from the next preview or recording"))
            act.triggered.connect(lambda _c=False, k=i: self.pick_view(k))

    def pick_view(self, i):
        """The panel shows camera i, the background, or the whole video (None)."""
        self.cfg["preview_cam"] = 0 if i is None else 5 if i == self.core.BEHIND else i + 1
        self.engine().show_view()
        self.changed.emit()

    def view_label(self, i):
        return self.WHOLE if i is None else "Background" if i == self.core.BEHIND else self.camera_label(i)

    def tell_view(self):
        """Above the picture: what it shows."""
        lbl, eng, ids = self.get("lbl_view"), self.engine(), self.camera_ids()
        if not isinstance(lbl, QLabel) or eng is None:
            return
        i = eng._tested if eng._tested is not None else eng.view_cam()
        if i is None and len(ids) == 1 and self.cfg.get("layout") != self.core.LAYOUT_BG:
            i = ids[0]                               # (the only camera is the whole video)
        text = "" if not ids else tr("Previewing: {}", tr(self.view_label(i)))
        lbl.setToolTip(text)
        lbl.setText(lbl.fontMetrics().elidedText(text, Qt.ElideRight, lbl.width()))
        self.show_preview_button()

    def fill_detach_menu(self, menu):
        menu.clear()
        eng = self.engine()
        if eng is not None and len(self.camera_ids()) >= 2:
            act = menu.addAction(tr("Attach all cameras" if eng.all_detached() else "Detach all cameras"))
            act.setEnabled(not (eng.proc and eng.all_detached()))
            act.triggered.connect(lambda _c=False: eng.toggle_all_windows())
            menu.addSeparator()
        for key, text in eng.detach_menu_items() if eng is not None else ():
            act = menu.addAction(tr(text))
            act.setEnabled(not eng.window_locked(key))
            act.triggered.connect(lambda _c=False, k=key: eng.toggle_cam_window(k))

    def on_zcheck(self):
        self.run("check_zoom", "Checking the zoom")

    def on_image(self):
        self.run("open_image_dialog", "The image adjustments")

    def on_reselect(self):
        self.run("reselect_screen", "Choosing what to share")

    def on_area(self):
        self.run("open_area_dialog", "Selecting an area")

    def on_test(self):
        self.run("test_camera", "The camera test")

    # ---- what the person does on this tab (the recording code does the rest)
    SKIP_VAL = ("zoom_digital", "zoom_hw", "pan_x", "pan_y", "hw_pan", "hw_tilt", "focus")
    HW_AFTER = {"zoom_hw", "hw_pan", "hw_tilt"}

    def _changed(self, key):
        super()._changed(key)
        eng = self.engine()
        if eng is None:
            return
        if key == "zoom_mode":
            eng._on_zoom_mode()
        elif key == "zoom_digital":
            eng._show_zoom_label()
            eng._refresh_zoom_state()
            eng._schedule_preview_restart()
        elif key in ("pan_x", "pan_y"):
            if abs(float(self.get_setting(key))) < 0.04 and float(self.get_setting(key)) != 0.0:
                self.set_value(key, 0.0)                  # snap to the center
            eng._show_pan_labels()
            eng._schedule_preview_restart()
        elif key in self.HW_AFTER:
            eng._show_zoom_label()
            eng._show_pan_labels()
            if eng._hw_after:
                eng.after_cancel(eng._hw_after)
            eng._hw_after = eng.after(80, eng._apply_hw_zoom)
        elif key == "autofocus":
            eng._on_autofocus()
        elif key == "focus":
            self.say("val_focus", str(self.get_setting("focus")))
            if eng._focus_after:
                eng.after_cancel(eng._focus_after)
            eng._focus_after = eng.after(80, eng._apply_focus)
        elif key in ("flip_h", "flip_v"):
            eng._on_flip()
        elif key.startswith("keep"):
            feed = eng.feed_of(int(key[4:]) - 1)
            if feed is not None and not eng.proc:     # (the last picture stays until the camera has answered again)
                feed.set_keep(self.cfg[key])
            self.refresh_pause(eng)
        elif key in ("listen", "listen_vol", "listen_dev"):
            for p in eng._players:                    # at once; the preview starts again when "listen" is ticked
                p.volume = self.cfg["listen_vol"]
                p.set_device(self.cfg["listen_dev"])
            eng._mute_background()

    def refresh(self):
        lbl = self.picture()
        if lbl is not None and lbl.pixmap().isNull():
            self.fit_picture()                    # a setting may have changed the proportions of the picture
        keep = {k: self.get("val_" + k) for k in self.SKIP_VAL}
        saved = {k: (w.text() if w is not None else None) for k, w in keep.items()}
        super().refresh()
        for k, w in keep.items():                 # these labels are written by the recording code
            if w is not None and saved[k] is not None:
                w.setText(saved[k])
        self.refresh_ctl_list()
        self.tell_view()
        self.enable("grp_ctl", bool(self.camera_ids()))       # only sound: there is nothing to control
        eng = self.engine()
        self.refresh_listen(eng)
        self.enable("cfg_rec_preview", "tray" in self.core.LACKS or not self.cfg.get("tray_hide"))      # hidden windows show nothing
        self.refresh_pause(eng)
        hw = bool(eng._hw_mode()) if eng is not None else False
        for name in ("cfg_zoom_digital", "val_zoom_digital", "cfg_pan_x", "val_pan_x", "cfg_pan_y", "val_pan_y"):
            wd = self.get(name)
            if wd is not None:
                wd.setVisible(not hw)
        for name in ("cfg_zoom_hw", "val_zoom_hw", "cfg_hw_pan", "val_hw_pan", "cfg_hw_tilt", "val_hw_tilt"):
            wd = self.get(name)
            if wd is not None:
                wd.setVisible(hw)
        if eng is None:
            zoomed = float(self.get_setting("zoom_digital")) > 1.0
            for name in ("cfg_pan_x", "cfg_pan_y"):
                self.enable(name, zoomed)
            self.enable("cfg_focus", not bool(self.get_setting("autofocus")))
        # (while something in its menu can be used; the button itself says why the window of the preview has to stay)
        cams = [key for key, _text in eng.detach_menu_items()] if eng is not None else []
        self.enable("btn_detach", eng is None or any(not eng.window_locked(key) for key in ("preview", *cams)))
        btn = self.get("btn_detach")
        if isinstance(btn, QToolButton):
            set_arrow(btn, self.detach_menu if cams else None)
        wd = self.get("btn_reselect")
        if wd is not None:
            screen = eng is not None and eng.src_kind() == "wayland" and self.ctl == 0
            wd.setVisible(screen)
        screen = eng is not None and eng.src_kind() != "camera" and eng.main_cam() == 0 and self.ctl == 0
        for name in ("btn_area", "lbl_area_note"):
            wd = self.get(name)
            if wd is not None:
                wd.setVisible(screen)
        if screen:
            area = eng.screen_area(*eng.whole_screen()[:2])
            self.say("lbl_area_note", f"Only an area is captured: {eng.area_text(area)}." if area else "")
            if not area and self.get("lbl_area_note") is not None:
                self.get("lbl_area_note").hide()
            self.enable("btn_area", not (eng.proc or eng.test_proc or eng._feed_job))
