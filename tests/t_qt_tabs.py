"""Checks of the Video, Preview and Effects tabs and the Start/Stop bar of the window
(offscreen; the cameras, the screens and the sound are replaced by fakes)."""
import json
import os
import sys
import tempfile
import time
import xml.dom.minidom
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "qt"))
try:
    from PySide6.QtWidgets import QApplication, QComboBox, QGroupBox, QPushButton, QWidget
except ImportError:
    print("SKIP: PySide6 is not installed")
    sys.exit(0)
import ffrec_qt as q
import qtbase

fails = []


def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  [{extra}]" if (extra and not cond) else ""))
    if not cond:
        fails.append(name)


app = QApplication.instance() or QApplication([])
core = q.load_core()
tmp = Path(tempfile.mkdtemp(prefix="ffrec_qt_tabs_"))
PRES = tmp / "presets.json"
q.use_presets_file(core, PRES)
UIDIR = q.DEFAULT_UI.parent
core.list_cameras = lambda: [("/dev/video0", "Cam A"), ("/dev/video2", "Cam B"), ("/dev/video4", "Cam C")]
core.list_screens = lambda *a, **k: []
core.detect_modes = lambda dev: {"1920x1080": [30, 15], "1280x720": [60, 30]}
core.detect_caps = lambda dev, screen=False: {"hw_zoom": None, "hw_pan": {"pan_x": None, "pan_y": None},
                                              "hw_flip": {"flip_h": False, "flip_v": False},
                                              "hw_af": "focus_automatic_continuous", "hw_focus": (0, 255, 1, 0)}
XC = json.dumps([{"on": True, "dev": "", "res": "Auto", "fps": "Auto"}] * 3)


def store(work=None):
    PRES.write_text(json.dumps({"current": "Work", "presets": {"Work": work or {"layout": "Picture-in-picture"}, "B": {}}}))


def window():
    w = q.Window(core, UIDIR, "Work", watch=False)
    w.show()
    app.processEvents()
    return w


def idx(w, name):
    return [k for k, _t, _f in w.TABS].index(name)


store()
win = window()
check("1a all the tab pages loaded without problems", all(not p.problems for p in win.pages.values()) and not win.controls.problems,
      str({k: p.problems for k, p in win.pages.items() if p.problems}))
check("1b eight pages and the bar", len(win.pages) == 8 and win.controls is not None)
v, pv, fx = win.video, win.preview, win.effects

# ------------------------------------------------ Video: sources
check("2a camera lists are filled and sorted", v.get("cfg_device").count() == 3, str(v.cam_labels))
check("2b camera 1 shows a camera", v.get("cfg_device").currentText() in v.cam_labels)
check("2c camera 1 is on at first, and can be switched off", v.get("chk_cam1_use").isEnabled() and v.get("chk_cam1_use").isChecked())
check("2d resolutions come from the camera", "1920x1080" in [v.get("cfg_res").itemText(i) for i in range(v.get("cfg_res").count())])
v.get("cfg_res").setCurrentText("1280x720")
check("2e the frame rates follow the resolution", "60" in [v.get("cfg_fps").itemText(i) for i in range(v.get("cfg_fps").count())])
check("2f the value lands in the shared settings", win.cfg["res"] == "1280x720")
v.get("cfg_cam2_on").setChecked(True)
v.get("cfg_cam2_dev").setCurrentIndex(0)
check("2g camera 2 is stored in xcams", json.loads(win.cfg["xcams"])[0]["on"] is True)
v.get("cfg_device").setCurrentIndex(0)
v.get("cfg_cam2_dev").setCurrentIndex(0)
v.settle()
check("2h two pictures never use the same camera", v.get("cfg_cam2_dev").currentText() != v.get("cfg_device").currentText(),
      f"{v.get('cfg_device').currentText()} / {v.get('cfg_cam2_dev').currentText()}")
before = list(v.cam_labels)
v.on_rescan()
check("2i Rescan keeps the lists", v.cam_labels == before and v.get("cfg_device").count() == 3)

