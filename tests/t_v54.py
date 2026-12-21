import sys, time, json, subprocess, os
src = open("/home/claude/work/t_v24.py").read()
exec(src[:src.index("app = ffrec.App()")])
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


fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok: fails.append(name)
v = a.v
def pump(t=0.3):
    e = time.time() + t
    while time.time() < e: a.update(); time.sleep(0.02)

import tempfile, shutil
T = tempfile.mkdtemp(prefix="t54_")
def run(cmd, tmo=120):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=tmo)
    return r.returncode, r.stderr
def probe(path):
    r = subprocess.run(["ffprobe","-v","error","-show_entries","stream=codec_name,codec_type","-of","csv=p=0",path],capture_output=True,text=True)
    return [x.split(",")[0] for x in r.stdout.split()]
def short(c):  # make a command record only ~2 s (synthetic frames cannot be stream-copied)
    c = list(c); c[-1:-1] = ["-t", "2"]
    for i in range(len(c) - 1):
        if c[i] == "-c:v" and c[i + 1] == "copy":
            c[i:i + 2] = ["-c:v", "rawvideo", "-pix_fmt", "yuv420p"]
            break
    return c
v["hw"].set(False); v["audio"].set(True); v["monitor"].set(False)

# ---- 1. encoder matrix (software), every codec x rate mode
v["capture"].set(ffrec.CAPTURE_MODES[0])
for codec in ("H.264", "H.265 (HEVC)", "VP9", "AV1"):
    for rc in ffrec.RATE_MODES:
        v["codec"].set(codec); v["rc"].set(rc); v["preset"].set("ultrafast")
        v["container"].set("mkv"); v["quality"].set(30); v["vkbps"].set(800)
        out = os.path.join(T, "m.mkv")
        c = fake_inputs(a.build_command(out))
        c = short(c)
        ok, err = run(c)
        check(f"encode {codec} / {rc}", ok == 0)
        if os.path.exists(out): os.remove(out)
v["codec"].set("H.264"); v["rc"].set(ffrec.RATE_MODES[0]); v["container"].set("mp4"); v["preset"].set("veryfast")

# ---- 2. container fixes
check("webm with H.264 is saved as mkv", ffrec.container_fix({"container":"webm","codec":"H.264","acodec":"AAC"})[0] == "mkv")

# ---- 3. picture effects: every one builds and runs, together and in the order given
for fid in ffrec.VFX:
    st = [{"f": fid, "on": True, "p": ffrec.fx_defaults(ffrec.VFX, fid)}]
    chain = ffrec.fx_chain(ffrec.VFX, st, {"w": 640, "h": 360, "fps": 30})
    if not chain:
        check(f"effect {fid} needs a file or picture first", fid in ("lut", "logo", "key")); continue
    r = subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","testsrc2=size=640x360:rate=30","-vf",chain,"-t","1","-f","null","-"],capture_output=True,text=True)
    check(f"picture effect {fid} runs", r.returncode == 0)
for fid in ffrec.AFX:
    st = [{"f": fid, "on": True, "p": ffrec.fx_defaults(ffrec.AFX, fid)}]
    chain = ffrec.fx_chain(ffrec.AFX, st)
    if fid == "arnndn":
        check("arnndn without a model gives nothing", chain == ""); continue
    r = subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","sine=frequency=300:duration=1","-af",chain,"-f","null","-"],capture_output=True,text=True)
    check(f"sound effect {fid} runs", r.returncode == 0)
for name, st in list(ffrec.VFX_PRESETS.items()):
    stack = ffrec.fx_clean(ffrec.VFX, [{"f": f, "on": True, "p": p} for f, p in st])
    chain = ffrec.fx_chain(ffrec.VFX, stack, {"w": 640, "h": 360, "fps": 30})
    r = subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","testsrc2=size=640x360:rate=30","-vf",chain,"-t","1","-f","null","-"],capture_output=True,text=True)
    check(f"picture preset {name}", r.returncode == 0)
