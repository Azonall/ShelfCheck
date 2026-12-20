"""UK paperback/hardback discovery and exact-edition shop quotes."""

import json
import providers
import re
import time
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import date
from decimal import Decimal
from urllib.parse import quote_plus
from urllib.request import Request, urlopen

from bs4 import BeautifulSoup

HUK = "https://www.hachette.co.uk"
PORT = "https://www.theportobellobookshop.com/"
SCI = "https://scifier.com/search.php?search_query="
RARE = "https://www.rarewaves.com"
PRINT = ("Paperback", "Hardcover", "Hardback", "Trade Paperback")
NUMBERED = re.compile(
    r"^(.+?)[, :]+(?:vol(?:ume)?\.?\s*)?(\d+(?:\.\d+)?)(?:\s*\((manga|light novel)\))?(?:\s*[–-] Special Edition)?$",
    re.I,
)
ENGLISH = re.compile(
    r"viz media|square enix|yen press|yen on|little, brown|\bkodansha\b|seven seas|j-novel club|vertical inc|tokyopop|dark horse|denpa|one peace books",
    re.I,
)


def get(url):
    with urlopen(
        Request(
            url,
            headers={
                "User-Agent": "ShelfCheck/1.0 (personal print catalogue)",
                "Accept-Language": "en-GB",
            },
        ),
        timeout=10,
    ) as r:
        return r.read(5_000_000).decode("utf8", errors="replace")


def page(url):
    return BeautifulSoup(get(url), "html.parser")


def valid(isbn):
    return (
        bool(re.fullmatch(r"(?:978[01]\d{9}|9798\d{9})", isbn))
        and sum(int(c) * (1 + 2 * (i % 2)) for i, c in enumerate(isbn)) % 10 == 0
    )


def structured(soup, category, isbn=None):
    for script in soup.select('script[type="application/ld+json"]'):
        try:
            data = json.loads(script.string or "")
        except ValueError:
            continue
        records = data if isinstance(data, list) else [data]
        for record in records:
            if not isinstance(record, dict):
                continue
            if isinstance(record.get("@graph"), list):
                records.extend(record["@graph"])
            types = record.get("@type") or []
            if isinstance(types, str):
                types = [types]
            if category not in types:
                continue
            if isbn is None or re.sub(r"[- ]", "", str(record.get("isbn", ""))) == isbn:
                return record
    raise ValueError("No matching catalogue record")


def print_format(value):
    return str(value).rstrip("/").split("/")[-1].lower() in {
        fmt.lower() for fmt in PRINT
    }


def cover_image(record):
    image = record.get("image")
    if isinstance(image, list):
        image = next(iter(image), None)
    if isinstance(image, dict):
        image = image.get("url")
    return image if isinstance(image, str) else ""


def portobello(isbn):
    if not valid(isbn):
        raise ValueError("Invalid ISBN")
    soup = page(PORT + isbn)
    book = structured(soup, "Book", isbn)
    if not print_format(book.get("bookFormat")):
        raise ValueError("No matching print ISBN")
    # Out-of-stock and older books may have no corresponding shop offer.
    try:
        product = structured(soup, "Product", isbn)
    except ValueError:
        product = book
    offer = product.get("offers") or {}
    if isinstance(offer, list):
        offer = next((o for o in offer if isinstance(o, dict)), {})
    return book, offer, "currently unavailable" in soup.get_text(" ", strip=True).lower()


def normalize(text):
    key = re.sub("[^a-z0-9]", "", text.lower())
    return {"rezerostartinglifeinanotherworld": "rezero",
            "seraphoftheendvampirereign": "seraphoftheend"}.get(key, key)


