"""Checks of the recording engine that were made for v46. See setup.py."""
import sys, time, json, subprocess, os
from setup import *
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


os.makedirs(T_DIR + "/t42", exist_ok=True)
fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok: fails.append(name)


os.makedirs(T_DIR + "/t46", exist_ok=True)
v = a.v; v["hw"].set(False)
a.xcam[0]["on"].set(True); a.xcam[1]["on"].set(True); a.update()
def pump(t=0.3):
    e = time.time() + t
    while time.time() < e: a.update(); time.sleep(0.02)
pump()

# ================= (2) stop time from the encoder speed
def hist(speed, secs=6, t_now=1000.0, lag0=1.0):
    """progress lines every 0.5 s of a recording that started at t_now-secs, encoder at `speed`"""
    a._rec_t0 = t_now - secs
    a._enc_hist, a._lag_min = [], None
    for k in range(int(secs / 0.5) + 1):
        wall = a._rec_t0 + k * 0.5
        out = max(0.0, (wall - a._rec_t0 - lag0) * speed)
        if out <= 0.1: continue
        a._enc_hist.append((wall, out))
        lag = (wall - a._rec_t0) - out
        a._lag_min = lag if a._lag_min is None or lag < a._lag_min else a._lag_min
    return t_now
now = hist(1.0)
e1, tg = a.plan_stop(5, now=now)
check(f"speed 1.0x: no extra ({e1})", e1 == 0)
now = hist(0.8)
e2, tg = a.plan_stop(5, now=now)
check(f"speed 0.8x: some extra ({e2:.1f} s)", 1 <= e2 <= 20)
now = hist(0.5)
e3, tg = a.plan_stop(5, now=now)
check(f"speed 0.5x: more extra than at 0.8x ({e3:.1f} s)", e3 > e2)
now = hist(2.0)
e4, _ = a.plan_stop(5, now=now)
check(f"fast encoder: no extra ({e4})", e4 == 0)
a._enc_hist = []
e5, tg = a.plan_stop(5, now=1000.0)
check("no progress info: no extra", e5 == 0 and tg is None)
now = hist(0.05)
e6, _ = a.plan_stop(5, now=now)
check(f"never more than the cap ({e6})", e6 <= ffrec.STOP_EXTRA_MAX)
# progress lines that were seen in a short recording: the start-up is not a slow encoder
def seen(lines, now, lag_min):
    a._rec_t0, a._enc_hist, a._lag_min = 1000.0, [(1000.0 + w, o) for w, o in lines], lag_min
    return a.plan_stop(0, now=1000.0 + now)[0]
e7 = seen([(0.09, 0.0), (1.16, 0.5)], 1.6, 0.66)
check(f"stopped at once: no extra ({e7})", e7 == 0)
e7 = seen([(0.09, 0.0), (1.16, 0.5), (1.78, 0.96), (2.2, 1.5), (2.83, 2.18)], 2.9, 0.65)
check(f"stopped after 3 s: no extra but the margin ({e7:.2f})", e7 <= 1.2)
e7 = seen([(0.09, 0.0), (1.0, 0.0), (2.0, 0.2), (3.0, 0.4)], 3.1, 1.8)
check(f"an encoder that is slow from the start: extra ({e7:.1f})", e7 >= 3)
e7 = seen([(6.0, 4.6), (7.0, 5.5), (8.0, 6.5), (9.0, 7.35), (10.0, 8.6)], 10.1, 1.3)
check(f"an uneven pace that is not behind: no extra ({e7})", e7 == 0)
# the sound that is played has times an hour ahead, and ffmpeg writes these in its progress line
a._rec_t0 = time.time() - 10
line = "frame=  240 fps= 24 q=20.0 size=    1kB time=01:00:09.50 bitrate=   0.0kbits/s speed= 361x"
got = a._true_progress(line)
check(f"the time and speed of the recording ({got})", "time=00:00:09.50" in got and "speed=0.95x" in got and got.startswith("frame=  240 fps= 24"))
line = "frame=  240 fps= 24 time=00:00:09.50 bitrate=   0.0kbits/s speed=0.95x"
check("another line stays as it is", a._true_progress(line) == line)
a._rec_t0 = time.time() - 4000
line = "frame=99 fps= 24 time=01:06:39.50 bitrate=   0.0kbits/s speed=   1x"
check("also in a recording of more than an hour", a._true_progress(line) == line)
# the figure is right: at speed s the encoder needs (delay + backlog)/s real seconds
now = hist(0.8, secs=20)
delay = 5; e, tg = a.plan_stop(delay, now=now)
out = a._enc_hist[-1][1]
need = (tg - out) / 0.8
check(f"extra covers the need: delay+extra {delay+e:.1f} >= need {need:.1f}", delay + e >= need - 0.05)

