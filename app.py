"""ShelfCheck. One local library shared by all browsers on the LAN."""

import copy
import json
import mimetypes
import os
import re
import sys
import threading
import time
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parent / "vendor"))
import sources

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
ARTWORK = json.loads((ROOT / "artwork.json").read_text())
DATA = Path(os.getenv("DATA_DIR", ROOT / "data"))
DATA.mkdir(exist_ok=True, parents=True)
LOCK = threading.RLock()
refreshing = threading.Lock()


def read(name, default):
    file = DATA / name
    return json.loads(file.read_text()) if file.exists() else default


def save(name, state):
    tmp = DATA / (name + ".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False))
    tmp.replace(DATA / name)


catalog = json.loads((ROOT / "catalogue.json").read_text())
for key, existing in read("catalogue.json", {}).items():
    if key not in catalog:
        catalog[key] = existing
        continue
    # Keep newer publication dates and user-added seasons over bundled data.
    seed = catalog[key]
    books = {b["isbn"]: b for b in seed["books"]}
    for b in existing["books"]:
        if b["isbn"] in books and b["date"] == books[b["isbn"]]["date"]:
            b["image"] = books[b["isbn"]]["image"]
        books[b["isbn"]] = b
    seed["books"] = sorted(
        books.values(), key=lambda b: (b["kind"] != seed["kind"], float(b["n"]))
    )
    seed["seasons"].extend(existing["seasons"][len(seed["seasons"]) :])
    for field in ("partial", "checked"):
        if field in existing:
            seed[field] = existing[field]
personal = read("library.json", dict(following=[], owned=[], watched=[]))
cache = {}


def snapshot():
    with LOCK:
        return copy.deepcopy(
            dict(
                series=catalog,
                library=personal,
                today=date.today().isoformat(),
                refreshing=refreshing.locked(),
                checking=list(checking),
            )
        )


def refresh():
    if not refreshing.acquire(False):
        return
    try:
        with LOCK:
            keys = [k for k in personal["following"] if k not in checking]
        for key in keys:
            with LOCK:
                s = copy.deepcopy(catalog[key])
            try:
                books, partial = sources.discover(s)
            except Exception as error:
                print("Catalogue lookup failed", key, error, flush=True)
                books, partial = s["books"], True
            with LOCK:
                catalog[key].update(
                    books=books, partial=partial, checked=int(time.time())
                )
                save("catalogue.json", catalog)
    finally:
        refreshing.release()


def schedule():
    while True:
        with LOCK:
            due = any(
                time.time() - catalog[k].get("checked", 0) > 86400
                for k in personal["following"]
                if k not in checking
            )
        if due:
            refresh()
        time.sleep(1800)


def mark(key, items, on):
    current = set(personal[key])
    edited = sorted(current.union(items) if on else current.difference(items))
    save("library.json", {**personal, key: edited})
    personal[key] = edited


def anime_info(aid, dub, number=1):
    if not re.fullmatch(r"[1-9]\d{0,7}", aid):
        raise ValueError("Enter a numeric AniList anime ID.")
    query = """query ($id: Int) { Media(id: $id, type: ANIME) {
      id coverImage { extraLarge } bannerImage startDate { year }
      averageScore genres status source description(asHtml: false)
    } }"""
    request = sources.Request(
        "https://graphql.anilist.co",
        json.dumps({"query": query, "variables": {"id": int(aid)}}).encode(),
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "ShelfCheck/1.0",
        },
    )
    try:
        with sources.urlopen(request, timeout=10) as response:
            media = json.load(response)["data"]["Media"]
        image = media["coverImage"]["extraLarge"]
        if not image or not image.startswith("https://s4.anilist.co/"):
            raise ValueError()
    except Exception as e:
        raise ValueError(
            "Cannot load this AniList season. Check the ID and try again."
        ) from e
    year = media["startDate"]["year"]
    poster = dict(
        number=number, image=image, dub={"yes": True, "no": False}.get(dub), al=int(aid)
    )
    if media["status"] == "NOT_YET_RELEASED":
        poster.update(upcoming=True, year=year or "Announced")
    desc = sources.BeautifulSoup(media["description"] or "", "html.parser").get_text(
        " ", strip=True
    )
    if len(desc) > 270:
        desc = desc[:270].rsplit(" ", 1)[0] + "…"
    info = dict(
        al=int(aid),
        alScore=media["averageScore"],
        source=media.get("source"),
        year=year or "",
        genres=media["genres"][:3],
        description=desc,
    )
    if media["bannerImage"]:
        info["banner"] = media["bannerImage"]
    return poster, info