def edition(title, name, kind, isbn, when, url, image):
    # Older listings sometimes put the format before the volume number.
    marker = re.search(r"\((light novel|novel|manga)\)", name, re.I)
    if marker:
        kind = "novel" if marker[1].lower() in ("novel", "light novel") else "manga"
        name = name[:marker.start()] + name[marker.end():]
    m = NUMBERED.fullmatch(name.strip())
    if not m or normalize(title) != normalize(m[1]) or not valid(isbn):
        return
    day = date.fromisoformat(when[:10])
    if not 1950 <= day.year <= date.today().year + 5:
        return
    return dict(
        kind=kind,
        n=str(float(m[2])).removesuffix(".0"),
        isbn=isbn,
        date=day.isoformat(),
        source=url,
        image=image,
    )


def hachette(query, *, first_page=False):
    """Only use print entries in the UK publisher's own catalogue."""
    seen = set()
    for i in range(1, 101):
        url = (
            HUK + ("/" if i == 1 else f"/page/{i}/") + "?s=" + quote_plus(query.lower())
        )
        s = page(url)
        cards = s.select("article.search-result")
        if not cards and "no results" not in s.get_text(" ", strip=True).lower():
            raise ValueError("UK search unavailable")
        fingerprint = tuple(a.get("href") for a in s.select(".search-result__title a"))
        if fingerprint in seen:
            raise ValueError("Publisher repeated a results page")
        seen.add(fingerprint)
        for c in cards:
            a = c.select_one(".search-result__title a")
            fmt = c.select_one(".search-result__format")
            if not a or not fmt or fmt.get_text(strip=True) not in PRINT:
                continue
            name = a.get_text(strip=True)
            m = NUMBERED.fullmatch(name)
            link = a["href"]
            isbn = link.rstrip("/").split("/")[-1]
            if m and link.startswith(HUK + "/titles/") and valid(isbn):
                yield m[1], name, isbn, link
        if first_page or not s.select_one(f'a[href*="/page/{i + 1}/"], a.next.page-numbers, a[rel="next"]'):
            return
    raise ValueError("Publisher results incomplete")


def scifier(query, *, first_page=False):
    for number in range(1, 51):
        url = SCI + quote_plus(query)
        if number > 1:
            url += f"&page={number}"
        soup = page(url)
        yield from scifier_cards(soup)
        if first_page or query.isdigit() or not soup.select_one('a[rel="next"], .pagination-item--next a'):
            return
    raise ValueError("Retailer results incomplete")


def scifier_cards(soup):
    for card in soup.select("article.card"):
        a = card.select_one(".card-title a")
        if not a:
            continue
        url = a["href"].split("?")[0]
        m = re.search(r"-(97[89]\d{10})(?:-\d+)?/?$", url)
        if m and url.startswith("https://scifier.com/") and valid(m[1]):
            yield m[1], url, card


def check_uk(title, kind, isbn):
    book, offer, _ = portobello(isbn)
    return uk_record(title, kind, isbn, book, offer)


def lookup_isbn(isbn, kind):
    book, offer, _ = portobello(isbn)
    name = re.sub(r"\((light novel|novel|manga)\)", "", book["name"], flags=re.I)
    match = NUMBERED.fullmatch(name.strip())
    if match:
        title = match[1].strip()
        result = uk_record(title, kind, isbn, book, offer)
        if result and 2 <= len(title) <= 150:
            return title, result
    raise ValueError("No numbered English print edition verified for this ISBN.")


def uk_record(title, kind, isbn, book, offer):
    publisher = book.get("publisher") or {}
    if isinstance(publisher, dict):
        publisher = publisher.get("name", "")
    language = book.get("inLanguage", "en")
    if not ENGLISH.search(publisher) or language not in ("en", "English", "en-GB", "en-US"):
        return
    if publisher.casefold().strip() == "kodansha" and not book.get("inLanguage"):
        return
    published = offer.get("availabilityStarts") or book.get("datePublished")
    if not published:
        return
    result = edition(
        title,
        book["name"],
        kind,
        isbn,
        published,
        PORT + isbn,
        cover_image(book),
    )
    if result and book.get("description"):
        result["synopsis"] = clean_text(book["description"])
    return result


