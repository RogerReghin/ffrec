"""The Effects tab: picture effects (per camera or for the whole video) and sound effects, each as a
list of effects that can be added, ordered, switched on and off and adjusted. The list itself is built
in code (its content comes from ffrec's catalogue of effects); the rest of the tab is in
ui/effects_tab.ui."""
import json
import threading

import qtbase as qb
from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QMenu, QPushButton, QSizePolicy, QSlider,
                               QToolButton, QVBoxLayout, QWidget)
from qtbase import EFFECTS_UI, SettingsPage, even_out, guard_wheel, regional, widget_set


class EffectStackWidget(QWidget):
    """The list of effects of one chain. `load()` returns the stack (a list of dicts), `save(stack)`
    stores it; `changed` is sent after every change."""
    changed = Signal()

    def __init__(self, core, catalog, presets, load, save, parent=None):
        super().__init__(parent)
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
        self.btn_add = QToolButton()
        self.btn_add.setObjectName("btn_fx_add")
        self.btn_add.setText("Add ▾")
        self.btn_add.setPopupMode(QToolButton.InstantPopup)
        self.menu_add = QMenu(self.btn_add)
        groups = {}
        for fid, spec in catalog.items():
            groups.setdefault(spec["group"], []).append(fid)
        for g, ids in groups.items():
            sub = self.menu_add.addMenu(g)
            for fid in ids:
                act = sub.addAction(catalog[fid]["label"])
                act.triggered.connect(lambda _c=False, f=fid: self.add(f))
        self.btn_add.setMenu(self.menu_add)
        self.btn_pre = QToolButton()
        self.btn_pre.setObjectName("btn_fx_presets")
        self.btn_pre.setText("Presets ▾")
        self.btn_pre.setPopupMode(QToolButton.InstantPopup)
        self.menu_pre = QMenu(self.btn_pre)
        for name in presets:
            self.menu_pre.addAction(name).triggered.connect(lambda _c=False, n=name: self.preset(n))
        self.btn_pre.setMenu(self.menu_pre)
        for b in (self.btn_add, self.btn_pre):        # as wide as the buttons under them
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        side.addWidget(self.btn_add)
        side.addWidget(self.btn_pre)
        self.btns = []
        for key, text, fn in (("remove", "Remove", self.remove), ("up", "▲ Up", lambda: self.move_item(-1)),
                              ("down", "▼ Down", lambda: self.move_item(1)), ("reset", "Reset values", self.reset_sel),
                              ("clear", "Clear all", self.clear)):
            b = QPushButton(text)
            b.setObjectName("btn_fx_" + key)
            b.clicked.connect(lambda _c=False, f=fn: f())
            side.addWidget(b)
            self.btns.append(b)
        side.addStretch(1)
        top.addLayout(side)
        col.addLayout(top)
        self.grp = QGroupBox("Settings of the selected effect")
        self.grp.setObjectName("grp_fx_params")
        self.form = QFormLayout(self.grp)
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
            row = QListWidgetItem(self.catalog[it["f"]]["label"])
            row.setFlags(row.flags() | Qt.ItemIsUserCheckable)
            row.setCheckState(Qt.Checked if it["on"] else Qt.Unchecked)
            self.lst.addItem(row)
        self._filling = False
        if self.stack:
            self.lst.setCurrentRow(min(max(0, keep if keep is not None else 0), len(self.stack) - 1))
        self.select()
        heavy = [self.catalog[it["f"]]["label"] for it in self.stack if it["on"] and self.catalog[it["f"]].get("heavy")]
        self.lbl_note.setText(("Heavy on the CPU: " + ", ".join(heavy)) if heavy else "")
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
        if i is None:
            self.form.addRow(QLabel("Add an effect, or pick a preset."))
            return
        it = self.stack[i]
        for prm in self.catalog[it["f"]]["params"]:
            kind, key, label = prm[0], prm[1], prm[2]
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
                cb = QComboBox()
                cb.setObjectName("fx_" + key)
                cb.addItems([str(x) for x in prm[3]])
                cb.setCurrentText(str(val))
                cb.currentTextChanged.connect(lambda t, k=key, ii=i: self._set(ii, k, t))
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
                else:
                    self.form.addRow(label, ent)
        even_out(self.grp)
        guard_wheel(self.grp)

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

    def _pick_file(self, i, key, ent, patterns):
        f, _flt = QFileDialog.getOpenFileName(self, "Choose a file", ent.text(), f"Files ({patterns});;All files (*)")
        if f:
            ent.setText(f)
            self._set(i, key, f)


