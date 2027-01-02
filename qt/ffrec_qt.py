#!/usr/bin/env python3
"""The window of ffrec: the tabs and the Start/Stop bar, built at run time from the .ui files in ui/.

The window is made by reading the .ui file that Qt Designer saves, so the layout can be changed in
Designer without touching this code. A few naming rules connect the file to ffrec:

  cfg_<setting>   a QLineEdit, QCheckBox, QSpinBox or QComboBox named after a setting of ffrec
                  (the keys of DEFAULTS in ffrec.py) is filled from the current preset and writes
                  back to it. A new widget named cfg_<setting> needs no code.
  btn_<name>      a QPushButton/QToolButton calls on_<name>() of OutputPage when it is clicked.
  chk_<name>      a QCheckBox that is not a setting calls on_<name>(checked) when it is toggled.
  lbl_<name>      labels that this code fills in: lbl_preview, lbl_one_note, lbl_serve, lbl_whip,
                  lbl_vcam. Any of them (or any other widget) can be deleted in Designer.
  lst_presets     the table of presets (Presets tab; a QTreeWidget the code cannot work without).
  lst_sources     the network cameras, video files and audio files (Other Sources tab; a QTreeWidget, see sources.py).

  cfg_mic<N>_on|src|gain|delay|hear   (N = 2..4) fields of the extra microphones (kept by ffrec in "xmics").
  val_<setting>   label that shows a slider's value (as a percentage).
  txt_log         the log (a QPlainTextEdit; Log tab, required).

Tabs: ui/preview_tab.ui, video_tab.ui, audio_tab.ui, sources_tab.ui, effects_tab.ui, output_tab.ui, log_tab.ui and
presets_tab.ui; the bar at the bottom: ui/controls_bar.ui; the dialogs: ui/image_dialog.ui and ui/area_dialog.ui.
Recording, preview, tests and tools are in ../ffrec.py and run through host.py.

The logic is the real ffrec.py (file names, output plan, muxer checks, presets): this file only
draws and connects. When the .ui file is saved in Designer the window rebuilds itself and keeps the
values you have typed.
"""
import argparse
import json
import threading
import traceback
import sys

from qtbase import *            # noqa: F401,F403  (the helpers and Qt classes, also used by the tests)
from qtbase import SettingsPage, UiPage, guard_wheel
from pages_video import PreviewPage, VideoPage
from pages_fx import EffectsPage, EffectStackWidget
from host import Host, normalise
from navbar import MARGIN, MenuButton, NavBar
from sources import SourcesPage
from PySide6.QtCore import QLibraryInfo, QRectF, QTranslator, Signal
from PySide6.QtGui import QPainter, QPainterPath, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QTreeWidgetItem
import desktop
import style
import volume


