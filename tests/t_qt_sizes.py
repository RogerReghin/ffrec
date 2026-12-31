"""Buttons, lists and fields of one group have the same height and width, also with a bigger font."""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "qt"))
try:
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QFontDatabase, QWheelEvent
    from PySide6.QtWidgets import (QAbstractItemView, QAbstractSpinBox, QApplication, QComboBox, QLabel, QLineEdit, QPushButton,
                                   QScrollArea, QTabWidget,
                                   QToolButton, QWidget)
except ImportError:
    print("SKIP: PySide6 is not installed")
    sys.exit(0)
import ffrec_qt as q

fails = []


def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  [{extra}]" if (extra and not cond) else ""))
    if not cond:
        fails.append(name)


app = QApplication.instance() or QApplication([])
core = q.load_core()
tmp = Path(tempfile.mkdtemp(prefix="ffrec_qt_sz_"))
q.use_presets_file(core, tmp / "presets.json")
core.list_cameras = lambda: [("A camera with quite a long name", "/dev/video0"), ("CamB", "/dev/video2")]
core.list_screens = lambda *a, **k: []
core.detect_modes = lambda d: {"1920x1080": [30], "640x480": [30]}
core.list_microphones = lambda: [(core.DEFAULT_MIC, "default"), ("A microphone with a really very long name", "b")]
KINDS = (QPushButton, QToolButton, QComboBox, QLineEdit, QAbstractSpinBox)
CAM = {n: [f"cfg_{'cam%d_' % n if n > 1 else ''}{f}" for f in ("res", "fps")] for n in (1, 2, 3, 4)}
DELAYS = [f"cfg_{k}{n}" for n in (1, 2, 3, 4) for k in ("vdelay", "sdelay")]      # (number boxes: narrower than the lists)
ROWS = {("video", 0): [["btn_manage_src", "btn_rescan"], sum(CAM.values(), []), DELAYS, ["cfg_device", "cfg_cam2_dev", "cfg_cam3_dev", "cfg_aud1", "cfg_aud2", "cfg_aud3", "cfg_aud4"]],
        ("sources", 0): [["btn_addnet", "btn_addfile", "btn_addaudio"], ["btn_src_rename", "btn_src_edit", "btn_src_test", "btn_src_delete"]],
        ("video", 1): [["btn_bg_browse", "btn_bg_clear"], ["cfg_bg_size", "cfg_bg_margin", "cfg_bg_gap"]],
        ("video", 2): [[f"cfg_{k}{n}" for k in ("shape", "round", "box_s", "box_c", "bsize") for n in (1, 2, 3, 4)]],
        ("video", 3): [["cfg_codec", "cfg_preset", "cfg_hwapi", "cfg_rc", "cfg_quality", "cfg_vkbps", "cfg_container"]],
        ("preview", 0): [["btn_preview", "btn_detach"], ["btn_zreset", "btn_zcheck"], ["btn_image", "btn_test"]],
        ("audio", 0): [["cfg_acodec", "cfg_abitrate", "cfg_audio_delay"], ["cfg_mon_delay", "cfg_mic_delay", "cfg_mic2_delay", "cfg_bg_delay"]],
        ("effects", 0): [["btn_fx_" + b for b in ("add", "presets", "remove", "up", "down", "reset", "clear")]],
        ("effects", 1): [["btn_atest", "btn_aplay_o", "btn_aplay_e"]],
        ("output", 0): [["cfg_stream_kbps", "cfg_stream_res"], ["cfg_hls_time", "cfg_serve_port"],
                        ["cfg_whip_url", "cfg_whip_token"], ["btn_pick_hls", "btn_pick_dash", "btn_rescan"]],
        ("presets", 0): [["btn_load", "btn_rename", "btn_clone", "btn_delete"]], ("log", 0): []}
