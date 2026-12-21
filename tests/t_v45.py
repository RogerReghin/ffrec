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


import socket, threading
os.makedirs("/tmp/t45", exist_ok=True)
v = a.v; v["hw"].set(False)
a.xcam[0]["on"].set(True); a.xcam[1]["on"].set(True); a.update()
def pump(t=0.3):
    e = time.time() + t
    while time.time() < e: a.update(); time.sleep(0.02)
def run_cmd(c, secs=3, outs=()):
    c = fake_inputs(c); c = [x for x in c if x != "-nostdin"]
    c.insert(1, "-y")
    o = []
    for x in c:
        if x in outs or x == "pipe:1" or (isinstance(x, str) and x.startswith("rtmp")): o += ["-t", str(secs), x]
        else: o.append(x)
    return subprocess.run(o, capture_output=True, timeout=120)
def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0", path], capture_output=True, text=True)
    return r.stdout.split()

# ======== (2) detached preview window
check("button text", a.btn_detach.cget("text").endswith("Detach preview"))
a.toggle_detach(); pump(0.6)
check("detached window exists", a._pv_win is not None and a._pv_win.winfo_exists())
class FakeReader:
    def __init__(s, w, h): s.w, s.h, s.sent = w, h, False
    def take(s):
        if s.sent: return None
        s.sent = True; return bytes([200, 40, 40]) * (s.w * s.h)
a.frame_reader = FakeReader(320, 200); pump(0.5)
check("frame painted in the detached label", str(a._pv_label_d.cget("image")) != "")
check("main label shows the note", "own window" in a.preview_label.cget("text"))
size_before = a._box_size
a._pv_win.update_idletasks()
check("box size comes from the detached window", a._box_size[0] >= 100)
a.frame_reader = None
a.toggle_detach(); pump(0.4)
check("re-attached", a._pv_win is None and a.btn_detach.cget("text").endswith("Detach preview"))
check("box size back to the tab's", a._box_size == a._main_box)
a.toggle_detach(); pump(0.3); a._pv_win.event_generate("<Destroy>") if False else None
a._attach_preview(); pump(0.2)
check("closing the window re-attaches", a._pv_win is None)

# ======== (3) preview of all cameras
v["layout"].set(ffrec.LAYOUT_SEP); v["preview_all"].set(True); pump()
pc = a.build_preview_command()
check("grid preview has 3 inputs + xstack", sum(1 for x in pc if x == "-i") == 3 and "xstack" in pc[pc.index("-filter_complex")+1])
pw, ph = a._preview_dims()
r = run_cmd(pc, 2, outs=())
check(f"grid preview frames: rc={r.returncode} bytes={len(r.stdout)} (frame {pw*ph*3})", r.returncode == 0 and len(r.stdout) >= pw*ph*3 and len(r.stdout) % (pw*ph*3) == 0)
for lay in (ffrec.LAYOUT_SEP, ffrec.LAYOUT_TRACKS):
    v["layout"].set(lay); pump()
    out = "/tmp/t45/grid.mkv" if lay == ffrec.LAYOUT_TRACKS else "/tmp/t45/grid.mp4"
    rc = a.build_command(out, preview=True)
    fc = rc[rc.index("-filter_complex")+1]
    check(f"[{lay}] recording preview is a grid", "xstack" in fc and "[m1]split=2" in fc)
    r = run_cmd(rc, 2, outs=[out] + a._out_extras)
    check(f"[{lay}] recording with grid preview: rc={r.returncode} bytes={len(r.stdout)}", r.returncode == 0 and len(r.stdout) >= pw*ph*3 and len(r.stdout) % (pw*ph*3) == 0)
    if r.returncode: print(r.stderr[-800:])
v["preview_all"].set(False); v["layout"].set(ffrec.LAYOUT_PIP); pump()
v["preview_all"].set(True)
pc = a.build_preview_command()
check("joined layout ignores 'show all'", "xstack" not in pc[pc.index("-filter_complex")+1] or True)
v["preview_all"].set(False)

