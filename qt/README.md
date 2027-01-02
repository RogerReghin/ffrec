# The window of ffrec

**All the tabs** of ffrec (Preview, Video, Audio, Effects, Output, Log, Presets) and the Start/Stop bar,
drawn with Qt and built at run time from `.ui` files that you can edit in **Qt Designer**
(`ui/preview_tab.ui`, `video_tab.ui`, `audio_tab.ui`, `effects_tab.ui`, `effect_stack.ui`, `output_tab.ui`, `log_tab.ui`,
`presets_tab.ui`, `controls_bar.ui`). It records with the code of `../ffrec.py`: Start and Stop with the extra
seconds, the live preview, the camera test, hardware and digital zoom, image adjustments, detached
previews, desktop capture on X11 and Wayland, the tray, two-pass, raw-then-encode, sync fixing, HLS/DASH
serving.

## Run it

```
sudo apt install python3-venv                    # once
python3 -m venv --system-site-packages .venv     # once, in the project folder
.venv/bin/pip install -r qt/requirements.txt     # once: PySide6 (Qt for Python)
source .venv/bin/activate                        # in every new terminal

python3 qt/ffrec_qt.py                    # your real presets (~/.config/ffrec/presets.json)
python3 qt/ffrec_qt.py --presets /tmp/try.json   # or a copy, to play safely
python3 qt/ffrec_qt.py --tab video        # start on a tab: preview video audio effects output presets log
python3 qt/ffrec_qt.py --ui-dir ~/my_ui   # use a copy of the ui folder (the one you edit)
```

The settings of every tab are written into the current preset when a recording starts, when another preset is
loaded and when the window is closed. The bar at the top names the preset in use; the bar at
the bottom shows the status and the last file.

The bar on the left selects a tab (`navbar.py`, it also holds the icons). The button with three lines shows or hides
the names; the choice is kept in `presets.window.json`, next to the presets file. The tabs inside a tab are in the
`.ui` files, as before.

The flat look is one style sheet in `style.py` (light and dark, it follows the desktop).

## Edit the layout yourself

```
pyside6-designer qt/ui/audio_tab.ui       # (or any other .ui file) or the Qt Designer of your distribution (qttools5-dev-tools / qt6-tools)
```

Keep `ffrec_qt.py` running while you edit: every time you save a `.ui` file in Designer that tab
rebuilds itself and keeps the values you have typed. Anything wrong in the file (a mistyped name, a
button with no code) is listed in the log. Start with `--dev` to see it in the window, with a **Reload .ui** button.

Move, resize, rename the text of, add or delete widgets freely. Only the **object names** matter:

