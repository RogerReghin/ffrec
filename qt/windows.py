"""The windows that are not tabs: Image adjustments (ui/image_dialog.ui), the area of the screen to capture
(ui/area_dialog.ui), the detached preview and the preview window of each camera."""
from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QLabel, QSlider, QVBoxLayout, QWidget

from qtbase import UiPage, even_out, tr, widget_set

IMAGE_UI = None          # set by qtbase.DEFAULT_UI_DIR


class PictureWindow(QWidget):
    """A resizable window that shows pictures (the detached preview, or one camera)."""

    def __init__(self, title, size, on_close, on_resize, parent=None):
        super().__init__(parent, Qt.Window)
        self.setWindowTitle(tr(title))
        self._on_close, self._on_resize = on_close, on_resize
        self.label = QLabel(tr("Preview off"))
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
        self.label.setText(tr(text))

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
                 "Grayed-out controls are not offered by this camera. Changes apply live, also while "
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


class AreaPicture(QWidget):
    """A picture of the screen with a rectangle on it, to draw, move and resize with the mouse. `area` is
    (x, y, w, h) in pixels of the screen."""
    changed = Signal()
    GRAB = 9                                     # pixels around an edge in which the mouse takes it

    def __init__(self, fit, parent=None):
        super().__init__(parent)
        self.fit = fit                           # ffrec's fit_area
        self.pic, self.size_px, self.area, self.ratio = QPixmap(), (1920, 1080), None, None
        self.drag = None
        self.setMouseTracking(True)

    def show_picture(self, img, w, h):
        self.pic, self.size_px = QPixmap.fromImage(img), (w, h)
        self.set_area(self.area or (0, 0, w, h))

    def set_area(self, rect):
        self.area = self.fit(rect, *self.size_px, self.ratio)
        self.update()
        self.changed.emit()

    # ---- between the pixels of the screen and those of this widget
    def frame(self):
        """Where the picture is drawn, and how many of our pixels one pixel of the screen is."""
        w, h = self.size_px
        k = min(self.width() / w, self.height() / h)
        return QRectF((self.width() - w * k) / 2, (self.height() - h * k) / 2, w * k, h * k), k

    def on_screen(self, pos):
        box, k = self.frame()
        w, h = self.size_px
        return max(0, min(w, (pos.x() - box.x()) / k)), max(0, min(h, (pos.y() - box.y()) / k))

    def rect_here(self):
        box, k = self.frame()
        x, y, w, h = self.area
        return QRectF(box.x() + x * k, box.y() + y * k, w * k, h * k)

    def part_at(self, pos):
        """What the mouse would take: "move", the edges ("l", "rb"...) or "" for a new rectangle."""
        if not self.area or self.area == (0, 0, self.size_px[0] // 8 * 8, self.size_px[1] // 2 * 2):
            return ""                            # nothing selected yet: draw
        r, g = self.rect_here(), self.GRAB
        if not r.adjusted(-g, -g, g, g).contains(pos):
            return ""
        part = ("l" if abs(pos.x() - r.left()) <= g else "r" if abs(pos.x() - r.right()) <= g else "")
        part += ("t" if abs(pos.y() - r.top()) <= g else "b" if abs(pos.y() - r.bottom()) <= g else "")
        return part or "move"

    # ---- the mouse
    CURSORS = {"": Qt.CrossCursor, "move": Qt.SizeAllCursor, "l": Qt.SizeHorCursor, "r": Qt.SizeHorCursor, "t": Qt.SizeVerCursor,
               "b": Qt.SizeVerCursor, "lt": Qt.SizeFDiagCursor, "rb": Qt.SizeFDiagCursor, "rt": Qt.SizeBDiagCursor, "lb": Qt.SizeBDiagCursor}

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton and not self.pic.isNull():
            self.drag = (self.part_at(ev.position()), self.on_screen(ev.position()), self.area)

    def mouseReleaseEvent(self, ev):
        self.drag = None

    def mouseMoveEvent(self, ev):
        if self.drag is None:
            self.setCursor(self.CURSORS[self.part_at(ev.position())])
            return
        part, (x0, y0), (ax, ay, aw, ah) = self.drag
        x, y = self.on_screen(ev.position())
        if part == "move":
            self.set_area((ax + x - x0, ay + y - y0, aw, ah))
            return
        if part == "":                           # a new one: from where the button went down to here
            fx, fy, tx, ty = x0, y0, x, y
            if abs(tx - fx) < 4 and abs(ty - fy) < 4:
                return
        else:                                    # the edges that are taken move, the others stay
            fx, tx = (ax + aw, x) if "l" in part else (ax, x) if "r" in part else (ax, ax + aw)
            fy, ty = (ay + ah, y) if "t" in part else (ay, y) if "b" in part else (ay, ay + ah)
        self.stretch(fx, fy, tx, ty, part)

    def stretch(self, fx, fy, tx, ty, part):
        """The rectangle from the corner that stays (fx, fy) to the mouse (tx, ty)."""
        w, h, (sw, sh) = abs(tx - fx), abs(ty - fy), self.size_px
        left, up = tx < fx, ty < fy
        if self.ratio:
            w = h * self.ratio if part in ("t", "b") else w if part in ("l", "r") else max(w, h * self.ratio)
            room_w, room_h = (fx if left else sw - fx), (fy if up else sh - fy)
            w = min(w, room_w, room_h * self.ratio)
            h = w / self.ratio
        _x, _y, w, h = self.fit((0, 0, w, h), sw, sh, self.ratio)
        self.set_area((fx - w if left else fx, fy - h if up else fy, w, h))

    # ---- drawing
    def paintEvent(self, _ev):
        p = QPainter(self)
        box, _k = self.frame()
        if self.pic.isNull():
            p.end()
            return
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawPixmap(box, self.pic, QRectF(self.pic.rect()))
        if self.area:
            r, dark = self.rect_here(), QColor(0, 0, 0, 140)
            p.fillRect(QRectF(box.left(), box.top(), box.width(), r.top() - box.top()), dark)
            p.fillRect(QRectF(box.left(), r.bottom(), box.width(), box.bottom() - r.bottom()), dark)
            p.fillRect(QRectF(box.left(), r.top(), r.left() - box.left(), r.height()), dark)
            p.fillRect(QRectF(r.right(), r.top(), box.right() - r.right(), r.height()), dark)
            blue = QColor("#2563eb")
            p.setPen(QPen(blue, 2))
            p.drawRect(r)
            p.setPen(QPen(Qt.white, 1))
            p.setBrush(blue)
            for x in (r.left(), r.center().x(), r.right()):
                for y in (r.top(), r.center().y(), r.bottom()):
                    if (x, y) != (r.center().x(), r.center().y()):
                        p.drawRect(QRectF(QPointF(x - 4, y - 4), QPointF(x + 4, y + 4)))
        p.end()


class AreaDialog(UiPage):
    """The area of the screen that is captured: drawn on a picture of the screen, or typed."""
    SHAPES = (("Free", None), ("16:9", 16 / 9), ("9:16 (vertical)", 9 / 16), ("4:3", 4 / 3), ("1:1", 1.0))

    def __init__(self, core, engine, ui_path, parent=None):
        super().__init__(core, ui_path, parent)
        self.engine = engine
        self.view = AreaPicture(core.fit_area)
        self.view.area = core.read_area(engine.v["area"].get())
        lay = QVBoxLayout(self.need("host_area", QWidget))
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.view)
        self.spins = [self.get("spin_area_" + k) for k in "xywh"]
        self.shape = self.get("cb_area_shape")
        for name, ratio in self.SHAPES:
            self.shape.addItem(name, ratio)
        for k, sp in enumerate(self.spins):
            sp.setRange(0, 20000)
            sp.setKeyboardTracking(False)        # a number counts when it is complete
            sp.valueChanged.connect(lambda _v, k=k: self.typed(k))
        self.shape.currentIndexChanged.connect(self.shape_chosen)
        self.view.changed.connect(self.tell)
        self.bind_actions()
        self.count = QTimer(self.widget)
        self.count.timeout.connect(self.tick)
        self.left = 0
        self.widget.finished.connect(self.finished)
        even_out(self.widget)

    def finished(self, *_a):
        self.count.stop()
        if self.engine.area_win is self:
            self.engine.area_win = None

    def show_picture(self, img, w, h):
        self.again_ready()
        self.view.show_picture(img, w, h)

    def picture_failed(self, why):
        self.again_ready()
        self.say("lbl_area_hint", why)

    def tell(self):
        """The numbers follow the rectangle."""
        limits = self.view.size_px
        for sp, value, most in zip(self.spins, self.view.area, limits * 2):
            sp.blockSignals(True)
            sp.setMaximum(most)
            sp.setValue(value)
            sp.blockSignals(False)

    def typed(self, k):
        x, y, w, h = (sp.value() for sp in self.spins)
        sw, sh = self.view.size_px
        if k == 0:                               # there is less room from there: smaller, not back to where it was
            w = min(w, sw - x)
        elif k == 1:
            h = min(h, sh - y)
        if k == 3 and self.view.ratio:
            w = h * self.view.ratio              # the height was typed: the width follows
        self.view.set_area((x, y, w, h))

    def shape_chosen(self, _i):
        self.view.ratio = self.shape.currentData()
        self.view.set_area(self.view.area)

    # ---- the buttons
    def again_ready(self):
        self.count.stop()
        self.get("btn_area_again").setText(tr("New picture in 3 s"))
        self.get("btn_area_again").setEnabled(True)

    def on_area_again(self):
        """Time to bring the window to the front that has to be in the picture."""
        self.left = 3
        self.get("btn_area_again").setEnabled(False)
        self.get("btn_area_again").setText("3…")
        self.count.start(1000)

    def tick(self):
        self.left -= 1
        self.get("btn_area_again").setText(f"{self.left}…" if self.left else tr("Taking it…"))
        if self.left <= 0:
            self.count.stop()
            if not self.engine.grab_screen(self.engine._area_picture):
                self.picture_failed("No new picture can be taken now. Try again in a moment.")

    def on_area_use(self):
        w, h = self.view.size_px
        area = self.view.area
        self.widget.close()
        self.engine.set_area(None if not area or area == (0, 0, w // 8 * 8, h // 2 * 2) else area)

    def on_area_whole(self):
        self.widget.close()
        self.engine.set_area(None)

    def on_area_cancel(self):
        self.widget.close()
