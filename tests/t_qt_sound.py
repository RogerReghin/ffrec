"""Recordings of only sound, recordings without Camera 1, the volume and the sync of every microphone, and preview windows
that stay open during a recording. The devices are synthetic ffmpeg sources (lavfi), everything else is the real thing."""
import array
import cmath
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "qt"))
try:
    from PySide6.QtWidgets import QApplication
except ImportError:
    print("SKIP: PySide6 is not installed")
    sys.exit(0)
import shutil
if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
    print("SKIP: ffmpeg and ffprobe are needed")
    sys.exit(0)
import ffrec_qt as q

fails = []


def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  [{extra}]" if (extra and not cond) else ""))
    if not cond:
        fails.append(name)


app = QApplication.instance() or QApplication([])
core = q.load_core()
tmp = Path(tempfile.mkdtemp(prefix="ffrec_qt_sound_"))
VIDEOS = tmp / "videos"
PRES = tmp / "presets.json"
q.use_presets_file(core, PRES)
core.list_cameras = lambda: [("CamA", "/dev/video0"), ("CamB", "/dev/video2"), ("CamC", "/dev/video4")]
core.list_screens = lambda *a, **k: []
core.detect_modes = lambda d: {"640x480": [30, 15], "320x240": [30]}
core.list_microphones = lambda: [(core.DEFAULT_MIC, "default"), ("Mic B", "srcB"), ("Mic C", "srcC")]
core.default_monitor = lambda: "mon"
core.detect_caps = lambda dev, screen=False: {"hw_zoom": None, "hw_pan": {"pan_x": None, "pan_y": None},
                                              "hw_flip": {"flip_h": False, "flip_v": False},
                                              "hw_af": None, "hw_focus": None}
core.source_info = lambda src: {"name": src, "mute": False, "volume": 100}


def fake_inputs(cmd):
    """Swap every camera and microphone for a synthetic source, with the options in front of it. A command on one clock
    stays on it: the stand-ins begin at 0, so the time of day is added, which real devices give by themselves."""
    def clock():
        at = opts[opts.index("-itsoffset") + 1] if "-itsoffset" in opts else ""
        return ["-itsoffset", f"{core.CLOCK}{float(at[len(core.CLOCK):]) + time.time():+.3f}"] if at.startswith(core.CLOCK) else []
    out, opts = [], []
    skip = {"-thread_queue_size", "-itsoffset", "-input_format", "-video_size", "-framerate", "-ts", "-f"}
    i = cmd.index("-nostdin") + 1 if "-nostdin" in cmd else 1
    head, k = list(cmd[:i]), 0
    while i < len(cmd):
        if cmd[i] in skip:
            opts += cmd[i:i + 2]
            i += 2
        elif cmd[i] == "-i" and "v4l2" in opts:
            size, rate = opts[opts.index("-video_size") + 1], opts[opts.index("-framerate") + 1]
            out += [*clock(), "-re", "-f", "lavfi", "-i", f"testsrc=size={size}:rate={rate}"]
            opts, i = [], i + 2
        elif cmd[i] == "-i" and "pulse" in opts:
            out += [*clock(), "-re", "-f", "lavfi", "-i", f"sine=frequency={300 + 100 * k}:sample_rate=48000"]
            opts, i, k = [], i + 2, k + 1
        else:
            out += opts + [cmd[i]]
            opts, i = [], i + 1
    return head + out + opts


def streams(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name,width:format=duration",
                        "-of", "json", str(path)], capture_output=True, text=True)
    d = json.loads(r.stdout or "{}")
    return ([(s["codec_type"], s["codec_name"]) for s in d.get("streams", [])],
            float(d.get("format", {}).get("duration", 0) or 0))


def pump(seconds, until=None):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        if until is not None and until():
            return True
        time.sleep(0.02)
    return until() if until else None


SYNC = "tracks" in sys.argv[1:]      # (on by default in ffrec; here it is on for the sound tracks and where a test says so)


def make(**preset):
    base = {"folder": str(VIDEOS), "hw": False, "stop_delay": 0, "res": "640x480", "fps": "30", "device": "/dev/video0",
            "template": "rec_{res}", "auto_sync": SYNC, "audio": False}
    base.update(preset)
    PRES.write_text(json.dumps({"current": "P", "presets": {"P": base}}))
    w = q.Window(core, q.DEFAULT_UI_DIR, "P", watch=False)
    w.engine.messagebox.silent = True
    orig = w.engine._spawn
    w.spawned = []

    def spawn(cmd, **kw):
        w.spawned.append(list(cmd))
        return orig(fake_inputs(cmd), **kw)
    w.engine._spawn = spawn
    w.show()
    pump(0.1)
    return w


