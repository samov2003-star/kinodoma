"""Films and TV series search with hints: Wikidata (Russian titles, year, genre, director)
+ posters from IMDb suggestions. No API keys needed."""
import gzip
import json
import os
import re
import threading
import urllib.request
from pathlib import Path
import time
import urllib.error
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

from catalog import SWAP
from providers import http_json

WD = "https://www.wikidata.org/w/api.php"
HDR = {"User-Agent": "VideoDownloader-personal/1.0 (personal desktop app)"}
FILM_WORDS = ("фильм", "film", "мультфильм", "кинофильм")
SERIES_WORDS = ("сериал", "series", "мини-сериал", "телесериал", "аниме-сериал", "мультсериал")
SKIP_WORDS = ("эпизод", "episode", "сезон ", "season", "франшиза", "franchise", "персонаж", "саундтрек",
              "альбом", "песня", "роман", "книга", "игра")
_cache = {}


_lock, _last = threading.Lock(), [0.0]


_cool = [0.0]          # Wikidata said "too many requests": leave it alone until this time


class WikidataBusy(Exception):
    pass


def _wd(**params):
    """Wikidata asks bots to go slowly: one request at a time; on 429 back off for a minute instead of waiting."""
    params.update(format="json", maxlag="5")
    url = WD + "?" + urllib.parse.urlencode(params)
    if time.time() < _cool[0]:
        raise WikidataBusy("wikidata busy")
    with _lock:
        wait = 0.35 - (time.time() - _last[0])
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.time()
    try:
        return http_json(url, headers=HDR, timeout=8)
    except urllib.error.HTTPError as e:
        if e.code in (429, 503):
            _cool[0] = time.time() + 60
            print("wikidata", e.code, params.get("action"), "- pause 60 s", flush=True)
            raise WikidataBusy("wikidata busy")
        raise


def _claim_ids(ent, prop):
    out = []
    for c in ent.get("claims", {}).get(prop, []):
        v = (c.get("mainsnak", {}).get("datavalue") or {}).get("value")
        if isinstance(v, dict) and v.get("id"):
            out.append(v["id"])
    return out


def _claim_str(ent, prop):
    for c in ent.get("claims", {}).get(prop, []):
        v = (c.get("mainsnak", {}).get("datavalue") or {}).get("value")
        if isinstance(v, str):
            return v
    return ""


LANG_Q = {"Q1860": "en", "Q7737": "ru", "Q150": "fr", "Q188": "de", "Q652": "it", "Q1321": "es", "Q5287": "ja", "Q9176": "ko",
          "Q7850": "zh", "Q9192": "zh", "Q9186": "zh", "Q727694": "zh", "Q1568": "hi", "Q256": "tr", "Q809": "pl", "Q8798": "uk",
          "Q9056": "cs", "Q9027": "sv", "Q9035": "da", "Q9043": "no", "Q25167": "no", "Q1412": "fi", "Q7411": "nl", "Q5146": "pt",
          "Q9168": "fa", "Q13955": "ar", "Q9217": "th", "Q9288": "he"}
LANG_EN = {"English": "en", "Russian": "ru", "French": "fr", "German": "de", "Italian": "it", "Spanish": "es", "Japanese": "ja",
           "Korean": "ko", "Chinese": "zh", "Hindi": "hi", "Turkish": "tr", "Polish": "pl", "Ukrainian": "uk", "Czech": "cs",
           "Swedish": "sv", "Danish": "da", "Norwegian": "no", "Finnish": "fi", "Dutch": "nl", "Portuguese": "pt"}


def _original(ent):
    """(the film's own language, its title in that language) from Wikidata P364 / P1476."""
    langs = [LANG_Q[q] for q in _claim_ids(ent, "P364") if q in LANG_Q]
    for c in ent.get("claims", {}).get("P1476", []):
        v = (c.get("mainsnak", {}).get("datavalue") or {}).get("value")
        if isinstance(v, dict) and v.get("text"):
            lg = (v.get("language") or "").split("-")[0]
            if not langs or lg == langs[0]:
                return langs[0] if langs else (lg if lg in LANG_Q.values() else None), v["text"]
    return langs[0] if langs else None, None


