"""Start the server in the background (restarting an outdated copy) and open the app window."""
import json
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

APP = Path(__file__).resolve().parent
URL = "http://127.0.0.1:8765"
HELIUM = r"C:\Users\Admin\Helium\chrome.exe"


def up():
    try:
        with socket.create_connection(("127.0.0.1", 8765), timeout=0.3):
            return True
    except OSError:
        return False


def outdated():
    """A copy started before the program files changed (or a very old copy) must be restarted."""
    try:
        s = json.load(urllib.request.urlopen(URL + "/api/settings", timeout=3))
        return s.get("stale", True)
    except Exception:
        return False


if up() and outdated():
    try:
        urllib.request.urlopen(urllib.request.Request(URL + "/api/quit", data=b"{}",
                               headers={"Content-Type": "application/json"}), timeout=3)
    except Exception:
        pass
    for _ in range(50):
        if not up():
            break
        time.sleep(0.2)

if not up():
    pyw = Path(sys.executable).with_name("pythonw.exe")
    subprocess.Popen([str(pyw if pyw.exists() else sys.executable), str(APP / "server.py")], cwd=APP,
                     creationflags=0x00000008 | 0x08000000)   # DETACHED_PROCESS | CREATE_NO_WINDOW
    for _ in range(100):
        if up():
            break
        time.sleep(0.2)

profile = APP / ".window-profile"
args = [f"--app={URL}", f"--user-data-dir={profile}", "--window-size=1240,900", "--no-first-run"]
try:
    subprocess.Popen([HELIUM, *args])
except OSError:
    subprocess.Popen(["cmd", "/c", "start", "msedge", *args], creationflags=0x08000000)
