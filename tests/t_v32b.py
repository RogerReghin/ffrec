import sys, time, subprocess, json
src = open("/home/claude/work/t_v24.py").read()
exec(src[:src.index("app = ffrec.App()")])
app = ffrec.App()
def pump(t=0.3):
    e = time.time() + t
    while time.time() < e: app.update(); time.sleep(0.02)
pump()
for n in ("Work", "Clone of Work", "Zeta", "alpha"): 
    s = ffrec.load_store(); s["presets"][n] = {}; ffrec.save_store(s)
app._prof_refresh(); app.nb.select([t for t in app.nb.tabs() if app.nb.tab(t,"text")==["Preview","Video","Audio","Output","Presets","Log"][4]][0]); pump(0.5)
app._prof_rename("alpha"); pump(0.4)
subprocess.run(["import", "-window", "root", "/tmp/prof.png"])
app.destroy()
