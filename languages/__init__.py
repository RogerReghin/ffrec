"""The languages of the window. ffrec is written in US English; every other language is one file in this folder, named after its code,
such as pt_BR.po. To add a language, copy that file and translate it: README.md in this folder says how.

Only what is shown is translated: tr(text) gives the text to show for an English one. The settings, the presets, the log and the names in
the recordings stay in English, so a preset works in every language."""
import functools
import json
import os
import re

FOLDER = os.path.dirname(os.path.abspath(__file__))
ENGLISH = "en_US"
current = ENGLISH
_texts, _patterns = {}, []
missing = None                                   # a set here collects the texts that have no translation (for the tests)


def available():
    """The codes of all languages, English first."""
    return [ENGLISH] + sorted(f[:-3] for f in os.listdir(FOLDER) if f.endswith(".po"))


def read(code):
    """{English: translation} of a language. ValueError: the file has a mistake, with the number of the line."""
    out, pair, part, fuzzy = {}, {"msgid": "", "msgstr": ""}, None, False

    def keep():
        if pair["msgid"] and pair["msgstr"] and not fuzzy:
            out[pair["msgid"]] = pair["msgstr"]
    with open(os.path.join(FOLDER, code + ".po"), encoding="utf-8-sig") as f:
        for n, line in enumerate(f, 1):
            line = line.strip()
            if line.startswith("#,") and "fuzzy" in line:        # (the editor is not sure about it)
                keep()
                pair, part, fuzzy = {"msgid": "", "msgstr": ""}, None, True
                continue
            if not line or line.startswith("#"):
                continue
            m = re.fullmatch(r'(?:(msgid|msgstr)\s+)?(".*")', line)
            try:
                text = json.loads(m.group(2)) if m else None
            except ValueError:
                text = None
            if text is None or not (m.group(1) or part):
                raise ValueError(f"{code}.po, line {n}: {line}")
            if m.group(1) == "msgid":
                if part == "msgstr":
                    keep()
                    pair, fuzzy = {"msgid": "", "msgstr": ""}, False
            part = m.group(1) or part
            pair[part] += text
    keep()
    return out


def choose(code):
    """The language to use for the one of the system: its own file, or English."""
    code = str(code or "").replace("-", "_")
    return next((c for c in (code, code.split("_")[0]) if c in available()), ENGLISH)


def qt_files(code, folder):
    """The files with the texts of Qt itself (buttons, choosing a file) for a language, the best first: Qt does not have every one. For
    Portuguese of Portugal it is the one of Brazil, which is closer than English."""
    short = code.split("_")[0]
    there = sorted(f for f in os.listdir(folder) if re.fullmatch(rf"qtbase_{short}(_\w+)?\.qm", f)) if os.path.isdir(folder) else []
    return sorted(there, key=lambda f: (f != f"qtbase_{code}.qm", f != f"qtbase_{short}.qm"))


def use(code):
    """Show ffrec in this language from now on. Returns the one that is used: English when there is no good file for it."""
    global current, _texts, _patterns
    current, _texts, _patterns = choose(code), {}, []
    if current != ENGLISH:
        try:
            _texts = read(current)
        except (OSError, ValueError):
            current = ENGLISH
    _patterns = [(re.compile(_expression(k)), re.findall(r"\{\*?\}", k), v) for k, v in _texts.items() if re.search(r"\{\*?\}", k)]
    _patterns.sort(key=lambda x: -len(re.sub(r"\(\.\+\?\)", "", x[0].pattern)))        # the one that says most comes first
    _find.cache_clear()
    return current


def _expression(text):
    return "".join("(.+?)" if p in ("{}", "{*}") else re.escape(p) for p in re.split(r"(\{\*?\})", text))


def _fill(text, values):
    """The values in the places of {} and {*}, in their order; {1} {2}... in a translation puts them in another order."""
    values = list(values)
    if re.search(r"\{\d\}", text):
        return re.sub(r"\{(\d)\}", lambda m: values[int(m.group(1)) - 1], text)
    return re.sub(r"\{\*?\}", lambda _m: values.pop(0), text)


@functools.lru_cache(maxsize=4096)
def _find(text):
    """The translation of a whole text, or None."""
    if text in _texts:
        return _texts[text]
    for form, places, translation in _patterns:
        m = form.fullmatch(text)
        if m:
            return _fill(translation, (tr(x) if p == "{*}" else x for p, x in zip(places, m.groups())))
    return None


def _sentences(text):
    """A text of several sentences, each translated by itself: the most that is known at once."""
    parts = re.split(r"((?<=[.!?:…])\s+)", text)
    for n in range(len(parts) - 2, 0, -2):
        got = _find("".join(parts[:n]))
        if got is not None:
            return got + parts[n] + tr("".join(parts[n + 1:]))
    if len(parts) > 1:                           # the first one is not known: it stays, the others may be
        rest = "".join(parts[2:])
        new = tr(rest)
        if new != rest:
            return parts[0] + parts[1] + new
    return None


def tr(text, *values):
    """The text to show for this English one, in the language in use. The places {} of the text take `values`, which stay as they are."""
    text = str(text)
    if current == ENGLISH:
        return _fill(text, map(str, values)) if values else text
    if values:
        return _fill(_texts.get(text, text), map(str, values))
    before, body, after = re.fullmatch(r"(\s*)(.*?)(\s*)", text, re.S).groups()
    if not re.search(r"[A-Za-z]", body):
        return text
    got = _find(body)
    if got is None and "\n" in body:
        got = "\n".join(tr(line) for line in body.split("\n"))
    elif got is None:
        m = re.fullmatch(r"([⚠✖✔▶■●•✕]\s*)(.+)", body)
        got = m.group(1) + tr(m.group(2)) if m else _sentences(body)
    if got is None:
        if missing is not None:
            missing.add(body)
        return text
    return before + got + after
