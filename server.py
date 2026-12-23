"""Video Downloader: local web app on http://127.0.0.1:8765 (yt-dlp + ffmpeg + browser sniffer)."""
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import urllib.request
from urllib.parse import parse_qs, quote, urljoin, urlparse

APP = Path(__file__).resolve().parent
MOBILE = os.environ.get("VD_MOBILE") == "1"           # the phone app (APK): no ffmpeg, no browser window
FROZEN = os.environ.get("VD_FROZEN") == "1"           # the PC exe (KinoDoma.exe): updates itself from GitHub
DATA = Path(os.environ.get("VD_DATA") or APP)          # history, settings, caches
DATA.mkdir(parents=True, exist_ok=True)
WEB = Path(os.environ.get("VD_WEB") or APP)            # pages and static files
LOG = DATA / "log.txt"
if sys.stdout is None or sys.stderr is None:          # started with pythonw (no console)
    _f = open(LOG, "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = _f
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(errors="replace")               # a log line in Russian must never break an answer
    except Exception:
        pass

if MOBILE or FROZEN:
    import selfupdate                                  # noqa: E402
    selfupdate.activate(DATA)                          # a newer yt-dlp downloaded earlier
from collections import OrderedDict, deque  # noqa: E402
import yt_dlp                                          # noqa: E402
from yt_dlp.utils import DownloadCancelled, download_range_func  # noqa: E402

try:
    from sniffer import Sniff                          # noqa: E402  (Playwright: PC only)
except Exception:
    Sniff = None
import channels                                        # noqa: E402
import catalog                                         # noqa: E402
import finder                                          # noqa: E402
import fresh                                           # noqa: E402
import manga                                           # noqa: E402
import movies                                          # noqa: E402
import subs                                            # noqa: E402
from concurrent.futures import ThreadPoolExecutor      # noqa: E402
from providers import BY_ID, PROVIDERS, yummy          # noqa: E402

PORT = int(os.environ.get("VD_PORT", "8765"))
SETTINGS_FILE = DATA / "settings.json"
DEFAULTS = {"out_dir": os.environ.get("VD_OUT") or r"D:\Скачанное видео", "workers": 2, "simple": True, "no_cam": True}
FFMPEG = os.environ.get("VD_FFMPEG") or shutil.which("ffmpeg") or "ffmpeg"
VIDEO_EXT = {".mp4", ".mkv", ".webm", ".mov", ".m4v", ".ts", ".mp3", ".m4a"}
FFPROBE = shutil.which("ffprobe") or "ffprobe"
NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def load_settings():
    s = dict(DEFAULTS)
    try:
        s.update(json.loads(SETTINGS_FILE.read_text(encoding="utf-8")))
    except Exception:
        pass
    return s


SETTINGS = load_settings()


def save_settings():
    SETTINGS_FILE.write_text(json.dumps(SETTINGS, ensure_ascii=False, indent=1), encoding="utf-8")


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def clean_err(e):
    s = re.sub(r"\x1b\[[0-9;]*m", "", str(e)).replace("ERROR: ", "")
    return s.strip()[:400]


WHY = (
    (r"Unsupported URL", "Этот сайт программа напрямую не поддерживает" + (". Попробуйте ту же ссылку на компьютере: там программа ищет видео в плеере страницы" if MOBILE else "")),
    (r"not a bot", "Сайт временно просит подтвердить, что вы не робот. Попробуйте позже"),
    (r"log(ged)?.?in|cookies|account authentication|sign in|private|registered users|members", "Сайт показывает это видео только после входа в аккаунт — скачать его нельзя"),
    (r"impersonat", "Этот сайт не отдаёт видео программам"),
    (r"HTTP Error 404|removed|no longer available|video is unavailable|not found|does not exist|удален", "Видео удалено или ссылка неверная"),
    (r"in your country|geo.?restrict|your location", "Видео недоступно в вашей стране"),
    (r"HTTP Error 403|Forbidden", "Сайт отказал: видео закрыто или недоступно в вашей стране"),
    (r"No video could be found|no video formats|no video in", "По этой ссылке нет видео"),
    (r"timed out|getaddrinfo|Network is unreachable|Connection (reset|refused|aborted)", "Сайт не отвечает — проверьте интернет и попробуйте ещё раз"),
)


def plain_err(e):
    """The reason in plain words for the person; the original text stays in the log."""
    s = clean_err(e)
    return next((t for r, t in WHY if re.search(r, s, re.I)), s)


def safe_name(s, n=120):
    s = re.sub(r'[\\/:*?"<>|\r\n\t]+', " ", s or "video").strip(" .")
    return (s[:n].strip() or "video").replace("%", "%%")


def parse_time(s):
    s = (s or "").strip().replace(",", ".")
    if not s:
        return None
    sec = 0.0
    for part in s.split(":"):
        sec = sec * 60 + float(part or 0)
    return sec


def has_nvenc():
    try:
        r = subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                            "color=black:s=640x360", "-t", "0.1", "-c:v", "h264_nvenc", "-f", "null", "-"],
                           capture_output=True, timeout=20, creationflags=NO_WINDOW)
        return r.returncode == 0
    except Exception:
        return False


NVENC = False if MOBILE else has_nvenc()


def code_stamp():
    if MOBILE:
        return 0
    files = list(APP.glob("*.py")) + list((APP / "providers").glob("*.py"))
    return max((f.stat().st_mtime for f in files), default=0)


BUILD = code_stamp()                         # code changed on disk after start -> "stale"


def restart_soon():
    if FROZEN:                                          # the exe starts itself again once this copy is gone
        os.chdir(DATA)                                  # not the program folder: the new copy replaces it
        subprocess.Popen([os.environ["VD_EXE"], "--restart"], cwd=str(DATA), creationflags=0x08000008)
        threading.Thread(target=lambda: (time.sleep(0.4), os._exit(0)), daemon=True).start()
        return
    pyw = Path(sys.executable).with_name("pythonw.exe")
    exe = str(pyw if pyw.exists() else sys.executable)
    helper = ("import time,subprocess,socket\n"
              "for _ in range(50):\n"
              "    try:\n"
              f"        socket.create_connection(('127.0.0.1',{PORT}),timeout=0.2).close(); time.sleep(0.2)\n"
              "    except OSError: break\n"
              f"subprocess.Popen([{exe!r}, {str(APP / 'server.py')!r}], cwd={str(APP)!r}, creationflags=0x08000008)\n")
    subprocess.Popen([exe, "-c", helper], creationflags=0x08000008)
    threading.Thread(target=lambda: (time.sleep(0.4), os._exit(0)), daemon=True).start()

# ---------------------------------------------------------------- jobs
JOBS = {}            # id -> job dict
JOB_ORDER = []
JOB_Q = queue.Queue()
SNIFFS = {}          # id -> Sniff
LOCK = threading.Lock()


def public_job(j):
    keys = ("id", "url", "title", "thumb", "status", "phase", "progress", "speed", "eta",
            "file", "error", "mode", "created", "note", "missing")
    return {k: j.get(k) for k in keys}


def new_job(url, opts, title="", thumb="", stream=None):
    j = {"id": uuid.uuid4().hex[:10], "url": url, "title": title or url, "thumb": thumb,
         "status": "queued", "phase": "В очереди", "progress": 0, "speed": "", "eta": "",
         "file": "", "error": "", "opts": opts, "stream": stream, "cancel": False,
         "mode": opts.get("mode", "video"), "created": time.time(), "proc": None}
    with LOCK:
        JOBS[j["id"]] = j
        JOB_ORDER.append(j["id"])
    JOB_Q.put(j["id"])
    save_queue()
    return j


QUEUE_FILE = DATA / "queue.json"


def save_queue():
    """Unfinished downloads are kept on disk: they go on by themselves after the app was closed or killed."""
    with LOCK:
        q = [{k: j.get(k) for k in ("url", "title", "thumb", "opts", "stream", "stem", "src", "runs")}
             for j in map(JOBS.get, JOB_ORDER) if j and j["status"] in ("queued", "running") and not j["cancel"]]
        try:
            tmp = QUEUE_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(q, ensure_ascii=False), encoding="utf-8")
            tmp.replace(QUEUE_FILE)
        except Exception as e:
            log("queue", str(e)[:100])


