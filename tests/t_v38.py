import sys, time, json
src = open("/home/claude/work/t_v24.py").read()
exec(src[:src.index("app = ffrec.App()")])
ffrec.list_cameras = lambda: [("CamA", "/dev/video0"), ("CamB", "/dev/video2"), ("CamC", "/dev/video4"), ("CamD", "/dev/video6")]
def mk():
    a = ffrec.App()
    return a
app = mk()
def pump(t=0.3):
    e = time.time() + t
    while time.time() < e: app.update(); time.sleep(0.02)
pump(); v = app.v
app.xcam[0]["on"].set(True); app.xcam[1]["on"].set(True); v["layout"].set(ffrec.LAYOUT_PIP); v["pip_grid"].set("4x4"); pump(0.3)
app._set_pos(0, "full"); app._set_pos(1, "1,3"); app._set_pos(2, "2,0"); pump(0.2)
before = [v[k].get() for k in ffrec.POS_KEYS]; print("before:", before, v["pip_grid"].get())
app._save_config(); d = json.load(open(ffrec.PRESETS_FILE))["presets"][app.preset]; print("saved:", [d[k] for k in ffrec.POS_KEYS], d["pip_grid"])
app.destroy()
app2 = ffrec.App(); 
e = time.time() + 1.0
while time.time() < e: app2.update(); time.sleep(0.02)
print("after reload:", [app2.v[k].get() for k in ffrec.POS_KEYS], app2.v["pip_grid"].get(), "| cams on:", [r["on"].get() for r in app2.xcam])
app2.destroy()