def mics(*rows):
    """xmics: one (on, volume) for each of the microphones 2, 3 and 4."""
    rows = list(rows) + [(False, 100)] * (3 - len(rows))
    return json.dumps([{"on": on, "src": s, "gain": g, "delay": 0} for (on, g), s in zip(rows, ("srcB", "srcC", "default"))])


def cams(*rows):
    rows = list(rows) + [False] * (3 - len(rows))
    return json.dumps([dict(on=on, dev=d, res="320x240", fps="30") for on, d in zip(rows, ("CamB", "CamC", "CamC"))])


def record(w, seconds=1.5):
    e = w.engine
    w.controls.get("btn_start").click()
    if not pump(4, lambda: e.proc is not None):
        return False
    pump(seconds)
    w.controls.get("btn_stop").click()
    return pump(25, lambda: e.proc is None)


def inputs(cmd):
    """What each ffmpeg input is: its format."""
    out, fmt = [], "file"
    for a, b in zip(cmd, cmd[1:]):
        if a == "-f":
            fmt = b
        elif a == "-i":
            out.append(fmt)
            fmt = "file"
    return out


warned = lambda w: [x for k, t, x in w.engine.messagebox.calls if t == "Nothing to record"]

MICS, MICS_SYS = core.AUD_MICS, core.AUD_MICS_SYS


def heard(cmd):
    """The pulse sources in each sound output of a command: {output label: set of sources}."""
    cmd = list(map(str, cmd))
    srcs, fmt = [], ""
    for a, b in zip(cmd, cmd[1:]):
        fmt = b if a == "-f" else fmt
        if a == "-i":
            srcs.append(b if fmt == "pulse" else None)
            fmt = ""
    known = {f"{i}:a": {s} for i, s in enumerate(srcs) if s}
    for chain in cmd[cmd.index("-filter_complex") + 1].split(";"):
        m = re.match(r"((?:\[[^\]]+\])+)(.*?)((?:\[[^\]]+\])+)$", chain)
        ins, outs = (re.findall(r"\[([^\]]+)\]", g) for g in (m.group(1), m.group(3)))
        got = set().union(*(known.get(i, set()) for i in ins))
        known.update({o: got for o in outs})
    return [known.get(b.strip("[]")) for a, b in zip(cmd, cmd[1:]) if a == "-map" and known.get(b.strip("[]"))]


def tones(path):
    """[(name, the tones in it)] of every sound track of a file."""
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index:stream_tags", "-of", "json", str(path)],
                       capture_output=True, text=True)
    out = []
    for n, st in enumerate(json.loads(r.stdout or "{}").get("streams", [])):
        tags = {k.lower(): x for k, x in st.get("tags", {}).items()}
        a = array.array("h", subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-map", f"0:a:{n}", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
                                            capture_output=True).stdout)[1600:5600]
        power = {f: abs(sum(x * cmath.exp(-2j * cmath.pi * f * i / 8000) for i, x in enumerate(a))) / max(1, len(a)) for f in (300, 400, 500)}
        out.append((tags.get("title") or tags.get("handler_name"), {f for f, x in power.items() if x > 200}))
    return out


def finish():
    print("\n" + ("ALL QT SOUND PASSED" if not fails else f"{len(fails)} FAILED: {fails}"))
    sys.exit(1 if fails else 0)