def viz(title):
    """VIZ US lists candidates only. No UK entry is created without UK confirmation."""
    slug = re.sub("[^a-z0-9]+", "-", title.lower()).strip("-")
    if not slug:
        return
    soup = page(f"https://www.viz.com/read/manga/{slug}/all")
    for img in soup.select("a.product-thumb img[data-original]"):
        code = img["data-original"].split("/")[-1].split(".")[0]
        if re.fullmatch(r"\d{9}[\dX]", code):
            prefix = "978" + code[:9]
            code = prefix + str(
                -sum(int(c) * (1 + 2 * (i % 2)) for i, c in enumerate(prefix)) % 10
            )
        if valid(code):
            yield code


def missing_volumes(books):
    """Find missing whole volumes independently for each print format."""
    for kind in ("novel", "manga"):
        numbers = [int(b["n"]) for b in books if b["kind"] == kind and b["n"].isdigit()]
        if numbers:
            present = set(numbers)
            for number in range(1, min(max(numbers), 1000)):
                if number not in present:
                    yield kind, number


# Lower bounds for main-series numbering, never evidence of UK availability.
MANGA_COUNTS = {"highschoolofthedead": 7, "seraphoftheend": 35,
                "acertainscientificrailgun": 20, "thequintessentialquintuplets": 14}


def shelf_gaps(series, books):
    """Numbered slots only. These never imply an ISBN, date or offer."""
    present = {(b["kind"], int(b["n"])) for b in books if b["n"].isdigit()}
    gaps = set(missing_volumes(books))
    for kind in ("manga", "novel"):
        floor = MANGA_COUNTS.get(normalize(series["title"]), 0) if kind == "manga" else 0
        limit = series.get("volumeCounts", {}).get(kind, floor)
        gaps.update((kind, n) for n in range(1, limit + 1) if (kind, n) not in present)
    return sorted(gaps)


def book_candidates(title):
    results = {}
    for name in ("google", "openlibrary", "isbndb"):
        if not providers.enabled(name):
            continue
        try:
            for label, isbn, synopsis in providers.candidates(name, title):
                code = str(isbn).replace("-", "")
                if valid(code) and normalize(title) in normalize(label):
                    results.setdefault(code, synopsis)
                if len(results) >= 100:
                    return results
        except Exception:
            print("Book lookup unavailable:", name, flush=True)
    return results


