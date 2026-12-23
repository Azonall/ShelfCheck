"""ShelfCheck. One local library shared by all browsers on the LAN."""

import atexit
import base64
import hmac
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
import household
import providers
import amazon_uk
from store import Store

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
VERSION = (ROOT / "VERSION").read_text().strip()
VERSION_URL = "https://raw.githubusercontent.com/Azonall/ShelfCheck/main/VERSION"


def version_number(value):
    if not re.fullmatch(r"(?:0|[1-9][0-9]*)(?:[.](?:0|[1-9][0-9]*)){2}", value):
        raise ValueError("Invalid ShelfCheck version")
    return tuple(map(int, value.split(".")))


def check_version():
    try:
        with sources.urlopen(VERSION_URL, timeout=5) as response:
            latest = response.read(128).decode("ascii").strip()
        newer = version_number(latest) > version_number(VERSION)
        return dict(current=VERSION, latest=latest, newer=newer)
    except (OSError, ValueError):
        return dict(current=VERSION, latest=None)


DATA = Path(os.getenv("DATA_DIR", ROOT / "data"))
LOCK = threading.RLock()
refreshing = threading.Lock()
# Only used to convert a pre-SQLite library on first start. See README.
LEGACY_ARTWORK = ROOT / "legacy" / "artwork.json"
legacy_artwork = (
    json.loads(LEGACY_ARTWORK.read_text()) if LEGACY_ARTWORK.exists() else {}
)
STORE = Store(DATA, legacy_artwork)
providers.load(DATA)
atexit.register(STORE.close)
catalog = STORE.load_catalog()
personal = STORE.load_personal()
cache = {}


def slot(key, kind, n):
    return f"slot:{key}:{kind}:{n}"


def editions(key, series):
    groups = {}
    for b in series["books"]:
        groups.setdefault(slot(key, b["kind"], b["n"]), set()).add(b["isbn"])
    return groups


def library_view():
    # Only a unique edition can inherit ownership from a numbered space.
    owned = set(personal["owned"])
    if any(code.startswith("slot:") for code in owned):
        for key, series in catalog.items():
            for claim, codes in editions(key, series).items():
                if claim in owned and len(codes) == 1:
                    owned.update(codes)
    return {**personal, "owned": sorted(owned)}


