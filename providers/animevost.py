"""AnimeVost voiceover: public API (mirror api.animetop.info), MP4 480/720."""
import re

from . import good_match, http_json

APIS = ["https://api.animetop.info/v1", "https://api.animevost.org/v1"]


def _api(path, data):
    last = None
    for base in APIS:
        try:
            return http_json(f"{base}/{path}", data=data)
        except Exception as e:      # mirror down / bad certificate -> next mirror
            last = e
    raise last


class AnimeVost:
    id = "animevost"
    name = "AnimeVost"

    def find(self, meta):
        seen, out = set(), []
        for q in (meta.get("russian"), meta.get("name")):
            if not q:
                continue
            try:
                hits = _api("search", {"name": q}).get("data") or []
            except Exception:
                continue
            for h in hits:
                if h["id"] in seen:
                    continue
                seen.add(h["id"])
                title = re.sub(r"\[.*?\]", "", h.get("title") or "").strip()
                names = [t.strip() for t in title.split(" / ")]
                score = good_match(meta, names, h.get("year"))
                if score >= 0.72:
                    m = re.search(r"\[(?:[\d\-]+ )?из (\d+)", h.get("title") or "")
                    out.append({"pid": str(h["id"]), "dub": "AnimeVost", "title": names[0],
                                "year": int(h.get("year") or 0), "episodes": int(m.group(1)) if m else 0,
                                "score": score})
        return sorted(out, key=lambda v: v["score"], reverse=True)[:3]

    def episodes(self, pid):
        pl = _api("playlist", {"id": pid})
        eps = []
        for e in pl:
            m = re.search(r"(\d+(?:\.\d+)?)", e.get("name") or "")
            n = float(m.group(1)) if m else len(eps) + 1
            n = int(n) if float(n).is_integer() else n
            streams = {}
            if e.get("hd"):
                streams["720"] = e["hd"]
            if e.get("std"):
                streams["480"] = e["std"]
            eps.append({"n": n, "name": e.get("name") or "", "streams": streams, "kind": "mp4",
                        "headers": {}, "preview": e.get("preview")})
        return sorted(eps, key=lambda e: float(e["n"]) if str(e["n"]).replace(".", "").isdigit() else 0)
