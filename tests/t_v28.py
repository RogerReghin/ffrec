import sys, time, subprocess, importlib.util, os, re, json
src = open("/home/claude/work/t_v24.py").read()
exec(src[:src.index("pump()\nprint(\"tabs")])
ns = {}
exec(src[src.index("def fake_inputs"):src.index("def run(")], {"subprocess": subprocess}, ns)
def pump(t=0.3):
    e = time.time() + t
    while time.time() < e: app.update(); time.sleep(0.02)
ffrec.detect_modes = lambda d: {"1920x1080": [30], "1280x720": [30], "640x480": [30], "320x240": [30]}
pump(); v = app.v; v["hw"].set(False); v["res"].set("1280x720"); v["audio"].set(False)
code = open("/home/claude/work/appimage/ffrec.v30.py").read()
print("1) geometry calls in the source:", [l.strip() for l in code.splitlines() if ".geometry(" in l and not l.strip().startswith("#")])
print("   requested size:", app.winfo_reqwidth(), "x", app.winfo_reqheight())

print("2) places grids")
app.xcam[0]["on"].set(True); app.xcam[1]["on"].set(True); v["layout"].set(ffrec.LAYOUT_PIP); pump(0.3)
print("   grid values:", list(app.cb_pipgrid["values"]), "state:", app.cb_pipgrid.instate(["disabled"]))
for g in ffrec.PIP_GRIDS:
    v["pip_grid"].set(g); pump(0.3); n = int(g[0])
    pos = [v[k].get() for k in ffrec.POS_KEYS]
    ids = app._ctl_ids(); used = [app._pos_of(i) for i in ids]
    print(f"   {g}: buttons/camera {len(app.pos_btns[0])} (expect {n*n+1}) | positions {pos} | unique {len(set(used))==len(used)}")
v["pip_grid"].set("5x5"); pump(0.2)
app._set_pos(1, "0,0"); app._set_pos(2, "2,4"); app._set_pos(0, "full")
c = app.build_command("/tmp/t24/g5.mp4"); g = c[c.index("-filter_complex")+1]
print("   5x5 overlays:", re.findall(r"overlay=[^\[;]*", g))
v["pip_grid"].set("2x2"); pump(0.2); print("   -> 2x2 positions:", [v[k].get() for k in ffrec.POS_KEYS[:3]])
c = app.build_command("/tmp/t24/g2.mp4"); g = c[c.index("-filter_complex")+1]; print("   2x2 overlays:", re.findall(r"overlay=[^\[;]*", g))
v["pip_grid"].set("4x4"); pump(0.2); app._set_pos(1, "1,2"); app._set_pos(2, "3,0")
out = "/tmp/t24/g4.mp4"; c = app.build_command(out)
c2 = [x for x in ns["fake_inputs"](c) if x != "-nostdin"]; fin = []
for x in c2: fin += (["-t", "1", x] if x == out else [x])
r = subprocess.run(["ffmpeg", "-y"] + fin[1:], capture_output=True, text=True); print("   4x4 real run rc", r.returncode)
# old config names are converted
print("   legacy 'tr' in 3x3 ->", ffrec.pip_code("tr", 3), "| 'br' in 5x5 ->", ffrec.pip_code("br", 5), "| 3x3 '1,1' -> 5x5", ffrec.pip_code("1,1", 5, 3))
app.nb.select([t for t in app.nb.tabs() if app.nb.tab(t,"text")==["Preview","Video","Audio","Output","Presets","Log"][1]][0]); v["pip_grid"].set("5x5"); pump(0.4)
subprocess.run(["import", "-window", "root", "/tmp/t24/v28_pip.png"])

print("3) 'Choose what to share' visibility")
app.nb.select([t for t in app.nb.tabs() if app.nb.tab(t,"text")==["Preview","Video","Audio","Output","Presets","Log"][0]][0]); pump(0.2)
print("   main = camera:", app.row_reselect.winfo_ismapped())
app.cam_map["Screen"] = "screen:wayland"; v["device"].set("Screen"); app._on_camera_change(); pump(0.4)
print("   main = wayland screen, controls for main:", app.row_reselect.winfo_ismapped())
app.ctl_var.set(app._ctl_label(1)); app._on_ctl_pick(); pump(0.3)
print("   controls for camera 2:", app.row_reselect.winfo_ismapped())
app.ctl_var.set(app._ctl_label(0)); app._on_ctl_pick(); pump(0.3)
print("   back to main screen:", app.row_reselect.winfo_ismapped())

print("4) screen share turns controls off")
st = lambda w: str(w.cget("state")) if not hasattr(w, "instate") else ("disabled" if w.instate(["disabled"]) else "normal")
print("   zoom/pan/flip/focus disabled:", [st(app.zoom_scale), st(app.cb_zoom_mode), st(app.pan_widgets[0][2]), st(app.pan_widgets[1][2]), st(app.chk_flip_h), st(app.chk_flip_v), st(app.chk_af), st(app.focus_scale), st(app.btn_zreset)])
print("   values:", {k: v[k].get() for k in ("zoom_digital","pan_x","pan_y","flip_h","flip_v","autofocus")}, "| pref", app._zoom_pref)
# stored camera-era values must not reach a screen recording
app.cams[0]["cfg"].update({"zoom_digital": 3.0, "flip_h": True, "pan_x": 0.5})
app.ctl_var.set(app._ctl_label(1)); app._on_ctl_pick(); pump(0.2)
cmd = app.build_command("/tmp/t24/s.mp4")
fcg = cmd[cmd.index("-filter_complex")+1] if "-filter_complex" in cmd else " ".join(cmd)
print("   screen recording filters have crop/flip:", ("crop" in fcg) or ("hflip" in fcg))
app.ctl_var.set(app._ctl_label(0)); app._on_ctl_pick(); pump(0.2)
print("   re-selecting the screen resets:", {k: v[k].get() for k in ("zoom_digital","pan_x","flip_h")})
v["device"].set("CamA"); app._on_camera_change(); pump(0.3)
print("   back to a camera, controls enabled:", [st(app.zoom_scale), st(app.chk_flip_h)])

print("5) Auto resolution = smallest mode not enlarged to fill its box")
M = {"1920x1080": [30], "1280x720": [30], "640x480": [30], "320x240": [30]}
for cell in ((480, 270), (320, 180), (640, 1080), (960, 540), (1920, 1080), (160, 90), (2560, 1440)):
    print("   cell", cell, "->", ffrec.pick_mode_for(M, cell)[0])
app.destroy()
