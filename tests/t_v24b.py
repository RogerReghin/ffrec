import sys, time, subprocess, importlib.util, os
exec(open("/home/claude/work/t_v24.py").read().split("pump()\nprint(\"tabs")[0])
def pump(t=0.3):
    e = time.time() + t
    while time.time() < e: app.update(); time.sleep(0.02)
pump(); v = app.v; v["hw"].set(False); v["res"].set("1920x1080")
app.xcam[0]["on"].set(True); v["layout"].set(ffrec.LAYOUT_SIDE)
c = app.build_command("/tmp/t24/prev.mp4", preview=True)
src = open("/home/claude/work/t_v24.py").read()
ns = {}
exec(src[src.index("def fake_inputs"):src.index("def run(")], {"subprocess": subprocess}, ns)
c2 = [x for x in ns["fake_inputs"](c) if x != "-nostdin"]
c2 = [x for i, x in enumerate(c2)]
fin = []
for x in c2:
    if x == "/tmp/t24/prev.mp4": fin += ["-t", "2", x]
    else: fin.append(x)
i=fin.index("rawvideo"); fin[i-1:i-1]=["-t","2"]
p = subprocess.run(["ffmpeg", "-y"] + fin[1:] , capture_output=True)
pw, ph = app._preview_dims()
print("rc", p.returncode, "preview bytes", len(p.stdout), "frame", pw*ph*3, "frames", len(p.stdout)/(pw*ph*3))
if p.returncode: print(p.stderr[-400:].decode())
# drive the real UI with frames: use the app's FrameReader on those bytes
class S:
    def __init__(s, d): s.d = d; s.o = 0
    def read(s, n): r = s.d[s.o:s.o+n]; s.o += n; return r
app.frame_reader = ffrec.FrameReader(S(p.stdout), pw, ph); app.frame_reader.start()
app.update_idletasks(); pump(0.6)
subprocess.run(["import", "-window", "root", "/tmp/t24/shot_preview.png"])
for i, name in enumerate(["video", "audio", "output", "log"], start=1):
    app.nb.select(i); pump(0.4); subprocess.run(["import", "-window", "root", f"/tmp/t24/shot_{name}.png"])
app.destroy()
