"""Russian / English subtitles for a film or an episode.

1. The video site's own subtitles (YouTube, VK…): they always match the video.
2. OpenSubtitles through the open Stremio address (by IMDb id, no key). These were made for some release of
   the film, so the file whose length fits our video best goes first and the player can shift them.
"""
import html
import json
import re
import threading
import time
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor

from providers import http_json

API = "https://opensubtitles-v3.strem.io/subtitles/{kind}/{id}.json"
CODE = {"ru": "rus", "en": "eng"}
NAME = {"ru": "Русские", "en": "Английские"}
HDR = {"User-Agent": "Mozilla/5.0"}
_lists, _files, _lock = {}, {}, threading.Lock()       # (imdb, s, e) -> (time, list); url -> cues
TTL = 6 * 3600

TIME = re.compile(r"(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{1,3})\s*-->\s*(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{1,3})")
AD = re.compile(r"opensubtitles|osdb|addic7ed|subscene|www\.|https?://|\.(?:com|org|net|ru)\b|advertise|реклам", re.I)


def _get(url, headers=None):
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers or HDR), timeout=20) as r:
        return r.read(4 << 20)


def _decode(b):
    for enc in ("utf-8-sig", "cp1251"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            pass
    return b.decode("utf-8", "replace")


def parse(text):
    """SRT or WebVTT -> [[start, end, text]] in seconds, without the advertising lines."""
    out = []
    for block in re.split(r"\r?\n[ \t]*\r?\n", text.replace("\r\r\n", "\n")):
        m = TIME.search(block)
        if not m:
            continue
        g = [int(x or 0) for x in m.groups()]
        a = g[0] * 3600 + g[1] * 60 + g[2] + int((m.group(4) + "00")[:3]) / 1000
        b = g[4] * 3600 + g[5] * 60 + g[6] + int((m.group(8) + "00")[:3]) / 1000
        body = block[m.end():].split("\n", 1)
        t = html.unescape(re.sub(r"<[^>]*>|\{\\[^}]*\}", "", body[1] if len(body) > 1 else "")).strip()
        if t and b > a and not AD.search(t):
            out.append([round(a, 3), round(b, 3), re.sub(r"[ \t]*\r?\n[ \t]*", "\n", t)])
    out.sort(key=lambda c: c[0])
    return _rolling(out)


def _rolling(cues):
    """YouTube's automatic subtitles repeat the previous line in every cue: keep each line once."""
    if len(cues) < 20 or sum(a[2].split("\n")[-1] == b[2].split("\n")[0] for a, b in zip(cues, cues[1:])) < len(cues) * 0.3:
        return cues
    out, last = [], ""
    for a, b, t in cues:
        lines = [x for x in t.split("\n") if x.strip() and x != last]
        if lines:
            out.append([a, b, "\n".join(lines)])
            last = lines[-1]
    for x, y in zip(out, out[1:]):
        x[1] = max(x[0] + 0.3, min(max(x[1], x[0] + 1), y[0]))
    return out


def _clock(t, sep):
    ms = max(0, int(round(t * 1000)))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d}{sep}{ms % 1000:03d}"


def timed(item, shift=0.0):
    """The cues of a found file, stretched to the speed of our video (25 instead of 24 frames) and shifted."""
    k, shift = item.get("scale", 1.0), shift + item.get("off", 0.0)
    return [[a * k + shift, b * k + shift, t] for a, b, t in cues(item["url"], item.get("headers"))]


def to_vtt(cues, shift=0.0):
    esc = lambda t: t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return "WEBVTT\n\n" + "".join(f"{_clock(a + shift, '.')} --> {_clock(b + shift, '.')}\n{esc(t)}\n\n"
                                  for a, b, t in cues if b + shift > 0)


def to_srt(cues, shift=0.0):
    rows = [(a + shift, b + shift, t) for a, b, t in cues if b + shift > 0]
    return "".join(f"{i}\n{_clock(a, ',')} --> {_clock(b, ',')}\n{t}\n\n" for i, (a, b, t) in enumerate(rows, 1))


def cues(url, headers=None):
    with _lock:
        if url in _files:
            return _files[url]
    c = parse(_decode(_get(url, headers)))
    with _lock:
        _files[url] = c
        while len(_files) > 60:
            _files.pop(next(iter(_files)))
    return c


def from_site(info, lang):
    """Subtitles the video page itself has. Automatic ones only in the language that is spoken."""
    out = []
    for src, auto in ((info.get("subtitles") or {}, False), (info.get("automatic_captions") or {}, True)):
        for code, fs in src.items():
            if code.split("-")[0].split("_")[0].lower() != lang or (auto and not code.endswith("-orig")):
                continue
            f = next((f for f in fs if f.get("ext") in ("vtt", "srt") and f.get("url")), None)
            if f:
                out.append({"url": f["url"], "headers": f.get("http_headers") or info.get("http_headers") or HDR,
                            "lang": lang, "label": "Автоматические с сайта" if auto else "С сайта видео", "site": True, "auto": auto})
                break
    return out[:1]


def _opensubs(imdb, s=None, e=None):
    key = (imdb, s, e)
    with _lock:
        hit = _lists.get(key)
    if hit and time.time() - hit[0] < TTL:
        return hit[1]
    r = http_json(API.format(kind="series" if e else "movie", id=f"{imdb}:{s or 1}:{e}" if e else imdb), headers=HDR, timeout=20)
    items = [x for x in r.get("subtitles") or [] if x.get("lang") in CODE.values() and x.get("url")]
    with _lock:
        _lists[key] = (time.time(), items)
    return items


