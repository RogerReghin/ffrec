#!/bin/bash
# Checks of the Qt proof of concept (qt/). Needs PySide6 (pip install -r qt/requirements.txt).
# Usage: tests/run_qt.sh      (PYTHON=python3.12 tests/run_qt.sh to pick the interpreter)
ROOT=$(cd "$(dirname "$0")" && pwd)
PY="${PYTHON:-$(command -v python3.12 || command -v python3)}"
export QT_QPA_PLATFORM=offscreen
rc=0
"$PY" "$ROOT/t_qt_output.py" || rc=1
"$PY" "$ROOT/t_qt_tabs.py" || rc=1
exit $rc
