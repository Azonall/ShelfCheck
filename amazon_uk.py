"""Optional UK Creators API integration. Credentials stay on the server."""
import json
import os
import re
import threading
import time
from urllib.parse import urlsplit
from urllib.request import Request

import providers
import sources

CREATORS_API_ENABLED = False
TAG = os.getenv("AMAZON_UK_TAG", "")
CLIENT_ID = os.getenv("AMAZON_CLIENT_ID")
SECRET = os.getenv("AMAZON_CLIENT_SECRET")
MARKET = "www.amazon.co.uk"
lock = threading.Lock()
token = None
expires = 0
last_call = 0


def configured():
    return CREATORS_API_ENABLED and bool(CLIENT_ID and SECRET and TAG)


def post(url, body, **headers):
    request = Request(url, json.dumps(body).encode(),
                      {"Content-Type": "application/json", **headers})
    with providers.client.open(request, timeout=8) as response:
        return json.load(response)


def match(isbn, item):
    if not sources.valid(isbn):
        return None
    info = item.get("itemInfo", {})
    binding = info.get("classifications", {}).get("binding", {}).get("displayValue", "")
    if not sources.print_format(binding):
        return None
    ids = info.get("externalIds", {})
    codes = {re.sub(r"[- ]", "", str(code)) for field in ("eans", "isbns")
             for code in ids.get(field, {}).get("displayValues", [])}
    if isbn.startswith("978"):
        stem = isbn[3:12]
        digit = (-sum(int(c) * (10 - i) for i, c in enumerate(stem))) % 11
        short = stem + ("X" if digit == 10 else str(digit))
        if any(len(code) == 10 and code != short for code in codes):
            return None
        if short in codes:
            codes.add(isbn)
    if isbn not in codes or any(len(c) == 13 and c != isbn for c in codes):
        return None
    asin = item.get("asin", "")
    url = urlsplit(item.get("detailPageURL", ""))
    if (not re.fullmatch("[A-Z0-9]{10}", asin) or url.scheme != "https"
            or url.netloc != MARKET or url.path.rstrip("/") != "/dp/" + asin):
        return None
    for row in item.get("offersV2", {}).get("listings", []):
        if (row.get("availability", {}).get("type") != "IN_STOCK"
                or row.get("condition", {}).get("value") != "New"
                or not row.get("isBuyBoxWinner") or row.get("dealDetails")):
            continue
        price = row.get("price", {})
        money = price.get("money", {})
        if money.get("currency") != "GBP":
            continue
        value = sources.pennies(money["amount"])
        result = dict(url=item["detailPageURL"], price=value)
        basis = price.get("savingBasis", {}).get("money", {})
        savings = price.get("savings", {}).get("money", {})
        if basis.get("currency") == savings.get("currency") == "GBP":
            before = sources.pennies(basis["amount"])
            if before > value and before - value == sources.pennies(savings["amount"]):
                result["before"] = before
        return result


def lookup(isbn):
    global token, expires, last_call
    if not configured() or not sources.valid(isbn):
        return None
    with lock:
        if time.monotonic() >= expires:
            auth = post("https://api.amazon.co.uk/auth/o2/token", dict(
                grant_type="client_credentials", client_id=CLIENT_ID,
                client_secret=SECRET, scope="creatorsapi::default"))
            token = auth["access_token"]
            expires = time.monotonic() + int(auth["expires_in"]) - 60
        time.sleep(max(0, last_call + 1 - time.monotonic()))
        last_call = time.monotonic()
        data = post("https://creatorsapi.amazon/catalog/v1/searchItems", dict(
            keywords=isbn, searchIndex="Books", partnerTag=TAG, marketplace=MARKET,
            resources=["itemInfo.externalIds", "itemInfo.classifications",
                       "offersV2.listings.price", "offersV2.listings.condition",
                       "offersV2.listings.availability", "offersV2.listings.isBuyBoxWinner",
                       "offersV2.listings.dealDetails"]),
            **{"Authorization": "Bearer " + token, "x-marketplace": MARKET})
    for item in data.get("searchResult", {}).get("items", []):
        offer = match(isbn, item)
        if offer:
            return offer
