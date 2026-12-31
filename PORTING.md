# Porting ffrec to Windows and macOS

Written 2026-12-24 from a review of v1.64.1, updated for the branch `windows-port`. Read `CLAUDE.md` and `HANDOFF.md` first; their rules
still apply.

## Goal

Run ffrec on Windows and macOS as well as Linux, from the same code, without changing what it does on Linux.

- Order: **Windows first**, then macOS.
- Machines for real tests: Windows 10, Windows 11, and an Intel Mac mini 2018 with macOS Sequoia (15). There is none with
  Apple Silicon.

## How the code is divided

- `systems/__init__.py` picks the module of the system. `ffrec.py` takes from it the names in `systems/linux.py`'s `__all__`.
  A new system needs a module with the same names. `t_qt_systems.py` checks this for Linux.
- `system_language()` in `systems/` gives the language of the system, such as `pt_BR`. The window is translated by `languages/`.
- The tests replace names in `ffrec.py` (`core.list_cameras = ...`), so `ffrec.py` must keep calling them by name.
- `rewrite_inputs()` changes the inputs of a finished command (today for `lavfi:`, `url:` and `dev:`). The recording, preview and
  camera test commands all go through it. The `-f v4l2` and `-f pulse` in the commands can be translated there.
- These commands do not go through it: `grab_zoom_frame()` (in `systems/`), and the sound test (`test_input()` in
  `qt/pages_fx.py`, run by `audio_record()`).
- `tests/commands.json` has the ffmpeg commands of 76 presets. They must stay identical on Linux.

## What each system needs

| Area | Linux (done) | Windows | macOS |
|---|---|---|---|
| Cameras | `v4l2-ctl` | `dshow` | `avfoundation` |
| Resolutions | `v4l2-ctl` | `dshow -list_options true` | another method |
| Microphones | `pactl`, `-f pulse` | `dshow` | `avfoundation` |
| Mute and volume check (`source_info`) | `pactl` | skip at first | skip at first |
| Screen | `x11grab`, Wayland portal | `ddagrab` or `gdigrab` | `avfoundation` screen device |
| System sound | PulseAudio monitor | WASAPI loopback, outside ffmpeg (`SystemSound`) | virtual driver such as BlackHole |
| Zoom, focus, image controls | `v4l2-ctl` | `IAMCameraControl`, `IAMVideoProcAmp` (DirectShow) | off at first |
| Virtual webcam | v4l2loopback | off | off |
| Hardware encoding | VAAPI, NVENC | NVENC, Quick Sync (`qsv`), AMD (`amf`), Media Foundation (`mf`) | VideoToolbox |
| Fonts for text effects | `fc-match`, `fc-list` | system font | system font |
| Open file or folder | `xdg-open`, `gdbus` | `os.startfile`, `explorer /select,` | `open`, `open -R` |
| Tray and notifications | GTK indicator, `notify-send` | Qt tray icon | Qt tray icon |
| Sound playback | `paplay`, `ffplay` | `ffplay` or Qt | `afplay` |
| Videos folder | `xdg-user-dir` | the Videos folder of the user | `~/Movies` |

How the common code stays common:

- Commands are written as for Linux: `v4l2`, `pulse`, and `x11grab` for a screen that ffmpeg reads itself (the kind of source `x11`). `native()` in
  `systems/` translates the finished command when ffmpeg is started. The log shows the translated one.
- `LACKS` in `systems/` is what a system cannot do yet; `ABSENT` in `qt/qtbase.py` are the fields that are hidden for it.
- `HW_APIS` in `systems/` are the ways to encode; with `HW_TESTED` each one is tried first (`test_encoders` in `ffrec.py`).
- `KNOWN_ERRORS` in `systems/` explains what ffmpeg says on that system.
- The tray icon is a separate GTK program (`_tray_start`, `TRAY_CODE`), only on Linux. So is the menu entry (`qt/desktop.py`).

### Windows: what was found out

- Every DirectShow input has the clock of Windows since it was started. `clock_shift()` makes it the time of day. The times that
  cameras give are not used, but the time of arrival: OBS has other ones, and those of a real webcam were 510 ms too early, all the time.
