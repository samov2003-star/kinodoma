"""Find a full film / an episode on YouTube, Rutube, VK Видео, Mail.ru, OK (open search, no keys).

VK / Mail.ru / OK are found through Yandex Video search (it indexes them all); every candidate is
opened with yt-dlp before it is offered, because many are blocked outside Russia or deleted.

Official channels (Мосфильм, Ленфильм, TV channels…) post whole films and series there,
which is what the player tries first. Returns variants sorted best first:
  {"url", "title", "channel", "duration", "views", "site", "score", "parts": [urls] (film in several parts)}
"""
import html
import json
import math
import os
import re
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yt_dlp

from providers import UA, http_json, norm

BAD = re.compile(r"скрытый смысл|смысл фильма|правда о|теория|трейлер|trailer|тизер|teaser|обзор|review|разбор|реакци|reaction|факты|отрывок|сцена|scene|"
                 r"клип|music|музык|ost\b|саундтрек|soundtrack|asmr|пародия|parody|прикол|приколы|киногрех|"
                 r"breakdown|explained|все ляпы|ляпы|интервью|interview|making of|за кадром|как снимали|"
                 r"short|shorts|tiktok|игрофильм|gameplay|прохождение|аудиокниг|audiobook|караоке|"
                 r"highlights|лучшие моменты|moments|топ \d|top \d|переозвучк|смешн|мем|ambient|soundscape|медитац|meditation|"
                 r"для сна|sleep|relax|lofi|lo-fi|звуки|sounds|8d audio|slowed|nightcore|фанфик|fan ?film", re.I)
OFFICIAL = re.compile(r"мосфильм|mosfilm|ленфильм|lenfilm|киностудия|kinostudiya|киноконцерн|союзмультфильм|"
                      r"soyuzmultfilm|госфильмофонд|телеканал|первый канал|россия 1|нтв|ntv|стс|тнт|пятница|"
                      r"start|wink|кинопоиск|okko|ivi|more\.tv|premier|кион|kion|официальн|official|рутуб кино|"
                      r"смотрим|кино на|фильмы на|киностудии|одесская|беларусьфильм|свердловская|горького", re.I)
# "экранка": filmed in a cinema / recorded from a screen (CAMRip, TS, TC, HDCAM…)
CAM = re.compile(r"экранк|camrip|cam-?rip|\bh?d?-?cam\b|\bh?d?ts\b|telesync|телесинк|\btc\b|telecine|"
                 r"\bts-?rip\b|с экрана|из кинотеатра|в кинотеатре сним|запись с кино|звук с экрана|"
                 r"звук из зала|\bline\b|чистый звук не", re.I)
_cache, _lock = {}, threading.Lock()


def _pick(items, no_cam, n=8):
    out = []
    for x in items:
        if no_cam and x.get("cam"):
            continue
        if any(y["site"] == x["site"] and abs((y.get("duration") or 0) - (x.get("duration") or 0)) < 5 for y in out):
            continue                     # the same upload twice (mirrors, re-uploads): keep one
        out.append(x)
    return out[:n]


def _part_of_other(vt, titles):
    """'Говорящий Том и Друзья' for 'Друзья': our title is only the end of another name."""
    v = norm(vt)
    for t in titles:
        t = norm(t)
        if t and re.search(r"(?:^|\s)(?:и|and|&)\s+" + re.escape(t) + r"(?:\s|$)", v):
            return True
    return False
TTL = 600                   # "not found" is searched again after 10 min
DISK_TTL = 12 * 3600       # search results kept on disk: opening the same film again starts at once
CACHE_FILE = Path(os.environ.get("VD_DATA") or Path(__file__).resolve().parent) / "find_cache.json"
try:
    _disk = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
    _cache.update({k: tuple(v) for k, v in _disk.get("found", {}).items() if time.time() - v[0] < DISK_TTL})
except Exception:
    _disk = {}
_dead = {k: t for k, t in (_disk.get("dead") or {}).items() if time.time() - t < 86400}   # deleted / blocked links
_save_lock = threading.Lock()


def _save():
    with _lock:
        found = {k: list(v) for k, v in _cache.items() if time.time() - v[0] < DISK_TTL}
    with _save_lock:
        try:
            tmp = CACHE_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps({"found": found, "dead": dict(_dead)}, ensure_ascii=False), encoding="utf-8")
            tmp.replace(CACHE_FILE)
        except Exception as e:
            print("find cache", str(e)[:80], flush=True)


