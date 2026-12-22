"""More places to read manga from. Each source is an open page or API that anyone sees without an account:
  ReManga, MangaPoisk, Manga-Shi — Russian; Weeb Central, MangaKatana, MangaFreak — English.
Paid and subscriber-only chapters are left out, and so are sites that refuse to serve their pictures elsewhere.

A source is a class with: id, name, langs, search(q) -> cards, chapters(sid) -> list, pages(vid) -> [[url, w, h]].
Ids carry the source: "rm:<dir>", "wc:<id>" ... (see manga.py).
"""
import html
import json
import re
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from providers import UA

quote = urllib.parse.quote
_gap, _glock = {}, threading.Lock()


def _open(url, accept="*/*", pause=0.15, timeout=12):
    host = urllib.parse.urlsplit(url).netloc
    with _glock:                          # one site is asked at most ~6 times a second
        t = max(time.time(), _gap.get(host, 0))
        _gap[host] = t + pause
    time.sleep(max(0, t - time.time()))
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept}), timeout=timeout) as r:
        return r.read()


def _json(url):
    return json.loads(_open(url, "application/json"))


def _text(url):
    return _open(url, "text/html,*/*").decode("utf-8", "replace")


def _clean(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def _n(x):
    """700.0 -> '700', 10.5 -> '10.5'"""
    s = str(x if x is not None else "")
    return s[:-2] if s.endswith(".0") else s


def _sorted(by):
    return sorted(by.values(), key=lambda c: float(c["n"]) if re.fullmatch(r"\d+(\.\d+)?", c["n"]) else 1e9)


def _card(src, sid, russian="", name="", year=None, kind="", thumb="", poster="", names=(), **more):
    return {"id": f"{src.id}:{sid}", "src": src.id, "russian": russian or name, "name": name or russian, "names": [n for n in names if n],
            "year": int(year) if str(year or "").isdigit() else None, "kind": kind, "cat": "manga", "thumb": thumb,
            "poster": poster or thumb, "langs": src.langs, "has_ru": "ru" in src.langs, "status": "", "genres": [],
            "director": "", "score": None, "episodes": 0, "studio": "", "adult": False, **more}


class Chapters:
    """Collects chapters of all translations. Seasons of webtoons start their numbers anew: the same number twice
    in one translation is another chapter when the volume differs."""
    def __init__(self):
        self.list, self.by = [], {}

    def add(self, n, vol, title, vid, group, branch=""):
        same = self.by.setdefault(n, [])
        ch = next((c for c in same if c["vol"] == vol), None) or next((c for c in same if branch not in c["_b"]), None)
        if not ch:
            ch = {"n": n, "vol": vol, "title": title or "", "versions": [], "_b": set()}
            same.append(ch)
            self.list.append(ch)
        if any(v["id"] == vid for v in ch["versions"]):
            return False
        ch["_b"].add(branch)
        k = sum(1 for v in ch["versions"] if v["group"].split(" · ")[0] == group)
        ch["versions"].append({"id": vid, "group": f"{group} · {k + 1}" if k else group, "pages": None})
        return True

    def done(self):
        for c in self.list:
            c.pop("_b", None)
        f = lambda x: float(x) if re.fullmatch(r"\d+(\.\d+)?", str(x or "")) else 0
        twice = sum(1 for v in self.by.values() if len(v) > 1) > max(3, len(self.by) * 0.05)       # seasons, not one odd extra
        return sorted(self.list, key=lambda c: (f(c["vol"]) if twice else 0, f(c["n"]), f(c["vol"])))


class ReManga:
    id, name, langs = "rm", "ReManga", ["ru"]
    API, SITE = "https://api.remanga.org/api/v2", "https://remanga.org"

    def _shape(self, t):
        c = t.get("cover") or {}
        pic = lambda *k: next((self.SITE + c[x] if c[x].startswith("/") else c[x] for x in k if c.get(x)), "")
        rate = t.get("avg_rating")
        return _card(self, t["dir"], t.get("main_name"), t.get("secondary_name"), t.get("issue_year"),
                     (t.get("type") or {}).get("name", ""), pic("mid", "low", "high"), pic("high", "mid"),
                     (t.get("another_name") or "").split(" / "), status=(t.get("status") or {}).get("name", ""),
                     score=float(rate) if re.fullmatch(r"[\d.]+", str(rate or "")) else None)

    def search(self, q):
        r = _json(f"{self.API}/search/?query={quote(q)}&count=10")
        return [self._shape(t) for t in r.get("results") or [] if t.get("dir") and not t.get("is_erotic")]

    def details(self, sid):
        t = _json(f"{self.API}/titles/{quote(sid)}/")
        d = self._shape(t)
        d["description"] = _clean(t.get("description"))
        d["genres"] = [g["name"] for g in t.get("genres") or [] if g.get("name")][:6]
        d["url"] = f"{self.SITE}/manga/{sid}"
        return d

    def chapters(self, sid):
        by = Chapters()
        for b in (_json(f"{self.API}/titles/{quote(sid)}/").get("branches") or [])[:3]:
            who = ", ".join(p["name"] for p in (b.get("publishers") or [])[:2] if p.get("name")) or "ReManga"
            page = 1
            while page and page < 40:
                r = _json(f"{self.API}/titles/chapters/?branch_id={b['id']}&count=100&ordering=index&page={page}")
                for c in r.get("results") or []:
                    if c.get("is_paid") or not c.get("is_published", True):
                        continue
                    by.add(_n(c["chapter"]), str(c.get("tome") or "") or None, c.get("name"), f"rm:{c['id']}", who, b["id"])
                page = r.get("next")
        return by.done()

    def pages(self, vid):
        out = []
        for p in _json(f"{self.API}/titles/chapters/{int(vid)}/").get("pages") or []:
            out += [[x["link"], x.get("width"), x.get("height")] for x in (p if isinstance(p, list) else [p]) if x.get("link")]
        return out


class MangaShi:
    id, name, langs = "sh", "Manga-Shi", ["ru"]
    SITE = "https://manga-shi.org"

    def search(self, q):
        h, out = _text(f"{self.SITE}/api/search/suggest/?q={quote(q)}"), []
        for sid, a in re.findall(r'<a href="/manga/([\w-]+)/"(.*?)</a>', h, re.S):
            pic, t = re.search(r'<img src="([^"]+)"', a), re.search(r'alt="([^"]+)"', a)
            if t:
                ru, _, en = _clean(t[1]).rpartition(" / ")
                out.append(_card(self, sid, ru or en, en, None, "", self.SITE + pic[1] if pic and pic[1].startswith("/") else ""))
        return out

    def chapters(self, sid):
        by, one = Chapters(), re.compile(rf'href="(/manga/{re.escape(sid)}/(?:tom-(\d+)/)?glava-([\d-]+))/"')
        get = lambda page: _text(f"{self.SITE}/manga/{quote(sid)}/chapters/?chapter_sort=latest&page={page}")
        h = get(1)
        found = one.findall(h)
        # ten chapters a page and only the next page is linked: the newest number tells how many there are
        guess = min(90, int(float(found[0][2].split("-")[0]) / max(5, len(set(found)))) + 1) if found else 1
        with ThreadPoolExecutor(4) as ex:
            for page in ex.map(get, range(2, guess + 1)):
                found += one.findall(page)
                h = page
        while f"page={guess + 1}" in h and guess < 120:
            guess += 1
            h = get(guess)
            found += one.findall(h)
        for path, vol, c in dict.fromkeys(found):
            by.add(c.strip("-").replace("-", "."), vol or None, "", "sh:" + path[7:], self.name)
        return by.done()

    def pages(self, vid):
        out = []
        for tag in re.findall(r"<img[^>]+/media/chapters/[^>]+>", _text(f"{self.SITE}/manga/{quote(vid)}/")):
            u = re.search(r'src="(/media/chapters/[^"]+)"', tag)
            w, hh = re.search(r'width="(\d+)"', tag), re.search(r'height="(\d+)"', tag)
            out.append([self.SITE + u[1], w and int(w[1]), hh and int(hh[1])])
        return out


class MangaPoisk:
    id, name, langs = "mp", "MangaPoisk", ["ru"]
    SITE = "https://mangapoisk.dev"

    def search(self, q):
        out = []
        for s in _json(f"{self.SITE}/search?q={quote(q)}").get("results") or []:
            m = re.fullmatch(r"/manga/([\w-]+)", s.get("link") or "")
            if m and not s.get("is_external_link"):
                pic = s.get("image") or s.get("cover") or s.get("poster") or ""
                out.append(_card(self, m[1], _clean(s.get("label") or s.get("value")), _clean(s.get("name_en") or ""), s.get("year"),
                                 "", urllib.parse.urljoin(self.SITE, pic) if pic else ""))
        return out

    def chapters(self, sid):
        by = Chapters()
        get = lambda page: _text(f"{self.SITE}/manga/{quote(sid)}?tab=chapters&page={page}")
        first = get(1)
        last = min(40, max([1] + [int(x) for x in re.findall(r"[?&;]page=(\d+)", first)]))
        with ThreadPoolExecutor(4) as ex:
            rest = list(ex.map(get, range(2, last + 1)))
        for h in [first] + rest:
            for path, t in re.findall(rf'<a[^>]+href="/manga/{re.escape(sid)}/chapter/([\w.-]+)"[^>]*>(.*?)</a>', h, re.S):
                m = re.fullmatch(r"(\d+)-([\d.-]+)", path)
                if m:
                    n = m[2].replace("-", ".")
                    t = re.sub(r"^.*?Глава\s*[\d.]+\s*[-–—:]*\s*", "", _clean(t))
                    by.add(n, m[1], t[:80], f"mp:{sid}/chapter/{path}", "MangaPoisk")
        return by.done()

    def pages(self, vid):
        h = _text(f"{self.SITE}/manga/{quote(vid)}")
        u = re.findall(r'(?:data-src|src)="(https?://[^"]+/pages/[^"]+)"', h)
        return [[html.unescape(x), None, None] for x in dict.fromkeys(u)]


class WeebCentral:
    id, name, langs = "wc", "Weeb Central", ["en"]
    SITE = "https://weebcentral.com"

    def search(self, q):
        out, seen = [], set()
        h = _text(f"{self.SITE}/search/data?text={quote(q)}&display_mode=Full+Display&limit=12")
        for a in re.split(r'<article class="bg-base-300', h)[1:]:
            m = re.search(r'/series/(\w+)/', a)
            t = re.search(r'alt="(.*?) cover"', a, re.S)
            if not m or not t or m[1] in seen:
                continue
            seen.add(m[1])
            y = re.search(r"Year:?\s*</strong>\s*<span[^>]*>\s*(\d{4})", a)
            k = re.search(r'data-tip="(Manga|Manhwa|Manhua)"', a)
            pic = f"https://temp.compsci88.com/cover/%s/{m[1]}.webp"
            out.append(_card(self, m[1], "", _clean(t[1]), y and y[1],
                             {"Manga": "Манга", "Manhwa": "Манхва", "Manhua": "Маньхуа"}.get(k and k[1], ""), pic % "small", pic % "normal"))
        return out

    def chapters(self, sid):
        h, by = _text(f"{self.SITE}/series/{quote(sid)}/full-chapter-list"), Chapters()
        for cid, t in re.findall(r'href="(?:https://weebcentral\.com)?/chapters/(\w+)"(.*?)</a>', h, re.S):
            m = re.search(r"<span[^>]*>\s*([^<>]*?(\d+(?:\.\d+)?))\s*</span>", t)
            if m:
                s = re.search(r"\bS(\d+)\b", m[1])
                by.add(m[2], s and s[1], "", f"wc:{cid}", "Weeb Central")
        return by.done()

    def pages(self, vid):
        h = _text(f"{self.SITE}/chapters/{quote(vid)}/images?is_prev=False&current_page=1&reading_style=long_strip")
        out = []
        for tag in re.findall(r"<img[^>]+>", h):
            u = re.search(r'src="(https?://[^"]+)"', tag)
            w, hh = re.search(r'width="(\d+)"', tag), re.search(r'height="(\d+)"', tag)
            if u:
                out.append([html.unescape(u[1]), w and int(w[1]), hh and int(hh[1])])
        return out


class MangaKatana:
    id, name, langs = "mk", "MangaKatana", ["en"]
    SITE = "https://mangakatana.com"

    def search(self, q):
        h = _text(f"{self.SITE}/?search={quote(q)}&search_by=book_name")
        h, out = h[max(0, h.find('id="book_list"')):], []
        for a in re.split(r'<div class="item"', h)[1:13]:
            m = re.search(r'<h3 class="title">\s*<a href="https://mangakatana\.com/manga/([\w-]+\.\d+)"[^>]*>(.*?)</a>', a, re.S)
            pic = re.search(r'<img src="([^"]+)"', a)
            if m:
                out.append(_card(self, m[1], "", _clean(m[2]), None, "", pic[1] if pic else ""))
        return out

    def chapters(self, sid):
        h, by = _text(f"{self.SITE}/manga/{quote(sid)}"), {}
        for path, t in re.findall(rf'href="https://mangakatana\.com/manga/{re.escape(sid)}/(c[\d.]+)"[^>]*>(.*?)</a>', h, re.S):
            n, t = path[1:], _clean(t)
            if "chapter" in t.lower():
                by.setdefault(n, {"n": n, "vol": None, "title": t.partition(":")[2].strip(), "versions": [
                    {"id": f"mk:{sid}/{path}", "group": "MangaKatana", "pages": None}]})
        return _sorted(by)

    def pages(self, vid):
        if not re.fullmatch(r"[\w-]+\.\d+/c[\d.]+", vid):
            return []
        best = max(re.findall(r"var \w+\s*=\s*\[('http[^\]]+)\]", _text(f"{self.SITE}/manga/{vid}")), key=len, default="")
        return [[u, None, None] for u in dict.fromkeys(re.findall(r"'(https?://[^']+)'", best))]


class MangaFreak:
    id, name, langs = "fr", "MangaFreak", ["en"]
    SITE = "https://ww2.mangafreak.me"

    def search(self, q):
        h, out = _text(f"{self.SITE}/Find/{quote(q)}"), []
        for a in h.split('class="manga_search_item"')[1:13]:
            m = re.search(r'<h3>\s*<a href="/Manga/([\w-]+)">(.*?)</a>', a, re.S)
            pic = re.search(r'<img src="([^"]+)"', a)
            if m:
                out.append(_card(self, m[1], "", _clean(m[2]), None, "", pic[1] if pic else ""))
        return out

    def chapters(self, sid):
        by = Chapters()
        for path, t in re.findall(rf'<a[^>]* href="/(Read1_{re.escape(sid)}_[\w.]+)"[^>]*>(.*?)</a>', _text(f"{self.SITE}/Manga/{quote(sid)}"), re.S):
            m = re.match(r"Chapter (\d+(?:\.\d+)?)\s*[-:]?\s*(.*)", re.sub(r" - Volume \d+$", "", _clean(t)))
            if m:
                by.add(m[1], None, m[2], f"fr:{path}", self.name)
        return by.done()

    def pages(self, vid):
        u = re.findall(r'src="(https://images\.mangafreak\.me/mangas/[^"]+)"', _text(f"{self.SITE}/{quote(vid)}"))
        return [[x, None, None] for x in dict.fromkeys(u)]


ALL = [ReManga(), MangaPoisk(), MangaShi(), WeebCentral(), MangaKatana(), MangaFreak()]
BY_ID = {s.id: s for s in ALL}