def _year(ent):
    for prop in ("P577", "P580"):
        for c in ent.get("claims", {}).get(prop, []):
            v = (c.get("mainsnak", {}).get("datavalue") or {}).get("value")
            if isinstance(v, dict) and v.get("time"):
                m = re.match(r"[+-](\d{4})", v["time"])
                if m:
                    return int(m.group(1))
    return None


def _label(ent):
    lb = ent.get("labels", {})
    return (lb.get("ru") or lb.get("en") or {}).get("value", "")


def _labels(ids):
    ids = list(dict.fromkeys(ids))[:50]
    if not ids:
        return {}
    r = _wd(action="wbgetentities", ids="|".join(ids), props="labels", languages="ru|en")
    return {k: _label(v) for k, v in (r.get("entities") or {}).items()}


def poster(imdb):
    if not imdb:
        return ""
    try:
        r = http_json(f"https://v3.sg.media-imdb.com/suggestion/t/{imdb}.json", headers=HDR, timeout=8)
        for d in r.get("d") or []:
            if d.get("id") == imdb and d.get("i"):
                return d["i"]["imageUrl"]
    except Exception:
        pass
    return ""


def _small(url, w=180):
    return re.sub(r"\._V1_.*\.jpg$", f"._V1_QL75_UX{w}_.jpg", url) if url else url


def _first(desc, words):
    pos = [desc.find(w) for w in words if w in desc]
    return min(pos) if pos else 10 ** 6


def _kind_of(desc):
    """'американский сериал …, основанный на романах' -> series (the first type word wins)."""
    f, sr, sk = _first(desc, FILM_WORDS), _first(desc, SERIES_WORDS), _first(desc, SKIP_WORDS)
    best = min(f, sr)
    if best == 10 ** 6 or sk < best:
        return None
    return "series" if sr <= f else "film"


def _search_ids(q, want):
    r = _wd(action="wbsearchentities", search=q, language="ru", uselang="ru", type="item", limit=20)
    ids = []
    for x in r.get("search") or []:
        desc = (x.get("description") or "").lower()
        if _kind_of(desc) == want:
            ids.append(x["id"])
    return ids


def _shape(ents, want, with_desc=False):
    people = []
    for e in ents:
        people += _claim_ids(e, "P57")[:2] + _claim_ids(e, "P136")[:3]
    names = _labels(people)
    imdbs = [_claim_str(e, "P345") for e in ents]
    with ThreadPoolExecutor(8) as ex:
        posters = list(ex.map(poster, imdbs))
    out = []
    for e, img, imdb in zip(ents, posters, imdbs):
        genres = [names.get(g, "") for g in _claim_ids(e, "P136")[:3]]
        genres = [re.sub(r"^(фильм|телесериал)[- ]", "", g) for g in genres if g]
        d = {"id": e["id"], "russian": _label(e), "name": (e.get("labels", {}).get("en") or {}).get("value", ""),
             "year": _year(e), "kind": "Фильм" if want == "film" else "Сериал", "cat": want,
             "genres": genres, "director": ", ".join(n for n in (names.get(x) for x in _claim_ids(e, "P57")[:2]) if n),
             "poster": img, "thumb": _small(img), "imdb": imdb, "studio": "", "score": None, "episodes": 0}
        for c in e.get("claims", {}).get("P2047", []):
            v = (c.get("mainsnak", {}).get("datavalue") or {}).get("value")
            if isinstance(v, dict) and v.get("amount"):
                m = float(v["amount"])
                d["runtime"] = int(m / 60 if "Q11574" in (v.get("unit") or "") else m)   # seconds or minutes
                break
        if want == "series":
            for prop, key in (("P1113", "episodes"), ("P2437", "seasons")):
                for c in e.get("claims", {}).get(prop, []):
                    v = (c.get("mainsnak", {}).get("datavalue") or {}).get("value")
                    if isinstance(v, dict) and v.get("amount"):
                        d[key] = int(float(v["amount"]))
        if with_desc:
            t = (e.get("descriptions", {}).get("ru") or {}).get("value", "")
            d["description"] = t[:1].upper() + t[1:]
            d["url"] = f"https://www.imdb.com/title/{imdb}/" if imdb else f"https://www.wikidata.org/wiki/{e['id']}"
        out.append(d)
    return out