def own_tracks():
    # every sound also in its own track (the stand-ins are tones: microphone 1 has 300 Hz, the system sound 400, microphone 2 500)
    both = dict(audio=True, asource="Mic C", xmics=mics((True, 100)), sound_tracks=True, xcams=cams(True))
    MIX, MIC1, SYS, MIC2 = ("Mix", {300, 400, 500}), ("Microphone 1: Mic C", {300}), ("System sound", {400}), ("Microphone 2: Mic B", {500})
    for name, ext, more, want in (
            ("joined", "mp4", {"layout": core.LAYOUT_SIDE, "aud1": MICS_SYS}, [MIX, MIC1, SYS, MIC2]),
            ("ducking", "mkv", {"layout": core.LAYOUT_PIP, "aud1": MICS_SYS, "duck_on": True, "container": "mkv"}, [MIX, MIC1, SYS, MIC2]),
            ("webm", "webm", {"layout": core.LAYOUT_SIDE, "aud1": MICS_SYS, "container": "webm", "codec": "VP9", "acodec": "Opus", "res": "320x240"}, [MIX, MIC1, SYS, MIC2]),
            ("later", "mp4", {"layout": core.LAYOUT_SIDE, "aud1": MICS_SYS, "capture": core.CAPTURE_MODES[2]}, [MIX, MIC1, SYS, MIC2]),
            ("chosen", "mp4", {"layout": core.LAYOUT_SIDE, "aud1": "System sound", "aud2": "Microphone 1"}, [("Mix", {300, 400}), MIC1, SYS]),
            ("single", "mp4", {"xcams": cams(), "xmics": mics(), "aud1": MICS_SYS}, [("Mix", {300, 400}), MIC1, SYS]),
            ("one", "mp4", {"layout": core.LAYOUT_SIDE, "aud1": "Microphone 1"}, [(None, {300})]),
            ("tracks", "mkv", {"save_sources": core.SAVE_TRACKS, "aud1": MICS, "aud2": "Microphone 1", "container": "mkv"},
             [("Mix", {300, 400}), ("Camera 1 sound (mix of all sources)", {300, 400}), ("Camera 2 sound (microphone 1)", {300}), ("Microphone 2: Mic B", {400})]),
            ("files", "mp4", {"save_sources": core.SAVE_FILES, "aud1": MICS, "aud2": "Microphone 2"}, [("Mix", {300, 400}), MIC1, ("Microphone 2: Mic B", {400})])):
        w = make(**{**both, "template": "own_" + name, **more})
        out = VIDEOS / ("own_files" if name == "files" else "") / f"own_{name}.{ext}"
        ok = record(w, 1.5) and pump(15, lambda: out.exists() and w.engine.postjob is None)
        length = streams(out)[1]
        check(f"4u2 {name}: on one clock, and as long as it was recorded", 0.7 < length < 4 and (not w.engine.extra_cams() or
              any("all sources are on one clock" in x for x in w.log_lines)) and not any("Internal error" in x for x in w.log_lines), f"{length} {w.log_lines[-4:]}")
        got = tones(out)
        if name == "one":
            got = [(None, x) for _n, x in got]           # ffmpeg gives an mp4 track a name of its own
        check(f"4u {name}: the mix, and every sound in its own track", ok and got == want, f"{got} {w.log_lines[-4:]}")
        w.close()
    w = make(**both, save_sources=core.SAVE_FILES, aud1=MICS, aud2="System sound")
    cmd = list(map(str, w.engine.build_command(str(tmp / "o.mp4"))))
    check("4v a mix of the microphones brings no system sound", heard(cmd) == [{"srcC", "srcB", "mon"}, {"srcC"}, {"mon"}, {"srcB"}, {"srcC", "srcB"}, {"srcC"}, {"srcB"}, {"mon"}] and "title=Mix of the microphones" in cmd, str(heard(cmd)))
    w.close()
    check("4v separate files: the other camera has only its own sound", [x for _n, x in tones(VIDEOS / "own_files" / "own_files_cam2.mp4")] == [{400}], str(tones(VIDEOS / "own_files" / "own_files_cam2.mp4")))
    w = make(**both, layout=core.LAYOUT_SIDE, aud1=MICS_SYS, duck_on=True, stream_on=True, stream_url="rtmp://a.example/live", stream_key="K",
             afx_mic=json.dumps([{"f": "highpass", "on": True, "p": {}}]), afx_master=json.dumps([{"f": "lowpass", "on": True, "p": {}}]))
    check("4w the effects are there", w.engine._mic_fx().startswith("highpass") and w.engine._master_fx().startswith("lowpass"))
    for one in (False, True):
        w.cfg["one_encode"] = one
        cmd = list(map(str, w.engine.build_command(str(tmp / "o.mp4"))))
        chains = cmd[cmd.index("-filter_complex") + 1].split(";")
        own = [c for c in chains if "[own" in c]
        after = cmd[cmd.index(str(tmp / "o.mp4")):] if not one else []       # the options of the stream come after the file
        check(f"4w {'one encode' if one else 'an encode of its own'}: the stream has only the mix", ("select=" in str(cmd) and "a:0" in str(cmd)) if one else
              not any("own" in m for a, m in zip(after, after[1:]) if a == "-map") and "flv" in after, str(cmd))
        check("4x own tracks have the microphone effects, but no ducking and master effects", len(own) == 3 and sum("highpass" in c for c in own) == 2
              and not any("lowpass" in c or "sidechain" in c for c in own), str(own))
    check("4y the camera test has one sound", "[own" not in " ".join(map(str, w.engine.build_command(None, preview=True, test=True))))
    w.close()
    w = make(cam1_on=False, **{k: x for k, x in both.items() if k != "xcams"}, audio_sys=True, template="own_sound")
    check("4z only sound, AAC: all in one file", record(w, 1.5) and tones(VIDEOS / "own_sound.m4a") == [MIX, MIC1, SYS, MIC2], str(tones(VIDEOS / "own_sound.m4a")))
    w.close()
    for codec, ext in (("FLAC", "flac"), ("MP3", "mp3"), ("Opus", "opus")):
        w = make(cam1_on=False, **{k: x for k, x in both.items() if k != "xcams"}, audio_sys=True, acodec=codec, template="own_sound")
        ok = record(w, 1.5)
        got = {f.stem.removeprefix("own_sound"): [x for _n, x in tones(f)] for f in VIDEOS.glob(f"own_sound*.{ext}")}
        check(f"4z only sound, {codec}: a file for each", ok and got == {"": [{300, 400, 500}], "_mic1": [{300}], "_system": [{400}], "_mic2": [{500}]}
              and sum("Also saved" in x for x in w.log_lines) == 3, f"{got} {w.log_lines[-4:]}")
        w.close()


