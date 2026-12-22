"""«Новинки» tab: ongoing / popular / new lists for anime, series, films and manga.

Every item: id, russian, name, year, kind, cat, genres, director, score, thumb, rank (popularity order).
"""
import datetime
import os
import json
import re
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import catalog
import manga
import movies
from providers import http_json

_cache, _lock = {}, threading.Lock()
TTL = 3600


def cached(key, fn, full=lambda v: True):
    """Keep a list for TTL; an empty or half-done one (no network at the start) only for a minute."""
    with _lock:
        hit = _cache.get(key)
        if hit and time.time() - hit[0] < (TTL if hit[2] else 60):
            return hit[1]
    val = fn()
    with _lock:
        _cache[key] = (time.time(), val, bool(val) and full(val))
    return val


# ---------------------------------------------------------------- anime (Shikimori)
def anime(lst, adult=False, page=1):
    year = datetime.date.today().year
    lst, _, kind = lst.partition("-")          # "popular-movie": only films
    kinds = {"tv": "tv,ona", "movie": "movie", "ova": "ova,special"}.get(kind)
    args = {"ongoing": 'status: "ongoing", order: popularity',
            "popular": "order: popularity",
            "new": f'season: "{year - 1}_{year}", status: "released,ongoing", order: aired_on',
            "top": "order: ranked"}[lst]
    if kinds:
        args += f', kind: "{kinds}"'
    cens = "false" if adult else "true"
    q = f'{{ animes({args}, limit: 40, page: {page}, censored: {cens}) {{ {catalog.FIELDS} }} }}'
    r = catalog._gql(q)
    items = [catalog._shape(a) for a in (r.get("data") or {}).get("animes") or []]
    for i, a in enumerate(items):
        a["rank"], a["cat"] = i, "anime"
    return items


# ---------------------------------------------------------------- manga (MangaDex)
def manga_list(lst, page=1):
    p = [("limit", 40), ("offset", (page - 1) * 40), ("includes[]", "cover_art"), ("includes[]", "author"),
         ("hasAvailableChapters", "true")] + [("contentRating[]", c) for c in manga._ratings(False)]
    lst, _, kind = lst.partition("-")          # "popular-ko": only Korean ones
    if kind:
        p += [("originalLanguage[]", x) for x in ([kind, "zh-hk"] if kind == "zh" else [kind])]
    if lst == "ongoing":
        p += [("status[]", "ongoing"), ("order[followedCount]", "desc")]
    elif lst == "popular":
        p += [("order[followedCount]", "desc")]
    elif lst == "new":
        p += [("order[latestUploadedChapter]", "desc")]
    elif lst == "top":
        p += [("order[rating]", "desc")]
    data = manga._get("/manga", p).get("data") or []
    items = [manga._shape(m) for m in data]
    try:
        st = manga._get("/statistics/manga", [("manga[]", m["mdid"]) for m in items]).get("statistics") or {}
        for m in items:
            s = st.get(m["mdid"]) or {}
            m["score"] = round((s.get("rating") or {}).get("bayesian") or 0, 2) or None
            m["follows"] = s.get("follows")
    except Exception:
        pass
    manga.md_covers(items)
    for i, m in enumerate(items):
        m["rank"] = i
    return items


# ---------------------------------------------------------------- films / series (Wikidata SPARQL + TVmaze)
def _tvmaze_ongoing():
    """Series that air new episodes this week, most watched (TVmaze weight) first."""
    shows = {}
    today = datetime.date.today()
    for k in range(7):
        day = (today - datetime.timedelta(days=k)).isoformat()
        for path in (f"/schedule/web?date={day}", f"/schedule?country=US&date={day}"):
            try:
                for ep in http_json("https://api.tvmaze.com" + path, headers=movies.HDR, timeout=15):
                    s = ep.get("show") or (ep.get("_embedded") or {}).get("show")
                    if s and s.get("externals", {}).get("imdb"):
                        shows[s["id"]] = s
            except Exception:
                pass
    lst = sorted(shows.values(), key=lambda s: -(s.get("weight") or 0))[:40]
    items = []
    for i, s in enumerate(lst):
        items.append({"id": s["externals"]["imdb"], "imdb": s["externals"]["imdb"], "russian": s["name"],
                      "name": s["name"], "year": int(s["premiered"][:4]) if s.get("premiered") else None,
                      "kind": "Сериал", "cat": "series", "genres": [GENRES_RU.get(g, g) for g in s.get("genres") or []], "director": "",
                      "score": (s.get("rating") or {}).get("average"), "rank": i,
                      "studio": ((s.get("network") or s.get("webChannel") or {}).get("name") or ""),
                      "thumb": ((s.get("image") or {}).get("medium") or ""), "poster": ((s.get("image") or {}).get("original") or "")})
    return items


