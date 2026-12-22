"""The bar on the left that selects a tab: with names, or only the icons."""
import json
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "qt"))
try:
    from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
    from PySide6.QtGui import QKeyEvent, QMouseEvent
    from PySide6.QtWidgets import QAbstractButton, QApplication, QTabWidget
except ImportError:
    print("SKIP: PySide6 is not installed")
    sys.exit(0)
import ffrec_qt as q
import navbar
import style

fails = []


def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  [{extra}]" if (extra and not cond) else ""))
    if not cond:
        fails.append(name)


app = QApplication.instance() or QApplication([])
core = q.load_core()
tmp = Path(tempfile.mkdtemp(prefix="ffrec_qt_nav_"))
q.use_presets_file(core, tmp / "presets.json")
core.list_cameras = lambda: [("Cam", "/dev/video0")]
core.list_screens = lambda *a, **k: []
core.detect_modes = lambda d: {"640x480": [30]}
core.list_microphones = lambda: [(core.DEFAULT_MIC, "default")]
KEYS = [k for k, _t, _f in q.Window.TABS]


def make(ui=q.DEFAULT_UI_DIR):
    w = q.Window(core, ui, None, watch=False)
    w.show()
    settle()
    return w


def settle():
    for _ in range(5):
        app.processEvents()


def click(b):
    at = QPointF(b.width() / 2, b.height() / 2)
    for kind, held in ((QEvent.MouseButtonPress, Qt.LeftButton), (QEvent.MouseButtonRelease, Qt.NoButton)):
        app.sendEvent(b, QMouseEvent(kind, at, QPointF(b.mapToGlobal(at.toPoint())), Qt.LeftButton, held, Qt.NoModifier))
    settle()


def shown(w):
    return next((k for k, p in w.pages.items() if p.widget is w.tabs.currentWidget()), None)


def colours_in(b, colour):
    img = b.grab().toImage()
    return sum(img.pixelColor(x, y).name() == colour for x in range(img.width()) for y in range(img.height()))


# 1. every entry
w = make()
nav = w.nav
check("1a one entry for each tab, in the same order", list(nav.buttons) == KEYS and
      [b.text() for b in nav.buttons.values()] == [t for _k, t, _f in w.TABS])
log = nav.buttons["log"]
ver = nav.version
check("1l Log is the last one, at the bottom, with only the version below it", KEYS[-1] == "log" and
      w.height() - ver.mapTo(w, ver.rect().bottomLeft()).y() <= navbar.MARGIN + 2 and
      0 < ver.y() - log.geometry().bottom() <= 4 and
      log.y() > nav.buttons["presets"].geometry().bottom() + 50, str(log.geometry().getRect()))
check("1m the version is plain text, the one of ffrec.py", ver.text() == core.APP_VERSION and ver.isVisible() and
      not isinstance(ver, QAbstractButton), ver.text())
started = []
real = q.subprocess
q.subprocess = type("S", (), {"DEVNULL": -3, "Popen": staticmethod(lambda cmd, **kw: started.append((cmd, kw)))})
click(ver)
q.subprocess = real
check("1n a click on it opens the project page in the desktop's browser", len(started) == 1 and
      started[0][0] == ["xdg-open", "https://github.com/RogerReghin/ffrec"] and "env" in started[0][1], str(started))
check("1b the old tabs at the top are gone", not w.tabs.tabBar().isVisible())
check("1c the tabs inside the Video tab are still tabs", w.video.widget.findChildren(QTabWidget)[0].tabBar().count() == 4)
check("1d the first tab is marked at the start", nav.selected() == "preview" == shown(w))
check("1e no button has the keyboard frame at the start", not w.btn_menu.hasFocus() and not any(b.hasFocus() for b in nav.buttons.values()))
for key in reversed(KEYS):
    click(nav.buttons[key])
    check(f"1f a click on {key} shows that tab, and only that one is marked",
          shown(w) == key and [k for k, b in nav.buttons.items() if b.isChecked()] == [key])
