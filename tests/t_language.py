"""The languages of the window (languages/): the files are complete and correct, and every text that ffrec shows has a translation in each of them.
Texts that are missing are printed, so this is also the list for whoever translates."""
import ast
import os
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import ffrec
import languages
from systems import system_language

fails = []


def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  [{extra}]" if (extra and not cond) else ""))
    if not cond:
        fails.append(name)


# ------------------------------------------------------------------ 1. which language
for code, want in (("pt_BR", "pt_BR"), ("pt-BR", "pt_BR"), ("en_US", "en_US"), ("de_DE", "en_US"), ("pt_PT", "pt_PT"), ("pt-PT", "pt_PT"), ("pt_AO", "en_US"), ("en_GB", "en_US"), ("", "en_US"), (None, "en_US")):
    check(f"1a system language {code}: {want}", languages.choose(code) == want, languages.choose(code))
if sys.platform.startswith("linux"):
    def desktop(**env):
        r = subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, {str(ROOT)!r}); from systems import system_language; print(system_language())"],
                           capture_output=True, text=True, env={**{k: v for k, v in os.environ.items() if not k.startswith(("LC_", "LANG"))}, **env})
        return r.stdout.strip()
    for name, env, want in (("LANG", {"LANG": "pt_BR.UTF-8"}, "pt_BR"), ("dates of another country do not count", {"LANG": "en_US.UTF-8", "LC_TIME": "pt_BR.UTF-8", "LC_NUMERIC": "pt_BR.UTF-8"}, "en_US"),
                            ("the first of LANGUAGE", {"LANG": "en_US.UTF-8", "LANGUAGE": "pt_BR:pt:en"}, "pt_BR"), ("LC_ALL wins", {"LANG": "pt_BR.UTF-8", "LC_ALL": "C.UTF-8"}, "en_US"), ("nothing set", {}, "en_US")):
        check(f"1b {name}", desktop(**env) == want, desktop(**env))
check("1c this system has a language", re.fullmatch(r"[a-z]{2,3}(_\w+)*", system_language()), system_language())

# ------------------------------------------------------------------ 2. how a text is found
languages._texts, languages.current = {}, "xx"
check("2a a text without translation stays", languages.tr("Nothing here") == "Nothing here")
for code, there, want in (("pt_PT", ["qtbase_pt_BR.qm", "qtbase_es.qm"], ["qtbase_pt_BR.qm"]), ("de_DE", ["qtbase_de.qm", "qtbase_de_AT.qm"], ["qtbase_de.qm", "qtbase_de_AT.qm"]),
                          ("pt_BR", ["qtbase_pt.qm", "qtbase_pt_BR.qm"], ["qtbase_pt_BR.qm", "qtbase_pt.qm"]), ("xx_XX", ["qtbase_pt_BR.qm"], [])):
    with tempfile.TemporaryDirectory() as folder:
        for name in there:
            open(os.path.join(folder, name), "w").close()
        check(f"1d the texts of Qt itself for {code}", languages.qt_files(code, folder) == want, str(languages.qt_files(code, folder)))
languages.use("pt_PT")
brazil = re.compile(r"\b(arquivos?|tela|telas|aba|abas|usuário|salvar|salvo|você|câmeras?|controles?|compartilhar|\w+ando…|mixagem|excluir|gerenciar)\b", re.I)
wrong = [x for x in languages._texts.values() if brazil.search(x)]
check("1e Portuguese of Portugal has its own words", not wrong and languages.tr("Presets") == "Predefinições" and languages.tr("Camera {}", 2) == "Câmara 2", str(wrong[:5]))
languages.use("pt_BR")
tr = languages.tr
check("2b a whole text", tr("Preview") == "Prévia")
check("2c a name stays, what is around it is translated", tr("Camera 2 – Grid") == "Câmera 2 – Grade" and tr("Current preset: {}", "Grid") == "Predefinição atual: Grid", tr("Camera 2 – Grid"))
check("2d several sentences", tr("Its picture stands still, without sound. The video goes on from the same point.") == "A imagem fica parada, sem som. O vídeo continua do mesmo ponto.")
check("2e lines, and what ffmpeg says stays", tr("ffmpeg failed:\n[x] odd thing") == "O ffmpeg falhou:\n[x] odd thing", tr("ffmpeg failed:\n[x] odd thing"))
check("2f a sign in front", tr("⚠ The file was not found.") == "⚠ O arquivo não foi encontrado.")
check("2g braces of ffrec are not places for values", "{res}" in tr("Tokens: {res} {fps} {timestamp} {date} {time} {preset} {cam1}…{cam4} {mic1}…{mic4} — strftime codes like %Y-%m-%d also work"))
languages.use("en_US")
check("2h English stays as it is", tr("Preview") == "Preview" and tr("Current preset: {}", "a {} b") == "Current preset: a {} b")
check("2i a language without a file is English", languages.use("xx_XX") == "en_US" and languages.current == "en_US")

