"""The text effects (font, border and opacity of the box, measured in pictures that ffmpeg really makes) and the sound effects
of each microphone and of the final mix. The devices are synthetic ffmpeg sources."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "qt"))
try:
    from PySide6.QtWidgets import QApplication, QWidget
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


# a text with special characters is drawn as it is, and not left out
shown = {}
for word in ("I", "100 %", "50% & more", "a\\b", "It's: {x}"):
    w = make(vfx=json.dumps({"0": text(pos="Centre", text=word, border=0)}))
    got = recorded(w)
    w.close()
    shown[word] = got[2] - got[0] if isinstance(got, tuple) else got
check("1o a text with % or \\ is drawn", all(isinstance(x, float) and (n == "I" or x > shown["I"] * 2) for n, x in shown.items()), str(shown))


def chain(**p):
    return core.fx_chain(core.VFX, [{"f": "text", "p": p}], {"w": 1920, "h": 1080})


check("1e a text of an older preset gets the small border", ":boxborderw=13" in chain(text="A") and "@0.55:" in chain(text="A"), chain(text="A"))
check("1f the opacity", "@0.2:" in chain(opacity=20) and "@0:" in chain(opacity=0) and "@1:" in chain(opacity=100))
check("1g no box: no border, and the text stays where it was", "box" not in chain(box=False, pos="Top left", border=10) and "x=20:y=20:" in chain(box=False, pos="Top left", border=10))
clock = core.fx_chain(core.VFX, [{"f": "clock", "p": {"border": 5, "opacity": 80}}], {"w": 1920, "h": 1080})
check("1h the clock has them too", "boxborderw=54" in clock and "@0.8:" in clock and "y=74:" in clock, clock)

clock = core.fx_chain(core.VFX, [{"f": "clock", "p": {"boxcolour": "#0000ff"}}], {"w": 1920, "h": 1080})
check("1n and a color for its box, black in older presets", "boxcolor=0x0000ff@0.55" in clock
      and "boxcolor=0x000000@0.55" in core.fx_chain(core.VFX, [{"f": "clock", "p": {}}], {"w": 1920, "h": 1080}), clock)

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
for k in ("fonts", "font"):
    core._CAPS.pop(k)                                         # the real fonts again

# ------------------------------------------------------------------ 3. the animated logo
def ff(*a):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *a], check=True, timeout=60, stdin=subprocess.DEVNULL)


# 0.5 s red, 0.5 s blue: a square in the middle of a transparent picture
ANIM = ["-filter_complex", "color=red:s=100x100:r=10:d=0.5[a];color=blue:s=100x100:r=10:d=0.5[b];[a][b]concat,format=rgba,pad=200:200:50:50:color=black@0"]
P = {n: str(tmp / n) for n in ("a.gif", "a.apng", "a, [b]'s.mov", "p.mov", "a.webm", "vp8.webm", "a.webp", "uneven.gif", "still.png", "still.webp", "still.gif", "still.jpg", "text.gif")}
ff(*ANIM[:1], ANIM[1] + ",split[x][y];[x]palettegen[p];[y][p]paletteuse", P["a.gif"])
ff(*ANIM, "-c:v", "apng", "-plays", "0", "-f", "apng", P["a.apng"])
ff(*ANIM, "-c:v", "qtrle", P["a, [b]'s.mov"])
ff(*ANIM, "-c:v", "prores_ks", "-profile:v", "4444", "-pix_fmt", "yuva444p10le", P["p.mov"])
ff(*ANIM, "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", P["a.webm"])
ff(*ANIM, "-c:v", "libvpx", "-pix_fmt", "yuva420p", "-auto-alt-ref", "0", P["vp8.webm"])
ff("-filter_complex", "color=red:s=100x100:r=10:d=0.1[a];color=blue:s=100x100:r=10:d=0.1[b];[a][b]concat,setpts='if(eq(N,0),0,0.2/TB)',format=rgb8",
   "-fps_mode", "passthrough", "-final_delay", "80", P["uneven.gif"])      # 0.2 s red, 0.8 s blue
for n in ("still.png", "still.gif", "still.jpg"):
    ff("-f", "lavfi", "-i", "color=red:s=100x100", "-frames:v", "1", "-update", "1", P[n])
Path(P["a.webp"]).write_bytes(b"RIFF\x40\0\0\0WEBPVP8X\x0a\0\0\0\x12\0\0\0" + bytes(60))
Path(P["still.webp"]).write_bytes(b"RIFF\x40\0\0\0WEBPVP8X\x0a\0\0\0\x10\0\0\0" + bytes(60))
Path(P["text.gif"]).write_text("this is not a picture")


def logo(name, **p):
    return [{"f": "logo", "on": True, "p": {"file": P[name], "size": 50, "opacity": 100, "pos": "Centre", **p}}]


def played(command, size, seconds):
    """What a white picture shows for `seconds`, once every 0.1 s: R, B or . in the middle of the logo, and the same at its transparent edge."""
    c = list(map(str, command))
    while "v4l2" in c:
        f = c.index("v4l2")
        end = c.index("-i", f)
        opts = c[f:end]
        c[f - 1:end + 2] = ["-f", "lavfi", "-i", f"color=white:s={opts[opts.index('-video_size') + 1]}:r=30:d={seconds}"]
    if c[-1] == "pipe:1":
        c[-3:] = ["-f", "rawvideo", str(tmp / "raw")]
        c.insert(1, "-y")
    try:
        r = subprocess.run(c, capture_output=True, timeout=60, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return "it does not end", ""
    out = c[-1]
    if out.endswith("mkv"):
        ff("-i", out, "-pix_fmt", "rgb24", "-f", "rawvideo", str(tmp / "raw"))
    d, (w, h) = (tmp / "raw").read_bytes(), size
    n, rate = len(d) // (w * h * 3), len(d) / (w * h * 3) / seconds
    if n < 5:
        return r.stderr[-300:].decode(errors="replace"), ""

    def at(x, y):
        s = ""
        for t in range(seconds * 10):
            k = (min(n - 1, int((t / 10 + 0.05) * rate)) * w * h + int(y) * w + int(x)) * 3
            red, _g, blue = d[k:k + 3]
            s += "R" if red > 150 and blue < 100 else "B" if blue > 150 and red < 100 else "." if min(d[k:k + 3]) > 220 else "?"
        return s
    (tmp / "raw").unlink()
    return at(w / 2, h / 2), at(w / 2 - w * 0.25 + w * 0.05, h / 2)


def same(got, want):
    """The colors, with one step of tolerance where they change."""
    return len(got) == len(want) and all(g == x or g in want[max(0, i - 1):i + 2] for i, (g, x) in enumerate(zip(got, want)))


def both(key="0", secs=3, **p):
    w = make(vfx=json.dumps({key: logo(**p)}), res="640x360")
    rec = list(map(str, w.engine.build_command(str(tmp / "l.mkv"))))
    rec.insert(1, "-y")
    got = played(rec, (640, 360), secs), played(w.engine.build_preview_command(), w.engine._preview_dims(), secs)
    w.close()
    return got


RB = "RRRRRBBBBB"
for n in ("a.gif", "a.apng", "a, [b]'s.mov", "p.mov", "a.webm", "vp8.webm"):
    for where, (mid, edge) in zip(("recording", "preview"), both(name=n, key="all" if n == "a.gif" else "0")):
        check(f"3a {n}, {where}: it repeats, and ends with the video", same(mid, RB * 3), mid)
        check(f"3b {n}, {where}: the transparent part shows the video", edge == "." * 30, edge)
(mid, _e), (mid2, _e) = both(name="uneven.gif")
check("3c pictures of uneven length keep their own times", same(mid, "RRBBBBBBBB" * 3) and same(mid2, "RRBBBBBBBB" * 3), f"{mid} {mid2}")
(mid, _e), (mid2, _e) = both(name="a.gif", secs=2, repeat=False)
check("3d without repeating it stays on its last picture", same(mid, RB + "B" * 10) and same(mid2, RB + "B" * 10), f"{mid} {mid2}")
(mid, _e), (mid2, _e) = both(name="still.gif", secs=1)
check("3e a GIF with one picture", mid == mid2 == "R" * 10, f"{mid} {mid2}")


# ---- its size: a blue logo, measured (left, top, right, bottom, in parts of the height)
for n, geo in (("square", "300x300"), ("wide", "400x100"), ("tall", "240x360"), ("larger than the video", "3000x1500")):
    P[n] = str(tmp / f"{n}.png")
    ff("-f", "lavfi", "-i", f"color=blue:s={geo}", "-frames:v", "1", "-update", "1", P[n])
for n, prop in (("square", 1), ("wide", 4), ("tall", 2 / 3), ("larger than the video", 2)):
    for key, more in (("0", {}), ("all", {"xcams": CAM2, "layout": core.LAYOUT_SIDE})):
        w = make(vfx=json.dumps({key: logo(n, size=20)}), **more)
        got = recorded(w), box(w.engine.build_preview_command(), w.engine._preview_dims())
        aspect = w.engine._preview_dims()[0] / w.engine._preview_dims()[1]
        w.close()
        for where, b in zip(("recording", "preview"), got):
            wide, high = (b[2] - b[0], b[3] - b[1]) if isinstance(b, tuple) else (0, 0)
            check(f"3m a logo ({n}), {where}, {'two cameras' if more else 'one camera'}: 20% of the width, with its own proportions",
                  abs(wide / aspect - 0.2) < 0.008 and abs(high - wide / prop) < 0.012, f"{b} {aspect}")


# ---- moved from its place
def text_box(**p):
    return [{"f": "text", "on": True, "p": {"text": "Hill", "size": 8, "opacity": 100, "boxcolour": "#0000ff", **p}}]


for n, make_it in (("logo", lambda **p: logo("square", size=10, **p)), ("text", text_box)):
    for key, more in (("0", {}), ("0", Z2), ("1", {"xcams": CAM2, "layout": core.LAYOUT_SIDE}), ("all", {"xcams": CAM2, "layout": core.LAYOUT_SIDE})):
        what = f"{n}, {'camera ' + str(int(key) + 1) if key != 'all' else 'the whole video'}{' with zoom' if more is Z2 else ''}"
        got = {}
        for mv in ((0, 0), (-30.5, -20.3)):
            w = make(vfx=json.dumps({key: make_it(pos="Bottom right", mx=mv[0], my=mv[1])}), **more)
            got[mv] = recorded(w), box(w.engine.build_preview_command(), w.engine._preview_dims())
            w.close()
        ok = all(isinstance(b, tuple) for pair in got.values() for b in pair)
        a, b = got.values()
        part = 0.5 if key == "1" else 1                           # (a camera beside another one has half of the width, and half of the height)
        check(f"3n {what}: it moves by the parts of the picture that were asked for", ok and all(abs(m[0] - s[0] + 0.305 * 16 / 9 * part) < 0.008 and abs(m[1] - s[1] + 0.203 * part) < 0.008 for s, m in zip(a, b)), str(got))
        check(f"3o {what}: the preview shows the place that is recorded", ok and all(near(p, r, 0.0075) for r, p in (a, b)), str(got))
w = make(vfx=json.dumps({"1": logo("square", size=10, pos="Bottom right")}), xcams=CAM2, layout=core.LAYOUT_SIDE)
w.engine.cams[1]["cfg"].update(zoom_mode=core.ZOOM_DIGITAL, zoom_digital=2.0)
r, p = recorded(w), box(w.engine.build_preview_command(), w.engine._preview_dims())
w.close()
check("3o2 the same for an additional camera with zoom", isinstance(r, tuple) and isinstance(p, tuple) and near(p, r, 0.0075) and abs(16 / 9 - r[2] - 10 / 1080) < 0.006, f"{r} {p}")
w = make(vfx=json.dumps({"0": logo("square", size=10, pos="Top left", mx=-6, my=0)}))
got = recorded(w)
w.close()
check("3p a logo can be partly out of the picture", isinstance(got, tuple) and got[0] == 0 and 0.05 < got[2] < 0.12, str(got))
still = core.fx_chain(core.VFX, logo("square", pos="Top left"), {"w": 1920, "h": 1080})
check("3q not moved: as before", "overlay=x=20:y=20:" in still, still)
w = make(vfx=json.dumps({"0": logo("square")}))
app.processEvents()
sc = w.effects.fx_video.findChild(q.QSlider, "fx_mx")
sc.triggerAction(q.QSlider.SliderAction.SliderSingleStepAdd)
check("3r one step of the slider is 0.1%", json.loads(w.cfg["vfx"])["0"][0]["p"]["mx"] == 0.1, w.cfg["vfx"])
w.close()


def lchain(n, **p):
    return core.fx_chain(core.VFX, logo(n, **p), {"w": 640, "h": 360})


check("3f a still picture is used as before", all("loop" not in lchain(n) and "shortest" not in lchain(n) and "movie=" in lchain(n) for n in ("still.png", "still.jpg", "still.webp")))
copy = core.animation(P["a.webm"])["file"]
stamp = os.stat(copy).st_mtime_ns
core._ANIMATIONS.clear()
check("3g a WebM is converted once", core.animation(P["a.webm"])["file"] == copy != P["a.webm"] and os.stat(copy).st_mtime_ns == stamp)
check("3h an animated WebP and a file without a picture are left out", lchain("a.webp") == lchain("text.gif") == "")
key = core.fx_chain(core.VFX, [{"f": "key", "p": {"bg": "Picture", "file": P["a.webp"]}}], {"w": 640, "h": 360})
check("3i the green screen shows its color then", "movie" not in key and "color=c=" in key, key)
w = make(vfx=json.dumps({"0": logo("a.webp"), "all": logo("still.png")}))
notes = w.engine._bad_pictures()
check("3j the log says it", len(notes) == 1 and "a.webp is not used" in notes[0] and "Convert it" in notes[0], str(notes))
app.processEvents()
note, ent = w.effects.fx_video.findChild(q.QLabel, "fx_file_note"), w.effects.fx_video.findChild(q.QLineEdit, "fx_file")
check("3k and the Effects tab, under the file", note is not None and "animated WebP" in note.text() and not note.isHidden())
ent.setText(P["a.gif"])
ent.editingFinished.emit()
check("3l a good file takes the message away, and is kept", note.isHidden() and json.loads(w.cfg["vfx"])["0"][0]["p"]["file"] == P["a.gif"])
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
check("2c the sound test is for the chosen microphone", fx.mic_input(fx.mic_target)[0][3] == "srcC" and fx.get("cb_atest_src") is None and not fx.get("grp_atest").isHidden())
fx.fx_sound.add("lowpass")
cb.setCurrentIndex(0)
check("2d and the final mix too, without a sound test", fx.fx_sound.stack == [] and fx.get("grp_atest").isHidden())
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
for target in (0, 1, 2):
    cb.setCurrentIndex(cb.findData(target))
    used[target] = [who for who, _s in fx.test_stacks()], [n for n in ("highpass", "lowpass", "volume") if n in fx.audio_filters()]
check("2j the sound test: the effects of the chosen microphone and of the final mix", used[0] == (["Microphone 1", "Final mix"], ["highpass", "volume"])
      and used[1] == (["Microphone 2", "Final mix"], ["lowpass", "volume"]) and used[2] == (["Microphone 3", "Final mix"], ["volume"]), str(used))

# its recording belongs to the microphone it was made of
rec, orig, proc, said = (fx.get(n) for n in ("btn_atest", "btn_aplay_o", "btn_aplay_e", "lbl_atest"))
state = lambda: (rec.isEnabled(), orig.isEnabled(), proc.isEnabled(), said.text()[:9])
def recorded(answer):
    from_ = []
    gate = threading.Event()
    fx.record_fn = lambda inputs, n: (from_.append(inputs), gate.wait(5), answer)[2]
    rec.click()
    during = state()
    return from_, during, gate
def finish(gate):
    gate.set()
    end = time.time() + 5
    while not rec.isEnabled() and time.time() < end:
        app.processEvents()
        time.sleep(0.02)
cb.setCurrentIndex(cb.findData(1))
check("2k nothing is recorded yet: only step 1", state() == (True, False, False, ""), str(state()))
from_, during, gate = recorded(("raw.wav", ""))
finish(gate)
check("2l the chosen microphone is recorded", from_[0][3] == "srcC" and during == (False, False, False, "Recording") and state() == (True, True, True, "Recorded."), f"{from_} {during} {state()}")
cb.setCurrentIndex(cb.findData(0))
other = state()
cb.setCurrentIndex(cb.findData("all"))
hidden = fx.get("grp_atest").isHidden(), said.isHidden()
cb.setCurrentIndex(cb.findData(1))
check("2l2 it cannot be played for another microphone, and is kept for its own", other == (True, False, False, "") and hidden == (True, True) and state() == (True, True, True, "Recorded."), f"{other} {hidden} {state()}")
from_, during, gate = recorded((None, "gone"))
cb.setCurrentIndex(cb.findData(0))
during = state()
finish(gate)
after = state()
cb.setCurrentIndex(cb.findData(1))
check("2l3 another microphone chosen while it records: one recording at a time, and the message stays with its microphone",
      during == (False, False, False, "") and after == (True, False, False, "") and state() == (True, False, False, "✖ gone"), f"{during} {after} {state()}")
w.close()

w = make(**{**TWO, "audio": False, "xmics": "[]", "audio_sys": True})
check("2m without a microphone there is only the final mix", items(w.effects.get("cb_fxmic")) == [w.effects.MIX] and w.effects.mic_target == "all")
check("2m2 no sound test then", w.effects.get("grp_atest").isHidden())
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
check("2q broken lists do no harm", all(core.mic_stacks(t) == {k: [] for k in ("0", "1", "2", "3", "bg")} for t in ("", None, "{", "3", '"x"', "{}")))

# ------------------------------------------------------------------ 3. the noise reductions
def afx(f, **p):
    return core.fx_chain(core.AFX, [{"f": f, "p": p}])


def runs(chain):
    r = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "anoisesrc=a=0.01:r=48000:d=0.5", "-af", chain, "-f", "null", "-"], capture_output=True, text=True)
    return r.returncode == 0 and not r.stderr, r.stderr[-300:]


def level(path, chain=""):
    e = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-af", (chain + "," if chain else "") + "atrim=start=1.3,astats", "-f", "null", "-"],
                       capture_output=True, text=True).stderr
    return float(re.findall(r"RMS level dB: (\S+)", e)[-1])


check("3a presets from before: the same filter", afx("afftdn", reduction=14, floor=-45) == "afftdn=nr=14:nf=-45", afx("afftdn", reduction=14, floor=-45))
check("3b no reduction is a filter that ffmpeg takes", runs(afx("afftdn", reduction=0))[0], afx("afftdn", reduction=0))
own = tmp / "my model.rnnn"
shutil.copy(ROOT / "models/lq.rnnn", own)
models = {m: afx("arnndn", model=m, file=str(own)) for m in (core.RNN_BD, core.RNN_LQ, core.RNN_FILE)}
check("3c both included models and another file work", len(set(models.values())) == 3 and all(runs(c)[0] for c in models.values()), str(models))
check("3d a preset with a model file keeps it, one without a file still does nothing", "my model" in afx("arnndn", file=str(own)) and afx("arnndn", file="") == "")
check("3e a new effect has an included model", "bd.rnnn" in afx("arnndn"), afx("arnndn"))
bad = []
for fid in ("afftdn", "arnndn"):
    plain = afx(fid, type=core.NOISE_OWN, bands="3|2|1", track=True)
    for prm in core.AFX[fid]["params"]:
        for val in {"num": prm[3:5], "choice": prm[3] if prm[0] == "choice" else (), "bool": (True, False), "text": ("1 | -2.5|99", "nonsense", "")}.get(prm[0], ()):
            c = afx(fid, **{"type": core.NOISE_OWN, "bands": "3|2|1", "track": True, prm[1]: val} if fid == "afftdn" else {prm[1]: val})
            ok, why = (c == "", c) if val == core.RNN_FILE else runs(c)       # (no file was chosen)
            if not ok:
                bad.append((c, why))
    if fid == "afftdn":
        bad += [k for k, v in (("smooth", 8), ("adapt", 0.2), ("track", False), ("offset", -1), ("track_res", True), ("residual", -50), ("width", 3),
                               ("link", "Average"), ("output", "The original sound"), ("type", "Vinyl")) if afx(fid, **{"type": core.NOISE_OWN, "bands": "3|2|1", "track": True, k: v}) == plain]
check("3f every setting reaches ffmpeg, which takes its lowest and highest value", not bad, str(bad))

# learning: a steady noise with more low tones than high ones, as of a fan
NOISE = "anoisesrc=c=brown:a=0.02:r=48000:seed=3[a];anoisesrc=c=white:a=0.004:r=48000:seed=5[b];[a][b]amix=2:normalize=0"


def recording(graph):
    d = Path(tempfile.mkdtemp(dir=tmp))
    r = subprocess.run(["ffmpeg", "-v", "error", "-filter_complex", graph, "-t", "3", "-ac", "2", "-ar", "48000", str(d / "raw.wav")], capture_output=True, text=True)
    return str(d / "raw.wav") if not r.returncode else r.stderr


def removed(raw, p, before=""):
    return level(raw, before) - level(raw, (before + "," if before else "") + afx("afftdn", reduction=20, **p))


raw = recording(NOISE)
for name, before in (("", ""), (" 18 dB quieter", "volume=-18dB"), (" after a low cut", "highpass=f=200")):
    got = core.learn_noise(raw, before)
    p = {"type": core.NOISE_OWN, "floor": got.get("floor", -50), "bands": got.get("bands", "")}
    a, b = removed(raw, {}, before), removed(raw, p, before) if got["ok"] else 0
    check(f"3g the learned noise{name} is removed, with the lowest floor that does it", got["ok"] and got["steady"] and b > 17 and removed(raw, {**p, "floor": p["floor"] - 4}, before) < 17,
          f"{got} usual {a:.1f} learned {b:.1f}")
check("3h much more than without learning", removed(raw, {}) < 5, f"{removed(raw, {}):.1f}")
got = core.learn_noise(recording("anullsrc=r=48000:cl=stereo"))
check("3i a muted microphone: it says so", not got["ok"] and "muted" in got["msg"], str(got))
got = core.learn_noise(recording(NOISE + ",aformat=channel_layouts=mono,pan=stereo|c0=c0"))
check("3j a microphone on one channel only", got["ok"] and "nan" not in got["bands"], str(got))
got = core.learn_noise(recording(NOISE + ",volume='if(between(t,2,2.4),20,1)':eval=frame"))
check("3k somebody spoke: it is learned, with a warning", got["ok"] and not got["steady"] and "again" in got["msg"], str(got))
check("3l no file: an error, and no crash", not core.learn_noise(str(tmp / "none.wav"))["ok"])

# the same in the window
w = make(**{**TWO, "mic_gain": 50}, afx_mic=json.dumps({"0": HP, "1": []}))
fx = w.effects
snd, asked = fx.fx_sound, []


def child(name):
    app.sendPostedEvents(None, 52)                   # (deferred deletes: the controls of before)
    return snd.grp.findChild(QWidget, name)


def learn(record):
    fx.record_fn = record
    child("btn_fx_learn").click()
    busy = not snd.isEnabled()
    end = time.time() + 30
    while not snd.isEnabled() and time.time() < end:
        app.processEvents()
        time.sleep(0.02)
    return busy


def silence(inputs, seconds):
    asked.append((inputs, seconds))
    return recording(NOISE), ""


snd.add("afftdn")
check("3m the 15 bands are only shown for a noise of its own", child("btn_fx_learn") is not None and child("fx_bands") is None and "Learn the noise" in child("fx_floor").parentWidget().toolTip())
check("3n the button records the microphone of the effects, with its volume", learn(silence) and asked == [(["-f", "pulse", "-i", "srcB", "-af", "volume=0.50"], 3)], str(asked))
p = json.loads(fx.cfg["afx_mic"])["0"][1]["p"]
alone = core.learn_noise(raw)
check("3o what it learned is in the settings and shown", p["type"] == core.NOISE_OWN and p["bands"].count("|") == 14 and child("fx_bands").text() == p["bands"]
      and "Learned" in child("lbl_fx_learn").text(), f"{p} {child('lbl_fx_learn').text()}")
check("3p learned as the effect gets it: after the low cut before it", p["bands"] == core.learn_noise(raw, "highpass=f=80")["bands"] != alone["bands"], f"{p} {alone}")
each, _mix = sounds(w)
check("3q and in the command of the recording", "nt=custom:bn=" in each["srcB"] and "afftdn" not in each["srcC"], str(each))
learn(lambda *a: (None, "the microphone is gone"))
check("3r an error is shown, and what was known stays", "is gone" in child("lbl_fx_learn").text() and snd.stack[1]["p"] == p, child("lbl_fx_learn").text())


fx.get("cb_fxmic").setCurrentIndex(0)
snd.add("afftdn")
del asked[:]
off = [child("btn_fx_learn").isEnabled(), child("lbl_fx_learn").text()]
child("btn_fx_learn").click()
fx.on_learn(0)
check("3s the final mix has no microphone: the noise cannot be learned, and it is said", off[0] is False and "only be learned from a microphone" in off[1] and not asked and snd.isEnabled(), f"{off} {asked}")
fx.get("cb_fxmic").setCurrentIndex(2)
snd.add("afftdn")
on = child("btn_fx_learn").isEnabled(), child("lbl_fx_learn").text()[:5]
learn(silence)
check("3s2 another microphone: the button works, and records that one", on == (True, "Click") and [a[0][3] for a in asked] == ["srcC"], f"{on} {asked}")
fx.get("cb_fxmic").setCurrentIndex(0)
snd.add("arnndn")
seen = [child("fx_file") is None]
child("fx_model").setCurrentText(core.RNN_FILE)
app.processEvents()
app.processEvents()
seen += [child("fx_file") is not None, "does nothing" in child("fx_file_note").text()]
child("fx_file").setText(str(own))
child("fx_file").editingFinished.emit()
seen += [child("fx_file_note").text() == "", "my model" in fx.cfg["afx_master"]]
child("fx_model").setCurrentText(core.RNN_LQ)
app.processEvents()
app.processEvents()
seen += [child("fx_file") is None]
opened = []
was_open, core.open_path = core.open_path, opened.append
child("fx_note").linkActivated.emit("https://github.com/GregorR/rnnoise-models")
core.open_path = was_open
check("3u where more models are, with a link that opens", "More models" in child("fx_note").text() and opened == ["https://github.com/GregorR/rnnoise-models"], str(opened))
check("3t the model: two included ones, or a file that is asked for", all(seen), str(seen))
w.close()

print("\n" + ("ALL QT EFFECT CHECKS PASSED" if not fails else f"{len(fails)} FAILED: {fails}"))
sys.exit(1 if fails else 0)
