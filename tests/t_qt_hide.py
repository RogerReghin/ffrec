"""Automatically hide all windows before recording starts: which windows, when, and what happens without a system tray. The tray is a
made-up program that says what the real one says (the real one: "tray" in t_qt_screen.py)."""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "qt"))
try:
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtWidgets import QApplication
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
tmp = Path(tempfile.mkdtemp(prefix="ffrec_qt_hide_"))
PRES = tmp / "presets.json"
q.use_presets_file(core, PRES)
core.list_cameras = lambda: [("CamA", "/dev/video0"), ("CamB", "/dev/video2")]
core.list_screens = lambda *a, **k: [("Screen X", "screen:x11::0")]
core.detect_modes = lambda d: {"640x360": [30]}
core.list_microphones = lambda: [(core.DEFAULT_MIC, "default")]
core.detect_caps = lambda dev, screen=False: {"hw_zoom": None, "hw_pan": {"pan_x": None, "pan_y": None}, "hw_flip": {"flip_h": False, "flip_v": False}, "hw_af": None, "hw_focus": None}
heard = tmp / "heard"                              # what the tray was told, except its label
say = tmp / "say"                                  # what is written here is said by the tray, like a click in its menu
TRAY = f"""
import os, sys, threading, time
print({{first!r}}, flush=True)
def hear():
    for line in sys.stdin.buffer:
        if not line.startswith(b"label"):
            with open({str(heard)!r}, "ab") as f:
                f.write(line)
    os._exit(0)
threading.Thread(target=hear, daemon=True).start()
while True:
    time.sleep(.02)
    if os.path.exists({str(say)!r}):
        t = open({str(say)!r}).read()
        os.remove({str(say)!r})
        if t == "die":
            os._exit(1)
        print(t, flush=True)
"""


def pump(seconds, until=None):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        if until is not None and until():
            return True
        time.sleep(0.01)
    return until() if until else None


def shown():
    return sorted(w.windowTitle() or type(w).__name__ for w in app.topLevelWidgets() if w.isVisible() and not w.isMinimized())


def make(tray="READY", **cfg):
    core.TRAY_CODE = TRAY.format(first=tray) if tray else "import time; time.sleep(60)"
    base = {"folder": str(tmp / "rec"), "hw": False, "device": "CamA", "res": "640x360", "fps": "30", "preset": "ultrafast", "template": "r",
            "stop_delay": 0, "auto_sync": False, "audio": False, "rec_preview": True, "tray_hide": True}
    PRES.write_text(json.dumps({"current": "P", "presets": {"P": {**base, **cfg}}}))
    w = q.Window(core, q.DEFAULT_UI_DIR, "P", watch=False)
    w.engine.messagebox.silent = True
    w.cmds, real = [], w.engine._spawn

    def spawn(cmd, **kw):
        w.cmds.append(([str(a) for a in cmd], shown()))
        out = []
        for a in w.cmds[-1][0]:
            out.append(a)
            if len(out) > 1 and out[-2] == "-i":
                fmt = [out[i + 1] for i, x in enumerate(out) if x == "-f"][-1]
                old = max([i for i, x in enumerate(out[:-2]) if x == "-i"], default=out.index("warning") - 1 if "warning" in out else out.index("-nostdin") - 1)
                src = "sine=f=300,arealtime" if fmt == "pulse" else "testsrc2=s=640x360:r=30,realtime"
                out = out[:old + 2] + ["-use_wallclock_as_timestamps", "1", "-f", "lavfi", "-i", src]
        return real(out, **kw)

    w.engine._spawn = spawn
    w.show()
    pump(0.2)
    return w


def recording(w, seconds=1.5):
    pump(9, lambda: w.engine.rec_begun)
    pump(seconds)
    return w.engine.proc is not None


def ended(w):
    return pump(15, lambda: w.engine.proc is None and not w.engine.fixing)


def length(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)], capture_output=True, text=True).stdout
    return float(r.strip() or 0)


