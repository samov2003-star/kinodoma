"""KinoDoma.exe: starts the program (from an updated copy if there is one) and opens its window.

Python, yt-dlp and ffmpeg are inside the exe; the program code is in _internal/app or, once updated
from GitHub, in %LOCALAPPDATA%/KinoDoma/data/app. A second start only opens the window.
"""
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import traceback
import deps  # noqa: F401  (packs what the program needs)
from pathlib import Path

PORT = int(os.environ.get("KD_PORT") or 8765)          # KD_* only for testing a build next to the real one
URL = f"http://127.0.0.1:{PORT}"
EXE = Path(sys.executable)
BASE = Path(getattr(sys, "_MEIPASS", EXE.parent))
BUNDLED = BASE / "app"
DATA = Path(os.environ.get("KD_DATA") or Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "KinoDoma" / "data")
DATA.mkdir(parents=True, exist_ok=True)
RESTART = "--restart" in sys.argv


def up():
    try:
        with socket.create_connection(("127.0.0.1", PORT), timeout=0.3):
            return True
    except OSError:
        return False


def ver(d):
    try:
        v = (d / "version.txt").read_text(encoding="utf-8").strip()
        return tuple(int(x) for x in v.split(".") if x.isdigit())
    except OSError:
        return (0,)


def pick_app():
    """Switch in a downloaded update; use it unless the exe itself carries a newer program."""
    new, cur = DATA / "app_new", DATA / "app"
    os.chdir(DATA)                                  # a folder we are in cannot be replaced
    if (new / "server.py").exists():
        for _ in range(40):                         # the old copy may still be closing
            try:
                if cur.exists():
                    shutil.rmtree(cur)
                new.rename(cur)
                break
            except OSError:
                time.sleep(0.5)
    for d in (cur, new):                            # could not switch: run the update from where it is
        try:
            if (d / "server.py").exists() and ver(d) >= ver(BUNDLED):
                return d
        except Exception:
            pass
    return BUNDLED


def window():
    if os.environ.get("KD_NOWINDOW"):
        return
    args = [f"--app={URL}", f"--user-data-dir={DATA / 'window'}", "--window-size=1240,900", "--no-first-run"]
    la = os.environ.get("LOCALAPPDATA", "")
    pf = [os.environ.get(k, "") for k in ("ProgramFiles", "ProgramFiles(x86)")]
    for b in [r"C:\Users\Admin\Helium\chrome.exe", rf"{la}\Google\Chrome\Application\chrome.exe",
              *[rf"{p}\Google\Chrome\Application\chrome.exe" for p in pf],
              *[rf"{p}\Microsoft\Edge\Application\msedge.exe" for p in pf]]:
        if b and Path(b).exists():
            subprocess.Popen([b, *args])
            return
    os.startfile(URL)


LEGACY = [Path(r"D:\VideoDownloader")]               # the old Python copy on the owner's PC


def first_start():
    """Once: bring over history and settings of the old copy, and put «Кино дома» on the desktop."""
    for old in LEGACY:
        for name in ("history.json", "settings.json"):
            if (old / name).exists() and not (DATA / name).exists():
                shutil.copy2(old / name, DATA / name)          # a copy: the old program keeps its own
    mark = DATA / "shortcut_done"
    if mark.exists() or os.environ.get("KD_NOWINDOW"):
        return
    ps = ("$d=[Environment]::GetFolderPath('Desktop');$s=(New-Object -ComObject WScript.Shell).CreateShortcut($d+'\\KinoDoma.lnk');"
          f"$s.TargetPath='{EXE}';$s.WorkingDirectory='{EXE.parent}';$s.IconLocation='{EXE},0';$s.Save();"
          "Move-Item -Force ($d+'\\KinoDoma.lnk') ($d+'\\Кино дома.lnk')")   # WScript cannot save a Russian name
    try:                                            # -EncodedCommand: the Russian name reaches PowerShell intact
        enc = __import__("base64").b64encode(ps.encode("utf-16-le")).decode()
        r = subprocess.run(["powershell", "-NoProfile", "-EncodedCommand", enc], creationflags=0x08000000, timeout=30)
        if r.returncode == 0:
            mark.write_text("1")
    except Exception:
        pass


def run():
    for _ in range(50 if RESTART else 0):          # the old copy is shutting down
        if not up():
            break
        time.sleep(0.2)
    if up():
        if not RESTART:
            window()
        return
    first_start()
    app = pick_app()
    if not (DATA / "ru_titles.json").exists() and (app / "ru_titles.json").exists():
        shutil.copy2(app / "ru_titles.json", DATA / "ru_titles.json")
    ff = BASE / "ffmpeg" / "ffmpeg.exe"           # ffmpeg (joins video+sound) and deno (YouTube) come with the exe
    os.environ["PATH"] = str(BASE / "ffmpeg") + os.pathsep + os.environ.get("PATH", "")
    os.environ.update(VD_FROZEN="1", VD_DATA=str(DATA), VD_EXE=str(EXE), VD_PORT=str(PORT),
                      **({"VD_FFMPEG": str(ff)} if ff.exists() else {}))
    os.environ.setdefault("VD_OUT", str(Path.home() / "Videos" / "Кино дома"))
    os.chdir(app)
    sys.path.insert(0, str(app))
    try:
        import server
    except Exception:                               # an update that does not start: back to the exe's copy
        (DATA / "log.txt").open("a", encoding="utf-8").write("update failed\n" + traceback.format_exc())
        if app == BUNDLED:
            raise
        for m in [m for m in sys.modules if getattr(sys.modules[m], "__file__", "") and
                  str(app) in str(getattr(sys.modules[m], "__file__", ""))]:
            del sys.modules[m]
        sys.path.remove(str(app))
        shutil.rmtree(app, ignore_errors=True)
        os.chdir(BUNDLED)
        sys.path.insert(0, str(BUNDLED))
        import server
    threading.Thread(target=server.main, daemon=True).start()
    for _ in range(150):
        if up():
            break
        time.sleep(0.2)
    if not RESTART:
        window()
    while True:                                     # the server lives as long as this process
        time.sleep(3600)


if __name__ == "__main__":
    run()
