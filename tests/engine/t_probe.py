"""The size and the crop of a shared Wayland window, with a stand-in for GStreamer (tests/fakebin)."""
from setup import *
os.environ["PATH"] = str(ROOT / "tests" / "fakebin") + ":" + os.environ["PATH"]
m = ffrec
class P:
    def open_remote(self): return os.open("/dev/null", os.O_RDONLY)
r = m.probe_stream(P(), {"node": 1, "source_type": 2}, True)
print(r); assert r and r[:2] == (640, 360) and r[2] == (0, 0, 320, 160), r
r = m.probe_stream(P(), {"node": 1, "source_type": 1}, True)
assert r[2] == (0, 0, 0, 0), r
c = m.feeder_cmd({"fd": 5, "node": 1, "w": 320, "h": 200, "out": 1, "crop": (0, 0, 320, 160)}, 30)
assert "videocrop" in c and "right=320" in c and c.index("videocrop") < c.index("videoscale"), c
c = m.feeder_cmd({"fd": 5, "node": 1, "w": 320, "h": 200, "out": 1}, 30); assert "videocrop" not in c
print("ok   the probe finds the window in the frame, and the feeder cuts it out")
