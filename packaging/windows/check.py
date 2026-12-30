"""Is this package complete, and does it start?   python packaging/windows/check.py ffrec.vX.Y.Z.windows.zip [FOLDER FOR PICTURES]
It is unpacked in a folder with a space and an accent, and started without the Python, Qt and ffmpeg of this computer."""
import filecmp
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packaging"))
from copy_program import copy_program  # noqa: E402

for stream in (sys.stdout, sys.stderr):
    stream.reconfigure(encoding="utf-8", errors="replace")
bad = []


def check(name, cond, extra=""):
    print(("ok    " if cond else "FAIL  ") + name + (f"  [{extra}]" if extra and not cond else ""), flush=True)
    if not cond:
        bad.append(name)
        if os.environ.get("GITHUB_ACTIONS"):
            print(f"::error title=The Windows package::{name}")


work = Path(tempfile.mkdtemp(prefix="ffrec câmera "))
pictures = Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else work / "pictures"
pictures.mkdir(parents=True, exist_ok=True)
with zipfile.ZipFile(sys.argv[1]) as z:
    z.extractall(work)
home, exe = work / "ffrec", ".exe" if os.name == "nt" else ""
if not exe:
    os.chmod(home / "ffrec", 0o755)
version = re.search(r'^APP_VERSION = "(.*)"', (ROOT / "ffrec.py").read_text(encoding="utf-8"), re.M).group(1)
app = next(home.rglob("app/ffrec.py")).parent
copy_program(str(work / "program"))
want = [p.relative_to(work / "program") for p in (work / "program").rglob("*") if p.is_file()]
check("the program is the one of this folder", want and all(filecmp.cmp(work / "program" / p, app / p, shallow=False) for p in want))
check("its version is in the README", version in (home / "README.txt").read_text(encoding="utf-8"))
check("the license of ffrec is there", "MIT License" in (home / "LICENSE.txt").read_text(encoding="utf-8"))
env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("PYTHON", "QT_"))}
env["PATH"] = os.path.join(os.environ.get("WINDIR", "/usr"), "System32" if exe else "bin")
env["APPDATA"] = str(work / "settings")
if exe:
    for name in ("LICENSE.txt", "README.txt", "ffprobe.exe"):
        check(f"ffmpeg has {name}", (home / "ffmpeg" / name).exists())
    r = subprocess.run([home / "ffmpeg/ffmpeg.exe", "-hide_banner", "-encoders"], capture_output=True, text=True, env=env)
    missing = [e for e in ("libx264", "libx265", "libvpx-vp9", "libopus", "libmp3lame", "h264_amf", "h264_qsv", "h264_nvenc", "h264_mf", "hevc_amf", "hevc_qsv", "hevc_nvenc", "hevc_mf") if f" {e} " not in r.stdout]
    check("ffmpeg has the encoders", not missing, str(missing))
# (on a desktop the pictures have the letters of Windows; "offscreen" has none there)
env["QT_QPA_PLATFORM"] = "windows" if exe else "offscreen"
for tab in ("preview", "video", "audio", "effects", "output", "presets"):
    pic = pictures / f"{tab}.png"
    pic.unlink(missing_ok=True)
    try:
        r = subprocess.run([home / f"ffrec{exe}", "--presets", str(work / "p.json"), "--tab", tab, "--screenshot", str(pic)], env=env, capture_output=True, text=True, timeout=90)
        check(f"it draws the tab {tab}", r.returncode == 0 and pic.exists() and pic.stat().st_size > 5000, f"{r.returncode} {r.stderr[-600:]}")
    except subprocess.TimeoutExpired:
        check(f"it draws the tab {tab}", False, "it did not end: a message is waiting?")
p = subprocess.Popen([home / f"ffrec{exe}"], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(12)
check("it starts and keeps running", p.poll() is None, str(p.returncode))
p.kill()
p.wait()
time.sleep(1)
shutil.rmtree(work, ignore_errors=True)
print("The package is good." if not bad else f"{len(bad)} FAILED")
sys.exit(1 if bad else 0)
