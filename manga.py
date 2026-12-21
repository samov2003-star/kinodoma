"""Manga from two open APIs:
  • MangaLib (api.lib.social) — Russian translations, most complete for licensed hits;
    pages come from its own "download" image server, which needs no referer.
  • MangaDex (api.mangadex.org) — many languages; pages of licensed titles are often removed there.
Ids carry the source: "lib:4464--jujutsu-kaisen", "md:<uuid>".
"""
import re
import threading
import time
import urllib.parse

from providers import http_json

API = "https://api.mangadex.org"
COVERS = "https://uploads.mangadex.org/covers"
HDR = {"User-Agent": "VideoDownloader-personal/1.0"}
STATUS = {"ongoing": "Выходит", "completed": "Завершена", "hiatus": "Перерыв", "cancelled": "Брошена"}
LANGS = {"ru": "Русский", "en": "English", "uk": "Українська", "ja": "日本語", "es-la": "Español", "pt-br": "Português",
         "fr": "Français", "de": "Deutsch", "pl": "Polski", "it": "Italiano", "id": "Bahasa", "vi": "Tiếng Việt"}
TAGS_RU = {"Action": "Экшен", "Adventure": "Приключения", "Comedy": "Комедия", "Drama": "Драма", "Fantasy": "Фэнтези",
           "Horror": "Ужасы", "Mystery": "Детектив", "Psychological": "Психология", "Romance": "Романтика",
           "Sci-Fi": "Фантастика", "Slice of Life": "Повседневность", "Sports": "Спорт", "Thriller": "Триллер",
           "Tragedy": "Трагедия", "Historical": "История", "Isekai": "Исекай", "Mecha": "Меха", "Isekai ": "Исекай",
           "Supernatural": "Сверхъестественное", "Martial Arts": "Боевые искусства", "School Life": "Школа",
           "Magic": "Магия", "Military": "Военное", "Music": "Музыка", "Medical": "Медицина", "Crime": "Криминал",
           "Philosophical": "Философия", "Superhero": "Супергерои", "Survival": "Выживание", "Monsters": "Монстры",
           "Demons": "Демоны", "Vampires": "Вампиры", "Zombies": "Зомби", "Time Travel": "Путешествия во времени",
           "Post-Apocalyptic": "Постапокалипсис", "Cooking": "Кулинария", "Video Games": "Видеоигры",
           "Shounen": "Сёнен", "Seinen": "Сэйнэн", "Shoujo": "Сёдзё", "Josei": "Дзёсэй",
           "Long Strip": "Вебтун (лента)", "Web Comic": "Веб-комикс", "Full Color": "Цветная", "Oneshot": "Ваншот"}
REL_RU = {"sequel": "Продолжение", "prequel": "Предыстория", "side_story": "Побочная история",
          "spin_off": "Спин-офф", "main_story": "Основная история", "adapted_from": "Оригинал",
          "alternate_story": "Альтернатива", "colored": "Цветная версия", "doujinshi": "Додзинси",
          "same_franchise": "Та же франшиза", "shared_universe": "Общая вселенная", "serialization": "Сериализация",
          "preserialization": "До сериализации", "based_on": "Основано на", "monochrome": "Ч/б версия"}
_lock, _last = threading.Lock(), [0.0]


def _get(path, params=None):
    with _lock:                         # MangaDex: up to ~5 requests/second
        wait = 0.22 - (time.time() - _last[0])
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.time()
    q = urllib.parse.urlencode(params or [], doseq=True)
    return http_json(f"{API}{path}" + (f"?{q}" if q else ""), headers=HDR)


def _ratings(adult):
    # "erotica" on MangaDex covers seinen like Berserk; "pornographic" is never requested
    return ["safe", "suggestive", "erotica"]


def _title(attr):
    for a in attr.get("altTitles") or []:
        if "ru" in a:
            return a["ru"]
    t = attr.get("title") or {}
    return t.get("en") or t.get("ja-ro") or next(iter(t.values()), "")


def _orig(attr):
    t = attr.get("title") or {}
    return t.get("en") or t.get("ja-ro") or next(iter(t.values()), "")


