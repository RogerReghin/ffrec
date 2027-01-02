"""Above the picture of the Preview tab: the menu "Preview options", the speaker with its volume, and the lines of the group "Playback".
No sound and no camera is used. (What is heard: t_qt_files.py listen and t_qt_mics.py; pausing for real: t_qt_files.py pause.)"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "qt"))
try:
    from PySide6.QtWidgets import QApplication
except ImportError:
    print("SKIP: PySide6 is not installed")
    sys.exit(0)
import ffrec_qt as q
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QEnterEvent, QWheelEvent
from PySide6.QtTest import QTest

fails = []


def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  [{extra}]" if (extra and not cond) else ""))
    if not cond:
        fails.append(name)


app = QApplication.instance() or QApplication([])
core = q.load_core()
tmp = Path(tempfile.mkdtemp(prefix="ffrec_qt_options_"))
PRES = tmp / "presets.json"
q.use_presets_file(core, PRES)
core.INPUTS_FILE = str(tmp / "inputs.json")
(tmp / "clip.mp4").write_bytes(b"x")
core.save_custom_inputs([{"label": "File: clip.mp4", "url": str(tmp / "clip.mp4")}, {"label": "Network: garden", "url": "rtsp://127.0.0.1:1/x"}])
core.list_cameras = lambda: [("CamA", "/dev/video0"), *core.list_extra_inputs()]
core.list_screens = lambda *a, **k: []
core.detect_modes = lambda d: {"640x360": [30]}
core.list_microphones = lambda: [(core.DEFAULT_MIC, "default")]
outputs = [("Headphones", "head")]
core.list_speakers = lambda: list(outputs)


def pump(seconds, until=None):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        if until is not None and until():
            return True
        time.sleep(0.01)
    return until is None


def make(**cfg):
    PRES.write_text(json.dumps({"current": "P", "presets": {"P": {"device": "CamA", "folder": str(tmp), "hw": False, "audio": False, **cfg}}}))
    w = q.Window(core, q.DEFAULT_UI_DIR, "P", watch=False)
    w.engine.messagebox.silent = True
    w.show()
    w.show_tab("preview")
    w.resize(1400, 850)                          # (room for the slider, and more)
    pump(0.2)
    return w


# ------------------------------------------------------------------ 1. the menu
w = make()
pv = w.preview
opt, menu = pv.options, pv.options.menu
wd = {n: pv.get("cfg_" + n) for n in ("rec_preview", "listen", "listen_rec", "listen_dev", "listen_vol")}
btn, spk, vol = pv.get("btn_preview_opt"), pv.get("btn_speaker"), wd["listen_vol"]
check("1a the settings of the menu are not on the tab", not any(wd[n].isVisible() for n in ("rec_preview", "listen", "listen_rec", "listen_dev")) and btn.isVisible())
btn_at = lambda: menu.popup(btn.mapToGlobal(btn.rect().bottomLeft()))
btn_at()
pump(0.1)
acts = {a.text(): a for a in menu.actions() if a.text()}
names = ["Show preview while recording", "Allow audio preview", "Also preview audio while recording", "Play audio preview on"]
check("1b what is in it", list(acts) == names, str(list(acts)))
show, listen, also, play = acts.values()
state = lambda: (show.isChecked(), listen.isChecked(), also.isChecked(), also.isEnabled(), play.isEnabled())
check("1c as it is in a new preset", state() == (True, False, False, False, False), str(state()))
hit = lambda a: QTest.mouseClick(menu, Qt.LeftButton, Qt.NoModifier, menu.actionGeometry(a).center())
hit(listen)
check("1d a click ticks it, the menu stays open, and the others can be used", menu.isVisible() and state() == (True, True, False, True, True) and w.cfg["listen"] is True, str(state()))
hit(also)
hit(show)
check("1e several, one after the other", menu.isVisible() and (w.cfg["listen_rec"], w.cfg["rec_preview"]) == (True, False))
menu.setActiveAction(show)
QTest.keyClick(menu, Qt.Key_Space)
check("1f with the keyboard too", menu.isVisible() and w.cfg["rec_preview"] is True and show.isChecked())
outputs.append(("HDMI", "hdmi"))
opt.devices.aboutToShow.emit()
devs = {a.text(): a for a in opt.devices.actions()}
check("1g the devices that are there now, one is chosen", list(devs) == ["System default", "HDMI", "Headphones"] and [a.isChecked() for a in devs.values()] == [True, False, False], str(list(devs)))
devs["HDMI"].trigger()
check("1h another one", w.cfg["listen_dev"] == "hdmi" and wd["listen_dev"].currentText() == "HDMI")
QTest.keyClick(menu, Qt.Key_Escape)
check("1i Esc closes it", pump(1, lambda: not menu.isVisible()))

# ------------------------------------------------------------------ 2. the speaker
spot = pv.speaker
enter = lambda x: app.sendEvent(x, QEnterEvent(QPointF(3, 3), QPointF(3, 3), QPointF(3, 3)))
leave = lambda x: app.sendEvent(x, QEvent(QEvent.Leave))
look = lambda: spk.icon().pixmap(22, 22).toImage()
pics = {}
for v, level in ((100, 3), (70, 3), (65, 2), (35, 2), (30, 1), (5, 1), (0, 0)):
    vol.setValue(v)
    check(f"2a {v}%: {level} waves", spot.level() == level and (f"{v}%" in spk.toolTip() or v == 0), f"{spot.level()} {spk.toolTip()}")
    pics.setdefault(level, look())
check("2b four pictures", all(pics[a] != pics[b] for a in pics for b in pics if a < b) and len(pics) == 4)
vol.setValue(80)
text = pv.get("lbl_view")
check("2c the slider is not shown", not vol.isVisible() and text.isVisible())
place = lambda: (btn.geometry(), spk.geometry(), pv.picture().geometry())
before = place()
enter(spk)
pump(0.1)
check("2d with the mouse over the speaker it is, right of it in the place of the text, and nothing moves", vol.isVisible() and not text.isVisible() and place() == before and 0 <= vol.mapTo(pv.widget, QPoint()).x() - spk.mapTo(pv.widget, QPoint()).x() - spk.width() < 12)
leave(spk)
enter(vol)
pump(0.9)
check("2e it stays while the mouse is on it", vol.isVisible())
vol.setSliderDown(True)
leave(vol)
pump(0.9)
check("2f and while it is dragged", vol.isVisible())
vol.setSliderDown(False)
check("2g then it goes away", pump(1.5, lambda: not vol.isVisible()) and text.isVisible())


def wheel(x, turn):
    app.sendEvent(x, QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(), QPoint(0, turn), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False))


wheel(spk, 120)
a = w.cfg["listen_vol"]
wheel(vol, -240)
b = w.cfg["listen_vol"]
for _ in range(4):
    wheel(spk, 30)
check("2h the wheel: 5% for each step, also in small parts", (a, b, w.cfg["listen_vol"]) == (85, 75, 80), str((a, b, w.cfg["listen_vol"])))
QTest.keyClick(spk, Qt.Key_Left)
QTest.keyClick(spk, Qt.Key_Left)
QTest.keyClick(spk, Qt.Key_Up)
check("2i the arrow keys", w.cfg["listen_vol"] == 75, str(w.cfg["listen_vol"]))
spk.click()
check("2j a click mutes it", w.cfg["listen_vol"] == 0 and spot.level() == 0 and w.cfg["listen"] is True)
spk.click()
check("2k the next one brings the volume back", w.cfg["listen_vol"] == 75 and spot.level() == 3)
spk.click()
wd["listen"].setChecked(False)
pump(0.1)
enter(spk)
check("2l audio preview off: gray, without the slider", spot.level() == "off" and not vol.isVisible() and spk.isEnabled() and look() != pics[0])
wheel(spk, 120)
check("2m the wheel does nothing then", w.cfg["listen_vol"] == 0)
spk.click()
pump(0.1)
check("2n a click turns it on, and it can be heard", w.cfg["listen"] is True and w.cfg["listen_vol"] == 75 and spot.level() == 3 and vol.isVisible())
leave(spk)
pump(1)
btn.setFocus(Qt.OtherFocusReason)
spk.setFocus(Qt.TabFocusReason)
check("2o the slider is shown for the keyboard too", pump(1, lambda: vol.isVisible()) if spk.hasFocus() else True)
btn.setFocus(Qt.TabFocusReason)
check("2p and goes away", pump(1.5, lambda: not vol.isVisible()))
w.engine.proc = SimpleNamespace(poll=lambda: None)   # a recording without this sound
wd["listen_rec"].setChecked(False)
pv.refresh_listen(w.engine)
check("2q a recording that does not play it: gray, and cannot be used", spot.level() == "off" and not spk.isEnabled())
w.engine._players = [1]
pv.refresh_listen(w.engine)
check("2r one that plays it", spot.level() == 3 and spk.isEnabled())
w.engine.proc, w.engine._players = None, []
pv.refresh_listen(w.engine)
check("2s no camera that can be paused: no group", not pv.get("grp_playback").isVisible())
w.close()

# ------------------------------------------------------------------ 3. Playback
w = make(device="Network: garden", xcams=json.dumps([{"on": True, "dev": "CamA", "res": "Auto", "fps": "Auto"}, {"on": True, "dev": "File: clip.mp4", "res": "Auto", "fps": "Auto"}]))
pv, e = w.preview, w.engine
shown = lambda: [n for n in range(1, 5) if pv.get(f"btn_pause{n}").isVisible() and pv.get(f"label_feed{n}").isVisible() and pv.get(f"lbl_feed{n}").isVisible()]
says = lambda n: (pv.get(f"lbl_feed{n}").text(), pv.get(f"btn_pause{n}").text(), pv.get(f"btn_pause{n}").isEnabled())
check("3a a line for the network camera and for the file, not for the other camera", pv.get("grp_playback").isVisible() and shown() == [1, 3], str(shown()))
check("3b nothing runs", says(1) == ("Not playing", "⏸ Pause", True) and pv.get("btn_pause1").property("half") and says(3) == ("Not playing", "⏸ Pause", False), str((says(1), says(3))))
feeds = {0: SimpleNamespace(paused=False, behind=0), 2: SimpleNamespace(paused=True, behind=0)}
e.feed_of = feeds.get
width = pv.get("btn_pause1").width()
pv.refresh_pause(e)
pump(0.1)
check("3c one plays, the other is paused", (says(1), says(3)) == (("Playing", "⏸ Pause", True), ("Paused", "▶ Resume", True)), str((says(1), says(3))))
check("3d the buttons are equally wide, also with the other text", pv.get("btn_pause1").width() == pv.get("btn_pause3").width() == width)
live, wide = pv.get("btn_live1"), w.minimumSizeHint().width()
check("3e only the network camera has the arrow, and no button for live by default", pv.get("btn_pause1").menu() is not None and pv.get("btn_pause3").menu() is None and not live.isVisible())
feeds[0].set_keep = lambda on: feeds[0].__dict__.update(keep=on)
pv.get("btn_pause1").menu().actions()[0].trigger()
check("3f ticked in its menu: the camera is told, and the button for live is there, off while it is live", w.cfg["keep1"] is True and feeds[0].keep is True and live.isVisible() and not live.isEnabled())
feeds[0].behind, feeds[0].paused = 3725.4, True
pv.refresh_pause(e)
pump(0.1)
check("3g how far behind it is", says(1) == ("Paused, 1:02:05 behind live", "▶ Resume", True) and live.isEnabled(), str(says(1)))
check("3h the window does not get wider", w.minimumSizeHint().width() == wide, f"{wide} {w.minimumSizeHint().width()}")
gone = []
e.source_live = gone.append
live.click()
check("3i Back to live", gone == [0])
e.proc = SimpleNamespace(poll=lambda: None)
pv.refresh_pause(e)
pv.get("btn_pause1").menu().aboutToShow.emit()
check("3j not to be changed during a recording", not pv.get("btn_pause1").menu().actions()[0].isEnabled() and pv.get("btn_pause1").isEnabled())
e.proc = None
w.close()

print("\n" + ("ALL QT OPTIONS PASSED" if not fails else f"{len(fails)} FAILED: {fails}"))
sys.exit(1 if fails else 0)