class OutputPage(SettingsPage):
    """The Output tab."""

    def __init__(self, core, cfg, preset, ui_path=DEFAULT_UI, parent=None, host=None):
        self.host = host
        self.vcam_map = {}
        super().__init__(core, cfg, preset, ui_path, parent)
        self.remember_folds()

    def choices(self):
        sres = self.bound.get("stream_res")
        if isinstance(sres, QComboBox) and sres.count() == 0:
            sres.addItems(list(self.core.STREAM_RES))

    def after_fill(self):
        key = self.get("cfg_stream_key")
        if key is not None:
            key.setEchoMode(QLineEdit.Password)
        self.rescan_vcams()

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
        ids, cams, mics = self.camera_ids(), self.extras("cam"), self.extras("mic")
        tokens = {"preset": core.clean_part(self.preset)}
        for n in range(1, 5):
            cam = c["device"] if n == 1 else cams[n - 2]["dev"]
            mic = (c["asource"] if c["audio"] else "") if n == 1 else mics[n - 2]["src"] if mics[n - 2]["on"] else ""
            tokens[f"cam{n}"] = core.clean_part(core.plain_camera(cam) if n - 1 in ids else "")
            tokens[f"mic{n}"] = core.clean_part(mic)
        template, res, fps = str(c["template"]), str(c["res"]), c["fps"]
        if not ids:
            template = core.audio_only_template(template)
        elif ids[0]:
            res, fps = cams[ids[0] - 1]["res"], cams[ids[0] - 1]["fps"]
        if core.ORIGINAL in (res, fps):
            res, fps = core.source_pick(core.named_source(c["device"] if not (ids and ids[0]) else cams[ids[0] - 1]["dev"]), res, fps, ask=False)
        return core.render_name(template, res, fps, extra=tokens)

    # ---- what the labels and the enabled state show
    def plan(self, v):
        class Plan:   # ffrec's _out_plan() only needs these two helpers of the window class
            _stream_target = staticmethod(self.core.Recorder._stream_target)
            _stream_mux = staticmethod(self.core.Recorder._stream_mux)
            _out_plan = self.core.Recorder._out_plan
        return Plan()._out_plan(v, False, False, make=False)

    def refresh(self):
        super().refresh()
        core = self.core
        v = self.values()
        ext = v["container"] if self.camera_ids() else core.AUDIO_FILES.get(self.cfg.get("acodec"), "m4a")
        self.say("lbl_preview", f"→ {self.file_name()}.{ext}")
        op = self.plan(v)
        want_one = bool(v["one_encode"])
        self.say("lbl_one_note", ("Not used: " + op["why"])
                 if (want_one and op["why"] and not op["share"]) else "")
        has_whip, has_dash, has_vcam = (core.have_muxer(m) for m in ("whip", "dash", "v4l2"))
        self.say("lbl_whip", "" if has_whip else
                 "This ffmpeg has no WHIP output (needs ffmpeg 8.0 or newer), so WebRTC is not "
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
        d = QFileDialog.getExistingDirectory(self.widget, tr("Choose a folder"), start)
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


# ---------------------------------------------------------------- the Audio tab
class AudioPage(SettingsPage):
    """The Audio tab: a group for each of the microphones 1 to 4, one for the background audio, one for the system sound, and one for the sound
    codec, delay and sync."""
    MIC_COMBOS = ("asource", "mic2_src", "mic3_src", "mic4_src")

    def __init__(self, core, cfg, preset, ui_path=AUDIO_UI, host=None, parent=None):
        self.host = host
        self.mic_map, self.mic_labels = {}, []
        self._silence = None                     # the search for silence: {"path", "res"}
        self._silence_said = ""
        super().__init__(core, cfg, preset, ui_path, parent)

    def choices(self):
        for key, items in (("acodec", self.core.AUDIO_CODECS), ("abitrate", self.core.AUDIO_BITRATES)):
            cb = self.bound.get(key)
            if isinstance(cb, QComboBox) and cb.count() == 0:
                cb.addItems(list(items))
        self.load_mics()
        self.fill_background()

    def fill_background(self):
        """The list of what can be the background audio."""
        cb = self.bound.get("bg_src")
        if isinstance(cb, QComboBox):
            names = self.bg_choices()
            cb.blockSignals(True)
            if [cb.itemText(i) for i in range(cb.count())] != names:
                cb.clear()
                cb.addItems(names)
            cb.setCurrentIndex(cb.findText(str(self.cfg.get("bg_src") or "")))
            cb.blockSignals(False)
            cb.setToolTip(tr(cb.currentText()))

    def on_manage_src(self):
        if self.host is not None:
            self.host.show_tab("sources")

    def after_fill(self):
        self.refresh_mics()                       # saved device names and paths become labels
        self._filters = []
        for key in self.MIC_COMBOS:               # the list is read again when it is opened
            cb = self.bound.get(key)
            if isinstance(cb, QComboBox):
                f = OpenFilter(self.refresh_mics, cb)
                cb.installEventFilter(f)
                self._filters.append(f)
        self.remember_folds()
        self.line_up()

    def line_up(self):
        """The sliders of all groups begin and end at the same place, whatever their volume is."""
        first = [self.get(n) for n in ("label_mon_gain", "cfg_audio", "cfg_mic2_on", "cfg_mic3_on", "cfg_mic4_on", "cfg_bg_on", "label_bg_start", *(f"label_vol_{n}" for n in range(1, 6)))]
        shown = [self.get(f"val_{n}_gain") for n in ("mon", "mic", "mic2", "mic3", "mic4", "bg")]
        for group, width in ((first, max((w.sizeHint().width() for w in first if w), default=0)),
                             (shown, max((w.fontMetrics().horizontalAdvance("200%") for w in shown if w), default=0) + 2)):
            for w in group:
                if w:
                    w.setMinimumWidth(width)

    # ---- microphones
    def load_mics(self):
        self.mic_map = dict(self.core.sorted_devices(self.core.list_microphones()))
        self.mic_labels = list(self.mic_map)
        for key in self.MIC_COMBOS:
            cb = self.bound.get(key)
            if isinstance(cb, QComboBox):
                cb.blockSignals(True)
                cb.clear()
                cb.addItems(self.mic_labels)
                cb.blockSignals(False)

    def refresh_mics(self, log=False):
        """Read the microphone list again and keep every choice (a label, or an older device name)."""
        self.load_mics()
        for key in self.MIC_COMBOS:
            cb = self.bound.get(key)
            if isinstance(cb, QComboBox):
                new = self.core.match_label(self.get_setting(key), self.mic_map, self.core.DEFAULT_MIC)
                widget_set(cb, new)
                self.put_setting(key, new)
        if log and self.host is not None:
            names = [m for m in self.mic_labels if m != self.core.DEFAULT_MIC]
            self.host.log("Microphones: " + (", ".join(names) if names else
                                              "none found besides the default"))

    def on_rescan(self):
        self.refresh_mics(log=True)

    def bg_file(self):
        """The file of the background audio, if a part of it can be chosen: the sound of the background video belongs to its picture."""
        if not self.cfg.get("bg_on") or self.cfg.get("bg_src") == self.core.BG_CLIP:
            return None
        return self.core.bg_sound(self.cfg.get("bg_src"), self.cfg.get("layout"), self.cfg.get("bg_image"))[0]

    def on_bg_silence(self):
        """Look for silence at the two ends of the file, and play what is between them."""
        path = self.bg_file()
        if not path or self._silence is not None:
            return
        job = self._silence = {"path": path}
        self._silence_said = "Looking for silence…"
        self.refresh()

        def work():
            try:
                job["res"] = self.core.sound_ends(path)
            except Exception as e:               # (the button has to come back)
                job["res"] = {"error": str(e)}

        def poll():
            if "res" not in job:
                return
            timer.stop()
            timer.deleteLater()
            self._silence, self._silence_said, res = None, "", job["res"]
            if path == self.bg_file() and not self.bg_locked():       # (another one may have been chosen, or a recording started)
                if "error" in res:
                    self._silence_said = res["error"]
                else:
                    self.set_value("bg_start", res["start"])
                    self.set_value("bg_early", res["early"])
                    self._silence_said = (f"Silence skipped: {res['start'] * 1000:.0f} ms at the beginning and {res['early'] * 1000:.0f} ms at the end."
                                          if res["start"] or res["early"] else "There is no silence at the beginning or at the end of this file.")
            self.refresh()
        threading.Thread(target=work, daemon=True).start()
        timer = QTimer(self)
        timer.timeout.connect(poll)
        timer.start(100)

    def bg_locked(self):
        return self.host is not None and self.host.busy

    def on_changed(self, key):
        if key in ("bg_on", "bg_src", "bg_start", "bg_early"):
            self._silence_said = ""
        if key == "bg_src":                      # the times were those of the other file
            self.set_value("bg_start", 0.0)
            self.set_value("bg_early", 0.0)
        if key == "bg_on" and self.cfg.get("bg_on") and not self.cfg.get("bg_src"):      # like a microphone: the first one of the list
            names = [n for n in self.bg_choices() if n != self.core.BG_CLIP] or self.bg_choices()
            self.put_setting("bg_src", names[0] if names else "")
        if key == "audio_sys" and self.host is not None and self.host.video is not None:
            self.host.video.settle()             # it decides whether the system sound is recorded

    # ---- what is usable when
    def reload_from_cfg(self):
        self._silence_said = ""
        super().reload_from_cfg()
        self.refresh_mics()

    def refresh(self):
        super().refresh()
        mic, sound, picture = bool(self.cfg.get("audio")), self.any_sound(), bool(self.camera_ids())
        for name, on in (("cfg_asource", mic), ("cfg_abitrate", sound), ("cfg_sound_tracks", sound), ("cfg_audio_sys", not picture),
                         ("cfg_mic_gain", mic), ("val_mic_gain", mic), ("cfg_mic_delay", mic), ("cfg_mic_hear", mic),
                         ("cfg_audio_delay", sound and picture), ("cfg_auto_sync", picture and (sound or len(self.camera_ids()) > 1))):
            self.enable(name, on)
        for n, row in zip((2, 3, 4), self._xmics()):
            for f in ("src", "gain", "delay", "hear"):
                self.enable(f"cfg_mic{n}_{f}", row["on"])
            self.enable(f"val_mic{n}_gain", row["on"])
            self.tell_fold(f"grp_mic{n}", row["on"], row["src"], self.cameras_of_mic(n - 1))
        self.tell_fold("grp_mic1", mic, self.cfg.get("asource"), self.cameras_of_mic(0))
        self.tell_fold("grp_bg_audio", self.cfg.get("bg_on"), self.mic_name("bg"))
        head = self.folds.get("grp_sys")         # (it has no "Use": a camera asks for it in its Sound list, or the box for only sound)
        if head is not None:
            head.holds = head.says = "" if self.cfg.get("monitor") else tr("not used")
            head.tell()
        self.fill_background()
        for name in ("cfg_bg_src", "cfg_bg_hear", "cfg_bg_gain", "val_bg_gain", "cfg_bg_delay"):
            self.enable(name, self.cfg.get("bg_on"))
        part = self.bg_file()
        for name in ("cfg_bg_start", "cfg_bg_early", "cfg_bg_blend"):
            self.enable(name, part)
        self.enable("btn_bg_silence", part and self._silence is None and not self.bg_locked())
        self.say("lbl_bg_found", self._silence_said if part else "")
        note = self.bg_note() or (self.core.part_of(part, self.cfg.get("bg_start") or 0, self.cfg.get("bg_early") or 0)[2] if part else "")
        if not self.bg_choices():
            note = "Add an audio file or a video file to the Other Sources first."
        self.say("lbl_bg_note", note)


# ---------------------------------------------------------------- the Log tab
class LogPage(UiPage):
    """The Log tab: the messages of the program, with Clear. The window keeps the lines, so they
    survive a reload of the .ui file."""

    def __init__(self, core, host, ui_path=LOG_UI, parent=None):
        super().__init__(core, ui_path, parent)
        self.host = host
        self.txt = self.need("txt_log", QPlainTextEdit)
        self.bind_actions()
        if self.txt is not None:
            self.txt.setReadOnly(True)
            self.fill()
            QApplication.styleHints().colorSchemeChanged.connect(self.fill)      # (after style.apply)

    def fill(self, *_a):
        """All the lines again, in the colors of the light or dark look."""
        self.txt.clear()
        cur = QTextCursor(self.txt.document())
        cur.beginEditBlock()
        for line in self.host.log_lines:
            self._write(cur, line)
        cur.endEditBlock()
        self.scroll_to_end()

    def _write(self, cur, line):
        kind, look = getattr(line, "kind", ""), QTextCharFormat()
        if kind:
            look.setForeground(QColor(style.colours()["log_" + kind]))
        cur.movePosition(QTextCursor.End)
        if not self.txt.document().isEmpty():
            cur.insertBlock()
        cur.insertText(line, look)

    def scroll_to_end(self):
        if self.txt is not None:
            bar = self.txt.verticalScrollBar()
            bar.setValue(bar.maximum())

    def append(self, line):
        if self.txt is not None:
            self._write(QTextCursor(self.txt.document()), line)
            self.scroll_to_end()

    def clear(self):
        if self.txt is not None:
            self.txt.clear()

    def on_clear(self):
        self.host.clear_log()


# ---------------------------------------------------------------- the Presets tab
class PresetsPage(UiPage):
    """The Presets tab: the table of presets, and what each one records, with New, Load, Rename, Clone and Delete. Names are
    unique without regard to case and have at most PRESET_NAME_MAX characters; the last preset and
    the one in use cannot be deleted. `host` is the window: it knows the preset in use and is asked
    to save what is on screen and to switch presets."""

    def __init__(self, core, host, ui_path=PRESETS_UI, parent=None):
        super().__init__(core, ui_path, parent)
        self.host = host
        self._pending = None         # (old, new) name typed in the list, applied when the editor closes
        self._editing = None
        self.lst = self.need("lst_presets", QTreeWidget)
        self.bind_actions()
        if self.lst is not None:
            lst = self.lst
            lst.setItemDelegate(NameDelegate(lst))
            lst.setEditTriggers(QAbstractItemView.NoEditTriggers)   # renaming is started by us
            lst.setSelectionMode(QAbstractItemView.SingleSelection)
            lst.setContextMenuPolicy(Qt.CustomContextMenu)
            lst.customContextMenuRequested.connect(self._menu)
            lst.itemSelectionChanged.connect(self._buttons)
            lst.itemDoubleClicked.connect(lambda _i, _c: self.on_load())
            lst.itemChanged.connect(self._typed)
            lst.itemDelegate().closeEditor.connect(lambda *_a: QTimer.singleShot(0, self._finish_edit))
            lst.installEventFilter(self)             # it is shown
            self.look_again = QTimer(self.widget, singleShot=True, interval=0, timeout=self.refresh_shown)
            lst.setTextElideMode(Qt.ElideMiddle)
            self.columns = Columns(lst, host, "preset_columns", {0: 100}, 150)
            for c in range(self.CENTERED, lst.columnCount()):
                lst.headerItem().setTextAlignment(c, Qt.AlignCenter)
            for keys, fn in ((("Return", "Enter"), self.on_load), (("F2",), self.on_rename),
                             (("Delete",), self.on_delete)):
                for k in keys:
                    sc = QShortcut(QKeySequence(k), lst)
                    sc.setContext(Qt.WidgetShortcut)
                    sc.activated.connect(fn)
        self.refresh()

    CENTERED = 3                     # from this column on: numbers and checks

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Show and obj is self.lst:
            self.look_again.start()              # (the preset in use may have been changed on the other tabs)
        return False

    def refresh_shown(self):
        if self._editing is None:
            self.refresh(select=self.selected())

    # ---- messages (replaced in the tests)
    def notify(self, title, text):
        QMessageBox.warning(self.widget, tr(title), tr(text))

    def confirm(self, title, text):
        return QMessageBox.question(self.widget, tr(title), tr(text), QMessageBox.Yes | QMessageBox.No,
                                    QMessageBox.No) == QMessageBox.Yes

    # ---- the table
    def facts(self, name, store):
        """The texts of a row after the name."""
        now = getattr(self.host, "cfg", None) if name == self.host.preset else None      # (the one in use as it is on the tabs, not as it was saved)
        cams = getattr(getattr(self.host, "video", None), "cam_map", None) or {}
        f = self.core.preset_facts(now or store["presets"][name], [n for n, path in cams.items() if str(path).startswith("screen:")])
        yes = lambda on: "✔" if on else ""
        return [tr(f["layout"]) or "–", tr(f["res"]) or "–", str(f["cameras"]), str(f["mics"]), yes(f["screen"]), yes(f["remote"]), yes(f["bg"]), yes(f["sys"])]

    def rows(self):
        return [self.lst.topLevelItem(i) for i in range(self.lst.topLevelItemCount())]

    def selected(self):
        it = self.lst.currentItem() if self.lst is not None else None
        return it.data(0, Qt.UserRole) if it else None

    def refresh(self, select=None):
        if self.lst is None:
            return
        store = self.core.load_store()
        self.lst.blockSignals(True)
        self.lst.clear()
        for name in self.core.sorted_presets(store):
            cur = name == self.host.preset
            it = QTreeWidgetItem([tr("{}   (in use)", name) if cur else name, *self.facts(name, store)][:self.lst.columnCount()])
            it.setData(0, Qt.UserRole, name)
            it.setToolTip(0, name)
            for c in range(self.CENTERED, self.lst.columnCount()):
                it.setTextAlignment(c, Qt.AlignCenter)
            if cur:
                f = it.font(0)
                f.setBold(True)
                it.setFont(0, f)
            self.lst.addTopLevelItem(it)
        pick = select if select in store["presets"] else self.host.preset
        for it in self.rows():
            if it.data(0, Qt.UserRole) == pick:
                self.lst.setCurrentItem(it)
        self.lst.blockSignals(False)
        self.columns.arrange()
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
            act = menu.addAction(tr(text))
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
        name = self.core.unique_preset_name(store, tr("New preset"))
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
        name = self.core.unique_preset_name(store, tr("Clone of {}", src))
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
        for it in self.rows():
            if it.data(0, Qt.UserRole) == name:
                self.lst.blockSignals(True)
                it.setText(0, name)                 # without the "(in use)" note
                it.setFlags(it.flags() | Qt.ItemIsEditable)
                self.lst.blockSignals(False)
                self.lst.setCurrentItem(it)
                self._editing, self._pending = name, None
                self.lst.editItem(it, 0)
                return

    def _typed(self, item, column):
        if self._editing is not None and column == 0:
            self._pending = (self._editing, item.text(0).strip())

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

    # ---- load: the other tabs switch to the chosen preset
    def on_load(self):
        name = self.selected()
        if name and name != self.host.preset:
            self.host.load_preset(name)


class Fill(QWidget):
    """Fills a button from the left, over its color and under the mouse: how much of a time has passed."""

    def __init__(self, button):
        super().__init__(button)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.part = None
        self.hide()
        button.installEventFilter(self)

    def show_part(self, part):
        """part: 0 to 1, or None for nothing."""
        if part != self.part:
            self.part = part
            self.resize(self.parentWidget().size())
            self.setVisible(part is not None)
            self.update()

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Resize:
            self.resize(obj.size())
        return False

    def paintEvent(self, _ev):
        p, shape = QPainter(self), QPainterPath()
        p.setRenderHint(QPainter.Antialiasing)
        shape.addRoundedRect(QRectF(self.rect()), 4, 4)
        p.setClipPath(shape)
        wide = self.width() * max(0.0, min(1.0, self.part or 0))
        light = self.parentWidget().property("flash")            # (the orange stays as light as it is: darker, it looks like the red)
        p.fillRect(QRectF(0, 0, wide, self.height()), QColor(0, 0, 0, 0 if light else 50))
        p.fillRect(QRectF(0, self.height() - 3, wide, 3), QColor(0, 0, 0, 130) if light else QColor(255, 255, 255, 220))


class ControlsPage(SettingsPage):
    """The bar at the bottom: the button that starts and stops a recording, Open video with Open folder in its menu, the time after which a
    recording stops by itself, and the seconds after Stop. The buttons call the recording code (host.py); the status line and the name of the last file are shown here."""
    START, STOP = "● Start recording", "■ Stop recording"
    TIMES = (("30 seconds", 30), ("1 minute", 60), ("2 minutes", 120), ("5 minutes", 300), ("10 minutes", 600), ("30 minutes", 1800), ("1 hour", 3600), ("2 hours", 7200))
    fill = tick = None

    def __init__(self, core, host, ui_path=CONTROLS_UI, parent=None):
        self.host = host
        super().__init__(core, host.cfg, host.preset, ui_path, parent)
        guard_wheel(self.widget)
        btn = self.get("btn_start")
        if btn is not None:
            btn.setProperty("texts", [tr(self.START), tr(self.STOP)])       # (the bar does not move when it changes, see even_out)
            btn.installEventFilter(self)
            self.fill = Fill(btn)
        boxes = [self.get(n) for n in ("cfg_tray_hide", "cfg_rec_sound") if self.get(n) is not None and n not in self.absent]
        if isinstance(btn, QToolButton) and self.get("box_start_opt") is not None and boxes:
            self.get("box_start_opt").hide()
            self.start_menu = volume.BoxMenu(btn, boxes)
            set_arrow(btn, self.start_menu)
            QShortcut(QKeySequence("Alt+Down"), btn, activated=btn.showMenu, context=Qt.WidgetShortcut)
        btn = self.get("btn_rec_times")
        if btn is not None:
            self.times = menu = QMenu(btn)
            for text, seconds in self.TIMES:
                menu.addAction(tr(text)).triggered.connect(lambda _c=False, s=seconds: self.pick_time(s))
            btn.setMenu(menu)
            btn.setAccessibleName(btn.toolTip())
        for name, text, more in (("cfg_rec_limit", "00:00:00", 42), ("label_stop_delay", None, 2)):      # no wider than what is in it
            wd = self.get(name)
            if wd is not None:
                wd.setMaximumWidth(wd.fontMetrics().horizontalAdvance(text or wd.text()) + more)
        self.tick = QTimer(self.widget, interval=500, timeout=self.show_time)
        btn = self.get("btn_open")
        if isinstance(btn, QToolButton):
            self.open_menu = menu = QMenu(btn)
            menu.addAction(tr("Open folder")).triggered.connect(lambda _c=False: self.host.engine.open_folder())
            set_arrow(btn, menu)
            QShortcut(QKeySequence("Alt+Down"), btn, activated=btn.showMenu, context=Qt.WidgetShortcut)

    def eventFilter(self, obj, ev):
        """The second click of a double-click does nothing: it would stop what the first one started."""
        if ev.type() == QEvent.MouseButtonDblClick and obj is self.get("btn_start"):
            return True
        return super().eventFilter(obj, ev)

    def show_recording(self, recording, on):
        btn = self.get("btn_start")
        if btn is None:
            return
        btn.setEnabled(on)
        if bool(btn.property("recording")) != recording:
            btn.setText(tr(self.STOP if recording else self.START))
            btn.setProperty("recording", recording)
            btn.style().unpolish(btn)
            btn.style().polish(btn)

        self.show_time()

    def refresh(self):
        super().refresh()
        self.show_time()

    def pick_time(self, seconds):
        """A time of the list: it is used at once."""
        self.set_value("rec_limit", seconds)
        self.set_value("rec_limit_on", True)

    def on_rec_times(self):
        pass                                         # its menu opens

    def show_time(self):
        """The Stop button fills up while the chosen time passes, and flashes in orange before its end."""
        eng, btn = getattr(self.host, "engine", None), self.get("btn_start")
        if eng is None or btn is None or self.tick is None:
            return
        left, runs = eng.time_left(), eng.proc is not None
        self.enable("cfg_rec_limit_on", not runs or left is not None and not eng.stopping)       # (during a recording it can only be switched off)
        self.enable("cfg_rec_limit", not runs and bool(self.cfg.get("rec_limit_on")))
        self.enable("btn_rec_times", not runs)
        if (left is not None) != self.tick.isActive():
            self.tick.start() if left is not None else self.tick.stop()
        if self.fill is not None:
            self.fill.show_part(None if left is None else 1 - left / eng.rec_limit)
        flash = eng.ends_soon() and not btn.property("flash")
        if bool(btn.property("flash")) != flash:
            btn.setProperty("flash", flash)
            eng.tray_flash(flash)
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def on_start(self):
        eng = self.host.engine
        if eng.proc is None:
            eng.start()
        else:
            eng.stop()

    def on_open(self):
        self.host.engine.open_video()


class Window(QMainWindow):
    closed = Signal()                            # the person closed the window: the program ends
    TABS = (("preview", "Preview", "preview_tab.ui"), ("video", "Video", "video_tab.ui"),
            ("audio", "Audio", "audio_tab.ui"), ("sources", "Other Sources", "sources_tab.ui"), ("effects", "Effects", "effects_tab.ui"),
            ("output", "Output", "output_tab.ui"), ("presets", "Presets", "presets_tab.ui"),
            ("log", "Log", "log_tab.ui"))        # the last one is at the bottom of the bar on the left
    SETTINGS_TABS = ("preview", "video", "audio", "sources", "effects", "output")   # the tabs that show settings, or follow them
    CONTROLS = "controls_bar.ui"
    REPOSITORY = "https://github.com/RogerReghin/ffrec"

    def __init__(self, core, ui_dir=DEFAULT_UI_DIR, preset=None, watch=True, dev=False):
        super().__init__()
        self.core, self.ui_dir = core, Path(ui_dir)
        store = core.load_store()
        try:
            core.list_old_backgrounds(store["presets"])
        except OSError:                          # (they are used with their path then)
            pass
        self._share_folds(store)
        self.preset = preset if preset in store["presets"] else store["current"]
        self.cfg = self._cfg_of(store, self.preset)
        self.pages = {}
        self.busy = False
        self.engine = Host(core, self)
        self.controls = None
        self.log_lines = []
        self.reloads = 0
        self._dirty = set()

        style.apply(QApplication.instance())
        central = QWidget()
        col = QVBoxLayout(central)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        top = QFrame()                           # the preset in use, always visible at the top
        top.setObjectName("preset_bar")
        row = QHBoxLayout(top)
        row.setContentsMargins(MARGIN, 4, 14, 4)
        self.nav = NavBar([(k, tr(t)) for k, t, _f in self.TABS], core.APP_VERSION, self.REPOSITORY)
        self.nav.version.clicked.connect(self.open_repository)
        self.btn_menu = MenuButton(self.nav)     # above the icons of the bar on the left
        self.btn_menu.clicked.connect(lambda: self.set_icons_only(not self.nav.icons_only))
        row.addWidget(self.btn_menu)
        row.addSpacing(6)
        self.lbl_preset = QLabel("")
        self.lbl_preset.setObjectName("lbl_preset")
        self.lbl_preset.setTextFormat(Qt.PlainText)
        row.addWidget(self.lbl_preset, 1)
        col.addWidget(top)
        self.tabs = QTabWidget()                 # holds the tabs; the bar on the left selects them
        self.tabs.setObjectName("main_tabs")
        self.tabs.tabBar().hide()
        self.nav.chosen.connect(self.show_tab)
        self.tabs.currentChanged.connect(lambda _i: self._show_selected())
        body = QHBoxLayout()                     # the bar on the left goes down to the bottom of the window
        body.setSpacing(0)
        body.addWidget(self.nav)
        right = QVBoxLayout()
        right.setSpacing(0)
        page_area = QVBoxLayout()
        page_area.setContentsMargins(10, 6, 10, 0)
        page_area.addWidget(self.tabs)
        right.addLayout(page_area, 1)
        body.addLayout(right, 1)
        col.addLayout(body, 1)
        self.set_icons_only(self._look().get("icons_only"), save=False)
        self.dev_bar = QWidget()                 # only with --dev: what happened to the .ui files
        row = QHBoxLayout(self.dev_bar)
        row.setContentsMargins(14, 6, 14, 0)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        row.addWidget(self.status, 1)
        self.btn_reload = QPushButton("Reload .ui")
        self.btn_reload.clicked.connect(lambda: self.reload_ui())
        row.addWidget(self.btn_reload)
        self.dev_bar.setVisible(dev)
        right.addWidget(self.dev_bar)
        self.controls_slot = QVBoxLayout()
        right.addLayout(self.controls_slot)
        self.setCentralWidget(central)
        even_out(central)
        self._show_title()
        self.nav.setFocus()                      # so that no button is marked when the window opens

        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._file_changed_settled)
        self.watcher = QFileSystemWatcher(self)
        if watch:
            for fn in [f for _k, _t, f in self.TABS] + [EFFECT_STACK, self.CONTROLS]:
                self.watcher.addPath(str(self.ui_dir / fn))
            self.watcher.fileChanged.connect(self._file_changed)
        self.reload_ui()
        self.log(core.ffmpeg_in_use())
        self.engine.start_loops()

    # ---- the preset in use
    def _cfg_of(self, store, preset):
        cfg = dict(self.core.DEFAULTS)
        cfg.update(store["presets"][preset])
        cfg.update(self.core.new_look(store["presets"][preset]))
        cfg.update(self.core.old_layout(store["presets"][preset]))
        cfg.update(self.core.old_background(store["presets"][preset]))
        if not cfg.get("folder"):
            cfg["folder"] = self.core.default_videos_dir()
        return normalise(self.core, cfg)

    def _show_title(self):
        self.setWindowTitle("ffrec")
        self.lbl_preset.setText(tr("Current preset: {}", self.core.shorten(self.preset, 90)))

    @property
    def page(self):
        """The Output tab."""
        return self.pages.get("output")

    @property
    def audio(self):
        return self.pages.get("audio")

    @property
    def video(self):
        return self.pages.get("video")

    @property
    def sources(self):
        return self.pages.get("sources")

    @property
    def preview(self):
        return self.pages.get("preview")

    @property
    def effects(self):
        return self.pages.get("effects")

    def settings_pages(self):
        """The tabs that show settings, and the bar at the bottom."""
        return [self.pages[k] for k in self.SETTINGS_TABS if k in self.pages] + ([self.controls] if self.controls else [])

    def show_tab(self, which):
        keys = [k for k, _t, _f in self.TABS]
        key = which if isinstance(which, str) else keys[max(0, min(int(which), len(keys) - 1))]
        if key in self.pages:                    # (not there when its .ui file could not be loaded)
            self.tabs.setCurrentWidget(self.pages[key].widget)
        self._show_selected()

    # ---- the bar on the left
    def _show_selected(self):
        for key, page in self.pages.items():
            if page.widget is self.tabs.currentWidget():
                self.nav.select(key)

    def open_repository(self):
        """The version number was clicked: show the project in the browser of the desktop. (Not with Qt's
        openUrl: the browser must not get the libraries of the AppImage.)"""
        try:
            self.core.open_path(self.REPOSITORY)
        except OSError as e:
            self.log(self.core.LogLine(f"Could not open {self.REPOSITORY}: {e}", "error"))

    def _look_file(self):
        """The look of the window is kept next to the presets (presets.window.json), not in them: it is not a
        setting of a recording."""
        return Path(self.core.PRESETS_FILE).with_suffix(".window.json")

    def _look(self):
        try:
            look = json.loads(self._look_file().read_text(encoding="utf-8"))
            return look if isinstance(look, dict) else {}
        except (OSError, ValueError):
            return {}

    def _share_folds(self, store):
        """The closed groups were kept for the whole window at first (versions between v1.66.0 and v1.67.0): every preset gets them."""
        look = self._look()
        closed = look.pop("folded", None)
        if not isinstance(closed, list):
            return
        for preset in store["presets"].values():
            preset.setdefault("folded", list(closed))
        try:
            self.core.save_store(store)
            self._look_file().write_text(json.dumps(look), encoding="utf-8")
        except OSError:                          # (the next start tries it again)
            pass

    def set_icons_only(self, on, save=True):
        self.nav.set_icons_only(bool(on))
        self.btn_menu.tell()
        if save:
            self.keep_look(icons_only=bool(on))

    def keep_look(self, **new):
        try:
            self._look_file().parent.mkdir(parents=True, exist_ok=True)
            self._look_file().write_text(json.dumps({**self._look(), **new}), encoding="utf-8")
        except OSError as e:
            self.log(self.core.LogLine(f"Could not save the look of the window: {e}", "error"))

    # ---- the log
    def secrets(self):
        out = []
        for name in ("stream_key", "whip_token"):
            key = str(self.cfg.get(name, "")).strip()
            if len(key) >= 3:
                out.append(key)
        return out

    def log(self, text):
        kind = self.core.log_line(text).kind
        for key in self.secrets():
            text = text.replace(key, "****")       # never write a stream key or token in the log
        line = self.core.LogLine(text.rstrip(), kind)
        self.log_lines.append(line)
        del self.log_lines[:-5000]
        if self.pages.get("log"):
            self.pages["log"].append(line)

    def internal_error(self, kind, value, trace):
        """An error nobody caught: it goes to the log, where the person can copy it from."""
        text = "".join(traceback.format_exception(kind, value, trace))
        sys.stderr.write(text)
        if not issubclass(kind, KeyboardInterrupt):
            self.log(self.core.LogLine("Internal error (please report):\n" + text, "error"))

    def clear_log(self):
        self.log_lines.clear()
        if self.pages.get("log"):
            self.pages["log"].clear()

    # ---- the preset in use
    def collect_all(self):
        for pg in self.settings_pages():
            pg.collect()
        return self.cfg

    def refresh_all(self):
        """Something the recording code changed: every tab shows it, and what cannot be used while
        something runs is switched off."""
        e = self.engine
        busy = bool(e.proc or e.test_proc or e._hide_then)
        if busy != self.busy:
            self.set_busy(busy)
        for pg in self.settings_pages():
            pg.refresh()
        self.apply_busy()

    # what cannot be changed while ffmpeg runs
    LOCKED = {"video": None,                     # the whole tab
              "audio": ("mic_gain", "mic_delay", "audio", "monitor", "mon_gain", "mon_delay", "audio_delay", "auto_sync", "sound_tracks",
                        "asource", "abitrate", "acodec", "mic2", "mic3", "mic4", "bg"),
              "output": ("stream", "hls", "dash", "whip", "vcam", "serve", "one_encode", "two_pass")}

    def set_busy(self, on):
        self.busy = bool(on)
        if not on:
            for key in self.LOCKED:
                pg = self.pages.get(key)
                for wd in (pg.bound.values() if pg else ()):
                    wd.setEnabled(True)
            for pg in self.settings_pages():
                pg.refresh()
        self.apply_busy()

    def apply_busy(self):
        if not self.busy:
            return
        for key, prefixes in self.LOCKED.items():
            pg = self.pages.get(key)
            if pg is None:
                continue
            for name, wd in pg.bound.items():
                if (prefixes is None or name.startswith(prefixes)) and not name.endswith("_hear"):      # (what is heard is not recorded)
                    wd.setEnabled(False)
            if key == "audio":
                pg.enable("btn_bg_silence", False)

    def closeEvent(self, ev):
        if self.engine.shutdown():
            self.save_current(quiet=True)
            ev.accept()
            self.closed.emit()
        else:
            ev.ignore()

    def save_current(self, quiet=True):
        """Every setting goes into the current preset, in one write. Most of them are what the tabs show; the others
        (the picture-in-picture places, the permission to share the screen...) are only in cfg."""
        changes = {k: self.cfg[k] for k in self.core.DEFAULTS if k in self.cfg}
        for pg in self.settings_pages():
            changes.update(pg.changes())
        store = self.core.load_store()
        preset = self.preset if self.preset in store["presets"] else store["current"]
        store["presets"][preset].update(changes)
        self.core.save_store(store)
        return preset

    def preset_renamed(self, new):
        self.preset = new
        self._show_title()
        for pg in self.settings_pages():
            pg.preset = new
            pg.refresh()

    def load_preset(self, name):
        e = self.engine
        if e._hide_then or (e.proc and e.proc.poll() is None) or (e.test_proc and e.test_proc.poll() is None):
            e.messagebox.showinfo("Load preset", "Stop the recording or test first, then load the preset.")
            return
        previewing = bool(e.preview_proc)
        e._stop_preview()
        self.save_current()                      # the preset being left keeps its latest settings
        store = self.core.load_store()
        if name not in store["presets"]:
            self.pages["presets"].refresh()
            return
        store["current"] = name
        self.core.save_store(store)
        self.preset = name
        self._show_title()
        self.cfg.clear()
        self.cfg.update(self._cfg_of(store, name))
        self.controls.preset = name
        self.controls.reload_from_cfg()
        self.reload_ui(list(self.SETTINGS_TABS), collect=False)   # the new preset's values, not the old tabs'
        self.pages["presets"].refresh()
        self.set_status(f"Loaded preset '{name}'.")
        self.log(f"Preset '{name}' loaded.")
        if previewing:
            e._start_preview()                   # the preview goes on, with the new preset

    # ---- (re)building the tabs from their .ui files
    def _build(self, key, path):
        if key == "audio":
            return AudioPage(self.core, self.cfg, self.preset, path, host=self)
        if key == "video":
            return VideoPage(self.core, self.cfg, self.preset, path, host=self)
        if key == "sources":
            return SourcesPage(self.core, self.cfg, self.preset, path, host=self)
        if key == "preview":
            return PreviewPage(self.core, self.cfg, self.preset, path, host=self)
        if key == "effects":
            return EffectsPage(self.core, self.cfg, self.preset, path, host=self)
        if key == "output":
            return OutputPage(self.core, self.cfg, self.preset, path, host=self)
        if key == "log":
            return LogPage(self.core, self, path)
        return PresetsPage(self.core, self, path)

    def reload_ui(self, only=None, collect=True):
        keys = [k for k, _t, _f in self.TABS] if only is None else ([only] if isinstance(only, str) else list(only))
        keys = [k for k in keys if k != "controls"]
        cur = self.tabs.currentIndex()
        if collect:
            self.collect_all()                   # what was typed is kept when a tab is rebuilt
        errors = []
        for key, title, fn in self.TABS:
            if key not in keys:
                continue
            old = self.pages.get(key)
            try:
                page = self._build(key, self.ui_dir / fn)
            except Exception as e:     # a half-saved or broken .ui: keep what is on screen
                errors.append(f"Could not load {fn}: {e}")
                continue
            even_out(page.widget)
            if key in self.SETTINGS_TABS:
                make_scrollable(page)
                if key == "effects":             # the settings of each effect are of another height
                    for area in page.widget.findChildren(TabScroll):
                        area.keep_room()
            idx = [k for k, _t, _f in self.TABS].index(key)
            self.tabs.blockSignals(True)
            if old:
                self.tabs.removeTab(self.tabs.indexOf(old.widget))
                old.widget.deleteLater()
                old.deleteLater()
            self.tabs.insertTab(idx, page.widget, tr(title))
            self.tabs.blockSignals(False)
            self.pages[key] = page
            if key in self.SETTINGS_TABS:
                page.changed.connect(lambda p=page: self.cross_refresh(p))
            self.reloads += 1
        self.tabs.setCurrentIndex(max(cur, 0))
        self._show_selected()
        if any(k in self.SETTINGS_TABS for k in keys):
            self.engine._caps_cache.clear()
            self.engine._modes_cache.clear()
            self.engine._zoom_pref = self.cfg.get("zoom_mode", self.core.DEFAULTS["zoom_mode"])
            self.engine._after_widgets()
        if only is None or only == "controls" or (not isinstance(only, str) and "controls" in only):
            try:
                bar = ControlsPage(self.core, self, self.ui_dir / self.CONTROLS)
            except Exception as e:
                errors.append(f"Could not load {self.CONTROLS}: {e}")
            else:
                if self.controls:
                    self.controls_slot.removeWidget(self.controls.widget)
                    self.controls.widget.deleteLater()
                    self.controls.deleteLater()
                self.controls_slot.addWidget(bar.widget)
                even_out(bar.widget)
                self.controls = bar
                self.engine.show_record_button()
                bar.changed.connect(lambda: self.cross_refresh(bar))
                self.reloads += 1
        if errors:
            self.set_status("  ".join(errors), error=True)
            return
        probs = [f"{k}: " + "; ".join(p.problems) for k, p in self.pages.items() if p.problems]
        done = ", ".join(f for k, _t, f in self.TABS if k in keys)
        msg = f"Loaded {done} at {time.strftime('%H:%M:%S')}."
        n = sum(len(p.bound) for p in self.settings_pages())
        if any(k in keys for k in self.SETTINGS_TABS):
            msg += f" {n} settings connected."
        if probs:
            msg += "  Problems: " + " | ".join(probs)
        self.set_status(msg, error=bool(probs))

    def cross_refresh(self, sender):
        """A value changed on one tab: the others show what depends on it (the sound lists of the
        Video tab, the cameras of the Preview and Effects tabs, the file name of the Output tab)."""
        for pg in self.settings_pages():
            if pg is not sender:
                pg.refresh()
        self.engine.settings_changed()

    def _file_changed(self, path):
        self._dirty.add(str(path))
        self.timer.start(300)

    def _file_changed_settled(self):
        files = {str(self.ui_dir / fn): k for k, _t, fn in self.TABS}
        files[str(self.ui_dir / EFFECT_STACK)] = "effects"
        files[str(self.ui_dir / self.CONTROLS)] = "controls"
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
        if error and self.dev_bar.isHidden():
            self.log(self.core.LogLine(text, "error"))      # the line is not on screen: say it in the log