def snapshot():
    with LOCK:
        return copy.deepcopy(
            dict(
                version=VERSION,
                household=household.read(STORE), availableChannels=household.channels(),
                profile=providers.public(),
                reports=STORE.reports(),
                series={key: dict(series, shelfKey=key, gaps=[
                    dict(kind=k, n=str(n), slot=slot(key, k, n))
                    for k, n in sources.shelf_gaps(series, series["books"])])
                        for key, series in catalog.items()},
                library=library_view(),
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
                    books=books, partial=partial, checked=int(time.time()),
                    gapOffset=s.get("gapOffset", 0), printVersion=VERSION,
                )
                STORE.save_series(key, catalog[key])
    finally:
        refreshing.release()


def needs_print_check(series):
    if time.time() - series.get("checked", 0) > 86400:
        return True
    return (
        series.get("printVersion") != VERSION
        and ((series["kind"] != "anime" and not series["books"])
             or any(sources.missing_volumes(series["books"]))
             or (not series["books"] and bool(sources.shelf_gaps(series, []))))
    )


def schedule():
    while True:
        with LOCK:
            due = any(
                needs_print_check(catalog[k])
                for k in personal["following"]
                if k not in checking
            )
            STORE.backup_if_due()
        if due:
            refresh()
        time.sleep(1800)


def mark(key, items, on, replace=()):
    current = set(personal[key]).difference(replace)
    edited = sorted(current.union(items) if on else current.difference(items))
    updated = {**personal, key: edited}
    STORE.save_personal(updated)
    personal.update(updated)


def anime_info(aid, dub, number=1):
    if not providers.enabled("anilist"):
        raise ValueError("Enable AniList in your profile.")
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
    if data.get("count") and kind != "anime":
        count = int(data["count"])
        if not 1 <= count <= 1000:
            raise ValueError("Choose 1–1000 volumes.")
        s["volumeCounts"] = {kind: count}
    if data.get("anilist", "").strip():
        poster, meta = anime_info(data["anilist"].strip(), data.get("dub"))
        s.update(meta, seasons=[poster])
    if kind == "anime":
        if not s["seasons"]:
            raise ValueError("Enter the AniList ID of the first season.")
        books, partial = [], False
    elif s.get("volumeCounts"):
        books, partial = [], True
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
        STORE.save_series(key, s)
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
        root = ROOTS.get(sources.search_key(text)) if "anime" in providers.profile["formats"] else None
        try:
            hits = sources.search_titles(text)
        except ValueError:
            if not root:
                raise
            hits = []
        if root:
            for h in hits:
                if str(h.get("anilist")) == str(root[0]):
                    h["title"] = root[1]
        if root and not any(str(h.get("anilist")) == str(root[0]) for h in hits):
            hits.insert(0, dict(title=root[1], anilist=str(root[0]), formats=["anime","manga"],
                                kind="manga", format="TV", year="", image=legacy_artwork.get(f"al{root[0]}.jpg"), poster=legacy_artwork.get(f"al{root[0]}.jpg")))
        with LOCK:
            if len(suggestions) >= 100:
                suggestions.pop(next(iter(suggestions)))
            for h in hits:
                h["formats"] = [f for f in h["formats"] if f in providers.profile["formats"]]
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
            catalog[key].update(
                books=books, partial=partial, checked=int(time.time()),
                gapOffset=series.get("gapOffset", 0), printVersion=VERSION,
            )
            STORE.save_series(key, catalog[key])
    except Exception as exc:
        print("UK print search failed", key, exc, flush=True)
        with LOCK:
            catalog[key]["partial"] = True
            STORE.save_series(key, catalog[key])
    finally:
        with LOCK:
            checking.discard(key)


def has_season(series, hit):
    aid = hit.get("anilist")
    if aid and str(series.get("al")) == aid:
        return True
    return any(
        (aid and (str(season.get("al")) == aid or f"al{aid}." in (season.get("image") or "")))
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
        if season_key and hit.get("anilist"):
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
        if hit.get("mal"):
            poster["mal"] = hit["mal"]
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
            STORE.save_series(season_key, series)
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
        if "anime" in providers.profile["formats"]:
            known_links(catalog[key])
        STORE.save_series(key, catalog[key])
        mark("following", [key], True)
        if providers.enabled("uk"):
            checking.add(key)
            threading.Thread(target=import_print, args=(key,), daemon=True).start()
    threading.Thread(target=background_enrich, args=(key,), daemon=True).start()
    return {"id": key}


def background_enrich(key):
    try:
        enrich(key)
    except Exception as error:
        print("Franchise lookup failed", error, flush=True)


def export_library():
    with LOCK:
        return STORE.export_payload(copy.deepcopy(catalog), copy.deepcopy(personal))


def import_library(payload):
    with LOCK:
        added = STORE.import_payload(payload, catalog, personal)
        return dict(added=added, library=copy.deepcopy(personal))


# Exact aliases for legacy libraries without provider IDs. No catalogue is seeded.
ROOTS = {
    "onepiece": (21, "One Piece"),
    "alyasometimeshidesherfeelingsinrussian": (162804, "Alya Sometimes Hides Her Feelings in Russian"),
}


def root_id(series):
    first = next(iter(series["seasons"]), {})
    return series.get("al") or first.get("al") or ROOTS.get(
        sources.search_key(series["title"]), (None,)
    )[0]


# Small, on-demand fallbacks for known IDs when the provider is offline.
# Never insert a series or infer UK availability from an announcement.
def known_links(series):
    aid = str(root_id(series))
    if aid == "162804":
        entries = [(181641, "Alya Sometimes Hides Her Feelings in Russian Season 2", "Main Series")]
        picks = ["Horimiya", "Kaguya-sama: Love Is War", "The Angel Next Door Spoils Me Rotten"]
    elif aid == "21":
        entries = [(459, "One Piece: The Movie", "Films"),
                   (12859, "One Piece Film: Z", "Films"),
                   (21267, "One Piece Film: Gold", "Films"),
                   (141902, "One Piece Film: Red", "Films"),
                   (16287, "One Piece: Episode of Luffy", "Specials") ]
        picks = ["Hunter x Hunter", "Fairy Tail", "Black Clover"]
    else:
        return
    if not series["seasons"]:
        series["seasons"].append(dict(number=1, al=int(aid), image=legacy_artwork.get(f"al{aid}.jpg")))
    for entry, title, group in entries:
        if has_season(series, {"anilist": str(entry)}) or any(
            f"bx{entry}-" in (v.get("image") or "") for v in series["seasons"]
        ):
            continue
        number = max(v["number"] for v in series["seasons"]) + 1
        series["seasons"].append(dict(number=number, title=title, al=entry, group=group,
                                      image=legacy_artwork.get(f"al{entry}.jpg"),
                                      upcoming=entry == 181641))
    if not series.get("recommendations"):
        series["recommendations"] = [dict(title=title) for title in picks]


def merge_franchise(series, media):
    seasons = series["seasons"]
    for item in sources.related_anime(media):
        existing = next((v for v in seasons if str(v.get("al")) == str(item["al"])
                         or f'al{item["al"]}.' in (v.get("image") or "")
                         or f'bx{item["al"]}-' in (v.get("image") or "")), None)
        if existing:
            if not item["image"]:
                item.pop("image")
            if item["upcoming"] and not item.get("broadcast"):
                existing.pop("broadcast", None)
            existing.update(item)
        elif item["al"] != media["id"]:
            seasons.append(dict(item, number=max((v["number"] for v in seasons), default=0)+1))
    series["recommendations"] = sources.recommendations(media) or series.get("recommendations", [])
    series["genres"] = media["genres"] or series.get("genres", [])
    if media.get("bannerImage"):
        series["banner"] = media["bannerImage"]
    if media.get("description"):
        series["description"] = sources.clean_text(media["description"])
    if media.get("averageScore"):
        series.update(alScore=media["averageScore"], al=media["id"])


pending_metadata = set()
manual_checks = set()


def enrich(key):
    if not providers.enabled("anilist"):
        return {}
    with LOCK:
        if key in pending_metadata or key in manual_checks:
            return {"pending": True}
        pending_metadata.add(key)
    try:
        return refresh_metadata(key)
    finally:
        with LOCK:
            pending_metadata.discard(key)


def refresh_metadata(key, force=False):
    with LOCK:
        series = catalog[key]
        aid = root_id(series)
        if not force and time.time() - series.get("metadataAt", 0) < 86400:
            return {"metadataAt": series["metadataAt"]}
        title = series["title"]
        local = copy.deepcopy(series)
        if not force:
            known_links(local)
        changed = local != series
        if changed:
            STORE.save_series(key, local)
            catalog[key] = local
    if not aid:
        matches = [h for h in sources.search_titles(title)
                   if sources.search_key(h["title"]) == sources.search_key(title)
                   and h.get("anilist")]
        if len(matches) != 1:
            return {}
        aid = matches[0]["anilist"]
    try:
        media = sources.media_info(aid)
    except Exception:
        if force:
            raise
        return {"changed": changed}
    if str(media.get("id")) != str(aid):
        raise ValueError("AniList returned a different series ID")
    with LOCK:
        updated = copy.deepcopy(catalog[key])
        seasons = updated["seasons"]
        if not seasons:
            seasons.append(dict(number=1, image=media["coverImage"]["large"]))
        seasons[0].update(al=int(aid), **sources.season_fields(media))
        if media["coverImage"]["large"]:
            seasons[0]["image"] = media["coverImage"]["large"]
        updated["al"] = int(aid)
        merge_franchise(updated, media)
        updated["metadataAt"] = int(time.time())
        STORE.save_series(key, updated)
        catalog[key] = updated
    return {"changed": True, "verified": True}


def season_detail(series, number, issues=None):
    if issues is None:
        issues = []
    season = next((v for v in series["seasons"] if v["number"] == number), None)
    if not season:
        raise ValueError("Unknown season")
    aid = season.get("al") or (root_id(series) if number == 1 else None)
    result = {}
    mal = season.get("mal") or (series.get("mal") if number == 1 else None)
    if aid and providers.enabled("anilist"):
        try:
            media = sources.media_info(aid)
            if str(media.get("id", aid)) != str(aid):
                raise ValueError("Different anime ID")
            if media.get("coverImage", {}).get("large"):
                result["image"] = media["coverImage"]["large"]
            mal = media.get("idMal") or mal
            result.update(sources.season_fields(media))
            languages = {actor["languageV2"] for edge in media["characters"]["edges"]
                         for actor in edge["voiceActors"] if actor.get("languageV2")}
            result["languages"] = sorted(languages - {"Japanese"})
            result["episodes"] = [dict(title=e["title"]) for e in media["streamingEpisodes"]]
            result["cast"] = []
            for edge in media["characters"]["edges"]:
                character = edge.get("node")
                if not character:
                    continue
                bio = sources.clean_text(character.get("description")).split("~!")[0]
                result["cast"].append(dict(
                    name=character["name"]["full"], portrait=character["image"]["medium"],
                    bio=bio[:220].rsplit(" ", 1)[0] + "…" if len(bio) > 220 else bio,
                    voices=[dict(language=a["languageV2"], name=a["name"]["full"])
                            for a in edge["voiceActors"] if a.get("languageV2") and a.get("name")],
                ))
        except Exception as exc:
            issues.append(f"AniList: {exc if isinstance(exc, ValueError) else type(exc).__name__}")
    if season.get("kitsu") and providers.enabled("kitsu") and "anime" in providers.profile["formats"]:
        try:
            episodes = sources.episode_list(season["kitsu"])
            if episodes:
                result["episodes"] = episodes
        except Exception as exc:
            issues.append(f"Kitsu: {type(exc).__name__}")
    if providers.enabled("jikan") and mal and not any(e.get("summary") for e in result.get("episodes", [])):
        episodes = providers.episodes(mal)
        if episodes and len(episodes) >= len(result.get("episodes", [])):
            result["episodes"] = episodes
    return result


price_locks = [threading.Lock() for _ in range(32)]


def prices(isbn, force=False, include_amazon=True):
    if not providers.enabled("shops"):
        raise ValueError("Price checks disabled")
    if not sources.valid(isbn):
        raise ValueError("Invalid print ISBN")
    with price_locks[hash(isbn) % len(price_locks)]:
        old = cache.get(isbn, {})
        if not force and time.time() - old.get("at", 0) < 900:
            return old
        result = sources.quotes(isbn)
        issues = result.setdefault("issues", [])
        if include_amazon and amazon_uk.configured():
            try:
                result["amazon"] = amazon_uk.lookup(isbn)
                if not result["amazon"]:
                    issues.append("Amazon UK: no exact in-stock new print offer verified")
            except Exception as exc:
                issues.append(f"Amazon UK: {type(exc).__name__}")
        if result["rows"] or result.get("amazon"):
            with LOCK:
                cache[isbn] = result
        else:
            issues.append("No current price verified")
        return result


def active_alerts():
    visible = {b["isbn"] for key, series in catalog.items()
               if not series.get("removed") or key in personal["following"]
               for b in series["books"]}
    return [isbn for isbn in STORE.alerts() if isbn in visible]


def shopping():
    with LOCK:
        alerts = active_alerts()
        owned = set(library_view()["owned"])
        current = {isbn: row for isbn, row in cache.items()
                   if time.time() - row["at"] < 900 and isbn not in owned}
        return dict(alerts=alerts, prices=current if providers.enabled("shops") else {},
                    tag=amazon_uk.TAG)


def notify_household():
    with LOCK:
        active = set(household.read(STORE)["channels"]) & set(household.channels())
    for channel in active:
        with LOCK:
            day = date.today().isoformat()
            key = "delivery:" + channel
            row = STORE.db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
            history = json.loads(row[0]) if row else {}
            sent = set(history.get(day, []))
            events = household.events(catalog, library_view(), shopping())
            pending = sorted(set(events) - sent)[:15]
        if pending:
            try:
                household.send(channel, "\n".join(events[item] for item in pending))
            except Exception as exc:
                print(channel, "delivery failed:", type(exc).__name__, flush=True)
                continue
            with LOCK, STORE.db:
                STORE.db.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)",
                                 (key, json.dumps({day: sorted(sent.union(pending))})))