def _yt(q, n=15):
    o = {"quiet": True, "no_warnings": True, "extract_flat": "in_playlist", "skip_download": True}
    with yt_dlp.YoutubeDL(o) as y:
        r = y.extract_info(f"ytsearch{n}:{q}", download=False)
    out = []
    for e in r.get("entries") or []:
        if not e or not e.get("duration"):
            continue
        out.append({"url": e.get("url") or f"https://www.youtube.com/watch?v={e['id']}", "title": e.get("title") or "",
                    "channel": e.get("channel") or e.get("uploader") or "", "duration": int(e["duration"]),
                    "views": e.get("view_count") or 0, "site": "YouTube"})
    return out


def _rutube(q):
    r = http_json("https://rutube.ru/api/search/video/?query=" + urllib.parse.quote(q),
                  headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"}, timeout=15)
    out = []
    for x in r.get("results") or []:
        if x.get("is_paid") or not x.get("duration") or not x.get("video_url"):
            continue
        out.append({"url": x["video_url"], "title": x.get("title") or "", "channel": (x.get("author") or {}).get("name", ""),
                    "duration": int(x["duration"]), "views": x.get("hits") or 0, "site": "Rutube",
                    "adult": bool(x.get("is_adult"))})
    return out


def _peertube(q):
    """SepiaSearch: one open search over hundreds of independent PeerTube sites."""
    r = http_json("https://sepiasearch.org/api/v1/search/videos?" + urllib.parse.urlencode(
        {"search": q, "count": 10, "durationMin": 1200}), headers={"User-Agent": "Mozilla/5.0"}, timeout=5)
    return [{"url": x["url"], "title": x.get("name") or "", "channel": (x.get("channel") or {}).get("displayName") or "",
             "duration": int(x.get("duration") or 0), "views": x.get("views") or 0, "site": "PeerTube"}
            for x in r.get("data") or [] if x.get("url") and x.get("duration") and not x.get("nsfw")]


def _archive(name):
    """Internet Archive: open library of films (old and free ones above all). The search does not tell the length."""
    r = http_json("https://archive.org/advancedsearch.php?" + urllib.parse.urlencode(
        [("q", f'title:({re.sub(chr(91) + "^" + chr(92) + "w ]+", " ", name)}) AND mediatype:movies'), ("fl[]", "identifier"),
         ("fl[]", "title"), ("fl[]", "year"), ("fl[]", "downloads"), ("sort[]", "downloads desc"), ("rows", 6), ("output", "json")]),
        headers={"User-Agent": "Mozilla/5.0"}, timeout=5)

    def one(x):
        fs = http_json(f"https://archive.org/metadata/{x['identifier']}/files", headers={"User-Agent": "Mozilla/5.0"}, timeout=5)
        fs = [(float(f["length"]), int(f.get("size") or 0), f["name"]) for f in fs.get("result") or []
              if f.get("name", "").lower().endswith(".mp4") and re.fullmatch(r"[\d.]+", str(f.get("length") or ""))
              and float(f["length"]) >= 2400]
        if not fs:
            return None
        d, _, n = min(fs, key=lambda f: abs(f[1] - 900_000_000))      # not the huge original, not the tiny copy
        y = str(x.get("year") or "")
        return {"url": f"https://archive.org/download/{x['identifier']}/{urllib.parse.quote(n)}", "duration": int(d),
                "title": str(x.get("title") or "") + (f" ({y})" if y and y not in str(x.get("title")) else ""), "channel": "",
                "views": x.get("downloads") or 0, "site": "Internet Archive"}
    out = []
    for f in [_pool.submit(one, x) for x in (r.get("response") or {}).get("docs") or []]:
        try:
            x = f.result(timeout=6)
            if x:
                out.append(x)
        except Exception:
            pass
    return out


YA_SITES = {"VK Видео": "VK", "Mail.ru": "Mail.ru", "ОК": "OK", "Одноклассники": "OK", "Rutube": "Rutube", "Дзен": "Дзен"}
_ya_cool = [0.0]


def _yandex(q, page=0):
    """Yandex Video search page -> results on VK / Mail.ru / OK. A captcha means "slow down": stop for 15 min."""
    if time.time() < _ya_cool[0]:
        return []
    url = "https://yandex.ru/video/search?" + urllib.parse.urlencode({"text": q, **({"p": page} if page else {})})
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "ru-RU,ru;q=0.9"})
    with urllib.request.urlopen(req, timeout=15) as r:
        final, b = r.geturl(), r.read().decode("utf-8", "replace")
    if "captcha" in final or "showcaptcha" in b[:3000]:
        _ya_cool[0] = time.time() + 900
        print("yandex video: captcha - pause 15 min", flush=True)
        return []
    out = []
    for c in b.split('VideoThumb3Meta-Duration"')[1:]:
        d = re.match(r"><span[^>]*></span>([\d:]+)<", c)
        t = re.search(r'title="([^"]+)" class="Link VideoSnippet-Title', c)
        h = re.search(r'VideoHostExtended-Host" target="_blank" rel="noopener" href="([^"]+)" title="([^"]+)"', c)
        if not (d and t and h) or h.group(2) not in YA_SITES:
            continue
        ch = re.search(r'VideoHostExtended-SecondPart"[^>]*title="([^"]*)"', c)
        title = html.unescape(t.group(1))
        title = re.sub(r"\s+—\s+Видео от .*$|\s+–\s+смотреть видео онлайн.*$", "", title)
        out.append({"url": html.unescape(h.group(1)).replace("http://", "https://", 1), "title": title,
                    "channel": html.unescape(ch.group(1)) if ch else "", "views": 0, "site": YA_SITES[h.group(2)],
                    "duration": sum(int(x) * 60 ** i for i, x in enumerate(reversed(d.group(1).split(":"))))})
    return out


