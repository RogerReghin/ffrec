# Where things stand

Last updated 2027-01-02. Update this file when something here changes.

## Versions

- **v1.67.0**, begun on 2026-12-31 on the branch `v1.67.0`, so that `main` stays what v1.66.0 was made from. Buttons with a menu: `btn_detach` is a
  `QToolButton` with `MenuButtonPopup` (`btn_detach_more` is gone; its menu has only the cameras, and is taken away when there is one: `refresh` in `qt/pages_video.py`), "Add" and "Presets" of the effects are `QPushButton`s with `setMenu`. Groups: `dress_group` in
  `qt/qtbase.py` gives every `QGroupBox` the same title inside the frame. It can be closed, unless its property `collapsible` in the `.ui` file is false: then its arrow is gray (the default is true, chosen by the
  user; it opens and closes without an animation). The closed ones are the setting `folded` of each preset (the user, 2027-01-01); None: those with the property `collapsed` in
  the `.ui` file are closed, when they are not in use (`remember_folds`). Named by the user so far: `grp_focus`, `grp_zoom`, `grp_audio`, `grp_sys`, `grp_stream` and `grp_more` start closed, `grp_when` cannot be closed (2027-01-01). `panel_left` in `preview_tab.ui` has a smallest height of its own, because the open controls gave the picture its room before. `heads` of a page has all titles, `folds` those that can be closed. Change a title with `heads[name].rename()`, not `setTitle`. `keep_room` in `qt/pages_video.py` keeps the window wide enough for the camera
  controls while they are hidden or closed (chosen by the user: showing them must not change the width of the window).
- **v1.67.0, the real pause of a network camera** (asked for by the user, 2027-01-01): `keep1` to `keep4`, off by default. With it a `SourceFeed` has two programs: one gets the stream and copies it (`-c copy -f nut`), the
  other decodes it, and a `Tape` is between them: a queue of bytes, in the memory up to 4 MB, then in files without a name (`big_temp_dir`: `/var/tmp` on Linux, because `/tmp` is often in the memory). While the camera is paused
  nobody takes the decoded pictures, so the second program waits by itself, and goes on from the exact picture and sound. `behind` counts the pictures that were repeated; while it is not 0, no picture is left out to get back to live.
  "Back to live" opens the camera again, because that is faster than decoding what is stored. When the camera goes away during the pause, it is only opened again after all that is stored was shown, so what it sends in between is missed.
  The setting is not in the command of ffmpeg (`_keeps` reads it), so the preview does not restart. Tests: `t_qt_files.py keep`, with a made-up camera (mpegts over HTTP). To check: a real RTSP camera, with sound in another format; on Windows.
- **v1.67.0, the group of the remote cameras and videos** (the user, 2027-01-02): `grp_playback` cannot be closed and is always shown whole, with 1 to 4 lines. Each line has the name from Other Sources (without "Network: " or "File: "; `show_feed` cuts it when there is no room) and is yellow while it is paused (`box_feed1` to `box_feed4`, property `paused`). "Camera 1" to "Camera 4" have a darker gray background (the user). `room_above_playback` limits the height of the picture, and keeps the window
  high enough for both. Nothing may be shown and hidden again while a tab is refreshed: it makes the groups jump (give `say` an empty text instead). `t_qt_options.py` 3k to 3o watch both.
- **v1.67.0, the tray icon** flashes together with the Stop button (the user, 2027-01-02): `show_time` calls `tray_flash`, which tells the tray program `flash 1` or `flash 0`. The real icon has not been seen flashing yet, on Linux or Windows.
- **v1.67.0, the recording time** (designed with the user, 2027-01-02): `rec_limit_on`, `rec_limit` (seconds), `rec_sound`. It counts from `rec_begun`, when every source has started (`_watch_begin`), and then
  calls `stop()`, so the extra time and the wait for the encoder are the same as with the button (`_watch_limit`, `time_left`). `ControlsPage.show_time` draws it twice a second: `Fill` lies over the button, the property
  `flash` is the orange (the user: in the last minute; 10 seconds for a time of one minute or less, so that it does not flash from the start). `btn_start` is a `QToolButton` now; its menu shows the boxes of
  `box_start_opt` (`BoxMenu` in `qt/volume.py`). `play_notes` plays the beep before the end (once; not when `records_what_plays`) and the sound after ffmpeg has ended. Tests: section 2e of `t_qt_record.py`. To check on the real machine: the sound, on Linux and Windows.
- **v1.67.0, the table of presets** (asked for by the user, 2027-01-02): `lst_presets` is a `QTreeWidget`. What a row says comes from `preset_facts` in `ffrec.py`, from the saved settings, with old presets
  converted; the preset in use is shown as it is on the tabs. A layout is "–" when there is only one picture. The resolution is `bg_size` with the background layout, and "Remote" is also for a video file as a camera (the user). `Columns` in `qt/qtbase.py` has the widths of the columns, for this table and for Other Sources.
