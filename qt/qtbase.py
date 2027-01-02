"""Shared parts of the Qt window of ffrec: loading the ffrec core, widget <-> value
helpers, UiPage (a .ui file, loaded) and SettingsPage (a tab that shows settings)."""
import importlib.util
import json
import os
import re
import sys
import time
from pathlib import Path

from PySide6.QtCore import QEvent, QFile, QFileSystemWatcher, QLocale, QObject, QSize, QTime, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QKeySequence, QShortcut
from PySide6.QtUiTools import QUiLoader
from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QAbstractSpinBox, QApplication, QCheckBox, QComboBox,
                               QColorDialog, QDoubleSpinBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLayout, QLineEdit, QListWidget,
                               QListWidgetItem, QMainWindow, QMenu, QMessageBox, QPlainTextEdit,
                               QGroupBox, QPushButton, QScrollArea, QSlider, QSpinBox, QStyle, QStyledItemDelegate, QStyleOptionButton, QStylePainter, QTabWidget, QTimeEdit, QToolButton, QTreeWidget, QVBoxLayout, QWidget)

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
if str(ROOT) not in sys.path:
    sys.path.append(str(ROOT))
import languages  # noqa: E402
from languages import tr  # noqa: E402
DEFAULT_UI_DIR = HERE / "ui"
DEFAULT_UI = DEFAULT_UI_DIR / "output_tab.ui"
PRESETS_UI = DEFAULT_UI_DIR / "presets_tab.ui"
AUDIO_UI = DEFAULT_UI_DIR / "audio_tab.ui"
LOG_UI = DEFAULT_UI_DIR / "log_tab.ui"
VIDEO_UI = DEFAULT_UI_DIR / "video_tab.ui"
PREVIEW_UI = DEFAULT_UI_DIR / "preview_tab.ui"
EFFECTS_UI = DEFAULT_UI_DIR / "effects_tab.ui"
EFFECT_STACK = "effect_stack.ui"         # part of the Effects tab, in the same folder
CONTROLS_UI = DEFAULT_UI_DIR / "controls_bar.ui"
IMAGE_UI = DEFAULT_UI_DIR / "image_dialog.ui"
AREA_UI = DEFAULT_UI_DIR / "area_dialog.ui"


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
def ask_colour(initial):
    """Colour dialog; the tests replace this function. Returns '#rrggbb' or None."""
    c = QColorDialog.getColor(QColor(initial), None, tr("Color"))
    return c.name() if c.isValid() else None


class ColourSignal(QObject):
    changed = Signal(str)


def attach_colour(btn):
    """A QPushButton named cfg_<setting> is a colour button: it shows the colour and picks a new one."""
    btn._cs = ColourSignal(btn)
    btn.setProperty("hex", "#ffffff")
    btn.setProperty("swatch", True)

    def pick():
        c = ask_colour(btn.property("hex"))
        if c:
            widget_set(btn, c)
            btn._cs.changed.emit(c)
    btn.clicked.connect(lambda _checked=False: pick())


def _divisor(w):
    d = w.property("divisor")      # a dynamic property set in Designer: the slider holds value * divisor
    try:
        return float(d) if d else 1.0
    except (TypeError, ValueError):
        return 1.0


def _hex_ok(c):
    return c if re.fullmatch(r"#[0-9a-fA-F]{6}", str(c or "")) else "#ffffff"


def regional(text):
    """A text with a decimal number, written with the decimal sign of the regional settings of the system
    (0.5 or 0,5). The number fields do this by themselves, also for what is typed."""
    return re.sub(r"(?<=\d)\.(?=\d)", QLocale().decimalPoint(), str(text))


class ComboBox(QComboBox):
    """A list that shows its texts in the language of the window. The program works with the English ones: they are what every method takes
    and gives (never the text that a signal brings). A list that can be typed in is not translated."""
    ENGLISH = Qt.UserRole + 100

    def addItem(self, text, data=None):
        shown = text if self.isEditable() else tr(text)
        super().addItem(shown, data)
        self.setItemData(self.count() - 1, text, self.ENGLISH)

    def addItems(self, texts):
        for text in texts:
            self.addItem(text)

    def itemText(self, i):
        text = self.itemData(i, self.ENGLISH)
        return super().itemText(i) if text is None else text

    def currentText(self):
        return super().currentText() if self.isEditable() else self.itemText(self.currentIndex())

    def findText(self, text, *flags):
        if flags:
            return super().findText(text, *flags)
        return next((i for i in range(self.count()) if self.itemText(i) == text), -1)

    def setCurrentText(self, text):
        if self.isEditable():
            super().setCurrentText(text)
        elif self.findText(text) >= 0:
            self.setCurrentIndex(self.findText(text))

    def translate(self):
        """The items of the .ui file, which did not come through addItem."""
        for i in range(self.count()):
            if self.itemData(i, self.ENGLISH) is None and not self.isEditable():
                text = super().itemText(i)
                self.setItemData(i, text, self.ENGLISH)
                self.setItemText(i, tr(text))


