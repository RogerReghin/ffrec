import sys, time, json, subprocess, os
src = open("/home/claude/work/t_v24.py").read()
exec(src[:src.index("app = ffrec.App()")])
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


os.makedirs("/tmp/t42", exist_ok=True)
fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok: fails.append(name)





os.makedirs("/tmp/t49", exist_ok=True)
v = a.v; v["hw"].set(False); v["audio"].set(False)
def pump(t=0.3):
    e = time.time() + t
    while time.time() < e: a.update(); time.sleep(0.02)
def dims(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0:s=x", path], capture_output=True, text=True)
    return r.stdout.strip()
def pixel(png, x, y):
    r = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", png, "-vf", f"crop=1:1:{x}:{y}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True)
    return tuple(r.stdout[:3])
def near(c, ref, tol=45): return all(abs(c[i] - ref[i]) <= tol for i in range(3))

# ---------- (1) "Show all cameras" only for separate files / tracks
a.xcam[0]["on"].set(True); a.nb.select(0); pump()
for lay in ffrec.LAYOUTS:
    v["layout"].set(lay); pump(0.2)
    want = lay in ffrec.SPLIT_LAYOUTS
    check(f"[{lay}] 'Show all cameras' is {'available' if want else 'greyed out'}", a.chk_prev_all.instate(["!disabled"]) == want)
a.xcam[0]["on"].set(False); v["layout"].set(ffrec.LAYOUT_SEP); pump()
check("available in a split layout even before extra cameras are ticked", a.chk_prev_all.instate(["!disabled"]))
v["layout"].set(ffrec.LAYOUT_SIDE); pump()

# ---------- (2) Auto resolution for a screen / window share
def use_screen(name, path):
    a.cam_map[name] = path; v["device"].set(name); a._on_camera_change(); pump(0.4)
use_screen("Win", "screen:x11:1000x700+100+50")
vals = list(a.cb_res["values"])
check(f"screen sizes start with Auto: {vals[:3]}", vals[0] == "Auto" and len(vals) >= 2)
check("Auto is the default for a screen", v["res"].get() == "Auto")
check(f"Auto = native size of the share: {a.screen_out()}", a.screen_out() == (1000, 700))
check("fps list for Auto", len(list(a.cb_fps["values"])) >= 3 and v["fps"].get() in list(a.cb_fps["values"]))
check("file name shows the real size", a._res_label() == "1000x700")
use_screen("Full", "screen:x11:1920x1080+0+0")
check(f"another share: {a.screen_out()}", a.screen_out() == (1920, 1080))
use_screen("Odd", "screen:x11:1367x769+0+0")
check(f"odd sizes are made even: {a.screen_out()}", a.screen_out() == (1366, 768))
use_screen("Win", "screen:x11:1000x700+100+50")
v["res"].set("500x350")  # a fixed size still works and keeps the shape
check(f"explicit size still works: {a.screen_out()}", a.screen_out() == (500, 350))
v["res"].set("Auto")
# Wayland: the size comes from the portal, widths in 8s
a.cam_map["Way"] = "screen:wayland"; v["device"].set("Way"); a._on_camera_change(); pump(0.3)
a.feed = {"w": 1366, "h": 768}
ow, oh = a.screen_out()
check(f"wayland Auto: {ow}x{oh} (width in 8s, same shape)", ow % 8 == 0 and oh % 2 == 0 and abs(ow / oh - 1366 / 768) < 0.02)
a.feed = {"w": 801, "h": 603}
ow, oh = a.screen_out()
check(f"wayland window share: {ow}x{oh}", ow == 800 and abs(ow / oh - 801 / 603) < 0.02)
a.feed = None
use_screen("Win", "screen:x11:1000x700+100+50")

# plain recording of the share: the file has the size of the share
v["layout"].set(ffrec.LAYOUT_SIDE); pump()
out = "/tmp/t49/plain.mp4"
cmd = a.build_command(out)
def runit(cmd, out, secs=2):
    c = [x for x in (cmd if "x11grab" in cmd else fake_inputs(cmd)) if x != "-nostdin"]; c.insert(1, "-y")
    o = []
    for x in c:
        if x == out: o += ["-t", str(secs), x]
        else: o.append(x)
    return subprocess.run(o, capture_output=True, timeout=120)
