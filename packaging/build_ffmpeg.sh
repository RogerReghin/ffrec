#!/bin/bash
# Compile ffmpeg 8 for the second AppImage: Ubuntu 24.04 only has 6.1. It writes ffmpeg and ffprobe into packaging/tools/ffmpeg8/.
#   packaging/build_ffmpeg.sh                                       needs the packages of ffmpeg8-packages.txt
#   PATH=$PWD/packaging/tools/ffmpeg8:$PATH tests/run_qt.sh         the tests with it
#   FFMPEG=packaging/tools/ffmpeg8 packaging/build_appimage.sh      ffrec.vX.Y.Z-ffmpeg8.appimage
# For a newer version, change the number and the checksum (check the .asc file of ffmpeg.org first), and run the tests with it.
set -e
VERSION=8.1.4
CHECKSUM=8155bdaf6640bfcec206d543a152832d1737a225eb64edf7d9e4f912f0f04bac
OUT=$(cd "$(dirname "$0")" && pwd)/tools/ffmpeg8
STAMP=$(sha256sum < "$0")
if [ -x "$OUT/ffmpeg" ] && [ "$(cat "$OUT/built_from" 2>/dev/null)" = "$STAMP" ]; then echo "$OUT is up to date"; exit 0; fi
WORK=$(mktemp -d); trap 'rm -rf "$WORK"' EXIT
cd "$WORK"
failed() {  # step, file with the reason: shown here, and on the page of the run on GitHub
    echo "$1 failed:"; cat "$2"
    if [ -n "$GITHUB_ACTIONS" ]; then echo "::error title=ffmpeg $VERSION, $1::$(tail -c 3000 "$2" | sed 's/%/%25/g' | awk '{printf "%s%%0A", $0}')"; fi
    exit 1
}
curl -fsSL --retry 3 -o ffmpeg.tar.xz "https://ffmpeg.org/releases/ffmpeg-$VERSION.tar.xz"
echo "$CHECKSUM  ffmpeg.tar.xz" | sha256sum --check --quiet
tar xf ffmpeg.tar.xz
cd "ffmpeg-$VERSION"
# --disable-autodetect: only what is named here goes in, so every computer builds the same.
# OpenSSL is for https, rtmps and WHIP; with it and x264 the result is under the GPL version 3.
./configure --disable-autodetect --disable-doc --disable-debug --disable-ffplay \
    --enable-gpl --enable-version3 --enable-openssl --enable-libsrt --enable-zlib \
    --enable-libx264 --enable-libx265 --enable-libvpx --enable-libaom --enable-libsvtav1 --enable-libdav1d \
    --enable-libopus --enable-libmp3lame --enable-libvorbis \
    --enable-vaapi --enable-libdrm --enable-ffnvcodec --enable-nvenc \
    --enable-libfreetype --enable-libharfbuzz --enable-libfontconfig --enable-libfribidi \
    --enable-libpulse --enable-xlib --enable-libxcb --enable-libxcb-shm --enable-libxcb-shape --enable-libxcb-xfixes \
    > configure.txt 2>&1 || { { tail -n 30 ffbuild/config.log; grep -A 2 "ERROR\|requested, but\|not found" configure.txt || tail -n 20 configure.txt; } > why.txt 2>&1 || true; failed configure why.txt; }
make -j"$(nproc)" > make.txt 2>&1 || { grep -m 5 -A 3 "error" make.txt > why.txt || tail -n 20 make.txt > why.txt; failed make why.txt; }
mkdir -p "$OUT"
rm -f "$OUT/built_from"
cp ffmpeg ffprobe "$OUT/"
"$OUT/ffmpeg" -version | head -1
echo "$STAMP" > "$OUT/built_from"
