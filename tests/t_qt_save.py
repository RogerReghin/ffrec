"""Every source saved besides the joined video (Video tab, Layout, "Also save each source"): in files, in tracks (t_qt_save.py
tracks), and what comes with it (t_qt_save.py more): live outputs, encoding afterwards, a recording that fails, old presets.
The recordings are real; the cameras and microphones are simulated: Camera 1 is red, Camera 2 green, each sound a tone."""
import array
import cmath
import json
import os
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
import ffrec_qt as q

fails = []


def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  [{extra}]" if (extra and not cond) else ""))
    if not cond:
        fails.append(name)


def pump(seconds, until=None):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        if until is not None and until():
            return True
        time.sleep(0.005)
    return until() if until else None


app = QApplication.instance() or QApplication([])
core = q.load_core()
tmp = Path(tempfile.mkdtemp(prefix="ffrec_qt_save_"))
PRES, REC = tmp / "presets.json", tmp / "rec"
q.use_presets_file(core, PRES)
core.INPUTS_FILE = str(tmp / "inputs.json")
core.list_cameras = lambda: [("CamA", "/dev/video0"), ("CamB", "/dev/video2"), ("CamC", "/dev/video4")] + [(x["label"], "url:" + x["url"]) for x in core.load_custom_inputs()]
core.list_screens = lambda *a, **k: []
core.detect_modes = lambda d: {"1920x1080": [30], "1280x720": [30], "640x360": [30], "320x180": [30]}
core.list_microphones = lambda: [(core.DEFAULT_MIC, "default"), ("Mic B", "srcB")]
core.default_monitor = lambda: "mon"
core.source_info = lambda src: {"name": src, "mute": False, "volume": 100}
core.detect_caps = lambda dev, screen=False: {"hw_zoom": None, "hw_pan": {"pan_x": None, "pan_y": None}, "hw_flip": {"flip_h": False, "flip_v": False},
                                              "hw_af": None, "hw_focus": None}
