#!/bin/bash
# Build ffrec.vX.Y.Z.appimage: the Qt window (../qt), ../ffrec.py and everything they need.
#   packaging/build_appimage.sh                 the libraries come from this system (Ubuntu 24.04 or Zorin OS 18), and ffmpeg 8 from
#                                               build_ffmpeg.sh, which has to run first (or FFMPEG=another folder with it)
#   packaging/build_appimage.sh OLD.appimage    the libraries and ffmpeg 8 come from an older ffrec AppImage (any Linux)
#   needs: PySide6 in ../.venv (or PYSIDE=its folder), patchelf (or PATCHELF=its path), and in packaging/tools/
#          (or TOOLS=folder):
#            appimagetool-x86_64.AppImage  -> https://github.com/AppImage/appimagetool/releases
#            runtime-x86_64                -> https://github.com/AppImage/type2-runtime/releases
#          Qt also needs: libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-randr0
#          libxcb-render-util0 libxcb-sync1 libxcb-util1 libxcb-xkb1 libxkbcommon-x11-0 (or LIBS=folder with them),
#          and libgstvideocrop.so (gstreamer1.0-plugins-good, or in the same LIBS folder)
#   without an older AppImage also: python3.12, v4l-utils, pulseaudio-utils,
#          x11-xserver-utils, gstreamer1.0-* and the gir1.2-* packages that ffrec uses
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/.." && pwd)
BASE=${1:+$(readlink -f "$1")}
TOOLS=${TOOLS:-$HERE/tools}
need8() {  # folder with ffmpeg and ffprobe, what to do when it is not version 8
    for p in ffmpeg ffprobe; do
        "$1/$p" -version 2>/dev/null | grep -q "^$p version 8\." || { echo "$1/$p is not there, or is not version 8. $2"; exit 2; }
    done
}
if [ -z "$BASE" ]; then
    export FFMPEG=$(readlink -m "${FFMPEG:-$HERE/tools/ffmpeg8}")
    need8 "$FFMPEG" "Run packaging/build_ffmpeg.sh first."
elif [ -n "$FFMPEG" ]; then
    echo "FFMPEG=folder needs the libraries of this system, not those of an older AppImage"; exit 2
fi
VERSION=$(grep -m1 '^APP_VERSION' "$ROOT/ffrec.py" | sed 's/.*"\(v[^"]*\)".*/\1/')
PYSIDE=${PYSIDE:-$("$ROOT/.venv/bin/python" -c 'import PySide6; print(PySide6.__path__[0])')}
BUILD=$(mktemp -d)
trap 'rm -rf "$BUILD"' EXIT
cd "$BUILD"
if [ -n "$BASE" ]; then
    "$BASE" --appimage-extract >/dev/null
    mv squashfs-root AppDir
    need8 AppDir/usr/bin "Take an AppImage with ffmpeg 8."
else
    cp "$HERE/build_appdir.py" .
    python3 build_appdir.py "$VERSION" "$ROOT/ffrec.py"
fi
python3 "$HERE/add_qt.py" "$VERSION" AppDir "$PYSIDE" $LIBS
chmod -R a+rX,u+w AppDir                        # other users must be able to run it too
ARCH=x86_64 "$TOOLS/appimagetool-x86_64.AppImage" --appimage-extract-and-run \
    --runtime-file "$TOOLS/runtime-x86_64" --comp zstd AppDir "ffrec.$VERSION.appimage"
mv "ffrec.$VERSION.appimage" "$ROOT/"
echo "Built ffrec.$VERSION.appimage"