if sys.argv[1:] == ["tracks"]:                   # a part of its own, so that it can run at the same time as the rest
    own_tracks()
    finish()

# ------------------------------------------------------------------ 1. only sound, one file type for each codec
for codec, ext, name in (("AAC", "m4a", "aac"), ("Opus", "opus", "opus"), ("FLAC", "flac", "flac"), ("MP3", "mp3", "mp3")):
    w = make(cam1_on=False, audio=codec != "MP3", xmics=mics((codec in ("MP3", "FLAC"), 50)), acodec=codec,
             template=f"snd_{codec}", stream_on=codec == "AAC", two_pass=True, rec_preview=True, auto_sync=True)
    done = record(w)
    f = VIDEOS / f"snd_{codec}.{ext}"
    got = streams(f) if f.exists() else ([], 0)
    check(f"1a {codec}: a .{ext} file with one sound track and no picture", done and got[0] == [("audio", name)], f"{got} {w.log_lines[-4:]}")
    check(f"1b {codec}: as long as the recording", 0.8 < got[1] < 5, str(got[1]))
    if codec == "AAC":
        check("1c the live outputs are left out, and the log says so", any("live outputs need a picture" in x for x in w.log_lines))
        check("1d it says that the file was saved", str(f) in str(w.engine.last_saved) and "Saved:" in w.controls.get("lbl_saved").text())
        check("1e Start is available again", w.controls.get("btn_start").isEnabled())
        check("1f nothing is said about sync or a second pass", not any("Sync check" in x or "two-pass" in x.lower() for x in w.log_lines))
        check("1g no camera is opened", not any("v4l2" in c for c in w.spawned), str(w.spawned))
    w.close()

w = make(cam1_on=False, audio=True, template="rec_{res}_{fps}fps_{timestamp}")
check("1h the name has no resolution or frame rate", w.engine._file_name().startswith("rec_audio_"), w.engine._file_name())
shown = w.output.get("lbl_preview").text() if hasattr(w, "output") else w.pages["output"].get("lbl_preview").text()
check("1i the Output tab shows the same name and file type", "rec_audio_" in shown and shown.endswith(".m4a"), shown)
w.close()

# ------------------------------------------------------------------ 2. the system sound alone, and nothing at all
w = make(cam1_on=False, audio_sys=True, template="system")
check("2a the system sound can be ticked without a camera", w.pages["audio"].get("cfg_audio_sys").isEnabled())
check("2b and it is recorded alone", record(w) and streams(VIDEOS / "system.m4a")[0] == [("audio", "aac")], str(w.log_lines[-4:]))
w.pages["audio"].get("cfg_audio_sys").setChecked(False)
w.engine.messagebox.calls.clear()
w.controls.get("btn_start").click()
pump(0.5)
check("2c no picture and no sound: a message and no recording", len(warned(w)) == 1 and w.engine.proc is None, str(w.engine.messagebox.calls))
check("2d the message names the three choices", warned(w) and all(t in warned(w)[0] for t in ("one video and one audio", "one video input", "one audio input")))
w.video.get("chk_cam1_use").setChecked(True)
check("2e with Camera 1 again a recording works", record(w) and (VIDEOS / "system.mp4").exists(), str(w.log_lines[-4:]))
check("2f and the system sound box is for recordings without a picture", not w.pages["audio"].get("cfg_audio_sys").isEnabled())
w.close()

# ------------------------------------------------------------------ 3. Camera 1 on and off
w = make(xcams=cams(True))
v, e = w.video, w.engine
check("3a an old preset has Camera 1 on", v.get("chk_cam1_use").isChecked() and v.get("chk_cam1_use").isEnabled())
v.get("chk_cam1_use").setChecked(False)
check("3b it can be switched off, and its row is off", w.cfg["cam1_on"] is False and not v.get("cfg_device").isEnabled()
      and not v.get("cfg_res").isEnabled())
check("3c Camera 2 gives the picture", e.main_cam() == 1 and e.cam_path() == "/dev/video2" and e.main_mode() == ("320x240", "30"),
      f"{e.main_cam()} {e.cam_path()}")
cb = w.preview.get("cb_ctl")
check("3d only Camera 2 is in the list of controls", cb.count() == 1 and cb.itemData(0) == 1)
check("3e it is recorded with its own resolution", record(w) and (VIDEOS / "rec_320x240.mp4").exists(), str(w.log_lines[-4:]))
e._start_preview()
check("3f and shown in the preview", pump(6, lambda: e.preview_proc is not None) and "/dev/video2" in w.spawned[-1]
      and "/dev/video0" not in w.spawned[-1], str(w.spawned[-1]))
