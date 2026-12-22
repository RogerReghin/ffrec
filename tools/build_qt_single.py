#!/usr/bin/env python3
"""Build ffrec.qt.v1.NN.P.py: ONE file with the ffrec core, the Qt window and the .ui files inside.
Usage: python3 tools/build_qt_single.py [version] [out_dir]     (the version is APP_VERSION of ffrec.py if not given)"""
import base64, hashlib, io, re, sys, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
num = (sys.argv[1] if len(sys.argv) > 1 else
       re.search(r'^APP_VERSION = "(.*?)"', (ROOT / "ffrec.py").read_text(), re.M)[1]).lstrip("v")
out = Path(sys.argv[2] if len(sys.argv) > 2 else ROOT) / f"ffrec.qt.v{num}.py"

buf = io.BytesIO()
with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
    z.write(ROOT / "ffrec.py", "ffrec.py")
    for p in sorted((ROOT / "qt").glob("*.py")):
        z.write(p, f"qt/{p.name}")
    for p in sorted((ROOT / "qt" / "ui").glob("*.ui")):
        z.write(p, f"qt/ui/{p.name}")
blob = buf.getvalue()
digest = hashlib.sha256(blob).hexdigest()[:12]
b64 = base64.b64encode(blob).decode()
lines = "\n".join(b64[i:i + 100] for i in range(0, len(b64), 100))

STUB = '''#!/usr/bin/env python3
"""ffrec Qt (v@NUM@): the ffrec recorder with the Qt window, in ONE file.

Needs:  python3, ffmpeg, PySide6   (pip install PySide6-Essentials)
Run:    python3 ffrec.qt.v@NUM@.py

The window layout lives in .ui files (open them in Qt Designer). They are copied once to
    ~/.config/ffrec-qt/ui
and the program reloads them when you save them, so edit those. Options:
    --reset-ui     put the original .ui files back (your edited ones are saved as *.bak)
    --extract DIR  unpack the whole source tree (ffrec.py, qt/*.py, qt/ui/*.ui) to DIR
    --help         the other options (--presets FILE, --preset NAME, --tab NAME, ...)
The presets are shared with the Tk program.
"""
import base64, io, os, shutil, sys, zipfile
from pathlib import Path

VERSION = "v@NUM@"
DIGEST = "@DIGEST@"
PAYLOAD = """
@BLOB@
"""


def _unzip(dest):
    with zipfile.ZipFile(io.BytesIO(base64.b64decode("".join(PAYLOAD.split())))) as z:
        z.extractall(dest)


def _main():
    args = sys.argv[1:]
    if "--extract" in args:
        i = args.index("--extract")
        dest = Path(args[i + 1]) if i + 1 < len(args) else Path("ffrec-qt-src")
        _unzip(dest)
        print("source tree written to", dest.resolve())
        return 0
    try:
        import PySide6  # noqa: F401
    except ImportError:
        sys.exit("PySide6 is missing.  Install it with:  pip install PySide6-Essentials\\n"
                 "(on Zorin/Ubuntu 24.04: pip install --break-system-packages PySide6-Essentials, or use a venv)")
    cache = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "ffrec-qt" / (VERSION + "-" + DIGEST)
    uidir = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "ffrec-qt" / "ui"
    if not (cache / "ffrec.py").exists():
        tmp = cache.with_name(cache.name + ".tmp%d" % os.getpid())
        shutil.rmtree(tmp, ignore_errors=True)
        _unzip(tmp)
        try:
            tmp.rename(cache)
        except OSError:                      # another instance got there first
            shutil.rmtree(tmp, ignore_errors=True)
        # a layout that is still the original of an older build was never edited: replace it with the new one
        for f in (cache / "qt" / "ui").glob("*.ui"):
            mine = uidir / f.name
            if mine.exists() and any(o.read_bytes() == mine.read_bytes()
                                     for o in cache.parent.glob("v*-*/qt/ui/" + f.name)):
                shutil.copy2(f, mine)
        for old in cache.parent.glob("v*-*"):      # drop the code of older builds
            if old != cache and ".tmp" not in old.name:
                shutil.rmtree(old, ignore_errors=True)
    uidir.mkdir(parents=True, exist_ok=True)
    reset = "--reset-ui" in args
    if reset:
        args.remove("--reset-ui")
    for src in sorted((cache / "qt" / "ui").glob("*.ui")):
        dst = uidir / src.name
        if reset and dst.exists() and dst.read_bytes() != src.read_bytes():
            shutil.copy2(dst, dst.with_suffix(".ui.bak"))
        if reset or not dst.exists():
            shutil.copy2(src, dst)
    if not any(a == "--ui-dir" or a.startswith("--ui-dir=") for a in args):
        args += ["--ui-dir", str(uidir)]
    sys.path.insert(0, str(cache / "qt"))
    import ffrec_qt
    return ffrec_qt.main(args)


if __name__ == "__main__":
    sys.exit(_main())
'''
src = STUB.replace("@NUM@", num).replace("@DIGEST@", digest).replace("@BLOB@", lines)
out.write_text(src)
out.chmod(0o755)
print(out, len(src) // 1024, "KB", digest)
