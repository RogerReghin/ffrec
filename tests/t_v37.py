import sys, time, subprocess, re, itertools
src = open("/home/claude/work/t_v24.py").read()
exec(src[:src.index("pump()\nprint(\"tabs")])
ns = {}
exec(src[src.index("def fake_inputs"):src.index("def run(")], {"subprocess": subprocess}, ns)
def pump(t=0.3):
    e = time.time() + t
    while time.time() < e: app.update(); time.sleep(0.02)
ffrec.detect_modes = lambda d: {"1920x1080": [30], "1280x720": [30], "640x480": [30]}
pump(); v = app.v; v["hw"].set(False); v["audio"].set(False); v["res"].set("1920x1080"); v["fps"].set("30")
# geometry: every place, extreme offsets, inset of the size the app really uses
bad = 0
for N in (2, 3, 4, 5):
    for (W, H) in ((1920, 1080), (1280, 720), (640, 360)):
        small = ffrec.layout_cells(ffrec.LAYOUT_PIP, W, H, 2, ["full", "0,0"], N)[1]
        boxes = []
        for r in range(N):
            for c in range(N):
                x0, y0, cw, ch = ffrec.pip_cell(f"{r},{c}", W, H, N)
                w, h = small[0] * 0 + min(small[0], small[1] * 16 / 9), small[1]  # a 16:9 picture in the box
                for fx, fy in ((-1, -1), (1, 1), (-1, 1), (1, -1)):
                    x = x0 + (cw - w) * (1 + fx) / 2; y = y0 + (ch - h) * (1 + fy) / 2
                    assert 0 <= x and x + w <= W and 0 <= y and y + h <= H, (N, W, r, c)
                    boxes.append((r, c, x, y, w, h))
        by = {}
        for b in boxes: by.setdefault((b[0], b[1]), []).append(b)
        for a, bb in itertools.combinations(by, 2):
            for p in by[a]:
                for q in by[bb]:
                    if p[2] < q[2] + q[4] - 1e-6 and q[2] < p[2] + p[4] - 1e-6 and p[3] < q[3] + q[5] - 1e-6 and q[3] < p[3] + p[5] - 1e-6: bad += 1
        print(f"N={N} {W}x{H}: inset {small[0]}x{small[1]}, room to move ±{(ffrec.pip_cell('0,0',W,H,N)[2]-small[0])/2:.0f}px  overlaps at extremes: {bad}")
# render: 4 cameras in a 4x4 grid, all pushed against the places' edges toward each other
app.xcam[0]["on"].set(True); app.xcam[1]["on"].set(True); app.xcam[2]["on"].set(True)
v["layout"].set(ffrec.LAYOUT_PIP); v["pip_grid"].set("4x4"); pump(0.4)
app._set_pos(0, "full"); app._set_pos(1, "1,1"); app._set_pos(2, "1,2"); app._set_pos(3, "2,1")
for k, sh in ((2, "Circle"), (3, "Rounded rectangle"), (4, "Ellipse")): v[f"shape{k}"].set(sh)
v["mx2"].set(100); v["my2"].set(100); v["mx3"].set(-100); v["my3"].set(100); v["mx4"].set(100); v["my4"].set(-100)
out = "/tmp/t24/p37.mp4"; c = app.build_command(out)
c2 = [x for x in ns["fake_inputs"](c) if x != "-nostdin"]; fin = []
for x in c2: fin += (["-t", "2", x] if x == out else [x])
r = subprocess.run(["ffmpeg", "-y"] + fin[1:], capture_output=True, text=True); print("render rc", r.returncode, r.stderr[-300:] if r.returncode else "")
subprocess.run(["ffmpeg","-y","-v","error","-ss","1.0","-i",out,"-frames:v","1","/tmp/t24/p37.png"])
app.destroy()
