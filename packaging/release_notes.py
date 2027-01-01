#!/usr/bin/env python3
"""The part of CHANGELOG.md for a release. Run: release_notes.py <version> [the version released before]
Prints every version after the older one, or only the new one. It fails when the new version is not in the file."""
import re
import sys
from pathlib import Path

new, old = sys.argv[1], (sys.argv[2:] or [""])[0]
number = lambda name: tuple(int(x) for x in re.findall(r"\d+", name))
parts = re.split(r"^## (?=v)", (Path(__file__).resolve().parent.parent / "CHANGELOG.md").read_text(encoding="utf-8"), flags=re.M)[1:]
notes = {p.split()[0]: p.partition("\n")[2].strip() for p in parts}
if not notes.get(new):
    sys.exit(f"CHANGELOG.md says nothing about {new}")
if old:                                          # (the notes of a release: which file is for whom)
    print(f"""| Your computer | File |
|---|---|
| Linux | `ffrec.{new}.appimage`: allow it to run as a program, then double-click it |
| Linux, to stream with WHIP | `ffrec.{new}-ffmpeg8.appimage` |
| Windows 10 or 11 | `ffrec.{new}.windows.zip`: right-click it, *Extract All*, then start `ffrec.exe` in the new folder |
| Windows, to stream with WHIP | `ffrec.{new}-ffmpeg8.windows.zip` |

Windows may say "Windows protected your PC", because the program is not signed: *More info*, then *Run anyway*.
""")
chosen = [v for v in notes if v == new or old and number(old) < number(v) < number(new)]
print("\n\n".join((f"## {v}\n" if len(chosen) > 1 else "") + notes[v] for v in chosen))