def add_series(data):
    title = data["title"].strip()
    kind = data["kind"]
    if not 2 <= len(title) <= 150 or kind not in ("manga", "novel", "anime"):
        raise ValueError("Check the title and format.")
    s = dict(title=title, kind=kind, custom=True, books=[], seasons=[], genres=[])
    if data.get("anilist", "").strip():
        poster, meta = anime_info(data["anilist"].strip(), data.get("dub"))
        s.update(meta, seasons=[poster])
    if kind == "anime":
        if not s["seasons"]:
            raise ValueError("Enter the AniList ID of the first season.")
        books, partial = [], False
    else:
        books, partial = sources.discover(s)
        if not books:
            raise ValueError(
                "No verified UK print volumes found. Try the exact English series title without a volume number."
            )
    s.update(books=books, partial=partial, checked=int(time.time()))
    with LOCK:
        if any(
            sources.normalize(series["title"]) == sources.normalize(title)
            for series in catalog.values()
        ):
            raise ValueError(
                "This series is already in the catalogue. Open it from search to follow it."
            )
        key = uuid4().hex[:12]
        catalog[key] = s
        save("catalogue.json", catalog)
        mark("following", [key], True)
    return {"id": key}


# Store a bounded set of suggestions so a click uses server-verified metadata.
suggestions = {}
checking = set()


def search(query):
    text = query.strip()
    if not 2 <= len(text) <= 120 or not sources.search_key(text):
        return []
    key = text.casefold()
    with LOCK:
        stamp, hits = suggestions.get(key, (0, []))
    if time.monotonic() - stamp > 900 or not stamp:
        hits = sources.search_titles(text)
        with LOCK:
            if len(suggestions) >= 100:
                suggestions.pop(next(iter(suggestions)))
            suggestions[key] = (time.monotonic(), hits)
    return [
        {
            k: h.get(k)
            for k in ("title", "formats", "image", "year", "anilist", "format", "kitsu")
        }
        for h in hits
    ]


def import_print(key):
    try:
        with LOCK:
            series = copy.deepcopy(catalog[key])
        books, partial = sources.discover(series)
        with LOCK:
            if series.get("provider"):
                catalog[key]["provider"] = series["provider"]
            catalog[key].update(books=books, partial=partial, checked=int(time.time()))
            save("catalogue.json", catalog)
    except Exception as exc:
        print("UK print search failed", key, exc, flush=True)
        with LOCK:
            catalog[key]["partial"] = True
    finally:
        with LOCK:
            checking.discard(key)


def has_season(series, hit):
    aid = hit.get("anilist")
    if aid and str(series.get("al")) == aid:
        return True
    return any(
        (aid and (str(season.get("al")) == aid or f"al{aid}." in season["image"]))
        or (hit.get("kitsu") and hit["kitsu"] == season.get("kitsu"))
        for season in series["seasons"]
    )


def quick_add(data):
    with LOCK:
        _, hits = suggestions.get(data["query"].strip().casefold(), (0, []))
        hit = next((h for h in hits if h["title"] == data["title"]), None)
        if not hit:
            raise ValueError("Search again to update this result.")
    season_key = data.get("seasonOf")
    anime = "anime" in hit["formats"]
    if season_key and (not anime or season_key not in catalog):
        raise ValueError("Select an anime season.")
    info = dict(year=hit["year"], genres=[], banner=hit.get("banner"))
    poster = None
    if anime:
        if hit.get("anilist"):
            try:
                poster, info = anime_info(hit["anilist"], data.get("dub"))
            except ValueError:
                pass
        if not poster:
            poster = dict(
                number=1,
                image=hit["poster"],
                dub={"yes": True, "no": False}.get(data.get("dub")),
            )
            if hit.get("anilist"):
                poster["al"] = int(hit["anilist"])
            if hit.get("upcoming"):
                poster.update(upcoming=True, year=hit["year"] or "Announced")
        if hit.get("kitsu"):
            poster["kitsu"] = hit["kitsu"]
    with LOCK:
        if season_key:
            series = catalog[season_key]
            if has_season(series, hit):
                raise ValueError("This season is already on your shelf.")
            if not series["seasons"]:
                series.update(info)
            poster["number"] = len(series["seasons"]) + 1
            series["seasons"].append(poster)
            save("catalogue.json", catalog)
            return {"id": season_key}
        for key, series in catalog.items():
            if sources.search_key(hit["title"]) == sources.search_key(
                series["title"]
            ) or (anime and has_season(series, hit)):
                mark("following", [key], True)
                return {"id": key}
        key = uuid4().hex[:12]
        # Keep checking for a UK print edition even if only an anime is listed.
        kind = (
            "novel"
            if hit["kind"] == "novel" or info.get("source") == "LIGHT_NOVEL"
            else "manga"
        )
        catalog[key] = dict(
            **info,
            title=hit["title"],
            kind=kind,
            custom=True,
            books=[],
            poster=hit["poster"],
            seasons=[poster] if poster else [],
        )
        save("catalogue.json", catalog)
        mark("following", [key], True)
        checking.add(key)
    threading.Thread(target=import_print, args=(key,), daemon=True).start()
    return {"id": key}


