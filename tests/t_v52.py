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


os.makedirs("/tmp/t52", exist_ok=True)
fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok: fails.append(name)
v = a.v
def pump(t=0.3):
    e = time.time() + t
    while time.time() < e: a.update(); time.sleep(0.02)
def pixel(png, x, y):
    r = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", png, "-vf", f"crop=1:1:{x}:{y}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True)
    return tuple(r.stdout[:3])
def dims(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0:s=x", path], capture_output=True, text=True)
    return r.stdout.strip()
def run_real(path, secs=1):
    c = [x for x in fake_inputs(a.build_command(path)) if x != "-nostdin"]
    outs = [path] + a._out_extras
    fin = []
    for x in c:
        if x in outs: fin += ["-t", str(secs), x]
        else: fin.append(x)
    fin.insert(1, "-y")
    r = subprocess.run(fin, capture_output=True, text=True, timeout=120)
    if r.returncode: print(r.stderr[-700:])
    return r, outs
def png(mp4):
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", mp4, "-frames:v", "1", mp4 + ".png"], timeout=60)
    return mp4 + ".png"
v["hw"].set(False); v["audio"].set(False); v["monitor"].set(False) if "monitor" in v else None

# ---- 3. the buttons live in the camera controls panel
check("Test camera is in the controls panel", a.btn_test.master is a.btn_zcheck.master and
      a.btn_test.master.master is a.btn_reselect.master.master)
check("not in the preview bar any more", a.btn_test.master.master is not a.btn_detach.master.master)
check("check zoom still wired", a.btn_zcheck.cget("command") != "")

# ---- 2. fractional corners
v["round1"].set(2.5); check("2.5 kept", a._corner_of(0) == 2.5)
v["round1"].set(2.555); check("at most two decimals", a._corner_of(0) in (2.55, 2.56))
v["round1"].set(0.001); check("below the minimum clamps to 0.01", a._corner_of(0) == 0.01)
v["round1"].set(77.0); check("above 50 clamps", a._corner_of(0) == 50.0)
s = ffrec.shape_sdf("Rounded rectangle", 400, 200, 2.5); check("2.5% of 200 = 5 px", s.endswith("-5)"))
s = ffrec.shape_sdf("Rounded rectangle", 400, 200, 7.25); check("7.25% of 200 = 14.5 px", s.endswith("-14.5)"))
v["round2"].set(12.75); a._save_config()
st = json.dumps(ffrec.load_store()); check("fraction saved", "12.75" in st)

# ---- 1. controls available in every layout
a.xcam[0]["on"].set(True); pump()
for lay in ffrec.LAYOUTS:
    v["layout"].set(lay); pump(0.2)
    ok = all("disabled" not in w.state() for w in (a.cb_shape[0], a.cb_boxstyle[0], a.cb_bsize[0], a.btn_boxcolor[0], a.cb_shape[1], a.cb_boxstyle[1]))
    check(f"[{lay}] shape/box/border controls available", ok)
a.xcam[0]["on"].set(False); pump()
v["layout"].set(ffrec.LAYOUT_SIDE); pump()
check("camera 3 controls greyed when absent", "disabled" in a.cb_shape[2].state())

# defaults: a single camera is untouched
for k in ffrec.SHAPE_KEYS: v[k].set("Rectangle")
v["box_touched"].set(""); v["box_s1"].set("Solid"); pump()
cmd = a.build_command("/tmp/t52/plain.mp4")
check("plain single camera: no filter graph (as before)", "-filter_complex" not in cmd)

# single camera, circle
v["shape1"].set("Circle"); pump()
cmd = a.build_command("/tmp/t52/c.mp4"); check("circle: routed through a filter graph", "-filter_complex" in cmd)
r, outs = run_real("/tmp/t52/c.mp4"); d = dims("/tmp/t52/c.mp4")
w_, h_ = (int(x) for x in d.split("x")) if "x" in d else (0, 1)
check(f"circle single camera records a square: {d} rc={r.returncode}", r.returncode == 0 and w_ == h_)
p = png("/tmp/t52/c.mp4")
check("circle corner is cut away", max(pixel(p, 2, 2)) < 40)
check("circle centre is the camera", pixel(p, w_ // 2, h_ // 2)[0] > 150)
# single camera, rounded corner with fraction, no border
v["shape1"].set("Rounded rectangle"); v["round1"].set(30.5); v["box_s1"].set("None"); pump()
r, _ = run_real("/tmp/t52/rr.mp4"); p = png("/tmp/t52/rr.mp4"); d = dims("/tmp/t52/rr.mp4")
check(f"rounded single camera keeps its size {d} rc={r.returncode}", r.returncode == 0 and d == "1920x1080")
check("rounded corner cut away", max(pixel(p, 3, 3)) < 40)
check("edge middle is the camera", pixel(p, 960, 3)[0] > 150)
# rectangle with a border chosen by hand
v["shape1"].set("Rectangle"); v["box_s1"].set("Solid"); a._box_touch(0); v["bsize1"].set("8"); pump()
r, _ = run_real("/tmp/t52/bx.mp4"); p = png("/tmp/t52/bx.mp4")
check(f"hand-chosen border drawn on a lone camera rc={r.returncode}", r.returncode == 0 and min(pixel(p, 960, 3)) > 200 and pixel(p, 960, 40)[0] > 150 and pixel(p, 960, 40)[1] < 80)
# preview command for it
pc = a.build_preview_command()
check("preview of the lone camera carries the border", "-filter_complex" in pc and "drawbox" in " ".join(pc))
v["shape1"].set("Rounded rectangle"); pump()
pc = a.build_preview_command(); check("preview shape graph", "alphamerge" in " ".join(pc))

# separate files: camera 2 rounded, camera 1 not
v["shape1"].set("Rectangle"); v["box_s1"].set("None"); v["box_touched"].set("")
a.xcam[0]["on"].set(True); v["layout"].set(ffrec.LAYOUT_SEP); v["shape2"].set("Rounded rectangle"); v["round2"].set(40.0); v["box_s2"].set("None"); pump()
r, outs = run_real("/tmp/t52/sep.mp4")
check(f"separate files with a shaped camera 2: rc={r.returncode}, {len(outs)} files", r.returncode == 0 and len(outs) >= 2)
p1, p2 = png(outs[0]), png(outs[1])
check("camera 1 file: plain corner (red)", pixel(p1, 3, 3)[0] > 150)
check("camera 2 file: corner cut away", max(pixel(p2, 3, 3)) < 40)
# multitrack
v["layout"].set(ffrec.LAYOUT_TRACKS); pump()
r, outs = run_real("/tmp/t52/trk.mkv")
check(f"multitrack with a shaped camera 2: rc={r.returncode}", r.returncode == 0)
subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", outs[0], "-map", "0:v:1", "-frames:v", "1", "/tmp/t52/trk2.png"], timeout=60)
check("track 2 corner cut away", os.path.exists("/tmp/t52/trk2.png") and max(pixel("/tmp/t52/trk2.png", 3, 3)) < 40)
# preview grid with decoration
v["layout"].set(ffrec.LAYOUT_SEP); v["preview_all"].set(True); pump()
pc = a.build_preview_command(); check("grid preview has the shape", "alphamerge" in " ".join(pc))
pc = a.build_command("/tmp/t52/pv.mkv", preview=True); check("recording+preview command builds", "-filter_complex" in pc)
# previews really deliver frames of the preview size
v["layout"].set(ffrec.LAYOUT_SIDE); a.xcam[0]["on"].set(False); v["shape1"].set("Circle"); v["preview_all"].set(False); pump()
pw, ph = a._preview_dims()
pc = [x for x in fake_inputs(a.build_preview_command()) if x != "-nostdin"]; pc.insert(1, "-y")
pc = [x for x in pc]
pc.insert(pc.index("pipe:1"), "-frames:v"); pc.insert(pc.index("pipe:1"), "2")
r = subprocess.run(pc, capture_output=True, timeout=60)
check(f"circle preview frames {pw}x{ph}: rc={r.returncode} bytes={len(r.stdout)}", r.returncode == 0 and len(r.stdout) == 2 * pw * ph * 3)
if r.returncode: print(r.stderr[-500:])
print("FAILED:", fails or "none")
if not fails: print("ALL V52 PASSED")
