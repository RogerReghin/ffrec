#!/usr/bin/env python3
"""Assemble AppDir for ffrec from this (Ubuntu 24.04) system. Run: build_appdir.py <version> <ffrec.py>"""
import os, re, shutil, subprocess, sys, glob, struct, zlib

VERSION, APP = sys.argv[1], sys.argv[2]
ROOT = os.path.dirname(os.path.abspath(__file__))
AD = os.path.join(ROOT, "AppDir")
ARCH = "x86_64-linux-gnu"
LIB = f"{AD}/usr/lib/{ARCH}"
BIN = f"{AD}/usr/bin"

if os.path.isdir(AD):
    shutil.rmtree(AD)
for d in (LIB, BIN, f"{AD}/usr/share/ffrec", f"{AD}/usr/share/glib-2.0"):
    os.makedirs(d, exist_ok=True)

EXCLUDE = re.compile(r"^(ld-linux.*|libc\.so.*|libm\.so.*|libdl\.so.*|libpthread\.so.*|librt\.so.*|libutil\.so.*|"
                     r"libresolv\.so.*|libnsl\.so.*|libanl\.so.*|libnss_.*|libthread_db.*|libBrokenLocale.*|"
                     r"libGL\.so.*|libGLX.*|libEGL.*|libOpenGL.*|libGLESv2.*|libGLdispatch.*|libgbm\.so.*|"
                     r"libdrm\.so.*|libstdc\+\+\.so.*|libgcc_s\.so.*|libudev\.so.*|libcrypt\.so.*)$")

def is_elf(p):
    try:
        with open(p, "rb") as f:
            return f.read(4) == b"\x7fELF"
    except OSError:
        return False

copied = {}   # basename -> source

def copy_lib(src):
    name = os.path.basename(src)
    if EXCLUDE.match(name) or name in copied:
        return False
    dst = os.path.join(LIB, name)
    shutil.copy2(os.path.realpath(src), dst)
    copied[name] = src
    return True

def closure(files):
    """Copy every shared library the given ELF files need (transitively)."""
    queue = list(files)
    seen = set()
    while queue:
        f = queue.pop()
        if f in seen:
            continue
        seen.add(f)
        out = subprocess.run(["ldd", f], capture_output=True, text=True).stdout
        for line in out.splitlines():
            m = re.match(r"\s*(\S+) => (\S+) \(", line)
            if not m:
                if "not found" in line:
                    print("   NOT FOUND for", f, ":", line.strip())
                continue
            name, path = m.groups()
            if EXCLUDE.match(name):
                continue
            if copy_lib(path):
                queue.append(os.path.join(LIB, os.path.basename(path)))

def copy_tree(src, dst, ignore=None):
    shutil.copytree(src, dst, symlinks=True, ignore=ignore, dirs_exist_ok=True)

elfs = []

# ---- programs
for exe in ("ffmpeg", "ffprobe", "v4l2-ctl", "pactl", "paplay", "xrandr", "gst-launch-1.0", "gst-inspect-1.0"):
    p = shutil.which(exe, path="/usr/bin")
    shutil.copy2(p, f"{BIN}/{exe}")
    elfs.append(f"{BIN}/{exe}")
shutil.copy2(os.path.realpath("/usr/bin/python3.12"), f"{BIN}/python3.12")
elfs.append(f"{BIN}/python3.12")
os.symlink("python3.12", f"{BIN}/python3")
sc = f"/usr/lib/{ARCH}/gstreamer1.0/gstreamer-1.0/gst-plugin-scanner"
os.makedirs(f"{LIB}/gstreamer-1.0", exist_ok=True)
shutil.copy2(sc, f"{LIB}/gstreamer-1.0/gst-plugin-scanner")
elfs.append(f"{LIB}/gstreamer-1.0/gst-plugin-scanner")
q = f"/usr/lib/{ARCH}/gdk-pixbuf-2.0/gdk-pixbuf-query-loaders"
shutil.copy2(q, f"{BIN}/gdk-pixbuf-query-loaders")
elfs.append(f"{BIN}/gdk-pixbuf-query-loaders")

# ---- Python (stdlib without tests/demos) and the GObject bindings
skip = shutil.ignore_patterns("test", "tests", "idlelib", "turtledemo", "lib2to3", "ensurepip", "__pycache__", "*.pyc", "config-3.12-x86_64-linux-gnu")
copy_tree("/usr/lib/python3.12", f"{AD}/usr/lib/python3.12", ignore=skip)
os.makedirs(f"{AD}/usr/lib/python3/dist-packages", exist_ok=True)
copy_tree("/usr/lib/python3/dist-packages/gi", f"{AD}/usr/lib/python3/dist-packages/gi", ignore=shutil.ignore_patterns("__pycache__"))
for p in glob.glob(f"{AD}/usr/lib/python3.12/lib-dynload/*.so") + glob.glob(f"{AD}/usr/lib/python3/dist-packages/gi/*.so"):
    elfs.append(p)