v.get("chk_cam1_use").setChecked(True)
check("3g switched on again, the preview shows both", pump(6, lambda: "/dev/video0" in w.spawned[-1] and "/dev/video2" in w.spawned[-1]),
      str(w.spawned[-1]))
v.get("chk_cam1_use").setChecked(False)
v.get("cfg_cam2_on").setChecked(False)
pump(1.5)
check("3h no camera: the preview stops", e.preview_proc is None)
e._start_preview()
pump(0.3)
check("3i and cannot be started", e.preview_proc is None)
n = len(w.spawned)
e._test_camera() if hasattr(e, "_test_camera") else w.preview.get("btn_test").click()
pump(0.3)
check("3j nor the camera test", len(w.spawned) == n and e.test_proc is None)
w.close()
check("3k the choice is saved", json.loads(PRES.read_text())["presets"]["P"]["cam1_on"] is False)

w = make(cam1_on=False, xcams=cams(True, True), save_sources=core.SAVE_FILES, template="two", audio=True)
check("3l two additional cameras in separate files", record(w), str(w.log_lines[-4:]))
check("3m each has the number of its camera", sorted(p.name for p in VIDEOS.glob("two/*")) == ["two.mp4", "two_cam2.mp4", "two_cam3.mp4"],
      str(sorted(p.name for p in VIDEOS.glob("two/*"))))
w.close()

w = make(xcams=cams(True), audio=True, aud1="System sound")
v = w.video
v.get("chk_cam1_use").setChecked(False)
check("3n Camera 2 takes over the sound of Camera 1", w.cfg["aud2"] == "System sound" and w.cfg["monitor"] is True
      and v.get("cfg_aud2").currentText() == "System sound", str(w.cfg["aud2"]))
v.get("cfg_aud2").setCurrentText("None")
check("3o which can still be set to None", w.cfg["aud2"] == "None" and v.get("cfg_aud2").currentText() == "None", str(w.cfg["aud2"]))
w.close()

# ------------------------------------------------------------------ 4. the volume of every microphone
w = make(audio=True, mic_gain=60, xmics=mics((True, 40), (True, 200)), auto_sync=True)
e = w.engine
for what, cmd in (("a recording", e.build_command(str(tmp / "o.mp4"))), ("the camera test", e.build_command(None, preview=True, test=True))):
    g = re.findall(r"\[(\d):a\]volume=([\d.]+)", " ".join(map(str, cmd)))
    check(f"4a {what} uses the volume of microphones 1, 2 and 3", g == [("1", "0.60"), ("2", "0.40"), ("3", "2.00")], str(g))
w.pages["audio"].get("cfg_audio").setChecked(False)
cmd = " ".join(map(str, e.build_command(None, preview=True, test=True)))
check("4b the camera test hears microphone 2 when microphone 1 is off", "srcB" in cmd and "volume=0.40" in cmd, cmd)
w.pages["audio"].get("cfg_audio").setChecked(True)
fx = w.effects
src = fx.get("cb_atest_src")
for label, vol in ((core.DEFAULT_MIC, "0.60"), ("Mic B", "0.40"), ("Mic C", "2.00")):
    src.setCurrentText(label)
    got = " ".join(fx.test_input()[0])
    check(f"4c the sound test uses the volume of {label}", f"volume={vol}" in got, got)
w.close()


def level(gain1, gain2):
    """Loudness of a real recording with one microphone: 1 or 2."""
    w = make(cam1_on=False, audio=gain1 is not None, mic_gain=gain1 or 100, xmics=mics((gain2 is not None, gain2 or 100)),
             acodec="FLAC", template="level")
    record(w, 1)
    path = w.engine.last_saved
    w.close()
    r = subprocess.run(["ffmpeg", "-nostdin", "-i", str(path), "-af", "volumedetect", "-f", "null", "-"], capture_output=True, text=True)
    return float(re.search(r"mean_volume: ([-\d.]+)", r.stderr).group(1))


lv = {(m, g): level(g if m == 1 else None, g if m == 2 else None) for m in (1, 2) for g in (20, 100)}
check("4d in the file, 20 % is 14 dB below 100 %, for microphones 1 and 2",
      all(12.5 < lv[m, 100] - lv[m, 20] < 15.5 for m in (1, 2)), str(lv))

# the two mixes that follow the microphones ticked on the Audio tab



w = make(audio=True, asource="srcB", aud1=MICS)
v, ap, e = w.video, w.pages["audio"], w.engine
cb = v.get("cfg_aud1")
check("4e both are in the Sound list", {MICS, MICS_SYS} <= {cb.itemText(i) for i in range(cb.count())})
ap.get("cfg_asource").setCurrentText("Mic C")
check("4f another microphone 1: the choice stays and the new one is recorded", w.cfg["aud1"] == MICS and "srcC" in e.build_command("o.mp4"))
ap.get("cfg_audio").setChecked(False)
ap.get("cfg_mic2_on").setChecked(True)
cmd = e.build_command("o.mp4")
check("4g microphone 2 in the place of microphone 1: the same", w.cfg["aud1"] == MICS and cb.currentText() == MICS and "srcB" not in cmd
      and cmd.count("pulse") == 1, str(cmd))
