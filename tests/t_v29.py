import sys, time, subprocess, re
src = open("/home/claude/work/t_v24.py").read()
exec(src[:src.index("pump()\nprint(\"tabs")])
def pump(t=0.3):
    e = time.time() + t
    while time.time() < e: app.update(); time.sleep(0.02)
ffrec.detect_modes = lambda d: {"1920x1080": [30], "1280x720": [30], "640x480": [30]}
pump(); v = app.v; v["hw"].set(False); v["audio"].set(False); v["res"].set("1280x720")
print("box_s1 camera:", v["box_s1"].get())
for name, path in (("X11", "screen:x11:1920x1080+0+0"), ("Way", "screen:wayland")):
    app.cam_map[name] = path; v["device"].set(name); app._on_camera_change(); pump(0.4)
    print(name, "kind", app.src_kind(), "| reselect mapped:", app.row_reselect.winfo_ismapped(), "| box_s1:", v["box_s1"].get(),
          "| reset disabled:", app.btn_zreset.instate(["disabled"]))
app._box_touch(0); v["box_s1"].set("Solid"); v["device"].set(list(app.cam_map)[0]); app._on_camera_change(); pump(0.3)
v["device"].set("Way"); app._on_camera_change(); pump(0.3); print("touched -> stays", v["box_s1"].get())
v["box_touched"].set(""); v["device"].set(list(app.cam_map)[0]); app._on_camera_change(); pump(0.3)
print("camera again box_s1:", v["box_s1"].get(), "| reset disabled:", app.btn_zreset.instate(["disabled"]))
# reset for camera: zoom changes then reset
v["zoom_digital"].set(2.5); v["pan_x"].set(0.4); pump(0.2); app.btn_zreset.invoke(); pump(0.3)
print("after reset zoom/pan:", v["zoom_digital"].get(), v["pan_x"].get())
app.xcam[0]["on"].set(True); app.ctl_var.set(app._ctl_label(1)); app._on_ctl_pick(); pump(0.3)
print("camera 2 reset disabled:", app.btn_zreset.instate(["disabled"]))
app.destroy()
