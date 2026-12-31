# The languages of ffrec

ffrec is written in US English. Every other language is one text file in this folder: `pt_BR.po` is Brazilian Portuguese and `pt_PT.po`
is European Portuguese.
ffrec starts in the language of the system when there is a file for it, and in US English when there is none.

## Add a language

1. Copy `pt_BR.po` and name the copy after the language: `de_DE.po` for German of Germany, or `de.po` for German of every country.
2. Change the first line and `"Language: pt_BR\n"` in it.
3. Translate the `msgstr` lines. Leave the `msgid` lines as they are: ffrec finds the texts by them.
4. Look at it: `.venv/bin/python qt/ffrec_qt.py --presets /tmp/try.json --lang de_DE`
5. Run the tests: `tests/run_qt.sh language languagewindow`. The first one names every text that has no translation yet and every one
   whose `{}` do not fit.

No program code has to be changed, and the packages take the new file by themselves. A text editor is enough (save as UTF-8). Editors for `.po`
files, such as [Poedit](https://poedit.net), work too.

You can stop in the middle: a text without a translation (`msgstr ""`) is shown in English.

## The places in braces

```
msgid "Camera {}"
msgstr "Câmera {}"
```

| In the text | What ffrec puts there |
|---|---|
| `{}` | A name, a number, a file: as it is |
| `{*}` | Another text of ffrec, translated |
| `{1}`, `{2}`... | Only in the translation, when your language needs another order: the first place, the second place... |

A translation needs the same places as the English text.

`\n` is a new line and `\"` a quotation mark. Spaces at the beginning and the end do not matter.

## Good to know

- Keep the texts short, above all the names of the tabs and the labels beside a field: long ones make the window wider.
- The log, the names of files and tracks, and the command line stay in English. So do the settings in the presets file: a preset works in
  every language.
- The buttons and windows that Qt brings (*Cancel*, choosing a file) are translated by Qt, for the languages that it knows. When it does not
  have yours, it uses the same language of another country: European Portuguese gets the Brazilian texts of Qt.

## For new texts in the program

- A text in a `.ui` file is translated by itself. A text in the code needs `tr("...")` where it goes to the screen, with the values
  apart: `tr("Camera {}", n)`.
- Add it to every `.po` file. The test `language` fails until it is there.
