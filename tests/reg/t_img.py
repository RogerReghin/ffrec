import sys,time,subprocess
sys.path.insert(0,"/home/claude/work/v24mod")
import ffrec
Z="zoom_absolute 0x009a090d (int) : min=100 max=500 step=1 default=100 value=100\n"
FULL=Z+"""brightness 0x00980900 (int) : min=0 max=255 step=1 default=128 value=140
contrast 0x00980901 (int) : min=0 max=255 step=1 default=128 value=128
saturation 0x00980902 (int) : min=0 max=255 step=1 default=128 value=128
white_balance_automatic 0x0098090c (bool) : default=1 value=1
gain 0x00980913 (int) : min=0 max=255 step=1 default=0 value=0
power_line_frequency 0x00980918 (menu) : min=0 max=2 default=2 value=2
white_balance_temperature 0x0098091a (int) : min=2000 max=6500 step=1 default=4000 value=4000 flags=inactive
sharpness 0x0098091b (int) : min=0 max=255 step=1 default=128 value=128
"""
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
c=ffrec.list_ctrls("x"); print("parsed:",{k:(d["type"],d.get("min"),d.get("max"),d["default"],d["value"],d["inactive"]) for k,d in c.items()})
app.open_image_dialog(); pump()
win=app.img_win
def walk(w):
    for ch in w.winfo_children():
        yield ch; yield from walk(ch)
scales=[w for w in walk(win) if w.winfo_class()=="TScale"]
print("sliders:",len(scales),"enabled:",[not w.instate(["disabled"]) for w in scales])
# find by order: brightness, contrast, saturation, hue, gamma, gain, sharpness, wb temp
br,co,sa,hu,ga,gn,sh,wb=scales
print("brightness initial (camera value 140):",br.get(), "| WB temp slider enabled while auto on:", not wb.instate(["disabled"]))
sent.clear(); br.set(200); pump(0.5); print("brightness 200 -> sent",sent,"| saved",v["image"].get())
chk=[w for w in walk(win) if w.winfo_class()=="TCheckbutton"][0]
sent.clear(); chk.invoke(); pump(0.4); print("auto WB off -> sent",sent,"| temp slider enabled:",not wb.instate(["disabled"]))
sent.clear(); wb.set(5200); pump(0.5); print("temp 5200 -> sent",sent)
# camera open re-applies only what user changed
sent.clear(); app._prepare_camera(); pump(0.4); print("camera open sent:",sent)
# reset
btn=[w for w in walk(win) if w.winfo_class()=="TButton" and w.cget("text")=="Reset all"][0]
sent.clear(); btn.invoke(); pump(0.4); print("reset all sent:",sent,"| saved:",v["image"].get())
sent.clear(); app._prepare_camera(); pump(0.3); print("camera open after reset sent:",sent)
app._close_image_dialog()
# camera with none
st["o"]=Z; app.open_image_dialog(); pump()
sc=[w for w in walk(app.img_win) if w.winfo_class()=="TScale"]
print("no-control camera: all disabled:",all(w.instate(["disabled"]) for w in sc),"| note:",[w.cget("text") for w in walk(app.img_win) if w.winfo_class()=="TLabel" and "does not offer" in str(w.cget("text"))])
subprocess.run=real
real(["import","-window","root","/home/claude/work/shot_img.png"])
app._close_image_dialog()
app.destroy()
