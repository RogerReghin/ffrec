"""Checks of the Qt proof of concept (qt/ffrec_qt.py + qt/ui/output_tab.ui), without a screen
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
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox, QLineEdit, QSpinBox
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
                                               "tray_hide": False, "stream_url": "rtmp://a.example/live",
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
check("2d spin box filled", p.get("cfg_stop_delay").value() == 9)
check("2e check box filled", p.get("cfg_tray_hide").isChecked() is False)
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
newbox = src.replace('name="cfg_tray_hide"', 'name="cfg_tray_hide"').replace(
    '<item row="5" column="0" colspan="3">',
    '<item row="6" column="0" colspan="3"><widget class="QCheckBox" name="cfg_two_pass">'
    '<property name="text"><string>Two passes</string></property></widget></item>'
    '<item row="5" column="0" colspan="3">', 1)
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
wrong.write_text(src.replace('<widget class="QSpinBox" name="cfg_stop_delay">',
                             '<widget class="QLabel" name="cfg_stop_delay">'))
check("6f wrong kind of widget for a setting is reported",
      any("cfg_stop_delay" in s for s in page(wrong).problems))

# ---------------------------------------------------------------- 7. the window and live reload
write_store()
win = q.Window(core, UI, "Work", watch=True)
win.show()
app.processEvents()
check("7a window shows the Output tab", win.tabs.tabText(0) == "Output" and win.page is not None)
check("7b window title names the preset", "Work" in win.windowTitle())
win.page.get("cfg_template").setText("typed_but_not_saved")
live = tmp / "live.ui"
live.write_text(src)
win2 = q.Window(core, live, "Work", watch=True)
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
win2.save()
check("7h Save writes the typed value", json.loads(PRES.read_text())["presets"]["Work"]["template"] == "typed_but_not_saved")
win2.page.get("cfg_template").setText("another")
win2.revert()
check("7i Revert goes back to the saved value", win2.page.get("cfg_template").text() == "typed_but_not_saved"
      and win2.page.cfg["template"] == "typed_but_not_saved")

# ---------------------------------------------------------------- 8. buttons
write_store()
p = page()
q.QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: "/chosen/dir")
p.on_browse()
check("8a Browse sets the folder", p.get("cfg_folder").text() == "/chosen/dir" and p.cfg["folder"] == "/chosen/dir")
p.on_pick_hls()
p.on_pick_dash()
check("8b the folder pickers set HLS and DASH", p.cfg["hls_dir"] == "/chosen/dir" and p.cfg["dash_dir"] == "/chosen/dir")

# ---------------------------------------------------------------- 9. program rules
code = (ROOT / "qt" / "ffrec_qt.py").read_text()
check("9a the window is never moved or positioned", not re.search(r"setGeometry|\.move\(|\.geometry\(", code))
out = tmp / "shot.png"
r = subprocess.run([sys.executable, str(ROOT / "qt" / "ffrec_qt.py"), "--presets", str(PRES),
                    "--screenshot", str(out)], capture_output=True, text=True, timeout=120,
                   env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
check("9b --screenshot makes a picture", r.returncode == 0 and out.exists() and out.stat().st_size > 5000,
      r.stderr[-300:])
check("9c the Tk program is not changed by this branch", (ROOT / "ffrec.py").read_text().count("QApplication") == 0)

print("\n" + ("ALL QT PASSED" if not fails else f"{len(fails)} FAILED: {fails}"))
sys.exit(1 if fails else 0)
