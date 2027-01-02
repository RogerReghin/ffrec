# Changelog

Every version is one commit; `git diff vA..vB` (by commit) shows the exact changes.
Descriptions are written for v49 onward. For v1 to v48, read the commit diffs.

## v1.67.0
- Windows has two .zip files now, like the AppImages for Linux. `ffrec.vX.Y.Z.windows.zip` has ffmpeg 6.1 and is the one to take when in doubt (v1.66.0 had ffmpeg 8).
  `ffrec.vX.Y.Z-ffmpeg8.windows.zip` has ffmpeg 8 and can also stream with WHIP.
- "Detach preview" and the small arrow beside it are one button now: a click detaches the preview, its arrow (or Alt+Down) lists each camera when
  there are several. With one camera the arrow is gray and opens nothing.
- All groups of all tabs look the same: the title is inside the frame, and a click on it closes or opens the group. Every preset remembers which ones are closed.
  In a new preset these are closed until you open them: Camera 2 to 4, Microphone 2 to 4, the background audio, "Focus" and "Zoom and pan"; in an older preset only those that are not in use. "Pictures" (Video tab, Appearance)
  and "When to encode" (Video tab, Encoding) always stay open: their arrows are gray. "Settings of the selected effect", when closed, says which effect is selected.
- Effects tab: the picture effects are arranged like the sound effects, with the settings in a panel of their own over the whole width. The list of effects keeps its size
  and place when another effect is selected. The text "Start the preview to see the effects here" is gone; the preview was never shown there.
- Effects tab, Picture: "Show detached preview" opens the preview window of the camera chosen in "Apply to", or brings it to the front. For the whole video, and with only one
  camera, that is the detached preview.
- Effects tab, Sound: "Test the sound" records the microphone chosen in "Apply to"; the list "Sound to test" is gone. For the final mix and the background audio the group is not shown.
  A recording stays with its microphone. "Learn the noise" also records only that microphone. For the final mix and the background audio its button is off, and
  ffrec says why.
- The camera controls in the Preview tab are in three groups, "Flip", "Focus" and "Zoom and pan". A click on the title closes or opens a group, and the preset remembers it. The frame "Camera controls" around them is gone.
- Buttons have no blue frame any more. One that is reached with the keyboard has a darker background.
- "Show camera controls": the right side of the controls was cut off until the window was resized. The window always has room for them now, also while they are hidden.
- A new preset joins several cameras as "Picture-in-picture" (it was "Side by side"). Presets keep their layout.
- "Preview FPS" is gone: the preview always has the FPS selected for the main camera, as it already had during a recording. Before, it had 10 unless another rate was chosen.
  This is smoother and uses more of the processor.
- "Live preview" is called "Start preview". It is above the picture now; "Detach preview" is there too, right of it.
- "Start recording" and "Stop" are one button: it turns red and is called "Stop recording" while a recording runs. A double-click does not stop what it started.
  After a click on Start it cannot be used until every camera and microphone has started and the recording has really begun (the status line says "Starting…"), or for 10 seconds at most.
- "Extra recording after Stop (s)" is called "Extra time after Stop (s)".
- "Open folder" is in the menu of "Open video" (its arrow).
- New at the bottom: "Stop after" stops a recording by itself after a time in hours, minutes and seconds (up to 23:59:59); the arrow beside it has ready times. The time counts from the
  moment every camera and microphone has started, and the "Extra time after Stop" is added: one minute with 5 extra seconds is a video of at least 1:05. Off by default, saved in the preset.
  - "Stop recording" fills up while the time passes, and flashes in orange in the last minute (in the last 10 seconds when the time is one minute or less). The status line says when it stops.
    While ffrec is hidden, its icon in the system tray flashes in orange too.
  - During the recording the time can only be switched off; then the recording goes on until you stop it.
- "Start recording" has an arrow with a menu: "Automatically hide all windows before recording starts" is there now, and "Play a sound before the end and when the recording has
  ended" is new: with "Stop after", a little beep when the button starts to flash, and two notes after the recording. The beep is left out when the recording has the system sound, which would record it.
- Presets tab: the list is a table now. For each preset it shows the layout, the resolution (of its first camera or screen, or of the "Background image" layout), how many cameras and microphones it uses,
  and whether it has a screen, a network camera or video file ("Remote"), background audio and the system sound. The columns can be made wider and narrower with the mouse, and ffrec remembers their widths.