# ------------------------------------------------------------------ 3. every text that is shown
SHOWN = {}                                       # text (with 7 for a value) -> where


def shown(text, where):
    if re.search(r"[A-Za-z]{2}", text) and text.strip():
        SHOWN.setdefault(text.strip(), where)


for path in sorted((ROOT / "qt/ui").glob("*.ui")):
    for p in ET.parse(path).getroot().iter():
        s = p.find("string") if p.tag in ("property", "attribute") else None
        if s is not None and s.text and not s.get("notr") and p.get("name") not in ("format", "styleSheet"):
            shown(s.text, path.name)
for name in ("LAYOUTS", "SAVE_SOURCES", "BG_ARRANGEMENTS", "BG_SIZES", "CAPTURE_MODES", "RATE_MODES", "SHAPES", "BOX_STYLES", "BSIZES", "AUDIO_CHOICES"):
    for text in getattr(ffrec, name):
        shown(str(text), name)
for text, _url in ffrec.TEST_SOURCES + ffrec.FIRST_SOURCES:
    shown(text, "sources")
for text in (ffrec.ZOOM_DIGITAL, ffrec.ZOOM_CAMERA):
    shown(text, "zoom")
for name, _label in ffrec.IMAGE_CTRLS:
    shown(_label, "IMAGE_CTRLS")
for catalog, presets in ((ffrec.VFX, ffrec.VFX_PRESETS), (ffrec.AFX, ffrec.AFX_PRESETS)):
    for name in presets:
        shown(name, "presets of effects")
    for fid, spec in catalog.items():
        for text in (spec["label"], spec["group"], *spec.get("tips", {}).values(), *spec.get("note", ())[:1]):
            shown(text, fid)
        for prm in spec["params"]:
            shown(prm[2], fid)
            for text in prm[3] if prm[0] == "choice" else ():
                shown(str(text), fid)

# In the program: what these calls get, and what these functions give
CALLS = {"tr", "say", "say_test", "say_learn", "showerror", "showwarning", "showinfo", "askyesno", "askokcancel", "notify", "confirm", "show_text", "_show_placeholder",
         "_set_result", "SourceError", "ask_text", "ask_file", "ask_audio", "add_source", "PictureWindow", "run", "not_yet", "warn", "file_kinds", "setText", "picture_failed", "setToolTip", "setTitle", "setWindowTitle", "_share_lost", "RuntimeError"}
FUNCTIONS = {"save_note", "multi_note", "wrong_source", "rename_source", "bg_note", "bg_sound", "explain_error", "analyze_test", "_refresh_zoom_state", "learn_noise", "animation", "_read_animation",
             "frame_look", "_read_frame", "own_sound", "sound_label", "sound_choices", "fill_speakers", "refresh_listen", "refresh_encoding", "detach_menu_items", "view_label", "fill_detach_menu", "_open_cam_window", "targets", "mic_targets",
             "_share_alert", "_feed_worker", "_show_pan_labels", "source_status", "build_menu", "refresh_pause", "_zoom_check_worker", "on_src_delete", "_file_note", "_learn_row", "camera_label", "mic_label",
             "_screen_controls_off", "_out_plan", "container_fix", "audio_record", "audio_apply", "check_zoom", "wait", "_bad_pictures", "refresh"}
NOT_CALLS = {"log", "_log", "LogLine", "enable", "get", "search", "match", "fullmatch", "findall", "sub", "setStyleSheet", "startswith", "endswith", "need", "getattr", "hasattr", "_warn_log", "put_setting", "Popen", "split",
             "removeprefix", "print", "replace", "read", "find_file", "which", "say_key", "query", "set_value"}
