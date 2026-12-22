"""The single-file build (tools/build_qt_single.py -> ffrec.qt.vNN.py): builds it, runs it in an empty
cache/config, checks the .ui files are seeded, kept when edited, restored by --reset-ui, and that
--extract gives back exactly the sources."""
import os, subprocess, sys, tempfile, filecmp
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ok = bad = 0
def check(name, cond):
    global ok, bad
    print(("ok   " if cond else "FAIL ") + name)
    ok, bad = ok + bool(cond), bad + (not cond)

tmp = Path(tempfile.mkdtemp())
subprocess.run([sys.executable, ROOT / "tools/build_qt_single.py", "99", tmp], check=True, capture_output=True)
single = tmp / "ffrec.qt.v99.py"
check("1a single file built", single.exists() and single.stat().st_size > 100_000)
env = dict(os.environ, XDG_CACHE_HOME=str(tmp / "cache"), XDG_CONFIG_HOME=str(tmp / "cfg"), QT_QPA_PLATFORM="offscreen")
def run(*a):
    return subprocess.run([sys.executable, single, "--presets", str(tmp / "p.json"), *a], env=env, capture_output=True, text=True, timeout=120)

r = run("--screenshot", str(tmp / "s.png"), "--tab", "output")
check("2a starts from an empty cache and draws the window", r.returncode == 0 and (tmp / "s.png").stat().st_size > 5000)
ui = tmp / "cfg/ffrec-qt/ui"
src_ui = sorted(p.name for p in (ROOT / "qt/ui").glob("*.ui"))
check("2b all .ui files copied to the config folder", sorted(p.name for p in ui.glob("*.ui")) == src_ui)
(ui / "log_tab.ui").write_text((ui / "log_tab.ui").read_text() + "\n<!-- mine -->\n")
run("--screenshot", str(tmp / "s2.png"))
check("3a an edited .ui file is kept on the next start", "<!-- mine -->" in (ui / "log_tab.ui").read_text())
run("--reset-ui", "--screenshot", str(tmp / "s3.png"))
check("3b --reset-ui restores it", "<!-- mine -->" not in (ui / "log_tab.ui").read_text())
check("3c ... and keeps the edited one as .bak", "<!-- mine -->" in (ui / "log_tab.ui.bak").read_text())
# an older build whose Log layout was different: the layouts nobody edited get the new version, the edited one stays
cache = tmp / "cache/ffrec-qt"
new = next(cache.glob("v99-*"))
old = cache / "v98-0123456789ab"
new.rename(old)
for name in ("log_tab.ui", "audio_tab.ui"):
    for folder in (old / "qt/ui", ui):
        (folder / name).write_text("<!-- old original -->")
(ui / "audio_tab.ui").write_text((ROOT / "qt/ui/audio_tab.ui").read_text() + "\n<!-- mine -->\n")
r = run("--screenshot", str(tmp / "s4.png"))
check("3d a new build updates a layout that was never edited", r.returncode == 0
      and (ui / "log_tab.ui").read_bytes() == (ROOT / "qt/ui/log_tab.ui").read_bytes())
check("3e ... and leaves an edited one alone", "<!-- mine -->" in (ui / "audio_tab.ui").read_text())
d = tmp / "src"
subprocess.run([sys.executable, single, "--extract", str(d)], env=env, check=True, capture_output=True)
check("4a --extract gives ffrec.py unchanged", filecmp.cmp(d / "ffrec.py", ROOT / "ffrec.py", shallow=False))
same = all(filecmp.cmp(p, d / "qt" / p.name, shallow=False) for p in (ROOT / "qt").glob("*.py"))
same &= all(filecmp.cmp(p, d / "qt/ui" / p.name, shallow=False) for p in (ROOT / "qt/ui").glob("*.ui"))
check("4b ... and the qt sources unchanged", same)
print(f"=== {ok} passed, {bad} failed")
sys.exit(1 if bad else 0)
