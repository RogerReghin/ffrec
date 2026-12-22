# ffrec, Qt proof of concept (branch `qt-poc`)

The **Output** tab of ffrec drawn with Qt, built at run time from a `.ui` file that you can edit
in **Qt Designer**. The Tk program (`../ffrec.py`) is not changed and keeps working; this is a
separate window that uses the real ffrec code for the logic (file names, the output plan, muxer
checks, presets) and reads and writes the same presets file.

## Run it

```
pip install -r qt/requirements.txt        # PySide6 (Qt for Python)
python3 qt/ffrec_qt.py                    # your real presets (~/.config/ffrec/presets.json)
python3 qt/ffrec_qt.py --presets /tmp/try.json   # or a copy, to play safely
```

Nothing is written until you press **Save to preset**; it then updates only the settings that are on
the tab, in the current preset. **Revert** goes back to the saved values.

## Edit the layout yourself

```
pyside6-designer qt/ui/output_tab.ui      # or the Qt Designer of your distribution (qttools5-dev-tools / qt6-tools)
```

Keep `ffrec_qt.py` running while you edit: every time you save the `.ui` file in Designer the window
rebuilds itself and keeps the values you have typed. Anything wrong in the file (a mistyped name, a
button with no code) is listed in the line at the bottom of the window.

Move, resize, rename the text of, add or delete widgets freely. Only the **object names** matter:

| Object name | What it does |
|---|---|
| `cfg_<setting>` | A line edit, check box, spin box or combo box named after a setting of ffrec (a key of `DEFAULTS` in `ffrec.py`, e.g. `cfg_stop_delay`, `cfg_two_pass`) shows that setting and saves it. **A new one needs no code.** |
| `btn_<name>` | A button that calls `on_<name>()` in `OutputPage`: `btn_browse`, `btn_pick_hls`, `btn_pick_dash`, `btn_rescan`. |
| `chk_showkey` | The "Show" box of the stream key. |
| `lbl_preview`, `lbl_one_note`, `lbl_serve`, `lbl_whip`, `lbl_vcam` | Labels the program fills in (empty ones are hidden). Delete any you do not want. |

Everything else (group boxes, layouts, plain labels, colours in `styleSheet`, tool tips, tab order,
minimum sizes) is yours. The lists in `cfg_stream_res` (from `STREAM_RES`) and `cfg_vcam_dev` (the
detected virtual cameras) are filled by the program.

## Tests

```
tests/run_qt.sh        # 55 checks, no screen needed (Qt "offscreen")
```

## What this proves, and what it leaves open

- The tab layout can live in a `.ui` file and be changed without code.
- The existing logic is reused unchanged, so the Tk and Qt versions cannot drift apart on it.
- Not done yet: the other tabs, the recording buttons, the preview, a window that shares one
  process with the recording code. Qt and Tk cannot share one window, so going further means moving
  the program tab by tab (and splitting the logic out of the Tk window class first).
- The look is Qt's "Fusion" style, not the flat ttk look of the Tk version.
