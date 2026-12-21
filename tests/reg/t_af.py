import sys,time,subprocess
sys.path.insert(0,"/home/claude/work/v24mod")
import ffrec
Z="zoom_absolute 0x009a090d (int) : min=100 max=500 step=1 default=100 value=100\n"
FULL=Z+"focus_automatic_continuous 0x009a090c (bool) : default=1 value=1\nfocus_absolute 0x009a090a (int) : min=0 max=255 step=5 default=0 value=0 flags=inactive\n"
AFONLY=Z+"focus_automatic_continuous 0x009a090c (bool) : default=1 value=1\n"
MANUAL=Z+"focus_absolute 0x009a090a (int) : min=0 max=255 step=5 default=0 value=0\n"
st={"o":FULL}; sent=[]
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
def en(w): return not w.instate(["disabled"])
for label,o in (("auto + manual",FULL),("auto only",AFONLY),("manual only",MANUAL),("none",Z)):
    print("==",label); st["o"]=o; v["autofocus"].set(True)
    app._detect_zoom(); pump()
    print(" af",app.hw_af,"focus",app.hw_focus,"| checkbox enabled",en(app.chk_af),"slider enabled",en(app.focus_scale),"| label",app.lbl_focus.cget("text"))
    print(" note:",app.lbl_focus_note.cget("text"))
    if app.hw_af:
        sent.clear(); v["autofocus"].set(False); app._on_autofocus(); pump(0.4)
        print(" AF off -> sent",sent,"| slider enabled",en(app.focus_scale))
        if app.hw_focus:
            sent.clear(); app.focus_scale.set(123); pump(0.5); print(" slider 123 -> sent",sent,"| label",app.lbl_focus.cget("text"))
        sent.clear(); v["autofocus"].set(True); app._on_autofocus(); pump(0.4); print(" AF on -> sent",sent)
    elif app.hw_focus:
        sent.clear(); app.focus_scale.set(60); pump(0.5); print(" slider 60 -> sent",sent)
sent.clear(); st["o"]=FULL; app._detect_zoom(); v["autofocus"].set(False); app._prepare_camera(); pump(0.4); print("== at camera open sent:",sent)
app.destroy()
