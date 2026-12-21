"""YummyAnime catalog (api.yani.tv): list of ALL voiceovers and players for a title.

Their players (Kodik, Aksor, Alloha, CVH) refuse to work outside the site, so these dubs are
watched in the site's own page opened in a window (user picks dub + player there).
"""
import urllib.parse

from . import http_json

API = "https://api.yani.tv"
SITE = "https://yummy-anime.ru/catalog/item/"


def more_dubs(meta):
    """{"page": url, "dubs": [{"dub": "AniDUB", "players": ["Kodik", "Aksor"], "episodes": 24}]}"""
    hits = []
    for q in (meta.get("russian"), meta.get("name")):
        if not q:
            continue
        try:
            hits = http_json(f"{API}/search?q={urllib.parse.quote(q)}&limit=10",
                             headers={"Lang": "ru"}).get("response") or []
        except Exception:
            continue
        hits = [h for h in hits if str((h.get("remote_ids") or {}).get("shikimori_id")) == str(meta.get("id"))]
        if hits:
            break
    if not hits:
        return None
    a = hits[0]
    vids = http_json(f"{API}/anime/{a['anime_id']}/videos", headers={"Lang": "ru"}).get("response") or []
    dubs = {}
    for v in vids:
        d = (v.get("data") or {})
        name = (d.get("dubbing") or "").replace("Озвучка ", "").strip() or "?"
        player = (d.get("player") or "").replace("Плеер ", "").strip()
        x = dubs.setdefault(name, {"dub": name, "players": [], "eps": set()})
        if player and player not in x["players"]:
            x["players"].append(player)
        x["eps"].add(v.get("number"))
    out = [{"dub": x["dub"], "players": x["players"], "episodes": len(x["eps"])} for x in dubs.values()]
    out.sort(key=lambda x: (-x["episodes"], x["dub"]))
    return {"page": SITE + a["anime_url"], "dubs": out}