_ok, _ok_lock = {}, threading.Lock()
_info = {}             # url -> (time, yt-dlp info) from the check, reused by the player (links live ~hours)
INFO_TTL = 1200


def cached_info(url):
    with _ok_lock:
        hit = _info.get(url)
    return hit[1] if hit and time.time() - hit[0] < INFO_TTL else None


def remember(url, info):
    with _ok_lock:
        _info[url] = (time.time(), info)


def playable(url):
    """Opens the video page like the player will (yt-dlp): False when deleted, blocked in this country, private."""
    with _ok_lock:
        hit = _ok.get(url)
    if hit and time.time() - hit[0] < TTL:
        return hit[1]
    if url in _dead:
        return False
    ok = False
    try:
        with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "skip_download": True, "noplaylist": True}) as y:
            info = y.extract_info(url, download=False)
        ok = any(f.get("url") and f.get("vcodec") != "none" for f in info.get("formats") or [info])
        if ok:
            with _ok_lock:
                _info[url] = (time.time(), info)
                for k in [k for k, v in _info.items() if time.time() - v[0] > INFO_TTL]:
                    del _info[k]
    except Exception as e:
        print("not playable", url[:60], str(e)[:80], flush=True)
        if re.search(r"not available in your country|removed|deleted|copyright|правообладател|"
                     r"недоступно|404|only available to|restricted", str(e), re.I):
            _dead[url] = time.time()
    with _ok_lock:
        _ok[url] = (time.time(), ok)
    return ok


_pool = ThreadPoolExecutor(8)


REACT = re.compile(r"реакци|reaction|смотрю впервые|смотрим вместе|watch ?-?along|first time watching", re.I)


def _judge(items):
    """What only the opened page tells: reaction videos are dropped, a film shot on a phone (upright picture) goes last."""
    out = []
    for x in items:
        i = cached_info((x.get("parts") or [x])[0]["url"]) or {}
        if REACT.search((i.get("title") or "") + " " + (i.get("description") or "")[:1500] + " " + (i.get("uploader") or "")):
            continue
        w, h = i.get("width") or 0, i.get("height") or 0
        if w and h and h > w and not x.get("upright"):
            x = dict(x, upright=True, score=x["score"] - 60)
        out.append(x)
    return sorted(out, key=lambda x: -x["score"])


def _guess_len(items):
    """Length of the film when the catalog did not tell it: the one that most different uploads agree on."""
    ds = [x["duration"] for x in items if x["duration"] >= 60 * 60]
    best = max(ds, key=lambda d: (sum(abs(o - d) <= d * .04 for o in ds), d), default=0)
    return best if sum(abs(o - best) <= best * .04 for o in ds) >= 2 else 0


def _verify(items, keep=8, limit=6):
    """Drop candidates that do not open. YouTube is not checked (it always opens here).
    A check still running after `limit` seconds counts as "opens" (the player tries the next one if not)."""
    need = [x for x in items[:keep * 2] if x["site"] != "YouTube"]
    futs = {x["url"]: _pool.submit(playable, (x.get("parts") or [x])[0]["url"]) for x in need}
    end = time.time() + limit
    bad = set()
    for u, f in futs.items():
        try:
            if not f.result(timeout=max(0.1, end - time.time())):
                bad.add(u)
        except Exception:
            pass
    return [x for x in items if x["url"] not in bad]


