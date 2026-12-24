"""Shared by the tests in this folder: `ffrec` (ffrec.py as a module, with made-up devices and its own presets file) and
`ffrec.App()`, which opens the window and gives its recording engine. The tests set and read settings on the engine
(a.v["res"].set(...)) and check the commands, the files and the messages. They come from the tests of the old Tk window."""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "qt"))
from PySide6.QtWidgets import QApplication

import ffrec_qt

qapp = QApplication.instance() or QApplication([])
ffrec = ffrec_qt.load_core()
ffrec.DEFAULTS["auto_sync"] = False              # these tests run the commands by themselves, without the clock that ffrec sets
T_DIR = tempfile.mkdtemp(prefix="ffrec_engine_")
MODES = {"1920x1080": [30, 15], "1280x720": [30], "640x480": [30]}
ffrec.list_cameras = lambda: [("CamA", "/dev/video0"), ("CamB", "/dev/video2"), ("CamC", "/dev/video4"), ("CamD", "/dev/video6")]
ffrec.detect_modes = lambda d: dict(MODES)
ffrec.list_microphones = lambda: [(ffrec.DEFAULT_MIC, "default"), ("Mic B", "srcB"), ("Mic C", "srcC")]
ffrec.default_monitor = lambda: "mon"
ffrec_qt.use_presets_file(ffrec, os.path.join(T_DIR, "presets.json"))


def open_window():
    window = ffrec_qt.Window(ffrec, ffrec_qt.DEFAULT_UI_DIR, None, watch=False)
    window.show()
    e = window.engine
    e.messagebox.silent = True

    def close():
        window.close()
        window.deleteLater()
        qapp.processEvents()

    def select_ctl(i):                           # "Controls for" on the Preview tab
        cb = window.preview.get("cb_ctl")
        window.preview.refresh_ctl_list()
        cb.setCurrentIndex(cb.findData(i))
        window.preview.on_ctl_picked() if hasattr(window.preview, "on_ctl_picked") else None

    e.destroy = e._on_close = close
    e._select_ctl = select_ctl
    e._set_pos = window.video.set_pos
    e._on_camera_change = lambda: window.video.after_change("device")
    return e


ffrec.App = open_window