def _shape(m):
    a = m["attributes"]
    cover, authors = "", []
    for r in m.get("relationships") or []:
        if r["type"] == "cover_art" and r.get("attributes"):
            cover = f"{COVERS}/{m['id']}/{r['attributes']['fileName']}"
        elif r["type"] in ("author", "artist") and r.get("attributes"):
            n = r["attributes"].get("name")
            if n and n not in authors:
                authors.append(n)
    tags = [t["attributes"]["name"].get("en", "") for t in a.get("tags") or []
            if t["attributes"].get("group") in ("genre", "theme", "format")]
    langs = a.get("availableTranslatedLanguages") or []
    return {"id": "md:" + m["id"], "mdid": m["id"], "src": "md", "russian": _title(a), "name": _orig(a), "year": a.get("year"),
            "kind": "Манга" if a.get("originalLanguage") == "ja" else
                    "Манхва" if a.get("originalLanguage") == "ko" else
                    "Маньхуа" if a.get("originalLanguage") in ("zh", "zh-hk") else "Комикс",
            "cat": "manga", "status": STATUS.get(a.get("status"), a.get("status")),
            "genres": [TAGS_RU.get(t, t) for t in tags][:5], "director": ", ".join(authors[:2]),
            "thumb": cover + ".256.jpg" if cover else "", "poster": cover + ".512.jpg" if cover else "",
            "langs": langs, "has_ru": "ru" in langs, "adult": a.get("contentRating") in ("erotica", "pornographic"),
            "score": None, "episodes": 0, "studio": "",
            "lastChapter": a.get("lastChapter"),
            "mal": (a.get("links") or {}).get("mal"), "al": (a.get("links") or {}).get("al")}


def md_covers(items):
    """MangaDex covers sit behind a browser check, so take posters (and Russian titles) from
    Shikimori by the MAL id MangaDex lists, or from AniList; no cover -> no picture."""
    items = [x for x in items if x.get("src") == "md" or "uploads.mangadex.org" in (x.get("thumb") or "")]
    if not items:
        return
    sh, al = {}, {}
    mal = list(dict.fromkeys(str(x["mal"]) for x in items if str(x.get("mal") or "").isdigit()))
    if mal:
        try:
            import catalog
            r = catalog._gql('{ mangas(ids: "%s", limit: 50, censored: false) { id russian poster { mainUrl previewUrl } } }'
                             % ",".join(mal[:50]))
            sh = {str(a["id"]): a for a in (r.get("data") or {}).get("mangas") or []}
        except Exception:
            pass
    left = list(dict.fromkeys(int(x["al"]) for x in items if str(x.get("al") or "").isdigit()
                              and not (sh.get(str(x.get("mal"))) or {}).get("poster")))
    if left:
        try:
            q = "query($ids:[Int]){Page(perPage:50){media(id_in:$ids,type:MANGA){id coverImage{large medium}}}}"
            r = http_json("https://graphql.anilist.co", js={"query": q, "variables": {"ids": left[:50]}},
                          headers={**HDR, "Accept": "application/json"}, timeout=10)
            al = {str(m["id"]): m["coverImage"] for m in ((r.get("data") or {}).get("Page") or {}).get("media") or []}
        except Exception:
            pass
    for x in items:
        a = sh.get(str(x.get("mal"))) or {}
        if a.get("poster"):
            x["thumb"] = a["poster"].get("previewUrl") or a["poster"]["mainUrl"]
            x["poster"] = a["poster"]["mainUrl"]
        elif al.get(str(x.get("al"))):
            c = al[str(x["al"])]
            x["thumb"], x["poster"] = c.get("medium") or c.get("large"), c.get("large") or c.get("medium")
        else:
            x["thumb"] = x["poster"] = ""
        if a.get("russian") and not re.search(r"[а-яё]", x.get("russian") or "", re.I):
            x["russian"] = a["russian"]


def md_suggest(q, adult=False, limit=8):
    q = re.sub(r"\s+", " ", q).strip()
    if len(q) < 2:
        return []
    from catalog import SWAP
    tries = [q]
    if re.fullmatch(r"[A-Za-z\[\];',.` ]+", q):
        tries.append(q.translate(SWAP))
    res, seen = [], set()
    for t in tries:
        r = _get("/manga", [("title", t), ("limit", limit), ("includes[]", "cover_art"), ("includes[]", "author"),
                            ("includes[]", "artist"), ("order[relevance]", "desc")] +
                 [("contentRating[]", c) for c in _ratings(adult)])
        for m in r.get("data") or []:
            if m["id"] not in seen:
                seen.add(m["id"])
                res.append(_shape(m))
        if len(res) >= limit:
            break
    return res[:limit]


