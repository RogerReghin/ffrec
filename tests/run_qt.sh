#!/bin/bash
# All the tests of ffrec. Needs PySide6 (pip install -r qt/requirements.txt) and ffmpeg.
# Usage: tests/run_qt.sh [name...]     (e.g. tests/run_qt.sh tabs screen_tray engine_v54)
# Uses .venv in the project folder when there is one, activated or not; PYTHON=... picks another interpreter.
# With xvfb-run installed it also records the desktop.
ROOT=$(cd "$(dirname "$0")" && pwd)
. "$ROOT/env.sh"
need_tools ffmpeg ffprobe
VENV=$(cd "$ROOT/.." && pwd)/.venv
if [ -z "$PYTHON" ] && [ -x "$VENV/bin/python" ]; then PYTHON=$VENV/bin/python; fi
PY="${PYTHON:-$(command -v python3.12 || command -v python3)}"
if ! err=$("$PY" -c "from PySide6 import QtWidgets, QtTest, QtUiTools" 2>&1); then
  echo "Cannot run the Qt tests with $PY: $(echo "$err" | tail -1)"
  echo "Set it up once, in the project folder:"
  echo "  sudo apt install python3-venv"
  echo "  python3 -m venv --system-site-packages .venv"
  echo "  .venv/bin/pip install -r qt/requirements.txt"
  exit 2