def monitor_alerts():
    while True:
        with LOCK:
            alerts = active_alerts()
        for isbn in alerts:
            with LOCK:
                if isbn not in active_alerts() or isbn in library_view()["owned"] or not providers.enabled("shops"):
                    continue
            try:
                prices(isbn, include_amazon=False)
            except Exception as exc:
                print("Price alert check failed:", type(exc).__name__, flush=True)
        try:
            notify_household()
        except Exception as exc:
            print("Notification failed:", type(exc).__name__, flush=True)
        time.sleep(600)


def changes_before_after(old, new):
    changes = [f"Updated {field}" for field in ("description", "genres", "recommendations", "banner")
               if old.get(field) != new.get(field)]
    for collection, field in (("books", "isbn"), ("seasons", "number")):
        previous = {v[field]: v for v in old[collection]}
        for item in new[collection]:
            before = previous.get(item[field])
            label = (f'{item["kind"]} vol. {item["n"]}' if field == "isbn"
                     else item.get("title") or f'Season {item["number"]}')
            if before is None:
                changes.append("Added " + label)
            elif item != before:
                fields = sorted(k for k in item.keys() | before.keys() if item.get(k) != before.get(k))
                changes.append(label + " · " + ", ".join(fields))
    return changes


def recheck(key, request):
    isbn = request.get("isbn")
    number = request.get("number")
    if len({"isbn", "number", "gap"} & request.keys()) > 1:
        raise ValueError("Choose one item")
    with LOCK:
        series = copy.deepcopy(catalog[key])
        if "gap" in request:
            gap = tuple(request["gap"])
            if gap not in sources.shelf_gaps(series, series["books"]):
                raise ValueError("Unknown volume gap")
            target = f"gap-{gap[0]}-{gap[1]}"
        elif "isbn" in request:
            item = next((b for b in series["books"] if b["isbn"] == isbn), None)
            if not item or not sources.valid(isbn):
                raise ValueError("Unknown print ISBN")
            target = "book-" + isbn
        elif "number" in request:
            item = next((v for v in series["seasons"] if v["number"] == number), None)
            if not item or type(number) is not int:
                raise ValueError("Unknown anime entry")
            target = f"anime-{number}"
        else:
            target = "series"
        if key in checking or key in pending_metadata or refreshing.locked():
            raise ValueError("A catalogue check is running. Try again when it finishes.")
        checking.add(key)
        manual_checks.add(key)
    try:
        issues, changes = [], []
        original = copy.deepcopy(series)
        if "gap" in request:
            if providers.enabled("uk"):
                try:
                    series["books"], _ = sources.discover(series, issues=issues, only_gap=gap)
                except Exception as exc:
                    issues.append(f"Volume discovery: {type(exc).__name__}")
            else:
                issues.append("UK catalogues disabled")
        elif isbn:
            if providers.enabled("uk"):
                try:
                    found = sources.check_uk(series["title"], item["kind"], isbn)
                    if not found:
                        issues.append("UK catalogue: title, publisher, language or publication date unverified")
                    elif any(found[k] != item[k] for k in ("isbn", "kind", "n")):
                        issues.append("UK catalogue rejected: ISBN, format or volume number mismatch")
                    else:
                        item.update({k: v for k, v in found.items() if v})
                except Exception as exc:
                    issues.append(f"UK catalogue: {exc if isinstance(exc, ValueError) else type(exc).__name__}")
            else:
                issues.append("UK catalogues disabled")
            old = cache.get(isbn, {})
            try:
                result = prices(isbn, force=True)
                issues.extend(result["issues"])
                previous_prices = {row[0]: row[2] for row in old.get("rows", [])}
                for shop, _, value, _, unavailable in result["rows"]:
                    if previous_prices.get(shop) != value:
                        changes.append(f"{shop}: £{value/100:.2f}" + (" (unavailable)" if unavailable else ""))
                if result["rows"] and old.get("rows") != result["rows"] and not changes:
                    changes.append("Updated UK shop availability or delivery")
                if result.get("amazon") and result["amazon"] != old.get("amazon"):
                    changes.append("Updated Amazon UK offer")
            except Exception as exc:
                issues.append(f"Prices: {exc if isinstance(exc, ValueError) else type(exc).__name__}")
        elif number is not None:
            details = season_detail(series, number, issues)
            if not details:
                issues.append("No enabled source returned metadata for this anime ID")
            item.update({k: v for k, v in details.items() if v or v is False})
        else:
            if providers.enabled("uk") and (series["kind"] != "anime" or sources.shelf_gaps(series, series["books"])):
                try:
                    books, partial = sources.discover(series, issues=issues)
                    series.update(books=books, partial=partial, checked=int(time.time()))
                    if partial:
                        issues.append("Some UK listings could not be confirmed")
                except Exception as exc:
                    issues.append(f"Print lookup: {type(exc).__name__}")
            else:
                issues.append("Print discovery disabled or anime-only series")
            if providers.enabled("anilist"):
                try:
                    result = refresh_metadata(key, force=True)
                    if not result.get("verified"):
                        issues.append("Announcements: no unique anime ID or AniList unavailable")
                except Exception as exc:
                    issues.append(f"Announcements: {type(exc).__name__}")
            else:
                issues.append("AniList disabled")
        with LOCK:
            updated = copy.deepcopy(catalog[key])
            if number is not None:
                current = next(v for v in updated["seasons"] if v["number"] == number)
                current.update(item)
            else:
                for field in ("books", "partial", "checked", "gapOffset"):
                    if field in series:
                        updated[field] = series[field]
            changes.extend(changes_before_after(original, updated))
            report = dict(at=int(time.time()), changes=changes, issues=sorted(set(issues)))
            STORE.save_check(key, updated, key + ":" + target, report)
            catalog[key] = updated
            return report
    finally:
        with LOCK:
            checking.discard(key)
            manual_checks.discard(key)