- **v1.67.0, Preview options and the speaker** (designed with the user, 2027-01-02; the user wants them right of "Detach preview"): `qt/volume.py`. The settings of "Preview options" are still widgets in `preview_tab.ui`, in `box_preview_opt`, which is never
  shown: `OptionsMenu` makes a menu of them (`StayMenu` stays open after a tick). `Speaker` is the speaker and its slider `cfg_listen_vol`, which takes the place of `lbl_view` in `box_view` while it is shown, so the window gets no wider. A slider
  with the property `any_wheel` is not held back by `WheelGuard`. `_feeds_seen` in `qt/host.py` also follows whether sound is played, for the gray speaker during a recording.
  Tests: `t_qt_options.py`.
- **v1.67.0, Select preview** (asked for by the user, 2027-01-01; the same day it became the arrow of "Start preview", see `PreviewWrap` and `set_arrow`). The setting `preview_cam` of each preset (0: the whole video, 1 to 4: that camera, 5: the background), `view_cam` in `ffrec.py`. The
  picture of one camera is the same tap as that of a camera window (`_prepare_cam_taps`), of the larger size when both show it; ffmpeg goes on making the whole video, so going back to
  it needs no new start. Another camera needs one, so during a recording only those with a tap can be chosen (`can_view`); a tap for every camera would cost processor time in every recording.
  `panel_cam` is what the tab shows now (a camera test comes first). Tests: `t_qt_view.py`, by the colors of the pictures.
- **v1.67.0, Audio tab** (the user, 2027-01-01): the order is the microphones, the background audio, the system sound, "Other configurations" (`grp_audio`). `head.says` is what the title of a group says while it is open, `head.holds` while it is closed. The titles of the microphones name the cameras that use them (`cameras_of_mic`).
- **v1.67.0, cells of the background layout** (the user, the same day): `bg_cells` gives every camera its own cell, by its number. The other layouts (side by side, grid) still have no empty places.
- **v1.67.0, box transparency** (the user, the same day): the number in `BOX_STYLES` was the opacity and is the transparency now. `look` 3 tells them apart, `new_look` converts.
- **v1.67.0, free movement** (the user, the same day): `free_move`, off by default, changes what `mx` and `my` are a percentage of (`_place`). 0 is the same place in both.
- **v1.67.0, one button for Start and Stop** (the user, the same day): the recording code still has `btn_start` and `btn_stop`. `RecordWrap` in `host.py` shows the one that counts on the one button.
  `_watch_begin` turns it into Stop when ffmpeg has written "Output #" for every file of the recording: it does that after the first picture and sound of every source (an encoder
  can hold back its first picture for seconds, so the progress line is later). A Stop from the tray before that is kept and done then. Tests wait for `rec_begun`.
- **v1.67.0, rate of the preview** (the user, 2027-01-01): `preview_fps` is no setting any more, it is the FPS of the main camera. `pick_preview_mode` opens a small mode that is fast enough.
  To watch: the processor time of the preview on slow computers (it was 10 pictures per second before).
- **v1.67.0, background by itself** (the same day): `parts` lists what can be shown alone, the cameras and `BEHIND` (`preview_cam` 5). A video is a tap of its input, like a camera. A still picture
  is made by an ffmpeg of its own (`_attach_cam_readers`): from the joined command, ffmpeg 6.1 never gave the only picture. `toggle_all_windows` opens or closes the windows of all cameras.
- **v1.67.0, `effect_stack.ui`** (the user, the same day): the list of effects, its buttons and the group for the settings, loaded twice by `EffectStackWidget`. The fields of each effect are
  still made in code, from the catalogs `VFX` and `AFX`. Both groups are `grp_fx_params` in the file, but `grp_fx_video` and `grp_fx_sound` in the setting `folded`.
- **v1.67.0, a part of the background audio** (the user, 2027-01-01: a file with 30 ms of silence made a bump at each repeat). `bg_start`, `bg_early` (seconds before its end: the user wanted it like that, not the time of the end) and
  `bg_blend`. ffmpeg repeats only whole files without a gap, so `sound_part` makes a temporary FLAC file of the part (`_bg_played` gives the file to play; without these settings, and
  for `BG_CLIP`, it is the file itself). Measured with ffmpeg 6.1 and 8.1: that file repeats to the exact sample. A file of one hour took 4 to 13 s, so the recording and the preview wait
  for it without holding up the window (`_bg_wait`). The blend is `acrossfade` of the last 10 ms with the first 10 ms, which are taken away from the start: the part is 10 ms shorter.
  The user's sample (a tone of 440 Hz with 20 ms of near silence at both ends; it is not in the repository, `samples/` is in `.gitignore`) had a bump with every blend: two waves that do not fit are not repaired by mixing them. `best_end`
  moves the end up to 50 ms earlier, to where the 10 ms that are mixed are alike (correlation of 0.7 or more). Music and noise without such a place keep their end. Without the blend the times are used as typed.
  For `bg_early` the samples of the file are counted first, because an mp3 can give a wrong length. `sound_ends` looks for silence below -50 dB (-60 dB took the faint noise in that sample for sound) only at the two ends, never in the middle (the user agreed). Another file sets the two times back to 0.