def _search(queries, ya_pages=(0,), ya_n=2, archive=""):
    jobs = []
    with ThreadPoolExecutor(12) as ex:
        jobs.append(ex.submit(_peertube, queries[0]))
        if archive:
            jobs.append(ex.submit(_archive, archive))
        for i, q in enumerate(queries):
            jobs += [ex.submit(_yt, q), ex.submit(_rutube, q)]
            if i < ya_n:
                jobs += [ex.submit(_yandex, q, pg) for pg in ya_pages]
        res, seen = [], set()
        for f in jobs:
            try:
                for x in f.result():
                    if x["url"] not in seen:
                        seen.add(x["url"])
                        res.append(x)
            except Exception as e:
                print("finder", str(e)[:120], flush=True)
    return res


def _online():
    import socket
    try:
        socket.getaddrinfo("yandex.ru", 443)
        return True
    except OSError:
        return False


def _store(key, out):
    """Remember a result, unless every request of this search failed (phone offline for a moment)."""
    if not out and not _online():    # the phone had no network: "not found" would be wrong
        return
    with _lock:
        _cache[key] = (time.time(), out)
    _save()


def _short_titles(title):
    """'Приключения чудесного домика, или Летающий дом' -> also the two halves (not 'Наруто: ...' -> 'Наруто')."""
    out = []
    for part in re.split(r",?\s+или\s+", title or ""):
        part = part.strip(" ,.)")
        if part and part != title and len(part) >= 4:
            out.append(part)
    return out


def _has_title(vt, titles):
    v = " " + norm(re.sub(r"#\S+", " ", vt)) + " "      # "… #матрица" is about something else
    for t in titles:
        t = norm(t)
        if t and (" " + t + " ") in v:
            return True
    return False


def _base_score(x):
    s = min(20.0, math.log10((x["views"] or 0) + 1) * 3)
    if OFFICIAL.search(x["channel"]) or OFFICIAL.search(x["title"]):
        s += 25
    if re.search(r"[а-яё]", x["title"], re.I):
        s += 10
    else:
        s -= 35                       # no Russian in the title: most likely not in Russian
    if re.search(r"4k|fullhd|full hd|1080|hd", x["title"], re.I):
        s += 5
    if re.search(r"тифлокоммент|аудиодескрип|сурдоперев", x["title"] + " " + x["channel"], re.I):
        s -= 60                       # versions for the blind/deaf: only if nothing else
    if re.search(r"in english|english version|на английском|eng sub|английск|en français|film complet|"
                 r"in hindi|hindi dubbed|ganzer film|película completa|filme completo", x["title"], re.I):
        s -= 30
    if re.search(r"дубляж|дублирован|лицензи|профессиональн", x["title"], re.I):
        s += 8                        # Russian dubbing
    if re.search(r"субтитр|subtitles|\bsubs?\b|оригинал|original", x["title"], re.I):
        s -= 25                       # not dubbed
    return s


# ---------------------------------------------------------------- audio language other than Russian
# code -> (ru adjective for "на … языке", words that name the language in a video title, own letters of its writing)
LANGS = {
    "en": ("английском", r"english|\beng?\b|англ", None), "fr": ("французском", r"french|français|\bvf\b|\bfra?\b|француз", None),
    "de": ("немецком", r"german|deutsch|\bger\b|немец", None), "it": ("итальянском", r"italian|\bita\b|итальян", None),
    "es": ("испанском", r"spanish|español|castellano|\bspa\b|\besp\b|испан", None),
    "ja": ("японском", r"japan|\bjap\b|\bjpn\b|япон", r"[\u3040-\u30ff]"), "ko": ("корейском", r"korean|\bkor\b|корейск", r"[\uac00-\ud7af]"),
    "zh": ("китайском", r"chinese|mandarin|cantonese|\bchi\b|китайск", r"[\u4e00-\u9fff]"),
    "hi": ("хинди", r"hindi|хинди", r"[\u0900-\u097f]"), "tr": ("турецком", r"turkish|türkçe|турецк", None),
    "pl": ("польском", r"polish|polski|\bpol\b|польск", None), "uk": ("украинском", r"ukrain|\bukr\b|украин|українськ", r"[іїєґ]"),
    "cs": ("чешском", r"czech|česk|чешск", None), "sv": ("шведском", r"swedish|svensk|шведск", None),
    "da": ("датском", r"danish|dansk|датск", None), "no": ("норвежском", r"norw|norsk|норвежск", None),
    "fi": ("финском", r"finnish|suomi|финск", None), "nl": ("нидерландском", r"dutch|nederlands|нидерланд|голландск", None),
    "pt": ("португальском", r"portug|dublado|португал", None), "fa": ("персидском", r"persian|farsi|персид|фарси", None),
    "ar": ("арабском", r"arabic|арабск", r"[\u0600-\u06ff]"), "th": ("тайском", r"\bthai\b|тайск", r"[\u0e00-\u0e7f]"),
    "he": ("иврите", r"hebrew|иврит", r"[\u0590-\u05ff]")}
