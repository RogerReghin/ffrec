"""The Effects tab: picture effects (per camera or for the whole video) and sound effects (per microphone or for the final mix), each as a
list of effects that can be added, ordered, switched on and off and adjusted. The list itself is built
in code (its content comes from ffrec's catalogue of effects); the rest of the tab is in
ui/effects_tab.ui."""
import json
import os
import shutil
import threading

import qtbase as qb
from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QMenu, QPushButton, QSlider,
                               QVBoxLayout, QWidget)
from qtbase import EFFECTS_UI, ComboBox, SettingsPage, dress_group, even_out, file_kinds, guard_wheel, regional, tr, widget_set


class EffectStackWidget(QWidget):
    """The list of effects of one chain. `load()` returns the stack (a list of dicts), `save(stack)`
    stores it; `changed` is sent after every change."""
    changed = Signal()

    def __init__(self, core, catalog, presets, load, save, parent=None, learn=None):
        super().__init__(parent)
        self.learn, self.learned = learn, None   # learn(number of the effect): records a silence for it; (effect, what to say)
        self.core, self.catalog, self.presets = core, catalog, presets
        self._load, self._save = load, save
        self.stack = []
        self._filling = False
        self.setObjectName("effect_stack")
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        self.lst = QListWidget()
        self.lst.setObjectName("lst_effects")
        self.lst.setMinimumHeight(140)
        top.addWidget(self.lst, 1)
        side = QVBoxLayout()
        self.btn_add = QPushButton(tr("Add"))
        self.btn_add.setObjectName("btn_fx_add")
        self.menu_add = QMenu(self.btn_add)
        groups = {}
        for fid, spec in catalog.items():
            groups.setdefault(spec["group"], []).append(fid)
        for g, ids in groups.items():
            sub = self.menu_add.addMenu(tr(g))
            for fid in ids:
                act = sub.addAction(tr(catalog[fid]["label"]))
                act.triggered.connect(lambda _c=False, f=fid: self.add(f))
        self.btn_add.setMenu(self.menu_add)
        self.btn_pre = QPushButton(tr("Presets"))
        self.btn_pre.setObjectName("btn_fx_presets")
        self.menu_pre = QMenu(self.btn_pre)
        for name in presets:
            self.menu_pre.addAction(tr(name)).triggered.connect(lambda _c=False, n=name: self.preset(n))
        self.btn_pre.setMenu(self.menu_pre)
        side.addWidget(self.btn_add)
        side.addWidget(self.btn_pre)
        self.btns = []
        for key, text, fn in (("remove", "Remove", self.remove), ("up", "▲ Up", lambda: self.move_item(-1)),
                              ("down", "▼ Down", lambda: self.move_item(1)), ("reset", "Reset values", self.reset_sel),
                              ("clear", "Clear all", self.clear)):
            b = QPushButton(tr(text))
            b.setObjectName("btn_fx_" + key)
            b.clicked.connect(lambda _c=False, f=fn: f())
            side.addWidget(b)
            self.btns.append(b)
        side.addStretch(1)
        top.addLayout(side)
        col.addLayout(top)
        self.grp = QGroupBox(tr("Settings of the selected effect"))
        self.grp.setObjectName("grp_fx_params")
        self.form = QFormLayout(self.grp)
        self.head = dress_group(self.grp)
        col.addWidget(self.grp)
        self.lbl_note = QLabel("")
        self.lbl_note.setObjectName("lbl_fx_note")
        self.lbl_note.setStyleSheet("color: #b45309;")
        self.lbl_note.setWordWrap(True)
        col.addWidget(self.lbl_note)
        self.lst.itemChanged.connect(self._ticked)
        self.lst.currentRowChanged.connect(lambda _r: self.select())
        self.reload()

    # ---- the data
    def reload(self):
        self.stack = self.core.fx_clean(self.catalog, self._load())
        self.fill()

    def _changed(self):
        self._save(self.stack)
        self.changed.emit()

    def fill(self, keep=None):
        self._filling = True
        self.lst.clear()
        for it in self.stack:
            row = QListWidgetItem(tr(self.catalog[it["f"]]["label"]))
            row.setFlags(row.flags() | Qt.ItemIsUserCheckable)
            row.setCheckState(Qt.Checked if it["on"] else Qt.Unchecked)
            self.lst.addItem(row)
        self._filling = False
        if self.stack:
            self.lst.setCurrentRow(min(max(0, keep if keep is not None else 0), len(self.stack) - 1))
        self.select()
        heavy = [self.catalog[it["f"]]["label"] for it in self.stack if it["on"] and self.catalog[it["f"]].get("heavy")]
        self.lbl_note.setText(tr("Heavy on the CPU: {}", ", ".join(map(tr, heavy))) if heavy else "")
        self.lbl_note.setVisible(bool(heavy))

    def index(self):
        i = self.lst.currentRow()
        return i if 0 <= i < len(self.stack) else None

    def add(self, fid):
        self.stack.append({"f": fid, "on": True, "p": self.core.fx_defaults(self.catalog, fid)})
        self._changed()
        self.fill(len(self.stack) - 1)

    def remove(self):
        i = self.index()
        if i is None:
            return
        del self.stack[i]
        self._changed()
        self.fill(i)

    def move_item(self, d):
        i = self.index()
        if i is None or not 0 <= i + d < len(self.stack):
            return
        self.stack[i], self.stack[i + d] = self.stack[i + d], self.stack[i]
        self._changed()
        self.fill(i + d)

    def clear(self):
        self.stack = []
        self._changed()
        self.fill()

    def preset(self, name):
        self.stack = self.core.fx_clean(self.catalog, [{"f": f, "on": True, "p": pp} for f, pp in self.presets[name]])
        self._changed()
        self.fill()

    def reset_sel(self):
        i = self.index()
        if i is not None:
            self.stack[i]["p"] = self.core.fx_defaults(self.catalog, self.stack[i]["f"])
            self._changed()
            self.select()

    def _ticked(self, item):
        if self._filling:
            return
        i = self.lst.row(item)
        if 0 <= i < len(self.stack):
            self.stack[i]["on"] = item.checkState() == Qt.Checked
            self._changed()
            self.fill(i)

    def set_enabled(self, on):
        for w in self.btns + [self.btn_add, self.btn_pre]:
            w.setEnabled(on)

    # ---- the controls of the selected effect
    def select(self):
        while self.form.rowCount():
            self.form.removeRow(0)
        i = self.index()
        self.head.holds = "" if i is None else tr(self.catalog[self.stack[i]["f"]]["label"])     # (closed, the group says which effect it is)
        self.head.tell()
        if i is None:
            self.form.addRow(QLabel(tr("Add an effect, or pick a preset.")))
            self._settle()
            return
        it = self.stack[i]
        spec = self.catalog[it["f"]]
        only, tips = spec.get("only", {}), spec.get("tips", {})      # settings that belong to one choice of another setting
        if spec.get("learn") and self.learn:
            self._learn_row(i, it)
        for prm in spec["params"]:
            kind, key, label = prm[0], prm[1], tr(prm[2])
            if key in only and it["p"][only[key][0]] != only[key][1]:
                continue
            val = it["p"][key]
            if kind == "num":
                lo, hi, step = prm[3], prm[4], prm[6]
                n = max(1, int(round((hi - lo) / step)))
                sc = QSlider(Qt.Horizontal)
                sc.setObjectName("fx_" + key)
                sc.setRange(0, n)
                sc.setValue(int(round((float(val) - lo) / step)))
                lbl = QLabel(regional(self.core._n(val, 2)))
                lbl.setMinimumWidth(48)
                lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
                sc.valueChanged.connect(lambda x, k=key, lo=lo, st=step, lb=lbl, sc=sc, ii=i:
                                        self._num(ii, k, lo, st, lb, sc))
                sc.sliderReleased.connect(self._changed)
                row = QWidget()
                rl = QHBoxLayout(row)
                rl.setContentsMargins(0, 0, 0, 0)
                rl.addWidget(sc, 1)
                rl.addWidget(lbl)
                self.form.addRow(label, row)
            elif kind == "choice":
                cb = ComboBox()
                cb.setObjectName("fx_" + key)
                cb.addItems([str(x) for x in prm[3]])
                cb.setCurrentText(str(val))
                cb.currentTextChanged.connect(lambda _t, k=key, ii=i, c=cb: self._set(ii, k, c.currentText()))
                if any(key == other for other, _value in only.values()):
                    cb.currentTextChanged.connect(lambda _t, k=key: QTimer.singleShot(0, self, lambda: self._again(k)))
                self.form.addRow(label, cb)
            elif kind == "font":
                cb = ComboBox()
                cb.setObjectName("fx_" + key)
                cb.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
                cb.setMinimumContentsLength(20)
                cb.addItem("Default", "")
                names = self.core.font_names()
                for name in names:
                    cb.addItem(name, name)
                if val and val not in names:       # a preset of another computer
                    cb.addItem(f"{val} (not installed)", val)
                cb.setCurrentIndex(max(0, cb.findData(val)))
                cb.currentIndexChanged.connect(lambda _x, k=key, ii=i, c=cb: self._set(ii, k, c.currentData()))
                self.form.addRow(label, cb)
            elif kind == "bool":
                ck = QCheckBox()
                ck.setObjectName("fx_" + key)
                ck.setChecked(bool(val))
                ck.toggled.connect(lambda b, k=key, ii=i: self._set(ii, k, b))
                self.form.addRow(label, ck)
            elif kind == "colour":
                b = QPushButton()
                b.setObjectName("fx_" + key)
                widget_set(b, val)
                b.clicked.connect(lambda _c=False, k=key, bb=b, ii=i: self._pick_colour(ii, k, bb))
                self.form.addRow(label, b)
            else:                                  # text, file
                ent = QLineEdit(str(val))
                ent.setObjectName("fx_" + key)
                ent.editingFinished.connect(lambda k=key, e=ent, ii=i: self._set(ii, k, e.text()))
                if kind == "file":
                    row = QWidget()
                    rl = QHBoxLayout(row)
                    rl.setContentsMargins(0, 0, 0, 0)
                    rl.addWidget(ent, 1)
                    btn = QPushButton("…")
                    btn.setFixedWidth(32)
                    btn.clicked.connect(lambda _c=False, k=key, e=ent, ii=i, pt=prm[4]: self._pick_file(ii, k, e, pt))
                    rl.addWidget(btn)
                    self.form.addRow(label, row)
                    if it["f"] in ("logo", "key", "arnndn"):
                        note = QLabel()
                        note.setObjectName("fx_file_note")
                        note.setWordWrap(True)
                        self.form.addRow(note)
                        ent.editingFinished.connect(lambda e=ent, n=note, f=it["f"]: self._file_note(e, n, f))
                        self._file_note(ent, note, it["f"])
                else:
                    self.form.addRow(label, ent)
            if key in tips:
                row = self.form.rowCount() - 1
                for part in (QFormLayout.LabelRole, QFormLayout.FieldRole):
                    self.form.itemAt(row, part).widget().setToolTip(tr(tips[key]))
        if "note" in spec:
            text, address = spec["note"]
            note = QLabel(f'{tr(text)} <a href="{address}">{address}</a>')
            note.setObjectName("fx_note")
            note.setWordWrap(True)
            note.setTextInteractionFlags(Qt.TextBrowserInteraction)              # (it can also be copied)
            note.linkActivated.connect(self.open_link)
            self.form.addRow(note)
        even_out(self.grp)
        guard_wheel(self.grp)
        self._settle()

    def _settle(self):
        """What was put into the group while it is closed counts as shown there. Qt would only do that when it opens, and until then the group
        would be as narrow as if it were empty."""
        body = self.form.parentWidget()
        if self.head.isChecked():
            return
        for w in body.findChildren(QWidget, options=Qt.FindDirectChildrenOnly):
            for part in [w, *(w.findChildren(QWidget, options=Qt.FindDirectChildrenOnly) if type(w) is QWidget else ())]:
                if not part.testAttribute(Qt.WA_WState_ExplicitShowHide):
                    part.show()                  # (nothing appears: the group is closed)
        self.head.keep_width()

    def open_link(self, address):
        try:
            self.core.open_path(address)
        except OSError:                          # (the address can be read and copied)
            pass

    def _again(self, key):
        """The settings once more, after a choice that decides which ones there are."""
        self.select()
        wd = self.grp.findChild(QWidget, "fx_" + key)
        if wd is not None:
            wd.setFocus()

    def _learn_row(self, i, it):
        btn = QPushButton(tr("Learn the noise"))
        btn.setObjectName("btn_fx_learn")
        btn.setToolTip(tr("Records 3 seconds of silence and sets the noise floor and the kind of noise from it. It is kept in the preset."))
        btn.clicked.connect(lambda _c=False: self.learn(i))
        lbl = QLabel()
        lbl.setObjectName("lbl_fx_learn")
        lbl.setWordWrap(True)
        self.form.addRow(btn, lbl)
        text, bad = "", False
        if self.learned and self.learned[0] is it:
            text, bad = self.learned[1:]
        elif it["p"]["type"] == self.core.NOISE_OWN and self.core.noise_bands(it["p"]["bands"]):
            text = "The noise is known. Learn it again when the room, the microphone or its volume changes."
        self.say_learn(text or "Click, and be silent for 3 seconds: ffrec records the noise of the room and learns to remove it.", bad)

    def say_learn(self, text, bad=False):
        lbl = self.grp.findChild(QLabel, "lbl_fx_learn")
        if lbl is not None:
            lbl.setText(tr(text))
            lbl.setStyleSheet("color: #b91c1c;" if bad else "color: gray;")

    def set_learned(self, item, res):
        """The end of learning, for the effect that asked for it (when it is still there)."""
        i = next((k for k, it in enumerate(self.stack) if it is item), None)
        if i is None:
            return
        if res["ok"]:
            item["p"].update(type=self.core.NOISE_OWN, floor=res["floor"], bands=res["bands"])
            self._changed()
        self.learned = (item, ("" if res["ok"] else "✖ ") + res["msg"], not res["ok"] or not res["steady"])
        if self.index() == i:
            self.select()

    def _num(self, i, key, lo, step, lbl, sc):
        if i >= len(self.stack):
            return
        v = round(lo + sc.value() * step, 4)
        self.stack[i]["p"][key] = v
        lbl.setText(regional(self.core._n(v, 2)))
        if not sc.isSliderDown():                  # a key press or a programmatic change
            self._changed()

    def _set(self, i, key, val):
        if i < len(self.stack):
            self.stack[i]["p"][key] = val
            self._changed()

    def _pick_colour(self, i, key, btn):
        c = qb.ask_colour(btn.property("hex"))
        if c:
            widget_set(btn, c)
            self._set(i, key, c)

    def _file_note(self, ent, note, fid):
        """Why the file cannot be used, under its name."""
        path = ent.text().strip()
        if fid == "arnndn":
            why = "" if path and os.path.isfile(path) else "The file was not found." if path else "Without a file this effect does nothing."
        else:
            why = self.core.animation(path)["error"] if path else ""
        note.setText(tr(f"⚠ {why}") if why else "")
        note.setVisible(bool(why))

    def _pick_file(self, i, key, ent, patterns):
        f, _flt = QFileDialog.getOpenFileName(self, tr("Choose a file"), ent.text(), file_kinds(f"Files ({patterns});;All files (*)"))
        if f:
            ent.setText(f)
            ent.editingFinished.emit()             # (keeps it, and checks it)


