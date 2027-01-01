"""Recording the desktop from the Qt window (X11 and, with a stand-in for the portal, Wayland), losing the
share, the tray icon, and choosing again what to share. One case per run:
  feeder stall manual x11kill tray reselect          (run under xvfb-run: the X11 and tray cases need a display)"""
import glob
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

case = sys.argv[1] if len(sys.argv) > 1 else "manual"
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
os.environ["XDG_SESSION_TYPE"] = "x11" if case in ("x11kill", "tray") else "wayland"
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(ROOT / "qt"))
try:
    from PySide6.QtWidgets import QApplication
except ImportError:
    print("SKIP: PySide6 is not installed")
    sys.exit(0)
if case in ("x11kill", "tray") and not os.environ.get("DISPLAY"):
    print("SKIP: this case needs a display (xvfb-run)")
    sys.exit(0)
import ffrec_qt as q

fails = []


def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + f"[{case}] " + name + (f"  [{extra}]" if (extra and not cond) else ""))
    if not cond:
        fails.append(name)


app = QApplication.instance() or QApplication([])
core = q.load_core()
tmp = Path(tempfile.mkdtemp(prefix="ffrec_qt_scr_"))
PRES = tmp / "presets.json"
q.use_presets_file(core, PRES)
core.list_cameras = lambda: []
core.list_microphones = lambda: [(core.DEFAULT_MIC, "default")]
core.default_monitor = lambda: "mon"
core.source_info = lambda src: {"name": src, "mute": False, "volume": 100}
real_popen = subprocess.Popen


def fake_popen(cmd, *a, **k):
    if isinstance(cmd, list) and cmd and cmd[0] == "ffmpeg":
        out, i = [], 0
        while i < len(cmd):
            if cmd[i] == "-f" and cmd[i + 1] == "pulse":
                # (at the pace of a real microphone: else it goes on as fast as it can when the share has ended, and the file is longer)
                out += ["-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000,arealtime"]
                i += 4
                continue
            out.append(cmd[i])
            i += 1
        cmd = out
    return real_popen(cmd, *a, **k)


core.subprocess.Popen = fake_popen
core.fullscreen_freezes = lambda: case == "reselect"
calls = []
behaviour = {"cancel": False, "n": 0}
if case not in ("x11kill", "tray"):
    class FakePortal:
        revoked = False

        def start(self, token=""):
            calls.append(token)
            if behaviour["cancel"]:
                raise RuntimeError("Screen sharing was cancelled.")
            behaviour["n"] += 1
            r, w = os.pipe()
            return {"fd": r, "node": 1, "w": 1280, "h": 720, "token": f"NEW{behaviour['n']}"}

        def close(self):
            pass

    core.ScreenPortal = FakePortal
    after = {"feeder": ("4", "exit"), "stall": ("2", "silent"), "manual": ("600", "exit"),
             "reselect": ("600", "exit")}[case]
    core.feeder_cmd = lambda f, fps: [sys.executable, str(HERE / "feeder_live.py"), str(f["w"]), str(f["h"]),
                                      str(fps), after[0], after[1], str(f["out"])]
    rw = core.shutil.which
    core.shutil.which = lambda n, *a, **k: ("/usr/bin/" + n if n.startswith("gst-") else rw(n, *a, **k))
    rr = subprocess.run

    class R:
        def __init__(s, o=""):
            s.stdout, s.stderr, s.returncode = o, "", 0

    core.subprocess.run = lambda c, *a, **k: R("keepalive-time") if isinstance(c, list) and c[:1] == ["gst-inspect-1.0"] else rr(c, *a, **k)
watcher = None
if case == "tray":
    watcher = real_popen([sys.executable, str(HERE / "fake_watcher.py")])
    time.sleep(1.2)
    core.TRAY_CODE = core.TRAY_CODE.replace("Gtk.main()", "GLib.timeout_add(4500, lambda: stop.emit('activate') or False)\nGtk.main()")


def pump(t=0.3):
    e = time.time() + t
    while time.time() < e:
        app.processEvents()
        time.sleep(0.02)


def until(c, lim=60):
    e = time.time() + lim
    while time.time() < e and not c():
        app.processEvents()
        time.sleep(0.02)
    return c()


out = tmp / "out"
PRES.write_text(json.dumps({"current": "P", "presets": {"P": {
    "folder": str(out), "hw": False, "quality": 32, "stop_delay": 0, "rec_preview": False, "audio": True,
    "monitor": False, "audio_delay": 0, "auto_sync": False, "fps": "10", "template": "scr_" + case,
    "tray_hide": case == "tray"}}}))
win = q.Window(core, q.DEFAULT_UI_DIR, "P", watch=False)
e, c, v = win.engine, win.controls, win.video
alerts = []
e.messagebox.silent = True
labels = v.cam_labels
want = "X11" if case in ("x11kill", "tray") else "PipeWire"
screens = [l for l in labels if l.startswith("Screen") and want in l]
check("the screen is offered as a source", bool(screens), str(labels))
v.get("cfg_device").setCurrentText(screens[0])
pump(0.3)
check("the screen's sizes are offered", v.get("cfg_res").count() >= 2, str(v.get("cfg_res").count()))
v.get("cfg_res").setCurrentIndex(v.get("cfg_res").count() - 1)
check("zoom, pan and flip are off for a screen", not win.preview.get("cfg_pan_x").isEnabled() and not win.preview.get("cfg_flip_h").isEnabled())
check("the screen is the source kind", e.src_kind() == ("x11" if want == "X11" else "wayland"), e.src_kind())

