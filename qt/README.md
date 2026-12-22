# ffrec, Qt proof of concept (branch `qt-poc`)

**All the tabs** of ffrec (Preview, Video, Audio, Effects, Output, Log, Presets) and the Start/Stop bar,
drawn with Qt and built at run time from `.ui` files that you can edit in **Qt Designer**
(`ui/preview_tab.ui`, `video_tab.ui`, `audio_tab.ui`, `effects_tab.ui`, `output_tab.ui`, `log_tab.ui`,
`presets_tab.ui`, `controls_bar.ui`). **It records**, like the Tk program (`../ffrec.py`): Start and Stop with the extra
seconds, the live preview, the camera test, hardware and digital zoom, image adjustments, detached
previews, desktop capture on X11 and Wayland, the tray, two-pass, raw-then-encode, sync fixing, HLS/DASH
serving. It is a separate window that runs the real ffrec code for all of it and reads and writes the same
presets file.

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
loaded and when the window is closed, as in the Tk program. The bar at the top names the preset in use; the bar at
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
| `txt_log` | **Log tab.** The log (a `QPlainTextEdit`, required). `btn_clear` empties it. Stream keys and WHIP tokens are replaced by `****`, as in the Tk program. |
| `lst_presets` | **Presets tab.** The list of presets (a `QListWidget`; the tab cannot work without it). |
| `btn_new`, `btn_load`, `btn_rename`, `btn_clone`, `btn_delete` | **Presets tab.** Create, load, rename (in the list, also F2), clone and delete the selected preset. Load and Delete switch off by themselves when they are not allowed. |
| `cfg_cam2_on`, `cfg_cam2_dev`, `cfg_cam2_res`, `cfg_cam2_fps` (also 3 and 4) | **Video tab.** The extra cameras (kept as the JSON list `xcams`). |
| Colour buttons `cfg_box_c1`… | A `QPushButton` named after a colour setting opens the colour dialog and shows the colour. |
| Slider properties `divisor`, `format` | Add them as dynamic properties in Designer: a slider with `divisor` 100 shows value/100, `format` is a Python format for its `val_<setting>` label (`×{:.1f}`, `{:+.2f}`). |
| `host_pos1`…`host_pos4`, `host_fx_video`, `host_fx_sound` | Empty `QWidget`s that the program fills with the picture-in-picture place grids and the two effect lists. Move and resize them, keep the names. |
| `cb_ctl`, `cb_fxcam`, `cb_atest_src` | The "Controls for", "Apply to" and "Sound to test" lists, filled by the program. |
| `btn_start`, `btn_stop`, `btn_open` | **Controls bar.** Start and stop a recording, open the last video. |
| `lbl_preview`, `lbl_one_note`, `lbl_serve`, `lbl_whip`, `lbl_vcam` | Labels the program fills in (empty ones are hidden). Delete any you do not want. |

On the Presets tab the same rules as in the Tk version apply: names are unique without regard to case,
up to 255 characters; the preset in use and the last preset cannot be deleted; cloning or renaming
the preset in use first saves what is on screen. **Load** switches the other tabs to that preset
right away (the Tk program restarts instead). Double-click and right-click on a preset also work.

Everything else (group boxes, layouts, plain labels, colours in `styleSheet`, tool tips, tab order,
minimum sizes) is yours. The microphone lists (`cfg_asource`, `cfg_mic2_src`…, read again each time you open them or press
Rescan), the sound codec and bitrate lists and `cfg_stream_res` (from `STREAM_RES`) and `cfg_vcam_dev` (the
detected virtual cameras) are filled by the program.

## How it records

`ffrec.py` keeps everything that records inside the Tk class `App`. Writing it a second time would let the
two programs drift apart, so `host.py` runs the very same methods: it looks like an `App` to them.

- `host.v[...]` objects read and write the settings of the Qt tabs; the additional cameras and microphones
  and the per-camera zoom settings are mapped the same way.
- Every method of `App` that does not draw a Tk widget is borrowed on first use. The few that did draw
  (log, preview picture, refresh of the controls) are replaced in `host.py` by what the Qt tabs do.
- The Tk widgets they touch (Start, Stop, the status line, the zoom and pan sliders...) are small adapters over
  the Qt widgets of the same name in the `.ui` files; names missing from your `.ui` are ignored silently.
