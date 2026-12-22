# Where things stand

Last updated 2026-12-22. Update this file when something here changes.

## Versions

- **v1.63.0** (was v63), on `qt-poc`: the Tk program and the Qt window have one version, `APP_VERSION` in `ffrec.py`.
  `main` still has v62.
- Next: the Qt version becomes the main one and the Tk window is removed. The recording code is still inside the Tk
  class `App` of `ffrec.py`, so it has to be moved out of it first; the AppImage carries Tk only for that reason.
- `ffrec.qt.v1.63.0.py` and `ffrec.v1.63.0.appimage` were built from this branch.

## Tested

- Tk suite: 47 of 47 pass on Zorin OS 18, before the version number and `host_env` were changed.
- Qt suite: 14 of 14 passed on Zorin OS 18 before the bar on the left; 15 tests now (`navbar` is new), run it again.
- The AppImage: starts on Wayland and X11 with the desktop's font; `output`, `tabs`, `preview` and `recording` pass with
  its own Python, Qt and ffmpeg (inside the VSCodium Flatpak).
- Both suites use simulated cameras, microphones, Wayland portal and tray.

## To check on the real machine, with the Qt version

- A real recording with a real camera and microphone.
- Screen sharing at 4K: the Resolution list before and after sharing, with the desktop scaled to 150%. Reading the size
  from GNOME was only tested with a made-up answer; reading it from the kernel was checked on a real 4K screen.
- The Wayland share dialog, and "Choose what to share" again.
- Hardware zoom, pan and focus.
- VAAPI H.264 encoding.
- The tray icon while recording.
- The preview restarting after a change with a real camera (the device must be free again in time).
- Camera and microphone names, compared with the Tk version.

## Open

- Run `tests/run_qt.sh` on Zorin, from a normal terminal: the VSCodium Flatpak has its own Python 3.14 and no
  tkinter or xvfb, so the suites cannot run fully there.
- The v1.63.0 AppImage is built, not published yet (v62 is the published one).
- The test script fixes are on `qt-poc` only. `main` still has the old `tests/run_all.sh`, which reports false
  results when `xvfb` is missing.
- No licence chosen.