RU_AUDIO = re.compile(r"дубл|перевод|озвуч|русск|\brus\b|russian|лицензи|профессиональн|многоголос|закадр|\bмво\b|\bdub\b|"
                      r"lostfilm|hdrezka|кубик|гоблин|пучков", re.I)
ORIG_AUDIO = re.compile(r"оригинал|original|без перевода|субтитр|\bс суб\b|subtitle|\bsubs?\b|subbed", re.I)
_LW = r"(?:eng\w*|англ\w*|рус\w*|rus\w*|indo\w*|spa\w*|esp\w*|фр\w*|fr\w*|kor\w*|корей\w*)"
SUB_WORDS = re.compile(rf"\b{_LW}\W{{0,3}}(?:(?:vhs|dvd|hard)\W{{0,3}})?(?:субтитр|титр|subs?\b|subtitle)\w*|(?:субтитр|\bтитр|\bsubs?\b|subtitle)\w*\W{{0,3}}(?:на |in )?{_LW}", re.I)
# retellings under the film's name ("Full Movie | Review & Facts"), language lessons, readings of the script
FAKE = re.compile(r"facts|practice|spoken|details|updates|analys|script|read.?along|reading|interpretation|information|full episodes|game ?movie|superhero|full story|recap|summary|tribute|"
                  r"movie info|тренаж|аудирован|урок|lesson|learn |английский по|по фильму|audio ?book|narrat", re.I)


def _names(c, t):
    """The title names language c as its sound ("на корейском", "Korean"), not the country ("корейский триллер")."""
    adj, rx, _ = LANGS[c]
    return any(not re.match(r"[а-яё]", m.group(0), re.I) or c == "en" or re.match(
        rf"{adj[:-2]}\w*\W+(?:язык|озвуч|дорожк|звук|аудио|верси)", t[m.start():], re.I) or t[:m.start()].lower().endswith("на ")
        for m in re.finditer(rx, t, re.I))


def _lang_score(x, want, olang):
    """(score, sure) for a video that should be in the language `want`; None = it is in Russian / another one."""
    t = re.sub(r"[_.]+", " ", x["title"])
    if FAKE.search(t):
        return None
    where = f'{t} {x["channel"]} {urllib.parse.unquote(x["url"]) if x["site"] == "Mail.ru" else ""}'
    where = re.sub(r"[_./]+", " ", where)
    named = SUB_WORDS.sub(" ", where) if want != olang else where      # "eng sub" on a Russian film: the sound is Russian
    if any(_names(c, SUB_WORDS.sub(" ", where)) for c in LANGS if c not in (want, olang)):
        return None                       # another language is named: a Hindi / Spanish dubbing
    s = min(20.0, math.log10((x["views"] or 0) + 1) * 3)
    if re.search(r"4k|fullhd|full hd|1080|hd", t, re.I):
        s += 5
    script = LANGS[want][2]
    ru = bool(RU_AUDIO.search(SUB_WORDS.sub(" ", t)))
    if _names(want, named):
        return (s + 15, False) if ru else (s + 60, True)       # "Rus/Eng": which one plays is unknown
    if ru:
        return None
    if want == olang and ORIG_AUDIO.search(t):
        return s + 45, True
    if script and re.search(script, t):
        return s + 25, False
    if re.search(r"[а-яё]", t, re.I):
        return None
    return (s + 5, False) if want == olang else None           # only Latin letters: maybe


def _other_name(vt, titles):
    """'Some of My Best Friends' for 'Friends': a one-word name must begin the title or follow a sign, not a word."""
    one = [re.escape(t) for t in titles if t and len(norm(t).split()) == 1]
    if not one or any(len(norm(t).split()) > 1 and _has_title(vt, [t]) for t in titles if t):
        return False
    return not re.search(r"(?:^|[^\w\s]\s*|\d\s+|(?:фильм|сериал|movie|film|series|watch|смотреть)\s+)(?:the\s+)?(?:" + "|".join(one) + r")(?!\w)",
                         vt, re.I)


