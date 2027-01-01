"""Is this package complete, and does it start?   python packaging/windows/check.py ffrec.vX.Y.Z[-ffmpeg8].windows.zip [FOLDER FOR PICTURES]
It is unpacked in a folder with a space and an accent, and started without the Python, Qt and ffmpeg of this computer."""
import filecmp
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packaging"))
from copy_program import copy_program  # noqa: E402

for stream in (sys.stdout, sys.stderr):
    stream.reconfigure(encoding="utf-8", errors="replace")
bad = []


def check(name, cond, extra=""):
    print(("ok    " if cond else "FAIL  ") + name + (f"  [{extra}]" if extra and not cond else ""), flush=True)
    if not cond:
        bad.append(name)
        if os.environ.get("GITHUB_ACTIONS"):
            print(f"::error title=The Windows package::{name}")


def icon_pictures(program):
    """{what: the pixel in the middle of the icon of a program, as (red, green, blue)}: in the sizes of the taskbar, and as the desktop of Windows shows it."""
    import ctypes
    from ctypes import wintypes as w
    user, gdi, shell = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32"), ctypes.WinDLL("shell32")

    class Info(ctypes.Structure):                # SHFILEINFOW
        _fields_ = [("icon", w.HICON), ("number", ctypes.c_int), ("attributes", w.DWORD), ("name", w.WCHAR * 260), ("kind", w.WCHAR * 80)]

    class Header(ctypes.Structure):              # BITMAPINFOHEADER
        _fields_ = [("size", w.DWORD), ("w", w.LONG), ("h", w.LONG), ("planes", w.WORD), ("bits", w.WORD), ("rest", w.DWORD * 6)]
    user.PrivateExtractIconsW.argtypes = [w.LPCWSTR, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.POINTER(w.HICON), ctypes.POINTER(w.UINT), w.UINT, w.UINT]
    user.DrawIconEx.argtypes = [w.HDC, ctypes.c_int, ctypes.c_int, w.HICON, ctypes.c_int, ctypes.c_int, w.UINT, w.HBRUSH, w.UINT]
    user.DestroyIcon.argtypes = [w.HICON]
    shell.SHGetFileInfoW.argtypes, shell.SHGetFileInfoW.restype = [w.LPCWSTR, w.DWORD, ctypes.POINTER(Info), w.UINT, w.UINT], ctypes.c_size_t
    gdi.CreateCompatibleDC.argtypes, gdi.CreateCompatibleDC.restype = [w.HDC], w.HDC
    gdi.CreateDIBSection.argtypes = [w.HDC, ctypes.POINTER(Header), w.UINT, ctypes.POINTER(ctypes.c_void_p), w.HANDLE, w.DWORD]
    gdi.CreateDIBSection.restype = w.HBITMAP
    gdi.SelectObject.argtypes, gdi.SelectObject.restype = [w.HDC, w.HGDIOBJ], w.HGDIOBJ
    gdi.DeleteObject.argtypes, gdi.DeleteDC.argtypes = [w.HGDIOBJ], [w.HDC]

    def middle(icon, size):
        bits, dc = ctypes.c_void_p(), gdi.CreateCompatibleDC(None)
        bitmap = gdi.CreateDIBSection(dc, ctypes.byref(Header(40, size, -size, 1, 32)), 0, ctypes.byref(bits), None, 0)
        old = gdi.SelectObject(dc, bitmap)
        user.DrawIconEx(dc, 0, 0, icon, size, size, 0, None, 3)
        gdi.GdiFlush()
        blue, green, red = ctypes.string_at(bits.value + (size // 2 * size + size // 2) * 4, 3)
        gdi.SelectObject(dc, old)
        gdi.DeleteObject(bitmap)
        gdi.DeleteDC(dc)
        user.DestroyIcon(icon)
        return red, green, blue
    out = {}
    for size in (16, 24, 32, 48):
        icon, number = w.HICON(), w.UINT()
        got = user.PrivateExtractIconsW(str(program), 0, size, size, ctypes.byref(icon), ctypes.byref(number), 1, 0)
        out[size] = middle(icon, size) if got == 1 and icon.value else None
    ctypes.OleDLL("ole32").CoInitialize(None)
    for what, flags, size in (("desktop, large", 0x100, 32), ("desktop, small", 0x101, 16)):                     # SHGFI_ICON, SHGFI_SMALLICON
        info = Info()
        got = shell.SHGetFileInfoW(str(program), 0, ctypes.byref(info), ctypes.sizeof(info), flags)
        out[what] = middle(info.icon, size) if got and info.icon else None
    return out


work = Path(tempfile.mkdtemp(prefix="ffrec câmera "))
pictures = Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else work / "pictures"
pictures.mkdir(parents=True, exist_ok=True)
with zipfile.ZipFile(sys.argv[1]) as z:
    z.extractall(work)
home, exe = work / "ffrec", ".exe" if os.name == "nt" else ""
if not exe:
    os.chmod(home / "ffrec", 0o755)
version = re.search(r'^APP_VERSION = "(.*)"', (ROOT / "ffrec.py").read_text(encoding="utf-8"), re.M).group(1)
app = next(home.rglob("app/ffrec.py")).parent
copy_program(str(work / "program"))
want = [p.relative_to(work / "program") for p in (work / "program").rglob("*") if p.is_file()]
check("the program is the one of this folder", want and all(filecmp.cmp(work / "program" / p, app / p, shallow=False) for p in want))
check("its version is in the README", version in (home / "README.txt").read_text(encoding="utf-8"))
check("the license of ffrec is there", "MIT License" in (home / "LICENSE.txt").read_text(encoding="utf-8"))
env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("PYTHON", "QT_"))}
env["PATH"] = os.path.join(os.environ.get("WINDIR", "/usr"), "System32" if exe else "bin")
env["APPDATA"] = str(work / "settings")
if exe:
    for name in ("LICENSE.txt", "README.txt", "ffprobe.exe"):
        check(f"ffmpeg has {name}", (home / "ffmpeg" / name).exists())
    r = subprocess.run([home / "ffmpeg/ffmpeg.exe", "-hide_banner", "-encoders"], capture_output=True, text=True, env=env)
    missing = [e for e in ("libx264", "libx265", "libvpx-vp9", "libopus", "libmp3lame", "h264_amf", "h264_qsv", "h264_nvenc", "h264_mf", "hevc_amf", "hevc_qsv", "hevc_nvenc", "hevc_mf") if f" {e} " not in r.stdout]
    check("ffmpeg has the encoders", not missing, str(missing))
    new = "-ffmpeg8." in Path(sys.argv[1]).name
    r = subprocess.run([home / "ffmpeg/ffmpeg.exe", "-version"], capture_output=True, text=True, env=env)
    check(f"its ffmpeg is version {'8' if new else '6.1'}", r.stdout.startswith("ffmpeg version 8." if new else "ffmpeg version 6.1."), r.stdout[:60])
    if new:                                      # why this package exists
        r = subprocess.run([home / "ffmpeg/ffmpeg.exe", "-hide_banner", "-muxers"], capture_output=True, text=True, env=env)
        check("ffmpeg has WHIP", " whip " in r.stdout)
    seen = icon_pictures(home / "ffrec.exe")
    print("      the middle of its icon:", seen)
    check("ffrec.exe has its icon, the red dot, in every size", all(c and c[0] > 170 and c[1] < 90 and c[2] < 90 for c in seen.values()), str(seen))
# (on a desktop the pictures have the letters of Windows; "offscreen" has none there)
env["QT_QPA_PLATFORM"] = "windows" if exe else "offscreen"
for tab in ("preview", "video", "audio", "sources", "effects", "output", "presets"):
    pic = pictures / f"{tab}.png"
    pic.unlink(missing_ok=True)
    try:
        r = subprocess.run([home / f"ffrec{exe}", "--presets", str(work / "p.json"), "--tab", tab, "--screenshot", str(pic)], env=env, capture_output=True, text=True, timeout=90)
        check(f"it draws the tab {tab}", r.returncode == 0 and pic.exists() and pic.stat().st_size > 5000, f"{r.returncode} {r.stderr[-600:]}")
    except subprocess.TimeoutExpired:
        check(f"it draws the tab {tab}", False, "it did not end: a message is waiting?")
p = subprocess.Popen([home / f"ffrec{exe}"], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(12)
check("it starts and keeps running", p.poll() is None, str(p.returncode))
p.kill()
p.wait()
time.sleep(1)
shutil.rmtree(work, ignore_errors=True)
print("The package is good." if not bad else f"{len(bad)} FAILED")
sys.exit(1 if bad else 0)
