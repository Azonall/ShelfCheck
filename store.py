"""SQLite storage for ShelfCheck. Personal data lives only in the data folder.

The database holds series records as JSON documents plus the personal state
(follows, owned volumes, watched seasons) in normalised tables. Schema changes
are versioned with PRAGMA user_version. A copy of the database is written to
backups/ before any schema change or legacy import, and once a day.
"""

import household
import json
import re
import shutil
import sqlite3
import time
from datetime import date, datetime
from pathlib import Path

DB_NAME = "shelfcheck.sqlite3"
BACKUP_DIR = "backups"
DAILY_KEEP = 14
EXPORT_FORMAT = "shelfcheck"
EXPORT_VERSION = 1
LEGACY_FILES = ("library.json", "catalogue.json")

MIGRATIONS = {
    1: """
    CREATE TABLE series (
        key TEXT PRIMARY KEY,
        title TEXT NOT NULL,
        kind TEXT NOT NULL,
        data TEXT NOT NULL
    );
    CREATE TABLE follows (
        key TEXT PRIMARY KEY REFERENCES series(key) ON DELETE CASCADE,
        position INTEGER NOT NULL
    );
    CREATE TABLE owned (isbn TEXT PRIMARY KEY);
    CREATE TABLE watched (item TEXT PRIMARY KEY);
    CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    """,
}
LATEST = max(MIGRATIONS)


ISBN = re.compile(r"[0-9X]{10,13}")
TEXT_FIELDS = ("banner", "logo", "poster", "description")


def _is_text(value):
    return value is None or isinstance(value, str)


def check_series(record):
    """Reject imported records the interface cannot display safely."""
    bad = ValueError("The export has an invalid series record.")
    if not isinstance(record, dict) or not isinstance(record.get("title"), str):
        raise bad
    if not 1 <= len(record["title"]) <= 150:
        raise bad
    if record.get("kind") not in ("manga", "novel", "anime"):
        raise ValueError("The export has an invalid series format.")
    if not all(_is_text(record.get(f)) for f in TEXT_FIELDS):
        raise bad
    if record.get("year") is not None and not isinstance(record["year"], (str, int)):
        raise bad
    genres = record.get("genres", [])
    if not isinstance(genres, list) or not all(isinstance(g, str) for g in genres):
        raise bad
    books, seasons = record.get("books", []), record.get("seasons", [])
    if not isinstance(books, list) or not isinstance(seasons, list):
        raise bad
    for book in books:
        if not isinstance(book, dict):
            raise bad
        try:
            date.fromisoformat(book.get("date"))
        except (TypeError, ValueError):
            raise bad
        if not (
            isinstance(book.get("isbn"), str)
            and ISBN.fullmatch(book["isbn"])
            and isinstance(book.get("n"), str)
            and book.get("kind") in ("manga", "novel")
            and isinstance(book.get("source"), str)
            and _is_text(book.get("image"))
        ):
            raise bad
    for season in seasons:
        if not isinstance(season, dict):
            raise bad
        number = season.get("number")
        if not isinstance(number, int) or isinstance(number, bool):
            raise bad
        if not _is_text(season.get("image")):
            raise bad


def same_series(local, imported):
    return (
        local["title"].casefold() == imported["title"].casefold()
        and local["kind"] == imported["kind"]
    )


def remap_item(item, alias):
    key, dash, number = item.rpartition("-")
    return f"{alias[key]}-{number}" if key in alias else item


def stamp():
    return datetime.now().strftime("%Y%m%d-%H%M%S")