r = runit(cmd, out)
check(f"recording a 1000x700 window share with Auto: rc={r.returncode} file {dims(out)}", r.returncode == 0 and dims(out) == "1000x700")
if r.returncode: print(r.stderr[-800:].decode(errors="replace"))

# ---------- the share in the background layout: own size, in the middle
bgpng = "/tmp/t49/bg.png"
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=0x00a000:s=1920x1080", "-frames:v", "1", bgpng], check=True)
v["layout"].set(ffrec.LAYOUT_BG); v["bg_image"].set(bgpng); v["bg_size"].set("1920x1080")
v["bg_arr"].set(ffrec.BG_ARRANGEMENTS[0]); v["bg_margin"].set(4); v["bg_gap"].set(1)
for k in range(3): a.xcam[k]["on"].set(False)
pump()
out = "/tmp/t49/bgauto.mp4"
r = runit(a.build_command(out), out)
check(f"BG + Auto share: rc={r.returncode}, file {dims(out)}", r.returncode == 0 and dims(out) == "1920x1080")
if r.returncode: print(r.stderr[-800:].decode(errors="replace"))
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", "1", "-i", out, "-frames:v", "1", "/tmp/t49/bgauto.png"])
G = (0, 160, 0)
# the 1000x700 share sits in the middle at its own size: x 460..1460, y 190..890
check("left of the share shows the background", near(pixel("/tmp/t49/bgauto.png", 400, 540), G))
check("right of the share shows the background", near(pixel("/tmp/t49/bgauto.png", 1520, 540), G))
check("above the share shows the background", near(pixel("/tmp/t49/bgauto.png", 960, 150), G))
check("the share is there (centre)", not near(pixel("/tmp/t49/bgauto.png", 960, 540), G, 30))
check("the share's corner (inside)", not near(pixel("/tmp/t49/bgauto.png", 480, 215), G, 30))
check("just outside the share's corner", near(pixel("/tmp/t49/bgauto.png", 440, 170), G))
# a fixed size is stretched to fill the cell instead
v["res"].set("1000x700"); pump()
out2 = "/tmp/t49/bgfixed.mp4"
r = runit(a.build_command(out2), out2)
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", "1", "-i", out2, "-frames:v", "1", "/tmp/t49/bgfixed.png"])
check("fixed size: the picture fills the cell (covers x=400)", r.returncode == 0 and not near(pixel("/tmp/t49/bgfixed.png", 400, 540), G, 30))
v["res"].set("Auto"); pump()
# a share bigger than the cell is made smaller to fit, still centred
use_screen("Full", "screen:x11:1600x1000+0+0")
v["bg_size"].set("1280x720"); v["bg_image"].set(""); pump()
out3 = "/tmp/t49/bgbig.mp4"
r = runit(a.build_command(out3), out3)
check(f"share larger than the cell: rc={r.returncode}, file {dims(out3)}", r.returncode == 0 and dims(out3) == "1280x720")
# the preview of that layout
pc = a.build_preview_command()
o = []
for x in (pc if "x11grab" in pc else fake_inputs(pc)):
    if x == "-nostdin": continue
    o.append(x)
    if x == "pipe:1": o[-1:] = ["-t", "1", "pipe:1"]
o.insert(1, "-y")
r = subprocess.run(o, capture_output=True, timeout=120)
pw, ph = a._preview_dims()
check(f"preview with the Auto share: rc={r.returncode}, frames {pw}x{ph}", r.returncode == 0 and len(r.stdout) > 0 and len(r.stdout) % (pw * ph * 3) == 0)
if r.returncode: print(r.stderr[-800:].decode(errors="replace"))
# back to a camera: Auto is not a camera mode
for k, lab in enumerate(a.cam_map):
    if not a.cam_map[lab].startswith("screen:"):
        v["device"].set(lab); a._on_camera_change(); break
pump(0.4)
check(f"back to a camera: res {v['res'].get()} is a real mode", v["res"].get() != "Auto" and "x" in v["res"].get())
check("camera list has no Auto", "Auto" not in list(a.cb_res["values"]))
print("FAILED:", fails if fails else "none")
print("ALL V49 PASSED" if not fails else "V49 FAILED")
