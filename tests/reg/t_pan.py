import sys,time,subprocess
sys.path.insert(0,"/home/claude/work/v24mod")
import ffrec
sent=[]
real=subprocess.run
class R:
    stdout="";stderr="";returncode=0
def fake(cmd,*a,**k):
    if isinstance(cmd,list) and cmd[:1]==["v4l2-ctl"] and "-c" in cmd:
        sent.append(cmd[-1]); return R()
    return real(cmd,*a,**k)
ffrec.subprocess.run=fake
ffrec.list_cameras=lambda:[("Cam","/dev/video0")]
ffrec.detect_hw_zoom=lambda d:(100,500,1,100)
app=ffrec.App()
def pump(t=0.2):
    e=time.time()+t
    while time.time()<e: app.update(); time.sleep(0.02)
pump()
v=app.v
# 1) hw -> digital resets camera
v["zoom_mode"].set(ffrec.ZOOM_CAMERA); app._zoom_pref=ffrec.ZOOM_CAMERA; app._detect_zoom()
app.zoom_scale.set(350); pump(0.5)
print("hw zoom now", v["zoom_hw"].get(), "sent", sent)
sent.clear()
v["zoom_mode"].set(ffrec.ZOOM_DIGITAL); app._on_zoom_mode(); pump(0.5)
print("after hw->digital: sent", sent, "| zoom_hw", v["zoom_hw"].get(), "digital", v["zoom_digital"].get(), "pan", app.digital_pan())
print("pan sliders visible:", [sc.winfo_ismapped() for _,_,sc,_ in app.pan_widgets], "enabled:", [not sc.instate(["disabled"]) for _,_,sc,_ in app.pan_widgets])
# 2) digital zoom + pan
app.zoom_scale.set(2.0); pump(0.3)
print("pan enabled after zoom:", [not sc.instate(["disabled"]) for _,_,sc,_ in app.pan_widgets])
app.pan_widgets[0][2].set(1.0); app.pan_widgets[1][2].set(-1.0); pump(0.3)
print("pan", app.digital_pan(), "| filter:", app._crop_filter())
print("labels:", [lv.cget("text") for *_,lv in app.pan_widgets])
# 3) digital -> hw resets digital+pan
sent.clear()
v["zoom_mode"].set(ffrec.ZOOM_CAMERA); app._on_zoom_mode(); pump(0.4)
print("after digital->hw: digital", v["zoom_digital"].get(), "pan", app.digital_pan(), "sent", sent, "sliders visible", [sc.winfo_ismapped() for _,_,sc,_ in app.pan_widgets])
app.destroy()
