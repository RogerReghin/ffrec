#!/bin/bash
# Fetch the two programs that make an AppImage into packaging/tools/, always the same versions.
# For newer ones, change the address and the checksum (the release page on GitHub shows it).
set -e
cd "$(dirname "$0")"
mkdir -p tools
get() {  # name checksum address
    if ! echo "$2  tools/$1" | sha256sum --check --status 2>/dev/null; then
        curl -fsSL --retry 3 -o "tools/$1.part" "$3"
        echo "$2  tools/$1.part" | sha256sum --check --quiet
        mv "tools/$1.part" "tools/$1"
    fi
    chmod +x "tools/$1"
    echo "tools/$1"
}
get appimagetool-x86_64.AppImage ed4ce84f0d9caff66f50bcca6ff6f35aae54ce8135408b3fa33abfc3cb384eb0 \
    https://github.com/AppImage/appimagetool/releases/download/1.9.1/appimagetool-x86_64.AppImage
get runtime-x86_64 2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d \
    https://github.com/AppImage/type2-runtime/releases/download/20251108/runtime-x86_64
