"""The sync, measured in a real recording: a screen from GStreamer, a camera that is slow to open and a sound, all
simulated. Every full second a ball on the screen passes the middle, the camera turns white and there is a beep."""
import array
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import ffrec
from systems import linux

if not shutil.which("gst-launch-1.0") or subprocess.run(["gst-inspect-1.0", "videotestsrc"], capture_output=True).returncode:
    print("SKIP: needs GStreamer with videotestsrc")
    sys.exit(0)
fails = []


def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  [{extra}]" if (extra and not cond) else ""))
    if not cond:
        fails.append(name)


W, H, FPS, RATE, SECONDS = 320, 240, 30, 8000, 9
tmp = Path(tempfile.mkdtemp(prefix="ffrec_sync_"))


def camera(path, opens):
    try:
        with open(path, "wb") as f:
            time.sleep(opens)
            while True:
                f.write(bytes([235 if time.time() % 1 < .5 else 16]) * 4096 + bytes([128]) * 2048)
                f.flush()
                time.sleep(1 / FPS)
    except BrokenPipeError:
        pass


def ebml(tag, data):
    """One element of a Matroska file."""
    return bytes.fromhex(tag) + (len(data) | 1 << 56).to_bytes(8, "big") + data


def number(tag, n):
    return ebml(tag, n.to_bytes(8, "big"))


def sound(path):
    """The sound of now, from the moment it is opened, with the time of day at which it was recorded, like PulseAudio
    gives it. (With the time at which ffmpeg reads it, as for the camera, sound that waited would be late.)"""
    track = number("d7", 1) + number("73c5", 1) + number("83", 2) + ebml("86", b"A_PCM/INT/LIT") + ebml(
        "e1", ebml("b5", struct.pack(">d", RATE)) + number("9f", 1) + number("6264", 16))
    try:
        with open(path, "wb", buffering=0) as f:
            f.write(ebml("1a45dfa3", ebml("4282", b"matroska") + number("4287", 4) + number("4285", 2))
                    + bytes.fromhex("18538067" "01ffffffffffffff")                    # a segment without an end
                    + ebml("1549a966", number("2ad7b1", 1000000)) + ebml("1654ae6b", ebml("ae", track)))
            ms = int(time.time() * 1000)
            while True:
                time.sleep(max(0, ms / 1000 + .02 - time.time()))                       # 20 ms of sound, when they are over
                k0 = ms * RATE // 1000
                pcm = array.array("h", [int(20000 * math.sin(k * .8)) if k % RATE < RATE // 10 else 0 for k in range(k0, k0 + RATE // 50)])
                f.write(ebml("1f43b675", number("e7", ms) + ebml("a3", b"\x81\0\0\x80" + pcm.tobytes())))
                ms += 20
    except BrokenPipeError:
        pass


def record(name, opens, held):
    cam, snd, out = tmp / f"{name}.cam", tmp / f"{name}.snd", tmp / f"{name}.mkv"
    os.mkfifo(cam)
    os.mkfifo(snd)
    frames, w = os.pipe()
    c = linux.feeder_cmd({"fd": 5, "node": 1, "out": w, "w": W, "h": H}, FPS)
    source = ["videotestsrc", "is-live=true", "pattern=ball", "animation-mode=wall-time", "!", f"video/x-raw,format=BGRx,width={W},height={H},framerate=60/1"]
    g = subprocess.Popen(c[:c.index("pipewiresrc")] + source + c[c.index("!"):], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                         pass_fds=(w,), env=dict(os.environ, LC_ALL="C"))
    os.close(w)
    for raw in g.stdout:
        if linux.feeder_started(raw.decode()):
            t0 = time.time()
            break
    threading.Thread(target=g.stdout.read, daemon=True).start()
    threading.Thread(target=camera, args=(cam, opens), daemon=True).start()
    threading.Thread(target=sound, args=(snd,), daemon=True).start()
    wall = ["-use_wallclock_as_timestamps", "1"]
    cmd = ["ffmpeg", "-hide_banner", "-y", "-thread_queue_size", "16", "-f", "rawvideo", "-pixel_format", "yuv420p", "-video_size", f"{W}x{H}",
           "-framerate", str(FPS), "-i", "pipe:0",
           *wall, "-f", "rawvideo", "-pixel_format", "yuv420p", "-video_size", "64x64", "-framerate", str(FPS), "-i", str(cam),
           "-thread_queue_size", "1024", "-itsoffset", f"{ffrec.CLOCK}{held:+.3f}", "-f", "matroska", "-i", str(snd),
           "-filter_complex", f"[1:v]fps={FPS}[k];[0:v][k]overlay[v];[2:a]aresample=async=1:first_pts=0[a]", "-map", "[v]", "-map", "[a]",
           "-t", str(SECONDS), "-c:v", "libx264", "-preset", "ultrafast", "-qp", "15", "-c:a", "pcm_s16le", str(out)]
    cmd, timed = ffrec.one_clock(cmd)
    p = subprocess.run(ffrec.set_clock(cmd, t0), stdin=frames, capture_output=True, text=True, timeout=60)
    os.close(frames)
    g.kill()
    check(f"{name}: the camera is put on the clock, the screen is second 0", timed == {1: str(cam)}, str(timed))
    return out, p.stderr[-400:]


def raw(path, *opts):
    return subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), *opts, "-"], capture_output=True).stdout