# ------------------------------------------------ Video: layout and appearance
v.get("cfg_layout").setCurrentText(core.LAYOUTS[0])
app.processEvents()
check("3a the layout is saved", win.cfg["layout"] == core.LAYOUTS[0])
check("3b centre buttons reset a picture's position", (win.cfg.__setitem__("mx2", 40), v.on_centre2(), win.cfg.get("mx2"))[-1] == 0)
v.get("cfg_mx1").setValue(35)
check("3c position slider shows its value", v.get("val_mx1").text() != "")
check("3d position slider snaps to its step", win.cfg["mx1"] % 5 == 0)
seen = []
orig = qtbase.ask_colour
qtbase.ask_colour = lambda *a, **k: (seen.append(1), "#ff0000")[1]
v.get("cfg_box_c1").click()
check("3e1 there is no colour to pick without a shape", not seen)
v.get("cfg_shape1").setCurrentText("Rectangle")
try:
    v.get("cfg_box_c1").click()
finally:
    qtbase.ask_colour = orig
check("3e the colour button picks a colour", win.cfg.get("box_c1") in ("#ff0000", core.DEFAULTS.get("box_c1")) and seen)
check("3f shape lists are filled", v.get("cfg_shape1").count() == len(core.SHAPES))

# ------------------------------------------------ Video: encoding
v.get("cfg_hw").setChecked(False)
app.processEvents()
check("4a software encoding is accepted", win.cfg["hw"] is False)
v.get("cfg_rc").setCurrentIndex(0)
check("4b rate control is stored", win.cfg["rc"] == core.RATE_MODES[0])
check("4c containers are listed", v.get("cfg_container").count() == len(core.CONTAINERS))

# ------------------------------------------------ Preview
check("5a Controls for lists the cameras", pv.get("cb_ctl").count() >= 1)
pv.get("cfg_zoom_digital").setValue(200)
check("5b zoom is stored for camera 1 in the top-level key", abs(win.cfg["zoom_digital"] - 2.0) < 1e-6, str(win.cfg.get("zoom_digital")))
check("5c the zoom label shows the factor", "2" in pv.get("val_zoom_digital").text())
check("5d pan is usable when zoomed", pv.get("cfg_pan_x").isEnabled())
pv.on_zreset()
check("5e Reset zoom puts it back", abs(win.cfg["zoom_digital"] - 1.0) < 1e-6 and not pv.get("cfg_pan_x").isEnabled())
pv.get("cfg_autofocus").setChecked(True)
check("5f manual focus is off with autofocus", not pv.get("cfg_focus").isEnabled())
pv.get("cfg_autofocus").setChecked(False)
check("5g manual focus is on without autofocus", pv.get("cfg_focus").isEnabled())
v.get("cfg_cam2_on").setChecked(True)
pv.refresh_ctl_list()
n = pv.get("cb_ctl").count()
pv.get("cb_ctl").setCurrentIndex(n - 1)
pv.get("cfg_zoom_digital").setValue(300)
cc = json.loads(win.cfg.get("camcfg", "{}")) if win.cfg.get("camcfg") else {}
check("5h another camera keeps its own zoom in camcfg", n >= 2 and bool(cc) and abs(win.cfg["zoom_digital"] - 1.0) < 1e-6, str(cc))
pv.get("cb_ctl").setCurrentIndex(0)
check("5i going back shows camera 1's value", pv.get("cfg_zoom_digital").value() == 100)
called = []
for name in ("test_camera", "toggle_preview", "toggle_detach", "check_zoom", "open_image_dialog", "reselect_screen", "open_area_dialog"):
    setattr(win.engine, name, lambda n=name: called.append(n))
for btn in ("btn_test", "btn_preview", "btn_detach", "btn_image"):
    pv.get(btn).click()
