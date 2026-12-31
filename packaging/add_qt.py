#!/usr/bin/env python3
"""Second step of the AppImage: put Qt (PySide6) and the program into the AppDir that build_appdir.py made, or
into the content of an older ffrec AppImage. Run: add_qt.py <version> <AppDir> <PySide6 folder> [folder with libraries]
Only the parts of Qt that ffrec uses are taken. Libraries that Qt expects from the system are taken from the last
argument, or from this system."""
import glob
import os
import re
import shutil
import subprocess
import sys

from copy_program import copy_program

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import languages  # noqa: E402

VERSION, AD, PYSIDE = sys.argv[1], os.path.abspath(sys.argv[2]), os.path.abspath(sys.argv[3])
FROM = sys.argv[4:5] + ["/usr/lib/x86_64-linux-gnu"]
PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = f"{AD}/usr/lib/x86_64-linux-gnu"
SITE = f"{AD}/usr/lib/python3/dist-packages"
MODULES = ("QtCore", "QtGui", "QtWidgets", "QtUiTools", "QtSvg", "QtTest")
PLUGINS = ("platforms/libqwayland*", "platforms/libqxcb*", "platforms/libqoffscreen*", "iconengines/libqsvgicon*",
           "imageformats/libqsvg*", "imageformats/libqjpeg*", "imageformats/libqgif*", "imageformats/libqwebp*",
           "imageformats/libqico*", "platforminputcontexts/libibus*", "platforminputcontexts/libcompose*",
           "platformthemes/*", "wayland-decoration-client/*", "wayland-shell-integration/libxdg-shell*")
# from the computer it runs on: the C library, and what belongs to the graphics driver
SYSTEM = re.compile(r"^(ld-linux.*|lib(c|m|dl|pthread|rt|util|resolv|stdc\+\+|gcc_s|udev|crypt|GL|GLX|EGL|OpenGL|GLESv2|"
                    r"GLdispatch|gbm|drm)\.so.*)$")


def patchelf(*args):
    r = subprocess.run([os.environ.get("PATCHELF", "patchelf"), *args], capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"patchelf {' '.join(args)}: {r.stderr}")
    return r.stdout.split()


# ---- Qt: the modules, the plugins and every library they need
for name in ("PySide6", "shiboken6"):
    shutil.rmtree(f"{SITE}/{name}", ignore_errors=True)
SHIBOKEN = os.path.join(os.path.dirname(PYSIDE), "shiboken6")
queue = [f"{PYSIDE}/{m}.abi3.so" for m in MODULES] + glob.glob(f"{SHIBOKEN}/*.so*")
for pattern in PLUGINS:
    found = glob.glob(f"{PYSIDE}/Qt/plugins/{pattern}")
    if not found:
        sys.exit(f"This PySide6 has no plugin {pattern}")
    queue += found
taken, missing = {}, set()
while queue:
    src = queue.pop()
    if src in taken:
        continue
    base = os.path.dirname(PYSIDE)
    dst = os.path.join(SITE, os.path.relpath(src, base)) if src.startswith(base) else os.path.join(LIB, os.path.basename(src))
    taken[src] = dst
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copy2(os.path.realpath(src), dst)
    for need in patchelf("--print-needed", src):
        if SYSTEM.match(need) or (os.path.exists(f"{LIB}/{need}") and not need.startswith("libQt6")):
            continue
        where = next((f"{d}/{need}" for d in (f"{PYSIDE}/Qt/lib", PYSIDE, SHIBOKEN, *FROM) if os.path.exists(f"{d}/{need}")), None)
        if where:
            queue.append(where)
        else:
            missing.add(need)
if missing:
    sys.exit("Missing libraries (apt install the packages that have them): " + ", ".join(sorted(missing)))
for folder in (PYSIDE, SHIBOKEN):                          # the Python part; the .pyi files are only for editors
    for p in glob.glob(f"{folder}/*.py"):
        shutil.copy2(p, os.path.join(SITE, os.path.basename(folder)))
