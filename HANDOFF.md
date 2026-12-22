# Where things stand

Last updated 2026-12-22. Update this file when something here changes.

## Versions

- **v1.63.2**, on `main` (stay on this number until told otherwise): the Tk window is removed; `ffrec.py` has only the recording code.
- v1.63.0 was the last version with both windows. Both of its test suites passed on Zorin OS 18.
- v62, the last release with only the Tk window, is under the tag `v62`. The branch `qt-poc` was merged into `main`.

## Tested

- The ffmpeg commands of 72 presets (288 commands) are the same as those of v1.63.0.
- No check of the old Tk suite went from passing to failing when its recording checks ran on the code after the removal.
- On Zorin OS 18, after the Tk code was removed: all 27 tests passed, with the six screen cases (`commands` and `window`
  were run again after their last change).
- The tests use simulated cameras, microphones, Wayland portal and tray.

## To check on the real machine

- A real recording with a real camera and microphone.
- Screen sharing at 4K: the Resolution list before and after sharing, with the desktop scaled to 150%. Reading the size
  from GNOME was only tested with a made-up answer; reading it from the kernel was checked on a real 4K screen.
- The Wayland share dialog, and "Choose what to share" again.
- Hardware zoom, pan and focus.
- VAAPI H.264 encoding.
- The tray icon while recording.
- The icon of ffrec in the dock on Wayland (checked here: the entry in the applications menu, and the icon on X11).
- The preview restarting after a change with a real camera (the device must be free again in time).

## Open

- Run `tests/run_qt.sh` on Zorin from a normal terminal, not from VSCodium: the VSCodium Flatpak has its own Python 3.14 and no
  xvfb, so the screen cases cannot run there.
- The v1.63.2 AppImage is built, not published yet (v62 is the published one).
- No licence chosen.
