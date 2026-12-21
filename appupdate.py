"""Program updates for the PC exe: the newest code is taken from the GitHub repository in update.json.

The exe carries Python, yt-dlp and ffmpeg; the program itself (*.py, pages) can be replaced without a new exe.
New code is unpacked to <data>/app_new and switched in at the next start (the running copy is never touched).
"""
import io
import json
import os
import shutil
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

EVERY = 86400                      # automatic check once a day
UA = {"User-Agent": "KinoDoma"}
SKIP = ("android/", "dist/", "build/", "pc/build/", "pc/dist/")     # not needed by the program


def _ver(v):
    return tuple(int(x) for x in str(v).strip().split(".") if x.isdigit()) or (0,)


def version(app):
    try:
        return (Path(app) / "version.txt").read_text(encoding="utf-8").strip()
    except OSError:
        return "0"


def _cfg(app):
    try:
        c = json.loads((Path(app) / "update.json").read_text(encoding="utf-8"))
        return c["repo"], c.get("branch", "main")
    except Exception:
        return None, None


def latest(app):
    repo, branch = _cfg(app)
    if not repo:
        raise RuntimeError("адрес обновлений не настроен")
    url = f"https://raw.githubusercontent.com/{repo}/{branch}/version.txt?t={int(time.time())}"
    if os.environ.get("VD_UPDATE_TEST"):                 # a local copy of the repository, for testing a build
        url = os.environ["VD_UPDATE_TEST"] + "/version.txt"
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=20) as r:
        return r.read().decode("utf-8").strip()


def update(data, app):
    """Download the newest program if it is newer. -> {version, restart?}"""
    cur, new_v = version(app), latest(app)
    if _ver(new_v) <= _ver(cur):
        return {"version": cur, "latest": True}
    repo, branch = _cfg(app)
    url = os.environ.get("VD_UPDATE_TEST", "") + "/main.zip" if os.environ.get("VD_UPDATE_TEST") else \
        f"https://codeload.github.com/{repo}/zip/refs/heads/{branch}"
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=180) as r:
        blob = r.read()
    new = Path(data) / "app_new"
    tmp = Path(data) / "app_tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        names = z.namelist()
        top = names[0].split("/")[0] + "/"
        for m in names:
            rel = m[len(top):]
            if not rel or m.endswith("/") or rel.startswith(SKIP) or ".." in rel:
                continue
            dst = tmp / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            with z.open(m) as src, open(dst, "wb") as out:
                shutil.copyfileobj(src, out)
    if not (tmp / "server.py").exists() or _ver(version(tmp)) <= _ver(cur):
        shutil.rmtree(tmp, ignore_errors=True)
        raise RuntimeError("файл обновления неполный")
    shutil.rmtree(new, ignore_errors=True)
    tmp.rename(new)
    (Path(data) / "app_checked").write_text(str(time.time()))
    return {"version": version(new), "restart": True}


def pending(data):
    """A newer program is already downloaded and waits for a restart."""
    return version(Path(data) / "app_new") if (Path(data) / "app_new" / "server.py").exists() else ""


def auto(data, app):
    """Background check once a day: a new version is downloaded quietly and used from the next start."""
    def run():
        stamp = Path(data) / "app_checked"
        try:
            if time.time() - float(stamp.read_text()) < EVERY:
                return
        except (OSError, ValueError):
            pass
        try:
            r = update(data, app)
            stamp.write_text(str(time.time()))
            print("app update", r, flush=True)
        except Exception as e:
            print("app update", str(e)[:150], flush=True)
    threading.Thread(target=run, daemon=True).start()