def md_details(mid, adult=True):
    r = _get(f"/manga/{mid}", [("includes[]", "cover_art"), ("includes[]", "author"), ("includes[]", "artist")])
    m = r["data"]
    d = _shape(m)
    desc = m["attributes"].get("description") or {}
    d["description"] = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", desc.get("ru") or desc.get("en") or "").strip()
    md_covers([d])
    d["url"] = f"https://mangadex.org/title/{mid}"
    try:
        st = _get(f"/statistics/manga/{mid}")["statistics"][mid]
        d["score"] = round((st.get("rating") or {}).get("bayesian") or 0, 2) or None
        d["follows"] = st.get("follows")
    except Exception:
        pass
    rel = {x["id"]: REL_RU.get(x.get("related"), x.get("related") or "") for x in m.get("relationships") or []
           if x["type"] == "manga"}
    d["related"] = []
    if rel:
        try:
            rr = _get("/manga", [("limit", 30), ("includes[]", "cover_art")] + [("ids[]", i) for i in list(rel)[:30]] +
                      [("contentRating[]", c) for c in _ratings(adult)])
            for x in rr.get("data") or []:
                s = _shape(x)
                d["related"].append({"id": s["id"], "russian": s["russian"], "year": s["year"], "kind": s["kind"],
                                     "thumb": s["thumb"], "rel": rel.get(s["mdid"], ""), "cat": "manga",
                                     "src": "md", "mal": s["mal"], "al": s["al"],
                                     "current": False, "minor": rel.get(s["mdid"]) in ("Додзинси", "Цветная версия", "Ч/б версия"),
                                     "season": None})
            md_covers(d["related"])
            order = ["Предыстория", "Основная история", "Продолжение", "Побочная история", "Спин-офф"]
            d["related"].sort(key=lambda x: order.index(x["rel"]) if x["rel"] in order else 9)
        except Exception:
            pass
    return d


def _num(c):
    try:
        return float(c)
    except (TypeError, ValueError):
        return 1e9


def md_chapters(mid, lang="ru"):
    """Chapters with every translation group: [{"n": "12", "vol": "2", "title", "versions": [{id, group, pages}]}]"""
    items, offset = [], 0
    while True:
        r = _get(f"/manga/{mid}/feed", [("translatedLanguage[]", lang), ("limit", 500), ("offset", offset),
                                         ("order[chapter]", "asc"), ("includes[]", "scanlation_group"),
                                         ("contentRating[]", "safe"), ("contentRating[]", "suggestive"),
                                         ("contentRating[]", "erotica")])
        items += r.get("data") or []
        offset += 500
        if offset >= (r.get("total") or 0) or offset >= 5000:
            break
    by = {}
    for c in items:
        a = c["attributes"]
        if a.get("externalUrl") or not a.get("pages"):
            continue                      # hosted on another site / empty
        n = a.get("chapter") or "0"
        group = next((x["attributes"]["name"] for x in c.get("relationships") or []
                      if x["type"] == "scanlation_group" and x.get("attributes")), "Без группы")
        ch = by.setdefault(n, {"n": n, "vol": a.get("volume"), "title": a.get("title") or "", "versions": []})
        ch["versions"].append({"id": "md:" + c["id"], "group": group, "pages": a["pages"]})
    return sorted(by.values(), key=lambda c: _num(c["n"]))


def md_pages(chapter_id, saver=False):
    r = _get(f"/at-home/server/{chapter_id}")
    ch = r["chapter"]
    kind, files = ("data-saver", ch["dataSaver"]) if saver else ("data", ch["data"])
    return [f"{r['baseUrl']}/{kind}/{ch['hash']}/{f}" for f in files]