def action(path, d):
    if path == "search":
        return search(d["query"])
    if path == "pick":
        return quick_add(d)
    if path == "refresh":
        threading.Thread(target=refresh, daemon=True).start()
        return {}
    if path == "add":
        return add_series(d)
    key = d["id"]
    if key not in catalog:
        raise ValueError("Unknown series")
    if path == "prices":
        isbn = d["isbn"]
        if not any(b["isbn"] == isbn for b in catalog[key]["books"]):
            raise ValueError("Unknown ISBN")
        if time.time() - cache.get(isbn, {}).get("at", 0) > 900:
            cache[isbn] = sources.quotes(isbn)
        return cache[isbn]
    with LOCK:
        s = catalog[key]
        if path == "season":
            aid = d["anilist"].strip()
            if not re.fullmatch(r"\d{1,8}", aid):
                raise ValueError("Enter a numeric AniList anime ID.")
        else:
            on = d["on"]
            if not isinstance(on, bool):
                raise ValueError("Choose a status")
            if path == "follow":
                mark("following", [key], on)
            elif path == "watch":
                number = d["number"]
                if not any(
                    v["number"] == number and not v.get("upcoming")
                    for v in s["seasons"]
                ):
                    raise ValueError("Season unavailable")
                mark("watched", [f"{key}-{number}"], on)
            elif path == "own":
                items = d["items"]
                known = {
                    v["isbn"]
                    for v in s["books"]
                    if not on or v["date"] <= date.today().isoformat()
                }
                if not isinstance(items, list) or not items or not set(items) <= known:
                    raise ValueError("Select released print volumes.")
                mark("owned", items, on)
            else:
                raise ValueError("Unknown action")
            return copy.deepcopy(personal)
    poster, meta = anime_info(aid, d.get("dub"))
    with LOCK:
        if s.get("al") == int(aid) or any(
            t["image"] == poster["image"]
            or t.get("al") == int(aid)
            or f"al{aid}." in t["image"]
            for t in s["seasons"]
        ):
            raise ValueError("Season already added.")
        if not s["seasons"]:
            s.update(meta)
        poster["number"] = len(s["seasons"]) + 1
        s["seasons"].append(poster)
        save("catalogue.json", catalog)
    return {}


class Handler(BaseHTTPRequestHandler):
    def send(self, obj, status=200, ctype="application/json"):
        data = (
            obj
            if isinstance(obj, bytes)
            else json.dumps(obj, ensure_ascii=False).encode()
        )
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header(
            "Cache-Control",
            "public, max-age=86400" if ctype.startswith("image/") else "no-store",
        )
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' https:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'",
        )
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/api/library":
            return self.send(snapshot())
        f = (WEB / ("index.html" if path == "/" else path.lstrip("/"))).resolve()
        # A source checkout contains image references only. Prefer local copies
        # when present, otherwise redirect only known filenames to their source.
        if path.startswith("/images/") and not f.is_file():
            target = ARTWORK.get(path.removeprefix("/images/"), "")
            if target.startswith("https://"):
                self.send_response(302)
                self.send_header("Location", target)
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
        if WEB not in f.parents or not f.is_file():
            return self.send_error(404)
        self.send(
            f.read_bytes(),
            ctype=mimetypes.guess_type(f)[0] or "application/octet-stream",
        )

    def do_POST(self):
        origin = self.headers.get("Origin")
        if self.headers.get_content_type() != "application/json" or (
            origin and urlsplit(origin).netloc != self.headers.get("Host")
        ):
            return self.send_error(403)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 1 <= length <= 32768:
                raise ValueError("Invalid request")
            data = json.loads(self.rfile.read(length))
            self.send(action(self.path.removeprefix("/api/"), data))
        except (KeyError, AttributeError, TypeError, ValueError) as e:
            self.send(dict(error=str(e)), 400)
        except Exception as e:
            print("Request failed", e, flush=True)
            self.send(
                dict(
                    error="Could not complete the request. Check the server log and retry."
                ),
                502,
            )


if __name__ == "__main__":
    server = ThreadingHTTPServer(
        (os.getenv("BIND", "127.0.0.1"), int(os.getenv("PORT", "8092"))), Handler
    )
    threading.Thread(target=schedule, daemon=True).start()
    server.serve_forever()
