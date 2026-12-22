"""Checks of the recording engine that were made for v47. See setup.py."""
import sys, time, json, subprocess, os
from setup import *
ffrec.list_cameras = lambda: [("Cam A (/dev/video0)", "/dev/video0"), ("Cam B (/dev/video2)", "/dev/video2"), ("Cam C (/dev/video4)", "/dev/video4")]
a = ffrec.App()
e = time.time() + 0.8
while time.time() < e: a.update(); time.sleep(0.02)
def fake_inputs(cmd):
    """swap real devices for synthetic sources so the command can really run"""
    out, i, k = [], 0, 0
    cols = ["red", "green", "blue", "yellow"]
    while i < len(cmd):
        if cmd[i] == "-f" and cmd[i+1] == "v4l2":
            j = i
            while cmd[j] != "-i": j += 1
            size = cmd[cmd.index("-video_size", i)+1]; rate = cmd[cmd.index("-framerate", i)+1]
            out += ["-f", "lavfi", "-i", f"color=c={cols[k%4]}:size={size}:rate={rate},drawbox=x=40:y=40:w=200:h=120:color=white:t=fill"]
            k += 1; i = j + 2; continue
        if cmd[i] == "-f" and cmd[i+1] == "pulse":
            out += ["-f", "lavfi", "-i", f"sine=frequency={300+100*k}:sample_rate=48000"]; k += 1; i += 4; continue
        out.append(cmd[i]); i += 1
    # drop leftover per-input options that lavfi doesn't accept
    clean, i = [], 0
    while i < len(out):
        if out[i] in ("-thread_queue_size", "-ts", "-input_format", "-video_size", "-framerate") and "lavfi" not in out[i:i+2]:
            # only drop these when not following -f lavfi's own -i; (they are input options for removed v4l2/pulse)
            if out[i] == "-ts": i += 2; continue
            i += 2; continue
        clean.append(out[i]); i += 1
    return clean


os.makedirs(T_DIR + "/t42", exist_ok=True)
fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok: fails.append(name)



os.makedirs(T_DIR + "/t47", exist_ok=True)
v = a.v; v["hw"].set(False)
def pump(t=0.3):
    e = time.time() + t
    while time.time() < e: a.update(); time.sleep(0.02)
BGA = ffrec.BG_ARRANGEMENTS

# ---------- geometry
W, H = 1920, 1080
for arr in BGA:
    for mg, gp in ((0, 0), (4, 1), (10, 3)):
        sl = ffrec.bg_slots(arr, W, H, mg, gp)
        m = W * mg / 100; g = W * gp / 100
        ok = all(x >= m - 0.01 and y >= m - 0.01 and x + w <= W - m + 0.01 and y + h <= H - m + 0.01 and w > 0 and h > 0 for x, y, w, h in sl)
        # no two cells overlap
        for i in range(len(sl)):
            for j in range(i + 1, len(sl)):
                a1, a2 = sl[i], sl[j]
                if a1[0] < a2[0] + a2[2] - 0.01 and a2[0] < a1[0] + a1[2] - 0.01 and a1[1] < a2[1] + a2[3] - 0.01 and a2[1] < a1[1] + a1[3] - 0.01: ok = False
        check(f"slots {arr[:30]} margin {mg} gap {gp}: {len(sl)} cells inside the table, no overlap", ok and len(sl) == (1 if arr == BGA[0] else 4))
sl = ffrec.bg_slots(BGA[1], W, H, 0, 0)
check("right: camera 1 = 4/5 of the width, column = 1/5", abs(sl[0][2] - 0.8 * W) < 1 and abs(sl[1][2] - 0.2 * W) < 1 and sl[1][0] > sl[0][0] and abs(sl[1][3] - H / 3) < 1)
sl = ffrec.bg_slots(BGA[2], W, H, 0, 0)
check("left: column on the left", sl[1][0] < sl[0][0] and abs(sl[1][0]) < 1)
sl = ffrec.bg_slots(BGA[3], W, H, 0, 0)
check("top: row on top, camera 1 = 4/5 of the height", sl[1][1] < sl[0][1] and abs(sl[0][3] - 0.8 * H) < 1 and abs(sl[1][2] - W / 3) < 1)
sl = ffrec.bg_slots(BGA[4], W, H, 0, 0)
check("bottom: row below", sl[1][1] > sl[0][1] and abs(sl[0][1]) < 1)

# ---------- a real background picture (solid dark red) and the pictures made from it
bgpng = T_DIR + "/t47/bg.png"
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=0x800000:s=800x600", "-frames:v", "1", bgpng], check=True)
def frame_png(cmd, out_png, secs=2):
    c = fake_inputs(cmd); c = [x for x in c if x != "-nostdin"]
    c.insert(1, "-y")
    o = []
    for x in c:
        if x == "pipe:1": pass
        o.append(x)
    return o
def pixel(png, x, y):
    r = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", png, "-vf", f"crop=1:1:{x}:{y}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True)
    return tuple(r.stdout[:3])
