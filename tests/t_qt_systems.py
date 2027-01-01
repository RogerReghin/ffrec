"""The modules in systems/: what ffrec.py takes from them, the small functions that ask something of the system, other
systems, the files of a package, and that a copy of those files starts."""
import ast
import importlib.util
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
fails = []


def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  [{extra}]" if (extra and not cond) else ""))
    if not cond:
        fails.append(name)


tmp = Path(tempfile.mkdtemp(prefix="ffrec_systems_"))
sys.path.insert(0, str(ROOT))
import ffrec
import systems
from systems import linux

# ------------------------------------------------------------------ 1. the module
taken = next(n for n in ast.parse((ROOT / "ffrec.py").read_text(encoding="utf-8")).body
             if isinstance(n, ast.ImportFrom) and n.module == "systems")
names = {a.name for a in taken.names} - {"DEFAULT_MIC"}
check("1a the module gives exactly what ffrec.py takes", names == set(linux.__all__), str(names ^ set(linux.__all__)))
check("1b they are the same objects", all(getattr(ffrec, n) is getattr(linux, n) for n in names))
import builtins
import symtable


def globals_of(table):
    out = {x.get_name() for x in table.get_symbols() if x.is_global() and x.is_referenced()}
    return out.union(*(globals_of(c) for c in table.get_children()))


wanted = globals_of(symtable.symtable((ROOT / "systems/linux.py").read_text(encoding="utf-8"), "linux.py", "exec"))
lost = sorted(n for n in wanted if not hasattr(linux, n) and not hasattr(builtins, n))
check("1c its functions use no name that it does not have", not lost, str(lost))
wanted = globals_of(symtable.symtable((ROOT / "ffrec.py").read_text(encoding="utf-8"), "ffrec.py", "exec")) - {"ffrec_qt"}     # (imported by main)
lost = sorted(n for n in wanted if not hasattr(ffrec, n) and not hasattr(builtins, n))
check("1c2 nor do those of ffrec.py", not lost, str(lost))
text = "\n".join(p.read_text(encoding="utf-8") for p in [ROOT / "ffrec.py", *(ROOT / "qt").glob("*.py")])
for word in ('"v4l2-ctl"', '"pactl"', '"xdg-open"', '"gdbus"', '"notify-send"', '"fc-match"', "os.getuid", "SIGINT", '"/dev/nvidiactl"'):
    check(f"1d {word} is only used in systems/", word not in text)
r = subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, {str(ROOT)!r}); sys.platform = 'plan9'; import ffrec"],
                   capture_output=True, text=True)
check("1e another system gets a clear message", r.returncode == 1 and r.stderr.strip() == "ffrec does not run on this system yet: it needs Linux or Windows.", r.stderr)
r = subprocess.run([sys.executable, "-c", "import importlib.util as u; s = u.spec_from_file_location('x', " + repr(str(ROOT / "ffrec.py")) + ");"
                    "m = u.module_from_spec(s); s.loader.exec_module(m); print(m.DEFAULT_MIC)"], cwd=tmp, capture_output=True, text=True)
check("1f ffrec.py can be loaded from any folder", r.stdout.strip() == "System default microphone", r.stderr)


# the connections with the programs that ffrec starts
a, b = linux.Link(to_program=True, large=True), linux.Link()
p = subprocess.Popen(["ffmpeg", "-v", "error", "-nostdin", "-f", "s16le", "-ar", "8000", "-ac", "1", "-i", a.address, "-f", "s16le", b.address], **linux.PROGRAM, **linux.links_for([a, b]))
with a.open(0) as f:
    f.write(bytes(range(200)) * 20)
with b.open() as f:
    got = f.read()