IMDB_TYPES = {"film": ("movie", "tvMovie"), "series": ("tvSeries", "tvMiniSeries")}


def suggest(q, want="film", limit=8):
    """Fast hints from IMDb suggestions (understands Russian queries; titles come in English)."""
    q = re.sub(r"\s+", " ", q).strip()
    if len(q) < 2:
        return []
    key = want + ":" + q.lower()
    if key in _cache:
        return _cache[key]
    tries = [q]
    if re.fullmatch(r"[A-Za-z\[\];',.` ]+", q):
        tries.append(q.translate(SWAP))
    if len(q) > 5:
        tries.append(q[: max(4, int(len(q) * 0.75))])
    res, seen = [], set()
    for t in tries:
        try:
            r = http_json("https://v3.sg.media-imdb.com/suggestion/x/" + urllib.parse.quote(t) + ".json",
                          headers=HDR, timeout=10)
        except Exception:
            continue
        for d in r.get("d") or []:
            if d.get("qid") not in IMDB_TYPES[want] or d["id"] in seen:
                continue
            seen.add(d["id"])
            img = (d.get("i") or {}).get("imageUrl", "")
            res.append({"id": d["id"], "imdb": d["id"], "russian": d.get("l"), "name": d.get("l") or "", "year": d.get("y"),
                        "kind": "Фильм" if want == "film" else ("Мини-сериал" if d["qid"] == "tvMiniSeries" else "Сериал"),
                        "cat": want, "genres": [], "director": "", "stars": d.get("s", ""),
                        "poster": img, "thumb": _small(img), "score": None, "episodes": 0, "rank": d.get("rank")})
        if len(res) >= limit:
            break
    res = add_russian(res[:limit])
    if all(RU.get(x["id"]) or x["id"] in _ru_miss for x in res):    # Wikidata busy: Russian names are asked again next time
        _cache[key] = res
    return res


def _qid_by_imdb(imdb):
    r = _wd(action="query", list="search", srsearch=f"haswbstatement:P345={imdb}", srlimit=1)
    hits = (r.get("query") or {}).get("search") or []
    return hits[0]["title"] if hits else None


def _tvmaze(imdb):
    try:
        s = http_json(f"https://api.tvmaze.com/lookup/shows?imdb={imdb}", headers=HDR, timeout=10)
        seasons = http_json(f"https://api.tvmaze.com/shows/{s['id']}/seasons", headers=HDR, timeout=10)
        eps = []
        try:
            for e in http_json(f"https://api.tvmaze.com/shows/{s['id']}/episodes", headers=HDR, timeout=10):
                if e.get("season") and e.get("number"):
                    eps.append({"s": e["season"], "e": e["number"], "name": e.get("name") or "", "date": e.get("airdate") or ""})
        except Exception:
            pass
        return {"eps": eps, "runtime": s.get("averageRuntime") or s.get("runtime"),
                "olang": LANG_EN.get(s.get("language") or ""), "status": s.get("status"), "rating": (s.get("rating") or {}).get("average"),
                "genres_en": s.get("genres") or [], "network": ((s.get("network") or s.get("webChannel") or {}).get("name")),
                "seasons": len(seasons), "episodes": sum(x.get("episodeOrder") or 0 for x in seasons),
                "summary": re.sub(r"<[^>]+>", "", s.get("summary") or "")}
    except Exception:
        return {}


STATUS_RU = {"Running": "Выходит", "Ended": "Завершён", "To Be Determined": "Неизвестно", "In Development": "В производстве"}


