# ffrec

**ffrec records your cameras, your screen and your sound into one video file, on Linux and on Windows 10 and 11.** It can also stream
live while it records.

Put up to four pictures (webcams, capture cards, the screen, network cameras, video files) side by side, in a grid, one inside the other or in
front of a background. Mix up to four microphones with the sound of the computer, add effects, watch the result in a live preview, and press
*Start recording*.

ffrec is a window for [FFmpeg](https://ffmpeg.org): it builds the ffmpeg command from your choices, runs it, and shows it in the Log tab. You
don't need to know ffmpeg. It is free, open source, and needs no account.

![The ffrec window: the preview of three cameras, a paused network camera and a video file that plays, the camera controls and the recording buttons](docs/screenshot.png)

**[Download the latest version](https://github.com/RogerReghin/ffrec/releases/latest)** · [What is new](CHANGELOG.md)

- [What you can do with it](#what-you-can-do-with-it)
- [Features](#features)
- [Linux and Windows compared](#linux-and-windows-compared)
- [Install on Linux](#install-on-linux)
- [Install on Windows](#install-on-windows)
- [How to use it](#how-to-use-it)
- [Command line](#command-line)
- [Files and settings](#files-and-settings)
- [Problems and solutions](#problems-and-solutions)
- [For developers](#for-developers)
- [License](#license)

## What you can do with it

- Record a lesson or a demonstration: the screen, with your camera in a corner and your voice.
- Record an interview or a podcast with several cameras and microphones, and keep each one in its own file or track for editing.
- Stream to YouTube, Twitch or your own server, and keep a recording at the same time.
- Record a game console or another device through an HDMI capture card.
- Record only sound, such as a podcast or a voice-over, without any camera or screen.
- Put music behind a recording.

## Features

### Pictures

| Source | Details |
|---|---|
| Cameras | USB webcams, HDMI capture cards and phone-webcam apps that show up as a camera |
| Screen | One display, all of them, or a rectangle that you draw. On Wayland also a single window |
| Network cameras | RTSP, HTTP and HLS addresses. One that stops answering comes back by itself |
| Video files | Used like a camera; they start again at their end |
| Test pictures | Color bars, a moving test card, black |

Network cameras, video files and audio files are kept in one list, on the *Other Sources* tab, for all presets.

- Up to **four at once**. Each has its own resolution, FPS, delay and sound.
- Network cameras and video files can be paused during a recording, while everything else goes on. A network camera is live again afterwards, or goes on from where it stopped.

### Layouts

- Side by side, stacked, grid, picture-in-picture, or in front of a background picture or video.
- Picture-in-picture places from a 2x2 to a 5x5 grid, with fine positioning.
- Shapes for each camera: rectangle, rounded rectangle, ellipse, circle, or your own picture frame (a PNG with a transparent opening), with borders and a
  colored box.

### Camera controls

- Zoom and pan, done by the camera itself or digitally.
- Flip, focus, and image adjustments such as brightness, contrast and white balance, when the camera has them.
- A test for each camera, and a check of what its own zoom really does.

### Sound

- Up to **four microphones** and the **system sound**, each with its own volume and delay.
- **Background audio**: music or any other sound from an audio or video file. It is set up like a microphone, and starts again at its end.
- A choice of sound for each camera: a microphone, a mix, its own sound, or none.
- Ducking: the system sound gets lower while somebody speaks.
- Listen to the sources while you preview or record.
- Pictures and sounds are kept in sync automatically.

### Recording only sound

With no camera or screen in use, ffrec is a sound recorder:

- It records the microphones, the system sound and the background audio, with their volume, delay and effects.
- Files: `.m4a` (AAC), `.opus`, `.flac` (without loss) or `.mp3`.
- Besides the mix, each sound can be saved by itself: as a track of the `.m4a`, or as a file of its own with the other types.

### Separate files and tracks, for editing

Besides the joined video, ffrec can save every source by itself in the same recording. All of them start at the same moment, so they fit together in a
video editor.

| Setting | What you get |
|---|---|
| *Also save each source*: **In separate files** | A folder with the joined video and one file for each camera (`_cam1`, `_cam2`…) |
| *Also save each source*: **In separate tracks (mkv)** | One `.mkv` file. Its first tracks are the joined video and its sound, followed by those of each camera |
| *The background too* | The background picture or video as well, with the background audio |
| *Also record each sound in its own track* | After the mix, one track for each microphone, the system sound and the background audio |

- Each camera is saved at its full size, with its zoom, flip and effects, but without shape, box and position, and with the sound chosen for it.
- Every source is one more video to encode at the same time, so this needs a faster computer.

### Effects

Picture effects work on one camera or on the whole video. Sound effects work on one microphone, on the background audio or on the final mix. You can put them in any order, and
start from a preset.

| Group | Effects |
|---|---|
| Color | Brightness, contrast, saturation, warmth and tint, hue, curves, LUT (`.cube`), looks such as black and white |
| Picture clean-up | Denoise (fast or best), sharpen, blur, stabilize, lens correction |
| Look and motion | Vignette, fade in, slow zoom |
| Text and graphics | Text, clock and date, logo (also animated), green screen |
| Sound clean-up | Low cut, high cut, noise reduction that learns the noise of your room, noise reduction for voices with a neural network |
| Sound dynamics and tone | Noise gate, compressor, limiter, loudness, equalizer, volume, echo |

- *Compare* shows the picture without its effects. The sound test plays 5 recorded seconds with and without them.

### Preview

- A live preview of the joined picture, with the FPS of the main camera. It can stay on during the recording.
- The arrow of *Start preview* shows the whole video, one camera alone, or the background alone.
- The preview, each camera and the background can be detached into windows of their own, all cameras also at once.

### Encoding and files

- **Video:** H.264, H.265 (HEVC), AV1 and VP9.
- **Sound:** AAC, Opus, FLAC and MP3.
- **Files:** `.mp4`, `.mkv` and `.webm`.
- **On the graphics card:** see [the comparison](#linux-and-windows-compared). What is offered depends on your card.
- **Rate control:** constant quality, variable bitrate or constant bitrate, and a second pass after the recording.
- **For slow computers:** record without encoding ("raw"), and encode afterwards. Raw files are very large.
- **File names from a template**, with the date, resolution, FPS, preset and the names of cameras and microphones.

### Live outputs

- RTMP and RTMPS (YouTube, Twitch and others), SRT and RTSP, in the size of the recording or smaller.
- HLS and DASH folders, with a small web server for your network.
- WebRTC through WHIP. It needs ffmpeg 8 or newer: take the package with `-ffmpeg8` in its name.
- A virtual webcam, so that other programs can use the picture (Linux only).
- One encode can feed the file and the live outputs together, which saves processor time.

### Convenience

- The window is in **US English, Brazilian Portuguese or European Portuguese**, by the language of your system (other languages get English).
  [Adding a language](languages/README.md) means translating one text file.
- **Presets** keep a complete set of settings under a name. You can clone and rename them.
- ffrec can hide all its windows during a recording. Its icon in the system tray stops the recording and brings them back.
- Extra seconds are recorded after *Stop*, if you want them, so that the end is not cut.
- The Log tab shows the exact ffmpeg command, with warnings and errors in color.

## Linux and Windows compared

| | Linux | Windows 10 and 11 |
|---|---|---|
| Cameras, microphones, system sound | Yes | Yes |
| Whole screen, or an area of it | Yes (X11 and Wayland) | Yes |
| A single window | Wayland only | Not yet |
| Virtual webcam | Yes, with `v4l2loopback` | Not yet |
| Encoding on the graphics card | VAAPI (Intel, AMD) and NVENC (NVIDIA) | NVIDIA, Intel, AMD and Media Foundation, for H.264 and H.265 |
| Package | AppImage | `.zip`, nothing to install |

There is no version for macOS yet.

## Install on Linux

### AppImage

It needs a 64-bit Intel or AMD computer, with a system about as new as Ubuntu 24.04 or newer. Python, Qt and ffmpeg are inside.

1. Download one of the two files from the [Releases](https://github.com/RogerReghin/ffrec/releases/latest) page:
   - `ffrec.vX.Y.Z.appimage`, with ffmpeg 6.1. **Take this one when in doubt.**
   - `ffrec.vX.Y.Z-ffmpeg8.appimage`, with ffmpeg 8. It can also stream with WHIP.
2. Make it executable and start it (write the real version in place of `X.Y.Z`):

   ```
   chmod +x ffrec.vX.Y.Z.appimage
   ./ffrec.vX.Y.Z.appimage
   ```

The first start adds ffrec to your applications menu.

**Optional extras**

- Encoding on an Intel or AMD graphics card uses the VAAPI driver of your system. `vainfo` (package `vainfo`) shows whether it works.
- The virtual webcam needs a kernel module:

  ```
  sudo apt install v4l2loopback-dkms
  sudo modprobe v4l2loopback exclusive_caps=1 card_label=ffrec
  ```

**Update:** download the new file, start it once, and delete the old one.

**Remove:** delete the AppImage and `~/.local/share/applications/ffrec.desktop`. Your settings are in `~/.config/ffrec`.

### From the source code

On Ubuntu 24.04 or similar:

```
sudo apt install git python3 python3-venv python3-gi ffmpeg v4l-utils pulseaudio-utils x11-xserver-utils \
  gir1.2-gtk-3.0 gir1.2-ayatanaappindicator3-0.1 gstreamer1.0-tools gstreamer1.0-pipewire
git clone https://github.com/RogerReghin/ffrec.git
cd ffrec
python3 -m venv --system-site-packages .venv
.venv/bin/pip install -r qt/requirements.txt
.venv/bin/python ffrec.py
```

## Install on Windows

1. Download one of the two files from the [Releases](https://github.com/RogerReghin/ffrec/releases/latest) page:
   - `ffrec.vX.Y.Z.windows.zip`, with ffmpeg 6.1. **Take this one when in doubt.**
   - `ffrec.vX.Y.Z-ffmpeg8.windows.zip`, with ffmpeg 8. It can also stream with WHIP.
2. Right-click it and choose *Extract All*. ffrec cannot start from inside the .zip.
3. Open the folder `ffrec` and double-click `ffrec.exe`. Python, Qt and ffmpeg are inside.

- **"Windows protected your PC"** can appear, because the program is not signed: choose *More info*, then *Run anyway*.
- **Start menu:** right-click `ffrec.exe` and choose *Pin to Start*.
- **Update:** unpack the new version into a new folder and delete the old one. Your presets stay.
- **Remove:** delete the folder. Your settings are in `%APPDATA%\ffrec`.

## How to use it

### Your first recording

1. **Video tab:** choose a camera or the screen as *Camera 1*. For more pictures, tick *Use* on Camera 2, 3 or 4, and choose how to join them
   under *Layout*.
2. **Audio tab:** tick *Use* on your microphone. For the sound of the computer, choose a mix with system sounds in the *Sound* list of the camera
   (Video tab).
3. **Preview tab:** press *Start preview* to check the picture. For a screen, *Select area…* records only a part of it.
4. **Output tab:** choose the folder and the name of the files. Without a choice, they go to your Videos folder.
5. Press **Start recording**, and the same button, now **Stop recording**, at the end. *Open video* plays the result.

**Only sound:** untick *Use* on all cameras (Video tab), and choose the type of file under *Sound codec* (Audio tab). There you can also tick the system sound.

**Separate files or tracks:** choose them at *Also save each source* (Video tab, *Layout*). For the sounds, tick *Also record each sound in its own track*
(Audio tab).

**Background music:** add the file with *Add audio file* (Other Sources tab), then tick *Use* under *Background audio* (Audio tab).
Is there a short gap each time it starts again? Press *Find and skip any silence* there. For a click, tick *Blend the end into the start*.

**A video or picture behind the cameras:** choose the layout *Background image* (Video tab, *Layout*). Under *Picture or video*, choose a video file of Other Sources, or
press *Browse…* for any picture or video on the computer.

On Wayland, your desktop asks which screen or window to share. *Choose what to share…* asks again.

Settings are saved in the current preset. To keep several setups, create more on the **Presets** tab.

### The tabs

| Tab | What is there |
|---|---|
| Preview | Live preview, camera controls, listening |
| Video | Cameras and screens, layout, appearance, encoding |
| Audio | Microphones, system sound, background audio, sound codec, sync |
| Other Sources | The list of network cameras, video files and audio files |
| Effects | Picture and sound effects, noise learning, sound test |
| Output | Folder, file name, live streaming, HLS, DASH, WHIP, virtual webcam |
| Presets | Create, load, rename, clone and delete presets |
| Log | The ffmpeg command and all messages |

### File names

The default is `rec_{res}_{fps}fps_{timestamp}`. These words are replaced:

| Token | Becomes |
|---|---|
| `{res}`, `{fps}` | Resolution and pictures per second |
| `{timestamp}` | Date and time, such as `20261231_153000` |
| `{date}`, `{time}` | The date or the time alone |
| `{preset}` | The name of the preset |
| `{cam1}` to `{cam4}` | The names of the cameras |
| `{mic1}` to `{mic4}` | The names of the microphones |

Date codes such as `%Y-%m-%d` work too.

### Keyboard

| Where | Key | What it does |
|---|---|---|
| List of presets | Enter, F2, Delete | Load, rename, delete |
| List of other sources | F2, Delete | Change, delete |
| *Detach preview* | Alt+Down | Open the list of cameras |

## Command line

The options choose how the window opens. **A recording cannot be started from the command line yet.**

| Option | What it does |
|---|---|
| `--preset NAME` | Open with this preset. If there is none with that name, the current one is used |
| `--tab TAB` | Open on this tab: `preview`, `video`, `audio`, `sources`, `effects`, `output`, `presets` or `log` |
| `--presets FILE` | Use this presets file instead of your own, for example to try something without changing your presets |
| `--lang CODE` | Show the window in this language, `en_US`, `pt_BR` or `pt_PT`, whatever the language of the system is |
| `--screenshot PNG` | Save a picture of the window, with the tab chosen by `--tab`, and quit |
| `-h`, `--help` | List the options. `ffrec.exe` shows nothing, because it has no console |

For people who change the layout of the window:

| Option | What it does |
|---|---|
| `--ui-dir FOLDER` | Read the `.ui` files from this folder |
| `--dev` | Show a line about the `.ui` files, with a *Reload* button |
| `--no-watch` | Do not reload when a `.ui` file changes |

**Examples**

Linux, AppImage:

```
./ffrec.vX.Y.Z.appimage --preset "Two cameras" --tab video
```

Linux, source code:

```
.venv/bin/python ffrec.py --presets /tmp/try.json
```

Windows, in a terminal opened in the folder `ffrec`:

```
.\ffrec.exe --preset "Two cameras" --tab video
```

On Windows you can also make a shortcut to `ffrec.exe` for each preset: in its *Properties*, add the options at the end of *Target*.

### Use your own ffmpeg (AppImage)

An AppImage uses the ffmpeg inside it. This takes `ffmpeg` and `ffprobe` from your computer instead, when it has both:

```
FFREC_USE_SYSTEM_TOOLS=1 ./ffrec.vX.Y.Z.appimage
```

The Log tab says which ffmpeg is used. What your ffmpeg was built without is not available then.

## Files and settings

| | Linux | Windows |
|---|---|---|
| Presets and list of other sources | `~/.config/ffrec` | `%APPDATA%\ffrec` |
| Recordings, unless you choose another folder | Your Videos folder | Your Videos folder |

To back up your settings or take them to another computer, copy that folder while ffrec is closed.

**Before you share these files:** stream keys, WHIP tokens and the passwords of network cameras are in them as plain text.

## Problems and solutions

| Problem | What to try |
|---|---|
| The recording does not start, or something is missing in it | Look at the **Log** tab: errors are red |
| A camera is slow | Give it more light: many webcams slow down in the dark. Then try a lower resolution |
| The camera's own zoom does nothing | Many cameras ignore it at high resolutions such as 4K. Lower the resolution, or use the digital zoom |
| The recording has too few pictures per second | Try encoding on the graphics card, a faster *Speed*, a smaller size, or *Record raw, encode afterwards* |
| Echo or howling while listening | Use headphones: near speakers a microphone hears itself |
| Windows: a camera or microphone cannot be opened | In the Windows settings, under *Privacy* (*Privacy & security* on Windows 11), allow desktop apps to use the camera and the microphone |
| Windows: ffrec disappeared during the recording | It hides itself when that is chosen. Its icon is near the clock, maybe behind the arrow `^` |
| Linux: a full-screen video is a still picture in the recording | An error of GNOME: see [Full-screen videos on GNOME](#full-screen-videos-on-gnome) |

Something else? [Open an issue](https://github.com/RogerReghin/ffrec/issues) with the text of the Log tab. Remove stream keys, passwords and private
addresses from it first.

### Full-screen videos on GNOME

**What you see:** you record the screen, and a video plays in full screen. In the recording it is a still picture, while the sound goes on.

**Who has it:** GNOME before version 50.5, in a Wayland session. Ubuntu 24.04 and Zorin OS 18 have GNOME 46. Windows and X11 sessions do not have this problem.

**Why:** when a window fills the whole screen, GNOME sends its picture straight to the monitor to save work ("unredirection"), and gives nothing
to screen recorders. It is an error of GNOME, so other recorders have it too.

**The lasting solution:** an extension that turns this off.

1. Install [Disable unredirect fullscreen windows](https://extensions.gnome.org/extension/1873/disable-unredirect-fullscreen-windows/), from that
   page or with the app *Extension Manager*.
2. Log out and in again.
3. Check that it is active. This command must print a line:

   ```
   gnome-extensions list --enabled | grep -i unredirect
   ```

**Only until you log out:** press `Alt+F2`, type `lg` and press Enter. Type this line, press Enter, and close with `Esc`:

```
Meta.disable_unredirect_for_display(global.display)
```

**The price:** full-screen games can become a little slower.

**How ffrec warns you:** when you share a screen and GNOME has this problem, ffrec says so on the Preview tab and in the log, and once in a message
before the first recording. The warning goes away with the extension. ffrec cannot see the command above, so then the warning stays.

## For developers

| Where | What |
|---|---|
| `ffrec.py` | Everything that records: presets, devices, ffmpeg commands |
| `qt/` | The window (PySide6). [qt/README.md](qt/README.md) tells how to change its layout |
| `systems/` | What differs between Linux and Windows |
| `languages/` | The translations. [languages/README.md](languages/README.md) tells how to add one |
| `tests/`, `packaging/` | The tests, the AppImage and the .zip |
| [PORTING.md](PORTING.md) | How ffrec gets to other systems |

### Tests

They use the real window with simulated cameras and microphones, cut off from your desktop, presets and devices. After the steps of
[From the source code](#from-the-source-code):

```
sudo apt install xvfb dbus imagemagick
tests/run_qt.sh                 # everything, a few minutes
tests/run_qt.sh tabs preview    # only these
```

### Build the AppImage

On Ubuntu 24.04 or Zorin OS 18:

```
sudo apt install $(grep -v '^#' packaging/ubuntu-packages.txt)
packaging/get_tools.sh
packaging/build_appimage.sh
packaging/check_appimage.sh ffrec.vX.Y.Z.appimage --tests
```

With ffmpeg 8, which Ubuntu 24.04 does not have:

```
sudo apt install $(grep -v '^#' packaging/ffmpeg8-packages.txt)
packaging/build_ffmpeg.sh
FFMPEG=packaging/tools/ffmpeg8 packaging/build_appimage.sh
```

### Builds on GitHub

- *Run workflow* on the Actions page tests and builds the AppImages or the Windows .zip files. The result is under "Artifacts" of that run.
- A tag with the version, such as `v1.66.0`, tests and builds everything, and makes a draft release with the notes of [CHANGELOG.md](CHANGELOG.md).

## License

ffrec is under the [MIT license](LICENSE). The packages also contain programs and libraries of others, which keep their own licenses: among them
FFmpeg (GPL), Qt and PySide6 (LGPL) and Python (PSF). The FFmpeg in the Windows .zip files is a build by
[gyan.dev](https://www.gyan.dev/ffmpeg/builds/), under the GPL version 3.

The noise models `models/bd.rnnn` and `models/lq.rnnn` are "beguiling-drafter" and "leavened-quisling" from
[GregorR/rnnoise-models](https://github.com/GregorR/rnnoise-models), unchanged. Their author says there that the models are not subject to copyright.
