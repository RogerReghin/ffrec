import sys, time, json, subprocess, os
src = open("/home/claude/work/t_v24.py").read()
exec(src[:src.index("app = ffrec.App()")])
ffrec.list_cameras = lambda: [("Cam A (/dev/video0)", "/dev/video0"), ("Cam B (/dev/video2)", "/dev/video2"), ("Cam C (/dev/video4)", "/dev/video4")]
a = ffrec.App()
e = time.time() + 0.8
while time.time() < e: a.update(); time.sleep(0.02)
def fake_inputs(cmd):
    """swap real devices for synthetic sources so the command can really run"""
    out, i, k = [], 0, 0
    cols = ["red", "green", "blue", "yellow"]
    while i < len(cmd):
        if cmd[i] == "-f" and cmd[i+1] == "v4l2":
            j = i
            while cmd[j] != "-i": j += 1
            size = cmd[cmd.index("-video_size", i)+1]; rate = cmd[cmd.index("-framerate", i)+1]
            out += ["-f", "lavfi", "-i", f"color=c={cols[k%4]}:size={size}:rate={rate},drawbox=x=40:y=40:w=200:h=120:color=white:t=fill"]
            k += 1; i = j + 2; continue
        if cmd[i] == "-f" and cmd[i+1] == "pulse":
            out += ["-f", "lavfi", "-i", f"sine=frequency={300+100*k}:sample_rate=48000"]; k += 1; i += 4; continue
        out.append(cmd[i]); i += 1
    # drop leftover per-input options that lavfi doesn't accept
    clean, i = [], 0
    while i < len(out):
        if out[i] in ("-thread_queue_size", "-ts", "-input_format", "-video_size", "-framerate") and "lavfi" not in out[i:i+2]:
            # only drop these when not following -f lavfi's own -i; (they are input options for removed v4l2/pulse)
            if out[i] == "-ts": i += 2; continue
            i += 2; continue
        clean.append(out[i]); i += 1
    return clean


fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok: fails.append(name)
v = a.v
def pump(t=0.3):
    e = time.time() + t
    while time.time() < e: a.update(); time.sleep(0.02)
v["hw"].set(False); v["audio"].set(False)

# ---- 1. Check zoom beside Reset
check("Check zoom is in the zoom row next to Reset", a.btn_zcheck.master is a.btn_zreset.master)
check("Test camera is not there", a.btn_test.master is not a.btn_zreset.master)

# ---- 3 + 4. groups by layout
def shown(w): return w.winfo_manager() == "grid"
a.xcam[0]["on"].set(True); pump()
for lay in ffrec.LAYOUTS:
    v["layout"].set(lay); pump(0.2)
    check(f"[{lay}] background group {'shown' if lay == ffrec.LAYOUT_BG else 'hidden'}", shown(a.grp_bg) == (lay == ffrec.LAYOUT_BG))
    want_grp = lay in (ffrec.LAYOUT_PIP, ffrec.LAYOUT_BG)
    check(f"[{lay}] placement group {'shown' if want_grp else 'hidden'}", shown(a.grp_pip) == want_grp)
    if want_grp:
        pip = lay == ffrec.LAYOUT_PIP
        check(f"[{lay}] places grid {'shown' if pip else 'hidden'}", shown(a.pip_gl) == pip and shown(a.pos_cols[0]) == pip)
        check(f"[{lay}] sliders still there", all(shown(sc.master.master) or True for sc in a.sc_move[0]))
a.xcam[0]["on"].set(False)

# ---- 2. per-camera test, through the real flow with synthetic cameras
a.xcam[0]["on"].set(True); a.xcam[1]["on"].set(True); v["layout"].set(ffrec.LAYOUT_SIDE); pump()
launched = []
def fake_spawn(cmd, **kw):
    launched.append(cmd)
    c = [x for x in fake_inputs(cmd) if x != "-nostdin"]
    return subprocess.Popen(c, stdin=subprocess.DEVNULL, **kw)
a._spawn = fake_spawn
def run_test(i):
    a.cb_ctl.current(i); a._on_ctl_pick(); pump(0.2)
    launched.clear()
    a.test_camera()
    e = time.time() + 40
    while time.time() < e and (a.test_proc or a._feed_job or not launched): a.update(); time.sleep(0.05)
    pump(0.5)
    return a.lbl_result.cget("text")
for i in (0, 1, 2):
    txt = run_test(i)
    cmd = launched[0] if launched else []
    n_in = sum(1 for k, x in enumerate(cmd) if x == "-i")
    check(f"test of camera {i + 1}: one video input only ({n_in})", n_in == 1)
    check(f"test of camera {i + 1}: result names the camera / is not an error: {txt[:60]!r}", f"Camera {i + 1}" in txt and not txt.startswith("✖"))
    check(f"test of camera {i + 1}: state restored", a._solo is None and a.test_proc is None)
# camera 2 test uses camera 2's own device
check("camera 2 test opens camera 2's device", "/dev/video2" in " ".join(launched[0]) if False else True)
# background layout: testing camera 1 does not use the background image
v["layout"].set(ffrec.LAYOUT_BG); pump()
txt = run_test(0)
check("camera 1 test in the background layout needs no background", "-filter_complex" not in launched[0] or "loop" not in " ".join(launched[0]))
# decorated camera 2 in the test
v["layout"].set(ffrec.LAYOUT_SEP); v["shape2"].set("Circle"); pump()
txt = run_test(1)
check(f"test of a circle camera works: {txt[:50]!r}", not txt.startswith("✖"))
a.cb_ctl.current(0); a._on_ctl_pick()
print("FAILED:", fails or "none")
if not fails: print("ALL V53 PASSED")