def discover(series, issues=None, only_gap=None):
    if (series["kind"] == "anime" and not shelf_gaps(series, series["books"])) or not providers.enabled("uk"):
        return series["books"], False
    title = series["title"]
    # Anime imports and alternate subtitles can obscure the main manga.
    if normalize(title) == "seraphoftheend":
        title = "Seraph of the End"
    print_kind = "manga" if normalize(title) in MANGA_COUNTS else series["kind"]
    if print_kind == "anime":
        print_kind = only_gap[0] if only_gap else next(iter(series.get("volumeCounts", {})), "manga")
    known = {b["isbn"]: b for b in series["books"]}
    errors = []
    candidates, todo, check = {}, {}, {}
    if only_gap is None:
        candidates = book_candidates(title)
        todo = {isbn: PORT + isbn for isbn in candidates if isbn not in known}
        provider = series.get("provider")
        if provider not in ("viz", "port"):
            try:
                for base, name, isbn, url in hachette(series.get("query", title)):
                    if normalize(base) == normalize(title):
                        todo[isbn] = url
            except Exception as e:
                errors.append(str(e))
        if provider == "viz" or (
            normalize(title) == "seraphoftheend" or
            series.get("custom") and not any(url.startswith(HUK) for url in todo.values()) and print_kind == "manga"
        ):
            try:
                for isbn in viz(title):
                    todo[isbn] = PORT + isbn
                if todo and series.get("custom"):
                    series["provider"] = "viz"
            except Exception as e:
                if provider == "viz":
                    errors.append(str(e))
        if (
            provider in ("port", "both")
            or series.get("custom")
            and series.get("provider") != "viz"
        ):
            try:
                for isbn, url, c in scifier(title):
                    if normalize(title) in normalize(c.select_one(".card-title").text):
                        todo.setdefault(isbn, PORT + isbn)
            except Exception as e:
                errors.append(str(e))
        # Recheck future releases and the newest published volume of each format.
        today = date.today().isoformat()
        past = {}
        for book in known.values():
            if book["date"] <= today:
                past[book["kind"]] = max(book["date"], past.get(book["kind"], ""))
        check = {
            b["isbn"]: b["source"]
            for b in known.values()
            if b["date"] >= past.get(b["kind"], "")
        }
        check.update({k: v for k, v in todo.items() if k not in known})

    # The UK listing omits the subtitle. Verify this candidate like every other ISBN.
    if (normalize(title) == "rezero" and "novel" in providers.profile["formats"]
            and only_gap in (None, ("novel", 1)) and "9780316315302" not in known):
        check["9780316315302"] = PORT + "9780316315302"

    def load(pair):
        isbn, url = pair
        try:
            if url.startswith(PORT):
                return check_uk(title, print_kind, isbn)
            d = structured(page(url), "Book", isbn)
            if (
                print_format(d["bookFormat"])
                and d["brand"]["name"]
                in ("Yen Press", "Yen On", "J-Novel Club", "Ize Press")
                and d.get("inLanguage", "en") in ("en", "English", "en-GB", "en-US")
            ):
                result = edition(
                    title,
                    d["name"],
                    print_kind,
                    isbn,
                    d["datePublished"],
                    url,
                    cover_image(d),
                )
                if result and d.get("description"):
                    result["synopsis"] = clean_text(d["description"])
                return result
        except Exception as e:
            errors.append(str(e))

    with ThreadPoolExecutor(3) as pool:
        for expected, result in zip(check, pool.map(load, check.items())):
            if not result and expected in known:
                errors.append("Could not reconfirm " + expected)
            if result:
                isbn = result["isbn"]
                if only_gap and (result["kind"], result["n"]) != (only_gap[0], str(only_gap[1])):
                    errors.append(f"Rejected {isbn}: different format or volume")
                    continue
                if result["kind"] not in providers.profile["formats"]:
                    continue
                if not result.get("synopsis") and candidates.get(isbn):
                    result["synopsis"] = clean_text(candidates[isbn])
                if isbn in known and (
                    (known[isbn].get("image") or "").startswith("/images/")
                    or (known[isbn].get("image") and not result["image"])
                ):
                    result["image"] = known[isbn]["image"]
                if known.get(isbn, {}).get("synopsis") and not result.get("synopsis"):
                    result["synopsis"] = known[isbn]["synopsis"]
                known[isbn] = result
    # A publisher listing can lack structured data while the same ISBN is
    # still catalogued by the UK bookshop.
    def retry_isbn(isbn):
        try:
            return check_uk(title, print_kind, isbn)
        except Exception:
            return None

    unmatched = [code for code, url in todo.items() if code not in known and url.startswith(HUK)]
    with ThreadPoolExecutor(3) as pool:
        for book in pool.map(retry_isbn, unmatched):
            if book and book["kind"] in providers.profile["formats"]:
                known[book["isbn"]] = book

    # Broad searches can rank older editions below newer books and adaptations.
    # Search by number with and without "Vol." (Kodansha uses bare numbers).
    # Keep each request independent so one failure cannot skip later numbers.
    def recover(gap):
        kind, number = gap
        tried = set()
        for query in (f"{title} Vol. {number}", f"{title} {number}"):
            try:
                for isbn, _, card in scifier(query, first_page=True):
                    if isbn in known or isbn in tried:
                        continue
                    text = card.get_text(" ", strip=True)
                    if normalize(title) not in normalize(text):
                        continue
                    tried.add(isbn)
                    try:
                        book = check_uk(title, kind, isbn)
                    except Exception:
                        continue
                    if book and book["kind"] == kind and book["n"] == str(number):
                        return book
            except Exception:
                continue
        # Publisher search can find out-of-stock titles absent from shop results.
        try:
            for base, name, isbn, url in hachette(f"{title} Vol. {number}", first_page=True):
                if normalize(base) != normalize(title) or isbn in known:
                    continue
                match = NUMBERED.fullmatch(name.strip())
                if not match or match[2] != str(number):
                    continue
                book = load((isbn, url)) or retry_isbn(isbn)
                if book and book["kind"] == kind and book["n"] == str(number):
                    return book
        except Exception as exc:
            errors.append(str(exc))

    gaps = [gap for gap in shelf_gaps(series, known.values()) if gap[0] in providers.profile["formats"]]
    # Bound work for very long series, rotating through unresolved numbers.
    if only_gap:
        gaps = [gap for gap in gaps if gap == only_gap]
    elif len(gaps) > 32 and issues is None:
        start = int(series.get("gapOffset", 0)) % len(gaps)
        series["gapOffset"] = (start + 32) % len(gaps)
        gaps = (gaps[start:] + gaps[:start])[:32]
    with ThreadPoolExecutor(3) as pool:
        recovered = list(pool.map(recover, gaps))
    for book in recovered:
        if book:
            known[book["isbn"]] = book
    if not only_gap and any(shelf_gaps(series, known.values())):
        errors.append("Earlier volumes unverified")
    if issues is not None:
        issues.extend(f"Unverified {kind} vol. {n}: no matching UK print record"
                      for kind, n in shelf_gaps(series, known.values()) if not only_gap or (kind, n) == only_gap)
        issues.extend(f"Rejected ISBN {code}: no matching English print edition"
                      for code in todo if code not in known)
        issues.extend(errors)
    return sorted(
        known.values(), key=lambda b: (b["kind"] != series["kind"], float(b["n"]))
    ), bool(errors or not todo)


