"""Listening to microphones and capture cards: "Allow preview" on the Audio tab and "Listen" on the Preview tab. The microphones are
programs that beep twice a second and note when; the sound card is one that notes when each beep is heard."""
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


app = QApplication.instance() or QApplication([])
core = q.load_core()
tmp = Path(tempfile.mkdtemp(prefix="ffrec_qt_mics_"))
PRES = tmp / "presets.json"
q.use_presets_file(core, PRES)
core.list_cameras = lambda: [("CamA", "/dev/video0")]
core.list_screens = lambda *a, **k: []
core.detect_modes = lambda d: {"640x360": [30]}
core.list_microphones = lambda: [(core.DEFAULT_MIC, "default"), ("HDMI capture", "hdmi.in"), ("Webcam mic", "cam.mic")]
core.list_speakers = lambda: [("Headphones", "head"), ("Speakers", "spk")]
core.default_monitor = lambda: "head.monitor"
core.detect_caps = lambda dev, screen=False: {"hw_zoom": None, "hw_pan": {"pan_x": None, "pan_y": None}, "hw_flip": {"flip_h": False, "flip_v": False}, "hw_af": None, "hw_focus": None}

(tmp / "mic.py").write_text("""import array, math, os, sys, time
level, note = int(sys.argv[1]), open(sys.argv[2], "a", buffering=1)
t0, n = time.time(), 0
while True:                                        # blocks of 10 ms, at the speed of a real one
    on = n % 50 < 10
    if n % 50 == 0:
        print(time.time(), file=note)
    os.write(1, array.array("h", [int(level * math.sin(i * .3)) if on else 0 for i in range(480) for _c in (0, 1)]).tobytes())
    n += 1
    time.sleep(max(0, t0 + n * .01 - time.time()))
""")
(tmp / "card.py").write_text("""import array, sys, time
note, loud, t = open(sys.argv[1], "a", buffering=1), False, 0
while data := sys.stdin.buffer.read(1920):
    t = max(t, time.time() - .05) + .01
    high = max(map(abs, array.array("h", data)))
    if (high > 100) != loud:
        loud = high > 100
        if loud:
            print(time.time(), high, file=note)
    time.sleep(max(0, t - time.time()))
""")
LEVEL = {"hdmi.in": 6000, "cam.mic": 3000, "default": 1000}
mics, cards, gone = [], [], set()                  # (source, note, process), (device, note, process), sources that are unplugged