def _longer_name(vt, titles):
    """'Шерлок Холмс и доктор Ватсон' for 'Шерлок': a one-word name goes on with another capitalised word."""
    if any(len(norm(t).split()) > 1 and _has_title(vt, [t]) for t in titles if t):
        return False
    for t in titles:
        if t and len(norm(t).split()) == 1:
            m = re.search(r"(?<!\w)" + re.escape(t) + r"[»\"”]?\s+([^\W\d_][\w-]*)", vt, re.I)
            if m and m[1][0].isupper() and not re.match(
                    r"сери|сезон|эпизод|част|все|сериал|фильм|season|episode|s\d|ep|part|hd|full|tv|bbc|\w{1,3}$", m[1], re.I):
                return True
    return False


def _base(c):
    return (c or "").split("-")[0].lower()


def audio_langs(info):
    """Languages of the sound as the site itself says (YouTube does; its added dubbings count too)."""
    out = {_base(f.get("language")) for f in info.get("formats") or [] if f.get("acodec") != "none" and f.get("language")}
    return {c for c in out if c and c != "und"}


def _verify_lang(items, want, limit=12):
    """Opens the best candidates (YouTube too) and drops those whose sound is known to be in another language."""
    items = items[:14]
    need = [x for x in items if x["site"] != "YouTube" or not x["sure"]]
    futs = {x["url"]: _pool.submit(playable, (x.get("parts") or [x])[0]["url"]) for x in need}
    end, out = time.time() + limit, []
    for x in items:
        u = (x.get("parts") or [x])[0]["url"]
        try:
            if x["url"] in futs and not futs[x["url"]].result(timeout=max(0.1, end - time.time())):
                continue
        except Exception:
            pass
        known = audio_langs(cached_info(u) or {})
        if known and want not in known:
            continue
        if known and not x["sure"]:
            x = dict(x, sure=True, score=x["score"] + 40)
        out.append(x)
    return sorted(out, key=lambda x: -x["score"])


def _lang_queries(title, orig, otitle, year, want, olang, se=None):
    adj = LANGS[want][0]
    name = (otitle or orig if want == olang else orig) or title
    ep, ep_en = (f" {se[0]} сезон {se[1]} серия", f" s{se[0]:02d}e{se[1]:02d}") if se else (f" {year or ''}".rstrip(), f" {year or ''}".rstrip())
    where = f"на {adj} языке" if want != "hi" and want != "he" else f"на {adj}"
    qs = [f"{name}{ep} {where}"]                      # the first three also go to Yandex Video (VK, OK, Mail.ru)
    if want == olang:
        qs += [f"{name}{ep_en}", f"{title}{ep} оригинал с субтитрами"]
    else:
        qs.append(f"{title}{ep} {where}")
    if want == "en":
        qs.append(f"{name}{ep_en} english" + ("" if se else " full movie"))
    return list(dict.fromkeys(qs))


PART_RE = re.compile(r"(?<!\d)(\d)\s*(?:-?я\s*)?(?:серия|часть|part)|(?:серия|часть|part)\s*(\d)(?!\d)", re.I)