COLOUR = {"/dev/video0": "red", "/dev/video2": "green", "/dev/video4": "white"}
TONE = {"default": 300, "srcB": 500, "mon": 700}
CLIP_TONE = 880
clip, still, beep = tmp / "clip.mp4", tmp / "still.png", tmp / "beep.mp4"
for args in (["-f", "lavfi", "-i", "color=black:s=640x360:r=25:d=2,format=yuv420p,geq=lum='30+N*4':cb=128:cr=128", "-f", "lavfi", "-i", f"sine=f={CLIP_TONE}:d=2",
              "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", clip], ["-f", "lavfi", "-i", "color=blue:s=700x500", "-frames:v", "1", still],
             ["-f", "lavfi", "-i", "color=black:s=640x360:r=30:d=2,format=yuv420p,geq=lum='if(between(T,0.5,0.7),235,16)':cb=128:cr=128", "-f", "lavfi", "-i",
              f"aevalsrc='if(between(t,0.5,0.7),0.8*sin(2*PI*{CLIP_TONE}*t),0)':d=2:s=48000", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", beep]):
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", *map(str, args)], check=True)


def fake(cmd):
    """The command with simulated cameras and microphones, which give the time of day like the real ones."""
    out, seg, start = [], [], cmd.index("-hide_banner") + 1
    for a in map(str, cmd[start:]):
        seg.append(a)
        if len(seg) > 1 and seg[-2] == "-i":
            fmt = seg[seg.index("-f") + 1] if "-f" in seg else ""
            if fmt in ("v4l2", "pulse"):
                get = lambda k: seg[seg.index(k) + 1] if k in seg else ""
                keep = [x for k in ("-thread_queue_size", "-itsoffset") if k in seg for x in (k, get(k))]
                src = f"color={COLOUR.get(a)}:s={get('-video_size')}:r={get('-framerate')},realtime" if fmt == "v4l2" else f"sine=f={TONE.get(a)},arealtime"
                seg = [x for x in seg if x in ("-nostdin", "-copyts")] + keep + ["-use_wallclock_as_timestamps", "1", "-f", "lavfi", "-i", src]
            out += seg
            seg = []
    return cmd[:start] + out + seg


def make(**preset):
    base = {"folder": str(REC), "hw": False, "res": "640x360", "fps": "30", "device": "CamA", "preset": "ultrafast", "template": "r", "stop_delay": 0, "look": 2,
            "xcams": json.dumps([{"on": True, "dev": "CamB", "res": "320x180", "fps": "30"}]), "rec_preview": False}
    PRES.write_text(json.dumps({"current": "P", "presets": {"P": {**base, **preset}}}))
    w = q.Window(core, q.DEFAULT_UI_DIR, "P", watch=False)
    w.engine.messagebox.silent = True
    real = w.engine._spawn
    w.engine._spawn = lambda cmd, **kw: real(fake(cmd), **kw)
    w.show()
    pump(0.2)
    return w


def close(w):
    w.engine._stop_preview()
    w.close()
    pump(0.05)


def record(w, seconds=3):
    """Record, stop, and wait until everything that comes afterwards is done. Returns the main file."""
    e = w.engine
    w.controls.get("btn_start").click()
    if not pump(10, lambda: e.proc is not None):
        return None
    t0 = time.time()
    pump(seconds)
    e.stop()
    w.stopped = pump(20, lambda: e.proc is None)
    w.took = time.time() - t0
    pump(40, lambda: not (e.fixing or e.postjob or e.twopass))
    return Path(e.out_path)


def info(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-count_packets", "-show_streams", "-show_format", "-of", "json", str(path)], capture_output=True, text=True)
    d = json.loads(r.stdout or "{}")
    st = d.get("streams", [])
    return [s for s in st if s["codec_type"] == "video"], [s for s in st if s["codec_type"] == "audio"], float(d.get("format", {}).get("duration", 0))


def colour(path, x, y, track=0):
    """What is seen at a place (0 to 1) of a picture in the middle of the recording: "red", "green", "blue", "black" or "grey"."""
    p = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-ss", "1.5", "-i", str(path), "-map", f"0:v:{track}", "-frames:v", "1", "-vf", f"crop=4:4:(iw-4)*{x}:(ih-4)*{y},scale=1:1",
                        "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout[:3]
    if len(p) < 3:
        return "nothing"
    if max(p) - min(p) < 40:
        return "black" if max(p) < 24 else "grey"
    return ("red", "green", "blue")[max(range(3), key=lambda i: p[i])]


def tones(path, track=0):
    a = array.array("h", subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-map", f"0:a:{track}", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"], capture_output=True).stdout)
    a = a[len(a) // 2:len(a) // 2 + 2000]
    return {f for f in (*TONE.values(), CLIP_TONE) if a and abs(sum(x * cmath.exp(-2j * cmath.pi * f * i / 8000) for i, x in enumerate(a))) / len(a) > 150}


def flashes(path, x, y, track=0):
    """The times, in seconds from the start of the file, when a place of the picture becomes bright."""
    ys = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-map", f"0:v:{track}", "-vf", f"fps=30:start_time=0,crop=8:8:(iw-8)*{x}:(ih-8)*{y},scale=1:1:flags=area,format=gray",
                         "-f", "rawvideo", "-"], capture_output=True).stdout
    return [i / 30 for i in range(1, len(ys)) if ys[i] > 120 >= ys[i - 1]]


def beeps(path, track=0):
    a = array.array("h", subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-map", f"0:a:{track}", "-af", "aresample=async=1:first_pts=0", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
                                        capture_output=True).stdout)
    loud = [max(map(abs, a[i:i + 80]), default=0) > 4000 for i in range(0, len(a), 80)]
    return [i / 100 for i in range(1, len(loud)) if loud[i] and not any(loud[max(0, i - 30):i])]


def together(w, files):
    """Do all files or tracks have the same length, that of the recording, and neither fewer nor more pictures than their rate gives?"""
    out = []
    for f in files:
        vs, _as, dur = info(f)
        # (a track of an mkv starts when its camera did, and with ffmpeg 8 a background video goes on for half a second after the cameras)
        out += [(round(dur, 2), int(s["nb_read_packets"]), round(float(s["start_time"]) if f.suffix == ".mkv" else 0, 2)) for s in vs]
    return w.stopped and bool(out) and all(abs(d - w.took) < 1.2 and late < 1.5 and -22 < n - (d - late) * 30 < 12 for d, n, late in out), f"took {w.took:.2f}: {out}"


BG = {"layout": core.LAYOUT_BG, "bg_size": "1280x720", "bg_margin": 10}
SOUND = {"audio": True, "aud1": core.AUD_MICS, "aud2": "Microphone 2", "xmics": json.dumps([{"on": True, "src": "Mic B", "gain": 100, "delay": 0}])}
LOOK = {"shape1": "Circle", "box_s1": "Solid", "shape2": "Circle", "box_s2": "Solid"}


