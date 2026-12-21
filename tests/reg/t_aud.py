import sys,time,subprocess,os,glob,re
sys.path.insert(0,"/home/claude/work/v24mod")
os.environ["XDG_SESSION_TYPE"]="x11"
import ffrec
ffrec.list_cameras=lambda:[]
ffrec.list_microphones=lambda:[(ffrec.DEFAULT_MIC,"default"),("USB Mic","usbmic")]
ffrec.default_monitor=lambda:"alsa_output.test.monitor"
real=subprocess.Popen
def fake(cmd,*a,**k):
    if isinstance(cmd,list) and cmd and cmd[0]=="ffmpeg":
        out=[];i=0
        while i<len(cmd):
            if cmd[i]=="-f" and cmd[i+1]=="pulse":
                f=880 if "monitor" in cmd[i+3] else 440
                out+=["-f","lavfi","-i",f"sine=frequency={f}:sample_rate=48000"]; i+=4; continue
            out.append(cmd[i]); i+=1
        cmd=out
    return real(cmd,*a,**k)
ffrec.subprocess.Popen=fake
app=ffrec.App()
def pump(t=0.3):
    e=time.time()+t
    while time.time()<e: app.update(); time.sleep(0.02)
def until(c,l=60):
    e=time.time()+l
    while time.time()<e and not c(): app.update(); time.sleep(0.02)
pump(); v=app.v
app.v["device"].set([l for l in app.cam_labels if l.startswith("Screen")][0]); app._on_camera_change()
v["hw"].set(False); v["quality"].set(32); v["stop_delay"].set(0); v["rec_preview"].set(False); v["audio_delay"].set(0); v["auto_sync"].set(False)
v["res"].set(list(app.modes)[-1]); v["fps"].set("10")
out="/home/claude/work/out_aud"; os.makedirs(out,exist_ok=True); v["folder"].set(out)
en=lambda w: not w.instate(["disabled"])
for name,mic,mon in (("none",0,0),("mic",1,0),("monitor",0,1),("both",1,1)):
    v["audio"].set(bool(mic)); v["aud1"].set("System sound" if mon else "Mix of all sources"); app._extras_changed(); v["template"].set("a_"+name); pump(0.2)
    print(f"[{name}] controls: mic-combo {en(app.ent_asrc)} mic-vol {en(app.sc_mic)} mon-vol {en(app.sc_mon)} aac {en(app.cb_ab)} delay {en(app.sp_delay)}")
    app.start(); until(lambda: app.proc is not None); pump(2.5)
    cmd=next(l for l in app.log.get("1.0","end").splitlines() if l.startswith("$ ffmpeg"))
    inputs=re.findall(r"-f pulse -i (\S+)",cmd)
    app.stop(); until(lambda: app.proc is None,30); pump(0.4)
    f=sorted(glob.glob(f"{out}/a_{name}*.mp4"))[-1]
    pr=subprocess.run(["ffprobe","-v","error","-show_entries","stream=codec_type","-of","csv=p=0",f],capture_output=True,text=True).stdout.split()
    vd=subprocess.run(["ffmpeg","-v","info","-i",f,"-vn","-af","volumedetect","-f","null","-"],capture_output=True,text=True).stderr
    m=re.search(r"max_volume: (\S+) dB",vd)
    print(f"   pulse inputs {inputs} | streams {pr} | peak {m.group(1) if m else 'n/a'} dB | -an: {'-an' in cmd.split()} | filter: {'amix' if 'amix' in cmd else ('-af' if ' -af ' in cmd else 'none')}")
# the test button for monitor only
v["audio"].set(False); v["monitor"].set(True)
app.test_camera(); until(lambda: app.test_proc is None,60); pump(0.5)
print("test, system sound only:",app.lbl_result.cget("text").replace("\n"," | "))
v["audio"].set(False); v["monitor"].set(False)
app.test_camera(); until(lambda: app.test_proc is None,60); pump(0.5)
print("test, no audio:",app.lbl_result.cget("text").replace("\n"," | ")[:110])
app.destroy()