# ================================================================ MangaLib
LIB = "https://api.lib.social/api"
LIB_IMG = "https://img3.cdnlibs.org"          # MangaLib's own download/compressed server (no referer needed)
LIB_HDR = {"User-Agent": "Mozilla/5.0 VideoDownloader-personal/1.0", "Accept": "application/json", "Site-Id": "1"}
_llock, _llast = threading.Lock(), [0.0]


def _lib(path, params=None):
    with _llock:
        wait = 0.25 - (time.time() - _llast[0])
        if wait > 0:
            time.sleep(wait)
        _llast[0] = time.time()
    q = urllib.parse.urlencode(params or [], doseq=True)
    return http_json(f"{LIB}{path}" + (f"?{q}" if q else ""), headers=LIB_HDR)


def _lib_shape(x):
    cov = x.get("cover") or {}
    rating = x.get("rating") or {}
    age = (x.get("ageRestriction") or {}).get("label", "")
    year = x.get("releaseDate") or (x.get("releaseDateString") or "")[:4]
    return {"id": "lib:" + x["slug_url"], "src": "lib", "russian": x.get("rus_name") or x.get("name"),
            "name": x.get("eng_name") or x.get("name") or "", "orig": x.get("name") or "",
            "year": int(year) if str(year).isdigit() else None,
            "kind": (x.get("type") or {}).get("label", "Манга"), "cat": "manga",
            "status": (x.get("status") or {}).get("label", ""), "genres": [], "director": "",
            "thumb": cov.get("thumbnail") or cov.get("default") or "", "poster": cov.get("default") or cov.get("md") or "",
            "score": float(rating["average"]) if rating.get("average") else None, "votes": rating.get("votes"),
            "adult": False, "age": age, "langs": ["ru"], "has_ru": True, "episodes": 0, "studio": ""}


def lib_suggest(q, limit=8):
    r = _lib("/manga", [("q", q), ("fields[]", "rate_avg"), ("fields[]", "rate"), ("fields[]", "releaseDate")])
    return [_lib_shape(x) for x in (r.get("data") or [])[:limit]]


def _doc_text(doc):
    out = []

    def walk(n):
        if isinstance(n, dict):
            if n.get("type") == "text":
                out.append(n.get("text", ""))
            for c in n.get("content") or []:
                walk(c)
            if n.get("type") == "paragraph":
                out.append("\n")
        elif isinstance(n, list):
            for c in n:
                walk(c)
    walk(doc)
    return "".join(out).strip()


def lib_details(slug):
    f = ["summary", "authors", "artists", "genres", "tags", "releaseDate", "otherNames", "rate_avg", "rate"]
    r = _lib(f"/manga/{slug}", [("fields[]", x) for x in f])["data"]
    d = _lib_shape(r)
    s = r.get("summary")
    d["description"] = _doc_text(s) if isinstance(s, (dict, list)) else (s or "")
    people = [a["name"] for a in (r.get("authors") or []) + (r.get("artists") or []) if a.get("name")]
    d["director"] = ", ".join(dict.fromkeys(people[:3]))
    d["genres"] = [g["name"] for g in r.get("genres") or []][:6]
    d["url"] = f"https://mangalib.me/ru/manga/{slug}"
    d["related"] = []
    try:
        for x in _lib(f"/manga/{slug}/relations").get("data") or []:
            m = x.get("media") or {}
            if not m.get("slug_url"):
                continue
            s2 = _lib_shape(m)
            rel = (x.get("related_type") or {}).get("label", "")
            d["related"].append({"id": s2["id"], "russian": s2["russian"], "year": s2["year"], "kind": s2["kind"],
                                 "thumb": s2["thumb"], "rel": rel, "cat": "manga", "current": False, "season": None,
                                 "minor": rel in ("Артбук", "Додзинси", "Цветная версия")})
    except Exception:
        pass
    return d


def lib_chapters(slug):
    data = _lib(f"/manga/{slug}/chapters").get("data") or []
    out = []
    for c in data:
        vers = []
        for b in c.get("branches") or []:
            teams = ", ".join(t["name"] for t in b.get("teams") or [] if t.get("name")) or "Без команды"
            vers.append({"id": f"lib:{slug}|{c['volume']}|{c['number']}|{b.get('branch_id') or ''}",
                         "group": teams, "pages": None})
        out.append({"n": c["number"], "vol": c.get("volume"), "title": c.get("name") or "", "versions": vers})
    return out


