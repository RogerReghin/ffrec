import sys, time, subprocess, importlib.util, os, json
src = open("/home/claude/work/t_v24.py").read()
exec(src[:src.index("pump()\nprint(\"tabs")])
ns = {}
exec(src[src.index("def fake_inputs"):src.index("def run(")], {"subprocess": subprocess}, ns)
def pump(t=0.3):
    e = time.time() + t
    while time.time() < e: app.update(); time.sleep(0.02)
orig = app._spawn
def spawn(cmd, **kw):
    c = ns["fake_inputs"](cmd)
    c2 = []
    for i, x in enumerate(c):
        if x == "-f" and c[i+1] == "lavfi": c2.append("-re")
        c2.append(x)
    return orig(c2, **kw)
app._spawn = spawn
pump()
v = app.v; v["hw"].set(False); v["res"].set("1280x720"); v["fps"].set("30"); v["stop_delay"].set(0)
v["folder"].set("/tmp/t24/rec"); v["template"].set("ui_{res}")
for lay, tag in ((ffrec.LAYOUT_GRID, "grid"), (ffrec.LAYOUT_SEP, "sep")):
    v["layout"].set(lay); app.xcam[0]["on"].set(True); app.xcam[1]["on"].set(True)
    app.xmic[0]["on"].set(True)
    v["template"].set(f"ui_{tag}")
    app.nb.select([t for t in app.nb.tabs() if app.nb.tab(t,"text")==["Preview","Video","Audio","Output","Presets","Log"][0]][0]); pump(0.3)
    app.start(); pump(2.0)
    print(f"[{tag}] recording:", bool(app.proc), "| photo shown:", app._photo is not None,
          "| locked layout:", str(app.cb_layout.cget("state")), "| cam2 chk disabled:", app.xcam_chk[0].instate(["disabled"]))
    app.geometry("900x650"); pump(1.0)            # shrink while recording: picture must follow
    print("   box", app._box_size, "photo", (app._photo.width(), app._photo.height()) if app._photo else None)
    pump(1.0); app.stop(); t0 = time.time()
    while app.proc and time.time() - t0 < 15: pump(0.2)
    print("   finished:", not app.proc, "| status:", app.lbl_status.cget("text"), "| saved label:", app.lbl_saved.cget("text"))
    log = app.log.get("1.0", "end")
    print("   log:", [l for l in log.splitlines() if "saved" in l.lower() or "Saved" in l])
    app.geometry("1200x800"); pump(0.5)
print(sorted(os.listdir("/tmp/t24/rec")))
for f in sorted(os.listdir("/tmp/t24/rec")):
    pr = subprocess.run(["ffprobe","-v","error","-show_entries","stream=codec_type,width,height:format=duration","-of","csv=p=0",f"/tmp/t24/rec/{f}"],capture_output=True,text=True).stdout.split()
    print(f, pr)
app.destroy()