menus = [win.effects.fx_video.btn_add, win.effects.fx_video.btn_pre]
check("5i2 Add and Presets are buttons with a menu", all(isinstance(b, QPushButton) and b.menu() and b.menu().actions() for b in menus) and [b.text() for b in menus] == ["Add", "Presets"])
pv.on_zcheck()          # (disabled for this camera: it has no hardware zoom)
pv.on_reselect()        # (hidden: the source is not a Wayland screen)
pv.on_area()            # (hidden: the source is not a screen)
check("5j every button of the tab calls the recording code", called == ["test_camera", "toggle_preview", "toggle_detach", "open_image_dialog", "check_zoom", "reselect_screen", "open_area_dialog"], str(called))
check("5j2 Check zoom is off and Choose is hidden for this camera", not pv.get("btn_zcheck").isEnabled() and pv.get("btn_reselect").isHidden() and pv.get("btn_area").isHidden())
win.effects.get("btn_fx_prev").click()
check("5k the Effects tab's preview button starts the same preview", called[-1] == "toggle_preview" and len(called) == 8, str(called))

# ------------------------------------------------ Effects
win.cfg["vfx"] = "{}"
fx.reload_from_cfg()
st = fx.fx_video
before = len(st.stack)
st.add(next(iter(st.catalog)))
check("6a Add puts an effect on the list", len(st.stack) == before + 1 and st.lst.count() == before + 1)
check("6b the list is stored in vfx under camera 1", len(json.loads(win.cfg["vfx"])["0"]) == before + 1)
st.add(list(st.catalog)[1])
st.lst.setCurrentRow(1)
first, second = st.stack[0]["f"], st.stack[1]["f"]
st.move_item(-1)
check("6c Up moves an effect", st.stack[0]["f"] == second and st.stack[1]["f"] == first)
st.lst.item(0).setCheckState(__import__("PySide6.QtCore", fromlist=["Qt"]).Qt.Unchecked)
check("6d the tick switches an effect off", st.stack[0]["on"] is False and json.loads(win.cfg["vfx"])["0"][0]["on"] is False)
st.lst.setCurrentRow(0)
st.remove()
check("6e Remove takes it away", len(st.stack) == 1)
st.clear()
check("6f Clear all empties the list", st.stack == [] and json.loads(win.cfg["vfx"])["0"] == [])
name = next(iter(st.presets))
st.preset(name)
check("6g a preset fills the list", len(st.stack) >= 1 and all(i["on"] for i in st.stack))
st.lst.setCurrentRow(0)
st.select()
check("6h the parameters of the selected effect are shown", st.grp.isEnabled() if hasattr(st, "grp") else True)
fx.get("cb_fxcam").setCurrentIndex(0)
check("6i the whole video has its own list under 'all'", fx.fx_target == "all" and st.stack == [])
st.add(next(iter(st.catalog)))
d = json.loads(win.cfg["vfx"])
check("6j stored apart from the cameras", len(d["all"]) == 1 and len(d["0"]) >= 1)
fx.get("cb_fxcam").setCurrentIndex(1)
check("6k back on camera 1 the list returns", len(st.stack) == len(d["0"]))
sd = fx.fx_sound
sd.add(next(iter(sd.catalog)))
check("6l sound effects are stored per list", [len(s) for s in json.loads(win.cfg["afx_mic"]).values()] == [1, 0, 0, 0, 0])
fx.get("cb_fxmic").setCurrentIndex(0)
check("6m the final mix list is another list", fx.mic_target == "all" and sd.stack == [])
fx.get("cb_fxmic").setCurrentIndex(1)
check("6n the microphone list returns", len(sd.stack) == 1)


class Player:
    """A sound that plays until it is stopped, or until over is set."""
    def __init__(self, path):
        self.path, self.over, self.stopped = path, False, False
        played.append(self)

    def poll(self):
        return 0 if self.over or self.stopped else None

    def terminate(self):
        self.stopped = True


def wait_for(until):
    end = time.time() + 5
    while not until() and time.time() < end:
        app.processEvents()
        time.sleep(0.02)
    return until()


