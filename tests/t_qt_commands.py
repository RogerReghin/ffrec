"""The ffmpeg commands made for a series of presets must stay the same. They are kept in commands.json, which was
written by the last version that still had the Tk window (v1.63.0), so this also shows that nothing was lost with it.
After a wanted change of a command: check the differences, then run this file with --write."""
import json
import os
import random
import re
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "qt"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["DISPLAY"] = ":77"                    # it is part of the commands that record an X11 screen
try:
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


STORE = Path(os.environ.get("COMMANDS", ROOT / "tests" / "commands.json"))
WRITE = "--write" in sys.argv
app = QApplication.instance() or QApplication([])
core = q.load_core()
tmp = Path(tempfile.mkdtemp(prefix="ffrec_commands_"))
MODES = {"1920x1080": [30, 15], "1280x720": [30], "640x480": [30]}
core.list_cameras = lambda: [("CamA", "/dev/video0"), ("CamB", "/dev/video2"), ("CamC", "/dev/video4"), ("CamD", "/dev/video6")]
core.list_screens = lambda *a, **k: [("Screen X", "screen:x11:1920x1080+0+0")]
core.detect_modes = lambda d: dict(MODES)
core.list_microphones = lambda: [(core.DEFAULT_MIC, "default"), ("Mic B", "srcB"), ("Mic C", "srcC")]
core.default_monitor = lambda: "mon"
q.use_presets_file(core, tmp / "presets.json")
core.default_videos_dir = lambda: str(tmp)
bg = tmp / "bg.png"
shutil.copy(ROOT / "tests" / "media" / "quad.png", bg)
XC = lambda *rows: json.dumps(list(rows))
SCEN = {
    "single": {"hw": False},
    "single_audio": {"hw": False, "audio": True},
    "hw_vaapi": {"hw": True},
    "h265": {"hw": False, "codec": "H.265", "container": "mkv"},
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
    "background_2x2": {"hw": False, "layout": "Background image", "bg_image": str(bg), "bg_arr": "All cameras in the same size (2x2)",
                       "xcams": XC({"on": True, "dev": "CamB", "res": "Auto", "fps": "Auto"}, {"on": True, "dev": "CamC", "res": "Auto", "fps": "Auto"}, {"on": True, "dev": "CamD", "res": "Auto", "fps": "Auto"})},
    "zoom_flip": {"hw": False, "zoom_mode": "Digital (ffmpeg)", "zoom_digital": 2.0, "pan_x": 0.5, "flip_h": True},
    "camcfg": {"hw": False, "layout": "Side by side", "xcams": XC({"on": True, "dev": "CamB", "res": "Auto", "fps": "Auto"}),
               "camcfg": json.dumps({"1": {"zoom_mode": "Digital (ffmpeg)", "zoom_digital": 1.5, "flip_v": True}})},
    "effects": {"hw": False, "vfx": json.dumps({"0": [{"f": "eq", "on": True, "p": {"brightness": 0.1}}]})},
    "mics": {"hw": False, "audio": True, "monitor": True, "xmics": XC({"on": True, "src": "Mic B", "gain": 150, "delay": 200}),
             "mic_delay": 120, "audio_delay": 50},
    "stream": {"hw": False, "audio": True, "stream_on": True, "stream_url": "rtmp://a.example/live", "stream_key": "K3Y"},
    "hls": {"hw": False, "audio": True, "hls_on": True, "hls_dir": str(tmp / "hls")},
    "raw": {"hw": False, "capture": core.CAPTURE_MODES[1]},
    "twopass": {"hw": False, "rc": core.RATE_MODES[1], "two_pass": True},
    "nvenc": {"hw": True, "hwapi": "NVENC", "codec": "H.265", "rc": core.RATE_MODES[1]},
    "vp9": {"hw": False, "codec": "VP9", "container": "webm", "audio": True, "acodec": "Opus"},
    "av1_cbr": {"hw": False, "codec": "AV1", "rc": core.RATE_MODES[2], "container": "mkv"},
    "pip_free": {"hw": False, "layout": "Picture-in-picture", "free_move": True, "mx2": -50, "my2": 40, "xcams": XC({"on": True, "dev": "CamB", "res": "Auto", "fps": "Auto"})},
    "pip_four": {"hw": False, "layout": "Picture-in-picture", "pip_grid": "5x5", "shape2": "Ellipse", "mx2": -50, "my3": 40,
                 "xcams": XC(*[{"on": True, "dev": d, "res": "Auto", "fps": "Auto"} for d in ("CamB", "CamC", "CamD")])},
    "tee": {"hw": False, "audio": True, "one_encode": True, "stream_on": True, "stream_url": "rtmp://a.example/live", "stream_key": "K",
            "hls_on": True, "hls_dir": str(tmp / "hls"), "dash_on": True, "dash_dir": str(tmp / "dash")},
    "raw_later": {"hw": False, "capture": core.CAPTURE_MODES[2], "audio": True},
    "screen_x11": {"hw": False, "device": "Screen X", "res": "1280x720", "audio": True},
    "screen_and_cam": {"hw": False, "device": "Screen X", "layout": "Picture-in-picture",
                       "xcams": XC({"on": True, "dev": "CamA", "res": "640x480", "fps": "30"})},
    "smaller_screen_and_cam": {"hw": False, "device": "Screen X", "res": "1280x720", "layout": "Picture-in-picture",
                               "xcams": XC({"on": True, "dev": "CamA", "res": "640x480", "fps": "30"})},
    "one_clock": {"hw": False, "device": "Screen X", "layout": "Picture-in-picture", "audio": True, "auto_sync": True, "mic_delay": 70, "vdelay2": 90,
                  "xcams": XC({"on": True, "dev": "CamA", "res": "640x480", "fps": "30"})},
    "linked_mic": {"hw": False, "device": "Screen X", "layout": "Background image", "bg_image": str(bg), "audio": True, "auto_sync": True,
                   "aud1": "System sound", "aud2": "Microphone 1", "xcams": XC({"on": True, "dev": "CamA", "res": "640x480", "fps": "30"}),
                   "xmics": XC({"on": True, "src": "Mic B", "gain": 100, "delay": 0})},
    "own_tracks": {"hw": False, "layout": "Side by side", "audio": True, "sound_tracks": True, "duck_on": True, "aud1": core.AUD_MICS_SYS,
                   "xcams": XC({"on": True, "dev": "CamB", "res": "Auto", "fps": "Auto"}), "xmics": XC({"on": True, "src": "Mic B", "gain": 50, "delay": 0}),
                   "stream_on": True, "stream_url": "rtmp://a.example/live", "stream_key": "K"},
    "area": {"hw": False, "device": "Screen X", "area": "320,180,1280,720", "layout": "Picture-in-picture", "audio": True, "auto_sync": True,
             "xcams": XC({"on": True, "dev": "CamA", "res": "640x480", "fps": "30"})},
    "sound_effects": {"hw": False, "audio": True, "afx": json.dumps({"mic": [{"f": k, "on": True, "p": {}} for k in list(core.AFX)[:4]],
                                                                   "master": [{"f": list(core.AFX)[-1], "on": True, "p": {}}]})},
    "every_picture_effect": {"hw": False, "vfx": json.dumps({"0": [{"f": k, "on": True, "p": {}} for k in core.VFX if k not in ("lut", "logo", "chroma")]})},
    "whole_video_and_camera_effects": {"hw": False, "layout": "Side by side", "vfx": json.dumps({
        "all": [{"f": "vignette", "on": True, "p": {}}], "1": [{"f": "hue", "on": True, "p": {}}]}),
                                       "xcams": XC({"on": True, "dev": "CamB", "res": "Auto", "fps": "Auto"})},
    "border_alone": {"hw": False, "box_s1": "Solid", "bsize1": "8", "box_touched": "0"},
    "mixers": {"hw": False, "audio": True, "layout": "Separate files", "aud1": "Microphone 1", "aud2": "Microphone 2",
               "xmics": XC({"on": True, "src": "Mic B", "gain": 80, "delay": 0}),
               "xcams": XC({"on": True, "dev": "CamB", "res": "Auto", "fps": "Auto"})},
    "files_on_a_background": {"look": 2, "layout": "Background image", "bg_image": str(bg), "save_sources": "In separate files", "audio": True, "shape1": "Circle",
                              "xcams": XC({"on": True, "dev": "CamB", "res": "Auto", "fps": "Auto"})},
    "tracks_with_a_stream": {"look": 2, "layout": "Picture-in-picture", "container": "mkv", "save_sources": "In separate tracks (mkv)", "audio": True, "sound_tracks": True,
                             "hls_on": True, "hls_dir": str(tmp / "hls"), "xcams": XC({"on": True, "dev": "CamB", "res": "Auto", "fps": "Auto"})},
}