- `after()` is a QTimer, message boxes are Qt message boxes, the image dialog is `ui/image_dialog.ui`
  (`windows.py`), detached previews are `windows.PictureWindow`.

So a fix made in `ffrec.py` is a fix in both windows. `tests/t_qt_parity.py` builds the real Tk program and the
Qt window from the same preset and requires identical ffmpeg commands (20 presets: layouts, shapes,
background, zoom, flip, effects, extra microphones, streams, raw, two-pass...).

More names for the `.ui` files:

| Object name | What it does |
|---|---|
| `btn_start`, `btn_stop`, `btn_open`, `btn_open_more` | **Controls bar.** Start, Stop, Open video, Open folder. `lbl_state` is the status line, `lbl_saved` the last file. |
| `lbl_picture` | **Preview tab.** The live picture (any QLabel). `lbl_result` shows the verdict of the camera test and the zoom check. |
| `btn_preview`, `btn_detach`, `btn_detach_more`, `btn_test`, `btn_zcheck`, `btn_zreset`, `btn_image`, `btn_reselect` | Live preview, detach (the arrow lists each camera), camera test, Check zoom, Reset zoom, Image adjustments, Choose what to share (Wayland). |
| `cfg_zoom_mode`, `cfg_zoom_digital`, `cfg_zoom_hw`, `cfg_pan_x/y`, `cfg_hw_pan`, `cfg_hw_tilt`, `cfg_focus`, `cfg_autofocus`, `cfg_flip_h/v` | Zoom, pan, focus and flip. The digital and the hardware sliders share a place; the program shows the one in use. `lbl_pan_note`, `lbl_flip_note`, `lbl_focus_note`, `lbl_zoom_hint` are filled in. |
| `img_<control>`, `val_img_<control>`, `chk_auto_wb`, `btn_reset_all`, `btn_close` | **image_dialog.ui.** One slider per camera control (brightness... `img_white_balance_temperature`). |

While ffmpeg runs the Video tab and the sound and output settings that the Tk program locks are locked here too.
Loading a preset is refused during a recording or a test; closing the window during a recording asks first,
then stops it properly.

## Tests

```
tests/run_qt.sh                 # everything
tests/run_qt.sh tabs recording  # only these
```

It uses `.venv` by itself, activated or not. The tray case also needs `gir1.2-ayatanaappindicator3-0.1`.

runs, one after the other (needs PySide6 and ffmpeg; with `xvfb-run` it also does the last two lines):

| File | What it does |
|---|---|
| `t_qt_output.py` | The Output, Audio, Log and Presets tabs (about 156 checks). |
| `t_qt_tabs.py` | Video, Preview and Effects tabs, the bar, saving and loading, `.ui` name checks. |
| `t_qt_record.py` | **Real recordings** from the window with synthetic cameras and microphones (lavfi): one camera, extra seconds after Stop, picture-in-picture, separate files, mkv tracks, errors, live preview, camera test, hardware zoom and pan, zoom check, image dialog, detached windows, raw then encode, two passes, sync fix, silence warning, HLS web server, closing during a recording. |
| `t_qt_preview.py` | The running preview follows effects, settings and presets; closing the program closes the detached windows. |
| `t_qt_sizes.py` | Controls of one group have the same height and width, with a normal and a bigger font; the flat style, light and dark. |
| `t_qt_navbar.py` | The bar on the left: every entry shows its tab, icons only or with names, remembered, keyboard, low window. |
| `t_qt_terminal.py` | The ffmpeg helpers do not touch the terminal (a background job that does is frozen). |
| `t_qt_parity.py` | Same commands as the Tk program for 20 presets. |
| `t_qt_screen.py CASE` | Desktop capture: manual stop, the share ending by itself, a silent share, a killed ffmpeg (X11), the tray icon, choosing again what to share (Wayland, with a stand-in for the portal). |

## What this proves, and what it leaves open

- The tab layout lives in `.ui` files and can be changed without code.
- The recording logic is the Tk program's own code, so the two cannot drift apart; the commands are compared.
- Tested with synthetic sources, an X server (xvfb) and stand-ins for the Wayland portal and the tray
  watcher, the same way the Tk program is tested. **Not tested here:** a real camera, a real microphone,
  VAAPI hardware encoding and a real GNOME Wayland session (they depend on your machine).
- The version is `APP_VERSION` in `../ffrec.py`; the bar on the left shows it, with a link to the project page.