check("4h the system sound is not recorded", w.cfg["monitor"] is False and "mon" not in cmd)
cb.setCurrentText(MICS_SYS)
cmd = e.build_command("o.mp4")
check("4i with system sounds it is", w.cfg["monitor"] is True and "mon" in cmd and cmd.count("pulse") == 2, str(cmd))
ap.get("cfg_mic2_on").setChecked(False)
check("4j no microphone left: the choice stays, only the system sound", w.cfg["aud1"] == MICS_SYS and "mon" in e.build_command("o.mp4")
      and e.build_command("o.mp4").count("pulse") == 1)
cb.setCurrentText(MICS)
check("4k and without system sounds nothing", "pulse" not in e.build_command("o.mp4"))
w.close()
check("4l the choice is saved", json.loads(PRES.read_text())["presets"]["P"]["aud1"] == MICS)

for lay in (core.SAVE_FILES, core.SAVE_TRACKS):
    for duck in (False, True):
        w = make(audio=True, asource="srcB", xmics=mics((False, 100), (True, 70)), xcams=cams(True, True), save_sources=lay, duck_on=duck,
                 aud1=MICS, aud2=MICS_SYS, aud3="Microphone 1", container="mkv", template=f"mixes{int(duck)}{core.SAVE_SOURCES.index(lay)}")
        got = heard(w.engine.build_command(str(tmp / "o.mkv")))
        check(f"4m {lay}{', ducking' if duck else ''}: each camera gets its own mix", got == [{"srcB", "srcC", "mon"}, {"srcB", "srcC"}, {"srcB", "srcC", "mon"}, {"srcB"}], str(got))
        ok = record(w, 1)
        files = sorted(p for p in VIDEOS.rglob(w.cfg["template"] + "*") if p.is_file())
        sounds = sum([t for t, _c in streams(p)[0]].count("audio") for p in files)
        check(f"4n {lay}{', ducking' if duck else ''}: ffmpeg records them", ok and sounds == 4, f"{files} {sounds} {w.log_lines[-4:]}")
        w.close()
w = make(audio=False, xmics=mics((True, 100), (True, 100)), xcams=cams(True), save_sources=core.SAVE_FILES, aud1=MICS, aud2="System sound", auto_sync=True)
cmd = w.engine.build_command(str(tmp / "o.mp4"))
check("4o all files are on one clock", "-copyts" in cmd and len(w.engine._timed) == 5, str(w.engine._timed))
w.close()

# a selected microphone is recorded only when a camera in use has it in its Sound box
def recorded(w):
    cmd = list(map(str, w.engine.build_command(str(tmp / "o.mp4"))))
    return [b for a, b in zip(cmd, cmd[1:]) if a == "-i" and b in ("srcB", "srcC", "mon")]


two = dict(audio=True, asource="srcC", xmics=mics((True, 100)), xcams=cams(True), template="linked")
for lay in (core.LAYOUT_BG, core.LAYOUT_PIP, core.LAYOUT_SIDE):
    for one, second, want in (("System sound", "Microphone 1", ["srcC", "mon"]), ("None", "Microphone 2", ["srcB"]), ("None", "None", []),
                              ("Microphone 1", "Microphone 2", ["srcC", "srcB"]), ("None", MICS, ["srcC", "srcB"]),
                              ("None", MICS_SYS, ["srcC", "mon", "srcB"]), ("None", "Mix of all sources", ["srcC", "srcB"])):
        w = make(layout=lay, aud1=one, aud2=second, **two)
        got = recorded(w)
        check(f"4p {lay}, Sound '{one}' and '{second}': only these are recorded", got == want, f"{got} {want}")
        w.close()
w = make(audio=True, asource="srcC", xmics=mics((True, 100)), aud1="Microphone 2")
check("4q one camera: the same", recorded(w) == ["srcB"], str(recorded(w)))
w.video.get("cfg_aud1").setCurrentIndex(0)
check("4r None: no sound", recorded(w) == [] and "-an" in w.engine.build_command("o.mp4") and not w.engine.any_sound())
w.engine._log_audio_sources()
check("4s the log says it", "not recorded" in w.log_lines[-2] and "Microphone 1, Microphone 2" in w.log_lines[-2] and "no sound" in w.log_lines[-1], str(w.log_lines[-2:]))
w.close()
w = make(layout=core.LAYOUT_SIDE, aud1="None", aud2="Microphone 1", **two)
ok, kinds = record(w, 1), [t for t, _c in streams(VIDEOS / "linked.mp4")[0]]
check("4t it is recorded, and the log names the microphone that is not", ok and sorted(kinds) == ["audio", "video"]
      and any("not recorded" in x and x.endswith("Microphone 2.") for x in w.log_lines), f"{kinds} {w.log_lines[-6:]}")