def _add_posters(items):
    need = [x for x in items if not x.get("thumb")]
    with ThreadPoolExecutor(8) as ex:
        for x, img in zip(need, ex.map(lambda x: movies.poster(x["imdb"]), need)):
            x["poster"], x["thumb"] = img, movies._small(img)
    return items


ITUNES = "https://itunes.apple.com/us/rss/{feed}/limit={n}/json"


def _imdb_for(title, year, want):
    """IMDb id + poster for a chart title (IMDb suggestions, no key)."""
    t = re.sub(r",? (Season|Series) \d+.*$|\s*\(\d{4}\)$", "", title).strip()
    try:
        r = http_json("https://v3.sg.media-imdb.com/suggestion/x/" + urllib.parse.quote(t) + ".json",
                      headers=movies.HDR, timeout=10)
    except Exception:
        return None
    for d in r.get("d") or []:
        if d.get("qid") in movies.IMDB_TYPES[want] and (not year or not d.get("y") or abs(d["y"] - year) <= 1
                                                        or want == "series"):
            return d
    return None


def _itunes(feed, want, n=100):
    r = http_json(ITUNES.format(feed=feed, n=n), headers=movies.HDR, timeout=20)
    rows = []
    for e in (r.get("feed") or {}).get("entry") or []:
        title = e["im:name"]["label"]
        date = (e.get("im:releaseDate") or {}).get("label", "")[:10]
        rows.append({"title": title, "date": date, "year": int(date[:4]) if date[:4].isdigit() else None,
                     "director": (e.get("im:artist") or {}).get("label", "") if want == "film" else "",
                     "genre": (e.get("category") or {}).get("attributes", {}).get("label", ""),
                     "img": e["im:image"][-1]["label"].replace("170x170", "400x600") if e.get("im:image") else ""})
    with ThreadPoolExecutor(8) as ex:
        hits = list(ex.map(lambda x: _imdb_for(x["title"], x["year"], want), rows))
    items, seen = [], set()
    for x, d in zip(rows, hits):
        if not d or d["id"] in seen:
            continue
        seen.add(d["id"])
        img = (d.get("i") or {}).get("imageUrl", "")
        items.append({"id": d["id"], "imdb": d["id"], "russian": d.get("l") or x["title"], "name": x["title"],
                      "year": d.get("y") or x["year"], "date": x["date"], "kind": "Фильм" if want == "film" else "Сериал",
                      "cat": want, "genres": [GENRES_RU.get(x["genre"], x["genre"])] if x["genre"] else [],
                      "director": x["director"], "stars": d.get("s", ""), "score": None, "rank": len(items),
                      "thumb": movies._small(img) if img else x["img"], "poster": img or x["img"]})
    return items


GENRES_RU = {"Drama": "Драма", "Comedy": "Комедия", "Action & Adventure": "Боевик / приключения", "Horror": "Ужасы",
             "Thriller": "Триллер", "Sci-Fi & Fantasy": "Фантастика / фэнтези", "Kids & Family": "Детское / семейное",
             "Romance": "Мелодрама", "Documentary": "Документальное", "Music Documentaries": "Музыкальное",
             "Independent": "Независимое кино", "Anime": "Аниме", "Classics": "Классика", "Western": "Вестерн",
             "Musicals": "Мюзикл", "Sports": "Спорт", "Foreign": "Зарубежное", "Concert Films": "Концерты",
             "Holiday": "Праздничное", "Animation": "Мультфильм", "Reality TV": "Реалити", "Nonfiction": "Документальное",
             "Kids": "Детское", "Mystery": "Детектив", "Crime": "Криминал", "Action": "Боевик", "Science-Fiction": "Фантастика",
             "Fantasy": "Фэнтези", "Family": "Семейное", "Adventure": "Приключения", "Children": "Детское",
             "History": "История", "Medical": "Медицина", "Legal": "Юридическое", "Supernatural": "Мистика", "War": "Военное",
             "Music": "Музыка", "Food": "Кулинария", "Travel": "Путешествия", "Espionage": "Шпионское", "Nature": "Природа"}


def _tv_rated(min_weight=80):
    """Ongoing series sorted by rating (TVmaze)."""
    xs = [x for x in _tvmaze_ongoing() if x.get("score")]
    xs.sort(key=lambda x: -x["score"])
    for i, x in enumerate(xs):
        x["rank"] = i
    return xs


# «Наши»: the best known Soviet / Russian films and series (Wikidata, most Wikipedia articles first)