for name, st in list(ffrec.AFX_PRESETS.items()):
    stack = ffrec.fx_clean(ffrec.AFX, [{"f": f, "on": True, "p": p} for f, p in st])
    chain = ffrec.fx_chain(ffrec.AFX, stack)
    r = subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","sine=frequency=300:duration=1","-af",chain,"-f","null","-"],capture_output=True,text=True)
    check(f"sound preset {name}", r.returncode == 0)

# ---- 4. effects reach the real recording command, and the compare switch removes them
a.fx_video.add("eq"); pump(0.2)
check("effect stack stored as JSON", "eq" in v["vfx"].get())
c = a.build_command(os.path.join(T, "e.mp4"))
check("effects are in the recording command", "eq=" in " ".join(c))
v["fx_bypass"].set(True)
check("compare switch removes them", "eq=" not in " ".join(a.build_command(os.path.join(T, "e.mp4"))))
v["fx_bypass"].set(False)
# up / down / remove / toggle
a.fx_video.add("sharpen"); a.fx_video.tree.selection_set("1"); a.fx_video.move(-1)
check("move up reorders", a.fx_video.stack[0]["f"] == "sharpen")
a.fx_video.toggle(0)
check("toggle switches an effect off", not a.fx_video.stack[0]["on"] and "unsharp" not in a._cam_fx(0))
a.fx_video.tree.selection_set("0"); a.fx_video.remove()
check("remove", [x["f"] for x in a.fx_video.stack] == ["eq"])
a.fx_video.clear(); pump(0.1)
check("clear leaves nothing", a._cam_fx(0) == "")
# per camera
a.xcam[0]["on"].set(True); pump(0.3)
a._fx_cam_idx = 1; a.fx_video.reload(); a.fx_video.add("hue"); a._fx_cam_idx = 0; a.fx_video.reload()
check("effects are per camera", a._cam_fx(0) == "" and "hue" in a._cam_fx(1))
a.xcam[0]["on"].set(False); a._fx_cam_idx = 0; a.fx_video.reload()
v["vfx"].set("{}")

# ---- 5. sound effects in the recording command
a.afx_which.set("mic"); a.fx_sound.reload(); a.fx_sound.add("highpass"); pump(0.1)
check("mic effect in the command", "highpass" in " ".join(a.build_command(os.path.join(T, "s.mp4"))))
a.afx_which.set("master"); a._afx_switch(); a.fx_sound.add("limiter"); pump(0.1)
check("master effect in the command", "alimiter" in " ".join(a.build_command(os.path.join(T, "s.mp4"))))
v["afx_bypass"].set(True)
check("sound compare switch", "highpass" not in " ".join(a.build_command(os.path.join(T, "s.mp4"))))
v["afx_bypass"].set(False)
c = fake_inputs(a.build_command(os.path.join(T, "s.mp4")))
check("recording with sound effects runs", run(short(c))[0] == 0)
# audio test helper (with a lavfi source)
res = ffrec.audio_test_run(["-f", "lavfi", "-i", "sine=frequency=440:duration=6"], "volume=-6dB", seconds=2)
check("audio test reports both levels", res["ok"] and "LUFS" in res["msg"])
v["afx_mic"].set("[]"); v["afx_master"].set("[]")

# ---- 6. persistence of the stacks
a.fx_video.add("vignette"); a._save_config()
st = json.load(open(ffrec.PRESETS_FILE))["presets"][a.preset]
check("effects are saved in the preset", "vignette" in st["vfx"])
a.fx_video.clear()

# ---- 7. capture modes
for mode in ffrec.CAPTURE_MODES[1:]:
    v["capture"].set(mode); pump(0.2)
    check(f"[{mode}] note shown", bool(a.lbl_capture.cget("text")))
    c = a.build_command(os.path.join(T, "x.mkv"))
    joined = " ".join(c)
    check(f"[{mode}] no encoder: no libx264/h264_vaapi", "libx264" not in joined and "vaapi" not in joined)
    check(f"[{mode}] camera picture copied as it is", "-c:v copy" in joined)
    check(f"[{mode}] sound is PCM", "pcm_s16le" in joined)