class Loader(QUiLoader):
    def createWidget(self, name, parent=None, object_name=""):
        if name != "QComboBox":
            return super().createWidget(name, parent, object_name)
        w = ComboBox(parent)
        w.setObjectName(object_name)
        return w


def translate_widgets(root):
    """The texts of a .ui file in the language of the window."""
    if languages.current == languages.ENGLISH:
        return
    texts = (("text", "setText"), ("title", "setTitle"), ("placeholderText", "setPlaceholderText"), ("specialValueText", "setSpecialValueText"),
             ("windowTitle", "setWindowTitle"), ("toolTip", "setToolTip"), ("accessibleName", "setAccessibleName"))
    for w in [root, *root.findChildren(QWidget)]:
        for get, put in texts:
            if get == "text" and not isinstance(w, (QLabel, QAbstractButton)):          # (not what is typed in a field)
                continue
            old = getattr(w, get, None)
            if old is not None and old():
                getattr(w, put)(tr(old()))
        if isinstance(w, ComboBox):
            w.translate()
        elif isinstance(w, QTabWidget):
            for i in range(w.count()):
                w.setTabText(i, tr(w.tabText(i)))
        elif isinstance(w, QTreeWidget):
            for i in range(w.columnCount()):
                w.headerItem().setText(i, tr(w.headerItem().text(i)))


def file_kinds(text):
    """The kinds of files for a window that chooses files, in the language of the window."""
    return ";;".join(tr(kind) for kind in text.split(";;"))


def widget_get(w):
    if isinstance(w, QCheckBox):
        return w.isChecked()
    if isinstance(w, QSlider):
        d = _divisor(w)
        return w.value() if d == 1.0 else round(w.value() / d, 4)
    if isinstance(w, (QSpinBox, QDoubleSpinBox)):
        return w.value()
    if isinstance(w, QLineEdit):
        return w.text()
    if isinstance(w, QComboBox):
        if w.property("by_data"):
            return w.currentData() if w.currentData() is not None else w.currentText()
        return w.currentText()
    if isinstance(w, QTimeEdit):
        return QTime(0, 0).secsTo(w.time())
    if isinstance(w, QPushButton):
        return w.property("hex")
    raise TypeError(type(w).__name__)


def widget_set(w, value):
    w.blockSignals(True)
    try:
        if isinstance(w, QCheckBox):
            w.setChecked(bool(value))
        elif isinstance(w, QSlider):
            try:
                w.setValue(int(round(float(value) * _divisor(w))))
            except (TypeError, ValueError):
                pass
        elif isinstance(w, QSpinBox):
            try:
                w.setValue(int(value))
            except (TypeError, ValueError):
                pass
        elif isinstance(w, QDoubleSpinBox):
            try:
                w.setValue(float(value))
            except (TypeError, ValueError):
                pass
        elif isinstance(w, QTimeEdit):           # (a number of seconds)
            try:
                w.setTime(QTime(0, 0).addSecs(max(0, min(86399, int(value)))))
            except (TypeError, ValueError):
                pass
        elif isinstance(w, QLineEdit):
            w.setText(str(value))
        elif isinstance(w, QComboBox):
            if w.property("by_data"):
                i = w.findData(value)
                if i >= 0:
                    w.setCurrentIndex(i)
            elif w.isEditable():
                w.setCurrentText(str(value))
            else:
                i = w.findText(str(value))
                if i >= 0:
                    w.setCurrentIndex(i)
        elif isinstance(w, QPushButton):
            c = _hex_ok(value)
            w.setProperty("hex", c)
            w.setText(c)
            q = QColor(c)                        # how bright the eye sees it (yellow is bright, blue is dark)
            lum = (299 * q.red() + 587 * q.green() + 114 * q.blue()) // 1000
            w.setStyleSheet(f"QPushButton:enabled {{ background-color: {c}; color: {'#000' if lum > 140 else '#fff'}; }}")
    finally:
        w.blockSignals(False)