OLD = [*core.LAYOUTS, *core.OLD_LAYOUTS]          # presets up to v1.65.11 have these too
rnd = random.Random(7)
for n in range(int(os.environ.get("RANDOM_PRESETS", 40))):        # and presets with many settings at once
    pick = lambda *a: rnd.choice(a)
    p = {"hw": pick(True, False), "hwapi": pick(*core.HW_APIS), "codec": pick(*core.VIDEO_CODECS), "rc": pick(*core.RATE_MODES),
         "layout": pick(*OLD), "capture": pick(*core.CAPTURE_MODES), "container": pick("mp4", "mkv"), "res": pick(*MODES),
         "audio": pick(True, False), "monitor": pick(True, False), "acodec": pick(*core.AUDIO_CODECS), "audio_delay": pick(0, 200, -150),
         "pip_grid": pick(*core.PIP_GRIDS), "flip_h": pick(True, False), "zoom_digital": pick(1.0, 2.5), "zoom_mode": pick("Digital (ffmpeg)", core.DEFAULTS["zoom_mode"]),
         "one_encode": pick(True, False), "hls_on": pick(True, False), "hls_dir": str(tmp / "hls"), "two_pass": pick(True, False),
         "bg_image": pick("", str(bg)), "bg_size": pick(*core.BG_SIZES), "bg_arr": pick(*core.BG_ARRANGEMENTS[:5]), "preview_all": pick(True, False),
         "xcams": XC(*[{"on": pick(True, False), "dev": d, "res": pick("Auto", *MODES), "fps": pick("Auto", "30")} for d in ("CamB", "CamC", "CamD")]),
         "xmics": XC({"on": pick(True, False), "src": "Mic B", "gain": pick(50, 100), "delay": pick(0, 300)}),
         "vfx": json.dumps({pick("0", "1"): [{"f": pick("eq", "blur", "sharpen"), "on": True, "p": {}}]})}
    for i in range(4):                           # (the shapes and boxes of v1.65.10: old presets keep their look)
        p.update({core.SHAPE_KEYS[i]: pick("Rectangle", "Rounded rectangle", "Ellipse", "Circle"), core.BOXS_KEYS[i]: pick("Solid", "Transparent", "None"), core.BSIZE_KEYS[i]: pick("Auto", "8"),
                  core.MX_KEYS[i]: pick(0, 30, -60), core.VDELAY_KEYS[i]: pick(0, 250), core.AUD_KEYS[i]: pick("None", "Mix of all sources", "Microphone 1")})
    SCEN[f"random_{n}"] = p


