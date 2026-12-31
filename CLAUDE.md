# ffrec

A Linux camera, screen and audio recorder built on ffmpeg. `HANDOFF.md` says where the work stands, `PORTING.md` how it
gets to Windows and macOS.

- `ffrec.py`: everything that records (presets, devices, ffmpeg commands, class `Recorder`). It must not import Qt.
  Started as a program it opens the window.
- `qt/`: the window. It runs the methods of `Recorder` through `qt/host.py`, so a recording fix belongs in `ffrec.py`.
  Layouts are the `.ui` files in `qt/ui/`, edited by hand in Qt Designer: keep object names stable and do not
  regenerate a file that was edited. `qt/README.md` has the naming rules.
- `systems/`: what differs between operating systems, one module for each, with the same names in all of them. No other
  file asks which system it runs on, or starts programs such as `v4l2-ctl`, `pactl` or `xdg-open`.
- `languages/`: one `.po` file for each language besides US English. A new text on the screen goes through `tr` and needs an entry in each file (`languages/README.md`).
- `tests/`, `packaging/` (AppImage; `packaging/windows/` for the .zip). `packaging/copy_program.py` lists the files of the program: add new folders there.

## Rules

- Always answer and write everything in plain US English, even when the request is in Portuguese.
- A delivery is the source code (`APP_VERSION` in `ffrec.py` is the version). Go up one version per delivery, unless told to
  stay on the current one.
- Build the AppImage (`ffrec.v1.NN.P.appimage`) only when asked. A release is made by GitHub, from a tag with the version
  (`.github/workflows/appimage.yml`): the user pushes the tag, tries the two files of the draft release (the AppImage and the Windows .zip, both with ffmpeg 8) and publishes it.
  New system packages go into `packaging/ubuntu-packages.txt`. The AppImage has the ffmpeg 8 of `packaging/build_ffmpeg.sh`; the tests run with it and with 6.1, which ffrec has when it is started from the source on Ubuntu 24.04:
  something new that ffrec asks of ffmpeg may need a library in its `configure` line.
- The Windows .zip is made and tested by GitHub when it is asked for ("Run workflow" on the Actions page) and for a release (`.github/workflows/windows.yml`). A push starts nothing.
- Before each delivery, run the full regression suite and add tests for what changed. Do not break what worked.
- Say what was tested only with simulated devices, so it can be checked on the real machine.
- Interface: flat look, system default font. Never set the main window's position. Keep camera and
  microphone lists alphabetical.
- Target machine: Zorin OS 18 (Ubuntu 24.04 base) on Wayland, ffmpeg 8 in the AppImage and 6.1 from the source, VAAPI H.264 in low-power mode only
  (no HEVC encoding).
- ffrec is under the MIT license (`LICENSE`), chosen by the user on 2026-12-30. What the packages contain of others keeps its own.
- This repository is public: no personal details, local paths or stream keys in commits.

## Set up (once)

```
sudo apt install xvfb python3-gi python3-venv ffmpeg imagemagick v4l-utils pulseaudio-utils x11-xserver-utils dbus gir1.2-ayatanaappindicator3-0.1 gir1.2-gtk-3.0 gstreamer1.0-tools gstreamer1.0-pipewire
python3 -m venv --system-site-packages .venv
.venv/bin/pip install -r qt/requirements.txt
```

## Run

```
.venv/bin/python qt/ffrec_qt.py --presets /tmp/try.json   # with scratch presets
.venv/bin/python ffrec.py                                 # with the real presets
.venv/bin/pyside6-designer qt/ui/output_tab.ui            # edit a layout
packaging/build_appimage.sh [OLD.appimage]                # writes ffrec.v1.NN.P.appimage
```

## Test

```
tests/run_qt.sh                 # everything: 56 tests, a few minutes
tests/run_qt.sh tabs engine_v54 # only these
```

It must end with `0 failed, 0 skipped`. The last line names the folder with the full logs.
The tests use simulated devices and are cut off from the desktop, the presets and the real cameras. Do not run
two copies of the suite at once: a test of the web server uses a fixed port.
After a failure, re-run only the failed tests while fixing, then the full suite before delivering.
