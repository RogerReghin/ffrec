import os,sys,time,subprocess
w,h,fps,secs,after=sys.argv[1],sys.argv[2],sys.argv[3],sys.argv[4],sys.argv[5]
p=subprocess.Popen(["ffmpeg","-v","error","-re","-f","lavfi","-i",f"testsrc2=size={w}x{h}:rate={fps}","-t",secs,"-pix_fmt","yuv420p","-f","rawvideo","-"],stdout=subprocess.PIPE)
out=os.fdopen(int(sys.argv[6]),"wb")
print("New clock: a stand-in",flush=True)
try:
    while True:
        b=p.stdout.read(65536)
        if not b: break
        out.write(b); out.flush()
except BrokenPipeError:
    sys.exit(0)
if after=="exit": sys.exit(0)
time.sleep(600)   # "silent": alive but sends nothing
