"""Everything the user can set must come back after closing and reopening the app."""
import sys, time, json
src = open("/home/claude/work/t_v24.py").read()
exec(src[:src.index("app = ffrec.App()")])
ffrec.list_cameras = lambda: [("Cam A (/dev/video0)", "/dev/video0"), ("Cam B (/dev/video2)", "/dev/video2"),
                              ("Cam C (/dev/video4)", "/dev/video4"), ("Cam D (/dev/video6)", "/dev/video6")]
ffrec.detect_modes = lambda d: {"1920x1080": [30, 15], "1280x720": [30, 15], "640x480": [30]}
ffrec.list_microphones = lambda: [("Mic 1", "mic1"), ("Mic 2", "mic2"), ("Mic 3", "mic3")]
def boot(fn=None):
    a = ffrec.App()
    e = time.time() + 0.8
    while time.time() < e: a.update(); time.sleep(0.02)
    return a
def snap(a):
    s = {k: var.get() for k, var in a.v.items()}
    s["xcam"] = [(r["on"].get(), r["dev"].get(), r["res"].get(), r["fps"].get()) for r in a.xcam]
    s["xmic"] = [(r["on"].get(), r["src"].get(), r["gain"].get(), r["delay"].get()) for r in a.xmic]
    a._store_ctl()
    s["camcfg"] = [{k: a.cams[i]["cfg"][k] for k in ffrec.PER_CAM_KEYS} for i in range(4)]
    s["ctl_values"] = list(a.cb_ctl["values"])
    s["preset"] = a.preset
    return s
a = boot(); v = a.v
a.update()
for i in range(3): a.xcam[i]["on"].set(True)
a.xcam[0]["dev"].set("Cam B (/dev/video2)"); a.xcam[1]["dev"].set("Cam C (/dev/video4)"); a.xcam[2]["dev"].set("Cam D (/dev/video6)")
a.xcam[0]["res"].set("640x480"); a.xcam[1]["res"].set("1280x720"); a.update()
v["layout"].set(ffrec.LAYOUT_PIP); v["pip_grid"].set("5x5"); a.update()
for i, code in enumerate(("full", "0,4", "4,0", "2,2")): a._set_pos(i, code)
for i in range(4):
    v[ffrec.SHAPE_KEYS[i]].set(ffrec.SHAPES[(i + 1) % 4]); v[ffrec.BSIZE_KEYS[i]].set(str(5 + i))
    v[ffrec.MX_KEYS[i]].set(10 * i - 20); v[ffrec.MY_KEYS[i]].set(35 - 10 * i)
    v[ffrec.VDELAY_KEYS[i]].set(100 * (i + 1)); v[ffrec.BOX_KEYS[i]].set(["#ff0000", "#00ff00", "#0000ff", "#ffff00"][i])
    v[ffrec.BOXS_KEYS[i]].set(["Transparent", "Solid", "None", "Solid"][i])
for i in range(3):
    a.xmic[i]["on"].set(True); a.xmic[i]["src"].set(f"Mic {i + 1}"); a.xmic[i]["gain"].set(50 + 20 * i); a.xmic[i]["delay"].set(100 * i + 50)
v["audio_delay"].set(120); v["quality"].set(25); v["hw"].set(False); v["container"].set("mkv")
v["res"].set("1280x720"); v["fps"].set("15")
v["zoom_digital"].set(2.0); v["pan_x"].set(0.3); v["flip_h"].set(True)
a._select_ctl(2); a.v["zoom_digital"].set(3.0); a.v["flip_v"].set(True); a._select_ctl(0)
a.update()
before = snap(a)
a._on_close()
bad_total = 0
for rep in (1, 2, 3):
    b = boot(); after = snap(b)
    diff = {k: (before[k], after[k]) for k in before if before[k] != after[k]}
    print(f"reopen {rep}: {'OK, all %d settings identical' % len(before) if not diff else 'DIFFERENT: %s' % diff}")
    bad_total += bool(diff)
    b._on_close()
print("PERSISTENCE", "FAILED" if bad_total else "PASSED")