# Tcl/Tk scripts
os.makedirs(f"{AD}/usr/share/tcltk", exist_ok=True)
for d in ("tcl8.6", "tk8.6"):
    copy_tree(f"/usr/share/tcltk/{d}", f"{AD}/usr/share/tcltk/{d}")

# ---- GObject typelibs, GTK/AppIndicator libraries, schemas
copy_tree(f"/usr/lib/{ARCH}/girepository-1.0", f"{LIB}/girepository-1.0")
for lib in ("libgtk-3.so.0", "libgdk-3.so.0", "libgdk_pixbuf-2.0.so.0", "libayatana-appindicator3.so.1",
            "libayatana-indicator3.so.7", "libayatana-ido3-0.4.so.0", "libdbusmenu-glib.so.4",
            "libdbusmenu-gtk3.so.4", "libgirepository-1.0.so.1", "libgio-2.0.so.0", "libatk-1.0.so.0",
            "libatk-bridge-2.0.so.0", "libpangocairo-1.0.so.0", "libpangoft2-1.0.so.0", "libcairo-gobject.so.2",
            "libharfbuzz-gobject.so.0"):
    p = f"/usr/lib/{ARCH}/{lib}"
    if os.path.exists(p):
        elfs.append(p)
copy_tree(f"/usr/lib/{ARCH}/gdk-pixbuf-2.0", f"{LIB}/gdk-pixbuf-2.0", ignore=shutil.ignore_patterns("gdk-pixbuf-query-loaders", "loaders.cache"))
elfs += glob.glob(f"{LIB}/gdk-pixbuf-2.0/2.10.0/loaders/*.so")
os.makedirs(f"{LIB}/gio/modules", exist_ok=True)
copy_tree("/usr/share/glib-2.0/schemas", f"{AD}/usr/share/glib-2.0/schemas")
if os.path.isdir("/usr/share/X11/locale"):
    copy_tree("/usr/share/X11/locale", f"{AD}/usr/share/X11/locale")

# ---- GStreamer: just the plugins ffrec's pipeline needs, plus PipeWire's own modules
gst_src = f"/usr/lib/{ARCH}/gstreamer-1.0"
for plug in ("libgstcoreelements.so", "libgstpipewire.so", "libgstvideoconvertscale.so",
             "libgstvideorate.so", "libgstvideoscale.so", "libgstvideoconvert.so", "libgsttypefindfunctions.so"):
    if os.path.exists(f"{gst_src}/{plug}"):
        shutil.copy2(f"{gst_src}/{plug}", f"{LIB}/gstreamer-1.0/{plug}")
        elfs.append(f"{LIB}/gstreamer-1.0/{plug}")
for d in ("spa-0.2", "pipewire-0.3"):
    copy_tree(f"/usr/lib/{ARCH}/{d}", f"{LIB}/{d}")
    elfs += [p for p in glob.glob(f"{LIB}/{d}/**/*.so", recursive=True)]

# ---- shared libraries, the whole closure
print("copying libraries ...")
closure(elfs)
# libraries were copied flat: make sure the ELF list is complete for rpath patching
all_elf = [os.path.join(dp, f) for dp, _d, fs in os.walk(AD) for f in fs
           if os.path.isfile(os.path.join(dp, f)) and not os.path.islink(os.path.join(dp, f)) and is_elf(os.path.join(dp, f))]
print(len(all_elf), "ELF files")
for p in all_elf:
    rel = os.path.relpath(LIB, os.path.dirname(p))
    rp = "$ORIGIN" if rel == "." else "$ORIGIN/" + rel
    r = subprocess.run(["patchelf", "--force-rpath", "--set-rpath", rp, p], capture_output=True, text=True)
    if r.returncode:
        print("   rpath not set (skipped):", os.path.relpath(p, AD), r.stderr.strip()[:80])

# ---- the application, icon, desktop file, AppRun
shutil.copy2(APP, f"{AD}/usr/share/ffrec/ffrec.py")
subprocess.run([f"{BIN}/python3.12", "-I", "-m", "py_compile", f"{AD}/usr/share/ffrec/ffrec.py"], check=False,
               env={"PYTHONHOME": f"{AD}/usr"})

def png(path, size=256):
    rows = []
    c = (size - 1) / 2
    R = size * 0.46
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            dx, dy = abs(x - c), abs(y - c)
            # rounded square background
            k = size * 0.42
            ex, ey = max(dx - k, 0), max(dy - k, 0)
            inside = (ex * ex + ey * ey) ** 0.5 <= size * 0.08 + 0.5 and dx <= size * 0.5 and dy <= size * 0.5
            d = (dx * dx + dy * dy) ** 0.5
            if not inside:
                row += bytes((0, 0, 0, 0))
            elif d <= size * 0.22:
                row += bytes((220, 38, 38, 255))
            elif d <= size * 0.30 and d >= size * 0.27:
                row += bytes((245, 245, 247, 255))
            else:
                row += bytes((31, 35, 40, 255))
        rows.append(bytes(row))
    raw = b"".join(rows)
    def chunk(t, d):
        b = t + d
        return struct.pack(">I", len(d)) + b + struct.pack(">I", zlib.crc32(b) & 0xffffffff)
    data = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))
    open(path, "wb").write(data)

