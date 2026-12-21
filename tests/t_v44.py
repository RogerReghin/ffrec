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


os.makedirs("/tmp/t42", exist_ok=True)
fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok: fails.append(name)


v = a.v; v["hw"].set(False)
a.xcam[0]["on"].set(True); a.xcam[1]["on"].set(True); a.update()
def inputs(c): return [c[i+1] for i,x in enumerate(c) if x=="-i"]
for lay in (ffrec.LAYOUT_SEP, ffrec.LAYOUT_TRACKS):
    v["layout"].set(lay); a.update()
    for ctl in (0, 1, 2, 3):
        ids = a._ctl_ids()
        if ctl not in ids: continue
        a._select_ctl(ctl); a.update()
        pc = a.build_preview_command()
        want = a._path_of(ctl)
        check(f"[{lay}] preview of camera {ctl+1} opens {want}: {inputs(pc)}", inputs(pc) == [want])
        rc = a.build_command("/tmp/t42/pv.mkv", preview=True)
        fc = rc[rc.index("-filter_complex")+1]
        k = ids.index(ctl)
        check(f"[{lay}] recording preview taps m{k}", f"[m{k}]split=2" in fc)
        # really run the recording command with preview for 2 s and read a frame from stdout
        c = fake_inputs(rc); c = [x for x in c if x != "-nostdin"]
        c.insert(1, "-y")
        outs = ["/tmp/t42/pv.mkv"] + a._out_extras
        c2 = []
        for x in c:
            if x in outs: c2 += ["-t", "2", x]
            else: c2.append(x)
        c2 += []
        c2 = c2[:-3] + ["-t", "2"] + c2[-3:]
        r = subprocess.run(c2, capture_output=True, timeout=120)
        pw, ph = a._preview_dims()
        check(f"[{lay}] camera {ctl+1}: real run rc={r.returncode}, preview bytes {len(r.stdout)}", r.returncode == 0 and len(r.stdout) >= pw*ph*3)
# joined layout leaves the preview as before
v["layout"].set(ffrec.LAYOUT_PIP); a.update(); a._select_ctl(0); a.update()
pc = a.build_preview_command()
check("joined: preview still shows all cameras", len(inputs(pc)) == 3 and "-filter_complex" in pc)
v["layout"].set(ffrec.LAYOUT_SEP); a.update(); a._select_ctl(2); a.update()
rc = a.build_command("/tmp/t42/pv2.mp4", preview=True)
v["layout"].set(ffrec.LAYOUT_PIP); a.update()
rc = a.build_command("/tmp/t42/pv3.mp4", preview=True)
check("joined recording preview taps m0", "[m0]split=2" in rc[rc.index("-filter_complex")+1])
print("FAILED:", fails if fails else "none")
print("ALL V44 PASSED" if not fails else "V44 FAILED")
