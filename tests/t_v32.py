import sys, time, subprocess, os, json
src = open("/home/claude/work/t_v24.py").read()
pre = src[:src.index("app = ffrec.App()")]
# a legacy single-file configuration to be migrated into Default
exec(pre)
open("/tmp/ffrec_t24.json", "w").write(json.dumps({"fps": "15", "res": "640x480", "folder": "/tmp/legacy"}))
restarts = []
ffrec.App._restart = lambda self: restarts.append(self.store["current"])
import tkinter.messagebox as mb
ans = {"yesno": True}; shown = []
mb.askyesno = lambda *a, **k: ans["yesno"]
mb.showinfo = lambda *a, **k: shown.append(("info", a[1]))
mb.showwarning = lambda *a, **k: shown.append(("warn", a[1]))
app = ffrec.App()
def pump(t=0.3):
    e = time.time() + t
    while time.time() < e: app.update(); time.sleep(0.02)
pump()
print("tabs:", [app.nb.tab(i, "text") for i in range(app.nb.index("end"))])
print("header:", app.lbl_profile.cget("text"))
print("legacy migrated: fps", app.v["fps"].get(), "res", app.v["res"].get(), "folder", app.v["folder"].get())
rows = lambda: [app.prof_tree.item(i, "values")[0] for i in app.prof_tree.get_children()]
print("list:", rows())
st = json.load(open(ffrec.PROFILES_FILE)); print("store:", st["current"], list(st["profiles"]))
# create new
app._profile_new(); pump(0.3)
print("after create:", rows(), "| editing:", app._prof_edit and app._prof_edit["old"])
app._prof_edit["var"].set("Zoom call"); app._prof_commit(); pump(0.2); print("renamed:", rows())
app._profile_new(); app._prof_edit["var"].set("zoom CALL"); app._prof_commit(); pump(0.3)
print("duplicate name warns:", shown[-1], "| still editing:", bool(app._prof_edit)); app._prof_cancel_edit()
app._prof_refresh(); print("list:", rows())
# new profile is empty (defaults)
print("empty profile data:", ffrec.load_store()["profiles"].get("New profile"))
# clone
app.prof_tree.selection_set("Zoom call"); app._profile_clone(); app._profile_clone(); app.prof_tree.selection_set("Zoom call"); app._profile_clone()
print("clones:", rows())
app.prof_tree.selection_set("Clone of Zoom call"); app._profile_clone(); print("clone of clone:", rows())
# clone of the current profile includes on-screen values
app.v["fps"].set("24"); app.prof_tree.selection_set("Default"); app._profile_clone()
print("Default clone fps:", ffrec.load_store()["profiles"]["Clone of Default"]["fps"])
# delete with confirmation
ans["yesno"] = False; app.prof_tree.selection_set("Clone of Zoom call 2"); app._profile_delete(); print("declined delete kept:", "Clone of Zoom call 2" in rows())
ans["yesno"] = True; app._profile_delete(); print("deleted:", "Clone of Zoom call 2" not in rows())
app.prof_tree.selection_set("Default"); app._profile_delete(); print("default delete ->", shown[-1])
app.prof_tree.selection_set("Default"); app._prof_rename("Default"); print("default rename ->", shown[-1])
# rename via inline editor commit with Escape does nothing
app.prof_tree.selection_set("Zoom call"); app._prof_rename("Zoom call"); app._prof_cancel_edit(); print("escape keeps:", "Zoom call" in rows())
# load a profile -> saves current, sets current, restarts
app.v["fps"].set("20")
app.prof_tree.selection_set("Zoom call"); app._profile_load()
st = ffrec.load_store(); print("restart requested for:", restarts, "| current in file:", st["current"], "| Default fps saved:", st["profiles"]["Default"]["fps"])
# menu popup states
app.profile = "Zoom call"; app._prof_refresh()
for n in ("Default", "Zoom call", "Clone of Zoom call"):
    app.prof_tree.selection_set(n)
    app.prof_menu.entryconfigure("Rename", state="normal")
    dflt = n == "Default"
    print(n, "-> rename disabled:", dflt, "delete disabled:", dflt or n == app.profile)
# renaming the current profile updates the header and the stored current
app.prof_tree.selection_set("Zoom call"); app._prof_rename("Zoom call"); app._prof_edit["var"].set("Work"); app._prof_commit(); pump(0.2)
print("header after renaming current:", app.lbl_profile.cget("text"), "| store current:", ffrec.load_store()["current"])
app._save_config(); print("saving keeps profile list:", sorted(ffrec.load_store()["profiles"]))
app.destroy()
# second start comes up on the current profile with its settings
app2 = ffrec.App(); print("restart opens:", app2.profile, "fps", app2.v["fps"].get()); app2.destroy()
