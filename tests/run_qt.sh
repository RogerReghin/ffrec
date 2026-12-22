#!/bin/bash
# Checks of the Qt window (qt/). Needs PySide6 (pip install -r qt/requirements.txt) and ffmpeg.
# Usage: tests/run_qt.sh      (PYTHON=python3.12 tests/run_qt.sh to pick the interpreter)
# With xvfb-run installed it also compares the commands with the Tk program and records the desktop.
ROOT=$(cd "$(dirname "$0")" && pwd)
PY="${PYTHON:-$(command -v python3.12 || command -v python3)}"
export QT_QPA_PLATFORM=offscreen
XV=""
if command -v xvfb-run >/dev/null; then XV="xvfb-run -a -s '-screen 0 1600x1100x24'"; fi
pass=0; fail=0
run() {  # name timeout command...
  name=$1; to=$2; shift 2
  out=$(eval "timeout $to $*" 2>&1); rc=$?
  last=$(echo "$out" | grep -v "propagateSizeHints\|raise()" | tail -1)
  if [ $rc -eq 0 ] && ! echo "$out" | grep -q "^FAIL\|Traceback"; then pass=$((pass+1)); echo "PASS  $name   ($(echo "$out" | grep -c '^ok') checks)"
  else fail=$((fail+1)); echo "FAIL  $name"; echo "$out" | grep "^FAIL\|Traceback\|Error" | head -8; fi
}
run output    300 "$PY $ROOT/t_qt_output.py"
run tabs      300 "$PY $ROOT/t_qt_tabs.py"
run recording 900 "$PY $ROOT/t_qt_record.py"
run bundle    300 "$PY $ROOT/t_qt_bundle.py"
if [ -n "$XV" ]; then
  run parity 400 "$XV $PY $ROOT/t_qt_parity.py"
  for c in manual feeder stall reselect x11kill tray; do run screen_$c 200 "$XV $PY $ROOT/t_qt_screen.py $c"; done
else
  echo "SKIP  parity and screen cases (no xvfb-run)"
fi
echo "=== $pass passed, $fail failed"
[ $fail -eq 0 ]