TECHNICAL = re.compile(r"[a-z_0-9]+|[\w.]+=.*|-\S+.*|[A-Z][a-zA-Z]+[A-Z]\w*|\S*[/\\\[\]=<>]\S*|.*\{_n\(.*|[A-Z0-9_]+", re.S)


def literal(n):
    if isinstance(n, ast.Constant) and isinstance(n.value, str):
        return n.value
    if isinstance(n, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else "7" for v in n.values)
    if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
        a, b = literal(n.left), literal(n.right)
        return a + b if a is not None and b is not None else None
    return None


def called(n):
    return n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")


def walk(n, where, take, inside=""):
    if isinstance(n, (ast.FunctionDef, ast.Lambda)):
        name = getattr(n, "name", inside)
        body = n.body if isinstance(n.body, list) else [n.body]
        if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
            body = body[1:]
        for x in body:
            walk(x, where, take or name in FUNCTIONS, name)
        return
    if isinstance(n, ast.Call):
        name = called(n)
        if name == "get" and take and isinstance(n.func.value, ast.Dict):
            walk(n.func.value, where, take, inside)
        if name in NOT_CALLS:
            return
        text = name in CALLS
        for x in [n.func, *n.args]:
            walk(x, where, take or text and x is not n.func, inside)
        for k in n.keywords:
            walk(k.value, where, take or text or k.arg == "text" and name in ("config", "configure"), inside)
        return
    if take:
        t = literal(n)
        if t is not None:
            if not TECHNICAL.fullmatch(t.strip()):
                shown(t, f"{where}:{n.lineno} {inside}")
            return
    if isinstance(n, (ast.Compare, ast.Subscript)):          # (a value that is looked at, not shown)
        return
    for x in ast.iter_child_nodes(n):
        walk(x, where, take, inside)


for path in [ROOT / "ffrec.py", *sorted((ROOT / "qt").glob("*.py")), *sorted((ROOT / "systems").glob("*.py"))]:
    if path.parent.name == "systems":            # (there, only what it raises is shown)
        FUNCTIONS, CALLS = set(), {"RuntimeError"}
    walk(ast.parse(path.read_text(encoding="utf-8")), path.name, False)
# Texts that are put together, as they are shown. PARTS are the pieces of them that the search finds.
for text in ("No background audio is chosen.", "No background video is chosen.", "The background audio was not found.", "The background video was not found.", "The background audio has no sound.",
             "The background video has no sound.", "No file is chosen.", "The file has no sound.", "Background audio –", "Received 7 fps · encoder speed 7x", "✔ Camera works: 7 @ 7 fps", "⚠ Camera works, with warnings: 7 @ 7 fps", "Could not record: 7", "The effects failed: 7",
             "The silence could not be examined: 7", "Attach camera 7", "Detach camera 7", "Saved: 7", "Saved: 7  (sync 7 ms)", "● REC  stopping in 7s…", "● REC  stopping in 7s (+7 s for the encoder)…",
             "● REC  the encoder is catching up…", "● REC  7  7 fps  speed 7  dropped 7", "● REC  7  7 fps  speed 7", "● REC  7  speed 7", "Not used: one encode needs an mp4 or mkv file", "Open: 7", "Applied: nothing.",
             "No camera or screen is in use: only sound is recorded, in a .m4a file. Choose the microphones, the sound codec and the bitrate on the Audio tab.", "Encoding with 7 (CPU).", "Encoding with 7 (GPU).",
             "The graphics card cannot encode 7 here: the CPU does it.", "The 7 hardware cannot encode 7 here: the CPU does it.", "Only an area is captured: 7x7 at 7, 7.", "It is used by: 7.", "It is used by: 7 and more.",
             "The camera test is not available here.", "Permission denied error", "Microphone 7 – 7", "Background audio – 7", "Mic 7: 7", "Auto (7)", "7 (original)", "File: 7", "Audio: 7", "Network: 7", "Camera: 7",
             "Desktop recording stopped", "Recording", "■  Stop recording", "Show ffrec window", "ffrec is recording", "No preview: ffrec was hidden when the recording started", "Waiting for screen sharing permission…",
             "System default microphone", "Screen: all displays", "Screen: display 7", "Screen (Wayland, PipeWire)", "Screen: 7 (XWayland, may be black)", "Rescan", "Whole video (the complete layout)", "Everything recorded (final mix)",
             "Videos (*.mp4)", "Settings of the selected effect", "Remove", "▲ Up", "▼ Down", "Reset values", "Clear all", "Presets", "Add", "Sound of the background video",
             "center", "7% left", "7% right", "7% top", "7% bottom", "n/a", "Free", "9:16 (vertical)", "7 (not installed)", "7 (volume 7%)", "Screen", "Screen: 7", "Automatic", "No background (black)", "Same as recording",
             *(x + " error" for x in ("Unknown host", "Connection refused", "Network unreachable", "Unknown protocol", "Not a video", "Not a sound", "No sound", "No video", "File not found", "Not a file")), "OK", "Final mix"):
    shown(text, "put together")