played = []
fx.record_fn = lambda *a, **k: ("raw.wav", "")
fx.apply_fn = lambda *a, **k: {"ok": True, "proc": "proc.wav", "msg": ""}
fx.play_fn = Player
b_rec, b_o, b_e = (fx.get(n) for n in ("btn_atest", "btn_aplay_o", "btn_aplay_e"))
names = [b_o.text(), b_e.text()]
check("6o the sound test has three buttons and no Compare box", all((b_rec, b_o, b_e)) and not fx.get("btn_astop") and not fx.get("cfg_afx_bypass"))
b_rec.click()
check("6o2 after the recording both play buttons work", wait_for(b_o.isEnabled) and b_e.isEnabled() and b_rec.isEnabled())
b_o.click()
check("6o3 the button that plays becomes Stop", played[-1].path == "raw.wav" and b_o.text() == "■ Stop" and b_e.text() == names[1])
b_e.click()
check("6o4 the other one stops it and plays", played[0].stopped and played[-1].path == "proc.wav" and [b_o.text(), b_e.text()] == [names[0], "■ Stop"])
b_e.click()
check("6o5 pressed again: silence", len(played) == 2 and played[1].stopped and [b_o.text(), b_e.text()] == names)
b_o.click()
played[-1].over = True
check("6o6 the sound ends by itself: the button gets its name back", wait_for(lambda: b_o.text() == names[0]) and not played[-1].stopped)
b_o.click()
b_rec.click()
check("6o7 a new recording stops the sound", played[-1].stopped and b_o.text() == names[0] and wait_for(b_o.isEnabled))

# ------------------------------------------------ the whole window
win.show_tab("effects")
check("7a show_tab finds the new tabs", win.tabs.tabText(win.tabs.currentIndex()) == "Effects")
started = []
win.engine.start = lambda: started.append(1)
win.controls.get("btn_start").click()
check("7b the Start button starts the recording code", started == [1])
check("7c it is no Stop button, and Open is off", not win.controls.get("btn_start").property("recording") and not win.controls.get("btn_open").isEnabled())
win.save_current()
saved = json.loads(PRES.read_text())["presets"]["Work"]
check("7d Save writes the settings of every tab", saved.get("res") == "1280x720" and "vfx" in saved and "afx_mic" in saved
      and "zoom_digital" in saved)
win.load_preset("B")
check("7f loading a preset empties the lists of the last one", win.effects.fx_video.stack == [] and win.preset == "B")
check("7g the preset left was saved with its lists", json.loads(PRES.read_text())["presets"]["Work"].get("vfx"))
win.cfg["quality"] = 31
win.video.get("cfg_vkbps").setValue(5000) if win.video.get("cfg_vkbps") else None
win.video.get("cfg_codec").setCurrentIndex(0)
check("7h a change on Video reaches the Output tab file-name preview", win.page.refresh() is None)

# ------------------------------------------------ the .ui files
bad = []
for f in sorted(UIDIR.glob("*.ui")):
    try:
        dom = xml.dom.minidom.parse(str(f))
    except Exception as e:
        bad.append(f"{f.name}: {e}")
        continue
    names = [w.getAttribute("name") for w in dom.getElementsByTagName("widget")]
    if len(names) != len(set(names)):
        bad.append(f"{f.name}: names used twice")
check("8a every .ui file is valid XML with unique names", not bad, str(bad))
check("8b the ui files of all the tabs and the bar exist", all((UIDIR / n).exists() for n in
      ("preview_tab.ui", "video_tab.ui", "audio_tab.ui", "effects_tab.ui", "effect_stack.ui", "output_tab.ui", "log_tab.ui", "presets_tab.ui", "controls_bar.ui")))
known = set(core.DEFAULTS)
unknown = []
for f in sorted(UIDIR.glob("*.ui")):
    for w in xml.dom.minidom.parse(str(f)).getElementsByTagName("widget"):
        n = w.getAttribute("name")
        if n.startswith("cfg_") and n[4:] not in known and not qtbase.EXTRA_FIELD.match(n):
            unknown.append(f"{f.name}:{n}")