PAL = 25 / 23.976             # TV copies run 4% faster than cinema ones


def _near(a, b):
    return abs(a - b) <= 0.005 * max(a, b)


def _target(ends, duration, runtime):
    """Where the last line should be in our video: the end most files agree on, for the speed of our copy."""
    if not ends:
        return 0
    votes = lambda e: sum(_near(e, x) for x in ends) + 0.5 * sum(_near(e, x * PAL) or _near(e * PAL, x) for x in ends)
    e = max(ends, key=votes)
    slow = e * PAL if any(_near(e * PAL, x) for x in ends) else e        # the cinema speed, if both are seen
    both = slow != e or any(_near(e, x * PAL) for x in ends)
    if both and duration and (slow > duration + 20 or runtime and abs(duration * PAL - runtime * 60) < abs(duration - runtime * 60)):
        return slow / PAL
    return slow


def _offset(ref, c, k):
    """(share of lines that start together, seconds to add to c) against the site's own subtitles, which match the video."""
    starts, votes, j = [r[0] for r in ref], {}, 0
    for a, _, _ in c:
        a *= k
        while j < len(starts) and starts[j] < a - 20:
            j += 1
        i = j
        while i < len(starts) and starts[i] <= a + 20:
            b = round((starts[i] - a) * 5)
            votes[b] = votes.get(b, 0) + 1
            i += 1
    if not votes:
        return 0, 0.0
    near = lambda b: votes.get(b - 1, 0) + votes.get(b, 0) + votes.get(b + 1, 0)
    best = max(votes, key=near)
    return near(best) / min(len(ref), len(c)), best / 5


def find(imdb=None, s=None, e=None, duration=0, runtime=0, info=None, langs=("ru", "en")):
    """{"ru": [...], "en": [...]}: files, the best fitting first: {"url", "headers", "label", "lang", "site", "fits", "scale"}"""
    out = {lg: [x for x in from_site(info or {}, lg) if _try(x["url"], x["headers"])] for lg in langs}     # an empty answer is no use
    cand = []
    if imdb and imdb.startswith("tt"):
        try:
            cand = _opensubs(imdb, s, e)
        except Exception as ex:
            print("subs", str(ex)[:100], flush=True)
    cand = [x for lg in CODE.values() for x in [y for y in cand if y["lang"] == lg][:9]]
    files, seen = [], set()
    with ThreadPoolExecutor(8) as ex:
        for x, c in zip(cand, ex.map(_try, [x["url"] for x in cand])):
            if not c or len(c) < 20:
                continue
            lg = "ru" if x["lang"] == "rus" else "en"
            cyr = sum(bool(re.search(r"[а-яё]", t, re.I)) for _, _, t in c) / len(c)
            sig = (lg, round(c[0][0]), round(c[-1][0]), len(c))
            if (lg == "ru") != (cyr > 0.5) or sig in seen:       # the wrong language / broken letters / the same file
                continue
            seen.add(sig)
            files.append((lg, x, c))
    ref = next((r for r in (_try(x["url"], x["headers"]) for lg in langs for x in out[lg]) if r and len(r) > 100), None)
    end = _target([c[-1][1] for _, _, c in files], duration, runtime)
    ready = []
    for lg, x, c in files:
        last = c[-1][1]
        k = PAL if _near(last * PAL, end) else 1 / PAL if _near(last / PAL, end) else 1.0
        if last < 0.8 * end:                       # only the first CD of the film
            continue
        off, exact = 0.0, False
        if ref:
            share, o, kk = max((*_offset(ref, c, kk), kk) for kk in (1.0, PAL, 1 / PAL))
            if share >= 0.35:
                k, off, exact = kk, o, True
        fits = exact or not duration or last * k <= duration + 20
        ready.append((not exact, not fits, abs(last * k - end), {
            "url": x["url"], "headers": HDR, "lang": lg, "site": False, "fits": fits, "scale": k, "off": off,
            "label": re.sub(r"\.(srt|vtt|sub)$", "", x.get("subtitleFileName") or "OpenSubtitles", flags=re.I)[:70]}))
    ready.sort(key=lambda r: r[:3])
    for lg in langs:
        out[lg] = [x for x in out[lg] if not x["auto"]] + [r[3] for r in ready if r[3]["lang"] == lg] + \
            [x for x in out[lg] if x["auto"]]                 # written by people first, recognised by YouTube last
    return out


def _try(url, headers=None):
    try:
        return cues(url, headers)
    except Exception:
        return None


# ---------------------------------------------------------------- short ids for the player
_ids = {}


def register(items):
    out = []
    for x in items:
        i = uuid.uuid4().hex[:10]
        with _lock:
            _ids[i] = x
            while len(_ids) > 400:
                _ids.pop(next(iter(_ids)))
        out.append({"id": i, "src": f"/sub.vtt?id={i}", "label": x["label"], "lang": x["lang"], "site": x["site"], "fits": x.get("fits", True)})
    return out


def by_id(i):
    with _lock:
        return _ids.get(i)


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    nums = [int(x) for x in sys.argv[2:]]                       # imdb duration runtime [season episode]
    for fs in find(sys.argv[1], *(nums[2:4] or (None, None)), *nums[:2]).values():
        for f in fs:
            c = timed(f)
            print(f["lang"], f["fits"], round(f["scale"], 3), f["label"], len(c), c[0], json.dumps(c[-1], ensure_ascii=False))
