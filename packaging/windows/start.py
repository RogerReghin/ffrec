"""What ffrec.exe runs: the program in the folder "app" of the package, whose files are the same as those of the source code."""
import os
import sys

APP = os.path.join(sys._MEIPASS, "app")
for name in ("stdout", "stderr"):                # a program without a console has none
    if getattr(sys, name) is None:
        setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))
sys.path[:0] = [APP, os.path.join(APP, "qt")]
import ffrec_qt  # noqa: E402

sys.exit(ffrec_qt.main())