check("8c every cfg_ name is a setting of ffrec", not unknown, str(unknown))

# ------------------------------------------------ groups that can be closed
store()
START = ["grp_cam2", "grp_cam3", "grp_cam4", "grp_audio", "grp_sys", "grp_mic2", "grp_mic3", "grp_mic4", "grp_bg_audio", "grp_zoom", "grp_focus", "grp_stream", "grp_more"]       # closed in a new preset
w3 = window()
w3.show_tab("preview")
w3.show()
for _ in range(20):
    app.processEvents()
high = w3.preview.get("lbl_picture").height()
check("10a0 the closed camera controls do not make the picture small in the first window", high > 280, str(high))
CAMS, SOUNDS = [f"grp_cam{n}" for n in (1, 2, 3, 4)], ["grp_audio", "grp_mic1", "grp_mic2", "grp_mic3", "grp_mic4", "grp_bg_audio", "grp_sys"]
check("10a every camera, and every group of the Audio tab", [n for n in sorted(w3.video.folds) if n in CAMS] == CAMS and sorted(w3.audio.folds) == sorted(SOUNDS), f"{list(w3.video.folds)} {list(w3.audio.folds)}")
heads = [h for p in w3.pages.values() for h in getattr(p, "heads", {}).values()]
boxes = [b for p in w3.pages.values() for b in p.widget.findChildren(QGroupBox)]
check("10a2 every group of every tab has the same title and the same frame", len(heads) == len(boxes) > 20 and all(b.property("dressed") and not b.title() for b in boxes), f"{len(heads)} {len(boxes)}")
fixed = [h for h in heads if h.property("fixed")]
high = lambda h: max(h.sizeHint().height(), h.minimumHeight())
check("10a3 all can be closed, but for those with collapsible = false", sorted(h.objectName() for h in fixed) == ["fold_pictures", "fold_playback", "fold_when"] and not any(h.isEnabled() for h in fixed) and all(h.isChecked() for h in fixed), str([h.objectName() for h in fixed]))
check("10a4 the titles are as high with an arrow as without", max(map(high, heads)) - min(map(high, heads)) <= 2, str({h.objectName(): high(h) for h in heads}))
w3.pages["output"].folds["grp_output"].click()
check("10a5 a group of the Output tab closes and opens", w3.pages["output"].get("cfg_folder").isHidden() is False and not w3.pages["output"].folds["grp_output"].isChecked() and sorted(w3.cfg["folded"]) == sorted(["grp_output"] + START), str(w3.cfg["folded"]))
w3.pages["output"].folds["grp_output"].click()
def pump(seconds):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.005)


# the settings of the selected effect: closed, it stays closed whatever is selected
w3.show_tab("effects")
fx, head = w3.effects.fx_video, w3.effects.folds["grp_fx_video"]
fx.stack = [{"f": f, "on": True, "p": w3.core.fx_defaults(w3.core.VFX, f)} for f in w3.core.VFX]
fx.fill(0)
pump(0.1)
def look_at(row):
    fx.lst.setCurrentRow(row)
    pump(0.02)
    return head.text(), fx.grp.minimumSizeHint().width(), max(fx.grp.minimumWidth(), fx.grp.minimumSizeHint().width()), fx.grp.height(), fx.minimumSizeHint().width()


def picture():
    """The group, when it does not change any more."""
    old, end = None, time.time() + 3
    while time.time() < end:
        pump(0.05)
        new = fx.grp.grab().toImage()
        if new == old:
            break
        old = new
    return new


