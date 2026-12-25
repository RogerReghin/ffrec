# Where things stand

Last updated 2026-12-25. Update this file when something here changes.

## Versions

- **v1.65.6**, on `main`: the sound test has three buttons, and the Compare box of the sound effects (`afx_bypass`) is gone.
- v1.65.5, on `main`: only a rectangle of the screen is recorded (`area` in the preset, `screen_area` and `fit_area` in `ffrec.py`, `AreaDialog` in
  `qt/windows.py`). It is drawn on a still picture (`grab_screen`), because a Wayland program cannot draw over the desktop.
  `auto_sync` is on by default, and Camera 1 has the mix of the selected microphones.
  Its AppImage is built with `libgstvideocrop.so`, which the older ones do not have. Published on GitHub on 2026-12-24.
- v1.65.4, on `main`: the live preview is on one clock too (`build_preview_command`), and its picture fills the width of the panel without
  black around it (`fit_picture` in `qt/pages_video.py`), beside a resize bar and a button that hides the camera controls. Settings without a
  field (picture-in-picture places, image adjustments, screen permission) were never saved: `save_current` now writes them all.
- v1.65.3, on `main`: every recorded sound also in its own track, after the mix (`sound_tracks`, `_with_own_tracks`).
- v1.65.2, on `main`: one clock for all the sources of a recording with a screen or several cameras (`one_clock` and `set_clock` in
  `ffrec.py`), and a Delay for the system sound. Only the sounds that the Sound boxes of the cameras in use ask for are recorded (`sounds_in_use`).
  Not built: a Calibrate button that measures the delay of each camera and microphone with a flash and a beep. The real devices
  were in sync without it.
- v1.65.1: a shared Wayland screen of 4K is read fast enough, and a background picture no longer forces 25 fps,
  and the automatic sync correction works with these screens.
- v1.65.0, step 1 of `PORTING.md`: the code that belongs to Linux is in `systems/linux.py`; the single-file program is gone.
  Next: step 2, Windows.
- v1.64.1, on `main` and published on GitHub with its AppImage: AV1 with VBR and CBR works with a new ffmpeg.
- v1.64.0: recordings of only sound, Camera 1 can be off, volume and sync of microphones 2 to 4, two mixes that
  follow the Audio tab in the Sound list of each camera, preview windows
  that stay open during a recording.
- v1.63.2: the Tk window is removed; `ffrec.py` has only the recording code.
- v1.63.0 was the last version with both windows. Both of its test suites passed on Zorin OS 18.
- v62, the last release with only the Tk window, is under the tag `v62`. The branch `qt-poc` was merged into `main`.

## Tested

- The ffmpeg commands of 72 presets (288 commands; 76 presets today) are the same as those of v1.63.0, but for the options of AV1 with VBR and CBR,
  and in v1.65.2 the sound of 9 of them, which had a microphone that no camera uses.
- No check of the old Tk suite went from passing to failing when its recording checks ran on the code after the removal.
- v1.65.0: the 22 tests that run outside Zorin, and three of the six screen cases. Every function that moved is the same as in
  v1.64.1, and both versions find the same on real cameras, microphones and screens.
- v1.65.1, with a simulated 4K screen at 60 Hz, a background picture and VAAPI, in real time: v1.65.0 lost 44 frames in 9 s and
  fell behind, v1.65.1 lost none. The picture of the new screen reader is the same, byte for byte.
- v1.65.1, sync with simulated sources and ffmpeg 6.1: the sound was 245 and 742 ms early, and is 27 ms late after the correction.
- v1.65.2: `t_qt_sync.py`, with simulated devices: sound within 15 ms and camera within 35 ms of the screen (one frame is 33 ms),
  with a camera that opens in 0.1 or 1.2 s, with ffmpeg 6.1 and 8.1.
- v1.65.3, with simulated devices that each play a tone: what is in every sound track of real files (mp4, mkv, webm, m4a), in every
  kind of layout.
- v1.65.4: `t_qt_previewsync.py`, with simulated devices: camera and screen within 60 ms in the preview (250 to 460 ms before, more
  with a slower camera), the detached windows within 40 ms of each other.
- v1.65.5: `t_qt_area.py`, with a simulated Wayland share: the recording and the preview show exactly the selected part. X11 only by its command.
- v1.65.5, the AppImage with its own Python, Qt and ffmpeg: 24 tests passed; the sync tests, the simulated share and the screen cases cannot run there.
- On Zorin OS 18, v1.65.4: all 31 tests passed, with the six screen cases.
- On Zorin OS 18, v1.65.3: all 30 tests passed, with the six screen cases, and a recording with real devices was checked.
- On Zorin OS 18, v1.65.2: all 29 tests passed, with the six screen cases. Real devices: screen, camera, microphone and system sound in sync.
- On Zorin OS 18, v1.65.1: all 28 tests passed, with the six screen cases.
- On Zorin OS 18, v1.65.1, real devices: recordings are smooth, camera and microphone in sync, full screen works with unredirection
  off. The sound of the screen is still 100 to 200 ms early.
- On Zorin OS 18, v1.65.0: all 28 tests passed, with the six screen cases.
- On Zorin OS 18, v1.64.1: all 28 tests passed, with the six screen cases.
- On Zorin OS 18, v1.63.2: all 27 tests passed, with the six screen cases (`commands` and `window`
  were run again after their last change).
- The tests use simulated cameras, microphones, Wayland portal and tray.

## To check on the real machine

- A real recording with a real camera and microphone.
- v1.65.5: an area of a real Wayland screen and of a shared window: the right part, sharp, also after a restart of ffrec.
- v1.65.4: the sync of the live preview, joined and with detached windows; that Wayland does not ask again what to share.
- v1.65.1: a Wayland share of the 4K screen with a video playing: no frames dropped in the log, and a smooth recording;
  the sound of the screen in sync; full screen with unredirection off (GNOME bug, see `README.md`).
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
- `engine_v54` fails 3 checks (text and clock) in the VSCodium terminal: its ffmpeg 8.1 has no `drawtext`.
- No licence chosen.