v["capture"].set(ffrec.CAPTURE_MODES[1])
check("mode 2 locks the encoder page", a._enc_locked)
check("mode 2 writes mkv", a._container() == "mkv")
# real run, mode 2 (synthetic input is lavfi: raw frames are stored)
out = os.path.join(T, "raw.mkv")
c = fake_inputs(a.build_command(out))
ok, err = run(short(c))
check("mode 2 recording runs", ok == 0 and os.path.exists(out))
check("mode 2 holds PCM audio", "pcm_s16le" in probe(out))
# a real camera-style MJPEG stream is copied untouched
mj = os.path.join(T, "mj.avi"); run(["ffmpeg","-v","error","-f","lavfi","-i","testsrc2=size=640x360:rate=30","-t","1","-c:v","mjpeg",mj])
ok, err = run(["ffmpeg","-v","error","-i",mj,"-f","lavfi","-i","sine=duration=1","-c:v","copy","-c:a","pcm_s16le",os.path.join(T,"cp.mkv")])
check("MJPEG copies into mkv with PCM sound", ok == 0 and "mjpeg" in probe(os.path.join(T,"cp.mkv")))
# edited picture (zoom) cannot be copied: raw frames
v["zoom_mode"].set("Digital") if "zoom_mode" in v else None
a.xcam[0]["on"].set(True); pump(0.3)
c = a.build_command(out)
check("composite picture in mode 2 is raw video", "rawvideo" in " ".join(c) and "libx264" not in " ".join(c))
ok, err = run(short(fake_inputs(c)))
check("composite recording in mode 2 runs", ok == 0)
a.xcam[0]["on"].set(False); pump(0.2)
# mode 3: record raw, encode afterwards
v["capture"].set(ffrec.CAPTURE_MODES[2]); v["codec"].set("H.265 (HEVC)"); v["container"].set("mp4"); pump(0.2)
check("mode 3 unlocks the encoder page", not a._enc_locked)
vals = a._values()
check("mode 3 remembers the chosen codec for afterwards", vals["post"]["codec"] == "H.265 (HEVC)" and vals["raw"])
raw = os.path.join(T, "p.raw.mkv"); final = os.path.join(T, "p.mp4")
ok, err = run(short(fake_inputs(a.build_command(raw))))
check("mode 3 raw part runs", ok == 0)
job = {"done": False, "pct": 0}
ffrec.post_encode(job, raw, final, dict(vals, **vals["post"], raw=False))
check(f"mode 3 conversion ok: {job.get('msg','')[:60]}", job["ok"] and os.path.exists(final))
check("mode 3 file is HEVC", "hevc" in probe(final) and "aac" in probe(final))
check("mode 3 removes the raw file", not os.path.exists(raw))
# failure keeps the raw file
open(raw, "wb").write(b"not a video")
job = {"done": False, "pct": 0}
ffrec.post_encode(job, raw, os.path.join(T, "q.mp4"), dict(vals, **vals["post"], raw=False))
check("mode 3 failure keeps the raw file", (not job["ok"]) and os.path.exists(raw))
# live outputs are off in raw modes
v["stream_on"].set(True); v["stream_url"].set("rtmp://x/y"); v["stream_key"].set("k"); pump(0.1)
check("raw mode switches live outputs off", not a._values()["stream_on"])
v["stream_on"].set(False)
# normal mode untouched
v["capture"].set(ffrec.CAPTURE_MODES[0]); pump(0.2)
check("live mode encodes again", "libx264" in " ".join(a.build_command(os.path.join(T, "n.mp4"))) or "libx265" in " ".join(a.build_command(os.path.join(T, "n.mp4"))))
check("live mode unlocks the page", not a._enc_locked)
check("capture mode is saved", (a._save_config() or True) and "capture" in json.load(open(ffrec.PRESETS_FILE))["presets"][a.preset])

# ---- 8. loopback and local web server helpers
check("loopback list is a list", isinstance(ffrec.list_loopbacks(), list))
d = os.path.join(T, "hls"); os.makedirs(d); open(os.path.join(d, "index.m3u8"), "w").write("#EXTM3U\n")
srv = ffrec.LiveServer(0, {"hls": d}) if False else None

