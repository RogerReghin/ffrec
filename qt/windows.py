"""The windows that are not tabs: Image adjustments (ui/image_dialog.ui), the detached preview and
the preview window of each camera."""
from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QLabel, QSlider, QVBoxLayout, QWidget

from qtbase import UiPage, even_out, widget_set

IMAGE_UI = None          # set by qtbase.DEFAULT_UI_DIR


class PictureWindow(QWidget):
    """A resizable window that shows pictures (the detached preview, or one camera)."""

    def __init__(self, title, size, on_close, on_resize, parent=None):
        super().__init__(parent, Qt.Window)
        self.setWindowTitle(title)
        self._on_close, self._on_resize = on_close, on_resize
        self.label = QLabel("Preview off")
        self.label.setAlignment(Qt.AlignCenter)
        self.label.setStyleSheet("background-color: #111111; color: #8a8a8a;")
        from PySide6.QtWidgets import QSizePolicy
        self.label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.label.setMinimumSize(80, 50)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.label)
        self.resize(*size)
        self.label.installEventFilter(self)
        self.closed_by_user = True
        self.may_close = lambda: True        # the host refuses while a recording runs

    def eventFilter(self, obj, ev):
        if obj is self.label and ev.type() == QEvent.Resize:
            self._on_resize(ev.size().width(), ev.size().height())
        return False

    def closeEvent(self, ev):
        if self.closed_by_user and not self.may_close():
            ev.ignore()
            return
        ev.accept()
        if self.closed_by_user:
            self._on_close()

    def show_text(self, text):
        self.label.setPixmap(QPixmap())
        self.label.setText(text)

    def show_frame(self, img):
        pm = QPixmap.fromImage(img)
        if self.label.width() > 8 and self.label.height() > 8:
            pm = pm.scaled(self.label.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.label.setText("")
        self.label.setPixmap(pm)


class LabelAdapter:
    """What the recording code expects of a label: config(image="", text=...)."""

    def __init__(self, win):
        self.win = win

    def config(self, **kw):
        if "text" in kw and not kw.get("image"):
            self.win.show_text(kw["text"])

    configure = config


class ImageDialog(UiPage):
    """Brightness, contrast, ...: the camera's own image controls, sent live and remembered."""

    def __init__(self, core, engine, ui_path, parent=None):
        super().__init__(core, ui_path, parent)
        self.engine = engine
        self.dev = engine._path_of(engine.ctl)
        self.ctrls = core.list_ctrls(self.dev)          # fresh: gives the camera's current values
        self.saved = engine._img_saved()
        self.pending = {}
        self.busy = False
        self.rows = {}                                   # control name -> (slider, label, info)
        self.wb_auto = next((n for n in core.WB_AUTO_NAMES if n in self.ctrls), None)
        for name, _label in core.IMAGE_CTRLS:
            self.setup(name)
        self.setup(core.WB_TEMP)
        chk = self.get("chk_auto_wb")
        if chk is not None:
            chk.setChecked(bool(self.current(self.wb_auto)) if self.wb_auto else False)
            chk.setEnabled(bool(self.wb_auto))
        self.bind_actions()
        self.sync_wb()
        have = [n for n, _l in core.IMAGE_CTRLS if n in self.ctrls] + \
               ([core.WB_TEMP] if core.WB_TEMP in self.ctrls else []) + ([self.wb_auto] if self.wb_auto else [])
        self.say("lbl_note", "This camera does not offer any image controls, so they are disabled." if not have else
                 "Greyed-out controls are not offered by this camera. Changes apply live, also while "
                 "recording, and are remembered.")
        self.widget.finished.connect(self.finished)
        even_out(self.widget)

    def finished(self, *_a):
        for t in self.pending.values():
            t.stop()
        if self.engine.img_win is self.widget:
            self.engine.img_win = None

    def current(self, name):
        return self.saved.get(name, self.ctrls[name]["value"])

    def setup(self, name):
        sc = self.get("img_" + name)
        lv = self.get("val_img_" + name)
        c = self.ctrls.get(name)
        if not isinstance(sc, QSlider):
            self.problems.append(f"img_{name}: a QSlider with this name is needed")
            return
        if not c or c["type"] != "int":
            sc.setEnabled(False)
            self.rows[name] = (sc, lv, None)
            return
        sc.blockSignals(True)
        sc.setRange(int(c["min"]), int(c["max"]))
        sc.setSingleStep(int(c["step"]))
        sc.setValue(int(self.current(name)))
        sc.blockSignals(False)
        if lv is not None:
            lv.setText(str(int(self.current(name))))
        sc.valueChanged.connect(lambda v, n=name: self.moved(n, v))
        self.rows[name] = (sc, lv, c)

    def moved(self, name, value):
        if self.busy:
            return
        c = self.ctrls[name]
        raw = int(round(float(value) / c["step"])) * c["step"]
        raw = max(c["min"], min(c["max"], raw))
        lv = self.rows[name][1]
        if lv is not None:
            lv.setText(str(raw))
        old = self.pending.pop(name, None)
        if old is not None:
            old.stop()
        t = QTimer(self.widget)
        t.setSingleShot(True)
        t.timeout.connect(lambda: self.send(name, raw))
        self.pending[name] = t
        t.start(80)

    def send(self, name, val):
        self.pending.pop(name, None)
        self.engine._img_store(name, val)
        self.saved[name] = int(val)
        self.engine._send_hw([(name, int(val))])

    def sync_wb(self):
        sc, _lv, c = self.rows.get(self.core.WB_TEMP, (None, None, None))
        chk = self.get("chk_auto_wb")
        if sc is not None:
            sc.setEnabled(c is not None and not (self.wb_auto and chk is not None and chk.isChecked()))

    def on_auto_wb(self, checked):
        e = self.engine
        if self.wb_auto:
            e._img_store(self.wb_auto, int(checked))
            self.saved[self.wb_auto] = int(checked)
            if checked:
                e._send_hw([(self.wb_auto, 1)])
            else:
                t = [(self.wb_auto, 0)]
                if self.core.WB_TEMP in self.ctrls:
                    v = int(self.rows[self.core.WB_TEMP][0].value())
                    e._img_store(self.core.WB_TEMP, v)
                    self.saved[self.core.WB_TEMP] = v
                    t.append((self.core.WB_TEMP, v))
                e._send_hw(t)
        self.sync_wb()

    def on_reset_all(self):
        self.busy = True
        out = []
        for name, (sc, lv, c) in self.rows.items():
            if c:
                widget_set(sc, c["default"])
                if lv is not None:
                    lv.setText(str(c["default"]))
                out.append((name, c["default"]))
        chk = self.get("chk_auto_wb")
        if self.wb_auto:
            if chk is not None:
                chk.blockSignals(True)
                chk.setChecked(bool(self.ctrls[self.wb_auto]["default"]))
                chk.blockSignals(False)
            out.insert(0, (self.wb_auto, self.ctrls[self.wb_auto]["default"]))
        self.busy = False
        self.saved.clear()
        self.engine.v["image"].set("{}")
        self.sync_wb()
        if out:
            self.engine._send_hw(out)

    def on_close(self):
        self.widget.close()
