# Shared by run_all.sh and run_qt.sh: checks that the tools are installed and cuts the tests off from the
# desktop they are started from, so they give the same result on a real machine and on a server.

APT_LINE="sudo apt install xvfb python3-tk python3-gi python3-venv ffmpeg imagemagick v4l-utils pulseaudio-utils x11-xserver-utils"

need_tools() {  # tool... ; stops with the install command when one is missing
  local t missing=""
  for t in "$@"; do command -v "$t" >/dev/null 2>&1 || missing="$missing $t"; done
  if [ -n "$missing" ]; then
    echo "Cannot run the tests, missing:$missing"
    echo "Install with:  $APT_LINE"
    exit 2
  fi
}

isolate() {  # temporary folder ; sets ISO, the environment every test runs in
  # No session bus, sound server or Wayland socket: a test must never open the real share dialog, tray or
  # microphone. The fake v4l2-ctl answers as if no camera were plugged in, so no real camera is changed.
  mkdir -p "$1/run" "$1/bin"; chmod 700 "$1/run"
  printf '#!/bin/sh\necho "Cannot open device, exiting." >&2\nexit 1\n' > "$1/bin/v4l2-ctl"
  chmod +x "$1/bin/v4l2-ctl"
  ISO="env -u WAYLAND_DISPLAY -u XDG_CONFIG_HOME -u XDG_CACHE_HOME -u XDG_DATA_HOME -u XDG_CURRENT_DESKTOP -u LANGUAGE"
  ISO="$ISO XDG_SESSION_TYPE=x11 LC_ALL=C.UTF-8 XDG_RUNTIME_DIR=$1/run PULSE_SERVER=unix:$1/run/none"
  ISO="$ISO DBUS_SESSION_BUS_ADDRESS=unix:path=$1/run/none PYTHONUSERBASE=${PYTHONUSERBASE:-$HOME/.local}"
  ISO="$ISO PATH=$1/bin:$PATH HOME=\$(mktemp -d -p $1)"
}
