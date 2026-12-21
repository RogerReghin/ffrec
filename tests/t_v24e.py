import sys, time, subprocess, os
src = open("/home/claude/work/t_v24.py").read()
exec(src[:src.index("pump()\nprint(\"tabs")])
ns = {}
exec(src[src.index("def fake_inputs"):src.index("def run(")], {"subprocess": subprocess}, ns)
def pump(t=0.3):
    e = time.time() + t
    while time.time() < e: app.update(); time.sleep(0.02)
pump(); v = app.v; v["hw"].set(False); v["res"].set("1280x720"); v["audio"].set(False)
app.xcam[0]["on"].set(True); app.xcam[1]["on"].set(True)
v["box_c1"].set("#ffffff"); v["box_c2"].set("#ff0000"); v["box_c3"].set("#00c800")
for lay, name in ((ffrec.LAYOUT_PIP, "pip"), (ffrec.LAYOUT_SIDE, "side")):
    v["layout"].set(lay); out = f"/tmp/t24/box_{name}.mp4"
    c = app.build_command(out); c2 = [x for x in ns["fake_inputs"](c) if x != "-nostdin"]; fin = []
    for x in c2: fin += (["-t", "1", x] if x == out else [x])
    r = subprocess.run(["ffmpeg", "-y"] + fin[1:], capture_output=True, text=True)
    subprocess.run(["ffmpeg","-y","-loglevel","error","-i",out,"-frames:v","1",f"/tmp/t24/box_{name}.png"])
    print(name, r.returncode)
app.destroy()