def restore_queue():
    try:
        q = json.loads(QUEUE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return
    for x in q:
        if (x.get("runs") or 0) >= 5 or not x.get("url"):      # never started properly: do not try forever
            continue
        j = new_job(x["url"], x.get("opts") or {}, x.get("title") or "", x.get("thumb") or "", x.get("stream"))
        j.update(stem=x.get("stem"), src=x.get("src") or 0, runs=(x.get("runs") or 0) + 1, phase="Продолжу после перезапуска")
    save_queue()
    if PAIR_TMP and PAIR_TMP.exists():             # pieces nobody will continue
        keep = tuple(j["stem"] + "." for j in JOBS.values() if j.get("stem"))
        for p in PAIR_TMP.iterdir():
            if not (keep and p.name.startswith(keep)):
                p.unlink(missing_ok=True)


def fmt_speed(b):
    if not b:
        return ""
    for unit in ("Б/с", "КБ/с", "МБ/с", "ГБ/с"):
        if b < 1024:
            return f"{b:.0f} {unit}" if unit == "Б/с" else f"{b:.1f} {unit}"
        b /= 1024
    return ""


def fmt_eta(s):
    if s is None:
        return ""
    s = int(s)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def side(f):
    """The "p" of a video: the short side, so that an upright 360x640 is 360p, not 640p."""
    w, h = f.get("width") or 0, f.get("height") or 0
    return min(w, h) if w and h else h


def phone_format(top):
    """One ready file with picture and sound: 480p and better first, pieces of a stream before a plain file, not above `top`."""
    def pick(ctx):
        full = [f for f in ctx["formats"] if f.get("vcodec") != "none" and f.get("acodec") != "none"] or list(ctx["formats"])
        ok = [f for f in full if 0 < side(f) <= top]
        good = [f for f in ok if side(f) >= 480]
        hls = lambda l: [f for f in l if "m3u8" in (f.get("protocol") or "")]
        best = next((l for l in (hls(good), good, hls(ok), ok, full) if l), None)
        if best:
            yield best[-1]
    return pick


def ydl_opts(j, headers=None, fixed_title=None):
    o = j["opts"]
    lo, hi = j.get("span") or (0, 100)         # picture and sound are downloaded one after another: one common percent
    out = Path(o.get("out_dir") or SETTINGS["out_dir"])
    if o.get("subdir"):
        out = out / safe_name(o["subdir"], 80).replace("%%", "%")
    out.mkdir(parents=True, exist_ok=True)
    name = (safe_name(fixed_title) if fixed_title else "%(title).120B") + ".%(ext)s"

    def hook(d):
        if j["cancel"]:
            raise DownloadCancelled("cancel")
        if d["status"] == "downloading":
            tb = d.get("total_bytes") or d.get("total_bytes_estimate")
            if tb:
                j["progress"] = round(lo + min(1, d.get("downloaded_bytes", 0) / tb) * (hi - lo), 1)
            elif d.get("fragment_count"):
                j["progress"] = round(lo + (d.get("fragment_index") or 0) / d["fragment_count"] * (hi - lo), 1)
            j["speed"], j["eta"] = fmt_speed(d.get("speed")), fmt_eta(d.get("eta"))
            info = d.get("info_dict") or {}
            audio_only = info.get("vcodec") == "none"
            j["phase"] = "Скачиваю звук" if (audio_only and j["mode"] == "video") else "Скачиваю"
        elif d["status"] == "finished":
            j["progress"] = hi

    def pphook(d):
        if d["status"] == "started":
            j["phase"], j["speed"], j["eta"] = "Обработка", "", ""
        elif d["status"] == "finished":
            fp = (d.get("info_dict") or {}).get("filepath")
            if fp:
                j["file"] = fp

    opts = {
        "paths": {"home": str(out), "temp": str(out / ".part")},
        "outtmpl": {"default": name},
        "windowsfilenames": True,
        "noplaylist": True,
        "quiet": True, "no_warnings": True, "noprogress": True,
        "progress_hooks": [hook], "postprocessor_hooks": [pphook],
        "concurrent_fragment_downloads": 4,
        "retries": 15, "fragment_retries": 25,
        "skip_unavailable_fragments": False,       # never save an episode with holes
        "retry_sleep_functions": {"http": lambda n: min(2 ** n, 30),
                                  "fragment": lambda n: min(2 ** n, 30)},
        "ffmpeg_location": FFMPEG,
        "postprocessors": [],
    }
    if headers:
        opts["http_headers"] = headers
    if MOBILE:                          # phone: no ffmpeg -> one ready file (video+sound), HLS joined natively
        # sites (VK) throttle one connection: HLS pieces are fetched 8 at a time, 720p is plenty on a phone
        q = str(o.get("quality") or "")
        q = min(1080, int(q)) if q.isdigit() else 0
        top = q or 1080
        opts.update(format=phone_format(top),
                    format_sort=[f"res:{q or 720}", "proto:m3u8"], hls_prefer_native=True, postprocessors=[],
                    concurrent_fragment_downloads=8, fixup="never")
        if o.get("mode") == "audio":               # the sound as the site keeps it: there is nothing on the phone to make MP3 with
            opts.update(format="ba[ext=m4a][protocol^=http]/ba[ext=mp3][protocol^=http]/ba[ext=m4a]/ba/b[height<=480]/b", format_sort=["lang", "abr"])
        opts.pop("ffmpeg_location", None)
        return opts
    if o.get("mode") == "audio":
        opts["format"] = "ba/b"
        opts["postprocessors"].append({"key": "FFmpegExtractAudio", "preferredcodec": "mp3",
                                       "preferredquality": "320"})
    else:
        q = o.get("quality") or "best"
        lg = o.get("lang")
        opts["format"] = (f"bv*+ba[language^={lg}]/" if lg and re.fullmatch(r"[a-z]{2}", lg) else "") + "bv*+ba/b"
        opts["format_sort"] = ([f"res:{q}"] if q != "best" else ["res"]) + ["vcodec:h264", "acodec:aac"]
        opts["merge_output_format"] = "mp4"
        if o.get("subs"):
            opts.update({"writesubtitles": True, "subtitleslangs": ["ru.*", "ru", "en.*", "en"]})
            opts["postprocessors"].append({"key": "FFmpegEmbedSubtitle"})
    s, e = parse_time(o.get("start")), parse_time(o.get("end"))
    if s is not None or e is not None:
        opts["download_ranges"] = download_range_func(None, [(s or 0, e if e is not None else float("inf"))])
        opts["force_keyframes_at_cuts"] = True
    return opts


TAKEN = set()       # file stems reserved by running jobs (two jobs, same video)


def unique_stem(folder, stem, audio=False):
    n, s = 1, stem
    def busy(x):
        if (("a:" if audio else "v:") + x.lower()) in TAKEN:
            return True
        return any((p.suffix.lower() == ".mp3") == audio and p.suffix.lower() != ".part"
                   for p in folder.glob(glob_escape(x) + ".*"))
    with LOCK:
        while busy(s):
            n += 1
            s = f"{stem} ({n})"
        TAKEN.add(("a:" if audio else "v:") + s.lower())
    return s


def glob_escape(s):
    return re.sub(r"([\[\]*?])", r"[\1]", s)


JOIN_LOCK = threading.Lock()


def join_tracks(j, video, audio, out, length=0):
    """Picture + sound -> one MP4 without re-encoding. On Android its own tools do it, elsewhere ffmpeg. Gives seconds."""
    try:
        from java import jclass                    # inside the APK
    except ImportError:
        r = subprocess.run([FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-i", str(video), "-i", str(audio),
                            "-map", "0:v", "-map", "1:a", "-c", "copy", "-f", "mp4", str(out)],
                           capture_output=True, text=True, errors="replace", creationflags=NO_WINDOW)
        if r.returncode:
            raise RuntimeError(r.stderr[-200:])
        r = subprocess.run([shutil.which("ffprobe") or FFMPEG.replace("ffmpeg.exe", "ffprobe.exe"), "-v", "error", "-show_entries",
                            "format=duration", "-of", "csv=p=0", str(out)], capture_output=True, text=True, creationflags=NO_WINDOW)
        return float(r.stdout.strip() or 0)
    Mux, res = jclass("ru.kinodoma.Mux"), {}

    def go():
        try:
            res["ms"] = Mux.join(str(video), str(audio), str(out))
        except BaseException as e:
            res["err"] = e
    with JOIN_LOCK:
        t = threading.Thread(target=go, daemon=True)
        t.start()
        while t.is_alive():
            t.join(1)
            if length:
                j["progress"] = round(97 + min(1, Mux.pos / 1000 / length) * 2.5, 1)
                j["phase"] = f"Склеиваю видео и звук: {min(100, int(Mux.pos / 10 / length))}%"
            if j["cancel"]:
                Mux.stop = True
    if j["cancel"]:
        raise DownloadCancelled("cancel")
    if "err" in res:
        raise RuntimeError(f"не склеилось: {res['err']}")
    return res["ms"] / 1000


def clean_adts(f):
    """Sound from a stream comes with an ID3 tag before every piece; the joiner wants plain AAC frames."""
    b, out, i = f.read_bytes(), bytearray(), 0
    if b[:3] != b"ID3" and b[:1] != b"\xff":
        return
    while i + 10 <= len(b):
        if b[i:i + 3] == b"ID3":
            i += 10 + (b[i + 6] << 21 | b[i + 7] << 14 | b[i + 8] << 7 | b[i + 9])
        elif b[i] == 0xFF and b[i + 1] & 0xF6 == 0xF0:
            n = (b[i + 3] & 3) << 11 | b[i + 4] << 3 | b[i + 5] >> 5
            if n < 7:
                i += 1
                continue
            out += b[i:i + n]
            i += n
        else:
            i += 1
    f.write_bytes(out)


def pick_pairs(info, height, lang=None):
    """[(picture, sound)] worth trying, best first: plain files, then the pieces of a stream."""
    fs = [f for f in info.get("formats") or [] if f.get("url")]
    out = []
    for hls in (False, True):
        ok = lambda f: ("m3u8" in (f.get("protocol") or "")) == hls and (hls or (f.get("protocol") or "").startswith("http")
                                                                          and "dash" not in f["protocol"])
        vid = [f for f in fs if ok(f) and (f.get("vcodec") or "").startswith("avc1") and f.get("acodec") in (None, "none")]
        aud = [f for f in fs if ok(f) and f.get("vcodec") == "none" and (hls or f.get("ext") == "m4a") and "drc" not in f["format_id"]]
        if not vid or not aud:
            continue
        low = [f for f in vid if side(f) <= height] or [min(vid, key=side)]
        base = lambda f: (f.get("language") or "").split("-")[0].lower()
        top = max(f.get("language_preference") or -1 for f in aud)
        a = [f for f in aud if lang and base(f) == lang] or [f for f in aud if (f.get("language_preference") or -1) == top]
        out.append((max(low, key=lambda f: (side(f), f.get("tbr") or 0)),
                    max(a, key=lambda f: ((f.get("audio_channels") or 2) <= 2, f.get("quality") or 0, f.get("tbr") or 0, f["format_id"]))))
    return out


# on Android the common folder is slow for many small writes: pieces are joined in the app's own folder
PAIR_TMP = DATA / "parts" if MOBILE else None


def run_pair(j, url, fixed_title=None):
    """Phone: a site that gives picture and sound separately (YouTube). False when it has an ordinary single file."""
    import copy
    with yt_dlp.YoutubeDL({**ydl_opts(j), "format": "bv/b"}) as y:
        info = y.extract_info(url, download=False)
    finder.remember(url, info)
    o = j["opts"]
    q = str(o.get("quality") or "")
    pairs = pick_pairs(info, min(1080, int(q)) if q.isdigit() else 720, o.get("lang"))
    single = [f for f in info.get("formats") or [] if f.get("url") and f.get("vcodec") not in (None, "none")
              and f.get("acodec") not in (None, "none")]
    if o.get("way") == "hls":                      # for tests
        pairs = pairs[-1:]
    if not pairs or single and max(map(side, single)) >= 480:
        return False
    if j["title"] == j["url"]:
        j["title"] = info.get("title") or j["title"]
    j["thumb"] = j["thumb"] or info.get("thumbnail") or ""
    base = ydl_opts(j)
    home = Path(base["paths"]["home"])
    tmp = PAIR_TMP or Path(base["paths"]["temp"])
    tmp.mkdir(parents=True, exist_ok=True)
    home.mkdir(parents=True, exist_ok=True)
    need = sum(f.get("filesize") or f.get("filesize_approx") or 0 for f in pairs[0]) * 2.1
    if need and shutil.disk_usage(home).free < need:
        raise NoSpace(f"Мало места на телефоне: нужно {need / 1e9:.1f} ГБ")
    if not j.get("stem"):
        j["stem"] = unique_stem(home, safe_name(fixed_title or info.get("title") or "видео", 110).replace("%%", "%"))
        save_queue()
    err = None
    for v, a in pairs:
        got = []
        try:
            for f, span in ((v, (0, 88)), (a, (88, 97))):
                name = f"{j['stem']}.f{f['format_id']}"
                j["span"] = span
                opt = ydl_opts(j)
                opt.update(format=f["format_id"], paths={"home": str(tmp)}, outtmpl={"default": name.replace("%", "%%") + ".%(ext)s"})
                opt.pop("format_sort", None)
                with yt_dlp.YoutubeDL(opt) as y:
                    r = y.process_ie_result(copy.deepcopy(info), download=True)
                fp = Path(((r.get("requested_downloads") or [{}])[-1]).get("filepath") or tmp / f"{name}.{f['ext']}")
                if not fp.exists() or fp.stat().st_size < 1000:
                    raise RuntimeError("сайт отдал пустой файл")
                got.append(fp)
            j["span"], j["phase"], j["speed"], j["eta"] = None, "Склеиваю видео и звук", "", ""
            if "m3u8" in a["protocol"]:
                clean_adts(got[1])
            out = tmp / (j["stem"] + ".join.mp4")
            sec = join_tracks(j, got[0], got[1], out, info.get("duration"))
            if info.get("duration") and sec < info["duration"] * 0.97 - 2:
                out.unlink(missing_ok=True)
                raise RuntimeError(f"файл вышел короче видео: {sec:.0f} из {info['duration']} с")
            f = home / (j["stem"] + ".mp4")
            for p in [*got, *(p for p in tmp.glob(glob_escape(j["stem"]) + ".f*"))]:
                p.unlink(missing_ok=True)
            shutil.move(str(out), str(f))
            j["file"], j["progress"] = str(f), 100
            try:
                tmp.rmdir()
            except OSError:
                pass
            return True
        except DownloadCancelled:
            raise
        except Exception as e:
            err = e
            log("pair", v["format_id"], a["format_id"], clean_err(e)[:200])
            if not finder._online():
                raise                              # the pieces stay: the same way goes on when the network is back
            for p in got:
                p.unlink(missing_ok=True)
        finally:
            j["span"] = None
    if single:
        return False                               # at least the small single file
    raise err


class NoSpace(RuntimeError):
    pass


def drop_parts(j):
    """Pieces of a source that failed must not be continued with another video."""
    o = j["opts"]
    out = Path(o.get("out_dir") or SETTINGS["out_dir"])
    if o.get("subdir"):
        out = out / safe_name(o["subdir"], 80).replace("%%", "%")
    if j.get("stem"):
        for p in [p for d in (out / ".part", PAIR_TMP) if d and d.exists() for p in d.glob(glob_escape(j["stem"]) + ".*")]:
            try:
                p.unlink()
            except OSError:
                pass


def better_first(j, urls):
    """A blurry copy (below 480 lines) gives way to the same film in good quality on another site."""
    def height(u):
        try:
            with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "skip_download": True, "noplaylist": True, "socket_timeout": 12}) as y:
                i = y.extract_info(u, download=False)
            return max([f.get("height") or 0 for f in i.get("formats") or [] if f.get("vcodec") != "none"] or [0]), i.get("duration") or 0
        except Exception:
            return -1, 0
    h0, d0 = height(urls[0])
    if h0 <= 0 or h0 >= 480:                       # good, unknown or not opening: the usual order
        return urls
    j["phase"] = f"Качество низкое ({h0}p) — ищу лучше"
    with ThreadPoolExecutor(3) as ex:
        hs = list(ex.map(height, urls[1:]))
    rest = [(u, h) for u, (h, d) in zip(urls[1:], hs) if h > h0 and (not d or not d0 or abs(d - d0) < max(240, d0 * 0.08))]
    good = [u for u, h in rest if h >= 480] or [u for u, h in sorted(rest, key=lambda x: -x[1])]
    log("better", h0, hs, good[:1])
    return good + [u for u in urls if u not in good]