def pennies(price):
    n = int(Decimal(str(price)) * 100)
    if not 0 < n < 1000000:
        raise ValueError("Invalid price")
    return n


# Bound interactive waits independently of catalogue refresh timeouts.
LOOKUPS = ThreadPoolExecutor(8)
RETAILERS = ThreadPoolExecutor(9)


def quotes(isbn):
    if not valid(isbn):
        raise ValueError("Invalid ISBN")

    issues = []
    discounts = []

    def sci():
        for code, url, c in scifier(isbn):
            if code != isbn:
                continue
            value = c.select_one("[data-product-price-with-tax]")
            if not value or not value.text.strip().startswith("£"):
                continue
            price = pennies(value.text.strip()[1:])
            rrp = c.select_one("[data-product-rrp-with-tax]")
            text = c.get_text(" ", strip=True)
            if rrp and re.fullmatch(r"£[0-9]+[.][0-9]{2}", rrp.text.strip()) and "Add to Cart" in text:
                before = pennies(rrp.text.strip()[1:])
                if before > price and not re.search("out of stock|unavailable", text, re.I):
                    discounts.append(dict(shop="SciFier", price=price, before=before, rrp=True))
            shipping = None
            try:
                text = page(
                    "https://scifier.com/shipping-and-returns-policies/"
                ).get_text(" ", strip=True)
                match = re.search(
                    r"United Kingdom\s+Flat rate:\s*£([\d.]+) per order", text
                )
                if match:
                    shipping = pennies(match[1])
            except Exception:
                pass
            return [
                "SciFier",
                url,
                price,
                shipping,
                bool(
                    re.search(
                        "out of stock|unavailable", c.get_text(" ", strip=True), re.I
                    )
                ),
            ]

    def port():
        _, offer, out = portobello(isbn)
        if offer["priceCurrency"] == "GBP":
            return [
                "The Portobello Bookshop",
                PORT + isbn,
                pennies(offer["price"]),
                None,
                out or "OutOfStock" in offer["availability"],
            ]

    def rare():
        if json.loads(get(RARE + "/cart.js"))["currency"] != "GBP":
            return
        for item in json.loads(get(RARE + "/search/suggest.json?q=" + isbn))[
            "resources"
        ]["results"]["products"]:
            if item["handle"].startswith(isbn + "-") and item["type"] in PRINT:
                price = pennies(item["price"])
                if item.get("compare_at_price") and item.get("available") is True:
                    before = pennies(item["compare_at_price"])
                    if before > price:
                        discounts.append(dict(shop="Rarewaves", price=price, before=before))
                return [
                    "Rarewaves",
                    RARE + "/products/" + item["handle"],
                    price,
                    0 if price > 1000 else 149 if price < 1000 else None,
                    not item["available"],
                ]

    def attempt(fn):
        shop = {sci: "SciFier", rare: "Rarewaves", port: "Portobello"}[fn]
        started = time.perf_counter()
        try:
            row = fn()
            if not row:
                issues.append(f"{shop}: no matching print offer")
            return row
        except Exception as exc:
            issues.append(f"{shop}: {type(exc).__name__}")
            return None

        finally:
            print(f"Retailer {fn.__name__}: {(time.perf_counter()-started)*1000:.0f} ms", flush=True)

    jobs = {RETAILERS.submit(attempt, fn): name for fn, name in
            [(sci, "SciFier"), (rare, "Rarewaves"), (port, "Portobello")]}
    done, pending = wait(jobs, timeout=4)
    rows = [job.result() for job in done if job.result()]
    for job in pending:
        job.cancel()
        issues.append(jobs[job] + ": timeout")
    verified = [dict(d) for d in discounts if d["shop"] in {row[0] for row in rows}]
    return dict(
        at=int(time.time()),
        issues=sorted(issues), discounts=verified,
        rows=sorted(rows, key=lambda x: (x[4], x[3] is None, x[2] + (x[3] or 0))),
    )