png(f"{AD}/ffrec.png")
shutil.copy2(f"{AD}/ffrec.png", f"{AD}/.DirIcon")
os.makedirs(f"{AD}/usr/share/icons/hicolor/256x256/apps", exist_ok=True)
shutil.copy2(f"{AD}/ffrec.png", f"{AD}/usr/share/icons/hicolor/256x256/apps/ffrec.png")
open(f"{AD}/ffrec.desktop", "w").write(f"""[Desktop Entry]
Type=Application
Name=ffrec
GenericName=Webcam and Screen Recorder
Comment=Record webcam or desktop with ffmpeg ({VERSION})
Exec=ffrec
Icon=ffrec
Terminal=false
Categories=AudioVideo;Video;Recorder;
StartupWMClass=ffrec
X-AppImage-Version={VERSION}
""")
open(f"{AD}/AppRun", "w").write(r'''#!/bin/sh
# ffrec AppImage launcher: everything (Python, Tk, GTK, ffmpeg, GStreamer, tools) comes from this image.
HERE="$(dirname "$(readlink -f "$0")")"
export APPDIR="${APPDIR:-$HERE}"
export FFREC_BUNDLE="$APPDIR"
export FFREC_ORIG_XDG_DATA_DIRS="${XDG_DATA_DIRS:-/usr/local/share:/usr/share}"
L="$APPDIR/usr/lib/x86_64-linux-gnu"
if [ -n "$FFREC_USE_SYSTEM_TOOLS" ]; then   # prefer the system's ffmpeg/v4l2-ctl/... when set
    export PATH="$PATH:$APPDIR/usr/bin"
else
    export PATH="$APPDIR/usr/bin:$PATH"
fi
export PYTHONHOME="$APPDIR/usr"
export PYTHONPATH="$APPDIR/usr/lib/python3/dist-packages"
export PYTHONDONTWRITEBYTECODE=1
export TCL_LIBRARY="$APPDIR/usr/share/tcltk/tcl8.6"
export TK_LIBRARY="$APPDIR/usr/share/tcltk/tk8.6"
export XLOCALEDIR="$APPDIR/usr/share/X11/locale"
export GI_TYPELIB_PATH="$L/girepository-1.0"
export GSETTINGS_SCHEMA_DIR="$APPDIR/usr/share/glib-2.0/schemas"
export GIO_MODULE_DIR="$L/gio/modules"
export GST_PLUGIN_SYSTEM_PATH_1_0="$L/gstreamer-1.0"
export GST_PLUGIN_PATH_1_0="$L/gstreamer-1.0"
export GST_PLUGIN_SCANNER="$L/gstreamer-1.0/gst-plugin-scanner"
export SPA_PLUGIN_DIR="$L/spa-0.2"
export PIPEWIRE_MODULE_DIR="$L/pipewire-0.3"
CACHE="${XDG_CACHE_HOME:-$HOME/.cache}/ffrec"
mkdir -p "$CACHE" 2>/dev/null
export GST_REGISTRY_1_0="$CACHE/gst-registry.bin"
# the GdkPixbuf loader list must contain absolute paths: build it for where this image is mounted
export GDK_PIXBUF_MODULEDIR="$L/gdk-pixbuf-2.0/2.10.0/loaders"
export GDK_PIXBUF_MODULE_FILE="$CACHE/pixbuf-loaders-$(printf %s "$APPDIR" | cksum | cut -d' ' -f1).cache"
if [ ! -s "$GDK_PIXBUF_MODULE_FILE" ]; then
    "$APPDIR/usr/bin/gdk-pixbuf-query-loaders" > "$GDK_PIXBUF_MODULE_FILE" 2>/dev/null
fi
# VAAPI drivers are hardware specific: use the ones installed on this computer
: "${LIBVA_DRIVERS_PATH:=/usr/lib/x86_64-linux-gnu/dri:/usr/lib/dri:/usr/lib64/dri}"
export LIBVA_DRIVERS_PATH
exec "$APPDIR/usr/bin/python3.12" "$APPDIR/usr/share/ffrec/ffrec.py" "$@"
''')
os.chmod(f"{AD}/AppRun", 0o755)

tot = sum(os.path.getsize(os.path.join(dp, f)) for dp, _d, fs in os.walk(AD) for f in fs if not os.path.islink(os.path.join(dp, f)))
print(f"AppDir ready: {tot/1e6:.0f} MB, {len(copied)} libraries bundled")
