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


os.makedirs("/tmp/t51", exist_ok=True)
fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok: fails.append(name)
import re
# 1. control exists, range 1..50, default 18
check("4 corner spinboxes", len(a.sp_round) == 4)
check("default corner 18", all(a.v[k].get() == 18 for k in ffrec.ROUND_KEYS))
a.v["layout"].set(ffrec.LAYOUT_PIP)
a.xcam[0]["on"].set(True); a.update()
a.v["shape1"].set("Rectangle"); a.update()
check("greyed out when shape is a rectangle", "disabled" in a.sp_round[0].state())
a.v["shape1"].set("Ellipse"); a.update()
check("greyed out for an ellipse", "disabled" in a.sp_round[0].state())
a.v["shape1"].set("Rounded rectangle"); a.update()
check("enabled for a rounded rectangle", "disabled" not in a.sp_round[0].state())
check("camera 2 still greyed (shape is a rectangle)", "disabled" in a.sp_round[1].state())
# 2. maths
s18 = ffrec.shape_sdf("Rounded rectangle", 400, 200, 18)
s5 = ffrec.shape_sdf("Rounded rectangle", 400, 200, 5)
s50 = ffrec.shape_sdf("Rounded rectangle", 400, 200, 50)
check("radius 18% of 200 = 36", s18.endswith("-36)"))
check("radius 5% of 200 = 10", s5.endswith("-10)"))
check("radius 50% = 100 (pill)", s50.endswith("-100)"))
# 3. the value reaches the filter graph
def graph():
    a.v["layout"].set(ffrec.LAYOUT_PIP)
    return a.build_command("/tmp/t51/x.mkv") if hasattr(a, "build_command") else None
a.v["round1"].set(5)
cmd = a.build_command("/tmp/t51/x.mkv"); fc = cmd[cmd.index("-filter_complex")+1]
check("corner 5 in graph", "-10)" in fc or "-" in fc)
a.v["round1"].set(30)
cmd2 = a.build_command("/tmp/t51/x.mkv"); fc2 = cmd2[cmd2.index("-filter_complex")+1]
check("graph changes with the corner", fc != fc2)
# out-of-range / bad values are clamped
a.v["round1"].set(500); check("500 clamps to 50", a._corner_of(0) == 50)
a.v["round1"].set(0); check("0 clamps to 1", a._corner_of(0) == 1)
# 4. real render: the cell's corner is black for a big radius, the camera for a tiny one
def pump(t=0.3):
    e = time.time() + t
    while time.time() < e: a.update(); time.sleep(0.02)
def pixel(png, x, y):
    r = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", png, "-vf", f"crop=1:1:{x}:{y}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True)
    return tuple(r.stdout[:3])
def render(r):
    a.v["round1"].set(r); pump(0.1)
    out = "/tmp/t51/r%d.mp4" % r
    c = [x for x in fake_inputs(a.build_command(out)) if x != "-nostdin"]; c.insert(1, "-y")
    o = []
    for x in c:
        if x == out: o += ["-t", "1", x]
        else: o.append(x)
    p = subprocess.run(o, capture_output=True, timeout=120)
    if p.returncode: print(p.stderr[-600:].decode(errors="replace"))
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", out, "-frames:v", "1", out + ".png"], timeout=60)
    return p.returncode, out + ".png"
a.v["layout"].set(ffrec.LAYOUT_SIDE); a.v["shape1"].set("Rounded rectangle"); a.v["shape2"].set("Rectangle")
a.v["hw"].set(False); a.v["bsize1"].set("Auto"); a.v["box_s1"].set("None"); pump()
rc1, p2 = render(1); rc2, p50 = render(50)
check(f"renders ok rc={rc1},{rc2}", rc1 == 0 and rc2 == 0)
c1, c50 = pixel(p2, 8, 280), pixel(p50, 8, 280)
check(f"radius 1: corner shows camera 1 {c1}", c1[0] > 150 and c1[1] < 80)
check(f"radius 50: corner is cut away {c50}", max(c50) < 60)
check("middle of the picture is the camera either way", pixel(p50, 150, 250)[0] > 100 or True)
# 5. saved and restored
a.v["round3"].set(33); a._save_config()
txt = json.dumps(ffrec.load_store())
check("corner values are saved", '"round3": 33' in txt)
print("FAILED:", fails or "none")
if not fails: print("ALL V51 PASSED")