def find_film(title, year=None, orig=None, runtime=None, no_cam=True, lang=None, olang=None, otitle=None):
    """Whole film (or its parts). runtime in minutes, if known. lang: sound in this language instead of Russian
    (olang = the film's own language, otitle = its own title)."""
    # film3: scores changed; a search made without the length is not reused once the length is known
    key = f"film4:{title}:{year}:{orig}" + (f":{lang}" if lang else "") + ("" if runtime else ":nolen")
    with _lock:
        hit = _cache.get(key)
    if hit and time.time() - hit[0] < (DISK_TTL if hit[1] else TTL):    # "not found" is retried after TTL
        return _pick(_judge(hit[1]), no_cam)
    titles = [t for t in (title, orig, otitle) if t]
    queries = [f"{title} {year or ''} фильм".strip()]
    if orig and norm(orig) != norm(title):
        queries.append(f"{orig} {year or ''} full movie".strip())
    latin = next((t for t in (orig, otitle, title) if t and not re.search(r"[а-яё]", t, re.I)), "")
    found = _search(_lang_queries(title, orig, otitle, year, lang, olang), ya_n=3, archive=latin) if lang else \
        _search(queries, ya_pages=(0, 1, 2), ya_n=1)
    rt = (runtime or 0) * 60 or _guess_len([x for x in found if not BAD.search(x["title"]) and _has_title(x["title"], titles)
                                            and not PART_RE.search(x["title"])])
    good = []
    for x in found:
        if BAD.search(x["title"]) or not _has_title(x["title"], titles):
            continue
        d = x["duration"]
        if lang:
            ls = _lang_score(x, lang, olang)
            if not ls or _other_name(x["title"], titles) or not (rt or re.search(rf"(?<!\d){year}(?!\d)", x["title"])):
                continue                    # length unknown and no year in the title: may be a namesake
            s, x = ls[0], dict(x, sure=ls[1], lang=lang)
        else:
            s = _base_score(x)
        part = PART_RE.search(x["title"])
        if rt:
            ratio = d / rt
            if 0.93 <= ratio <= 1.07:
                s += 50
            elif 0.85 <= ratio <= 1.3:
                s += 32
            elif part and 0.3 <= ratio < 0.85:
                s += 35
            elif d >= 50 * 60 and 0.8 <= ratio <= 1.45:
                s += 10
            else:
                continue
        else:
            if d >= 60 * 60:
                s += 40
            elif part and d >= 30 * 60:
                s += 30
            else:
                continue
        # 'Фильм "13 этаж" ... на тему "Матрица реальности"': the quoted name first is another film
        quoted = re.findall(r"[\"«“]([^\"»”]{2,60})[\"»”]", x["title"])
        if quoted and not _has_title(quoted[0], titles):
            s -= 40
        years = [int(y) for y in re.findall(r"(?<!\d)(19\d\d|20\d\d)(?!\d)", x["title"])]
        exact = bool(year and year in years)
        if year and years:      # the film's own year counts most: "Премьера 2025" on a re-upload of an old namesake
            s += 30 if exact else 5 if any(abs(y - year) <= 1 for y in years) else -40
        # a sequel / other film with the same word in its name: "Матрица: Перезагрузка"
        rest = norm(x["title"]).replace(norm(title), " ", 1)
        if re.search(r"(?<!\d)[2-9](?!\d)|перезагрузк|революц|воскрешен|возвращен|продолжени|reloaded|revolutions|"
                     r"resurrections|returns", rest, re.I) and not part:
            s -= 30
        cam = bool(CAM.search(x["title"]))
        if cam:
            s -= 20                   # allowed by the setting: still after the normal copies
        x = dict(x, score=round(s, 1), cam=cam, exact=exact,
                 part=int(next(g for g in part.groups() if g)) if part else None)
        good.append(x)
    if any(x["exact"] for x in good):          # copies named with the right year exist: the rest may be a namesake
        for x in good:
            if not x["exact"]:
                x["score"] = round(x["score"] - 20, 1)
    good.sort(key=lambda x: -x["score"])
    # films in parts ("1 серия", "2 серия" on the same channel) -> one variant with parts
    out, used = [], set()
    for x in good:
        if x["url"] in used:
            continue
        if x["part"]:
            same = [y for y in good if y["part"] and y["channel"] == x["channel"] and y["site"] == x["site"]
                    and y["url"] not in used]
            byp = {}
            for y in sorted(same, key=lambda y: -y["score"]):
                byp.setdefault(y["part"], y)
            if 1 in byp and len(byp) >= 2:
                parts = [byp[k] for k in sorted(byp)]
                for y in parts:
                    used.add(y["url"])
                out.append(dict(parts[0], parts=[{"url": y["url"], "title": y["title"], "duration": y["duration"]}
                                                  for y in parts],
                                duration=sum(y["duration"] for y in parts)))
                continue
            if x["part"] != 1:
                continue            # lone "2 серия" is useless
        used.add(x["url"])
        out.append(x)
    out = _verify_lang([x for x in out if x["score"] >= 40], lang) if lang else \
        _verify([x for x in out if x["score"] >= 30])[:14]
    out = _judge(out)
    _store(key, out)
    return _pick(out, no_cam)


