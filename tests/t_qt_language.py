"""The window in Brazilian Portuguese: nothing that has a translation stays in English, what is saved stays in English, and the window does not
get wider. Then presets from before v1.67.0, with British spelling. Everything with simulated devices. (The texts themselves: t_language.py.)"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "qt"))
try:
    from PySide6.QtWidgets import (QAbstractButton, QApplication, QComboBox, QGroupBox, QLabel, QLineEdit, QListWidget, QMenu, QMessageBox, QTabWidget, QTreeWidget, QWidget)
except ImportError:
    print("SKIP: PySide6 is not installed")
    sys.exit(0)
import ffrec_qt as q
from PySide6.QtGui import QFontDatabase
import languages
from languages import tr

fails = []


def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  [{extra}]" if (extra and not cond) else ""))
    if not cond:
        fails.append(name)


app = QApplication.instance() or QApplication([])
core = q.load_core()
tmp = Path(tempfile.mkdtemp(prefix="ffrec_qt_language_"))
PRES = tmp / "presets.json"
q.use_presets_file(core, PRES)
core.INPUTS_FILE = str(tmp / "inputs.json")
(tmp / "clip.mp4").write_bytes(b"x")
(tmp / "song.mp3").write_bytes(b"x")
core.save_custom_inputs([{"label": "File: clip.mp4", "url": str(tmp / "clip.mp4")}, {"label": "Audio: song.mp3", "url": str(tmp / "song.mp3")}, {"label": "Network: x", "url": "rtsp://127.0.0.1:1/x"}])
core.list_cameras = lambda: [("CamA", "/dev/video0"), ("CamB", "/dev/video2"), *core.list_extra_inputs()]
core.list_screens = lambda *a, **k: [("Screen: all displays", "screen:x11:640x360+0+0")]
core.detect_modes = lambda d: {"1920x1080": [30, 15], "640x360": [30]}
core.list_microphones = lambda: [(core.DEFAULT_MIC, "default"), ("Headset", "src.usb")]
core.list_speakers = lambda: []
core.detect_caps = lambda dev, screen=False: {"hw_zoom": (0, 100, 1, 0), "hw_pan": {"pan_x": (-10, 10, 1, 0), "pan_y": None}, "hw_flip": {"flip_h": True, "flip_v": False}, "hw_af": None, "hw_focus": (0, 255, 5, 120)}
ON = {"on": True, "dev": "CamB", "res": "Auto", "fps": "Auto"}
BASE = {"device": "CamA", "folder": str(tmp), "res": "640x360", "fps": "30"}
STORE = {"P": {**BASE}, "Two": {**BASE, "xcams": json.dumps([ON]), "layout": core.LAYOUT_PIP}, "Save": {**BASE, "xcams": json.dumps([ON]), "save_sources": core.SAVE_TRACKS, "container": "mkv"},
         "Background": {**BASE, "layout": core.LAYOUT_BG, "bg_on": True, "bg_src": "Audio: song.mp3", "audio": True, "listen": True}, "Only sound 1": {**BASE, "cam1_on": False, "audio": True},
         "My screen": {**BASE, "device": "Screen: all displays"}, "File": {**BASE, "device": "File: clip.mp4", "hw": True, "capture": core.CAPTURE_MODES[1], "bg_on": True}}


def pump(seconds, until=None):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        if until is not None and until():
            return True
        time.sleep(0.005)


def make(preset, store=STORE):
    PRES.write_text(json.dumps({"current": preset, "presets": store}))
    w = q.Window(core, q.DEFAULT_UI_DIR, preset, watch=False)
    w.engine.messagebox.silent = True
    w.show()
    pump(0.1)
    return w


def texts(root):
    """Every text that this window shows, also in its lists, menus and tool tips."""
    for w in [root, *root.findChildren(QWidget)]:
        name = f"{type(w).__name__} {w.objectName()}"
        found = [w.toolTip(), w.windowTitle() if w.isWindow() else "", w.accessibleName()]
        if isinstance(w, (QLabel, QAbstractButton)):
            found.append(w.text())
        if isinstance(w, QGroupBox):
            found.append(w.title())
        if isinstance(w, QLineEdit):
            found.append(w.placeholderText())
        if isinstance(w, QComboBox):
            found += [QComboBox.itemText(w, i) for i in range(w.count())]
        if isinstance(w, QTabWidget):
            found += [w.tabText(i) for i in range(w.count())]
        if isinstance(w, QListWidget):
            found += [w.item(i).text() for i in range(w.count())]
        if isinstance(w, QTreeWidget):
            found += [it.text(c) for it in [w.headerItem(), *(w.topLevelItem(i) for i in range(w.topLevelItemCount()))] for c in range(w.columnCount())]
        if isinstance(w, QMenu):
            found += [a.text() for a in w.actions()]
        yield from ((name, x) for x in found if x)


def english(root):
    """The texts that are shown in English although they have a translation."""
    keep, languages.missing = languages.missing, None
    try:
        return sorted({f"{name}: {x}" for name, x in texts(root) if tr(x) != x})
    finally:
        languages.missing = keep


languages.use("en_US")
w = make("Background")
width = {"en_US": w.minimumSizeHint().width()}
check("1a English is what it was", w.nav.buttons["preview"].text() == "Preview" and w.preview.get("btn_preview").text() == "▶ Live preview")
w.close()

languages.use("pt_BR")
languages.missing = set()
w = make("Background")
width["pt_BR"] = w.minimumSizeHint().width()
check("1b the tabs and the buttons are in Portuguese", w.nav.buttons["preview"].text() == "Prévia" and w.controls.get("btn_start").text() == "● Iniciar gravação" and w.lbl_preset.text() == "Predefinição atual: Background",
      str([b.text() for b in w.nav.buttons.values()]))
check("1c the window does not get wider", width["pt_BR"] <= width["en_US"] + 10, str(width))
w.close()

# ------------------------------------------------------------------ 2. every tab, with other settings
for preset in STORE:
    w = make(preset)
    for tab in w.pages:
        w.show_tab(tab)
        pump(0.05)
    left = english(w)
    check(f"2 {preset}: nothing stays in English", not left, str(left[:12]))
    if preset != "P":
        w.close()

# ------------------------------------------------------------------ 3. the effects, the messages and the other windows
fx = make("Two").effects
for stack, name in ((fx.fx_video, "picture"), (fx.fx_sound, "sound")):
    left = set()
    for fid in stack.catalog:
        stack.stack = core.fx_clean(stack.catalog, [{"f": fid, "on": True, "p": {}}])
        stack.fill()
        left |= set(english(stack))
    check(f"3a every effect of the {name}", not left, str(sorted(left)[:12]))
w = make("P")
e, seen = w.engine, []
e.lbl_status.config(text="● REC  00:00:07.10  30 fps  speed 1.01x  dropped 3")
check("3b the status line", w.controls.get("lbl_state").text() == "● REC  00:00:07.10  30 fps  velocidade 1.01x  descartadas 3", w.controls.get("lbl_state").text())
e._set_result("warn", "⚠ Camera works, with warnings: 640x360 @ 30 fps\nReceived 14.9 fps · encoder speed 1.00x\nOnly 14.9 fps arrived (wanted 30). Low light makes many webcams slow down; also try a USB 3 port without a hub.")
check("3c the result of the camera test", w.preview.get("lbl_result").text().startswith("⚠ A câmera funciona, com avisos: 640x360 a 30 fps\nRecebidos 14.9 fps") and "Pouca luz" in w.preview.get("lbl_result").text(), w.preview.get("lbl_result").text())
real = QMessageBox.exec
QMessageBox.exec = lambda box: (seen.append((box.windowTitle(), box.text())), QMessageBox.Ok)[1]
e.messagebox.silent = False
e.messagebox.showwarning("Nothing to record", "No input is selected. To start a recording, select at least one of these:\n\n• one video and one audio input\n• one video input (Video tab)\n• one audio input (Audio tab)")
e.messagebox.showerror("Folder error", "[Errno 13] odd: '/x'")
QMessageBox.exec = real
e.messagebox.silent = True
check("3d messages", seen and seen[0][1].startswith("Nenhuma entrada está selecionada.") and seen[0][1].endswith("• uma entrada de áudio (aba Áudio)") and seen[1] == ("Erro na pasta", "[Errno 13] odd: '/x'"), str(seen))
core.list_ctrls = lambda dev: {"brightness": {"type": "int", "min": 0, "max": 10, "step": 1, "default": 5, "value": 5}}
e.open_image_dialog()
check("3e the image adjustments", e.img_win is not None and not english(e.img_win) and e.img_win.windowTitle() == "Ajustes de imagem", str(e.img_win and english(e.img_win)))
e.img_win.close()
e.toggle_detach()
pump(0.1)
check("3f the detached preview", e._pv_win.windowTitle() == "Prévia do ffrec" and e._pv_win.label.text() == "Prévia desligada" and w.preview.get("btn_detach").text() == "⧈ Encaixar prévia", e._pv_win.windowTitle())
e.toggle_detach()

# ------------------------------------------------------------------ 4. what is saved, and the log, stay in English
box = w.video.get("cfg_layout")
box.setCurrentIndex(core.LAYOUTS.index(core.LAYOUT_BG))
shown = QComboBox.currentText(box)
w.save_current()
saved = json.loads(PRES.read_text())["presets"]["P"]
check("4a a list shows Portuguese and saves English", shown == "Imagem de fundo" and box.currentText() == saved["layout"] == core.LAYOUT_BG, f"{shown} {saved.get('layout')}")
w.audio.get("cfg_bg_on").setChecked(True)
check("4b names of sources", w.cfg["bg_src"] == "Audio: song.mp3" and QComboBox.currentText(w.audio.get("cfg_bg_src")) == "Áudio: song.mp3", w.cfg["bg_src"])
lst = w.pages["sources"].sources()
w.show_tab("sources")
pump(0.3)
row = next(lst.topLevelItem(i) for i in range(lst.topLevelItemCount()) if lst.topLevelItem(i).text(0) == "Arquivo: clip.mp4")
check("4c the table of sources", row.text(1) == "Arquivo de vídeo", row.text(1))
check("4d a source keeps its name when it is not changed", w.pages["sources"].rename_source(str(tmp / "clip.mp4"), "Arquivo: clip.mp4") == "" and core.load_custom_inputs()[0]["label"] == "File: clip.mp4")
lst.setCurrentItem(row)
w.log_lines.clear()
w.pages["sources"].rename_source(str(tmp / "clip.mp4"), "Holiday")
check("4e the log is in English", any(x.startswith("Renamed: File: clip.mp4") for x in w.log_lines), str(w.log_lines))
known = re.compile(r"[\w.]*\d[\w.x]*|[A-Z0-9.]+( \(\w+\))?|→ .*|\S+|Cam[AB]|Headset|Scroll (Left|Right|Up|Down)|WebRTC \(WHIP\)|\W+|\d: .*|\d+ settings connected\.|Loaded .*|H\.26.*|(NVIDIA|Intel|AMD|Windows) \(.*\)|.*[/\\].*|\[Errno.*|Arquivo.*|Holiday|\(?\w+://\S*", re.S)
strange = sorted(x for x in languages.missing if not known.fullmatch(x) and x not in core.font_names() and not any(x == v or x in v for v in languages._texts.values()))
check("4f every text that came by has a translation", not strange, str(strange))
w.close()

# ------------------------------------------------------------------ 5. choosing the language
languages.use("en_US")
def picture(name, *args, **env):
    """What the program itself shows, started with these options."""
    pic = tmp / f"{name}.png"
    r = subprocess.run([sys.executable, str(ROOT / "ffrec.py"), "--presets", str(PRES), "--screenshot", str(pic), "--no-watch", "--tab", "presets", *args], capture_output=True, text=True, timeout=60,
                       env={**{k: v for k, v in os.environ.items() if not k.startswith(("LC_", "LANG"))}, "LC_CTYPE": "C.UTF-8", **env})
    return pic.read_bytes() if pic.exists() else r.stderr[-400:].encode()


if sys.platform.startswith("linux"):
    us, br, system, other = picture("us", "--lang", "en_US"), picture("br", "--lang", "pt_BR"), picture("system", LANG="pt_BR.UTF-8"), picture("other", LANG="de_DE.UTF-8")
    check("5a --lang", us[:4] == br[:4] == b"\x89PNG" and us != br, f"{us[:300]} {br[:300]}")
    check("5b the language of the system", system == br)
    check("5c English for a system in another language", other == us)

    check("5d Portuguese of Portugal is another language", picture("pt", LANG="pt_PT.UTF-8") not in (us, br))

# ------------------------------------------------------------------ 5e. the other languages
for code in languages.available():
    if code in ("en_US", "pt_BR"):
        continue
    languages.use(code)
    left = set()
    for preset in STORE:
        w = make(preset)
        if preset == "Background":
            wide = w.minimumSizeHint().width()
        for tab in w.pages:
            w.show_tab(tab)
        left |= set(english(w))
        w.close()
    check(f"5e {code}: nothing stays in English", not left, str(sorted(left)[:12]))
    check(f"5f {code}: the window does not get wider", wide <= width["en_US"] + 10, f"{wide} {width}")

# the same with other fonts: which text is the longer one differs between them
own = app.font()
for family in [n for n in ("Inter", "Liberation Sans", "Ubuntu", "Noto Sans", "Carlito", "DejaVu Sans") if n in QFontDatabase.families() and n != own.family()][:4]:
    f = app.font()
    f.setFamily(family)
    app.setFont(f)
    wide = {}
    for code in ("en_US", *(c for c in languages.available() if c != "en_US")):
        languages.use(code)
        w = make("Background")
        wide[code] = w.minimumSizeHint().width()
        tabs = {k: p.widget.minimumSizeHint().width() for k, p in w.pages.items()}
        w.close()
        check(f"5g {family}, {code}: the window does not get wider", wide[code] <= wide["en_US"] + 10, f"{wide} {tabs}")
app.setFont(own)
languages.use("en_US")

# ------------------------------------------------------------------ 6. British spelling in older presets
fxs = [{"f": "text", "on": True, "p": {"pos": "Top centre"}}, {"f": "key", "on": True, "p": {"bg": "Colour"}}, {"f": "logo", "on": True, "p": {"pos": "Centre"}}]
got = [it["p"] for it in core.fx_clean(core.VFX, fxs)]
check("6a the places of effects", got[0]["pos"] == "Top center" and got[1]["bg"] == "Color" and got[2]["pos"] == "Center", str(got))
w = make("Old", {"Old": {**BASE, "device": "Test picture: colour bars", "bg_arr": "Camera 1 in the centre (1x1)", "layout": core.LAYOUT_BG, "xcams": json.dumps([{**ON, "dev": "Test picture: colour bars"}])}})
check("6b the table of the background layout", w.cfg["bg_arr"] == "Camera 1 in the center (1x1)", w.cfg["bg_arr"])
check("6c the test picture", "color bars" in w.cfg["device"] + w.cfg["xcams"] and "colour" not in w.cfg["device"] + w.cfg["xcams"], w.cfg["device"] + w.cfg["xcams"])
british = [x for _n, x in texts(w) if re.search(r"[Cc]olour|[Cc]entre|[Gg]rey", x)]
check("6d no British spelling on screen", not british, str(british))
w.close()

print(f"\n{len(fails)} FAILED: {fails}" if fails else "\nall passed")
sys.exit(bool(fails))
