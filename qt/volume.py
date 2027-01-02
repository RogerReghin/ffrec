"""In the row above the picture of the Preview tab: the menu of "Preview options", and the speaker with its volume.
The settings themselves are widgets of preview_tab.ui. Those of the menu are not shown there: the menu shows their texts and ticks them."""
from PySide6.QtCore import QEvent, QObject, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QActionGroup, QIcon, QKeySequence, QPainter, QPixmap, QShortcut
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QMenu

import style
from languages import tr
from navbar import SVG

SPEAKER = '<path d="M3 9.5v5h3.5l5 4v-13l-5 4z"/>'
WAVES = ('<path d="M14.8 9.8a3.2 3.2 0 0 1 0 4.4"/>', '<path d="M17.3 7.4a6.6 6.6 0 0 1 0 9.2"/>', '<path d="M19.8 5a10 10 0 0 1 0 14"/>')
CROSS = '<path d="M15.5 9.3l5.4 5.4M20.9 9.3l-5.4 5.4"/>'
GEAR = ('<circle cx="12" cy="12" r="6.3"/><circle cx="12" cy="12" r="2.2"/><path stroke-width="3.4" stroke-linecap="butt" '
        'd="M12 2v3.8M12 18.2V22M2 12h3.8M18.2 12H22M4.93 4.93l2.7 2.7M16.37 16.37l2.7 2.7M4.93 19.07l2.7-2.7M16.37 7.63l2.7-2.7"/>')


def drawn(shape, colour, size, room=0):
    """An icon from a line drawing of 24 x 24, also sharp on a scaled desktop. `room`: free space right of it."""
    icon, svg = QIcon(), QSvgRenderer(SVG.format(colour=style.colours()[colour], shape=shape).encode())
    for scale in (1, 2, 3):
        pic = QPixmap((size + room) * scale, size * scale)
        pic.fill(Qt.transparent)
        p = QPainter(pic)
        svg.render(p, QRectF(0, 0, size * scale, size * scale))
        p.end()
        pic.setDevicePixelRatio(scale)
        icon.addPixmap(pic)
    return icon


class StayMenu(QMenu):
    """A menu that stays open when something in it is ticked."""

    def _tick(self, act):
        if act is None or not act.isCheckable() or not act.isEnabled():
            return False
        act.trigger()
        return True

    def mouseReleaseEvent(self, ev):
        if not self._tick(self.actionAt(ev.position().toPoint())):
            super().mouseReleaseEvent(ev)

    def keyPressEvent(self, ev):
        if ev.key() not in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter) or not self._tick(self.activeAction()):
            super().keyPressEvent(ev)


class BoxMenu(StayMenu):
    """The menu of `button` with `boxes`: checkboxes that are not shown where they are (None is a line between them)."""

    def __init__(self, button, boxes):
        super().__init__(button)
        self.setToolTipsVisible(True)
        self.setProperty("boxes", True)          # (see style.py)
        self.ticks = []
        for box in boxes:
            if box is None:
                self.addSeparator()
                continue
            act = QAction(box.text().replace("&", "&&"), self)
            act.setCheckable(True)
            act.setToolTip(box.toolTip())
            act.triggered.connect(lambda on, box=box: (box.setChecked(on), self.sync()))
            self.addAction(act)
            self.ticks.append((act, box))
        self.aboutToShow.connect(self.sync)

    def sync(self):
        for act, box in self.ticks:
            act.setChecked(box.isChecked())
            act.setEnabled(box.isEnabled())


class OptionsMenu(QObject):
    """The menu of `button`: `boxes` (checkboxes; None is a line between them), and `device` (a list) as a menu of its own, called `name`."""

    def __init__(self, button, boxes, device, name, look_again):
        super().__init__(button)
        self.button, self.device, self.look_again = button, device, look_again
        self.menu = BoxMenu(button, boxes)
        self.devices = self.menu.addMenu(name)
        self.devices.setProperty("boxes", True)
        self.one = QActionGroup(self.devices)    # (one of them: round boxes)
        self.devices.aboutToShow.connect(self.fill)
        self.menu.aboutToShow.connect(self.sync)
        for act, _box in self.menu.ticks:
            act.triggered.connect(self.sync)
        button.setMenu(self.menu)
        button.setIconSize(QSize(20, 16))
        button.installEventFilter(self)
        QShortcut(QKeySequence("Alt+Down"), button, activated=button.click, context=Qt.WidgetShortcut)
        self.fill()
        self.draw()

    def draw(self):
        self.button.setIcon(drawn(GEAR, "text", 16, 4))

    def sync(self):
        self.menu.sync()
        self.devices.menuAction().setEnabled(self.device.isEnabled())

    def fill(self):
        """What can play sound now."""
        self.look_again()
        self.devices.clear()
        for i in range(self.device.count()):
            act = self.devices.addAction(tr(self.device.itemText(i)).replace("&", "&&"))
            act.setCheckable(True)
            self.one.addAction(act)
            act.setChecked(i == self.device.currentIndex())
            act.triggered.connect(lambda _on, i=i: self.device.setCurrentIndex(i))

    def eventFilter(self, _obj, ev):
        if ev.type() == QEvent.PaletteChange:    # the desktop is dark now, or light
            self.draw()
        return False