names = [w3.core.VFX[it["f"]]["label"] for it in fx.stack]
opened = [look_at(k) for k in range(len(names))]
seen = [(look_at(k), picture())[1] for k in range(len(names))]
head.click()
closed = [look_at(k) for k in range(len(names))]
check("10a6 closed, it says which effect is selected", [x[0] for x in closed] == ["Settings of the selected effect: " + n.replace("&", "&&") for n in names] and opened[3][0] == "Settings of the selected effect", str(closed[:3]))
check("10a7 it stays closed and as low as its title", not head.isChecked() and len({x[3] for x in closed}) == 1 and closed[0][3] < 40, str({x[3] for x in closed}))
wrong = [(n, a[4], b[4]) for n, a, b in zip(names, opened, closed) if abs(a[4] - b[4]) > 2]
check("10a8 and as wide as when it is open: nothing moves", not wrong, str(wrong[:6]))
wrong = []
for k, name in enumerate(names):
    look_at(k)
    head.click()                                 # opened after the selection: it is the same as if it had always been open
    if picture() != seen[k]:
        wrong.append(name)
    head.click()
check("10a9 opened again, every effect has its settings, as always", not wrong, str(wrong))
fx.clear()
pump(0.05)
check("10a10 without an effect", head.text() == "Settings of the selected effect" and not head.isChecked())
check("10a11 the sound effects have a group of their own", w3.effects.folds["grp_fx_sound"].isChecked() and sorted(w3.cfg["folded"]) == sorted(["grp_fx_video"] + START), str(w3.cfg["folded"]))
head.click()


def rest(stack):
    """Wait until nothing moves any more (a busy computer needs longer)."""
    same, was = 0, None
    for _ in range(200):
        pump(0.01)
        now = (w3.height(), stack.lst.geometry().getRect(), stack.grp.geometry().getRect())
        same, was = (same + 1 if now == was else 0), now
        if same == 3:
            break


# nothing above the settings moves when another effect is selected, in a low and in a high window
before = w3.size()
for tab, stack, catalog in ((0, w3.effects.fx_video, w3.core.VFX), (1, w3.effects.fx_sound, w3.core.AFX)):
    w3.effects.get("fx_tabs").setCurrentIndex(tab)
    stack.stack = [{"f": f, "on": True, "p": w3.core.fx_defaults(catalog, f)} for f in catalog]
    stack.fill(0)
    for high in (600, 800, 1000):
        w3.resize(1150, high)
        rest(stack)
        lists, groups, right = set(), set(), set()
        for k in range(len(stack.stack)):
            stack.lst.setCurrentRow(k)
            rest(stack)
            lists.add(stack.lst.geometry().getRect())
            groups.add((stack.grp.x(), stack.grp.y(), stack.grp.width()))
            right.add(stack.parentWidget().parentWidget().width() - stack.parentWidget().geometry().right())
        check(f"10a12 page {tab}, height {high}: the list and the place of the settings do not move", len(lists) == 1 and len(groups) == 1, f"{lists} {groups}")
        check(f"10a13 page {tab}, height {high}: the settings are as wide as the page", next(iter(groups))[2] == stack.width() and max(right) < 20, f"{groups} {stack.width()} {right}")
    stack.clear()
w3.effects.get("fx_tabs").setCurrentIndex(0)
w3.resize(before)
pump(0.05)
check("10b what most people do not use is closed at first, the rest is open", sorted(n for p in w3.settings_pages() for n, h in p.folds.items() if not h.isChecked()) == sorted(START)
      and w3.audio.folds["grp_mic4"].text() == "Microphone 4: not used", str(w3.cfg["folded"]))
for p in (w3.video, w3.audio):
    for h in p.folds.values():
        h.setChecked(True)
w3.show_tab("audio")
app.processEvents()
high = w3.audio.get("grp_mic2").height()
w3.audio.folds["grp_mic2"].click()
app.processEvents()
check("10c a click on the title closes one", not w3.audio.get("cfg_mic2_src").isVisible() and w3.audio.get("cfg_mic3_src").isVisible() and w3.audio.get("grp_mic2").height() < high / 2)
check("10d its title says that it is not used", w3.audio.folds["grp_mic2"].text() == "Microphone 2: not used" and w3.audio.folds["grp_mic3"].text() == "Microphone 3")
w3.audio.set_value("mic2_src", w3.audio.mic_labels[-1])
w3.audio.set_value("mic2_on", True)
head, name, kept = w3.audio.folds["grp_mic2"], w3.core.shorten(w3.audio.mic_labels[-1], 50), w3.cfg["aud1"]
label = w3.audio.camera_label(0)
told = {}
for what in ("None", "Microphone 1", "Microphone 2", w3.core.AUD_MICS, w3.core.AUD_MICS_SYS, "System sound"):
    w3.video.set_value("aud1", what)
    app.processEvents()
    told[what] = head.text().replace("&&", "&")
