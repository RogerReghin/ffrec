"""The ffmpeg helpers of ffrec.py never touch the terminal: started as a background job of a terminal, a
program that does is frozen by Linux (this happened to the silence check after every recording)."""
import os
import pty
import select
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if len(sys.argv) > 1:                                  # the part that runs inside the terminal
    sys.path.insert(0, str(ROOT / "qt"))
    from qtbase import load_core
    core, d = load_core(), Path(sys.argv[1])
    clip, png = str(d / "clip.mp4"), str(d / "a.png")
    v = dict(core.DEFAULTS, codec="H.264", hw=False, engine="sw", vkbps=500, preset="ultrafast")
    for name, fn in (("silence check", lambda: core.silence_level(clip) is not None),
                     ("sync fix", lambda: core.fix_sync(clip, 0.1)[0]),
                     ("two passes", lambda: core.two_pass_encode(clip, v)[0]),
                     ("sound effects test", lambda: core.audio_apply(clip, "volume=0.5")["ok"]),
                     ("comparing pictures", lambda: core.compare_frames(png, png) is not None)):
        print("begin " + name, flush=True)
        print(("done " if fn() else "wrong ") + name, flush=True)
    print("all finished", flush=True)
    sys.exit(0)

tmp = Path(tempfile.mkdtemp(prefix="ffrec_qt_tty_"))
subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=160x120:r=10:d=1", "-f", "lavfi",
                "-i", "sine=d=1", "-pix_fmt", "yuv420p", str(tmp / "clip.mp4"), "-frames:v", "1", str(tmp / "a.png")], check=True)
pid, fd = pty.fork()
if pid == 0:
    # from a shell, `timeout` runs its command in a process group of its own: a background job of this terminal
    os.execvp("bash", ["bash", "-c", 'timeout -k 1 25 "$0" "$1" "$2"; echo ended', sys.executable, __file__, str(tmp)])
out, end = b"", time.time() + 30
while time.time() < end and b"all finished" not in out and b"ended" not in out:
    if select.select([fd], [], [], 0.2)[0]:
        try:
            out += os.read(fd, 4096)
        except OSError:
            break
text = out.decode(errors="replace")
os.kill(pid, signal.SIGTERM)
bad = 0
for name in ("silence check", "sync fix", "two passes", "sound effects test", "comparing pictures"):
    ok = "done " + name in text
    bad += not ok
    print(("ok   " if ok else "FAIL ") + name + " as a background job of a terminal")
if bad:
    print(text[-800:])
sys.exit(1 if bad else 0)
