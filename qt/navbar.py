"""The bar on the left that selects a tab: an icon and a name for each one, or only the icons.
The icons are small line drawings (SVG, 24 x 24) painted in the colours of style.py, so they stay sharp on a
scaled desktop and follow the light and the dark look."""
from PySide6.QtCore import QByteArray, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QAbstractButton, QApplication, QButtonGroup, QFrame, QLabel, QSizePolicy, QVBoxLayout

import style
from languages import tr

ICONS = {
    "menu": '<path d="M4 6.5h16M4 12h16M4 17.5h16"/>',
    # an eye
    "preview": '<path d="M2.5 12C5 7.3 8.3 5 12 5s7 2.3 9.5 7c-2.5 4.7-5.8 7-9.5 7s-7-2.3-9.5-7z"/><circle cx="12" cy="12" r="3"/>',
    # a video camera
    "video": '<rect x="2.5" y="6" width="13" height="12" rx="2"/><path d="M15.5 10.7l6-3.2v9l-6-3.2"/>',
    # a microphone
    "audio": '<rect x="9" y="2.5" width="6" height="11.5" rx="3"/><path d="M5.5 11v.5a6.5 6.5 0 0 0 13 0V11M12 18v3.5M8.5 21.5h7"/>',
    # a globe: the network, and files
    "sources": '<circle cx="12" cy="12" r="9.5"/><ellipse cx="12" cy="12" rx="4.2" ry="9.5"/><path d="M2.5 12h19"/>',
    # a magic wand with sparks
    "effects": '<path d="M3.5 20.5L14 10M11.8 7.8l4.4 4.4M16.5 2.5v3.5M14.75 4.25h3.5M20 8.5v3M18.5 10h3M8 3.5v3M6.5 5h3"/>',
    # an arrow that leaves a tray: the file and the streams
    "output": '<path d="M12 15.5V3.5M7.5 8L12 3.5 16.5 8M3.5 14.5v4a2 2 0 0 0 2 2h13a2 2 0 0 0 2-2v-4"/>',
    # a page with lines of text
    "log": '<path d="M6.5 2.5h7.5l5 5v12a2 2 0 0 1-2 2H6.5a2 2 0 0 1-2-2v-15a2 2 0 0 1 2-2zM14 2.5v5h5M8 12.5h7.5M8 16.5h7.5"/>',
    # a bookmark
    "presets": '<path d="M6 4.5a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v17l-6-4.5-6 4.5z"/>',
}
SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{colour}" stroke-width="1.8" '
       'stroke-linecap="round" stroke-linejoin="round">{shape}</svg>')
ICON = 22            # the size of an icon
SIDE = 11            # the space on both sides of it; so a button with only an icon is 44 wide
GAP = 14             # between the icon and the name
MARGIN = 8           # around the buttons


class NavButton(QAbstractButton):
    """One entry: a flat button with an icon at the left. The icon stays where it is when the name is hidden."""

    def __init__(self, key, text, parent=None):
        super().__init__(parent)
        self.key = key
        self.icons_only = False
        self.setText(text)
        self.setAccessibleName(text)
        self.setObjectName("nav_" + key)
        self.setAttribute(Qt.WA_Hover)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)         # the frame around it is for the keyboard, not after a click
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self._svg = {}

    def set_icons_only(self, on):
        self.icons_only = bool(on)
        self.setToolTip(self.text() if on else "")
        self.updateGeometry()
        self.update()

    def sizeHint(self):
        w = SIDE * 2 + ICON
        if not self.icons_only:
            w += GAP + self.fontMetrics().horizontalAdvance(self.text()) + 10
        return QSize(w, max(ICON, self.fontMetrics().height()) + 18)

    def minimumSizeHint(self):                   # in a low window the entries move closer together
        return QSize(self.sizeHint().width(), max(ICON, self.fontMetrics().height()) + 4)

    def _icon(self, colour):
        if colour not in self._svg:
            self._svg[colour] = QSvgRenderer(QByteArray(SVG.format(colour=colour, shape=ICONS[self.key]).encode()))
        return self._svg[colour]

    def paintEvent(self, _ev):
        c = style.colours()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        box = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        marked = self.isDown() or self.hasFocus() and self.property("by_key")          # (see mark_focus in style.py)
        back = c["pressed"] if marked else c["hover"] if self.isChecked() or self.underMouse() else None
        if back:
            p.setBrush(QColor(back))
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(box, 8, 8)
        colour = c["link"] if self.isChecked() else c["text"]
        self._icon(colour).render(p, QRectF(SIDE, (self.height() - ICON) / 2, ICON, ICON))
        if not self.icons_only:
            left = SIDE + ICON + GAP
            p.setPen(QColor(colour))
            p.drawText(QRectF(left, 0, self.width() - left - 4, self.height()), Qt.AlignVCenter | Qt.AlignLeft, self.text())


class VersionLabel(QLabel):
    """The version number: plain text, but a click on it opens the page of the project."""
    clicked = Signal()

    def __init__(self, text, address, parent=None):
        super().__init__(text, parent)
        self.setObjectName("lbl_version")
        self.setAlignment(Qt.AlignCenter)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(address)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)    # it never makes the bar wider

    def resizeEvent(self, ev):                   # small, and smaller when only the icons are shown
        super().resizeEvent(ev)
        f = QApplication.font()
        size = f.pointSizeF() * 0.9 if f.pointSizeF() > 0 else 9.0
        while True:
            f.setPointSizeF(size)
            if size <= 5 or QFontMetrics(f).horizontalAdvance(self.text()) <= self.width():
                break
            size -= 0.5
        self.setFont(f)

    def mouseReleaseEvent(self, ev):
        if ev.button() == Qt.LeftButton and self.rect().contains(ev.position().toPoint()):
            self.clicked.emit()


class NavBar(QFrame):
    """`entries` is [(key, name)]; the last one is placed at the bottom, above the version. Tells which one was chosen with the signal `chosen`."""
    chosen = Signal(str)

    def __init__(self, entries, version, address, parent=None):
        super().__init__(parent)
        self.setObjectName("nav_bar")
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
        self.icons_only = False
        self.buttons = {}
        self.group = QButtonGroup(self)          # one at a time; the arrow keys move between them
        col = QVBoxLayout(self)
        col.setContentsMargins(MARGIN, MARGIN, MARGIN, MARGIN)
        col.setSpacing(2)
        for key, name in entries:
            if key == entries[-1][0]:
                col.addStretch(1)
            b = NavButton(key, name, self)
            b.setCheckable(True)
            self.group.addButton(b)
            b.toggled.connect(lambda on, k=key: on and self.chosen.emit(k))
            col.addWidget(b)
            self.buttons[key] = b
        self.version = VersionLabel(version, address)
        col.addWidget(self.version)

    def select(self, key):
        if key in self.buttons:
            self.buttons[key].setChecked(True)

    def selected(self):
        b = self.group.checkedButton()
        return b.key if b else None

    def set_icons_only(self, on):
        self.icons_only = bool(on)
        for b in self.buttons.values():
            b.set_icons_only(on)


class MenuButton(NavButton):
    """The button with three lines that shows or hides the names."""

    def __init__(self, bar, parent=None):
        super().__init__("menu", "", parent)
        self.bar = bar
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        super().set_icons_only(True)
        self.tell()

    def tell(self):
        text = tr("Show the names" if self.bar.icons_only else "Show only the icons")
        self.setToolTip(text)
        self.setAccessibleName(text)

    def sizeHint(self):
        return QSize(SIDE * 2 + ICON, max(ICON, QApplication.fontMetrics().height()) + 12)