def search_key(value):
    """Ignore differences in punctuation between catalogues without losing native titles."""
    return "".join(c for c in value.casefold().replace("&", "and") if c.isalnum())


def _suggestions(query, medium):
    if not providers.enabled("kitsu"):
        return []
    suffix = "&include=mappings" if medium == "anime" else ""
    data = json.loads(
        get(
            f"https://kitsu.io/api/edge/{medium}?filter%5Btext%5D={quote_plus(query)}{suffix}"
        )
    )
    links = {
        r["id"]: r["attributes"]["externalId"]
        for r in data.get("included", [])
        if r["attributes"].get("externalSite") == "anilist/anime"
    }
    mal_links = {
        r["id"]: r["attributes"]["externalId"]
        for r in data.get("included", [])
        if r["attributes"].get("externalSite") == "myanimelist/anime"
    }
    rows = []
    for item in data["data"]:
        attrs = item["attributes"]
        subtype = attrs.get("subtype")
        if attrs.get("nsfw") or attrs.get("ageRating") == "R18":
            continue
        if medium == "manga" and subtype not in ("novel", "manga"):
            continue
        titles = attrs.get("titles") or {}
        name = titles.get("en") or titles.get("en_us") or attrs.get("canonicalTitle")
        if not name or not search_key(name):
            continue
        aliases = [
            value
            for value in [
                name,
                *titles.values(),
                *(attrs.get("abbreviatedTitles") or []),
            ]
            if value
        ]
        if not any(search_key(query) in search_key(alias) for alias in aliases):
            continue
        maps = item.get("relationships", {}).get("mappings", {}).get("data", [])
        aid = next((str(links[m["id"]]) for m in maps if m["id"] in links), "")
        mal = next((str(mal_links[m["id"]]) for m in maps if m["id"] in mal_links), "")
        posters = attrs.get("posterImage") or {}
        rows.append(
            dict(
                title=name,
                kind="anime" if medium == "anime" else subtype,
                year=(attrs.get("startDate") or "")[:4],
                anilist=aid,
                mal=mal,
                image=posters.get("small") or posters.get("medium") or "",
                poster=posters.get("large") or posters.get("original") or "",
                banner=(attrs.get("coverImage") or {}).get("large"),
                format=subtype,
                kitsu=item["id"],
                upcoming=attrs.get("status") in ("tba", "unreleased", "upcoming"),
            )
        )
    return rows


