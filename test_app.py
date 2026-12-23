import copy
import json
import os
import sqlite3
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

# Keep the module-level database out of the project folder during tests.
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="shelfcheck-test-"))

import app  # noqa: E402
import sources  # noqa: E402
import store  # noqa: E402
from store import Store  # noqa: E402


def isbn13(stem):
    """Return a valid ISBN-13 for a 12-digit stem."""
    total = sum(int(d) * (1 if i % 2 == 0 else 3) for i, d in enumerate(stem))
    return stem + str((10 - total % 10) % 10)


def book(number, kind, isbn, when):
    return dict(
        n=str(number),
        kind=kind,
        isbn=isbn,
        date=when,
        source="https://example.test/" + isbn,
        image="https://example.test/cover-" + isbn + ".jpg",
    )


def fixture():
    """A small invented series, so tests never depend on real catalogue data."""
    return {
        "alya": dict(
            title="Test Series",
            kind="novel",
            genres=[],
            books=[
                book(n, "novel", isbn13("97800000001" + str(n)), "2020-01-0" + str(n))
                for n in range(1, 4)
            ],
            seasons=[
                dict(number=1, image="https://example.test/s1.jpg", dub=None, al=1001),
                dict(
                    number=2,
                    image="https://example.test/al181641.jpg",
                    dub=None,
                    al=181641,
                    upcoming=True,
                ),
            ],
        ),
        "one": dict(
            title="Other Series",
            kind="manga",
            genres=[],
            books=[book(1, "manga", isbn13("978000000100"), "2020-02-01")],
            seasons=[],
        ),
    }


class ProviderTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        context = patch.object(app.providers, "profile", dict(
            formats=["novel"], providers=["uk", "openlibrary"], keys={}
        ))
        context.start()
        self.addCleanup(context.stop)

    def test_private_keys_are_write_only_and_removable(self):
        data = dict(formats=["novel"], providers=["uk", "google"], revision=0)
        with self.assertRaises(ValueError):
            app.providers.save(self.directory, data)
        key = "example-test-key"
        profile = app.providers.save(self.directory, dict(data, keys={"google": key}))
        self.assertEqual(profile["configured"], ["google"])
        path = self.directory / "providers.json"
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        app.providers.load(self.directory)
        for payload in (profile, app.snapshot(), app.export_library()):
            self.assertNotIn(key, json.dumps(payload))
        with self.assertRaises(ValueError):
            app.providers.save(self.directory, data)
        app.providers.save(self.directory, dict(
            formats=["anime"], providers=["kitsu"], revision=1, keys={"google": None}
        ))
        self.assertNotIn(key, path.read_text())

    def test_catalogue_isbns_require_uk_verification(self):
        code = isbn13("978000000000")
        api = {"docs": [{"title": "Test Vol. 1", "isbn": [code, code, "invalid"]}]}
        series = dict(title="Test", kind="novel", books=[])
        with (
            patch.object(app.providers, "fetch", return_value=api) as fetch,
            patch.object(sources, "hachette", return_value=[]),
            patch.object(sources, "check_uk", return_value=None) as verify,
        ):
            books, _ = sources.discover(series)
            self.assertEqual(books, [])
            self.assertEqual(fetch.call_args.args[0], "openlibrary")
            verify.assert_called_once_with("Test", "novel", code)
            verify.return_value = book(1, "novel", code, "2020-01-01")
            books, _ = sources.discover(series)
            self.assertEqual([b["isbn"] for b in books], [code])

    def test_anime_only_skips_books_and_uses_jikan(self):
        app.providers.profile.update(formats=["anime"], providers=["jikan", "uk", "google"])
        series = dict(title="Test", kind="manga", books=[], seasons=[dict(number=1, mal=42)])
        data = {"data": [{"mal_id": 1, "title": "First"}], "pagination": {"has_next_page": False}}
        with patch.object(app.providers, "fetch", return_value=data) as fetch:
            self.assertEqual(sources.discover(series), ([], False))
            result = app.season_detail(series, 1)
            self.assertEqual(result["episodes"], [dict(number=1, title="First")])
            fetch.assert_called_once_with("jikan", "https://api.jikan.moe/v4/anime/42/episodes?page=1")

    def test_book_source_failure_does_not_hide_other_isbns(self):
        code = isbn13("978000000000")
        app.providers.profile.update(providers=["google", "openlibrary", "isbndb"])
        google = {"items": [{"volumeInfo": {
            "language": "en", "title": "Example Vol. 1", "description": "Synopsis",
            "industryIdentifiers": [{"type": "ISBN_13", "identifier": code}]
        }}]}
        commercial = {"books": [{"title": "Example Vol. 1", "isbn13": code}]}
        with patch.object(app.providers, "fetch", side_effect=[google, TimeoutError(), commercial]):
            self.assertEqual(sources.book_candidates("Example"), {code: "Synopsis"})


class VersionTests(unittest.TestCase):
    def test_update_status(self):
        with patch.object(app, "VERSION", "1.9.0"), patch.object(sources, "urlopen") as fetch:
            response = fetch.return_value.__enter__.return_value
            for value, newer in [("1.10.0", True), ("1.9.0", False), ("1.8.9", False)]:
                response.read.return_value = (value + "\n").encode()
                self.assertEqual(app.check_version(), dict(current="1.9.0", latest=value, newer=newer))
            response.read.return_value = b"not a version"
            self.assertIsNone(app.check_version()["latest"])
            fetch.side_effect = TimeoutError()
            self.assertEqual(app.check_version(), dict(current="1.9.0", latest=None))


