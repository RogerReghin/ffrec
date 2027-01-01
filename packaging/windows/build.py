"""Make the packages for Windows: the program with its own Python, Qt (PyInstaller) and ffmpeg. There are two, like the AppImages:
ffrec.vX.Y.Z.windows.zip with ffmpeg 6.1, and ffrec.vX.Y.Z-ffmpeg8.windows.zip with ffmpeg 8, for WHIP.
Run it on Windows, with a Python that has PySide6-Essentials and pyinstaller:   python packaging/windows/build.py [--ffmpeg FOLDER]
The builds of FFmpeg named below are downloaded and checked. With --ffmpeg there is only the first package, with the files of that folder."""
import argparse
import ast
import hashlib
import importlib.util
import os
import re
import shutil
import struct
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packaging"))
from copy_program import copy_program  # noqa: E402

# {version: (what the name of the package gets, SHA-256 of the download, the source code: from the README.txt of that build)}
FFMPEG = {"6.1.1": ("", "742e32fc9f92681f9f254b925e1b613fdd8074ba40749d4879aefdb009b94cc5", "https://github.com/FFmpeg/FFmpeg/commit/e38092ef93"),
          "8.1.2": ("-ffmpeg8", "db580001caa24ac104c8cb856cd113a87b0a443f7bdf47d8c12b1d740584a2ec", "https://github.com/FFmpeg/FFmpeg/commit/38b88335f9")}
FFMPEG_URL = "https://github.com/GyanD/codexffmpeg/releases/download/{0}/ffmpeg-{0}-essentials_build.zip"
WORK, EXE = ROOT / "build", ".exe" if os.name == "nt" else ""
# What one system does not have. ffrec does without PIL, and without audioop, which left Python in 3.13.
OTHER_SYSTEMS = {"fcntl", "winsound", "winreg", "gi", "gi.repository", "PIL", "audioop"}
README = """ffrec {version} for Windows 10 and 11
===================================

1. Unpack the .zip first: right-click it and choose Extract All. ffrec cannot start from inside the .zip.
2. Open the folder "ffrec" and double-click ffrec.exe. There is nothing to install.
3. Windows may show "Windows protected your PC", because the program is not signed: choose More info, then Run anyway.

Keep all the files of this folder together. You can put the folder where you like. To find ffrec in the Start menu: right-click ffrec.exe, Pin to Start.
A new version: unpack it into a new folder and delete the old one. Your presets stay. To remove ffrec, delete its folder.

ffrec hides itself while it records, when that is chosen: the red dot near the clock (maybe behind the arrow ^) brings it back and stops the recording.

If the cameras or microphones cannot be opened: Windows settings, Privacy (Windows 11: Privacy & security), Camera and Microphone:
desktop apps must be allowed to use them.

Your presets are in %APPDATA%\\ffrec. The recordings go to your Videos folder.

ffrec is free software under the MIT license: see LICENSE.txt.

The folder "ffmpeg" has FFmpeg, a program of its own under the GNU General Public License, version 3 (see ffmpeg\\LICENSE.txt), built by
www.gyan.dev. Its source code: {source}
How it was built, with which libraries: ffmpeg\\README.txt
"""


def imports(folder):
    """The modules that the program takes from Python and Qt. PyInstaller cannot see them: the program is not part of the .exe."""
    own = {p.stem for p in folder.rglob("*.py")} | {p.parent.name for p in folder.rglob("__init__.py")}
    found = set()
    for path in folder.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                found |= {a.name for a in node.names}
            elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
                found.add(node.module)
                found |= {f"{node.module}.{a.name}" for a in node.names if node.module == "PySide6"}
    found = {m for m in found if m.split(".")[0] not in own}
    missing = {m for m in found if not importlib.util.find_spec(m.split(".")[0])}
    if lost := missing - OTHER_SYSTEMS:
        raise SystemExit(f"This Python does not have: {', '.join(sorted(lost))}")
    return sorted(found - missing)


