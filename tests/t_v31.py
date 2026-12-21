import sys, time, subprocess, re, json
src = open("/home/claude/work/t_v24.py").read()
exec(src[:src.index("pump()\nprint(\"tabs")])
ns = {}
exec(src[src.index("def fake_inputs"):src.index("def run(")], {"subprocess": subprocess}, ns)
def pump(t=0.3):
    e = time.time() + t
    while time.time() < e: app.update(); time.sleep(0.02)
ffrec.detect_modes = lambda d: {"1280x720": [30], "640x480": [30]}
pump(); v = app.v; v["hw"].set(False); v["res"].set("1280x720"); v["fps"].set("30"); v["audio"].set(True)
offs = lambda c: [(c[i+1], c[i+2:i+4]) for i,x in enumerate(c) if x=="-itsoffset"]
print("main delay widget enabled (single camera):", not app.sp_vdelay[0].instate(["disabled"]))
v["vdelay1"].set(700)
c = app.build_command("/tmp/t24/m.mp4"); print("single camera, main 700:", offs(c))
v["audio_delay"].set(-200); c = app.build_command("/tmp/t24/m.mp4"); print("  + audio_delay -200 (video held):", offs(c)); v["audio_delay"].set(0)
v["vdelay1"].set(0)
app.xmic[0]["on"].set(True); app.xmic[1]["on"].set(True); app.xmic[0]["delay"].set(400); app.xmic[1]["delay"].set(900)
print("mic delay widgets:", [not w.instate(["disabled"]) for w in app.xmic_dl])
v["vdelay1"].set(300)
c = app.build_command("/tmp/t24/m2.mp4"); print("main cam 300 + mics 400/900:", offs(c))
v["audio_delay"].set(250); c = app.build_command("/tmp/t24/m2.mp4"); print("  audio_delay +250:", offs(c)); v["audio_delay"].set(0)
out = "/tmp/t24/m3.mp4"; c = app.build_command(out)
c2 = [x for x in ns["fake_inputs"](c) if x != "-nostdin"]; fin = []
for x in c2: fin += (["-t", "3", x] if x == out else [x])
r = subprocess.run(["ffmpeg", "-y"] + fin[1:], capture_output=True, text=True); print("real run rc", r.returncode, r.stderr[-200:] if r.returncode else "")
app._save_config()
d = json.load(open(ffrec.PRESETS_FILE))["presets"]["Default"]; print("saved:", d["vdelay1"], d["xmics"])
app.destroy()
