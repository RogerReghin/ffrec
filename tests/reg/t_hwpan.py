import sys,time,subprocess
sys.path.insert(0,"/home/claude/work/v24mod")
import ffrec
CTRLS="""
                    pan_absolute 0x009a0908 (int)    : min=-36000 max=36000 step=3600 default=0 value=0
                   tilt_absolute 0x009a0909 (int)    : min=-36000 max=36000 step=3600 default=0 value=0
                   zoom_absolute 0x009a090d (int)    : min=100 max=500 step=1 default=100 value=100
"""
NOPAN="                   zoom_absolute 0x009a090d (int)    : min=100 max=500 step=1 default=100 value=100\n"
state={"out":CTRLS}; sent=[]
real=subprocess.run
class R:
    def __init__(s,o="",rc=0): s.stdout=o; s.stderr=""; s.returncode=rc
def fake(cmd,*a,**k):
    if isinstance(cmd,list) and cmd[:1]==["v4l2-ctl"]:
        if "-c" in cmd: sent.append(cmd[-1]); return R()
        if "--list-ctrls" in cmd: return R(state["out"])
        return R()
    return real(cmd,*a,**k)
ffrec.subprocess.run=fake
ffrec.list_cameras=lambda:[("Cam","/dev/video0")]
app=ffrec.App()
def pump(t=0.3):
    e=time.time()+t
    while time.time()<e: app.update(); time.sleep(0.02)
pump(); v=app.v
for label,out in (("WITH pan/tilt",CTRLS),("NO pan/tilt",NOPAN)):
    print("==",label); state["out"]=out
    v["zoom_mode"].set(ffrec.ZOOM_CAMERA); app._zoom_pref=ffrec.ZOOM_CAMERA; app._detect_zoom(); pump()
    print("hw_pan:",app.hw_pan)
    print("sliders visible:",[sc.winfo_ismapped() for _,_,sc,_ in app.pan_widgets],"enabled:",[not sc.instate(["disabled"]) for _,_,sc,_ in app.pan_widgets])
    print("note:",repr(app.lbl_pan_note.cget("text")))
    sent.clear(); app.zoom_scale.set(300); pump(0.5); print("zoom 300 sent:",sent)
    if app.hw_pan["pan_x"]:
        sent.clear(); app.pan_widgets[0][2].set(18000); app.pan_widgets[1][2].set(-7200); pump(0.5)
        print("pan/tilt sent:",sent,"| labels",[lv.cget("text") for *_,lv in app.pan_widgets])
        sent.clear(); app.zoom_scale.set(100); pump(0.5); print("zoom back to widest sent (no pan):",sent)
        app.zoom_scale.set(400); pump(0.5)
        sent.clear(); v["zoom_mode"].set(ffrec.ZOOM_DIGITAL); app._on_zoom_mode(); pump(0.4)
        print("to digital, sent:",sent,"vars",v["hw_pan"].get(),v["hw_tilt"].get(),"digital sliders range",[sc.cget("to") for _,_,sc,_ in app.pan_widgets])
        v["zoom_mode"].set(ffrec.ZOOM_CAMERA); app._on_zoom_mode(); pump(0.3)
        sent.clear(); app._zoom_reset(); pump(0.4); print("Reset sent:",sent)
    else:
        print("digital after:"); v["zoom_mode"].set(ffrec.ZOOM_DIGITAL); app._on_zoom_mode(); pump(0.3)
        print(" note:",repr(app.lbl_pan_note.cget("text")))
app.destroy()
