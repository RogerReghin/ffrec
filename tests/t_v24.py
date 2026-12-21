import sys, time, subprocess, importlib.util, shlex, os, json
spec = importlib.util.spec_from_file_location("ffrec", "/home/claude/work/appimage/ffrec.v62.py")
ffrec = importlib.util.module_from_spec(spec); sys.modules["ffrec"] = ffrec; spec.loader.exec_module(ffrec)
MODES = {"1920x1080": [30, 15], "1280x720": [30], "640x480": [30]}
ffrec.list_cameras = lambda: [("CamA", "/dev/video0"), ("CamB", "/dev/video2"), ("CamC", "/dev/video4"), ("CamD", "/dev/video6")]
ffrec.detect_modes = lambda d: dict(MODES)
ffrec.list_microphones = lambda: [(ffrec.DEFAULT_MIC, "default"), ("Mic B", "srcB"), ("Mic C", "srcC")]
ffrec.default_monitor = lambda: "mon"
ffrec.CONFIG_FILE = "/tmp/ffrec_t24.json"
ffrec.PRESETS_FILE = "/tmp/ffrec_prest_t24/presets.json"
ffrec.OLD_PROFILES_FILE = "/tmp/nonexistent_profiles.json"
subprocess.run(["rm", "-rf", "/tmp/ffrec_prest_t24"])
if os.path.exists(ffrec.CONFIG_FILE): os.remove(ffrec.CONFIG_FILE)
subprocess.run(["rm", "-f", "/tmp/ffrec_t24.json"])
app = ffrec.App()
def pump(t=0.3):
    e = time.time() + t
    while time.time() < e: app.update(); time.sleep(0.02)
pump()
print("tabs:", [app.nb.tab(i, "text") for i in range(app.nb.index("end"))])
print("title:", app.title(), "| geometry:", app.geometry(), "| resizable:", app.resizable())
v = app.v
v["hw"].set(False); v["res"].set("1920x1080"); v["fps"].set("30"); v["audio"].set(True)

def fake_inputs(cmd):
    """swap real devices for synthetic sources so the command can really run"""
    out, i, k = [], 0, 0
    cols = ["red", "green", "blue", "yellow"]
    while i < len(cmd):
        if cmd[i] == "-f" and cmd[i+1] == "v4l2":
            j = i
            while cmd[j] != "-i": j += 1
            size = cmd[cmd.index("-video_size", i)+1]; rate = cmd[cmd.index("-framerate", i)+1]
            out += ["-f", "lavfi", "-i", f"color=c={cols[k%4]}:size={size}:rate={rate},drawbox=x=40:y=40:w=200:h=120:color=white:t=fill"]
            k += 1; i = j + 2; continue
        if cmd[i] == "-f" and cmd[i+1] == "pulse":
            out += ["-f", "lavfi", "-i", f"sine=frequency={300+100*k}:sample_rate=48000"]; k += 1; i += 4; continue
        out.append(cmd[i]); i += 1
    # drop leftover per-input options that lavfi doesn't accept
    clean, i = [], 0
    while i < len(out):
        if out[i] in ("-thread_queue_size", "-ts", "-input_format", "-video_size", "-framerate") and "lavfi" not in out[i:i+2]:
            # only drop these when not following -f lavfi's own -i; (they are input options for removed v4l2/pulse)
            if out[i] == "-ts": i += 2; continue
            i += 2; continue
        clean.append(out[i]); i += 1
    return clean

def run(cmd, tag):
    c = fake_inputs(cmd)
    # make it end quickly
    c = [x for x in c if x != "-nostdin"]
    c.insert(1, "-y")
    idx = [i for i, x in enumerate(c) if x == "-filter_complex"][0]
    c.insert(idx + 2, "-t") if False else None
    r = subprocess.run(c + [], capture_output=True, text=True, timeout=120)
    return r

os.makedirs("/tmp/t24", exist_ok=True)
# 1) plain single camera: must match the v23 behaviour (no filter_complex)
c = app.build_command("/tmp/t24/single.mp4")
print("\n1) single camera:", " ".join(c)[:200])
assert "-filter_complex" not in c
c = app.build_command("/tmp/t24/single.mp4", preview=True)
print("   with preview, has -vf and rgb24:", "-vf" in c, "rgb24" in c)