def widget_signal(w):
    if isinstance(w, QCheckBox):
        return w.toggled
    if isinstance(w, (QSpinBox, QDoubleSpinBox, QSlider)):
        return w.valueChanged
    if isinstance(w, QTimeEdit):
        return w.timeChanged
    if isinstance(w, QLineEdit):
        return w.textChanged
    if isinstance(w, QComboBox):
        return w.currentIndexChanged if w.property("by_data") else w.currentTextChanged
    if isinstance(w, QPushButton):
        return w._cs.changed
    raise TypeError(type(w).__name__)


BINDABLE = (QCheckBox, QSpinBox, QDoubleSpinBox, QTimeEdit, QSlider, QLineEdit, QComboBox, QPushButton)
# Fields of the additional cameras (kept by ffrec as the JSON list "xcams") and microphones ("xmics"):
# cfg_cam2_on / _dev / _res / _fps and cfg_mic2_on / _src / _gain / _delay / _hear (numbers 2 to 4).
EXTRA = {"mic": ("xmics", ("on", "src", "gain", "delay", "hear")), "cam": ("xcams", ("on", "dev", "res", "fps"))}
EXTRA_FIELD = re.compile(r"^cfg_(mic|cam)([2-4])_(on|src|gain|delay|hear|dev|res|fps)$")
MIC_FIELD = re.compile(r"^cfg_mic([2-4])_(on|src|gain|delay|hear)$")


class OpenFilter(QObject):
    """Calls `fn` just before a combo box opens its list (click, F4 or Alt+Down)."""

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self.fn = fn

    def eventFilter(self, obj, ev):
        t = ev.type()
        if t == QEvent.MouseButtonPress or (t == QEvent.KeyPress and (
                ev.key() == Qt.Key_F4 or (ev.key() == Qt.Key_Down and ev.modifiers() & Qt.AltModifier))):
            self.fn()
        return False


CONTROLS = (QPushButton, QToolButton, QComboBox, QLineEdit, QAbstractSpinBox)


def control_height():
    """One height for every button, list and field, in the font of the desktop."""
    return max(w.sizeHint().height() for w in (QPushButton("X"), QToolButton(), QComboBox(), QLineEdit(),
                                               QSpinBox())) + 2


class NameDelegate(QStyledItemDelegate):
    """Rows as tall as a text field; the field to change the text of a row fills it."""
    font = height = None             # (measured once for each font: it takes a millisecond, and a list asks hundreds of times)

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        if self.font != option.font.key():
            self.font, self.height = option.font.key(), control_height()
        return QSize(size.width(), max(size.height(), self.height))

    def updateEditorGeometry(self, editor, option, index):
        editor.setGeometry(option.rect)


