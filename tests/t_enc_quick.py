import importlib.util, subprocess, sys, os, itertools
spec = importlib.util.spec_from_file_location("ffrec", "appimage/ffrec.v54.py")
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
base = {"fps": 30, "quality": 22, "vkbps": 3000, "stream_kbps": 2000, "preset": "ultrafast", "hw": False}
bad = 0
for codec in m.VIDEO_CODECS:
    for rc in m.RATE_MODES:
        for mode in ("rec", "live", "tee"):
            v = dict(base, codec=codec, rc=rc)
            a = m.video_encoder_args(v, mode)
            ext = "webm" if codec in ("VP9",) else "mkv"
            out = f"/tmp/enc/x.{ext}"
            cmd = ["ffmpeg","-hide_banner","-loglevel","error","-y","-f","lavfi","-i","testsrc2=s=640x360:r=30","-t","2"] + a + ["-an", out]
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            ok = r.returncode == 0 and os.path.getsize(out) > 1000
            if not ok: bad += 1
            print(("ok  " if ok else "FAIL"), codec, rc[:12], mode, " ".join(a)[:90] if not ok else "")
            if not ok: print(r.stderr[-300:])
print("bad", bad)