- `ddagrab` (light) reaches only the screens of the first graphics card, one at a time, and did not work on every PC: `gdigrab` is used then. The
  ffmpeg from gyan.dev tells Windows that it knows scaled screens, so sizes are real pixels.
- A hardware encoder that does not work can crash ffmpeg (seen with Media Foundation and an old Intel driver).
- Links with ffmpeg are sockets on 127.0.0.1. ffmpeg is stopped with the key `q`, so there it has a stdin and no `-nostdin`.

### Hardware encoders

`ffmpeg -encoders` lists what ffmpeg was built with, not what the computer can do. So: take the encoders in that list, encode a
few made-up frames with each one, and offer only those that work. Each one has its own options for quality and bitrate.
Software H.264 is always there when none works.

### Fails outright on Windows (solved in step 2b)

1. `send_signal(signal.SIGINT)` raises `ValueError`. `stop_ffmpeg()` has to send `q` to ffmpeg's stdin there. Today the commands
   use `-nostdin` and `stdin=DEVNULL`, so both must change there. Keep SIGINT on Linux: with a Wayland screen, stdin
   carries the frames.
2. `pass_fds` is not supported. It is only used by `Link` and `links_for` in `systems/` (and for a Wayland screen). On Windows a link will be a
   local socket: ffmpeg opens `tcp://127.0.0.1:PORT`. Tried on Linux: 748 pictures per second in 1080p, 202 in 4K, in and out.
3. `os.getuid()` does not exist: `user_temp_dir()` needs another name for the folder.

All three work on macOS.

### Look at this again

- Automatic sync (`_track_start`, `_maybe_fix_sync`) relies on `-ts mono2abs`, a v4l2 option. The start times of camera and
  sound may not be comparable on the other systems. Measure before enabling it.
- Filter paths with a drive letter (`C:\...`) go through `_fpath`. It escapes `\` and `:`, but was not tried on Windows.
- Qt 6.12 is the last version for Windows 10: stay on it there. Check macOS 15.

## Plan

1. **Done in v1.65.0, Linux only.** The code of the system is in `systems/linux.py`, with the same commands and behavior.
2. **Basic Windows**, approved on 2026-12-26, on the branch `windows-port`:
   - `packaging/windows/check_pc.cmd` is run on the Windows PCs; its answers decide the details. They have device names: keep them out of the repository.
   - 2a (done): the shared code, only on Linux.
   - 2b (written, to be tried on the real PCs): `systems/windows.py`, a portable `.zip` built by GitHub, and the tests there with made-up devices. Sound of the system, several cameras,
     sync, tray icon and installer are in step 3.

   One camera, screen, microphone, preview, H.264 in software and with the hardware encoders that pass the
   test above. The three failures. A test script to run on the Windows machines.
3. **Complete Windows.** Several cameras, the other codecs in hardware, sync, tray icon, installer.
4. **macOS.** The same steps, with VideoToolbox, and an `.app` in a `.dmg`.

Add regression tests at every step and run the full suite before each delivery.

## Packaging

- PyInstaller, `--onedir`, run on each target system: it does not cross-compile. GitHub Actions has Windows and macOS runners,
  free for public repositories. Cameras and screen capture still need real machines.
- **Windows:** an installer (Inno Setup) and maybe a portable `.zip`. Unsigned programs get a SmartScreen warning.
  Azure Artifact Signing accepts individuals only in the USA and Canada; the alternative is an OV certificate.
- **macOS:** `Info.plist` needs `NSCameraUsageDescription` and `NSMicrophoneUsageDescription`; the user allows screen recording in
  System Settings. Without a Developer ID and notarization (US$ 99 a year), the user must choose Open Anyway in Privacy &
  Security.
- Proposed: start unsigned and explain it in the README.
- An ffmpeg build with libx264 is under the GPL: shipping it brings its obligations, including the source code. ffrec
  itself is under the MIT license; ffmpeg is a separate program beside it.

The notes about macOS come from reading the code and the documentation.