class Store:
    def __init__(self, data_dir, legacy_artwork=None):
        self.dir = Path(data_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.backups = self.dir / BACKUP_DIR
        self.path = self.dir / DB_NAME
        self.artwork = legacy_artwork or {}
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.execute("PRAGMA journal_mode = WAL")
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        try:
            if version == 0:
                self.migrate(0)
                self.import_legacy()
            elif version < LATEST:
                self.backup_database("pre-migrate")
                self.migrate(version)
            self.backup_if_due()
        except Exception:
            self.db.close()
            raise

    # Schema and migrations

    def migrate(self, version):
        for target in range(version + 1, LATEST + 1):
            # Run every statement of one migration in a single transaction, so a
            # failure leaves the schema and user_version exactly as they were.
            self.db.isolation_level = None
            try:
                self.db.execute("BEGIN IMMEDIATE")
                for statement in MIGRATIONS[target].split(";"):
                    if statement.strip():
                        self.db.execute(statement)
                self.db.execute(f"PRAGMA user_version = {target}")
                self.db.execute("COMMIT")
            except Exception:
                if self.db.in_transaction:
                    self.db.execute("ROLLBACK")
                raise
            finally:
                self.db.isolation_level = ""

    def version(self):
        return self.db.execute("PRAGMA user_version").fetchone()[0]

    # Backups

    def backup_database(self, label):
        self.backups.mkdir(exist_ok=True)
        target = self.backups / f"{label}-{stamp()}.sqlite3"
        if not self.path.exists():
            return None
        source = sqlite3.connect(self.path)
        try:
            dest = sqlite3.connect(target)
            try:
                source.backup(dest)
            finally:
                dest.close()
        finally:
            source.close()
        return target

    def backup_if_due(self):
        self.backups.mkdir(exist_ok=True)
        recent = sorted(self.backups.glob("daily-*.sqlite3"))
        if recent and time.time() - recent[-1].stat().st_mtime < 86400:
            return None
        target = self.backups / f"daily-{stamp()}.sqlite3"
        source = self.db
        dest = sqlite3.connect(target)
        try:
            source.backup(dest)
        finally:
            dest.close()
        for old in sorted(self.backups.glob("daily-*.sqlite3"))[:-DAILY_KEEP]:
            old.unlink()
        return target

    # Legacy JSON import (versions before SQLite)

    def import_legacy(self):
        legacy = {name: self.dir / name for name in LEGACY_FILES}
        if not any(path.exists() for path in legacy.values()):
            return False
        copy_dir = self.backups / f"pre-import-{stamp()}"
        copy_dir.mkdir(parents=True, exist_ok=True)
        for path in legacy.values():
            if path.exists():
                shutil.copy2(path, copy_dir / path.name)
        catalogue = self._load_json(legacy["catalogue.json"], {})
        library = self._load_json(
            legacy["library.json"], dict(following=[], owned=[], watched=[])
        )
        for series in catalogue.values():
            self._resolve_artwork(series)
        with self.db:
            for key, series in catalogue.items():
                self._write_series(key, series)
            self._write_personal(library)
            self.db.execute(
                "INSERT OR REPLACE INTO settings VALUES ('legacy_import', ?)",
                (copy_dir.name,),
            )
        return True

    @staticmethod
    def _load_json(path, default):
        return json.loads(path.read_text()) if path.exists() else default

    def _resolve_artwork(self, series):
        """Rewrite bundled /images/ references to their full URLs, once."""

        def fix(path):
            if isinstance(path, str) and path.startswith("/images/"):
                url = self.artwork.get(path.removeprefix("/images/"), "")
                return url if url.startswith("https://") else path
            return path

        for field in ("banner", "logo", "poster"):
            if field in series:
                series[field] = fix(series[field])
        for card in series.get("books", []) + series.get("seasons", []):
            if "image" in card:
                card["image"] = fix(card["image"])

    # Reads

    def load_catalog(self):
        rows = self.db.execute("SELECT key, data FROM series ORDER BY rowid").fetchall()
        records = {key: json.loads(data) for key, data in rows}
        for series in records.values():
            self._resolve_artwork(series)
        return records

    def load_personal(self):
        following = [
            r[0]
            for r in self.db.execute("SELECT key FROM follows ORDER BY position")
        ]
        return dict(
            following=following,
            owned=sorted(r[0] for r in self.db.execute("SELECT isbn FROM owned")),
            watched=sorted(r[0] for r in self.db.execute("SELECT item FROM watched")),
        )

    # Writes

    def _write_series(self, key, series):
        self.db.execute(
            "INSERT INTO series (key, title, kind, data) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET title = excluded.title, "
            "kind = excluded.kind, data = excluded.data",
            (key, series["title"], series["kind"], json.dumps(series, ensure_ascii=False)),
        )

    def _write_personal(self, personal):
        self.db.execute("DELETE FROM follows")
        self.db.executemany(
            "INSERT INTO follows (key, position) VALUES (?, ?)",
            [(k, i) for i, k in enumerate(personal["following"])],
        )
        self.db.execute("DELETE FROM owned")
        self.db.executemany(
            "INSERT INTO owned (isbn) VALUES (?)", [(i,) for i in personal["owned"]]
        )
        self.db.execute("DELETE FROM settings WHERE key IN (SELECT 'alert:' || isbn FROM owned)")
        self.db.execute("DELETE FROM watched")
        self.db.executemany(
            "INSERT INTO watched (item) VALUES (?)", [(i,) for i in personal["watched"]]
        )

    def alerts(self):
        return [row[0] for row in self.db.execute(
            "SELECT substr(key, 7) FROM settings WHERE key LIKE 'alert:%'"
        )]

    def set_alert(self, isbn, on):
        with self.db:
            if on:
                self.db.execute("INSERT OR IGNORE INTO settings VALUES (?, '1')", ("alert:" + isbn,))
            else:
                self.db.execute("DELETE FROM settings WHERE key = ?", ("alert:" + isbn,))

    def reports(self):
        return {key[6:]: json.loads(value) for key, value in self.db.execute(
            "SELECT key, value FROM settings WHERE key LIKE 'check:%'"
        )}

    def save_check(self, key, series, target, report):
        with self.db:
            self._write_series(key, series)
            self.db.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)",
                            ("check:" + target, json.dumps(report)))

    def save_series(self, key, series):
        with self.db:
            self._write_series(key, series)

    def save_membership(self, key, series, personal):
        with self.db:
            self._write_series(key, series)
            self._write_personal(personal)

    def save_personal(self, personal):
        with self.db:
            self._write_personal(personal)

    # Export and import

    def export_payload(self, catalog, personal):
        return {
            "format": EXPORT_FORMAT,
            "format_version": EXPORT_VERSION,
            "exported_at": datetime.now().isoformat(timespec="seconds"),
            "series": catalog,
            "library": personal,
            "household": {k: v for k, v in household.read(self).items() if k != "channels"},
        }

    def import_payload(self, payload, catalog, personal):
        """Merge an export into the current library. Existing data is never removed.

        A series with the same title and format as one already here is treated as
        the same series: the local copy is kept and the imported follows, owned
        volumes and watched seasons are attached to it.
        """
        if not isinstance(payload, dict) or payload.get("format") != EXPORT_FORMAT:
            raise ValueError("This file is not a ShelfCheck export.")
        if payload.get("format_version") != EXPORT_VERSION:
            raise ValueError("This export was made by an unsupported version.")
        series = payload.get("series")
        library = payload.get("library")
        if not isinstance(series, dict) or not isinstance(library, dict):
            raise ValueError("The export is missing its series or library.")
        for key, record in series.items():
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", key):
                raise ValueError("The export has an invalid series key.")
            check_series(record)
        for field in ("following", "owned", "watched"):
            values = library.get(field, [])
            if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
                raise ValueError("The export has an invalid library list.")

        for record in series.values():
            counts = record.get("volumeCounts", {})
            if not isinstance(counts, dict) or any(k not in ("novel", "manga") or
                    type(n) is not int or not 1 <= n <= 1000 for k, n in counts.items()):
                raise ValueError("Invalid volume counts")
        alias = {}
        for key, record in series.items():
            if key in catalog:
                continue
            match = next((k for k, s in catalog.items() if same_series(s, record)), None)
            if match:
                alias[key] = match
        notes = household.merge_backup(self, payload.get("household", {}), alias, series)
        self.backup_database("pre-import")
        new_keys = [k for k in series if k not in catalog and k not in alias]
        for key in new_keys:
            catalog[key] = series[key]
        following = [alias.get(k, k) for k in library.get("following", [])]
        watched = [remap_item(item, alias) for item in library.get("watched", [])]
        owned = set()
        for code in library.get("owned", []):
            if code.startswith("slot:") and code.count(":") == 3:
                _, key, kind, number = code.split(":")
                code = f"slot:{alias.get(key, key)}:{kind}:{number}"
            owned.add(code)
        merged = dict(
            following=list(dict.fromkeys(personal["following"] + following)),
            owned=sorted(set(personal["owned"]) | owned),
            watched=sorted(set(personal["watched"]) | set(watched)),
        )
        merged["following"] = [k for k in merged["following"] if k in catalog]
        merged["watched"] = [i for i in merged["watched"] if i.rpartition("-")[0] in catalog]
        with self.db:
            for key in new_keys:
                self._write_series(key, catalog[key])
            self._write_personal(merged)
            self.db.execute("INSERT OR REPLACE INTO settings VALUES ('household', ?)",
                            (json.dumps(notes),))
        personal.update(merged)
        return len(new_keys)

    def close(self):
        self.db.close()
