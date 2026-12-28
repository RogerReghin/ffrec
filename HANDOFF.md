# Where things stand

Last updated 2026-12-28. Update this file when something here changes.

## Versions

- **The Windows port is paused** (2026-12-28): see the next section. It has no version yet, `v1.xx.x`, until the user chooses one.
- **v1.xx.x**, step 2b of `PORTING.md`, the first version for Windows. `native()` in `systems/` turns a finished
  command (v4l2, pulse, x11grab) into the one for the system; on Linux it changes nothing. Tested on Linux with made-up DirectShow devices
  (`t_qt_windows.py`). **Not tried on a real Windows PC yet**: the calls to Windows itself (screens, default microphone, playing sound), and
  everything with real cameras and microphones.
- Before that, also v1.xx.x: step 2a of `PORTING.md`. `Link` and `links_for` in `systems/linux.py` are the pipes with ffmpeg
  (`SourceFeed`, played sound, windows of single cameras); `PROGRAM` and `TEXT` are the options of every program that is started.
- v1.65.9, on `main`: network cameras and video files can be paused (`SourceFeed` in `ffrec.py`). ffmpeg cannot pause one input, so each of them has an
  ffmpeg of its own that decodes it, and ffrec passes its pictures and sound on to the main ffmpeg as a Matroska stream in a pipe. In a
  command it is `@feed:SIZE:RATE:ADDRESS` until `_spawn` starts it. Only the camera test and a background video are still read directly.
- v1.65.8, on `main`: a video as the background (`_bg_video` and `_bg_input` in `ffrec.py`), and `audio_delay` for own sounds (`_sound_graph`).
  Its AppImage has `pacat`, for the sound that is played; the older ones do not.
- v1.65.7, on `main`: the rate of the preview (`preview_fps`, `pick_preview_mode`), and the page Other Sources of the Video tab (`qt/sources.py`;
  `change_source` and `follow_source` in `ffrec.py` keep the presets right when a source is renamed, changed or deleted; `source_status` is
  its Status column).
- v1.65.6, on `main`: the sound test has three buttons, and the Compare box of the sound effects (`afx_bypass`) is gone.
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

## The Windows port: where it stopped, 2026-12-28

Everything is on the branch `windows-port`; `main` has nothing of it. `PORTING.md` has the plan (this is step 2b) and what was found out.
The titles of its first two commits say v1.66.0, which was never released: that number is free.

What there is:

- `systems/windows.py`: all that asks something of Windows. `packaging/windows/`: `build.py` makes the .zip (PyInstaller, ffmpeg from gyan.dev),
  `check.py` starts what was made, `start.py` is what `ffrec.exe` runs, `check_pc.cmd` and `check_pc.ps1` tell what a PC can do.
- `.github/workflows/windows.yml`: on every push to `windows-port`, builds the .zip ("Artifacts", `ffrec-windows`), tests and checks it.
- `tests/t_qt_windows.py` has four parts: quick, `record`, `files` and `real`. `tests/run_qt.sh windows windowsrec windowsfiles` runs the first three on
  Linux with made-up devices; `tests/run_windows.py` runs all of them on Windows. `real` asks Windows itself and cannot pass on Linux.

What is known:

- Works on GitHub's Windows: the build, and `ffrec.exe` starts and draws its six tabs.
- The first run there (commit `ec7810b`) failed in the step Tests after one second: the test loaded `systems/linux.py`, which needs `fcntl`. Corrected
  in `5452e60`. So the tests have **not really run on Windows yet**: new errors there are to be expected.
- **Nobody has reported trying ffrec on a real Windows PC yet.** Only `check_pc.cmd` was run, on a Windows 11 and a Windows 10 PC. On the first one the fast screen
  capture (`ddagrab`) and the AMD encoder work. On the second one only `gdigrab` and the processor do, and Media Foundation crashes ffmpeg.
  Used directly, not from another computer. Its encoder manages about 19 pictures per second in 1080p: use 720p there.

To go on, in this order:

1. Bring `main` into `windows-port` (the folder name fix is in both; keep the version with `_slashes`, which `C:\...` needs).
2. Look at the newest run of the workflow Windows. What failed is in its notes, which can be read without signing in:
   `https://api.github.com/repos/RogerReghin/ffrec/check-runs/JOB/annotations` (JOB from `.../actions/runs/RUN/jobs`). Correct, push, repeat.