def run_sources(j):
    """The chosen video; when its site does not give it, the same film from the next site. A lost network is waited for."""
    urls = list(dict.fromkeys([j["url"]] + [u for u in j["opts"].get("alts") or [] if isinstance(u, str) and u.startswith("http")]))[:8]
    moved = False
    if len(urls) > 1 and j["mode"] == "video" and not j.get("src") and not j.get("stem"):
        j["phase"] = "Проверяю качество"
        urls = better_first(j, urls)
        if urls[0] != j["url"]:
            j["opts"]["alts"], j["url"] = urls[1:], urls[0]            # after a restart it goes on from the same place
            moved = True
            save_queue()
    title, sub, errs = j["title"] if j["opts"].get("fixed") else None, j["opts"].get("sub"), []
    k, tries, waited = min(j.get("src") or 0, len(urls) - 1), 0, 0
    while True:
        u = urls[k]
        try:
            if (k or moved) and sub:
                j["opts"]["sub"] = {**sub, "id": "", "page": u, "shift": 0, "d": 0}
            if not (MOBILE and j["mode"] == "video" and run_pair(j, u, title)):
                run_download(j, u, None, title)
            if k:
                j["note"] = "скачано из запасного источника: " + re.sub(r"^www\.", "", urlparse(u).netloc)
            return
        except (DownloadCancelled, NoSpace):
            raise
        except Exception as e:
            if j["cancel"]:
                raise DownloadCancelled("cancel")
            t = wait_net(j, waited)
            if t:
                waited += t
                continue
            log("source", k + 1, "of", len(urls), u, clean_err(e)[:160])
            tries += 1
            if tries < 2 and not is_unsupported(e) and not re.search(r"not available|removed|private|unavailable|удален", str(e), re.I):
                j["phase"] = "Пробую ещё раз"
                time.sleep(3)
                continue
            errs.append(e)
            if k + 1 >= len(urls):
                if len(urls) > 1:
                    raise RuntimeError(f"Не отдал ни один из источников ({len(urls)}). Первый ответил: {clean_err(errs[0])[:160]}")
                raise
            drop_parts(j)
            k, tries = k + 1, 0
            j["src"], j["progress"], j["phase"] = k, 0, f"Беру из другого источника ({k + 1} из {len(urls)})"
            save_queue()


def run_download(j, url, headers=None, fixed_title=None):
    with yt_dlp.YoutubeDL(ydl_opts(j, headers, fixed_title)) as y:
        info = y.extract_info(url, download=False)
        if j["cancel"]:
            raise DownloadCancelled("cancel")
        if j["title"] == j["url"] and info:
            j["title"] = info.get("title") or j["title"]
        # pick a free file name: never overwrite or skip because of an older file
        home = Path(y.params["paths"]["home"])
        stem = Path(y.prepare_filename(info)).stem
        o = j["opts"]
        if o.get("start") or o.get("end"):
            stem += f" [{o.get('start') or '0'}-{o.get('end') or 'конец'}]".replace(":", ".")
        stem = j.get("stem") or unique_stem(home, safe_name(stem, 110 if MOBILE else 150).replace("%%", "%"), o.get("mode") == "audio")
        if j.get("stem") != stem:
            j["stem"] = stem
            save_queue()
        y.params["outtmpl"] = {"default": stem.replace("%", "%%") + ".%(ext)s"}
        info = y.process_ie_result(info, download=True)
        if info:
            if j["title"] == j["url"]:
                j["title"] = info.get("title") or j["title"]
            j["thumb"] = j["thumb"] or info.get("thumbnail") or ""
            rd = info.get("requested_downloads") or [{}]
            fp = rd[-1].get("filepath") or j["file"]
            if fp and not Path(fp).exists():      # path still points to the temp folder
                found = [p for p in home.glob(glob_escape(stem) + ".*") if p.suffix != ".part"]
                fp = str(found[0]) if found else fp
            j["file"] = fp
        try:
            (home / ".part").rmdir()
        except OSError:
            pass


def add_subs(j):
    """Subtitles chosen for the download: inside the MP4 (can be switched off), on the phone a .srt next to the file."""
    o, f = j["opts"].get("sub") or {}, Path(j["file"] or "")
    lang = o.get("lang")
    if lang not in ("ru", "en") or not f.is_file():
        return
    j["phase"], j["speed"], j["eta"] = "Добавляю субтитры", "", ""
    item = subs.by_id(o.get("id") or "")
    if not item or item["lang"] != lang:
        found = find_subs({**o, "page": o.get("page") or j["url"], "d": o.get("d") or media_len(f)})[lang]
        item = found[0] if found else None
    if not item:
        j["note"] = "субтитры не нашлись"
        return
    srt = f.with_suffix(f".{lang}.srt.part" if FFMPEG and not MOBILE else ".srt")
    srt.write_text(subs.to_srt(subs.timed(item, float(o.get("shift") or 0))), encoding="utf-8")
    if MOBILE or not FFMPEG or f.suffix.lower() not in (".mp4", ".m4v", ".mov"):
        if srt.suffix == ".part":
            srt.replace(f.with_suffix(".srt"))
        j["note"] = "субтитры — в отдельном файле .srt"
        return
    out = f.with_name(f.stem + ".subs.part")
    cmd = [FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-i", str(f), "-f", "srt", "-i", str(srt),
           "-map", "0:v", "-map", "0:a?", "-map", "1:0", "-c", "copy", "-c:s", "mov_text",
           "-metadata:s:s:0", "language=" + subs.CODE[lang], "-metadata:s:s:0", "handler_name=" + subs.NAME[lang],
           "-disposition:s:0", "default", "-movflags", "+faststart", "-f", "mp4", str(out)]
    r = subprocess.run(cmd, capture_output=True, text=True, errors="replace", creationflags=NO_WINDOW)
    if r.returncode or not out.exists() or out.stat().st_size < f.stat().st_size * 0.9:
        log("subs mux", r.stderr[-300:])
        out.unlink(missing_ok=True)
        srt.replace(f.with_suffix(".srt"))         # the video stays as it is, subtitles next to it
        j["note"] = "субтитры — в отдельном файле .srt"
        return
    out.replace(f)
    srt.unlink(missing_ok=True)
    j["note"] = "с субтитрами: " + subs.NAME[lang].lower()


def media_len(f):
    """Length of a file in seconds (ffmpeg prints it), 0 if unknown."""
    if MOBILE or not FFMPEG:
        return 0
    r = subprocess.run([FFMPEG, "-hide_banner", "-i", str(f)], capture_output=True, text=True, errors="replace",
                       creationflags=NO_WINDOW)
    m = re.search(r"Duration: (\d+):(\d+):(\d+)", r.stderr or "")
    return int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3]) if m else 0


def find_subs(q):
    """q: imdb (or title + year for anime), s, e, d = length of the video, runtime (min), page = address of the video."""
    num = lambda k: int(float(q.get(k) or 0))
    imdb, s = q.get("imdb") or "", num("s")
    if not imdb.startswith("tt") and q.get("title"):
        m = re.search(r"season (\d+)|(\d)(?:nd|rd|th) season", q["title"], re.I)
        s = int(m[1] or m[2]) if m and num("e") else s
        try:                                       # anime: the id is looked up by the English name and the year
            hit = fresh._imdb_for(q["title"], num("year"), "series" if num("e") else "film")
            imdb = (hit or {}).get("id") or ""
        except Exception as e:
            log("subs id", clean_err(e))
    info = finder.cached_info(q["page"]) if q.get("page") else None
    return subs.find(imdb, s or None, num("e") or None, num("d"), num("runtime"), info)


def is_unsupported(e):
    s = str(e)
    return any(x in s for x in ("Unsupported URL", "No video formats", "Unable to extract",
                                "no suitable", "HTTP Error 403", "Cloudflare"))


def run_sniffed(j):
    j["phase"] = "Ищу видео в плеере страницы"
    if Sniff is None:
        raise RuntimeError("На телефоне поиск видео на странице недоступен")
    sn = Sniff(j["url"]).start()
    while sn.thread.is_alive():
        if j["cancel"]:
            sn.stop()
            raise DownloadCancelled("cancel")
        time.sleep(0.5)
    best = sn.best()
    if not best or best["score"] < 100:
        raise RuntimeError("На странице не нашлось видео. Нажмите «Найти в плеере» → "
                           "«Открыть окно», выберите серию/озвучку и включите воспроизведение.")
    title = sn.title or j["title"]
    j["title"] = title
    run_download(j, best["url"], best["headers"], title)


def make_vertical(j):
    src = Path(j["file"])
    if not src.exists() or src.suffix.lower() not in (".mp4", ".mkv", ".webm", ".mov"):
        return
    dst = src.with_name(unique_stem(src.parent, src.stem + " (9x16)") + ".mp4")
    if j["opts"].get("vertical") == "crop":
        fc = "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1[v]"
    else:
        fc = ("[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=25:2[bg];"
              "[0:v]scale=1080:1920:force_original_aspect_ratio=decrease[fg];"
              "[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1[v]")
    venc = ["-c:v", "h264_nvenc", "-preset", "p5", "-cq", "21"] if NVENC else \
        ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20"]
    try:
        dur = float(subprocess.run([FFPROBE, "-v", "error", "-show_entries", "format=duration", "-of",
                                    "csv=p=0", str(src)], capture_output=True, text=True,
                                   creationflags=NO_WINDOW).stdout.strip() or 0)
    except Exception:
        dur = 0
    cmd = [FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-i", str(src), "-filter_complex", fc,
           "-map", "[v]", "-map", "0:a?", *venc, "-c:a", "aac", "-b:a", "192k",
           "-movflags", "+faststart", "-progress", "pipe:1", "-nostats", str(dst)]
    j["phase"], j["progress"] = "Делаю 9:16", 0
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         creationflags=NO_WINDOW)
    j["proc"] = p
    for line in p.stdout:
        if j["cancel"]:
            p.kill()
            break
        if line.startswith("out_time_us=") and dur:
            try:
                j["progress"] = round(min(int(line.split("=")[1]) / 1e6 / dur * 100, 100), 1)
            except ValueError:
                pass
    p.wait()
    j["proc"] = None
    if j["cancel"]:
        dst.unlink(missing_ok=True)
        raise DownloadCancelled("cancel")
    if p.returncode != 0:
        raise RuntimeError("ffmpeg (9:16): " + p.stderr.read()[-300:])
    src.unlink(missing_ok=True)
    j["file"] = str(dst)


