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
  lst_presets     the list of presets (Presets tab; a QListWidget the code cannot work without).

Tabs: ui/output_tab.ui (Output) and ui/presets_tab.ui (Presets).

The logic is the real ffrec.py (file names, output plan, muxer checks, presets): this file only
draws and connects. When the .ui file is saved in Designer the window rebuilds itself and keeps the
values you have typed.
"""
import argparse
import importlib.util
import json
import os
import sys
import time
from pathlib import Path

from PySide6.QtCore import QFile, QFileSystemWatcher, QObject, QTimer, Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtUiTools import QUiLoader
from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QApplication, QCheckBox, QComboBox,
                               QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMainWindow, QMenu, QMessageBox, QPushButton,
                               QSpinBox, QTabWidget, QVBoxLayout, QWidget)

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DEFAULT_UI_DIR = HERE / "ui"
DEFAULT_UI = DEFAULT_UI_DIR / "output_tab.ui"
PRESETS_UI = DEFAULT_UI_DIR / "presets_tab.ui"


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


class UiPage(QObject):
    """A .ui file, loaded. The part every tab shares: reading the file, finding widgets by their
    object name, connecting btn_<name> / chk_<name> to on_<name>(), and saying things in labels."""

    def __init__(self, core, ui_path, parent=None):
        super().__init__(parent)
        self.core = core
        self.ui_path = Path(ui_path)
        self.problems = []           # things wrong in the .ui file, shown to whoever edits it
        self.widget = self._load()
        self.w = {o.objectName(): o for o in self.widget.findChildren(QWidget) if o.objectName()}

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

    def get(self, name):
        return self.w.get(name)

    def need(self, name, cls):
        """A widget the code cannot work without; a problem is reported when it is missing."""
        wd = self.get(name)
        if not isinstance(wd, cls):
            self.problems.append(f"{name}: a {cls.__name__} with this name is needed")
            return None
        return wd

    def say(self, name, text):
        lab = self.get(name)
        if isinstance(lab, QLabel):
            lab.setText(text)
            lab.setVisible(bool(text))     # an empty note takes no room

    def bind_actions(self):
        for name, wd in sorted(self.w.items()):
            if name.startswith(("btn_", "chk_")):
                handler = getattr(self, "on_" + name[4:], None)
                if handler is None:
                    self.problems.append(f"{name}: nothing happens when it is used "
                                         f"(on_{name[4:]} does not exist)")
                elif isinstance(wd, QAbstractButton):
                    sig = wd.toggled if name.startswith("chk_") else wd.clicked
                    if name.startswith("chk_"):
                        sig.connect(handler)
                    else:
                        sig.connect(lambda _checked=False, h=handler: h())


class OutputPage(UiPage):
    """The Output tab: filled from `cfg` (a dict of ffrec settings) and kept in step with it."""

    def __init__(self, core, cfg, preset, ui_path=DEFAULT_UI, parent=None):
        super().__init__(core, ui_path, parent)
        self.cfg, self.preset = cfg, preset
        self.vcam_map = {}
        self.bound = {}              # setting -> widget
        self._bind()
        self._fill_choices()
        self.rescan_vcams()
        self.refresh()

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
        self.bind_actions()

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





# ---------------------------------------------------------------- the Presets tab
class PresetsPage(UiPage):
    """The Presets tab: the list of presets with New, Load, Rename, Clone and Delete. The rules are
    those of the Tk window (names are unique without regard to case, at most PRESET_NAME_MAX
    characters, the last preset and the one in use cannot be deleted). `host` is the window: it
    knows the preset in use and is asked to save what is on screen and to switch presets."""

    def __init__(self, core, host, ui_path=PRESETS_UI, parent=None):
        super().__init__(core, ui_path, parent)
        self.host = host
        self._pending = None         # (old, new) name typed in the list, applied when the editor closes
        self._editing = None
        self.lst = self.need("lst_presets", QListWidget)
        self.bind_actions()
        if self.lst is not None:
            lst = self.lst
            lst.setEditTriggers(QAbstractItemView.NoEditTriggers)   # renaming is started by us
            lst.setSelectionMode(QAbstractItemView.SingleSelection)
            lst.setContextMenuPolicy(Qt.CustomContextMenu)
            lst.customContextMenuRequested.connect(self._menu)
            lst.itemSelectionChanged.connect(self._buttons)
            lst.itemDoubleClicked.connect(lambda _i: self.on_load())
            lst.itemChanged.connect(self._typed)
            lst.itemDelegate().closeEditor.connect(lambda *_a: QTimer.singleShot(0, self._finish_edit))
            for keys, fn in ((("Return", "Enter"), self.on_load), (("F2",), self.on_rename),
                             (("Delete",), self.on_delete)):
                for k in keys:
                    sc = QShortcut(QKeySequence(k), lst)
                    sc.setContext(Qt.WidgetShortcut)
                    sc.activated.connect(fn)
        self.refresh()

    # ---- messages (replaced in the tests)
    def notify(self, title, text):
        QMessageBox.warning(self.widget, title, text)

    def confirm(self, title, text):
        return QMessageBox.question(self.widget, title, text, QMessageBox.Yes | QMessageBox.No,
                                    QMessageBox.No) == QMessageBox.Yes

    # ---- the list
    def selected(self):
        it = self.lst.currentItem() if self.lst is not None else None
        return it.data(Qt.UserRole) if it else None

    def refresh(self, select=None):
        if self.lst is None:
            return
        store = self.core.load_store()
        self.lst.blockSignals(True)
        self.lst.clear()
        for name in self.core.sorted_presets(store):
            cur = name == self.host.preset
            it = QListWidgetItem(f"{name}   (in use)" if cur else name)
            it.setData(Qt.UserRole, name)
            if cur:
                f = it.font()
                f.setBold(True)
                it.setFont(f)
            self.lst.addItem(it)
        pick = select if select in store["presets"] else self.host.preset
        for i in range(self.lst.count()):
            if self.lst.item(i).data(Qt.UserRole) == pick:
                self.lst.setCurrentRow(i)
        self.lst.blockSignals(False)
        self._buttons()

    def _buttons(self):
        if self.lst is None:
            return
        name, n = self.selected(), len(self.core.load_store()["presets"])
        for btn, on in (("btn_load", bool(name) and name != self.host.preset),
                        ("btn_rename", bool(name)), ("btn_clone", bool(name)),
                        ("btn_delete", bool(name) and n > 1 and name != self.host.preset)):
            if self.get(btn) is not None:
                self.get(btn).setEnabled(on)

    def build_menu(self):
        menu = QMenu(self.widget)
        name = self.selected()
        n = len(self.core.load_store()["presets"])
        for text, fn, on in (("Load", self.on_load, bool(name) and name != self.host.preset),
                             ("Rename", self.on_rename, bool(name)), ("Clone", self.on_clone, bool(name)),
                             ("Delete", self.on_delete, bool(name) and n > 1 and name != self.host.preset)):
            act = menu.addAction(text)
            act.setEnabled(on)
            act.triggered.connect(lambda _c=False, f=fn: f())
        return menu

    def _menu(self, pos):
        it = self.lst.itemAt(pos)
        if it is not None:
            self.lst.setCurrentItem(it)
        self.build_menu().exec(self.lst.viewport().mapToGlobal(pos))

    # ---- create / clone / delete
    def on_new(self):
        store = self.core.load_store()
        name = self.core.unique_preset_name(store, "New preset")
        store["presets"][name] = {}              # empty: every setting at its default
        self.core.save_store(store)
        self.refresh(select=name)
        self._rename(name)                       # let the user type the real name right away

    def on_clone(self):
        src = self.selected()
        if not src:
            return
        if src == self.host.preset:
            self.host.save_current()             # the clone gets what is on screen now
        store = self.core.load_store()
        name = self.core.unique_preset_name(store, f"Clone of {src}")
        store["presets"][name] = json.loads(json.dumps(store["presets"][src]))
        self.core.save_store(store)
        self.refresh(select=name)

    def on_delete(self):
        name = self.selected()
        if not name:
            return
        store = self.core.load_store()
        if len(store["presets"]) < 2:
            self.notify("Delete preset", "The last preset cannot be deleted.")
            return
        if name == self.host.preset:
            self.notify("Delete preset", "This preset is in use. Load another preset first, then "
                                         "delete it.")
            return
        if not self.confirm("Delete preset", f'Delete the preset "{name}" and all its settings?\n\n'
                                             "This cannot be undone."):
            return
        store = self.core.load_store()
        store["presets"].pop(name, None)
        self.core.save_store(store)
        self.refresh()

    # ---- rename, in the list itself
    def on_rename(self):
        name = self.selected()
        if name:
            self._rename(name)

    def _rename(self, name):
        for i in range(self.lst.count()):
            it = self.lst.item(i)
            if it.data(Qt.UserRole) == name:
                self.lst.blockSignals(True)
                it.setText(name)                 # without the "(in use)" note
                it.setFlags(it.flags() | Qt.ItemIsEditable)
                self.lst.blockSignals(False)
                self.lst.setCurrentItem(it)
                self._editing, self._pending = name, None
                self.lst.editItem(it)
                return

    def _typed(self, item):
        if self._editing is not None:
            self._pending = (self._editing, item.text().strip())

    def _finish_edit(self):
        pending, self._pending, self._editing = self._pending, None, None
        if pending is None:
            self.refresh(select=self.selected())       # Esc: back to the plain list
            return
        old, new = pending
        store = self.core.load_store()
        if new == old:
            self.refresh(select=old)
            return
        mx = self.core.PRESET_NAME_MAX
        clash = any(n.casefold() == new.casefold() and n != old for n in store["presets"])
        if not new or len(new) > mx or clash:
            self.notify("Rename preset",
                        "The name cannot be empty." if not new else
                        f"That name is too long ({mx} characters at most)." if len(new) > mx else
                        f'A preset named "{new}" already exists.')
            self.refresh(select=old)
            self._rename(old)
            return
        if old == self.host.preset:
            self.host.save_current()             # what is on screen goes under the new name
            store = self.core.load_store()
        store["presets"][new] = store["presets"].pop(old)
        if store["current"] == old:
            store["current"] = new
        self.core.save_store(store)
        if old == self.host.preset:
            self.host.preset_renamed(new)
        self.refresh(select=new)

    # ---- load: the other tabs switch to the chosen preset (the Tk program restarts instead)
    def on_load(self):
        name = self.selected()
        if name and name != self.host.preset:
            self.host.load_preset(name)


class Window(QMainWindow):
    TABS = (("output", "Output", "output_tab.ui"), ("presets", "Presets", "presets_tab.ui"))

    def __init__(self, core, ui_dir=DEFAULT_UI_DIR, preset=None, watch=True):
        super().__init__()
        self.core, self.ui_dir = core, Path(ui_dir)
        store = core.load_store()
        self.preset = preset if preset in store["presets"] else store["current"]
        self.cfg = self._cfg_of(store, self.preset)
        self.pages = {}
        self.reloads = 0
        self._dirty = set()
        self._show_title()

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
        self.btn_reload.clicked.connect(lambda: self.reload_ui())
        for b in (self.btn_reload, self.btn_revert, self.btn_save):
            bar.addWidget(b)
        col.addLayout(bar)
        self.setCentralWidget(central)

        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._file_changed_settled)
        self.watcher = QFileSystemWatcher(self)
        if watch:
            for _k, _t, fn in self.TABS:
                self.watcher.addPath(str(self.ui_dir / fn))
            self.watcher.fileChanged.connect(self._file_changed)
        self.reload_ui()

    # ---- the preset in use
    def _cfg_of(self, store, preset):
        cfg = dict(self.core.DEFAULTS)
        cfg.update(store["presets"][preset])
        if not cfg.get("folder"):
            cfg["folder"] = self.core.default_videos_dir()
        return cfg

    def _show_title(self):
        self.setWindowTitle(f"ffrec {self.core.APP_VERSION} — Qt proof of concept — preset: {self.preset}")

    @property
    def page(self):
        """The Output tab."""
        return self.pages.get("output")

    def save_current(self):
        if self.page:
            self.page.save()

    def preset_renamed(self, new):
        self.preset = new
        self._show_title()
        if self.page:
            self.page.preset = new
            self.page.refresh()

    def load_preset(self, name):
        self.save_current()                      # the preset being left keeps its latest settings
        store = self.core.load_store()
        if name not in store["presets"]:
            self.pages["presets"].refresh()
            return
        store["current"] = name
        self.core.save_store(store)
        self.preset = name
        self._show_title()
        self.reload_ui("output", cfg=self._cfg_of(store, name))
        self.pages["presets"].refresh()
        self.set_status(f"Loaded preset '{name}'.")

    # ---- (re)building the tabs from their .ui files
    def _build(self, key, path, cfg):
        if key == "output":
            return OutputPage(self.core, cfg, self.preset, path)
        return PresetsPage(self.core, self, path)

    def reload_ui(self, only=None, cfg=None):
        keys = [only] if only else [k for k, _t, _f in self.TABS]
        cur = self.tabs.currentIndex()
        errors = []
        for key, title, fn in self.TABS:
            if key not in keys:
                continue
            old = self.pages.get(key)
            use = cfg if cfg is not None else (old.collect() if (old and key == "output") else self.cfg)
            try:
                page = self._build(key, self.ui_dir / fn, use)
            except Exception as e:     # a half-saved or broken .ui: keep what is on screen
                errors.append(f"Could not load {fn}: {e}")
                continue
            idx = [k for k, _t, _f in self.TABS].index(key)
            self.tabs.blockSignals(True)
            if old:
                self.tabs.removeTab(idx)
                old.widget.deleteLater()
                old.deleteLater()
            self.tabs.insertTab(idx, page.widget, title)
            self.tabs.blockSignals(False)
            self.pages[key] = page
            self.reloads += 1
        self.tabs.setCurrentIndex(max(cur, 0))
        if errors:
            self.set_status("  ".join(errors), error=True)
            return
        probs = [f"{k}: " + "; ".join(p.problems) for k, p in self.pages.items() if p.problems]
        msg = f"Loaded {', '.join(f for k, _t, f in self.TABS if k in keys)} at {time.strftime('%H:%M:%S')}."
        if self.page and "output" in keys:
            msg += f" {len(self.page.bound)} settings connected."
        if probs:
            msg += "  Problems: " + " | ".join(probs)
        self.set_status(msg, error=bool(probs))

    def _file_changed(self, path):
        self._dirty.add(str(path))
        self.timer.start(300)

    def _file_changed_settled(self):
        files = {str(self.ui_dir / fn): k for k, _t, fn in self.TABS}
        for path in sorted(self._dirty):
            if not os.path.exists(path):        # an editor replaces the file: wait for the new one
                self.timer.start(300)
                return
        dirty, self._dirty = self._dirty, set()
        for path in dirty:
            if path not in self.watcher.files():
                self.watcher.addPath(path)
            if path in files:
                self.reload_ui(files[path])

    def set_status(self, text, error=False):
        self.status.setStyleSheet("color: #b45309;" if error else "color: gray;")
        self.status.setText(text)

    def save(self):
        name = self.page.save()
        self.set_status(f"Saved the Output settings to preset '{name}'.")

    def revert(self):
        self.cfg = self._cfg_of(self.core.load_store(), self.preset) \
            if self.preset in self.core.load_store()["presets"] else self.cfg
        for key, wd in self.page.bound.items():
            widget_set(wd, self.cfg.get(key, self.core.DEFAULTS[key]))
        self.page.cfg = self.cfg
        self.page.refresh()
        self.set_status("Back to the saved values of the preset.")


def main(argv=None):
    ap = argparse.ArgumentParser(description="ffrec Qt proof of concept: the Output and Presets tabs")
    ap.add_argument("--ui-dir", default=str(DEFAULT_UI_DIR),
                    help="folder with output_tab.ui and presets_tab.ui (default: qt/ui)")
    ap.add_argument("--presets", help="use this presets file instead of ~/.config/ffrec/presets.json")
    ap.add_argument("--preset", help="preset to show (default: the current one)")
    ap.add_argument("--no-watch", action="store_true", help="do not reload when a .ui file changes")
    ap.add_argument("--screenshot", metavar="PNG",
                    help="save a picture of the window and quit (with --tab 1 the Presets tab)")
    ap.add_argument("--tab", type=int, default=0, help="tab to show first (0 Output, 1 Presets)")
    args = ap.parse_args(argv)
    if args.screenshot:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    core = load_core()
    if args.presets:
        use_presets_file(core, args.presets)
    app = QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    win = Window(core, args.ui_dir, args.preset, watch=not args.no_watch)
    win.tabs.setCurrentIndex(max(0, min(args.tab, win.tabs.count() - 1)))
    win.show()
    if args.screenshot:
        win.resize(760, 700)       # only for the picture; normal runs leave the size to Qt
        app.processEvents()
        win.grab().save(args.screenshot)
        return 0
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