def files():
    # ------------------------------------------------------------------ 1. side by side
    w = make(layout=core.LAYOUT_SIDE, save_sources=core.SAVE_FILES, template="side", **SOUND, **LOOK)
    out = record(w)
    folder = REC / "side"
    names = sorted(p.name for p in folder.glob("*"))
    check("1a a folder with the name of the recording has all files", out == folder / "side.mp4" and names == ["side.mp4", "side_cam1.mp4", "side_cam2.mp4"]
          and [p.name for p in REC.iterdir()] == ["side"], f"{out} {names} {w.log_lines[-4:]}")
    ok, text = together(w, folder.glob("*"))
    check("1b all as long as the recording", ok, text)
    size = {n: (info(folder / n)[0][0]["width"], info(folder / n)[0][0]["height"]) for n in names}
    check("1c each camera at its own size", size["side_cam1.mp4"] == (640, 360) and size["side_cam2.mp4"] == (320, 180), str(size))
    check("1d with shapes in the joined video", colour(out, 0.01, 0.02) == "black" and colour(out, 0.25, 0.5) == "red" and colour(out, 0.75, 0.5) == "green",
          str([colour(out, x, y) for x, y in ((0.01, 0.02), (0.25, 0.5), (0.75, 0.5))]))
    check("1e and the whole picture in the file of a camera", {colour(folder / "side_cam1.mp4", x, y) for x in (0, 1) for y in (0, 1)} == {"red"}
          and {colour(folder / "side_cam2.mp4", x, y) for x in (0, 1) for y in (0, 1)} == {"green"})
    got = [tones(folder / n) for n in names]
    check("1f the joined video has every sound, a camera the one of its Sound box", got == [{300, 500}, {300, 500}, {500}], str(got))
    check("1g the log has every file", sum("Also saved" in x and "_cam" in x for x in w.log_lines) == 2 and any("one clock" in x for x in w.log_lines), str(w.log_lines[-6:]))
    check("1h Open folder shows it", w.engine.last_saved == str(out))
    out = record(w, 1)
    check("1i the same name again: another folder", out == REC / "side_1" / "side_1.mp4" and out.exists() and (REC / "side_1" / "side_1_cam2.mp4").exists(), str(out))
    close(w)

    # ------------------------------------------------------------------ 2. a background: a picture that would never end, a video, and none
    w = make(**BG, bg_image=str(still), save_sources=core.SAVE_FILES, template="still", audio=True, aud1=core.AUD_MICS, rec_preview=True)
    out = record(w, 5)
    folder, back = REC / "still", REC / "still" / "still_background.mp4"
    ok, text = together(w, folder.glob("*"))
    check("2a a picture behind them: it does not run ahead, and Stop ends it", ok and len(list(folder.glob("*"))) == 4, f"{text} {w.log_lines[-4:]}")
    check("2b the picture without cameras, at the size of the video, without sound", colour(back, 0.4, 0.5) == "blue" and colour(out, 0.4, 0.5) == "red" and info(back)[0][0]["width"] == 1280 and not info(back)[1])
    close(w)
    w = make(**BG, xcams="[]", bg_image=str(clip), bg_audio=core.BG_AUDIO[1], save_sources=core.SAVE_FILES, template="clip", audio=True, aud1=core.AUD_MICS, aud2="None")
    out = record(w, 5)
    names = sorted(p.name for p in (REC / "clip").glob("*"))
    ok, text = together(w, (REC / "clip").glob("*"))
    check("2c one camera on a video: three files", names == ["clip.mp4", "clip_background.mp4", "clip_cam1.mp4"] and ok, f"{names} {text}")
    got = [tones(REC / "clip" / n) for n in names]
    check("2d the background has its sound, the camera only its microphone, the video both", got == [{300, 880}, {880}, {300}], str(got))
    close(w)
    w = make(**BG, bg_image=str(clip), bg_audio=core.BG_AUDIO[1], save_sources=core.SAVE_FILES, save_bg=False, template="nobg")
    record(w, 1)
    check("2e the background only when it is ticked", sorted(p.name for p in (REC / "nobg").glob("*")) == ["nobg.mp4", "nobg_cam1.mp4", "nobg_cam2.mp4"])
    close(w)
    w = make(**BG, bg_audio=core.BG_AUDIO[2], bg_audio_file=str(clip), save_sources=core.SAVE_FILES, template="black")
    record(w, 3)
    f = REC / "black" / "black_background.mp4"
    check("2f no picture, but an audio file: black with that sound", f.exists() and colour(f, 0.4, 0.5) == "black" and tones(f) == {880}, str(w.log_lines[-4:]))
    ok, text = together(w, (REC / "black").glob("*"))
    check("2g and as long as the others", ok, text)
    close(w)
    w = make(**BG, save_sources=core.SAVE_FILES)
    w.engine.build_command(str(tmp / "o.mp4"))
    check("2h neither: no file for the background", [Path(p).name for p in w.engine._out_extras] == ["o_cam1.mp4", "o_cam2.mp4"], str(w.engine._out_extras))
    close(w)
    # files that are put on top of each other in a video editor fit: the same flash is in all of them at the same time, with its beep
    core.save_custom_inputs([{"label": "File: beep.mp4", "url": str(beep)}])
    CAM2 = {"xcams": json.dumps([{"on": True, "dev": "File: beep.mp4", "res": "Original", "fps": "Original"}]), "aud2": core.AUD_OWN}
    near = lambda a, b, d: len(a) == len(b) >= 2 and all(abs(x - y) <= d for x, y in zip(a, b))
    w = make(**BG, bg_image=str(beep), bg_audio=core.BG_AUDIO[1], save_sources=core.SAVE_FILES, template="fit", bg_arr=core.BG_ARRANGEMENTS[1], **CAM2)
    out = record(w, 7)
    mix, one, back = flashes(out, 0.01, 0.01), flashes(REC / "fit" / "fit_cam2.mp4", 0.5, 0.5), flashes(REC / "fit" / "fit_background.mp4", 0.5, 0.5)
    check("2i the background is at the same time in both videos", near(mix, back, 0.07), f"{mix} {back}")
    cam = flashes(out, 0.85, 0.22)
    check("2j so is Camera 2", near(cam, one, 0.07), f"{cam} {one}")
    a, b = beeps(REC / "fit" / "fit_cam2.mp4"), beeps(REC / "fit" / "fit_background.mp4")
    check("2k each with its own sound", near(one, a, 0.09) and near(back, b, 0.09), f"{one} {a} / {back} {b}")
    close(w)


