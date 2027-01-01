#!/bin/bash
# Is this AppImage complete, and does it start? With --tests, the test suite also runs with its Python, Qt and ffmpeg.
#   packaging/check_appimage.sh ffrec.vX.Y.Z.appimage [--tests]
set -e
IMAGE=$(readlink -f "$1")
ROOT=$(cd "$(dirname "$0")/.." && pwd)
WORK=$(mktemp -d); trap 'rm -rf "$WORK"' EXIT
mkdir "$WORK/tmp"; export TMPDIR=$WORK/tmp     # also for the AppImage and the tests, so that nothing stays behind
bad=0
say() { if [ "$1" = 0 ]; then echo "ok    $2"; else echo "FAIL  $2"; bad=1; if [ -n "$GITHUB_ACTIONS" ]; then echo "::error title=The AppImage::$2"; fi; fi; }
cd "$WORK"
"$IMAGE" --appimage-extract >/dev/null
A=$WORK/squashfs-root
VERSION=$(sed -n 's/^APP_VERSION = "\(.*\)"/\1/p' "$ROOT/ffrec.py")

# ---- the content
grep -q "^X-AppImage-Version=$VERSION$" "$A/ffrec.desktop" && r=0 || r=1; say $r "its version is $VERSION"
python3 "$ROOT/packaging/copy_program.py" "$WORK/program"
diff -rq -x __pycache__ "$WORK/program" "$A/usr/share/ffrec" && r=0 || r=1; say $r "the program is the one of this folder"
missing=""
for p in ffmpeg ffprobe v4l2-ctl pactl paplay pacat xrandr gst-launch-1.0 gst-inspect-1.0 python3.12; do [ -x "$A/usr/bin/$p" ] || missing="$missing $p"; done
[ -z "$missing" ] && r=0 || r=1; say $r "all the programs are there$missing"
# only what belongs to the computer (see EXCLUDE in build_appdir.py and SYSTEM in add_qt.py) may be missing
find "$A" -type f \( -name "*.so*" -o -perm -100 \) -print0 | xargs -0 -r ldd 2>/dev/null | sed -n 's/^[[:space:]]*\(.*\) => not found.*/\1/p' | sort -u \
    | grep -v -E '^lib(GL|GLX|EGL|OpenGL|GLESv2|GLdispatch|gbm|drm|udev|crypt)\.so' > lost.txt || true
[ ! -s lost.txt ] && r=0 || r=1; say $r "no library is missing $(tr '\n' ' ' < lost.txt)"

# ---- its own programs, with the environment of AppRun
{ echo '#!/bin/bash'; echo 'FIRST=${PATH%%:*}'; echo "export APPDIR='$A'"; grep -v '^exec \|^#!' "$A/AppRun"
  echo 'if [ -n "$KEEP_FIRST" ]; then export PATH="$FIRST:$PATH"; fi'          # the stand-ins of the tests: see tests/env.sh
  echo 'if [ "$1" = run ]; then shift; exec "$@"; fi'
  echo "exec '$A/usr/bin/python3.12' \"\$@\""; } > inside
chmod +x inside
export XDG_CACHE_HOME=$WORK/cache
./inside -c 'import PySide6.QtWidgets, PySide6.QtUiTools, PySide6.QtSvg' && r=0 || r=1; say $r "Qt can be used"
./inside -c 'import gi
gi.require_version("Gtk", "3.0"); gi.require_version("AyatanaAppIndicator3", "0.1")
from gi.repository import Gio, GLib, Gtk, AyatanaAppIndicator3' 2>err.txt && r=0 || { r=1; cat err.txt; }; say $r "GTK and the tray icon can be used"
for p in pipewiresrc videoconvert videorate videoscale videocrop; do ./inside run "$A/usr/bin/gst-inspect-1.0" $p >/dev/null 2>&1 && r=0 || r=1; say $r "GStreamer has $p"; done
./inside run "$A/usr/bin/ffmpeg" -v error -f lavfi -i testsrc2=d=1,drawtext=text=ffrec -f lavfi -i sine=d=1 -c:v libx264 -c:a aac -y t.mp4 && r=0 || r=1; say $r "ffmpeg records H.264 with text and sound"
for e in h264_vaapi libx265 libvpx-vp9 libopus libmp3lame; do ./inside run "$A/usr/bin/ffmpeg" -hide_banner -encoders 2>/dev/null | grep -q " $e " && r=0 || r=1; say $r "ffmpeg has $e"; done

for d in v4l2 pulse x11grab; do ./inside run "$A/usr/bin/ffmpeg" -hide_banner -devices 2>/dev/null | grep -q "[ ,]$d\b" && r=0 || r=1; say $r "ffmpeg reads $d"; done
for p in srt rtmps https; do ./inside run "$A/usr/bin/ffmpeg" -hide_banner -protocols 2>/dev/null | grep -q "^  $p$" && r=0 || r=1; say $r "ffmpeg speaks $p"; done
want=6.1; case "$IMAGE" in *-ffmpeg*) want=${IMAGE##*-ffmpeg}; want=${want%.appimage};; esac
./inside run "$A/usr/bin/ffmpeg" -version | grep -q "^ffmpeg version $want\." && r=0 || r=1; say $r "its ffmpeg is version $want"
if [ "$want" != 6.1 ]; then                    # why this AppImage exists
    for e in av1_vaapi h264_nvenc; do ./inside run "$A/usr/bin/ffmpeg" -hide_banner -encoders 2>/dev/null | grep -q " $e " && r=0 || r=1; say $r "ffmpeg has $e"; done
    ./inside run "$A/usr/bin/ffmpeg" -hide_banner -muxers 2>/dev/null | grep -q " whip " && r=0 || r=1; say $r "ffmpeg has WHIP"
fi

# ---- the AppImage itself, away from the desktop and the presets
mkdir -p home run; chmod 700 run
r=0; env -u WAYLAND_DISPLAY -u DISPLAY -u XDG_CONFIG_HOME HOME="$WORK/home" XDG_RUNTIME_DIR="$WORK/run" QT_QPA_PLATFORM=offscreen DBUS_SESSION_BUS_ADDRESS="unix:path=$WORK/none" \
    PULSE_SERVER="unix:$WORK/none" timeout 15 "$IMAGE" --appimage-extract-and-run --presets "$WORK/presets.json" > start.txt 2>&1 || r=$?
[ $r = 124 ] && ! grep -q "Traceback" start.txt && r=0 || { r=1; tail -20 start.txt; }; say $r "it starts and keeps running"

if [ "$2" = "--tests" ]; then
    # not those that need the video test source of GStreamer, which is not in the image, or a screen
    names=$(sed -n 's/^run \([a-z]*\) .*/\1/p' "$ROOT/tests/run_qt.sh" | grep -v -x "sync\|previewsync"; cd "$ROOT/tests/engine"; ls t_*.py | sed 's/^t_\(.*\)\.py$/engine_\1/')
    KEEP_FIRST=1 PYTHON=$WORK/inside "$ROOT/tests/run_ci.sh" $names && r=0 || r=1; say $r "the tests pass with its programs"
fi
exit $bad
