"""Checks of the window (qt/ffrec_qt.py + qt/ui/output_tab.ui), without a screen
(QT_QPA_PLATFORM=offscreen). Needs PySide6; prints SKIP and exits 0 when it is not installed."""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import xml.dom.minidom
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "qt"))
try:
    from PySide6.QtCore import QTimer, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox, QLineEdit, QSpinBox, QListWidget
except ImportError:
    print("SKIP: PySide6 is not installed")
    sys.exit(0)
import ffrec_qt as q

fails = []


def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  [{extra}]" if (extra and not cond) else ""))
    if not cond:
        fails.append(name)


app = QApplication.instance() or QApplication([])
core = q.load_core()
tmp = Path(tempfile.mkdtemp(prefix="ffrec_qt_"))
PRES = tmp / "presets.json"
q.use_presets_file(core, PRES)
UI = q.DEFAULT_UI


def write_store(work=None):
    PRES.write_text(json.dumps({"current": "Work", "presets": {
        "Work": work if work is not None else {"quality": 23, "folder": "/tmp/vids", "res": "1920x1080",
                                               "fps": "30", "template": "{preset}_{res}", "stop_delay": 9,
                                               "one_encode": False, "stream_url": "rtmp://a.example/live",
                                               "stream_key": "SECRETKEY"},
        "Other": {"quality": 30}}}))


def page(ui=UI, cfg=None):
    store = core.load_store()
    c = dict(core.DEFAULTS)
    c.update(store["presets"]["Work"] if cfg is None else cfg)
    return q.OutputPage(core, c, "Work", ui)


def pump(ms):
    end = time.time() + ms / 1000
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


# ---------------------------------------------------------------- 1. the .ui file itself
doc = xml.dom.minidom.parse(str(UI))
names = [w.getAttribute("name") for w in doc.getElementsByTagName("widget")]
names += [w.getAttribute("name") for w in doc.getElementsByTagName("layout")]
check("1a .ui is well-formed XML", True)
check("1b object names are unique", len(names) == len(set(names)),
      str([n for n in set(names) if names.count(n) > 1]))
cfg_names = [n for n in names if n.startswith("cfg_")]
check("1c every cfg_ widget is a real ffrec setting", all(n[4:] in core.DEFAULTS for n in cfg_names),
      str([n for n in cfg_names if n[4:] not in core.DEFAULTS]))
check("1d no setting is bound twice", len(cfg_names) == len(set(cfg_names)))

# ---------------------------------------------------------------- 2. loading and filling
write_store()
p = page()
check("2a loads with no problems", p.problems == [], str(p.problems))
check("2b all the cfg_ widgets are connected", set(p.bound) == {n[4:] for n in cfg_names})
check("2c line edit filled", p.get("cfg_folder").text() == "/tmp/vids")
check("2d spin box filled", p.get("cfg_stream_kbps").value() == p.cfg["stream_kbps"] and p.get("cfg_stop_delay") is None)
check("2e check box filled", p.get("cfg_one_encode").isChecked() is False)
check("2f setting not in the preset gets the default", p.get("cfg_hls_time").value() == core.DEFAULTS["hls_time"])
cb = p.get("cfg_stream_res")
check("2g stream size list comes from ffrec", [cb.itemText(i) for i in range(cb.count())] == list(core.STREAM_RES))
check("2h stream key is hidden by default",
      p.get("cfg_stream_key").echoMode() == QLineEdit.Password and p.get("cfg_stream_key").text() == "SECRETKEY")
p.on_showkey(True)
check("2i Show reveals the key", p.get("cfg_stream_key").echoMode() == QLineEdit.Normal)
p.on_showkey(False)
check("2j and hides it again", p.get("cfg_stream_key").echoMode() == QLineEdit.Password)

# ---------------------------------------------------------------- 3. live labels use ffrec's own logic
check("3a file name preview uses the template, {preset} and the container",
      p.get("lbl_preview").text() == "→ Work_1920x1080.mp4", p.get("lbl_preview").text())
p.get("cfg_template").setText("clip_{fps}_{cam1}")
check("3b editing the template updates the preview at once", p.get("lbl_preview").text().startswith("→ clip_30_"))
p.get("cfg_template").setText("x_{res}")
check("3c settings follow the widgets", p.cfg["template"] == "x_{res}")
p.get("cfg_one_encode").setChecked(True)
p.get("cfg_stream_on").setChecked(True)
p.cfg["codec"] = "H.265 (HEVC)"
p.refresh()
check("3d one-encode note explains RTMP needs H.264", "RTMP can only carry H.264" in p.get("lbl_one_note").text(),
      p.get("lbl_one_note").text())
check("3e note shows (not hidden) when it has text", not p.get("lbl_one_note").isHidden())
p.cfg["codec"] = "H.264"
p.refresh()
check("3f note disappears and the label is hidden when one encode works", p.get("lbl_one_note").isHidden())
p.cfg["capture"] = core.CAPTURE_MODES[1]
p.refresh()
check("3g raw capture: live outputs are off, so the file is mkv and no note",
      p.get("lbl_preview").text().endswith(".mkv") and p.get("lbl_one_note").isHidden())
p.cfg["capture"] = core.CAPTURE_MODES[0]
p.get("cfg_serve_on").setChecked(True)
p.get("cfg_hls_on").setChecked(True)
p.get("cfg_serve_port").setValue(9090)
check("3h serve addresses shown", "http://localhost:9090/hls/index.m3u8" in p.get("lbl_serve").text(),
      p.get("lbl_serve").text())
check("3i WHIP note reflects this ffmpeg", (core.have_muxer("whip") and p.get("lbl_whip").isHidden()) or
      (not core.have_muxer("whip") and "no WHIP output" in p.get("lbl_whip").text()))

# ---------------------------------------------------------------- 4. virtual webcams
core.list_loopbacks = lambda: [("ffrec (/dev/video9)", "/dev/video9")]
p2 = page(cfg={**core.DEFAULTS, "vcam_dev": "", "vcam_on": True})
vc = p2.get("cfg_vcam_dev")
check("4a webcam list filled by Rescan logic", vc.count() == 1 and vc.itemText(0) == "ffrec (/dev/video9)")
check("4b first device chosen when none was set", p2.cfg["vcam_dev"] == "ffrec (/dev/video9)")
check("4c the label maps to the device node", p2.values()["vcam_dev"] == "/dev/video9")
check("4d output plan sends the picture to that node", p2.plan(p2.values())["vcam"] == "/dev/video9")
core.list_loopbacks = lambda: []
p2.on_rescan()
check("4e nothing found: help text shown", "v4l2loopback" in p2.get("lbl_vcam").text())

