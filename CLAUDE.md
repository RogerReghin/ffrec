# ffrec

A Linux camera, screen and audio recorder built on ffmpeg. `HANDOFF.md` says where the work stands.

- `ffrec.py`: the Tkinter program and all the recording code. `main` holds this version.
- `qt/`: the Qt window (branch `qt-poc`). It runs the recording code of `ffrec.py` through `qt/host.py`, so a
  recording fix belongs in `ffrec.py`. Layouts are the `.ui` files in `qt/ui/`, edited by hand in Qt Designer:
  keep object names stable and do not regenerate a file that was edited. `qt/README.md` has the naming rules.
- `tests/`, `tools/build_qt_single.py` (single-file Qt build), `packaging/` (AppImage).

## Rules

- Always answer and write everything in plain US English, even when the request is in Portuguese.
- Deliver only the Python file: `ffrec.qt.v1.NN.P.py` (`APP_VERSION` in `ffrec.py` is the version). Go up one version per
  delivery, unless told to stay on the current one.
- Build the AppImage (`ffrec.v1.NN.P.appimage`) only when asked.
- Before each delivery, run the full regression suite and add tests for what changed. Do not break what worked.
- Say what was tested only with simulated devices, so it can be checked on the real machine.
- Interface: flat look, system default font, no sv-ttk. Never set the main window's position. Keep camera and
  microphone lists alphabetical.
- Target machine: Zorin OS 18 (Ubuntu 24.04 base) on Wayland, ffmpeg 6.1, VAAPI H.264 in low-power mode only
  (no HEVC encoding).
- Do not add a licence until one is chosen.
- This repository is public: no personal details, local paths or stream keys in commits.

## Set up (once)

```
sudo apt install xvfb python3-tk python3-gi python3-venv ffmpeg imagemagick v4l-utils pulseaudio-utils x11-xserver-utils dbus gir1.2-ayatanaappindicator3-0.1 gir1.2-gtk-3.0 gstreamer1.0-tools gstreamer1.0-pipewire
python3 -m venv --system-site-packages .venv
.venv/bin/pip install -r qt/requirements.txt
```

## Run

```
python3 ffrec.py                                          # Tk
.venv/bin/python qt/ffrec_qt.py --presets /tmp/try.json   # Qt with scratch presets
.venv/bin/python qt/ffrec_qt.py                           # Qt with the real presets
.venv/bin/pyside6-designer qt/ui/output_tab.ui            # edit a layout
python3 tools/build_qt_single.py                          # writes ffrec.qt.v1.NN.P.py
packaging/build_appimage.sh [OLD.appimage]                # writes ffrec.v1.NN.P.appimage
```

## Test

```
tests/run_all.sh              # Tk, 47 tests, several minutes
tests/run_qt.sh               # Qt, 15 tests
tests/run_all.sh v41 persist  # only these; run_qt.sh takes names too
```

Both must end with `0 failed`, and `run_qt.sh` with `0 skipped`. The last line names the folder with the full logs.
The tests use simulated devices and are cut off from the desktop, the presets and the real cameras. Do not run
two copies of the same suite at once: the tests share fixed paths in `/tmp`.
After a failure, re-run only the failed tests while fixing, then the full suite before delivering.