def main(argv=None):
    ap = argparse.ArgumentParser(description="ffrec: record cameras, the screen and sound")
    ap.add_argument("--ui-dir", default=str(DEFAULT_UI_DIR),
                    help="folder with the .ui files (default: qt/ui)")
    ap.add_argument("--presets", help="use this presets file instead of your own")
    ap.add_argument("--preset", help="preset to show (default: the current one)")
    ap.add_argument("--no-watch", action="store_true", help="do not reload when a .ui file changes")
    ap.add_argument("--dev", action="store_true", help="show the line about the .ui files, with Reload")
    ap.add_argument("--screenshot", metavar="PNG",
                    help="save a picture of the window and quit (of the tab chosen with --tab)")
    ap.add_argument("--lang", choices=languages.available(), help="language of the window (default: the one of the system, or else en_US)")
    ap.add_argument("--tab", default="preview", help="tab to show first: preview, video, audio, sources, effects, output, presets or log")
    args = ap.parse_args(argv)
    if args.screenshot:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    core = load_core()
    languages.use(args.lang or core.system_language())
    if core.HW_TESTED:
        core.test_encoders()                     # (they are ready when the Video tab asks)
    if args.presets:
        use_presets_file(core, args.presets)
    else:
        core.first_run()
    app = QApplication(["ffrec"])                # (the name X11 desktops see)
    # The window is hidden while a screen is recorded. Closing a preview window or a message then must not end
    # the program and leave ffmpeg running: only closing the main window ends it.
    app.setQuitOnLastWindowClosed(False)
    folder = QLibraryInfo.path(QLibraryInfo.TranslationsPath)
    for name in languages.qt_files(languages.current, folder)[:1] if languages.current != languages.ENGLISH else ():
        words = QTranslator(app)                 # the windows and buttons of Qt itself
        if words.load(name, folder):
            app.installTranslator(words)
    desktop.set_icon(app)
    if core.MENU_ENTRY and app.platformName() != "offscreen":
        desktop.write_menu_entry()
    win = Window(core, args.ui_dir, args.preset, watch=not args.no_watch, dev=args.dev)
    sys.excepthook = win.internal_error
    win.closed.connect(app.quit)
    win.show_tab(int(args.tab) if args.tab.isdigit() else args.tab)
    win.show()
    desktop.show_icon(app, win)
    if args.screenshot:
        win.resize(760, 700)       # only for the picture; normal runs leave the size to Qt
        app.processEvents()
        win.grab().save(args.screenshot)
        return 0
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