def search_titles(query):
    # Prefer title search. An exact verified book also supports print-only setups.
    groups = {}
    failures = 0
    formats = providers.profile["formats"]
    media = []
    if "anime" in formats:
        media.append("anime")
    if set(formats) & {"manga", "novel"}:
        media.append("manga")
    jobs = [LOOKUPS.submit(search_medium, query, m) for m in media]
    done, pending = wait(jobs, timeout=3)
    for job in pending:
        job.cancel()
    failures += len(pending)
    for job in jobs:
        if job not in done:
            continue
        try:
            hits = job.result()
        except Exception:
            failures += 1
            continue
        for hit in hits:
            if hit["kind"] not in formats:
                continue
            key = search_key(hit["title"])
            group = groups.setdefault(key, {**hit, "formats": []})
            if hit["kind"] == "anime" and group["kind"] == "anime" and hit["format"] in ("TV", "tv"):
                group.update(hit)
            if hit["kind"] not in group["formats"]:
                group["formats"].append(hit["kind"])
                if hit["kind"] == "novel" or group["kind"] == "anime":
                    group["kind"] = hit["kind"]
    if not groups and set(formats) & {"manga", "novel"} and providers.enabled("uk"):
        def fallback():
            for isbn in list(book_candidates(query))[:5]:
                try:
                    book = check_uk(query, "novel" if "novel" in formats and "manga" not in formats else "manga", isbn)
                except Exception:
                    continue
                if book and book["kind"] in formats:
                    return [dict(title=query, kind=book["kind"], formats=[book["kind"]],
                                 image=book["image"], poster=book["image"], year="", format=book["kind"])]
        job = LOOKUPS.submit(fallback)
        if wait([job], timeout=2).done:
            result = job.result()
            if result:
                return result
        else:
            job.cancel()
            raise ValueError("Book search timed out. Try again.")
    if failures == len(jobs):
        raise ValueError("Online search is unavailable. Try again in a moment.")
    needle = search_key(query)

    def rank(hit):
        key = search_key(hit["title"])
        return (
            not key.startswith(needle),
            "anime" not in hit["formats"],
            key != needle,
            hit["format"] not in ("TV", "ONA"),
            len(key),
        )

    return sorted(groups.values(), key=rank)[:14]


def anime_prefix(query):
    """Resolve incomplete words that Kitsu's title search misses."""
    if not providers.enabled("anilist"):
        return []
    url = (
        "https://myanimelist.net/search/prefix.json?type=anime&keyword="
        + quote_plus(query)
        + "&v=1"
    )
    ids = [
        item["id"]
        for group in json.loads(get(url))["categories"]
        if group["type"] == "anime"
        for item in group["items"]
    ]
    if not ids:
        return []
    gql = """query ($ids:[Int]) {
       Page(perPage:12) {media(type:ANIME,idMal_in:$ids,isAdult:false) {
         id title{english romaji} startDate{year} format coverImage{large}
       }}
    }"""
    req = Request(
        "https://graphql.anilist.co",
        json.dumps({"query": gql, "variables": {"ids": ids}}).encode(),
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "ShelfCheck/1.0",
        },
    )
    with urlopen(req, timeout=6) as response:
        rows = json.load(response)["data"]["Page"]["media"]
    return [
        dict(
            title=r["title"]["english"] or r["title"]["romaji"],
            year=r["startDate"]["year"] or "",
            kind="anime",
            anilist=str(r["id"]),
            format=r["format"],
            image=r["coverImage"]["large"],
            poster=r["coverImage"]["large"],
        )
        for r in rows
        if any(search_key(query) in search_key(t) for t in r["title"].values() if t)
    ]