check("1g sound goes to a program and comes back, and each end is closed", got == bytes(range(200)) * 20 and p.wait(10) == 0 and (a.ours, a.theirs, b.ours, b.theirs) == (None,) * 4, str(len(got)))
a, before = linux.Link(), len(os.listdir("/proc/self/fd"))
a.close()
a.close()
check("1h a link that is not needed leaves nothing open", len(os.listdir("/proc/self/fd")) == before - 2)
r = subprocess.run([sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'C\\xc3\\xa2mera \\xff')"], capture_output=True, **linux.TEXT)
check("1i names with accents are read right, and a wrong character stops nothing", r.stdout == "C\u00e2mera \ufffd", ascii(r.stdout))
check("1j every way to encode has an engine and its encoders", all(ffrec.HW_ENCODERS[ffrec.HW_ENGINES[x]] for x in linux.HW_APIS) and ffrec.DEFAULTS["hwapi"] == linux.HW_APIS[0])
check("1k the presets are where they were", ffrec.PRESETS_FILE == os.path.expanduser("~/.config/ffrec/presets.json") and ffrec.CONFIG_FILE == os.path.expanduser("~/.config/ffrec.json"))
for word in ("import fcntl", "text=True", "sudo apt install ffmpeg", '"/dev/video0"'):
    check(f"1l {word} is only in systems/", word not in text)
check("1m nothing changes in a command for Linux", linux.native(["ffmpeg", "-nostdin", "-f", "v4l2", "-i", "/dev/video0"], keys=True) == ["ffmpeg", "-nostdin", "-f", "v4l2", "-i", "/dev/video0"]
      and linux.source_start("video4linux2,v4l2", 5.5) == 5.5 and not linux.LACKS and linux.STDIN == subprocess.DEVNULL)

# file names inside filters and the options of the tee output: everything that is special there
odd = tmp / "a:b, 'c'[d];e|f\\g"
odd.mkdir()
(odd / "t.txt").write_text("hello", encoding="utf-8")
subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=d=1:s=320x240", "-frames:v", "1", str(odd / "p.png")], check=True)
r = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=d=1:s=320x240", "-filter_complex", f"movie={ffrec._fpath(odd / 'p.png')}[p];[0:v][p]overlay[o]",
                    "-map", "[o]", "-c:v", "libx264", "-flags", "+global_header", "-f", "tee",
                    ffrec.tee_member("mp4", str(odd / "o.mp4")) + "|" + ffrec.tee_member("hls", str(odd / "i.m3u8"), hls_segment_filename=str(odd / "s%03d.ts"))],
                   capture_output=True, text=True)
check("1n strange folder names in filters and in tee", r.returncode == 0 and all((odd / n).exists() for n in ("p.png", "o.mp4", "i.m3u8", "s000.ts")), r.stderr[-500:])


# ------------------------------------------------------------------ 2. the small functions: the commands of v1.64.1
class Done:
    def __init__(self, out="", code=0):
        self.stdout, self.stderr, self.returncode = out, "", code


def calls(fn, *args, out="", code=0, tools=True):
    """(what fn returns, the commands it ran, the commands it started)"""
    ran, started = [], []
    with mock.patch.object(subprocess, "run", lambda c, **k: (ran.append(c), Done(out, code))[1]), \
            mock.patch.object(subprocess, "Popen", lambda c, **k: started.append(c)), \
            mock.patch.object(linux.shutil, "which", lambda n: "/usr/bin/" + n if tools else None):
        return fn(*args), ran, started