def icon(png, ico):
    """An .ico file with every size that Windows asks for. (With only the large one, the taskbar of Windows 11 showed the icon of an unknown
    program.) The small ones are written as plain pixels, which everything in Windows can read, and the large one is the .png as it is."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage
    picture, parts = QImage(str(png)), []
    for size in (16, 20, 24, 32, 40, 48, 64, 96, 128):
        small = picture.scaled(size, size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation).convertToFormat(QImage.Format_ARGB32)
        rows = [bytes(small.constScanLine(y))[:size * 4] for y in reversed(range(size))]
        mask = bytes((size + 31) // 32 * 4 * size)                               # (not used: the pixels say how transparent they are)
        parts.append((size, struct.pack("<IiiHHIIiiII", 40, size, size * 2, 1, 32, 0, size * size * 4 + len(mask), 0, 0, 0, 0) + b"".join(rows) + mask))
    parts.append((picture.width(), png.read_bytes()))
    head, at = struct.pack("<HHH", 0, 1, len(parts)), 6 + 16 * len(parts)
    for size, data in parts:
        head += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), at)
        at += len(data)
    ico.write_bytes(head + b"".join(data for _size, data in parts))


def get_ffmpeg(number):
    """Download this version of FFmpeg and unpack what is needed, into build/ffmpeg6 or build/ffmpeg8 (the tests take it from there too)."""
    url, target = FFMPEG_URL.format(number), WORK / f"ffmpeg{number.split('.')[0]}"
    file = WORK / url.rsplit("/", 1)[1]
    if not file.exists():
        print("Downloading", url, flush=True)
        urllib.request.urlretrieve(url, file)
    if hashlib.sha256(file.read_bytes()).hexdigest() != FFMPEG[number][1]:
        file.unlink()
        raise SystemExit(f"The download of ffmpeg {number} is not the file that was expected.")
    shutil.rmtree(target, ignore_errors=True)
    target.mkdir()
    with zipfile.ZipFile(file) as z:
        for name in z.namelist():
            to = {"ffmpeg.exe": "ffmpeg.exe", "ffprobe.exe": "ffprobe.exe", "LICENSE": "LICENSE.txt", "README.txt": "README.txt"}.get(name.rsplit("/", 1)[-1])
            if to:
                with z.open(name) as a, open(target / to, "wb") as b:
                    shutil.copyfileobj(a, b)
    return target


def pack(out, version, name, ffmpeg, source):
    """The .zip of the program in out/ffrec, with the ffmpeg of this folder."""
    folder, result = out / "ffrec", ROOT / f"ffrec.{version}{name}.windows.zip"
    shutil.rmtree(folder / "ffmpeg", ignore_errors=True)
    shutil.copytree(ffmpeg, folder / "ffmpeg")
    (folder / "README.txt").write_text(README.format(version=version, source=source), encoding="utf-8", newline="\r\n")
    result.unlink(missing_ok=True)
    with zipfile.ZipFile(result, "w", zipfile.ZIP_DEFLATED) as z:
        for path in sorted(folder.rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts:
                z.write(path, path.relative_to(out))
    print(f"{result.name}: {result.stat().st_size / 1e6:.0f} MB", flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--ffmpeg", help="make only the first package, with the files of this folder")
    args = ap.parse_args()
    version = re.search(r'^APP_VERSION = "(.*)"', (ROOT / "ffrec.py").read_text(encoding="utf-8"), re.M).group(1)
    WORK.mkdir(exist_ok=True)
    app, out = WORK / "app", WORK / "out"
    copy_program(str(app))
    shutil.rmtree(out, ignore_errors=True)
    icon(ROOT / "qt/ffrec.png", WORK / "ffrec.ico")
    hidden = imports(app)
    print("From Python and Qt:", " ".join(hidden), flush=True)
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--log-level", "WARN", "--onedir", "--windowed", "--name", "ffrec",
                    *(["--icon", str(WORK / "ffrec.ico")] if EXE else []),
                    "--distpath", str(out), "--workpath", str(WORK / "pyinstaller"), "--specpath", str(WORK), "--add-data", f"{app}{os.pathsep}app",
                    *(x for m in hidden for x in ("--hidden-import", m)), str(ROOT / "packaging/windows/start.py")], check=True)
    folder = out / "ffrec"
    for po in (ROOT / "languages").glob("*.po"):                                 # (the texts of Qt itself; PyInstaller takes them along)
        import PySide6
        names = f"qtbase_{po.stem.split('_')[0]}*.qm"
        if any(Path(PySide6.__file__).parent.rglob(names)) and not any(folder.rglob(names)):
            raise SystemExit(f"The package has no Qt texts for {po.stem}")
    (folder / "LICENSE.txt").write_text((ROOT / "LICENSE").read_text(encoding="utf-8"), encoding="utf-8", newline="\r\n")
    if args.ffmpeg:
        pack(out, version, "", args.ffmpeg, "see ffmpeg.org")
        return
    for number, (name, _sum, source) in FFMPEG.items():
        pack(out, version, name, get_ffmpeg(number), source)


if __name__ == "__main__":
    main()
