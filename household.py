"""Shared shelf annotations, CSV setup and opt-in household delivery."""
import csv
import io
import json
import os
import re
import smtplib
from urllib.parse import urlsplit
import ssl
from datetime import date
from email.message import EmailMessage
from urllib.request import Request, urlopen
from uuid import uuid4



def read(store):
    row = store.db.execute("SELECT value FROM settings WHERE key='household'").fetchone()
    return json.loads(row[0]) if row else dict(readers={"Household": {}}, paid={}, channels=[])


def write(store, data):
    with store.db:
        store.db.execute("INSERT OR REPLACE INTO settings VALUES ('household', ?)",
                         (json.dumps(data),))


def channels():
    available = []
    if all(os.getenv("SHELFCHECK_" + key) for key in ("SMTP_HOST", "SMTP_FROM", "EMAIL_TO")):
        available.append("email")
    if re.fullmatch(r"[A-Za-z0-9_-]{16,64}", os.getenv("SHELFCHECK_NTFY_TOPIC", "")):
        available.append("phone")
    return available


def valid_reader(name):
    return re.fullmatch(r"[\w .'-]{1,40}", name) and name not in ("__proto__", "constructor")


def valid_cover(url):
    if not isinstance(url, str) or len(url) > 2048:
        return False
    parsed = urlsplit(url)
    return parsed.scheme == "https" and parsed.hostname and not parsed.username and not parsed.password


def edit(store, catalog, request):
    import sources
    data = read(store)
    if "channels" in request:
        selected = request["channels"]
        if not isinstance(selected, list) or not set(selected) <= set(channels()):
            raise ValueError("Channel unavailable")
        data["channels"] = selected
    else:
        name = request["reader"].strip()
        if not valid_reader(name):
            raise ValueError("Choose a name with up to 40 letters or numbers.")
        reader = data["readers"].setdefault(name, {})
        if "volume" in request:
            key, kind, n = request["volume"]
            series = catalog[key]
            if not (any((b["kind"], b["n"]) == (kind, n) for b in series["books"])
                    or (kind, int(n)) in sources.shelf_gaps(series, series["books"])):
                raise ValueError("Unknown volume")
            code = f"{key}:{kind}:{n}"
            # Merge fields independently so an old form can safely change just
            # reading progress without reverting a newer price or cover.
            # Older open tabs have no original values. Treat blank fields
            # as unchanged and require a reload to replace existing values.
            original = request.get("original", dict(status="", paid=None, cover=""))
            current = dict(status=reader.get(code, ""), paid=data["paid"].get(code),
                           cover=data.get("covers", {}).get(code, ""))
            request = dict(request)
            for field, value in current.items():
                if field not in request or request[field] == original[field]:
                    request[field] = value
                elif original[field] != value and request[field] != value:
                    raise ValueError("This record changed. Refresh the page and reopen the book.")
            status = request["status"]
            if status not in ("", "Wanted", "Preordered", "Reading", "Read"):
                raise ValueError("Unknown status")
            if status:
                reader[code] = status
            else:
                reader.pop(code, None)
            if "cover" in request:
                url = request["cover"].strip()
                covers = data.setdefault("covers", {})
                if url:
                    if not valid_cover(url):
                        raise ValueError("Use a public HTTPS image link.")
                    covers[code] = url
                else:
                    covers.pop(code, None)
            paid = request["paid"]
            if paid is None:
                data["paid"].pop(code, None)
            elif type(paid) is int and 0 <= paid <= 10000000:
                data["paid"][code] = paid
            else:
                raise ValueError("Check the amount paid")
    write(store, data)
    return data


def preview(text):
    import sources
    rows = []
    for row in csv.DictReader(io.StringIO(text.lstrip("\ufeff")), strict=True):
        title = row["title"].strip()
        kind = row["format"].strip().lower()
        count = int(row["volumes"])
        owned = int(row["owned"] or 0)
        if not (2 <= len(title) <= 150 and kind in ("manga", "novel")
                and 0 <= owned <= count <= 1000 and count and sources.search_key(title)):
            raise ValueError("Check titles, formats and volume counts.")
        rows.append(dict(title=title, kind=kind, count=count, owned=owned))
    if not rows or len(rows) > 100 or sum(r["count"] for r in rows) > 5000:
        raise ValueError("Choose 1–100 series and up to 5000 volumes.")
    return rows


