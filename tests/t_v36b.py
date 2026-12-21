import sys, time, subprocess, re, json
src = open("/home/claude/work/t_v24.py").read()
exec(src[:src.index("app = ffrec.App()")])
app = ffrec.App()
def pump(t=0.3):
    e = time.time() + t
    while time.time() < e: app.update(); time.sleep(0.02)
ffrec.detect_modes = lambda d: {"1920x1080": [30], "1280x720": [30], "640x480": [30]}
ffrec.list_cameras = lambda: [("CamA", "/dev/video0"), ("CamB", "/dev/video2"), ("CamC", "/dev/video4")]
pump(); v = app.v; v["hw"].set(False); v["audio"].set(False)
app.xcam[0]["on"].set(True); v["layout"].set(ffrec.LAYOUT_PIP); pump(0.4)
v["shape2"].set("Circle"); v["shape1"].set("Ellipse"); v["bsize2"].set("12"); v["mx2"].set(30)
cmd = app.build_preview_command(); fg = cmd[cmd.index("-filter_complex")+1]
print("preview graph: masks", fg.count("alphamerge"), "| move:", re.findall(r"overlay=x=min\(max\(0\\\\,[^\\]*", fg)[:1])
# run the preview graph with synthetic inputs (lavfi) instead of cameras
ns = {}
exec(src[src.index("def fake_inputs"):src.index("def run(")], {"subprocess": subprocess}, ns)
c2 = ns["fake_inputs"](cmd); c2 = [x for x in c2 if x != "-nostdin"]
out_i = c2.index("pipe:1"); c3 = c2[:out_i-2] + ["-t", "2", "-f", "null", "-"]
r = subprocess.run(c3, capture_output=True, text=True); print("preview graph real run rc", r.returncode, r.stderr[-300:] if r.returncode else "")
# widget states
app.nb.select([t for t in app.nb.tabs() if app.nb.tab(t,"text")==["Preview","Video","Audio","Output","Presets","Log"][1]][0]); pump(0.4)
st = lambda w: "disabled" if w.instate(["disabled"]) else "on"
print("shape/border cam1:", st(app.cb_shape[0]), st(app.cb_bsize[0]), "| move cam1 (full):", st(app.sc_move[0][0]), "| move cam2 (inset):", st(app.sc_move[1][0]), "| cam4 (unused):", st(app.cb_shape[3]), st(app.sc_move[3][0]))
app._move_reset(1); print("after Centre:", v["mx2"].get(), v["my2"].get())
v["mx2"].set(40); v["shape2"].set("Circle"); v["bsize2"].set("7")
app._save_config(); d = json.load(open(ffrec.PRESETS_FILE))["presets"][app.preset]; print("saved:", d["shape1"], d["shape2"], d["bsize2"], d["mx2"])
v["layout"].set(ffrec.LAYOUTS[1]); pump(0.3); print("move cam2 in side-by-side:", st(app.sc_move[1][0]), "| shape:", st(app.cb_shape[1]))
v["layout"].set(ffrec.LAYOUT_TRACKS); pump(0.3); print("separate tracks: shape", st(app.cb_shape[1]))
# scale a drag: the label follows
v["layout"].set(ffrec.LAYOUT_PIP); pump(0.3); app.sc_move[1][0].set(-75); pump(0.2); print("slider -75 -> var", v["mx2"].get())
app.destroy()
app2 = ffrec.App(); print("reload:", app2.v["shape2"].get(), app2.v["bsize2"].get(), app2.v["mx2"].get(), app2.v["shape1"].get()); app2.destroy()