if case == "reselect":
    pv = win.preview
    check("the Choose button is shown for a Wayland screen", not pv.get("btn_reselect").isHidden())
    e.v["portal_token"].set("OLD")
    pv.get("btn_preview").click()
    until(lambda: e.preview_proc is not None, 30)
    pump(1.0)
    check("the first preview asks the portal with the stored choice", calls and calls[0] == "OLD", str(calls))
    check("GNOME gives no pictures of a full screen: said while the preview runs", "still picture" in pv.get("lbl_result").text(), pv.get("lbl_result").text())
    check("the new choice is remembered", e.v["portal_token"].get() == "NEW1", e.v["portal_token"].get())
    pv.get("btn_reselect").click()
    until(lambda: e.preview_proc is not None and not e._feed_job, 30)
    pump(1.0)
    check("Choose again asks with no stored choice", calls[-1] == "", str(calls))
    check("and the preview runs again", e.preview_proc is not None and e.preview_proc.poll() is None)
    check("the new token is stored", e.v["portal_token"].get() == "NEW2", e.v["portal_token"].get())
    check("a picture arrives from the shared screen", until(lambda: pv.get("lbl_picture").pixmap() is not None and not pv.get("lbl_picture").pixmap().isNull(), 10))
    pv.get("btn_preview").click()
    pump(0.5)
    behaviour["cancel"] = True
    before = e.v["portal_token"].get()
    pv.get("btn_reselect").click()
    until(lambda: not e._feed_job and e._feed_go is None)
    pump(0.5)
    check("a cancelled dialog keeps the previous choice", e.v["portal_token"].get() == before, e.v["portal_token"].get())
    check("and says so", "cancel" in pv.get("lbl_result").text().lower(), pv.get("lbl_result").text())
    check("the buttons come back", c.get("btn_start").isEnabled() and pv.get("btn_reselect").isEnabled())
    e.shutdown()
    win.close()
    print("\n" + ("ALL QT SCREEN PASSED" if not fails else f"{len(fails)} FAILED: {fails}"))
    sys.exit(1 if fails else 0)

c.get("btn_start").click()
check("Start launches ffmpeg", until(lambda: e.rec_begun, 30), str(win.log_lines[-4:]))
pump(1.0)
t0 = time.time()
if case == "x11kill":
    pump(2.0)
    e.proc.send_signal(signal.SIGKILL)
if case == "manual":
    pump(2.0)
    c.get("btn_start").click()
if case == "tray":
    check("the window is hidden while the tray icon is there", until(lambda: e.tray_hidden, 10) and not win.isVisible())
check("the recording ends", until(lambda: e.proc is None, 60), str(win.log_lines[-4:]))
pump(1.0)
files = sorted(glob.glob(str(out / ("scr_" + case + "*.mp4"))))
dur = None
if files:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", files[-1]],
                       capture_output=True, text=True)
    try:
        dur = float(r.stdout.strip())
    except ValueError:
        dur = None
check("a file was left", bool(files), str(list(out.glob("*"))))
if case == "feeder":
    check("the start of the screen is known", e._screen_t0 is not None and 0 <= time.time() - e._screen_t0 < 120, str(e._screen_t0))
    check("the share ended by itself: a warning was shown", any(k == "warning" for k, _t, _x in e.messagebox.calls), str(e.messagebox.calls))
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "stream=duration", "-of", "csv=p=0", *files[-1:]],
                       capture_output=True, text=True).stdout.strip()
    check("the file holds what was recorded: a share of 4 s", dur is not None and 3.5 < dur < 6 and r and 3.5 < float(r) < 4.5, f"{dur} picture {r}")
    check("the log says why", any("Desktop sharing stopped" in l for l in win.log_lines), str(win.log_lines[-5:]))
if case == "stall":
    check("silence from the share ends the recording", any("no new picture" in l for l in win.log_lines), str(win.log_lines[-5:]))
    check("with a warning", any(k == "warning" for k, _t, _x in e.messagebox.calls))
if case == "manual":
    check("a manual Stop saves a playable file", dur is not None and dur > 1.5, str(dur))
    check("and shows no warning", not any(k == "warning" for k, _t, _x in e.messagebox.calls))
if case == "x11kill":
    check("a killed ffmpeg is reported", any(k == "warning" for k, _t, _x in e.messagebox.calls), str(e.messagebox.calls))
if case == "tray":
    check("the tray helper started", any("Recording in the background" in l or "tray" in l.lower() for l in win.log_lines), str(win.log_lines[-6:]))
    check("choosing Stop in the tray menu ended the recording", dur is not None and dur > 2, str(dur))
    check("the tray icon is gone and the window is back", e.tray is None and win.isVisible())
check("Start is available again", c.get("btn_start").isEnabled() and not c.get("btn_start").property("recording"))
e.shutdown()
win.close()
if watcher:
    watcher.kill()
print("\n" + ("ALL QT SCREEN PASSED" if not fails else f"{len(fails)} FAILED: {fails}"))
sys.exit(1 if fails else 0)
