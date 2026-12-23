# Where things stand

Last updated 2026-12-23. Update this file when something here changes.

## Versions

- **v1.64.0**, in work: recordings of only sound, Camera 1 can be off, volume and sync of microphones 2 to 4, two mixes that
  follow the Audio tab in the Sound list of each camera, preview windows
  that stay open during a recording.
- v1.63.2, on `main`: the Tk window is removed; `ffrec.py` has only the recording code.
- v1.63.0 was the last version with both windows. Both of its test suites passed on Zorin OS 18.
- v62, the last release with only the Tk window, is under the tag `v62`. The branch `qt-poc` was merged into `main`.

## Tested

- The ffmpeg commands of 72 presets (288 commands) are the same as those of v1.63.0.
- No check of the old Tk suite went from passing to failing when its recording checks ran on the code after the removal.
- On Zorin OS 18, v1.64.0: all 28 tests passed, with the six screen cases. The two microphone mixes and the new place of the
  Sound list came after that run; the 22 tests without the screen cases passed again with them.
- On Zorin OS 18, v1.63.2: all 27 tests passed, with the six screen cases (`commands` and `window`
  were run again after their last change).
- The tests use simulated cameras, microphones, Wayland portal and tray.

## To check on the real machine

- A real recording with a real camera and microphone.
- v1.64.0: a recording of only sound with real microphones, and one with the system sound.
- v1.64.0: the volume of microphone 2 in a recording, in Test camera and in the sound test of the Effects tab.
- v1.64.0: the sync correction with only microphone 2.
- v1.64.0: recording a screen with the preview detached, and trying to close the preview.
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
- `engine_v54` fails 5 checks in the VSCodium terminal because of its ffmpeg 8.1: it has no `drawtext`, and its SVT-AV1 takes no
  bitrate limit (AV1 with VBR or CBR). The second one is a limit of ffrec with a new ffmpeg, not fixed yet.
- The v1.63.2 AppImage is built, not published yet (v62 is the published one).
- No licence chosen.