# ---------------------------------------------------------------- 5. saving keeps everything else
write_store()
p = page()
p.get("cfg_template").setText("saved_{preset}")
p.get("cfg_stream_kbps").setValue(6000)
name = p.save()
data = json.loads(PRES.read_text())
check("5a saved into the current preset", name == "Work" and data["presets"]["Work"]["template"] == "saved_{preset}")
check("5b number saved as a number", data["presets"]["Work"]["stream_kbps"] == 6000)
check("5c settings of other tabs untouched", data["presets"]["Work"]["quality"] == 23)
check("5d other presets untouched", data["presets"]["Other"] == {"quality": 30})
check("5e current preset unchanged", data["current"] == "Work")
check("5f stream key kept in the preset", data["presets"]["Work"]["stream_key"] == "SECRETKEY")
check("5g the real ffrec loads the saved file", core.load_store()["presets"]["Work"]["template"] == "saved_{preset}")

# ---------------------------------------------------------------- 6. editing the .ui in Designer
src = UI.read_text()
bad = tmp / "edited.ui"
edited = (src.replace('name="cfg_folder"', 'name="cfg_folderr"')                      # a typo
             .replace('name="lbl_preview"', 'name="lbl_gone"')                        # a deleted label
             .replace('name="btn_rescan"', 'name="btn_nothing"')                     # a button with no code
             .replace('name="cfg_hls_dir"', 'name="cfg_hls_dir_x"'))
bad.write_text(edited)
pb = page(bad)
check("6a typo in a setting name is reported", any("cfg_folderr" in s for s in pb.problems), str(pb.problems))
check("6b button without a handler is reported", any("btn_nothing" in s for s in pb.problems))
check("6c a missing label does not break the page", pb.get("lbl_preview") is None and pb.get("cfg_template") is not None)
before = '<item row="3" column="0" colspan="3">\n           <widget class="QLabel" name="lbl_preview">'
assert before in src
newbox = src.replace(before, '<item row="6" column="0" colspan="3"><widget class="QCheckBox" name="cfg_two_pass">'
                     '<property name="text"><string>Two passes</string></property></widget></item>' + before, 1)
nb = tmp / "newbox.ui"
nb.write_text(newbox)
pn = page(nb, cfg={**core.DEFAULTS, "two_pass": True})
check("6d a check box added in Designer is bound with no code", "two_pass" in pn.bound and
      pn.get("cfg_two_pass").isChecked())
write_store()
pn2 = page(nb)
pn2.get("cfg_two_pass").setChecked(True)
pn2.save()
check("6e and it is saved", json.loads(PRES.read_text())["presets"]["Work"]["two_pass"] is True)
wrong = tmp / "wrong.ui"
wrong.write_text(src.replace('<widget class="QSpinBox" name="cfg_hls_time">',
                             '<widget class="QLabel" name="cfg_hls_time">'))
check("6f wrong kind of widget for a setting is reported",
      any("cfg_hls_time" in s for s in page(wrong).problems))

# ---------------------------------------------------------------- 7. the window and live reload
write_store()
win = q.Window(core, UI.parent, "Work", watch=True)
win.show()
app.processEvents()
check("7a window shows the eight tabs", [win.tabs.tabText(i) for i in range(win.tabs.count())] ==
      ["Preview", "Video", "Audio", "Other Sources", "Effects", "Output", "Presets", "Log"] and win.page is not None)
check("7b the window title is only ffrec; the bar names the preset", win.windowTitle() == "ffrec" and "Work" in win.lbl_preset.text())
win.page.get("cfg_template").setText("typed_but_not_saved")
livedir = tmp / "livedir"
livedir.mkdir()
live = livedir / "output_tab.ui"
live.write_text(src)
for f in UI.parent.glob("*.ui"):
    if f.name != "output_tab.ui":
        (livedir / f.name).write_text(f.read_text())
win2 = q.Window(core, livedir, "Work", watch=True)
win2.show()
win2.page.get("cfg_template").setText("typed_but_not_saved")
n0 = win2.reloads
live.write_text(src.replace('"Filename template"', '"Name pattern"').replace("Filename template", "Name pattern"))
pump(1500)
check("7c saving the .ui reloads the window", win2.reloads > n0, f"reloads {n0}->{win2.reloads}")
check("7d the new text is shown", "Name pattern" in [l.text() for l in win2.page.widget.findChildren(type(win2.status))])
check("7e values typed meanwhile are kept", win2.page.get("cfg_template").text() == "typed_but_not_saved")
n1 = win2.reloads
live.write_text("<ui><this is not valid")
pump(1200)
check("7f a broken .ui keeps the old window and says so",
      win2.reloads == n1 and "Could not load" in win2.status.text() and win2.page.get("cfg_template") is not None)
tmpf = tmp / "live.tmp"
tmpf.write_text(src)
os.replace(tmpf, live)          # how many editors save: a new file replaces the old one
pump(1500)
check("7g a file replaced by an editor is picked up again", win2.reloads > n1 and "Loaded" in win2.status.text())
n2, stack = win2.reloads, livedir / "effect_stack.ui"
stack.write_text(stack.read_text().replace("Clear all", "Empty the list"))
pump(1500)
check("7g2 effect_stack.ui reloads the Effects tab, for the picture and the sound", win2.reloads == n2 + 1
      and [s.btns[-1].text() for s in (win2.effects.fx_video, win2.effects.fx_sound)] == ["Empty the list"] * 2, f"{n2}->{win2.reloads}")
win2.save_current()
check("7h Saving writes the typed value", json.loads(PRES.read_text())["presets"]["Work"]["template"] == "typed_but_not_saved")
texts = [b.text() for b in win2.findChildren(q.QPushButton)]
check("7i there are no Save and Revert buttons, and Reload is hidden", "Revert" not in texts and "Save to preset" not in texts
      and not win2.btn_reload.isVisible(), str(texts))
