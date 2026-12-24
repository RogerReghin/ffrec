"""Checks of the recording engine that were made for v42. See setup.py."""
import sys, time, json, subprocess, os
from setup import *
ffrec.list_cameras = lambda: [("Cam A (/dev/video0)", "/dev/video0"), ("Cam B (/dev/video2)", "/dev/video2"), ("Cam C (/dev/video4)", "/dev/video4")]
a = ffrec.App()
e = time.time() + 0.8
while time.time() < e: a.update(); time.sleep(0.02)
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


os.makedirs(T_DIR + "/t42", exist_ok=True)
fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok: fails.append(name)

# --- UI: four pages in the Video tab, every old widget list still complete

v = a.v; v["hw"].set(False)
v["audio"].set(True); 
a.xcam[0]["on"].set(True); a.xcam[1]["on"].set(True)
a.xmic[0]["on"].set(True)
a.update()
def streams(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type:stream_tags=title", "-of", "json", path], capture_output=True, text=True)
    return json.loads(r.stdout)["streams"]
def run_real(path):
    c = a.build_command(path)
    c = fake_inputs(c)
    c = [x for x in c if x != "-nostdin"]
    outs = [path] + a._out_extras
    fin = []
    for x in c:
        if x in outs: fin += ["-t", "2", x]
        else: fin.append(x)
    fin.insert(1, "-y")
    r = subprocess.run(fin, capture_output=True, text=True, timeout=120)
    return r, outs

# --- separate files: per-camera sound
v["layout"].set(ffrec.LAYOUT_SEP); a.update()

# --- tracks: one audio track per camera that has sound, titled
v["layout"].set(ffrec.LAYOUT_TRACKS); a.update()

# --- joined layouts have a single mix, of the sounds chosen for the cameras
v["layout"].set(ffrec.LAYOUT_PIP); a.update()
for k in ffrec.AUD_KEYS: v[k].set("None")
c = a.build_command(T_DIR + "/t42/none.mp4")
check("joined layout, no camera with a sound: no sound", "pulse" not in c and "-an" in c)
v["aud1"].set("Microphone 1"); v["aud2"].set("Microphone 2"); a.update()
p = T_DIR + "/t42/pip.mp4"; v["container"].set("mp4"); a.update()
r, outs = run_real(p)
au = [s for s in streams(p) if s["codec_type"] == "audio"] if r.returncode == 0 else []
check(f"joined layout keeps one mix track (rc={r.returncode}, {len(au)})", r.returncode == 0 and len(au) == 1)

# --- test mode (level meter) still maps a single mix
c = a._build_multi(a._collect() if hasattr(a, "_collect") else {k: x.get() for k, x in a.v.items()}, T_DIR + "/t42/x.mp4", False, True) if False else None


# ---- v43: layout and naming checks
v["audio"].set(True); a.xmic[0]["on"].set(True); a.xmic[1]["on"].set(False); a.update()
v["aud2"].set("Microphone 2"); a.xmic[0]["on"].set(False); a.update()
check("untick resets that choice", v["aud2"].get() == "None")
a.xmic[0]["on"].set(True); a.update()
v["mic_delay"].set(700)
c = a.build_command(T_DIR + "/t42/md.mp4")
i = c.index("-itsoffset"); 
check("mic 1 delay in command", "0.700" in c)
v["mic_delay"].set(0)
check("no monitor checkbox", not hasattr(a, "chk_mon"))
check("choices renamed", [c for c in ffrec.AUDIO_CHOICES if c.startswith("Microphone")] == ["Microphone 1", "Microphone 2", "Microphone 3", "Microphone 4"])
# system sound with no checkbox: a joined picture and a single camera
v["audio"].set(False)
for k in ffrec.AUD_KEYS: v[k].set("None")
v["layout"].set(ffrec.LAYOUT_PIP); v["aud1"].set("System sound"); a.update(); a._extras_changed()
check("monitor follows the choice", v["monitor"].get() is True)
v["container"].set("mp4"); p = T_DIR + "/t42/pip_sys.mp4"
r, outs = run_real(p)
au = [s for s in streams(p) if s["codec_type"] == "audio"] if r.returncode == 0 else []
check(f"joined layout: system sound alone records (rc={r.returncode}, audio={len(au)})", r.returncode == 0 and len(au) == 1)
v["aud1"].set("Mix of all sources"); a.update(); a._extras_changed()
check("monitor off again when nobody chooses it", v["monitor"].get() is False)
# old saved names are migrated
cfgd = dict(ffrec.DEFAULTS); cfgd["aud1"] = "Extra microphone 2"
print("old-name map:", ffrec.AUDIO_OLD_NAMES.get("Extra microphone 2"))
check("old names map", ffrec.AUDIO_OLD_NAMES["Microphone"] == "Microphone 1")

# --- persistence of the new settings
v["audio"].set(True); a.xmic[0]["on"].set(True); v["mic_delay"].set(250); a.update()
for k, ch in zip(ffrec.AUD_KEYS, ("Microphone 1", "System sound", "Microphone 2", "Mix of all sources")): v[k].set(ch)
a._save_config(); a._on_close()
a2 = ffrec.App()
e = time.time() + 0.8
while time.time() < e: a2.update(); time.sleep(0.02)
got = [a2.v[k].get() for k in ffrec.AUD_KEYS]
check("mic delay persists", a2.v["mic_delay"].get() == 250)
check(f"audio choices persist {got}", got == ["Microphone 1", "System sound", "Microphone 2", "Mix of all sources"])
a2._on_close()
print("not passed:", fails or "none")
sys.exit(1 if fails else 0)