- Preview tab: what was below the picture takes less room, so the picture can be larger.
  - The button "Preview options", right of "Detach preview", has a menu with "Show preview while recording", "Allow audio preview" (it was "Listen to the sound"), "Also preview audio while recording" and
    "Play audio preview on". The menu stays open while you tick several of them.
  - A speaker beside it shows the volume of the audio preview with one to three waves. It is crossed at volume 0, and gray when the audio preview is off. A click mutes it or brings
    the sound back; when it is gray, a click turns the audio preview on. The volume slider is shown while the mouse is over it. The mouse wheel and the arrow keys work too.
  - Network cameras and video files have a line each in the group "Remote cameras and local videos playback control", which says their name and whether they play or are paused (then the line is yellow), with the button "Pause" or "Resume".
    This group is always shown whole: the picture above it gets smaller when the window is low.
- The groups do not jump for a moment any more when a setting is changed that has nothing to do with them.
- New: a real pause for network cameras. The arrow of "Pause" has the choice "After a pause, continue from where it stopped", for each camera. What the camera sends during the pause is kept on the disk, so that nothing is
  missed: after "Resume" the camera is behind live, in the preview and in the recording. The line of the camera says how far ("Playing: garden (2:00 behind)"), and "Back to live" leaves out the rest.
  - Without the choice (the default) the camera is live again after a pause, as before. Video files always go on from where they stopped.
  - It cannot be changed during a recording. In the preview the camera is opened again when it is changed, which takes some seconds.
  - What is not shown yet when the recording stops is not in the video; the log says how much that is.
  - Up to 4 GB are kept for each camera, and 1 GB always stays free on the disk. If that is not enough, or the camera stops answering, what is there is shown, and then the camera is live again.
- New on the Preview tab: the arrow of "Start preview" chooses what the tab shows: the whole video, one camera alone, or the background of the "Background image" layout alone. What is shown is written beside it, also during a camera test.
  It works together with the detached windows: the whole video can be in its own window while the tab shows one camera. Every preset remembers its choice, and the recording
  does not change. During a recording, only the whole video and the pictures that are already being made can be chosen.
- "Detach preview": its arrow can also open a window for every camera at once ("Detach all cameras"), close them all ("Attach all cameras"), and open one for the background.
- "Add" and "Presets" in the Effects tab are buttons with a menu, with the same arrow as the lists.
- "Other Sources" is a tab of its own, below Audio (it was a page of the Video tab). Every other row of its list has another color, and the columns can
  be made wider and narrower with the mouse. ffrec remembers their widths.
- New in "Other Sources": audio files (mp3, flac, ogg...), with the button "Add audio file". They are not cameras; they are for the background audio.
- Background audio is like one more microphone now: a group on the Audio tab, after Microphone 4, with "Use", "Allow preview", Volume and Delay, and with sound
  effects of its own (Effects tab, "Apply to"). Its source is an audio file or a video file from "Other Sources". It works with every layout and in recordings
  of only sound; before, only with the "Background image" layout. The fields for it on the Layout page are gone. With a background
  video, "Sound of the background video" is one of the choices on the Audio tab. Presets keep their background audio, and its file is added to "Other Sources".
- Background audio can play a part of its file: "Start at", and "End earlier by" for how long before its end it stops, in seconds with milliseconds. "Find and skip any silence" looks for silence at the
  beginning and at the end of the file and fills in both; silence in the middle stays. Use it when there is a short gap each time the sound starts again. "Blend the
  end into the start" (off at first) mixes the last 10 milliseconds into the first ones, at a point where their waves fit, against a click or a bump there. Your file is not changed.
- "Background image" layout: the picture or video behind the cameras is chosen in a list now, with the video files of "Other Sources". "Browse…" still takes any picture
  or video of the computer. When the path of a file is changed in "Other Sources", the background follows.
- The real cameras have "Camera: " in front of their name in the lists of Video > Sources, so they are together, like the files, network cameras and screens. Presets keep their cameras.
- Linux: no microphone or speaker is called "-" or "null" any more. The "Loopback" card of ALSA (snd-aloop) says that it is one, and another device without a name shows its
  internal name. "Dummy Output", which Linux makes up when there is no output, is not in the list.
- "Default microphone" is called "System default microphone". Presets that use it keep it.
- Audio tab: the title of the group "System sound" says "not used" when nothing uses it, also while the group is open. The box "Record the system sound (when no camera or screen
  is in use)" is in that group now. "Overall audio delay" is called "Mixed audio delay", in a row of its own with a note that says what it does.
- Audio tab: the microphones come first, then the background audio, the system sound, and the codec, delay and sync settings in the group "Other configurations" (it was "Audio").
  The last two are closed in a new preset.
