#!/bin/bash
# Build ffrec.vX.Y.Z.appimage: the Qt window (../qt), ../ffrec.py and everything they need.
#   packaging/build_appimage.sh                 the libraries come from this system: Ubuntu 24.04 or Zorin OS 18
#   packaging/build_appimage.sh OLD.appimage    the libraries come from an older ffrec AppImage (any Linux)
#   FFMPEG=folder packaging/build_appimage.sh   with the ffmpeg 8 of build_ffmpeg.sh: ffrec.vX.Y.Z-ffmpeg8.appimage
#   needs: PySide6 in ../.venv (or PYSIDE=its folder), patchelf (or PATCHELF=its path), and in packaging/tools/
#          (or TOOLS=folder):
#            appimagetool-x86_64.AppImage  -> https://github.com/AppImage/appimagetool/releases
#            runtime-x86_64                -> https://github.com/AppImage/type2-runtime/releases
#          Qt also needs: libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-randr0
#          libxcb-render-util0 libxcb-sync1 libxcb-util1 libxcb-xkb1 libxkbcommon-x11-0 (or LIBS=folder with them),
#          and libgstvideocrop.so (gstreamer1.0-plugins-good, or in the same LIBS folder)
#   without an older AppImage also: python3.12, ffmpeg, v4l-utils, pulseaudio-utils,
#          x11-xserver-utils, gstreamer1.0-* and the gir1.2-* packages that ffrec uses
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/.." && pwd)
BASE=${1:+$(readlink -f "$1")}
NAME=""
if [ -n "$FFMPEG" ]; then
    if [ -n "$BASE" ]; then echo "FFMPEG=folder needs the libraries of this system, not those of an older AppImage"; exit 2; fi
    export FFMPEG=$(readlink -e "$FFMPEG")
    NAME=-ffmpeg$("$FFMPEG/ffmpeg" -version | sed -n '1s/^ffmpeg version \([0-9]*\).*/\1/p')
fi
TOOLS=${TOOLS:-$HERE/tools}
VERSION=$(grep -m1 '^APP_VERSION' "$ROOT/ffrec.py" | sed 's/.*"\(v[0-9.]*\)".*/\1/')
PYSIDE=${PYSIDE:-$("$ROOT/.venv/bin/python" -c 'import PySide6; print(PySide6.__path__[0])')}
BUILD=$(mktemp -d)
trap 'rm -rf "$BUILD"' EXIT
cd "$BUILD"
if [ -n "$BASE" ]; then
    "$BASE" --appimage-extract >/dev/null
    mv squashfs-root AppDir
else
    cp "$HERE/build_appdir.py" .
    python3 build_appdir.py "$VERSION" "$ROOT/ffrec.py"
fi
python3 "$HERE/add_qt.py" "$VERSION" AppDir "$PYSIDE" $LIBS
chmod -R a+rX,u+w AppDir                        # other users must be able to run it too
ARCH=x86_64 "$TOOLS/appimagetool-x86_64.AppImage" --appimage-extract-and-run \
    --runtime-file "$TOOLS/runtime-x86_64" --comp zstd AppDir "ffrec.$VERSION$NAME.appimage"
mv "ffrec.$VERSION$NAME.appimage" "$ROOT/"
echo "Built ffrec.$VERSION$NAME.appimage"