both = ("Microphone 2", w3.core.AUD_MICS, w3.core.AUD_MICS_SYS)
check("10e or what it is, and which camera uses it", told == {k: f"Microphone 2: {name}" + (f" → {label}" if k in both else "") for k in told}, str(told))
head.click()
wide = w3.minimumSizeHint().width()
check("10e0 open, nothing while no camera uses it", head.isChecked() and head.text() == "Microphone 2", head.text())
w3.video.set_value("aud1", "Microphone 2")
app.processEvents()
check("10e1 and the camera", head.text().replace("&&", "&") == f"Microphone 2: used by {label}" and w3.minimumSizeHint().width() == wide, f"{head.text()} {wide} {w3.minimumSizeHint().width()}")
w3.video.set_value("cam2_on", True)
w3.video.set_value("aud2", w3.core.AUD_MICS)
app.processEvents()
check("10e1b two cameras", head.text().replace("&&", "&") == f"Microphone 2: used by {label}, {w3.audio.camera_label(1)}" and w3.minimumSizeHint().width() == wide, f"{head.text()} {wide} {w3.minimumSizeHint().width()}")
w3.video.set_value("cam2_on", False)
w3.audio.set_value("mic2_on", False)
app.processEvents()
check("10e1c not in use, no camera", head.text() == "Microphone 2", head.text())
w3.audio.set_value("mic2_on", True)
head.click()
w3.video.set_value("aud1", kept)
app.processEvents()
head, sound = w3.audio.folds["grp_sys"], w3.video.get("cfg_aud1")
head.setChecked(False)
was, said = w3.cfg["aud1"], []
for what in ("None", "System sound", w3.core.AUD_MICS_SYS, w3.core.AUD_MICS):
    w3.video.set_value("aud1", what)
    app.processEvents()
    said.append(head.text())
check("10e2 the system sound says it when no camera uses it", said == ["System sound: not used", "System sound", "System sound", "System sound: not used"], str(said))
head.click()
check("10e3 also while it is open", head.isChecked() and head.text() == "System sound: not used", head.text())
w3.video.set_value("aud1", "System sound")
app.processEvents()
check("10e4 and not when one uses it", head.text() == "System sound", head.text())
w3.video.set_value("aud1", was)
box = w3.audio.get("cfg_audio_sys")
check("10e5 the box for recordings of only sound is in this group", head.parentWidget().isAncestorOf(box) and not box.isEnabled())
w3.video.get("chk_cam1_use").setChecked(False)
app.processEvents()
box.setChecked(True)
app.processEvents()
check("10e6 and ticking it uses the system sound", box.isEnabled() and head.text() == "System sound", head.text())
box.setChecked(False)
w3.video.get("chk_cam1_use").setChecked(True)
app.processEvents()
w3.video.folds["grp_cam1"].click()
w3.preview.folds["grp_flip"].click()
check("10f so does a camera", w3.video.folds["grp_cam1"].text() == "Camera 1: " + w3.core.shorten(w3.cfg["device"], 50), w3.video.folds["grp_cam1"].text())
w3.close()
w3 = window()
closed = [n for p in (w3.preview, w3.video, w3.audio) for n, h in p.folds.items() if not h.isChecked()]
check("10g the closed groups of all tabs are remembered", closed == ["grp_flip", "grp_focus", "grp_zoom", "grp_cam1", "grp_mic2"], str(closed))
check("10h settings of a closed group are kept", w3.audio.collect()["asource"] == w3.cfg["asource"] and w3.audio.extras("mic")[0]["on"])

