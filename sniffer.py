"""Find video streams on sites yt-dlp does not support (anime/fandub players like Kodik, Aniboom...).

Opens the page in a real browser (Helium, else Edge), presses play, and records every
.m3u8 / .mp4 / .mpd request the page or its player iframes make, with the headers needed
to download them later.
"""
import re
import threading
import time
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

HELIUM = r"C:\Users\Admin\Helium\chrome.exe"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/157.0.0.0 Safari/537.36")

STREAM_RE = re.compile(r"\.(m3u8|mp4|mpd|webm)(\?|$|:)|:hls:|/manifest|playlist\.m3u8", re.I)
AD_RE = re.compile(r"(doubleclick|googlesyndication|adfox|yandex\.ru/ads|vast|/ads?/|adriver|"
                   r"mc\.yandex|preroll|advert|betting|casino)", re.I)
QUALITIES = [2160, 1440, 1080, 720, 480, 360, 240]


def _launch(p, headless):
    try:
        return p.chromium.launch(headless=headless, executable_path=HELIUM,
                                 args=["--autoplay-policy=no-user-gesture-required", "--mute-audio"])
    except Exception:
        return p.chromium.launch(headless=headless, channel="msedge",
                                 args=["--autoplay-policy=no-user-gesture-required", "--mute-audio"])


def _quality_of(url):
    for q in QUALITIES:
        if re.search(rf"(?<!\d){q}(?=p|\.mp4|\.mpd|/|\.m3u8|_|-|\?|$)", url):
            return q
    return 0