w.close()

# ------------------------------------------------------------------ 5. the sync, with any microphone and any number of cameras
w = make(xmics=mics((True, 100)))
ap = w.pages["audio"]
check("5a microphone 2 alone: sync, delay and bitrate can be set", all(ap.get(n).isEnabled() for n in ("cfg_auto_sync", "cfg_audio_delay", "cfg_abitrate")))
ap.get("cfg_mic2_on").setChecked(False)
check("5b no microphone: they cannot", not any(ap.get(n).isEnabled() for n in ("cfg_auto_sync", "cfg_audio_delay", "cfg_abitrate")))
ap.get("cfg_mic4_on").setChecked(True)
check("5c microphone 4 alone: they can", all(ap.get(n).isEnabled() for n in ("cfg_auto_sync", "cfg_audio_delay", "cfg_abitrate")))
w.video.get("chk_cam1_use").setChecked(False)
check("5d without a picture there is nothing to synchronize", not ap.get("cfg_auto_sync").isEnabled() and ap.get("cfg_abitrate").isEnabled())
w.close()
picture = tmp / "bg.png"
subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-f", "lavfi", "-i", "color=size=1280x720", "-frames:v", "1", str(picture)], check=True)
for lay in core.LAYOUTS:
    for one in (True, False):
        w = make(xmics=mics((True, 100)), xcams=cams(True, True), layout=lay, auto_sync=True, cam1_on=one, bg_image=str(picture),
                 aud2=core.DEFAULTS["aud1"])
        cmd = list(map(str, w.engine.build_command(str(tmp / "o.mkv"))))
        kinds, plan = inputs(cmd), w.engine._sync_plan
        check(f"5e {lay}, Camera 1 {'on' if one else 'off'}: a picture is compared with a sound",
              bool(plan) and all(kinds[a] == "v4l2" and kinds[b] == "pulse" for _p, a, b in plan), f"{plan} {kinds}")
        w.close()

w = make(xmics=mics((True, 100)), auto_sync=True, template="sync2")
e = w.engine
real_starts = e._maybe_fix_sync


def late(ms=300):
    e._starts = {i: (0.0 if k == "v4l2" else ms / 1000) for i, k in enumerate(inputs(w.spawned[-1]))}
    real_starts()


e._maybe_fix_sync = late
record(w, 2)
check("5f microphone 2 alone: the sync is corrected", pump(10, lambda: e.fixing is None and any("Sync fixed" in x for x in w.log_lines)), str(w.log_lines[-5:]))
got = streams(VIDEOS / "sync2.mp4")
check("5g and the file still has picture and sound", sorted(t for t, _c in got[0]) == ["audio", "video"], str(got))
w.close()

w = make(audio=True, xmics=mics((True, 100)), xcams=cams(True), save_sources=core.SAVE_TRACKS, auto_sync=True, template="sync3", container="mkv",
         aud1=core.DEFAULT_MIC, aud2="Mic B")
w.engine._clock_t0 = time.time()                 # the stand-in for the devices starts ffmpeg without the clock
record(w, 2)
check("5h separate tracks: one clock, nothing to correct afterwards", pump(10, lambda: any("one clock" in x for x in w.log_lines))
      and not any("Sync fixed" in x or "Internal error" in x for x in w.log_lines), str(w.log_lines[-4:]))
want, got = [a for a in w.spawned[-1] if str(a).startswith("title=")], streams(VIDEOS / "sync3.mkv")
check("5h and every track is in the file", [t for t, _c in got[0]].count("video") == 3 and len(got[0]) == len(want), f"{got} {want}")
w.close()

# with a screen or several cameras every source is put on one clock while it is recorded
for name, more, kinds in (("one picture", {}, ["mic", "sys"]),
                          ("a background picture", {"layout": core.LAYOUT_BG, "bg_image": str(picture), "xcams": cams(True), "vdelay2": 40}, ["cam", "mic", "sys"])):
    w = make(audio=True, aud1=MICS_SYS, auto_sync=True, mic_delay=300, mon_delay=150, **more)
    e = w.engine
    e._kind_of = lambda i: "camera" if i else "wayland"
    e.src_kind = lambda: "wayland"
    e.last_screen, e._keepalive = (1280, 720), True
    cmd = list(map(str, e.build_command(str(tmp / "o.mkv"))))
    held = [a for a in cmd if a.startswith(core.CLOCK)]
    check(f"5i {name}: every source but the screen is on the clock, with its own Delay", held == [f"{core.CLOCK}+{ {'cam': .04, 'mic': .3, 'sys': .15}[k]:.3f}" for k in kinds]
          and "-copyts" in cmd and "-itsoffset" not in cmd[:cmd.index("pipe:0")], str(cmd[:60]))
    check(f"5j {name}: the clock is filled in", core.set_clock(held, 1000.0)[-1] == "-999.850000")
    e._clock_t0, e._starts = 1000.0, {n: 1000.5 for n in e._timed}
    e._maybe_fix_sync()
    check(f"5k {name}: the log gives the times and the file is not changed", e.fixing is None and "system sound 500 ms" in w.log_lines[-2] and "Microphone 1 300 ms, System sound 150 ms" in w.log_lines[-1]
          and ("camera 2 500 ms" in w.log_lines[-2]) == bool(more), str(w.log_lines[-2:]))
    w.close()