pictures = lambda cmd: "rawvideo" in cmd            # does ffmpeg also make pictures for a preview?
TWO = {"xcams": json.dumps([{"on": True, "dev": "CamB", "res": "640x360", "fps": "30"}]), "layout": core.LAYOUT_SIDE}

# ------------------------------------------------------------------ 1. the checkboxes
check("1 off in a new preset", core.DEFAULTS["tray_hide"] is False)
w = make()
hide, prev = w.controls.get("cfg_tray_hide"), w.preview.get("cfg_rec_preview")
check("1a it is in the menu of the Start button, and only there", hide is not None and hide.text() == "Automatically hide all windows before recording starts" and not any(p.get("cfg_tray_hide") for p in w.pages.values()))
w.show_tab("preview")
pump(0.2)
menu = w.controls.get("btn_start").menu()
menu.aboutToShow.emit()
act = menu.actions()[0]
check("1b it is not in the bar itself, and ticked in the menu", not hide.isVisible() and act.text() == hide.text() and act.isChecked() and act.isEnabled())
act.trigger()
check("1b2 the menu changes it", not hide.isChecked() and w.cfg["tray_hide"] is False)
act.trigger()
check("1c the preview cannot be chosen then, and its choice is kept", hide.isChecked() and not prev.isEnabled() and prev.isChecked())
hide.setChecked(False)
check("1d without hiding it can", prev.isEnabled())
w.close()

# ------------------------------------------------------------------ 2. a recording of two cameras, with every kind of window open
w = make(**TWO)
e = w.engine
e.toggle_detach()
e.toggle_cam_window(0)
e.toggle_cam_window(1)
e.open_image_dialog()
pump(0.3)
before = shown()
check("2a five windows are open", len(before) == 5, str(before))
w.controls.get("btn_start").click()
w.controls.get("btn_start").click()
e.start()
check("2b it waits until they are hidden", w.cmds == [] and e.proc is None and not w.controls.get("btn_start").isEnabled())
check("2c it records", recording(w))
check("2d once, and all windows were hidden before it started", len(w.cmds) == 1 and w.cmds[0][1] == [] and shown() == [], str([c[1] for c in w.cmds]))
check("2e no pictures are made for a preview, or for the windows of the cameras", not pictures(w.cmds[0][0]) and not any(a.startswith("pipe:") for a in w.cmds[0][0]), " ".join(w.cmds[0][0]))
say.write_text("show")
check("2f Show ffrec window shows them all", pump(3, lambda: shown() == before), str(shown()))
check("2g and says why there is no picture", "hidden" in e._pv_win.label.text() and "hidden" in e.cam_win[1]["win"].label.text(), e._pv_win.label.text())
out = e.out_path
say.write_text("stop")
check("2h Stop in the tray ends it", ended(w) and length(out) > 1, str(length(out)))
check("2i the tray icon is gone", e.tray is None and not e.tray_hidden and w.controls.get("btn_start").isEnabled())
w.controls.get("btn_start").click()
check("2j again, and they come back by themselves at the end", recording(w) and shown() == [])
e.stop()
check("2k all of them", ended(w) and pump(2, lambda: shown() == before), str(shown()))
w.preview.get("btn_preview").click()
check("2l the preview works again", pump(5, lambda: e._photo is not None))
e._close_image_dialog()
w.close()

# ------------------------------------------------------------------ 3. other recordings
w = make(cam1_on=False, audio=True)
w.controls.get("btn_start").click()
check("3a a recording of only sound", recording(w) and shown() == [])
w.engine.stop()
check("3b and back", ended(w) and w.isVisible())
w.close()
w = make(device="Screen X")
w.controls.get("btn_start").click()
check("3c a screen: ffrec is not in the first picture", recording(w) and w.cmds[0][1] == [] and shown() == [], str(w.cmds[:1]))
w.engine.stop()
check("3d and back", ended(w) and w.isVisible())
w.close()
w = make(tray_hide=False)
w.controls.get("btn_start").click()
check("3e not chosen: it starts at once, with the preview", recording(w) and w.isVisible() and w.engine.tray is None and pictures(w.cmds[0][0]))
w.engine.stop()
ended(w)
w.close()