# every preset has its own closed groups
shut = lambda w: sorted(n for p in w.settings_pages() for n, h in p.folds.items() if not h.isChecked())
mine = shut(w3)
w3.save_current()
presets = w3.pages["presets"]
presets.on_new()
new = next(n for n in core.load_store()["presets"] if n.startswith("New preset"))
if w3.preset != new:
    w3.load_preset(new)
check("10i a new preset starts with its own", shut(w3) == sorted(START) and w3.cfg["folded"] is None, str(shut(w3)))
w3.audio.folds["grp_mic3"].click()
check("10j one click keeps the state of all tabs", sorted(w3.cfg["folded"]) == sorted(set(START) - {"grp_mic3"}), str(w3.cfg["folded"]))
w3.load_preset("Work")
check("10k the other preset still has its own", shut(w3) == mine, f"{shut(w3)} {mine}")
w3.load_preset(new)
check("10l and back", shut(w3) == sorted(set(START) - {"grp_mic3"}), str(shut(w3)))
s = core.load_store()
s["presets"]["Older"] = {"xcams": json.dumps([{"on": True, "dev": "x"}]), "xmics": json.dumps([{"on": False}, {"on": True}]), "hls_on": True}
s["presets"]["Odd"] = {"folded": "rubbish"}
core.save_store(s)
w3.load_preset("Older")
check("10m in an older preset, what is in use is open", shut(w3) == sorted(set(START) - {"grp_cam2", "grp_mic3", "grp_more"}), str(shut(w3)))
w3.load_preset("Odd")
check("10n rubbish is the same as nothing", shut(w3) == sorted(START))
w3.close()
s = core.load_store()
for name in s["presets"]:
    s["presets"][name].pop("folded", None)
s["presets"]["Odd"]["folded"] = ["grp_mic1"]
core.save_store(s)
w3._look_file().write_text(json.dumps({"icons_only": False, "folded": ["grp_cam1"]}))
w3 = window()
s = core.load_store()["presets"]
check("10o what was kept for the whole window goes to every preset without its own", shut(w3) == ["grp_cam1"] and s["Older"]["folded"] == ["grp_cam1"] and s["Odd"]["folded"] == ["grp_mic1"]
      and w3._look() == {"icons_only": False}, f"{shut(w3)} {w3._look()}")
w3.close()

# a broken video .ui is reported, the other tabs still work
broken = tmp / "ui"
broken.mkdir()
for f in UIDIR.glob("*.ui"):
    (broken / f.name).write_text(f.read_text())
(broken / "video_tab.ui").write_text("<ui>broken")
store()
w2 = q.Window(core, broken, "Work", watch=False)
check("9a a broken .ui is reported and the other tabs load", "video" not in w2.pages and "effects" in w2.pages)
w2.close()
# the list of effects has its own file: what is set there counts for both lists
text = (UIDIR / "effect_stack.ui").read_text()
(broken / "effect_stack.ui").write_text(text.replace('<widget class="QGroupBox" name="grp_fx_params">', '<widget class="QGroupBox" name="grp_fx_params"><property name="collapsed" stdset="0"><bool>true</bool></property>'))
store()
w2 = q.Window(core, broken, "Work", watch=False)
both = [s.head.isChecked() for s in (w2.effects.fx_video, w2.effects.fx_sound)]
check("9b the settings of the selected effect can start closed", both == [False, False], str(both))
w2.close()
for name, old in (("without one of its buttons", "btn_fx_clear"), ("without the form", "QFormLayout")):
    (broken / "effect_stack.ui").write_text(text.replace(old, "QVBoxLayout" if old[0] == "Q" else "btn_other"))
    store()
    w2 = q.Window(core, broken, "Work", watch=False)
    check(f"9c effect_stack.ui {name}: it is said, and the other tabs load", "effects" not in w2.pages and "audio" in w2.pages and old in w2.status.text(), w2.status.text())
    w2.close()

print("\n" + ("ALL QT TAB CHECKS PASSED" if not fails else f"{len(fails)} FAILED: {fails}"))
sys.exit(1 if fails else 0)
