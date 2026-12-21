import sys, time, subprocess, re
src = open("/home/claude/work/t_v24.py").read()
exec(src[:src.index("pump()\nprint(\"tabs")])
ns = {}
exec(src[src.index("def fake_inputs"):src.index("def run(")], {"subprocess": subprocess}, ns)
def pump(t=0.3):
    e = time.time() + t
    while time.time() < e: app.update(); time.sleep(0.02)
ffrec.detect_modes = lambda d: {"1920x1080": [30], "1280x720": [30], "640x480": [30]}
pump(); v = app.v; v["hw"].set(False); v["audio"].set(False); v["res"].set("1280x720"); v["fps"].set("30")
app.xcam[0]["on"].set(True); app.xcam[1]["on"].set(True); v["layout"].set(ffrec.LAYOUT_PIP); v["pip_grid"].set("3x3"); pump(0.4)
def render(tag, secs=2):
    out = f"/tmp/t24/{tag}.mp4"; c = app.build_command(out)
    c2 = [x for x in ns["fake_inputs"](c) if x != "-nostdin"]; fin = []
    for x in c2: fin += (["-t", str(secs), x] if x == out else [x])
    r = subprocess.run(["ffmpeg", "-y"] + fin[1:], capture_output=True, text=True)
    print(tag, "rc", r.returncode, r.stderr[-400:] if r.returncode else "")
    subprocess.run(["ffmpeg","-y","-v","error","-ss","1.0","-i",out,"-frames:v","1",f"/tmp/t24/{tag}.png"])
    return c
print("widgets per camera:", len(app.cb_shape), len(app.cb_bsize), [len(x) for x in app.sc_move])
# main full rectangle + 2 insets with different shapes
v["shape2"].set("Circle"); v["shape3"].set("Rounded rectangle"); v["bsize2"].set("10"); v["bsize3"].set("4")
v["box_c2"].set("#ff3030"); v["box_c3"].set("#30ff30")
c = render("s1"); print("   graph has masks:", "alphamerge" in c[c.index("-filter_complex")+1])
# main as an ellipse, move insets
v["shape1"].set("Ellipse"); v["bsize1"].set("12"); v["mx2"].set(-50); v["my3"].set(-100)
c = render("s2")
fg = c[c.index("-filter_complex")+1]; print("   overlays:", re.findall(r"overlay=x=[^\[;]*", fg)[:3])
# main as a circle in a side-by-side layout, no box on cam 3
v["layout"].set(ffrec.LAYOUT_SIDE if hasattr(ffrec,"LAYOUT_SIDE") else ffrec.LAYOUTS[1]); v["shape1"].set("Circle"); v["box_s3"].set("None"); pump(0.3)
c = render("s3")
app.destroy()
