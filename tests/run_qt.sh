#!/bin/bash
# Checks of the Qt proof of concept (qt/). Needs PySide6 (pip install -r qt/requirements.txt).
# Usage: tests/run_qt.sh      (PYTHON=python3.12 tests/run_qt.sh to pick the interpreter)
ROOT=$(cd "$(dirname "$0")" && pwd)
QT_QPA_PLATFORM=offscreen exec "${PYTHON:-python3}" "$ROOT/t_qt_output.py"