class EffectsPage(SettingsPage):
    """Picture effects (Apply to: a camera or the whole video), sound effects (Apply to: a microphone
    or the final mix), ducking and the sound test."""
    WHOLE = "Whole video (the complete layout)"
    MIX = "Everything recorded (final mix)"
    SYSTEM = "System sound (what the computer is playing)"
    BACK = "Background audio"

    def __init__(self, core, cfg, preset, ui_path=EFFECTS_UI, host=None, parent=None):
        self.host = host
        self.fx_target = 0               # a camera number (0..3) or "all"
        self.mic_target = 0              # a microphone number (0..3), "bg": the background audio, or "all": the final mix
        self.job = {}
        self.player = self.playing = None        # the sound that plays, and the button that started it
        self.record_fn, self.apply_fn, self.play_fn = None, None, None   # replaced by the tests
        super().__init__(core, cfg, preset, ui_path, parent)
        self.remember_folds()

    # ---- stored lists
    def vfx_dict(self):
        try:
            d = json.loads(self.cfg.get("vfx") or "{}")
            return d if isinstance(d, dict) else {}
        except ValueError:
            return {}

    def fx_key(self):
        t = self.fx_target
        return "all" if t == "all" else str(min(t, 3))

    def vfx_load(self):
        return self.vfx_dict().get(self.fx_key(), [])

    def vfx_save(self, stack):
        d = self.vfx_dict()
        d[self.fx_key()] = stack
        self.cfg["vfx"] = json.dumps(d)

    def afx_stack(self, target):
        if target != "all":
            return self.core.mic_stacks(self.cfg.get("afx_mic"))[str(target)]
        try:
            d = json.loads(self.cfg.get("afx_master") or "[]")
            return d if isinstance(d, list) else []
        except ValueError:
            return []

    def afx_load(self):
        return self.afx_stack(self.mic_target)

    def afx_save(self, stack):
        if self.mic_target == "all":
            self.cfg["afx_master"] = json.dumps(stack)
        else:
            self.cfg["afx_mic"] = json.dumps({**self.core.mic_stacks(self.cfg.get("afx_mic")), str(self.mic_target): stack})

    def changes(self):
        out = super().changes()
        for k in ("vfx", "afx_mic", "afx_master"):
            out[k] = self.cfg.get(k, self.core.DEFAULTS[k])
        return out

    # ---- building
    def _put(self, host_name, stack_widget):
        host = self.get(host_name)
        if host is None:
            self.problems.append(f"{host_name}: a QWidget with this name is needed (it holds the effect list)")
            return
        if host.layout() is None:
            QVBoxLayout(host).setContentsMargins(0, 0, 0, 0)
        host.layout().addWidget(stack_widget)

    def after_fill(self):
        core = self.core
        self.fx_video = EffectStackWidget(core, core.VFX, core.VFX_PRESETS, self.vfx_load, self.vfx_save)
        self.fx_sound = EffectStackWidget(core, core.AFX, core.AFX_PRESETS, self.afx_load, self.afx_save, learn=self.on_learn)
        self._put("host_fx_video", self.fx_video)
        self._put("host_fx_sound", self.fx_sound)
        for name, stack in (("grp_fx_video", self.fx_video), ("grp_fx_sound", self.fx_sound)):
            self.heads[name] = self.folds[name] = stack.head
        self.fx_video.changed.connect(self.changed.emit)
        self.fx_sound.changed.connect(self.changed.emit)
        self.refresh_targets()
        for name, pick in (("cb_fxcam", self.pick_target), ("cb_fxmic", self.pick_mic)):
            cb = self.get(name)
            if isinstance(cb, QComboBox):
                cb.currentIndexChanged.connect(lambda _i, fn=pick: fn())
        src = self.get("cb_atest_src")
        if isinstance(src, QComboBox):
            self.fill_test_sources()
            self._filter = qb.OpenFilter(self.fill_test_sources, src)   # read again when the list opens
            src.installEventFilter(self._filter)

    def targets(self):
        return [("all", self.WHOLE)] + [(i, self.camera_label(i)) for i in self.camera_ids()]

    def mic_targets(self):
        return [("all", self.MIX)] + [(i, self.mic_label(i)) for i in self.mic_ids() + (["bg"] if self.cfg.get("bg_on") else [])]

    def refresh_targets(self):
        """The two "Apply to" lists: they follow what is ticked on the Video and the Audio tab."""
        self._fill_targets("cb_fxcam", self.targets(), "fx_target", self.fx_video)
        self._fill_targets("cb_fxmic", self.mic_targets(), "mic_target", self.fx_sound)

    def _fill_targets(self, name, tg, attr, effects):
        cb = self.get(name)
        if not isinstance(cb, QComboBox):
            return
        keys = [t for t, _l in tg]
        if getattr(self, attr) not in keys:
            setattr(self, attr, next((k for k in keys if k != "all"), "all"))
            effects.reload()
        labels = [l for _t, l in tg]
        cur = [cb.itemText(i) for i in range(cb.count())]
        if cur != labels:
            cb.blockSignals(True)
            cb.clear()
            for t, l in tg:
                cb.addItem(l, t)
            cb.blockSignals(False)
        cb.blockSignals(True)
        cb.setCurrentIndex(max(0, cb.findData(getattr(self, attr))))
        cb.blockSignals(False)

    def pick_target(self):
        cb = self.get("cb_fxcam")
        t = cb.currentData()
        if t is None:
            return
        self.fx_target = t
        self.fx_video.reload()
        self.changed.emit()

    def pick_mic(self):
        t = self.get("cb_fxmic").currentData()
        if t is None:
            return
        self.mic_target = t
        self.fx_sound.reload()
        src = self.get("cb_atest_src")
        self.fill_test_sources()
        name = self.BACK if t == "bg" else self.mic_name(t) if t != "all" else ""
        if name and isinstance(src, QComboBox) and src.findText(name) >= 0:
            src.setCurrentText(name)                 # the sound test follows

    # ---- the sound test: record once, listen to the original and to the processed sound
    def mic_map(self):
        return dict(self.core.sorted_devices(self.core.list_microphones()))

    def fill_test_sources(self):
        cb = self.get("cb_atest_src")
        if not isinstance(cb, QComboBox):
            return
        cur = cb.currentText() or self.cfg.get("asource", "")
        names = list(self.mic_map()) + ([] if "system sound" in self.core.LACKS else [self.SYSTEM]) + ([self.BACK] if self.bg_file() else [])
        cb.blockSignals(True)
        cb.clear()
        cb.addItems(names)
        cb.setCurrentText(cur if cur in names else (self.cfg.get("asource") if self.cfg.get("asource") in names else names[0]))
        cb.blockSignals(False)

    def bg_file(self):
        """The file that is the background audio, or None."""
        return self.core.bg_sound(self.cfg.get("bg_src"), self.cfg.get("layout"), self.cfg.get("bg_image"))[0] if self.cfg.get("bg_on") else None

    def bg_input(self):
        """The same as sound_input for the background audio: a part of its file."""
        gain = max(0, min(200, int(self.cfg.get("bg_gain", 100))))
        return ["-stream_loop", "-1", "-i", str(self.bg_file() or ""), "-map", "0:a:0", "-af", f"volume={gain / 100:.2f}"], "the background audio" + (
            f" (volume {gain}%)" if gain != 100 else "")

    def test_input(self):
        """(ffmpeg input with the volume set on the Audio tab, what it is called)."""
        label = self.get("cb_atest_src").currentText()
        if label == self.BACK:
            return self.bg_input()
        if label.startswith("System sound"):
            src, shown, gain = self.core.default_monitor(), "the system sound", self.cfg.get("mon_gain", 100)
        else:
            src, shown, gain = self.mic_map().get(label, "default"), label, self.mic_gain(label)
        return self.sound_input(shown, src, gain)

    def sound_input(self, shown, src, gain):
        try:
            gain = max(0, min(200, int(gain)))
        except (TypeError, ValueError):
            gain = 100
        if gain == 100:
            return ["-f", "pulse", "-i", src], shown
        return ["-f", "pulse", "-i", src, "-af", f"volume={gain / 100:.2f}"], f"{shown} (volume {gain}%)"

    def mic_gain(self, label):
        """The volume of the microphone with this name: of the ticked one when several rows have the same name."""
        rows = [{"on": self.cfg.get("audio"), "src": self.cfg.get("asource"), "gain": self.cfg.get("mic_gain", 100)}]
        rows = [r for r in rows + self.extras("mic") if r["src"] == label]
        return next((r["gain"] for r in rows if r["on"]), rows[0]["gain"] if rows else 100)

    def test_stacks(self):
        """[(whose effects, the list)] for the recording of the sound test, as in a real recording: those of its microphone,
        then those of the final mix. The system sound has only the last ones."""
        label, out = self.job.get("label", ""), []
        if label == self.BACK:
            out = [(self.BACK, self.afx_stack("bg"))]
        elif not label.startswith("System sound"):
            same = [i for i in self.mic_ids() if self.mic_name(i) == label]
            if self.mic_target in same or not same:  # (the same microphone twice, or one that is not in use: the chosen one)
                same = [self.mic_target] if self.mic_target not in ("all", "bg") else []
            out = [(f"Microphone {i + 1}", self.afx_stack(i)) for i in same[:1]]
        return out + [("Final mix", self.afx_stack("all"))]

    def audio_filters(self):
        return ",".join(p for p in (self.core.fx_chain(self.core.AFX, s) for _who, s in self.test_stacks()) if p)

    def say_test(self, text, bad=False):
        lab = self.get("lbl_atest")
        if lab is not None:
            lab.setText(tr(text))
            lab.setVisible(bool(text))
            lab.setStyleSheet("color: #b91c1c;" if bad else "color: gray;")

    def set_test_buttons(self, rec, play):
        for name, on in (("btn_atest", rec), ("btn_aplay_o", play), ("btn_aplay_e", play)):
            wd = self.get(name)
            if wd is not None:
                wd.setEnabled(on)

    # ---- the noise of the room, for the noise reduction
    def learn_input(self):
        """(ffmpeg input, what it is called, filters before the final mix) for the sound that the effects are for. The final mix has no
        microphone of its own: the source of the sound test is taken for it, with the effects of that microphone."""
        if self.mic_target == "bg":
            return (*self.bg_input(), [])
        if self.mic_target != "all":
            name = self.mic_name(self.mic_target)
            row = {"src": self.cfg.get("asource"), "gain": self.cfg.get("mic_gain", 100)} if self.mic_target == 0 else self.extras("mic")[self.mic_target - 1]
            return (*self.sound_input(name, self.mic_map().get(name, "default"), row["gain"]), [])
        label = self.get("cb_atest_src").currentText()
        if label == self.BACK:
            return (*self.test_input(), self.afx_stack("bg"))
        mics = [] if label == self.SYSTEM else [i for i in self.mic_ids() if self.mic_name(i) == label]
        return (*self.test_input(), self.afx_stack(mics[0]) if mics else [])

    def on_learn(self, i):
        """Record a silence and give what is learned from it to the effect with this number."""
        self.stop_sound()
        core, effects = self.core, self.fx_sound
        inputs, shown, mic = self.learn_input()
        # the noise as the effect gets it: after the effects before it
        before = ",".join(p for p in (core.fx_chain(core.AFX, mic), core.fx_chain(core.AFX, effects.stack[:i])) if p)
        item, job = effects.stack[i], {}
        record = self.record_fn or core.audio_record
        busy = [w for w in (effects, self.get("cb_fxmic"), self.get("btn_atest")) if w is not None]
        for wd in busy:
            wd.setEnabled(False)
        effects.say_learn(f"Silence please: recording {core.LEARN_SECONDS} seconds from {shown}…")

        def work():
            try:
                raw, err = record(inputs, core.LEARN_SECONDS)
                job["res"] = core.learn_noise(raw, before) if raw else {"ok": False, "msg": str(err)}
                if raw:
                    shutil.rmtree(os.path.dirname(raw), ignore_errors=True)
            except Exception as e:               # (the button has to come back)
                job["res"] = {"ok": False, "msg": str(e)}

        def poll():
            if "res" not in job:
                return
            self.learn_poll.stop()
            for wd in busy:
                wd.setEnabled(True)
            effects.set_learned(item, job["res"])
        threading.Thread(target=work, daemon=True).start()
        self.learn_poll = QTimer(self)
        self.learn_poll.timeout.connect(poll)
        self.learn_poll.start(100)

    def on_atest(self):
        """Step 1: record a few seconds from the chosen source; it is kept for steps 2 and 3."""
        self.stop_sound()
        inputs, shown = self.test_input()
        self.set_test_buttons(False, False)
        self.say_test(f"Recording 5 seconds from {shown}: speak or play something now…")
        job = self.job = {"done": False, "label": self.get("cb_atest_src").currentText()}
        record = self.record_fn or self.core.audio_record

        def work():
            job["raw"], job["err"] = record(inputs, 5)
            job["done"] = True
        threading.Thread(target=work, daemon=True).start()
        self.poll = QTimer(self)
        self.poll.timeout.connect(self.test_poll)
        self.poll.start(150)

    def test_poll(self):
        job = self.job
        if not job.get("done"):
            return
        self.poll.stop()
        if job.get("raw"):
            self.say_test("Recorded. Step 2 plays the original, step 3 plays it with the effects now in the list.")
            self.set_test_buttons(True, True)
        else:
            self.say_test("✖ " + str(job.get("err")), bad=True)
            self.set_test_buttons(True, False)

    def play(self, which, button):
        """Play the recording; the button that plays now stops it."""
        raw, again = self.job.get("raw"), self.playing == button
        self.stop_sound()
        if not raw or again:
            return
        path = raw
        if which == "proc":
            filters = self.audio_filters()
            if not filters:
                self.say_test("No sound effect is switched on: this is the same as the original.")
            res = (self.apply_fn or self.core.audio_apply)(raw, filters)
            if not res["ok"]:
                self.say_test("✖ " + res["msg"], bad=True)
                return
            path = res["proc"]
            used = [(who, [self.core.AFX[x["f"]]["label"] for x in self.core.fx_clean(self.core.AFX, s) if x["on"]])
                    for who, s in self.test_stacks()]
            self.say_test("Applied: " + ("; ".join(f"{tr(who)}: {', '.join(map(tr, names))}" for who, names in used if names) or tr("nothing")) + ".   " + res["msg"])
        self.player = (self.play_fn or self.core.audio_play)(path)
        if not self.player:
            self.say_test("Nothing to play the sound with (ffplay or paplay is needed).", bad=True)
            return
        wd = self.get(button)
        if wd is not None:
            wd.setMinimumWidth(wd.width())       # the other buttons stay where they are
            self.playing, self.play_text = button, wd.text()
            wd.setText(tr("■ Stop"))
        self.play_poll = QTimer(self)
        self.play_poll.timeout.connect(self.sound_poll)
        self.play_poll.start(150)

    def on_aplay_o(self):
        self.play("raw", "btn_aplay_o")

    def on_aplay_e(self):
        self.play("proc", "btn_aplay_e")

    def sound_poll(self):
        if self.player is None or self.player.poll() is not None:
            self.stop_sound()                    # it ended by itself

    def stop_sound(self):
        """Silence, and the button that played gets its name back."""
        if self.player is not None:
            self.play_poll.stop()
            if self.player.poll() is None:
                self.player.terminate()
        self.player = None
        if self.playing and self.get(self.playing) is not None:
            self.get(self.playing).setText(self.play_text)
        self.playing = None

    def on_fx_prev(self):
        if self.host is not None and self.host.pages.get("preview") is not None:
            self.host.pages["preview"].on_preview()

    # ---- what is usable when
    def reload_from_cfg(self):
        super().reload_from_cfg()
        self.fx_video.reload()
        self.fx_sound.reload()

    def refresh(self):
        super().refresh()
        if hasattr(self, "fx_sound"):
            self.refresh_targets()