class Speaker(QObject):
    """`button` shows a speaker: gray when nothing is played, crossed at volume 0, else with one to three waves. A click mutes it, or turns the
    sound on. With the mouse over it (or the keyboard on it) `slider` is shown beside it, in the place of `label`."""
    STEP, AWAY = 5, 700              # percent for each step of the wheel; ms until the slider goes away

    def __init__(self, button, slider, label, turn_on):
        super().__init__(button)
        self.button, self.slider, self.label, self.turn_on = button, slider, label, turn_on
        self.heard, self.before, self.turned = None, 100, 0
        self.over, self.by_key = set(), set()
        self.later = QTimer(self, singleShot=True, interval=self.AWAY, timeout=self.leave)
        slider.hide()
        slider.setProperty("any_wheel", True)    # (see WheelGuard)
        button.setIconSize(QSize(22, 22))
        button.setFocusPolicy(Qt.TabFocus)
        button.setAccessibleName(tr("Volume"))
        for w in (button, slider):
            w.installEventFilter(self)
        slider.valueChanged.connect(lambda _v: self.draw())
        slider.sliderReleased.connect(lambda: self.later.start())

    def show(self, heard):
        """heard: the sound is played, or will be with the preview."""
        if heard != self.heard:
            self.heard = heard
            self.draw()
            self.open() if self.over or self.by_key else None
        if not heard:
            self.close()

    def level(self):
        """What is drawn: "off", or the number of waves."""
        vol = self.slider.value()
        return "off" if not self.heard else 0 if vol <= 0 else 1 if vol <= 33 else 2 if vol <= 66 else 3

    def draw(self):
        level, vol = self.level(), self.slider.value()
        waves = 0 if vol <= 0 else 1 if vol <= 33 else 2 if vol <= 66 else 3
        self.button.setIcon(drawn(SPEAKER + ("".join(WAVES[:waves]) or CROSS), "off_text" if level == "off" else "text", 22))
        self.button.setToolTip(tr("The sound is not played with the preview. A click turns it on." if level == "off" else
                                  "Muted. A click turns the sound on again." if level == 0 else
                                  f"Volume: {vol}%. A click mutes it. This is only what you hear, not the recording."))

    def click(self):
        vol = self.slider.value()
        if not self.heard:
            self.turn_on()
        elif vol > 0:
            self.before = vol
            self.slider.setValue(0)
            return
        if vol <= 0:
            self.slider.setValue(self.before)

    def open(self):
        self.later.stop()
        if self.heard:
            if self.label is not None:
                self.label.hide()
            self.slider.show()

    def close(self):
        self.slider.hide()
        if self.label is not None:
            self.label.show()

    def leave(self):
        if self.over or self.by_key or self.slider.isSliderDown():
            return
        self.slider.clearFocus()                 # (it would go to the speaker, which would open it again)
        self.close()

    def step(self, by):
        if self.heard:
            self.slider.setValue(self.slider.value() + by)

    def eventFilter(self, obj, ev):
        t = ev.type()
        if t == QEvent.Enter:
            self.over.add(obj)
            self.open()
        elif t == QEvent.Leave:
            self.over.discard(obj)
            self.later.start()
        elif t == QEvent.FocusIn and ev.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason):
            self.by_key.add(obj)
            self.open()
        elif t == QEvent.FocusOut:
            self.by_key.discard(obj)
            self.later.start()
        elif t == QEvent.Hide and obj is self.button:       # another tab
            self.over.clear()
            self.by_key.clear()
            self.leave()
        elif t == QEvent.PaletteChange and obj is self.button:
            self.draw()
        elif t == QEvent.Wheel:
            self.turned += ev.angleDelta().y()
            steps = int(self.turned / 120)       # (a touchpad sends many small ones)
            self.turned -= steps * 120
            self.step(steps * self.STEP)
            return True
        elif t == QEvent.KeyPress and obj is self.button and ev.key() in (Qt.Key_Left, Qt.Key_Down, Qt.Key_Right, Qt.Key_Up) and not ev.modifiers() & Qt.AltModifier:
            self.step(self.STEP if ev.key() in (Qt.Key_Right, Qt.Key_Up) else -self.STEP)
            return True
        return False