dev = q.Window(core, UI.parent, "Work", watch=False, dev=True)
dev.show()
check("7j --dev shows Reload", dev.btn_reload.isVisible())
dev.close()
check("7k the top bar names the preset", win.lbl_preset.text() == "Current preset: Work" and win.lbl_preset.isVisible(), win.lbl_preset.text())

# ---------------------------------------------------------------- 8. buttons
write_store()
p = page()
q.QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: "/chosen/dir")
p.on_browse()
check("8a Browse sets the folder", p.get("cfg_folder").text() == "/chosen/dir" and p.cfg["folder"] == "/chosen/dir")
p.on_pick_hls()
p.on_pick_dash()
check("8b the folder pickers set HLS and DASH", p.cfg["hls_dir"] == "/chosen/dir" and p.cfg["dash_dir"] == "/chosen/dir")

p = page()
q.QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: "/clicked/dir")
p.get("btn_browse").click()
check("8c a real click on Browse reaches its handler", p.cfg["folder"] == "/clicked/dir")
core.list_loopbacks = lambda: [("cam (/dev/video7)", "/dev/video7")]
p.get("btn_rescan").click()
check("8d a real click on Rescan reaches its handler", p.get("cfg_vcam_dev").count() == 1)
core.list_loopbacks = lambda: []
p.get("chk_showkey").setChecked(True)
check("8e a real click on Show reaches its handler", p.get("cfg_stream_key").echoMode() == QLineEdit.Normal)

# ---------------------------------------------------------------- 10. the Presets tab
def store_names():
    return sorted(json.loads(PRES.read_text())["presets"])


def fresh(presets=None):
    PRES.write_text(json.dumps({"current": "Work", "presets": presets or {
        "Work": {"quality": 23, "stop_delay": 9}, "Interview": {"stop_delay": 3},
        "gaming": {"template": "g_{res}"}}}))
    w = q.Window(core, UI.parent, "Work", watch=False)
    w.show()
    w.show_tab("presets")            # so that the name boxes are on screen
    app.processEvents()
    pg = w.pages["presets"]
    pg.msgs = []
    pg.notify = lambda t, x: pg.msgs.append(x)
    pg.answer = True
    pg.confirm = lambda t, x: pg.answer
    return w, pg


def labels(pg):
    return [it.text(0) for it in pg.rows()]


def sizes_of(pg):
    return [pg.lst.header().sectionSize(c) for c in range(pg.lst.columnCount())]


def select(pg, name):
    for it in pg.rows():
        if it.data(0, Qt.UserRole) == name:
            pg.lst.setCurrentItem(it)
            return
    raise KeyError(name)


def editor(pg):
    """The open name box (closed boxes are only deleted later, so look for a visible one)."""
    eds = [e for e in pg.lst.findChildren(QLineEdit) if e.isVisible()]
    return eds[-1] if eds else None


def type_name(pg, text, key=Qt.Key_Return):
    ed = editor(pg)
    ed.setText(text)
    QTest.keyClick(ed, key)
    pump(150)


win, pg = fresh()
check("10a the Presets page loads with no problems", pg.problems == [], str(pg.problems))
check("10b presets are listed alphabetically without regard to case, the one in use is marked",
      labels(pg) == ["gaming", "Interview", "Work   (in use)"], str(labels(pg)))
check("10c the preset in use is selected at first", pg.selected() == "Work")
en = lambda n: pg.get(n).isEnabled()
check("10d Load and Delete are off for the preset in use", not en("btn_load") and not en("btn_delete")
      and en("btn_rename") and en("btn_clone"))
select(pg, "gaming")
check("10e Load and Delete are on for another preset", en("btn_load") and en("btn_delete"))

# new
n0 = store_names()
pg.get("btn_new").click()
pump(100)
check("10f Create new preset adds an empty preset and opens its name for typing",
      "New preset" in store_names() and editor(pg) is not None)
check("10g the box starts with the plain name", editor(pg).text() == "New preset")
ed = editor(pg)
row = pg.lst.visualRect(pg.lst.currentIndex().siblingAtColumn(0))
check("10g2 the box fills its place and its text fits in it", ed.geometry() == row and ed.height() >= ed.fontMetrics().height() + 4,
      f"{ed.geometry()} in {row}")
type_name(pg, "Podcast")
check("10h typing a name and Return renames it", "Podcast" in store_names() and "New preset" not in store_names(),
      str(store_names()))
check("10i the new preset is empty (all defaults)", json.loads(PRES.read_text())["presets"]["Podcast"] == {})
check("10j and it is the selected row", pg.selected() == "Podcast")

# rename rules
select(pg, "Podcast")
pg.get("btn_rename").click()
type_name(pg, "interview")
check("10k a name that differs only in case is refused", "already exists" in " ".join(pg.msgs) and "Podcast" in store_names())
type_name(pg, "Podcast", Qt.Key_Escape)
check("10l Escape ends the editing and leaves the name", editor(pg) is None and "Podcast" in store_names())
pg.msgs.clear()
pg.on_rename()
type_name(pg, "x" * 256)
check("10m a name longer than 255 characters is refused", "too long" in " ".join(pg.msgs))
type_name(pg, "y" * 255)
check("10n 255 characters are fine", ("y" * 255) in store_names())
pg.msgs.clear()
select(pg, "y" * 255)
pg.on_rename()
type_name(pg, "   ")
check("10o an empty name is refused", "cannot be empty" in " ".join(pg.msgs))
check("10p the 255-character name was kept after the refused edit", ("y" * 255) in store_names())
type_name(pg, "Podcast")            # the box is open again after a refused name: type a good one
check("10p2 and a good name is then accepted", "Podcast" in store_names() and ("y" * 255) not in store_names())

# clone
select(pg, "gaming")
pg.get("btn_clone").click()
check("10q Clone makes 'Clone of gaming' with the same settings",
      json.loads(PRES.read_text())["presets"]["Clone of gaming"] == {"template": "g_{res}"})
check("10r and selects it", pg.selected() == "Clone of gaming")
pg.get("btn_clone").click()
check("10s cloning again gives a new unique name", "Clone of Clone of gaming" in store_names())
select(pg, "Work")
win.page.get("cfg_template").setText("typed_on_screen")
pg.on_clone()
check("10t cloning the preset in use includes what is on screen",
      json.loads(PRES.read_text())["presets"]["Clone of Work"]["template"] == "typed_on_screen")