- **v1.67.0, background audio and Other Sources** (asked for by the user, 2026-12-31). `SourcesPage` (`qt/sources.py`, `sources_tab.ui`) is a tab. `is_audio_file` tells the type
  of a source by the ending of its name; such a source is in no camera list. The background audio (`bg_on`, `bg_src`, `bg_gain`, `bg_delay`, `bg_hear`) is still the sound `bg` of
  `sounds_in_use`, always the last one and always in the mix, whatever the Sound boxes say. Its effects are `"bg"` in `afx_mic`. `old_background` translates the settings
  `bg_audio` and `bg_audio_file` of older presets, and `list_old_backgrounds` puts their files into the list. Network cameras cannot be the background audio (ffrec would need a
  `SourceFeed` for them). The background picture or video (`bg_image`, still a path)
  is a list on the Layout page since 2027-01-01 (`fill_bg_picture`): the video files of Other Sources, and the file chosen with Browse. The list
  "Background audio" on that page is gone (the user, the same day: one place for it, the Audio tab). `BG_CLIP` stays there: in step with the picture, and for older presets.
  `list_cameras` puts `CAMERA_PREFIX` in front of the real cameras (the user, the same day); `match_label` also finds the names without it that older presets have. Titles use `plain_camera`. The name "Other Sources" makes the bar on the left, and with it the
  smallest window, 38 pixels wider.
- **v1.67.0, languages** (asked for by the user, 2026-12-31). `languages/__init__.py` reads the `.po` files itself (no gettext, nothing to compile). `use()` is called once,
  when the program starts, with `system_language()` of `systems/` or `--lang`. `tr` looks for the whole text, then for one with places (`{}`), then line by line and sentence by
  sentence, because many messages are put together in `ffrec.py`. Those are translated where the window shows them (`say`, `host.py`), so `ffrec.py` stays in
  English and so does the log. The lists of the window (`ComboBox` in `qt/qtbase.py`) show the translation, but `currentText`, `setCurrentText`, `findText`... give and take
  the English text: that is what the presets hold. `US_SPELLING` in `ffrec.py` reads the values that older presets have with "centre" and "colour".
  `pt_PT` was added at the wish of the user; Qt has no texts for it, so it takes those of `pt_BR` (`qt_files`). Its texts are not checked by a speaker from Portugal.
  Decided without asking the user: other kinds of Portuguese (`pt_AO`...) get English, there is no list to choose the language in the window, and command-line help is English.
- **v1.66.0 is published** (2026-12-31), the first release for Linux and Windows together: `main` and the tag v1.66.0 are the same commit, and `windows-port` is part of it. The user tried earlier builds
  on both Windows PCs and on the Mac mini of 2011, not the final files, and chose to publish without the tests that were left (see "To check on the real machine").
- **v1.66.0**, step 2b of `PORTING.md`, the first version for Windows. `native()` in `systems/` turns a finished
  command (v4l2, pulse, x11grab) into the one for the system; on Linux it changes nothing. Tested on Linux with made-up DirectShow devices
  (`t_qt_windows.py`). The user tried it with real cameras, microphones and network
  cameras on Windows 10 and 11, up to the noise reductions. **Not tried on a real Windows PC yet**: "Raw to disk" of only
  a screen, H.265 on the graphics card, and the zoom, focus and picture settings of a camera.
- **v1.66.0, the noise reductions** (Linux too). `learn_noise` in `ffrec.py`: `afftdn` prints its noise profile (`bn=`) after the commands `sn start` and `sn stop`; that
  goes into the preset as `nt=custom:bn=...`, so the silence is recorded once and not in every recording. The noise floor is the lowest `nf` with which that silence is
  reduced by 18 of 20 dB, found by trying. The noise is learned behind the effects before it (`on_learn` in `qt/pages_fx.py`), only for a microphone,
  not for the final mix or the background audio (`has_mic`). Measured with made-up noise of -46 dB and a synthetic voice, the same with ffmpeg 6.1 and 8.1: in the pauses 1.4 dB less noise with the usual settings and
  6 to 8 dB with the learned ones; during the voice 8 dB less hiss, but the low tones under the voice stay. `afftdn` delays the sound by 25 ms, `arnndn` by 10.
  In the catalogue of effects, `only` hides a setting until another one has a certain value, `tips` are the tooltips, and `before` reads older presets. The presets "Clean voice" and
  "Streaming" are as they were: without learning, their noise reduction does little. Tried by the user with real microphones on both Windows PCs.
- Before that, also v1.66.0: step 2a of `PORTING.md`. `Link` and `links_for` in `systems/linux.py` are the pipes with ffmpeg
  (`SourceFeed`, played sound, windows of single cameras); `PROGRAM` and `TEXT` are the options of every program that is started.