SINKS = 'Sink #1\n\tName: a.hdmi\n\tDescription: HDMI\nSink #2\n\tName: b.hdmi\n\tDescription: HDMI\n'
got = calls(linux.list_speakers, out=SINKS)
check("2s the outputs, two with one name", got[0] == [("HDMI", "a.hdmi"), ("HDMI (2)", "b.hdmi")] and got[1][0][-1] == "sinks", str(got))
got = calls(linux.audio_stream, "a.hdmi", 48000)[2][0]
check("2t sound is played on a device", got[0] == "pacat" and "--device=a.hdmi" in got and "--rate=48000" in got, str(got))
got = calls(linux.audio_stream, "default", 48000)[2][0]
check("2u or on the default one", not any(x.startswith("--device") for x in got), str(got))
got = calls(linux.audio_stream, "a.hdmi", 48000, tools=False)[2][0]
check("2v by ffmpeg when pacat is missing", got[0] == "ffmpeg" and got[-5:] == ["-f", "pulse", "-device", "a.hdmi", "ffrec"], str(got))
got = calls(linux.mic_stream, "hdmi.in", 48000)[2][0]
check("2w a microphone is read with little delay", got[:2] == ["pacat", "--record"] and "--device=hdmi.in" in got and "--latency-msec=30" in got, str(got))
got = calls(linux.mic_stream, "default", 48000, tools=False)[2][0]
check("2x by ffmpeg when pacat is missing", got[0] == "ffmpeg" and got[got.index("-i") + 1] == "default" and "-fragment_size" in got, str(got))
got = calls(linux.set_camera_control, "/dev/video3", "zoom_absolute", 5)
check("2a a camera control is set", got[1] == [["v4l2-ctl", "-d", "/dev/video3", "-c", "zoom_absolute=5"]] and got[0].returncode == 0, str(got))
got = calls(linux.read_camera_control, "/dev/video3", "pan_absolute", out="pan_absolute: -3600\n")
check("2b and read back", got[0] == -3600 and got[1] == [["v4l2-ctl", "-d", "/dev/video3", "-C", "pan_absolute"]], str(got))
check("2c a control that gives no number", calls(linux.read_camera_control, "/dev/video3", "x", out="")[0] is None)
check("2d a file is opened by the desktop", calls(linux.open_path, "/a b.mp4")[2] == [["xdg-open", "/a b.mp4"]])
got = calls(linux.show_in_folder, "/v/a b.mp4")
check("2e the file is shown in its folder", got[1][0][0] == "gdbus" and "['file:///v/a%20b.mp4']" in got[1][0] and got[2] == [], str(got))
check("2f or the folder is opened when the file manager cannot", calls(linux.show_in_folder, "/v/a.mp4", code=1)[2] == [["xdg-open", "/v"]]
      and calls(linux.show_in_folder, "/v/a.mp4", tools=False)[1:] == ([], [["xdg-open", "/v"]]))
check("2g a message of the desktop", calls(linux.notify, "Hello")[2] == [["notify-send", "-u", "critical", "ffrec", "Hello"]]
      and calls(linux.notify, "Hello", tools=False)[2] == [])
with mock.patch.object(linux.os.path, "exists", lambda p: p == "/dev/dri"):
    check("2h a graphics card for VAAPI, none for NVENC", linux.gpu_present("VAAPI") and not linux.gpu_present("NVENC"))
check("2i the font that fc-match gives", calls(linux.find_font, out=__file__)[0] == __file__)
FONTS = ("Zeta|0|80|100|0|/f/zeta.ttf\nZeta|0|200|100|0|/f/zeta-bold.ttf\nZeta|100|200|100|0|/f/zeta-bold-italic.ttf\nZeta|0|200|75|0|/f/zeta-narrow.ttf\n"
         "Var|0|[100 900]|100|0|/f/var.ttf\nVar|0|200|100|458752|/f/var.ttf\nSecond|0|200|100|1|/f/two.ttc\n.Hidden|0|80|100|0|/f/h.ttf\nOld|0|80|100|0|/f/old.pcf\nbroken line\n")
got = calls(linux.find_fonts, out=FONTS)[0]
check("2i the installed fonts: the bold file of each, only what ffmpeg can open", got == {"Zeta": "/f/zeta-bold.ttf", "Var": "/f/var.ttf"}, str(got))
check("2j the temporary folders have the names of before", linux.user_temp_dir("text") == f"{tempfile.gettempdir()}/ffrec-text-{os.getuid()}")
got = mock.Mock()
linux.stop_ffmpeg(got)
check("2k ffmpeg is asked to finish", got.send_signal.call_args == mock.call(signal.SIGINT))
listing = json.dumps([{"name": "alsa_in", "description": "Desk mic", "properties": {}}])
got = calls(linux.list_microphones, out=listing)
check("2l the microphones are read from pactl's JSON", ("Desk mic", "alsa_in") in got[0] and len(got[1]) == 1, str(got))

