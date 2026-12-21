import sys, time, subprocess, re
src = open("/home/claude/work/t_v24.py").read()
exec(src[:src.index("pump()\nprint(\"tabs")])
def pump(t=0.4):
    e = time.time() + t
    while time.time() < e: app.update(); time.sleep(0.02)
ffrec.detect_modes = lambda d: {"1920x1080": [30], "1280x720": [30], "640x360": [30], "640x480": [30]}
pump(); v = app.v; v["hw"].set(False); v["audio"].set(False); v["res"].set("1920x1080"); v["fps"].set("30"); app._detect_modes(); pump(0.3)
app.nb.select([t for t in app.nb.tabs() if app.nb.tab(t,"text")==["Preview","Video","Audio","Output","Presets","Log"][0]][0])
prev = None
for geo in ("900x650", "1100x760", "1500x900", "1900x1100", "1100x760"):
    app.geometry(geo); pump(0.8)
    box = app._box(); dims = app._preview_dims()
    c = app.build_preview_command()
    mode = c[c.index("-video_size") + 1] if "-video_size" in c else "?"
    vf = c[c.index("-vf") + 1] if "-vf" in c else ""
    print(f"window {geo}: preview area {app._box_size} -> asked size {dims} | camera mode {mode} | {vf[:50]}")
# a running preview follows a resize (real pipe; the camera replaced by a test picture)
ns = {}
exec(src[src.index("def fake_inputs"):src.index("def run(")], {"subprocess": subprocess}, ns)
_orig = app.build_preview_command
app.build_preview_command = lambda: [x for x in ns["fake_inputs"](_orig()) if x != "-nostdin"]
app.geometry("1100x760"); pump(0.8)
app._start_preview(); pump(2.5)
r = app.frame_reader; print("running preview frame:", (r.w, r.h) if r else None, "| expected", app._preview_dims())
app.geometry("1900x1100"); pump(3.5)
r = app.frame_reader; print("after enlarging:", (r.w, r.h) if r else None, "| expected", app._preview_dims())
app.geometry("1000x700"); pump(3.5)
r = app.frame_reader; print("after shrinking:", (r.w, r.h) if r else None, "| expected", app._preview_dims())
app._stop_preview(); app.destroy()