- **v1.65.14**, on `main` and published on GitHub on 2026-12-29, with both AppImages (ffmpeg 6.1 and 8): `afx_mic` is a dict per microphone, like `vfx` (`mic_stacks` also reads the
  one list of older presets, for every microphone); `cb_fxmic` replaces the two radio buttons. `find_fonts` in `systems/` lists the fonts, and the preset
  keeps the name, not the file. ffmpeg takes `boxborderw` only as a number of pixels (a formula silently counts as 0), so `_drawtext` needs the
  height of the picture at that place of the graph: `real_h` in `_fx_ctx`. A new place that builds a picture must pass the size it opens.
  The 20 pixels to the edge of the picture are those of the recording: `scale` (`_edge`) makes them smaller in a preview that opens a smaller picture.
  In `scale2ref`, `iw` and `a` are those of the video, `main_w` and `main_a` those of the logo: every logo had wrong proportions up to v1.65.13.
  An animated logo (`animation` in `ffrec.py`) repeats with `movie=...:loop=0`, and needs `shortest=1` in its `overlay`: without it the output never ends when
  the video does. The `movie` filter cannot choose a decoder, and only the one of libvpx reads the transparency of a WebM: `_with_transparency` makes a copy (FFV1).
  The shape "Picture frame" (`FRAME`, `frame1`..`frame4`): `frame_look` finds the opening (transparent parts that do not reach the edge of the picture) and writes
  a mask, `frame_chains` builds the filters. A frame that cannot be used counts as the shape None. `alphamerge` also needs `shortest=1` with an endless mask.
- **v1.65.13**, on `main`, without a tag or a release of its own (decided on 2026-12-29): the release v1.65.14 has the notes of both: background audio from another file is played by an ffmpeg of its own
  (`play_file`), read as fast as it is played (`SoundPlayer` with `steady`): the ffmpeg of a preview or recording gives such a sound only in step with
  the pictures, so nothing was waiting and it had gaps. In a recording it skips what it is late (`since`). The sound of the background video still comes
  with the pictures; `HEAD_START` lets the player keep all of it, and `catch_up` makes ffmpeg 8 hurry after a pause. Microphones with "Allow preview" (`mic_hear`, and `hear` in
  `xmics`) are played by `_follow_mics`, called by the tick of the preview: it compares what should be heard with what runs. Each has its own
  `pacat --record` (`mic_stream` in `systems/`), so the ffmpeg command does not change. The rest of it is the workflow: see below.
  `tray_hide` hides all windows before any recording: `_hide_first` waits for the tray icon, `Host.withdraw` hides every top-level window (`minimize` without a tray), and
  `_start_go` starts 0.4 s later (`HIDE_TIME`, for the animation of the desktop), without preview pictures while `tray_hidden`.
  The bar at the bottom (`ControlsPage`) is a `SettingsPage` too, for `cfg_stop_delay`; it is not rebuilt when a preset is loaded, only filled.
  `FFREC_USE_SYSTEM_TOOLS=1` (`AppRun`, in `packaging/build_appdir.py`) puts links to the ffmpeg and ffprobe of the computer in `~/.cache/ffrec/system-ffmpeg`,
  the first folder of `PATH`; `ffmpeg_in_use` writes the version in the log. To check with a real AppImage on the real machine.
  Messages of the log are `LogLine` (text with a `kind`); `ffmpeg_line` reads the kind from the colors that ffmpeg writes (`FFMPEG_COLORS`) and removes them.
  To check on the real machine: that no window is in the first pictures of a desktop recording, and where the detached windows come back.
  To check on the real machine: a microphone with headphones and with speakers.
- v1.65.12, on `main`: "Also save each source" (`save_sources`, `save_bg`). `_saving` tells whether and how; in `_build_multi`
  every input is split after its own zoom, flip and effects: one copy goes to the joined picture, the other to the list `alone`, which gives the
  extra files or tracks. `_camera_sound` picks the sound of a camera; the mix "chosen" is all sounds without own sounds of files and background audio.
  The files go in a folder of their own (`_own_folder`). `old_layout` translates presets with the two old layouts. A still background is now laid
  on a black source: the `loop` filter never ended with ffmpeg 8.
- v1.65.11: shapes, boxes and background audio. `new_look` in `ffrec.py` translates the look of older presets
  (they have no setting `look`). The background audio is the sound `bg` in `sounds_in_use`, always the last one; its input is the clip or one more
  file. With it one camera is on one clock too. `first_run` writes the first list of other sources (`FIRST_SOURCES`), only when `presets.json` does not exist.
  To check on the real machine: a recording with a real microphone and background audio, and Listen with it.
- v1.65.10: names of files and folders are escaped twice (`_escape` in `ffrec.py`), as ffmpeg reads them.
- v1.65.9: network cameras and video files can be paused (`SourceFeed` in `ffrec.py`). ffmpeg cannot pause one input, so each of them has an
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

## The Windows port: where it stands, 2026-12-30

Everything is in `main` since v1.66.0; the branch `windows-port` was deleted on 2026-12-31. `PORTING.md` has the plan (this is step 2b) and what was found out.

What there is:

- `systems/windows.py`: all that asks something of Windows. `packaging/windows/`: `build.py` makes the .zip (PyInstaller, ffmpeg from gyan.dev),
  `check.py` starts what was made, `start.py` is what `ffrec.exe` runs, `check_pc.cmd` and `check_pc.ps1` tell what a PC can do.