| Object name | What it does |
|---|---|
| `cfg_<setting>` | A line edit, check box, spin box or combo box named after a setting of ffrec (a key of `DEFAULTS` in `ffrec.py`, e.g. `cfg_stop_delay`, `cfg_two_pass`) shows that setting and saves it. **A new one needs no code.** |
| `btn_<name>` | A button that calls `on_<name>()` in `OutputPage`: `btn_browse`, `btn_pick_hls`, `btn_pick_dash`, `btn_rescan`. |
| `chk_showkey` | The "Show" box of the stream key. |
| `cfg_mic2_on`, `cfg_mic2_src`, `cfg_mic2_gain`, `cfg_mic2_delay` (also 3 and 4) | **Audio tab.** The extra microphones. ffrec keeps them as one JSON list (`xmics`); these names read and write the right entry. |
| `val_<setting>` | The label that shows a slider's value as a percentage (`val_mic_gain`). A slider moves in steps of its `singleStep` (5). |
| `txt_log` | **Log tab.** The log (a `QPlainTextEdit`, required). `btn_clear` empties it. Stream keys and WHIP tokens are replaced by `****`. |
| `lst_presets` | **Presets tab.** The table of presets (a `QTreeWidget` with 9 columns: name, layout, resolution, cameras, microphones, screen, network camera or video file, background audio, system sound; the tab cannot work without it). |
| `btn_new`, `btn_load`, `btn_rename`, `btn_clone`, `btn_delete` | **Presets tab.** Create, load, rename (in the list, also F2), clone and delete the selected preset. Load and Delete switch off by themselves when they are not allowed. |
| `cfg_cam2_on`, `cfg_cam2_dev`, `cfg_cam2_res`, `cfg_cam2_fps` (also 3 and 4) | **Video tab.** The extra cameras (kept as the JSON list `xcams`). |
| `lst_sources`, `btn_addnet`, `btn_addfile`, `btn_src_rename`, `btn_src_edit`, `btn_src_test`, `btn_src_delete` | **Other Sources tab** (`sources_tab.ui`, `sources.py`). The network cameras, video files and audio files (a `QTreeWidget`), and what can be done with them. `btn_addaudio` adds an audio file. `btn_manage_src` on the Video and Audio tabs opens this tab. |
| `cfg_bg_on`, `cfg_bg_src`, `cfg_bg_gain`, `cfg_bg_delay`, `cfg_bg_hear` | **Audio tab.** The background audio, a file from Other Sources. |
| Color buttons `cfg_box_c1`… | A `QPushButton` named after a color setting opens the color dialog and shows the color. |
| Slider properties `divisor`, `format` | Add them as dynamic properties in Designer: a slider with `divisor` 100 shows value/100, `format` is a Python format for its `val_<setting>` label (`×{:.1f}`, `{:+.2f}`). |
| `host_pos1`…`host_pos4`, `host_fx_video`, `host_fx_sound` | Empty `QWidget`s that the program fills with the picture-in-picture place grids and the two effect lists. Move and resize them, keep the names. |
| `cb_ctl`, `cb_fxcam`, `cb_fxmic` | The "Controls for" and "Apply to" (picture and sound) lists, filled by the program. |
| `btn_start`, `btn_open` | **Controls bar.** Start and stop a recording (one button), open the last video. |
| `lbl_preview`, `lbl_one_note`, `lbl_serve`, `lbl_whip`, `lbl_vcam` | Labels the program fills in (empty ones are hidden). Delete any you do not want. |

On the Presets tab, names are unique without regard to case,
up to 255 characters; the preset in use and the last preset cannot be deleted; cloning or renaming
the preset in use first saves what is on screen. **Load** switches the other tabs to that preset
right away. Double-click and right-click on a preset also work.

Everything else (group boxes, layouts, plain labels, colors in `styleSheet`, tool tips, tab order,
minimum sizes) is yours. The microphone lists (`cfg_asource`, `cfg_mic2_src`…, read again each time you open them or press
Rescan), the sound codec and bitrate lists and `cfg_stream_res` (from `STREAM_RES`) and `cfg_vcam_dev` (the
detected virtual cameras) are filled by the program.

Texts are written in US English, in the `.ui` files as well as in the code. A new or changed one also needs its translation in the `.po` files:
see [../languages/README.md](../languages/README.md).

## How it records

The class `Recorder` in `ffrec.py` has everything that records, and no window. `host.py` runs its methods and gives
them what they need:

- `host.v[...]` objects read and write the settings of the tabs; the additional cameras and microphones and the
  per-camera zoom settings are mapped the same way.
- The buttons and labels that the methods change (Start, Stop, the status line, the zoom and pan sliders...) are small
  adapters over the widgets of the same name in the `.ui` files; names missing from your `.ui` are ignored silently.
- `after()` is a QTimer, message boxes are Qt message boxes, the image dialog is `ui/image_dialog.ui`
  (`windows.py`), detached previews are `windows.PictureWindow`.

More names for the `.ui` files:

| Object name | What it does |
|---|---|
| `cfg_rec_limit_on`, `cfg_rec_limit`, `btn_rec_times` | **Controls bar.** Stop after a time (a `QTimeEdit`; the setting is in seconds), and the button with ready times. |
| `box_start_opt` | **Controls bar.** What is in it is shown as the menu of Start; the box itself is hidden. |
| `btn_start`, `btn_open` | **Controls bar.** Start (a `QToolButton` with the popupMode `MenuButtonPopup`), which is Stop while a recording runs (its dynamic property `recording` is true then, for the colors in `style.py`); Open video (a `QToolButton` with the popupMode `MenuButtonPopup`: its arrow has Open folder). `cfg_stop_delay`: the extra seconds after Stop. `lbl_state` is the status line, `lbl_saved` the last file. |
| `lbl_picture` | **Preview tab.** The live picture (any QLabel). The program sets its height to what the picture needs for its width. `split_preview` is the `QSplitter` with the picture on the left and `grp_ctl` on the right; `btn_ctl_panel` hides `grp_ctl` (its dynamic property `own_width` keeps its long text from making the other buttons of the row as wide). `grp_zoom`, `grp_flip`, `grp_focus` and every other `QGroupBox` with a layout, in every tab, can be closed with a click on their title. To keep one open, give it a dynamic property `collapsible` (bool) that is false in Designer: its arrow is gray then. To let one start closed in a new preset, give it a dynamic property `collapsed` (bool) that is true. `remember_folds` keeps which ones are closed in each preset (setting `folded`), and `tell_fold` writes in the title of a closed one what it holds. `lbl_result` shows the verdict of the camera test and the zoom check. |
| `btn_preview`, `btn_detach`, `btn_test`, `btn_zcheck`, `btn_zreset`, `btn_image`, `btn_reselect` | Start/Stop preview, detach (a `QToolButton` with the popupMode `MenuButtonPopup`: its arrow lists all cameras, each camera and the background), camera test, Check zoom, Reset zoom, Image adjustments, Choose what to share (Wayland). |
| `lbl_view` | Says what the picture shows. It is chosen with the arrow of `btn_preview`, a `QToolButton` with the popupMode `MenuButtonPopup` (the program makes its menu: the whole video, each camera and the background). |
| `grp_playback`, `box_feed1` … `4`, `label_feed1` … `4`, `lbl_feed1` … `4`, `btn_live1` … `4`, `btn_pause1` … `4` | A line for each camera (`box_feed`, yellow while it is paused): what it does now and its name, back to live, and pause or resume. Only shown for network cameras and video files. The group is always shown whole: the picture gets smaller for it. |
| `cfg_keep1` … `4` | In the menu of `btn_pause1` … `4`, for network cameras: what happens after a pause. They are in `box_preview_opt`, which is not shown. |
| `btn_preview_opt`, `box_preview_opt` | The button "Preview options". The program shows what is in the box as the menu of the button, and hides the box. |
| `btn_speaker`, `cfg_listen_vol` | The speaker, and the volume slider that is shown while the mouse is over it (`volume.py`). |
| `btn_area`, `lbl_area_note` | Select area (a screen as Camera 1), and the area that is captured. |
| `cfg_zoom_mode`, `cfg_zoom_digital`, `cfg_zoom_hw`, `cfg_pan_x/y`, `cfg_hw_pan`, `cfg_hw_tilt`, `cfg_focus`, `cfg_autofocus`, `cfg_flip_h/v` | Zoom, pan, focus and flip. The digital and the hardware sliders share a place; the program shows the one in use. `lbl_pan_note`, `lbl_flip_note`, `lbl_focus_note`, `lbl_zoom_hint` are filled in. |
| `lst_effects`, `btn_fx_add/presets/remove/up/down/reset/clear`, `grp_fx_params`, `lbl_fx_note` | **effect_stack.ui.** The list of effects, used twice in the Effects tab: in `host_fx_video` and `host_fx_sound` of `effects_tab.ui`. All of them are needed. The program puts the settings of the selected effect in `grp_fx_params`, whose layout must be a form layout. |
| `img_<control>`, `val_img_<control>`, `chk_auto_wb`, `btn_reset_all`, `btn_close` | **image_dialog.ui.** One slider per camera control (brightness... `img_white_balance_temperature`). |
| `host_area`, `cb_area_shape`, `spin_area_x/y/w/h`, `btn_area_use/whole/cancel/again`, `lbl_area_hint` | **area_dialog.ui.** The program puts the picture of the screen in `host_area` (any QWidget with nothing in it). |

While ffmpeg runs the Video tab and the sound and output settings that cannot change during a recording are locked.
Loading a preset is refused during a recording or a test; closing the window during a recording asks first,
then stops it properly.

## Tests

```
tests/run_qt.sh                 # everything
tests/run_qt.sh tabs recording  # only these
```

It uses `.venv` by itself, activated or not. The tray case also needs `gir1.2-ayatanaappindicator3-0.1`.

runs these, several at the same time (needs PySide6 and ffmpeg; with `xvfb-run` it also does the last one):