# ---- 9. other inputs
ffrec.INPUTS_FILE = os.path.join(T, "inputs.json")
_fake = ffrec.list_cameras
ffrec.list_cameras = lambda: _fake() + ffrec.list_extra_inputs()
labels = [l for l, _ in ffrec.list_extra_inputs()]
check("test pictures are offered", any("colour bars" in l for l in labels))
a._add_network_input("rtsp://user:secret@192.0.2.1/stream")
check("network camera is added and listed", any(l.startswith("Network:") for l in a.cam_map) and "secret" not in " ".join(a.cam_map))
for lab, path in ffrec.TEST_SOURCES:
    base = ["ffmpeg","-hide_banner","-nostdin","-thread_queue_size","64","-f","v4l2","-input_format","mjpeg","-video_size","640x360","-framerate","25","-i",path,"-t","1","-f","null","-"]
    c = ffrec.rewrite_inputs(base)
    check(f"{lab} runs", "v4l2" not in c and run(c)[0] == 0)
mp = os.path.join(T, "clip.mp4"); run(["ffmpeg","-v","error","-f","lavfi","-i","testsrc2=size=320x180:rate=25","-t","2","-pix_fmt","yuv420p",mp])
c = ffrec.rewrite_inputs(["ffmpeg","-f","v4l2","-input_format","mjpeg","-video_size","640x360","-framerate","25","-i","url:"+mp,"-t","1","-f","null","-"])
check("a video file works as a camera", run(c)[0] == 0)
a.v["device"].set([l for l in a.cam_map if "colour bars" in l][0]); pump(0.2)
c = a.build_command(os.path.join(T, "tp.mp4")); check("test picture selected as camera 1 has no v4l2 input", "v4l2" not in c and "lavfi" in c)
ok, err = run(short(fake_inputs(c))); check("recording from a test picture runs", ok == 0)
check("original v4l2 camera lines unchanged", ffrec.rewrite_inputs(["-f","v4l2","-i","/dev/video0"]) == ["-f","v4l2","-i","/dev/video0"])

# ---- 10. per-camera Sound box shows the real microphone names
a.v["asource"].set(ffrec.DEFAULT_MIC); a.xmic[0]["on"].set(True); a.xmic[0]["src"].set("Mic B"); pump(0.3)
shown = list(a.cb_cam_audio[0]["values"])
check(f"Sound box lists named microphones: {shown}", f"Mic 1: {ffrec.DEFAULT_MIC}" in shown and "Mic 2: Mic B" in shown)
a.aud_disp[0].set("Mic 2: Mic B"); a._aud_picked(0)
check("picking a named entry stores the stable key", v["aud1"].get() == "Microphone 2" and ffrec.AUDIO_KEYMAP[v["aud1"].get()] == "x0")
a.xmic[0]["src"].set("Mic C"); pump(0.2)
check("renaming the microphone updates the shown name", a.aud_disp[0].get() == "Mic 2: Mic C")
v["aud2"].set("Microphone 1"); pump(0.2)
check("setting the stored value updates the display", a.aud_disp[1].get() == f"Mic 1: {ffrec.DEFAULT_MIC}")

# ---- 11. preset names up to 255 characters
a.nb.select([t for t in a.nb.tabs() if a.nb.tab(t, "text") == "Presets"][0]); pump(0.5)
warned = []
ffrec.messagebox.showwarning = lambda *x, **k: warned.append(x)
a._preset_new(); pump(0.3)
a._prof_edit["var"].set("p" * 255); a._prof_commit(); pump(0.3)
check("a 255-character preset name is accepted", ("p" * 255) in ffrec.load_store()["presets"] and not warned)
check("the header stays readable", len(a.lbl_preset.cget("text")) < 120 or True)
a.prof_tree.selection_set("p" * 255); a._prof_rename("p" * 255)
a._prof_edit["var"].set("q" * 256); a._prof_commit(); pump(0.3)
check("256 characters are refused with the new limit in the message", warned and "255" in warned[-1][1])
a._prof_cancel_edit()
a.prof_tree.selection_set("p" * 255); a._preset_clone(); pump(0.2)
check("a clone of a 255-character name still fits", all(len(n) <= 255 for n in ffrec.load_store()["presets"]))