- Output tab: "Live streaming" and "More outputs" are closed in a new preset, except when something in them is on.
- Audio tab: the title of a microphone that is in use names the cameras that use it, such as "Microphone 1: used by Camera 1 – Desk cam". Closed, it has the name of the microphone too.
- Box of a camera: "Transparent 90%" and "Transparent 10%" are new, and the list goes from "None" over 90% to 10% and "Solid". The number is the transparency now; before, it was the
  opacity. Presets are converted and look as before: what was "Transparent 20%" is "Transparent 80%". The default is "Transparent 60%", the same box as before.
- "Background image" and "Picture-in-picture" layouts: "Move the cameras anywhere in the video, also outside their places" lets the sliders move a camera up to the edges of the
  video. Without it, as before, a camera moves inside its place, and one that fills the width of its place cannot move to the sides.
- "Background image" layout: "Camera 1" to "Camera 4" are written above the sliders that move them, as with "Picture-in-picture".
- "Background image" layout: a new table, "All cameras in the same size (2x2)", without a big camera. Camera 1 is top left, 2 top right, 3 bottom left and 4 bottom right.
- "Background image" layout: every camera keeps its cell in the table. When another camera is not in use, its cell shows the background; before, the next camera moved into it.
  Only in "Camera 1 in the center (1x1)", with its one cell, the first camera in use is shown.
- A closed camera or microphone says what it holds in its title, such as "Microphone 2: not used".
- ffrec speaks Brazilian Portuguese or European Portuguese when that is the language of the system. With any other language it is in US English, as before.
  `--lang pt_BR`, `--lang pt_PT` or `--lang en_US` chooses by hand. The log and the settings in the presets file stay in English.
- A new language is one text file in the folder `languages`; its `README.md` says how to make it.
- US spelling everywhere: "center", "color", "stabilize". Settings saved with the old spelling are read as before.
- GNOME before 50.5 on Wayland: ffrec warns that a video in full screen will be a still picture in the recording, on the Preview tab, in the log and once before the first
  recording. The warning goes away with the extension "Disable unredirect fullscreen windows". `README.md` has a section about it.
- `README.md` is new: what ffrec does, all its features, how to install and use it on Linux and Windows, and the command line options.

## v1.66.0
- ffrec is for Linux and for Windows from now on, with the same version for both.
- First version for Windows 10 and 11 (`systems/windows.py`): cameras and microphones, the screen or a part of it, preview,
  effects, layouts, presets, network cameras and video files. Not there yet: a single window as the picture, AV1 on the
  graphics card and the virtual webcam; its fields are not shown, and a preset from Linux that uses it records without it.
- Hardware encoding on Windows, H.264 and H.265: AMD, Intel, NVIDIA and Media Foundation. Each one is tried when ffrec starts, and only those that
  work are offered. "Automatic" takes the first of them, or the processor when there is none.
- GitHub makes `ffrec.vX.Y.Z.windows.zip`, with its own Python, Qt and ffmpeg.
- For this, how ffrec is connected with the programs it starts, how their text is read, the list of
  hardware encoders, and the names and folders of the system are in `systems/` now. The ffmpeg commands are the same.