3. The user tries the .zip on both PCs:
   - The window opens; cameras, microphones and screens have the right names.
   - Preview of the camera. A minute of camera and microphone: in sync, Stop leaves a file that plays.
   - Screen and microphone: the whole screen is there, also on a scaled screen.
   - The encoder engine "Automatic" (Video tab).
   - Listen, a text effect, a layout, a preset; a video file as a camera, paused during a recording.
   - A folder with an accent or a `'` in its name; "open file" and "open folder".
4. `check_pc.cmd` once more on the Windows 10 PC: since `ec7810b` it tries each graphics card on its own.
5. Then step 3 of `PORTING.md`, a version, and a job that puts the .zip in the release.

Still open: no licence is chosen for ffrec, and the .zip contains an ffmpeg under the GPL; the program is not signed, so SmartScreen warns.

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
- v1.65.8, the AppImage with its own Python, Qt and ffmpeg: 30 tests passed. (Keep the `v4l2-ctl` of `tests/env.sh` first in PATH: the one of the
  image reaches the real cameras.)
- v1.65.5, the AppImage with its own Python, Qt and ffmpeg: 24 tests passed; the sync tests, the simulated share and the screen cases cannot run there.
- v1.65.9: the sound that is played waits for as many pictures of its source as ffmpeg keeps on the way to the window: 3, or 5 in a
  recording of several sources (`_add_players`).
- v1.65.9: `t_qt_files.py pause`, with made-up files, a made-up live camera and one that goes away: file and camera go on where they should, sound
  and picture stay within 0.09 s, and no program is left running. With two real HLS streams and a simulated camera, a recording was 0.1 to
  0.2 s behind, and the two feeds took 0.1 of a CPU core together. At 1080p a feed was measured to add about 0.15 of a core, at 4K about 0.6.
- v1.65.7: `t_qt_files.py`, real recordings with made-up video files and a simulated camera and microphone: files repeat without a stop, and
  their sound is less than 0.09 s from their picture at every repeat.
- v1.65.7: `t_qt_files.py listen`, a made-up sound card: what is heard is within 0.1 s of the picture, and a recording is complete when the card
  freezes or fails (`SoundPlayer` and `_add_players` in `ffrec.py`, `audio_stream` in `systems/linux.py`).
- v1.65.7: a simulated camera with two real HLS streams was about 2 s behind for the whole recording; now 0.2 s (`read_ahead` in `ffrec.py`). With
  `-copyts`, ffmpeg's `time=` counts from the first picture, so it does not show such a delay: look at the times of the pictures (`showinfo`).
- v1.65.7: `t_qt_files.py net`, a made-up live camera (HLS) that sends 2 s at once: `in_blocks` and `from_zero` in `ffrec.py` play it at its own pace.
  The longest gap in the preview went from 2 s to 0.05 s, and its sound is 0.02 s from its picture in a recording.
- v1.65.7: `t_qt_sources.py`, with a made-up video file as the camera: at 30 FPS, 27 pictures per second reach the window (14 at most before).
- On Zorin OS 18, v1.65.6: all 32 tests passed, with the six screen cases, and the sound test was tried with a real microphone.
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

## The workflow on GitHub

- `.github/workflows/appimage.yml` runs the tests (`tests/run_ci.sh`: a failed one is repeated once, nothing may be skipped), builds the AppImage
  from scratch and checks it (`packaging/check_appimage.sh`). The first run, on 2026-12-26, built it; `engine_v49` failed there,
  because it records an X11 screen and GitHub has none (now it gets one from xvfb). The second run passed, and its AppImage worked on Zorin OS 18. Since
  v1.65.9 the release is made there too. What fails is said on the page of the run. Up to v1.65.8 every AppImage was made
  from the one before it, so the first ones built from scratch need a careful look on the real machine.
- Qt (`.github/actions/setup/action.yml`) and the tools (`packaging/get_tools.sh`) have fixed versions.
- For Windows and macOS: a `build` job for each, whose files the `release` job also takes.

## To check on the real machine

- v1.xx.x (Windows port), on Linux: a short try of everything that uses the pipes: listening, pausing, and the windows of single cameras.
- v1.65.9: pause a real RTSP camera (network cameras and files were tried).
- v1.65.8: a real camera, encoded by the graphics card, in front of a background video, also one of 4K.
- A real recording with a real camera and microphone.
- v1.65.7: "Listen to network cameras and video files" with real speakers and headphones, also when they are unplugged.
- v1.65.7: the preview at 30 and 60 FPS with a real camera and a shared screen, also during a recording (it has the FPS of the recording), and a real network camera (size, sound, sync).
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
