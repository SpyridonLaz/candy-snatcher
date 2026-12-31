"""The SQLite library: settings, paired clients and saved items."""

from __future__ import annotations

import json
import secrets
import sqlite3
import threading
import time
import unicodedata
from pathlib import Path
from typing import Callable

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS clients (
    id         INTEGER PRIMARY KEY,
    name       TEXT NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS items (
    id          INTEGER PRIMARY KEY,
    site        TEXT NOT NULL,
    site_id     TEXT NOT NULL,
    status      TEXT NOT NULL CHECK (status IN ('queued','downloading','done','failed','unsupported')),
    source_url  TEXT NOT NULL,
    title       TEXT NOT NULL DEFAULT '',
    creator     TEXT NOT NULL DEFAULT '',
    error       TEXT NOT NULL DEFAULT '',
    attempts    INTEGER NOT NULL DEFAULT 0,
    next_try_at REAL NOT NULL DEFAULT 0,
    file_path   TEXT,
    size        INTEGER,
    duration    REAL,
    sha256      TEXT,
    added_at    REAL NOT NULL,
    finished_at REAL,
    request     TEXT NOT NULL DEFAULT '',
    UNIQUE (site, site_id)
);
CREATE INDEX IF NOT EXISTS items_by_status ON items (status, next_try_at, id);
CREATE TABLE IF NOT EXISTS collections (
    id      INTEGER PRIMARY KEY,
    site    TEXT NOT NULL,
    site_id TEXT NOT NULL,
    name    TEXT NOT NULL,
    UNIQUE (site, site_id)
);
CREATE TABLE IF NOT EXISTS item_collections (
    item_id       INTEGER NOT NULL REFERENCES items (id),
    collection_id INTEGER NOT NULL REFERENCES collections (id),
    PRIMARY KEY (item_id, collection_id)
) WITHOUT ROWID;
"""


def plain(text: str) -> str:
    """For searching: no accents and no capitals, also in Greek."""
    letters = unicodedata.normalize("NFD", text or "")
    return "".join(letter for letter in letters if not unicodedata.combining(letter)).casefold()


class Library:
    """One shared connection behind a lock; every write is its own transaction."""

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.create_function("plain", 1, plain, deterministic=True)
        self._db.execute("PRAGMA journal_mode=WAL")
        with self._lock, self._db:
            self._db.executescript(SCHEMA)
            if "request" not in {row["name"] for row in self._db.execute("PRAGMA table_info(items)")}:
                self._db.execute("ALTER TABLE items ADD COLUMN request TEXT NOT NULL DEFAULT ''")  # made before 2027
            self._db.execute("INSERT INTO settings VALUES ('library_id', ?) ON CONFLICT DO NOTHING", (secrets.token_hex(4),))
        self.id = self.get("library_id")
        self.release_interrupted()

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def _write(self, sql: str, args: tuple = ()) -> sqlite3.Cursor:
        with self._lock, self._db:
            return self._db.execute(sql, args)

    def _rows(self, sql: str, args: tuple = ()) -> list[dict]:
        with self._lock:
            return [dict(row) for row in self._db.execute(sql, args)]

    # settings
    def get(self, key: str, default: str = "") -> str:
        rows = self._rows("SELECT value FROM settings WHERE key=?", (key,))
        return rows[0]["value"] if rows else default

    def set(self, key: str, value: str) -> None:
        self._write(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT (key) DO UPDATE SET value=excluded.value",
            (key, value),
        )

    # paired clients
    def add_client(self, name: str, token_hash: str) -> int:
        return self._write(
            "INSERT INTO clients (name, token_hash, created_at) VALUES (?, ?, ?)",
            (name, token_hash, time.time()),
        ).lastrowid

    def clients(self) -> list[dict]:
        return self._rows("SELECT id, name, created_at FROM clients ORDER BY id")

    def client_with(self, token_hash: str) -> int | None:
        rows = self._rows("SELECT id FROM clients WHERE token_hash=?", (token_hash,))
        return rows[0]["id"] if rows else None

    def client_hashes(self) -> list[str]:
        return [row["token_hash"] for row in self._rows("SELECT token_hash FROM clients")]

    def remove_client(self, client_id: int) -> bool:
        return self._write("DELETE FROM clients WHERE id=?", (client_id,)).rowcount > 0

    # items
    def add_item(self, site: str, site_id: str, source_url: str, title: str, supported: bool) -> bool:
        """Add an item once. Returns False when the library already has it."""
        return (
            self._write(
                "INSERT INTO items (site, site_id, status, source_url, title, added_at) "
                "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (site, site_id) DO NOTHING",
                (site, site_id, "queued" if supported else "unsupported", source_url, title, time.time()),
            ).rowcount
            > 0
        )

    def snatch(self, site: str, site_id: str, source_url: str, title: str, request: str, same: Callable[[str, str], bool] | None = None) -> str:
        """Add a video from a page: "added"; "again" when an earlier try did not work; "known" when we have it.

        same(title, request) tells whether an item with this id is the same video. If not, the new one gets "<id>-2" and so on.
        """
        with self._lock, self._db:
            base, number = site_id, 1
            while row := self._db.execute("SELECT id, status, title, request FROM items WHERE site=? AND site_id=?", (site, site_id)).fetchone():
                if same is None or same(row["title"], row["request"]):
                    break
                number += 1
                site_id = f"{base}-{number}"
            if row is None:
                self._db.execute(
                    "INSERT INTO items (site, site_id, status, source_url, title, added_at, request) VALUES (?, ?, 'queued', ?, ?, ?, ?)",
                    (site, site_id, source_url, title, time.time(), request),
                )
                return "added"
            if row["status"] not in ("failed", "queued"):
                return "known"
            # Media addresses expire, so the fresh one replaces the old one.
            self._db.execute(
                "UPDATE items SET status='queued', request=?, error='', attempts=0, next_try_at=0 WHERE id=?", (request, row["id"])
            )
            return "again"

    def retry_logins(self, reason: str) -> int:
        """Items that only waited for a login start again."""
        return self._write(
            "UPDATE items SET status='queued', attempts=0, next_try_at=0 WHERE status IN ('queued', 'failed') AND error LIKE ? || '%'", (reason,)
        ).rowcount

    def file_under(self, site: str, collection_id: str, name: str, site_ids: list[str]) -> None:
        """Remember that these items are in a collection. The name follows the site; an item is never taken out."""
        with self._lock, self._db:
            row = self._db.execute(
                "INSERT INTO collections (site, site_id, name) VALUES (?, ?, ?) "
                "ON CONFLICT (site, site_id) DO UPDATE SET name=excluded.name RETURNING id",
                (site, collection_id, name),
            ).fetchone()
            self._db.executemany(
                "INSERT INTO item_collections (item_id, collection_id) SELECT id, ? FROM items WHERE site=? AND site_id=? "
                "ON CONFLICT DO NOTHING",
                [(row["id"], site, site_id) for site_id in site_ids],
            )

    def collections(self) -> list[dict]:
        """Every collection that holds a saved video, with how many."""
        return self._rows(
            "SELECT collections.id, name, COUNT(*) AS count FROM collections "
            "JOIN item_collections ON collection_id=collections.id JOIN items ON items.id=item_id "
            "WHERE status='done' GROUP BY collections.id ORDER BY plain(name)"
        )

    def filing(self) -> dict[int, list[int]]:
        """Which collections each item is in, by id."""
        result: dict[int, list[int]] = {}
        for row in self._rows("SELECT item_id, collection_id FROM item_collections ORDER BY collection_id"):
            result.setdefault(row["item_id"], []).append(row["collection_id"])
        return result

    def collections_of(self, item_ids: list[int]) -> dict[int, list[str]]:
        """The names of the collections each item is in."""
        names: dict[int, list[str]] = {item_id: [] for item_id in item_ids}
        marks = ",".join("?" * len(item_ids))
        for row in self._rows(
            "SELECT item_id, name FROM item_collections JOIN collections ON collections.id=collection_id "
            f"WHERE item_id IN ({marks}) ORDER BY name", tuple(item_ids),
        ):
            names[row["item_id"]].append(row["name"])
        return names

    def release_interrupted(self) -> None:
        """A download that was cut off, by a crash or a failed write, starts again."""
        self._write("UPDATE items SET status='queued' WHERE status='downloading'")

    def take_next(self) -> dict | None:
        """Claim the oldest item that is due and mark it as downloading."""
        with self._lock, self._db:
            row = self._db.execute(
                "SELECT * FROM items WHERE status='queued' AND next_try_at<=? ORDER BY next_try_at>0, id LIMIT 1",
                (time.time(),),
            ).fetchone()
            if row is None:
                return None
            self._db.execute(
                "UPDATE items SET status='downloading', attempts=attempts+1, error='' WHERE id=?", (row["id"],)
            )
            return {**dict(row), "attempts": row["attempts"] + 1}

    def finish(self, item_id: int, *, title: str, creator: str, file_path: str, size: int, duration: float | None,
               sha256: str) -> None:
        self._write(
            "UPDATE items SET status='done', title=?, creator=?, file_path=?, size=?, duration=?, "
            "sha256=?, error='', finished_at=? WHERE id=?",
            (title, creator, file_path, size, duration, sha256, time.time(), item_id),
        )

    def fail(self, item_id: int, reason: str) -> None:
        self._write(
            "UPDATE items SET status='failed', error=?, finished_at=? WHERE id=?", (reason, time.time(), item_id)
        )

    def requeue(self, item_id: int, reason: str = "", delay: float = 0, *, count_attempt: bool = True) -> None:
        """Put a claimed item back. count_attempt=False gives its try back."""
        self._write(
            "UPDATE items SET status='queued', error=?, next_try_at=?, attempts=attempts-? WHERE id=?",
            (reason, time.time() + delay if delay else 0, 0 if count_attempt else 1, item_id),
        )

    def retry(self, item_id: int) -> bool:
        return (
            self._write(
                "UPDATE items SET status='queued', error='', attempts=0, next_try_at=0 WHERE id=? AND status='failed'",
                (item_id,),
            ).rowcount
            > 0
        )

    def retry_known(self, site: str, site_id: str) -> bool:
        """The same as retry, for an item known by its site's id."""
        rows = self._rows("SELECT id FROM items WHERE site=? AND site_id=?", (site, site_id))
        return bool(rows) and self.retry(rows[0]["id"])

    def retry_all(self) -> int:
        return self._write(
            "UPDATE items SET status='queued', error='', attempts=0, next_try_at=0 WHERE status='failed'"
        ).rowcount

    def version(self) -> str:
        """Changes whenever an item is added, finished or filed, or a collection gets another name."""
        row = self._rows("SELECT COUNT(*) AS n, MAX(added_at) AS added, MAX(finished_at) AS finished FROM items")[0]
        filed = self._rows("SELECT COUNT(*) AS n FROM item_collections")[0]["n"]
        names = json.dumps([row["name"] for row in self._rows("SELECT name FROM collections ORDER BY id")])
        return f"{row['n']}:{row['added']}:{row['finished']}:{filed}:{names}"

    def copy_to(self, path: Path) -> None:
        """A copy of the items only: no settings and no paired browsers."""
        path.unlink(missing_ok=True)
        copy = sqlite3.connect(path)
        try:
            with self._lock:
                self._db.backup(copy)
            with copy:
                copy.execute("DELETE FROM clients")
                copy.execute("DELETE FROM settings")
            copy.execute("PRAGMA journal_mode=DELETE")
            copy.execute("VACUUM")
        finally:
            copy.close()

    def item(self, item_id: int) -> dict | None:
        rows = self._rows("SELECT * FROM items WHERE id=?", (item_id,))
        return rows[0] if rows else None

    def items(self, status: str, *, search: str = "", collection: int | None = None) -> list[dict]:
        """Items in one state, newest first when finished, else in the order of the queue. Every word of the search must be in the title or creator."""
        sql, args = "SELECT * FROM items WHERE status=?", [status]
        for word in plain(search).split():
            sql += " AND instr(plain(title || ' ' || creator), ?) > 0"
            args.append(word)
        if collection is not None:
            sql += " AND id IN (SELECT item_id FROM item_collections WHERE collection_id=?)"
            args.append(collection)
        order = "finished_at DESC, id DESC" if status in ("done", "failed") else "next_try_at>0, id"  # as the queue goes
        return self._rows(f"{sql} ORDER BY {order}", tuple(args))

    def counts(self) -> dict[str, int]:
        counts = dict.fromkeys(("queued", "downloading", "done", "failed", "unsupported"), 0)
        counts.update({r["status"]: r["n"] for r in self._rows("SELECT status, COUNT(*) AS n FROM items GROUP BY status")})
        return counts