def lib_pages(vid):
    slug, vol, num, branch = vid.split("|")
    p = [("number", num), ("volume", vol)] + ([("branch_id", branch)] if branch else [])
    r = _lib(f"/manga/{slug}/chapter", p)["data"]
    return [LIB_IMG + "/" + pg["url"].lstrip("/") for pg in r.get("pages") or []]


# ================================================================ unified
def _key(s):
    return re.sub(r"[^0-9a-zа-яё]+", "", (s or "").lower())


def suggest(q, adult=False, limit=10):
    q = re.sub(r"\s+", " ", q).strip()
    if len(q) < 2:
        return []
    from catalog import SWAP
    tries = [q] + ([q.translate(SWAP)] if re.fullmatch(r"[A-Za-z\[\];',.` ]+", q) else [])
    lib, md = [], []
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(4) as ex:
        jobs = [(ex.submit(lib_suggest, t), ex.submit(md_suggest, t, adult)) for t in tries]
        for f1, f2 in jobs:
            for f, bucket in ((f1, lib), (f2, md)):
                try:
                    bucket += f.result()
                except Exception:
                    pass
    keys = {_key(x["russian"]) for x in lib} | {_key(x["name"]) for x in lib} | {_key(x.get("orig")) for x in lib}
    out, seen = [], set()
    for m in lib + [m for m in md if _key(m["russian"]) not in keys and _key(m["name"]) not in keys]:
        if m["id"] not in seen:
            seen.add(m["id"])
            out.append(m)
    qk = {_key(t) for t in tries}

    def rank(m):
        names = [_key(m["russian"]), _key(m["name"]), _key(m.get("orig"))]
        if any(n in qk for n in names):
            return 0
        if any(n.startswith(k) for n in names for k in qk if n):
            return 1
        return 2
    out.sort(key=rank)
    md_covers(out[:limit])
    return out[:limit]


def _find_lib(meta):
    for t in (meta.get("russian"), meta.get("name")):
        if not t:
            continue
        try:
            for x in lib_suggest(t, 6):
                if _key(x["russian"]) == _key(meta.get("russian")) or _key(x["name"]) == _key(meta.get("name")) \
                        or _key(x.get("orig")) == _key(meta.get("name")):
                    if not meta.get("year") or not x["year"] or abs(x["year"] - meta["year"]) <= 1:
                        return x
        except Exception:
            pass
    return None


def _find_md(meta):
    for t in (meta.get("orig"), meta.get("name"), meta.get("russian")):
        if not t:
            continue
        try:
            for x in md_suggest(t, True, 6):
                if _key(x["name"]) in (_key(meta.get("name")), _key(meta.get("orig"))) or _key(x["russian"]) == _key(meta.get("russian")):
                    if not meta.get("year") or not x["year"] or abs(x["year"] - meta["year"]) <= 1:
                        return x
        except Exception:
            pass
    return None


def details(tid, adult=True):
    """Title card + the sources it can be read from: [{"src","id","name","langs"}]."""
    src, sid = tid.split(":", 1) if ":" in tid else ("md", tid)
    if src == "lib":
        d = lib_details(sid)
        other = _find_md(d)
        d["sources"] = [{"src": "lib", "id": d["id"], "name": "MangaLib", "langs": ["ru"]}]
        if other:
            d["sources"].append({"src": "md", "id": other["id"], "name": "MangaDex", "langs": other["langs"]})
    else:
        d = md_details(sid, adult)
        other = _find_lib(d)
        d["sources"] = [{"src": "md", "id": d["id"], "name": "MangaDex", "langs": d["langs"]}]
        if other:
            d["sources"].insert(0, {"src": "lib", "id": other["id"], "name": "MangaLib", "langs": ["ru"]})
    return d


def chapters(tid, lang="ru"):
    src, sid = tid.split(":", 1)
    return lib_chapters(sid) if src == "lib" else md_chapters(sid, lang)


def pages(vid, saver=False):
    if vid.startswith("lib:"):
        return lib_pages(vid[4:])
    return md_pages(vid[3:] if vid.startswith("md:") else vid, saver)
