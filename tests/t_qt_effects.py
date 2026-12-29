"""The text effects (font, border and opacity of the box, measured in pictures that ffmpeg really makes) and the sound effects
of each microphone and of the final mix. The devices are synthetic ffmpeg sources."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "qt"))
try:
    from PySide6.QtWidgets import QApplication
except ImportError:
    print("SKIP: PySide6 is not installed")
    sys.exit(0)
if not shutil.which("ffmpeg"):
    print("SKIP: ffmpeg is needed")
    sys.exit(0)
import ffrec_qt as q

fails = []


def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  [{extra}]" if (extra and not cond) else ""))
    if not cond:
        fails.append(name)


app = QApplication.instance() or QApplication([])
core = q.load_core()
tmp = Path(tempfile.mkdtemp(prefix="ffrec_qt_effects_"))
PRES = tmp / "presets.json"
q.use_presets_file(core, PRES)
core.list_cameras = lambda: [("CamA", "/dev/video0"), ("CamB", "/dev/video2")]
core.list_screens = lambda *a, **k: [("Screen X", "screen:x11:1920x1080+0+0")]
core.detect_modes = lambda d: {"1920x1080": [30], "1280x720": [30], "640x360": [30]}
core.list_microphones = lambda: [(core.DEFAULT_MIC, "default"), ("Mic B", "srcB"), ("Mic C", "srcC")]
core.default_monitor = lambda: "mon"
core.detect_caps = lambda dev, screen=False: {"hw_zoom": None, "hw_pan": {"pan_x": None, "pan_y": None},
                                              "hw_flip": {"flip_h": False, "flip_v": False}, "hw_af": None, "hw_focus": None}


def make(**preset):
    PRES.write_text(json.dumps({"current": "P", "presets": {"P": {"folder": str(tmp), "hw": False, "auto_sync": False, "res": "1920x1080", "audio": False,
                                                                 "device": "CamA", "preset": "ultrafast", **preset}}}))
    w = q.Window(core, q.DEFAULT_UI_DIR, "P", watch=False)
    app.processEvents()
    w.engine._box_size = (640, 360)
    return w


# ------------------------------------------------------------------ 1. the text effects
def text(**p):
    return [{"f": "text", "on": True, "p": {"text": "Hill", "opacity": 100, "boxcolour": "#0000ff", **p}}]


def box(command, size):
    """(left, top, right, bottom) of what is blue in the first picture of a command with white cameras, in parts of its height."""
    c = list(map(str, command))
    while "v4l2" in c or "x11grab" in c:
        f = next(i for i, x in enumerate(c) if x in ("v4l2", "x11grab"))
        end = c.index("-i", f)
        opts = c[f:end]
        c[f - 1:end + 2] = ["-f", "lavfi", "-i", f"color=white:s={opts[opts.index('-video_size') + 1]}:r=30"]
    w, h = size
    d = subprocess.run(c, capture_output=True, timeout=60, stdin=subprocess.DEVNULL) if c[-1] != "pipe:1" else None
    if d is None:
        c[-3:] = ["-frames:v", "1", "-f", "rawvideo", "pipe:1"]
        d = subprocess.run(c, capture_output=True, timeout=60, stdin=subprocess.DEVNULL)
    raw = d.stdout[:w * h * 3]
    if len(raw) < w * h * 3:
        return (d.stderr or b"")[-400:].decode(errors="replace")
    found = [k for k, (r, b) in enumerate(zip(raw[::3], raw[2::3])) if r < 90 and b > 150]        # (black is around cameras side by side)
    rows, cols = sorted({k // w for k in found}), sorted({k % w for k in found})
    return tuple(n / h for n in (cols[0], rows[0], cols[-1] + 1, rows[-1] + 1)) if rows else "no box"


def recorded(w):
    """The same for a recording: its first picture is read from the file."""
    out = tmp / "r.mkv"
    c = list(map(str, w.engine.build_command(str(out))))
    c[-1:] = ["-t", "0.2", "-y", str(out)]
    while "v4l2" in c or "x11grab" in c:
        f = next(i for i, x in enumerate(c) if x in ("v4l2", "x11grab"))
        end = c.index("-i", f)
        opts = c[f:end]
        c[f - 1:end + 2] = ["-f", "lavfi", "-i", f"color=white:s={opts[opts.index('-video_size') + 1]}:r=30"]
    r = subprocess.run(c, capture_output=True, timeout=90, stdin=subprocess.DEVNULL)
    if r.returncode:
        return r.stderr[-400:].decode(errors="replace")
    size = tuple(map(int, subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width,height", "-of", "csv=p=0:s=x", str(out)],
                                         capture_output=True, text=True).stdout.split()[0].split("x")))
    return box(["ffmpeg", "-v", "error", "-i", str(out), "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"], size)


def near(got, want, tol):
    return isinstance(got, tuple) and all(abs(a - b) <= tol for a, b in zip(got, want))


Z2 = {"zoom_mode": core.ZOOM_DIGITAL, "zoom_digital": 2.0}
ZOOMPAN = [{"f": "zoompan", "on": True, "p": {}}]
CAM2 = json.dumps([{"on": True, "dev": "CamB", "res": "1920x1080", "fps": "30"}])
for name, more, key, before in (("one camera", {}, "0", []), ("a camera with zoom", Z2, "0", []), ("after the effect that zooms", {}, "0", ZOOMPAN),
                                ("the whole video", {}, "all", []), ("the whole video with zoom", Z2, "all", []), ("a screen", {"device": "Screen X", "res": "1280x720"}, "0", []),
                                ("two cameras, camera 2", {"xcams": CAM2, "layout": core.LAYOUT_SIDE}, "1", []),
                                ("two cameras, the whole video", {"xcams": CAM2, "layout": core.LAYOUT_SIDE}, "all", [])):
    got = {}
    for border in (0, 5):
        w = make(vfx=json.dumps({key: before + text(pos="Centre", size=10, border=border)}), **more)
        pv = list(map(str, w.engine.build_preview_command()))
        got[border] = recorded(w), box(pv, w.engine._preview_dims())
        w.close()
    for k, where in enumerate(("recording", "preview")):
        a, b = got[0][k], got[5][k]
        # side by side, each camera has half of the width, so its own height is not the one of the picture
        full = 0.05 if key == "all" or "xcams" not in more else None
        grown = [abs(x - y) for x, y in zip(a, b)] if isinstance(a, tuple) and isinstance(b, tuple) else []
        check(f"1a {name}, {where}: the border has the same size on all sides", len(grown) == 4 and max(grown) - min(grown) < 0.012 and min(grown) > 0.015, f"{a} {b}")
        if full:
            check(f"1b {name}, {where}: and it is 5% of the height", grown and all(abs(g - full) < 0.008 for g in grown), str(grown))
    check(f"1c {name}: the preview shows what is recorded", near(got[5][0], got[5][1] if isinstance(got[5][1], tuple) else (), 0.012) and isinstance(got[5][1], tuple), str(got[5]))

for pos, want in (("Top left", (20 / 1080, 20 / 1080, None, None)), ("Bottom right", (None, None, 1900 / 1080, 1060 / 1080))):
    for border in (0, 1.2, 10):
        w = make(vfx=json.dumps({"0": text(pos=pos, border=border)}))
        got = recorded(w)
        w.close()
        check(f"1d {pos}, border {border}%: the box keeps its distance from the edge",
              isinstance(got, tuple) and all(b is None or abs(a - b) < 0.004 for a, b in zip(got, want)), str(got))


def chain(**p):
    return core.fx_chain(core.VFX, [{"f": "text", "p": p}], {"w": 1920, "h": 1080})


check("1e a text of an older preset gets the small border", ":boxborderw=13" in chain(text="A") and "@0.55:" in chain(text="A"), chain(text="A"))
check("1f the opacity", "@0.2:" in chain(opacity=20) and "@0:" in chain(opacity=0) and "@1:" in chain(opacity=100))
check("1g no box: no border, and the text stays where it was", "box" not in chain(box=False, pos="Top left", border=10) and "x=20:y=20:" in chain(box=False, pos="Top left", border=10))
clock = core.fx_chain(core.VFX, [{"f": "clock", "p": {"border": 5, "opacity": 80}}], {"w": 1920, "h": 1080})
check("1h the clock has them too", "boxborderw=54" in clock and "@0.8:" in clock and "y=74:" in clock, clock)

# ---- the font
core._CAPS["fonts"] = {"beta": "/f/beta.ttf", "Alpha": "/f/alpha.ttf", "Gamma": "/f/gamma.ttf"}
core._CAPS["font"] = "/f/system.ttf"
check("1i the chosen font", "fontfile=/f/beta.ttf:" in chain(font="beta"))
check("1j without a choice, or when it is not installed: the font of the system", all("fontfile=/f/system.ttf:" in chain(font=f) for f in ("", "Missing")))
w = make(vfx=json.dumps({"0": text(font="Missing")}))
fx = w.effects
cb = fx.fx_video.findChild(q.QComboBox, "fx_font")
check("1k the list: the default, the fonts from A to Z, and a missing one that was chosen", [cb.itemText(i) for i in range(cb.count())] == ["Default", "Alpha", "beta", "Gamma", "Missing (not installed)"]
      and cb.currentText() == "Missing (not installed)")
cb.setCurrentText("beta")
check("1l the choice is kept in the preset", json.loads(w.cfg["vfx"])["0"][0]["p"]["font"] == "beta")
cb.setCurrentIndex(0)
check("1m and the default is no name", json.loads(w.cfg["vfx"])["0"][0]["p"]["font"] == "")
w.close()

# ------------------------------------------------------------------ 2. sound effects of one microphone, or of the final mix
HP = [{"f": "highpass", "on": True, "p": {}}]
TWO = {"audio": True, "asource": "Mic B", "xmics": json.dumps([{"on": True, "src": "Mic C"}, {"on": False, "src": "Mic B"}])}


def sounds(w):
    """{pulse source: its filter chain}, and the chain of the mix, of a recording"""
    c = list(map(str, w.engine.build_command(str(tmp / "o.mp4"))))
    parts = c[c.index("-filter_complex") + 1].split(";")
    srcs = [c[i + 1] for i, x in enumerate(c) if x == "-i"]
    return {srcs[int(m.group(1))]: p for p in parts if (m := re.match(r"\[(\d+):a\]", p))}, next((p for p in parts if "amix" in p), "")


def items(cb):
    return [cb.itemText(i) for i in range(cb.count())]


w = make(**TWO)
fx, cb = w.effects, w.effects.get("cb_fxmic")
check("2a the final mix and the microphones in use", items(cb) == [fx.MIX, "Microphone 1 – Mic B", "Microphone 2 – Mic C"] and cb.currentIndex() == 1, str(items(cb)))
fx.fx_sound.add("highpass")
cb.setCurrentIndex(2)
check("2b each microphone has its own list", fx.fx_sound.stack == [])
check("2c the sound test follows the choice", fx.get("cb_atest_src").currentText() == "Mic C")
fx.fx_sound.add("lowpass")
cb.setCurrentIndex(0)
check("2d and the final mix too", fx.fx_sound.stack == [] and fx.get("cb_atest_src").currentText() == "Mic C")
fx.fx_sound.add("volume")
each, mix = sounds(w)
check("2e in the recording, every microphone has only its own effects", "highpass" in each["srcB"] and "lowpass" not in each["srcB"]
      and "lowpass" in each["srcC"] and "highpass" not in each["srcC"], str(each))
check("2f and the mix has those of the final mix, after the mixing", "volume=0dB" in mix.split("amix")[1] and "volume=0dB" not in "".join(each.values()), mix)
w.pages["audio"].get("cfg_mic3_on").setChecked(True)
app.processEvents()
w.show_tab("effects")
fx.refresh()
check("2g a microphone that is ticked comes on the list", items(cb)[-1] == "Microphone 3 – Mic B" and cb.currentIndex() == 0, str(items(cb)))
cb.setCurrentIndex(2)
w.pages["audio"].get("cfg_mic2_on").setChecked(False)
fx.refresh()
check("2h one that is not in use leaves it, and the first one is shown", items(cb) == [fx.MIX, "Microphone 1 – Mic B", "Microphone 3 – Mic B"]
      and fx.mic_target == 0 and [x["f"] for x in fx.fx_sound.stack] == ["highpass"], str(items(cb)))
w.pages["audio"].get("cfg_mic2_on").setChecked(True)
fx.refresh()
cb.setCurrentIndex(2)
check("2i its effects are kept", [x["f"] for x in fx.fx_sound.stack] == ["lowpass"])

# the sound test: what step 3 applies
used = {}
for label, target in (("Mic C", 0), ("Mic B", 0), ("Mic B", 2), (core.DEFAULT_MIC, 1), (core.DEFAULT_MIC, "all"), (fx.SYSTEM, 0)):
    fx.job, fx.mic_target = {"label": label}, target
    used[label[:6], target] = [who for who, _s in fx.test_stacks()], [n for n in ("highpass", "lowpass", "volume") if n in fx.audio_filters()]
check("2j the sound test: the effects of the recorded microphone and of the final mix", used["Mic C", 0] == (["Microphone 2", "Final mix"], ["lowpass", "volume"])
      and used["Mic B", 0] == (["Microphone 1", "Final mix"], ["highpass", "volume"]), str(used))
check("2k the same microphone twice, or one not in use: the chosen one", used["Mic B", 2][0][0] == "Microphone 3" and used[core.DEFAULT_MIC[:6], 1][0][0] == "Microphone 2", str(used))
check("2l without a chosen one, and for the system sound: only the final mix", used[core.DEFAULT_MIC[:6], "all"] == used[fx.SYSTEM[:6], 0] == (["Final mix"], ["volume"]), str(used))
w.close()

w = make(**{**TWO, "audio": False, "xmics": "[]", "audio_sys": True})
check("2m without a microphone there is only the final mix", items(w.effects.get("cb_fxmic")) == [w.effects.MIX] and w.effects.mic_target == "all")
w.close()

w = make(**TWO, afx_mic=json.dumps(HP))
each, _mix = sounds(w)
check("2n an older preset: its one list is for every microphone", all("highpass" in c for c in each.values()) and len(each) == 2, str(each))
w.effects.get("cb_fxmic").setCurrentIndex(2)
check("2o and is shown for each", [x["f"] for x in w.effects.fx_sound.stack] == ["highpass"])
w.effects.fx_sound.clear()
each, _mix = sounds(w)
check("2p a change for one leaves the others", "highpass" in each["srcB"] and "highpass" not in each["srcC"], str(each))
w.close()
check("2q broken lists do no harm", all(core.mic_stacks(t) == {str(i): [] for i in range(4)} for t in ("", None, "{", "3", '"x"', "{}")))

print("\n" + ("ALL QT EFFECT CHECKS PASSED" if not fails else f"{len(fails)} FAILED: {fails}"))
sys.exit(1 if fails else 0)