def details(tid, want, hint=None):
    """tid = IMDb id (tt…) or Wikidata id (Q…). hint = the dropdown item (title, year, poster)."""
    hint = hint or {}
    imdb = tid if tid.startswith("tt") else ""
    tv = _tvmaze(imdb) if (imdb and want == "series") else {}
    try:
        qid = _qid_by_imdb(imdb) if imdb else tid
    except Exception:
        qid = None
    e = None
    if qid:
        try:
            r = _wd(action="wbgetentities", ids=qid, props="labels|claims|descriptions", languages="ru|en")
            e = (r.get("entities") or {}).get(qid)
        except Exception:
            e = None
    if not e:          # Wikidata busy / unknown: show what IMDb + TVmaze gave
        d = dict(hint, id=tid, imdb=imdb, related=[], url=f"https://www.imdb.com/title/{imdb}/" if imdb else "")
        d.setdefault("cat", want)
        if tv:
            d.update(eps=tv["eps"], runtime=tv["runtime"], olang=tv["olang"])
            d.update(genres=tv["genres_en"], score=tv["rating"], status=STATUS_RU.get(tv["status"], tv["status"]),
                     seasons=tv["seasons"], episodes=tv["episodes"], description=tv["summary"], studio=tv["network"] or "")
        return d
    d = _shape([e], want, with_desc=True)[0]
    d["id"] = tid
    d["imdb"] = d.get("imdb") or imdb
    d["olang"], d["otitle"] = _original(e)
    d["olang"] = d["olang"] or tv.get("olang")
    if not d.get("poster") and hint.get("poster"):
        d["poster"], d["thumb"] = hint["poster"], hint.get("thumb")
    if tv:
        d.update(score=tv["rating"], status=STATUS_RU.get(tv["status"], tv["status"]), studio=tv["network"] or "",
                 eps=tv["eps"])
        d["runtime"] = tv["runtime"] or d.get("runtime")
        d["seasons"] = d.get("seasons") or tv["seasons"]
        d["episodes"] = d.get("episodes") or tv["episodes"]
        if len(d.get("description") or "") < 60 and tv["summary"]:
            d["description"] = (d.get("description") + "\n\n" if d.get("description") else "") + tv["summary"]
    # related: what it follows / is followed by, its series/franchise siblings
    rel = {}
    for prop, text in (("P155", "Предыстория"), ("P156", "Продолжение"), ("P4969", "Спин-офф"),
                       ("P144", "Основано на")):
        for i in _claim_ids(e, prop)[:4]:
            rel[i] = text
    d["related"] = []
    if rel:
        try:
            rr = _wd(action="wbgetentities", ids="|".join(rel), props="labels|claims|descriptions",
                     languages="ru|en")
            for i, text in rel.items():
                x = (rr.get("entities") or {}).get(i)
                if not x:
                    continue
                desc = ((x.get("descriptions", {}).get("ru") or {}).get("value", "")).lower()
                cat = _kind_of(desc)
                if not cat:            # a novel, comic, game… — nothing to watch
                    continue
                img = poster(_claim_str(x, "P345"))
                rid = _claim_str(x, "P345") or i
                d["related"].append({"id": rid, "russian": _label(x), "year": _year(x), "rel": text, "cat": cat,
                                     "kind": "Сериал" if cat == "series" else "Фильм", "thumb": _small(img),
                                     "current": False, "minor": False, "season": None})
        except Exception:
            pass
    return d


# ---------------------------------------------------------------- Russian titles by IMDb id (Wikidata, cached on disk)
RU_FILE = Path(os.environ.get("VD_DATA") or Path(__file__).resolve().parent) / "ru_titles.json"
try:
    RU = json.loads(RU_FILE.read_text(encoding="utf-8"))
except Exception:
    RU = {}
_ru_lock = threading.Lock()
# made in the USSR / Russia (Wikidata "country of origin" P495, or Russian original language P364) -> 1, else 0
CC_FILE = RU_FILE.with_name("ru_country.json")
try:
    CC = json.loads(CC_FILE.read_text(encoding="utf-8"))
