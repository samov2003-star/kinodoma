"""Title search with hints: Shikimori GraphQL (name, year, genres, director, studio, poster)."""
import re
import threading
import time

from providers import http_json

GQL = "https://shikimori.io/api/graphql"
SITE = "https://shikimori.io"
FIELDS = """id name russian english kind status episodes score rating
  airedOn { year } genres { russian kind } studios { name }
  poster { previewUrl mainUrl }
  personRoles { rolesEn person { name russian } }"""
KINDS = {"tv": "Сериал", "movie": "Фильм", "ova": "OVA", "ona": "ONA", "special": "Спешл",
         "tv_special": "ТВ-спешл", "music": "Клип", "pv": "Промо", "cm": "Реклама"}

EN = "qwertyuiop[]asdfghjkl;'zxcvbnm,.`"
RU = "йцукенгшщзхъфывапролджэячсмитьбюё"
SWAP = str.maketrans(EN + EN.upper(), RU + RU.upper())

_cache, _lock, _last = {}, threading.Lock(), [0.0]


UA_HDR = {"User-Agent": "VideoDownloader-personal/1.0"}


def _throttle():
    with _lock:                     # Shikimori allows ~5 requests/second
        wait = 0.25 - (time.time() - _last[0])
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.time()


def _gql(query):
    _throttle()
    return http_json(GQL, js={"query": query}, headers=UA_HDR)


def _shape(a):
    directors = [p["person"].get("russian") or p["person"]["name"] for p in a.get("personRoles") or []
                 if "Director" in (p.get("rolesEn") or [])]
    poster = (a.get("poster") or {})
    return {"id": a["id"], "russian": a.get("russian") or a.get("name"), "name": a.get("name"),
            "english": a.get("english"), "kind": KINDS.get(a.get("kind"), a.get("kind") or ""),
            "status": a.get("status"), "adult": a.get("rating") == "rx", "episodes": a.get("episodes") or 0, "score": a.get("score"),
            "year": (a.get("airedOn") or {}).get("year"),
            "genres": [g["russian"] for g in a.get("genres") or [] if g.get("kind") in ("genre", "theme")][:4],
            "studio": ", ".join(s["name"] for s in (a.get("studios") or [])[:2]),
            "director": ", ".join(directors[:2]),
            "poster": poster.get("mainUrl") or poster.get("previewUrl"),
            "thumb": poster.get("previewUrl") or poster.get("mainUrl")}


def _search(q, limit, adult=False):
    q2 = q.replace("\\", " ").replace('"', " ")
    cens = "false" if adult else "true"
    r = _gql(f'{{ animes(search: "{q2}", limit: {limit}, censored: {cens}) {{ {FIELDS} }} }}')
    return [_shape(a) for a in (r.get("data") or {}).get("animes") or []]


def suggest(q, limit=8, adult=False):
    """Search tolerant to approximate names: wrong keyboard layout, typos at the end."""
    q = re.sub(r"\s+", " ", q).strip()
    if len(q) < 2:
        return []
    key = ("18:" if adult else "") + q.lower()
    if key in _cache:
        return _cache[key]
    tries = [q]
    if re.fullmatch(r"[A-Za-z\[\];',.` ]+", q):
        tries.append(q.translate(SWAP))         # "yfhenj" -> "наруто"
    words = q.split()
    if len(words) > 1:
        tries.append(" ".join(words[:-1]))      # drop a mistyped last word
    if len(q) > 5:
        tries.append(q[: max(4, int(len(q) * 0.7))])   # typo at the end
    res, seen = [], set()
    for t in tries:
        try:
            for a in _search(t, limit, adult):
                if a["id"] not in seen:
                    seen.add(a["id"])
                    res.append(a)
        except Exception:
            continue
        if len(res) >= limit:
            break
    res = res[:limit]
    _cache[key] = res
    return res


def details(sid):
    r = _gql(f'{{ animes(ids: "{int(sid)}", limit: 1, censored: false) {{ {FIELDS} description '
             f'related {{ relationText anime {{ id }} }} }} }}')
    items = (r.get("data") or {}).get("animes") or []
    if not items:
        return None
    a = items[0]
    d = _shape(a)
    desc = re.sub(r"\[/?[^\]]+\]", "", a.get("description") or "")       # strip [character=..] tags
    d["description"] = re.sub(r"<[^>]+>", "", desc).strip()
    d["url"] = f"{SITE}/animes/{a['id']}"
    d["_rel"] = {str(x["anime"]["id"]): x["relationText"] for x in a.get("related") or [] if x.get("anime")}
    return d


MINOR = {"Проморолик", "Клип", "Реклама"}


def related(d):
    """Whole franchise in release order + how each one relates to the opened title."""
    sid = str(d["id"])
    try:
        _throttle()
        fr = http_json(f"{SITE}/api/animes/{int(sid)}/franchise", headers=UA_HDR)
        nodes = fr.get("nodes") or []
    except Exception:
        nodes = []
    rel = d.get("_rel") or {}
    out, season = [], 0
    for n in sorted(nodes, key=lambda n: n.get("date") or 0):
        kind = n.get("kind") or ""
        is_tv = kind.startswith("TV Сериал")
        if is_tv:
            season += 1
        img = n.get("image_url") or ""
        out.append({"id": str(n["id"]), "russian": n.get("name"), "year": n.get("year"),
                    "kind": kind.replace("TV ", ""), "thumb": img.replace("/x96/", "/preview/"),
                    "rel": rel.get(str(n["id"]), ""), "season": season if is_tv else None,
                    "current": str(n["id"]) == sid, "minor": kind in MINOR})
    if not out and rel:            # no franchise page: at least the direct links
        out = [{"id": k, "russian": "", "rel": v, "current": False, "minor": False} for k, v in rel.items()]
    return out if len(out) > 1 else []