- `.github/workflows/windows.yml`: only when it is asked for ("Run workflow" on the Actions page) and for a release, like the AppImages (chosen by the user, 2026-12-31), it builds the .zip ("Artifacts", `ffrec-windows`), tests and checks it.
- `tests/t_qt_windows.py` has four parts: quick, `record`, `files` and `real`. `tests/run_qt.sh windows windowsrec windowsfiles` runs the first three on
  Linux with made-up devices; `tests/run_windows.py` runs all of them on Windows. `real` asks Windows itself and cannot pass on Linux.

What is known:

- Works on GitHub's Windows: the build, and `ffrec.exe` starts and draws its six tabs.
- The run of commit `b76df53` there passed all of it, on 2026-12-30: build, tests (with the text "It's: 100 %", the fonts from the registry and the microphone of
  Listen) and the check of the package. The one before had stopped in the build: PyInstaller was asked for `audioop`, which Python 3.13 does not have
  (`OTHER_SYSTEMS` in `build.py`; check 2i of `t_qt_windows.py` runs this part on Linux too).
- **Tried by the user on the real Windows 10 PC, with the .zip of `b76df53`:** the screen as Camera 1 with a camera, two microphones, a text and ffmpeg's noise
  reduction. The file is good, and "Stereo Mix" as a microphone records the system sound, in sync with a video that was played. Not every PC has Stereo Mix.
- That PC is slow (2 cores): 1080p screen in 720p at 25 fps gave 10 pictures per second, also with "ultrafast". The screen was scaled twice in every layout with several
  pictures; `_build_multi` adds `format=yuv420p` to the first scale now, which takes 41% off the CPU time here (2 cores, simulated sources). Not measured on that PC yet.
- On the Windows 11 PC (.zip of `b76df53`) a recording never started: "Hiding the windows…". The preset had `tray_hide`, whose checkbox is not shown on Windows, and
  ffrec waited for a tray icon. Settings of what is in `LACKS` are ignored now, also `vcam_on` (check 4i2 of `t_qt_windows.py`).
- **A screen recorded with a camera and microphones had very few fps on Windows** (3 on the Windows 11 PC, with an idle processor; without the camera 30. Most likely also
  most of the 10 on the Windows 10 PC). ffmpeg 8 and 9 let only the input run that their filter graph waits for (`best_input` in `fftools/ffmpeg_sched.c`), and
  `-thread_queue_size` does nothing for an input any more. Cameras and microphones keep their data meanwhile; `ddagrab`, `gdigrab` and `x11grab` lose the pictures.
  Now, on Windows, a screen beside other inputs is recorded by an ffmpeg of its own (`screen_apart` and `ScreenFeed` in `ffrec.py`, `SCREEN_APART` in `systems/`): its pictures
  come as nut with their time of day, and up to 2 s of them wait in ffrec. Simulated with a camera that is 0.5 s late: 30 fps instead of 3 (check 4l2 of
  `t_qt_windows.py`), sound and screen within 35 ms with ffmpeg 6.1 and 8.1. Confirmed by the user on both PCs: 25 to 35 fps on the Windows 10 PC, with effects.
- **The camera was half a second early there.** Its driver gives every picture a time 510 ms before it arrives (`ffmpeg -v verbose` says "diff" for each packet). With
  Delay 450 for the camera, set by hand, everything was in sync: screen with system sound, claps in the picture with the microphone. So `_input` in
  `systems/windows.py` gives every camera `-use_video_device_timestamps 0` now, and the Delay goes back to 0. Confirmed by the user on both PCs with the .zip of `e8d2e34`. What the camera really needs (less than 0.1 s as a rule) is no longer corrected by itself.
- **The .zip has ffmpeg 8.1.2 since 2026-12-30**; it was 9.0.2, only because that was the newest one, and nothing was tested with it on Linux. The user's tests on both Windows PCs were
  made with 9.0.2: try the camera, the screen and the fps again. With 9.0.2, check 4l7 (screen and system sound) froze after 0.7 s in its first run on GitHub; why is not known, and
  it did not happen in 24 recordings on Linux with 6.1 and 8.1 and 24 with 9.1. Check 4m (`t_qt_windows.py again`) makes that recording six times, and says what each thread does if it freezes.
- ffmpeg 9.1 no longer takes `-thread_queue_size` for an input: it stops with an error. ffrec gives that option to most inputs.
- **The same for X11 on Linux, from ffmpeg 7 on** (`SCREEN_APART = 7` in `systems/linux.py`, `ffmpeg_number`), 2026-12-30: with 6.1 nothing changes. Simulated with a camera that is 0.5 s
  late: 30 fps instead of 3.3 (`t_qt_x11.py`; on GitHub it records a real X11 screen from xvfb). Confirmed by the user on the Mac mini of 2011, 2026-12-31: 30 to 33 fps in 1080p. In 720p it showed 22; not explained. (The
  number is the average since the start, so it is too low in the first seconds; making the picture smaller costs no more than what 1080p needs, measured on another computer.) Only the first X11 screen of a command gets an
  ffmpeg of its own. A Wayland screen has its own program already. "Raw to disk" of an X11 screen in its full size never worked: an mkv cannot hold its pixels.
