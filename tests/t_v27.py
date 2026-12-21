import sys, time, subprocess, importlib.util, os, re
src = open("/home/claude/work/t_v24.py").read()
exec(src[:src.index("pump()\nprint(\"tabs")])
ns = {}
exec(src[src.index("def fake_inputs"):src.index("def run(")], {"subprocess": subprocess}, ns)
def pump(t=0.3):
    e = time.time() + t
    while time.time() < e: app.update(); time.sleep(0.02)
ffrec.detect_modes = lambda d: {"1280x720": [30], "640x480": [30]}
pump(); v = app.v; v["hw"].set(False); v["res"].set("1280x720"); v["audio"].set(False)
app.xcam[0]["on"].set(True); app.xcam[1]["on"].set(True)
v["layout"].set(ffrec.LAYOUT_PIP)
app.xcam[0]["res"].set("640x480"); app.xcam[1]["res"].set("640x480")   # 4:3 cameras in 16:9 cells
c = app.build_command("/tmp/t24/p27.mp4"); g = c[c.index("-filter_complex")+1]
print("graph:", g[:700])
out = "/tmp/t24/p27.mp4"
c2 = [x for x in ns["fake_inputs"](c) if x != "-nostdin"]; fin = []
for x in c2: fin += (["-t", "1", x] if x == out else [x])
r = subprocess.run(["ffmpeg", "-y"] + fin[1:], capture_output=True, text=True); print("rc", r.returncode)
subprocess.run(["ffmpeg","-y","-loglevel","error","-i",out,"-frames:v","1","/tmp/t24/p27.png"])
# duplicates
print("-- duplicates")
app.xcam[1]["dev"].set(app.xcam[0]["dev"].get()); pump(0.3)
print(" cam3 after choosing cam2's device:", app.xcam[1]["dev"].get(), "| still in use:", app.xcam[1]["on"].get(), "| ids:", app._ctl_ids())
v["device"].set(app.xcam[0]["dev"].get()); app._on_camera_change(); pump(0.3)
print(" main set to cam2's device -> cam2 now:", app.xcam[0]["dev"].get(), "| ids:", app._ctl_ids())
print(" log tail:", [l for l in app.log.get("1.0","end").splitlines() if "switched" in l][-3:])
print(" grids active:", {i: any(str(b.cget('state'))!='disabled' for b in app.pos_btns[i].values()) for i in range(4)})
app.destroy()