class Sniff:
    """One sniffing session. Runs in its own thread; read .candidates / .status."""

    def __init__(self, url, visible=False, timeout=None, referer=None, quick=False):
        self.url = url
        self.referer = referer
        self.quick = quick            # embedded player page: stop as soon as a stream is found
        self.visible = visible
        self.timeout = timeout or (600 if visible else 45)
        self.candidates = {}          # url -> dict
        self.title = ""
        self.status = "starting"      # starting | running | done | error
        self.error = ""
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self.thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self.thread.start()
        return self

    def stop(self):
        self._stop.set()

    def wait(self):
        self.thread.join()
        return self

    # ---- results -------------------------------------------------------
    def best(self):
        c = self.sorted_candidates()
        return c[0] if c else None

    def sorted_candidates(self):
        with self._lock:
            items = list(self.candidates.values())
        return sorted(items, key=lambda c: c["score"], reverse=True)

    # ---- internals -----------------------------------------------------
    def _add(self, req, ctx):
        u = req.url
        if not STREAM_RE.search(u) or AD_RE.search(u) or u.startswith("blob:"):
            return
        base = u.split("?")[0]
        with self._lock:
            if any(c["url"].split("?")[0] == base for c in self.candidates.values()):
                return
        h = {k.lower(): v for k, v in req.headers.items()}
        headers = {"User-Agent": UA}
        if h.get("referer"):
            headers["Referer"] = h["referer"]
        if h.get("origin"):
            headers["Origin"] = h["origin"]
        kind = "m3u8" if ("m3u8" in u.lower() or ":hls:" in u) else (
            "mpd" if ".mpd" in u.lower() else "mp4")
        cand = {"url": u, "kind": kind, "headers": headers, "quality": _quality_of(u),
                "host": urlparse(u).netloc, "master": False, "size": 0, "score": 0,
                "checked": False}
        with self._lock:
            self.candidates[u] = cand

    def _check(self, ctx):
        """Look inside new candidates: master playlist? size? higher quality available?"""
        for cand in list(self.candidates.values()):
            if cand["checked"]:
                continue
            cand["checked"] = True
            try:
                cookies = ctx.cookies(cand["url"])
                if cookies:
                    cand["headers"]["Cookie"] = "; ".join(f"{c['name']}={c['value']}" for c in cookies)
            except Exception:
                pass
            try:
                if cand["kind"] == "m3u8":
                    r = ctx.request.get(cand["url"], headers=cand["headers"], timeout=10000)
                    body = r.text()[:20000] if r.ok else ""
                    if not body.startswith("#EXTM3U"):
                        cand["score"] = -1
                        continue
                    cand["master"] = "#EXT-X-STREAM-INF" in body
                    hs = [int(x) for x in re.findall(r"RESOLUTION=\d+x(\d+)", body)]
                    if hs:
                        cand["quality"] = max(hs)
                    elif not cand["master"]:
                        self._try_upgrade(ctx, cand)
                elif cand["kind"] == "mp4":
                    r = ctx.request.head(cand["url"], headers=cand["headers"], timeout=10000)
                    cand["size"] = int(r.headers.get("content-length", 0) or 0)
                    ctype = r.headers.get("content-type", "")
                    is_video = ctype.startswith("video/") or "octet-stream" in ctype
                    if not r.ok or not is_video or cand["size"] < 3_000_000:   # not video / ad clip
                        cand["score"] = -1
                        continue
            except Exception:
                pass
            # highest quality first; the stream type only breaks ties
            cand["score"] = (cand["quality"] or 400) + (
                60 if cand["master"] else 40 if cand["kind"] == "m3u8" else
                30 if cand["kind"] == "mp4" else 0) + cand["size"] / 1e9

    def _try_upgrade(self, ctx, cand):
        """Players often ask only for 480/720; try the same link with a higher number."""
        q = cand["quality"]
        if not q:
            return
        for q2 in QUALITIES:
            if q2 <= q:
                break
            u2 = re.sub(rf"(?<!\d){q}(?=p|\.mp4|/|\.m3u8|_|-|$)", str(q2), cand["url"], count=1)
            if u2 == cand["url"]:
                continue
            try:
                r = ctx.request.get(u2, headers=cand["headers"], timeout=8000)
                if r.ok and r.text()[:7] == "#EXTM3U":
                    cand["url"], cand["quality"] = u2, q2
                    return
            except Exception:
                pass

    def _press_play(self, page):
        try:
            boxes = []
            for sel in ("video", "iframe", "[class*=player]", "[id*=player]"):
                for el in page.query_selector_all(sel)[:10]:
                    b = el.bounding_box()
                    if b and b["width"] > 250 and b["height"] > 140:
                        boxes.append(b)
            if boxes:
                b = max(boxes, key=lambda b: b["width"] * b["height"])
                page.mouse.click(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)
            else:                       # the page is the player itself: click the middle
                vp = page.viewport_size or {"width": 1280, "height": 800}
                page.mouse.click(vp["width"] / 2, vp["height"] / 2)
        except Exception:
            pass
        for fr in page.frames:
            try:
                fr.evaluate("document.querySelectorAll('video').forEach(v=>{v.muted=true;v.play()})")
            except Exception:
                pass

    def _run(self):
        self.status = "running"
        browser = None
        try:
            with sync_playwright() as p:
                browser = _launch(p, headless=not self.visible)
                ctx = browser.new_context(user_agent=UA, viewport={"width": 1280, "height": 800},
                                          locale="ru-RU")
                page = ctx.new_page()

                def on_page(pg):            # ad pop-ups opened by clicks
                    if pg is not page and not self.visible:
                        try:
                            pg.close()
                        except Exception:
                            pass
                ctx.on("page", on_page)
                ctx.on("request", lambda r: self._add(r, ctx))
                try:
                    page.goto(self.url, wait_until="domcontentloaded", timeout=45000,
                              referer=self.referer)
                except Exception:
                    pass
                try:
                    self.title = page.title()
                except Exception:
                    pass
                start = time.time()
                clicks = 0
                while not self._stop.is_set() and time.time() - start < self.timeout:
                    if self.visible and not browser.is_connected():
                        break
                    if self.visible and page.is_closed():
                        break
                    if not self.visible and clicks < 4 and time.time() - start > (1.5 if self.quick else 3) + clicks * 4:
                        self._press_play(page)
                        clicks += 1
                    self._check(ctx)
                    if not self.visible:
                        good = [c for c in self.candidates.values() if c["score"] >= 100]
                        if good and (self.quick or time.time() - start > 10):
                            break
                    try:
                        page.wait_for_timeout(1000)
                    except Exception:
                        time.sleep(1)
                        if self.visible:
                            break
                try:
                    self._check(ctx)
                    t = page.title()
                    if t:
                        self.title = t
                except Exception:
                    pass
                try:
                    browser.close()
                except Exception:
                    pass
            self.status = "done"
        except Exception as e:
            self.status, self.error = "error", str(e)[:300]
        finally:
            try:
                if browser and browser.is_connected():
                    browser.close()
            except Exception:
                pass