class Columns(QObject):
    """The widths of the columns of a table. The mouse changes them, and they are kept in the look of the window under `name`. Until someone
    has changed one they follow the window: every column is as wide as what is in it, and those in `shares` ({column: percent}) get the rest, at least `least` together."""

    def __init__(self, table, host, name, shares, least=240):
        super().__init__(table)
        self.table, self.host, self.name, self.shares, self.least = table, host, name, shares, least
        self.last, self.arranging = table.columnCount() - 1, False           # (the last one takes what is left)
        head = table.header()
        head.setSectionsMovable(False)
        head.setStretchLastSection(True)
        head.setSectionResizeMode(head.ResizeMode.Interactive)
        head.setMinimumSectionSize(40)
        look = host._look().get(name) if hasattr(host, "_look") else None
        ok = isinstance(look, list) and len(look) == self.last and all(isinstance(x, int) and 20 <= x <= 5000 for x in look)
        self.widths = look if ok else None
        self.keep = QTimer(self, singleShot=True, interval=300, timeout=lambda: hasattr(host, "keep_look") and host.keep_look(**{name: self.widths}))
        self.later = QTimer(self, singleShot=True, interval=0, timeout=self.arrange)
        head.sectionResized.connect(self.dragged)
        self.view = table.viewport()
        table.installEventFilter(self)           # it is shown
        self.view.installEventFilter(self)       # it gets another size

    def eventFilter(self, _obj, ev):
        if ev.type() in (QEvent.Show, QEvent.Resize):
            self.later.start()
        return False

    def dragged(self, column, _old, _new):
        if not self.arranging and column < self.last:
            self.widths = [self.table.header().sectionSize(c) for c in range(self.last)]
            self.keep.start()

    def arrange(self):
        table, head, widths = self.table, self.table.header(), self.widths
        self.arranging = True
        if widths is None:
            need = {c: max(table.sizeHintForColumn(c), head.sectionSizeHint(c)) + 12 for c in range(self.last + 1) if c not in self.shares}
            need[self.last] = max(need[self.last], head.defaultSectionSize())          # (Qt does not make the last one narrower)
            rest = max(self.least, self.view.width() - sum(need.values()))
            widths = [rest * self.shares[c] // 100 if c in self.shares else need[c] for c in range(self.last)]
        for column, width in enumerate(widths):
            if head.sectionSize(column) != width:
                head.resizeSection(column, width)
        self.arranging = False


def set_arrow(btn, menu, half=False):
    """The menu behind the arrow of this button; None: the arrow is gray and opens nothing. half: only the arrow can be used."""
    now = (menu is None, bool(half))
    if (btn.property("empty"), bool(btn.property("half"))) != now:
        btn.setMenu(menu)
        btn.setProperty("empty", now[0])
        btn.setProperty("half", now[1])
        btn.style().unpolish(btn)
        btn.style().polish(btn)


def button_width(b):
    """The width `b` needs, also for the other texts it can have (its property `texts`)."""
    width, texts = b.sizeHint().width(), b.property("texts")
    if texts:
        fm = b.fontMetrics()
        width += max(fm.horizontalAdvance(t) for t in texts) - fm.horizontalAdvance(b.text()) + 1        # (+ 1: widths are rounded)
    return width


def even_out(root, height=None):
    """Controls of one group get the same size, whatever their text or symbols need: one height
    everywhere; one width for the buttons of a row, and for the short lists and number boxes of a group
    (the ones in a layout named row_... with a spacer). Fields that stretch (the numbered rows row_cam1 to
    row_cam4, and grid_pictures) only need the same smallest width: a wider one would take from the others."""
    height = height or control_height()
    widgets = root.findChildren(QWidget)
    for w in widgets:
        inner = isinstance(w.parentWidget(), (QComboBox, QAbstractSpinBox))
        if isinstance(w, CONTROLS) and not inner and w.minimumWidth() != w.maximumWidth():
            w.setFixedHeight(height)
    fields, stretched = {}, {}
    # (never through QLayout.itemAt: PySide can give back a wrong object for an item, and crash)
    for lay in root.findChildren(QLayout):
        box = lay.parentWidget()
        row = [w for w in widgets if w.parentWidget() is box and lay.indexOf(w) >= 0]
        if isinstance(lay, QHBoxLayout):
            btns = [w for w in row if isinstance(w, QPushButton) or isinstance(w, QToolButton) and w.popupMode() == QToolButton.MenuButtonPopup]
            for w in [b for b in btns if b.property("own_width")]:      # (a long text that must not make the others wide)
                btns.remove(w)
                w.setMinimumWidth(button_width(w))
            for w in btns:
                w.setMinimumWidth(max(button_width(b) for b in btns))
        inside = [x for x in lay.children() if isinstance(x, QLayout)]
        if lay.objectName().startswith("row_") and lay.count() > len(row) + len(inside):     # it has a spacer
            fields.setdefault(box, []).extend(w for w in row if isinstance(w, (QComboBox, QAbstractSpinBox)))
        elif re.fullmatch(r"row_cam\d|grid_pictures", lay.objectName()):
            name = lay.objectName().rstrip("0123456789")
            for w in row:                    # (row_cam: its number boxes are narrower, "1920x1080 (original)" needs the room)
                if isinstance(w, CONTROLS):
                    stretched.setdefault((name, name == "row_cam" and isinstance(w, QAbstractSpinBox)), []).append(w)
    for group in stretched.values():
        width = max((w.minimumSizeHint().width() for w in group), default=0)
        for w in group:
            w.setMinimumWidth(width)
    for group in fields.values():
        if len(group) > 1:
            for w in group:
                if isinstance(w, QComboBox):               # measured again: the list was filled after loading
                    w.setSizeAdjustPolicy(QComboBox.AdjustToContents)
            width = max(w.sizeHint().width() for w in group)
            for w in group:
                w.setMinimumWidth(width)
    for lay in root.findChildren(QLayout):       # what is hidden does not tell its layout that it has another size now
        lay.invalidate()


class TabScroll(QScrollArea):
    """Holds the content of a tab: when the window is too low for it, the tab scrolls (instead of Qt
    squeezing the rows into each other). The window does not get narrower than the content, up to MAX_WIDTH."""
    MAX_WIDTH = 1000

    def __init__(self, content):
        super().__init__()
        self.setFrameShape(QFrame.NoFrame)
        self.setWidgetResizable(True)
        self.setWidget(content)

    def keep_room(self):
        """The place of the scroll bar stays free while there is nothing to scroll: the content is always equally wide."""
        bar = self.verticalScrollBar()
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        bar.rangeChanged.connect(lambda low, high: bar.setEnabled(high > low))
        bar.setEnabled(bar.maximum() > bar.minimum())       # (disabled, it is not drawn: style.py)

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.LayoutRequest and obj is self.widget():
            self.updateGeometry()            # something was shown or hidden: the window may need to be wider now
        return super().eventFilter(obj, ev)

    def minimumSizeHint(self):
        bar = self.verticalScrollBar().sizeHint().width()
        return QSize(min(self.MAX_WIDTH, self.widget().minimumSizeHint().width() + bar), 120)

    def sizeHint(self):
        return self.widget().sizeHint().expandedTo(self.minimumSizeHint())


class WheelGuard(QObject):
    """The wheel scrolls the tab; it changes a list, number or slider only after that was clicked."""

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Wheel and not obj.hasFocus() and not obj.property("any_wheel"):
            ev.ignore()                      # Qt then gives it to the scrolling tab
            return True
        return False


def guard_wheel(root):
    if getattr(root, "wheel_guard", None) is None:
        root.wheel_guard = WheelGuard(root)
    for w in root.findChildren(QWidget):
        if isinstance(w, (QComboBox, QAbstractSpinBox, QSlider)):
            w.setFocusPolicy(Qt.StrongFocus)
            w.installEventFilter(root.wheel_guard)


def make_scrollable(page):
    """Every tab of `page` (or the page itself when it has no tabs inside) gets a TabScroll."""
    inner = page.widget.findChildren(QTabWidget)
    for tabs in inner:
        for i in range(tabs.count()):
            content, title = tabs.widget(i), tabs.tabText(i)
            tabs.removeTab(i)
            tabs.insertTab(i, TabScroll(content), title)
            content.show()
        tabs.setCurrentIndex(0)
    if not inner and not page.widget.findChildren(QScrollArea):
        page.widget = TabScroll(page.widget)
    guard_wheel(page.widget)


def least_width(w):
    """How narrow this widget can be when it is shown, also while it is hidden."""
    for one in [w] + w.findChildren(QWidget):
        one.ensurePolished()                     # (the style sheet makes buttons and lists wider)
    return w.minimumSizeHint().width()


def is_collapsible(box):
    """Every group can be closed, except when its property "collapsible" (in the .ui file) is false."""
    return box.property("collapsible") is not False


class FoldButton(QPushButton):
    """The title of a group. A text that does not fit ends with "…"."""

    def paintEvent(self, _ev):
        opt = QStyleOptionButton()
        self.initStyleOption(opt)
        opt.text = self.fontMetrics().elidedText(opt.text, Qt.ElideRight, self.width() - self.iconSize().width() - 22)
        QStylePainter(self).drawControl(QStyle.CE_PushButton, opt)


def dress_group(box):
    """Give this group box the title of ffrec, inside the frame. A click on it shows or hides what is in the group, when that is allowed (see
    is_collapsible): otherwise its arrow is gray. Returns the title, a button that is checked while the group is open."""
    head, body = FoldButton(), QWidget()
    head.setObjectName("fold_" + box.objectName().removeprefix("grp_"))
    head.setProperty("fold", True)
    box.setProperty("dressed", True)
    head.setCheckable(True)
    head.setChecked(True)
    head.setFocusPolicy(Qt.TabFocus)             # (a click does not leave it marked)
    if not is_collapsible(box):
        head.setProperty("fixed", True)
        head.setEnabled(False)
    body.setLayout(box.layout())                 # (what is in it moves along)
    margins = body.layout().contentsMargins()
    margins.setTop(2)
    body.layout().setContentsMargins(margins)
    head.title, head.holds, head.says = box.title(), "", ""        # (what it says after its name while it is closed, and while it is open)
    box.setTitle("")
    col = QVBoxLayout(box)
    col.setContentsMargins(0, 0, 0, 0)
    col.setSpacing(0)
    col.addWidget(head)
    col.addWidget(body)

    def tell():                                  # a closed group says what is in it, see tell_fold
        head.setAccessibleName(head.title)
        more = head.says if head.isChecked() else head.holds
        text = f"{head.title}: {more}" if more else head.title
        head.setText(text.replace("&", "&&"))
        head.setToolTip(text if len(text) > 60 else "")
        head.keep_width()

    def rename(title):
        head.title = title
        tell()
    head.tell, head.rename = tell, rename

    def keep_width():                            # closed, it is as wide as when it is open, and what the title says makes nothing wider
        write = head.fontMetrics().horizontalAdvance
        name = least_width(head) - write(head.text().replace("&&", "&")) + write(head.title)     # (without what a closed group says)
        width = 0 if head.isChecked() and not head.says else max(name, least_width(body)) + box.width() - box.contentsRect().width()
        if box.minimumWidth() != width:
            box.setMinimumWidth(width)
    head.keep_width = keep_width
    tell()
    head.toggled.connect(lambda on: (body.setVisible(on), tell()))
    return head


# the fields of what a system cannot do (LACKS in systems/): they are not shown there
ABSENT = {"tray": ("cfg_tray_hide",), "system sound": ("cfg_audio_sys",), "VAAPI": ("cfg_lowpower", "label_vaapi", "cfg_vaapi_device"),
          "virtual webcam": ("cfg_vcam_on", "cfg_vcam_dev", "lbl_vcam")}


class UiPage(QObject):
    """A .ui file, loaded. The part every tab shares: reading the file, finding widgets by their
    object name, connecting btn_<name> / chk_<name> to on_<name>(), and saying things in labels."""

    def __init__(self, core, ui_path, parent=None):
        super().__init__(parent)
        self.core = core
        self.ui_path = Path(ui_path)
        self.problems = []           # things wrong in the .ui file, shown to whoever edits it
        self.widget = self._load()
        boxes = [b for b in self.widget.findChildren(QGroupBox) if b.layout()]
        self.heads = {b.objectName(): dress_group(b) for b in boxes}             # the titles of all groups
        self.folds = {b.objectName(): self.heads[b.objectName()] for b in boxes if is_collapsible(b)}        # and of those that can be closed
        self.w = {o.objectName(): o for o in self.widget.findChildren(QWidget) if o.objectName()}
        self.absent = {n for what in core.LACKS for n in ABSENT.get(what, ()) if n in self.w}
        if "cfg_vcam_on" in self.absent and "btn_rescan" in self.w:
            self.absent.add("btn_rescan")        # (the one beside it)
        for name in self.absent:
            self.w[name].hide()

    def _load(self):
        f = QFile(str(self.ui_path))
        if not f.open(QFile.ReadOnly):
            raise RuntimeError(f"cannot open {self.ui_path}")
        loader = Loader()
        w = loader.load(f)
        f.close()
        if w is None:
            raise RuntimeError(loader.errorString() or "the .ui file could not be read")
        translate_widgets(w)
        return w

    def get(self, name):
        return self.w.get(name)

    def enable(self, name, on):
        wd = self.get(name)
        if wd is not None:
            wd.setEnabled(bool(on))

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
            lab.setText(tr(text))
            lab.setVisible(bool(text) and name not in self.absent)     # an empty note takes no room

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


class SettingsPage(UiPage):
    """A tab that shows settings. `cfg` is the dict of settings shared by all the tabs of the window;
    widgets named cfg_<setting> read from it and write to it. The extra microphones 2 to 4 (kept by
    ffrec as one JSON list, "xmics") are cfg_mic<N>_on / _src / _gain / _delay. A slider's value is
    shown in the label val_<setting> (as a percentage)."""

    changed = Signal()               # a value was changed on this tab
    WHOLE = "Whole video (the complete layout)"

    def __init__(self, core, cfg, preset, ui_path, parent=None):
        super().__init__(core, ui_path, parent)
        self.cfg, self.preset = cfg, preset
        self.bound = {}              # setting (or micN_field) -> widget
        if getattr(self, "host", None) is not None:
            self.host.building = self          # the recording code may need a setting before the first tab is ready (host.py)
        self._bind()
        self._fill()

    def _bind(self):
        for name, wd in sorted(self.w.items()):
            if not name.startswith("cfg_"):
                continue
            key = name[4:]
            m = EXTRA_FIELD.match(name)
            if not (key in self.core.DEFAULTS or (m and m.group(3) in EXTRA[m.group(1)][1])):
                self.problems.append(f"{name}: ffrec has no setting called '{key}'")
            elif not isinstance(wd, BINDABLE):
                self.problems.append(f"{name}: a {type(wd).__name__} cannot hold a setting (use a line "
                                     "edit, check box, spin box, slider or combo box)")
            else:
                if isinstance(wd, QPushButton):
                    attach_colour(wd)
                self.bound[key] = wd
        self.bind_actions()

    def any_sound(self):
        """Is at least one microphone, the system sound or the background audio recorded?"""
        return bool(self.cfg.get("audio") or self.cfg.get("monitor") or any(r["on"] for r in self.extras("mic")) or self.cfg.get("bg_on"))

    # ---- the additional cameras and microphones live inside cfg["xcams"] / cfg["xmics"]
    def extra_defaults(self, kind):
        if kind == "mic":
            return {"on": False, "src": self.core.DEFAULT_MIC, "gain": 100, "delay": 0, "hear": False}
        return {"on": False, "dev": "", "res": self.core.AUTO, "fps": self.core.AUTO}

    def extras(self, kind):
        """The three additional cameras or microphones: a list of three dicts."""
        key = EXTRA[kind][0]
        raw = self.cfg.get(key, "[]")
        try:
            data = json.loads(raw) if isinstance(raw, str) else list(raw or [])
        except ValueError:
            data = []
        data = [d if isinstance(d, dict) else {} for d in data][:3]
        while len(data) < 3:
            data.append({})
        return [{**self.extra_defaults(kind), **d} for d in data]

    def _xmics(self):
        return self.extras("mic")

    def camera_ids(self):
        """The cameras in use: 0 (Camera 1) and the additional cameras (1..3), those that are ticked."""
        return ([0] if self.cfg.get("cam1_on", True) else []) + [i + 1 for i, r in enumerate(self.extras("cam")) if r["on"]]

    def camera_source(self, i):
        """What camera i is, as the lists call it."""
        return self.cfg.get("device", "") if i == 0 else self.extras("cam")[i - 1]["dev"]

    def camera_label(self, i):
        return f"Camera {i + 1} – {self.core.plain_camera(self.camera_source(i))}"

    def mic_ids(self):
        """The microphones in use: 0 (Microphone 1) and the additional ones (1..3), those that are ticked."""
        return ([0] if self.cfg.get("audio") else []) + [i + 1 for i, r in enumerate(self.extras("mic")) if r["on"]]

    def mic_name(self, i):
        if i == "bg":
            return str(self.cfg.get("bg_src", "")).removeprefix("url:")
        return self.cfg.get("asource", "") if i == 0 else self.extras("mic")[i - 1]["src"]

    def cameras_of_mic(self, i):
        """The cameras in use whose Sound (Video tab) has microphone i: that one, or a mix of the selected microphones."""
        want = ("mix", "mics", "mic" if i == 0 else f"x{i - 1}")
        return [c for c in self.camera_ids() if self.core.AUDIO_KEYMAP.get(self.cfg.get(f"aud{c + 1}")) in want]

    def bg_choices(self):
        """What can be the background audio: the audio files and video files of Other Sources, and the sound of the background video when
        there is one. A choice that is no longer there stays in the list, and bg_note says why it cannot be used."""
        core, now = self.core, str(self.cfg.get("bg_src") or "")
        items = sorted((x for x in core.load_custom_inputs() if not core.is_network(x["url"])), key=lambda x: (not core.is_audio_file(x["url"]), core.natural_key(x["label"])))
        names = [x["label"] for x in items]
        clip = os.path.expanduser(str(self.cfg.get("bg_image") or "").strip())
        if now == core.BG_CLIP or (self.cfg.get("layout") == core.LAYOUT_BG and clip and not (core.media_info("url:" + clip) or {"still": True})["still"]):
            names.append(core.BG_CLIP)
        return names + ([now] if now and now not in names else [])

    def bg_note(self):
        """Why the background audio cannot be heard, or ""."""
        if not self.cfg.get("bg_on"):
            return ""
        return self.core.bg_sound(self.cfg.get("bg_src"), self.cfg.get("layout"), self.cfg.get("bg_image"))[1]

    def mic_label(self, i):
        return ("Background audio" if i == "bg" else f"Microphone {i + 1}") + f" – {self.mic_name(i)}"

    # ---- the groups that can be closed (dress_group)
    def remember_folds(self):
        """Every preset has its own list of closed groups. Until someone closes or opens a group in it, those with the property "collapsed" (in
        the .ui file) start closed, except one that is in use: its "Use" is ticked."""
        closed = self.cfg.get("folded")
        for name, head in self.folds.items():
            box = head.parentWidget()
            used = any(re.fullmatch(r"cfg_\w+_on", c.objectName()) and c.isChecked() for c in box.findChildren(QCheckBox))
            head.setChecked(name not in closed if isinstance(closed, list) else not box.property("collapsed") or used)
            head.toggled.connect(lambda _on: self.keep_folds())

    def keep_folds(self):
        """The state of the groups of all tabs, as it is now."""
        host, old = getattr(self, "host", None), self.cfg.get("folded")
        pages = [pg for pg in (host.settings_pages() if hasattr(host, "settings_pages") else []) if pg is not self] + [self]
        folds = {n: h for pg in pages for n, h in pg.folds.items()}
        self.cfg["folded"] = [n for n in old or [] if n not in folds] + [n for n, h in folds.items() if not h.isChecked()]

    def tell_fold(self, name, used, what, users=()):
        """What the title of this group says while it is closed. `users`: the cameras that use it, also named while it is open."""
        head = self.folds.get(name)
        if head is not None:
            head.holds = (self.core.shorten(tr(what or ""), 50) or tr("nothing chosen")) if used else tr("not used")
            cams = ", ".join(tr(self.camera_label(i)) for i in users) if used else ""
            head.says = tr("used by {}", cams) if cams else ""
            if cams:
                head.holds += " → " + cams
            head.tell()

    def get_setting(self, key):
        m = re.match(r"^(mic|cam)([2-4])_(\w+)$", key)
        if m:
            return self.extras(m.group(1))[int(m.group(2)) - 2][m.group(3)]
        return self.cfg.get(key, self.core.DEFAULTS[key])

    def put_setting(self, key, value):
        m = re.match(r"^(mic|cam)([2-4])_(\w+)$", key)
        if m:
            data = self.extras(m.group(1))
            data[int(m.group(2)) - 2][m.group(3)] = value
            self.cfg[EXTRA[m.group(1)][0]] = json.dumps(data)
        else:
            self.cfg[key] = value

    # ---- widgets <-> cfg
    def _fill(self):
        """Values into the widgets, then connect the change signals."""
        self.choices()
        for key, wd in self.bound.items():
            widget_set(wd, self.get_setting(key))
            widget_signal(wd).connect(lambda *_a, k=key: self._changed(k))
        self.after_fill()
        self.refresh()

    def choices(self):
        """Lists that come from ffrec, not from the .ui file (before the values are set)."""

    def after_fill(self):
        """Things to do once the widgets hold their values."""

    def _changed(self, key):
        wd = self.bound[key]
        if isinstance(wd, QSlider):                  # steps of the slider's single step (5 %)
            step = max(1, wd.singleStep())
            snapped = int(round(wd.value() / step) * step)
            if snapped != wd.value():
                wd.blockSignals(True)
                wd.setValue(snapped)
                wd.blockSignals(False)
        self.put_setting(key, widget_get(wd))
        self.on_changed(key)
        self.refresh()
        self.changed.emit()

    def on_changed(self, key):
        """Hook: what else has to follow when `key` was changed on this tab."""

    def set_value(self, key, value):
        """The program (not the person) sets a setting: the widget and the cfg, and the same follow-up
        as for a change made by hand."""
        self.put_setting(key, value)
        wd = self.bound.get(key)
        if wd is not None:
            widget_set(wd, value)
        self.on_changed(key)
        self.refresh()
        self.changed.emit()

    def collect(self):
        """The settings as the widgets hold them now."""
        for key, wd in self.bound.items():
            self.put_setting(key, widget_get(wd))
        return self.cfg

    def changes(self):
        """What this tab writes into a preset: {setting: value}."""
        self.collect()
        out = {k: self.cfg[k] for k in self.bound if k in self.core.DEFAULTS}
        for k in self.bound:
            m = re.match(r"^(mic|cam)([2-4])_", k)
            if m:
                out[EXTRA[m.group(1)][0]] = self.cfg[EXTRA[m.group(1)][0]]
        return out

    def refresh(self):
        for key, wd in self.bound.items():
            if isinstance(wd, QSlider):
                fmt = wd.property("format")
                d = _divisor(wd)
                val = widget_get(wd)
                try:
                    txt = (fmt or ("{}%" if d == 1.0 else "{:g}")).format(val)
                except (ValueError, IndexError, KeyError):
                    txt = str(val)
                lab = self.get("val_" + key)
                if isinstance(lab, QLabel) and wd.isHidden():
                    lab.setText(tr(regional(txt)))       # (shown and hidden again, it would make everything around it jump)
                else:
                    self.say("val_" + key, regional(txt))

    def reload_from_cfg(self):
        """Show the values of the shared settings again (after Revert)."""
        for key, wd in self.bound.items():
            widget_set(wd, self.get_setting(key))
        self.refresh()

    def save(self):
        """Write the settings of this tab into the current preset of ffrec's presets file. Other
        settings of the preset (and other presets) are left as they are."""
        store = self.core.load_store()
        preset = self.preset if self.preset in store["presets"] else store["current"]
        store["presets"][preset].update(self.changes())
        self.core.save_store(store)
        return preset