def action(path, d):
    if path == "household":
        with LOCK:
            return household.edit(STORE, catalog, d)
    if path == "setup":
        with LOCK:
            return household.setup(STORE, catalog, personal, d)
    if path == "profile":
        with LOCK:
            result = providers.save(DATA, d)
            suggestions.clear()
            cache.clear()
        if providers.enabled("uk") and personal["following"]:
            threading.Thread(target=refresh, daemon=True).start()
        return result
    if path == "isbn":
        isbn, kind = d["isbn"], d["kind"]
        if kind not in ("manga", "novel") or not providers.enabled("uk") or not sources.valid(isbn):
            raise ValueError("Check the ISBN and enable UK print lookups.")
        title, book = sources.lookup_isbn(isbn, kind)
        if book["kind"] not in providers.profile["formats"]:
            raise ValueError("Enable this format in Settings.")
        if d.get("confirm") != [title, book["kind"], book["n"]]:
            return dict(title=title, book=book)
        with LOCK:
            matches = [k for k, item in catalog.items()
                       if sources.normalize(item["title"]) == sources.normalize(title)]
            if len(matches) > 1 or refreshing.locked() or checking.intersection(matches):
                raise ValueError("Multiple matches or a check in progress. Try again later.")
            key = matches[0] if matches else uuid4().hex[:12]
            series = copy.deepcopy(catalog.get(key, dict(title=title, kind=book["kind"],
                                   genres=[], books=[], seasons=[], custom=True)))
            if not any(b["isbn"] == isbn for b in series["books"]):
                series["books"].append(book)
                STORE.save_series(key, series)
                catalog[key] = series
            mark("following", [key], True)
            return {"id": key}
    if path == "search":
        hits = search(d["query"])
        if d.get("seasonOf"):
            return hits
        exact = [h for h in hits if sources.search_key(h["title"]) == sources.search_key(d["query"])
                 and "anime" in h["formats"]]
        return exact[:1] or hits
    if path == "import":
        return import_library(d)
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
    if path == "volume-count":
        kind, count = d["kind"], d["count"]
        if kind not in ("manga", "novel") or type(count) is not int or not 1 <= count <= 1000:
            raise ValueError("Choose a print format and 1–1000 volumes")
        with LOCK:
            series = copy.deepcopy(catalog[key])
            for k, n in sources.shelf_gaps(series, series["books"]):
                if k == kind and n > count and slot(key, k, n) in personal["owned"]:
                    raise ValueError("This would hide an owned volume")
            series.setdefault("volumeCounts", {})[kind] = count
            STORE.save_series(key, series)
            catalog[key] = series
        return {}
    if path == "recheck":
        return recheck(key, d)
    if path == "alert":
        with LOCK:
            isbn, on = d["isbn"], d["on"]
            if type(on) is not bool or not any(b["isbn"] == isbn for b in catalog[key]["books"]):
                raise ValueError("Unknown book or invalid alert")
            if on and catalog[key].get("removed") and key not in personal["following"]:
                raise ValueError("Restore the series before enabling alerts")
            if on and (isbn in library_view()["owned"] or not sources.valid(isbn) or not providers.enabled("shops")):
                raise ValueError("Choose an unowned print ISBN and enable UK price comparison")
            STORE.set_alert(isbn, on)
            return shopping()
    if path == "checkPrint":
        if not providers.enabled("uk"):
            raise ValueError("Enable UK print catalogues in your profile.")
        with LOCK:
            if key in checking or refreshing.locked():
                return {}
            checking.add(key)
        threading.Thread(target=import_print, args=(key,), daemon=True).start()
        return {}
    if path == "franchise":
        return enrich(key)
    if path == "episodes":
        return season_detail(catalog[key], d["number"])
    if path in ("prices", "synopsis"):
        isbn = d["isbn"]
        if not any(b["isbn"] == isbn for b in catalog[key]["books"]):
            raise ValueError("Unknown ISBN")
        if path == "synopsis":
            if not providers.enabled("uk"):
                return {}
            book, _, _ = sources.portobello(isbn)
            return {"synopsis": sources.clean_text(book.get("description"))}
        return prices(isbn)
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
            if path in ("remove", "restore", "follow"):
                following = personal["following"]
                record = dict(s)
                if path == "remove":
                    record["removed"] = True
                    record["wasFollowing"] = key in following
                    on = False
                else:
                    if path == "restore":
                        on = record.get("wasFollowing", False)
                    record.pop("removed", None)
                    record.pop("wasFollowing", None)
                updated = dict(personal, following=sorted(set(following) | {key}) if on
                               else [item for item in following if item != key])
                STORE.save_membership(key, record, updated)
                catalog[key] = record
                personal.update(updated)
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
                    or (d.get("inHand") is True and items == [v["isbn"]])
                }
                known.update(slot(key, k, n) for k, n in sources.shelf_gaps(s, s["books"]))
                groups = editions(key, s)
                for claim, codes in groups.items():
                    if len(codes) > 1 and (not on or codes & known):
                        known.add(claim)
                if not isinstance(items, list) or not items or not set(items) <= known:
                    raise ValueError("Select released print volumes.")
                # Confirming a specific edition replaces a generic claim atomically.
                # Removing an unrelated candidate must never discard that claim.
                replaced = [claim for claim, codes in groups.items()
                            if codes.intersection(items) and (on or len(codes) == 1)]
                mark("owned", items, on, replace=replaced)
            else:
                raise ValueError("Unknown action")
            return copy.deepcopy(library_view())
    poster, meta = anime_info(aid, d.get("dub"))
    with LOCK:
        if s.get("al") == int(aid) or any(
            t.get("image") == poster["image"]
            or t.get("al") == int(aid)
            or f"al{aid}." in (t.get("image") or "")
            for t in s["seasons"]
        ):
            raise ValueError("Season already added.")
        if not s["seasons"]:
            s.update(meta)
        poster["number"] = len(s["seasons"]) + 1
        s["seasons"].append(poster)
        STORE.save_series(key, s)
    return {}