# ------------------------------------------------------------------ 4. without a tray icon, and when something goes wrong
for name, tray, words in (("no tray on this desktop", "FAIL this desktop shows no tray icons.", "shows no tray icons"), ("the tray does not answer", None, "did not start in time")):
    w = make(tray=tray, **TWO)
    w.engine.toggle_detach()
    w.engine.toggle_cam_window(1)
    w.engine.open_image_dialog()
    pump(0.2)
    before = shown()
    w.controls.get("btn_start").click()
    check(f"4a {name}: all windows are minimized before it records, without a preview", recording(w) and w.cmds[0][1] == [] and w.isVisible() and w.isMinimized()
          and all(x.isMinimized() for x in app.topLevelWidgets() if x.isVisible()) and len(before) == 4 and not pictures(w.cmds[0][0]) and w.engine.tray is None, f"{before} {w.cmds[:1]}")
    check(f"4b {name}: the log says it", any(words in x for x in w.log_lines), str(w.log_lines[-3:]))
    w.setWindowState(w.windowState() & ~Qt.WindowMinimized)      # the person opens the main window, and stops there
    w.activateWindow()
    app.sendEvent(w, QEvent(QEvent.WindowActivate))
    pump(0.2)
    seen = []
    w.hideEvent = lambda ev: seen.append(1)
    check(f"4b2 {name}: Stop can be used in it", w.controls.get("btn_start").isEnabled() and w.controls.get("btn_start").property("recording") is True)
    w.controls.get("btn_start").click()
    check(f"4b3 {name}: at the end all are open again, and the one that was open stayed", ended(w) and pump(2, lambda: shown() == before) and not seen, f"{shown()} {seen}")
    w.engine._close_image_dialog()
    w.close()
w = make(rec_limit_on=True, rec_limit=120)        # the tray icon flashes together with the button, which nobody sees
e, b = w.engine, w.controls.get("btn_start")
b.click()
recording(w, 0.5)
check("4b4 the tray icon is red while there is time", not heard.exists() and shown() == [])
e._begun_at -= 65
pump(2.2)
told = heard.read_text().split("\n")[:-1] if heard.exists() else []
check("4b5 in the last minute it flashes, once in a second", 3 <= len(told) <= 5 and told[:3] == ["flash 1", "flash 0", "flash 1"] and told[-1] == f"flash {int(bool(b.property('flash')))}", str(told))
e._tray_show_window()
pump(1.1)
check("4b6 also with the window open again, where the button flashes too", len(heard.read_text().split("\n")) - 1 > len(told) and w.isVisible())
w.controls.get("cfg_rec_limit_on").setChecked(False)
pump(1)
check("4b7 red again when the time is switched off", heard.read_text().endswith("flash 0\n") and not b.property("flash"))
e.stop()
ended(w)
w.close()
w = make()
w.controls.get("btn_start").click()
recording(w)
say.write_text("die")
check("4c the tray icon disappears: the windows are back, the recording goes on", pump(3, w.isVisible) and w.engine.proc is not None and w.engine.proc.poll() is None)
w.engine.stop()
ended(w)
w.close()
w = make()


def broken(cmd, **kw):
    raise OSError("no ffmpeg")


w.engine._spawn = broken
w.controls.get("btn_start").click()
check("4d ffmpeg cannot be started: the windows are back", pump(5, lambda: w.engine.messagebox.calls) and w.isVisible() and w.engine.tray is None and w.engine.proc is None, str(w.engine.messagebox.calls))
check("4d2 and Start can be used again", w.controls.get("btn_start").isEnabled())
w.close()
w = make()
w.controls.get("btn_start").click()
w.close()
pump(1.5)
check("4e closed while it waits: nothing starts", w.cmds == [] and w.engine.proc is None and w.engine.tray is None)

print("\n" + ("ALL QT HIDING PASSED" if not fails else f"{len(fails)} FAILED: {fails}"))
sys.exit(1 if fails else 0)