# countdown with a fake process: it must wait for the encoder, then send SIGINT
class FakeProc:
    def __init__(s): s.sent = []; s.rc = None
    def poll(s): return s.rc
    def send_signal(s, sig): s.sent.append(sig)
    def terminate(s): s.rc = -15
import signal as _sig
a.proc = FakeProc(); a.stopping = False; a.share_lost = None
a.rec_screen = False
real_after = a.after
a.after = lambda ms, fn=None, *args: (fn() if fn else None, "x")[1]   # run timers at once
a._stop_waited = 0; a._stop_extra = 0
a._enc_hist = [(0.0, 10.0)]
a._stop_target = 20.0          # encoder at 10 s, must reach 20 s: not caught up
calls = []
orig = a._caught_up
state = {"n": 0}
def fake_caught():
    state["n"] += 1
    if state["n"] >= 4:
        a._enc_hist = [(0.0, 20.0)]
    return orig()
a._caught_up = fake_caught
a._countdown(0)
check(f"waits while behind then sends SIGINT (checks {state['n']})", a.proc.sent == [_sig.SIGINT] and state["n"] >= 4)
a._caught_up = orig
a.proc = FakeProc(); a._stop_target = 20.0; a._enc_hist = [(0.0, 10.0)]; a._stop_waited = ffrec.STOP_EXTRA_MAX
a._countdown(0)
check("gives up waiting at the cap", a.proc.sent == [_sig.SIGINT])
a.after = real_after; a.proc = None; a.stopping = False

# the whole stop() path
a.proc = FakeProc(); a.stopping = False
hist(0.8, secs=10, t_now=time.time())
v["stop_delay"].set(5)
a.after = lambda ms, fn=None, *args: (fn() if fn else None, "x")[1]
a.stop()
check(f"stop() adds time: _stop_extra={a._stop_extra}", a._stop_extra >= 1)
a.after = real_after; a.proc = None; a.stopping = False; a._stop_target = None

# ================= (1) a preview window for every camera
check("detach menu: preview + 3 cameras", [k for k, _t in a.detach_menu_items()] == ["preview", 0, 1, 2])
a.toggle_cam_window(1); a.toggle_cam_window(2); pump(0.5)
check("two camera windows", sorted(a.cam_win) == [1, 2])
def pipes_run(cmd, taps, secs=3):
    """run the command with its pipes and return {camera: bytes read}"""
    c = fake_inputs(cmd); c = [x for x in c if x != "-nostdin"]; c.insert(1, "-y")
    o = []
    for x in c:
        if x.endswith(".mp4") or x.endswith(".mkv") or x == "pipe:1": o += ["-t", str(secs), x]
        elif x.startswith("pipe:") : o += ["-t", str(secs), x]
        else: o.append(x)
    return o
import threading
real_tick = a._tick_cam_windows
a._tick_cam_windows = lambda: None
# standalone preview with windows: split layout (main = selected) and joined
for lay, want in ((ffrec.LAYOUT_SEP, "nullsink"), (ffrec.LAYOUT_PIP, "overlay")):
    v["layout"].set(lay); pump(); a._select_ctl(0); pump()
    a._prepare_cam_taps()
    cmd = a.build_preview_command()
    fcs = cmd[cmd.index("-filter_complex")+1]
    check(f"[{lay}] standalone preview with windows uses a graph ({want in fcs or lay==ffrec.LAYOUT_PIP})", "[cp1]" in fcs and "[cp2]" in fcs)
    full = pipes_run(cmd, a._cam_taps)
    p = subprocess.Popen(full, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **ffrec.links_for(a._spawn_taps()))
    a._attach_cam_readers()
    th = threading.Thread(target=lambda: p.stdout.read()); th.start()
    err = p.stderr.read(); p.wait(); th.join(); time.sleep(0.4)
    ok = all(rd._frame is not None for rd in a._cam_readers.values())
    check(f"[{lay}] standalone preview: rc={p.returncode} both windows got frames {ok}", p.returncode == 0 and ok)
    if p.returncode: print(err[-1500:].decode(errors="replace"))
a._tick_cam_windows = real_tick
# closing a window and switching a camera off
a.toggle_cam_window(1); pump(0.3)
check("window closed by the button", sorted(a.cam_win) == [2])
a.xcam[1]["on"].set(False); pump(0.5)
check("window closed when its camera is switched off", a.cam_win == {} and [k for k, _t in a.detach_menu_items()] == ["preview", 0, 1])
a.xcam[0]["on"].set(False); pump(0.5)
check("detach menu: only the preview with a single camera", [k for k, _t in a.detach_menu_items()] == ["preview"])
check("no taps without windows", (a._prepare_cam_taps() or a._cam_taps == {}))
print("not passed:", fails or "none")
sys.exit(1 if fails else 0)
