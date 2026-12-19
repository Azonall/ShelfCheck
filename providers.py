"""Shared household source preferences and public catalogue clients."""
import json
import os
import re
import tempfile
import threading
import time
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

FORMATS = {"manga", "novel", "anime"}
PUBLIC = {"uk", "shops", "kitsu", "anilist", "openlibrary", "jikan"}
KEYED = {"google", "isbndb"}
profile = dict(formats=sorted(FORMATS), providers=["uk", "shops", "kitsu", "anilist"], keys={})


def load(directory):
    global profile
    path = directory / "providers.json"
    if path.exists():
        profile = json.loads(path.read_text())


def public():
    return dict(formats=profile["formats"], providers=profile["providers"],
                configured=list(profile["keys"]), revision=profile.get("revision", 0))


def save(directory, data):
    global profile
    formats = set(data["formats"])
    selected = set(data["providers"])
    if not formats or not formats <= FORMATS or not selected <= PUBLIC | KEYED:
        raise ValueError("Choose at least one format and valid sources.")
    if data.get("revision") != profile.get("revision", 0):
        raise ValueError("Profile changed on another device. Reload and try again.")
    keys = profile["keys"].copy()
    for name, value in data.get("keys", {}).items():
        if name not in KEYED:
            raise ValueError("Unknown key type.")
        if value is None:
            keys.pop(name, None)
        elif not isinstance(value, str) or not re.fullmatch(r"[!-~]{8,512}", value):
            raise ValueError("Check your API key for spaces or missing characters.")
        else:
            keys[name] = value
    if (selected & KEYED) - keys.keys():
        raise ValueError("Enter a key for each enabled account service.")
    updated = dict(formats=sorted(formats), providers=sorted(selected), keys=keys,
                   revision=data["revision"] + 1)
    with tempfile.NamedTemporaryFile(mode="w", dir=directory, delete=False) as f:
        try:
            json.dump(updated, f)
            f.flush()
            os.fsync(f.fileno())
            os.replace(f.name, directory / "providers.json")
        finally:
            if os.path.exists(f.name):
                os.unlink(f.name)
    profile = updated
    return public()


def enabled(name):
    formats = profile["formats"]
    if name in {"anilist", "jikan"} and "anime" not in formats:
        return False
    if name not in {"anilist", "jikan", "kitsu"} and formats == ["anime"]:
        return False
    return name in profile["providers"]


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


client = build_opener(NoRedirect)
rate_lock = threading.Lock()
last_request = {}


def fetch(name, url):
    if not enabled(name):
        raise ValueError("Source disabled")
    headers = {"User-Agent": "ShelfCheck/1.2 (https://github.com/Azonall/ShelfCheck)"}
    if name == "google":
        headers["X-Goog-Api-Key"] = profile["keys"][name]
    elif name == "isbndb":
        headers["Authorization"] = profile["keys"][name]
    with rate_lock:
        now = time.monotonic()
        start = max(now, last_request.get(name, 0) + 1.1)
        last_request[name] = start
    if start > now:
        time.sleep(start - now)
    if not enabled(name):
        raise ValueError("Source disabled")
    with client.open(Request(url, headers=headers), timeout=7) as response:
        return json.load(response)


def candidates(name, title):
    """Yield possible English ISBNs. UK verification decides format and dates."""
    if name == "google":
        query = urlencode(dict(q='intitle:"' + title + '"', langRestrict="en",
                               printType="books", maxResults=40))
        data = fetch(name, "https://www.googleapis.com/books/v1/volumes?" + query)
        for row in data.get("items", []):
            book = row["volumeInfo"]
            if book.get("language") != "en" or row.get("saleInfo", {}).get("isEbook"):
                continue
            for code in book.get("industryIdentifiers", []):
                if code["type"] == "ISBN_13":
                    yield book["title"], code["identifier"], book.get("description")
    elif name == "openlibrary":
        query = urlencode(dict(title=title, language="eng", fields="title,isbn", limit=50))
        for row in fetch(name, "https://openlibrary.org/search.json?" + query)["docs"]:
            for isbn in row.get("isbn", []):
                yield row["title"], isbn, None
    elif name == "isbndb":
        url = "https://api2.isbndb.com/books/" + quote(title, safe="") + "?pageSize=50&language=en"
        for row in fetch(name, url).get("books", []):
            yield row["title"], row.get("isbn13", ""), row.get("synopsis")


def episodes(mal):
    if not re.fullmatch(r"[1-9][0-9]{0,8}", str(mal)):
        return []
    rows = []
    for page in range(1, 21):
        try:
            result = fetch("jikan", f"https://api.jikan.moe/v4/anime/{mal}/episodes?page={page}")
        except Exception:
            break
        rows.extend(dict(number=e["mal_id"], title=e["title"]) for e in result["data"])
        if not result["pagination"]["has_next_page"]:
            break
    return rows
