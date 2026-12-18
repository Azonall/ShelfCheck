import copy
import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import app
import sources


class LibraryTests(unittest.TestCase):
    def setUp(self):
        contents = copy.deepcopy(app.catalog)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        context = patch.multiple(
            app,
            DATA=Path(temp.name),
            catalog=contents,
            personal=dict(following=["alya"], owned=[], watched=[]),
            cache={},
            suggestions={},
            checking=set(),
        )
        context.start()
        self.addCleanup(context.stop)
        self.series = contents["alya"]
        self.ids = [b["isbn"] for b in self.series["books"][:3]]

    def test_isbns_images_dates(self):
        for series in json.loads((app.ROOT / "catalogue.json").read_text()).values():
            for book in series["books"]:
                self.assertTrue(sources.valid(book["isbn"]))
                self.assertIn(book["isbn"], book["source"])
                date.fromisoformat(book["date"])
                self.assertTrue(
                    book["source"].startswith((sources.HUK + "/", sources.PORT))
                )
            for path in [
                series.get("banner"),
                series.get("logo"),
                *(card["image"] for card in series["books"] + series["seasons"]),
            ]:
                if path:
                    self.assertTrue(path.startswith("/images/"), path)
                    self.assertTrue(
                        app.ARTWORK[path.removeprefix("/images/")].startswith(
                            "https://"
                        ),
                        path,
                    )

    def test_bulk_and_independent_watched(self):
        app.action("own", dict(id="alya", items=self.ids, on=True))
        app.action("watch", dict(id="alya", number=1, on=True))
        app.action("own", dict(id="alya", items=self.ids[:1], on=False))
        app.action("follow", dict(id="alya", on=False))
        self.assertEqual(
            app.read("library.json", {}),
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
        before = (app.DATA / "library.json").read_bytes()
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
        self.assertEqual(before, (app.DATA / "library.json").read_bytes())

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

    def test_quick_season_respects_starter_posters(self):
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


if __name__ == "__main__":
    unittest.main()