base = app.font().pointSizeF()
own = app.font().family()
others = [n for n in ("Noto Sans", "Ubuntu", "Carlito", "Arimo", "Liberation Sans", "FreeSans", "DejaVu Serif")
          if n in QFontDatabase.families() and n != own][:3]      # the width of a text differs a lot between fonts
for family, scale in [(own, 1.0), (own, 1.35)] + [(n, 1.0) for n in others]:
    f = app.font()
    f.setFamily(family)
    f.setPointSizeF(base * scale)
    app.setFont(f)
    w = q.Window(core, q.DEFAULT_UI_DIR, None, watch=False)
    w.show()
    w.resize(w.minimumSizeHint())            # the narrowest window: no room to hide a difference
    w.video.get("cfg_layout").setCurrentText(core.LAYOUT_BG)
    w.effects.fx_video.add(next(i for i in core.VFX if any(p[0] == "text" for p in core.VFX[i]["params"])))
    size = f"{family} x{scale}: "
    heights = set()
    for (key, sub), rows in ROWS.items():
        w.show_tab(key)
        root = w.pages[key].widget
        tabs = root.findChildren(QTabWidget)
        if tabs:
            tabs[0].setCurrentIndex(sub)
        for _ in range(5):
            app.processEvents()
        named = {}
        for x in root.findChildren(QWidget):
            if x.isVisible() and isinstance(x, KINDS) and x.objectName() and not isinstance(x.parent(), (QComboBox, QAbstractSpinBox)):
                named[x.objectName()] = x
                heights.add(x.height())
        for row in rows:
            got = {n: named[n].width() if n in named else None for n in row}
            ok = None not in got.values() and max(got.values()) - min(got.values()) <= 2
            check(size + f"{key} {sub}: {row[0]} and {len(row) - 1} more have one width", ok, str(got))
            if (key, sub, len(row)) in (("video", 0, 8), ("video", 3, 20)) and ok:
                least = {n: max(named[n].minimumWidth(), named[n].minimumSizeHint().width()) for n in row}
                check(size + f"{key} {sub}: and stay so in any window width", len(set(least.values())) == 1, str(least))
        if ("cfg_device" in named):
            check(size + "the camera and its sound use the whole row", named["cfg_device"].width() + named["cfg_aud1"].width() > root.width() * 0.7)
            aud = named["cfg_aud1"]
            if scale == 1.0:
                check(size + "the longest mix can be read in full", aud.fontMetrics().horizontalAdvance(core.AUD_MICS_SYS) < aud.width() - 30,
                      f"{aud.fontMetrics().horizontalAdvance(core.AUD_MICS_SYS)} in {aud.width()}")
    w.show_tab("preview")
    least, places, fps = w.size(), [], w.preview.get("cfg_preview_fps")
    for wide in (least.width(), 1300, 1600):
        w.resize(wide, 760)
        for _ in range(5):
            app.processEvents()
        places.append((fps.parentWidget().width() - 1 - fps.geometry().right(), w.preview.get("label_preview_fps").x() - w.preview.get("btn_detach").geometry().right()))
    check(size + "the preview FPS is at the right edge in every width", {a for a, _gap in places} == {0} and places[0][1] > 0 and places[2][1] > places[0][1] + 100, str(places))
    w.resize(least)
    check(size + "every control has the same height", len(heights) == 1, str(heights))
    bar = w.controls.widget.findChildren(QPushButton)
    check(size + "the Start/Stop bar is even", len({(b.height(), b.width()) for b in bar}) == 1, str([(b.width(), b.height()) for b in bar]))
    check(size + "and it is as high as the other controls", {b.height() for b in bar} == heights, str(heights))
    print(size, "smallest window width", w.minimumSizeHint().width())
    check(size + "the window still fits a small screen", w.minimumSizeHint().width() <= 1280, str(w.minimumSizeHint().width()))
    w.close()

f = app.font()
f.setFamily(own)
app.setFont(f)


