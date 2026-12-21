# Changelog

Every version is one commit; `git diff vA..vB` (by commit) shows the exact changes.
Descriptions are written for v49 onward. For v1 to v48, read the commit diffs.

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
