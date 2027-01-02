"""The flat look of the Qt window: light colours, and a dark set that is used when
the desktop is dark. Everything is one style sheet over Qt's own Fusion style; no extra packages.
Fonts are left alone, so the desktop's font is used."""
import atexit
import shutil
import tempfile
from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPalette, QPen, QPolygonF
from PySide6.QtWidgets import QAbstractButton, QApplication, QCheckBox, QRadioButton

LIGHT = {"bg": "#f4f5f7", "field": "#ffffff", "stripe": "#eaeef4", "border": "#d5d9e0", "text": "#1f2328", "muted": "#6b7280",
         "bar": "#e9ebef", "btn": "#e6e8ec", "hover": "#d9dce2", "pressed": "#cbd0d8",
         "accent": "#2563eb", "accent_hover": "#1d4ed8", "accent_pressed": "#1e40af", "accent_off": "#a9c1f5",
         "danger": "#dc2626", "danger_hover": "#b91c1c", "danger_pressed": "#991b1b", "danger_off": "#f2aaaa", "flash": "#ffc04d", "on_flash": "#1f2328",
         "camera": "#dfe2e7", "paused_camera": "#f5d34f", "paused": "#ffe680", "on_paused": "#1f2328",
         "off": "#eceef1", "off_text": "#9aa1ab", "thumb": "#c4c9d1", "thumb_hover": "#a9afb9", "link": "#2563eb",
         "on_off": "#ffffff",
         "log_error": "#c81e1e", "log_warning": "#b85c00", "log_command": "#15803d", "log_tool": "#2b5fa8"}
DARK = {"bg": "#1e2126", "field": "#282c33", "stripe": "#323842", "border": "#3d434d", "text": "#e6e8eb", "muted": "#9aa3af",
        "bar": "#16181c", "btn": "#343a43", "hover": "#404752", "pressed": "#4b5360",
        "accent": "#2563eb", "accent_hover": "#3b76f0", "accent_pressed": "#1e40af", "accent_off": "#28406f",
        "danger": "#dc2626", "danger_hover": "#e54848", "danger_pressed": "#991b1b", "danger_off": "#5c2b2d", "flash": "#ffc04d", "on_flash": "#1f2328",
         "camera": "#3a414b", "paused_camera": "#c9a52c", "paused": "#e3bf3f", "on_paused": "#1f2328",
        "off": "#24282e", "off_text": "#6d7580", "thumb": "#4b5360", "thumb_hover": "#5f6876", "link": "#7aa7ff",
        "on_off": "#8f98a5",
        "log_error": "#ff7b72", "log_warning": "#f0a54a", "log_command": "#6fcf8a", "log_tool": "#86b5f5"}