except Exception:
    CC = {}
OURS = {"Q15180", "Q159", "Q2184", "Q34266"}      # USSR, Russia, RSFSR, Russian Empire


def _claim_ids(ent, prop):
    return [((c.get("mainsnak", {}).get("datavalue") or {}).get("value") or {}).get("id")
            for c in ent.get("claims", {}).get(prop, [])]


def _wd_gz(params, timeout=8):
    params.update(format="json")
    if time.time() < _cool[0]:
        raise WikidataBusy("wikidata busy")
    req = urllib.request.Request(WD + "?" + urllib.parse.urlencode(params),
                                 headers={**HDR, "Accept-Encoding": "gzip"})
    with _lock:
        wait = 0.35 - (time.time() - _last[0])
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.time()
    try:
        r = urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        if e.code in (429, 503):
            _cool[0] = time.time() + 60
            print("wikidata", e.code, "- pause 60 s", flush=True)
        raise
    with r:
        b = r.read()
        if r.headers.get("Content-Encoding") == "gzip":
            b = gzip.decompress(b)
    return json.loads(b)


_ru_miss = {}


def ru_titles(imdb_ids, timeout=8):
    """{imdb: russian title} — "" when Wikidata has no Russian label. Unknown ids are looked up in batches."""
    now = time.time()
    need = [i for i in dict.fromkeys(imdb_ids) if i and i.startswith("tt") and (not RU.get(i) or i not in CC)
            and now - _ru_miss.get(i, 0) > 86400]
    t0 = time.time()
    for k in range(0, len(need), 20):
        if time.time() - t0 > timeout:
            break
        chunk = need[k:k + 20]
        try:
            s = _wd_gz({"action": "query", "list": "search", "srlimit": 50, "srprop": "",
                        "srsearch": "haswbstatement:" + "|".join("P345=" + i for i in chunk)}, timeout)
            qids = [x["title"] for x in (s.get("query") or {}).get("search") or []]
            found = {}
            if qids:
                r = _wd_gz({"action": "wbgetentities", "ids": "|".join(qids[:50]), "props": "labels|claims",
                            "languages": "ru"}, timeout)
                for e in (r.get("entities") or {}).values():
                    label = ((e.get("labels") or {}).get("ru") or {}).get("value", "")
                    imdb = _claim_str(e, "P345")
                    if imdb in chunk:
                        if label:
                            found[imdb] = label
                        made = set(_claim_ids(e, "P495"))
                        CC[imdb] = int(bool(OURS & made) if made else "Q7737" in _claim_ids(e, "P364"))
            with _ru_lock:
                RU.update(found)
                for i in chunk:
                    if i not in found:
                        _ru_miss[i] = now       # no Russian label (or not found this time): ask again tomorrow
        except Exception as e:
            print("ru_titles", str(e)[:100], flush=True)
            break
    if need:
        with _ru_lock:
            try:
                tmp = RU_FILE.with_suffix(".tmp")
                tmp.write_text(json.dumps(RU, ensure_ascii=False), encoding="utf-8")
                tmp.replace(RU_FILE)
                tmp = CC_FILE.with_suffix(".tmp")
                tmp.write_text(json.dumps(CC), encoding="utf-8")
                tmp.replace(CC_FILE)
            except Exception:
                pass
    return {i: RU.get(i, "") for i in imdb_ids}


def add_russian(items):
    """Put the Russian title first, keep the original as name."""
    ru = ru_titles([x.get("imdb") or x.get("id") for x in items])
    for x in items:
        r = ru.get(x.get("imdb") or x.get("id"))
        c = CC.get(x.get("imdb") or x.get("id"))
        x["ours"] = None if c is None else bool(c)    # made in the USSR/Russia (None: not known yet)
        if r and r != x.get("russian"):
            x["name"] = x.get("name") or x.get("russian")
            x["russian"] = r
    return items
