import sys, time, json
src = open("/home/claude/work/t_v24.py").read()
exec(src[:src.index("app = ffrec.App()")])
import tkinter.messagebox as mb
CAMS = {"2": [("Cam A (/dev/video0)", "/dev/video0"), ("Cam B (/dev/video2)", "/dev/video2")],
        "3": [("Cam A (/dev/video0)", "/dev/video0"), ("Cam B (/dev/video2)", "/dev/video2"), ("Cam C (/dev/video4)", "/dev/video4")]}
def session(nc, fn):
    ffrec.list_cameras = lambda: CAMS[nc]
    a = ffrec.App()
    e = time.time() + 0.8
    while time.time() < e: a.update(); time.sleep(0.02)
    r = fn(a)
    return a, r
def state(a):
    return {"on": [r["on"].get() for r in a.xcam], "dev": [r["dev"].get() for r in a.xcam], "ctl": list(a.cb_ctl["values"]), "layout": a.v["layout"].get()}
for nc in ("3", "2"):
    def setup(a):
        a.xcam[0]["on"].set(True)
        if nc == "3": a.xcam[1]["on"].set(True)
        a.v["layout"].set(ffrec.LAYOUT_PIP); a.v["shape2"].set("Circle"); a.v["mx2"].set(40); a.update()
        a._on_ctl_pick()
        return state(a)
    a, before = session(nc, setup)
    a._on_close()   # the real close path
    for rep in (1, 2):
        a2, after = session(nc, lambda a: state(a))
        print(nc, "cams | before:", before["on"], before["dev"], before["ctl"])
        print(nc, "cams | reopen", rep, ":", after["on"], after["dev"], after["ctl"], "OK" if after["on"] == before["on"] and len(after["ctl"]) == len(before["ctl"]) else "LOST")
        a2._on_close()
