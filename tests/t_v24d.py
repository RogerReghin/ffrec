import sys, time, subprocess, importlib.util, os, json, re
src = open("/home/claude/work/t_v24.py").read()
exec(src[:src.index("pump()\nprint(\"tabs")])
ns = {}
exec(src[src.index("def fake_inputs"):src.index("def run(")], {"subprocess": subprocess}, ns)
def pump(t=0.3):
    e = time.time() + t
    while time.time() < e: app.update(); time.sleep(0.02)
pump(); v = app.v
v["hw"].set(False); v["res"].set("1920x1080")
# 1) wayland widths
app.cam_map["Screen"] = "screen:wayland"; v["device"].set("Screen")
app.last_screen = (1366, 768)
for want in ((1106, 540), (1366, 768), (480, 270), (1920, 1080)):
    app._video_input(30, want=want)
    print("wayland want", want, "-> feed", app._feed_size, "w%8:", app._feed_size[0] % 8)
c = app.build_command("/tmp/t24/w.mp4")
print("recording scales to output:", [x for x in c if x.startswith("scale=")])
app.cam_map.pop("Screen"); v["device"].set("CamA"); app._on_camera_change(); pump()
# 2) boxes + colours
app.xcam[0]["on"].set(True); app.xcam[1]["on"].set(True)
v["layout"].set(ffrec.LAYOUT_PIP); v["box_c1"].set("#ff0000"); v["box_c2"].set("#00ff00"); v["box_c3"].set("#0000ff")
c = app.build_command("/tmp/t24/box.mp4")
fc = c[c.index("-filter_complex")+1]
print("boxes:", re.findall(r"drawbox=[^,\[]*", fc))
v["box_on"].set(False); fc = app.build_command("/tmp/t24/box.mp4"); print("boxes off:", "drawbox" in " ".join(fc)); v["box_on"].set(True)
print("swatch colours:", [(k, b.cget("bg")) for k, b in app.swatches][:4], "| swatch state PiP:", [b.cget("state") for k,b in app.swatches][:1])
# 3) tracks
v["layout"].set(ffrec.LAYOUT_TRACKS); pump(0.2)
print("container after tracks layout:", v["container"].get(), "| combobox disabled:", app.cb_container.instate(["disabled"]), "| note:", app.lbl_container_note.cget("text"))
print("swatch state in tracks:", app.swatches[0][1].cget("state"))
v["container"].set("mp4"); pump(0.1); print("tried mp4 ->", v["container"].get())
out = "/tmp/t24/tracks.mkv"
if os.path.exists(out): os.remove(out)
c = app.build_command(out)
print("tracks cmd tail:", c[c.index("-filter_complex")+2:])
c2 = [x for x in ns["fake_inputs"](c) if x != "-nostdin"]; fin = []
for x in c2:
    if x == out: fin += ["-t", "2", x]
    else: fin.append(x)
r = subprocess.run(["ffmpeg", "-y"] + fin[1:], capture_output=True, text=True, timeout=120)
print("rc", r.returncode)
print(subprocess.run(["ffprobe","-v","error","-show_entries","stream=index,codec_type,width,height:stream_tags=title","-of","csv=p=0",out],capture_output=True,text=True).stdout)
# 4) layout change restarts a running preview
started = []
app._restart_preview = lambda: started.append(v["layout"].get())
app.preview_proc = object()
v["layout"].set(ffrec.LAYOUT_GRID); pump(0.8)
v["box_c2"].set("#ffff00"); pump(0.8)
print("preview restarts requested for:", started)
app.preview_proc = None
# 5) checkbox below the buttons
app.nb.select([t for t in app.nb.tabs() if app.nb.tab(t,"text")==["Preview","Video","Audio","Output","Presets","Log"][0]][0]); pump(0.3)
cb = [w for w in app.nb.nametowidget(app.nb.tabs()[0]).winfo_children()[0].winfo_children() if isinstance(w, ffrec.ttk.Checkbutton)][0]
print("checkbox row:", cb.grid_info()["row"], "text:", cb.cget("text"))
app.destroy()