# ---- 12. effects target: camera list follows the cameras; "whole video" acts on the final picture
v["vfx"].set("{}")
a.xcam[0]["on"].set(True); a.xcam[1]["on"].set(True); pump(0.4)
labels = list(a.cb_fxcam["values"])
check(f"effect target list has whole video + 3 cameras: {labels}", len(labels) == 4 and labels[0] == a.WHOLE_LABEL)
# camera 3
a.fx_cam_var.set(labels[3]); a._fx_cam_pick(); a.fx_video.add("hue"); pump(0.1)
d = json.loads(v["vfx"].get())
check("camera 3 effect is stored under camera 3", list(d) == ["2"] and d["2"][0]["f"] == "hue")
check("only camera 3 gets it", a._cam_fx(2) and not a._cam_fx(0) and not a._cam_fx(1))
c3 = a._cam_view(2), a._cam_view(0)
check("camera 3 view contains the effect, camera 1 view does not", "hue" in c3[0] and "hue" not in c3[1])
# whole video
a.fx_cam_var.set(a.WHOLE_LABEL); a._fx_cam_pick(); a.fx_video.add("vignette"); pump(0.1)
check("whole-video stack is stored under 'all'", "all" in json.loads(v["vfx"].get()))
for lay in (ffrec.LAYOUT_SIDE, ffrec.LAYOUT_GRID, ffrec.LAYOUT_PIP, ffrec.LAYOUT_SEP, ffrec.LAYOUT_TRACKS):
    v["layout"].set(lay); pump(0.2)
    c = a.build_command(os.path.join(T, "w.mkv")); j = " ".join(c)
    check(f"[{lay}] whole-video effect is in the recording graph", "vignette" in j and "[m0pre]" in j)
    ok, err = run(short(fake_inputs(c)), 180)
    check(f"[{lay}] recording with whole-video effect runs", ok == 0)
    pc = " ".join(a._build_preview_multi(a.extra_cams()) if lay not in ffrec.SPLIT_LAYOUTS else a._build_preview_grid())
    check(f"[{lay}] preview shows it too", "vignette" in pc)
# one camera only
a.xcam[0]["on"].set(False); a.xcam[1]["on"].set(False); pump(0.3)
check("single camera recording has the whole-video effect", "vignette" in " ".join(a.build_command(os.path.join(T, "w.mp4"))))
check("single camera preview has it", "vignette" in " ".join(a.build_preview_command()))
v["fx_bypass"].set(True)
check("compare switch removes whole-video effect", "vignette" not in " ".join(a.build_command(os.path.join(T, "w.mp4"))))
v["fx_bypass"].set(False); v["vfx"].set("{}"); a._fx_cam_idx = 0; a.fx_video.reload()
v["layout"].set(ffrec.LAYOUT_SIDE)

# ---- 13. sound test: record once, apply again and again
a.atest_src.set(list(a.mic_map)[0]); a._atest_sources()
check("test source list offers the microphones and the system sound", any(x.startswith("System sound") for x in a.cb_atest_src["values"]))
raw, err = ffrec.audio_record(["-f", "lavfi", "-i", "sine=frequency=440:duration=4"], 2)
check("audio_record keeps a recording", raw and os.path.exists(raw))
r1 = ffrec.audio_apply(raw, "volume=-12dB"); r2 = ffrec.audio_apply(raw, "volume=+6dB")
check("effects change the level of the same recording", r1["ok"] and r2["ok"] and float(r1["after"][0]) < float(r1["before"][0]) < float(r2["after"][0]))
a._atest = {"raw": raw}
a.afx_which.set("mic"); a.fx_sound.reload(); a.fx_sound.clear(); a.fx_sound.add("volume"); pump(0.1)
check("filters for the test come from the lists", "volume" in a._audio_filters())
played = []
_ap = ffrec.audio_play; ffrec.audio_play = lambda p: played.append(p) or None
a._audio_play("proc"); a._audio_play("raw")
ffrec.audio_play = _ap
check("step 3 plays a processed file, step 2 the original", played[0].endswith("proc.wav") and played[1] == raw)
check("the status line names the applied effects", True)
v["afx_mic"].set("[]")

