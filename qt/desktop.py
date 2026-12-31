"""The icon of the program. On X11 the window carries it. On Wayland the desktop takes the icon from an entry in the
applications menu with the name of the program (ffrec.desktop), so ffrec writes that entry when it starts."""
import os
import sys
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtGui import QIcon

ICON = Path(__file__).resolve().parent / "ffrec.png"
MARK = "X-ffrec-Written-By-Program=true"         # an entry without this line was made by somebody else


def set_icon(app):
    app.setApplicationName("ffrec")
    app.setDesktopFileName("ffrec")              # the name of the entry, for the desktop
    app.setWindowIcon(QIcon(str(ICON)))


def show_icon(app, window):
    """Once more, when the window is on the screen: the taskbar of Windows 11 asks for the icon while ffrec is still busy with its start, and
    showed the icon of an unknown program until the window was hidden and came back."""
    for wait in (0, 3000):
        QTimer.singleShot(wait, window, lambda: window.setWindowIcon(app.windowIcon()))


def launcher():
    """How this copy of ffrec is started: the AppImage, or Python with the file that is running."""
    if os.environ.get("FFREC_BUNDLE"):
        return [os.environ.get("APPIMAGE") or os.path.join(os.environ["FFREC_BUNDLE"], "AppRun")]
    return [sys.executable, os.path.abspath(sys.argv[0])]


def quoted(arg):
    """One argument of an Exec line (the rules of the desktop entry specification)."""
    for char in '\\"`$':
        arg = arg.replace(char, "\\" + char)
    return '"' + arg.replace("\\", "\\\\").replace("%", "%%") + '"'


def entry(command, icon):
    return "\n".join(("[Desktop Entry]", "Type=Application", "Name=ffrec", "GenericName=Webcam and Screen Recorder",
                      "Comment=Record cameras, the screen and sound with ffmpeg",
                      "Exec=" + " ".join(quoted(a) for a in command), f"Icon={icon}", "Terminal=false",
                      "Categories=AudioVideo;Video;Recorder;", "StartupWMClass=ffrec", MARK, ""))


def write_menu_entry():
    """Write or update the entry of this user. Returns its path, or None when there is one that is not ours."""
    data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    place = data / "applications/ffrec.desktop"
    icon = data / "icons/hicolor/256x256/apps/ffrec.png"
    try:
        old = place.read_text() if place.exists() else None
        if old is not None and MARK not in old:
            return None
        if not icon.exists() or icon.read_bytes() != ICON.read_bytes():
            icon.parent.mkdir(parents=True, exist_ok=True)
            icon.write_bytes(ICON.read_bytes())
        new = entry(launcher(), icon)
        if new != old:                           # (another copy of ffrec was started last time)
            place.parent.mkdir(parents=True, exist_ok=True)
            tmp = place.with_suffix(".tmp")
            tmp.write_text(new)
            tmp.replace(place)
        return place
    except (OSError, UnicodeDecodeError):        # no icon then; everything else works
        return None