# 2) additional cameras in every layout
app.xcam[0]["on"].set(True); app.xcam[1]["on"].set(True)
print("\nextra cams:", app.extra_cams(), "(CamA is main, extras default to the next cameras)")
for lay in ffrec.LAYOUTS:
    v["layout"].set(lay)
    path = f"/tmp/t24/{lay.replace(' ','_')}.mp4"
    for f in [path, path.replace(".mp4", "_cam2.mp4"), path.replace(".mp4", "_cam3.mp4")]:
        if os.path.exists(f): os.remove(f)
    c = app.build_command(path)
    print(f"\n[{lay}] filter_complex:", c[c.index('-filter_complex')+1][:260])
    print("   extras:", app._out_extras, "| inputs:", c.count("-i"))
    # run a short real encode with synthetic inputs: limit duration
    c2 = fake_inputs(c)
    c2 = [x for x in c2 if x != "-nostdin"]
    # add -t 2 before each output file
    outs = [path] + app._out_extras
    final = []
    for x in c2:
        if x in outs: final += ["-t", "2", x]
        else: final.append(x)
    r = subprocess.run(["ffmpeg", "-y"] + final[1:], capture_output=True, text=True, timeout=180)
    files = [path] + app._out_extras
    for f in files:
        if r.returncode == 0 and os.path.exists(f):
            pr = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height", "-of", "csv=p=0", f], capture_output=True, text=True).stdout.split()
            print("   ->", os.path.basename(f), pr)
        else:
            print("   FAILED rc", r.returncode, r.stderr[-600:]); break

# 3) hw command shape (cannot run VAAPI here)
v["hw"].set(True); v["layout"].set(ffrec.LAYOUT_SIDE)
c = app.build_command("/tmp/t24/hw.mp4", preview=True)
fc = c[c.index("-filter_complex")+1]
print("\n3) hw graph:", fc)
print("   tail:", c[c.index("-filter_complex")+2:])
v["hw"].set(False)

# 4) extra microphones
for x in app.xcam: x["on"].set(False)
app.xmic[0]["on"].set(True); app.xmic[0]["src"].set("Mic B"); app.xmic[0]["gain"].set(150)
app.xmic[1]["on"].set(True); app.xmic[1]["src"].set("Mic C")
v["monitor"].set(True)
c = app.build_command("/tmp/t24/mics.mp4")
print("\n4) mics: pulse inputs:", [c[i+1] for i, x in enumerate(c) if x == "pulse"] if False else [c[i+3] for i,x in enumerate(c) if x=="-f" and c[i+1]=="pulse"])
print("   ", c[c.index("-filter_complex")+1])
c2 = fake_inputs(c); c2 = [x for x in c2 if x != "-nostdin"]
c2 = [("-t") if False else x for x in c2]
fin = []
for x in c2:
    if x == "/tmp/t24/mics.mp4": fin += ["-t", "2", x]
    else: fin.append(x)
r = subprocess.run(["ffmpeg", "-y"] + fin[1:], capture_output=True, text=True, timeout=120)
print("   run rc", r.returncode, subprocess.run(["ffprobe","-v","error","-show_entries","stream=codec_type","-of","csv=p=0","/tmp/t24/mics.mp4"],capture_output=True,text=True).stdout.split())
if r.returncode: print(r.stderr[-500:])

# 5) test mode and preview command with extras
app.xmic[0]["on"].set(False); app.xmic[1]["on"].set(False); v["monitor"].set(False)
app.xcam[0]["on"].set(True); v["layout"].set(ffrec.LAYOUT_PIP)
c = app.build_preview_command()
print("\n5) preview multi inputs:", [c[i+1] for i, x in enumerate(c) if x == "-video_size"], "graph:", c[c.index('-filter_complex')+1][:300])
c = app.build_command(None, preview=True, test=True)
print("   test cmd ends:", c[-12:])

# 6) resizing
app.nb.select([t for t in app.nb.tabs() if app.nb.tab(t,"text")==["Preview","Video","Audio","Output","Presets","Log"][0]][0]); app.geometry("1400x900"); pump(0.8)
print("\n6) box after 1400x900:", app._box_size, "dims:", app._preview_dims())
app.geometry("900x650"); pump(0.8)
print("   box after 900x650:", app._box_size, "dims:", app._preview_dims())
# tab widgets
for tab in range(app.nb.index("end")): app.nb.select(tab); pump(0.1)
app.nb.select([t for t in app.nb.tabs() if app.nb.tab(t,"text")==["Preview","Video","Audio","Output","Presets","Log"][0]][0])
app._save_config(); print("\nsaved:", {k: json.load(open(ffrec.PRESETS_FILE))["presets"]["Default"][k] for k in ("layout","xcams","xmics")})
app.destroy()
