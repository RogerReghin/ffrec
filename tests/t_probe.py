import os, sys, importlib.util
sys.path.insert(0, "/home/claude/work/fakebin")
os.environ["PATH"] = "/home/claude/work/fakebin:" + os.environ["PATH"]
spec = importlib.util.spec_from_file_location("ffrec", "appimage/ffrec.v62.py")
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
class P:
    def open_remote(self): return os.open("/dev/null", os.O_RDONLY)
r = m.probe_stream(P(), {"node": 1, "source_type": 2}, True)
print(r); assert r and r[:2] == (640, 360) and r[2] == (0, 0, 320, 160), r
r = m.probe_stream(P(), {"node": 1, "source_type": 1}, True)
assert r[2] == (0, 0, 0, 0), r
c = m.feeder_cmd({"fd": 5, "node": 1, "w": 320, "h": 200, "crop": (0, 0, 320, 160)}, 30)
assert "videocrop" in c and "right=320" in c and c.index("videocrop") < c.index("videoscale"), c
c = m.feeder_cmd({"fd": 5, "node": 1, "w": 320, "h": 200}, 30); assert "videocrop" not in c
print("PROBE OK")