def mic_stream(src, rate):
    note = Path(tempfile.mkstemp(dir=tmp)[1])
    p = subprocess.Popen(["false"] if src in gone else [sys.executable, "-S", str(tmp / "mic.py"), str(LEVEL[src]), str(note)], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
    mics.append((src, note, p))
    return p


def audio_stream(device, rate):
    note = Path(tempfile.mkstemp(dir=tmp)[1])
    p = subprocess.Popen([sys.executable, "-S", str(tmp / "card.py"), str(note)], stdin=subprocess.PIPE, bufsize=0, pipesize=8192)
    cards.append((device, note, p))
    return p


core.mic_stream, core.audio_stream = mic_stream, audio_stream


def pump(seconds, until=None):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        if until is not None and until():
            return True
        time.sleep(0.01)
    return until() if until else None


def live(what):
    return [x[0] for x in what if x[2].poll() is None]


def heard(k=-1):
    """[(time, loudness)] of the beeps that sound card number k has played."""
    return [(float(a), int(b)) for a, b in (x.split() for x in cards[k][1].read_text().splitlines())]


def make(**cfg):
    del mics[:], cards[:]
    base = {"folder": str(tmp / "rec"), "hw": False, "device": "CamA", "res": "640x360", "fps": "30", "preset": "ultrafast", "template": "r",
            "stop_delay": 0, "auto_sync": False, "audio": True, "asource": "HDMI capture", "aud1": core.AUD_MICS}
    PRES.write_text(json.dumps({"current": "P", "presets": {"P": {**base, **cfg}}}))
    w = q.Window(core, q.DEFAULT_UI_DIR, "P", watch=False)
    w.engine.messagebox.silent = True
    w.cmds, real = [], w.engine._spawn

    def spawn(cmd, **kw):
        w.cmds.append([str(a) for a in cmd])
        out = []
        for a in w.cmds[-1]:
            out.append(a)
            if len(out) > 1 and out[-2] == "-i":
                k = max(i for i, x in enumerate(out) if x == "-f")
                fmt, head = out[k + 1], out[:k]
                while head[-1] not in ("-nostdin", "-copyts", "warning") and "-i" not in head[-2:-1]:
                    head.pop()
                src = "testsrc2=s=640x360:r=30,realtime" if fmt == "v4l2" else "sine=f=300,arealtime"
                out = head + ["-use_wallclock_as_timestamps", "1", "-f", "lavfi", "-i", src]
        return real(out, **kw)

    w.engine._spawn = spawn
    w.show()
    w.show_tab("preview")
    pump(0.3)
    return w


def close(w):
    if w.engine.preview_proc:
        w.engine._stop_preview()
    w.close()
    check("     nothing is left running", pump(2, lambda: not live(mics) and not live(cards)), f"{live(mics)} {live(cards)}")


XM = lambda *rows: json.dumps([{"on": True, "src": s, "gain": g, "delay": 0, "hear": h} for s, g, h in rows])

# ------------------------------------------------------------------ 1. the checkbox
w = make(listen=True)
pv, au, note = w.preview, w.audio, w.preview.get("lbl_listen_note")
boxes = [au.get(n) for n in ("cfg_mic_hear", "cfg_mic2_hear", "cfg_mic3_hear", "cfg_mic4_hear")]
check("1a every microphone has Allow preview, not ticked", all(b is not None and b.text() == "Allow preview" and not b.isChecked() for b in boxes))
check("1b only for a microphone that is in use", [b.isEnabled() for b in boxes] == [True, False, False, False])
check("1c it says how to hear a microphone", "nothing to play" in note.text() and "Allow preview" in note.text() and note.isVisible(), note.text())
pv.get("btn_preview").click()
pump(1.5)
check("1d not ticked: no microphone is read", mics == [] and cards == [])
n = len(w.cmds)
boxes[0].setChecked(True)
check("1e ticked: it is heard at once", pump(4, lambda: cards and len(heard()) >= 4) and live(mics) == ["hdmi.in"], f"{mics} {cards}")
check("1f without a new preview", len(w.cmds) == n)
check("1g it warns of the howling", "howls" in note.text() and "headphones" in note.text() and note.isVisible(), note.text())
check("1h and the log says what is played", any("playing Microphone 1 (HDMI capture)" in x for x in w.log_lines))
made = [float(x) for x in mics[0][1].read_text().split()]
late = [round(min(t - m for m in made if m <= t + 0.005), 3) for t, _h in heard()[1:]]
check("1i with little delay", late and max(late) < 0.15, str(late))
print(f"     seconds from the microphone to the sound card (which adds its own): {late}")
check("1j as loud as it is", all(5500 < h < 6100 for _t, h in heard()[1:3]), str(heard()))
au.get("cfg_mic_gain").setValue(200)
k = len(heard())
pump(3, lambda: len(heard()) >= k + 3)
check("1k its Volume counts, at once", 11000 < heard()[-1][1] < 12100 and len(mics) == 1, str(heard()[-3:]))
pv.get("cfg_listen_vol").setValue(50)
k = len(heard())
pump(3, lambda: len(heard()) >= k + 3)
check("1l so does the one of Listen", 5500 < heard()[-1][1] < 6100, str(heard()[-3:]))
pv.get("cfg_listen_dev").setCurrentText("Speakers")
check("1m another device", pump(4, lambda: live(cards) == ["spk"] and len(heard()) >= 1), str(live(cards)))
boxes[0].setChecked(False)
check("1n not ticked any more: silent at once, the preview goes on", pump(1, lambda: not live(mics) and not live(cards)) and len(w.cmds) == n and w.engine.preview_proc is not None)
boxes[0].setChecked(True)
pump(3, lambda: live(mics))
pv.get("cfg_listen").setChecked(False)
check("1o Listen not ticked: silent", pump(1, lambda: not live(mics) and not live(cards)))
check("1p and no note", not note.isVisible())
pv.get("cfg_listen").setChecked(True)
pump(3, lambda: live(mics))
pv.get("btn_preview").click()
check("1q the preview stops: so does the sound", pump(2, lambda: not live(mics) and not live(cards)))
au.get("cfg_mic2_on").setChecked(True)
au.get("cfg_mic2_hear").setChecked(True)
w.save_current()
kept = json.loads(PRES.read_text())["presets"]["P"]
check("1r saved in the preset", kept["mic_hear"] is True and [r["hear"] for r in json.loads(kept["xmics"])] == [True, False, False], str(kept["xmics"]))
close(w)

# the microphone of the system had another name up to v1.66.0
w = make(asource="Default microphone", aud1="Microphone 1", xmics=XM(("Default microphone", 70, False), ("Webcam mic", 100, False)))
v = w.engine.v
check("1s a preset with the old name of the default microphone keeps it", core.DEFAULT_MIC == "System default microphone" == w.cfg["asource"] == w.audio.get("cfg_asource").currentText()
      and [r["src"] for r in json.loads(w.cfg["xmics"])][:2] == [core.DEFAULT_MIC, "Webcam mic"] and w.cfg["aud1"] == "Microphone 1" and w.engine.mic_map[w.cfg["asource"]] == "default", str(w.cfg["xmics"]))
close(w)

# ------------------------------------------------------------------ 2. which ones
w = make(listen=True, mic_hear=True, xmics=XM(("Webcam mic", 100, False), (core.DEFAULT_MIC, 100, True)))
w.preview.get("btn_preview").click()
check("2a several: only the allowed ones", pump(4, lambda: sorted(live(mics)) == ["default", "hdmi.in"] and len(live(cards)) == 2), str(live(mics)))
close(w)
w = make(listen=True, mic_hear=True, aud1="Microphone 2", xmics=XM(("Webcam mic", 100, True)))
w.preview.get("btn_preview").click()
pump(4, lambda: live(mics))
pump(0.5)
check("2b only those of a Sound box", live(mics) == ["cam.mic"], str(live(mics)))
w.audio.get("cfg_mic2_on").setChecked(False)
check("2c it is said when no camera uses it", pump(2, lambda: not live(mics)) and "Sound box" in w.preview.get("lbl_listen_note").text(), w.preview.get("lbl_listen_note").text())
close(w)
w = make(listen=True, monitor=True, aud1="System sound", mic_hear=True)
w.preview.get("btn_preview").click()
pump(1.5)
check("2d the system sound is never played", mics == [] and cards == [])
close(w)
gone.add("hdmi.in")
w = make(listen=True, mic_hear=True)
w.preview.get("btn_preview").click()
check("2e unplugged: it is tried again, and said once", pump(9, lambda: len(mics) >= 3) and sum("gives no sound" in x for x in w.log_lines) == 1, f"{len(mics)} {[x for x in w.log_lines if 'Listen' in x]}")
gone.clear()
check("2f and heard when it is back", pump(6, lambda: live(mics) and heard()), str(mics))
close(w)

# ------------------------------------------------------------------ 3. during a recording
for rec in (False, True):
    name = "with Also while recording" if rec else "without it"
    w = make(listen=True, listen_rec=rec, mic_hear=True, listen_dev="head", monitor=True, aud1=core.AUD_MICS_SYS, mic_gain=100)
    twice = "twice" in w.preview.get("lbl_listen_note").text()
    w.controls.get("btn_start").click()
    pump(8, lambda: w.engine.proc is not None)
    pump(2.5)
    check(f"3a {name}: what is heard", (len(heard()) >= 2 if rec else mics == []), str(mics))
    check(f"3b {name}: the warning about the system sound", twice == rec and any("has it twice" in x for x in w.log_lines) == rec)
    if rec:
        box = w.audio.get("cfg_mic_hear")
        check("3c it can be stopped during the recording, the microphone itself not", box.isEnabled() and not w.audio.get("cfg_audio").isEnabled())
        box.setChecked(False)
        check("3d silent at once", pump(1, lambda: not live(mics)))
        box.setChecked(True)
        check("3e and heard again", pump(3, lambda: live(mics)))
        w.preview.get("cfg_listen").setChecked(False)
        check("3f Listen can be used too", pump(1, lambda: not live(mics)) and w.preview.get("cfg_listen").isEnabled())
        w.preview.get("cfg_listen").setChecked(True)
        pump(2, lambda: live(mics))
    out = w.engine.out_path
    w.engine.stop()
    pump(20, lambda: w.engine.proc is None and not w.engine.fixing)
    got = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(out)], capture_output=True, text=True).stdout)["streams"]
    check(f"3g {name}: the recording is complete", sorted(s["codec_type"] for s in got) == ["audio", "video"] and all(float(s["duration"]) > 2 for s in got), str(got)[:300])
    check(f"3h {name}: silent after it", pump(2, lambda: not live(mics) and not live(cards)))
    close(w)

print("\n" + ("ALL QT MICROPHONE PREVIEWS PASSED" if not fails else f"{len(fails)} FAILED: {fails}"))
sys.exit(1 if fails else 0)