SHEET = """
QMainWindow, QDialog { background: @bg@; }
QToolTip { background: @field@; color: @text@; border: 1px solid @border@; padding: 3px; }

QFrame#preset_bar, QFrame#status_bar, QFrame#nav_bar { background: @bar@; border: none; }
QLabel#lbl_preset { font-weight: bold; }
QLabel#lbl_saved, QLabel#lbl_version { color: @muted@; }

QPushButton, QToolButton { background: @btn@; color: @text@; border: none; border-radius: 4px; padding: 5px 12px; }
QToolButton { padding: 5px 6px; }
QToolButton::menu-indicator { image: none; }
QPushButton::menu-indicator { image: url(@icons@/down.png); width: 10px; height: 10px; subcontrol-origin: border; subcontrol-position: center right; right: 7px; }
QPushButton::menu-indicator:disabled { image: url(@icons@/down_off.png); }
QToolButton[popupMode="1"] { padding: 6px 34px 4px 12px; }
QToolButton::menu-button { border: none; border-left: 1px solid @thumb@; width: 22px; border-top-right-radius: 4px; border-bottom-right-radius: 4px; }
QToolButton[empty="false"]::menu-button:hover { background: @pressed@; }
QToolButton::menu-arrow { image: url(@icons@/down.png); width: 10px; height: 10px; }
QToolButton::menu-arrow:disabled, QToolButton[empty="true"]::menu-arrow { image: url(@icons@/down_off.png); }
QPushButton:hover, QToolButton:hover { background: @hover@; }
QPushButton:pressed, QToolButton:pressed { background: @pressed@; }
QPushButton, QToolButton { outline: none; }
QPushButton[by_key="true"]:focus, QToolButton[by_key="true"]:focus { background: @hover@; }
QToolButton#btn_speaker { background: transparent; padding: 2px 4px; }
QToolButton#btn_speaker:hover, QToolButton#btn_speaker[by_key="true"]:focus { background: @btn@; }
QToolButton#btn_speaker:disabled { background: transparent; }
QPushButton:disabled, QToolButton:disabled, QToolButton[half="true"], QToolButton[half="true"]:hover, QToolButton[half="true"]:pressed { background: @off@; color: @off_text@; }
QToolButton#btn_start { background: @accent@; color: white; font-weight: bold; }
QToolButton#btn_start:hover, QToolButton#btn_start[by_key="true"]:focus { background: @accent_hover@; }
QToolButton#btn_start:pressed { background: @accent_pressed@; }
QToolButton#btn_start:disabled { background: @accent_off@; color: @on_off@; }
QToolButton#btn_start[recording="true"] { background: @danger@; color: white; font-weight: bold; }
QToolButton#btn_start[recording="true"]:hover, QToolButton#btn_start[recording="true"][by_key="true"]:focus { background: @danger_hover@; }
QToolButton#btn_start[recording="true"]:pressed { background: @danger_pressed@; }
QToolButton#btn_start[recording="true"]:disabled { background: @danger_off@; color: @on_off@; }
QToolButton#btn_start[flash="true"], QToolButton#btn_start[flash="true"]:hover { background: @flash@; color: @on_flash@; }
QToolButton#btn_start::menu-button { border-left: 1px solid rgba(255, 255, 255, 90); }
QToolButton#btn_start[empty="false"]::menu-button:hover { background: rgba(0, 0, 0, 50); }
QToolButton#btn_start::menu-arrow { image: url(@icons@/down_white.png); }
QTimeEdit#cfg_rec_limit { border-top-right-radius: 0; border-bottom-right-radius: 0; }
QPushButton#btn_rec_times { padding: 0; min-width: 22px; max-width: 22px; border: 1px solid @border@; border-left: none; border-top-left-radius: 0; border-bottom-left-radius: 0; }
QPushButton#btn_rec_times::menu-indicator { subcontrol-position: center; right: 0; }
QPushButton[swatch="true"] { border: 1px solid @border@; }
QPushButton[swatch="true"][by_key="true"]:focus { border: 1px solid @text@; }
QPushButton[place="true"], QPushButton[place="true"]:focus { padding: 0; border: 1px solid @border@; border-radius: 3px; }

QLineEdit, QComboBox, QAbstractSpinBox { background: @field@; color: @text@; border: 1px solid @border@;
    border-radius: 4px; padding: 3px 6px; selection-background-color: @accent@; selection-color: white; }
QLineEdit:focus, QComboBox:focus, QAbstractSpinBox:focus { border-color: @accent@; }
QLineEdit:disabled, QComboBox:disabled, QAbstractSpinBox:disabled { background: @off@; color: @off_text@; }
QComboBox QLineEdit, QAbstractSpinBox QLineEdit { border: none; padding: 0; background: transparent; }
QListView > QWidget > QLineEdit, QTreeView > QWidget > QLineEdit { border-radius: 0; padding: 0 4px; }
QComboBox::drop-down { border: none; width: 22px; }
QComboBox::down-arrow { image: url(@icons@/down.png); width: 10px; height: 10px; }
QComboBox::down-arrow:disabled { image: url(@icons@/down_off.png); }
QComboBox QAbstractItemView { background: @field@; color: @text@; border: 1px solid @border@; outline: none;
    selection-background-color: @accent@; selection-color: white; }
QAbstractSpinBox { padding-right: 20px; }
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button { border: none; width: 18px; background: transparent; }
QAbstractSpinBox::up-button { subcontrol-origin: border; subcontrol-position: top right; margin: 1px 1px 0 0; }
QAbstractSpinBox::down-button { subcontrol-origin: border; subcontrol-position: bottom right; margin: 0 1px 1px 0; }
QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover { background: @btn@; }
QAbstractSpinBox::up-arrow { image: url(@icons@/up.png); width: 8px; height: 8px; }
QAbstractSpinBox::down-arrow { image: url(@icons@/down.png); width: 8px; height: 8px; }
QAbstractSpinBox::up-arrow:disabled { image: url(@icons@/up_off.png); }
QAbstractSpinBox::down-arrow:disabled { image: url(@icons@/down_off.png); }

QCheckBox, QRadioButton { spacing: 7px; }
QCheckBox:disabled, QRadioButton:disabled { color: @off_text@; }
QCheckBox::indicator, QListView::indicator { width: 14px; height: 14px; border: 1px solid @thumb_hover@; border-radius: 3px; background: @field@; }
QRadioButton::indicator { width: 14px; height: 14px; border: 1px solid @thumb_hover@; border-radius: 8px; background: @field@; }
QCheckBox::indicator:hover, QRadioButton::indicator:hover, QCheckBox:focus::indicator, QRadioButton:focus::indicator { border-color: @accent@; }
QCheckBox::indicator:checked, QListView::indicator:checked { background: @accent@; border-color: @accent@; image: url(@icons@/check.png); }
QRadioButton::indicator:checked { background: @accent@; border-color: @accent@; image: url(@icons@/dot.png); }
QCheckBox::indicator:disabled, QRadioButton::indicator:disabled { background: @off@; border-color: @border@; }
QCheckBox::indicator:checked:disabled, QRadioButton::indicator:checked:disabled { background: @thumb@; border-color: @thumb@; }

QSlider { min-height: 20px; }
QSlider::groove:horizontal { height: 4px; border-radius: 2px; background: @border@; }
QSlider::sub-page:horizontal { border-radius: 2px; background: @accent@; }
QSlider::handle:horizontal { width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; background: @accent@; }
QSlider::handle:horizontal:hover, QSlider::handle:horizontal:focus { background: @accent_hover@; }
QSlider::sub-page:horizontal:disabled { background: @thumb@; }
QSlider::handle:horizontal:disabled { background: @thumb_hover@; }

QTabWidget::pane { border: none; border-top: 1px solid @border@; }
QTabWidget#main_tabs::pane { border: none; }
QTabBar { background: transparent; }
QTabBar::tab { background: transparent; color: @muted@; border: none; border-bottom: 2px solid transparent; padding: 7px 14px; }
QTabBar::tab:hover { color: @text@; background: @btn@; }
QTabBar::tab:selected { color: @link@; border-bottom: 2px solid @accent@; }

QGroupBox { border: 1px solid @border@; border-radius: 5px; margin-top: 1.4em; padding-top: 2px; }
QGroupBox::title { subcontrol-origin: margin; subcontrol-position: top left; left: 2px; color: @muted@; }
QFrame[paused="true"] { background: @paused@; border: none; border-radius: 4px; }
QFrame[paused="true"] QLabel { background: transparent; color: @on_paused@; }
QLabel#label_feed1, QLabel#label_feed2, QLabel#label_feed3, QLabel#label_feed4 { background: @camera@; border-radius: 4px; padding: 0 5px; }
QFrame[paused="true"] QLabel#label_feed1, QFrame[paused="true"] QLabel#label_feed2, QFrame[paused="true"] QLabel#label_feed3, QFrame[paused="true"] QLabel#label_feed4 { background: @paused_camera@; }
QGroupBox[dressed="true"] { margin-top: 0; padding-top: 0; }
QPushButton[fold="true"] { background: transparent; text-align: left; padding: 5px 7px; icon: url(@icons@/right.png); }
QPushButton[fold="true"]:checked { icon: url(@icons@/down.png); }
QPushButton[fixed="true"]:disabled { background: transparent; color: @text@; icon: url(@icons@/down_off.png); }
QPushButton[fold="true"]:hover, QPushButton[fold="true"]:focus { background: @btn@; border: none; padding: 5px 7px; }

QListView, QTreeView, QPlainTextEdit { background: @field@; color: @text@; border: 1px solid @border@; border-radius: 4px; outline: none; }
QTreeView { alternate-background-color: @stripe@; }
QListView::item { padding: 3px; }
QListView::item:selected, QTreeView::item:selected { background: @accent@; color: white; }
QHeaderView::section { background: @bar@; color: @muted@; border: none; border-right: 1px solid @border@; padding: 5px 3px; }
QMenu { background: @field@; color: @text@; border: 1px solid @border@; padding: 4px; }
QMenu::item { padding: 5px 22px 5px 12px; border-radius: 3px; }
QMenu::item:selected { background: @accent@; color: white; }
QMenu::item:disabled { color: @off_text@; }
QMenu[boxes="true"]::item { padding-left: 30px; }
QMenu[boxes="true"]::indicator { width: 14px; height: 14px; left: 8px; border: 1px solid @thumb_hover@; border-radius: 3px; background: @field@; }
QMenu[boxes="true"]::indicator:exclusive { border-radius: 8px; }
QMenu[boxes="true"]::indicator:checked { background: @accent@; border-color: @accent@; image: url(@icons@/check.png); }
QMenu[boxes="true"]::indicator:exclusive:checked { image: url(@icons@/dot.png); }
QMenu[boxes="true"]::indicator:checked:selected { border-color: white; }
QMenu[boxes="true"]::indicator:disabled { background: @off@; border-color: @border@; }
QMenu[boxes="true"]::indicator:checked:disabled { background: @thumb@; border-color: @thumb@; }
QMenu::right-arrow { image: url(@icons@/right.png); width: 9px; height: 9px; }

QSplitter::handle:horizontal { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 transparent,
    stop:0.42 transparent, stop:0.43 @border@, stop:0.57 @border@, stop:0.58 transparent, stop:1 transparent); }
QSplitter::handle:horizontal:hover { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 transparent,
    stop:0.42 transparent, stop:0.43 @accent@, stop:0.57 @accent@, stop:0.58 transparent, stop:1 transparent); }

QScrollArea { border: none; background: transparent; }
QScrollArea > QWidget > QWidget { background: transparent; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 0; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 0; }
QScrollBar::handle { background: @thumb@; border-radius: 4px; margin: 1px; min-height: 24px; min-width: 24px; }
QScrollBar::handle:hover { background: @thumb_hover@; }
QScrollBar::handle:disabled { background: transparent; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
"""