class LibraryTests(unittest.TestCase):
    def setUp(self):
        contents = fixture()
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        database = Store(Path(temp.name))
        self.addCleanup(database.close)
        for key, series in contents.items():
            database.save_series(key, series)
        personal = dict(following=["alya"], owned=[], watched=[])
        database.save_personal(personal)
        context = patch.multiple(
            app,
            DATA=Path(temp.name),
            STORE=database,
            catalog=contents,
            personal=personal,
            cache={},
            suggestions={},
            checking=set(),
        )
        context.start()
        self.addCleanup(context.stop)
        self.series = contents["alya"]
        self.ids = [b["isbn"] for b in self.series["books"][:3]]

    def test_ambiguous_claim_never_owns_two_editions(self):
        claim = "slot:alya:novel:1"
        self.series["books"].pop(0)
        app.action("own", dict(id="alya", items=[claim], on=True))
        self.series["books"].extend(book(1, "novel", code, "2020-01-01")
                                    for code in [self.ids[0], "9780316315302"])
        self.assertEqual(app.library_view()["owned"], [claim])
        app.action("own", dict(id="alya", items=self.ids[:1], on=False))
        self.assertEqual(app.STORE.load_personal()["owned"], [claim])
        app.action("own", dict(id="alya", items=self.ids[:1], on=True))
        self.assertEqual(app.STORE.load_personal()["owned"], self.ids[:1])
        app.action("own", dict(id="alya", items=["9780316315302"], on=True))
        app.action("own", dict(id="alya", items=self.ids[:1], on=False))
        self.assertEqual(app.library_view()["owned"], ["9780316315302"])

    def test_removed_series_alerts_pause_until_restored(self):
        code = self.ids[0]
        app.action("alert", dict(id="alya", isbn=code, on=True))
        app.cache[code] = dict(at=app.time.time(), discounts=[dict(price=299)])
        app.action("remove", dict(id="alya", on=False))
        self.assertNotIn(code, app.shopping()["alerts"])
        self.assertFalse(app.household.events(app.catalog, app.library_view(), app.shopping()))
        with self.assertRaises(ValueError):
            app.action("alert", dict(id="alya", isbn=code, on=True))
        app.action("restore", dict(id="alya", on=True))
        self.assertIn(code, app.shopping()["alerts"])

    def test_concurrent_notes_merge_and_reject_conflicting_changes(self):
        record = dict(volume=["alya", "novel", "1"], reader="Alex", status="Read",
                      paid=799, cover="https://example.org/book.jpg")
        app.action("household", record)
        legacy = dict(record, reader="Pat", status="Read", paid=None, cover="")
        self.assertEqual(app.action("household", legacy)["paid"]["alya:novel:1"], 799)
        stale = dict(record, reader="Sam", status="Reading", cover="", paid=None,
                     original=dict(status="", cover="", paid=None))
        saved = app.action("household", stale)
        code = "alya:novel:1"
        self.assertEqual(saved["paid"][code], 799)
        self.assertEqual(saved["covers"][code], record["cover"])
        self.assertEqual(saved["readers"]["Sam"][code], "Reading")
        with self.assertRaises(ValueError):
            app.action("household", dict(stale, paid=900))
        self.assertEqual(app.household.read(app.STORE), saved)
        app.action("household", dict(stale, original=dict(status="Reading", paid=799,
                                                         cover=record["cover"])))
        self.assertNotIn(code, app.household.read(app.STORE)["paid"])

    def test_household_readers_share_costs_but_not_status(self):
        original = copy.deepcopy(app.personal)
        record = dict(volume=["alya", "novel", "1"], paid=795, reader="Alex",
                      status="Wanted", cover="https://example.org/cover.jpg")
        app.action("household", record)
        app.action("household", dict(record, reader="Sam", status="Read"))
        code = "alya:novel:1"
        data = app.snapshot()["household"]
        self.assertEqual(data["paid"], {code: 795})
        self.assertEqual(data["readers"]["Alex"][code], "Wanted")
        self.assertEqual(data["readers"]["Sam"][code], "Read")
        self.assertEqual(data["covers"][code], record["cover"])
        for invalid in (dict(paid=-1), dict(cover="file:///tmp/cover"), dict(status="Unknown")):
            with self.assertRaises(ValueError):
                app.action("household", dict(record, **invalid))
        self.assertEqual(app.snapshot()["household"], data)
        self.assertEqual(app.personal, original)

    def test_household_backup_remaps_keys_without_enabling_delivery(self):
        payload = app.export_library()
        payload["series"]["alternate"] = payload["series"].pop("alya")
        payload["household"] = dict(readers={"A": {"alternate:novel:1": "Read"}},
                                    paid={"alternate:novel:1": 500}, channels=["email"])
        app.import_library(payload)
        saved = app.snapshot()["household"]
        self.assertEqual(saved["readers"]["A"]["alya:novel:1"], "Read")
        self.assertEqual(saved["paid"]["alya:novel:1"], 500)
        self.assertEqual(saved["channels"], [])
        self.assertNotIn("channels", app.export_library()["household"])

    def test_guided_setup_preview_and_atomic_csv(self):
        text = 'title,format,volumes,owned\n"New, Title",novel,4,2\nManga Series,manga,7,0'
        before = copy.deepcopy(app.catalog)
        self.assertEqual(len(app.action("setup", dict(csv=text))["rows"]), 2)
        with self.assertRaises(ValueError):
            app.action("setup", dict(csv=text + "\nBad,manga,1,5", confirm=True))
        self.assertEqual(app.catalog, before)
        app.action("setup", dict(csv=text, confirm=True))
        self.assertEqual(len(app.STORE.load_personal()["owned"]), 2)
        self.assertEqual(len(app.STORE.load_catalog()), len(before) + 2)
        with self.assertRaises(ValueError):
            app.action("setup", dict(csv=text, confirm=True))

    def test_release_and_deal_delivery_opt_in_dedup_and_opt_out(self):
        self.series["books"][0]["date"] = date.today().isoformat()
        app.STORE.set_alert(self.ids[1], True)
        app.cache[self.ids[1]] = dict(at=app.time.time(), discounts=[dict(price=399)])
        with patch.object(app.household, "channels", return_value=["email","phone"]), patch.object(
                app.household, "send") as send:
            app.notify_household()
            send.assert_not_called()
            app.action("household", dict(channels=["email", "phone"]))
            app.notify_household()
            app.notify_household()
            self.assertEqual(send.call_count, 2)
            self.assertIn("releases today", send.call_args.args[1])
            self.assertIn("£3.99", send.call_args.args[1])
            app.action("own", dict(id="alya", items=[self.ids[1]], on=True))
            app.cache[self.ids[1]]["discounts"][0]["price"] = 200
            app.notify_household()
            self.assertEqual(send.call_count, 2)
            app.action("household", dict(channels=[]))
            self.series["books"][2]["date"] = date.today().isoformat()
            app.notify_household()
            self.assertEqual(send.call_count, 2)

    def test_existing_database_resolves_bundled_artwork(self):
        self.series["books"][0]["image"] = "/images/old.jpg"
        app.STORE.save_series("alya", self.series)
        app.STORE.artwork["old.jpg"] = "https://example.org/new.jpg"
        loaded = app.STORE.load_catalog()
        self.assertEqual(loaded["alya"]["books"][0]["image"], "https://example.org/new.jpg")

    def test_gate_covers_browser_exports_and_mutations(self):
        import base64
        import http.client
        import threading

        server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def status(path, method="GET", password=None):
            connection = http.client.HTTPConnection(*server.server_address, timeout=3)
            headers = {}
            if password:
                token = base64.b64encode(f"shelfcheck:{password}".encode()).decode()
                headers["Authorization"] = "Basic " + token
            try:
                connection.request(method, path, headers=headers)
                response = connection.getresponse()
                response.read()
                return response.status
            finally:
                connection.close()

        with patch.dict(os.environ, SHELFCHECK_PASSWORD=""):
            self.assertEqual(status("/"), 503)
            self.assertEqual(status("/health"), 200)
        with patch.dict(os.environ, SHELFCHECK_PASSWORD="test-password"):
            for path in ("/", "/api/library", "/api/export", "/api/shopping", "/app.js"):
                self.assertEqual(status(path), 401)
            self.assertEqual(status("/api/import", "POST"), 401)
            self.assertEqual(status("/api/library", password="wrong"), 401)
            self.assertEqual(status("/api/library", password="test-password"), 200)

    def test_unverified_ownership_survives_verification(self):
        first = self.series["books"].pop(0)
        code = "slot:alya:novel:1"
        app.action("watch", dict(id="alya", number=1, on=True))
        app.action("own", dict(id="alya", items=[code, self.ids[1]], on=True))
        self.assertIn(code, app.STORE.load_personal()["owned"])
        self.series["books"].append(first)
        self.assertIn(first["isbn"], app.snapshot()["library"]["owned"])
        with self.assertRaises(ValueError):
            app.action("alert", dict(id="alya", isbn=first["isbn"], on=True))
        app.action("own", dict(id="alya", items=[first["isbn"]], on=False))
        self.assertEqual(app.STORE.load_personal()["owned"], self.ids[1:2])
        self.assertEqual(app.personal["watched"], ["alya-1"])

    def test_numbered_slots_are_scoped_and_not_print_offers(self):
        self.series.update(title="A Certain Scientific Railgun", books=[])
        gaps = app.snapshot()["series"]["alya"]["gaps"]
        self.assertEqual(len(gaps), 20)
        self.assertTrue(all("isbn" not in gap for gap in gaps))
        for value in ("slot:one:manga:2", "slot:alya:novel:1", "slot:alya:manga:21"):
            with self.assertRaises(ValueError):
                app.action("own", dict(id="alya", items=[value], on=True))
        app.action("volume-count", dict(id="alya", kind="manga", count=21))
        app.action("own", dict(id="alya", items=["slot:alya:manga:21"], on=True))
        with self.assertRaises(ValueError):
            app.action("volume-count", dict(id="alya", kind="manga", count=20))

    def test_isbn_lookup_needs_confirmation_and_keeps_ownership_separate(self):
        data = dict(isbn="9780316315302", kind="novel")
        record = dict(name="Re:ZERO, Vol. 1 (Novel)", publisher="Little, Brown",
                      datePublished="2016-07-19", image="cover")
        with patch.object(sources, "portobello", return_value=(record, {}, False)):
            before = set(app.catalog)
            result = app.action("isbn", data)
            self.assertEqual(set(app.catalog), before)
            self.assertEqual(result["title"], "Re:ZERO")
            added = app.action("isbn", dict(data, confirm=["Re:ZERO", "novel", "1"]))
            self.assertIn(added["id"], app.personal["following"])
            self.assertEqual(app.personal["owned"], [])

    def test_remove_and_undo_keep_records(self):
        app.action("own", dict(id="alya", items=self.ids, on=True))
        app.action("watch", dict(id="alya", number=1, on=True))
        before = app.STORE.load_personal()
        app.action("remove", dict(id="alya", on=False))
        self.assertTrue(app.STORE.load_catalog()["alya"]["removed"])
        self.assertEqual(app.STORE.load_personal(), dict(before, following=[]))
        app.action("restore", dict(id="alya", on=True))
        self.assertEqual(app.STORE.load_personal(), before)

    def test_explicit_early_copy(self):
        self.series["books"][0]["date"] = (date.today() + timedelta(days=1)).isoformat()
        app.action("own", dict(id="alya", items=self.ids[:1], on=True, inHand=True))
        self.assertEqual(app.STORE.load_personal()["owned"], self.ids[:1])

    def test_seraph_manga_for_anime_record(self):
        self.series.update(title="Seraph of the End: Vampire Reign", books=[], kind="anime")
        self.assertEqual(len(app.snapshot()["series"]["alya"]["gaps"]), 35)
        with patch.object(sources, "book_candidates", return_value={}), patch.object(
                sources, "hachette", return_value=[]), patch.object(
                sources, "viz", return_value=self.ids[:1]) as viz, patch.object(
                sources, "check_uk", return_value=book(1, "manga", self.ids[0], "2020-01-01")), patch.object(
                sources, "scifier", return_value=[]):
            found, _ = sources.discover(self.series)
        viz.assert_called_once_with("Seraph of the End")
        self.assertEqual(found[0]["kind"], "manga")

    def test_rezero_unverified_slot_only_checks_the_selected_volume(self):
        self.series.update(title="Re:ZERO Starting Life in Another World",
                           books=self.series["books"][1:])
        code = "9780316315302"
        book_data = dict(name="Re:ZERO, Vol. 1 (Novel)", publisher="Little, Brown & Company",
                         image="cover", isbn=code, bookFormat="Paperback")
        with (
            patch.object(sources, "book_candidates") as search,
            patch.object(sources, "portobello", return_value=(
                book_data, dict(availabilityStarts="2016-07-19"), False
            )) as lookup,
        ):
            report = app.action("recheck", dict(id="alya", gap=["novel", 1]))
        lookup.assert_called_once_with(code)
        search.assert_not_called()
        self.assertEqual(app.catalog["alya"]["books"][0]["isbn"], code)
        self.assertEqual(report["changes"], ["Added novel vol. 1"])
        self.assertEqual(report["issues"], [])

    def test_recheck_rejects_different_print_format(self):
        old = copy.deepcopy(self.series)
        wrong = dict(old["books"][0], kind="manga")
        with (
            patch.object(sources, "check_uk", return_value=wrong),
            patch.object(sources, "quotes", side_effect=TimeoutError),
        ):
            result = app.action("recheck", dict(id="alya", isbn=self.ids[0]))
        self.assertEqual(app.catalog["alya"], old)
        self.assertIn("mismatch", " ".join(result["issues"]))

    def test_stale_offers_and_owned_books_excluded_from_shopping(self):
        app.cache[self.ids[0]] = dict(at=1, discounts=[dict(price=500, before=900)])
        app.cache[self.ids[1]] = dict(at=9999999999, discounts=[])
        self.assertEqual(list(app.shopping()["prices"]), self.ids[1:2])
        app.action("own", dict(id="alya", items=self.ids, on=True))
        self.assertEqual(app.shopping()["prices"], {})

    def test_force_book_only_bypasses_its_cache_and_preserves_marks(self):
        isbn = "9780316315302"
        self.series.update(title="Re:ZERO Starting Life in Another World")
        self.series["books"][0]["isbn"] = isbn
        app.action("own", dict(id="alya", items=[isbn], on=True))
        app.action("watch", dict(id="alya", number=1, on=True))
        before = copy.deepcopy(app.personal)
        app.cache.update({code: dict(at=9999999999, rows=[]) for code in (isbn, self.ids[1])})
        record = dict(name="Re:ZERO, Vol. 1 (Novel)", publisher=dict(name="Little, Brown & Company"),
                      image="cover", isbn=isbn, bookFormat="Paperback")
        with (
            patch.object(sources, "portobello", return_value=(record, dict(availabilityStarts="2016-07-19"), False)),
            patch.object(sources, "discover") as discover,
            patch.object(sources, "media_info") as media,
            patch.object(sources, "quotes", return_value=dict(at=123, rows=[["Shop", "", 820, 0, False]])) as quotes,
            patch.object(app.amazon_uk, "configured", return_value=False),
        ):
            report = app.action("recheck", dict(id="alya", isbn=isbn))
        quotes.assert_called_once_with(isbn)
        discover.assert_not_called()
        media.assert_not_called()
        self.assertEqual(app.cache[self.ids[1]]["at"], 9999999999)
        self.assertEqual(app.STORE.load_catalog()["alya"]["books"][0]["date"], "2016-07-19")
        self.assertTrue(report["changes"])
        self.assertEqual(app.STORE.load_personal(), before)
        self.assertEqual(app.personal, before)

    def test_failed_item_recheck_preserves_saved_data_and_prices(self):
        old = copy.deepcopy(self.series)
        code = self.ids[0]
        app.cache[code] = dict(at=100, rows=[["Shop", "", 1000, 0, False]])
        with (
            patch.object(sources, "check_uk", side_effect=TimeoutError),
            patch.object(sources, "quotes", side_effect=OSError),
        ):
            result = app.action("recheck", dict(id="alya", isbn=code))
        self.assertEqual(app.STORE.load_catalog()["alya"], old)
        self.assertEqual(app.cache[code]["at"], 100)
        self.assertEqual(len(result["issues"]), 2)
        self.assertEqual(app.STORE.reports()["alya:book-" + code], result)
        with self.assertRaises(ValueError):
            app.action("recheck", dict(id="alya", isbn=""))
        with self.assertRaises(ValueError):
            app.action("recheck", dict(id="alya", number=99))

    def test_force_film_has_no_sibling_or_series_side_effects(self):
        self.series["seasons"][0]["group"] = "Films"
        old = copy.deepcopy(self.series["seasons"][1])
        with (
            patch.object(app, "season_detail", return_value=dict(overview="New synopsis")) as lookup,
            patch.object(sources, "discover") as discover,
        ):
            app.action("recheck", dict(id="alya", number=1))
        self.assertEqual(lookup.call_args.args[1], 1)
        discover.assert_not_called()
        self.assertEqual(app.catalog["alya"]["seasons"][1], old)
        self.assertEqual(app.catalog["alya"]["seasons"][0]["overview"], "New synopsis")

    def test_series_recheck_bypasses_daily_cache_and_adds_announcements(self):
        self.series.update(al=1001, metadataAt=9999999999)
        other = copy.deepcopy(app.catalog["one"])
        addition = book(4, "novel", isbn13("978000000014"), "2030-01-01")
        media = dict(id=1001, startDate=dict(year=None), coverImage=dict(large="img"),
                     status="FINISHED", genres=[], recommendations=dict(nodes=[]),
                     relations=dict(edges=[dict(relationType="SEQUEL", node=dict(
                         type="ANIME", isAdult=False, format="TV", title=dict(english="New season"),
                         id=999, startDate=dict(year=None), status="NOT_YET_RELEASED",
                         coverImage=dict(large="img")))]))
        with (
            patch.object(sources, "discover", return_value=(self.series["books"] + [addition], False)),
            patch.object(sources, "media_info", return_value=media) as lookup,
        ):
            report = app.action("recheck", dict(id="alya"))
        lookup.assert_called_once_with(1001)
        self.assertIn("Added New season", report["changes"])
        self.assertIn("Added novel vol. 4", report["changes"])
        self.assertEqual(app.catalog["one"], other)

    def test_alert_opt_out_and_ownership_are_persistent(self):
        data = dict(id="alya", isbn=self.ids[0], on=True)
        app.action("alert", data)
        self.assertEqual(app.STORE.alerts(), self.ids[:1])
        app.action("alert", dict(data, on=False))
        self.assertEqual(app.STORE.alerts(), [])
        app.action("alert", data)
        app.action("own", dict(id="alya", items=self.ids, on=True))
        self.assertEqual(app.STORE.alerts(), [])
        with self.assertRaises(ValueError):
            app.action("alert", data)
        app.action("own", dict(id="alya", items=self.ids, on=False))
        self.assertEqual(app.STORE.alerts(), [])

    def test_creators_api_paused_even_with_credentials(self):
        with (
            patch.multiple(app.amazon_uk, CLIENT_ID="test", SECRET="test", TAG="test-21"),
            patch.object(app.amazon_uk, "post") as post,
            patch.object(sources, "quotes", return_value=dict(rows=[], at=1)),
        ):
            self.assertIsNone(app.amazon_uk.lookup("9780316315302"))
            self.assertNotIn("amazon", app.prices("9780316315302", force=True))
            self.assertEqual(app.shopping()["tag"], "test-21")
            post.assert_not_called()

    def test_exact_amazon_uk_print_offer_and_verified_discount(self):
        code = "9780316315302"
        listing = dict(condition=dict(value="New"), availability=dict(type="IN_STOCK"),
                       isBuyBoxWinner=True, price=dict(money=dict(currency="GBP", amount=8),
                       savingBasis=dict(money=dict(currency="GBP", amount=10)),
                       savings=dict(money=dict(currency="GBP", amount=2))))
        info = dict(classifications=dict(binding=dict(displayValue="Paperback")),
                    externalIds=dict(eans=dict(displayValues=[code])))
        item = dict(asin="0316315303", detailPageURL="https://www.amazon.co.uk/dp/0316315303",
                    itemInfo=info, offersV2=dict(listings=[listing]))
        self.assertEqual(app.amazon_uk.match(code, item)["before"], 1000)
        listing["price"]["savings"]["money"]["amount"] = 3
        self.assertNotIn("before", app.amazon_uk.match(code, item))
        self.assertIsNone(app.amazon_uk.match(self.ids[0], item))
        info["classifications"]["binding"]["displayValue"] = "Kindle Edition"
        self.assertIsNone(app.amazon_uk.match(code, item))
        info["classifications"]["binding"]["displayValue"] = "Paperback"
        listing["price"]["money"]["currency"] = "USD"
        self.assertIsNone(app.amazon_uk.match(code, item))

    def test_franchise_add_is_idempotent_and_leaves_marks_empty(self):
        film = dict(title="One Piece Film: Red", formats=["anime"], anilist="141902")
        with patch.object(sources, "search_titles", return_value=[film]), patch.object(
            app.threading, "Thread"
        ):
            hits = app.action("search", {"query": "One Piece"})
            self.assertEqual([h["title"] for h in hits], ["One Piece"])
            pick = dict(query="One Piece", title="One Piece")
            key = app.quick_add(pick)["id"]
            self.assertEqual(app.quick_add(pick)["id"], key)
        series = app.catalog[key]
        app.known_links(series)
        ids = [v["al"] for v in series["seasons"]]
        self.assertEqual(ids.count(141902), 1)
        self.assertEqual(app.personal["owned"], [])
        self.assertEqual(app.personal["watched"], [])
        self.assertEqual(len(app.catalog), 3)
        self.assertTrue(series["recommendations"])

    def test_undated_alya_sequel_and_distinct_dates(self):
        series = self.series
        series.update(title="Alya Sometimes Hides Her Feelings in Russian", seasons=[])
        with patch.object(sources, "media_info", side_effect=OSError):
            app.enrich("alya")
        seasons = app.catalog["alya"]["seasons"]
        self.assertEqual([v["al"] for v in seasons], [162804, 181641])
        self.assertTrue(seasons[1]["upcoming"])
        with self.assertRaises(ValueError):
            app.action("watch", dict(id="alya", number=2, on=True))
        node = dict(id=181641, type="ANIME", format="TV", isAdult=False,
                    status="NOT_YET_RELEASED", startDate=dict(year=None, month=None, day=None),
                    title=dict(english="Alya Season 2"), coverImage=dict(large="poster"))
        media = dict(id=162804, genres=[], recommendations=dict(nodes=[]),
                     relations=dict(edges=[dict(relationType="SEQUEL", node=node),
                                           dict(relationType="OTHER", node=dict(node, id=999))]))
        app.merge_franchise(app.catalog["alya"], media)
        self.assertEqual(len(seasons), 2)
        self.assertNotIn("broadcast", seasons[1])
        node["startDate"] = dict(year=2030, month=1, day=3)
        app.merge_franchise(app.catalog["alya"], media)
        self.assertEqual(seasons[1]["broadcast"], "2030-01-03")
        self.assertNotIn("ukDate", seasons[1])
        self.assertNotIn("dubDate", seasons[1])

    def test_voice_credits_and_episode_metadata(self):
        actors = [dict(languageV2=lang) for lang in ("Japanese", "English", "English")]
        media = dict(status="FINISHED", startDate=dict(year=2020, month=2, day=1),
                     characters=dict(edges=[dict(voiceActors=actors)]), streamingEpisodes=[])
        actors[1]["name"] = {"full": "Example Actor"}
        media["characters"]["edges"][0]["node"] = dict(
            name=dict(full="Lead"), image=dict(medium="portrait"), description="A student."
        )
        self.series["seasons"][0]["kitsu"] = "12"
        episodes = [dict(title="First", number=1, summary="An introduction")]
        with patch.object(sources, "media_info", return_value=media), patch.object(
            sources, "episode_list", return_value=episodes
        ):
            details = app.action("episodes", dict(id="alya", number=1))
        self.assertEqual(details["languages"], ["English"])
        self.assertEqual(details["episodes"], episodes)
        self.assertEqual(details["cast"][0]["voices"], [
            {"language": "English", "name": "Example Actor"}
        ])

    def test_bulk_and_independent_watched(self):
        app.action("own", dict(id="alya", items=self.ids, on=True))
        app.action("watch", dict(id="alya", number=1, on=True))
        app.action("own", dict(id="alya", items=self.ids[:1], on=False))
        app.action("follow", dict(id="alya", on=False))
        self.assertEqual(
            app.STORE.load_personal(),
            dict(following=[], owned=sorted(self.ids[1:]), watched=["alya-1"]),
        )

    def test_future_and_cross_series_are_atomic(self):
        self.series["books"][1]["date"] = (date.today() + timedelta(days=2)).isoformat()
        for key in ["alya", "one"]:
            with self.assertRaises(ValueError):
                app.action("own", dict(id=key, items=self.ids, on=True))
        self.assertEqual(app.personal["owned"], [])
        with self.assertRaises(ValueError):
            app.action("watch", dict(id="alya", number=2, on=True))

    def test_refresh_never_writes_personal_data(self):
        app.action("own", dict(id="alya", items=self.ids, on=True))
        app.action("watch", dict(id="alya", number=1, on=True))
        before = app.STORE.load_personal()
        books = copy.deepcopy(self.series["books"])
        books[0]["date"] = "2023-01-01"
        with patch.object(sources, "discover", return_value=(books, False)) as lookup:
            app.refresh()
            self.assertEqual(lookup.call_count, 1)
        self.assertEqual(app.catalog["alya"]["books"][0]["date"], "2023-01-01")
        with patch.object(sources, "hachette", side_effect=TimeoutError):
            app.catalog["alya"]["books"] = []
            app.refresh()
            self.assertTrue(self.series["partial"])
        self.assertEqual(before, app.STORE.load_personal())

    def test_failed_sync_keeps_previous_catalogue(self):
        old = copy.deepcopy(self.series["books"])
        with patch.object(sources, "get", side_effect=TimeoutError):
            app.refresh()
        self.assertTrue(self.series["partial"])
        self.assertEqual(old, self.series["books"])

    def test_price_no_matching_volume(self):
        with self.assertRaises(ValueError):
            app.action("prices", dict(id="angel", isbn=self.ids[0]))

    def test_reject_digital_japanese_unrelated_or_invalid(self):
        self.assertFalse(sources.valid("9784041148327"))
        self.assertFalse(sources.valid("9781975347841"))
        self.assertIsNone(
            sources.edition(
                "Other", "Title, Vol. 11", "manga", self.ids[0], "2026-01-02", "", ""
            )
        )
        for language, format in [("ja", "Paperback"), ("en", "EBook")]:
            record = dict(
                isbn=self.ids[0],
                name="Test, Vol. 2",
                publisher={"name": "Yen Press"},
                image="",
                inLanguage=language,
                bookFormat=format,
            )
            html = "".join(
                '<script type="application/ld+json">'
                + json.dumps(
                    {
                        "@type": typ,
                        **record,
                        "offers": dict(availabilityStarts="2026-10-01"),
                    }
                )
                + "</script>"
                for typ in ("Book", "Product")
            )
            with patch.object(sources, "get", return_value=html):
                if language == "ja":
                    self.assertIsNone(sources.check_uk("Test", "manga", self.ids[0]))
                else:
                    with self.assertRaises(ValueError):
                        sources.check_uk("Test", "manga", self.ids[0])

    def test_backlist_repair_from_uk_book_records_without_offers(self):
        cases = [
            ("A Certain Magical Index", "novel", 13),
            ("Strike the Blood", "novel", 7),
            ("Re:Zero Starting Life in Another World", "novel", 8),
            ("Attack on Titan", "manga", 2),
            ("The Quintessential Quintuplets", "manga", 3),
        ]
        for title, kind, first in cases:
            with self.subTest(title=title):
                codes = {i: isbn13(f"9780000000{i:02}") for i in range(1, first + 1)}
                saved = book(first, kind, codes[first], "2020-01-01")
                saved["source"] = sources.PORT + saved["isbn"]
                series = dict(title=title, kind=kind, books=[saved], checked=9999999999)
                self.assertTrue(app.needs_print_check(series))

                def lookup(url):
                    if url.startswith(sources.SCI):
                        # Only the alternate query returns the older edition.
                        if "Vol." in url:
                            raise TimeoutError()
                        number = int(url.split("+")[-1])
                        return (
                            '<article class="card"><h4 class="card-title">'
                            f'<a href="https://scifier.com/book-{codes[number]}/">'
                            f'{title} {number}</a></h4></article>'
                        )
                    code = url.removeprefix(sources.PORT)
                    n = next(i for i in codes if codes[i] == code)
                    name = f"{title} (light novel), Vol. {n}" if kind == "novel" else f"{title} {n}"
                    record = {
                        "@type": "Book", "isbn": code, "name": name,
                        "bookFormat": "https://schema.org/Paperback",
                        "datePublished": "2019-01-01", "inLanguage": "en",
                        "publisher": "Yen Press" if kind == "novel" else "Kodansha",
                    }
                    return '<script type="application/ld+json">' + json.dumps(
                        {"@graph": [record]}
                    ) + '</script>'

                with patch.object(sources, "hachette", return_value=[]), patch.object(
                    sources, "get", side_effect=lookup
                ):
                    found, _ = sources.discover(series)
                self.assertEqual([b["isbn"] for b in found], list(codes.values()))
                self.assertTrue(all(b["kind"] == kind for b in found))
                self.assertFalse(app.needs_print_check(dict(series, books=found)))

    def test_partial_lookup_keeps_confirmed_volumes_and_retries_later_numbers(self):
        series = dict(title="Test", kind="novel", books=[self.series["books"][2]])
        card = sources.BeautifulSoup("Test", "html.parser")

        def search(query, **kwargs):
            if query.endswith("1"):
                raise TimeoutError()
            return [(self.ids[1], "", card)]

        with (
            patch.object(sources, "hachette", return_value=[]),
            patch.object(sources, "page", side_effect=TimeoutError),
            patch.object(sources, "scifier", side_effect=search),
            patch.object(sources, "check_uk", return_value=self.series["books"][1]),
        ):
            found, partial = sources.discover(series)
        self.assertTrue(partial)
        self.assertEqual([b["n"] for b in found], ["2", "3"])

    def test_rezero_recovers_early_novels_without_mixing_formats(self):
        title = "Re:Zero Starting Life in Another World"
        books = [book(i, "novel", isbn13(f"9780000000{i:02}"), "2020-01-01")
                 for i in range(1, 10)]
        for entry in books:
            entry["source"] = sources.PORT + entry["isbn"]
        series = dict(title=title, kind="novel", books=[books[8], books[7], self.series["books"][0] | {"kind": "manga"}])
        card = sources.BeautifulSoup(title, "html.parser")

        def search(query, *, first_page):
            self.assertTrue(first_page)
            number = int(query.split()[-1])
            return [(books[number - 1]["isbn"], "", card)]

        by_isbn = {b["isbn"]: b for b in books + series["books"]}
        with (
            patch.object(sources, "hachette", return_value=[]),
            patch.object(sources, "scifier", side_effect=search),
            patch.object(sources, "check_uk", side_effect=lambda t, k, code: by_isbn[code]),
            patch.object(sources, "page", side_effect=TimeoutError),
        ):
            found, _ = sources.discover(series)
        self.assertEqual([b["n"] for b in found if b["kind"] == "novel"], list("123456789"))
        self.assertEqual(len(found), 10)

    def test_new_discovery_and_delayed_volume(self):
        series = dict(title="Test", kind="novel", books=[])
        code = self.ids[0]
        url = sources.HUK + "/titles/test/" + code + "/"
        for day in ("2027-01-02", "2027-04-12"):
            book = {
                "@type": ["Product", "Book"],
                "name": "Test, Vol. 2.5 (manga)",
                "isbn": code,
                "bookFormat": "Paperback",
                "datePublished": day,
                "image": ["art"],
                "brand": {"name": "Yen Press"},
            }
            with (
                patch.object(
                    sources,
                    "hachette",
                    return_value=[("Test", "Test, Vol. 2.5", code, url)],
                ),
                patch.object(sources, "structured", return_value=book),
                patch.object(sources, "page"),
            ):
                series["books"], partial = sources.discover(series)
            self.assertFalse(partial)
            self.assertEqual(len(series["books"]), 1)
            self.assertEqual(series["books"][0]["date"], day)
            self.assertEqual(series["books"][0]["n"], "2.5")
            self.assertEqual(series["books"][0]["kind"], "manga")

    def test_search_cache_and_formats(self):
        def media(query, medium):
            return [
                dict(
                    title="Blue Lock",
                    kind=medium,
                    format="TV",
                    anilist="137822",
                    poster="test",
                )
            ]

        with patch.object(sources, "search_medium", side_effect=media) as fetch:
            self.assertEqual(app.search("b"), [])
            hits = app.search("blue lo")
            self.assertEqual(hits[0]["formats"], ["anime", "manga"])
            self.assertEqual(app.search("Blue Lo"), hits)
            self.assertEqual(fetch.call_count, 2)
            self.assertEqual(app.personal["following"], ["alya"])

    def test_quick_add_follow_once_and_keep_marks(self):
        app.action("own", dict(id="alya", items=self.ids, on=True))
        hit = dict(
            title="Blue Lock",
            kind="manga",
            formats=["anime", "manga"],
            anilist="137822",
            poster="art",
            year="2022",
        )
        with (
            patch.object(sources, "search_titles", return_value=[hit]),
            patch.object(app, "anime_info", side_effect=ValueError),
            patch.object(app.threading, "Thread"),
        ):
            app.search("blue lo")
            pick = dict(title="Blue Lock", query="blue lo", dub="yes")
            key = app.action("pick", pick)["id"]
            self.assertEqual(app.action("pick", pick)["id"], key)
            self.assertEqual(app.personal["following"].count(key), 1)
            self.assertEqual(app.personal["owned"], sorted(self.ids))
            self.assertEqual(len(app.catalog[key]["seasons"]), 1)
            self.assertIs(app.catalog[key]["seasons"][0]["dub"], True)
            with self.assertRaises(ValueError):
                app.action("pick", dict(pick, seasonOf=key))
            with self.assertRaises(ValueError):
                app.action("pick", dict(pick, title="Fake result"))
            with patch.object(sources, "discover", return_value=([], False)):
                app.import_print(key)
            self.assertNotIn(key, app.checking)

    def test_quick_season_rejects_existing_season(self):
        hit = dict(
            title="Alya season 2",
            kind="anime",
            formats=["anime"],
            anilist="181641",
            poster="art",
            year="2027",
        )
        with (
            patch.object(sources, "search_titles", return_value=[hit]),
            patch.object(app, "anime_info", side_effect=ValueError),
        ):
            app.search("Alya")
            with self.assertRaises(ValueError):
                app.action(
                    "pick", dict(query="Alya", title="Alya season 2", seasonOf="alya")
                )
            self.assertEqual(len(app.catalog["alya"]["seasons"]), 2)


class StorageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)

    def legacy_files(self, catalogue, library):
        (self.dir / "catalogue.json").write_text(json.dumps(catalogue))
        (self.dir / "library.json").write_text(json.dumps(library))

    def test_fresh_install_starts_empty(self):
        database = Store(self.dir)
        self.addCleanup(database.close)
        self.assertEqual(database.load_catalog(), {})
        self.assertEqual(
            database.load_personal(), dict(following=[], owned=[], watched=[])
        )
        self.assertEqual(database.version(), store.LATEST)
        self.assertTrue((self.dir / store.DB_NAME).exists())

    def test_repository_ships_no_personal_or_starter_data(self):
        root = app.ROOT
        self.assertFalse((root / "catalogue.json").exists())
        for name in ("library.json", "shelfcheck.sqlite3"):
            self.assertFalse((root / name).exists(), name)
        self.assertTrue((root / "legacy" / "artwork.json").exists())

    def test_legacy_import_converts_and_keeps_originals(self):
        catalogue = fixture()
        catalogue["alya"]["banner"] = "/images/alya.jpg"
        catalogue["alya"]["books"][0]["image"] = "/images/unknown.jpg"
        self.legacy_files(
            catalogue, dict(following=["alya"], owned=["9780000000001"], watched=[])
        )
        artwork = {"alya.jpg": "https://example.test/alya.jpg"}
        database = Store(self.dir, artwork)
        self.addCleanup(database.close)
        self.assertEqual(database.load_catalog()["alya"]["banner"], artwork["alya.jpg"])
        self.assertEqual(
            database.load_catalog()["alya"]["books"][0]["image"], "/images/unknown.jpg"
        )
        self.assertEqual(database.load_personal()["owned"], ["9780000000001"])
        copies = list((self.dir / store.BACKUP_DIR).glob("pre-import-*/*.json"))
        self.assertEqual(len(copies), 2)
        self.assertTrue((self.dir / "library.json").exists())
        database.close()
        again = Store(self.dir, artwork)
        self.addCleanup(again.close)
        self.assertEqual(len(again.load_catalog()), 2)

    def test_schema_upgrade_backs_up_first(self):
        database = Store(self.dir)
        database.close()
        upgraded = {**store.MIGRATIONS, 2: "CREATE TABLE extra (x TEXT);"}
        with patch.multiple(store, MIGRATIONS=upgraded, LATEST=2):
            reopened = Store(self.dir)
            self.addCleanup(reopened.close)
            self.assertEqual(reopened.version(), 2)
        backups = list((self.dir / store.BACKUP_DIR).glob("pre-migrate-*.sqlite3"))
        self.assertEqual(len(backups), 1)
        old = sqlite3.connect(backups[0])
        try:
            self.assertEqual(old.execute("PRAGMA user_version").fetchone()[0], 1)
        finally:
            old.close()

    def test_export_import_merges_without_removing_data(self):
        source = Store(self.dir / "a")
        self.addCleanup(source.close)
        catalog = fixture()
        personal = dict(following=["alya"], owned=["9780000000001"], watched=[])
        for key, series in catalog.items():
            source.save_series(key, series)
        source.save_personal(personal)
        payload = json.loads(json.dumps(source.export_payload(catalog, personal)))

        target = Store(self.dir / "b")
        self.addCleanup(target.close)
        local_catalog = {"one": fixture()["one"]}
        local = dict(following=["one"], owned=["9780000000100"], watched=["one-1"])
        target.save_series("one", local_catalog["one"])
        target.save_personal(local)
        added = target.import_payload(payload, local_catalog, local)
        self.assertEqual(added, 1)
        self.assertEqual(set(local_catalog), {"one", "alya"})
        self.assertEqual(target.load_personal()["owned"], ["9780000000001", "9780000000100"])
        self.assertEqual(target.load_personal()["following"], ["one", "alya"])
        self.assertEqual(target.load_personal()["watched"], ["one-1"])
        self.assertEqual(len(list((self.dir / "b" / store.BACKUP_DIR).glob("pre-import-*"))), 1)
        target.import_payload(payload, local_catalog, local)
        self.assertEqual(target.load_personal()["following"], ["one", "alya"])

    def test_import_rejects_foreign_or_malformed_files(self):
        database = Store(self.dir)
        self.addCleanup(database.close)
        catalog, personal = {}, dict(following=[], owned=[], watched=[])
        bad = [
            {"format": "other", "format_version": 1, "series": {}, "library": {}},
            {"format": "shelfcheck", "format_version": 9, "series": {}, "library": {}},
            {
                "format": "shelfcheck",
                "format_version": 1,
                "series": {"../evil": {"title": "x", "kind": "manga"}},
                "library": {},
            },
            {
                "format": "shelfcheck",
                "format_version": 1,
                "series": {"ok": {"title": "x", "kind": "video"}},
                "library": {},
            },
            ["not", "an", "object"],
        ]
        for payload in bad:
            with self.subTest(payload=payload):
                with self.assertRaises(ValueError):
                    database.import_payload(payload, catalog, personal)
        self.assertEqual(catalog, {})

    def test_daily_backup_is_pruned(self):
        database = Store(self.dir)
        self.addCleanup(database.close)
        folder = self.dir / store.BACKUP_DIR
        folder.mkdir(exist_ok=True)
        for path in folder.glob("daily-*.sqlite3"):
            path.unlink()
        for n in range(store.DAILY_KEEP + 3):
            path = folder / f"daily-2000010{n:02d}-000000.sqlite3"
            path.write_bytes(b"")
            os.utime(path, (1, 1))  # looks a day old, so a new copy is due
        database.backup_if_due()
        remaining = sorted(folder.glob("daily-*.sqlite3"))
        self.assertLessEqual(len(remaining), store.DAILY_KEEP)


class ImportHardeningTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.database = Store(self.dir)
        self.addCleanup(self.database.close)

    def payload(self, series, library=None):
        return {
            "format": store.EXPORT_FORMAT,
            "format_version": store.EXPORT_VERSION,
            "series": series,
            "library": library or dict(following=[], owned=[], watched=[]),
        }

    def test_rejects_series_the_interface_cannot_display(self):
        good = fixture()["alya"]
        broken = [
            {**good, "books": [{**good["books"][0], "date": "not-a-date"}]},
            {**good, "books": [{k: v for k, v in good["books"][0].items() if k != "source"}]},
            {**good, "seasons": [{"image": "x.jpg"}]},
            {**good, "seasons": [{**good["seasons"][0], "number": "1"}]},
            {**good, "genres": "Comedy"},
            {**good, "banner": 5},
        ]
        for record in broken:
            with self.subTest(record=record):
                catalog, personal = {}, dict(following=[], owned=[], watched=[])
                with self.assertRaises(ValueError):
                    self.database.import_payload(
                        self.payload({"alya": record}), catalog, personal
                    )
                self.assertEqual(catalog, {})

    def test_same_title_and_format_is_merged_not_duplicated(self):
        local = fixture()
        self.database.save_series("local-alya", local["alya"])
        self.database.save_personal(dict(following=[], owned=[], watched=[]))
        catalog = {"local-alya": local["alya"]}
        personal = dict(following=[], owned=[], watched=[])
        exported = {"other-key": copy.deepcopy(local["alya"])}
        library = dict(following=["other-key"], owned=[], watched=["other-key-1"])
        added = self.database.import_payload(
            self.payload(exported, library), catalog, personal
        )
        self.assertEqual(added, 0)
        self.assertEqual(list(catalog), ["local-alya"])
        self.assertEqual(personal["following"], ["local-alya"])
        self.assertEqual(personal["watched"], ["local-alya-1"])

    def test_import_drops_references_to_unknown_series(self):
        catalog, personal = {}, dict(following=[], owned=[], watched=[])
        self.database.import_payload(
            self.payload(
                {},
                dict(following=["ghost"], owned=[], watched=["ghost-1"]),
            ),
            catalog,
            personal,
        )
        self.assertEqual(personal["following"], [])
        self.assertEqual(personal["watched"], [])

    def test_failed_migration_rolls_back_completely(self):
        self.database.close()
        broken = {**store.MIGRATIONS, 2: "CREATE TABLE extra (x TEXT); INSERT INTO missing VALUES (1);"}
        with patch.multiple(store, MIGRATIONS=broken, LATEST=2):
            with self.assertRaises(sqlite3.OperationalError):
                Store(self.dir)
        check = sqlite3.connect(self.dir / store.DB_NAME)
        try:
            self.assertEqual(check.execute("PRAGMA user_version").fetchone()[0], 1)
            tables = {r[0] for r in check.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertNotIn("extra", tables)
        finally:
            check.close()


if __name__ == "__main__":
    unittest.main()