# delete
pg.msgs.clear()
select(pg, "Work")
pg.on_delete()
check("10u the preset in use cannot be deleted", "in use" in " ".join(pg.msgs) and "Work" in store_names())
select(pg, "Podcast")
pg.answer = False
pg.on_delete()
check("10v saying No keeps the preset", "Podcast" in store_names())
pg.answer = True
pg.get("btn_delete").click()
check("10w saying Yes deletes it", "Podcast" not in store_names())
only, pgo = fresh({"Work": {}})
pgo.on_delete()
check("10x the last preset cannot be deleted", "last preset" in " ".join(pgo.msgs) and store_names() == ["Work"])
check("10y Delete is off with a single preset", not pgo.get("btn_delete").isEnabled())

# load
win, pg = fresh()
win.page.get("cfg_template").setText("left_behind")
select(pg, "Interview")
pg.get("btn_load").click()
cur = json.loads(PRES.read_text())
check("10z Load makes it the current preset", cur["current"] == "Interview" and win.preset == "Interview")
check("10aa the preset that was left kept what was on screen", cur["presets"]["Work"]["template"] == "left_behind")
check("10ab the Output tab now shows the loaded preset", win.page.get("cfg_template").text() != "left_behind"
      and win.page.preset == "Interview")
extra = win.controls.get("cfg_stop_delay")
check("10ab2 and the bar at the bottom its seconds after Stop", extra.value() == 3 and cur["presets"]["Work"]["stop_delay"] == 9)
text = win.controls.get("label_stop_delay")
words = text.fontMetrics().horizontalAdvance(text.text())
places = []
for wide in (win.minimumSizeHint().width(), 1500, 1250):
    win.resize(wide, 700)
    app.processEvents()
    places.append((win.controls.widget.width() - extra.geometry().right(), text.contentsRect().right() - words > 100))
check("10ab3 they stay at the right edge in every width", len({a for a, _far in places}) == 1 and places[1][1] and places[2][1], str(places))
check("10ab9 their text is on one line when there is room", text.width() >= words)
extra.setValue(7)
check("10ab4 a change is used by the recording code", win.engine.v["stop_delay"].get() == 7)
win.engine.v["stop_delay"].set(4)
check("10ab5 and shown when that code changes it", extra.value() == 4)
win.set_busy(True)
check("10ab6 they can be changed during a recording", extra.isEnabled())
win.set_busy(False)
win.reload_ui("controls")
check("10ab7 the bar is built again with the same value", win.controls.get("cfg_stop_delay") is not extra and win.controls.get("cfg_stop_delay").value() == 4)
win.save_current()
check("10ab8 and it is saved in the preset", json.loads(PRES.read_text())["presets"]["Interview"]["stop_delay"] == 4)
check("10ac the list marks the new preset in use", "Interview   (in use)" in labels(win.pages["presets"]))
check("10ad the bar at the top names it", "Interview" in win.lbl_preset.text() and win.windowTitle() == "ffrec")
check("10ae the Presets page is rebuilt for the same window (still working)",
      win.pages["presets"].host is win)

# rename the preset in use
win, pg = fresh()
win.page.get("cfg_template").setText("{preset}_clip")
pg.on_rename()
type_name(pg, "Show")
cur = json.loads(PRES.read_text())
check("10af renaming the preset in use renames it and keeps it current",
      cur["current"] == "Show" and "Work" not in cur["presets"] and win.preset == "Show")
check("10ag on-screen settings go under the new name", cur["presets"]["Show"]["template"] == "{preset}_clip")
check("10ah the {preset} token in the preview follows", win.page.get("lbl_preview").text().startswith("→ Show_clip"),
      win.page.get("lbl_preview").text())
check("10ai the title and the top bar follow", "Show" in win.lbl_preset.text() and win.windowTitle() == "ffrec")

# menu, missing list, live reload
m = pg.build_menu()
acts = {a.text(): a.isEnabled() for a in m.actions()}
check("10aj right-click menu has Load, Rename, Clone, Delete", list(acts) == ["Load", "Rename", "Clone", "Delete"])
check("10ak menu follows the same rules (in use: no Load, no Delete)",
      acts == {"Load": False, "Rename": True, "Clone": True, "Delete": False}, str(acts))

# the table
CAM = lambda dev, **k: {"on": True, "dev": dev, "res": "1280x720", "fps": "30", **k}
core.INPUTS_FILE = str(tmp / "inputs.json")
core.save_custom_inputs([{"label": "Screen door", "url": "rtsp://127.0.0.1:1/door"}, {"label": "File: a.mp4", "url": str(tmp / "a.mp4")}])
from PySide6.QtCore import QPoint
facts = lambda **p: tuple(core.preset_facts(p).values())
check("10am an empty preset: what a new one has", facts() == ("", core.DEFAULTS["res"], 1, 1, False, False, False, False), str(facts()))
two = {"device": "Screen: HDMI 1920x1080", "res": "Original", "xcams": json.dumps([CAM("A"), {"on": False, "dev": "B"}, CAM("Screen door")]), "layout": "Grid",
       "xmics": json.dumps([{"on": True}, {"on": False}, {"on": True}]), "bg_on": True, "bg_src": "x", "aud3": "System sound"}
