# Where things stand

Last updated 2026-12-22. Update this file when something here changes.

## Versions

- **Tk: v62**, on `main`. `ffrec.py` is the same on `qt-poc`.
- **Qt: v63**, on `qt-poc`. All tabs are `.ui` files and it records, using the v62 recording code.
  `ffrec.qt.v63.py` was built from this branch with `tools/build_qt_single.py`. Its window title still says v62,
  because it shows the version of `ffrec.py`.
- The next delivery is v64.

## Tested

- Tk suite: 47 of 47 pass, in the cloud and on Zorin OS 18.
- Qt suite: 11 of 11 pass in the cloud. No result from Zorin yet.
- Both suites use simulated cameras, microphones, Wayland portal and tray.

## To check on the real machine, with the Qt version

- A real recording with a real camera and microphone.
- The Wayland share dialog, and "Choose what to share" again.
- Hardware zoom, pan and focus.
- VAAPI H.264 encoding.
- The tray icon while recording.
- Camera and microphone names, compared with the Tk version.

## Open

- Run `tests/run_qt.sh` on Zorin.
- UI changes to the Qt version were on hold until it recorded fully. It does now, so they are next.
- The v62 AppImage is built but not published as a GitHub release.
- The test script fixes are on `qt-poc` only. `main` still has the old `tests/run_all.sh`, which reports false
  results when `xvfb` is missing.
- No licence chosen.
