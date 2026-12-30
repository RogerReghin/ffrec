# ffrec

A Python UI for using ffmpeg to record cameras and screens with audio, on Linux and on Windows 10 and 11.

ffrec is a Python program with a Qt window that builds and runs ffmpeg commands for you. It was
made on Zorin OS 18 (Ubuntu 24.04, GNOME on Wayland) with a USB webcam, and keeps a flat, plain look.

![The ffrec window: the preview, the camera controls and the recording buttons](docs/screenshot.png)

## What it does

- **Sources:** V4L2 cameras (MJPEG, or YUYV/NV12 for cameras such as phone-webcam apps and HDMI
  capture cards), screens, windows and a selected area of them (X11 or Wayland through the PipeWire portal), test pictures,
  network cameras and video files, and capture cards that ffmpeg can detect.
- **Up to four cameras at once**, joined (side by side, stacked, grid, picture-in-picture,
  background picture or video, with its own sound or another audio file). Each camera and the background can also be saved by itself, in separate files or tracks. Per-camera zoom
  (camera's own or digital), pan/tilt, flip, crop, borders, shapes and picture frames, and a test button for each.
- **Sound:** up to four microphones plus the system sound, per-source volume, a mixer per camera,
  each sound in its own track as well, ducking, and sound effects, per microphone or on the final mix (high/low pass, noise reduction that learns the noise of the room or uses a neural network, gate, compressor, limiter, EQ, loudness).
- **Only sound:** with no camera or screen in use, it records an `.m4a`, `.opus`, `.flac` or `.mp3` file.
- **Picture effects**, per camera or on the whole video: colour, curves, LUT, denoise, sharpen, blur,
  lens correction, vignette, text, clock, logo (also animated), green screen and more, with presets and a compare switch.
- **Encoding:** H.264, HEVC, VP9 and AV1 in software, VAAPI or NVENC; quality, VBR or CBR rate control;
  optional two-pass. Three capture modes: encode while recording, raw to disk with no encoding, or
  record raw and encode afterwards.
- **Outputs:** record and stream with one encode (tee muxer), RTMP/SRT/RTSP, HLS and DASH (with an
  optional local web server), a virtual webcam (v4l2loopback) and WHIP (needs ffmpeg 8.0 or newer).
- **Presets** that save every setting, and file names built from tokens: `{res} {fps} {timestamp}
  {date} {time} {preset} {cam1}..{cam4} {mic1}..{mic4}` and strftime codes.

## Requirements

The AppImage has everything inside. To run it from the source, on Ubuntu 24.04 or similar:

```
sudo apt install python3 python3-venv python3-gi ffmpeg v4l-utils pulseaudio-utils x11-xserver-utils
python3 -m venv --system-site-packages .venv
.venv/bin/pip install -r qt/requirements.txt
```

PipeWire or PulseAudio for sound, VAAPI drivers if you want hardware encoding, and
`v4l2loopback` for the virtual webcam. A GStreamer install is used for the Wayland screen share.

## Run

```
.venv/bin/python ffrec.py
```

The first start adds ffrec to the applications menu; this is also how a Wayland desktop finds its icon. To remove it,
delete `~/.local/share/applications/ffrec.desktop`.

`qt/README.md` tells how to change the layout of the window.

## Windows

1. Download `ffrec.vX.Y.Z.windows.zip` from the [Releases](https://github.com/RogerReghin/ffrec/releases) page.
2. Right-click it and choose *Extract All*. (ffrec cannot start from inside the .zip.)
3. Open the folder `ffrec` and start `ffrec.exe`. There is nothing to install.

The program is not signed, so Windows may show "Windows protected your PC": *More info*, then *Run anyway*. For a new version, unpack it into a new folder; your presets stay.

Not on Windows yet: single windows and the virtual webcam. Hardware encoding is for H.264
and H.265, and only what works on the PC is offered.

The zip contains a separate build of ffmpeg 8.1 by [gyan.dev](https://www.gyan.dev/ffmpeg/builds/), under the GPL version 3.

## Noise models

`models/bd.rnnn` and `models/lq.rnnn` are "beguiling-drafter" and "leavened-quisling" from
[GregorR/rnnoise-models](https://github.com/GregorR/rnnoise-models), unchanged. Their author says there that the models are not subject to copyright.

## Tests

```
sudo apt install xvfb dbus gir1.2-ayatanaappindicator3-0.1
tests/run_qt.sh                 # everything, a few minutes
tests/run_qt.sh tabs preview    # only these
```

The suite drives the real window with synthetic cameras and microphones, cut off from your desktop, your presets
and your devices.

## AppImage

Every release has two of them:

- `ffrec.vX.Y.Z.appimage`, with ffmpeg 6.1: take this one when in doubt.
- `ffrec.vX.Y.Z-ffmpeg8.appimage`, with ffmpeg 8: newer, and it can also stream with WHIP.

An AppImage uses its own ffmpeg. To use the one of your computer, for example a newer one, start it like this:

```
FFREC_USE_SYSTEM_TOOLS=1 ./ffrec.vX.Y.Z.appimage
```

This takes `ffmpeg` and `ffprobe` from your computer, when it has both; everything else stays from the AppImage. The Log tab
says which ffmpeg is used. A feature that your ffmpeg was built without is not available then.

### Building it

`packaging/build_appimage.sh` builds a self-contained `ffrec.vX.Y.Z.appimage` with the Qt window (Python, Qt, GTK,
ffmpeg, GStreamer and the helper tools inside). See the comments in the script for what it needs.

GitHub builds it too (`.github/workflows/appimage.yml`), on Ubuntu 24.04 and after all the tests:

- A tag with the version, such as `v1.66.0`, makes a draft release with both AppImages, the .zip for Windows and the notes of `CHANGELOG.md`.
- "Run workflow" on the Actions page only builds it, to try it: it is under "Artifacts" of that run.

Everything is tested and built twice: with the ffmpeg 6.1 of Ubuntu 24.04, and with ffmpeg 8, which Ubuntu 24.04 does not have
(`packaging/build_ffmpeg.sh` compiles it).

The same steps on an own Ubuntu 24.04 or Zorin OS 18:

```
sudo apt install $(grep -v '^#' packaging/ubuntu-packages.txt)
packaging/get_tools.sh
packaging/build_appimage.sh
packaging/check_appimage.sh ffrec.vX.Y.Z.appimage --tests
```

With ffmpeg 8:

```
sudo apt install $(grep -v '^#' packaging/ffmpeg8-packages.txt)
packaging/build_ffmpeg.sh
FFMPEG=packaging/tools/ffmpeg8 packaging/build_appimage.sh
```

## Versions

Every version is one commit (v1 to the latest), so `git log` and `git diff` show what changed.
See `CHANGELOG.md`.

## Notes

- Hardware zoom: many cameras ignore their own zoom at high resolutions such as 4K. Lower the
  resolution or use Digital zoom.
- GNOME on Wayland, before version 50.5: while a video fills the whole screen, a recording of that screen shows a still picture.
  GNOME sends such a video straight to the monitor and gives screen recorders nothing. The GNOME extension
  [Disable unredirect fullscreen windows](https://extensions.gnome.org/extension/1873/disable-unredirect-fullscreen-windows/)
  should prevent it; full-screen games can become a little slower with it.

## License

ffrec is under the [MIT license](LICENSE). The AppImages and the .zip for Windows also contain programs and libraries of others, which keep their own licenses:
among them FFmpeg (GPL), Qt and PySide6 (LGPL) and Python (PSF).
