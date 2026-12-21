import sys, time, subprocess, os, json
src = open("/home/claude/work/t_v24.py").read()
exec(src[:src.index("app = ffrec.App()")])
# v32-v34 file named "profiles" with data -> must become presets
os.makedirs(os.path.dirname(ffrec.OLD_PROFILES_FILE), exist_ok=True)
old_backup = open(ffrec.OLD_PROFILES_FILE).read() if os.path.exists(ffrec.OLD_PROFILES_FILE) else None
json.dump({"current": "Studio", "profiles": {"Default": {"fps": "15"}, "Studio": {"res": "1280x720"}}}, open(ffrec.OLD_PROFILES_FILE, "w"))
import tkinter.messagebox as mb
ans = {"yesno": True}; shown = []
mb.askyesno = lambda *a, **k: ans["yesno"]
mb.showinfo = lambda *a, **k: shown.append(("info", a[1]))
mb.showwarning = lambda *a, **k: shown.append(("warn", a[1]))
restarts = []
ffrec.App._restart = lambda self: restarts.append(1)
app = ffrec.App()
def pump(t=0.3):
    e = time.time() + t
    while time.time() < e: app.update(); time.sleep(0.02)
pump()
ids = lambda: list(app.prof_tree.get_children())
app.nb.select([t for t in app.nb.tabs() if app.nb.tab(t,"text")==["Preview","Video","Audio","Output","Presets","Log"][4 if 4<3 else 4-1+1]][0]); pump(0.5)
print("tabs:", [app.nb.tab(i, "text") for i in range(app.nb.index("end"))])
print("migrated from profiles file:", ids(), "| header:", app.lbl_preset.cget("text"), "| res:", app.v["res"].get())
print("new file:", os.path.exists(ffrec.PRESETS_FILE), "| old file untouched:", os.path.exists(ffrec.OLD_PROFILES_FILE))
menu_state = lambda n: (app.prof_tree.selection_set(n), app._prof_popup.__func__ and None)
def popup_states(n):
    app.prof_menu.tk_popup = lambda *a: None
    app._prof_popup(n, 0, 0)
    return app.prof_menu.entrycget("Delete", "state")
print("delete menu: Default (not in use)", popup_states("Default"), "| Studio (in use)", popup_states("Studio"))
# delete Default while there are two presets
app.prof_tree.selection_set("Default"); app._preset_delete(); print("Default deleted:", ids())
# last preset (the one in use) cannot be deleted
app.prof_tree.selection_set("Studio"); app._preset_delete(); print("last one ->", shown[-1][1]); print("delete menu for the last:", popup_states("Studio"))
# rename Default-named is possible: create Default again and rename it
app.v["fps"].set("24")
app._preset_new(); app._prof_edit["var"].set("Default"); app._prof_commit(); pump(0.2); print("created:", ids())
app.prof_tree.selection_set("Default"); app._prof_rename("Default"); print("Default has inline editor:", bool(app._prof_edit))
app._prof_edit["var"].set("Main"); app._prof_commit(); pump(0.2); print("renamed Default ->", ids())
# in-use preset can be renamed and header follows
app.prof_tree.selection_set("Studio"); app._prof_rename("Studio"); app._prof_edit["var"].set("Studio B"); app._prof_commit(); pump(0.2)
print("header:", app.lbl_preset.cget("text"), "| store current:", ffrec.load_store()["current"], "| ids:", ids())
# load another: current switches, restart requested
app.prof_tree.selection_set("Main"); app._preset_load(); print("restart:", restarts, "| current:", ffrec.load_store()["current"])
# deleting Main (now current in file but this instance still runs Studio B) is fine; the running one is protected
app.destroy()
app2 = ffrec.App(); print("restart opens:", app2.preset); app2.destroy()
if old_backup is not None: open(ffrec.OLD_PROFILES_FILE, "w").write(old_backup)
else: os.remove(ffrec.OLD_PROFILES_FILE)
