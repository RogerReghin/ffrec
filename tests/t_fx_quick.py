import importlib.util, subprocess, os, itertools, sys
spec = importlib.util.spec_from_file_location("ffrec", "/home/claude/work/appimage/ffrec.v54.py")
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
files = {"file": None}
bad = 0
def run(args, label):
    global bad
    r = subprocess.run(["ffmpeg","-hide_banner","-loglevel","error","-y"] + args, capture_output=True, text=True, timeout=120)
    ok = r.returncode == 0
    if not ok: bad += 1; print("FAIL", label, "\n  ", r.stderr[-400:])
    return ok
ctx = {"w": 640, "h": 360, "fps": 10}
for fid, spec_ in m.VFX.items():
    p = m.fx_defaults(m.VFX, fid)
    for prm in spec_["params"]:
        if prm[0] == "file":
            p[prm[1]] = {"lut": "/tmp/fx/id.cube", "logo": "/tmp/fx/logo.png"}.get(fid, "/tmp/fx/bg.jpg")
    if fid == "key": p["bg"] = "Picture"
    chain = m.fx_chain(m.VFX, [{"f": fid, "on": True, "p": p}], ctx)
    if not chain: print("EMPTY", fid); bad += 1; continue
    # as -vf
    ok1 = run(["-f","lavfi","-i","testsrc2=s=640x360:r=10","-frames:v","12","-vf",chain,"-f","null","-"], fid+" -vf")
    # inside filter_complex with a label before and after, followed by more filters
    ok2 = run(["-f","lavfi","-i","testsrc2=s=640x360:r=10","-filter_complex","[0:v]fps=10,%s,scale=320:180,format=yuv420p[o]" % chain,"-map","[o]","-frames:v","12","-f","null","-"], fid+" -fc")
    print("ok  " if (ok1 and ok2) else "BAD ", fid, chain[:70])
# two effects with sub-graphs in a row + after crop
st = [{"f":"logo","on":True,"p":dict(m.fx_defaults(m.VFX,"logo"), file="/tmp/fx/logo.png")},
      {"f":"key","on":True,"p":dict(m.fx_defaults(m.VFX,"key"))},
      {"f":"text","on":True,"p":m.fx_defaults(m.VFX,"text")},{"f":"clock","on":True,"p":m.fx_defaults(m.VFX,"clock")}]
chain = m.fx_chain(m.VFX, st, ctx)
print(chain)
run(["-f","lavfi","-i","testsrc2=s=640x360:r=10","-frames:v","12","-vf","crop=iw/1.5:ih/1.5,"+chain+",scale=640:360","-f","null","-"], "combo -vf")
run(["-f","lavfi","-i","testsrc2=s=640x360:r=10","-f","lavfi","-i","testsrc2=s=320x180:r=10","-filter_complex","[0:v]%s[a];[1:v]%s[b];[a][b]hstack[o]" % (chain, chain),"-map","[o]","-frames:v","12","-f","null","-"], "combo twice")
for fid, spec_ in m.AFX.items():
    p = m.fx_defaults(m.AFX, fid)
    chain = m.fx_chain(m.AFX, [{"f": fid, "on": True, "p": p}], ctx)
    if not chain: print("EMPTY(a)", fid); continue
    ok = run(["-f","lavfi","-i","sine=f=440:r=48000","-t","1","-af",chain,"-f","null","-"], "a:"+fid)
    print("ok  " if ok else "BAD ", fid, chain[:70])
for name, items in list(m.VFX_PRESETS.items()):
    st = [{"f": f, "on": True, "p": pp} for f, pp in items]
    chain = m.fx_chain(m.VFX, st, ctx); run(["-f","lavfi","-i","testsrc2=s=640x360:r=10","-frames:v","5","-vf",chain,"-f","null","-"], "preset "+name)
for name, items in list(m.AFX_PRESETS.items()):
    st = [{"f": f, "on": True, "p": pp} for f, pp in items]
    chain = m.fx_chain(m.AFX, st, ctx); run(["-f","lavfi","-i","sine=f=440:r=48000","-t","1","-af",chain,"-f","null","-"], "apreset "+name)
print("bad", bad)