CH_NAME = re.compile(r"^(?:Том (\S+) )?Глава (.+)$")


def manga_dir(title):
    return Path(SETTINGS["out_dir"]) / "Манга" / safe_name(title or "Манга", 80).replace("%%", "%")


def chapter_file(folder, ch):
    """The volume is in the name only when chapter numbers start anew in every season."""
    n, vol = str(ch["n"]), str(ch.get("vol") or "")
    num = n.zfill(4) if n.isdigit() else n
    return folder / (safe_name((f"Том {vol} " if vol and "·" in str(ch.get("k") or "") else "") + f"Глава {num}").replace("%%", "%") + ".cbz")


def cbz_ok(f):
    """A whole chapter: the archive opens and has as many pages as the site had."""
    import zipfile
    try:
        with zipfile.ZipFile(f) as z:
            n = len(z.namelist())
            m = re.match(rb"pages=(\d+)", z.comment or b"")
            return n > 0 and (not m or int(m[1]) == n)
    except Exception:
        return False


def local_manga(title=None):
    """Downloaded chapters: [{"title","size","chapters":[{"k","n","vol","f"}]}], for reading without internet."""
    root = Path(SETTINGS["out_dir"])
    dirs = [manga_dir(title)] if title else sorted((root / "Манга").glob("*")) if (root / "Манга").exists() else []
    out = []
    for d in dirs:
        chs, size = [], 0
        for f in d.glob("*.cbz") if d.is_dir() else []:
            m = CH_NAME.match(f.stem)
            if not m:
                continue
            n = (m[2].lstrip("0") or "0") if m[2].isdigit() else m[2]
            size += f.stat().st_size
            chs.append({"n": n, "vol": m[1] or "", "k": f"{m[1]}·{n}" if m[1] else n, "f": str(f.relative_to(root)).replace("\\", "/")})
        num = lambda x: float(x) if re.fullmatch(r"\d+(\.\d+)?", x or "") else 0
        chs.sort(key=lambda c: (num(c["vol"]), num(c["n"]), c["n"]))
        if chs:
            out.append({"title": d.name, "size": size, "chapters": chs})
    return out


def wait_net(j, waited=0):
    """Without internet a download waits (up to an hour) instead of failing. Gives the seconds waited, 0 = it is there."""
    t = 0
    while not finder._online() and waited + t < 3600:
        j["phase"], j["speed"], j["eta"] = "Нет интернета — жду", "", ""
        for _ in range(5):
            if j["cancel"]:
                raise DownloadCancelled("cancel")
            time.sleep(1)
        t += 5
    return t


def _picture(b):
    """'' = not a picture, 'cut' = its end is missing, 'ok'."""
    if b[:3] == b"\xff\xd8\xff":
        return "ok" if b"\xff\xd9" in b[-4096:] else "cut"
    if b[:8] == b"\x89PNG\r\n\x1a\n":
        return "ok" if b"IEND" in b[-64:] else "cut"
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP":
        return "ok" if len(b) >= int.from_bytes(b[4:8], "little") + 8 else "cut"
    return "ok" if b[:4] == b"GIF8" or b[4:8] == b"ftyp" or b[:2] == b"BM" else ""


def _page_bytes(j, i, u):
    import hashlib
    sha = re.search(r"mangadex\.\w+/data/.*-([0-9a-f]{64})\.\w+$", u)      # MangaDex: the checksum is in the name
    for attempt in range(4):
        if j["cancel"]:
            return None
        try:
            with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"}), timeout=30) as r:
                data = r.read()
                whole = r.headers.get("Content-Length") == str(len(data))
            p = _picture(data)
            if sha and hashlib.sha256(data).hexdigest() != sha[1]:
                p = ""
            if p == "ok" or p == "cut" and whole and attempt == 3:      # the site itself keeps it without the end mark
                return data
        except Exception as e:
            if getattr(e, "code", 0) in (403, 404, 410) and attempt:
                break
        time.sleep(1 + attempt)
    raise RuntimeError(f"страница {i} не скачалась")


def save_chapter(j, vid, dst, tick):
    """Every page or nothing: a chapter with a missing page is not saved."""
    import zipfile
    urls = manga.pages(vid)
    if not urls:
        raise RuntimeError("сайт не показал страниц")
    tmp = dst.with_suffix(".part")
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED) as z, ThreadPoolExecutor(4) as ex:
            fs = [ex.submit(_page_bytes, j, i, u) for i, u in enumerate(urls, 1)]
            prev, same = None, 0
            try:
                for i, (f, u) in enumerate(zip(fs, urls), 1):
                    data = f.result()
                    if j["cancel"] or data is None:
                        raise DownloadCancelled("cancel")
                    ext = Path(urlparse(u).path).suffix.lower()
                    same = same + 1 if data == prev else 0
                    prev = data
                    if same >= 3:
                        raise RuntimeError("вместо страниц сайт отдаёт заглушку")
                    z.writestr(f"{i:03d}{ext if ext in ('.jpg', '.jpeg', '.png', '.webp', '.gif', '.avif') else '.jpg'}", data)
                    tick(i, len(urls))
            finally:
                for f in fs:
                    f.cancel()
            z.comment = b"pages=%d" % len(urls)
        if not cbz_ok(tmp):
            raise RuntimeError("архив главы не прошёл проверку")
        tmp.replace(dst)
    finally:
        tmp.unlink(missing_ok=True)


def run_manga(j):
    """A pack of chapters, one .cbz each. Every chapter is checked; what one site does not give is taken from another."""
    st = j["stream"]["manga"]
    chs, folder, lang = [dict(c) for c in st["chapters"]], manga_dir(st["title"]), st.get("lang") or "ru"
    folder.mkdir(parents=True, exist_ok=True)
    seasons = any("·" in str(c.get("k") or "") for c in chs)
    lists, fails = {}, {}

    def elsewhere(ch):
        """The same chapter on the other sites, asked only when it is needed."""
        for sid in st.get("sources") or []:
            if sid not in lists:
                try:
                    lists[sid] = manga.chapters(sid, lang)
                except Exception as e:
                    log("manga list", sid, clean_err(e)[:100])
                    lists[sid] = []
            same = [c for c in lists[sid] if str(c["n"]) == str(ch["n"])]
            if seasons:
                same = [c for c in same if str(c.get("vol") or "") == str(ch.get("vol") or "")]
            if len(same) == 1:                     # two chapters under one number: which one it is, is not known
                yield from (v["id"] for v in same[0]["versions"][:3])

    if not seasons:                                # numbers the chosen site skips
        have = {int(c["n"]) for c in chs if str(c["n"]).isdigit()}
        holes = [n for n in range(min(have), max(have)) if n not in have] if have else []
        if len(holes) <= len(chs):
            chs += [{"n": str(n), "k": str(n), "id": "", "hole": True} for n in holes]
            chs.sort(key=lambda c: float(c["n"]) if re.fullmatch(r"\d+(\.\d+)?", str(c["n"])) else 1e9)
    total, other, done = len(chs), 0, set()

    def one(k, ch):
        nonlocal other
        dst = chapter_file(folder, ch)
        name = f"Глава {ch['n']} ({k + 1} из {total})"
        if cbz_ok(dst):
            return True
        if shutil.disk_usage(folder).free < 150_000_000:
            raise NoSpace("Заканчивается место на диске — освободите его и запустите скачивание снова")
        j["phase"] = name

        def tick(i, n):
            j["phase"], j["progress"] = f"{name}: страница {i}/{n}", round((len(done) + i / n) / total * 100, 1)
        tried, own = set(), [ch["id"]] + list(ch.get("alts") or [])
        import itertools
        first = [v for v in own if v]
        down = lambda v: fails.get(v.split(":")[0], 0) >= 3              # this site gives nothing today: ask it last
        order = itertools.chain((v for v in first if not down(v)), elsewhere(ch), (v for v in first if down(v)))
        for vid in order:
            if vid in tried:
                continue
            tried.add(vid)
            for attempt in range(3):
                try:
                    save_chapter(j, vid, dst, tick)
                    fails[vid.split(":")[0]] = 0
                    other += vid not in own
                    return True
                except (DownloadCancelled, NoSpace):
                    raise
                except Exception as e:
                    if j["cancel"]:
                        raise DownloadCancelled("cancel")
                    log("manga", vid, clean_err(e)[:120])
                    if not wait_net(j) and attempt:
                        fails[vid.split(":")[0]] = fails.get(vid.split(":")[0], 0) + 1
                        break
                    j["phase"] = f"{name}: пробую ещё раз"
                    time.sleep(2)
        return False

    for again in range(3):                         # what failed is asked for again after a rest
        left = [(k, c) for k, c in enumerate(chs) if k not in done]
        if again:
            left = [(k, c) for k, c in left if not c.get("hole")]
            if not left:
                break
            j["phase"] = f"Осталось глав: {len(left)} — повторю через полминуты"
            for _ in range(30):
                if j["cancel"]:
                    raise DownloadCancelled("cancel")
                time.sleep(1)
            lists.clear()
        for k, c in left:
            if j["cancel"]:
                raise DownloadCancelled("cancel")
            if one(k, c):
                done.add(k)
                j["progress"] = round(len(done) / total * 100, 1)
    bad = [c["n"] for k, c in enumerate(chs) if not cbz_ok(chapter_file(folder, c))]
    good = [c for k, c in enumerate(chs) if str(c["n"]) not in map(str, bad)]
    if not good:
        raise RuntimeError("Главы не отдал ни один сайт — попробуйте позже")
    j["file"] = str(chapter_file(folder, good[0]))
    note = [f"скачано глав: {total - len(bad)} из {total}"]
    if other:
        note.append(f"с другого сайта: {other}")
    if bad:
        j["missing"] = True
        note.append("нет ни на одном сайте: " + ", ".join(map(str, bad[:30])) + ("…" if len(bad) > 30 else ""))
    j["note"] = " · ".join(note)


def worker():
    while True:
        jid = JOB_Q.get()
        j = JOBS.get(jid)
        if not j or j["cancel"]:
            continue
        j["status"], j["phase"] = "running", "Подключаюсь"
        try:
            if j["stream"] and j["stream"].get("manga"):
                run_manga(j)
            elif j["stream"]:
                run_download(j, j["stream"]["url"], j["stream"]["headers"], j["title"])
            else:
                try:
                    run_sources(j)
                except DownloadCancelled:
                    raise
                except Exception as e:
                    if not is_unsupported(e) or Sniff is None:
                        raise
                    log("fallback sniff:", j["url"], clean_err(e)[:120])
                    run_sniffed(j)
            if j["opts"].get("sub") and j["mode"] == "video":
                try:
                    add_subs(j)
                except Exception as e:                  # the video is saved: subtitles must not spoil the download
                    j["note"] = "субтитры не добавились"
                    log("subs", clean_err(e))
            if j["opts"].get("vertical") and j["mode"] == "video" and not j["stream"]:
                make_vertical(j)
            j["status"], j["phase"], j["progress"] = "done", "Готово", 100
        except DownloadCancelled:
            j["status"], j["phase"] = "cancelled", "Отменено"
            if MOBILE:
                drop_parts(j)
        except Exception as e:
            if MOBILE:
                drop_parts(j)                      # hidden pieces would only eat the memory of the phone
            j["status"], j["phase"], j["error"] = "error", "Ошибка", plain_err(e)
            log("job error", j["url"], traceback.format_exc()[-800:])
        j["speed"] = j["eta"] = ""
        save_queue()
        with LOCK:
            TAKEN.discard(("a:" if j["mode"] == "audio" else "v:") + (j.get("stem") or "").lower())