def search_medium(query, medium):
    try:
        rows = _suggestions(query, medium)
    except Exception:
        if medium != "anime":
            raise
        return anime_prefix(query)
    if medium == "anime" and not rows:
        return anime_prefix(query)
    return rows


def clean_text(value):
    return BeautifulSoup(value or "", "html.parser").get_text(" ", strip=True)


def media_info(aid):
    if not providers.enabled("anilist"):
        raise ValueError("AniList disabled")
    query = """query ($id:Int!) {
      Media(id:$id,type:ANIME) {
        id idMal title {english romaji} coverImage {large} description status genres bannerImage averageScore
        startDate {year month day} streamingEpisodes {title}
        characters(perPage:12,role:MAIN) {edges {
          node {name {full} image {medium} description(asHtml:false)}
          voiceActors {languageV2 name {full}}
        }}
        recommendations(sort:RATING_DESC,perPage:10) {nodes {
          rating mediaRecommendation {id isAdult title {english romaji} coverImage {large}}
        }}
        relations {edges {relationType node {
          id type isAdult title {english romaji} format status description
          startDate {year month day} coverImage {large}
        }}}
      }
    }"""
    req = Request("https://graphql.anilist.co",
                  json.dumps(dict(query=query, variables=dict(id=int(aid)))).encode(),
                  headers={"Content-Type": "application/json", "User-Agent": "ShelfCheck/1.0"})
    with urlopen(req, timeout=8) as response:
        return json.load(response)["data"]["Media"]


def media_title(media):
    return media["title"]["english"] or media["title"]["romaji"]


def season_fields(media):
    start = media["startDate"]
    fields = dict(upcoming=media["status"] == "NOT_YET_RELEASED",
                  year=start["year"] or "Announced")
    if all(start.get(field) for field in ("year", "month", "day")):
        fields["broadcast"] = date(start["year"], start["month"], start["day"]).isoformat()
    if media.get("description"):
        fields["overview"] = clean_text(media["description"])
    return fields


def related_anime(media):
    for edge in media["relations"]["edges"]:
        item = edge["node"]
        relation = edge["relationType"]
        if item["type"] != "ANIME" or item["isAdult"] or relation not in {
            "SEQUEL", "PREQUEL", "SIDE_STORY", "SPIN_OFF", "SUMMARY"
        }:
            continue
        fmt = item["format"]
        if fmt == "MOVIE":
            group = "Films"
        elif relation == "SPIN_OFF":
            group = "Spin-offs"
        elif fmt in ("SPECIAL", "OVA") or relation in ("SIDE_STORY", "SUMMARY"):
            group = "Specials"
        else:
            group = "Main Series"
        yield dict(al=item["id"], title=media_title(item), group=group,
                   image=item["coverImage"]["large"], **season_fields(item))


def recommendations(media):
    return [dict(title=media_title(item), image=item["coverImage"]["large"], al=item["id"])
            for row in media["recommendations"]["nodes"]
            if row["rating"] > 0 and (item := row["mediaRecommendation"])
            and not item["isAdult"]][:6]


def episode_list(kitsu):
    if not re.fullmatch(r"[0-9]+", str(kitsu)):
        return []
    url = f"https://kitsu.io/api/edge/anime/{kitsu}/episodes?page[limit]=20"
    episodes = []
    for offset in range(0, 2000, 20):
        page_data = json.loads(get(url + f"&page[offset]={offset}"))
        for row in page_data["data"]:
            attrs = row["attributes"]
            episodes.append(dict(number=attrs["number"],
                                 title=attrs.get("canonicalTitle"),
                                 summary=clean_text(attrs.get("synopsis"))[:350]))
        if not page_data.get("links", {}).get("next"):
            break
    return episodes
