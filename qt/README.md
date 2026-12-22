# ffrec, Qt proof of concept (branch `qt-poc`)

The **Audio**, **Output**, **Log** and **Presets** tabs of ffrec drawn with Qt, built at run time from
`.ui` files that you can edit in **Qt Designer** (`ui/audio_tab.ui`, `ui/output_tab.ui`,
`ui/log_tab.ui`, `ui/presets_tab.ui`). The Tk program (`../ffrec.py`) is not changed and keeps working; this is a
separate window that uses the real ffrec code for the logic (file names, the output plan, muxer
checks, presets) and reads and writes the same presets file.

## Run it

```
pip install -r qt/requirements.txt        # PySide6 (Qt for Python)
python3 qt/ffrec_qt.py                    # your real presets (~/.config/ffrec/presets.json)
python3 qt/ffrec_qt.py --presets /tmp/try.json   # or a copy, to play safely
```

Nothing is written until you press **Save to preset**; it then updates only the settings that are on
the Audio and Output tabs, in the current preset, in one write. **Revert** goes back to the saved values.

## Edit the layout yourself

```
pyside6-designer qt/ui/audio_tab.ui       # (or any other .ui file) or the Qt Designer of your distribution (qttools5-dev-tools / qt6-tools)
```

Keep `ffrec_qt.py` running while you edit: every time you save a `.ui` file in Designer that tab
rebuilds itself and keeps the values you have typed. Anything wrong in the file (a mistyped name, a
button with no code) is listed in the line at the bottom of the window.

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
| `lbl_preview`, `lbl_one_note`, `lbl_serve`, `lbl_whip`, `lbl_vcam` | Labels the program fills in (empty ones are hidden). Delete any you do not want. |

On the Presets tab the same rules as in the Tk version apply: names are unique without regard to case,
up to 255 characters; the preset in use and the last preset cannot be deleted; cloning or renaming
the preset in use first saves what is on screen. **Load** switches the other tabs to that preset
right away (the Tk program restarts instead). Double-click and right-click on a preset also work.

Everything else (group boxes, layouts, plain labels, colours in `styleSheet`, tool tips, tab order,
minimum sizes) is yours. The microphone lists (`cfg_asource`, `cfg_mic2_src`…, read again each time you open them or press
Rescan), the sound codec and bitrate lists and `cfg_stream_res` (from `STREAM_RES`) and `cfg_vcam_dev` (the
detected virtual cameras) are filled by the program.

## Tests

```
tests/run_qt.sh        # 156 checks, no screen needed (Qt "offscreen")
```

## What this proves, and what it leaves open

- The tab layout can live in a `.ui` file and be changed without code.
- The existing logic is reused unchanged, so the Tk and Qt versions cannot drift apart on it.
- Not done yet: the other tabs (Video, Effects, Preview), the recording buttons, the preview, a window that shares one
  process with the recording code. Qt and Tk cannot share one window, so going further means moving
  the program tab by tab (and splitting the logic out of the Tk window class first).
- The look is Qt's "Fusion" style, not the flat ttk look of the Tk version.
