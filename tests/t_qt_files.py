"""Video files as cameras: they start again at their end (preview and recording), their own sound, and their own size and
FPS. The files are made up; every other source is a simulated camera that runs in real time. The recordings are real
(t_qt_files.py rec)."""
import array
import http.server
import io
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "qt"))
try:
    from PySide6.QtWidgets import QApplication
except ImportError:
    print("SKIP: PySide6 is not installed")
    sys.exit(0)
import ffrec_qt as q
import pages_video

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
        time.sleep(0.002)
    return until() if until else None


def ff(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", *map(str, args)], check=True)


app = QApplication.instance() or QApplication([])
core = q.load_core()
tmp = Path(tempfile.mkdtemp(prefix="ffrec_qt_files_"))
PRES = tmp / "presets.json"
q.use_presets_file(core, PRES)
core.INPUTS_FILE = str(tmp / "inputs.json")
core.list_cameras = lambda: [("CamA", "/dev/video0")] + [(x["label"], "url:" + x["url"]) for x in core.load_custom_inputs()]
core.list_screens = lambda *a, **k: []
core.detect_modes = lambda d: {"640x360": [30, 15], "320x180": [30]}
core.list_microphones = lambda: [(core.DEFAULT_MIC, "default")]
core.detect_caps = lambda dev, screen=False: {"hw_zoom": None, "hw_pan": {"pan_x": None, "pan_y": None}, "hw_flip": {"flip_h": False, "flip_v": False},
                                              "hw_af": None, "hw_focus": None}

# Every file is 2 s long: its brightness rises, and it has a tone of 880 Hz (a beep of 0.2 s at 0.5 s in "beep").
GREY = "color=black:s={}:r={}:d=2,format=yuv420p,geq=lum='30+N*{}':cb=128:cr=128"
clip, ts, mute, beep, phone, flat = (tmp / n for n in ("clip.mp4", "late.ts", "mute.mp4", "beep.mp4", "phone.mp4", "flat.mp4"))
TONE = ["-f", "lavfi", "-i", "sine=f=880:d=2"]
V = ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
ff("-f", "lavfi", "-i", GREY.format("320x180", 25, 4), *TONE, *V, "-c:a", "aac", clip)
ff("-i", clip, "-c", "copy", "-output_ts_offset", 5000, ts)
ff("-i", clip, "-c", "copy", "-an", mute)
ff("-f", "lavfi", "-i", "color=black:s=320x180:r=25:d=2,format=yuv420p,geq=lum='if(between(T,0.5,0.7),235,16)':cb=128:cr=128", "-f", "lavfi", "-i",
   "aevalsrc='if(between(t,0.5,0.7),0.8*sin(2*PI*880*t),0)':d=2:s=48000", *V, "-c:a", "aac", beep)
ff("-display_rotation", 90, "-i", clip, "-c", "copy", phone)
ff("-f", "lavfi", "-i", "testsrc2=s=360x288:r=30000/1001:d=2,setsar=16/15", *V, flat)
core.save_custom_inputs([{"label": "File: " + p.name, "url": str(p)} for p in (clip, ts, mute, beep, phone, flat)])


def fake(cmd):
    """The command with a simulated camera and microphone, which give the time of day like the real ones. (They keep their pace by
    themselves: with -re and the time of day, ffmpeg reads them as fast as it can, in bursts with silence between.)"""
    out, seg, start = [], [], cmd.index("-hide_banner") + 1
    for a in map(str, cmd[start:]):
        seg.append(a)
        if len(seg) > 1 and seg[-2] == "-i":
            fmt = seg[seg.index("-f") + 1] if "-f" in seg else ""
            if fmt in ("v4l2", "pulse"):
                size = seg[seg.index("-video_size") + 1] if "-video_size" in seg else ""
                rate = seg[seg.index("-framerate") + 1] if "-framerate" in seg else ""
                keep = [x for k in ("-thread_queue_size", "-itsoffset") if k in seg for x in (k, seg[seg.index(k) + 1])]
                # (the sound has even times from its start on: by the clock at each reading, a late one of 0.1 s was a hole in the recording)
                src = f"color=0x808080:s={size}:r={rate},realtime" if fmt == "v4l2" else "sine=f=300,arealtime,asetpts=PTS+RTCSTART/(TB*1000000)"
                seg = [x for x in seg if x in ("-nostdin", "-copyts")] + keep + (["-use_wallclock_as_timestamps", "1"] if fmt == "v4l2" else []) + ["-f", "lavfi", "-i", src]
            out += seg
            seg = []
    return cmd[:start] + out + seg


def make(preset, **cfg):
    base = {"folder": str(tmp / "rec"), "hw": False, "res": "640x360", "fps": "30", "audio": False, "device": "CamA", "preset": "ultrafast", "template": "r", "stop_delay": 0}
    PRES.write_text(json.dumps({"current": "P", "presets": {"P": {**base, **preset, **cfg}}}))
    w = q.Window(core, q.DEFAULT_UI_DIR, "P", watch=False)
    w.engine.messagebox.silent = True
    real = w.engine._spawn
    w.cmds = []
    w.engine._spawn = lambda cmd, **kw: (w.cmds.append(cmd), real(fake(cmd), **kw))[1]
    w.show()
    pump(0.2)
    return w


def second(p, **more):
    return {"xcams": json.dumps([{"on": True, "dev": "File: " + p.name, "res": "Original", "fps": "Original", **more}])}


def close(w):
    w.engine._stop_preview()
    w.close()
    pump(0.05)


def record(w, seconds):
    e = w.engine
    w.controls.get("btn_start").click()
    if not pump(10, lambda: e.rec_begun):
        return None
    t0 = time.time()
    pump(seconds)
    e.stop()
    pump(20, lambda: e.proc is None and not e.fixing)
    w.took = time.time() - t0                   # (with the time that ffrec gives the encoder to catch up)
    return Path(e.out_path)


def info(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)], capture_output=True, text=True)
    return json.loads(r.stdout or "{}")


def video(path, crop, track=0):
    """The brightness of a part of every picture, 25 per second."""
    return subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-map", f"0:v:{track}", "-vf", f"{crop},fps=25:start_time=0,scale=1:1:flags=area,format=gray",
                           "-f", "rawvideo", "-"], capture_output=True).stdout


def audio(path, track=0):
    return array.array("h", subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-map", f"0:a:{track}", "-ac", "1", "-ar", "8000",
                                            "-f", "s16le", "-"], capture_output=True).stdout)


