import sys, time, subprocess, importlib.util, os, json, re
spec = importlib.util.spec_from_file_location("ffrec", "/home/claude/work/appimage/ffrec.v62.py")
ffrec = importlib.util.module_from_spec(spec); sys.modules["ffrec"] = ffrec; spec.loader.exec_module(ffrec)
M = {"1920x1080": [30, 15], "1280x720": [30, 15], "640x480": [30]}
ffrec.list_cameras = lambda: [("CamA", "/dev/video0"), ("CamB", "/dev/video2"), ("CamC", "/dev/video4"), ("CamD", "/dev/video6")]
ffrec.detect_modes = lambda d: dict(M)
ffrec.list_microphones = lambda: [(ffrec.DEFAULT_MIC, "default"), ("Mic B", "srcB")]
ffrec.default_monitor = lambda: "mon"
ffrec.CONFIG_FILE = "/tmp/ffrec_t26.json"
subprocess.run(["rm", "-f", ffrec.CONFIG_FILE])
ffrec.PRESETS_FILE = "/tmp/ffrec_prest_t26/presets.json"
ffrec.OLD_PROFILES_FILE = "/tmp/nonexistent_profiles.json"
subprocess.run(["rm", "-rf", "/tmp/ffrec_prest_t26"])
# fake cameras: video2 has hardware zoom + flip + focus; the others have nothing
CTRL = {"/dev/video2": "zoom_absolute 0x009a090d (int) : min=100 max=500 step=1 default=100 value=100\nhorizontal_flip 0x00980914 (bool) : default=0 value=0\nfocus_automatic_continuous 0x009a090c (bool) : default=1 value=1\nfocus_absolute 0x009a090a (int) : min=0 max=250 step=5 default=0 value=0\n"}
sent = []
real = subprocess.run
class R:
    def __init__(s, o=""): s.stdout = o; s.stderr = ""; s.returncode = 0
def fake(cmd, *a, **k):
    if isinstance(cmd, list) and cmd[:1] == ["v4l2-ctl"]:
        dev = cmd[cmd.index("-d") + 1]
        if "-c" in cmd: sent.append((dev, cmd[-1])); return R()
        if "--list-ctrls" in cmd: return R(CTRL.get(dev, ""))
        return R()
    return real(cmd, *a, **k)
ffrec.subprocess.run = fake
app = ffrec.App()
def pump(t=0.3):
    e = time.time() + t
    while time.time() < e: app.update(); time.sleep(0.02)
pump(); v = app.v
v["hw"].set(False); v["res"].set("1920x1080"); v["fps"].set("30"); v["audio"].set(False)
def graph(c): return c[c.index("-filter_complex")+1]
def vsizes(c): return [c[i+1] for i, x in enumerate(c) if x == "-video_size"]

print("== 1) per-camera resolution")
app.xcam[0]["on"].set(True); app.xcam[1]["on"].set(True)   # cams 2 and 3 = CamB, CamC
v["layout"].set(ffrec.LAYOUT_SIDE); pump(0.2)
c = app.build_command("/tmp/t24/a.mp4"); print(" auto, joined:", vsizes(c))
app.xcam[0]["res"].set("1920x1080"); app.xcam[0]["fps"].set("15")
c = app.build_command("/tmp/t24/a.mp4"); print(" cam2 1920x1080@15:", vsizes(c), [c[i+1] for i,x in enumerate(c) if x=="-framerate"])
app._fill_cam_modes(0); print(" cam2 res list:", list(app.xcam_res[0]["values"]), "fps list:", list(app.xcam_fps[0]["values"]))
v["layout"].set(ffrec.LAYOUT_TRACKS); pump(0.2)
app.xcam[0]["res"].set(ffrec.AUTO); app.xcam[0]["fps"].set(ffrec.AUTO)
c = app.build_command("/tmp/t24/a.mkv"); print(" tracks auto (modest):", vsizes(c))
app.xcam[1]["res"].set("640x480")
c = app.build_command("/tmp/t24/a.mkv"); print(" tracks cam3 640x480:", vsizes(c))
app.xcam[1]["res"].set(ffrec.AUTO)

