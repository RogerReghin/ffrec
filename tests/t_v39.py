import sys, time, json
src = open("/home/claude/work/t_v24.py").read()
exec(src[:src.index("app = ffrec.App()")])
ffrec.list_cameras = lambda: [("CamA", "/dev/video0"), ("CamB", "/dev/video2"), ("CamC", "/dev/video4"), ("CamD", "/dev/video6")]
def run(fn):
    a = ffrec.App()
    e = time.time() + 0.6
    while time.time() < e: a.update(); time.sleep(0.02)
    r = fn(a); a.destroy(); return r
ok = True
for N in (2, 3, 4, 5):
    def setup(a):
        for i in range(3): a.xcam[i]["on"].set(True)
        a.v["layout"].set(ffrec.LAYOUT_PIP); a.v["pip_grid"].set(f"{N}x{N}"); a.update()
        a._set_pos(0, "full"); a._set_pos(1, f"0,{N-1}"); a._set_pos(2, f"{N-1},0"); a._set_pos(3, f"{N-1},{N-1}")
        pos = [a.v[k].get() for k in ffrec.POS_KEYS]; a._save_config(); return pos
    want = run(setup)
    got = run(lambda a: [a.v[k].get() for k in ffrec.POS_KEYS])
    got2 = run(lambda a: [a.v[k].get() for k in ffrec.POS_KEYS])  # and again
    print(N, want, "->", got, got2, "OK" if want == got == got2 else "CHANGED"); ok &= want == got == got2
print("all kept:", ok)