LOOP = "alsa_x.platform-snd_aloop.0."
DEVICES = [("-", LOOP + "a", "Loopback"), ("(null)", LOOP + "b", "Loopback (2)"), (None, LOOP + "c", "Loopback (3)"), ("Loopback Analog Stereo", LOOP + "d", "Loopback Analog Stereo"),
           ("Built-in Audio Analog Stereo", LOOP + "e", "Loopback (Built-in Audio Analog Stereo)"), ("-", "alsa_x.usb-1", "alsa_x.usb-1"), ("Null", "alsa_x.usb-2", "alsa_x.usb-2"),
           (None, "alsa_x.usb-3", "alsa_x.usb-3"), ("Desk mic", "alsa_x.usb-4", "Desk mic"), ("Null-modem mic", "alsa_x.usb-5", "Null-modem mic"), ("Dummy Output", "auto_null", None)]
for kind, ask in (("Source", linux.list_microphones), ("Sink", linux.list_speakers)):
    as_json = json.dumps([{"name": n, "description": d} for d, n, _l in DEVICES])
    as_text = "".join(f"{kind} #{i}\n\tState: IDLE\n\tName: {n}\n" + (f"\tDescription: {d}\n" if d else "") for i, (d, n, _l) in enumerate(DEVICES))
    for how, out in (("JSON", as_json), ("text", as_text)):
        got = [x for x in calls(ask, out=out)[0] if x[1] != "default"]
        check(f"2l2 {kind}, {how}: no device is called null, and a loopback says that it is one", got == [(label, n) for _d, n, label in DEVICES if label], str(got))

# ------------------------------------------------------------------ 3. settings are UTF-8 whatever the system prefers
with mock.patch.object(ffrec, "PRESETS_FILE", str(tmp / "p.json")):
    (tmp / "p.json").write_bytes('{"current": "Câmera", "presets": {"Câmera": {"folder": "/vídeos"}}}'.encode())
    store = ffrec.load_store()
    check("3a a preset with accents is read", store["current"] == "Câmera" and store["presets"]["Câmera"]["folder"] == "/vídeos")
    ffrec.save_store(store)
    check("3b and is the same after saving", ffrec.load_store() == store)

# ------------------------------------------------------------------ 4. the files of a package
spec = importlib.util.spec_from_file_location("copy_program", ROOT / "packaging/copy_program.py")
copier = importlib.util.module_from_spec(spec)
spec.loader.exec_module(copier)
app = tmp / "app"
copier.copy_program(str(app))
have = {str(p.relative_to(app)) for p in app.rglob("*") if p.is_file()}
want = {"ffrec.py", "LICENSE"} | {str(p.relative_to(ROOT)) for d, e in (("systems", "*.py"), ("languages", "*.py"), ("languages", "*.po"), ("qt", "*.py"), ("qt", "*.png"), ("qt/ui", "*.ui"), ("models", "*.rnnn")) for p in (ROOT / d).glob(e)}
check("4a a package has every file of the program", have == want and len(have) > 15, str(have ^ want))
try:
    import PySide6  # noqa: F401
except ImportError:
    PySide6 = None
if PySide6:
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", XDG_CACHE_HOME=str(tmp / "c"), XDG_CONFIG_HOME=str(tmp / "g"))
    for start in ("ffrec.py", "qt/ffrec_qt.py"):
        pic = tmp / "s.png"
        pic.unlink(missing_ok=True)
        r = subprocess.run([sys.executable, str(app / start), "--presets", str(tmp / "p2.json"), "--screenshot", str(pic)],
                           env=env, cwd=tmp, capture_output=True, text=True, timeout=120)
        check(f"4b the copy starts with {start} and draws the window", r.returncode == 0 and pic.exists() and pic.stat().st_size > 5000, r.stderr[-400:])

