#!/bin/bash
# Checks of the Qt window (qt/). Needs PySide6 (pip install -r qt/requirements.txt) and ffmpeg.
# Usage: tests/run_qt.sh [name...]     (e.g. tests/run_qt.sh tabs screen_tray)
# Uses .venv in the project folder when there is one, activated or not; PYTHON=... picks another interpreter.
# With xvfb-run installed it also compares the commands with the Tk program and records the desktop.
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
pass=0; fail=0; skip=0
run() {  # name timeout command...
  name=$1; to=$2; shift 2
  if [ "$ONLY" != "  " ] && [[ "$ONLY" != *" $name "* ]]; then return; fi
  # no keyboard: `timeout` makes a background job, and Linux freezes one that touches the terminal
  out=$(eval "$ISO timeout $to $*" 2>&1 </dev/null); rc=$?
  echo "$out" > "$LOGS/$name.log"
  n=$(echo "$out" | grep -c '^ok')
  if echo "$out" | grep -q "^SKIP"; then skip=$((skip+1)); echo "$(echo "$out" | grep -m1 "^SKIP")   ($name)"
  elif [ $n -eq 0 ] && [ $rc -eq 0 ]; then fail=$((fail+1)); echo "FAIL  $name   (it ran no checks)"
  elif [ $rc -eq 0 ] && ! echo "$out" | grep -q "^FAIL\|Traceback"; then pass=$((pass+1)); echo "PASS  $name   ($n checks)"
  else fail=$((fail+1)); echo "FAIL  $name   (exit code $rc)"; echo "$out" | grep "^FAIL\|Traceback\|Error" | head -8; fi
}
run output    300 "$PY $ROOT/t_qt_output.py"
run tabs      300 "$PY $ROOT/t_qt_tabs.py"
run recording 900 "$PY $ROOT/t_qt_record.py"
run preview   300 "$PY $ROOT/t_qt_preview.py"
run sizes     120 "$PY $ROOT/t_qt_sizes.py"
run navbar    120 "$PY $ROOT/t_qt_navbar.py"
run terminal   60 "$PY $ROOT/t_qt_terminal.py"
run bundle    300 "$PY $ROOT/t_qt_bundle.py"
if [ -n "$XV" ]; then
  run parity 400 "$XV $PY $ROOT/t_qt_parity.py"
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
  skip=$((skip+7)); echo "SKIP  parity and the six screen cases (no xvfb-run: sudo apt install xvfb)"
fi
echo "=== $pass passed, $fail failed, $skip skipped   (logs: $LOGS)"
[ $fail -eq 0 ] && [ $pass -gt 0 ]