# ---------------------------------------------------------------- analyze
def analyze(url):
    o = {"quiet": True, "no_warnings": True, "skip_download": True, "extract_flat": "in_playlist",
         "noplaylist": True}
    try:
        with yt_dlp.YoutubeDL(o) as y:
            info = y.extract_info(url, download=False)
    except Exception as e:
        return {"kind": "unsupported" if is_unsupported(e) else "error", "error": plain_err(e)}
    if info.get("_type") == "playlist" or info.get("entries") is not None:
        entries = []
        for i, en in enumerate(info.get("entries") or []):
            if not en:
                continue
            u = en.get("url") or en.get("webpage_url")
            if u and not u.startswith("http") and en.get("ie_key") == "Youtube":
                u = "https://www.youtube.com/watch?v=" + u
            entries.append({"n": i + 1, "title": en.get("title") or f"Видео {i + 1}", "url": u,
                            "duration": en.get("duration")})
        return {"kind": "playlist", "title": info.get("title") or "Плейлист", "entries": entries,
                "site": info.get("extractor_key", "")}
    heights = sorted({f["height"] for f in info.get("formats") or []
                      if f.get("height") and f.get("vcodec") != "none"}, reverse=True)
    return {"kind": "video", "title": info.get("title"), "thumb": info.get("thumbnail"),
            "duration": info.get("duration"), "uploader": info.get("uploader") or info.get("channel"),
            "site": info.get("extractor_key", ""), "heights": heights}


def update_ytdlp():
    r = subprocess.run([sys.executable, "-m", "pip", "install", "-U", "-q", "yt-dlp[default]"],
                       capture_output=True, text=True, creationflags=NO_WINDOW)
    v = subprocess.run([sys.executable, "-c", "import yt_dlp;print(yt_dlp.version.__version__)"],
                       capture_output=True, text=True, creationflags=NO_WINDOW).stdout.strip()
    return {"ok": r.returncode == 0, "version": v, "running": yt_dlp.version.__version__,
            "error": r.stderr[-300:] if r.returncode else ""}


def pick_folder():
    import tkinter as tk
    from tkinter import filedialog
    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    d = filedialog.askdirectory(initialdir=SETTINGS["out_dir"], title="Папка для видео")
    root.destroy()
    return d




# ---------------------------------------------------------------- catalog / players
EP_CACHE = {}        # (provider, pid) -> (time, episodes)


def title_info(sid):
    d = catalog.details(sid)
    if not d:
        raise RuntimeError("Тайтл не найден")

    def one(p):
        try:
            return [dict(v, provider=p.id, player=p.name) for v in p.find(d)]
        except Exception as e:
            log("provider", p.id, clean_err(e))
            return []
    def extra():
        try:
            return yummy.more_dubs(d)
        except Exception as e:
            log("yummy", clean_err(e))
            return None
    with ThreadPoolExecutor(len(PROVIDERS) + 2) as ex:
        more = ex.submit(extra)
        rel = ex.submit(catalog.related, d)
        d["variants"] = [v for vs in ex.map(one, PROVIDERS) for v in vs]
        d["more"] = more.result()
        d["related"] = rel.result()
    d.pop("_rel", None)
    d["players"] = [{"id": p.id, "name": p.name} for p in PROVIDERS]
    return d


def get_episodes(provider, pid):
    key = (provider, pid)
    hit = EP_CACHE.get(key)
    if hit and time.time() - hit[0] < 1800:
        return hit[1]
    eps = BY_ID[provider].episodes(pid)
    EP_CACHE[key] = (time.time(), eps)
    return eps


def find_ep(provider, pid, n):
    for e in get_episodes(provider, pid):
        if str(e["n"]) == str(n):
            return e
    raise RuntimeError("Серия не найдена")


def pick_quality(e, q):
    qs = sorted(e["streams"], key=int, reverse=True)
    if q in e["streams"]:
        return q
    if q and q != "best":
        lower = [x for x in qs if int(x) <= int(q)]
        if lower:
            return lower[0]
        return qs[-1]                   # nothing that small: the nearest one, not the biggest
    return qs[0]

# ---------------------------------------------------------------- watch history (on disk)
HIST_FILE = DATA / "history.json"
HIST_LOCK = threading.Lock()


def load_hist():
    try:
        h = json.loads(HIST_FILE.read_text(encoding="utf-8"))
        h.setdefault("titles", {})
        h.setdefault("seen", {})
        return h
    except Exception:
        return {"titles": {}, "seen": {}}


HIST = load_hist()


def save_hist():
    tmp = HIST_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(HIST, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, HIST_FILE)


def progress(d):
    tid = str(d.get("id") or "")
    if not tid:
        return
    with HIST_LOCK:
        t = HIST["titles"].setdefault(tid, {"id": tid})
        for k in ("russian", "thumb", "provider", "pid", "dub", "n", "t", "d", "kind", "year",
                  "cat", "page", "srcid", "lang", "group", "vol", "se", "part", "al"):
            if d.get(k) not in (None, ""):
                t[k] = d[k]
        t["updated"] = time.time()
        dur_, pos = float(d.get("d") or 0), float(d.get("t") or 0)
        if d.get("cat") == "manga" and dur_ and pos >= dur_ - 1:     # read to the last page
            seen = HIST["seen"].setdefault(f"m:{tid}", [])
            key = str(d.get("sn") or d.get("n"))         # "2-17" where seasons start their numbers anew
            if key not in seen:
                seen.append(key)
        elif d.get("se") and dur_ and pos / dur_ > 0.85:               # series episode found on YouTube/Rutube
            seen = HIST["seen"].setdefault(f"v:{tid}", [])
            if str(d["se"]) not in seen:
                seen.append(str(d["se"]))
        elif d.get("provider") and dur_ and pos / dur_ > 0.85:          # watched to the end
            seen = HIST["seen"].setdefault(f"{d['provider']}:{d.get('pid')}", [])
            if str(d.get("n")) not in seen:
                seen.append(str(d.get("n")))
        save_hist()


# ---------------------------------------------------------------- watch online
STREAMS = {}         # id -> {"url", "headers", "kind", "title"}


def _heights(fs):
    return sorted({f["height"] for f in fs if f.get("height") and f["height"] <= 1080}, reverse=True)


class WrongLang(RuntimeError):
    pass


def _split_hls(url, lang=None):
    """YouTube: separate HLS video + HLS audio -> one master playlist (hls.js plays the audio as a rendition).
    Gives up to 1080p, where the single-file format is only 360p and is sometimes refused."""
    with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "skip_download": True, "noplaylist": True}) as y:
        info = y.extract_info(url, download=False)
    finder.remember(url, info)                 # subtitles of the page are taken from here
    hls = [f for f in info.get("formats") or [] if "m3u8" in (f.get("protocol") or "") and f.get("url")]
    aud = [f for f in hls if f.get("vcodec") == "none"]
    vid = [f for f in hls if (f.get("vcodec") or "").startswith("avc1") and f.get("height") and f["height"] <= 1080]
    if not aud or not vid:
        return None
    base = lambda f: (f.get("language") or "").split("-")[0].lower()
    langs = sorted({base(f) for f in aud} - {""})
    if lang and lang != "ru" and langs and lang not in langs:
        raise WrongLang("Это видео на другом языке")
    top = max(f.get("language_preference") or -1 for f in aud)
    aud = [f for f in aud if lang and base(f) == lang] or [f for f in aud if (f.get("language_preference") or -1) == top]
    a = max(aud, key=lambda f: ("234" in (f.get("format_id") or ""), f.get("tbr") or 0))
    vids = sorted(vid, key=lambda f: f["height"])
    return {"url": vids[-1]["url"], "headers": a.get("http_headers") or {}, "title": info.get("title") or url,
            "heights": _heights(vids), "langs": langs, "kind": "m3u8", "split": {"audio": a["url"], "videos": [
                {"url": f["url"], "w": f.get("width") or 0, "h": f["height"], "codec": f["vcodec"],
                 "bw": int((f.get("tbr") or 500) * 1000)} for f in vids]}}


def master_m3u8(sid):
    st = STREAMS.get(sid) or {}
    sp = st.get("split")
    if not sp:
        return None
    out = ["#EXTM3U", "#EXT-X-INDEPENDENT-SEGMENTS",
           f'#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="aud",NAME="Звук",DEFAULT=YES,AUTOSELECT=YES,URI="{proxied(sid, sp["audio"])}"']
    for v in sp["videos"]:
        res = f',RESOLUTION={v["w"]}x{v["h"]}' if v["w"] else ""
        out += [f'#EXT-X-STREAM-INF:BANDWIDTH={v["bw"] + 130000}{res},CODECS="{v["codec"]},mp4a.40.2",AUDIO="aud"',
                proxied(sid, v["url"])]
    return "\n".join(out) + "\n"


def _pick_single(info, height=None):
    """Same choice as format "b[height<=1080]/b" + sort res, proto:m3u8 — from an info already extracted."""
    fs = [f for f in info.get("formats") or [] if f.get("url") and f.get("vcodec") != "none"
          and f.get("acodec") != "none" and f.get("protocol") not in ("mhtml", "http_dash_segments")]
    if not fs:
        return None
    small = [f for f in fs if (f.get("height") or 0) <= (height or 1080)] or fs
    f = max(small, key=lambda f: (f.get("height") or 0, "m3u8" in (f.get("protocol") or ""), f.get("tbr") or 0))
    proto = f.get("protocol") or ""
    return {"url": f["url"], "headers": f.get("http_headers") or info.get("http_headers") or {},
            "title": info.get("title") or "", "heights": _heights(fs), "height": f.get("height"), "kind": "m3u8" if "m3u8" in proto or ".m3u8" in f["url"] else "mp4"}


def resolve_stream(url, lang=None, height=None):
    """Direct playable link (video+audio in one) for the browser player. lang: the wanted sound where there are several."""
    if re.search(r"(youtube\.com|youtu\.be)/", url):
        try:
            st = _split_hls(url, lang)
            if st:
                return st
        except WrongLang:
            raise
        except Exception as e:
            print("split hls", str(e)[:120], flush=True)
    info = finder.cached_info(url)       # already opened while searching: no second yt-dlp run
    if info:
        st = _pick_single(info, height)
        if st and (st["kind"] == "m3u8" or _reachable(st["url"], st["headers"])):
            return st
    o = {"quiet": True, "no_warnings": True, "skip_download": True, "noplaylist": True,
         "format": f"b[height<={int(height or 1080)}]/b", "format_sort": ["res", "proto:m3u8"]}   # 4K through the proxy stutters
    try:
        for attempt in range(2):
            with yt_dlp.YoutubeDL(o) as y:
                info = y.extract_info(url, download=False)
            finder.remember(url, info)
            su = info.get("url")
            if not su:
                break
            proto = info.get("protocol") or ""
            kind = "m3u8" if "m3u8" in proto or ".m3u8" in su else "mp4"
            hdr = info.get("http_headers") or {}
            if kind == "mp4" and not _reachable(su, hdr):     # e.g. YouTube refuses some links (403)
                if attempt == 0:
                    continue
                raise RuntimeError("Сайт не отдаёт это видео — попробуйте другой вариант.")
            return {"url": su, "headers": hdr, "title": info.get("title") or url, "kind": kind,
                    "heights": _heights([f for f in info.get("formats") or [] if f.get("vcodec") != "none" and f.get("acodec") != "none"]),
                    "height": info.get("height")}
    except Exception as e:
        if not is_unsupported(e) and "Requested format is not available" not in str(e):
            raise
    if Sniff is None:
        raise RuntimeError("Сайт не отдаёт это видео — выберите другой вариант.")
    sn = Sniff(url).start().wait()
    best = sn.best()
    if not best or best["score"] < 100:
        raise RuntimeError("Видео на странице не нашлось. Нажмите «Открыть окно и выбрать серию/озвучку».")
    return {"url": best["url"], "headers": best["headers"], "kind": best["kind"], "title": sn.title or url}


