"""Video sources ("players"). Each source finds a title and returns episodes with stream links.

To add a new player: create providers/<name>.py with a class that has
    id, name                        — short id and the name shown in "Плеер"
    find(meta) -> list of variants  — variants = one voiceover of this title:
        {"pid": str, "dub": "AniLibria", "title": str, "year": int, "episodes": int}
    episodes(pid) -> list of        {"n": 1, "name": "1 серия",
                                     "streams": {"1080": url, "720": url}, "kind": "m3u8"|"mp4",
                                     "headers": {...}}
and add it to PROVIDERS below.
"""
import difflib
import json
import re
import ssl
import urllib.parse
import urllib.request

try:
    # Windows' own list misses some newer roots (HARICA 2021: vkvideo.ru, ok.ru, mail.ru, VK CDN):
    # add Mozilla's list from certifi. Verification stays on.
    import certifi
    _ctx = ssl.create_default_context()
    _ctx.load_verify_locations(certifi.where())
    urllib.request.install_opener(urllib.request.build_opener(urllib.request.HTTPSHandler(context=_ctx)))
except Exception:
    pass

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/157.0 Safari/537.36"


def http_json(url, data=None, js=None, headers=None, timeout=20):
    h = {"User-Agent": UA, "Accept": "application/json"}
    h.update(headers or {})
    body = None
    if js is not None:
        body = json.dumps(js).encode()
        h["Content-Type"] = "application/json"
    elif data is not None:
        body = urllib.parse.urlencode(data).encode()
    with urllib.request.urlopen(urllib.request.Request(url, data=body, headers=h), timeout=timeout) as r:
        return json.load(r)


def norm(s):
    s = (s or "").lower().replace("ё", "е")
    s = re.sub(r"\[.*?\]|\(.*?\)", " ", s)
    return re.sub(r"[^\w]+", " ", s).strip()


def similar(a, b):
    a, b = norm(a), norm(b)
    if not a or not b:
        return 0
    return 1.0 if a == b else difflib.SequenceMatcher(None, a, b).ratio()


def good_match(meta, names, year):
    """Is this search hit the same title? names = candidate's titles, year = its year."""
    want = [meta.get("russian"), meta.get("name"), meta.get("english")]
    best = max((similar(w, n) for w in want if w for n in names if n), default=0)
    y, my = int(year or 0), int(meta.get("year") or 0)
    if my and y and abs(my - y) > 1:
        return 0
    return best


from .aniliberty import AniLiberty  # noqa: E402
from .animevost import AnimeVost     # noqa: E402

PROVIDERS = [AniLiberty(), AnimeVost()]
BY_ID = {p.id: p for p in PROVIDERS}