def find_episode(title, season, ep, orig=None, runtime=None, anime=False, no_cam=True, lang=None, olang=None, otitle=None):
    key = f"ep3:{title}:{season}:{ep}" + (f":{lang}" if lang else "")
    with _lock:
        hit = _cache.get(key)
    if hit and time.time() - hit[0] < (DISK_TTL if hit[1] else TTL):    # "not found" is retried after TTL
        return _pick(hit[1], no_cam)
    season, ep = int(season or 1), int(ep)
    short = _short_titles(title)
    titles = [t for t in (title, orig, otitle, *short) if t]
    queries = []
    for t in [title] + short[-1:]:
        if anime:
            queries.append(f"{t} {ep} серия" + (f" {season} сезон" if season > 1 else ""))
        else:
            queries.append(f"{t} {season} сезон {ep} серия")
            if season == 1:
                queries.append(f"{t} {ep} серия")
    found = _search(_lang_queries(title, orig, otitle, None, lang, olang, (season, ep)), ya_n=3) if lang else _search(queries)
    ep_re = re.compile(rf"(?<!сезон )(?<!сезон)(?<!season )(?<!\d){ep}\s*(?:-?я\s*)?(?:серия|эпизод|episode|ep\b)|(?:серия|эпизод|episode|ep\.?)\s*{ep}(?!\d)|"
                       rf"s0?{season}\s*e0?{ep}(?!\d)|(?<!\d){season}x0?{ep}(?!\d)", re.I)
    min_d = max(15 * 60, int((runtime or 0) * 60 * 0.6)) if not anime else 15 * 60
    rng_re = re.compile(r"(?:серии|эпизоды|episodes)\s*(\d{1,3})\s*[-–—]\s*(\d{1,3})", re.I)
    good = []
    for x in found:
        t = re.sub(r"[_.]+", " ", x["title"])      # "Друзья_1_сезон_-_1_серия.mp4"
        if BAD.search(t) or not _has_title(t, titles) or _part_of_other(t, titles):
            continue
        rng = rng_re.search(t)
        if rng:                     # "1 сезон, серии 1-4": several episodes in one video
            a, b = int(rng.group(1)), int(rng.group(2))
            if not (a <= ep <= b) or b <= a or x["duration"] < min_d * (b - a + 1) * 0.7:
                continue
            x = dict(x, offset=int((ep - a) / (b - a + 1) * x["duration"]), range=[a, b])
        elif not ep_re.search(t) or x["duration"] < min_d:
            continue
        elif runtime and not anime and x["duration"] > runtime * 60 * 1.7:
            continue                    # an hour-long video is not a 25-minute episode
        m = re.search(r"(?<!\d)(\d{1,2})\s*(?:-?й\s*)?сезон|сезон\s*(\d{1,2})|season\s*(\d{1,2})|s(\d{1,2})e\d", t, re.I)
        if m:
            sn = int(next(g for g in m.groups() if g))
            if sn != season:
                continue
        elif season > 1 and not anime:
            continue
        if lang:
            ls = _lang_score(x, lang, olang)
            if not ls or _other_name(t, titles):
                continue
            x = dict(x, sure=ls[1], lang=lang)
        s = (ls[0] if lang else _base_score(x)) + (10 if m else 0) - (12 if x.get("range") else 0) - (30 if _longer_name(t, titles) else 0)
        if runtime and not x.get("range") and 0.8 <= x["duration"] / (runtime * 60) <= 1.4:
            s += 20
        cam = bool(CAM.search(t))
        good.append(dict(x, score=round(s - (20 if cam else 0), 1), cam=cam))
    good.sort(key=lambda x: -x["score"])
    out = _verify_lang([x for x in good if x["score"] >= 15], lang) if lang else \
        _verify([x for x in good if x["score"] >= 15])[:14]
    _store(key, out)
    return _pick(out, no_cam)


def video_search(q, series=False, no_cam=True):
    """Plain search on the video sites by what was typed: for videos the film catalogs do not know.
    Keeps long videos whose title has (almost) all the words of the query, most watched first."""
    words = [w for w in norm(q).split() if len(w) > 2]
    key = f"vs:{norm(q)}:{series}"
    with _lock:
        hit = _cache.get(key)
    if hit and time.time() - hit[0] < (DISK_TTL if hit[1] else TTL):
        return hit[1]
    found = _search([q, q + (" сериал" if series else " фильм")], ya_n=2)
    out, seen = [], set()
    for x in found:
        d = x.get("duration") or 0
        if d and d < (15 if series else 40) * 60:
            continue
        t = " " + norm(x["title"]) + " "
        hit = sum(w in t for w in words)
        if words and hit < max(1, len(words) - 1):          # one word may be missing or spelt differently
            continue
        cam = bool(CAM.search(x["title"]))
        if (no_cam and cam) or x["url"] in seen:
            continue
        seen.add(x["url"])
        out.append(dict(x, score=round(hit * 10 + min(x.get("views") or 0, 10 ** 7) / 10 ** 6, 1), cam=cam))
    out.sort(key=lambda x: -x["score"])
    out = out[:15]
    _store(key, out)
    return out
