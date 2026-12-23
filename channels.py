"""Channels that publish whole films, series, anime and manga readings: the built-in list (channels.json) and the user's own.
Only what a site shows to everybody without an account. VK shows no lists of videos without signing in, so it is not here."""
import html
import json
import math
import os
import re
import time
import urllib.parse
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yt_dlp

HERE = Path(os.environ.get("VD_WEB") or Path(__file__).resolve().parent)
UA = {"User-Agent": "Mozilla/5.0"}
_cache = {}


def _get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=12) as r:
        return r.read().decode("utf-8", "replace")


def built_in():
    return json.loads((HERE / "channels.json").read_text(encoding="utf-8"))


def _own_file(data):
    return Path(data) / "channels_own.json"


def own(data):
    try:
        return json.loads(_own_file(data).read_text(encoding="utf-8"))
    except Exception:
        return []


def listing(data):
    return [dict(x, own=True) for x in own(data)] + built_in()


def parse(link):
    """A link to a channel -> (site, id)."""
    s = link.strip()
    m = re.search(r"youtube\.com/(channel/UC[\w-]{22}|@[\w.\-%А-Яа-яёЁ]+|c/[^/?#]+|user/[^/?#]+)", s)
    if m:
        return "YouTube", m[1]
    m = re.search(r"rutube\.ru/(?:video/person|channel|u)/([\w-]+)", s)
    if m:
        return "Rutube", m[1]
    m = re.search(r"(?:t\.me|telegram\.me)/(?:s/)?(\w{4,})", s)
    if m and m[1] not in ("joinchat", "addstickers"):
        return "Telegram", m[1]
    if re.search(r"vk\.com|vkvideo\.ru", s):
        raise ValueError("ВК не показывает списки видео групп без входа в аккаунт. Видео из ВК программа находит обычным поиском")
    raise ValueError("Нужна ссылка на канал YouTube, Rutube или открытый канал Телеграма")


def add(data, link, cat):
    site, cid = parse(link)
    if site == "Rutube" and not cid.isdigit():
        m = re.search(r'"(?:userId|author_id|channelId)"\s*:\s*"?(\d+)', _get(f"https://rutube.ru/u/{cid}/")) if cid else None
        if not m:
            raise ValueError("Не разобрал канал Rutube — откройте на нём любое видео и скопируйте ссылку на автора")
        cid = m[1]
    r = videos(site, cid, short=True)
    if not r["items"]:
        raise ValueError("Канал закрыт для просмотра без приложения" if site == "Telegram" else "На канале нет открытых видео")
    lst = [x for x in own(data) if (x["site"], x["id"]) != (site, cid)]
    lst.insert(0, {"site": site, "id": cid, "name": r["name"] or cid, "cat": cat})
    _own_file(data).write_text(json.dumps(lst, ensure_ascii=False), encoding="utf-8")
    return lst[0]


def remove(data, site, cid):
    _own_file(data).write_text(json.dumps([x for x in own(data) if (x["site"], x["id"]) != (site, cid)], ensure_ascii=False), encoding="utf-8")


def _youtube(cid, q):
    base = "https://www.youtube.com/" + (cid if cid.startswith(("@", "c/", "user/", "channel/")) else "channel/" + cid)
    o = {"quiet": True, "no_warnings": True, "extract_flat": "in_playlist", "skip_download": True, "playlistend": 40 if q else 90, "socket_timeout": 12,
         "extractor_args": {"youtube": {"lang": ["ru"]}}}          # titles in Russian, not translated into English
    with yt_dlp.YoutubeDL(o) as y:
        r = y.extract_info(base + ("/search?query=" + urllib.parse.quote(q) if q else "/videos"), download=False)
    return r.get("channel") or r.get("title") or "", [
        {"url": "https://www.youtube.com/watch?v=" + e["id"], "title": e.get("title") or "", "duration": int(e.get("duration") or 0),
         "thumb": f"https://i.ytimg.com/vi/{e['id']}/mqdefault.jpg", "site": "YouTube"}
        for e in r.get("entries") or [] if e and e.get("duration") and len(e.get("id") or "") == 11]


