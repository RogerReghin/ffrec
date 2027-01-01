"""The shape "Picture frame": the camera in the transparent opening of a picture, in recordings and previews that ffmpeg really makes.
The devices are synthetic ffmpeg sources."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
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
tmp = Path(tempfile.mkdtemp(prefix="ffrec_qt_frames_"))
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


def ff(*a):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *a], check=True, timeout=60, stdin=subprocess.DEVNULL)


# ---- the frames: yellow, 800x600. A ring of 100 around an opening of 500x300, and 50 of nothing outside it
def frame(name, alpha, size="800x600", more=()):
    """A yellow picture with this opacity (an expression of X and Y)."""
    ff("-f", "lavfi", "-i", f"color=yellow:s={size}", "-vf", f"format=rgba,geq=r=255:g=255:b=0:a='{alpha}'", "-frames:v", "1", "-update", "1", *more, str(tmp / name))
    return str(tmp / name)


def inside(a, b, c, d):
    return f"between(X,{a},{c - 1})*between(Y,{b},{d - 1})"


BODY, HOLE = inside(50, 50, 750, 550), inside(150, 150, 650, 450)
RING = frame("ring, [1]'s.png", f"255*{BODY}*(1-{HOLE})")
SOFT = frame("soft.png", f"255*{BODY}*(1-clip((min(min(X-150,649-X),min(Y-150,449-Y))+1)/40,0,1))")     # a wide soft edge inside
GLASS = frame("glass.png", f"200*{BODY}*(1-{HOLE})")                                                     # nowhere solid
FULL = frame("full.png", f"255*(1-{HOLE})")                                                              # up to the edge of the picture
HOLES = frame("holes.png", f"255*{BODY}*(1-{HOLE})*(1-{inside(80, 80, 90, 90)})")                        # with a small hole in the ornament
TWO = frame("two.png", f"255*{BODY}*(1-{inside(100, 100, 350, 500)})*(1-{inside(400, 100, 700, 500)})")
OPEN = frame("open.png", f"255*{BODY}*(1-{inside(150, 150, 800, 450)})")                                 # its opening is not closed
SOLID, JPG = frame("solid.png", "255"), str(tmp / "photo.jpg")
ff("-f", "lavfi", "-i", "color=red:s=800x600", "-frames:v", "1", "-update", "1", JPG)
Path(tmp / "text.png").write_text("this is not a picture")
BACK = str(tmp / "back.png")
ff("-f", "lavfi", "-i", "color=magenta:s=1280x720", "-frames:v", "1", "-update", "1", BACK)

for n, path, box in (("a ring", RING, (150, 150, 650, 450)), ("one up to the edge", FULL, (150, 150, 650, 450)), ("a soft edge", SOFT, (150, 150, 650, 450)),
                     ("half-transparent glass", GLASS, (150, 150, 650, 450)), ("a small hole somewhere else", HOLES, (150, 150, 650, 450)), ("two openings", TWO, (100, 100, 700, 500))):
    look = core.frame_look(path)
    got = [p * s for p, s in zip(look["box"], (800, 600, 800, 600))]
    check(f"1a {n}: the opening is found", not look["error"] and look["size"] == (800, 600) and all(0 <= (b - g) * (1 if k < 2 else -1) <= 4 for k, (g, b) in enumerate(zip(got, box))), f"{got} {look}")
mask = Path(core.frame_look(RING)["mask"]).read_bytes()[-480000:]
check("1b the camera is only seen in the opening, and a little under the frame", mask[300 * 800 + 400] == 255 and mask[300 * 800 + 148] == 255 and mask[300 * 800 + 100] == 0 and mask[300 * 800 + 20] == 0)
for n, path, want in (("no file", "", "Choose"), ("a file that is not there", str(tmp / "none.png"), "not found"), ("an opening that is not closed", OPEN, "all around"),
                      ("a solid picture", SOLID, "no transparent part"), ("a JPG", JPG, "no transparent part"), ("a file that is no picture", str(tmp / "text.png"), "no picture")):
    check(f"1c {n}: says what is wrong", want in core.frame_look(path)["error"], str(core.frame_look(path)))
big = frame("big.png", f"255*(1-{inside(400, 400, 3600, 2600)})", "4000x3000")
t = time.monotonic()
look = core.frame_look(big)
check("1d a large picture is quick", not look["error"] and look["size"] == (4000, 3000) and time.monotonic() - t < 5, f"{time.monotonic() - t:.1f} s {look}")
check("1e and is looked at once", core.frame_look(big) is look)


# ---- in pictures
def shot(command, size):
    """The first picture of a command, with green cameras."""
    c = list(map(str, command))
    while "v4l2" in c or "x11grab" in c:
        f = next(i for i, x in enumerate(c) if x in ("v4l2", "x11grab"))
        end = c.index("-i", f)
        opts = c[f:end]
        c[f - 1:end + 2] = ["-f", "lavfi", "-i", f"color=0x00ff00:s={opts[opts.index('-video_size') + 1]}:r=30:d=0.5"]
    if c[-1] == "pipe:1":
        c[-3:] = ["-f", "rawvideo", str(tmp / "raw")]
    if BACK in c:
        c[-1:] = ["-t", "0.5", c[-1]]                # (a background picture has no end)
    c.insert(1, "-y")
    try:
        r = subprocess.run(c, capture_output=True, timeout=60, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return None, "it does not end", (0, 0)
    if c[-1].endswith("mkv"):
        if r.returncode:
            return None, r.stderr[-400:].decode(errors="replace"), (0, 0)
        size = tuple(map(int, subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width,height", "-of", "csv=p=0:s=x", c[-1]],
                                             capture_output=True, text=True).stdout.split()[0].split("x")))
        ff("-i", c[-1], "-pix_fmt", "rgb24", "-f", "rawvideo", str(tmp / "raw"))
    d = (tmp / "raw").read_bytes()
    (tmp / "raw").unlink()
    return (d if len(d) >= size[0] * size[1] * 3 else None), r.stderr[-400:].decode(errors="replace"), size


def name_of(p):
    r, g, b = p
    return "Y" if r > 180 and g > 180 and b < 110 else "G" if g > 150 and r < 100 and b < 100 else "M" if r > 180 and b > 180 and g < 100 else "k" if max(p) < 60 else "?"


def across(d, size, row, a=0.0, b=1.0):
    """The colors on a row, from a to b (parts of the width), without repeating: "kYGYk". Mixed ones at an edge are left out."""
    w, h = size
    y = int(row * h) * w
    s = "".join(name_of(d[(y + x) * 3:(y + x) * 3 + 3]) for x in range(int(a * w), int(b * w)))
    s = re.sub(r"\?{1,4}", "", s)
    return re.sub(r"(.)\1+", r"\1", s), s


def both(**preset):
    w = make(res="1280x720", look=2, **preset)
    got = [shot(w.engine.build_command(str(tmp / "f.mkv")), None), shot(w.engine.build_preview_command(), w.engine._preview_dims())]
    w.close()
    d, err, (pw, ph) = got[1]
    got[1] = (d and d[5 * pw * ph * 3:], err, (pw, ph))      # (the very first picture of a preview can come before the frame is drawn)
    return got


FR = {"shape1": core.FRAME, "frame1": RING}
CAM2 = json.dumps([{"on": True, "dev": "CamB", "res": "1280x720", "fps": "30"}])
for n, more, row, part, want in (
        ("one camera", FR, 0.5, (0, 1), "kYGYk"), ("above the opening", FR, 0.17, (0, 1), "kYk"),
        ("a frame up to the edge", {**FR, "frame1": FULL}, 0.5, (0, 1), "YGY"), ("two openings", {**FR, "frame1": TWO}, 0.5, (0, 1), "kYGYGYk"),
        ("with zoom and flip", {**FR, "zoom_mode": core.ZOOM_DIGITAL, "zoom_digital": 2.0, "flip_h": True}, 0.5, (0, 1), "kYGYk"),
        ("a screen", {**FR, "device": "Screen X"}, 0.5, (0, 1), "kYGYk"),
        ("on a background: seen outside the frame", {**FR, "layout": core.LAYOUT_BG, "bg_image": BACK, "bg_size": "1280x720"}, 0.5, (0, 1), "MYGYM"),
        ("side by side, only camera 2", {"shape2": core.FRAME, "frame2": RING, "xcams": CAM2, "layout": core.LAYOUT_SIDE}, 0.5, (0.5, 1), "kYGYk"),
        ("an inset over the other camera", {"shape2": core.FRAME, "frame2": RING, "xcams": CAM2, "layout": core.LAYOUT_PIP, "pos2": "br"}, None, (0.6, 1), "GYGYG")):
    for where, (d, err, size) in zip(("recording", "preview"), both(**more)):
        if d is None:
            check(f"2a {n}, {where}", False, err)
            continue
        rows = [row] if row else [r / 40 for r in range(20, 40)]
        got = [across(d, size, r, *part)[0] for r in rows]
        # (the picture of the preview has black bars beside a picture of other proportions)
        check(f"2a {n}, {where}: {want}", any(g == want or where == "preview" and g.strip("k") == want.strip("k") for g in got), str(got))
        if n == "one camera" and where == "recording":
            check("2b the video has the proportions of the frame", size == (960, 720), str(size))
            _g, s = across(d, size, 0.5)
            check("2c and everything has its place", all(abs(s.index(a, i) / 960 - x / 800) < 0.006 for a, i, x in (("Y", 0, 50), ("G", 0, 150), ("Y", s.index("G"), 650))), s[:300])

# the edges of the camera are cut, not stretched: a circle stays one
w = make(res="1280x720", look=2, **FR)
c = [x if x != "/dev/video0" else x for x in map(str, w.engine.build_command(str(tmp / "f.mkv")))]
g = c[c.index("-filter_complex") + 1]
check("2d the camera keeps its proportions", re.search(r"scale=(\d+):(\d+):force_original_aspect_ratio=increase,crop=\1:\2,pad=960:720:", g) is not None, g)
w.close()
soft = both(**{**FR, "frame1": SOFT})[0]
if soft[0]:
    size = soft[2]
    row = [soft[0][(360 * size[0] + x) * 3:(360 * size[0] + x) * 3 + 3] for x in range(int(size[0] * 0.2), int(size[0] * 0.3))]
    check("2e a soft edge goes from the frame to the camera, with nothing dark between", all(p[1] > 200 for p in row), str([tuple(p) for p in row[::6]]))
else:
    check("2e a soft edge", False, soft[1])

# ---- one that cannot be used
w = make(res="1280x720", look=2, shape1=core.FRAME, frame1=JPG)
g = " ".join(map(str, w.engine.build_command(str(tmp / "f.mkv"))))
check("3a a frame that cannot be used: the whole picture, and the log says it", "movie=" not in g and len(w.engine._bad_pictures()) == 1 and "Camera 1" in w.engine._bad_pictures()[0], str(w.engine._bad_pictures()))
v = w.video
app.processEvents()
check("3b the Video tab too", "Camera 1" in v.get("lbl_frame_note").text() and not v.get("lbl_frame_note").isHidden() and not v.get("grp_frames").isHidden())
check("3c only the camera with a frame has a field for it", not v.get("cfg_frame1").isHidden() and v.get("cfg_frame2").isHidden() and v.get("btn_frame4").isHidden())
check("3d there is no box or corner with a frame", not any(v.get(f"cfg_{k}1").isEnabled() for k in ("box_s", "box_c", "bsize", "round")))
before = w.engine.preview_state()
q.QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (RING, ""))
v.get("btn_frame1").click()
app.processEvents()
check("3e the button chooses the file, and the message goes away", w.cfg["frame1"] == RING and v.get("lbl_frame_note").isHidden() and w.engine._bad_pictures() == [], w.cfg["frame1"])
check("3f a running preview starts again with it", w.engine.preview_state() != before)
v.get("cfg_shape1").setCurrentText("Circle")
check("3g another shape hides it, and keeps the file", v.get("grp_frames").isHidden() and w.cfg["frame1"] == RING and v.get("cfg_box_s1").isEnabled())
w.close()

shutil.rmtree(tmp, ignore_errors=True)
print("\n" + ("ALL QT FRAME CHECKS PASSED" if not fails else f"{len(fails)} FAILED: {fails}"))
sys.exit(1 if fails else 0)
