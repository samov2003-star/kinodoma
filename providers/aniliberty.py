"""AniLiberty (AniLibria voiceover): public API aniliberty.top, HLS 480/720/1080."""
import urllib.parse

from . import good_match, http_json

API = "https://aniliberty.top/api/v1"


class AniLiberty:
    id = "aniliberty"
    name = "AniLiberty"

    def find(self, meta):
        seen, out = set(), []
        for q in (meta.get("russian"), meta.get("name")):
            if not q:
                continue
            try:
                hits = http_json(f"{API}/app/search/releases?query={urllib.parse.quote(q)}")
            except Exception:
                continue
            for h in hits:
                if h["id"] in seen:
                    continue
                seen.add(h["id"])
                nm = h.get("name") or {}
                score = good_match(meta, [nm.get("main"), nm.get("english"), nm.get("alternative")], h.get("year"))
                if score >= 0.72:
                    main = nm.get("main") or ""
                    extra = main.split(" — ", 1)[1] if " — " in main else ""
                    out.append({"pid": str(h["id"]), "dub": "AniLibria" + (f" ({extra})" if extra else ""), "title": nm.get("main") or "",
                                "year": h.get("year"), "episodes": h.get("episodes_total") or 0,
                                "score": score})
        return sorted(out, key=lambda v: v["score"], reverse=True)[:3]

    def episodes(self, pid):
        r = http_json(f"{API}/anime/releases/{pid}")
        eps = []
        for e in r.get("episodes") or []:
            streams = {q: e.get(f"hls_{q}") for q in ("1080", "720", "480") if e.get(f"hls_{q}")}
            if not streams:
                continue
            n = e.get("ordinal") or len(eps) + 1
            n = int(n) if float(n).is_integer() else n
            eps.append({"n": n, "name": e.get("name") or "", "streams": streams, "kind": "m3u8",
                        "headers": {"Referer": "https://aniliberty.top/"}})
        return sorted(eps, key=lambda e: float(e["n"]))