def setup(store, catalog, personal, request):
    try:
        rows = preview(request["csv"])
    except (KeyError, AttributeError, csv.Error, TypeError) as exc:
        raise ValueError("Use CSV columns title,format,volumes,owned") from exc
    titles = {s["title"].casefold() for s in catalog.values()}
    for row in rows:
        title = row["title"].casefold()
        if title in titles:
            raise ValueError("Already listed: " + row["title"] + ". Use Mark several owned instead.")
        titles.add(title)
    if not request.get("confirm"):
        return dict(rows=rows)
    additions = {}
    claims = []
    for row in rows:
        key, kind = uuid4().hex[:12], row["kind"]
        additions[key] = dict(title=row["title"], kind=kind, genres=[], custom=True,
                              volumeCounts={kind: row["count"]}, books=[], seasons=[])
        claims.extend(f"slot:{key}:{kind}:{n}" for n in range(1, row["owned"] + 1))
    updated = dict(personal, following=personal["following"] + list(additions),
                   owned=sorted(set(personal["owned"]) | set(claims)))
    with store.db:
        for key, series in additions.items():
            store._write_series(key, series)
        store._write_personal(updated)
    catalog.update(additions)
    personal.update(updated)
    return dict(added=len(additions))


def send(channel, message):
    env = os.environ
    if channel == "phone":
        url = "https://ntfy.sh/" + env["SHELFCHECK_NTFY_TOPIC"]
        with urlopen(Request(url, data=message.encode(), headers={"Title": "ShelfCheck"}), timeout=8):
            return
    mail = EmailMessage()
    mail["From"] = env["SHELFCHECK_SMTP_FROM"]
    mail["To"] = env["SHELFCHECK_EMAIL_TO"]
    mail["Subject"] = "ShelfCheck updates"
    mail.set_content(message)
    with smtplib.SMTP(env["SHELFCHECK_SMTP_HOST"], int(env.get("SHELFCHECK_SMTP_PORT", 587)), timeout=8) as smtp:
        smtp.starttls(context=ssl.create_default_context())
        if env.get("SHELFCHECK_SMTP_USER"):
            smtp.login(env["SHELFCHECK_SMTP_USER"], env["SHELFCHECK_SMTP_PASSWORD"])
        smtp.send_message(mail)


def events(catalog, library, shopping):
    today = date.today().isoformat()
    owned = set(library["owned"])
    alerts = set(shopping["alerts"])
    results = {}
    for key, series in catalog.items():
        if series.get("removed") and key not in library["following"]:
            continue
        for book in series["books"]:
            isbn = book["isbn"]
            if isbn in owned:
                continue
            label = f'{series["title"]} ({book["kind"]}) Vol. {book["n"]}'
            if key in library["following"] and book["date"] == today:
                results["release:" + isbn] = label + " releases today"
            if isbn in alerts:
                deals = shopping["prices"].get(isbn, {}).get("discounts", [])
                if deals:
                    price = min(d["price"] for d in deals)
                    results[f"deal:{isbn}:{price}"] = f"{label} on deal for £{price / 100:.2f}"
    return results


def merge_backup(store, incoming, aliases, series):
    """Retain local annotations on conflicts. Never import delivery preferences."""
    data = read(store)
    if not isinstance(incoming, dict) or not isinstance(incoming.get("readers", {}), dict):
        raise ValueError("Invalid household backup")

    def merge(target, records, validate):
        if not isinstance(records, dict):
            raise ValueError("Invalid volume notes")
        for code, value in records.items():
            match = re.fullmatch(r"([\w-]+):(manga|novel):(\d+(?:\.\d+)?)", code)
            if not match or match[1] not in series or not validate(value):
                raise ValueError("Invalid volume record")
            key = aliases.get(match[1], match[1])
            target.setdefault(f"{key}:{match[2]}:{match[3]}", value)

    for name, records in incoming.get("readers", {}).items():
        if not valid_reader(name):
            raise ValueError("Invalid reader")
        merge(data["readers"].setdefault(name, {}), records,
              lambda value: value in ("Wanted", "Preordered", "Reading", "Read"))
    merge(data["paid"], incoming.get("paid", {}), lambda value: type(value) is int and 0 <= value <= 10000000)
    merge(data.setdefault("covers", {}), incoming.get("covers", {}), valid_cover)
    return data