- Corrected: "Raw to disk" with only a full-size screen, without sound. A screen of Windows cannot be copied into a file (`_raw_copy`), so it is written as `rawvideo` (check 4l8).
- Seen by the user on the Windows 11 PC, 2026-12-30, and changed. The first two are confirmed there; the camera was slow by itself:
  - The taskbar showed a generic icon until the window had been hidden and came back. `show_icon` in `qt/desktop.py` gives the icon again when the window is there, and `ffrec.exe`, which only
    had a picture of 256 pixels, has ten sizes (`icon` in `packaging/windows/build.py`; `check.py` asks Windows for them). The next thing to try would be an AppUserModelID.
  - The maximized window came back with wrong contents until it was unmaximized and maximized. Qt gives a window that never got a size from the program a new one at every `show`, also when it is
    maximized (from 796 to 533 pixels high in the test). `deiconify` in `qt/host.py` sets `WA_Resized` first (check 7a, `t_qt_windows.py desktop`: real windows on GitHub).
  - The camera seemed to have less than 30 fps. The times of arrival (see above) are uneven, and `fps=30` in a layout left out up to 7 pictures per second: `even_cameras` in `ffrec.py`
    (`CAMERAS_UNEVEN`, check 3p). In a dark room many cameras also give only 15 per second, which is not that.
    With that change the user still saw too few. ffmpeg alone, without ffrec, got 14 pictures per second from that camera at 320x240 and 13 at 640x480, asked for 30: it was the weak light.
    In sunlight the camera is right (confirmed by the user, 2026-12-31). Its FPS list had only "Auto" because it belongs to the chosen resolution. "Auto" could take a size with few fps, though: `pick_mode_for`
    prefers a quick one now (check 1g). Not needed for that PC, only an idea: the exposure of a camera among its controls (`_CONTROLS`), to trade brightness for fps.
- Network cameras work on a real Windows PC (tried by the user, 2026-12-30).
- Confirmed by the user on the Windows 10 PC, 2026-12-31: the icon in the taskbar, the maximized window that comes back, and the system sound. The fps were a little lower than
  before (22 at the lowest, 25 to 35 before); the user wants to leave that for now. Not looked into: the ffmpeg of the .zip (8.1.2 instead of 9.0.2) and the system sound are new since then.
- `check_pc.cmd` again there, each graphics card on its own: neither can help. ffmpeg cannot open the first one; the second one has no screen for `ddagrab`, and its encoder does
  not start. So `gdigrab` and the processor; Media Foundation crashes ffmpeg. On the Windows 11 PC `ddagrab` and the AMD encoder work (`check_pc.cmd` only: no recording with ffrec there yet).
- **The system sound** (`SystemSound` in `systems/windows.py`): ffmpeg cannot record what Windows plays, not even its newest version. ffrec records it with WASAPI loopback
  (`_Loopback`, with ctypes) and is a small web server for its own ffmpegs, on this computer only and with a secret address: `native` turns the source `@system` into
  `-f matroska -i http://127.0.0.1:...`. Its times are the time of day, so nothing else had to change. Windows sends nothing while nothing is played: `Timeline` fills that with silence.
  Tested with made-up sound: each beep at its exact time in a recording with the screen, two programs at once, another device chosen, a device unplugged, none at all.
  **Not tried on a real PC yet**; on GitHub, `real` asks Windows itself (6f2, 6f3), and says whether that computer has a sound device.

Decided by the user on 2026-12-30:

- The port becomes **v1.66.0, for Linux and Windows together**, and both keep the same version from then on: one tag, one release with both AppImages and the .zip files.
- Only a .zip for Windows, no installer for now. It has to be easy to use.
- H.265 on the graphics card is done; to be tried on the Windows 11 PC (its card can do it).
- The tray icon (`_Tray` in `systems/windows.py`, made with Qt, behaves like the program of Linux; `start_tray` in both systems) and the controls of the camera itself
  (`_Camera`: IAMCameraControl and IAMVideoProcAmp of DirectShow, with ctypes; `_CONTROLS` has the names of Linux) are done, tested with a made-up camera and Qt's icon without a
  screen. **Both to be tried on the PCs**: GitHub's computers have no camera.
- The license is MIT (`LICENSE`, also in both packages). It can be another one for later versions.

Still missing on Windows after that:

| What | Note |
|---|---|
| Recording a single window | only a screen, all screens or an area; `gfxcapture` of new ffmpeg versions could do it |
| AV1 on the graphics card | none of the PCs for testing has it |
| Virtual webcam | Windows needs a camera driver of its own, such as the one of OBS |
| Muted or quiet microphone (`source_info`) | no warning; WASAPI can tell |
| Signed program | "Windows protected your PC" appears without it; a certificate costs money |
| Installer | |