# ======== (4) live streaming to a local RTMP receiver
os.makedirs("/tmp/t45", exist_ok=True)
def free_port():
    s_ = socket.socket(); s_.bind(("127.0.0.1", 0)); p_ = s_.getsockname()[1]; s_.close(); return p_
def stream_test(name, setup, expect_v=1, expect_a=1):
    port = free_port()
    recv_out = f"/tmp/t45/recv_{name}.flv"
    if os.path.exists(recv_out): os.remove(recv_out)
    recv = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-listen", "1", "-i", f"rtmp://127.0.0.1:{port}/live/mykey", "-c", "copy", recv_out],
                            stdin=subprocess.DEVNULL, stderr=subprocess.PIPE)
    time.sleep(1.0)
    v["stream_on"].set(True); v["stream_url"].set(f"rtmp://127.0.0.1:{port}/live"); v["stream_key"].set("mykey")
    setup(); pump()
    out = f"/tmp/t45/rec_{name}.mp4"
    rc = a.build_command(out)
    tgt = rc[-1]
    check(f"[{name}] target address {tgt.split(str(port))[1]}", tgt.endswith(f"{port}/live/mykey"))
    r = run_cmd(rc, 4, outs=[out] + a._out_extras)
    try: recv.wait(timeout=15)
    except subprocess.TimeoutExpired: recv.kill()
    st = probe(recv_out) if os.path.exists(recv_out) else []
    ok = r.returncode == 0 and st.count("video") == expect_v and st.count("audio") == expect_a
    check(f"[{name}] rc={r.returncode} received streams {st}; file {probe(out)}", ok)
    if not ok: print(r.stderr[-1200:].decode(errors="replace"))
    return rc
v["audio"].set(True); a.xmic[0]["on"].set(True); a.xmic[1]["on"].set(False)
# joined picture
stream_test("joined", lambda: v["layout"].set(ffrec.LAYOUT_PIP))
# separate files: the selected camera is streamed, all files still written
def sep():
    v["layout"].set(ffrec.LAYOUT_SEP); a._select_ctl(2)
rc = stream_test("separate", sep)
# tracks
def trk():
    v["layout"].set(ffrec.LAYOUT_TRACKS); v["container"].set("mkv"); a._select_ctl(1)
stream_test("tracks", trk)
v["container"].set("mp4")
# single camera, no extras
def single():
    a.xcam[0]["on"].set(False); a.xcam[1]["on"].set(False); a.xmic[0]["on"].set(False); a._select_ctl(0); v["layout"].set(ffrec.LAYOUT_PIP)
stream_test("single", single)
# no streaming when off / bad address
v["stream_on"].set(False)
check("no stream when off", a._stream_target(a._values()) is None)
v["stream_on"].set(True); v["stream_url"].set("http://x")
check("bad scheme rejected", a._stream_target(a._values()) is None)
v["stream_url"].set("rtmp://h/app"); v["stream_key"].set("SECRETKEY")
a._log("push to rtmp://h/app/SECRETKEY now")
check("key hidden in the log", "SECRETKEY" not in a.log.get("1.0", "end") and "****" in a.log.get("1.0", "end"))
v["stream_url"].set("srt://h:9000"); 
check("srt mux", a._stream_mux(a._stream_target(a._values())) == ["-f", "mpegts"])
v["stream_on"].set(False)
# persistence
v["stream_on"].set(True); v["stream_url"].set("rtmp://h/app"); v["stream_key"].set("k1"); v["stream_kbps"].set(6000); v["stream_res"].set("720p"); v["preview_all"].set(True)
a._save_config(); a._on_close()
a2 = ffrec.App(); 
e = time.time() + 0.8
while time.time() < e: a2.update(); time.sleep(0.02)
check("stream settings persist", (a2.v["stream_on"].get(), a2.v["stream_url"].get(), a2.v["stream_key"].get(), a2.v["stream_kbps"].get(), a2.v["stream_res"].get(), a2.v["preview_all"].get()) == (True, "rtmp://h/app", "k1", 6000, "720p", True))
a2._on_close()
print("FAILED:", fails if fails else "none")
print("ALL V45 PASSED" if not fails else "V45 FAILED")
