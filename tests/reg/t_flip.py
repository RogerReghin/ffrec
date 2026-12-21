import sys,time,subprocess
sys.path.insert(0,"/home/claude/work/v24mod")
import ffrec
BASE="zoom_absolute 0x009a090d (int) : min=100 max=500 step=1 default=100 value=100\n"
HW=BASE+"horizontal_flip 0x00980914 (bool) : default=0 value=0\nvertical_flip 0x00980915 (bool) : default=0 value=0\n"
HALF=BASE+"horizontal_flip 0x00980914 (bool) : default=0 value=0\n"
st={"o":BASE}; sent=[]
real=subprocess.run
class R:
    def __init__(s,o=""): s.stdout=o; s.stderr=""; s.returncode=0
def fake(cmd,*a,**k):
    if isinstance(cmd,list) and cmd[:1]==["v4l2-ctl"]:
        if "-c" in cmd: sent.append(cmd[-1]); return R()
        if "--list-ctrls" in cmd: return R(st["o"])
        return R()
    return real(cmd,*a,**k)
ffrec.subprocess.run=fake
ffrec.list_cameras=lambda:[("Cam","/dev/video0")]
app=ffrec.App()
def pump(t=0.3):
    e=time.time()+t
    while time.time()<e: app.update(); time.sleep(0.02)
pump(); v=app.v
app.v["hw"].set(False); app.v["res"].set("1280x720")
def vf(c): return c[c.index("-vf")+1] if "-vf" in c else None
for label,o in (("camera has both",HW),("camera has only horizontal",HALF),("camera has none",BASE)):
    print("==",label); st["o"]=o
    app._detect_zoom(); pump()
    v["flip_h"].set(False); v["flip_v"].set(False)
    sent.clear(); v["flip_h"].set(True); v["flip_v"].set(True); app._on_flip(); pump(0.5)
    print(" hw_flip",app.hw_flip,"| sent to camera:",sent)
    print(" record -vf:",vf(app.build_command("o.mp4")),"| preview -vf:",vf(app.build_preview_command()))
    print(" note:",app.lbl_flip_note.cget("text"))
    # with digital zoom: flip then crop
    app.zoom_scale.set(1.0)
    v["zoom_mode"].set(ffrec.ZOOM_DIGITAL); app._zoom_pref=ffrec.ZOOM_DIGITAL; v["zoom_digital"].set(2.0)
    print(" with zoom -vf:",vf(app.build_command("o.mp4")))
    v["zoom_digital"].set(1.0)
    sent.clear(); v["flip_h"].set(False); v["flip_v"].set(False); app._on_flip(); pump(0.4); print(" cleared -> sent",sent,"| record -vf:",vf(app.build_command("o.mp4")))
app.destroy()