fi
ONLY=" $* "
WORK=$(mktemp -d); LOGS="$WORK/logs"; mkdir -p "$LOGS"
isolate "$WORK/iso"
export QT_QPA_PLATFORM=offscreen
XV=""
if command -v xvfb-run >/dev/null; then XV="xvfb-run -a -s '-screen 0 1600x1100x24'"; fi
skip=0; RES="$WORK/res"; mkdir -p "$RES"
CPUS=$(nproc); JOBS=${JOBS:-$(( CPUS > 7 ? 4 : CPUS > 3 ? CPUS / 2 : 1 ))}      # how many tests run at the same time
one() {  # name timeout command... ; prints the result and keeps it for the last line
  name=$1; to=$2; shift 2
  # no keyboard: `timeout` makes a background job, and Linux freezes one that touches the terminal
  mkdir -p "$WORK/tmp/$name"                     # the files of this test; they stay when it fails
  out=$(export TMPDIR="$WORK/tmp/$name"; eval "$ISO timeout $to $*" 2>&1 </dev/null); rc=$?
  echo "$out" > "$LOGS/$name.log"
  n=$(echo "$out" | grep -c '^ok')
  if echo "$out" | grep -q "^SKIP"; then r=skip; echo "$(echo "$out" | grep -m1 "^SKIP")   ($name)"
  elif [ $n -eq 0 ] && [ $rc -eq 0 ]; then r=fail; echo "FAIL  $name   (it ran no checks)"
  elif [ $rc -eq 0 ] && ! echo "$out" | grep -q "^FAIL\|Traceback"; then r=pass; echo "PASS  $name   ($n checks)"
  else r=fail; echo "FAIL  $name   (exit code $rc)
$(echo "$out" | grep "^FAIL\|Traceback\|Error" | head -8)"; fi
  echo $r > "$RES/$name"
  [ $r = fail ] || rm -rf "${WORK:?}/tmp/${name:?}"
}
run() {  # name timeout command... ; starts it when there is room
  if [ "$ONLY" != "  " ] && [[ "$ONLY" != *" $1 "* ]]; then return; fi
  while [ "$(jobs -rp | wc -l)" -ge "$JOBS" ]; do wait -n; done
  one "$@" &
}
run recording 900 "$PY $ROOT/t_qt_record.py"
run sound     300 "$PY $ROOT/t_qt_sound.py"
run soundtracks 300 "$PY $ROOT/t_qt_sound.py tracks"
run output    300 "$PY $ROOT/t_qt_output.py"
run tabs      300 "$PY $ROOT/t_qt_tabs.py"
run preview   300 "$PY $ROOT/t_qt_preview.py"
run view      300 "$PY $ROOT/t_qt_view.py"
run effects   300 "$PY $ROOT/t_qt_effects.py"
run frames    180 "$PY $ROOT/t_qt_frames.py"
run sources   180 "$PY $ROOT/t_qt_sources.py"
run save      300 "$PY $ROOT/t_qt_save.py"
run savetracks 300 "$PY $ROOT/t_qt_save.py tracks"
run savemore  300 "$PY $ROOT/t_qt_save.py more"
run files     300 "$PY $ROOT/t_qt_files.py"
run filesrec  300 "$PY $ROOT/t_qt_files.py rec"
run filesnet  300 "$PY $ROOT/t_qt_files.py net"
run filesbg   300 "$PY $ROOT/t_qt_files.py bg"
run filesbgsound 300 "$PY $ROOT/t_qt_files.py bgsound"
run filesbgpart 300 "$PY $ROOT/t_qt_files.py bgpart"
run filesbglisten 300 "$PY $ROOT/t_qt_files.py bglisten"
run listen    300 "$PY $ROOT/t_qt_files.py listen"
run mics      180 "$PY $ROOT/t_qt_mics.py"
run options   120 "$PY $ROOT/t_qt_options.py"
run hide      180 "$PY $ROOT/t_qt_hide.py"
run pause     300 "$PY $ROOT/t_qt_files.py pause"
run keep      300 "$PY $ROOT/t_qt_files.py keep"
run sizes     120 "$PY $ROOT/t_qt_sizes.py"
run navbar    120 "$PY $ROOT/t_qt_navbar.py"
run window    120 "$PY $ROOT/t_qt_window.py"
run language  120 "$PY $ROOT/t_language.py"
run languagewindow 120 "$PY $ROOT/t_qt_language.py"
run commands  200 "$PY $ROOT/t_qt_commands.py"
for t in "$ROOT"/engine/t_*.py; do
  n=${t##*/t_}; n=${n%.py}
  if [ "$n" = v49 ]; then run engine_$n 300 "$XV $PY $t"           # it records an X11 screen: a made-up one, when there is xvfb
  else run engine_$n 300 "$PY $t"; fi
done
run terminal   60 "$PY $ROOT/t_qt_terminal.py"
run area      180 "$PY $ROOT/t_qt_area.py"
run systems   120 "$PY $ROOT/t_qt_systems.py"
run windows   120 "$PY $ROOT/t_qt_windows.py"
run windowsrec 120 "$PY $ROOT/t_qt_windows.py record"
run windowsfiles 120 "$PY $ROOT/t_qt_windows.py files"
# (with xvfb it records a real screen of X11, without it a made-up one)
if [ -n "$XV" ]; then run x11 200 "$XV $PY $ROOT/t_qt_x11.py real"; else run x11 200 "$PY $ROOT/t_qt_x11.py"; fi
run windowsdesktop 60 "$PY $ROOT/t_qt_windows.py desktop"
run windowsagain 200 "$PY $ROOT/t_qt_windows.py again"
wait
JOBS=1                                           # the screen cases one by one: they watch the clock
run sync      120 "$PY $ROOT/t_qt_sync.py"
run previewsync 120 "$PY $ROOT/t_qt_previewsync.py"
if [ -n "$XV" ]; then
  for c in manual feeder stall reselect x11kill; do run screen_$c 200 "$XV $PY $ROOT/t_qt_screen.py $c"; done
  # the tray case brings its own tray, so it needs a session bus where the desktop's tray is not running
  if command -v dbus-run-session >/dev/null && "$PY" -c "
import gi
try: gi.require_version('AyatanaAppIndicator3', '0.1')
except ValueError: gi.require_version('AppIndicator3', '0.1')" 2>/dev/null; then
    run screen_tray 200 "dbus-run-session -- $XV $PY $ROOT/t_qt_screen.py tray"
  elif [ "$ONLY" = "  " ] || [[ "$ONLY" == *" screen_tray "* ]]; then
    skip=$((skip+1)); echo "SKIP  screen_tray (sudo apt install dbus gir1.2-ayatanaappindicator3-0.1, and a .venv made with --system-site-packages)"
  fi
else
  skip=$((skip+6)); echo "SKIP  the six screen cases (no xvfb-run: sudo apt install xvfb)"
fi
wait
pass=$(grep -lx pass "$RES"/* 2>/dev/null | wc -l); fail=$(grep -lx fail "$RES"/* 2>/dev/null | wc -l)
skip=$((skip + $(grep -lx skip "$RES"/* 2>/dev/null | wc -l)))
echo "=== $pass passed, $fail failed, $skip skipped   (logs: $LOGS)"
[ $fail -eq 0 ] && [ $pass -gt 0 ]
