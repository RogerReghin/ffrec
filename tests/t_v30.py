import sys, time, subprocess, re
src = open("/home/claude/work/t_v24.py").read()
exec(src[:src.index("pump()\nprint(\"tabs")])
ns = {}
exec(src[src.index("def fake_inputs"):src.index("def run(")], {"subprocess": subprocess}, ns)
def pump(t=0.3):
    e = time.time() + t
    while time.time() < e: app.update(); time.sleep(0.02)
ffrec.detect_modes = lambda d: {"1280x720": [30], "640x480": [30]}
pump(); v = app.v; v["hw"].set(False); v["audio"].set(False); v["res"].set("1280x720"); v["fps"].set("30")
app.xcam[0]["on"].set(True); v["layout"].set(ffrec.LAYOUT_PIP); pump(0.3)
print("delay widgets:", len(app.sp_vdelay), [str(w.cget('state')) if hasattr(w,'cget') else '' for w in app.sp_vdelay])
for d in (0, 1000):
    v["vdelay1"].set(d); v["vdelay2"].set(d)
    c = app.build_command(f"/tmp/t24/d{d}.mp4")
    print(d, [c[i:i+2] for i,x in enumerate(c) if x=="-itsoffset"])
v["vdelay1"].set(0); v["vdelay2"].set(1500)
out = "/tmp/t24/dly.mp4"; c = app.build_command(out)
c2 = [x for x in ns["fake_inputs"](c) if x != "-nostdin"]; fin = []
for x in c2: fin += (["-t", "3", x] if x == out else [x])
r = subprocess.run(["ffmpeg", "-y"] + fin[1:], capture_output=True, text=True); print("rc", r.returncode, r.stderr[-300:] if r.returncode else "")
print(subprocess.run(["ffprobe","-v","error","-show_entries","format=duration","-of","csv=p=0",out],capture_output=True,text=True).stdout.strip())
for t in (0.3, 1.0, 2.0):
    subprocess.run(["ffmpeg","-y","-v","error","-ss",str(t),"-i",out,"-frames:v","1",f"/tmp/t24/dly_{t}.png"])
    px = subprocess.run(["convert",f"/tmp/t24/dly_{t}.png","-format","%[pixel:p{900,500}]","info:"],capture_output=True,text=True).stdout
    print("t",t,"inset area pixel:",px)
app.destroy()