def _ours(cat):
    f = movies.RU_FILE.with_name(f"ours_{cat}.json")
    old = None
    ship = [Path(d) / f"ours_{cat}.json" for d in (os.environ.get("VD_WEB"), Path(__file__).resolve().parent) if d]
    for src in [f] + ship:    # refreshed copy, else the one shipped
        try:
            old = json.loads(src.read_text(encoding="utf-8"))
            break
        except Exception:
            pass
    if old and time.time() - old["t"] < 30 * 86400:
        with movies._ru_lock:
            for x in old["items"]:
                movies.CC[x["imdb"]] = 1
        return old["items"]
    kind = "Q11424" if cat == "film" else "Q5398426"
    ents = {}
    try:
        for country in ("Q15180", "Q159"):               # USSR, Russia: most linked first
            for off in (0, 50, 100, 150):
                r = movies._wd_gz({"action": "query", "list": "search", "srlimit": 50, "sroffset": off, "srprop": "",
                                   "srsort": "incoming_links_desc",
                                   "srsearch": f"haswbstatement:P31={kind} haswbstatement:P495={country} haswbstatement:P345"}, 20)
                qids = [x["title"] for x in (r.get("query") or {}).get("search") or []]
                if not qids:
                    break
                e = movies._wd_gz({"action": "wbgetentities", "ids": "|".join(qids), "props": "labels|claims|sitelinks",
                                   "languages": "ru|en"}, 20)
                ents.update(e.get("entities") or {})
                time.sleep(1.5)
    except Exception:
        if old:
            return old["items"]
        raise
    items, seen = [], set()
    for e in sorted(ents.values(), key=lambda e: -len(e.get("sitelinks") or {})):
        i = movies._claim_str(e, "P345")
        if i in seen or not i.startswith("tt"):
            continue
        seen.add(i)
        lab = lambda l: ((e.get("labels") or {}).get(l) or {}).get("value", "")
        ru = re.sub(r"\s*\([^)]*\)$", "", lab("ru") or lab("en"))
        y = movies._year(e)
        items.append({"id": i, "imdb": i, "russian": ru, "name": lab("en") or ru, "year": y, "cat": cat, "ours": True,
                      "kind": "Фильм" if cat == "film" else "Сериал", "genres": [], "director": "", "score": None,
                      "rank": len(items)})
        if len(items) >= 80:
            break

    def pic(x):                                   # poster from IMDb suggestions (the id as the query)
        try:
            d = http_json("https://v3.sg.media-imdb.com/suggestion/x/" + x["imdb"] + ".json", headers=movies.HDR, timeout=10)
            img = ((d.get("d") or [{}])[0].get("i") or {}).get("imageUrl", "")
            x["poster"], x["thumb"] = img, movies._small(img)
        except Exception:
            x["poster"] = x["thumb"] = ""
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(pic, items))
    with movies._ru_lock:
        for x in items:
            movies.CC[x["imdb"]] = 1
    try:
        f.write_text(json.dumps({"t": time.time(), "items": items}, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass
    return items


def video_list(cat, lst):
    if lst == "ours":
        return _ours(cat)
    if cat == "series":
        if lst == "ongoing":
            return _tvmaze_ongoing()
        if lst == "popular":
            return _itunes("toptvseasons", "series")
        if lst == "new":
            year = datetime.date.today().year
            return [x for x in _tvmaze_ongoing() if x.get("year") and x["year"] >= year - 1]
        return _tv_rated()
    # films: iTunes charts (what people buy/rent now)
    items = _itunes("topmovies", "film", 200 if lst == "new" else 100)
    if lst == "new":
        cutoff = (datetime.date.today() - datetime.timedelta(days=365)).isoformat()
        items = [x for x in items if x.get("date", "") >= cutoff]
        items.sort(key=lambda x: x.get("date", ""), reverse=True)
        for i, x in enumerate(items):
            x["rank"] = i
    return items


class Pending(Exception):
    pass


def start_prefetch():
    """Warm up the film/series lists in the background so the tab opens instantly."""
    def warm():
        for cat, lst in (("series", "ongoing"), ("film", "popular"), ("film", "new"), ("series", "popular")):
            try:
                get(cat, lst)
            except Exception as e:
                print("fresh warm", cat, lst, str(e)[:100], flush=True)
    threading.Thread(target=warm, daemon=True).start()


def get(cat, lst, adult=False):
    key = f"{cat}:{lst}:{int(adult)}"
    if cat == "anime":
        return cached(key, lambda: anime(lst, adult))
    if cat == "manga":
        return cached(key, lambda: manga_list(lst))
    if cat == "film" and lst == "ongoing":
        lst = "new"
    return cached(f"{cat}:{lst}", lambda: movies.add_russian(video_list(cat, lst)),
                  lambda v: any(x.get("ours") is not None for x in v))   # Wikidata answered (Russian titles, country)