To go on, in this order:

1. Done on 2026-12-30: `main` with v1.65.14 is in `windows-port`.
2. Done for `b76df53`; again after each push: look at the newest run of the workflow Windows. What failed is in its notes, which can be read without signing in:
   `https://api.github.com/repos/RogerReghin/ffrec/check-runs/JOB/annotations` (JOB from `.../actions/runs/RUN/jobs`). Correct, push, repeat.
3. The user tries the .zip on the Windows 11 PC, and what is left on the Windows 10 PC (first: how many fps a screen recording has now):
   - The window opens; cameras, microphones and screens have the right names.
   - Preview of the camera. A minute of camera and microphone: in sync, Stop leaves a file that plays.
   - Screen and microphone: the whole screen is there, also on a scaled screen.
   - The encoder engine "Automatic" (Video tab).
   - Listen, a text effect, a layout, a preset; a video file as a camera, paused during a recording.
   - A folder with an accent or a `'` in its name; "open file" and "open folder".
4. Done on 2026-12-31: `windows-port` went into `main`, and v1.66.0 is published.

Still open: the .zip contains an ffmpeg under the GPL (its license and the address of its source code are in it); the program is not signed, so SmartScreen warns.

## Tested

- The ffmpeg commands of 72 presets (288 commands; 79 presets today) are the same as those of v1.63.0, but for the options of AV1 with VBR and CBR,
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
- v1.65.12, with simulated devices, ffmpeg 6.1 and 8.1: 38 tests and four of the six screen cases passed. `t_qt_save.py` checks what is seen and heard in every
  file and track, and that a flash is in all files at the same time (2 frames). VAAPI could not be tried.
- v1.65.13, with simulated devices, ffmpeg 6.1 and 8.1 (compiled by `build_ffmpeg.sh`, but not on Ubuntu 24.04): the 40 tests that run without xvfb.
  `t_qt_hide.py` is about hiding the windows, with a made-up tray; `t_qt_mics.py` is about "Allow preview"; `t_qt_files.py bglisten` checks that played sound comes evenly.
  On 2026-12-29 the workflow passed on GitHub with both, and both AppImages of that run worked on the real machine.
- v1.65.14, with simulated devices, ffmpeg 6.1 and 8.1: the 42 tests that run without xvfb. `t_qt_frames.py` is about the picture frames. (With 5 tests at a time on 6 CPUs `savetracks` fails: too much load for its recording of four videos. The normal number, 3, is fine.) `t_qt_effects.py` measures the box of a text in recordings and
  previews, and checks which effects each microphone gets; it also plays animated logos of every kind that is offered. `filesrec` failed once with 8.1 in the full run: under load ffrec took the encoder for late and went on
  recording after Stop for longer than the 20 s that the test waits. It passed when repeated, and so did 50 more such recordings under load. To check on the real machine: the list of fonts, also in the AppImage, and two real microphones.
- v1.67.0 on Zorin OS 18, 2026-12-31: 53 of 54 tests passed, with the six screen cases. `preview` failed in one check, because its window was too low for the font there;
  it passed after the test was corrected. With ffmpeg 6.1 and 8.1 here: the 48 tests that run without xvfb.
- v1.65.14 on Zorin OS 18: all 48 tests passed, with the six screen cases, and both AppImages of the release were tried there.
- v1.65.13 on Zorin OS 18: all 46 tests passed, with the six screen cases, and listening to a real HDMI capture card works.
  The gaps in the background audio are gone there too (see v1.65.13 above). More use of the CPU was seen before that repair, and no longer after it;
  with simulated cameras v1.65.12 and v1.65.13 always used the same.
- On Zorin OS 18, v1.65.12: all 44 tests passed, with the six screen cases, and recordings with real devices were fine (which encoder was not noted).
- On Zorin OS 18, v1.65.11: all 41 tests passed, with the six screen cases.
- On Zorin OS 18, v1.65.10: all 39 tests passed, with the six screen cases.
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
  because it records an X11 screen and GitHub has none (now it gets one from xvfb). The second run passed, and its AppImage worked on Zorin OS 18.
  What fails is said on the page of the run. Up to v1.65.8 every AppImage was made
  from the one before it, so the first ones built from scratch need a careful look on the real machine.
- The tests and the build run twice, with the ffmpeg 6.1 of Ubuntu 24.04 and with ffmpeg 8 (`packaging/build_ffmpeg.sh` compiles
  a fixed version with only what ffrec uses, linked with the libraries of Ubuntu; GitHub keeps the result until the script changes).
  A release gets both AppImages, `ffrec.vX.Y.Z.appimage` and `ffrec.vX.Y.Z-ffmpeg8.appimage`, and only when everything passed with both.
  Decided on 2026-12-29. The job that makes the draft ran for the first time with the tag v1.65.14, and worked.