PARTS = re.compile("|".join((r"background video", r"No 7 is chosen\.", r"The 7 (was not found|has no sound)\.", r"va display", r"device creation failed", r"no usable encoding", r".*· encoder speed 7x", r"7(: 7)? @ 7 fps",
                             r"(Could not record|The effects failed|The silence could not be examined|Saved|Not used|Open|Applied|It is used by):", r"RMS peak dB", r"Attach|Detach|camera 7", r"(7: )?7 is not used\. 7", r"\(sync 7 ms\)",
                             r"(REC  )?stopping in 7s7…", r".*only sound is recorded, in a \.", r"(file\. )?Choose the microphones, .*", r"Encoding with 7 \(7\)\.", r"The graphics card|The 7 hardware|(cannot encode 7 here: )?the CPU does it\.",
                             r"Only an area is captured: 7\.", r"and more", r"url:", r"!disabled", r"[\w.]*\.(png|wav|pgm)", r"\.pgm|pipe:1|libvpx-vp9|gst-inspect-1\.0", r"#\w+", r"tmp|quiet")))
tabs = re.findall(r'\("\w+", "([\w ]+)", "\w+\.ui"\)', (ROOT / "qt/ffrec_qt.py").read_text(encoding="utf-8"))
for n in ast.parse((ROOT / "systems/windows.py").read_text(encoding="utf-8")).body:          # what Windows says is also looked at on Linux
    if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") in ("INSTALL_FFMPEG", "KNOWN_ERRORS"):
        value = ast.literal_eval(n.value)
        for text in [value] if isinstance(value, str) else [x[1] for x in value]:
            shown(text, "windows.py")
for text in (ffrec.INSTALL_FFMPEG, *(x[1] for x in ffrec.KNOWN_ERRORS), *tabs):
    shown(text, "ffrec")
check("3a the program was searched", len(SHOWN) > 700, str(len(SHOWN)))

# the same in every language, or not for a person
SAME = {"H.264", "AAC", "HDMI", "VAAPI", "tray", "ffrec", "Reload .ui", "WebRTC (WHIP)", "Opus", "no settings page", "cannot open 7", "the .ui file could not be read"}
for code in languages.available()[1:]:
    try:
        texts = languages.read(code)
    except ValueError as e:
        check(f"3b {code}: the file can be read", False, str(e))
        continue
    check(f"3b {code}: the file can be read", len(texts) > 100)
    wrong = [k for k, v in texts.items() if sorted(re.findall(r"\{\*?\}", k)) != sorted(re.findall(r"\{\*?\}", v)) and
             sorted(re.findall(r"\{(\d)\}", v)) != [str(i + 1) for i in range(len(re.findall(r"\{\*?\}", k)))]]
    check(f"3c {code}: every translation has the {{}} of its text", not wrong, str(wrong))
    wrong = [k for k, v in texts.items() if re.findall(r"\{\w+\}|\\n", k) != re.findall(r"\{\w+\}|\\n", v) and not re.search(r"\{\d\}", v)]
    check(f"3d {code}: and the names between braces", not wrong, str(wrong))
    languages.use(code)
    lost = []
    for text, where in SHOWN.items():
        languages.missing = set()
        languages.tr(text)
        for part in languages.missing - SAME:
            if not TECHNICAL.fullmatch(part) and not (PARTS.fullmatch(part) and where != "put together"):
                lost.append(f"{where}: {part}")
    languages.missing = None
    if lost:
        print("     no translation:", *lost, sep="\n     ")
    check(f"3e {code}: every text that is shown has a translation", not lost, f"{len(lost)}, listed above")
    languages.use("en_US")

print(f"\n{len(fails)} FAILED: {fails}" if fails else "\nall passed")
sys.exit(bool(fails))