for p in taken.values():
    here = os.path.dirname(p)
    places = [LIB] if here == LIB else [f"{SITE}/PySide6/Qt/lib", f"{SITE}/PySide6", f"{SITE}/shiboken6", LIB]
    patchelf("--force-rpath", "--set-rpath", ":".join("$ORIGIN/" + os.path.relpath(d, here) for d in places), p)

# ---- the texts of Qt itself (buttons, the windows that choose files) in the languages of ffrec
os.makedirs(f"{SITE}/PySide6/Qt/translations", exist_ok=True)
for po in glob.glob(f"{PROJECT}/languages/*.po"):
    for name in languages.qt_files(os.path.basename(po)[:-3], f"{PYSIDE}/Qt/translations")[:1]:
        shutil.copy2(f"{PYSIDE}/Qt/translations/{name}", f"{SITE}/PySide6/Qt/translations")

# ---- a shared window or a selected area is cut out by this part of GStreamer, which an older AppImage does not have
crop = f"{LIB}/gstreamer-1.0/libgstvideocrop.so"
if not os.path.exists(crop):
    where = next((p for d in FROM for p in (f"{d}/libgstvideocrop.so", f"{d}/gstreamer-1.0/libgstvideocrop.so") if os.path.exists(p)), None)
    if not where:
        sys.exit("Missing libgstvideocrop.so (apt install gstreamer1.0-plugins-good)")
    shutil.copy2(where, crop)
    patchelf("--force-rpath", "--set-rpath", "$ORIGIN/..", crop)

# ---- the played sound of cameras and files needs pacat, which is paplay with another name; an older AppImage has only paplay
if not os.path.exists(f"{AD}/usr/bin/pacat"):
    shutil.copy2(f"{AD}/usr/bin/paplay", f"{AD}/usr/bin/pacat")

# ---- an older AppImage had Tk
for p in (f"{AD}/usr/share/tcltk", f"{AD}/usr/lib/python3.12/tkinter"):
    shutil.rmtree(p, ignore_errors=True)
for p in glob.glob(f"{AD}/usr/lib/python3.12/lib-dynload/_tkinter*") + glob.glob(f"{LIB}/libt[ck]l*8.6*") + glob.glob(f"{LIB}/libtk8.6*") + glob.glob(f"{LIB}/libBLT*"):
    os.remove(p)

# ---- the program
copy_program(f"{AD}/usr/share/ffrec")

# ---- the launcher and the desktop file
s = open(f"{AD}/AppRun").read()
s = re.sub(r'\nexport T(CL|K)_LIBRARY=.*', "", s)
s = re.sub(r'\nexport GTK_USE_PORTAL.*|\n# the font and .*', "", s)
s, n = re.subn(r'\nexec .*\n', '''
# the font and the light or dark look, asked from the desktop: the GTK in this image cannot read them by itself
export GTK_USE_PORTAL=1
exec "$APPDIR/usr/bin/python3.12" "$APPDIR/usr/share/ffrec/qt/ffrec_qt.py" "$@"
''', s)
assert n == 1
open(f"{AD}/AppRun", "w").write(s.replace("(Python, Tk, GTK,", "(Python, Qt, GTK,"))
for p in ("ffrec.png", ".DirIcon", "usr/share/icons/hicolor/256x256/apps/ffrec.png"):
    shutil.copyfile(f"{PROJECT}/qt/ffrec.png", f"{AD}/{p}")
d = open(f"{AD}/ffrec.desktop").read()
d = re.sub(r"\(v[0-9.]*\)", f"({VERSION})", d)
d = re.sub(r"X-AppImage-Version=.*", f"X-AppImage-Version={VERSION}", d)
open(f"{AD}/ffrec.desktop", "w").write(d)
size = sum(os.path.getsize(p) for p in taken.values())
print(f"Qt added: {len(taken)} files, {size / 1e6:.0f} MB; libraries from outside PySide6: "
      + ", ".join(sorted(os.path.basename(p) for p in taken.values() if p.startswith(LIB))))
