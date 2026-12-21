import sys,time,subprocess,os,glob,re,signal
sys.path.insert(0,"/home/claude/work/v24mod")
case=sys.argv[1]
os.environ["XDG_SESSION_TYPE"]="x11" if case=="x11kill" else "wayland"
import ffrec
ffrec.list_cameras=lambda:[]
ffrec.list_microphones=lambda:[(ffrec.DEFAULT_MIC,"default")]
ffrec.SHARE_STALL=None
alerts=[]
ffrec.messagebox.showwarning=lambda title,msg,**k: alerts.append((title,msg))
real_popen=subprocess.Popen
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
if case!="x11kill":
    class FP:
        revoked=False
        def start(self,t=""): r,w=os.pipe(); return {"fd":r,"node":1,"w":1280,"h":720,"token":""}
        def close(self): pass
    if case!="portal": ffrec.ScreenPortal=FP
    after={"feeder":("4","exit"),"stall":("2","silent"),"portal":("600","exit"),"manual":("600","exit"),"tray":("4","exit")}[case]
    ffrec.feeder_cmd=lambda f,fps:["/usr/bin/python3.12","/home/claude/work/feeder_live.py",str(f["w"]),str(f["h"]),str(fps),after[0],after[1]]
    rw=ffrec.shutil.which; ffrec.shutil.which=lambda n:("/usr/bin/"+n if n.startswith("gst-") else rw(n))
    rr=subprocess.run
    class R:
        def __init__(s,o=""): s.stdout=o;s.stderr="";s.returncode=0
    ffrec.subprocess.run=lambda c,*a,**k: R("keepalive-time") if isinstance(c,list) and c[:1]==["gst-inspect-1.0"] else rr(c,*a,**k)
app=ffrec.App()
app.SHARE_STALL_SECONDS=5
def pump(t=0.3):
    e=time.time()+t
    while time.time()<e: app.update(); time.sleep(0.02)
def until(c,l=60):
    e=time.time()+l
    while time.time()<e and not c(): app.update(); time.sleep(0.02)
pump(); v=app.v
want="PipeWire" if case!="x11kill" else "X11"
app.v["device"].set([l for l in app.cam_labels if l.startswith("Screen") and want in l][0]); app._on_camera_change()
v["hw"].set(False); v["quality"].set(32); v["stop_delay"].set(0); v["rec_preview"].set(False); v["audio"].set(True); v["monitor"].set(False); v["audio_delay"].set(0); v["auto_sync"].set(False)
v["res"].set(list(app.modes)[-1]); v["fps"].set("10"); v["tray_hide"].set(case=="tray")
out="/home/claude/work/out_lost"; os.makedirs(out,exist_ok=True); v["folder"].set(out); v["template"].set("lost_"+case)
app.start(); until(lambda: app.proc is not None,30); pump(1.0)
t0=time.time()
if case=="x11kill": pump(2.0); app.proc.send_signal(signal.SIGKILL)
if case=="manual": pump(2.0); app.stop()
if case=="tray": print("  window while recording:",app.state())
until(lambda: app.proc is None,60); pump(1.0)
f=sorted(glob.glob(out+"/lost_"+case+"*.mp4"))
dur=None
if f:
    r=subprocess.run(["ffprobe","-v","error","-show_entries","format=duration","-of","csv=p=0",f[-1]],capture_output=True,text=True)
    dur=r.stdout.strip() or ("unreadable: "+r.stderr.strip()[:60])
print(f"[{case}] recording lasted {time.time()-t0:.1f}s after start | file duration: {dur} | window: {app.state()} | status: {app.lbl_status.cget('text')}")
print("  alert shown:",bool(alerts))
for t,m in alerts: print("  ALERT:",t,"|",m.replace("\n"," // "))
print("  buttons: start enabled",str(app.btn_start.cget("state")),"| stop",str(app.btn_stop.cget("state")))
app.destroy()
