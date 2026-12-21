import sys, time, random, importlib.util, traceback, subprocess
spec = importlib.util.spec_from_file_location("ffrec", "/home/claude/work/appimage/ffrec.v62.py")
ffrec = importlib.util.module_from_spec(spec); sys.modules["ffrec"] = ffrec; spec.loader.exec_module(ffrec)
ffrec.list_cameras = lambda: [("CamA", "/dev/video0"), ("CamB", "/dev/video2"), ("CamC", "/dev/video4"), ("CamD", "/dev/video6")]
ffrec.detect_modes = lambda d: {"1280x720": [30], "640x480": [30]}
ffrec.CONFIG_FILE = "/tmp/ffrec_fz.json"; subprocess.run(["rm","-f",ffrec.CONFIG_FILE])
errs = []
app = ffrec.App()
app.report_callback_exception = lambda *a: errs.append("".join(traceback.format_exception(*a)))
def pump(t=0.05):
    e = time.time() + t
    while time.time() < e: app.update(); time.sleep(0.005)
pump(0.3)
random.seed(int(sys.argv[1]) if len(sys.argv) > 1 else 1)
v = app.v; bad = 0
for step in range(400):
    a = random.choice(["pos", "pos", "pos", "use", "layout", "ctl", "main"])
    try:
        if a == "pos":
            if random.random() < 0.15: app.v["pip_grid"].set(random.choice(ffrec.PIP_GRIDS))
            b = app.pos_btns[random.randrange(4)]; b[random.choice(list(b))].invoke()
        elif a == "use": app.xcam[random.randrange(3)]["on"].set(random.random() < .6)
        elif a == "layout": v["layout"].set(random.choice(ffrec.LAYOUTS))
        elif a == "ctl":
            ids = app._ctl_ids(); app.ctl_var.set(app._ctl_label(random.choice(ids))); app._on_ctl_pick()
        else: v["device"].set(random.choice(["CamA", "CamB", "CamC", "CamD"])); app._on_camera_change()
    except Exception:
        errs.append("ACTION %s: %s" % (a, traceback.format_exc()))
    pump()
    ids = app._ctl_ids()
    pos = [app._pos_of(i) for i in ids]
    if len(set(pos)) != len(pos): print("DUP positions", step, a, ids, pos); bad += 1
    # greyed-out check: in PiP with cameras in use, every camera in use must have some enabled button
    if v["layout"].get() == ffrec.LAYOUT_PIP and len(ids) > 1:
        for i in ids:
            st = [str(b.cget("state")) for b in app.pos_btns[i].values()]
            if all(s == "disabled" for s in st): print("ALL GREY cam", i+1, step, a); bad += 1
    # camera selection widgets
    if len(ids) > 1 and app.cb_ctl.instate(["disabled"]): print("CTL combobox greyed with", ids, step); bad += 1
    if any(r["on"].get() for r in app.xcam) and app.cb_layout.instate(["disabled"]): print("layout greyed", step); bad += 1
print("bad:", bad, "| exceptions:", len(errs))
for e in errs[:3]: print(e[-900:])
app.destroy()