def _reachable(url, headers):
    try:
        req = urllib.request.Request(url, headers={**headers, "Range": "bytes=0-1023"})
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status in (200, 206)
    except Exception:
        return False


def add_stream(st):
    sid = uuid.uuid4().hex[:10]
    now = time.time()
    for k in [k for k, v in list(STREAMS.items()) if now - v.get("ts", now) > 12 * 3600]:
        STREAMS.pop(k, None)          # old links are dead anyway: don't keep them forever
    STREAMS[sid] = dict(st, ts=now)
    return sid


WATCH_HTML = """<!DOCTYPE html><html lang="ru"><head><meta charset="utf-8"><title>{title}</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>html,body{{margin:0;height:100%;background:#000;color:#e8eaef;font:14px "Segoe UI",sans-serif}}
.top{{position:fixed;top:0;left:0;right:0;padding:10px 16px;background:linear-gradient(#000c,#0000);
z-index:2;transition:opacity .4s;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
body:not(:hover) .top{{opacity:0}}
video{{width:100%;height:100%;outline:none;background:#000}}
#msg{{position:fixed;top:50%;left:0;right:0;text-align:center;color:#8b93a5}}</style></head>
<body><div class="top">{title}</div><div id="msg">Загружаю…</div>
<video id="v" controls autoplay playsinline></video>
<script src="/static/hls.min.js"></script>
<script>
const v=document.getElementById('v'),msg=document.getElementById('msg'),src={src},kind={kind};
v.addEventListener('playing',()=>msg.remove());
v.addEventListener('error',()=>msg.textContent='Не получилось воспроизвести этот поток. Попробуйте скачать.');
if(kind==='m3u8'&&window.Hls&&Hls.isSupported()){{const h=new Hls({{maxBufferLength:60}});h.loadSource(src);h.attachMedia(v);
  h.on(Hls.Events.MANIFEST_PARSED,()=>v.play().catch(()=>msg.textContent='Нажмите ▶'));
  h.on(Hls.Events.ERROR,(e,d)=>{{if(d.fatal){{if(d.type==='networkError')h.startLoad();else if(d.type==='mediaError')h.recoverMediaError();else msg.textContent='Ошибка потока: '+d.details}}}});}}
else{{v.src=src;v.play().catch(()=>msg.textContent='Нажмите ▶')}}
document.addEventListener('keydown',e=>{{if(e.key==='f'||e.key==='а')v.requestFullscreen();
  if(e.key===' '&&e.target===document.body){{e.preventDefault();v.paused?v.play():v.pause()}}
  if(e.key==='ArrowRight')v.currentTime+=10;if(e.key==='ArrowLeft')v.currentTime-=10}});
</script></body></html>"""


def proxied(sid, u):
    return f"/proxy?id={sid}&u={quote(u, safe='')}"


def rewrite_m3u8(text, base, sid):
    out = []
    for line in text.splitlines():
        t = line.strip()
        if t and not t.startswith("#"):
            out.append(proxied(sid, urljoin(base, t)))
        elif 'URI="' in t:
            out.append(re.sub(r'URI="([^"]+)"', lambda m: f'URI="{proxied(sid, urljoin(base, m.group(1)))}"', t))
        else:
            out.append(line)
    return "\n".join(out) + "\n"

# ---------------------------------------------------------------- http
PAR_CHUNK, PAR_N, PAR_FIRST = 1 << 20, 8, 1 << 17
PAR_POOL = ThreadPoolExecutor(32)
CHUNKS, CHUNKS_MAX, CHUNKS_LOCK = OrderedDict(), 48, threading.Lock()   # recent pieces (~48 MB): resume/seek back is instant


def _chunk(target, hdr, a, b):
    key = (target, a, b)
    with CHUNKS_LOCK:
        if key in CHUNKS:
            CHUNKS.move_to_end(key)
            return CHUNKS[key]
    data = _fetch_range(target, hdr, a, b)
    with CHUNKS_LOCK:
        CHUNKS[key] = data
        while len(CHUNKS) > CHUNKS_MAX:
            CHUNKS.popitem(last=False)
    return data


def warm(st):
    """Start loading the beginning of a film (index + first minutes) before the player asks for it."""
    if st.get("split") or st.get("kind") != "mp4":
        return
    hdr = dict(st.get("headers") or {})
    hdr.pop("Accept-Encoding", None)

    def run():
        try:
            _chunk(st["url"], hdr, 0, PAR_FIRST - 1)
            list(PAR_POOL.map(lambda i: _chunk(st["url"], hdr, PAR_FIRST + i * PAR_CHUNK, PAR_FIRST + (i + 1) * PAR_CHUNK - 1),
                              range(PAR_N)))
        except Exception:
            pass
    threading.Thread(target=run, daemon=True).start()


TS_SEG = 188 * 20000                    # ~3.7 MB pieces of a downloaded MPEG-TS file
_TS = {}


def _ts_sync(fh, pos):
    """First offset >= pos where three 188-byte packets line up (a download may have lost a few bytes)."""
    fh.seek(pos)
    b = fh.read(188 * 12)
    for k in range(min(len(b), 188 * 8)):
        if b[k] == 0x47 and (k + 188 >= len(b) or b[k + 188] == 0x47) and (k + 376 >= len(b) or b[k + 376] == 0x47):
            return pos + k
    return pos


def _ts_info(f):
    """A downloaded stream saved as MPEG-TS (phone, no ffmpeg): length and the PAT/PMT header for each piece."""
    st = f.stat()
    key = (str(f), st.st_size, st.st_mtime)
    if key in _TS:
        return _TS[key]
    with open(f, "rb") as fh:
        head = fh.read(2 << 20)
        fh.seek(max(0, st.st_size - (4 << 20)))
        tail = fh.read()
    if head[:1] != b"\x47":
        return None

    def packets(b):                     # walks 188-byte packets, re-finding the sync byte if a piece was cut short
        i, n = 0, len(b)
        while i + 188 <= n:
            if b[i] == 0x47 and (i + 188 >= n or b[i + 188] == 0x47):
                yield b[i:i + 188]
                i += 188
            else:
                i += 1

    def payload(pk):
        afc = (pk[3] >> 4) & 3
        return pk[5 + pk[4]:] if afc == 3 else pk[4:] if afc == 1 else b""

    def pts(b):
        out = []
        for pk in packets(b):
            pl = payload(pk)
            if pk[1] & 0x40 and pl[:3] == b"\0\0\1" and len(pl) > 13 and pl[7] & 0x80:
                q = pl[9:14]
                out.append((((q[0] >> 1) & 7) << 30 | q[1] << 22 | (q[2] >> 1) << 15 | q[3] << 7 | q[4] >> 1) / 90000)
        return out
    pat = pmt = b""
    pmt_pid = None
    for pk in packets(head):
        pid = ((pk[1] & 0x1F) << 8) | pk[2]
        if pid == 0 and not pat:
            pat = pk
            pl = payload(pk)
            sec = pl[1 + pl[0]:]
            n = ((sec[1] & 0x0F) << 8) | sec[2]
            for k in range(8, 3 + n - 4, 4):
                if (sec[k] << 8 | sec[k + 1]) != 0:
                    pmt_pid = ((sec[k + 2] & 0x1F) << 8) | sec[k + 3]
                    break
        elif pmt_pid is not None and pid == pmt_pid:
            pmt = pk
            break
    a, b = pts(head), pts(tail)
    dur = (max(b) - min(a)) if a and b else 0
    _TS[key] = info = {"size": st.st_size, "dur": max(dur, 1), "hdr": pat + pmt}
    return info