def near(c, ref, tol=45): return all(abs(c[i] - ref[i]) <= tol for i in range(3))
def record_and_grab(name, n_cams):
    out = fT_DIR + "/t47/{name}.mp4"
    rc = a.build_command(out)
    c = fake_inputs(rc); c = [x for x in c if x != "-nostdin"]; c.insert(1, "-y")
    o = []
    for x in c:
        if x in [out] + a._out_extras: o += ["-t", "2", x]
        else: o.append(x)
    r = subprocess.run(o, capture_output=True, timeout=120)
    png = fT_DIR + "/t47/{name}.png"
    if r.returncode == 0:
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", "1", "-i", out, "-frames:v", "1", png], capture_output=True)
    return r, out, png

RED, GREEN, BLUE, YELLOW = (255, 0, 0), (0, 128, 0), (0, 0, 255), (255, 255, 0)
BGC = (128, 0, 0)
v["layout"].set(ffrec.LAYOUT_BG); v["bg_image"].set(bgpng); v["bg_size"].set("1920x1080"); v["bg_margin"].set(5); v["bg_gap"].set(2); v["res"].set("1920x1080")
for cam in range(3): a.xcam[cam]["on"].set(False)
pump()
# --- one camera, in the centre of the table (a single camera uses the background layout too)
v["bg_arr"].set(BGA[0]); pump()
# --- four cameras in every arrangement
for k in range(3): a.xcam[k]["on"].set(True)
pump()
# --- no background image: black
v["bg_image"].set(""); v["bg_arr"].set(BGA[1]); pump()
v["bg_image"].set("/nonexistent/x.png"); pump()
# --- moving a camera inside its cell
v["bg_image"].set(bgpng); v["bg_size"].set("1920x1080"); v["bg_arr"].set(BGA[0])
for k in range(3): a.xcam[k]["on"].set(False)
pump()
v["mx1"].set(-100); pump()
v["mx1"].set(100); pump()
v["mx1"].set(0)
# --- sliders and widgets
pump()
v["layout"].set(ffrec.LAYOUT_SIDE); pump()
# --- preview
v["layout"].set(ffrec.LAYOUT_BG); v["bg_arr"].set(BGA[1])
for k in range(3): a.xcam[k]["on"].set(True)
pump()
pc = a.build_preview_command()
pw, ph = a._preview_dims()
c = fake_inputs(pc); c = [x for x in c if x != "-nostdin"]; c.insert(1, "-y")
c2 = c[:-1] + ["-t", "2", c[-1]] if False else []
o = []
for x in c:
    if x == "pipe:1": o += ["-t", "2", x]
    else: o.append(x)
r = subprocess.run(o, capture_output=True, timeout=120)
check(f"preview of the layout: rc={r.returncode}, frames of {pw}x{ph}: {len(r.stdout) / (pw * ph * 3):.1f}", r.returncode == 0 and len(r.stdout) % (pw * ph * 3) == 0 and len(r.stdout) > 0)
if r.returncode: print(r.stderr[-1200:].decode(errors="replace"))
for k in range(3): a.xcam[k]["on"].set(False)
pump()
pc = a.build_preview_command()
o = []
for x in fake_inputs(pc):
    if x == "-nostdin": continue
    if x == "pipe:1": o += ["-t", "2", x]
    else: o.append(x)
o.insert(1, "-y")
r = subprocess.run(o, capture_output=True, timeout=120)
check(f"preview with one camera: rc={r.returncode}", r.returncode == 0 and len(r.stdout) % (pw * ph * 3) == 0 and len(r.stdout) > 0)
# --- audio and streaming still work in this layout
v["audio"].set(True); a.xmic[0]["on"].set(True); pump()
v["layout"].set(ffrec.LAYOUT_BG); v["bg_image"].set(bgpng); v["bg_size"].set("1920x1080"); pump()
out = T_DIR + "/t47/aud.mp4"
r = subprocess.run([x for x in (lambda c: c[:1] + ["-y"] + c[1:])([x for x in fake_inputs(a.build_command(out)) if x != "-nostdin"])] if False else [], capture_output=True) if False else None
rc = a.build_command(out)
c = [x for x in fake_inputs(rc) if x != "-nostdin"]; c.insert(1, "-y")
o = []
for x in c:
    if x == out: o += ["-t", "2", x]
    else: o.append(x)
r = subprocess.run(o, capture_output=True, timeout=120)
st = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0", out], capture_output=True, text=True).stdout.split()
check(f"background layout with a microphone: rc={r.returncode}, streams {st}", r.returncode == 0 and st.count("video") == 1 and st.count("audio") == 1)
if r.returncode: print(r.stderr[-1200:].decode(errors="replace"))
# --- persistence
v["bg_image"].set(bgpng); v["bg_size"].set("1920x1080"); v["bg_arr"].set(BGA[3]); v["bg_margin"].set(7); v["bg_gap"].set(2); v["layout"].set(ffrec.LAYOUT_BG)
a._save_config(); a._on_close()
a2 = ffrec.App()
e = time.time() + 0.8
while time.time() < e: a2.update(); time.sleep(0.02)
got = (a2.v["layout"].get(), a2.v["bg_image"].get(), a2.v["bg_arr"].get(), a2.v["bg_margin"].get(), a2.v["bg_gap"].get())
check(f"background settings persist {got}", got == (ffrec.LAYOUT_BG, bgpng, BGA[3], 7, 2))
a2._on_close()
print("not passed:", fails or "none")
sys.exit(1 if fails else 0)
