#!/usr/bin/env python3
"""ffrec, Qt proof of concept: the Output tab, built at run time from ui/output_tab.ui.

The window is made by reading the .ui file that Qt Designer saves, so the layout can be changed in
Designer without touching this code. A few naming rules connect the file to ffrec:

  cfg_<setting>   a QLineEdit, QCheckBox, QSpinBox or QComboBox named after a setting of ffrec
                  (the keys of DEFAULTS in ffrec.py) is filled from the current preset and writes
                  back to it. A new widget named cfg_<setting> needs no code.
  btn_<name>      a QPushButton/QToolButton calls on_<name>() of OutputPage when it is clicked.
  chk_<name>      a QCheckBox that is not a setting calls on_<name>(checked) when it is toggled.
  lbl_<name>      labels that this code fills in: lbl_preview, lbl_one_note, lbl_serve, lbl_whip,
                  lbl_vcam. Any of them (or any other widget) can be deleted in Designer.

The logic is the real ffrec.py (file names, output plan, muxer checks, presets): this file only
draws and connects. When the .ui file is saved in Designer the window rebuilds itself and keeps the
values you have typed.
"""
import argparse
import importlib.util
import os
import sys
import time
from pathlib import Path

from PySide6.QtCore import QFile, QFileSystemWatcher, QObject, QTimer, Qt
from PySide6.QtUiTools import QUiLoader
from PySide6.QtWidgets import (QAbstractButton, QApplication, QCheckBox, QComboBox, QFileDialog,
                               QHBoxLayout, QLabel, QLineEdit, QMainWindow, QPushButton, QSpinBox,
                               QTabWidget, QVBoxLayout, QWidget)

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DEFAULT_UI = HERE / "ui" / "output_tab.ui"


