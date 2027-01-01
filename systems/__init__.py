"""What differs between operating systems: how cameras, microphones and screens are found and controlled, and how
the desktop opens files and shows messages. One module per system, with the same names in each. ffrec.py takes
them from here, and does not ask which system it runs on."""
import sys

DEFAULT_MIC = "System default microphone"               # what the lists of microphones call the one chosen in the system

if sys.platform.startswith("linux"):
    from .linux import *  # noqa: F401,F403      (its __all__)
elif sys.platform == "win32":
    from .windows import *  # noqa: F401,F403
else:
    raise SystemExit("ffrec does not run on this system yet: it needs Linux or Windows.")