| File | What it does |
|---|---|
| `t_qt_output.py` | The Output, Audio, Log and Presets tabs (about 156 checks). |
| `t_qt_tabs.py` | Video, Preview and Effects tabs, the bar, saving and loading, `.ui` name checks. |
| `t_qt_record.py` | **Real recordings** from the window with synthetic cameras and microphones (lavfi): one camera, extra seconds after Stop, picture-in-picture, separate files, mkv tracks, errors, live preview, camera test, hardware zoom and pan, zoom check, image dialog, detached windows, raw then encode, two passes, sync fix, silence warning, HLS web server, closing during a recording. |
| `t_qt_sound.py` | Recordings of only sound, Camera 1 off, the volume and the sync of every microphone, preview windows that stay open during a recording, what ends the program. |
| `t_qt_sound.py tracks` | Every sound in its own track: what is in each track of real files, in every kind of layout. |
| `t_qt_effects.py` | Font, border and opacity of a text, measured in recordings and previews; the sound effects of each microphone and of the final mix. |
| `t_qt_preview.py` | The running preview follows effects, settings and presets; closing the program closes the detached windows. |
| `t_qt_view.py` | The arrow of "Start preview": the whole video, one camera or the background, and the windows of all cameras, in the live preview, the detached windows, the camera test and a recording, with cameras of one color each. |
| `t_qt_sources.py` | Network cameras and video files: add, rename, change, delete, what the presets do; the status, with real servers on this computer that answer with errors; the rate of the preview. |
| `t_qt_save.py` | Each source saved besides the joined video: files and their folder, a background picture, video or only its audio, pictures, sounds and times that fit together. With `tracks`: one mkv; `more`: the settings, older presets, live outputs, encoding afterwards, two passes, a recording that fails |
| `t_qt_files.py` | Video files and network cameras as a camera: original size and FPS, own sound, the repeat in the preview. With the argument `rec`: real recordings; `net`: a live camera that sends its video in blocks, and the sound delay; `bg`: a video as the background; `listen`: the sound that is played with the preview and during a recording; `pause`: pausing them, and a camera that goes away. |
| `t_qt_sizes.py` | Controls of one group have the same height and width, with a normal and a bigger font; the flat style, light and dark. |
| `t_qt_options.py` | The menu "Preview options", the speaker and its volume slider, and the lines of the group for remote cameras and videos (`grp_playback`). |
| `t_qt_navbar.py` | The bar on the left: every entry shows its tab, icons only or with names, remembered, keyboard, low window. |
| `t_language.py` | The choice of the language, how texts are found, and whether every text of the program has a translation. |
| `t_qt_language.py` | The window in Brazilian Portuguese and every other language: nothing is left in English, its width, and that presets and log stay English. |
| `t_qt_systems.py` | The modules in `systems/`: what they give to `ffrec.py`, the programs they start, the files of a package. |
| `t_qt_area.py` | Select area: the rectangle, its window with mouse and numbers, and what a real recording and the preview show, with a simulated share. |
| `t_qt_previewsync.py` | The sync of screen and camera in the live preview and in the detached windows, measured with simulated devices. |
| `t_qt_sync.py` | The sync of screen, camera and sound, measured in real recordings with simulated devices. |
| `t_qt_terminal.py` | The ffmpeg helpers do not touch the terminal (a background job that does is frozen). |
| `t_qt_window.py` | What the window does for the recording code: borders chosen by hand, background size, camera windows, errors in the log. |
| `t_qt_commands.py` | The ffmpeg commands for 76 presets are those of `commands.json`, written by the last version with the Tk window. |
| `engine/t_*.py` | Checks of the recording code, kept from the tests of the Tk window: graphs, sound, shapes, encoders, effects. |
| `t_qt_screen.py CASE` | Desktop capture: manual stop, the share ending by itself, a silent share, a killed ffmpeg (X11), the tray icon, choosing again what to share (Wayland, with a stand-in for the portal). |

## What this proves, and what it leaves open

- The tab layout lives in `.ui` files and can be changed without code.
- Tested with synthetic sources, an X server (xvfb) and stand-ins for the Wayland portal and the tray
  watcher. **Not tested here:** a real camera, a real microphone,
  VAAPI hardware encoding and a real GNOME Wayland session (they depend on your machine).
- The version is `APP_VERSION` in `../ffrec.py`; the bar on the left shows it, with a link to the project page.