# a window that is too low: nothing overlaps or is squeezed, the tab scrolls
def crowded(root):
    """Pairs of visible widgets of one parent that lie on each other, and controls lower than they should be."""
    out = []
    for box in [root] + root.findChildren(QWidget):
        if isinstance(box, KINDS + (QTabWidget, QScrollArea, QAbstractItemView)) or box.layout() is None or not box.isVisible():
            continue
        kids = [k for k in box.children() if isinstance(k, QWidget) and k.isVisible() and box.layout() is not None]
        for i, one in enumerate(kids):
            if isinstance(one, QLabel) and one.wordWrap() and one.text() and one.height() < one.heightForWidth(one.width()):
                out.append(one.objectName() + " is cut")
            for two in kids[i + 1:]:
                cut = one.geometry().intersected(two.geometry())
                if cut.width() > 0 and cut.height() > 0:
                    out.append(f"{one.objectName()}/{two.objectName()}")
    return out


for scale in (1.0, 1.35):
    f = app.font()
    f.setPointSizeF(base * scale)
    app.setFont(f)
    w = q.Window(core, q.DEFAULT_UI_DIR, None, watch=False)
    w.show()
    w.video.get("cfg_cam2_on").setChecked(True)
    w.effects.fx_video.add(next(iter(core.VFX)))
    w.video.get("cfg_save_sources").setCurrentText(core.SAVE_FILES)       # (it has the longest note)
    for layout in (core.LAYOUT_SIDE, core.LAYOUT_PIP, core.LAYOUT_BG):
        w.video.get("cfg_layout").setCurrentText(layout)
        w.resize(w.minimumSizeHint().width(), 420)
        for key in ("preview", "video", "audio", "sources", "effects", "output"):
            w.show_tab(key)
            tabs = w.pages[key].widget.findChildren(QTabWidget)
            for sub in range(tabs[0].count() if tabs else 1):
                if tabs:
                    tabs[0].setCurrentIndex(sub)
                for _ in range(8):
                    app.processEvents()
                bad = crowded(w.pages[key].widget)
                check(f"font x{scale}, {layout}, low window: {key} {sub} has no overlaps", not bad, str(bad[:6]))
    check(f"font x{scale}: the window can be made low", w.height() <= 480, str(w.height()))
    # the wheel scrolls the tab; it must not change the setting under the pointer
    w.show_tab("video")
    w.video.widget.findChildren(QTabWidget)[0].setCurrentIndex(0)
    app.processEvents()
    cb = w.video.get("cfg_aud1")
    cb.clearFocus()
    before = cb.currentIndex()
    at = QPointF(5, 5)
    ev = QWheelEvent(at, QPointF(cb.mapToGlobal(at.toPoint())), QPoint(), QPoint(0, -120), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
    app.sendEvent(cb, ev)
    check(f"font x{scale}: the wheel over a list does not change it", cb.count() > 1 and cb.currentIndex() == before)
    w.close()

# the flat style, light and dark
import re
import style
for dark in (False, True):
    text = style.sheet(dark)
    files = re.findall(r"url\((.*?)\)", text)
    check(f"dark={dark}: every colour is filled in and every symbol exists",
          "@" not in text and files and all(Path(f).is_file() for f in files))
    style.is_dark = lambda _app, d=dark: d         # what the desktop says
    w = q.Window(core, q.DEFAULT_UI_DIR, None, watch=False)
    w.show()
    app.processEvents()
    img = w.grab().toImage()
    want = (style.DARK if dark else style.LIGHT)["bar"]
    check(f"dark={dark}: the preset bar and the status bar have the colour of the style",
          img.pixelColor(img.width() - 4, 4).name() == want and img.pixelColor(img.width() // 3, img.height() - 3).name() == want,
          img.pixelColor(img.width() - 4, 4).name())
    w.close()

print("\n" + ("ALL QT SIZES PASSED" if not fails else f"{len(fails)} FAILED: {fails}"))
sys.exit(1 if fails else 0)