def _rutube(cid, q):
    out, name = [], ""
    pages = [f"https://rutube.ru/api/search/video/?query={urllib.parse.quote(q)}&author={cid}&page={n}" for n in (1, 2)] if q else \
        [f"https://rutube.ru/api/video/person/{cid}/?page={n}" for n in (1, 2, 3, 4)]
    for u in pages:
        try:
            r = json.loads(_get(u))
        except Exception:
            if not out and u == pages[0]:
                raise
            break
        for x in r.get("results") or []:
            a = x.get("author") or {}
            if str(a.get("id")) != str(cid) or x.get("is_paid") or x.get("is_locked") or not x.get("duration"):
                continue
            name = a.get("name") or name
            out.append({"url": x["video_url"], "title": x.get("title") or "", "duration": int(x["duration"]),
                        "thumb": x.get("thumbnail_url") or "", "site": "Rutube"})
        if not r.get("has_next"):
            break
    return name, out


LINK = re.compile(r'href="(https?://(?:www\.)?(?:vk\.com/(?:video|clip)|vkvideo\.ru/video|rutube\.ru/video|youtu\.be/|youtube\.com/watch|ok\.ru/video|my\.mail\.ru/)[^"]+)"')


def _telegram(cid, q):
    """The open web view of a channel: videos it lets everybody play and links to video sites. Files over ~20 MB
    Telegram gives only to its own app, so whole films come from the links."""
    page = _get(f"https://t.me/s/{cid}" + ("?q=" + urllib.parse.quote(q) if q else ""))
    name = re.search(r'<meta property="og:title" content="([^"]*)"', page)
    out, seen = [], set()
    for m in reversed(page.split('class="tgme_widget_message_wrap')[1:]):
        t = re.search(r'tgme_widget_message_text[^>]*>(.*?)</div>', m, re.S)
        t = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", t[1]))).strip()[:140] if t else ""
        th = re.search(r"background-image:url\('([^']+)'\)", m)
        post = re.search(r'data-post="([^"]+)"', m)
        d = re.search(r"message_video_duration[^>]*>([\d:]+)<", m)
        sec = 0
        for p in (d[1].split(":") if d else []):
            sec = sec * 60 + int(p)
        links = [html.unescape(u) for u in LINK.findall(m)]
        if not links and re.search(r"<video[^>]+src=", m) and post:
            links = ["https://t.me/" + post[1]]
        for u in links:
            if u not in seen:
                seen.add(u)
                out.append({"url": u, "title": t or "Видео", "duration": sec, "thumb": th[1] if th else "", "site": "Telegram"})
    return html.unescape(name[1]) if name else cid, out


def videos(site, cid, q="", short=False):
    """{"name","items"}: newest first; trailers and clips are left out where there is something longer."""
    key = (site, cid, q)
    hit = _cache.get(key)
    if not hit or time.time() - hit[0] > 1800:
        name, items = {"YouTube": _youtube, "Rutube": _rutube, "Telegram": _telegram}[site](cid, q)
        hit = (time.time(), name, items)
        if len(_cache) > 60:
            _cache.clear()
        _cache[key] = hit
    items = hit[2]
    long = [x for x in items if x["duration"] >= 1000]
    return {"name": hit[1], "items": items if short or site == "Telegram" or not long else long}


# ---------------------------------------------------------------- the "YouTube" tab: search, channels, playlists
_LEN = {"": "EgIQAQ%3D%3D", "short": "EgQQARgB", "mid": "EgQQARgD", "long": "EgQQARgC"}


def _flat(url, n, lang="ru"):
    o = {"quiet": True, "no_warnings": True, "extract_flat": "in_playlist", "skip_download": True, "playlistend": n, "socket_timeout": 15,
         "extractor_args": {"youtube": {"lang": [lang]}}}
    key = ("flat", url, n, lang)
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < 900:
        return hit[1]
    with yt_dlp.YoutubeDL(o) as y:
        r = y.extract_info(url, download=False)
        r["entries"] = [e for e in r.get("entries") or [] if e]
    if len(_cache) > 60:
        _cache.clear()
    _cache[key] = (time.time(), r)
    return r


def _pic(e):
    t = (e.get("thumbnails") or [{}])[-1].get("url") or ""
    return "https:" + t if t.startswith("//") else t


def _clip(e):
    v = e.get("id") or ""
    if len(v) != 11 or e.get("live_status") in ("is_live", "is_upcoming"):      # a broadcast has no end: nothing to save yet
        return None
    return {"url": "https://www.youtube.com/watch?v=" + v, "title": e.get("title") or "Видео", "duration": int(e.get("duration") or 0),
            "thumb": f"https://i.ytimg.com/vi/{v}/mqdefault.jpg", "site": "YouTube", "channel": e.get("channel") or "", "cid": e.get("channel_id") or ""}