print("== 2) per-camera controls")
print(" controls list:", list(app.cb_ctl["values"]))
v["layout"].set(ffrec.LAYOUT_SIDE); pump(0.2)
v["flip_h"].set(True); v["zoom_mode"].set(ffrec.ZOOM_DIGITAL); app._zoom_pref = ffrec.ZOOM_DIGITAL; v["zoom_digital"].set(2.0)
c = app.build_command("/tmp/t24/a.mp4")
print(" main flip+zoom -> main chain:", re.findall(r"\[0:v\]([^\[]*)\[c0\]", graph(c))[0][:90])
app.ctl_var.set(app._ctl_label(1)); app._on_ctl_pick(); pump(0.3)
print(" selected cam", app.ctl+1, "| flip_h var:", v["flip_h"].get(), "| zoom var:", v["zoom_digital"].get(), "| hw zoom caps:", bool(app.hw_zoom), "| hw flip:", app.hw_flip, "| af:", app.hw_af, "focus:", app.hw_focus)
print(" zoom modes offered:", list(app.cb_zoom_mode["values"]))
v["zoom_mode"].set(ffrec.ZOOM_CAMERA); app._zoom_pref = ffrec.ZOOM_CAMERA; app._on_zoom_mode(); pump(0.2)
sent.clear(); app.zoom_scale.set(300); app._on_zoom(300); pump(0.5)
print(" hw zoom sent to:", sent)
v["flip_h"].set(True); sent.clear(); app._on_flip(); pump(0.4); print(" flip sent to:", sent)
v["autofocus"].set(False); sent.clear(); app._on_autofocus(); pump(0.4); print(" focus sent to:", sent)
c = app.build_command("/tmp/t24/a.mp4"); print(" cam2 chain (hw flip/zoom -> no ffmpeg crop/flip):", re.findall(r"\[1:v\]([^\[]*)\[c1\]", graph(c))[0][:100])
sent.clear(); app._prepare_camera(); pump(0.6)
print(" prepare_camera sends:", sorted(set(sent)))
# switch back to main
app.ctl_var.set(app._ctl_label(0)); app._on_ctl_pick(); pump(0.3)
print(" back to main: flip_h", v["flip_h"].get(), "zoom", v["zoom_digital"].get(), "mode", v["zoom_mode"].get())
# digital zoom on cam 3 shows in graph; main keeps its own
app.ctl_var.set(app._ctl_label(2)); app._on_ctl_pick(); pump(0.3)
v["zoom_mode"].set(ffrec.ZOOM_DIGITAL); app._zoom_pref = ffrec.ZOOM_DIGITAL; v["zoom_digital"].set(3.0); v["flip_v"].set(True)
c = app.build_command("/tmp/t24/a.mp4"); g = graph(c)
for i in range(3): print(f"  cam{i+1}:", re.findall(rf"\[{i}:v\]([^\[]*)\[c{i}\]", g)[0][:80])
app.ctl_var.set(app._ctl_label(0)); app._on_ctl_pick(); pump(0.2)
v["flip_h"].set(False); v["zoom_digital"].set(1.0)

print("== 3) boxes")
app.xcam[0]["on"].set(True)
v["box_s1"].set("None"); v["box_s2"].set("Transparent"); v["box_c2"].set("#ff8800"); v["box_s3"].set("Solid"); v["box_c3"].set("#00ff00")
g = graph(app.build_command("/tmp/t24/a.mp4"))
print(" ", re.findall(r"drawbox=[^,\[]*", g))
print(" box controls enabled (joined):", [str(b.instate(["disabled"])) for b in app.btn_boxcolor], "swatch bg:", [l.cget("bg") for k, l in app.swatches][:3])

