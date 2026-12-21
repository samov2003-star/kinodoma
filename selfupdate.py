"""yt-dlp updates without pip (the phone app): the newest wheel from PyPI goes to <data>/pylib.

Sites change often and old yt-dlp stops finding videos, so the app checks every 2 days by itself.
The wheel is checked against the sha256 PyPI publishes; it is unpacked next to the app data and
put first on sys.path at the next start (the running copy is never replaced while in use).
"""
import hashlib
import io
import json
import shutil
import sys
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

PYPI = "https://pypi.org/pypi/yt-dlp/json"
EVERY = 2 * 86400


def activate(data):
    """Call before `import yt_dlp`: switch to a downloaded update, if there is one."""
    d, new = Path(data) / "pylib", Path(data) / "pylib_new"
    if (new / "yt_dlp").exists():
        shutil.rmtree(d, ignore_errors=True)
        new.rename(d)
    if (d / "yt_dlp").exists() and str(d) not in sys.path:
        sys.path.insert(0, str(d))


def _ver(v):
    return tuple(int(x) for x in str(v).split(".") if x.isdigit())


def update(data, current):
    with urllib.request.urlopen(urllib.request.Request(PYPI, headers={"User-Agent": "KinoDoma"}), timeout=20) as r:
        info = json.load(r)
    latest = info["info"]["version"]
    if _ver(latest) <= _ver(current):
        return {"version": current}
    whl = next(f for f in info["urls"] if f["filename"].endswith("-py3-none-any.whl"))
    with urllib.request.urlopen(whl["url"], timeout=120) as r:
        blob = r.read()
    if hashlib.sha256(blob).hexdigest() != whl["digests"]["sha256"]:
        raise RuntimeError("файл обновления повреждён")
    new = Path(data) / "pylib_new"
    shutil.rmtree(new, ignore_errors=True)
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        for m in z.namelist():
            if m.startswith("yt_dlp/"):
                z.extract(m, new)
    (Path(data) / "ytdlp_checked").write_text(str(time.time()))
    return {"version": latest, "restart": True}


def auto(data, current):
    """Background check every 2 days; the update is used from the next start."""
    def run():
        stamp = Path(data) / "ytdlp_checked"
        try:
            if stamp.exists() and time.time() - float(stamp.read_text() or 0) < EVERY:
                return
            r = update(data, current)
            stamp.write_text(str(time.time()))
            print("yt-dlp auto update:", r, flush=True)
        except Exception as e:
            print("yt-dlp auto update failed:", str(e)[:120], flush=True)
    threading.Thread(target=run, daemon=True).start()