def events(path):
    """The full seconds as the screen, the camera and the sound of a recording show them."""
    v, size = raw(path, "-f", "rawvideo", "-pix_fmt", "gray", "-vf", f"fps={FPS}"), W * H
    ball, light = [], []
    for i in range(0, len(v) - size + 1, size):
        xs = [x for y in range(70, H, 4) for x, p in enumerate(v[i + y * W:i + y * W + W:2]) if p > 128]
        ball.append(2 * sum(xs) / len(xs) if len(xs) > 10 else None)
        light.append(v[i + 32 * W + 32])
    screen = [(i - 1 + (W / 2 - ball[i - 1]) / (ball[i] - ball[i - 1])) / FPS for i in range(1, len(ball))
              if None not in (ball[i - 1], ball[i]) and ball[i - 1] < W / 2 <= ball[i]]
    cam = [i / FPS for i in range(1, len(light)) if light[i - 1] < 128 <= light[i]]
    a = array.array("h", raw(path, "-vn", "-f", "s16le", "-ac", "1", "-ar", "8000"))
    beeps = [i / 8000 for i in range(800, len(a)) if abs(a[i]) > 3000 and max(map(abs, a[i - 800:i])) < 1000]
    return screen, cam, beeps


def apart(one, other):
    """Milliseconds between the events of two sources, where both have one (they are a second apart)."""
    return [round(1000 * min((b - a for a in one), key=abs)) for b in other if any(abs(b - a) < .5 for a in one)]


got = {}
jobs = [threading.Thread(target=lambda n=n, o=o, h=h: got.update({n: record(n, o, h)})) for n, o, h in (("fast camera", .1, 0), ("slow camera", 1.2, .2))]
for j in jobs:
    j.start()
for j in jobs:
    j.join()
for name, held in (("fast camera", 0), ("slow camera", 200)):
    screen, cam, beeps = events(got[name][0])
    for what, ds in (("the sound fits the screen" + (", and its Delay of 200 ms is kept" if held else ""), [d - held for d in apart(screen, beeps)]),
                     ("the camera fits the screen", apart(screen, cam))):
        print(f"     {name}: {what}: {ds} ms")
        check(f"{name}: {what}", len(ds) >= 3 and sorted(ds)[len(ds) // 2] in range(-70, 71), f"{ds} {got[name][1]}")

print("\n" + ("ALL SYNC PASSED" if not fails else f"{len(fails)} FAILED: {fails}"))
sys.exit(1 if fails else 0)