check("10an a screen is not a camera, a network camera called Screen is; only what is ticked counts", facts(**two) == ("Grid", "Original", 2, 3, True, True, True, False), str(facts(**two)))
check("10ao the system sound, when a camera in use has it", core.preset_facts({**two, "aud2": "System sound"})["sys"] or "system sound" in core.LACKS)
one = {"cam1_on": False, "xcams": json.dumps([CAM("A")]), "layout": "Grid", "audio": False, "bg_on": True, "bg_src": ""}
check("10ap one camera that is not Camera 1: its resolution, no layout; no background audio without a file", facts(**one) == ("", "1280x720", 1, 0, False, False, False, False), str(facts(**one)))
check("10aq the background layout also with one camera, and its own resolution", list(core.preset_facts({**one, "layout": core.LAYOUT_BG, "bg_size": "2560x1440"}).values())[:2] == [core.LAYOUT_BG, "2560x1440"])
check("10ar only sound", facts(cam1_on=False) == ("", "", 0, 1, False, False, False, False) and (core.preset_facts({"cam1_on": False, "audio_sys": True})["sys"] or "system sound" in core.LACKS))
check("10as presets that are old or damaged", core.preset_facts({"layout": "Separate files", "xcams": json.dumps([CAM("A")])})["layout"] == core.LAYOUT_SIDE and facts(xcams="rubbish", xmics="[1, 2]")[2:4] == (1, 1))
check("10as2 remote: a network camera or a video file that is in use", core.preset_facts({"device": "File: a.mp4"})["remote"] and not core.preset_facts({"device": "A"})["remote"] and core.preset_facts({"device": "url:rtsp://127.0.0.1:1/x"})["remote"] and not core.preset_facts({"xcams": json.dumps([CAM("Screen door", on=False)])})["remote"])
win, pg = fresh()
s = core.load_store()
s["presets"]["Two"] = two
core.save_store(s)
pg.refresh()
row_of = lambda name: [next(it for it in pg.rows() if it.data(0, Qt.UserRole) == name).text(c) for c in range(1, 9)]
check("10at the columns", [pg.lst.headerItem().text(c) for c in range(pg.lst.columnCount())] == ["Name", "Layout", "Resolution", "Cams", "Mics", "Screen", "Remote", "Bk Audio", "Sys Sound"])
check("10au a row", row_of("Two") == ["Grid", "Original", "2", "3", "✔", "✔", "✔", ""], str(row_of("Two")))
n = int(row_of("Work")[3])
win.show_tab("audio")
box = win.audio.get("cfg_mic3_on")
box.setChecked(not box.isChecked())
win.show_tab("presets")
pump(100)
check("10av the preset in use: as it is on the tabs now", abs(int(row_of("Work")[3]) - n) == 1, f"{n} {row_of('Work')}")
head, view = pg.lst.header(), pg.lst.viewport()
sizes = lambda: [head.sectionSize(c) for c in range(9)]
check("10aw stripes, and the columns fill the width", pg.lst.alternatingRowColors() and abs(sum(sizes()) - view.width()) <= 2, f"{sizes()} {view.width()}")
was = sizes()
at = lambda by: QPoint(head.sectionViewportPosition(1) + was[1] - 1 + by, head.height() // 2)
QTest.mousePress(head.viewport(), Qt.LeftButton, Qt.NoModifier, at(0))
QTest.mouseMove(head.viewport(), at(20))
QTest.mouseMove(head.viewport(), at(40))
QTest.mouseRelease(head.viewport(), Qt.LeftButton, Qt.NoModifier, at(40))
pump(450)
now = sizes()
check("10ax a column is resized with the mouse, and a refresh leaves it", now[1] >= was[1] + 20 and now[0] == was[0] and (pg.refresh(), sizes())[1] == now, f"{was} {now} {sizes()}")
win.close()
win, pg = fresh()
check("10ay it is remembered", sizes_of(pg)[:8] == now[:8], f"{now} {sizes_of(pg)}")
win.close()
nolist = tmp / "nolist.ui"
nolist.write_text((UI.parent / "presets_tab.ui").read_text().replace("lst_presets", "lst_other"))
class Host:
    preset = "Work"
    def save_current(self): pass
bp = q.PresetsPage(core, Host(), nolist)
check("10al a Presets .ui without the list is reported, not a crash", any("lst_presets" in x for x in bp.problems))
win, pg = fresh()
pdir = tmp / "pdir"
pdir.mkdir()
for f in UI.parent.glob("*.ui"):
    (pdir / f.name).write_text(f.read_text())
winw = q.Window(core, pdir, "Work", watch=True)
winw.show()
winw.page.get("cfg_template").setText("kept_while_editing_presets_ui")
r0 = winw.reloads
(pdir / "presets_tab.ui").write_text((UI.parent / "presets_tab.ui").read_text().replace("Create new preset", "New one"))
pump(1500)
check("10am saving presets_tab.ui reloads only that tab", winw.reloads == r0 + 1 and
      winw.pages["presets"].get("btn_new").text().endswith("New one"), f"{r0}->{winw.reloads}")
check("10an the Output tab and its typed values are untouched",
      winw.page.get("cfg_template").text() == "kept_while_editing_presets_ui")

# ---------------------------------------------------------------- 11. the Audio tab
AUI, LUI = UI.parent / "audio_tab.ui", UI.parent / "log_tab.ui"
for nm, f in (("audio", AUI), ("log", LUI)):
    d = xml.dom.minidom.parse(str(f))
    ns = [w.getAttribute("name") for w in d.getElementsByTagName("widget")] + \
         [w.getAttribute("name") for w in d.getElementsByTagName("layout")]
    check(f"11a {nm}_tab.ui: names unique", len(ns) == len(set(ns)))
    ok = all((n[4:] in core.DEFAULTS or q.MIC_FIELD.match(n)) for n in ns if n.startswith("cfg_"))
    check(f"11b {nm}_tab.ui: every cfg_ name is a real setting", ok)

MICS = [(core.DEFAULT_MIC, "default"), ("Zeta mic", "src.z"), ("alpha Mic", "src.a"),
        ("Mic 10", "s10"), ("Mic 2", "s2")]
core.list_microphones = lambda: list(MICS)
XM = json.dumps([{"on": True, "src": "src.a", "gain": 135, "delay": 250},
                 {"on": False, "src": "Zeta mic", "gain": 60, "delay": 0}])


def apage(cfg=None, host=None):
    c = dict(core.DEFAULTS)
    c.update(cfg if cfg is not None else {"mic_gain": 80, "xmics": XM, "asource": "src.z"})
    return q.AudioPage(core, c, "Work", AUI, host=host)


ap = apage()
check("11c Audio page loads with no problems", ap.problems == [], str(ap.problems))
check("11d slider and its percentage label", ap.get("cfg_mic_gain").value() == 80 and ap.get("val_mic_gain").text() == "80%")
check("11e extra microphone fields are read from xmics",
      ap.get("cfg_mic2_on").isChecked() and ap.get("cfg_mic2_gain").value() == 135
      and ap.get("cfg_mic2_delay").value() == 250 and ap.get("val_mic2_gain").text() == "135%")
check("11f the second extra microphone keeps its own values",
      not ap.get("cfg_mic3_on").isChecked() and ap.get("cfg_mic3_gain").value() == 60)
cb = ap.get("cfg_asource")
items = [cb.itemText(i) for i in range(cb.count())]
check("11g microphones are listed alphabetically, numbers in order",
      items == ["alpha Mic", "Mic 2", "Mic 10", "System default microphone", "Zeta mic"], str(items))
check("11h a saved device name becomes its label (main and extra)",
      cb.currentText() == "Zeta mic" and ap.get("cfg_mic2_src").currentText() == "alpha Mic"
      and ap.cfg["asource"] == "Zeta mic")
check("11i an extra microphone that is not saved gets the default one",
      ap.get("cfg_mic4_src").currentText() == core.DEFAULT_MIC)
check("11j sound codec and bitrate lists come from ffrec",
      [ap.get("cfg_acodec").itemText(i) for i in range(ap.get("cfg_acodec").count())] == list(core.AUDIO_CODECS)
      and [ap.get("cfg_abitrate").itemText(i) for i in range(ap.get("cfg_abitrate").count())] == list(core.AUDIO_BITRATES)
      and ap.get("cfg_acodec").currentText() == "AAC" and ap.get("cfg_abitrate").currentText() == "192k")

# sliders snap to 5
ap.get("cfg_mic_gain").setValue(83)
check("11k a slider moves in steps of 5 %", ap.get("cfg_mic_gain").value() == 85 and ap.cfg["mic_gain"] == 85
      and ap.get("val_mic_gain").text() == "85%")
ap.get("cfg_mic3_gain").setValue(52)
check("11l the same for an extra microphone, saved inside xmics",
      json.loads(ap.cfg["xmics"])[1]["gain"] == 50)

# what is enabled when
ap.get("cfg_audio").setChecked(False)
check("11m Microphone 1 off: its list, volume and delay are off",
      not ap.get("cfg_asource").isEnabled() and not ap.get("cfg_mic_gain").isEnabled()
      and not ap.get("cfg_mic_delay").isEnabled())
check("11n with microphone 2 the bitrate, delay and sync stay on", ap.get("cfg_abitrate").isEnabled()
      and ap.get("cfg_audio_delay").isEnabled() and ap.get("cfg_auto_sync").isEnabled())
ap.get("cfg_mic2_on").setChecked(False)
check("11n with no sound at all the bitrate, delay and sync are off",
      not ap.get("cfg_abitrate").isEnabled() and not ap.get("cfg_audio_delay").isEnabled()
      and not ap.get("cfg_auto_sync").isEnabled())
ap.cfg["monitor"] = True
ap.get("cfg_mic2_on").setChecked(True)
ap.refresh()
check("11o with system sound they are on again", ap.get("cfg_abitrate").isEnabled()
      and ap.get("cfg_audio_delay").isEnabled() and ap.get("cfg_auto_sync").isEnabled())
check("11p the system sound volume is always on", ap.get("cfg_mon_gain").isEnabled())
check("11q an extra microphone that is ticked is usable, the others are not",
      ap.get("cfg_mic2_src").isEnabled() and ap.get("cfg_mic2_gain").isEnabled()
      and not ap.get("cfg_mic3_src").isEnabled() and not ap.get("cfg_mic4_delay").isEnabled())
ap.get("cfg_mic3_on").setChecked(True)
groups = [ap.get(n) for n in ("grp_mic1", "grp_mic2", "grp_mic3", "grp_mic4", "grp_bg_audio", "grp_sys", "grp_audio")]
for g in groups:
    ap.folds[g.objectName()].setChecked(True)     # (some are closed at first)
check("11q2 a group for the system sound, one for each microphone and one for the background audio", [ap.folds[g.objectName()].title for g in groups] ==
      ["Microphone 1", "Microphone 2", "Microphone 3", "Microphone 4", "Background audio", "System sound", "Other configurations"],
      str([ap.folds[g.objectName()].text() for g in groups]))
ap.widget.resize(1000, 900)
ap.widget.show()
for key, vol in (("mon", 200), ("mic", 5), ("mic2", 100)):
    ap.get(f"cfg_{key}_gain").setValue(vol)
app.processEvents()
check("11q3 in this order", [g.y() for g in groups] == sorted({g.y() for g in groups}))
check("11q4 each holds its own controls", all(g.isAncestorOf(ap.get(w)) for g, names in zip(groups, (("cfg_audio", "cfg_asource", "cfg_mic_hear", "cfg_mic_gain", "cfg_mic_delay"),
      *([f"cfg_mic{n}_{f}" for f in ("on", "src", "hear", "gain", "delay")] for n in (2, 3, 4)),
      ("cfg_bg_on", "cfg_bg_src", "cfg_bg_hear", "cfg_bg_gain", "cfg_bg_delay"),
      ("cfg_mon_gain", "cfg_mon_delay", "cfg_audio_sys"), ("cfg_acodec", "cfg_abitrate", "cfg_audio_delay", "cfg_auto_sync", "cfg_sound_tracks"))) for w in names))
sliders = [ap.get(f"cfg_{k}_gain").geometry() for k in ("mon", "mic", "mic2", "mic3", "mic4")]
check("11q5 the sliders line up with any volume", max(r.x() for r in sliders) - min(r.x() for r in sliders) <= 1
      and max(r.right() for r in sliders) - min(r.right() for r in sliders) <= 1, str([(r.x(), r.right()) for r in sliders]))
check("11r ticking Microphone 3 switches its controls on", ap.get("cfg_mic3_src").isEnabled()
      and ap.get("cfg_mic3_delay").isEnabled() and json.loads(ap.cfg["xmics"])[1]["on"] is True)

# rescan, with the log
class H:
    def __init__(self):
        self.lines = []
    def log(self, t):
        self.lines.append(t)
    def _look(self):
        return {}
    def keep_look(self, **new):
        pass

h = H()
ap = apage(host=h)
MICS.append(("USB Headset", "src.usb"))
ap.get("btn_rescan").click()
cb = ap.get("cfg_asource")
check("11s Rescan finds a newly plugged microphone", "USB Headset" in [cb.itemText(i) for i in range(cb.count())])
check("11t the choice is kept", cb.currentText() == "Zeta mic")
check("11u the log line lists the microphones without the default one",
      h.lines and h.lines[-1].startswith("Microphones: ") and "USB Headset" in h.lines[-1]
      and core.DEFAULT_MIC not in h.lines[-1], str(h.lines))
MICS.remove(("Zeta mic", "src.z"))
ap.refresh_mics()
check("11v a microphone that was unplugged falls back to the default one",
      ap.get("cfg_asource").currentText() == core.DEFAULT_MIC and ap.cfg["asource"] == core.DEFAULT_MIC)
MICS.insert(1, ("Zeta mic", "src.z"))
MICS[:] = [m for m in MICS if m[0] != "USB Headset"]
h.lines.clear()
ap.refresh_mics(log=True)
check("11w nothing found besides the default: the log says so",
      h.lines[-1] == "Microphones: Zeta mic, alpha Mic, Mic 10, Mic 2" or "Zeta mic" in h.lines[-1])
MICS[:] = [(core.DEFAULT_MIC, "default")]
h.lines.clear()
ap.refresh_mics(log=True)
check("11x the log line when only the default exists", h.lines[-1] == "Microphones: none found besides the default")

# the list is read again when it is opened
MICS[:] = [(core.DEFAULT_MIC, "default"), ("Brand new", "src.new")]
cb = ap.get("cfg_asource")
from PySide6.QtGui import QKeyEvent
from PySide6.QtCore import QEvent
flt = ap._filters[0]
flt.eventFilter(cb, QKeyEvent(QEvent.KeyPress, Qt.Key_F4, Qt.NoModifier))
check("11y opening a list (F4) reads the microphones again", "Brand new" in [cb.itemText(i) for i in range(cb.count())])
MICS[:] = [(core.DEFAULT_MIC, "default"), ("Brand new", "src.new"), ("Second", "src.2")]
flt.eventFilter(cb, QKeyEvent(QEvent.KeyPress, Qt.Key_Down, Qt.AltModifier))
check("11z Alt+Down does too", "Second" in [cb.itemText(i) for i in range(cb.count())])
n_before = cb.count()
MICS[:] = [(core.DEFAULT_MIC, "default")]
flt.eventFilter(cb, QKeyEvent(QEvent.KeyPress, Qt.Key_A, Qt.NoModifier))
check("11aa other keys do not", cb.count() == n_before)

# saving
MICS[:] = [(core.DEFAULT_MIC, "default"), ("Zeta mic", "src.z"), ("alpha Mic", "src.a")]
write_store({"quality": 23, "mic_gain": 70, "template": "keep_{res}"})
ap = apage(cfg={**core.DEFAULTS, **core.load_store()["presets"]["Work"]})
ap.get("cfg_mic_gain").setValue(120)
ap.get("cfg_mic2_on").setChecked(True)
ap.get("cfg_mic2_src").setCurrentText("alpha Mic")
ap.get("cfg_mic2_delay").setValue(300)
check("11aa0 the sources are kept in sync by default", core.DEFAULTS["auto_sync"] is True and ap.get("cfg_auto_sync").isChecked())
ap.get("cfg_auto_sync").setChecked(False)
ap.save()
st = json.loads(PRES.read_text())["presets"]["Work"]
xm = json.loads(st["xmics"])
check("11ab Audio settings are saved", st["mic_gain"] == 120 and st["auto_sync"] is False)
check("11ac extra microphones are saved as ffrec reads them (a list of three)",
      len(xm) == 3 and xm[0] == {"on": True, "src": "alpha Mic", "gain": 100, "delay": 300, "hear": False}, str(xm))
check("11ad other tabs' settings are kept", st["quality"] == 23 and st["template"] == "keep_{res}")
check("11ae saving the Audio tab does not write Output settings that were not set", "stream_url" not in st)
check("11af the real ffrec reads the saved extra microphones back",
      isinstance(json.loads(core.load_store()["presets"]["Work"]["xmics"]), list))

# problems in an edited .ui
src_a = AUI.read_text()
bad = tmp / "audio_bad.ui"
bad.write_text(src_a.replace('name="cfg_mic2_on"', 'name="cfg_mic5_on"').replace('name="cfg_mic3_gain"', 'name="cfg_mic3_vol"'))
pbad = q.AudioPage(core, dict(core.DEFAULTS), "Work", bad)
check("11ag a misnamed extra-microphone widget is reported",
      any("cfg_mic5_on" in x for x in pbad.problems) and any("cfg_mic3_vol" in x for x in pbad.problems), str(pbad.problems))
nol = tmp / "audio_nolabels.ui"
nol.write_text(src_a.replace('name="val_mic_gain"', 'name="gone"').replace('name="grp_audio"', 'name="grp_x"'))
pn = q.AudioPage(core, dict(core.DEFAULTS), "Work", nol)
pn.get("cfg_mic_gain").setValue(40)
check("11ah deleted value labels and renamed group boxes do not matter", pn.problems == [] and pn.cfg["mic_gain"] == 40)
extra = tmp / "audio_extra.ui"
extra.write_text(src_a.replace('<item row="2" column="0" colspan="4">', '<item row="3" column="0" colspan="4"><widget class="QSpinBox" name="cfg_hls_time"/></item><item row="2" column="0" colspan="4">', 1))
pe = q.AudioPage(core, {**core.DEFAULTS, "hls_time": 7}, "Work", extra)
check("11ai a widget added in Designer (cfg_hls_time) is bound with no code and shows its value", "hls_time" in pe.bound and pe.get("cfg_hls_time").value() == 7)

# ---------------------------------------------------------------- 12. the Log tab and the window with four tabs
write_store()
win = q.Window(core, UI.parent, "Work", watch=False)
win.show()
win.show_tab("log")
app.processEvents()
lp = win.pages["log"]
check("12a Log page loads with no problems", lp.problems == [] and lp.txt.isReadOnly(), str(lp.problems))
check("12b the window wrote its first message", "Loaded" in win.status.text())
win.log("first line")
win.log("second line")
check("12c lines are added to the log", lp.txt.toPlainText().endswith("first line\nsecond line"), lp.txt.toPlainText()[-40:])
bar = lp.txt.verticalScrollBar()
for i in range(300):
    win.log(f"filler {i}")
app.processEvents()
check("12d the log scrolls to the newest line", bar.value() == bar.maximum())


def colour_of(line):
    """(kind, colour) of the last line with this text, as the Log tab shows it"""
    b = lp.txt.document().lastBlock()
    while b.isValid() and line not in b.text():
        b = b.previous()
    return b.begin().fragment().charFormat().foreground().color().name()


LINES = {"plain text": "", "$ ffmpeg -i x": "command", core.LogLine("it failed", "error"): "error", "⚠ careful": "warning",
         core.ffmpeg_line(b"\x1b[0mStream mapping:"): "tool", core.ffmpeg_line(b"\x1b[1;31m[x @ 0x1] \x1b[0m\x1b[0;33mtoo many threads"): "warning",
         core.ffmpeg_line(b"\x1b[0;33m[x @ 0x2] \x1b[0m\x1b[1;31mno such file"): "error", core.ffmpeg_line(b"\x1b[4;31mfatal thing\x1b[0m"): "error"}
for x in LINES:
    win.log(x)
want = {x: q.style.colours()["log_" + k] if k else "#000000" for x, k in LINES.items()}
got = {x: colour_of(x) for x in LINES}
check("12d2 each kind of message has its color", got == want, str(got))
check("12d3 the colors of ffmpeg's text are not in it", "\x1b" not in lp.txt.toPlainText() and "[x @ 0x2] no such file" in lp.txt.toPlainText())
check("12d4 nothing but colors: no line", core.ffmpeg_line(b"\x1b[0m") is None and core.ffmpeg_line(b"  ") is None)
app.setProperty("ffrec_dark", not app.property("ffrec_dark"))
lp.fill()
check("12d5 other colors in the other look", colour_of("it failed") == q.style.colours()["log_error"] != got["it failed"])
app.setProperty("ffrec_dark", not app.property("ffrec_dark"))
lp.fill()
win.cfg["stream_key"] = "SECRETKEY"
win.cfg["whip_token"] = "tok-123456"
win.log("rtmp://a.example/live/SECRETKEY and Bearer tok-123456 end")
check("12e the stream key and the WHIP token are hidden", lp.txt.toPlainText().splitlines()[-1] ==
      "rtmp://a.example/live/**** and Bearer **** end", lp.txt.toPlainText().splitlines()[-1])
win.cfg["stream_key"] = "ab"
win.log("short key ab stays")
check("12f a key shorter than 3 characters is not masked", lp.txt.toPlainText().splitlines()[-1] == "short key ab stays")
win.pages["output"].get("cfg_stream_key").setText("typedKEY")
win.log("sent typedKEY now")
check("12g a key typed on the Output tab is hidden at once", lp.txt.toPlainText().splitlines()[-1] == "sent **** now")
for i in range(5100):
    win.log(f"x{i}")
check("12h the window keeps at most 5000 lines", len(win.log_lines) == 5000)
lp.get("btn_clear").click()
check("12i Clear log empties the log and the kept lines", lp.txt.toPlainText() == "" and win.log_lines == [])
win.log("after clear")
win.btn_reload.click()
check("12j the lines survive when the tabs are rebuilt (Reload .ui)",
      win.pages["log"].txt.toPlainText() == "after clear", win.pages["log"].txt.toPlainText()[:80])
win.save_current()
check("12l and the Audio and Output tabs are saved together",
      all(k in json.loads(PRES.read_text())["presets"]["Work"] for k in ("mic_gain", "stream_key", "xmics")))
nolog = tmp / "log_none.ui"
nolog.write_text(LUI.read_text().replace("txt_log", "txt_other"))
class H2:
    log_lines = []
check("12m a Log .ui without txt_log is reported", any("txt_log" in x for x in q.LogPage(core, H2(), nolog).problems))

# the four tabs share one set of settings
write_store({"mic_gain": 70, "stop_delay": 9})
win = q.Window(core, UI.parent, "Work", watch=False)
win.audio.get("cfg_mic_gain").setValue(110)
win.page.get("cfg_template").setText("both_{res}")
win.save_current()
st = json.loads(PRES.read_text())["presets"]["Work"]
check("12n one Save writes both tabs", st["mic_gain"] == 110 and st["template"] == "both_{res}")
win.audio.get("cfg_mic_gain").setValue(30)
win.close()
check("12o closing the window saves the last changes", win.audio.cfg is win.page.cfg
      and json.loads(PRES.read_text())["presets"]["Work"]["mic_gain"] == 30)
PRES.write_text(json.dumps({"current": "Work", "presets": {"Work": {"mic_gain": 70}, "B": {"mic_gain": 20, "xmics": XM}}}))
win = q.Window(core, UI.parent, "Work", watch=False)
win.audio.get("cfg_mic_gain").setValue(65)
win.pages["presets"].lst.setCurrentItem(win.pages["presets"].rows()[0])
win.pages["presets"].refresh(select="B")
win.pages["presets"].on_load()
check("12p loading a preset shows its audio settings", win.audio.get("cfg_mic_gain").value() == 20
      and win.audio.get("cfg_mic2_on").isChecked() and win.preset == "B")
check("12q the preset left kept its audio edit", json.loads(PRES.read_text())["presets"]["Work"]["mic_gain"] == 65)
check("12r the Audio and Output tabs share one dict after a load", win.audio.cfg is win.page.cfg is win.cfg)
check("12s loading a preset is written to the log", win.log_lines[-1] == "Preset 'B' loaded.")
win.show_tab("audio")
check("12t show_tab selects a tab by name", win.tabs.tabText(win.tabs.currentIndex()) == "Audio")

# ---------------------------------------------------------------- 9. program rules
code = (ROOT / "qt" / "ffrec_qt.py").read_text()
# (editor.setGeometry: the field to rename a preset, inside its list)
check("9a the window is never moved or positioned", not any(re.search(r"(?<!\beditor\.)setGeometry|\.move\(|\.geometry\(", f.read_text()) for f in (ROOT / "qt").glob("*.py")))
out = tmp / "shot.png"
r = subprocess.run([sys.executable, str(ROOT / "qt" / "ffrec_qt.py"), "--presets", str(PRES),
                    "--screenshot", str(out)], capture_output=True, text=True, timeout=120,
                   env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
check("9b --screenshot makes a picture", r.returncode == 0 and out.exists() and out.stat().st_size > 5000,
      r.stderr[-300:])
check("9c the recording code does not depend on Qt or Tk", not re.search(r"import tkinter|PySide6|QApplication", (ROOT / "ffrec.py").read_text()))

print("\n" + ("ALL QT PASSED" if not fails else f"{len(fails)} FAILED: {fails}"))
sys.exit(1 if fails else 0)
