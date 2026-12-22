# Changelog

Every version is one commit; `git diff vA..vB` (by commit) shows the exact changes.
Descriptions are written for v49 onward. For v1 to v48, read the commit diffs.

## v1.63.0 (was v63; the first release with the Qt window)
- Version numbers have three parts now. The Tk program and the Qt window show the same one.
- The window title is only "ffrec". The version is under Log in the bar on the left; a click on it opens the project
  page in the browser.
- The AppImage has the Qt window. It can be built from the libraries of an older ffrec AppImage.
- A running live preview restarts by itself when a setting that changes its picture is changed (picture
  effects, cameras, frame rate, layout, shapes, places), and goes on after another preset is loaded.
- Closing the main window also closes the detached preview and the camera windows, so the program ends.
- A shared Wayland screen offers its real sizes again, up to 4K (the list was fixed at 1920x1080). The size comes
  from the desktop or the kernel, so it is also right with a scaled desktop: 4K at 150% was offered as 5120x2880.
- Buttons, lists and fields of a group have the same height and width; camera lists use the whole row.
- A new single-file build updates the `.ui` files in `~/.config/ffrec-qt/ui` that were never edited.
- The preset in use is shown at the top and the status bar is back at the bottom, as in the Tk program. The Save and
  Revert buttons are gone (settings are saved by themselves); Reload .ui is only shown with `--dev`.
- When the window is too low for a tab, the tab scrolls; its rows no longer overlap. The mouse wheel changes a list,
  number or slider only after it was clicked.
- The tabs at the top are now a bar on the left, with an icon and a name for each one, Log at the bottom. The button with three lines
  shows or hides the names; the choice is remembered in `presets.window.json`, next to the presets.
- Flat look, light and dark, with the colours of the Tk program.
- `ffrec.py`: the ffmpeg helpers (silence check, sync fix, two passes, sound test) no longer read the keyboard. Started
  as a background job of a terminal, the program froze after a recording.

## v62
- Camera and microphone lists are always sorted alphabetically (natural order, ignores case), in the
  Audio tab dropdowns too, also after a rescan.

## v61
- The log says which device each microphone really is, with mute state and volume, and warns when it
  is muted or at 0%. After a recording it checks the sound track and warns when it is silent.
- Hardware zoom is read back from the camera after it is set; a note warns that cameras often ignore
  their own zoom above 1080p.

## v60
- Vertical scrolling in the Effects tabs (picture and sound) and in the Output tab.

## v59
- The sound test plays with `paplay` first (bundled in the AppImage), `ffplay` as a fallback.

## v58
- File name tokens `{preset}`, `{cam1}`..`{cam4}`, `{mic1}`..`{mic4}`.

## v57
- Virtual (v4l2loopback) cameras such as Iriun are listed; only ffrec's own virtual-webcam output is hidden.
- Cameras without MJPEG are read in their own format (YUYV, NV12, YU12…).

## v56
- Picture effects: each camera's list follows the cameras in use; new target "Whole video".
- Sound test reworked: choose the source, record once, apply the effects any number of times.

## v55
- Per-camera Sound box shows microphone names. Preset names up to 255 characters.

## v54
- One encode for file and stream (tee muxer); HLS, DASH, WHIP and virtual webcam outputs.
- More encoders (software, VAAPI, NVENC) and rate control; two-pass.
- Picture and sound effects with presets and a compare switch.
- More inputs: test pictures, network cameras and files, detected capture cards.
- Capture modes: encode while recording, raw with no encoding, record raw and encode afterwards.

## v49 to v53
- Screen-share Auto size; Wayland window crop probe; rounded-corner ratio (two decimals);
  borders and shapes in all layouts; Test camera and Check zoom in each camera's panel;
  per-camera test; layout groups shown only for their layout.
