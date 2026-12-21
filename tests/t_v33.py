import sys, time, subprocess
src = open("/home/claude/work/t_v24.py").read()
exec(src[:src.index("app = ffrec.App()")])
app = ffrec.App()
def pump(t=0.3):
    e = time.time() + t
    while time.time() < e: app.update(); time.sleep(0.02)
pump(); v = app.v
app.xcam[0]["on"].set(True); app.xcam[1]["on"].set(True); v["layout"].set(ffrec.LAYOUT_PIP); v["pip_grid"].set("4x4"); pump(0.4)
app.nb.select([t for t in app.nb.tabs() if app.nb.tab(t,"text")==["Preview","Video","Audio","Output","Presets","Log"][1]][0]); pump(0.5); [app.event_generate("<MouseWheel>") for _ in range(0)]
for w in app.winfo_children():
    pass
try:
    app.pos_cols[0].master.winfo_toplevel(); cv = [x for x in app.nb.winfo_children()[1].winfo_children()]
except Exception: pass
import tkinter as tk
def find(w):
    if isinstance(w, tk.Canvas): return w
    for c in w.winfo_children():
        r = find(c)
        if r: return r
cv = find(app.nb.winfo_children()[1]); cv.yview_moveto(1.0); pump(0.5)
b = app.pos_btns
for c in range(4):
    print("cam", c+1, "blue:", [k for k, w in b[c].items() if str(w.cget("bg")) == ffrec.ACCENT], "crosses:", sum(1 for k, w in b[c].items() if w.cget("text") == "✕"))
subprocess.run(["import", "-window", "root", "/tmp/pip.png"])
print("header bg:", app.lbl_preset.winfo_toplevel().tk.call("ttk::style", "lookup", "Status.TFrame", "-background"))
app.destroy()