def load_core(path=None):
    """ffrec.py loaded as a module (it only draws a window when run as a program)."""
    path = Path(path or ROOT / "ffrec.py")
    spec = importlib.util.spec_from_file_location("ffrec_core", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["ffrec_core"] = mod
    spec.loader.exec_module(mod)
    return mod


def use_presets_file(core, path):
    """Read and write another presets file instead of ~/.config/ffrec/presets.json."""
    core.PRESETS_FILE = str(path)
    core.OLD_PROFILES_FILE = str(path) + ".none"
    core.CONFIG_FILE = str(path) + ".none"


# ---------------------------------------------------------------- widget <-> value
def widget_get(w):
    if isinstance(w, QCheckBox):
        return w.isChecked()
    if isinstance(w, QSpinBox):
        return w.value()
    if isinstance(w, QLineEdit):
        return w.text()
    if isinstance(w, QComboBox):
        return w.currentText()
    raise TypeError(type(w).__name__)


def widget_set(w, value):
    w.blockSignals(True)
    try:
        if isinstance(w, QCheckBox):
            w.setChecked(bool(value))
        elif isinstance(w, QSpinBox):
            try:
                w.setValue(int(value))
            except (TypeError, ValueError):
                pass
        elif isinstance(w, QLineEdit):
            w.setText(str(value))
        elif isinstance(w, QComboBox):
            if w.isEditable():
                w.setCurrentText(str(value))
            else:
                i = w.findText(str(value))
                if i >= 0:
                    w.setCurrentIndex(i)
    finally:
        w.blockSignals(False)


def widget_signal(w):
    if isinstance(w, QCheckBox):
        return w.toggled
    if isinstance(w, QSpinBox):
        return w.valueChanged
    if isinstance(w, QLineEdit):
        return w.textChanged
    if isinstance(w, QComboBox):
        return w.currentTextChanged
    raise TypeError(type(w).__name__)


BINDABLE = (QCheckBox, QSpinBox, QLineEdit, QComboBox)


class OutputPage(QObject):
    """One .ui file, loaded, filled from `cfg` (a dict of ffrec settings) and kept in step with it."""

    def __init__(self, core, cfg, preset, ui_path=DEFAULT_UI, parent=None):
        super().__init__(parent)
        self.core, self.cfg, self.preset = core, cfg, preset
        self.ui_path = Path(ui_path)
        self.problems = []           # things wrong in the .ui file, shown to whoever edits it
        self.vcam_map = {}
        self.widget = self._load()
        self.w = {o.objectName(): o for o in self.widget.findChildren(QWidget) if o.objectName()}
        self.bound = {}              # setting -> widget
        self._bind()
        self._fill_choices()
        self.rescan_vcams()
        self.refresh()

    # ---- loading
    def _load(self):
        f = QFile(str(self.ui_path))
        if not f.open(QFile.ReadOnly):
            raise RuntimeError(f"cannot open {self.ui_path}")
        loader = QUiLoader()
        w = loader.load(f)
        f.close()
        if w is None:
            raise RuntimeError(loader.errorString() or "the .ui file could not be read")
        return w

    def _bind(self):
        for name, wd in sorted(self.w.items()):
            if name.startswith("cfg_"):
                key = name[4:]
                if key not in self.core.DEFAULTS:
                    self.problems.append(f"{name}: ffrec has no setting called '{key}'")
                elif not isinstance(wd, BINDABLE):
                    self.problems.append(f"{name}: a {type(wd).__name__} cannot hold a setting "
                                         "(use a line edit, check box, spin box or combo box)")
                else:
                    self.bound[key] = wd
            elif name.startswith(("btn_", "chk_")):
                handler = getattr(self, "on_" + name[4:], None)
                if handler is None:
                    self.problems.append(f"{name}: nothing happens when it is used "
                                         f"(on_{name[4:]} does not exist)")
                elif isinstance(wd, QAbstractButton):
                    (wd.toggled if name.startswith("chk_") else wd.clicked).connect(handler)

    def _fill_choices(self):
        """Lists that come from ffrec, not from the .ui file; then values and change signals."""
        sres = self.bound.get("stream_res")
        if isinstance(sres, QComboBox) and sres.count() == 0:
            sres.addItems(list(self.core.STREAM_RES))
        for key, wd in self.bound.items():
            widget_set(wd, self.cfg.get(key, self.core.DEFAULTS[key]))
            widget_signal(wd).connect(lambda *_a, k=key: self._changed(k))
        key = self.get("cfg_stream_key")
        if key is not None:
            key.setEchoMode(QLineEdit.Password)

    def get(self, name):
        return self.w.get(name)

    def say(self, name, text):
        lab = self.get(name)
        if isinstance(lab, QLabel):
            lab.setText(text)
            lab.setVisible(bool(text))     # an empty note takes no room

    # ---- values
    def _changed(self, key):
        self.cfg[key] = widget_get(self.bound[key])
        self.refresh()

    def collect(self):
        """The settings as the widgets hold them now."""
        for key, wd in self.bound.items():
            self.cfg[key] = widget_get(wd)
        return self.cfg

    def values(self):
        """The settings the way ffrec's own _values() makes them (what really gets encoded)."""
        core = self.core
        v = dict(core.DEFAULTS)
        v.update(self.cfg)
        v["vcam_dev"] = self.vcam_map.get(str(v["vcam_dev"]).strip(), str(v["vcam_dev"]).strip())
        v["container"], v["codec"], v["acodec"], _notes = core.container_fix(v)
        v["raw"] = v.get("capture") in core.CAPTURE_MODES and v["capture"] != core.CAPTURE_MODES[0]
        if v["raw"]:   # nothing is encoded while recording: no live outputs either
            v["container"] = "mkv"
            v["stream_on"] = v["hls_on"] = v["dash_on"] = v["whip_on"] = False
        return v

    def file_name(self):
        core, c = self.core, self.cfg
        tokens = {"preset": core.clean_part(self.preset)}
        for n in range(1, 5):
            tokens[f"cam{n}"] = core.clean_part(c["device"]) if n == 1 else ""
            tokens[f"mic{n}"] = core.clean_part(c["asource"]) if (n == 1 and c["audio"]) else ""
        return core.render_name(str(c["template"]), str(c["res"]), c["fps"], extra=tokens)

    # ---- what the labels and the enabled state show
    def plan(self, v):
        class Plan:   # ffrec's _out_plan() only needs these two helpers of the window class
            _stream_target = staticmethod(self.core.App._stream_target)
            _stream_mux = staticmethod(self.core.App._stream_mux)
            _out_plan = self.core.App._out_plan
        return Plan()._out_plan(v, False, False, make=False)

    def refresh(self):
        core = self.core
        v = self.values()
        self.say("lbl_preview", f"→ {self.file_name()}.{v['container']}")
        op = self.plan(v)
        want_one = bool(v["one_encode"])
        self.say("lbl_one_note", ("Not used: " + op["why"])
                 if (want_one and op["why"] and not op["share"]) else "")
        has_whip, has_dash, has_vcam = (core.have_muxer(m) for m in ("whip", "dash", "v4l2"))
        self.say("lbl_whip", "" if has_whip else
                 "This ffmpeg has no WHIP output (needs ffmpeg 7.1 or newer), so WebRTC is not "
                 "available here.")
        for name, ok in (("cfg_whip_url", has_whip), ("cfg_whip_token", has_whip),
                         ("cfg_dash_dir", has_dash), ("cfg_vcam_on", has_vcam)):
            if self.get(name) is not None:
                self.get(name).setEnabled(ok)
        urls = []
        if v["serve_on"]:
            if v["hls_on"]:
                urls.append(f"http://localhost:{v['serve_port']}/hls/index.m3u8")
            if v["dash_on"]:
                urls.append(f"http://localhost:{v['serve_port']}/dash/manifest.mpd")
        self.say("lbl_serve", "Open: " + "   ".join(urls) if urls else "")

    # ---- virtual webcams
    def rescan_vcams(self):
        found = self.core.list_loopbacks()
        self.vcam_map = {lbl: node for lbl, node in found}
        cb = self.get("cfg_vcam_dev")
        if isinstance(cb, QComboBox):
            cur = cb.currentText()
            cb.blockSignals(True)
            cb.clear()
            cb.addItems(list(self.vcam_map))
            cb.setCurrentText(cur)
            cb.blockSignals(False)
            if found and cur not in self.vcam_map and cur not in [n for _l, n in found]:
                cb.setCurrentText(found[0][0])
                self.cfg["vcam_dev"] = found[0][0]
        self.say("lbl_vcam",
                 "The composed picture is sent to this device; pick it as the camera in Zoom, "
                 "Meet, a browser, …" if found else
                 "No virtual camera device found. Create one with: sudo modprobe v4l2loopback "
                 "exclusive_caps=1 card_label=ffrec (package v4l2loopback-dkms), then press Rescan.")

    # ---- buttons (btn_<name> -> on_<name>)
    def _pick(self, widget_name):
        wd = self.get(widget_name)
        if wd is None:
            return
        start = wd.text() or self.cfg.get("folder", "")
        d = QFileDialog.getExistingDirectory(self.widget, "Choose a folder", start)
        if d:
            wd.setText(d)

    def on_browse(self):
        self._pick("cfg_folder")

    def on_pick_hls(self):
        self._pick("cfg_hls_dir")

    def on_pick_dash(self):
        self._pick("cfg_dash_dir")

    def on_rescan(self):
        self.rescan_vcams()
        self.refresh()

    def on_showkey(self, checked):
        key = self.get("cfg_stream_key")
        if key is not None:
            key.setEchoMode(QLineEdit.Normal if checked else QLineEdit.Password)

    # ---- saving
    def save(self):
        """Write the settings of this tab into the current preset of ffrec's presets file. Other
        settings of the preset (and other presets) are left as they are."""
        core = self.core
        store = core.load_store()
        preset = self.preset if self.preset in store["presets"] else store["current"]
        store["presets"][preset].update({k: v for k, v in self.collect().items() if k in self.bound})
        core.save_store(store)
        return preset


class Window(QMainWindow):
    def __init__(self, core, ui_path=DEFAULT_UI, preset=None, watch=True):
        super().__init__()
        self.core, self.ui_path = core, Path(ui_path)
        store = core.load_store()
        self.preset = preset if preset in store["presets"] else store["current"]
        self.cfg = dict(core.DEFAULTS)
        self.cfg.update(store["presets"][self.preset])
        if not self.cfg.get("folder"):
            self.cfg["folder"] = core.default_videos_dir()
        self.setWindowTitle(f"ffrec {core.APP_VERSION} — Qt proof of concept — preset: {self.preset}")
        self.page = None
        self.reloads = 0

        central = QWidget()
        col = QVBoxLayout(central)
        self.tabs = QTabWidget()
        col.addWidget(self.tabs, 1)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        bar = QHBoxLayout()
        bar.addWidget(self.status, 1)
        self.btn_save = QPushButton("Save to preset")
        self.btn_save.clicked.connect(self.save)
        self.btn_revert = QPushButton("Revert")
        self.btn_revert.clicked.connect(self.revert)
        self.btn_reload = QPushButton("Reload .ui")
        self.btn_reload.clicked.connect(self.reload_ui)
        for b in (self.btn_reload, self.btn_revert, self.btn_save):
            bar.addWidget(b)
        col.addLayout(bar)
        self.setCentralWidget(central)

        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._file_changed_settled)
        self.watcher = QFileSystemWatcher(self)
        if watch:
            self.watcher.addPath(str(self.ui_path))
            self.watcher.fileChanged.connect(lambda _p: self.timer.start(300))
        self.reload_ui()

    def reload_ui(self):
        cfg = self.page.collect() if self.page else self.cfg
        try:
            page = OutputPage(self.core, cfg, self.preset, self.ui_path)
        except Exception as e:     # a half-saved or broken .ui: keep what is on screen
            self.set_status(f"Could not load {self.ui_path.name}: {e}", error=True)
            return
        self.tabs.blockSignals(True)
        if self.page:
            self.tabs.removeTab(0)
            self.page.widget.deleteLater()
            self.page.deleteLater()
        self.tabs.insertTab(0, page.widget, "Output")
        self.tabs.setCurrentIndex(0)
        self.tabs.blockSignals(False)
        self.page = page
        self.reloads += 1
        msg = f"Loaded {self.ui_path.name} at {time.strftime('%H:%M:%S')}: " \
              f"{len(page.bound)} settings connected."
        if page.problems:
            msg += "  Problems: " + "; ".join(page.problems)
        self.set_status(msg, error=bool(page.problems))

    def _file_changed_settled(self):
        if not self.ui_path.exists():      # Designer replaces the file: wait for the new one
            self.timer.start(300)
            return
        if str(self.ui_path) not in self.watcher.files():
            self.watcher.addPath(str(self.ui_path))
        self.reload_ui()

    def set_status(self, text, error=False):
        self.status.setStyleSheet("color: #b45309;" if error else "color: gray;")
        self.status.setText(text)

    def save(self):
        name = self.page.save()
        self.set_status(f"Saved the Output settings to preset '{name}'.")

    def revert(self):
        store = self.core.load_store()
        self.cfg = dict(self.core.DEFAULTS)
        self.cfg.update(store["presets"].get(self.preset, {}))
        if not self.cfg.get("folder"):
            self.cfg["folder"] = self.core.default_videos_dir()
        for key, wd in self.page.bound.items():
            widget_set(wd, self.cfg.get(key, self.core.DEFAULTS[key]))
        self.page.cfg = self.cfg
        self.page.refresh()
        self.set_status("Back to the saved values of the preset.")


def main(argv=None):
    ap = argparse.ArgumentParser(description="ffrec Qt proof of concept: the Output tab")
    ap.add_argument("--ui", default=str(DEFAULT_UI), help="the .ui file to load (default: ui/output_tab.ui)")
    ap.add_argument("--presets", help="use this presets file instead of ~/.config/ffrec/presets.json")
    ap.add_argument("--preset", help="preset to show (default: the current one)")
    ap.add_argument("--no-watch", action="store_true", help="do not reload when the .ui file changes")
    ap.add_argument("--screenshot", metavar="PNG", help="save a picture of the window and quit")
    args = ap.parse_args(argv)
    if args.screenshot:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    core = load_core()
    if args.presets:
        use_presets_file(core, args.presets)
    app = QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    win = Window(core, args.ui, args.preset, watch=not args.no_watch)
    win.show()
    if args.screenshot:
        win.resize(760, 900)       # only for the picture; normal runs leave the size to Qt
        app.processEvents()
        win.grab().save(args.screenshot)
        return 0
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