def tones(path, track=0):
    """The frequencies (300: microphone, 880: file) in the middle of a sound track."""
    import cmath
    a = audio(path, track)
    a = a[len(a) // 2:len(a) // 2 + 2000]
    return {f for f in (300, 880) if a and abs(sum(x * cmath.exp(-2j * cmath.pi * f * i / 8000) for i, x in enumerate(a))) / len(a) > 150}


def silence(path, track=0):
    """The longest silence in a sound track after its first second, in s."""
    a, longest, now = audio(path, track), 0, 0
    for i in range(8000, len(a) - 80, 80):
        now = now + 1 if max(map(abs, a[i:i + 80])) < 200 else 0
        longest = max(longest, now)
    return longest / 100 if len(a) > 12000 else 99


def loops(ys):
    """How often the brightness jumps back (the file starts again), and the longest time without a change, in s."""
    jumps, still, longest = [], 0, 0
    for i in range(1, len(ys)):
        if ys[i] < ys[i - 1] - 60:
            jumps.append(i / 25)
        still = still + 1 if abs(ys[i] - ys[i - 1]) < 1 else 0
        longest = max(longest, still)
    return jumps, longest / 25



def flash_and_beep(out, crop):
    """Seconds from each flash of "beep" in a recording to its sound."""
    ys, a = video(out, crop), audio(out)
    light = [i / 25 for i in range(1, len(ys)) if ys[i] > 120 >= ys[i - 1]]
    loud = [max(map(abs, a[i:i + 80]), default=0) > 4000 for i in range(0, len(a), 80)]
    beeps = [i / 100 for i in range(1, len(loud)) if loud[i] and not any(loud[max(0, i - 30):i])]
    return [round(min((b - x for b in beeps), key=abs, default=9), 2) for x in light], f"light {light} beeps {beeps}"


def lists_and_preview():
    # ------------------------------------------------------------------ 1. what a source is
    near = lambda a, b: a and all(abs(a[k] - v) < 0.05 if isinstance(v, float) else a[k] == v for k, v in b.items())
    si = lambda p: core.media_info("url:" + str(p))
    check("1a size, FPS and sound are read", near(si(clip), {"w": 320, "h": 180, "fps": 25.0, "audio": True, "exact": True}) and si(mute)["audio"] is False, str(si(clip)))
    check("1b a phone video that is turned", near(si(phone), {"w": 180, "h": 320}), str(si(phone)))
    check("1c pixels that are not square, 29.97 FPS", near(si(flat), {"w": 384, "h": 288, "fps": 29.97, "exact": False}), str(si(flat)))
    check("1d a missing file has no size, and does not stop anything", si(tmp / "no.mp4") is None and core.source_modes("url:/no.mp4"))

    # ------------------------------------------------------------------ 2. the lists
    w = make({}, xcams="[]")
    v = w.video
    texts = lambda n: [v.get(n).itemText(i) for i in range(v.get(n).count())]
    v.get("cfg_device").setCurrentText("File: clip.mp4")
    check("2a the original resolution and FPS come first and are chosen", texts("cfg_res")[0] == v.get("cfg_res").currentText() == "320x180 (original)"
          and texts("cfg_fps")[0] == v.get("cfg_fps").currentText() == "25 (original)" and "25" not in texts("cfg_fps"), f"{texts('cfg_res')} {texts('cfg_fps')}")
    check("2b the others can be chosen", {"1920x1080", "1280x720", "640x480"} <= set(texts("cfg_res")) and {"60", "30", "15"} <= set(texts("cfg_fps")))
    check("2c the file name has the real numbers", "{res}" not in w.page.file_name() and w.cfg.__setitem__("template", "{res}_{fps}") is None
          and w.page.file_name() == w.engine._file_name() == "320x180_25", f"{w.page.file_name()} {w.engine._file_name()}")
    v.get("cfg_res").setCurrentText("640x480")
    v.get("cfg_device").setCurrentText("File: flat.mp4")
    check("2d another file starts with its own", v.get("cfg_res").currentText() == "384x288 (original)" and v.get("cfg_fps").currentText() == "29.97 (original)")
    v.get("cfg_cam2_on").setChecked(True)
    v.get("cfg_cam2_dev").setCurrentText("File: phone.mp4")
    check("2e also as Camera 2", v.get("cfg_cam2_res").currentText() == "180x320 (original)" and v.get("cfg_cam2_fps").currentText() == "25 (original)", str(texts("cfg_cam2_res")))
    check("2f its own sound is offered", "Sound of the video file" in texts("cfg_aud2") and "Sound of the video file" not in texts("cfg_aud1"), str(texts("cfg_aud1")))
    now = lambda n: v.get(f"cfg_aud{n}").currentText()
    check("2f2 and chosen; a file without sound keeps the microphones", now(2) == "Sound of the video file" and now(1) == core.AUD_MICS, f"{now(1)} {now(2)}")
    v.get("cfg_device").setCurrentText("File: clip.mp4")
    check("2f3 also for Camera 1", now(1) == "Sound of the video file", now(1))
    v.get("cfg_device").setCurrentText("CamA")
    check("2f4 a real camera there has the microphones again", now(1) == core.AUD_MICS, now(1))
    v.get("cfg_aud2").setCurrentText("None")
    v.get("cfg_cam2_res").setCurrentText("640x480")
    check("2f5 another choice stays", now(2) == "None", now(2))
    v.get("cfg_cam2_on").setChecked(False)
    v.get("cfg_cam2_on").setChecked(True)
    check("2f6 used again: with its own sound", now(2) == "Sound of the video file", now(2))
    check("2g and saved", (w.save_current(), json.loads(PRES.read_text())["presets"]["P"])[1]["aud2"] == core.AUD_OWN)
    v.get("cfg_cam2_dev").setCurrentText("CamA")         # the same as Camera 1: the program takes another one
    free = v.get("cfg_cam2_dev").currentText()
    check("2g2 lists and sound are those of the source that the program took", free != "CamA" and (not free.startswith("File") or "(original)" in v.get("cfg_cam2_res").currentText()),
          f"{free} {texts('cfg_cam2_res')} {now(2)}")
    v.get("cfg_device").setCurrentText("File: flat.mp4")
    v.get("cfg_cam2_dev").setCurrentText("CamA")
    check("2h a real camera has none, and its own resolutions", w.cfg["aud2"] == "None" and "Sound of the video file" not in texts("cfg_aud2") and texts("cfg_cam2_res")[0] == "Auto"
          and v.get("cfg_cam2_res").currentText() == "Auto", f"{w.cfg['aud2']} {texts('cfg_cam2_res')}")
    check("2h2 with the resolution \"Auto\", every fps that the camera has can be chosen", texts("cfg_cam2_fps") == ["Auto", "30", "15"], str(texts("cfg_cam2_fps")))
    close(w)
    w = make({"aud2": core.AUD_OWN}, **second(clip))
    check("2i loaded again: the same choices", w.video.get("cfg_aud2").currentText() == "Sound of the video file" and w.video.get("cfg_cam2_res").currentText() == "320x180 (original)")
    close(w)

    # a network camera that needs a second to answer
    real_probe, core.probe_source = core.probe_source, lambda url: (time.sleep(1), {"w": 800, "h": 600, "fps": 20.0, "exact": True, "sar": 1.0, "audio": True, "start": 0.0})[1]
    asked = []
    slow = core.probe_source
    core.probe_source = lambda url: (asked.append(url), slow(url))[1]
    core.save_custom_inputs(core.load_custom_inputs() + [{"label": "Network: h", "url": "rtsp://h/s"}])
    w = make({}, xcams=json.dumps([{"on": False, "dev": "Network: h", "res": "Original", "fps": "Original"}]))
    v = w.video
    pump(0.4)
    check("2j a network camera that is not used is not connected to", asked == [])
    t0 = time.time()
    v.get("cfg_cam2_on").setChecked(True)
    took = time.time() - t0
    check("2k the window does not wait for it", took < 0.8 and v.get("cfg_cam2_res").currentText() == "Original", str(took))
    check("2l its resolution appears when it answers", pump(4, lambda: v.get("cfg_cam2_res").currentText() == "800x600 (original)") and v.get("cfg_cam2_fps").currentText() == "20 (original)"
          and v.get("cfg_aud2").currentText() == "Sound of the network camera" and len(asked) == 1, str(texts("cfg_cam2_res")))
    close(w)
    core.probe_source = real_probe
    core.save_custom_inputs(core.load_custom_inputs()[:-1])

    # ------------------------------------------------------------------ 3. the preview goes on at the end of the file
    for name, path, cfg in (("beside a camera", clip, {}), ("with times that start at 5000 s", ts, {}), ("two files", clip, {"device": "File: mute.mp4", "res": "Original", "fps": "Original"}),
                            ("held back by 0.5 s", clip, {"vdelay2": 500})):
        w = make({"layout": core.LAYOUT_SIDE, "box_s2": "None", "box_s1": "None", **cfg}, **second(path))
        w.show_tab("preview")
        pv, seen = w.preview, []
        show = pv.show_frame
        pv.show_frame = lambda img, show=show, seen=seen: (seen.append((time.time(), img.pixelColor(img.width() * 3 // 4, img.height() // 2).lightness())), show(img))[1]
        pv.get("btn_preview").click()
        pump(8, lambda: len(seen) > 2)
        del seen[:]
        pump(5.2)
        gaps = [b[0] - a[0] for a, b in zip(seen, seen[1:])] or [99]
        back = sum(b[1] < a[1] - 60 for a, b in zip(seen, seen[1:]))
        changes = len({y for _t, y in seen})
        check(f"3 {name}: no hang, and the file starts again", max(gaps) < 0.6 and back in (2, 3) and changes > 12, f"gap {max(gaps):.2f} starts {back} levels {changes} {w.log_lines[-3:]}")
        close(w)


MIC = {"audio": True, "aud1": core.AUD_MICS}


def recordings():
    # ------------------------------------------------------------------ 4. real recordings
    OWN = {"aud2": core.AUD_OWN}
    half = "crop=iw/4:ih/4:iw*5/8:ih*3/8"
    w = make({"layout": core.LAYOUT_SIDE, "template": "joined", **MIC, **OWN}, **second(clip))
    out = record(w, 7)
    ys = video(out, half)
    jumps, still = loops(ys)
    dur = float(info(out)["format"]["duration"])
    check("4a joined: the file repeats in the recording, without a hang", len(jumps) >= 3 and still <= 0.3 and all(abs(b - a - 2) < 0.2 for a, b in zip(jumps, jumps[1:])), f"{jumps} still {still}")
    check("4b it is as long as it took", 7 <= dur + 0.5 and abs(dur - w.took) < 1, f"{dur} {w.took}")
    check("4c with the microphone and the sound of the file", tones(out) == {300, 880}, str(tones(out)))
    close(w)
    w = make({"layout": core.LAYOUT_SIDE, "save_sources": core.SAVE_FILES, "template": "sep", "sound_tracks": True, **MIC, **OWN}, **second(clip))
    out = record(w, 5)
    one, two = out.with_name("sep_cam1.mp4"), out.with_name("sep_cam2.mp4")
    jumps, still = loops(video(two, "crop=iw/4:ih/4"))
    check("4d separate files: the file repeats in its own", len(jumps) >= 2 and still <= 0.3, f"{jumps} {still}")
    check("4e each has its own sound", tones(one) == {300} and tones(two) == {880}, f"{tones(one)} {tones(two)}")
    close(w)
    w = make({"layout": core.LAYOUT_SIDE, "save_sources": core.SAVE_TRACKS, "template": "tracks", "container": "mkv", **MIC, **OWN}, **second(clip))
    out = record(w, 3)
    st = [s for s in info(out)["streams"] if s["codec_type"] == "audio"]
    check("4f video tracks: a sound track for each", len(st) == 3 and tones(out, 1) == {300} and tones(out, 2) == {880} and st[2]["tags"].get("title") == "Camera 2 sound (its own)", str([s["tags"] for s in st]))
    close(w)
    w = make({"layout": core.LAYOUT_SIDE, "template": "own", "sound_tracks": True, **MIC, **OWN}, **second(clip))
    out = record(w, 3)
    check("4g joined, each sound also in its own track", [tones(out, t) for t in range(3)] == [{300, 880}, {300}, {880}], str([tones(out, t) for t in range(3)]))
    check("4g2 the microphone and the file have no holes", silence(out, 1) < 0.05 and silence(out, 2) < 0.1, f"{silence(out, 1)} {silence(out, 2)}")
    close(w)

    # picture and sound of a file stay together, also after it started again
    for name, cfg in (("alone", {"device": "File: beep.mp4", "res": "Original", "fps": "Original", "aud1": core.AUD_OWN, "xcams": "[]"}),
                      ("joined with a camera", {"layout": core.LAYOUT_SIDE, **OWN, **second(beep)})):
        w = make({"template": "beep", **cfg})
        out = record(w, 6)
        off, seen = flash_and_beep(out, half if "xcams" in cfg and cfg["xcams"] != "[]" else "crop=iw/4:ih/4")
        check(f"4h {name}: the sound of the file fits its picture at every repeat", len(off) >= 3 and all(abs(x) < 0.09 for x in off), f"{off} {seen}")
        print("     sound against picture, s:", [round(x, 3) for x in off])
        close(w)

    # ------------------------------------------------------------------ 5. another size and FPS
    for name, path, res, fps, want, part in (("original", clip, "Original", "Original", (320, 180, "25/1"), ""), ("bigger", clip, "640x480", "Original", (640, 480, "25/1"), "top"),
                                             ("FPS", clip, "Original", "50", (320, 180, "50/1"), ""), ("turned", phone, "640x480", "15", (640, 480, "15/1"), "side"),
                                             ("not square", flat, "Original", "Original", (384, 288, "30000/1001"), "")):
        w = make({"device": "File: " + path.name, "res": res, "fps": fps, "xcams": "[]", "template": "size"})
        out = record(w, 1.5)
        s = next(x for x in info(out)["streams"] if x["codec_type"] == "video")
        got = (s["width"], s["height"], s["r_frame_rate"])
        bar = {"": True, "top": max(video(out, "crop=iw:20:0:0")[5:] or b"\xff") < 20, "side": max(video(out, "crop=40:ih:0:0")[5:] or b"\xff") < 20}[part]
        check(f"5 {name}: the recording has the chosen size and FPS, black beside another shape", got == want and bar, f"{got} {bar} {w.log_lines[-3:]}")
        close(w)
    w = make({"layout": core.LAYOUT_SIDE, "save_sources": core.SAVE_FILES, "template": "s2"}, **second(clip, res="1280x720", fps="Original"))
    out = record(w, 1.5)
    s = info(out.with_name("s2_cam2.mp4"))["streams"][0]
    check("5b also for Camera 2", (s["width"], s["height"]) == (1280, 720), str(s.get("width")))
    close(w)


def background():
    """A video behind the cameras: it goes on when it starts again, in the preview and in recordings, and is not heard."""
    corner = "crop=iw/16:ih/16:0:0"
    for name, path, cfg in (("one camera", clip, {"xcams": "[]"}), ("two cameras", clip, {"xcams": json.dumps([{"on": True, "dev": "CamB", "res": "Auto", "fps": "Auto"}])}),
                            ("times that start at 5000 s", ts, {"xcams": json.dumps([{"on": True, "dev": "CamB", "res": "Auto", "fps": "Auto"}])})):
        w = make({"layout": core.LAYOUT_BG, "bg_image": str(path), "bg_size": "1280x720", "bg_margin": 10, "template": "bg", **MIC, **cfg})
        w.show_tab("preview")
        pv, seen = w.preview, []
        show = pv.show_frame
        pv.show_frame = lambda img, show=show, seen=seen: (seen.append((time.time(), img.pixelColor(8, 8).lightness())), show(img))[1]
        pv.get("btn_preview").click()
        pump(8, lambda: len(seen) > 2)
        del seen[:]
        pump(4.6)
        gaps = [b[0] - a[0] for a, b in zip(seen, seen[1:])] or [99]
        back = sum(b[1] < a[1] - 60 for a, b in zip(seen, seen[1:]))
        check(f"7a preview, {name}: the background moves and starts again", max(gaps) < 0.6 and back in (2, 3) and len({y for _t, y in seen}) > 12, f"gap {max(gaps):.2f} starts {back} {w.log_lines[-3:]}")
        w.engine._stop_preview()
        out = record(w, 6)
        jumps, still = loops(video(out, corner))
        dur, st = float(info(out)["format"]["duration"]), info(out)["streams"]
        check(f"7b recording, {name}: also there, without a hang", len(jumps) >= 2 and still <= 0.3 and all(abs(b - a - 2) < 0.2 for a, b in zip(jumps, jumps[1:])), f"{jumps} still {still}")
        check("7c the camera is in front, all the time", set(video(out, "crop=iw/16:ih/16:iw*5/16:ih/2")[5:]) <= set(range(118, 140)), str(sorted(set(video(out, "crop=iw/16:ih/16:iw*5/16:ih/2")[5:]))[:9]))
        check("7d complete, at the size that was chosen, only with the microphone", 5.5 < dur and abs(dur - w.took) < 1.2 and (st[0]["width"], st[0]["height"], st[0]["r_frame_rate"]) == (1280, 720, "30/1")
              and tones(out) == {300}, f"{dur} {w.took:.1f} {tones(out)}")
        close(w)
    w = make({"layout": core.LAYOUT_BG, "xcams": "[]"})
    old, pages_video.QFileDialog = pages_video.QFileDialog, type("D", (), {"getOpenFileName": staticmethod(lambda *a, **k: (str(phone), ""))})
    w.video.on_bg_browse()
    pages_video.QFileDialog = old
    check("7e a video of a phone, chosen in the window: its size as it is seen", w.cfg["bg_image"] == str(phone) and w.engine._bg_video() == (180, 320), str(w.engine._bg_video()))
    cmd = " ".join(w.engine.build_command(str(tmp / "o.mp4")))
    W, H = map(int, w.cfg["bg_size"].split("x"))
    check("7f it covers everything, cut above and below", f"scale={W}:{W * 16 // 9 // 2 * 2}" in cmd.replace(f"{W}:{W * 16 // 9 // 2 * 2 + 2}", f"{W}:{W * 16 // 9 // 2 * 2}") and f"crop={W}:{H}" in cmd, cmd)
    close(w)


def background_sound():
    """What is heard behind the background layout: nothing, the sound of the clip, or another file."""
    corner, BG = "crop=iw/16:ih/16:0:0", {"layout": core.LAYOUT_BG, "bg_size": "1280x720", "bg_margin": 10, "xcams": "[]"}
    CLIP, OTHER = {"bg_image": str(beep), "bg_audio": core.BG_AUDIO[1]}, {"bg_image": str(clip), "bg_audio": core.BG_AUDIO[2]}
    CAM2 = {"xcams": json.dumps([{"on": True, "dev": "CamB", "res": "Auto", "fps": "Auto"}])}
    pic = tmp / "pic.png"
    ff("-f", "lavfi", "-i", "color=blue:s=640x360", "-frames:v", 1, pic)

    # the fields: one setting, on the Layout page and on the Audio tab
    song = tmp / "tune.mp3"
    ff("-f", "lavfi", "-i", "sine=f=880:d=1.5:r=48000", "-c:a", "libmp3lame", song)
    core.save_custom_inputs([{"label": "Tune", "url": str(song)}, {"label": "Film", "url": str(clip)}, {"label": "Mute", "url": str(mute)}, {"label": "Net", "url": "http://host/x.mp3"}])
    w = make({**BG, "bg_image": str(beep)})
    v, au = w.video, w.audio
    box, note = au.get("cfg_bg_src"), au.get("lbl_bg_note")
    items = lambda cb: [cb.itemText(i) for i in range(cb.count())]
    usable = lambda: [n for n in ("cfg_bg_src", "cfg_bg_hear", "cfg_bg_gain", "cfg_bg_delay") if au.get(n).isEnabled()]
    check("12a no background audio by default, and nothing else to set", not w.cfg["bg_on"] and v.get("cb_bg_sound") is None and note.isHidden() and usable() == [] and "bg" not in w.engine.sounds_in_use())
    check("12b the files of Other Sources, audio first, and the sound of the background video", items(box) == ["Tune", "Film", "Mute", core.BG_CLIP], str(items(box)))
    check("12b2 an audio file is no camera", "Tune" not in [x for x, _p in core.list_extra_inputs()] and "Film" in [x for x, _p in core.list_extra_inputs()])
    au.get("cfg_bg_on").setChecked(True)
    check("12b3 Use takes the first one, like a microphone", w.cfg["bg_src"] == "Tune" == box.currentText() and len(usable()) == 4 and w.engine._bg_sound() == str(song), f"{w.cfg['bg_src']} {box.currentText()} {usable()}")
    box.setCurrentText(core.BG_CLIP)
    check("12b4 the sound of the background video", w.cfg["bg_src"] == core.BG_CLIP == box.currentText() and w.engine._bg_sound() == str(beep))
    for path, text in ((mute, "has no sound"), (pic, "is a picture"), ("", "No background video"), (tmp / "gone.mp4", "not found")):
        v.set_value("bg_image", str(path))
        check(f"12c it is said that it cannot be used: {text}", text in note.text() and not note.isHidden() and "bg" not in w.engine.sounds_in_use(), note.text())
    v.get("cfg_layout").setCurrentText(core.LAYOUT_SIDE)
    check("12c2 the sound of the background video only with its layout", "Background image" in au.get("lbl_bg_note").text() and "bg" not in w.engine.sounds_in_use(), au.get("lbl_bg_note").text())
    au.get("cfg_bg_src").setCurrentText("Tune")
    check("12d a file with every layout", au.get("lbl_bg_note").isHidden() and "bg" in w.engine.sounds_in_use() and str(song) in w.engine.build_command(str(tmp / "o.mp4")))
    au.get("cfg_bg_gain").setValue(60)
    au.get("cfg_bg_delay").setValue(400)
    au.get("cfg_bg_hear").setChecked(False)
    w.save_current()
    kept = json.loads(PRES.read_text())["presets"]["P"]
    check("12f it is saved", [kept[k] for k in ("bg_on", "bg_src", "bg_gain", "bg_delay", "bg_hear")] == [True, "Tune", 60, 400, False] and au.get("val_bg_gain").text() == "60%", str(kept))
    fx = w.effects
    fx.refresh()
    cb = fx.get("cb_fxmic")
    check("12f2 it can have effects of its own", cb.findText("Background audio – Tune") > 0, str(items(cb)))
    cb.setCurrentIndex(cb.findText("Background audio – Tune"))
    fx.fx_sound.add("volume")
    graph = " ".join(w.engine.build_command(str(tmp / "o.mp4")))
    stacks = core.mic_stacks(w.cfg["afx_mic"])
    check("12f3 they are its own, and in the recording", [bool(stacks[k]) for k in ("0", "bg")] == [False, True] and graph.count(core.fx_chain(core.AFX, stacks["bg"])) == 1, graph)
    fx.fx_sound.add("afftdn")
    learn = fx.fx_sound.grp.findChildren(q.QPushButton, "btn_fx_learn")[-1], fx.fx_sound.grp.findChildren(q.QLabel, "lbl_fx_learn")[-1]
    check("12f4 it has no sound test, and no noise can be learned from it", fx.get("grp_atest").isHidden() and not learn[0].isEnabled() and "only be learned from a microphone" in learn[1].text(), learn[1].text())
    fx.fx_sound.remove()
    v.get("cfg_aud1").setCurrentIndex(v.get("cfg_aud1").findData("Background audio"))
    check("12f5 and the Sound of a camera", w.cfg["aud1"] == "Background audio" and w.engine._camera_sound(0, w.engine.sounds_in_use()) == "bg", w.cfg["aud1"])
    au.get("cfg_bg_on").setChecked(False)
    check("12g not used: gone everywhere", "bg" not in w.engine.sounds_in_use() and not box.isEnabled() and w.cfg["aud1"] == "None" and cb.findText("Background audio – Tune") < 0 and str(song) not in w.engine.build_command(str(tmp / "o.mp4")))

    # renamed, and deleted
    au.get("cfg_bg_on").setChecked(True)
    src = w.sources
    src.notify, src.confirm = lambda *a: None, lambda *a: True
    used = lambda: {src.sources().topLevelItem(i).text(0): (src.sources().topLevelItem(i).text(1), src.sources().topLevelItem(i).text(4)) for i in range(src.sources().topLevelItemCount())}
    w.show_tab("sources")
    src.refresh_sources()
    check("12r the list tells the type and the use", used().get("Tune") == ("Audio file", "Background audio") and used()["Film"][0] == "Video file", str(used()))
    src.rename_source(str(song), "My tune")
    check("12s it follows a new name", w.cfg["bg_src"] == "My tune" == box.currentText() and w.cfg["bg_on"], w.cfg["bg_src"])
    check("12s2 an audio file cannot become a camera, or a camera an audio file", "no picture" in src.wrong_source(str(clip), str(song)) and "no picture" in src.wrong_source(str(song), str(clip)))
    src.refresh_sources(select=str(song))
    src.on_src_delete()
    check("12t deleted: not used any more, and it stays like that", (w.cfg["bg_on"], w.cfg["bg_src"]) == (False, "") and not au.get("cfg_bg_on").isChecked() and song.exists() and "My tune" not in items(box), f"{w.cfg['bg_on']} {w.cfg['bg_src']} {items(box)}")
    src.ask_audio = lambda *a: str(song)
    src.get("btn_addaudio").click()
    check("12u added again with its button", used().get("Audio: tune.mp3", ("",))[0] == "Audio file", str(used()))
    close(w)

    # presets from before v1.67.0
    old = {"bg_audio": core.BG_AUDIO[2], "bg_audio_file": str(song), "bg_gain": 70}
    core.save_custom_inputs([])
    w = make({**BG, **old})
    check("12v an old preset: its file is in Other Sources and in use", [x["url"] for x in core.load_custom_inputs()] == [str(song)] and w.cfg["bg_on"] and w.cfg["bg_src"] == "Audio: tune.mp3" and w.cfg["bg_gain"] == 70 and w.engine._bg_sound() == str(song), w.cfg["bg_src"])
    close(w)
    check("12v2 not with another layout, where it was not heard", core.old_background({**old, "layout": core.LAYOUT_SIDE})["bg_on"] is False and core.old_background({**old, "bg_on": True}) == {} == core.old_background({"bg_audio": core.BG_AUDIO[0]})
          and core.old_background({"layout": core.LAYOUT_BG, "bg_audio": core.BG_AUDIO[1]}) == {"bg_on": True, "bg_src": core.BG_CLIP})
    preset = {**old, "layout": core.LAYOUT_BG}
    core.save_custom_inputs([])
    check("12v3 one that is not loaded follows a deletion, and does not bring the file back", core.follow_source(preset, {"url:" + str(song)}, None) == ["bg"] and preset["bg_on"] is False and core.old_background(preset) == {}, str(preset))

    # with any layout, and without a picture
    core.save_custom_inputs([{"label": "Tune", "url": str(song)}])
    TUNE = {"layout": core.LAYOUT_SIDE, "xcams": "[]", "bg_on": True, "bg_src": "Tune"}
    w = make({**TUNE, **MIC, "sound_tracks": True, "template": "side"})
    out = record(w, 3)
    check("12w one camera, a microphone and a file, each in its track", tones(out, 0) == {300, 880} and tones(out, 1) == {300} and tones(out, 2) == {880}, f"{[tones(out, i) for i in range(3)]}")
    close(w)
    w = make({**TUNE, "audio": False, "bg_delay": 1500, "template": "late"})
    out = record(w, 4)
    a = audio(out)
    begins = next((i for i, x in enumerate(a) if abs(x) > 1000), 0) / (len(a) / float(info(out)["format"]["duration"]))
    check("12x its Delay", 1.2 < begins < 1.9, f"{begins:.2f}")
    close(w)
    for codec, name in (("AAC", "m4a"), ("FLAC", "flac")):
        w = make({**TUNE, **MIC, "cam1_on": False, "acodec": codec, "sound_tracks": True, "template": "only_" + name})
        out = record(w, 3)
        alone = out.with_name(out.stem + "_background" + out.suffix)
        check(f"12y only sound, {name}: the mix, and the file by itself", out.suffix == "." + name and tones(out) == {300, 880} and (tones(out, 2) if codec == "AAC" else tones(alone)) == {880}, f"{out} {tones(out)} {w.log_lines[-3:]}")
        close(w)
    core.save_custom_inputs([])

    # recordings
    for name, cfg, want in (("the clip and a microphone", {**CLIP, **MIC}, {300, 880}), ("only the clip", CLIP, {880}), ("the clip, two cameras and a microphone", {**CLIP, **CAM2, **MIC}, {300, 880})):
        w = make({**BG, "template": "clip", **cfg})
        out = record(w, 6)
        dur, st = float(info(out)["format"]["duration"]), info(out)["streams"]
        check(f"12h {name}: complete, one sound track", len(st) == 2 and abs(dur - w.took) < 1.2 and any("background audio: beep.mp4, volume 100%" in x for x in w.log_lines), f"{len(st)} {dur} {w.took:.1f}")
        if want == {880}:
            off, text = flash_and_beep(out, corner)
            check(f"12i {name}: it is heard when it is seen, every time", len(off) >= 3 and all(abs(x) < 0.09 for x in off), text)
            print("     heard after it is seen:", off)
        else:
            check(f"12i {name}: the microphone is there too", 300 in tones(out), str(tones(out)))
        close(w)

    loud = {}
    for kind, codec, gain in (("mp3", "libmp3lame", 100), ("ogg", "libvorbis", 100), ("flac", "flac", 100), ("wav", "pcm_s16le", 50), ("opus", "libopus", 100), ("m4a", "aac", 0)):
        song = tmp / f"it's a song.{kind}"
        ff("-f", "lavfi", "-i", "sine=f=880:d=1.5:r=48000", "-c:a", codec, song)
        w = make({**BG, **OTHER, "template": "song", "bg_audio_file": str(song), "bg_gain": gain})
        out = record(w, 4.5)
        a = audio(out)
        mid = a[8000:len(a) - 8000]
        loud[kind] = max(map(abs, mid), default=0)
        check(f"12j a file as {kind} is heard, again and again", (tones(out) == {880} and silence(out) < 0.12) if gain else loud[kind] < 40, f"{tones(out)} {silence(out)} {loud[kind]}")
        close(w)
    check("12k the volume", 0.42 < loud["wav"] / max(1, loud["flac"]) < 0.58, str(loud))
    w = make({**BG, "bg_image": str(pic), "bg_audio": core.BG_AUDIO[2], "bg_audio_file": str(tmp / "it's a song.mp3"), **MIC, "sound_tracks": True, "template": "tracks"})
    out = record(w, 3)
    check("12l behind a picture, and each sound in its own track", tones(out, 0) == {300, 880} and tones(out, 1) == {300} and tones(out, 2) == {880}, f"{[tones(out, i) for i in range(3)]}")
    close(w)
    w = make({**BG, **CLIP, "bg_audio": core.BG_AUDIO[0], **MIC, "template": "without"})
    out = record(w, 3)
    check("12m without it: only the microphone", tones(out) == {300}, str(tones(out)))
    close(w)


def background_part():
    """A part of the file as the background audio: "Start at", "End earlier by", the search for silence and the blend."""
    def full(path):
        """The sound at 48 kHz, one channel."""
        return array.array("h", subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-ac", "1", "-ar", "48000", "-f", "s16le", "-"], capture_output=True).stdout)

    def holes(a):
        """The silences of 5 ms or more, in ms, without the start and the end of the recording."""
        found, now = [], 0
        for x in a[24000:-24000]:
            if abs(x) < 60:
                now += 1
                continue
            found += [round(now / 48, 1)] if now >= 240 else []
            now = 0
        return found

    def click(a):
        """The largest sudden change: a tone that does not fit at the repeat has one."""
        a = a[24000:-24000]
        return max((abs(x - 2 * y + z) for x, y, z in zip(a, a[1:], a[2:])), default=99999)

    # 30 ms of silence, a tone (it does not end where it began), 0.2 s of silence in the middle, the tone again, 50 ms of silence
    wav, mp3, mute, plain = tmp / "gap's.wav", tmp / "gap.mp3", tmp / "mute.wav", tmp / "plain.wav"
    ff("-f", "lavfi", "-i", "sine=f=440.3:d=1.5:r=48000", "-af", "volume=4,volume=0:enable='between(t,0.6,0.8)',adelay=30:all=1,apad=pad_dur=0.05", "-ac", 2, wav)
    ff("-i", wav, "-b:a", "192k", mp3)
    ff("-f", "lavfi", "-i", "anullsrc=r=48000", "-t", 1, mute)
    ff("-f", "lavfi", "-i", "sine=f=440.3:d=1.5:r=48000", "-af", "volume=4", plain)
    pic = tmp / "no sound.png"
    ff("-f", "lavfi", "-i", "color=red:s=64x64", "-frames:v", 1, pic)
    before = wav.read_bytes()

    got = core.sound_ends(str(wav))
    check("14a silence at the two ends is found, to the millisecond, and not the one in the middle", abs(got.get("start", 9) - 0.030) <= 0.001 and abs(got.get("early", 9) - 0.050) <= 0.001, str(got))
    got = core.sound_ends(str(mp3))
    check("14b in an mp3 too", abs(got.get("start", 9) - 0.030) <= 0.003 and abs(got.get("early", 9) - 0.050) <= 0.003, str(got))
    check("14c no silence, only silence, no sound at all", core.sound_ends(str(plain)) == {"start": 0.0, "early": 0.0} and "only silence" in core.sound_ends(str(mute)).get("error", "")
          and "cannot be read" in core.sound_ends(str(pic)).get("error", "") and "error" in core.sound_ends(str(tmp / "gone.wav")), f"{core.sound_ends(str(plain))} {core.sound_ends(str(mute))} {core.sound_ends(str(pic))}")
    check("14d what can be played", core.part_of(str(wav), 0.03, 0.05) == (0.03, 0.05, "") and core.part_of(str(wav), 0.5, 0) == (0.5, 0, "") and core.part_of(str(wav), 1, 0.9)[:2] == (0, 0) and core.part_of(str(wav), 1, 0.9)[2]
          and core.part_of(str(wav), 5, 0)[2] and core.part_of(str(wav), 0, 1.5)[2])

    # as a sample of the user: a tone of 440 Hz between 20 ms of very faint noise. Cut anywhere, its waves do not fit.
    sample = tmp / "tone.wav"
    ff("-f", "lavfi", "-i", "aevalsrc='if(between(t,0.023,2.023375),0.0885*sin(2*PI*440*t)*min(1,min(t-0.023,2.023375-t)/0.002),0.0006*(2*random(0)-1))':d=2.043375:s=48000", sample)
    got = core.sound_ends(str(sample))
    check("14d2 faint noise at the ends is silence too", abs(got.get("start", 9) - 0.023) <= 0.002 and abs(got.get("early", 9) - 0.020) <= 0.002, str(got))

    def repeats(start, early, blend):
        """(the largest sudden change, the quietest 3 ms against the usual level) where the part is repeated."""
        job = core.sound_part(str(sample), start, early, blend)
        job["done"].wait(20)
        a = full(job["file"])
        a = a[-4800:] + a[:4800]
        loud = [max(map(abs, a[i:i + 150])) for i in range(0, len(a) - 150, 75)]
        return max(abs(x - 2 * y + z) for x, y, z in zip(a, a[1:], a[2:])), round(min(loud) / sorted(loud)[len(loud) // 2], 2)
    times = ((0.3, 0.143), (0.3, 0), (0.3, 0.2), (0.25, 0.333), (got["start"], got["early"]))
    plain_cut, blended = [repeats(*t, False) for t in times], [repeats(*t, True) for t in times]
    check("14d3 the blend finds where the waves fit: no click, and always as loud", all(c < 30 and q > 0.93 for c, q in blended) and max(c for c, _q in plain_cut) > 1000, f"{blended} {plain_cut}")
    hiss = array.array("h", [(x * 7919 % 20011) - 10000 for x in range(1, 481)])
    check("14d4 sounds that do not fit keep their end", core.best_end(hiss, array.array("h", [(x * 104729 % 20011) - 10000 for x in range(1, 2881)])) == (0, False) and core.best_end(hiss, hiss[:100]) == (0, False))

    # the Audio tab
    core.save_custom_inputs([{"label": "Gap", "url": str(wav)}, {"label": "Mp3", "url": str(mp3)}, {"label": "Mute", "url": str(mute)}])
    ONLY = {"cam1_on": False, "audio": False, "xcams": "[]", "bg_on": True, "bg_src": "Gap", "acodec": "FLAC"}
    w = make({**ONLY, "bg_on": False, "template": "ui"})
    au = w.audio
    au.folds["grp_bg_audio"].setChecked(True)
    names = ("cfg_bg_start", "cfg_bg_early", "cfg_bg_blend", "btn_bg_silence")
    usable = lambda: [n for n in names if au.get(n).isEnabled()]
    check("14e off: nothing to set, no blend, the whole file", usable() == [] and (w.cfg["bg_start"], w.cfg["bg_early"], w.cfg["bg_blend"]) == (0, 0, False) and au.get("cfg_bg_early").value() == 0, f"{usable()} {au.get('cfg_bg_early').text()}")
    au.get("cfg_bg_on").click()
    check("14f on", usable() == list(names) and au.get("btn_bg_silence").text() == "Find and skip any silence", str(usable()))
    au.get("btn_bg_silence").click()
    check("14g while it looks the button is off", not au.get("btn_bg_silence").isEnabled() and "Looking" in au.get("lbl_bg_found").text())
    pump(10, lambda: au._silence is None)
    check("14h the button fills in the two times and says what it skipped", abs(w.cfg["bg_start"] - 0.03) <= 0.001 and abs(w.cfg["bg_early"] - 0.05) <= 0.001 and au.get("cfg_bg_start").value() == w.cfg["bg_start"]
          and au.get("btn_bg_silence").isEnabled() and "30 ms at the beginning and 50 ms" in au.get("lbl_bg_found").text(), f"{w.cfg['bg_start']} {w.cfg['bg_early']} {au.get('lbl_bg_found').text()}")
    au.get("cfg_bg_early").setValue(1.5)
    check("14i nothing is left: a note, and the whole file is played", "whole file" in au.get("lbl_bg_note").text() and au.get("lbl_bg_found").isHidden() and w.engine._bg_played() == str(wav), au.get("lbl_bg_note").text())
    au.get("cfg_bg_early").setValue(0.4)
    check("14j a good one: no note", au.get("lbl_bg_note").isHidden() and w.engine._bg_played() != str(wav))
    w.save_current(quiet=True)
    kept = json.loads(Path(core.PRESET_DIR, w.preset + ".json").read_text()) if hasattr(core, "PRESET_DIR") else w.cfg
    check("14k it is saved", kept["bg_early"] == 0.4 and kept["bg_start"] == w.cfg["bg_start"] > 0, str({k: v for k, v in kept.items() if k.startswith("bg_")}))
    au.get("cfg_bg_src").setCurrentText("Mute")
    check("14l another file: the times begin again", (w.cfg["bg_start"], w.cfg["bg_early"]) == (0, 0) == (au.get("cfg_bg_start").value(), au.get("cfg_bg_early").value()))
    au.get("btn_bg_silence").click()
    pump(10, lambda: au._silence is None)
    check("14m a file with only silence", "only silence" in au.get("lbl_bg_found").text() and (w.cfg["bg_start"], w.cfg["bg_early"]) == (0, 0), au.get("lbl_bg_found").text())
    au.get("btn_bg_silence").click()
    au.get("cfg_bg_src").setCurrentText("Mp3")
    pump(10, lambda: au._silence is None)
    check("14n another file chosen while it looks: the answer is for the old one", (w.cfg["bg_start"], w.cfg["bg_early"]) == (0, 0) and not au.get("lbl_bg_found").text())
    w.cfg.update({"bg_src": core.BG_CLIP, "layout": core.LAYOUT_BG, "bg_image": str(beep), "bg_start": 1.0, "bg_blend": True})
    au.refresh()
    check("14o the sound of the background video stays with its picture", usable() == [] and w.engine._bg_played() == str(beep), str(usable()))
    close(w)

    # the same command as before for a file without these settings
    w = make({**ONLY, "template": "same"})
    check("14p without them the file itself is played", w.engine._bg_part() is None and w.engine._bg_played() == str(wav))
    close(w)

    # recordings: only sound, in FLAC (nothing is lost)
    CUT = {"bg_start": 0.03, "bg_early": 0.05}
    sounds = {}
    for name, cfg in (("whole", {}), ("cut", CUT), ("blend", {**CUT, "bg_blend": True}), ("mp3", {**CUT, "bg_src": "Mp3"}), ("part", {"bg_start": 0.1, "bg_early": 1.03, "bg_blend": True})):
        w = make({**ONLY, **cfg, "template": "p_" + name})
        out = record(w, 5)
        sounds[name] = full(out)
        said = [x for x in w.log_lines if "background audio:" in x]
        if name == "blend":
            check("14q the log tells the part", any("without its first 0.030 s and its last 0.050 s, its end blended into its start" in x for x in said), str(said))
        check(f"14r {name}: complete", abs(len(sounds[name]) / 48000 - w.took) < 1.2, f"{len(sounds[name]) / 48000:.2f} {w.took:.2f} {w.log_lines[-3:]}")
        close(w)
    middle = max(holes(full(wav)))               # (ffmpeg makes it a little shorter than asked)
    whole, cut, mp = (holes(sounds[k]) for k in ("whole", "cut", "mp3"))
    check("14s the whole file: silence in the middle and at the repeat", middle > 180 and any(abs(x - 80) < 2 for x in whole) and any(abs(x - middle) < 1 for x in whole), f"{whole} {middle}")
    check("14t the part: only the silence in the middle is left", len(cut) > 1 < len(mp) and all(abs(x - middle) < 1 for x in cut) and all(abs(x - middle) < 3 for x in mp), f"{cut} {mp} {middle}")
    part = sounds["part"]
    check("14u a part with the blend: no silence and no click, all the time", not holes(part) and click(part) < 250, f"{holes(part)} {click(part)}")
    w = make({**ONLY, "bg_start": 0.1, "bg_early": 1.03, "template": "p_click"})
    there = click(full(record(w, 4)))
    close(w)
    check("14v without the blend there is the click", there > 3000, str(there))
    check("14w the file of the person is as it was", wav.read_bytes() == before)

    # with a picture, and heard with the preview
    w = make({**ONLY, "cam1_on": True, "bg_start": 0.1, "bg_early": 1.03, "bg_blend": True, "template": "pic"})
    out = record(w, 4)
    a = full(out)
    check("14x with a camera", len(info(out)["streams"]) == 2 and not holes(a), f"{holes(a)}")
    close(w)
    played = []
    real, core.play_file = core.play_file, lambda path, *a, **k: played.append(path)
    w = make({**ONLY, "cam1_on": True, "listen": True, "template": "hear"})
    w.show_tab("preview")
    w.preview.get("btn_preview").click()
    pump(8, lambda: played)
    w.audio.get("cfg_bg_start").setValue(0.03)
    pump(10, lambda: len(played) > 1)
    check("14y the running preview follows, and plays the part", played[:1] == [str(wav)] and len(played) == 2 and played[1].endswith(".flac"), str(played))
    close(w)
    core.play_file = real

    # a part that takes long to make: the recording starts when it is there, and once
    slow, core._make_part = core._make_part, lambda *a, real=core._make_part: (time.sleep(1.5), real(*a))
    w = make({**ONLY, "bg_start": 0.2, "template": "slow"})
    t0 = time.time()
    w.controls.get("btn_start").click()
    w.controls.get("btn_start").click()
    quick = time.time() - t0
    check("14z the window is not held up", quick < 1 and w.engine.proc is None and pump(10, lambda: w.engine.rec_begun) and time.time() - t0 > 1.4, f"{quick:.2f}")
    w.engine.stop()
    pump(20, lambda: w.engine.proc is None and not w.engine.fixing)
    close(w)
    core._make_part = lambda job, *a: (job.update(error="no room"), job["done"].set())
    w = make({**ONLY, "bg_start": 0.25, "template": "fails"})
    check("14z2 it cannot be made: the whole file, and the log says so", w.engine._bg_played() == str(wav) and any("no room" in x for x in w.log_lines), str(w.log_lines[-2:]))
    close(w)
    core._make_part = slow
    for n in range(8):
        core.sound_part(str(wav), 0.3 + n / 100, 0, False)["done"].wait(10)
    check("14z3 the files of old parts are removed", len(os.listdir(core._parts_dir[0])) <= 5, str(os.listdir(core._parts_dir[0])))
    core._clear_parts()
    check("14z4 and all of them at the end", not os.path.exists(core._parts_dir[0]))
    core.save_custom_inputs([])


def background_listening():
    """The background audio is played with the preview and during a recording."""
    BG = {"layout": core.LAYOUT_BG, "bg_size": "1280x720", "bg_margin": 10, "xcams": "[]"}
    CLIP, OTHER = {"bg_image": str(beep), "bg_audio": core.BG_AUDIO[1]}, {"bg_image": str(clip), "bg_audio": core.BG_AUDIO[2]}
    CAM2 = {"xcams": json.dumps([{"on": True, "dev": "CamB", "res": "Auto", "fps": "Auto"}])}
    heard = []

    class Player:
        def __init__(self):
            self.stdin, self.data, self.busy, self.late = self, [], 0, []      # busy: until when it plays; late: (time, seconds without sound)
            heard.append(self)

        def write(self, data):
            self.data.append((time.time(), max(map(abs, array.array("h", data)), default=0)))
            self.late.append((time.time(), time.time() - self.busy))
            self.busy = max(self.busy, time.time() - 0.05) + len(data) / 192000      # (a real one has 60 ms of sound waiting, see audio_stream)
            time.sleep(max(0, self.busy - time.time()))

        poll = kill = terminate = close = flush = wait = lambda self, *a, **k: None

    core.audio_stream = lambda device, rate: Player()
    x = array.array("h", [-32768, -1000, 0, 1000, 32767]).tobytes()
    check("12q another volume", [list(array.array("h", core.louder(x, n))) for n in (20, 200)] in (
        [[-6554, -200, 0, 200, 6553], [-32768, -2000, 0, 2000, 32767]], [[-6554, -200, 0, 200, 6554], [-32768, -2000, 0, 2000, 32767]]))
    for name, cfg in (("the clip", CLIP), ("another file", {**OTHER, "bg_audio_file": str(beep)}), ("another file, two cameras", {**OTHER, **CAM2, "bg_audio_file": str(beep)})):
        for rec in (False, True):
            del heard[:]
            w = make({**BG, **cfg, "listen": True, "listen_rec": rec, "bg_gain": 50, "template": "listen"})
            w.show_tab("preview")
            pv, seen = w.preview, []
            show = pv.show_frame
            pv.show_frame = lambda img, show=show, seen=seen: (seen.append(time.time()), show(img))[1]
            (w.controls.get("btn_start") if rec else pv.get("btn_preview")).click()
            pump(6, lambda: heard and max((x for _t, x in heard[0].data), default=0) > 2000)
            pump(3)
            loudest = max((x for _t, x in heard[0].data), default=0) if heard else 0
            beeps = [b[0] for a, b in zip(heard[0].data, heard[0].data[1:]) if b[1] > 1500 >= a[1]] if heard else []
            check(f"12n {name}, {'recording' if rec else 'preview'}: it is heard, at its volume and pace", 9000 < loudest < 16000 and len(beeps) >= 2 and all(1.7 < b - a < 2.3 for a, b in zip(beeps, beeps[1:])) and w.engine._photo is not None,
                  f"{loudest} {[round(b - a, 2) for a, b in zip(beeps, beeps[1:])]} {w.log_lines[-2:]}")
            gap = max([b - a for a, b in zip(seen[3:], seen[4:])] or [99])
            check(f"12o {name}, {'recording' if rec else 'preview'}: the picture stays smooth", len(seen) > 25 and gap < 0.5, f"{len(seen)} {gap:.2f}")
            if heard:                            # ffmpeg can do nothing for a moment, as on a computer with much to do
                p, t0 = w.engine.proc or w.engine.preview_proc, time.time()
                os.kill(p.pid, signal.SIGSTOP)
                time.sleep(0.3)
                os.kill(p.pid, signal.SIGCONT)
                pump(2.5)
                late = max([b for t, b in heard[0].late if t > t0] or [9])
                lost = [x.dropped for x in w.engine._players]
                check(f"12p {name}, {'recording' if rec else 'preview'}: {'nothing is left out' if cfg is CLIP else 'the sound goes on'} while ffmpeg is held up", (late < 0.1 or cfg is CLIP) and lost == [0], f"{late:.2f} {lost}")
            if heard and cfg is not CLIP:
                w.audio.get("cfg_bg_hear").setChecked(False)
                pump(1.2)
                n = len(heard[-1].data)
                pump(2.2)
                quiet = max((x for _t, x in heard[-1].data[n:]), default=0)
                w.audio.get("cfg_bg_hear").setChecked(True)
                pump(3)
                check(f"12p2 {name}, {'recording' if rec else 'preview'}: \"Allow preview\" works at once", quiet == 0 and max((x for _t, x in heard[-1].data[n + 20:]), default=0) > 9000, f"{quiet} {len(heard)}")
            if rec:
                w.engine.stop()
                pump(20, lambda: w.engine.proc is None and not w.engine.fixing)
            close(w)


def live_camera():
    """A live camera (HLS) that sends 2 seconds at once, every 2 seconds, with a flash and a beep in each."""
    hls, began, wait = tmp / "hls", [], [0]
    hls.mkdir()
    ff("-f", "lavfi", "-i", "color=black:s=320x180:r=25:d=60,format=yuv420p,geq=lum='if(between(mod(T,2),0.5,0.7),235,16)':cb=128:cr=128", "-f", "lavfi", "-i",
       "aevalsrc='if(between(mod(t,2),0.5,0.7),0.8*sin(2*PI*880*t),0)':d=60:s=48000", *V, "-force_key_frames", "expr:gte(t,n_forced*2)", "-c:a", "aac", "-f", "hls", "-hls_time", 2, "-hls_list_size", 0, hls / "all.m3u8")
    head, *parts = (hls / "all.m3u8").read_text().replace("#EXT-X-ENDLIST", "").split("#EXTINF")

    class Web(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **k):
            super().__init__(*a, directory=str(hls), **k)

        def do_GET(self):
            if not self.path.startswith("/live"):
                return super().do_GET()
            if not began:
                time.sleep(wait[0])
            began[:] = began or [time.time()]
            data = (head + "".join("#EXTINF" + x for x in parts[:4 + int((time.time() - began[0]) / 2)])).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/vnd.apple.mpegurl")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass

    web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Web)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{web.server_port}/live.m3u8"
    core.save_custom_inputs(core.load_custom_inputs() + [{"label": "Live", "url": url}])
    return web, url, began, wait


def network():
    web, url, began, wait = live_camera()
    one = {"device": "Live", "res": "Original", "fps": "Original", "aud1": core.AUD_OWN, "xcams": "[]"}
    two = {"layout": core.LAYOUT_SIDE, "aud2": core.AUD_OWN, "xcams": json.dumps([{"on": True, "dev": "Live", "res": "Original", "fps": "Original"}])}
    half = "crop=iw/4:ih/4:iw*5/8:ih*3/8"
    core.media_info("url:" + url)

    for name, cfg in (("alone", one), ("beside a camera", two)):
        began.clear()
        w = make({"box_s1": "None", "box_s2": "None", **cfg})
        w.show_tab("preview")
        pv, seen = w.preview, []
        show = pv.show_frame
        pv.show_frame = lambda img, show=show, seen=seen: (seen.append((time.time(), img.pixelColor(img.width() * 3 // 4, img.height() // 2).lightness())), show(img))[1]
        pv.get("btn_preview").click()
        pump(12, lambda: len(seen) > 2)
        pump(8)
        flash = [b[0] for a, b in zip(seen, seen[1:]) if b[1] > 120 >= a[1]]
        gaps, every = [b[0] - a[0] for a, b in zip(seen, seen[1:])] or [99], [b - a for a, b in zip(flash, flash[1:])]
        check(f"8a preview {name}: at its own pace, not in bursts", max(gaps[5:]) < 0.5 and len(every) >= 2 and all(abs(x - 2) < 0.3 for x in every), f"gap {max(gaps):.2f} flashes {[round(x, 2) for x in every]}")
        print(f"     preview {name}: longest gap {max(gaps[5:]):.2f} s, flashes every {[round(x, 2) for x in every]} s (2 is right)")
        close(w)

    for name, cfg, late in (("alone", one, 0), ("beside a camera", two, 0), ("beside a camera, sound 300 ms later", {**two, "sdelay2": 300}, 0.3), ("beside a camera, sound 200 ms earlier", {**two, "sdelay2": -200}, -0.2),
                            ("alone, sound 300 ms later", {**one, "sdelay1": 300}, 0.3),
                            ("beside a camera, all sounds 200 ms later", {**two, "audio_delay": 200}, 0.2), ("alone, all 200 ms earlier and this one 100 later", {**one, "audio_delay": -200, "sdelay1": 100}, -0.1)):
        began.clear()
        w = make({"template": "net", **cfg})
        out = record(w, 7)
        off, seen = flash_and_beep(out, half if "layout" in cfg else "crop=iw/4:ih/4")
        full = [x for x in off if abs(x - late) < 0.09]
        check(f"8b recording {name}: the sound is where it should be", len(full) >= 2 and len(off) - len(full) <= (1 if late else 0), f"{off} {seen}")
        print(f"     recording {name}: sound against picture {off} s")
        close(w)
    wait[0] = 2.5                                # a camera that takes long to answer
    began.clear()
    w = make({"template": "slow", **two})
    out = record(w, 7)
    length = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(out)], capture_output=True, text=True).stdout)
    check("8f a camera that opens late: the recording is not behind when it ends", length > 6.5, f"{length} of {w.took:.1f}")
    check("8g and Stop adds nothing", not w.engine._stop_extra and not w.engine._stop_waited and not any("behind" in x for x in w.log_lines), f"{w.took:.1f} {[x for x in w.log_lines if 'behind' in x]}")
    check("8h it comes through a feed, which keeps the pace itself", any(str(a).startswith(core.FEED) for a in w.cmds[-1]) and "-re" not in w.cmds[-1])
    print(f"     a camera that opens after 2.5 s: {length:.1f} s in the file of {w.took:.1f} s")
    off, _seen = flash_and_beep(out, half)
    check("8i with its sound in place", len(off) >= 2 and all(abs(x) < 0.09 for x in off[1:]), str(off))
    close(w)
    wait[0] = 0
    w = make({**one, "xcams": json.dumps([{"on": True, "dev": "CamB", "res": "Auto", "fps": "Auto"}])})
    v = w.video
    check("8c the sound delay is only for a source with its own sound", v.get("cfg_sdelay1").isEnabled() and not v.get("cfg_sdelay2").isEnabled())
    v.get("cfg_aud1").setCurrentText("None")
    check("8d and off without it", not v.get("cfg_sdelay1").isEnabled())
    v.get("cfg_sdelay1").setValue(-150)
    check("8e it is saved", (w.save_current(), json.loads(PRES.read_text())["presets"]["P"]["sdelay1"])[1] == -150)
    close(w)
    web.shutdown()


def alive():
    """The ffmpeg programs that still read one of the sources of this test (not those of another test that runs beside it)."""
    ours = [str(tmp).encode()] + [x["url"].encode() for x in core.load_custom_inputs()]
    out = []
    for p in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            words = p.read_bytes().split(b"\0")
        except OSError:
            continue
        if words[0].endswith(b"ffmpeg") and any(o in x for o in ours for x in words):
            out.append(b" ".join(words).decode())
    return out


def record_paused(w, before, paused, then, n=2):
    """Start, wait, pause Camera n with its button, resume, wait, stop. Returns the file."""
    e, b = w.engine, w.preview.get(f"btn_pause{n}")
    w.controls.get("btn_start").click()
    pump(10, lambda: e.proc is not None and b.isEnabled())
    t0 = time.time()
    pump(before)
    b.click()
    pump(paused)
    b.click()
    pump(then)
    e.stop()
    pump(20, lambda: e.proc is None and not e.fixing)
    w.took = time.time() - t0
    return Path(e.out_path)


def quiet(path, track=0):
    """The silences of more than 0.3 s in a sound track: (start, length)."""
    a, out, begin = audio(path, track), [], None
    for i in range(0, len(a) + 80, 80):
        if i < len(a) and max(map(abs, a[i:i + 80]), default=0) < 200:
            begin = i if begin is None else begin
        elif begin is not None:
            if i - begin > 2400:
                out.append((begin / 8000, (i - begin) / 8000))
            begin = None
    return out


def stills(ys):
    """The parts of more than 0.5 s without a change: (start, length, brightness after minus before)."""
    out, k = [], 0
    for i in range(1, len(ys) + 1):
        if i == len(ys) or abs(ys[i] - ys[k]) > 1:
            if i - k > 12:
                out.append((k / 25, (i - k) / 25, ys[min(i + 2, len(ys) - 1)] - ys[k]))
            k = i
    return out


def pausing():
    """A video file waits while it is paused, a network camera is live again afterwards."""
    half, OWN = "crop=iw/4:ih/4:iw*5/8:ih*3/8", {"aud2": core.AUD_OWN, "box_s1": "None", "box_s2": "None"}
    LONG = "color=black:s=320x180:r=25:d=20,format=yuv420p,geq=lum='20+N':cb=128:cr=128"
    slow = tmp / "slow.mp4"                       # 20 s that get brighter by 25 per second for 8 s, with a tone
    ff("-f", "lavfi", "-i", LONG.replace("20+N", "min(20+N\\,230)"), "-f", "lavfi", "-i", "sine=f=880:d=20", *V, "-c:a", "aac", slow)
    core.save_custom_inputs(core.load_custom_inputs() + [{"label": "File: slow.mp4", "url": str(slow)}])

    # ---- the buttons and the preview
    w = make({"layout": core.LAYOUT_SIDE, **OWN}, **second(slow))
    w.show_tab("preview")
    pv, e, seen = w.preview, w.engine, []
    b = pv.get("btn_pause2")
    check("10a a button only for the file, off while nothing runs", b.isVisible() and not b.isEnabled() and not any(pv.get(f"btn_pause{n}").isVisible() for n in (1, 3, 4)))
    show = pv.show_frame
    pv.show_frame = lambda img: (seen.append((time.time(), img.pixelColor(img.width() * 3 // 4, img.height() // 2).lightness())), show(img))[1]
    pv.get("btn_preview").click()
    check("10b on with the preview", pump(8, lambda: len(seen) > 30 and b.isEnabled()) and b.text() == "⏸ Pause", b.text())
    b.click()
    check("10c it says what it does next", b.text() == "▶ Resume", b.text())
    pump(0.6)
    k = len(seen)
    pump(2)
    still = seen[k:]
    b.click()
    pump(1.5)
    after = seen[k + len(still):]
    check("10d the picture stands still, and the preview goes on", len(still) > 40 and max(y for _t, y in still) - min(y for _t, y in still) <= 2, str(still[:3] + still[-3:]))
    check("10e then it goes on from the same point", max(y for _t, y in after[:3]) - still[-1][1] < 15 and after[-1][1] > still[-1][1] + 20, f"{still[-1]} {after[:3]} {after[-1]}")
    b.click()
    pv.get("btn_preview").click()
    check("10f off again with the preview, and not paused the next time", pump(3, lambda: not b.isEnabled()) and b.text() == "⏸ Pause")
    check("10g nothing is left running", pump(3, lambda: not alive()), str(alive()))

    # ---- a file in a recording
    out = None
    close(w)
    w = make({"layout": core.LAYOUT_SIDE, "template": "paused", "sound_tracks": True, **MIC, **OWN}, **second(slow))
    out = record_paused(w, 2, 2, 2)
    dur, st, q2 = float(info(out)["format"]["duration"]), stills(video(out, half)), quiet(out, 2)
    st = [x for x in st if x[0] > 0.8]
    check("10h recording: the file stands still for 2 s and goes on from there", len(st) == 1 and abs(st[0][1] - 2) < 0.3 and st[0][2] < 12, str(st))
    q2 = [x for x in q2 if x[0] > 0.8]
    check("10i and is not heard then", len(q2) == 1 and abs(q2[0][1] - 2) < 0.3 and st and abs(q2[0][0] - st[0][0]) < 0.15, f"{q2} {st}")
    check("10j the microphone goes on", not [x for x in quiet(out, 1) if x[0] > 0.8], str(quiet(out, 1)))
    check("10k it is complete", abs(dur - w.took) < 1.2, f"{dur} {w.took:.1f}")
    check("10l the log says when", sum(" paused at 0:0" in x or " goes on at 0:0" in x for x in w.log_lines) == 2, str(w.log_lines[-6:]))
    check("10m nothing is left running", pump(3, lambda: not alive()), str(alive()))
    close(w)
    w = make({"layout": core.LAYOUT_SIDE, "template": "beeps", **OWN}, **second(beep))
    out = record_paused(w, 2.8, 1.3, 5)
    off, seen = flash_and_beep(out, half)
    check("10n picture and sound of the file stay together", len(off) >= 3 and all(abs(x) < 0.09 for x in off), f"{off} {seen}")
    print("     sound against picture with a pause, s:", off)
    close(w)

    # ---- a network camera
    web, url, began, _wait = live_camera()
    core.save_custom_inputs(core.load_custom_inputs() + [{"label": "Live", "url": url}])
    core.media_info("url:" + url)
    began.clear()
    w = make({"layout": core.LAYOUT_SIDE, "template": "live", **OWN, "xcams": json.dumps([{"on": True, "dev": "Live", "res": "Original", "fps": "Original"}])})
    out = record_paused(w, 3.3, 3, 6)
    off, seen = flash_and_beep(out, half)
    light = [i / 25 for i, (x, y) in enumerate(zip(video(out, half)[:-1], video(out, half)[1:])) if y > 120 >= x]
    grid = [abs((x - light[-1] + 1) % 2 - 1) for x in light]
    full = [x for x in off if abs(x) < 0.09]
    check("10o a network camera is live again: its flashes are where they would be without the pause", len(light) >= 3 and max(grid) < 0.12 and any(b - a > 3 for a, b in zip(light, light[1:])), f"{light}")
    check("10p with its sound in place", len(full) >= len(off) - 1 and len(full) >= 3, f"{off} {seen}")
    close(w)
    web.shutdown()

    # ---- a network camera that goes away and comes back
    up, feeders = [True], []

    class Cam(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if not up[0]:
                return self.send_error(503)
            self.send_response(200)
            self.end_headers()
            p = subprocess.Popen(["ffmpeg", "-v", "error", "-nostdin", "-re", "-i", str(slow), "-c", "copy", "-f", "mpegts", "-"], stdout=subprocess.PIPE)
            feeders.append(p)
            try:
                while data := p.stdout.read1(4096):
                    self.wfile.write(data)
            except OSError:
                pass
            p.kill()

        def log_message(self, *a):
            pass

    web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Cam)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{web.server_port}/cam.ts"
    core.save_custom_inputs(core.load_custom_inputs() + [{"label": "Cam", "url": url}])
    core.media_info("url:" + url)
    w = make({"layout": core.LAYOUT_SIDE, "template": "gone", **MIC, **OWN, "xcams": json.dumps([{"on": True, "dev": "Cam", "res": "Original", "fps": "Original"}])})
    e = w.engine
    t0 = time.time()                             # (the microphone is in the file while the network camera is still opening)
    w.controls.get("btn_start").click()
    pump(10, lambda: e.rec_begun)
    pump(6)
    up[0] = False
    for p in feeders:
        p.kill()
    pump(4)
    up[0] = True
    pump(8)
    e.stop()
    pump(20, lambda: e.proc is None and not e.fixing)
    took, out = time.time() - t0, Path(e.out_path)
    dur, ys = float(info(out)["format"]["duration"]), video(out, half)
    check("10q a network camera that goes away does not end the recording", abs(dur - took) < 1.2, f"{dur} {took:.1f}")
    check("10r its last picture stays, and it comes back by itself", any(ln > 2 for _t, ln, _d in stills(ys)) and ys[-1] != ys[len(ys) * 6 // 10] and ys[len(ys) // 2] > 40, str(stills(ys)))
    check("10s the log says both", any("its last picture stays" in x for x in w.log_lines) and any("is back" in x for x in w.log_lines), str(w.log_lines[-8:]))
    close(w)
    up[0] = False                                 # and one that is not there at all when the recording starts
    core.SourceFeed.WAIT = 3
    w = make({"layout": core.LAYOUT_SIDE, "template": "none", **MIC, **OWN, "xcams": json.dumps([{"on": True, "dev": "Cam", "res": "Original", "fps": "Original"}])})
    out = record(w, 5)
    left = video(out, "crop=iw/4:ih/4:iw/8:ih*3/8")
    check("10t one that does not answer is black, the others are recorded", len(left) > 75 and 100 < left[-1] < 150 and video(out, half)[-1] < 20 and any("no picture yet" in x for x in w.log_lines),
          f"{len(left)} {w.log_lines[-6:]}")
    check("10u nothing is left running", pump(3, lambda: not [x for x in alive() if "-re" not in x.split()]), str(alive()))
    close(w)
    web.shutdown()


def keeping():
    """A network camera that goes on from where it was paused, and is behind from then on."""
    # ---- what is kept
    T = core.Tape
    big = T.PART, T.MEMORY, T.MOST
    T.PART, T.MEMORY, T.MOST = 50000, 20000, 400000
    t, data, got = T(), os.urandom(300000), b""
    ok = all([t.add(data[k:k + 7001]) for k in range(0, 200000, 7001)])
    while len(got) < 120000:
        got += t.take(9000)
    ok = ok and all([t.add(data[k:k + 7001]) for k in range(203029, 300000, 7001)])
    files = len(t.parts)
    t.end()
    while part := t.take():
        got += part
    check("11a what comes out of a tape is what went in, from several files that are gone afterwards", ok and got == data and 2 <= files <= 5 and not t.parts, f"{ok} {len(got)} {files}")
    t = T()
    check("11b it says when it is full", [t.add(bytes(150000)) for _ in range(3)] == [True, True, False])
    t.close()
    check("11c closed: nothing more, and nobody waits", t.take() == b"" and not t.parts)
    T.PART, T.MEMORY, T.MOST = big

    # ---- a camera that gets brighter by 6 per second from the moment when it is opened, with a tone
    half, up, feeders = "crop=iw/4:ih/4:iw*5/8:ih*3/8", [True], []
    ramp = tmp / "ramp.mp4"
    ff("-f", "lavfi", "-i", "color=black:s=320x180:r=25:d=34,format=yuv420p,geq=lum='20+N/4':cb=128:cr=128", "-f", "lavfi", "-i", "sine=f=880:d=34", *V, "-g", 25, "-c:a", "aac", ramp)
    core.save_custom_inputs(core.load_custom_inputs() + [{"label": "File: ramp.mp4", "url": str(ramp)}])

    class Cam(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if not up[0]:
                return self.send_error(503)
            self.send_response(200)
            self.end_headers()
            p = subprocess.Popen(["ffmpeg", "-v", "error", "-nostdin", "-re", "-i", str(ramp), "-c", "copy", "-f", "mpegts", "-"], stdout=subprocess.PIPE)
            feeders.append(p)
            try:
                while data := p.stdout.read1(4096):
                    self.wfile.write(data)
            except OSError:
                pass
            p.kill()

        def log_message(self, *a):
            pass

    web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Cam)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{web.server_port}/cam.ts"
    core.save_custom_inputs(core.load_custom_inputs() + [{"label": "Cam", "url": url}])
    core.media_info("url:" + url)
    one = {"layout": core.LAYOUT_SIDE, "aud2": core.AUD_OWN, "aud3": "None", "box_s1": "None", "box_s2": "None"}
    cams = lambda *names: json.dumps([{"on": True, "dev": x, "res": "Original", "fps": "Original"} for x in names])
    left = lambda: [x for x in alive() if "-re" not in x.split()]

    # ---- the preview
    w = make({**one, "box_s3": "None", "xcams": cams("Cam", "File: ramp.mp4")})
    w.show_tab("preview")
    pv, e, seen = w.preview, w.engine, []
    pause, live, says = pv.get("btn_pause2"), pv.get("btn_live2"), lambda: pv.get("lbl_feed2").text()
    check("11d off by default: no button for live", not w.cfg["keep2"] and not live.isVisible() and pause.isVisible())
    check("11e the menu is there before the preview runs, only for the network camera", pause.isEnabled() and pause.property("half") and pause.menu() is not None
          and pv.get("btn_pause3").menu() is None and not pv.get("btn_pause3").isEnabled() and pv.get("btn_pause3").width() == pause.width())
    pause.click()
    check("11f the button itself does nothing then", pause.text() == "⏸ Pause" and says() == "Not playing: Cam")
    show = pv.show_frame
    pv.show_frame = lambda img: (seen.append(img.pixelColor(img.width() // 2, img.height() // 2).lightness()), show(img))[1]
    pv.get("btn_preview").click()
    pump(12, lambda: e.feed_of(1) is not None and len(seen) > 5 and seen[-1] > seen[0] + 2)
    act, before = pause.menu().actions()[0], e.preview_proc
    act.trigger()
    check("11g the choice: the camera is opened again, the preview goes on", w.cfg["keep2"] is True and act.isChecked() and live.isVisible() and not live.isEnabled()
          and pump(3, lambda: e.feed_of(1).cam is not None) and e.preview_proc is before)
    top = seen[-1]
    check("11h its picture comes, from its start", pump(12, lambda: seen[-1] < top - 1) and pump(3, lambda: seen[-1] > 24), f"{top} {seen[-3:]}")
    pause.click()
    pump(0.5)
    still = seen[-1]
    check("11i it says how far behind it is", pump(4, lambda: says() == "Paused: Cam (0:02 behind)") and live.isEnabled() and pause.text() == "▶ Resume", says())
    check("11j the picture stands still", abs(seen[-1] - still) <= 1)
    pause.click()
    pump(0.25)
    check("11k it goes on from the same point", abs(seen[-1] - still) <= 4, f"{still} {seen[-1]}")
    pump(1.5)
    check("11l and stays behind", says() == "Playing: Cam (0:02 behind)" and seen[-1] >= still + 5 and live.isEnabled(), f"{says()} {still} {seen[-1]}")
    top = seen[-1]
    live.click()
    check("11m back to live: it is opened again", pump(12, lambda: seen[-1] < top - 3) and says() == "Playing: Cam" and not live.isEnabled(), f"{says()} {top} {seen[-1]}")
    pause.click()
    pump(1.3)
    live.click()
    check("11n also while it is paused: it plays", says() == "Playing: Cam" and pause.text() == "⏸ Pause" and pump(2, lambda: e.feed_of(1).behind == 0), says())
    pv.get("btn_preview").click()
    check("11o nothing is left running", pump(4, lambda: not left()), str(alive()))
    w.save_current()
    check("11p saved in the preset", json.loads(PRES.read_text())["presets"]["P"]["keep2"] is True)
    close(w)

    # ---- a recording
    w = make({**one, "keep2": True, "template": "keeps", "xcams": cams("Cam")})
    out = record_paused(w, 8, 3, 4)          # (the camera needs about 5 seconds to answer)
    ys = video(out, half)
    long = [x for x in stills(ys) if x[1] > 2.4 and x[0] > 5.5]
    check("11q a recording: the picture stands still for the pause, and goes on from there", len(long) == 1 and 2.4 < long[0][1] < 3.8 and long[0][2] <= 3, str(stills(ys)))
    hush = [x for x in quiet(out) if x[1] > 2 and x[0] > 5.5]
    check("11r so does its sound", long and len(hush) == 1 and abs(hush[0][1] - 3) < 0.5 and abs(hush[0][0] - long[0][0]) < 0.5, f"{quiet(out)} {long}")
    check("11s the log says when, and how far behind it was at the end", any("goes on at" in x and "0:03 behind live" in x for x in w.log_lines) and any("was 0:03 behind live at the end" in x for x in w.log_lines), str(w.log_lines[-8:]))
    close(w)

    # ---- the camera goes away during the pause; and there is no more room
    lines = []
    f = core.SourceFeed(core.feed_name(url, "320x180", "25"), lines.append, True)
    f.link.close()
    sent, f.link = [], SimpleNamespace(open=lambda *a: io.BytesIO(), close=lambda: None)
    f._send = lambda d: sent.append(d[len(d) // 3]) if len(d) == f.size else None
    f.start(time.time())
    pump(12, lambda: len(sent) > 25)
    f.pause(True)
    pump(3)
    up[0] = False
    for p in feeders:
        p.kill()
    a = sent[-1]
    pump(1.2)
    f.pause(False)
    pump(2.2)
    check("11t the camera goes away during the pause: what it sent is shown", a + 8 < sent[-1] < a + 30 and not lines, f"{a} {sent[-1]} {lines}")
    check("11u then its last picture stays", pump(5, lambda: any("its last picture stays" in x for x in lines)), str(lines))
    up[0] = True
    check("11v and it is live again when it answers", pump(15, lambda: any("is back" in x for x in lines)) and f.behind == 0 and sent[-1] < a, f"{lines} {f.behind} {sent[-1]}")
    T.MOST = 60000
    f.pause(True)
    check("11w no more room: it says so, and does not end", pump(25, lambda: any("no more room" in x for x in lines)) and not f.stopped, str(lines))
    T.MOST = big[2]
    f.pause(False)
    k = len(sent)
    pump(0.7)
    check("11x what is there is shown", len(sent) > k + 8 and sent[-1] > sent[k - 1], str(sent[k - 1:]))
    f.stop()
    check("11y nothing is left running", pump(4, lambda: not left()), str(alive()))
    web.shutdown()


def listening():
    """The sound of files and network cameras is played with the preview and during a recording. The sound card is a program that
    plays at the speed of a real one, and writes down when each beep is heard."""
    card = tmp / "card.py"
    card.write_text("""import array, sys, time
mode, out = sys.argv[1:3]
said = open(out, "a", buffering=1)
print("start", time.time(), file=said)
if mode == "frozen":
    time.sleep(60)
sys.stdin.buffer.raw.read(1)
t = time.time() + .06                              # it starts to play when it has 60 ms
rest, loud = sys.stdin.buffer.read(3), False
while data := sys.stdin.buffer.read(1920):         # 10 ms
    t = max(t, time.time() - .05)
    time.sleep(max(0, t - time.time()))
    t += .01
    high = max(map(abs, array.array("h", data)))
    if (high > 800) != loud:
        loud = high > 800
        if loud:
            print("beep", time.time(), high, file=said)
    if mode == "fails" and loud:
        sys.exit(1)
""")
    started, modes = [], {}

    def fake_stream(device, rate):
        log = Path(tempfile.mkstemp(dir=tmp)[1])
        p = subprocess.Popen([sys.executable, str(card), modes.get(device, "ok"), str(log)], stdin=subprocess.PIPE, bufsize=0, pipesize=8192)
        started.append((device, log, p))
        return p

    core.audio_stream = fake_stream
    core.list_speakers = lambda: [("Headphones", "head"), ("HDMI", "hdmi")]
    beeps = lambda k=-1: [(float(x.split()[1]), int(x.split()[2])) for x in started[k][1].read_text().splitlines() if x.startswith("beep")]
    # the list of outputs, and what can be set
    one = {"device": "File: beep.mp4", "res": "Original", "fps": "Original", "aud1": core.AUD_OWN, "xcams": "[]"}
    two = {"layout": core.LAYOUT_SIDE, "aud2": core.AUD_OWN, "box_s1": "None", "box_s2": "None", **second(beep)}
    w = make({**one, "listen_dev": "gone"})
    pv = w.preview
    names = [pv.get("cfg_listen_dev").itemText(i) for i in range(pv.get("cfg_listen_dev").count())]
    check("9a the outputs are listed, also a saved one that is not connected", names == ["System default", "HDMI", "Headphones", "Not connected: gone"], str(names))
    check("9b off by default, and then nothing else can be set", not w.cfg["listen"] and not any(pv.get(n).isEnabled() for n in ("cfg_listen_rec", "cfg_listen_dev", "cfg_listen_vol")))
    pv.get("cfg_listen_dev").setCurrentText("Headphones")
    pv.get("btn_preview").click()
    pump(1.5)
    check("9c off: nothing is played", started == [] and "s16le" not in w.cmds[-1])
    pv.get("cfg_listen").setChecked(True)
    check("9d ticked while the preview runs: it is played, on the chosen device", pump(6, lambda: started and len(beeps()) > 0) and started[0][0] == "head", str(started))
    pv.get("cfg_listen_vol").setValue(20)
    n = len(beeps())
    pump(5, lambda: len(beeps()) >= n + 2)
    lev = [h for _t, h in beeps()]
    check("9e the volume changes at once, without a new preview", len(started) == 1 and lev[0] > 15000 and 3000 < lev[-1] < 7000, str(lev))
    pv.get("cfg_listen_dev").setCurrentText("HDMI")
    check("9f so does the device", pump(5, lambda: started[-1][0] == "hdmi" and len(beeps()) > 0) and len(w.cmds) == 2, f"{[x[0] for x in started]} {len(w.cmds)}")
    pv.get("btn_preview").click()
    check("9g the preview stops: so does the sound", pump(3, lambda: all(p.poll() is not None for _d, _l, p in started)))
    w.save_current()
    kept = json.loads(PRES.read_text())["presets"]["P"]
    check("9h saved in the preset", (kept["listen"], kept["listen_vol"], kept["listen_dev"], kept["listen_rec"]) == (True, 20, "hdmi", False))
    close(w)

    # what is heard and what is seen
    for name, cfg, late in (("a file", one, 0), ("a file beside a camera", two, 0), ("its sound 300 ms later", {**two, "sdelay2": 300}, .3), ("held back by 400 ms", {**two, "vdelay2": 400}, 0),
                            ("a file, while recording", {**one, "listen_rec": True, "rec_preview": True}, 0),
                            ("beside a camera, while recording", {**two, "listen_rec": True, "rec_preview": True}, 0)):
        del started[:]
        w = make({"listen": True, **cfg})
        w.show_tab("preview")
        pv, seen = w.preview, []
        show = pv.show_frame
        pv.show_frame = lambda img, show=show, seen=seen: (seen.append((time.time(), img.pixelColor(img.width() * 3 // 4, img.height() // 2).lightness())), show(img))[1]
        rec = "while recording" in name
        (w.controls.get("btn_start") if rec else pv.get("btn_preview")).click()
        pump(9, lambda: started and len(beeps()) >= 4)
        pump(0.5)
        check(f"9i0 {name}: there is a picture at once", seen and seen[0][0] < beeps()[0][0] + 0.3, f"{seen[:1]} {beeps()[:1]}")
        flash = [b[0] for a, b in zip(seen, seen[1:]) if b[1] > 120 >= a[1]]
        off = [round(min((t - x for t, _h in beeps()), key=abs, default=9), 2) for x in flash[1:]]
        check(f"9i {name}: it is heard when it is seen", len(off) >= 2 and all(-0.15 < x - late < 0.2 for x in off), f"{off}")
        print(f"     heard after it is seen, {name}: {off} s")
        if rec:
            w.engine.stop()
            pump(20, lambda: w.engine.proc is None and not w.engine.fixing)
        close(w)

    # during a recording: only when asked for, and nothing that a sound card does may harm the recording
    half = "crop=iw/4:ih/4:iw*5/8:ih*3/8"
    for name, mode, rec in (("off", "ok", False), ("on", "ok", True), ("on, the sound card is frozen", "frozen", True), ("on, the device fails", "fails", True)):
        del started[:]
        modes.update(head=mode)
        w = make({"listen": True, "listen_rec": rec, "listen_dev": "head", "listen_vol": 20, "template": "heard", **two})
        out = record(w, 6)
        off, text = flash_and_beep(out, half)
        dur = float(info(out)["format"]["duration"])
        loud = max(map(abs, audio(out)))
        check(f"9j recording, {name}: complete, with its sound at full volume and in sync", abs(dur - w.took) < 1.2 and len(off) >= 3 and all(abs(x) < 0.09 for x in off) and loud > 20000, f"{dur} {w.took:.1f} {loud} {text}")
        heard = {"off": started == [], "on": started and len(beeps()) >= 2, "on, the sound card is frozen": len(started) >= 1}.get(name, len(started) >= 2 and started[1][0] == "default" and len(beeps(1)) >= 1)
        check(f"9k recording, {name}: what is played", bool(heard), str([x[0] for x in started]))
        if mode == "fails":
            check("9l it is said in the log", any("cannot be played" in x for x in w.log_lines))
        check(f"9m recording, {name}: nothing is left running", pump(3, lambda: all(p.poll() is not None for _d, _l, p in started)))
        close(w)
    w = make({**one, "listen": True, "listen_rec": True, "aud1": core.AUD_OWN, "xcams": json.dumps([{"on": True, "dev": "CamA", "res": "Auto", "fps": "Auto"}]), "aud2": "System sound"})
    note = w.preview.get("lbl_listen_note")
    w.show_tab("preview")
    check("9n it warns when the system sound is recorded too", "twice" in note.text() and note.isVisible())
    w.preview.get("cfg_listen_dev").setCurrentText("Headphones")
    check("9o not when it is played somewhere else", note.text() == "" and not note.isVisible())
    close(w)


(keeping if "keep" in sys.argv else pausing if "pause" in sys.argv else listening if "listen" in sys.argv else network if "net" in sys.argv else background_listening if "bglisten" in sys.argv else background_part if "bgpart" in sys.argv else background_sound if "bgsound" in sys.argv else background if "bg" in sys.argv else recordings if "rec" in sys.argv else lists_and_preview)()
print("\n" + ("ALL QT FILES PASSED" if not fails else f"{len(fails)} FAILED: {fails}"))
sys.exit(1 if fails else 0)