def _missed(q, want, have):
    """YouTube sometimes leaves the main channel out of its own list of channels: it is taken from the videos found by the same words."""
    try:
        vs = [x for x in map(_clip, _flat("https://www.youtube.com/results?search_query=" + urllib.parse.quote(q) + "&sp=" + _LEN[""], 40)["entries"]) if x and x["cid"]]
    except Exception:
        return []
    n = Counter(x["cid"] for x in vs if x["cid"] not in have)
    name = {x["cid"]: x["channel"] for x in vs}
    ids = sorted((c for c in n if n[c] >= 4 or name[c].lower().replace(" ", "") == want), key=lambda c: -n[c])[:3]

    def one(c):
        out = {"id": c, "name": name[c], "handle": "", "thumb": "", "subs": 0}
        try:
            r = _flat("https://www.youtube.com/channel/" + c + "/videos", 1, "en")
            pics = [t for t in r.get("thumbnails") or [] if t.get("width") and t["width"] == t.get("height")]
            out.update(handle=r.get("uploader_id") or "", thumb=_pic({"thumbnails": pics}))
            if out["handle"]:                      # the channel page does not tell the number of subscribers, the search does
                es = _flat("https://www.youtube.com/results?search_query=" + urllib.parse.quote(out["handle"]) + "&sp=EgIQAg%3D%3D", 10, "en")["entries"]
                out["subs"] = next((e.get("channel_follower_count") or 0 for e in es if e.get("id") == c), 0)
        except Exception:
            pass
        return out
    with ThreadPoolExecutor(3) as p:
        return list(p.map(one, ids))


def yt_search(q, kind="video", length="", n=40):
    n = max(10, min(int(n), 400))
    base = "https://www.youtube.com/results?search_query=" + urllib.parse.quote(q) + "&sp="
    if kind == "channel":                          # English page: with the Russian one yt-dlp misreads "646 тыс."
        es = _flat(base + "EgIQAg%3D%3D", n, "en")["entries"]
        items = [{"id": e["id"], "name": e.get("channel") or e.get("title") or "", "handle": e.get("uploader_id") or "", "thumb": _pic(e),
                  "subs": e.get("channel_follower_count") or 0} for e in es if (e.get("id") or "").startswith("UC")]
        want = q.lower().replace(" ", "")          # the official channel above its small namesakes
        extra = _missed(q, want, {x["id"] for x in items})
        rank = {x["id"]: i - 1.5 * math.log10(x["subs"] + 1) - 4 * (x["name"].lower().replace(" ", "") == want) for i, x in enumerate(items)}
        items = extra + sorted(items, key=lambda x: rank[x["id"]])
    else:
        es = _flat(base + _LEN.get(length, _LEN[""]), n)["entries"]
        items = [x for x in map(_clip, es) if x and x["duration"]]
    return {"items": items, "more": len(es) >= n and n < 400}


def yt_open(cid, tab="videos", q="", n=40):
    """A channel (UC…, @name) by section, or a playlist (its id)."""
    n = max(10, min(int(n), 400))
    if re.fullmatch(r"(PL|UU|FL|OL|RD)[\w-]+", cid):
        r = _flat("https://www.youtube.com/playlist?list=" + cid, n)
        return {"name": r.get("title") or "Плейлист", "items": [x for x in map(_clip, r["entries"]) if x], "more": len(r["entries"]) >= n and n < 400}
    if not re.fullmatch(r"UC[\w-]{22}|@[\w.\-%·]+|(?:c|user)/[^/?#]+", cid):
        raise ValueError("Нужна ссылка на канал YouTube")
    base = "https://www.youtube.com/" + ("channel/" + cid if cid.startswith("UC") else cid)
    tab = tab if tab in ("videos", "shorts", "streams", "playlists") else "videos"
    try:
        r = _flat(base + ("/search?query=" + urllib.parse.quote(q) if q else "/" + tab), n)
    except yt_dlp.utils.DownloadError as e:
        if "does not have a" in str(e):
            return {"name": "", "items": [], "more": False}
        raise
    name, es = r.get("channel") or r.get("title") or "", r["entries"]
    if tab == "playlists" and not q:
        items = [{"list": e["id"], "title": e.get("title") or "Плейлист", "thumb": _pic(e)} for e in es if e.get("id")]
    else:
        items = [x for x in map(_clip, es) if x]
    return {"name": name, "id": r.get("channel_id") or cid, "items": items, "more": len(es) >= n and n < 400}