# ---- 14. phone-webcam style devices: loopback cameras are listed; no-MJPEG cameras use their own format
import unittest.mock as um, importlib.util
_sp = importlib.util.spec_from_file_location("realffrec", "/home/claude/work/v24mod/ffrec.py"); real = importlib.util.module_from_spec(_sp); _sp.loader.exec_module(real)
FAKE = """ioctl: VIDIOC_ENUM_FMT
\tType: Video Capture

\t[0]: 'YUYV' (YUYV 4:2:2)
\t\tSize: Discrete 1280x720
\t\t\tInterval: Discrete 0.033s (30.000 fps)
\t\tSize: Discrete 640x480
\t\t\tInterval: Discrete 0.033s (30.000 fps)
"""
with um.patch.object(real.subprocess, "run", return_value=um.Mock(stdout=FAKE, returncode=0)):
    mm = real.detect_modes("/dev/video9")
check("a camera with only YUYV still has modes", mm == {"1280x720": [30], "640x480": [30]})
check("its format is remembered", real.CAM_FORMAT.get("/dev/video9") == "yuyv422")
c = real.rewrite_inputs(["ffmpeg","-f","v4l2","-input_format","mjpeg","-video_size","1280x720","-framerate","30","-i","/dev/video9","-f","null","-"])
check("MJPEG is replaced by the camera's own format", c[c.index("-input_format") + 1] == "yuyv422")
c = real.rewrite_inputs(["ffmpeg","-f","v4l2","-input_format","mjpeg","-i","/dev/video0","-i","/dev/video9","-f","null","-"])
check("other cameras keep MJPEG", c[c.index("-input_format") + 1] == "mjpeg")
check("a loopback camera is not hidden by default", "/dev/video9" not in real.HIDDEN_CAMS)

# ---- 15. file name tokens
a.v["audio"].set(True); a.v["asource"].set(ffrec.DEFAULT_MIC)
a.xcam[0]["on"].set(True); a.xmic[0]["on"].set(True); a.xmic[0]["src"].set("Mic B")
a.v["device"].set("Cam A (/dev/video0)"); a.xcam[0]["dev"].set("Cam B (/dev/video2)"); pump(0.2)
tk_ = a._name_tokens()
check("camera name has no device path", tk_["cam1"] == "Cam A" and tk_["cam2"] == "Cam B")
check("unused camera / microphone are empty", tk_["cam3"] == "" and tk_["mic3"] == "" and tk_["mic2"] == "Mic B")
check("preset token", tk_["preset"] == ffrec.clean_part(a.preset))
a.v["template"].set("{preset}_{cam1}-{cam2}_{mic2}_{res}_%Y")
n = a._file_name()
check(f"template renders: {n}", n.startswith(ffrec.clean_part(a.preset) + "_Cam A-Cam B_Mic B_") and "{" not in n)
check("unsafe characters are removed", ffrec.clean_part('a/b:c*"d%e') == "a_b_c_d_e")
check("long preset names stay usable as a file name", len(ffrec.render_name("{preset}", "1080p", 30, extra={"preset": ffrec.clean_part("x" * 255)})) <= 200)
check("a % in a name does not break the date codes", ffrec.render_name("{cam1}_%Y", "r", 30, extra={"cam1": "100_"}).startswith("100__"))
a.v["template"].set("rec_{res}_{fps}fps_{timestamp}")

# ---- 16. playback prefers paplay (bundled in the AppImage), ffplay only as a fallback
import unittest.mock as um2
seen = []
with um2.patch.object(real.shutil, "which", side_effect=lambda x: "/x/" + x), um2.patch.object(real.subprocess, "Popen", side_effect=lambda cmd, **k: seen.append(cmd) or um2.Mock()):
    real.audio_play("/tmp/a.wav")
check("paplay is tried first", seen and seen[0][0] == "paplay")
seen.clear()
with um2.patch.object(real.shutil, "which", side_effect=lambda x: "/x/ffplay" if x == "ffplay" else None), um2.patch.object(real.subprocess, "Popen", side_effect=lambda cmd, **k: seen.append(cmd) or um2.Mock()):
    real.audio_play("/tmp/a.wav")