def tracks():
    # ------------------------------------------------------------------ 3. one mkv file
    titles = lambda ss: [s["tags"].get("title") for s in ss]
    w = make(layout=core.LAYOUT_PIP, save_sources=core.SAVE_TRACKS, template="trk", **SOUND, **LOOK)
    check("3a the container becomes mkv", w.cfg["container"] == "mkv" and not w.video.get("cfg_container").isEnabled())
    out = record(w)
    vs, au, dur = info(out)
    check("3b one file, no folder", out == REC / "trk.mkv" and [p.name for p in REC.iterdir()] == ["trk.mkv"], str(out))
    check("3c the joined video first, then the cameras", titles(vs) == ["Mix", "Camera 1", "Camera 2"] and [s["disposition"]["default"] for s in vs] == [1, 0, 0], str(titles(vs)))
    check("3d the same for the sounds", titles(au) == ["Mix", "Camera 1 sound (mix of all sources)", "Camera 2 sound (microphone 2)"] and [tones(out, t) for t in range(3)] == [{300, 500}, {300, 500}, {500}],
          f"{titles(au)} {[tones(out, t) for t in range(len(au))]}")
    check("3e whole pictures of the cameras", colour(out, 0, 0) == "black" and colour(out, 0, 0, 1) == "red" and colour(out, 0, 0, 2) == "green" and [s["width"] for s in vs] == [640, 640, 320], str([s["width"] for s in vs]))
    ok, text = together(w, [out])
    check("3f complete", ok, text)
    close(w)
    w = make(**BG, bg_image=str(clip), bg_audio=core.BG_AUDIO[1], save_sources=core.SAVE_TRACKS, template="all", monitor=True, sound_tracks=True, rec_preview=True,
             **{**SOUND, "aud1": core.AUD_MICS_SYS, "aud2": core.AUD_MICS})
    out = record(w, 5)
    vs, au, dur = info(out)
    got = [tones(out, t) for t in range(len(au))]
    check("3g with a background, and a track for every sound", titles(vs) == ["Mix", "Camera 1", "Camera 2", "Background"] and got == [{300, 500, 700, 880}, {300, 500, 700}, {300, 500}, {880}, {300}, {700}, {500}], f"{titles(vs)} {got}")
    check("3h their names", titles(au)[:4] == ["Mix", "Camera 1 sound (mix of all sources)", "Camera 2 sound (mix of the microphones)", "Background audio"] and "System sound" in titles(au)[4:], str(titles(au)))
    ok, text = together(w, [out])
    check("3i complete, with the live preview", ok and not any("Internal error" in x for x in w.log_lines), text)
    close(w)

    # ------------------------------------------------------------------ 4. zoom and flip are kept, position is not
    w = make(layout=core.LAYOUT_SIDE, save_sources=core.SAVE_FILES, template="z", zoom_mode=core.ZOOM_DIGITAL, zoom_digital=2.0, flip_h=True, camcfg=json.dumps({"1": {"zoom_digital": 2.0, "zoom_mode": core.ZOOM_DIGITAL}}))
    cmd = list(map(str, w.engine.build_command(str(tmp / "z.mp4"))))
    graph = cmd[cmd.index("-filter_complex") + 1].split(";")
    check("4a the zoom comes before the copy for the file", all("crop=" in next(c for c in graph if c.startswith(f"[{k}:v]")) and "split=2" in next(c for c in graph if c.startswith(f"[{k}:v]")) for k in (0, 1)), str(graph))
    record(w, 1)
    sizes = [info(REC / "z" / f"z_cam{n}.mp4")[0][0]["width"] for n in (1, 2)]
    check("4b and the file has the size of the camera", sizes == [640, 320], str(sizes))
    close(w)