def plain(arg):
    """An argument without what depends on the computer: the folders and the user's number."""
    arg = str(arg).replace(str(tmp), "TMP").replace(str(ROOT), "ROOT")
    return re.sub(r"[^\s=:]*/ffrec-text-\d+/", "TEXT/", arg)


def commands(name, preset):
    base = {"folder": str(tmp), "hw": False, "auto_sync": False, "aud1": "Mix of all sources"}    # (other defaults since v1.65.5)
    base.update(preset)
    (tmp / "presets.json").write_text(json.dumps({"current": "P", "presets": {"P": base}}))
    w = q.Window(core, q.DEFAULT_UI_DIR, "P", watch=False)
    app.processEvents()
    e = w.engine
    e._box_size = (640, 360)                     # the size of the preview area is the window's
    core._font_file = lambda *_a: "FONT"             # every computer has other fonts
    out = {}
    for key, make in (("record", lambda: e.build_command(str(tmp / "out.mp4"), preview=False)),
                      ("record_preview", lambda: e.build_command(str(tmp / "out.mp4"), preview=True)),
                      ("preview", e.build_preview_command), ("test", lambda: e._build_test_cam(0))):
        try:
            out[key] = [plain(x) for x in make()]
        except Exception as err:                 # a preset that is refused must stay refused
            out[key] = [f"{type(err).__name__}: {err}".replace(str(tmp), "TMP")]
    out["extra files"] = [str(x).replace(str(tmp), "TMP") for x in getattr(e, "_out_extras", [])]
    e.shutdown()
    w.close()
    w.deleteLater()
    app.processEvents()
    return out


known = {} if WRITE else json.loads(STORE.read_text())
made = {}
for name, preset in SCEN.items():
    made[name] = got = commands(name, preset)
    if not WRITE:
        want = known.get(name, {})
        diff = next((f"{k}: was {' '.join(want.get(k, ['nothing']))} -- is {' '.join(v)}" for k, v in got.items() if v != want.get(k)), "")
        check(f"{name}: the commands are the same", got == want, diff[:1500])
# a picture that has its size already is not scaled a second time in another format: that cost 40% of the CPU of a recording
twice = [name for name, got in made.items() if any("flags=bilinear,scale=" in x for v in got.values() for x in v)]
check("a zoomed or smaller picture is converted once, when it is resized", not twice, str(twice))
if WRITE:
    STORE.write_text(json.dumps(made, indent=0, sort_keys=True) + "\n")
    print(f"ok   {len(made)} presets written to {STORE}")
    print("with an error:", {k: [x[0] for x in v.values() if x and "Error" in x[0]] for k, v in made.items() if any(x and "Error" in x[0] for x in v.values())})
print("\n" + ("ALL QT COMMANDS PASSED" if not fails else f"{len(fails)} FAILED: {fails}"))
sys.exit(1 if fails else 0)
