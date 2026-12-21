import sys,time
sys.path.insert(0,"/home/claude/work/v24mod")
import ffrec
ffrec.list_cameras=lambda:[("Cam","/dev/video0")]
app=ffrec.App()
for _ in range(20): app.update(); time.sleep(0.02)
print("window",app.winfo_reqwidth(),app.winfo_reqheight(),"| log widget height(lines):",app.log.cget("height"), "screen would need ≥",app.winfo_reqheight())
app.destroy()
