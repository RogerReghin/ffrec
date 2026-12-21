import sys,time,subprocess,os
sys.path.insert(0,"/home/claude/work/v24mod")
os.environ["XDG_SESSION_TYPE"]="wayland"
import ffrec
ffrec.list_cameras=lambda:[("Cam","/dev/video0")]
calls=[]; behaviour={"cancel":False,"n":0}
class FakePortal:
    def start(self,token=""):
        calls.append(token)
        if behaviour["cancel"]: raise RuntimeError("Screen sharing was cancelled.")
        behaviour["n"]+=1
        r,w=os.pipe(); return {"fd":r,"node":1,"w":640,"h":360,"token":f"NEW{behaviour['n']}"}
    def close(self): pass
ffrec.ScreenPortal=FakePortal
rf=ffrec.feeder_cmd
ffrec.feeder_cmd=lambda f,fps:["ffmpeg","-v","error","-re","-f","lavfi","-i",f"testsrc2=size={f['w']}x{f['h']}:rate={fps}","-pix_fmt","bgr0","-f","rawvideo","-"]
rw=ffrec.shutil.which; ffrec.shutil.which=lambda n:("/usr/bin/"+n if n.startswith("gst-") else rw(n))
rr=subprocess.run
class R:
    def __init__(s,o=""): s.stdout=o;s.stderr="";s.returncode=0
ffrec.subprocess.run=lambda c,*a,**k: R("keepalive-time") if isinstance(c,list) and c[:1]==["gst-inspect-1.0"] else rr(c,*a,**k)
app=ffrec.App()
def pump(t=0.3):
    e=time.time()+t
    while time.time()<e: app.update(); time.sleep(0.02)
def until(c,l=30):
    e=time.time()+l
    while time.time()<e and not c(): app.update(); time.sleep(0.02)
pump()
en=lambda w: not w.instate(["disabled"])
print("button enabled on camera:",en(app.btn_reselect))
app.v["device"].set([l for l in app.cam_labels if "PipeWire" in l][0]); app._on_camera_change(); pump()
print("button enabled on Wayland screen:",en(app.btn_reselect))
app.v["portal_token"].set("OLD")
app.toggle_preview(); until(lambda: app.preview_proc is not None); pump(1.0)
print("1st preview asked portal with token:",calls[-1],"| now stored:",app.v["portal_token"].get())
app.reselect_screen(); until(lambda: app.preview_proc is not None and not app._feed_job); pump(1.0)
print("reselect asked portal with token:",repr(calls[-1]),"| preview running again:",app.preview_proc is not None and app.preview_proc.poll() is None,"| new token stored:",app.v["portal_token"].get())
app.toggle_preview(); pump(0.5)
# cancelled dialog keeps the old choice
behaviour["cancel"]=True; before=app.v["portal_token"].get()
app.reselect_screen(); until(lambda: not app._feed_job and app._feed_go is None); pump(0.5)
print("cancelled: asked with",repr(calls[-1]),"| token restored to previous:",app.v["portal_token"].get()==before,"| result:",app.lbl_result.cget("text"),"| button enabled again:",en(app.btn_reselect))
app.destroy()
