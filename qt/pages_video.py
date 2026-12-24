"""The Video tab (Sources, Layout, Appearance, Encoding) and the Preview tab's camera controls.
The windows are in ui/video_tab.ui and ui/preview_tab.ui; this file connects them to ffrec's settings
and to what ffrec knows about cameras, modes and encoders."""
import json
import re

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QCheckBox, QLabel, QMenu, QSizePolicy, QSplitter
from qtbase import (QComboBox, QFileDialog, QGridLayout, QInputDialog, QPushButton, QSlider, QVBoxLayout, control_height,
                    QWidget, SettingsPage, VIDEO_UI, PREVIEW_UI, OpenFilter, widget_get, widget_set)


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
    STATIC = (("layout", "LAYOUTS"), ("bg_arr", "BG_ARRANGEMENTS"), ("bg_size", "BG_SIZES"),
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
            cb = self.bound.get(f"aud{n}")
            if isinstance(cb, QComboBox):
                cb.setProperty("by_data", True)
        self.scan_cameras()
        self.fill_sound()

    def after_fill(self):
        core = self.core
        self.settle_cameras()
        self.fill_modes()
        self._pip_prev = self.pip_n()
        self.build_pos_grids()
        self.settle()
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
        self.cam_map = dict(core.sorted_devices(cams + screens)) or {"/dev/video0": "/dev/video0"}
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
        main = core.match_label(self.cfg.get("device", ""), self.cam_map, self.cam_labels[0])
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

    def on_addnet(self):
        """Add a network camera or a video file."""
        url = self.ask_text("Add a camera", "Address (rtsp://user:pass@host/stream, http://…, srt://… "
                                            "or the path of a video file):")
        url = (url or "").strip()
        if not url:
            return
        core = self.core
        label = "Network: " + re.sub(r"//[^@/]*@", "//", url)[:48]
        items = [x for x in core.load_custom_inputs() if x["url"] != url] + [{"label": label, "url": url}]
        core.save_custom_inputs(items)
        self.rescan()

    def ask_text(self, title, text):                # replaced by the tests
        value, ok = QInputDialog.getText(self.widget, title, text)
        return value if ok else ""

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

    def modes_for(self, path):
        if path not in self._modes:
            self._modes[path] = self.core.detect_modes(path) or dict(self.core.DEFAULT_MODES)
        return self._modes[path]

    def main_modes(self):
        """{res: [fps]} of the main source: the camera's modes, or the sizes a screen is offered."""
        path = self.path_of(self.cfg.get("device", ""))
        if self.is_screen(path):
            return {r: [30, 60, 25, 15, 10, 5] for r in self.core.screen_sizes(*self.screen_size(path))}, True
        return self.modes_for(path), False

    def fill_modes(self):
        """The Resolution and FPS lists of Camera 1, and the additional cameras' lists."""
        core = self.core
        modes, screen = self.main_modes()
        res_cb, fps_cb = self.bound.get("res"), self.bound.get("fps")
        if isinstance(res_cb, QComboBox):
            fill_combo(res_cb, ([core.AUTO] if screen else []) + list(modes))
            cur = str(self.cfg.get("res"))
            if cur not in items_of(res_cb):
                cur = core.AUTO if screen else next(iter(modes))
            widget_set(res_cb, cur)
            self.put_setting("res", cur)
        if isinstance(fps_cb, QComboBox):
            rates = modes.get(str(self.cfg.get("res")))
            if rates is None and screen:
                rates = next(iter(modes.values()), [30, 15])
            fps_list = [str(f) for f in (rates or [30, 15])]
            fill_combo(fps_cb, fps_list)
            cur = str(self.cfg.get("fps"))
            if cur not in fps_list:
                cur = fps_list[0]
            widget_set(fps_cb, cur)
            self.put_setting("fps", cur)
        for n in (2, 3, 4):
            self.fill_extra_modes(n)

    def fill_extra_modes(self, n, fps_only=False):
        """Resolution and FPS lists of additional camera n from what that camera supports."""
        core = self.core
        res_cb, fps_cb = self.bound.get(f"cam{n}_res"), self.bound.get(f"cam{n}_fps")
        path = self.path_of(self.get_setting(f"cam{n}_dev"))
        if not path or res_cb is None or fps_cb is None:
            return
        modes = self.modes_for(path)
        if not fps_only:
            fill_combo(res_cb, [core.AUTO] + list(modes))
            cur = str(self.get_setting(f"cam{n}_res"))
            if cur not in items_of(res_cb):
                cur = core.AUTO
            widget_set(res_cb, cur)
            self.put_setting(f"cam{n}_res", cur)
        rates = modes.get(str(self.get_setting(f"cam{n}_res")))
        fill_combo(fps_cb, [core.AUTO] + [str(f) for f in (rates or [])])
        cur = str(self.get_setting(f"cam{n}_fps"))
        if cur not in items_of(fps_cb):
            cur = core.AUTO
        widget_set(fps_cb, cur)
        self.put_setting(f"cam{n}_fps", cur)

    # ---- the sound of each camera
    def sound_choices(self):
        """What a camera's Sound box offers: the mixes, and the microphones ticked in the Audio tab."""
        out = ["None", "Mix of all sources", self.core.AUD_MICS, self.core.AUD_MICS_SYS]
        if self.cfg.get("audio"):
            out.append("Microphone 1")
        out += [f"Microphone {i + 2}" for i, r in enumerate(self.extras("mic")) if r["on"]]
        return out + ["System sound"]

    def sound_label(self, choice):
        m = re.fullmatch(r"Microphone (\d)", choice)
        if not m:
            return choice
        n = int(m.group(1))
        name = self.cfg.get("asource", "") if n == 1 else self.extras("mic")[n - 2]["src"]
        return f"Mic {n}: {name}" if name else choice

    def fill_sound(self):
        vals = self.sound_choices()
        labels = [self.sound_label(c) for c in vals]
        for n in (1, 2, 3, 4):
            cb = self.bound.get(f"aud{n}")
            if not isinstance(cb, QComboBox):
                continue
            if self.cfg.get(f"aud{n}") not in vals:
                self.put_setting(f"aud{n}", "None")        # that microphone was unticked
            if items_of(cb) != labels:
                fill_combo(cb, labels, vals)
            widget_set(cb, self.cfg.get(f"aud{n}"))
            cb.setToolTip(cb.currentText())          # a long microphone name does not fit in the box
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
        want_sys = any(self.cfg.get(f"aud{i + 1}") in ("System sound", core.AUD_MICS_SYS) for i in ids) if ids else bool(self.cfg.get("audio_sys"))
        if bool(self.cfg.get("monitor")) != want_sys:
            eng = self.engine()
            if eng is not None and eng.page("audio") is not None and "monitor" in eng.page("audio").bound:
                eng.page("audio").set_value("monitor", want_sys)
            else:
                self.cfg["monitor"] = want_sys
        if (self.cfg.get("layout") == core.LAYOUT_TRACKS and len(ids) >= 2
                and self.cfg.get("container") != "mkv"):
            self.put_setting("container", "mkv")      # several video tracks need Matroska
            widget_set(self.bound["container"], "mkv") if "container" in self.bound else None
            self.log("Layout 'Separate video tracks' needs the mkv container: switched to mkv.")
        self.fix_positions()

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
                    else:
                        self.put_setting(f"cam{n}_on", False)
                        widget_set(self.bound[f"cam{n}_on"], False) if f"cam{n}_on" in self.bound else None
                        self.log(f"Camera {n} was the same device as another input and there is no other "
                                 "camera: switched off.")
                        continue
                used.add(self.path_of(row["dev"]))
        finally:
            self._resolving = False

    def box_touched(self, key):
        """The style, colour or size of a border was chosen by hand: it is drawn from now on, also around a camera
        that is alone in the picture (ffrec's _deco_on), and auto_box leaves it alone."""
        for keys in (self.core.BOXS_KEYS, self.core.BOX_KEYS, self.core.BSIZE_KEYS):
            if key in keys:
                touched = set(str(self.cfg.get("box_touched", "")).split(",")) | {str(keys.index(key))}
                self.cfg["box_touched"] = ",".join(sorted(x for x in touched if x))

    def _changed(self, key):                     # a change by the person, not by the program
        self.box_touched(key)
        super()._changed(key)

    def auto_box(self):
        """A shared desktop gets no border unless one was asked for; cameras have the "Solid" one."""
        want = "None" if self.is_screen(self.path_of(self.cfg.get("device", ""))) else "Solid"
        if "0" not in str(self.cfg.get("box_touched", "")).split(",") and self.cfg.get("box_s1") in ("Solid", "None"):
            self.put_setting("box_s1", want)
            if "box_s1" in self.bound:
                widget_set(self.bound["box_s1"], want)

    def changes(self):
        return {**super().changes(), "box_touched": self.cfg.get("box_touched", ""),
                **{k: self.cfg[k] for k in self.core.POS_KEYS if k in self.cfg}}      # (their buttons are no cfg_ fields)

    def keep_sound(self):
        """Camera 1 is off and no camera in use has a sound: the first one takes over the Sound choice of Camera 1, so
        that a microphone (or the system sound) that was recorded still is."""
        ids = self.camera_ids()
        if ids and 0 not in ids and all(self.cfg.get(f"aud{i + 1}") == "None" for i in ids):
            self.put_setting(f"aud{ids[0] + 1}", self.cfg.get("aud1"))

    def after_change(self, key):
        eng = self.engine()
        if key in ("cam1_on", "cam2_on", "cam3_on", "cam4_on"):
            self.keep_sound()
        if key == "device":
            self.auto_box()
            self.fill_modes()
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
            self.fill_extra_modes(int(key[3]))
            if eng is not None:
                eng._cam_device_changed(int(key[3]) - 2)
        elif key in ("cam2_res", "cam3_res", "cam4_res"):
            self.fill_extra_modes(int(key[3]), fps_only=True)
            if eng is not None:
                eng._refresh_zoom_state()
        elif key == "pip_grid":
            self.pip_grid_changed()
        elif key == "preview_all" and eng is not None:
            eng._restart_preview()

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
            full = QPushButton("Full picture")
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
                    b.setText("" if cell else "Full picture")
                    b.setStyleSheet("")
                    continue
                if code == mine:
                    b.setStyleSheet("background-color: #3b82f6; color: white;")
                    b.setText("" if cell else "Full picture")
                    b.setEnabled(active)
                elif code in others:
                    b.setStyleSheet("")
                    b.setText("✕" if cell else "Full picture")
                    b.setEnabled(False)
                else:
                    b.setStyleSheet("")
                    b.setText("" if cell else "Full picture")
                    b.setEnabled(active)

    # ---- buttons of the Layout tab
    def on_bg_browse(self):
        path, _f = QFileDialog.getOpenFileName(self.widget, "Background image", self.cfg.get("bg_image", ""),
                                               "Pictures (*.png *.jpg *.jpeg *.bmp *.webp);;All files (*)")
        if path and "bg_image" in self.bound:
            self.bound["bg_image"].setText(path)
            self.fit_to_background(path)

    def fit_to_background(self, path):
        """A new background picture: record in the next larger size of the list."""
        wh = self.core.image_size(path)
        if wh and "bg_size" in self.bound:
            size = self.core.pick_bg_size(*wh)
            self.set_value("bg_size", size)
            self.log(f"Background image {wh[0]}x{wh[1]}: video size set to {size}.")

    def on_bg_clear(self):
        if "bg_image" in self.bound:
            self.bound["bg_image"].setText("")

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
    def enable(self, name, on):
        wd = self.get(name)
        if wd is not None:
            wd.setEnabled(bool(on))

    def show(self, name, on):
        wd = self.get(name)
        if wd is not None:
            wd.setVisible(bool(on))

    def refresh(self):
        super().refresh()
        self.fill_sound()
        core, cfg = self.core, self.cfg
        rows = self.extras("cam")
        ids = self.camera_ids()
        any_cam = len(ids) >= 2                      # more than one camera at the same time
        for name in ("cfg_device", "cfg_res", "cfg_fps"):
            self.enable(name, 0 in ids)
        lay = cfg.get("layout")
        joined = (any_cam or lay == core.LAYOUT_BG) and lay not in core.SPLIT_LAYOUTS
        # sources
        for n, row in zip((2, 3, 4), rows):
            for f in ("dev", "res", "fps"):
                self.enable(f"cfg_cam{n}_{f}", row["on"])
        for i in range(4):
            exists = i in ids
            on = bool(exists)
            self.enable(f"cfg_vdelay{i + 1}", on)
            self.enable(f"cfg_aud{i + 1}", on)
            self.enable(f"cfg_box_s{i + 1}", on)
            self.enable(f"cfg_box_c{i + 1}", on)
            self.enable(f"cfg_shape{i + 1}", on)
            self.enable(f"cfg_bsize{i + 1}", on)
            self.enable(f"cfg_round{i + 1}", on and cfg.get(f"shape{i + 1}") == "Rounded rectangle")
            movable = on and joined and ((lay == core.LAYOUT_PIP and self.pos_of(i) != "full")
                                         or (lay == core.LAYOUT_BG and (i == 0 or exists)))
            for key in (f"cfg_mx{i + 1}", f"cfg_my{i + 1}", f"btn_centre{i + 1}"):
                self.enable(key, movable)
        # layout page
        self.show("grp_bg", lay == core.LAYOUT_BG)
        pip = lay == core.LAYOUT_PIP
        self.show("grp_pip", lay in (core.LAYOUT_PIP, core.LAYOUT_BG))
        self.show("box_places", pip)
        for n in (1, 2, 3, 4):
            self.show(f"host_pos{n}", pip)
            self.show(f"label_pos{n}", pip)
        grp = self.get("grp_pip")
        if grp is not None:
            grp.setTitle("Picture-in-picture places / position inside the cell" if pip
                         else "Position inside the cell")
        self.say("lbl_pip_note", (
            "One camera can fill the picture; the others sit on it as small insets. Two cameras cannot "
            "share a place. The sliders move a camera inside its place." if pip else
            "The sliders move a camera inside its cell of the table.") if lay in (core.LAYOUT_PIP, core.LAYOUT_BG) else "")
        bg_on = lay == core.LAYOUT_BG
        for name in ("cfg_bg_image", "btn_bg_browse", "btn_bg_clear", "cfg_bg_margin", "cfg_bg_gap",
                     "cfg_bg_arr", "cfg_bg_size"):
            self.enable(name, bg_on)
        self.enable("cfg_pip_grid", pip and any_cam)
        self.refresh_pos_buttons(pip and any_cam)
        # notes
        tracks = any_cam and lay == core.LAYOUT_TRACKS
        self.enable("cfg_container", not tracks)
        self.say("lbl_multi_note", self.multi_note(lay, any_cam))
        self.refresh_encoding(tracks)

    def multi_note(self, lay, any_cam):
        core = self.core
        bw = "Cameras on the same USB controller share its bandwidth."
        if lay == core.LAYOUT_BG:
            return (("Background image layout: the cameras sit on the picture in a table (see the Layout "
                     "tab). Camera 1 is the big one. " if any_cam else
                     "Background image layout: camera 1 sits in the centre of the table on the picture "
                     "(see the Layout tab). Tick Use on Camera 2, 3 or 4 to add more cameras. ") + bw)
        if not self.camera_ids():
            kind = core.AUDIO_FILES.get(self.cfg.get("acodec"), "m4a")
            return ("No camera or screen is in use: only sound is recorded, in a ." + kind + " file. Choose the "
                    "microphones, the sound codec and the bitrate on the Audio tab.")
        if not any_cam:
            return "Tick Use on Camera 2, 3 or 4 to record more than one camera at the same time."
        if lay == core.LAYOUT_SEP:
            note = ("Each camera is saved in its own file (…_cam2, …_cam3). Only the main file gets the "
                    "sound; the preview shows the main camera.")
        elif lay == core.LAYOUT_TRACKS:
            note = ("All cameras are saved in ONE file, each as its own video track, so the container must "
                    "be mkv (mp4 is not used for this; the container is switched to mkv). Most players play "
                    "only the first track: in VLC choose Video > Video Track. The preview shows the main "
                    "camera.")
        else:
            note = ("All cameras are joined into one picture of the selected resolution, each (Auto "
                    "resolution = the smallest camera mode that is not enlarged to fill its box.) inside "
                    "its own box (colour and style per camera). Zoom, pan, flip, focus and image settings "
                    "are per camera: pick the camera under 'Controls for' on the Preview tab.")
        return (note + "  Cameras on the same USB controller share its bandwidth: if one fails with 'No "
                       "space left on device', lower its resolution or FPS above or use another USB port.")

    def refresh_encoding(self, tracks=False):
        core, cfg = self.core, self.cfg
        v = dict(core.DEFAULTS)
        v.update(cfg)
        eng = core.effective_engine(v)
        raw_hw = bool(cfg.get("hw"))
        apis = [a for a, found in (("VAAPI", core.vaapi_codecs(v["vaapi_device"])), ("NVENC", core.nvenc_codecs()))
                if found and core.gpu_present(a)]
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
        enc = {"vaapi": core.VAAPI_ENCODERS, "nvenc": core.NVENC_ENCODERS}.get(eng, {}).get(v["codec"]) \
            or core.sw_encoder(v["codec"])
        note = f"Encoding with {enc} ({'GPU' if eng != 'sw' else 'CPU'})."
        if raw_hw and eng == "sw":
            note += f" The {cfg.get('hwapi')} hardware cannot encode {v['codec']} here: the CPU does it."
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
        return out

    # ---- the list "Controls for"
    def after_fill(self):
        cb = self.get("cb_ctl")
        if isinstance(cb, QComboBox):
            self.refresh_ctl_list()
            cb.currentIndexChanged.connect(lambda _i: self.pick_camera())
        lbl = self.picture()
        if lbl is not None:
            lbl.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)   # a picture never resizes the window
            lbl.setMinimumSize(160, 90)
            self.look = lbl.styleSheet()             # of the messages; a picture has no background around it
            lbl.installEventFilter(self)
            self.fit_picture()
        split = self.get("split_preview")
        if isinstance(split, QSplitter):
            split.setStretchFactor(0, 1)             # a wider window makes the picture wider
            split.setStretchFactor(1, 0)
            split.splitterMoved.connect(lambda *_a: self.keep_later.start(300))
            split.installEventFilter(self)
            self.get("grp_ctl").installEventFilter(self)
            self.show_controls(not self.look_of_window().get("controls_hidden"))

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
            if self.cfg.get("layout") in self.core.SPLIT_LAYOUTS and eng.extra_cams():
                eng._restart_preview()  # the preview follows the selected camera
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

    def show_controls(self, on):
        box, btn = self.get("grp_ctl"), self.get("btn_ctl_panel")
        if box is None:
            return
        box.setVisible(bool(on))
        if btn is not None:
            btn.setText("Hide camera controls" if on else "Show camera controls")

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
            lbl.setText(text)
            lbl.setAlignment(Qt.AlignCenter)
            lbl.setStyleSheet(self.look)
            self.fit_picture()

    def fit_picture(self, size=None):
        """The picture area is as wide as the panel and exactly as high as the picture needs. `size` is that of the
        picture shown; without one, what the preview will have."""
        lbl, eng = self.picture(), self.engine()
        if size is None and eng is not None and hasattr(eng, "_box_size") and eng.main_cam() is not None:
            size = eng._preview_dims()
        if size:
            self.shape = size
        w, h = self.shape
        high = max(lbl.minimumHeight(), -(-lbl.width() * h // w))
        if lbl.maximumHeight() != high:
            lbl.setMaximumHeight(high)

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
            lbl.setText(text)
            lbl.setStyleSheet(f"color: {colours.get(level, '')};" if colours.get(level) else "")
            lbl.setVisible(bool(text))

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Show and not self.placed and obj is self.get("split_preview"):
            self.place_bar()
        if ev.type() in (QEvent.Resize, QEvent.LayoutRequest) and obj is self.get("grp_ctl"):
            high = obj.heightForWidth(obj.width())   # a QSplitter does not ask how high the wrapped texts are
            if high > 0 and obj.minimumHeight() != high:
                obj.setMinimumHeight(high)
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

    def run(self, method, what):
        eng = self.engine()
        if eng is None:
            self.not_yet(what)
        else:
            getattr(eng, method)()

    def on_preview(self):
        self.run("toggle_preview", "The live preview")

    def on_detach(self):
        self.run("toggle_detach", "Detaching the preview")

    def on_detach_more(self):
        """The little arrow beside Detach: the preview, then each camera when there are several."""
        eng = self.engine()
        btn = self.get("btn_detach_more")
        if eng is None or btn is None:
            return
        menu = QMenu(btn)
        for key, text in eng.detach_menu_items():
            act = menu.addAction(text)
            act.setEnabled(not eng.window_locked(key))
            act.triggered.connect(lambda _c=False, k=key: eng.toggle_detach() if k == "preview"
                                  else eng.toggle_cam_window(k))
        self.menu = menu                                  # (the tests look at it)
        if not getattr(self, "menu_silent", False):
            menu.exec(btn.mapToGlobal(btn.rect().bottomLeft()))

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
                self.set_value(key, 0.0)                  # snap to the centre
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
        elif key == "preview_all":
            eng._restart_preview()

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
        eng = self.engine()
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
        self.enable("btn_detach", eng is None or not eng.window_locked("preview"))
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

    def enable(self, name, on):
        wd = self.get(name)
        if wd is not None:
            wd.setEnabled(bool(on))
