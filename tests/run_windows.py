"""Runs the parts of t_qt_windows.py one after the other, all of them, and tells GitHub what failed: its notes can be read without the log.
It uses the ffmpeg of the package, when that was built (packaging/windows/build.py)."""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
env = dict(os.environ, PATH=str(ROOT / "build/out/ffrec/ffmpeg") + os.pathsep + os.environ["PATH"], PYTHONUTF8="1", PYTHONFAULTHANDLER="1")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
bad = []
for part in ("", "record", "again", "files", "desktop", "real"):
    name, t = part or "quick", time.time()
    # (into a file: a program that stays behind would keep a pipe open)
    with tempfile.TemporaryFile() as out:
        p = subprocess.Popen([sys.executable, "-u", str(ROOT / "tests/t_qt_windows.py")] + [part] * bool(part), stdin=subprocess.DEVNULL, stdout=out, stderr=out, env=env)
        try:
            result = f"exit code {p.wait(240)}"
        except subprocess.TimeoutExpired:
            p.kill()
            result = "not finished after 240 s"
        out.seek(0)
        text = out.read().decode("utf-8", "replace").replace("\r\n", "\n")
    for line in text.splitlines():               # (what is good to know also when all is well)
        if line.startswith("NOTE ") and os.environ.get("GITHUB_ACTIONS"):
            print(f"::notice title=Test windows {name}::{line[5:]}")
    good = result == "exit code 0"
    print(f"=== {name}: {result}, {time.time() - t:.0f} s\n{text}", flush=True)
    if not good:
        bad.append(name)
        lines = text.splitlines()
        said = [x[:2500] for x in lines if x.startswith("FAIL")] + ["..."] + [x[:300] for x in lines[-12:]]
        if os.environ.get("GITHUB_ACTIONS"):
            note = "\n".join([result] + said)[:3800]
            print(f"::error title=Test windows {name}::" + note.replace("%", "%25").replace("\r", "").replace("\n", "%0A"), flush=True)
print("failed: " + ", ".join(bad) if bad else "all parts passed")
sys.exit(1 if bad else 0)