w = make(audio=True, xmics=mics((True, 100)))
check("5e0 the sound of Camera 1 is the mix of the selected microphones by default", w.cfg["aud1"] == MICS
      and w.video.get("cfg_aud1").currentText() == MICS and w.engine.sounds_in_use() == ["mic", "x0"])
w.close()
w = make(xcams=cams(True))
check("5e two cameras without sound: the sync switch works, for the pictures", w.audio.get("cfg_auto_sync").isEnabled())
w.close()
w = make(audio=True, auto_sync=True)
check("5l one camera with its sound is corrected afterwards, as before", not any(core.CLOCK in str(a) for a in w.engine.build_command(str(tmp / "o.mkv"))) and w.engine._sync_plan)
w.close()

# ------------------------------------------------------------------ 6. preview windows stay open during a recording
w = make(xcams=cams(True), template="locked")
e = w.engine
e.toggle_detach()
e.toggle_cam_window(1)
e.messagebox.calls.clear()
w.controls.get("btn_start").click()
pump(4, lambda: e.proc is not None)
pump(0.5)
said = lambda: [t for _k, t, _x in e.messagebox.calls]
e._pv_win.close()
pump(0.1)
check("6a the detached preview stays open", e._pv_win is not None and e._pv_win.isVisible())
check("6b and a message says why", said() == ["Recording in progress"], str(said()))
e.cam_win[1]["win"].close()
pump(0.1)
check("6c the window of a camera too", 1 in e.cam_win and e.cam_win[1]["win"].isVisible())
e.toggle_detach()
e.toggle_cam_window(1)
pump(0.1)
check("6d and they cannot be put back into the tab", e._pv_win is not None and 1 in e.cam_win)
menu = w.preview.get("btn_detach").menu()
menu.aboutToShow.emit()
can = {a.text(): a.isEnabled() for a in menu.actions()}
check("6e the menu of the button says the same, and the camera without a window can still get one", w.preview.get("btn_detach").isEnabled()
      and can == {"Detach camera 1": True, "Attach camera 2": False}, str(can))
check("6f the recording goes on", e.proc is not None and e.proc.poll() is None)
w.controls.get("btn_stop").click()
pump(25, lambda: e.proc is None)
pump(0.5)
e._pv_win.close()
e.toggle_cam_window(1)
pump(0.1)
check("6g after the recording they can be closed", e._pv_win is None and 1 not in e.cam_win)
check("6h and the button is on again", w.preview.get("btn_detach").isEnabled())
e.toggle_detach()
w.controls.get("btn_start").click()
pump(4, lambda: e.proc is not None)
pump(0.8)
e.messagebox.answers = True
w.close()
check("6i closing the main window ends the recording and closes the preview", pump(8, lambda: e.proc is None or e.proc.poll() is not None)
      and (e._pv_win is None or not e._pv_win.isVisible()))

# ------------------------------------------------------------------ 7. what ends the program (a program of its own: it really ends)
CODE = """
import sys, time
sys.path.insert(0, {qt!r})
import ffrec_qt as q
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QWidget
real = q.Window.show
def show(win):
    real(win)
    other = win.other = QWidget()
    other.show()
    QTimer.singleShot(200, win.hide)             # as when a screen is recorded
    QTimer.singleShot(400, other.close)
    QTimer.singleShot(1500, lambda: (print("ALIVE", flush=True), win.show_again(), win.close()))
q.Window.show = show
q.Window.show_again = lambda win: real(win)
q.desktop.write_menu_entry = lambda *a, **k: None
r = q.main(["--presets", {pres!r}, "--no-watch"])
print("ENDED", flush=True)
"""
r = subprocess.run([sys.executable, "-c", CODE.format(qt=str(ROOT / "qt"), pres=str(tmp / "p7.json"))], capture_output=True, text=True, timeout=40)
check("7a closing the last visible window does not end the program", "ALIVE" in r.stdout, r.stdout + r.stderr[-500:])
check("7b closing the main window does", "ENDED" in r.stdout or r.returncode == 0, r.stdout + r.stderr[-500:])

finish()