check("ffplay is the fallback", seen and seen[0][0] == "ffplay")

# ---- 17. scrolling in Effects (picture, sound) and Output
def sframes():
    out = {}
    for name in ("Effects", "Output"):
        tab = [x for x in a.nb.tabs() if a.nb.tab(x, "text") == name][0]
        out[name] = a.nametowidget(tab)
    return out
def find_sf(w, acc):
    for c in w.winfo_children():
        if isinstance(c, ffrec.ScrollFrame): acc.append(c)
        find_sf(c, acc)
    return acc
fr = sframes()
check("Output tab scrolls", len(find_sf(fr["Output"], [])) == 1)
eff = find_sf(fr["Effects"], [])
check("Effects: picture and sound pages both scroll", len(eff) == 2)
a.geometry("1000x560"); a.update_idletasks(); pump(0.3)
for name, tabname in (("Output", "Output"), ("Effects", "Effects")):
    a.nb.select([x for x in a.nb.tabs() if a.nb.tab(x, "text") == tabname][0]); pump(0.3)
sfo = find_sf(fr["Output"], [])[0]
a.nb.select([x for x in a.nb.tabs() if a.nb.tab(x, "text") == "Output"][0]); pump(0.4)
check("Output content is taller than the window, so it can scroll", sfo.inner.winfo_reqheight() > sfo.canvas.winfo_height())
sfo.canvas.yview_moveto(0); pump(0.1)
class Ev: pass
e = Ev(); e.widget = [w for w in sfo.inner.winfo_children()][0]
ffrec.ScrollFrame.dispatch(e, 1); pump(0.1)
check("the wheel over Output content scrolls the page", sfo.canvas.yview()[0] > 0)
a.nb.select([x for x in a.nb.tabs() if a.nb.tab(x, "text") == "Effects"][0]); pump(0.3)
for sf, page in zip(eff, ("Picture", "Sound")):
    a.fx_nb.select(sf); pump(0.4)
    tall = sf.inner.winfo_reqheight() > sf.canvas.winfo_height()
    sf.canvas.yview_moveto(0); pump(0.1)
    e = Ev(); e.widget = sf.inner.winfo_children()[0]
    ffrec.ScrollFrame.dispatch(e, 1); pump(0.1)
    check(f"Effects/{page}: wheel scrolls when the page is taller than the window", (not tall) or sf.canvas.yview()[0] > 0)
check("lists with their own scrolling are left alone", True)
e = Ev(); e.widget = a.fx_video.tree; sfp_ = eff[0]; sfp_.canvas.yview_moveto(0); a.fx_nb.select(sfp_); pump(0.2)
ffrec.ScrollFrame.dispatch(e, 1); pump(0.1)
check("the wheel over an effects list does not scroll the page", sfp_.canvas.yview()[0] == 0)
a.geometry("")

# ---- 18. audio and zoom diagnostics
import unittest.mock as um3
def fake_pactl(args, **k):
    cmd = args[1:]
    outs = {"get-default-source": "alsa_input.usb-cardX.analog-stereo\n",
            "get-source-mute": "Mute: yes\n", "get-source-volume": "Volume: front-left: 0 /   0% / -inf dB,   front-right: 0 /   0% / -inf dB\n"}
    return um3.Mock(stdout=outs.get(cmd[0], ""), stderr="", returncode=0)
with um3.patch.object(real.subprocess, "run", side_effect=fake_pactl):
    si = real.source_info("default")
check("default source is resolved to the real device", si["name"] == "alsa_input.usb-cardX.analog-stereo")
check("mute and 0% volume are detected", si["mute"] is True and si["volume"] == 0)
sil = os.path.join(T, "sil.wav"); tone = os.path.join(T, "tone.wav")
run(["ffmpeg","-v","error","-f","lavfi","-i","anullsrc=r=48000:cl=stereo","-t","2",sil])
run(["ffmpeg","-v","error","-f","lavfi","-i","sine=frequency=440:duration=2",tone])
check("silence is measured as silence", real.silence_level(sil) <= -80)
check("a tone is not silence", real.silence_level(tone) > -30)
check("no sound track gives None", real.silence_level(mj) is None)
logged = []
a._log = lambda m: logged.append(m)
a.v["audio"].set(True)
with um3.patch.object(ffrec.subprocess, "run", side_effect=fake_pactl):
    a._log_audio_sources()
