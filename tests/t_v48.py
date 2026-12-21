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




os.makedirs("/tmp/t48", exist_ok=True)
v = a.v; v["hw"].set(False)
def pump(t=0.3):
    e = time.time() + t
    while time.time() < e: a.update(); time.sleep(0.02)
def mkimg(name, w, h, col="0x204060"):
    p = f"/tmp/t48/{name}.png"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"color=c={col}:s={w}x{h}", "-frames:v", "1", p], check=True)
    return p
def dims(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0:s=x", path], capture_output=True, text=True)
    return r.stdout.strip()

# ---------- the size list
sizes = list(ffrec.BG_SIZES)
areas = [int(s_.split("x")[0]) * int(s_.split("x")[1]) for s_ in sizes]
check("list starts at 4K and ends at 640x480", sizes[0] == "3840x2160" and sizes[-1] == "640x480")
check("sizes are sorted from big to small", areas == sorted(areas, reverse=True))
check("all sizes even", all(int(x) % 2 == 0 for s_ in sizes for x in s_.split("x")))
for need in ("1920x1080", "1280x720", "1024x768", "800x600", "2560x1440", "1366x768"):
    check(f"has {need}", need in sizes)

# ---------- picking the next larger size
cases = {(3840, 2160): "3840x2160", (1920, 1080): "1920x1080", (800, 600): "800x600", (640, 480): "640x480",
         (1000, 600): "1024x600", (1000, 1000): "1280x1024", (5000, 3000): "3840x2160", (100, 100): "640x480",
         (1921, 1080): "2048x1152", (1280, 700): "1280x720"}
for (w_, h_), want in cases.items():
    got = ffrec.pick_bg_size(w_, h_)
    check(f"image {w_}x{h_} -> {got} (want {want})", got == want)
# each pick holds the image (or is the biggest)
import random
random.seed(3)
ok = True
for _ in range(300):
    w_, h_ = random.randint(50, 4500), random.randint(50, 3000)
    got = ffrec.pick_bg_size(w_, h_); gw, gh = (int(x) for x in got.split("x"))
    if not ((gw >= w_ and gh >= h_) or got == "3840x2160"): ok = False
    if gw >= w_ and gh >= h_:  # nothing smaller would hold it
        if any(int(s_.split("x")[0]) >= w_ and int(s_.split("x")[1]) >= h_ and int(s_.split("x")[0]) * int(s_.split("x")[1]) < gw * gh for s_ in sizes): ok = False
check("pick_bg_size on 300 random pictures: holds the image, smallest such size", ok)

# ---------- choosing an image in the app picks the size
v["layout"].set(ffrec.LAYOUT_BG); pump()
p1 = mkimg("a1000x600", 1000, 600)
v["bg_image"].set(p1); pump()
check(f"1000x600 picture -> {v['bg_size'].get()}", v["bg_size"].get() == "1024x600")
p2 = mkimg("b1920x1080", 1920, 1080)
v["bg_image"].set(p2); pump()
check("1920x1080 picture -> 1920x1080", v["bg_size"].get() == "1920x1080")
p3 = mkimg("c800x600", 800, 600)
v["bg_image"].set(p3); pump()
check("800x600 picture -> 800x600", v["bg_size"].get() == "800x600")
v["bg_size"].set("1280x720"); pump()
check("the size can be changed by hand afterwards", v["bg_size"].get() == "1280x720")
v["bg_image"].set(""); pump()
check("clearing the picture keeps the size", v["bg_size"].get() == "1280x720")

# ---------- the recorded video has this size, whatever the camera resolution
cases = [("1280x720", "1920x1080"), ("640x480", "1280x720"), ("3840x2160", "1920x1080"), ("1024x600", "1920x1080")]
for size_, camres in cases:
    for ncams in (1, 3):
        for k in range(3): a.xcam[k]["on"].set(k < ncams - 1)
        v["res"].set(camres); v["bg_size"].set(size_); v["bg_image"].set(p1 if ncams == 3 else ""); v["bg_size"].set(size_); pump()
        out = f"/tmp/t48/rec_{size_}_{ncams}.mp4"
        rc = a.build_command(out)
        c = [x for x in fake_inputs(rc) if x != "-nostdin"]; c.insert(1, "-y")
        o = []
        for x in c:
            if x == out: o += ["-t", "1", x]
            else: o.append(x)
        r = subprocess.run(o, capture_output=True, timeout=180)
        got = dims(out) if r.returncode == 0 else "rc=%d" % r.returncode
        check(f"video {size_} with camera {camres}, {ncams} camera(s), image {'yes' if ncams == 3 else 'no'}: file is {got}", got == size_)
        if r.returncode: print(r.stderr[-800:].decode(errors="replace"))
# the file name token {res}
v["template"].set("x_{res}"); pump()
check("file name uses the video size", "1024x600" in a.lbl_preview.cget("text"))
v["template"].set("{res}_{fps}fps_{timestamp}")
# a picture that is not 16:9 fills the video without distortion (cover + crop)
v["bg_image"].set(mkimg("sq", 1000, 1000, "0xff8000")); pump()
fc = a.build_command("/tmp/t48/q.mp4"); fcs = fc[fc.index("-filter_complex") + 1]
check("picture stretched to fill, aspect kept (increase + crop)", "force_original_aspect_ratio=increase" in fcs and "crop=" in fcs)
# the preview follows the video's shape
v["bg_size"].set("1024x600"); pump()
pw, ph = a._preview_dims()
check(f"preview has the video's shape: {pw}x{ph}", abs(pw / ph - 1024 / 600) < 0.03)
v["layout"].set(ffrec.LAYOUT_SIDE); pump()
pw2, ph2 = a._preview_dims()
check(f"other layouts keep the camera's shape: {pw2}x{ph2}", abs(pw2 / ph2 - 16 / 9) < 0.03)
v["layout"].set(ffrec.LAYOUT_BG); pump()
pc = a.build_preview_command()
o = []
for x in fake_inputs(pc):
    if x == "-nostdin": continue
    o.append(x)
    if x == "pipe:1": o[-1:] = ["-t", "1", "pipe:1"]
o.insert(1, "-y")
r = subprocess.run(o, capture_output=True, timeout=120)
pw, ph = a._preview_dims()
check(f"preview frames are {pw}x{ph}: rc={r.returncode}", r.returncode == 0 and len(r.stdout) > 0 and len(r.stdout) % (pw * ph * 3) == 0)
# widget state and persistence
a.nb.select(1); pump()
check("size box enabled in the background layout", a.cb_bg_size.instate(["!disabled"]))
v["layout"].set(ffrec.LAYOUT_SIDE); pump()
check("size box disabled in other layouts", a.cb_bg_size.instate(["disabled"]))
v["layout"].set(ffrec.LAYOUT_BG); v["bg_size"].set("2560x1440"); a._save_config(); a._on_close()
a2 = ffrec.App()
e = time.time() + 0.8
while time.time() < e: a2.update(); time.sleep(0.02)
check("size persists", a2.v["bg_size"].get() == "2560x1440")
# ---------- the detach menu
a2.xcam[0]["on"].set(True); a2.xcam[1]["on"].set(True); a2.update()
items = a2.detach_menu_items()
check(f"menu: {[t for _k, t in items]}", [t for _k, t in items] == ["Detach preview", "Detach camera 1", "Detach camera 2", "Detach camera 3"])
a2.toggle_cam_window(1); a2.update()
check("menu text turns to Attach", dict(a2.detach_menu_items())[1] == "Attach camera 2")
a2.toggle_detach(); a2.update()
check("preview item turns to Attach", a2.detach_menu_items()[0][1] == "Attach preview")
check("main button is next to a menu button", a2.btn_detach.master is a2.btn_detach_more.master and not hasattr(a2, "camdet"))
a2.toggle_detach(); a2.toggle_cam_window(1); a2.update()
a2.xcam[0]["on"].set(False); a2.xcam[1]["on"].set(False); a2.update()
check("single camera: only the preview item", [k for k, _t in a2.detach_menu_items()] == ["preview"])
a2._on_close()
print("FAILED:", fails if fails else "none")
print("ALL V48 PASSED" if not fails else "V48 FAILED")