print("== 4) PiP places")
v["layout"].set(ffrec.LAYOUT_PIP); pump(0.3)
print(" positions now:", [v[k].get() for k in ffrec.POS_KEYS])
app._set_pos(1, "full"); print(" cam2 asks 'full' (taken by cam1) ->", v["pos2"].get())
app._set_pos(1, "br"); app._set_pos(2, "br"); print(" cam3 asks 'br' (taken by cam2) ->", v["pos3"].get())
app._set_pos(2, "tl"); app._set_pos(0, "mc"); app._set_pos(1, "full")
print(" cam1 moved to centre, cam2 full:", [v[k].get() for k in ffrec.POS_KEYS])
c = app.build_command("/tmp/t24/pip.mp4"); print(" ", re.findall(r"overlay=[^\[;]*|color=c=black[^\[]*", graph(c)))
btns = app.pos_btns[2]
print(" cam3 buttons disabled (taken):", sorted(k for k, b in btns.items() if str(b.cget("state")) == "disabled"))
app._set_pos(0, "full"); app._set_pos(1, "tr"); app._set_pos(2, "bl")
# enabling a 4th camera onto a taken place
app.xcam[2]["on"].set(True); pump(0.3); print(" cam4 enabled gets place:", v["pos4"].get(), "| all:", [v[k].get() for k in ffrec.POS_KEYS])
app.xcam[2]["on"].set(False)

print("== 5) real run, PiP with an inset in each corner + boxes")
def fake_inputs(cmd):
    out, i, k = [], 0, 0
    cols = ["red", "green", "blue", "yellow"]
    while i < len(cmd):
        if cmd[i] == "-f" and cmd[i+1] == "v4l2":
            j = i
            while cmd[j] != "-i": j += 1
            size = cmd[cmd.index("-video_size", i)+1]; rate = cmd[cmd.index("-framerate", i)+1]
            out += ["-f", "lavfi", "-i", f"color=c={cols[k%4]}:size={size}:rate={rate},drawbox=x=40:y=40:w=200:h=120:color=white:t=fill"]; k += 1; i = j + 2; continue
        if cmd[i] == "-f" and cmd[i+1] == "pulse":
            out += ["-f", "lavfi", "-i", "sine=frequency=400:sample_rate=48000"]; i += 4; continue
        if cmd[i] in ("-thread_queue_size", "-ts", "-input_format", "-video_size", "-framerate", "-itsoffset"):
            i += 2; continue
        out.append(cmd[i]); i += 1
    return out
app.xcam[0]["on"].set(True); app.xcam[1]["on"].set(True); app.xcam[2]["on"].set(True)
v["box_s1"].set("Solid"); v["box_s2"].set("Solid"); v["box_s3"].set("Transparent"); v["box_s4"].set("Solid"); v["box_c4"].set("#ff00ff")
v["pos1"].set("full"); app._set_pos(1, "tr"); app._set_pos(2, "bl"); app._set_pos(3, "br")
print(" positions:", [v[k].get() for k in ffrec.POS_KEYS])
out = "/tmp/t24/pip4.mp4"
c = app.build_command(out)
fin = []
for x in fake_inputs(c):
    fin += (["-t", "1", x] if x == out else [x])
r = real(["ffmpeg", "-y"] + [x for x in fin if x != "-nostdin"][1:] if False else ["ffmpeg", "-y"] + [x for x in fin[1:] if x != "-nostdin"], capture_output=True, text=True)
print(" rc", r.returncode); 
if r.returncode: print(r.stderr[-700:])
real(["ffmpeg", "-y", "-loglevel", "error", "-i", out, "-frames:v", "1", "/tmp/t24/pip4.png"])

print("== 6) saving")
app._save_config()
d = json.load(open(ffrec.PRESETS_FILE))["presets"]["Default"]
print(" camcfg cam2:", json.loads(d["camcfg"])["1"]["zoom_mode"], json.loads(d["camcfg"])["1"]["flip_h"], "| xcams res:", [x["res"] for x in json.loads(d["xcams"])], "| main flip saved:", d["flip_h"], "| pos:", [d[k] for k in ffrec.POS_KEYS])
app.nb.select([t for t in app.nb.tabs() if app.nb.tab(t,"text")==["Preview","Video","Audio","Output","Presets","Log"][1]][0]); pump(0.3); real(["import", "-window", "root", "/tmp/t24/v26_video.png"])
app.nb.select([t for t in app.nb.tabs() if app.nb.tab(t,"text")==["Preview","Video","Audio","Output","Presets","Log"][0]][0]); pump(0.3); real(["import", "-window", "root", "/tmp/t24/v26_preview.png"])
app.destroy()
app2 = ffrec.App(); 
print("== 7) reload: cam2 settings restored:", app2.cams[1]["cfg"]["zoom_mode"], app2.cams[1]["cfg"]["flip_h"], "| layout:", app2.v["layout"].get())
app2.destroy()
