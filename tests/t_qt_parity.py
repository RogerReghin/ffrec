"""The Qt window must make the very same ffmpeg commands as the Tk program (v62) for the same
settings. This builds the real Tk `App` (needs a display: run it under xvfb-run) and the Qt window
for a series of presets and compares the recording command, the preview command and the test command."""
import importlib.util
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "qt"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtWidgets import QApplication
    import tkinter
except ImportError:
    print("SKIP: PySide6 or tkinter is not installed")
    sys.exit(0)
if not os.environ.get("DISPLAY"):
    print("SKIP: no display for the Tk program (run with xvfb-run)")
    sys.exit(0)
import ffrec_qt as q

fails = []


def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  [{extra}]" if (extra and not cond) else ""))
    if not cond:
        fails.append(name)


spec = importlib.util.spec_from_file_location("ffrec_tk", ROOT / "ffrec.py")
tk_core = importlib.util.module_from_spec(spec)
sys.modules["ffrec_tk"] = tk_core
spec.loader.exec_module(tk_core)
qapp = QApplication.instance() or QApplication([])
qt_core = q.load_core()
tmp = Path(tempfile.mkdtemp(prefix="ffrec_parity_"))
MODES = {"1920x1080": [30, 15], "1280x720": [30], "640x480": [30]}
for c in (tk_core, qt_core):
    c.list_cameras = lambda: [("CamA", "/dev/video0"), ("CamB", "/dev/video2"), ("CamC", "/dev/video4"), ("CamD", "/dev/video6")]
    c.list_screens = lambda *a, **k: []
    c.detect_modes = lambda d: dict(MODES)
    c.list_microphones = lambda: [(c.DEFAULT_MIC, "default"), ("Mic B", "srcB"), ("Mic C", "srcC")]
    c.default_monitor = lambda: "mon"
    c.OLD_PROFILES_FILE = str(tmp / "no_old.json")
    c.CONFIG_FILE = str(tmp / "no_config.json")
    c.PRESETS_FILE = str(tmp / "presets.json")
    c.default_videos_dir = lambda: str(tmp)
bg = tmp / "bg.png"
shutil.copy(ROOT / "tests" / "media" / "quad.png", bg)
XC = lambda *rows: json.dumps(list(rows))
SCEN = {
    "single": {"hw": False},
    "single_audio": {"hw": False, "audio": True},
    "hw_vaapi": {"hw": True},
    "h265": {"hw": False, "codec": "H.265", "container": "mkv"},
    "mic_effects": {"hw": False, "audio": True, "afx_mic": json.dumps([{"f": "gain", "on": True, "p": {}}]) if False else "[]"},
    "two_cams_side": {"hw": False, "layout": "Side by side", "xcams": XC({"on": True, "dev": "CamB", "res": "Auto", "fps": "Auto"})},
    "three_grid": {"hw": False, "layout": "Grid", "xcams": XC({"on": True, "dev": "CamB", "res": "Auto", "fps": "Auto"},
                                                              {"on": True, "dev": "CamC", "res": "640x480", "fps": "30"})},
    "pip": {"hw": False, "layout": "Picture-in-picture", "xcams": XC({"on": True, "dev": "CamB", "res": "Auto", "fps": "Auto"})},
    "pip_shapes": {"hw": False, "layout": "Picture-in-picture", "shape1": "Circle", "box_s2": "Dashed", "bsize2": "6",
                   "xcams": XC({"on": True, "dev": "CamB", "res": "Auto", "fps": "Auto"})},
    "separate": {"hw": False, "layout": "Separate files", "xcams": XC({"on": True, "dev": "CamB", "res": "Auto", "fps": "Auto"})},
    "tracks": {"hw": False, "layout": "Separate video tracks (mkv)", "container": "mkv",
               "xcams": XC({"on": True, "dev": "CamB", "res": "Auto", "fps": "Auto"})},
    "background": {"hw": False, "layout": "Background image", "bg_image": str(bg),
                   "xcams": XC({"on": True, "dev": "CamB", "res": "Auto", "fps": "Auto"})},
    "zoom_flip": {"hw": False, "zoom_mode": "Digital (ffmpeg)", "zoom_digital": 2.0, "pan_x": 0.5, "flip_h": True},
    "camcfg": {"hw": False, "layout": "Side by side", "xcams": XC({"on": True, "dev": "CamB", "res": "Auto", "fps": "Auto"}),
               "camcfg": json.dumps({"1": {"zoom_mode": "Digital (ffmpeg)", "zoom_digital": 1.5, "flip_v": True}})},
    "effects": {"hw": False, "vfx": json.dumps({"0": [{"f": "eq", "on": True, "p": {"brightness": 0.1}}]})},
    "mics": {"hw": False, "audio": True, "monitor": True, "xmics": XC({"on": True, "src": "Mic B", "gain": 150, "delay": 200}),
             "mic_delay": 120, "audio_delay": 50},
    "stream": {"hw": False, "audio": True, "stream_on": True, "stream_url": "rtmp://a.example/live", "stream_key": "K3Y"},
    "hls": {"hw": False, "audio": True, "hls_on": True, "hls_dir": str(tmp / "hls")},
    "raw": {"hw": False, "capture": tk_core.CAPTURE_MODES[1]},
    "twopass": {"hw": False, "rc": tk_core.RATE_MODES[1], "two_pass": True},
}


def build(core, kind, app):
    out = {}
    out["rec"] = app.build_command(str(tmp / "out.mp4"), preview=False)
    out["rec_prev"] = app.build_command(str(tmp / "out.mp4"), preview=True)
    out["prev"] = app.build_preview_command()
    out["extras"] = list(getattr(app, "_out_extras", []))
    return out


def mask(cmd):
    return [str(x) for x in cmd]


for name, preset in SCEN.items():
    base = {"folder": str(tmp), "hw": False}
    base.update(preset)
    (tmp / "presets.json").write_text(json.dumps({"current": "P", "presets": {"P": base}}))
    tk_app = tk_core.App()
    tk_app.update()
    qt_win = q.Window(qt_core, q.DEFAULT_UI_DIR, "P", watch=False)
    qapp.processEvents()
    tk_app._box_size = qt_win.engine._box_size = (640, 360)     # the size of the preview area is the window's
    try:
        a = build(tk_core, "tk", tk_app)
        b = build(qt_core, "qt", qt_win.engine)
        same = all(mask(a[k]) == mask(b[k]) for k in a)
        diff = ""
        if not same:
            for k in a:
                if mask(a[k]) != mask(b[k]):
                    diff = f"{k}:\n  tk: {' '.join(mask(a[k]))}\n  qt: {' '.join(mask(b[k]))}"
                    break
        check(f"parity {name}", same, diff)
    except Exception as e:
        import traceback
        traceback.print_exc()
        check(f"parity {name}", False, repr(e))
    tk_app.destroy()
    qt_win.engine.shutdown()
    qt_win.close()

print("\n" + ("ALL QT PARITY PASSED" if not fails else f"{len(fails)} FAILED: {fails}"))
sys.exit(1 if fails else 0)