def more():
    # ------------------------------------------------------------------ 5. the window
    w = make(layout=core.LAYOUT_SIDE)
    v, page = w.video, w.video.get
    w.show_tab("video")
    box, bg, note = page("cfg_save_sources"), page("cfg_save_bg"), page("lbl_save_note")
    check("5a the layouts", [page("cfg_layout").itemText(i) for i in range(page("cfg_layout").count())] == ["Side by side", "Stacked", "Grid", "Picture-in-picture", "Background image"])
    check("5b off by default", box.currentText() == "No" and box.isEnabled() and bg.isHidden() and note.isHidden() and w.engine._saving() == "")
    box.setCurrentText("In separate files")
    check("5c files: said in the note, the container is free", "folder" in note.text() and not note.isHidden() and bg.isHidden() and page("cfg_container").isEnabled() and w.engine._saving() == core.SAVE_FILES)
    page("cfg_layout").setCurrentText(core.LAYOUT_BG)
    check("5d a checkbox for the background, ticked", not bg.isHidden() and bg.isChecked())
    page("cfg_cam2_on").setChecked(False)
    check("5e one camera on a background: also a joined picture", box.isEnabled() and w.engine._saving() == core.SAVE_FILES)
    page("cfg_layout").setCurrentText(core.LAYOUT_SIDE)
    check("5f one camera: not used", not box.isEnabled() and "Only used when" in note.text() and w.engine._saving() == "" and "alone" not in " ".join(map(str, w.engine.build_command("o.mp4"))))
    w.save_current()
    kept = json.loads(PRES.read_text())["presets"]["P"]
    check("5g it is saved", (kept["save_sources"], kept["save_bg"]) == ("In separate files", True))
    page("cfg_cam2_on").setChecked(True)
    page("chk_cam1_use").setChecked(False)
    page("cfg_cam2_on").setChecked(False)
    check("5h only sound: not used", w.engine._saving() == "")
    # a camera on Auto, in a small place: big enough for its own file
    size = {}
    for save in core.SAVE_SOURCES:
        w2 = make(layout=core.LAYOUT_PIP, save_sources=save, xcams=json.dumps([{"on": True, "dev": "CamB", "res": "Auto", "fps": "Auto"}]))
        cmd = w2.engine.build_command(str(tmp / "o.mkv"))
        size[save] = [b for a, b in zip(cmd, cmd[1:]) if a == "-video_size"][1]
        test = " ".join(map(str, w2.engine.build_command(None, preview=True, test=True)))
        check(f"5i the camera test writes nothing: {save}", test.count("-f null -") == (3 if save == core.SAVE_FILES else 1) and "_cam" not in test, test)
        close(w2)
    check("5j a camera on Auto has at least 1280 pixels when it is saved", list(size.values()) == ["320x180", "1280x720", "1280x720"], str(size))
    # presets of older versions
    for old, save in (("Separate files", core.SAVE_FILES), ("Separate video tracks (mkv)", core.SAVE_TRACKS)):
        cfg = w._cfg_of({"presets": {"X": {"layout": old, "look": 2}}}, "X")
        check(f"5k an older preset with the layout {old}", (cfg["layout"], cfg["save_sources"]) == (core.LAYOUT_SIDE, save), f"{cfg['layout']} {cfg['save_sources']}")
    check("5l other presets are not changed", w._cfg_of({"presets": {"X": {"layout": "Grid"}}}, "X")["save_sources"] == "No")
    close(w)

    # ------------------------------------------------------------------ 6. live outputs get only the joined video
    for one in (False, True):
        w = make(layout=core.LAYOUT_SIDE, save_sources=core.SAVE_FILES, template=f"live{int(one)}", hls_on=True, hls_dir=str(tmp / f"hls{int(one)}"), one_encode=one, **SOUND)
        out = record(w, 4)
        vs, au, _d = info(tmp / f"hls{int(one)}" / "index.m3u8")
        check(f"6a one encode {one}: the stream has the joined video, and every file is there", len(vs) == len(au) == 1 and colour(tmp / f"hls{int(one)}" / "index.m3u8", 0.75, 0.5) == "green"
              and len(list(out.parent.glob("*.mp4"))) == 3 and tones(out) == {300, 500}, f"{len(vs)} {len(au)} {w.log_lines[-4:]}")
        close(w)

    # ------------------------------------------------------------------ 7. what is done after the recording is done to every file
    w = make(layout=core.LAYOUT_SIDE, save_sources=core.SAVE_FILES, template="raw", capture=core.CAPTURE_MODES[2], res="320x180", **SOUND)
    out = record(w, 2)
    names = sorted(p.name for p in (REC / "raw").glob("*"))
    codecs = {info(REC / "raw" / n)[0][0]["codec_name"] for n in names}
    check("7a encoded afterwards: all three", names == ["raw.mp4", "raw_cam1.mp4", "raw_cam2.mp4"] and codecs == {"h264"} and out == REC / "raw" / "raw.mp4" and w.engine.last_saved == str(out), f"{names} {codecs} {w.log_lines[-5:]}")
    close(w)
    w = make(layout=core.LAYOUT_SIDE, save_sources=core.SAVE_FILES, template="two", two_pass=True, rc=core.RATE_MODES[1], res="320x180")
    record(w, 2)
    names = sorted(p.name for p in (REC / "two").glob("*2pass*"))
    check("7b two passes: all three", names == ["two_2pass.mp4", "two_cam1_2pass.mp4", "two_cam2_2pass.mp4"], f"{names} {w.log_lines[-5:]}")
    close(w)
    w = make(layout=core.LAYOUT_SIDE, save_sources=core.SAVE_TRACKS, container="mkv", template="twot", two_pass=True, rc=core.RATE_MODES[1], res="320x180", **SOUND)
    record(w, 2)
    vs, au, _d = info(REC / "twot_2pass.mkv")
    check("7c two passes: all tracks", len(vs) == len(au) == 3, f"{len(vs)} {len(au)} {w.log_lines[-5:]}")
    close(w)

    # ------------------------------------------------------------------ 8. a recording that fails leaves no folder
    w = make(layout=core.LAYOUT_SIDE, save_sources=core.SAVE_FILES, template="bad")
    good, w.engine.build_command = w.engine.build_command, lambda *a, **k: [x.replace("[mix0]", "[nowhere]", 1) if "[mix0]" in str(x) else x for x in good(*a, **k)]
    w.controls.get("btn_start").click()
    pump(8, lambda: any("no output file" in x for x in w.log_lines))
    check("8a no empty folder", not (REC / "bad").exists() and any("no output file" in x for x in w.log_lines), str(w.log_lines[-3:]))
    close(w)


(tracks if "tracks" in sys.argv else more if "more" in sys.argv else files)()
print("\n" + ("ALL QT SAVE PASSED" if not fails else f"{len(fails)} FAILED: {fails}"))
sys.exit(1 if fails else 0)