# ------------------------------------------------------------------ 5. reading a shared Wayland screen
feed = {"fd": 5, "node": 1, "out": 2, "w": 640, "h": 360, "crop": (0, 0, 320, 180)}
c = linux.feeder_cmd(feed, 30)
check("5a frames that are not needed go before the conversion", c.index("videorate") < c.index("video/x-raw,framerate=30/1")
      < c.index("videocrop") < c.index("videoconvert") < c.index("videoscale"), " ".join(c))
n = min(4, os.cpu_count() or 1)
check("5b converting and scaling use more cores", all(c[c.index(k) + 1] == f"n-threads={n}" for k in ("videoconvert", "videoscale")))


def feeder_out(cmd, fd):
    """Run the command with a moving test picture of 60 fps in the place of the screen."""
    a = cmd.index("pipewiresrc")
    source = ["videotestsrc", "num-buffers=60", "pattern=ball", "!", "video/x-raw,format=BGRx,width=1600,height=900,framerate=60/1"]
    return subprocess.run(cmd[:a] + source + cmd[cmd.index("!"):], capture_output=True, timeout=60, pass_fds=(fd,), env=dict(os.environ, LC_ALL="C"))


if shutil.which("gst-launch-1.0") and subprocess.run(["gst-inspect-1.0", "videotestsrc"], capture_output=True).returncode == 0:
    with open(tmp / "frames", "wb") as f:
        r = feeder_out(linux.feeder_cmd(dict(feed, crop=(0, 0, 0, 0), out=f.fileno()), 30), f.fileno())   # whole: the ball rolls out of a part
    size, got = 640 * 360 * 3 // 2, (tmp / "frames").read_bytes()
    check("5c one second of a 60 Hz screen gives 30 whole frames", len(got) / size in (30, 31), f"{len(got) / size} {r.stderr[-300:]}")
    check("5d and the picture moves in every frame", len({got[i:i + size] for i in range(0, len(got), size)}) >= 30)
    check("5e the message that GStreamer's clock has started is found", sum(linux.feeder_started(x) for x in r.stdout.decode().splitlines()) == 1,
          r.stdout.decode()[-300:])
else:
    print("     (5c to 5e need GStreamer with videotestsrc)")

# ------------------------------------------------------------------ 6. the start script of the AppImage, and which ffmpeg it takes
script = (ROOT / "packaging/build_appdir.py").read_text().split("write(r\'\'\'", 1)[1].split("\'\'\'", 1)[0]
image, mine, home = tmp / "image", tmp / "my tools", tmp / "home dir"
for folder, names in ((image / "usr/bin", ("ffmpeg", "ffprobe", "v4l2-ctl", "gst-launch-1.0")), (mine, ("ffmpeg", "ffprobe", "v4l2-ctl", "gst-launch-1.0"))):
    folder.mkdir(parents=True)
    for n in names:
        (folder / n).write_text(f"#!/bin/sh\necho ffmpeg version {'6.1' if folder != mine else '8.1'} Copyright\n")
own = " ".join(f"{k}='{os.environ[k]}'" for k in ("PYTHONHOME", "PYTHONPATH") if k in os.environ)      # (the tests can run with the Python of an AppImage)
(image / "usr/bin/python3.12").write_text(f"#!/bin/sh\nunset PYTHONHOME PYTHONPATH\nexec env {own} '{sys.executable}' -c '"
    "import sys; sys.path.insert(0, \"" + str(ROOT) + "\"); import ffrec, shutil; print(ffrec.ffmpeg_in_use()); "
    "print(*(shutil.which(n) for n in (\"ffmpeg\", \"ffprobe\", \"v4l2-ctl\", \"gst-launch-1.0\")), sep=chr(10))'\n")
(image / "AppRun").write_text(script)
for f in (*image.glob("usr/bin/*"), *mine.iterdir(), image / "AppRun"):
    f.chmod(0o755)
