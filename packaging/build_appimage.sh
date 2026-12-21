#!/bin/bash
# Build ffrec.vNN.appimage from ../ffrec.py. Run it on Ubuntu 24.04 (or Zorin OS 18): the bundle is
# assembled from the libraries of the system it runs on.
#   needs: python3.12 + python3-tk, ffmpeg, v4l2-utils, pulseaudio-utils, x11-xserver-utils, patchelf,
#          gstreamer1.0-* and gir1.2-* packages that ffrec uses, and these two files in packaging/tools/:
#          appimagetool-x86_64.AppImage  -> https://github.com/AppImage/appimagetool/releases
#          runtime-x86_64                -> https://github.com/AppImage/type2-runtime/releases
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
APP=$HERE/../ffrec.py
VERSION=$(grep -m1 '^APP_VERSION' "$APP" | sed 's/.*"\(v[0-9]*\)".*/\1/')
BUILD=$(mktemp -d)
cp "$HERE/build_appdir.py" "$BUILD/"
cd "$BUILD"
python3 build_appdir.py "$VERSION" "$APP"
ARCH=x86_64 "$HERE/tools/appimagetool-x86_64.AppImage" --appimage-extract-and-run \
    --runtime-file "$HERE/tools/runtime-x86_64" --comp zstd AppDir "ffrec.$VERSION.appimage"
mv "ffrec.$VERSION.appimage" "$HERE/../"
echo "Built ffrec.$VERSION.appimage"
