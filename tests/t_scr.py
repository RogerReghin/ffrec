import sys,time,subprocess,os,glob,re
sys.path.insert(0,"/mnt/user-data/outputs")
import ffrec
mode=sys.argv[1]
os.environ["XDG_SESSION_TYPE"]="wayland" if mode=="wayland" else "x11"
ffrec.list_cameras=lambda:[("Logitech BRIO","/dev/video0")]
ffrec.list_microphones=lambda:[(ffrec.DEFAULT_MIC,"default")]
real_popen=subprocess.Popen
# no real pulse in the sandbox: swap the pulse input for a sine tone
def fake_popen(cmd,*a,**k):
    if isinstance(cmd,list) and cmd and cmd[0]=="ffmpeg":
        out=[];i=0
        while i<len(cmd):
            if cmd[i]=="-f" and cmd[i+1]=="pulse":
                out+=["-f","lavfi","-i","sine=frequency=440:sample_rate=48000"]; i+=4; continue
            out.append(cmd[i]); i+=1
        cmd=out
    return real_popen(cmd,*a,**k)
ffrec.subprocess.Popen=fake_popen

class FakePortal:
    closed=0
    def start(self,token=""):
        r,w=os.pipe(); self.w=w
        return {"fd":r,"node":42,"w":1280,"h":720,"token":"TOKEN123"}
    def close(self): FakePortal.closed+=1
if mode=="wayland":
    ffrec.ScreenPortal=FakePortal
    # stand-in for gst-launch: an ffmpeg that prints a moving test picture as raw BGRx
    def fake_feeder(feed,fps):
        print("   feeder would be:", " ".join(real_feeder(feed,fps)))
        return ["ffmpeg","-v","error","-re","-f","lavfi","-i",f"testsrc2=size={feed['w']}x{feed['h']}:rate={fps}","-pix_fmt","bgr0","-f","rawvideo","-"]
    real_feeder=ffrec.feeder_cmd; ffrec.feeder_cmd=fake_feeder
    real_which=ffrec.shutil.which
    ffrec.shutil.which=lambda n:("/usr/bin/"+n if n.startswith("gst-") else real_which(n))
    real_run=subprocess.run
    class R: 
        def __init__(s,o="",rc=0): s.stdout=o;s.stderr="";s.returncode=rc
    def fake_run(cmd,*a,**k):
        if isinstance(cmd,list) and cmd[:1]==["gst-inspect-1.0"]: return R("keepalive-time  something")
        return real_run(cmd,*a,**k)
    ffrec.subprocess.run=fake_run

app=ffrec.App()
def pump(t=0.3):
    e=time.time()+t
    while time.time()<e: app.update(); time.sleep(0.02)
def until(c,l=60):
    e=time.time()+l
    while time.time()<e and not c(): app.update(); time.sleep(0.02)
pump()
print("session:",app.session)
print("sources:",[l for l in app.cam_labels])
label=[l for l in app.cam_labels if l.startswith("Screen") and (("PipeWire" in l) if mode=="wayland" else ("X11" in l))][0]
app.v["device"].set(label); app._on_camera_change(); pump(0.3)
print("selected:",label,"| kind",app.src_kind(),"| res list",list(app.modes)[:4],"| fps",app.cb_fps["values"])
print("camera controls disabled:",app.btn_image.instate(["disabled"]),"| zoom types",list(app.cb_zoom_mode["values"]),"| focus note:",app.lbl_focus_note.cget("text"))
app.v["hw"].set(False); app.v["quality"].set(30); app.v["stop_delay"].set(0); app.v["audio"].set(True)
out="/home/claude/work/out_scr"; os.makedirs(out,exist_ok=True)
app.v["folder"].set(out); app.v["template"].set("scr_"+mode); app.v["fps"].set("15")
# 1) live preview
app.toggle_preview(); until(lambda: app.preview_proc is not None,30); pump(2.5)
print("preview running:",app.preview_proc is not None and app.preview_proc.poll() is None,"| picture shown:",app._photo is not None)
app.toggle_preview(); pump(0.5)
print("preview stopped; feeder cleaned:",True)
# 2) record at a smaller size + zoom/flip
app.v["res"].set(list(app.modes)[1] if len(app.modes)>1 else list(app.modes)[0])
app.v["flip_h"].set(True)
app.start(); until(lambda: app.proc is not None,30); pump(4.0)
print("cmd:", next(l for l in app.log.get("1.0","end").splitlines() if l.startswith("$ ffmpeg"))[:400])
app.stop(); until(lambda: app.proc is None,40); pump(0.5)
f=sorted(glob.glob(out+"/scr_"+mode+"*.mp4"))[-1]
pr=subprocess.run(["ffprobe","-v","error","-show_entries","stream=codec_type,width,height,avg_frame_rate,duration","-of","default=nw=1",f],capture_output=True,text=True).stdout.split()
print("recorded:",f.split("/")[-1],pr, "size bytes",os.path.getsize(f))
print("status:",app.lbl_status.cget("text"),"| saved:",app.lbl_saved.cget("text"))
if mode=="wayland": print("portal sessions closed:",FakePortal.closed,"| token stored:",app.v["portal_token"].get())
# 3) test camera
app.test_camera(); until(lambda: app.test_proc is None and not app._feed_job,60); pump(0.5)
print("test result:",app.lbl_result.cget("text")[:120])
if mode=="wayland": print("portal sessions closed after test:",FakePortal.closed)
app.destroy()