env = {k: v for k, v in os.environ.items() if k not in ("APPDIR", "FFREC_BUNDLE", "FFREC_USE_SYSTEM_TOOLS", "XDG_CACHE_HOME")}
env.update(HOME=str(home), PATH=f"{mine}:/usr/bin:/bin")


def start(**more):
    r = subprocess.run([str(image / "AppRun")], capture_output=True, text=True, env={**env, **more}, timeout=60)
    return r.stdout.splitlines() or [r.stderr]


bundled = [str(image / "usr/bin" / n) for n in ("ffmpeg", "ffprobe", "v4l2-ctl", "gst-launch-1.0")]
links = [str(home / ".cache/ffrec/system-ffmpeg" / n) for n in ("ffmpeg", "ffprobe")]
for name, more in (("without the switch", {}), ("with 0", {"FFREC_USE_SYSTEM_TOOLS": "0"})):
    out = start(**more)
    check(f"6a {name} everything is of the AppImage", out == ["ffmpeg 6.1, of the AppImage", *bundled], str(out))
out = start(FFREC_USE_SYSTEM_TOOLS="1")
check("6b FFREC_USE_SYSTEM_TOOLS=1 takes ffmpeg and ffprobe of the computer, and only them", out[1:] == links + bundled[2:]
      and [os.readlink(x) for x in links] == [str(mine / "ffmpeg"), str(mine / "ffprobe")], str(out))
check("6c and the log says so", out[0] == f"ffmpeg 8.1, of this computer ({mine / 'ffmpeg'})", out[0])
(mine / "ffprobe").unlink()
(tmp / "few").mkdir()
for n in ("sh", "env", "dirname", "readlink", "mkdir", "ln", "cksum", "cut"):
    (tmp / "few" / n).symlink_to(shutil.which(n))
out = start(FFREC_USE_SYSTEM_TOOLS="1", PATH=f"{mine}:{tmp / 'few'}")
check("6d without ffprobe both are of the AppImage, and the log says why", out[1:] == bundled and "does not have both" in out[0], str(out))

# ------------------------------------------------------------------ 7. GNOME and what fills the screen
UNREDIRECT = "unredirect@example.org"
cases = {("46.0", None): True, ("46.0", 1.0): False, ("46.0", 2.0): True, ("50.4", None): True, ("50.5", None): False, ("50.10", None): False, ("51.0", None): False, ("51.alpha", None): False, ("", None): False}
got = {k: linux.freezes(k[0], {"dock@example.org": {"state": 1.0}, **({UNREDIRECT: {"state": k[1]}} if k[1] else {})}) for k in cases}
check("7a GNOME before 50.5, unless the extension is active", got == cases, str(got))


class Shell:
    """Answers like GNOME Shell on the session bus."""
    def __init__(self, extensions):
        self.extensions, self.asked = extensions, []

    def call_sync(self, name, path, interface, method, args, *_more):
        self.asked.append((name, path, interface, method, args))
        answer = ("46.0",) if method == "Get" else (self.extensions,)
        return mock.Mock(unpack=lambda: answer)


def asked(bus):
    repository = mock.Mock()
    repository.GLib.Variant = lambda kind, value: value
    repository.Gio.bus_get_sync = bus if callable(bus) else lambda *_a: bus
    with mock.patch.dict(sys.modules, {"gi": mock.Mock(repository=repository), "gi.repository": repository}):
        return linux.fullscreen_freezes()


def gone(*_a):
    raise OSError("no bus")


bare, cured = Shell({}), Shell({UNREDIRECT: {"state": 1.0}})
check("7b the desktop is asked", (asked(bare), asked(cured)) == (True, False) and [a[2:] for a in bare.asked] ==
      [("org.freedesktop.DBus.Properties", "Get", ("org.gnome.Shell", "ShellVersion")), ("org.gnome.Shell.Extensions", "ListExtensions", None)], str(bare.asked))
check("7c without an answer nothing is said", asked(gone) is False)

print("\n" + ("ALL SYSTEMS PASSED" if not fails else f"{len(fails)} FAILED: {fails}"))
sys.exit(1 if fails else 0)