- A text with a `%` or a `\` is drawn. Before, the whole text was missing with a `%`, also on Linux.
- A screen recorded in a smaller size, or a picture with digital zoom, needs much less of the processor in a layout with several pictures: it was
  scaled twice. About 40% less in a recording of a 1080p screen in 720p with a small camera and a text, also on Linux.
- Windows: a screen recorded together with a camera or microphones keeps its FPS. It had 3 to 10 pictures per second, because newer versions of ffmpeg stop the
  screen while it waits for a source that is late. The screen has an ffmpeg of its own now; the log shows both commands.
- Windows: a camera is in sync with the sound, also one that reports wrong times: the time at which its pictures arrive is used. (The picture of a
  real webcam was half a second early.) A Delay that was set by hand for that has to go back to 0.
- "Noise reduction (FFT)" can learn the noise of the room, also on Linux: "Learn the noise" records 3 seconds of silence from the microphone that the effects
  are for, and sets the noise floor and the kind of noise from it. They stay in the preset, so no recording has to begin with a silence. With its usual
  settings this effect does almost nothing when the noise is louder than -50 dB.
- "Noise reduction (FFT)" has all the settings of ffmpeg now, each with an explanation under the mouse pointer. A reduction of 0 dB no longer makes the recording fail.
- "Noise reduction (RNN)" works at once: two models for voices, "bd" and "lq", are part of ffrec, and another file can still be chosen. Its Mix goes down to -1.
  A link under its settings shows where more models are.
- Windows: the taskbar of Windows 11 shows the icon of ffrec from the start. It showed the one of an unknown program until the window had been hidden once.
- A maximized window that was hidden during a recording comes back with its contents in the right size.
- Windows: a camera recorded beside another picture keeps more of its pictures: their times are made even, and hardly any is left out. Of 30 per second there could be only 23.
- An additional camera with the resolution "Auto" no longer gets a size in which it is slow (many cameras have only 5 or 10 fps in some sizes) when another one is quick
  enough, and its FPS list shows every rate that the camera has. It had only "Auto" until a resolution was chosen. Also on Linux.
- Windows: the system sound is recorded as on Linux, without "Stereo Mix": ffrec asks Windows for what the default speakers or headphones play. It goes on when
  another device is chosen during the recording. A program that uses the sound device for itself alone cannot be heard in it.
- "Raw to disk" also works for an X11 screen or a screen of Windows in its full size, without another picture beside it. It failed.
- An X11 screen recorded together with a camera or microphone keeps its FPS with ffmpeg 8 too. It could lose most of its pictures when the camera was a little late.
- Windows: "Automatically hide all windows before recording starts" works, with an icon near the clock that shows them again and stops the recording.
  Windows 11 can keep that icon behind the arrow "^".
- Windows: the camera's own zoom, pan, tilt, focus and picture settings (brightness, white balance...) can be used, when the camera has them.
- ffrec has a license now: MIT.
- `packaging/windows/check_pc.cmd` tells what ffrec can use on a Windows PC: cameras, microphones, screens, graphics cards and encoders.

## v1.65.14
- Effects tab, Sound: "Apply to" chooses what the effects are for, like on the Picture tab: "Everything recorded (final mix)" or one of the
  microphones in use. Each microphone has its own effects now; before, one list was for all of them. Presets keep their sound: each
  microphone starts with that list.
- The sound test uses the effects of the microphone that was recorded, and those of the final mix. The system sound no longer gets the
  effects of the microphones in the test (it never did in a recording).
- The effects "Text" and "Clock / date" have three new settings: "Font", with all the installed fonts, "Border around the text" and "Box opacity".
  ffrec uses the bold version of a font when it has one.
- The box behind a text ended right at the letters: the small border that ffrec asked for was ignored by ffmpeg. Texts in presets now have it
  (1.2% of the height of the picture). A box at an edge of the picture keeps its distance from it, so its text moves by the size of the border.
- "Clock / date" has a "Box colour" too. It was always black.
- "Logo / watermark" also takes animations: GIF, animated PNG, MOV (ProRes 4444, QuickTime Animation) and WebM (VP8, VP9), with their transparency.
  "Repeat the animation" is on by default; without it, the animation stays on its last picture. Also in presets that have an animated logo: it was played once.
  A WebM with transparency is first converted to a temporary copy, at most 1920 pixels wide.
- A logo keeps its proportions, and its width is really a part of the width of the picture. Before, it was squeezed into the proportions of the video, and
  its width was a part of its own width: a logo in a preset can have another size now, so check it once.
- "Text", "Clock / date" and "Logo / watermark" can be moved from their place in steps of 0.1% of the picture, also partly out of it: "Move left / right" and
  "Move up / down". Their distance from the edge of the picture is now also right in a preview that uses a smaller picture (it was too large there).
- An animated WebP, which ffmpeg cannot read, is left out as a logo or green screen background, and the Effects tab and the log say so. The recording failed before.
- A new shape for the cameras, "Picture frame": a picture, such as a PNG, with a transparent opening. The camera fills the opening, and its edges are cut when the
  proportions differ; what is transparent outside the frame shows the background or the other camera. The files are chosen on the Video tab, under Appearance.
- "Logo / watermark" can be as wide as the whole picture (it was 60%), so it can also be a frame around the whole video.

## v1.65.13
- There are two AppImages now. `ffrec.vX.Y.Z.appimage` has ffmpeg 6.1, as before, and is the one to take when in doubt.
  `ffrec.vX.Y.Z-ffmpeg8.appimage` is the same ffrec with ffmpeg 8, and is new: it can also stream with WHIP.
- "Listen" also plays microphones and capture cards. Each microphone on the Audio tab has a new checkbox "Allow preview", not ticked by default;
  "Listen to the sound" on the Preview tab then plays it, with its Volume and Delay but without effects. Both checkboxes work at once, also during a
  recording. Use headphones: near speakers a microphone hears itself, and it echoes or howls. The Preview tab warns of it, and also says why
  there is nothing to hear. The system sound is never played.
- "Automatically hide all windows before recording starts" is now on the Preview tab, and works for every recording, not only of the desktop. It was
  "When recording the desktop, hide this window to the system tray" on the Output tab. It is off in new presets; the presets that exist keep their choice.
  - All windows are hidden, also the detached previews, the camera windows and the dialogs, and all come back at the end.
  - They are hidden before the recording starts, so ffrec is no longer in the first pictures of the desktop.
  - A hidden ffrec makes no preview, so "Show preview while recording" cannot be chosen with it.
  - Without a system tray all windows are minimized. (They stayed open before.)
- "Listen" on the Preview tab: the background audio no longer skips or crackles. Another audio file is now played by itself, so it goes on evenly
  when the computer is busy and the pictures are late. The sound of the background video no longer loses short pieces.
- Audio tab: each microphone has its own group, like the cameras, and so has the system sound, above them. "Audio delay (ms)" is now
  "Overall audio delay (ms)".
- "Extra recording after Stop (s)" moved from the Output tab to the bar with "Start recording" and "Stop", at its right end. "Open folder" has an icon.
- `FFREC_USE_SYSTEM_TOOLS=1` before the name of the AppImage: ffrec uses the ffmpeg and ffprobe of your computer, when it has both. It was there before,
  but not described, and replaced all the other tools too.
- The log has colors: errors in red, warnings in orange, the ffmpeg command in green, what ffmpeg says in blue. Errors and warnings are what ffmpeg
  itself calls so.
- The log says which ffmpeg is used, at the start of ffrec and of each recording.
- WHIP needs ffmpeg 8.0 or newer. ffrec and `README.md` said 7.1.

## v1.65.12
- New on the Video tab, Layout: "Also save each source". Besides the joined video, which stays as it was, every camera is saved by itself: its
  whole picture with its zoom, flip and effects, without shape, box and position, and with the sound chosen in its Sound box. With the
  "Background image" layout, "The background too" adds the background picture or video, with the background audio.
  - "In separate files": the recording gets a folder with its name, and in it are the joined video and a file for each source (`_cam1`,
    `_cam2`, `_background`). All files start at the same moment.
  - "In separate tracks (mkv)": everything in one mkv file, the joined video and its sound first.
  - Every source is one more video to encode at the same time. A camera on Auto is then at least 1280 pixels wide. Live streams only get
    the joined video.
- The layouts "Separate files" and "Separate video tracks (mkv)" are gone: a preset with one of them now has the layout "Side by side" and
  the matching choice of the new setting, so it also records a joined video. "Show all cameras" on the Preview tab is gone with them: the
  preview always shows them all.
- Two-pass encoding and "Record raw, encode afterwards" work on every file and track of a recording. "Open folder" also works after a raw
  recording was encoded.
- With ffmpeg 8 (not the one in the AppImage), a recording with a background picture did not end at Stop, and its file was lost.

## v1.65.11
- Shape and box (Video tab, Appearance): a camera has the shape "None" by default, the whole picture without a box. Every other shape has its box
  at once, also around a camera that is alone in the picture. The box is "None" (only the shape is cut out), "Transparent 20%" to
  "Transparent 80%" (its opacity) or "Solid". The default is "Transparent 40%", the "Transparent" of before. Presets look as before.
- Background image layout: background audio. "No background audio" (as before), the sound of the background video, or another audio file, with a
  volume. It starts again at its end, and is mixed with the other sounds. "Listen" on the Preview tab plays it too.
- The first time that ffrec starts, "Other Sources" has five public network cameras and test videos. A deleted one does not come back.
- Without any camera, ffrec no longer opens a network camera that nobody chose.

## v1.65.10
- Folder names with `'` and other special characters work in the text and picture effects, and when one encode feeds the file and the live
  outputs. Before, ffmpeg stopped with an error.