_icons = None


def _icon_dir():
    global _icons
    if _icons is None:
        _icons = Path(tempfile.mkdtemp(prefix="ffrec-qt-icons-"))
        atexit.register(shutil.rmtree, str(_icons), True)
    return _icons


def _draw(path, points, colour, dot=False, fill=False):
    """One small symbol, in the normal and the double size (for scaled desktops)."""
    for size, suffix in ((16, ""), (32, "@2x")):
        img = QImage(size, size, QImage.Format_ARGB32_Premultiplied)
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        if dot:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(colour))
            p.drawEllipse(QPointF(size / 2, size / 2), size * 0.22, size * 0.22)
        else:
            p.setPen(QPen(QColor(colour), size * (0.08 if fill else 0.14), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            shape = QPolygonF([QPointF(x * size, y * size) for x, y in points])
            if fill:
                p.setBrush(QColor(colour))
                p.drawPolygon(shape)
            else:
                p.drawPolyline(shape)
        p.end()
        img.save(str(path.with_name(path.stem + suffix + ".png")))


def sheet(dark):
    colours = DARK if dark else LIGHT
    d = _icon_dir() / ("dark" if dark else "light")
    if not d.exists():
        d.mkdir()
        down, up = ((.2, .35), (.5, .65), (.8, .35)), ((.2, .65), (.5, .35), (.8, .65))
        for name, pts in (("down", down), ("up", up)):
            _draw(d / f"{name}.png", pts, colours["muted"])
            _draw(d / f"{name}_off.png", pts, colours["thumb"])
        _draw(d / "down_white.png", down, "#ffffff")
        _draw(d / "right.png", ((.35, .2), (.65, .5), (.35, .8)), colours["muted"])
        _draw(d / "check.png", ((.2, .52), (.42, .74), (.8, .28)), "#ffffff")
        _draw(d / "dot.png", (), "#ffffff", dot=True)
    text = SHEET.replace("@icons@", d.as_posix())
    for key, value in colours.items():
        text = text.replace(f"@{key}@", value)
    return text


def palette(dark):
    """The same colours for what a style sheet does not reach (plain labels, dialogs of Qt)."""
    c = DARK if dark else LIGHT
    pal = QPalette()
    for role, key in ((QPalette.Window, "bg"), (QPalette.WindowText, "text"), (QPalette.Base, "field"),
                      (QPalette.AlternateBase, "stripe"), (QPalette.Text, "text"), (QPalette.Button, "btn"),
                      (QPalette.ButtonText, "text"), (QPalette.ToolTipBase, "field"), (QPalette.ToolTipText, "text"),
                      (QPalette.Highlight, "accent"), (QPalette.PlaceholderText, "muted"), (QPalette.Link, "link")):
        pal.setColor(role, QColor(c[key]))
    pal.setColor(QPalette.HighlightedText, QColor("#ffffff"))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        pal.setColor(QPalette.Disabled, role, QColor(c["off_text"]))
    return pal


def is_dark(app):
    return app.styleHints().colorScheme() == Qt.ColorScheme.Dark


def colours():
    """The colours in use, for the widgets that paint themselves."""
    return DARK if QApplication.instance().property("ffrec_dark") else LIGHT


def mark_focus(old, new):
    """A button that is reached with the keyboard is marked (by_key in the sheet), one that was clicked is not."""
    if old is not None and isinstance(new, QAbstractButton) and not isinstance(new, (QCheckBox, QRadioButton)):          # (None: the window is active again, and nothing changes)
        by_key = QApplication.mouseButtons() == Qt.NoButton
        if bool(new.property("by_key")) != by_key:
            new.setProperty("by_key", by_key)
            new.style().unpolish(new)
            new.style().polish(new)


def apply(app):
    """Give the program the flat look, and follow the desktop when it changes between light and dark."""
    if not app.property("ffrec_flat"):
        app.setProperty("ffrec_flat", True)
        app.setStyle("Fusion")
        app.focusChanged.connect(mark_focus)
        app.styleHints().colorSchemeChanged.connect(lambda *_a: apply(app))
    dark = is_dark(app)
    if app.property("ffrec_dark") == dark:       # setting it again would style every open window again, which is slow
        return
    app.setProperty("ffrec_dark", dark)
    app.setPalette(palette(dark))
    app.setStyleSheet(sheet(dark))