- **Linux keeps both AppImages (decided by the user, 2027-01-01):** the one with ffmpeg 6.1 is the default, the one with ffmpeg 8 is for WHIP. A single one with ffmpeg 8 was made on
  2026-12-31 (`211c7db`) and taken back: a slow computer of 2011 (X11) is twice as fast with ffmpeg 6.1. Measured by the
  user, many times: one webcam with its microphone, 1080p, 1 minute, same preset: 30+ fps with 6.1, at most 15 with 8. (In 720p it once had 30 fps with both.)
  **Cause not known.** There is no screen in it, so it is not the X11 capture (`SCREEN_APART`). Decoding, converting and x264 encoding of a 1080p file took about the same
  processor time with both versions on a newer computer, 2 cores: the ffmpeg 8 of `build_ffmpeg.sh` is not slow in general. Not examined: live sources, the preview beside the
  recording, the graphics card, an old processor without AVX2. Next: the Log tab of one such recording with each version.
- **Windows has two .zip files since v1.67.0, in the same way (asked for by the user, 2027-01-01):** ffmpeg 6.1.1 is the default, 8.1.2 (`-ffmpeg8`) is for WHIP. `FFMPEG` in `build.py` has both
  versions; the program is built once and packed twice, and `run_windows.py 6` and `8` test with each. Up to then Windows only ever had 9.0.2 and 8.1.2: 6.1 was **not yet tried on a
  real PC**. If it is worse there, change the names in `FFMPEG`, and the texts. What made ffmpeg 7 and newer so slow with a screen beside other inputs is avoided on Windows with every version
  (`SCREEN_APART = 0`). Both builds have the same encoders and protocols that ffrec uses, apart from WHIP.
- Qt (`.github/actions/setup/action.yml`) and the tools (`packaging/get_tools.sh`) have fixed versions.
- A tag also runs `windows.yml` (the job `windows` of `appimage.yml`), and the draft gets the .zip files too: only when everything passed on both systems. That worked with the tag v1.66.0.
- For macOS: a `build` job, whose files the `release` job also takes.

## To check on the real machine

- v1.67.0: "Find and skip any silence" and "Blend the end into the start" with real music: is the repeat free of a gap and a click?
- v1.67.0: the background audio with a real file (volume, "Allow preview", in a recording with a microphone), on Linux and Windows, and a preset from before v1.67.0 that has one.
- v1.67.0: "Show detached preview" with two cameras: does it bring a covered or minimized window to the front on Wayland?
- v1.67.0: the arrow of "Start preview" with two real cameras, in the live preview and in a recording.
- v1.67.0: "Test the sound" and "Learn the noise" with two real microphones.
- v1.67.0: the AppImage with ffmpeg 6.1: a recording with the graphics card, and one of a shared Wayland screen with the system sound (smooth, in sync).
- v1.67.0: both .zip files on both Windows PCs, with the same preset for 60 seconds or more: FPS, dropped pictures, use of the processor, and the sync of the camera (its correction was only
  confirmed with ffmpeg 9.0.2).
- v1.67.0: the warning about full screen (`fullscreen_freezes` in `systems/linux.py`, `_note_still`, `_warn_still`): is it shown on a real GNOME 46 without the extension, and gone with
  it? It asks GNOME Shell for `ShellVersion` and `ListExtensions`; only a stand-in answered here.
- Done: v1.67.0 chooses the language of the system by itself (told by the user on 2026-12-31: right on all systems).
- v1.66.0 on Windows: "Raw to disk" of only a screen, H.265 on the graphics card, and the zoom, focus and picture settings of a camera.
- v1.66.0: the system sound on both Windows PCs: alone, with the screen, with a microphone, with nothing played for a while, and when headphones are plugged in during the recording.
- v1.66.0 (Windows port), on Linux: a short try of everything that uses the pipes: listening, pausing, and the windows of single cameras.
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

- v1.65.14 on `main` leaves out a text with a `%`. Corrected on `windows-port` only; it is in v1.66.0.
- To do: a YouTube link as a network camera. ffrec would ask `yt-dlp`, when it is installed, for the address of the stream (`yt-dlp -g`). The address expires
  after some hours, YouTube changes often, and videos of others need permission. Not tried yet.
- To do, only an idea (the user does not want it now, 2026-12-31): a checkbox "Keep preview windows on top" in the Preview tab, off by default, for the detached preview and the windows of
  the cameras (`Qt.WindowStaysOnTopHint` in `PictureWindow`, `qt/windows.py`). For Windows and X11. Wayland does not let a program do it: there the checkbox would be gray, and its tooltip would
  name the menu of the window (Alt+Space, Always on Top). Such a window covers the screen that is recorded, and is in the video. Not tried.
- To do: Mac mini 2011 (Linux, X11, Intel graphics with only H.264): compare two screen recordings of 30 s, with hardware encoding off and on.
  Ideas that depend on it, not decided: a short test of the hardware encoder, and one button with the settings for a slow computer.
- Run `tests/run_qt.sh` on Zorin from a normal terminal, not from VSCodium: the VSCodium Flatpak has its own Python 3.14 and no
  xvfb, so the screen cases cannot run there.
- `engine_v54` fails 3 checks (text and clock) in the VSCodium terminal: its ffmpeg 8.1 has no `drawtext`.