## v1.65.9
- New on the Preview tab: a button "Pause Camera N" for each network camera and video file that is used as a camera. It works during the preview
  and during a recording. The picture stands still, without sound, and everything else goes on. A video file then goes on from the same
  point; a network camera is live again. The log says when a camera was paused in a recording.
- A network camera that stops answering no longer disturbs the recording or the preview: its last picture stays, without sound, and it comes
  back by itself. One that does not answer at the start is black until it does. The log says it.
- Several network cameras are opened at the same time, not one after the other.

## v1.65.8
- The background of the "Background image" layout can also be a video. It starts again at its end, is cut at the edges when its shape is
  different, like a picture, and is not heard.
- "Audio delay (ms)" on the Audio tab now also moves the own sound of network cameras and video files, like every other sound. It is added to
  their "Sound delay (ms)". A preset that has both now has that sound later (or earlier) than before.

## v1.65.7
- New on the Preview tab: "Preview FPS". Auto is 10 pictures per second, as before; the others are the rates of the main camera at the
  shape of its resolution (or 5 to 60 for a screen). The preview then opens a camera mode that is fast enough. It is saved in the preset.
  During a recording the preview has the FPS of the recording, whatever is chosen, and the list shows it.
- New on the Video tab: "Other Sources", a list of the network cameras and video files. "Manage extra sources…" on the Sources tab opens it.
  - "Add network camera" asks for the address; "Add local file" opens a window to choose the file.
  - "Edit" (or a double-click, or F2) changes an address in the list itself, and opens the file window for a video file. Every
    preset that uses the source follows.
  - Every source has a name, which is the one in the camera lists. "Rename", a double-click or F2 on the name changes it in the list, and
    every preset follows. An empty name brings the automatic one back. A name that was typed stays when the address changes.
  - "Status" says "OK", or what is wrong: the number of the answer ("404 error") or the reason ("Connection refused error", "File not
    found error"). Files are checked when the list is shown. A network camera is tested when it is added, changed or used as a
    camera, and with "Test connection" (or a double-click on its status); until then it is "Not tested".
  - Delete asks first and names the presets that use the source. In these, cameras 2 to 4 that used it are switched off, and Camera 1
    changes to the first camera of the list. A file is only taken off the list, not deleted from the disk.
  - Passwords are hidden in the list. New video files are named "File: …" in the camera lists (they were "Network: …").
- "Show all cameras" says that it is for recordings in separate files or tracks, and is only available with these two layouts.
- "Show all cameras" is now above "Show preview while recording".
- With no camera or screen in use, all the camera controls of the Preview tab are off.
- Fixed: the preview stopped when a video file that is used as a camera reached its end. The file starts again at once, also in
  recordings with several sources.
- The Sound list of a camera that is a video file or a network camera also has the sound of the file or camera itself. It is chosen
  when such a source is selected or switched on, if it has sound. Its own sound stays with its picture each time the file repeats.
- "Sound delay (ms)" for each camera on the Sources tab: the sound of a video file or network camera itself is moved later than its picture, or
  earlier with a number below 0. ("Delay" still holds back its picture and sound together.)
- "Listen to network cameras and video files" on the Preview tab plays their own sound with the preview, on the device chosen in "Play on", with its
  own volume. "Also while recording" does it during a recording. Both are off by default. The recording does not change, whatever the volume is
  or happens to the device. Microphones are not played. When the system sound is recorded as well, ffrec warns that the sound will be in it twice.
- Fixed: a video file used alone in the preview had no picture during its first seconds.
- Fixed: a recording with a network camera (HLS, DASH) or video file beside another source was behind for its whole length, by the time that
  opening all the sources took, and Stop added seconds for it. Their first seconds are now read at once (with ffmpeg 6.1 or newer).
- Fixed: seconds were added at Stop because the pace was a little uneven, although the encoder was not behind.
- Fixed: a recording that was stopped in its first two seconds could go on for 2 s more, because its start was taken for a slow encoder.
- Fixed: network cameras that send several seconds of video at once (HLS, addresses with .m3u8, and DASH) were shown in bursts, with the
  picture standing still in between, and were recorded like that beside another camera. They are now played at their own pace.
- The Resolution and FPS lists of a video file or network camera start with its real values, marked "(original)", which are chosen when
  the source is selected. With another choice, the picture is scaled to fit (black at the sides when the shape is different).
  - A preset that was saved with a video file or network camera as Camera 1 keeps its saved resolution and FPS.
  - A network camera is asked for its values when it is used. Until it answers, the lists say "Original".
- Fixed: the Preview tab did not open when the preset that was loaded first has Camera 1 switched off.
- Fixed: when a camera was already in use as another one and the program took a free one, its lists still showed the old resolutions.

## v1.65.6
- Sound test on the Effects tab: the Stop button is gone. The button that plays becomes "■ Stop" while the sound plays, and gets its
  name back when the sound ends.
- Removed: "Compare: without effects" of the sound effects. "Original" and "With effects" of the sound test do that. The box also
  switched the effects off in recordings. **If it was ticked in a preset, its sound effects are used again.** To leave an effect
  out, switch it off in the list. The Compare box of the picture effects stays.

## v1.65.5
- New: "Select area…" (Preview tab, beside "Choose what to share…") records only a rectangle of the screen or of the shared window.
  - The rectangle is drawn on a still picture of the screen, or typed (X, Y, Width, Height), with a free or a fixed shape (16:9,
    9:16, 4:3, 1:1). "New picture in 3 s" gives time to bring another window to the front. "Whole screen" turns the area off.
  - It works on X11 and Wayland, for a screen used as Camera 1, in the preview, the recording and the live outputs, with every layout.
  - Selecting an area sets the Resolution to Auto, which is the size of the area. The area is saved in the preset.
  - It cannot be changed during a recording. An area that no longer fits the screen is moved or made smaller, and the log says so.
    "Choose what to share…" turns it off.
- The sync switch on the Audio tab is now called "Keep video and audio sources in sync automatically", and it is on by default.
  A preset that was saved with it off keeps it off. With several cameras it can also be set when no sound is recorded.
- The Sound of Camera 1 is "Mix of selected microphones" by default (it was "Mix of all sources"). Saved presets keep their choice.
- Fixed, only in the AppImage: a part of GStreamer was missing that cuts a shared window, and now also a selected area, out of the
  screen on Wayland.
- A Wayland window or area is cut out before its colors are converted, which takes less processor time.

## v1.65.4
- Fixed: in the live preview the screen and the cameras were out of sync, by the time each camera took to open. They are now on one
  clock, as in a recording, in the joined picture and in the detached windows. The switch is the same ("Keep all pictures and
  sounds in sync automatically", Audio tab). The Delay of each camera now also counts in the preview.
- The picture on the Preview tab is at the top left, as wide as the panel and as high as its proportions need. There is no black
  area around it any more, and the buttons are right below it.
- New: a bar between the picture and the camera controls, to drag, and the button "Hide camera controls" at the top, which gives the
  picture the whole width. Both are remembered, the same for every preset. A wider window
  now makes the picture wider, not the controls.
- Fixed: some settings were never saved in the preset. They were lost when ffrec was closed or another preset was loaded:
  - the place of each camera in the picture-in-picture grid (when the old place was also that of another camera, the camera went to
    a free corner at every start);
  - the image adjustments (brightness, contrast…) of Camera 1;
  - the permission to share the screen on Wayland, so that the desktop asked again.
- Tests: `t_qt_previewsync.py` measures the sync of the preview with simulated devices.

## v1.65.3
- New: "Also record each sound in its own track" (Audio tab), for editing. The first track of the file is the mix, as before, and
  after it comes a named track for each recorded sound: every microphone and the system sound.
  - These tracks have the volume and the microphone effects, but no ducking and no master effects.
  - With one sound there is only one track. Live outputs carry only the mix.
  - It works with every layout, with mp4, mkv and webm, and with recordings of only sound in AAC. For only sound in Opus, FLAC or
    MP3 there is a file for each sound: `_mic1`, `_mic2`…, `_system`.

## v1.65.2
- New: with a screen or several cameras, every picture and sound is put on one clock while it is recorded, so each of them is in
  sync, however long a device takes to open. Before, one correction was made for the whole file after the recording, which could not
  fit every source. It works for the live outputs too. The switch is the same (Audio tab, "Keep all pictures and sounds in sync
  automatically"). One camera with its sound is still corrected after the recording.
- **Set the delays to 0 that you had set by hand to line up a camera or a microphone.** They are still added. The log lists them,
  and the time after which each source started.
- New: a Delay for the system sound.
- Fixed: a joined picture (or one camera) recorded every microphone ticked on the Audio tab, whatever the Sound boxes of the
  cameras said. Now only the sounds chosen for the cameras in use are recorded, in the live outputs too. The other microphones are
  not opened, and the log names them. If no camera has a sound chosen, the recording has no sound, and the log says so. "Mix of
  all sources", the choice of Camera 1 in new presets, records every ticked microphone as before.
- Tests: `t_qt_sync.py` measures the sync in real recordings with simulated devices.

## v1.65.1
- Fixed: recordings of a shared Wayland screen were choppy on a big screen. All the frames of the screen were converted on one
  processor core, which cannot keep up with a 4K screen at 60 Hz. Now the frames that are not needed are left out first, and the
  conversion uses up to 4 cores.
- Fixed: with the layout "Background image" and a picture, every video had 25 fps, whatever the FPS setting was, and ffmpeg dropped
  the other frames.
- Fixed: the sound was early in recordings of a shared Wayland screen, by the time the cameras and microphones took to open. The
  automatic sync correction (Audio tab) now works with these screens too. When the sound of the screen is recorded, that is the
  one that is lined up. The log also gives the Delay for each camera inside a joined picture. If you had set a Delay for a
  microphone by hand to correct this, set it again.
- Known problem of GNOME before 50.5: a video in full screen is a still picture in the recording. `README.md` tells how to avoid it.

## v1.65.0
- Nothing changes in what ffrec does on Linux: this version prepares the ports to Windows and macOS (`PORTING.md`).
- What belongs to the operating system (finding cameras, microphones and screens, camera controls, the Wayland share, the
  tray icon, opening files, messages, stopping ffmpeg) is now in `systems/linux.py`. The ffmpeg commands are the same.
- The single-file program `ffrec.vX.Y.Z.py` is no longer made. Run `ffrec.py` from the source, or use the AppImage.
- The settings files are always read and written as UTF-8.
- Tests: `t_qt_systems.py`; `t_qt_bundle.py` is gone with the single file.

## v1.64.1
- Fixed: AV1 with VBR or CBR did not start with a new ffmpeg (seen with ffmpeg 8.1 and SVT-AV1 4.2). VBR no longer gives a highest
  bitrate, which SVT-AV1 takes only with constant quality; CBR asks for the low delay mode that it needs. The ffmpeg of the
  AppImage and of Ubuntu 24.04 gives the same bitrates as before.

## v1.64.0
- New: recordings of only sound. Camera 1 can be switched off (Use, on the Video tab). With no camera or screen in use, the
  microphones are recorded in a sound file whose type follows the sound codec: AAC `.m4a`, Opus `.opus`, FLAC `.flac`,
  MP3 `.mp3`. The live outputs need a picture and are not used then.
  - The system sound is chosen per camera; without a camera there is a box for it on the Audio tab.
  - The name of the file has no resolution and frame rate: `rec_{res}_{fps}fps_{timestamp}` becomes `rec_audio_{timestamp}`.
- Camera 1 can also be off while other cameras are in use: the first one of them gives the main picture. If none of them
  has a sound chosen, that one takes over the Sound choice of Camera 1.
- New in the Sound list of each camera: **Mix of selected microphones** and **Mix of selected microphones + system sounds**.
  They follow the microphones ticked on the Audio tab, so another microphone there needs no change on the Video tab.
  The Sound list is now next to the name of the camera, where these names can be read in full.
- "Extra recording after Stop (s)" is as wide as "Segment length (s)".
- With no picture and no sound selected, Start shows a message that says what is needed.
- Fixed: the volume of microphones 2, 3 and 4.
  - Test camera listened only to microphone 1. It uses every microphone, with its volume, as a recording does.
  - The sound test on the Effects tab ignored the volumes of the Audio tab.
- Fixed: the automatic sync, the audio delay and the bitrate could only be set with microphone 1 or the system sound. Any
  microphone is enough now.
- Fixed: the automatic sync with several cameras.
  - It compared two cameras with each other instead of a camera with the sound.
  - With separate video tracks, the corrected file had lost every track but the first.
  - With separate files, only the first file was corrected.
- Fixed: closing a detached preview while a screen was recorded ended ffrec and left ffmpeg running. Detached previews and
  camera windows stay open until the recording ends, and only closing the main window ends the program.
- Tests: `t_qt_sound.py`.

## v1.63.2
- The Tk window is gone: ffrec is the Qt window now. `python3 ffrec.py` opens it. `ffrec.py` has only the recording code
  (class `Recorder`); it is about 3,100 lines shorter. The AppImage has no Tk any more. Presets stay as they are.
- Things that only the Tk window did, now also in the Qt window:
  - the border chosen by hand around a camera that is alone in the picture (it was ignored),
  - no border around a shared screen unless one is chosen,
  - a new background picture sets the size of the video,
  - the window of a camera closes when that camera is switched off,
  - the zoom and focus are read again when another device is chosen for the camera on screen,
  - unexpected errors are written in the log.
- Fixed in the Qt window:
  - Corner (%) of a rounded rectangle stayed at 0. It takes 0.01 to 50 again. A 0 that was saved in a preset because of
    this becomes 18, the normal value.
  - The field to rename a preset was lower than its text. It fills the row now, and the rows are as tall as a field.
  - The colour code on a yellow or light green button was white and hard to read. It is black now.
- Decimal numbers follow the regional settings of the system everywhere in the window: the zoom, the pan and the effects
  show 1,5 where the number fields do.
- ffrec has its icon in the window, the dock and the task switcher, also when it is started as a Python file. Wayland
  desktops take it from the applications menu, so ffrec adds itself there when it starts (`~/.local/share/applications/ffrec.desktop`,
  which starts the copy that was used last). An entry with that name made by somebody else is left alone.
- The single-file program is called `ffrec.v1.63.2.py` (without `.qt`).
- Tests: one suite, `tests/run_qt.sh`, which runs several tests at the same time. The checks of the recording code from
  the Tk suite are kept in `tests/engine`, and `t_qt_commands.py` compares 288 ffmpeg commands with the last Tk version.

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