class EffectsPage(SettingsPage):
    """Picture effects (Apply to: a camera or the whole video), sound effects (each microphone, or the
    final mix), ducking and the sound test."""
    WHOLE = "Whole video (the complete layout)"
    SYSTEM = "System sound (what the computer is playing)"

    def __init__(self, core, cfg, preset, ui_path=EFFECTS_UI, host=None, parent=None):
        self.host = host
        self.fx_target = 0               # a camera number (0..3) or "all"
        self.which = "mic"               # the sound list on screen: "mic" or "master"
        self.job = {}
        self.player = self.playing = None        # the sound that plays, and the button that started it
        self.record_fn, self.apply_fn, self.play_fn = None, None, None   # replaced by the tests
        super().__init__(core, cfg, preset, ui_path, parent)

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

    def afx_load(self):
        try:
            d = json.loads(self.cfg.get("afx_" + self.which) or "[]")
            return d if isinstance(d, list) else []
        except ValueError:
            return []

    def afx_save(self, stack):
        self.cfg["afx_" + self.which] = json.dumps(stack)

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
        self.fx_sound = EffectStackWidget(core, core.AFX, core.AFX_PRESETS, self.afx_load, self.afx_save)
        self._put("host_fx_video", self.fx_video)
        self._put("host_fx_sound", self.fx_sound)
        self.fx_video.changed.connect(self.changed.emit)
        self.fx_sound.changed.connect(self.changed.emit)
        cb = self.get("cb_fxcam")
        if isinstance(cb, QComboBox):
            self.refresh_targets()
            cb.currentIndexChanged.connect(lambda _i: self.pick_target())
        rad = self.get("chk_afx_" + self.which)
        if rad is not None:
            rad.setChecked(True)
        src = self.get("cb_atest_src")
        if isinstance(src, QComboBox):
            self.fill_test_sources()
            self._filter = qb.OpenFilter(self.fill_test_sources, src)   # read again when the list opens
            src.installEventFilter(self._filter)

    def targets(self):
        return [("all", self.WHOLE)] + [(i, self.camera_label(i)) for i in self.camera_ids()]

    def refresh_targets(self):
        cb = self.get("cb_fxcam")
        if not isinstance(cb, QComboBox):
            return
        tg = self.targets()
        keys = [t for t, _l in tg]
        if self.fx_target not in keys:
            self.fx_target = next((k for k in keys if k != "all"), "all")
            if hasattr(self, "fx_video"):
                self.fx_video.reload()
        labels = [l for _t, l in tg]
        cur = [cb.itemText(i) for i in range(cb.count())]
        if cur != labels:
            cb.blockSignals(True)
            cb.clear()
            for t, l in tg:
                cb.addItem(l, t)
            cb.blockSignals(False)
        cb.blockSignals(True)
        cb.setCurrentIndex(max(0, cb.findData(self.fx_target)))
        cb.blockSignals(False)

    def pick_target(self):
        cb = self.get("cb_fxcam")
        t = cb.currentData()
        if t is None:
            return
        self.fx_target = t
        self.fx_video.reload()
        self.changed.emit()

    # ---- the sound list: microphones or final mix
    def on_afx_mic(self, checked=True):
        if checked:
            self.which = "mic"
            self.fx_sound.reload()

    def on_afx_master(self, checked=True):
        if checked:
            self.which = "master"
            self.fx_sound.reload()

    # ---- the sound test: record once, listen to the original and to the processed sound
    def mic_map(self):
        return dict(self.core.sorted_devices(self.core.list_microphones()))

    def fill_test_sources(self):
        cb = self.get("cb_atest_src")
        if not isinstance(cb, QComboBox):
            return
        cur = cb.currentText() or self.cfg.get("asource", "")
        names = list(self.mic_map()) + ([] if "system sound" in self.core.LACKS else [self.SYSTEM])
        cb.blockSignals(True)
        cb.clear()
        cb.addItems(names)
        cb.setCurrentText(cur if cur in names else (self.cfg.get("asource") if self.cfg.get("asource") in names else names[0]))
        cb.blockSignals(False)

    def test_input(self):
        """(ffmpeg input with the volume set on the Audio tab, what it is called)."""
        label = self.get("cb_atest_src").currentText()
        if label.startswith("System sound"):
            src, shown, gain = self.core.default_monitor(), "the system sound", self.cfg.get("mon_gain", 100)
        else:
            src, shown, gain = self.mic_map().get(label, "default"), label, self.mic_gain(label)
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

    def audio_filters(self):
        parts = []
        for k in ("afx_mic", "afx_master"):
            try:
                parts.append(self.core.fx_chain(self.core.AFX, json.loads(self.cfg.get(k) or "[]")))
            except ValueError:
                pass
        return ",".join(p for p in parts if p)

    def say_test(self, text, bad=False):
        lab = self.get("lbl_atest")
        if lab is not None:
            lab.setText(text)
            lab.setVisible(bool(text))
            lab.setStyleSheet("color: #b91c1c;" if bad else "color: gray;")

    def set_test_buttons(self, rec, play):
        for name, on in (("btn_atest", rec), ("btn_aplay_o", play), ("btn_aplay_e", play)):
            wd = self.get(name)
            if wd is not None:
                wd.setEnabled(on)

    def on_atest(self):
        """Step 1: record a few seconds from the chosen source; it is kept for steps 2 and 3."""
        self.stop_sound()
        inputs, shown = self.test_input()
        self.set_test_buttons(False, False)
        self.say_test(f"Recording 5 seconds from {shown}: speak or play something now…")
        job = self.job = {"done": False}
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
            names = [self.core.AFX[x["f"]]["label"] for k in ("afx_mic", "afx_master")
                     for x in json.loads(self.cfg.get(k) or "[]") if x.get("on") and x.get("f") in self.core.AFX]
            self.say_test("Applied: " + (", ".join(names) or "nothing") + ".   " + res["msg"])
        self.player = (self.play_fn or self.core.audio_play)(path)
        if not self.player:
            self.say_test("Nothing to play the sound with (ffplay or paplay is needed).", bad=True)
            return
        wd = self.get(button)
        if wd is not None:
            wd.setMinimumWidth(wd.width())       # the other buttons stay where they are
            self.playing, self.play_text = button, wd.text()
            wd.setText("■ Stop")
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
        if hasattr(self, "fx_video"):
            self.refresh_targets()