class Handler(BaseHTTPRequestHandler):
    def send(self, obj, status=200, ctype="application/json", filename=None):
        data = (
            obj
            if isinstance(obj, bytes)
            else json.dumps(obj, ensure_ascii=False).encode()
        )
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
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

    def authenticated(self):
        password = os.environ.get("SHELFCHECK_PASSWORD", "")
        if not password.strip():
            self.send_error(503, "Set SHELFCHECK_PASSWORD on the server to unlock ShelfCheck")
            return False
        expected = b"Basic " + base64.b64encode(("shelfcheck:" + password).encode())
        if hmac.compare_digest(self.headers.get("Authorization", "").encode(), expected):
            return True
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="ShelfCheck (username shelfcheck)", charset="UTF-8"')
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()
        return False

    def do_GET(self):
        if self.path == "/health":
            return self.send({"ok": True})
        if not self.authenticated():
            return
        path = urlsplit(self.path).path
        if path == "/api/shopping":
            return self.send(shopping())
        if path == "/api/version":
            return self.send(check_version())
        if path == "/api/library":
            return self.send(snapshot())
        if path == "/api/export":
            stamp = date.today().isoformat()
            return self.send(
                export_library(), filename=f"shelfcheck-export-{stamp}.json"
            )
        f = (WEB / ("index.html" if path == "/" else path.lstrip("/"))).resolve()
        if WEB not in f.parents or not f.is_file():
            return self.send_error(404)
        self.send(
            f.read_bytes(),
            ctype=mimetypes.guess_type(f)[0] or "application/octet-stream",
        )

    def do_POST(self):
        if not self.authenticated():
            return
        origin = self.headers.get("Origin")
        if self.headers.get_content_type() != "application/json" or (
            origin and urlsplit(origin).netloc != self.headers.get("Host")
        ):
            return self.send_error(403)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            limit = 20_000_000 if self.path == "/api/import" else 32768
            if not 1 <= length <= limit:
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
    threading.Thread(target=monitor_alerts, daemon=True).start()
    server.serve_forever()