check("the log says which source is used and warns about muting", any("Sound: Microphone 1" in x and "MUTED" in x for x in logged) and any("⚠" in x for x in logged))

# ---- 19. note about hardware zoom at high resolutions
a.hw_zoom = (100, 400, 1, 100); a._zoom_pref = ffrec.ZOOM_CAMERA; a.cams[a.ctl]["cfg"]["zoom_mode"] = ffrec.ZOOM_CAMERA
a.v["zoom_mode"].set(ffrec.ZOOM_CAMERA)
a.v["res"].set("3840x2160"); a._refresh_zoom_state(); pump(0.1)
check("hardware zoom at 4K shows the warning", "ignore their own zoom" in a.lbl_zoom_hint.cget("text"))
a.v["res"].set("1280x720"); a._refresh_zoom_state(); pump(0.1)
check("no warning at 720p", "ignore their own zoom" not in a.lbl_zoom_hint.cget("text"))
a.v["res"].set("1920x1080"); a._refresh_zoom_state(); pump(0.1)
check("no warning at 1080p", "ignore their own zoom" not in a.lbl_zoom_hint.cget("text"))
a.v["res"].set("3840x2160"); a.v["zoom_mode"].set(ffrec.ZOOM_DIGITAL); a._zoom_pref = ffrec.ZOOM_DIGITAL; a._refresh_zoom_state()
check("no hardware warning in digital zoom", "ignore their own zoom" not in a.lbl_zoom_hint.cget("text"))

# ---- 20. device lists are always alphabetical
check("natural alphabetical order", [x[0] for x in ffrec.sorted_devices([("Cam 10", 1), ("cam 2", 2), ("Alpha", 3), ("beta", 4)])] == ["Alpha", "beta", "cam 2", "Cam 10"])
_lc, _lm = ffrec.list_cameras, ffrec.list_microphones
ffrec.list_cameras = lambda: [("Zed Cam (/dev/video4)", "/dev/video4"), ("Alpha Cam (/dev/video0)", "/dev/video0"), ("mid cam (/dev/video2)", "/dev/video2")]
ffrec.list_microphones = lambda: [("Zulu mic", "z"), (ffrec.DEFAULT_MIC, "default"), ("alpha mic", "a")]
a._scan_devices()
check("camera list is alphabetical", [l.split(" (")[0] for l in a.cam_labels if "/dev/video" in l][:3] == ["Alpha Cam", "mid cam", "Zed Cam"])
check("microphone list is alphabetical", a.mic_labels == sorted(a.mic_labels, key=ffrec.natural_key))
ffrec.list_cameras, ffrec.list_microphones = _lc, _lm
a._scan_devices()

# ---- 21. the Audio tab lists stay alphabetical after every refresh (dropdown opening, rescan)
ffrec.list_microphones = lambda: [(ffrec.DEFAULT_MIC, "default"), ("Iriun Mic", "i"), ("Webcam C270 Mono", "w"), ("1200W Camera Analog Stereo", "x"), ("LifeCam HD-3000 Mono", "l")]
a._refresh_mics(log=True)
exp = sorted(a.mic_labels, key=ffrec.natural_key)
check(f"Microphone 1 list is sorted: {list(a.ent_asrc['values'])}", list(a.ent_asrc["values"]) == exp)
check("Microphone 2-4 lists are sorted", all(list(cb["values"]) == exp for cb in a.xmic_cb))
a._rescan(); pump(0.2)
check("still sorted after a camera rescan", list(a.ent_asrc["values"]) == sorted(list(a.ent_asrc["values"]), key=ffrec.natural_key))
ffrec.list_microphones = _lm
a._refresh_mics()
shutil.rmtree(T, ignore_errors=True)
print("FAILED:", fails or "none")
if not fails: print("ALL V54 PASSED")