def _fetch_range(target, hdr, a, b):
    h = dict(hdr, Range=f"bytes={a}-{b}")
    for k in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(target, headers=h), timeout=30) as r:
                if r.status == 206 or r.headers.get("Content-Range", "").startswith(f"bytes {a}-"):
                    return r.read()           # some CDNs (VK) answer a range with 200 + Content-Range
        except Exception:
            if k == 2:
                raise
    raise OSError("range not supported")


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        b = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    def _parallel(self, r, target, hdr):
        """Big video files: the CDN limits each connection, so pieces are fetched in parallel and sent in order."""
        ctype = r.headers.get("Content-Type", "") or "video/mp4"
        m = re.match(r"bytes (\d+)-(\d+)/(\d+)", r.headers.get("Content-Range", ""))
        want = re.match(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
        if r.status in (200, 206) and m:
            a, total = int(m.group(1)), int(m.group(3))
        elif r.status == 200 and r.headers.get("Content-Length") and re.search(r"video|octet|mp2t|binary", ctype, re.I) \
                and (not want or want.group(1) == "0"):
            a, total = 0, int(r.headers["Content-Length"])   # the CDN ignored "bytes=0-": answer the range ourselves
        else:
            return False
        e = int(want.group(2)) if want and want.group(2) else total - 1
        if e - a < 1 << 20:
            return False
        ch = min(PAR_CHUNK, max(1 << 18, (e - a + 1) // PAR_N))     # stream segments (2–5 MB) too
        try:
            first = _chunk(target, hdr, a, min(e, a + PAR_FIRST - 1))          # small first piece: quick start
        except Exception:
            return False
        r.close()
        self.send_response(206 if want else 200)
        self.send_header("Content-Type", ctype)
        if want:
            self.send_header("Content-Range", f"bytes {a}-{e}/{total}")
        self.send_header("Content-Length", str(e - a + 1))
        self.send_header("Accept-Ranges", "bytes")
        self.end_headers()
        win, pos = deque(), a + len(first)
        try:
            self.wfile.write(first)
            while pos <= e or win:
                while pos <= e and len(win) < PAR_N:
                    win.append(PAR_POOL.submit(_chunk, target, hdr, pos, min(e, pos + ch - 1)))
                    pos += ch
                self.wfile.write(win.popleft().result())
        except Exception:
            pass
        finally:
            for f in win:
                f.cancel()
        return True

    def _local_path(self, rel):
        root = Path(SETTINGS["out_dir"]).resolve()
        f = (root / rel).resolve()
        return f if root in f.parents and f.is_file() else None

    def _local(self, rel):
        """A downloaded file, with seeking (Range)."""
        f = self._local_path(rel)
        if not f:
            return self._json({"error": "файла нет"}, 404)
        size = f.stat().st_size
        m = re.match(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
        a = int(m.group(1)) if m and m.group(1) else 0
        e = int(m.group(2)) if m and m.group(2) else size - 1
        self.send_response(206 if m else 200)
        self.send_header("Content-Type", "video/mp4" if f.suffix.lower() != ".webm" else "video/webm")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(e - a + 1))
        if m:
            self.send_header("Content-Range", f"bytes {a}-{e}/{size}")
        self.end_headers()
        try:
            with open(f, "rb") as fh:
                fh.seek(a)
                left = e - a + 1
                while left > 0:
                    b = fh.read(min(left, 512 * 1024))
                    if not b:
                        break
                    self.wfile.write(b)
                    left -= len(b)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def _proxy(self, q):
        sid, target = q.get("id", [""])[0], q.get("u", [""])[0]
        st = STREAMS.get(sid)
        if not st or not target.startswith("http"):
            return self._json({"error": "нет потока"}, 404)
        hdr = dict(st["headers"])
        hdr.pop("Accept-Encoding", None)
        if self.headers.get("Range"):
            hdr["Range"] = self.headers["Range"]
        try:
            r = urllib.request.urlopen(urllib.request.Request(target, headers=hdr), timeout=30)
        except urllib.error.HTTPError as e:
            r = e
        except Exception as e:
            return self._json({"error": clean_err(e)}, 502)
        ctype = r.headers.get("Content-Type", "")
        is_list = "mpegurl" in ctype.lower() or urlparse(target).path.lower().endswith(".m3u8")
        try:
            if is_list and r.status < 400:
                body = r.read()
                if body.lstrip().startswith(b"#EXTM3U"):
                    body = rewrite_m3u8(body.decode("utf-8", "replace"), r.geturl(), sid).encode()
                    ctype = "application/vnd.apple.mpegurl"
                self.send_response(r.status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
                return
            if not is_list and self._parallel(r, target, hdr):
                return
            self.send_response(r.status)
            for k in ("Content-Type", "Content-Length", "Content-Range", "Accept-Ranges"):
                if r.headers.get(k):
                    self.send_header(k, r.headers[k])
            self.end_headers()
            while True:
                chunk = r.read(256 * 1024)
                if not chunk:
                    break
                self.wfile.write(chunk)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        finally:
            r.close()

    def do_GET(self):
        try:
            self._get()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except Exception as e:
            log("get error", self.path[:120], traceback.format_exc()[-600:])
            try:
                self._json({"error": clean_err(e)}, 500)
            except Exception:
                pass

    def _get(self):
        u = urlparse(self.path)
        if u.path in ("/", "/index.html", "/m"):
            b = (WEB / ("m.html" if MOBILE or u.path == "/m" else "index.html")).read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(b)
        elif u.path == "/api/files":
            root = Path(SETTINGS["out_dir"])
            fs = [f for f in root.rglob("*") if f.is_file() and f.suffix.lower() in VIDEO_EXT and ".part" not in f.parts] \
                if root.exists() else []
            fs.sort(key=lambda f: -f.stat().st_mtime)
            def is_ts(f):
                try:
                    with open(f, "rb") as fh:
                        return fh.read(1) == b"\x47"
                except OSError:
                    return False
            self._json([{"f": str(f.relative_to(root)).replace("\\", "/"), "name": f.stem, "size": f.stat().st_size,
                         "mtime": f.stat().st_mtime, "ts": is_ts(f), "sub": f.with_suffix(".srt").exists()} for f in fs[:300]])
        elif u.path == "/local.m3u8":
            f = self._local_path(parse_qs(u.query).get("f", [""])[0])
            ti = f and _ts_info(f)
            if not ti:
                return self._json({"error": "не поток"}, 404)
            rel = quote(parse_qs(u.query)["f"][0], safe="")
            n = -(-ti["size"] // TS_SEG)
            segs = []
            for i in range(n):
                ln = min(TS_SEG, ti["size"] - i * TS_SEG)
                segs.append(f"#EXTINF:{ti['dur'] * ln / ti['size']:.3f},\n/localseg?f={rel}&i={i}")
            top = max(1, int(ti["dur"] * TS_SEG / ti["size"]) + 1)
            body = (f"#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:{top}\n#EXT-X-MEDIA-SEQUENCE:0\n"
                    f"#EXT-X-PLAYLIST-TYPE:VOD\n" + "\n".join(segs) + "\n#EXT-X-ENDLIST\n").encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/vnd.apple.mpegurl")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif u.path == "/localseg":
            q = parse_qs(u.query)
            f = self._local_path(q.get("f", [""])[0])
            ti = f and _ts_info(f)
            if not ti:
                return self._json({"error": "файла нет"}, 404)
            i = int(q.get("i", ["0"])[0])
            with open(f, "rb") as fh:
                a0 = _ts_sync(fh, i * TS_SEG) if i else 0           # start and end on a packet boundary
                a1 = _ts_sync(fh, (i + 1) * TS_SEG) if (i + 1) * TS_SEG < ti["size"] else ti["size"]
                fh.seek(a0)
                b = fh.read(max(0, a1 - a0))
            b = (ti["hdr"] if i else b"") + b       # every piece can be decoded on its own (after a seek)
            self.send_response(200)
            self.send_header("Content-Type", "video/mp2t")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            try:
                self.wfile.write(b)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass
        elif u.path == "/local":
            self._local(parse_qs(u.query).get("f", [""])[0])
        elif u.path == "/api/jobs":
            with LOCK:
                self._json([public_job(JOBS[i]) for i in reversed(JOB_ORDER) if i in JOBS])
        elif u.path == "/api/sniff":
            sid = parse_qs(u.query).get("id", [""])[0]
            sn = SNIFFS.get(sid)
            if not sn:
                return self._json({"error": "нет такого поиска"}, 404)
            cands = [{k: c[k] for k in ("url", "kind", "quality", "host", "master", "size", "score")}
                     for c in sn.sorted_candidates() if c["score"] >= 0]
            self._json({"status": sn.status, "title": sn.title, "error": sn.error, "candidates": cands})
        elif u.path == "/api/suggest":
            q = parse_qs(u.query)
            text, cat, adult = q.get("q", [""])[0], q.get("cat", ["anime"])[0], bool(SETTINGS.get("adult"))
            if cat in ("film", "series"):
                self._json(movies.suggest(text, cat))
            elif cat == "manga":
                self._json(manga.suggest(text, adult))
            else:
                self._json(catalog.suggest(text, adult=adult))
        elif u.path == "/api/findvideo":
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            num = lambda k: int(q[k]) if q.get(k, "").isdigit() else None
            olang = q.get("olang") if q.get("olang") in finder.LANGS or q.get("olang") == "ru" else \
                "ru" if re.search(r"[а-яё]", q.get("orig") or q.get("title", ""), re.I) else "en"
            lang = olang if q.get("lang") == "orig" else q.get("lang")
            other = {"lang": lang, "olang": olang, "otitle": q.get("otitle")} if lang in finder.LANGS else {}
            if q.get("e"):
                self._json(finder.find_episode(q.get("title", ""), num("s") or 1, num("e"), q.get("orig"),
                                               num("runtime"), anime=q.get("cat") == "anime",
                                               no_cam=SETTINGS.get("no_cam", True), **other))
            else:
                self._json(finder.find_film(q.get("title", ""), num("year"), q.get("orig"), num("runtime"),
                                            no_cam=SETTINGS.get("no_cam", True), **other))
        elif u.path == "/api/subs":
            r = find_subs({k: v[0] for k, v in parse_qs(u.query).items()})
            self._json({k: subs.register(v) for k, v in r.items()})
        elif u.path == "/sub.vtt":
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            item = subs.by_id(q.get("id", ""))
            if q.get("f"):                                  # .srt saved next to a downloaded video
                f = self._local_path(q["f"])
                f = f and f.with_suffix(".srt")
                cues = subs.parse(subs._decode(f.read_bytes())) if f and f.is_file() else None
            else:
                cues = subs.timed(item) if item else None
            if cues is None:
                return self._json({"error": "субтитры не найдены"}, 404)
            b = subs.to_vtt(cues, float(q.get("shift") or 0)).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/vtt; charset=utf-8")
            self.send_header("Content-Length", str(len(b)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(b)
        elif u.path == "/api/videosearch":
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            self._json(finder.video_search(q.get("q", ""), q.get("cat") == "series", SETTINGS.get("no_cam", True)))
        elif u.path == "/api/movie":
            q = parse_qs(u.query)
            hint = json.loads(q.get("hint", ["{}"])[0] or "{}")
            self._json(movies.details(q["id"][0], q.get("cat", ["film"])[0], hint) or {"error": "не найдено"})
        elif u.path == "/api/manga/info":
            self._json(manga.details(parse_qs(u.query)["id"][0], hint={k: parse_qs(u.query).get(k, [""])[0] for k in ("name", "russian")}))
        elif u.path == "/api/manga/chapters":
            q = parse_qs(u.query)
            self._json(manga.chapters(q["id"][0], q.get("lang", ["ru"])[0]))
        elif u.path == "/api/channels":
            self._json(channels.listing(DATA))
        elif u.path == "/api/channel":
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            try:
                self._json(channels.videos(q["site"], q["id"], q.get("q", "").strip()))
            except Exception as e:
                self._json({"error": clean_err(e)[:160]})
        elif u.path in ("/api/yt", "/api/yt/open"):
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            try:
                self._json(channels.yt_search(q["q"].strip(), q.get("kind", "video"), q.get("len", ""), q.get("n", 40)) if u.path == "/api/yt" else
                           channels.yt_open(q["id"], q.get("tab", "videos"), q.get("q", "").strip(), q.get("n", 40)))
            except Exception as e:
                self._json({"error": clean_err(e)[:160]})
        elif u.path == "/api/manga/local":
            self._json(local_manga(parse_qs(u.query).get("title", [""])[0]))
        elif u.path == "/cbz":
            import zipfile
            q = parse_qs(u.query)
            f = self._local_path(q.get("f", [""])[0])
            try:
                with zipfile.ZipFile(f) as z:
                    nm = z.namelist()[int(q.get("i", ["0"])[0])]
                    b = z.read(nm)
            except Exception:
                return self._json({"error": "страницы нет"}, 404)
            self.send_response(200)
            self.send_header("Content-Type", {"png": "image/png", "webp": "image/webp", "gif": "image/gif", "avif": "image/avif"}
                             .get(nm.rsplit(".", 1)[-1], "image/jpeg"))
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
        elif u.path == "/api/manga/pages" and parse_qs(u.query)["ch"][0].startswith("file:"):
            import zipfile
            rel = parse_qs(u.query)["ch"][0][5:]
            f = self._local_path(rel)
            if not f:
                return self._json({"error": "файл главы удалён"})
            with zipfile.ZipFile(f) as z:
                self._json([[f"/cbz?f={quote(rel, safe='')}&i={i}", None, None] for i in range(len(z.namelist()))])
        elif u.path == "/api/manga/pages":
            q = parse_qs(u.query)
            saver = q.get("saver", ["0"])[0] == "1"
            self._json(manga.pages_info(q["ch"][0], saver) if q.get("size") else manga.pages(q["ch"][0], saver))
        elif u.path == "/api/fresh":
            q = parse_qs(u.query)
            try:
                self._json({"items": fresh.get(q.get("cat", ["anime"])[0], q.get("list", ["ongoing"])[0],
                                               bool(SETTINGS.get("adult")))})
            except fresh.Pending as e:
                self._json({"pending": str(e), "items": []})
        elif u.path == "/api/title":
            self._json(title_info(parse_qs(u.query).get("id", ["0"])[0]))
        elif u.path == "/api/history":
            with HIST_LOCK:
                titles = sorted(HIST["titles"].values(), key=lambda t: t.get("updated", 0), reverse=True)
                self._json({"titles": titles, "seen": HIST["seen"]})
        elif u.path == "/api/episodes":
            q = parse_qs(u.query)
            eps = get_episodes(q["provider"][0], q["pid"][0])
            self._json([{"n": e["n"], "name": e["name"],
                         "qualities": sorted(e["streams"], key=int, reverse=True)} for e in eps])
        elif u.path.startswith("/static/"):
            f = (WEB / "static" / Path(u.path).name)
            if not f.exists():
                return self._json({"error": "not found"}, 404)
            b = f.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/javascript" if f.suffix == ".js" else "application/octet-stream")
            self.send_header("Content-Length", str(len(b)))
            self.send_header("Cache-Control", "max-age=86400")
            self.end_headers()
            self.wfile.write(b)
        elif u.path == "/watch":
            sid = parse_qs(u.query).get("id", [""])[0]
            st = STREAMS.get(sid)
            if not st:
                return self._json({"error": "ссылка устарела"}, 404)
            src = proxied(sid, st["url"])
            html = WATCH_HTML.format(title=re.sub(r"[<>&]", " ", st["title"]), src=json.dumps(src),
                                     kind=json.dumps(st["kind"]))
            b = html.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
        elif u.path == "/proxy":
            self._proxy(parse_qs(u.query))
        elif u.path == "/master.m3u8":
            text = master_m3u8(parse_qs(u.query).get("id", [""])[0])
            if text is None:
                return self._json({"error": "stream expired"}, 404)
            b = text.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/vnd.apple.mpegurl")
            self.send_header("Content-Length", str(len(b)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(b)
        elif u.path == "/api/settings":
            self._json({**SETTINGS, "version": yt_dlp.version.__version__, "nvenc": NVENC, "mobile": MOBILE,
                        "downloads": not MOBILE or os.environ.get("VD_DL") == "1",
                        "stale": code_stamp() > BUILD + 1, **app_info()})
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        p = urlparse(self.path).path
        try:
            d = self._body()
        except Exception:
            return self._json({"error": "bad json"}, 400)
        try:
            if p == "/api/analyze":
                return self._json(analyze(d["url"].strip()))
            if p == "/api/download":
                opts = d.get("opts") or {}
                opts.setdefault("out_dir", SETTINGS["out_dir"])
                made = []
                if d.get("sniff_id"):
                    sn = SNIFFS.get(d["sniff_id"])
                    c = sn and sn.candidates.get(d["stream_url"])
                    if not c:
                        return self._json({"error": "ссылка на поток устарела, найдите заново"}, 400)
                    made.append(new_job(sn.url, opts, d.get("title") or sn.title,
                                        stream={"url": c["url"], "headers": c["headers"]}))
                else:
                    for it in d.get("items") or []:
                        made.append(new_job(it["url"], opts, it.get("title", ""), it.get("thumb", "")))
                return self._json({"ok": True, "ids": [j["id"] for j in made]})
            if p == "/api/manga/download":
                chs = [{k: c.get(k) for k in ("id", "n", "k", "vol", "alts")} for c in d.get("chapters") or [] if c.get("id")]
                if not chs:
                    return self._json({"error": "нет глав"})
                t = d.get("title") or "Манга"
                name = f"{t} — глава {chs[0]['n']}" if len(chs) == 1 else f"{t} — главы {chs[0]['k'] or chs[0]['n']}–{chs[-1]['k'] or chs[-1]['n']}"
                ids = [new_job("manga:" + chs[0]["id"], {"mode": "manga", "out_dir": SETTINGS["out_dir"]}, name, d.get("thumb", ""),
                               stream={"manga": {"title": t, "lang": d.get("lang") or "ru", "chapters": chs,
                                                 "sources": [x for x in d.get("sources") or [] if isinstance(x, str)][:9]}})["id"]]
                return self._json({"ok": True, "ids": ids})
            if p == "/api/progress":
                progress(d)
                return self._json({"ok": True})
            if p == "/api/history/remove":
                with HIST_LOCK:
                    HIST["titles"].pop(str(d.get("id")), None)
                    save_hist()
                return self._json({"ok": True})
            if p == "/api/play":
                e = find_ep(d["provider"], d["pid"], d["n"])
                q = pick_quality(e, d.get("quality"))
                sid = add_stream({"url": e["streams"][q], "headers": e["headers"], "kind": e["kind"],
                                  "title": d.get("title", "")})
                return self._json({"src": proxied(sid, e["streams"][q]), "kind": e["kind"], "quality": q,
                                   "qualities": sorted(e["streams"], key=int, reverse=True)})
            if p == "/api/download_eps":
                opts = d.get("opts") or {}
                opts.setdefault("out_dir", SETTINGS["out_dir"])
                opts["subdir"] = d.get("title") or "Аниме"
                ids = []
                for n in d["ns"]:
                    e = find_ep(d["provider"], d["pid"], n)
                    q = pick_quality(e, opts.get("quality"))
                    name = f"{d.get('title', '')} — {n} серия [{d.get('dub', '')}]"
                    o = {**opts, "sub": {**opts["sub"], "e": n}} if opts.get("sub") else opts
                    ids.append(new_job(f"{d['provider']}:{d['pid']}:{n}", o, name, d.get("thumb", ""),
                                       stream={"url": e["streams"][q], "headers": e["headers"]})["id"])
                return self._json({"ok": True, "ids": ids})
            if p == "/api/watch":
                if d.get("sniff_id"):
                    sn = SNIFFS.get(d["sniff_id"])
                    c = sn and sn.candidates.get(d["stream_url"])
                    if not c:
                        return self._json({"error": "ссылка на поток устарела, найдите заново"}, 400)
                    st = {"url": c["url"], "headers": c["headers"], "kind": c["kind"],
                          "title": d.get("title") or sn.title}
                else:
                    st = resolve_stream(d["url"].strip(), d.get("lang"), d.get("height"))
                sid = add_stream(st)
                warm(st)
                src = f"/master.m3u8?id={sid}" if st.get("split") else proxied(sid, st["url"])
                return self._json({"watch": "/watch?id=" + sid, "title": st["title"], "src": src, "kind": st["kind"],
                                   "heights": st.get("heights") or [], "height": st.get("height"), "langs": st.get("langs") or []})
            if p == "/api/sniff":
                if Sniff is None:
                    return self._json({"error": "На телефоне эта функция недоступна"}, 400)
                sn = Sniff(d["url"].strip(), visible=bool(d.get("visible"))).start()
                sid = uuid.uuid4().hex[:8]
                SNIFFS[sid] = sn
                return self._json({"id": sid})
            if p == "/api/sniff/stop":
                sn = SNIFFS.get(d.get("id"))
                if sn:
                    sn.stop()
                return self._json({"ok": True})
            if p == "/api/cancel":
                j = JOBS.get(d.get("id"))
                if j:
                    j["cancel"] = True
                    if j["status"] == "queued":
                        j["status"], j["phase"] = "cancelled", "Отменено"
                    save_queue()
                return self._json({"ok": True})
            if p == "/api/clear":
                with LOCK:
                    for i in list(JOB_ORDER):
                        if JOBS[i]["status"] in ("done", "error", "cancelled"):
                            JOB_ORDER.remove(i)
                            JOBS.pop(i)
                return self._json({"ok": True})
            if p == "/api/channels/add":
                try:
                    return self._json(channels.add(DATA, str(d.get("link") or ""), d.get("cat") if d.get("cat") in ("film", "series", "anime", "manga") else "film"))
                except Exception as e:
                    return self._json({"error": str(e)[:200] if isinstance(e, ValueError) else "Канал не открылся: " + clean_err(e)[:120]})
            if p == "/api/channels/remove":
                channels.remove(DATA, d.get("site"), d.get("id"))
                return self._json({"ok": True})
            if p == "/api/manga/delete":
                folder = manga_dir(d.get("title") or "?")
                for f in folder.glob("*.cbz"):
                    f.unlink()
                try:
                    folder.rmdir()
                except OSError:
                    pass
                return self._json({"ok": True})
            if p == "/api/files/delete":
                root = Path(SETTINGS["out_dir"]).resolve()
                f = (root / d.get("f", "")).resolve()
                if root in f.parents and f.is_file():
                    f.unlink()
                    if f.suffix.lower() in VIDEO_EXT:
                        f.with_suffix(".srt").unlink(missing_ok=True)
                return self._json({"ok": True})
            if p == "/api/open":
                j = JOBS.get(d.get("id"))
                f = j and j.get("file")
                if d.get("folder_only") or not f:
                    target = Path(f).parent if f else Path(SETTINGS["out_dir"])
                    target.mkdir(parents=True, exist_ok=True)
                    if f and Path(f).exists():
                        subprocess.Popen(["explorer", "/select,", str(Path(f))])
                    else:
                        os.startfile(str(target))
                elif Path(f).exists():
                    os.startfile(f)
                return self._json({"ok": True})
            if p == "/api/settings":
                if d.get("pick"):
                    folder = pick_folder()
                    if folder:
                        SETTINGS["out_dir"] = str(Path(folder))
                elif d.get("out_dir"):
                    SETTINGS["out_dir"] = d["out_dir"]
                if "adult" in d:
                    SETTINGS["adult"] = bool(d["adult"])
                if "simple" in d:
                    SETTINGS["simple"] = bool(d["simple"])
                if "no_cam" in d:
                    SETTINGS["no_cam"] = bool(d["no_cam"])
                save_settings()
                return self._json(SETTINGS)
            if p == "/api/openurl":
                url = d.get("url", "")
                if url.startswith(("https://", "http://")):
                    helium = r"C:\Users\Admin\Helium\chrome.exe"
                    if Path(helium).exists():
                        subprocess.Popen([helium, url])
                    else:
                        os.startfile(url)
                return self._json({"ok": True})
            if p == "/api/appupdate":
                import appupdate
                return self._json(appupdate.update(DATA, APP))
            if p == "/api/update":
                if MOBILE or FROZEN:
                    return self._json(selfupdate.update(DATA, yt_dlp.version.__version__))
                return self._json(update_ytdlp())
            if p == "/api/restart":
                self._json({"ok": True})
                restart_soon()
                return
            if p == "/api/quit":
                self._json({"ok": True})
                threading.Thread(target=lambda: (time.sleep(0.3), os._exit(0)), daemon=True).start()
                return
            self._json({"error": "not found"}, 404)
        except Exception as e:
            log("api error", p, traceback.format_exc()[-800:])
            self._json({"error": clean_err(e)}, 500)


def app_info():
    """Program version (and a downloaded newer one) for the menu."""
    import appupdate
    return {"appver": appupdate.version(APP), "frozen": FROZEN, "app_pending": FROZEN and appupdate.pending(DATA)}


def main():
    fresh.start_prefetch()
    if MOBILE or FROZEN:
        selfupdate.auto(DATA, yt_dlp.version.__version__)
    if FROZEN:
        import appupdate
        appupdate.auto(DATA, APP)
    restore_queue()
    for _ in range(max(1, int(SETTINGS.get("workers", 2)))):
        threading.Thread(target=worker, daemon=True).start()
    ThreadingHTTPServer.allow_reuse_address = os.name != "nt"   # on Windows reuse lets 2 copies share the port
    for i in range(20 if MOBILE or FROZEN else 1):     # the old copy's port may still be closing
        try:
            srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
            break
        except OSError:
            if i == (19 if MOBILE or FROZEN else 0):
                log("already running on port", PORT)
                return
            time.sleep(0.5)
    log(f"Video Downloader on http://127.0.0.1:{PORT}  yt-dlp {yt_dlp.version.__version__}  nvenc={NVENC}")
    srv.serve_forever()


if __name__ == "__main__":
    main()
