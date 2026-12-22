# Where things stand

Last updated 2026-12-22. Update this file when something here changes.

## Versions

- **Tk: v62**, on `main`. `ffrec.py` on `qt-poc` has one fix more: `-nostdin` for the ffmpeg
  helpers (see the changelog). `main` does not have it yet.
- **Qt: v63**, on `qt-poc`. All tabs are `.ui` files and it records, using the v62 recording code.
  `ffrec.qt.v63.py` was built from this branch with `tools/build_qt_single.py`. Its window title still says v62,
  because it shows the version of `ffrec.py`.
- Qt stays at v63 while the problems of the Qt proof of concept are fixed: rebuild with
  `tools/build_qt_single.py 63`, and go up to v64 only when told to.
- Fixed in v63 since its first build: the preview not following the settings and presets, the program staying open while
  the preview was detached, uneven sizes of buttons and lists, and screen sharing limited to 1920x1080.

## Tested

- Tk suite: 47 of 47 pass, in the cloud and on Zorin OS 18 (before the `-nostdin` fix; run it again).
- Qt suite, first v63 build: 11 of 11 pass in the cloud.
- Qt suite, current v63 (14 tests; `preview`, `sizes` and `terminal` are new): all but the ones named here pass, run inside the
  VSCodium Flatpak with a stand-in for tkinter. Parity and the screen cases were not run there for the last build; they
  passed on Zorin with the build before it.
- On Zorin an earlier build had 6 Qt tests stop with exit code 124: ffmpeg froze because `timeout` makes a background
  job. Reproduced and fixed in `ffrec.py` and `run_qt.sh`; confirmed on Zorin (13 of 14 passed there; `sizes` failed on uneven
  field widths, fixed since).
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
- UI changes to the Qt version were on hold until it recorded fully. It does now, so they are next.
- The v62 AppImage is built but not published as a GitHub release.
- The test script fixes are on `qt-poc` only. `main` still has the old `tests/run_all.sh`, which reports false
  results when `xvfb` is missing.
- No licence chosen.