click(nav.buttons["preview"])
click(nav.buttons["preview"])
check("1g a second click keeps the tab", shown(w) == "preview" and nav.selected() == "preview")
w.show_tab("audio")
check("1h the bar follows when the program shows a tab", nav.selected() == "audio")
w.reload_ui()
check("1i and after the tabs are built again", nav.selected() == "audio" == shown(w))
w.load_preset(w.preset)
check("1j and after a preset is loaded", nav.selected() == "audio" == shown(w))
nav.buttons["audio"].setFocus()
app.sendEvent(nav.buttons["audio"], QKeyEvent(QEvent.KeyPress, Qt.Key_Down, Qt.NoModifier))
settle()
check("1k the arrow keys move to the next one", shown(w) == "effects", str(shown(w)))

# 2. names or only icons
wide = nav.width()
x = nav.buttons["video"].mapTo(w, QPoint(0, 0)).x()
check("2a it starts with the names", not nav.icons_only and wide > 90, str(wide))
check("2b and no name is cut", all(b.width() >= b.sizeHint().width() for b in nav.buttons.values()))
page = w.tabs.width()
click(w.btn_menu)
check("2c the button hides the names", nav.icons_only and nav.width() == navbar.SIDE * 2 + navbar.ICON + 2 * navbar.MARGIN, str(nav.width()))
check("2m the version still fits", nav.version.fontMetrics().horizontalAdvance(nav.version.text()) <= nav.version.width())
check("2d the tab gets the space", w.tabs.width() == page + wide - nav.width(), f"{page} {w.tabs.width()}")
check("2e the icons stay in their place", nav.buttons["video"].mapTo(w, QPoint(0, 0)).x() == x == w.btn_menu.mapTo(w, QPoint(0, 0)).x())
check("2f the names are tool tips now", [b.toolTip() for b in nav.buttons.values()] == [t for _k, t, _f in w.TABS])
check("2g the tab stays the same", shown(w) == "effects")
click(nav.buttons["log"])
check("2h the icons select too", shown(w) == "log")
check("2i the choice is saved, not in the presets", json.loads((tmp / "presets.window.json").read_text()) == {"icons_only": True} and
      "icons_only" not in json.dumps(core.load_store()))
w.close()
w = make()
check("2j the next start has only the icons", w.nav.icons_only and w.nav.width() < 70)
click(w.btn_menu)
check("2k the button brings the names back", not w.nav.icons_only and w.nav.width() == wide and not w.nav.buttons["log"].toolTip())
w.close()
(tmp / "presets.window.json").write_text("not json")
w = make()
check("2l a damaged file is ignored", not w.nav.icons_only)

# 3. a low window: all entries are there, none on another
w.resize(w.minimumSizeHint().width(), 420)
settle()
bs = list(w.nav.buttons.values())
check("3 a low window shows every entry", all(a.geometry().bottom() < b.geometry().top() for a, b in zip(bs, bs[1:])) and
      all(b.height() >= navbar.ICON for b in bs) and bs[-1].geometry().bottom() < w.nav.height(), str([b.geometry().getRect() for b in bs]))
w.close()

# 4. the icons, light and dark
for dark in (False, True):
    style.is_dark = lambda _app, d=dark: d
    w = make()
    c = style.DARK if dark else style.LIGHT
    w.set_icons_only(True)
    w.show_tab("video")
    settle()
    check(f"4a dark={dark}: every icon is drawn", all(k in navbar.ICONS and b._icon(c["text"]).isValid() for k, b in w.nav.buttons.items()))
    check(f"4b dark={dark}: the selected one has the accent colour, the others the text colour",
          colours_in(w.nav.buttons["video"], c["link"]) > 10 and colours_in(w.nav.buttons["log"], c["text"]) > 10 and
          not colours_in(w.nav.buttons["log"], c["link"]))
    w.close()

# 5. a tab that cannot be built does not shift the others
bad = tmp / "ui"
bad.mkdir()
for f in Path(q.DEFAULT_UI_DIR).glob("*.ui"):
    (bad / f.name).write_text(f.read_text())
(bad / "log_tab.ui").write_text("broken")
w = make(bad)
click(w.nav.buttons["presets"])
check("5 with a broken log_tab.ui, Presets still shows Presets", shown(w) == "presets" and w.nav.selected() == "presets", str(shown(w)))
click(w.nav.buttons["log"])
check("5b the entry of the broken one changes nothing", shown(w) == "presets" and w.nav.selected() == "presets", str(w.nav.selected()))
w.close()

print("\n" + ("ALL QT NAVBAR PASSED" if not fails else f"{len(fails)} FAILED: {fails}"))
sys.exit(1 if fails else 0)
