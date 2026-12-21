import sys,time,subprocess,os,glob
sys.path.insert(0,"/home/claude/work/v24mod")
os.environ["XDG_SESSION_TYPE"]="x11"
case=sys.argv[1]
import ffrec
ffrec.list_cameras=lambda:[]
ffrec.list_microphones=lambda:[(ffrec.DEFAULT_MIC,"default")]
if case in ("click","helperdies","show"):
    wp=subprocess.Popen(["/usr/bin/python3.12","/home/claude/work/fake_watcher.py"]); time.sleep(1.2)
if case=="click":   # simulate the user choosing "Stop recording" in the tray menu after 3 s
    ffrec.TRAY_CODE=ffrec.TRAY_CODE.replace("Gtk.main()","GLib.timeout_add(3500, lambda: stop.emit('activate') or False)\nGtk.main()")
if case=="show":
    ffrec.TRAY_CODE=ffrec.TRAY_CODE.replace("Gtk.main()","GLib.timeout_add(2500, lambda: show.emit('activate') or False)\nGtk.main()")
app=ffrec.App()
def pump(t=0.3):
    e=time.time()+t
    while time.time()<e: app.update(); time.sleep(0.02)
def until(c,l=40):
    e=time.time()+l
    while time.time()<e and not c(): app.update(); time.sleep(0.02)
pump(); v=app.v
v["device"].set([l for l in app.cam_labels if l.startswith("Screen")][0]); app._on_camera_change()
v["hw"].set(False); v["quality"].set(32); v["stop_delay"].set(0); v["rec_preview"].set(False); v["audio"].set(False); v["monitor"].set(False); v["audio_delay"].set(0)
v["res"].set(list(app.modes)[-1]); v["fps"].set("10")
out="/home/claude/work/out_tray"; os.makedirs(out,exist_ok=True); v["folder"].set(out); v["template"].set("tray_"+case)
v["tray_hide"].set(case!="off")
print(f"[{case}] before: window state:",app.state())
app.start(); until(lambda: app.proc is not None); pump(1.5)
print("  1.5 s into recording: window state:",app.state(),"| tray helper running:",app.tray is not None and app.tray.poll() is None,"| ready:",app.tray_ready)
if case=="helperdies":
    pump(0.5); app.tray.kill(); pump(1.0)
    print("  helper killed -> window state:",app.state(),"| recording still running:",app.proc is not None)
    app.stop()
elif case=="show":
    pump(2.0); print("  'Show ffrec window' chosen -> window state:",app.state(),"| tray still there:",app.tray is not None,"| still recording:",app.proc is not None)
    app.stop()
elif case in ("off",):
    pump(1.0); app.stop()
elif case=="nowatcher":
    pump(1.0); app.stop()
# 'click' case stops itself through the tray menu
until(lambda: app.proc is None,40); pump(0.6)
print("  after recording: window state:",app.state(),"| tray gone:",app.tray is None,"| saved:",app.lbl_saved.cget("text"),"| status:",app.lbl_status.cget("text"))
for l in app.log.get("1.0","end").splitlines():
    if "tray" in l.lower() or "Tray" in l: print("  log:",l[:170])
app.destroy()
if case in ("click","helperdies","show"): wp.kill()
