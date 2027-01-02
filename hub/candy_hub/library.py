"""The SQLite library: settings, paired clients and saved items."""

from __future__ import annotations

import bisect
import json
import secrets
import sqlite3
import threading
import time
import unicodedata
import zlib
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
CREATE TABLE IF NOT EXISTS agents (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,  -- a new agent never gets the number of a removed one
    name       TEXT NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    created_at REAL NOT NULL,
    used_at    REAL
);
CREATE TABLE IF NOT EXISTS agent_log (
    id      INTEGER PRIMARY KEY,
    at      REAL NOT NULL,
    agent   TEXT NOT NULL,
    what    TEXT NOT NULL,
    outcome TEXT NOT NULL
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
    saved_order REAL,
    creator_url TEXT NOT NULL DEFAULT '',
    skipped     INTEGER NOT NULL DEFAULT 0,
    UNIQUE (site, site_id)
);
CREATE INDEX IF NOT EXISTS items_by_status ON items (status, next_try_at, id);
CREATE TABLE IF NOT EXISTS collections (
    id      INTEGER PRIMARY KEY,
    site    TEXT NOT NULL,
    site_id TEXT NOT NULL,
    name    TEXT NOT NULL,
    label   TEXT NOT NULL DEFAULT '',
    UNIQUE (site, site_id)
);
CREATE TABLE IF NOT EXISTS pictures (
    item_id INTEGER NOT NULL REFERENCES items (id),
    number  INTEGER NOT NULL,
    path    TEXT NOT NULL,
    size    INTEGER NOT NULL,
    sha256  TEXT NOT NULL,
    PRIMARY KEY (item_id, number)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS site_labels (
    site  TEXT PRIMARY KEY,
    label TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS item_collections (
    item_id       INTEGER NOT NULL REFERENCES items (id),
    collection_id INTEGER NOT NULL REFERENCES collections (id),
    PRIMARY KEY (item_id, collection_id)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS lists (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,  -- an agent may still know the number of a removed one
    name       TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS list_items (
    list_id  INTEGER NOT NULL REFERENCES lists (id),
    item_id  INTEGER NOT NULL REFERENCES items (id),
    added_at REAL NOT NULL,
    PRIMARY KEY (list_id, item_id)
) WITHOUT ROWID;
"""

# Sites don't tell when something was saved, only in which order. saved_order puts that order on the clock:
# around the moment the item was first seen in the list. Higher is saved later.
STEP = 0.01
TINY = 0.000002  # closer than this, a REAL can't tell two moments apart
SAVED = "COALESCE(saved_order, added_at)"

# The site an item is grouped under: videos from other pages carry theirs in the request.
SITE_OF = "CASE WHEN items.site='web' AND json_valid(request) THEN COALESCE(json_extract(request, '$.site'), 'web') ELSE items.site END"
SITE_NAMES = {"facebook": "Facebook", "instagram": "Instagram", "web": "Other sites"}
SHOWN = "COALESCE(NULLIF(collections.label, ''), collections.name)"
AGENT_LOG_KEPT = 1000  # actions
MOST_LISTS = 200


def plain(text: str) -> str:
    """For searching: no accents and no capitals, also in Greek."""
    letters = unicodedata.normalize("NFD", text or "")
    return "".join(letter for letter in letters if not unicodedata.combining(letter)).casefold()


_UNSEEN = str.maketrans("", "", "\u200c\u200d\u115f\u1160\u3164\uffa0\u2800\ufe0e\ufe0f")


def looks(text: str) -> str:
    """The same for two names that a person can't tell apart; "" for one that shows nothing."""
    return " ".join(plain(text).translate(_UNSEEN).split())


# The ways to sort saved items. They take the rows as Library.items gives them: newest save first.
SORTS: dict[str, Callable[[list[dict]], list[dict]]] = {
    "newest": lambda rows: rows,
    "oldest": lambda rows: rows[::-1],
    "longest": lambda rows: sorted(rows, key=lambda row: -(row["duration"] or 0)),
    "shortest": lambda rows: sorted(rows, key=lambda row: row["duration"] or float("inf")),
    "title": lambda rows: sorted(rows, key=lambda row: plain(row["title"])),
    "creator": lambda rows: sorted(rows, key=lambda row: (plain(row["creator"]), plain(row["title"]))),
}


def _longest_falling(names: list[str], values: dict[str, float]) -> set[str]:
    """The most names that can stay where they are: their values fall in this order. When equal, later names stay."""
    ends: list[float] = []  # the best last value of a row of each length, negated
    tails: list[str] = []
    before: dict[str, str | None] = {}
    for name in dict.fromkeys(names):
        if name not in values:
            continue
        n = bisect.bisect_left(ends, -values[name])
        before[name] = tails[n - 1] if n else None
        ends[n:n + 1], tails[n:n + 1] = [-values[name]], [name]
    found, name = set(), tails[-1] if tails else None
    while name is not None:
        found.add(name)
        name = before[name]
    return found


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
            self._db.execute("BEGIN IMMEDIATE")  # all of it or nothing, when it is cut off
            # made by an older version
            self._add_column("items", "request", "TEXT NOT NULL DEFAULT ''")
            self._add_column("items", "creator_url", "TEXT NOT NULL DEFAULT ''")
            self._add_column("items", "skipped", "INTEGER NOT NULL DEFAULT 0")
            self._add_column("collections", "label", "TEXT NOT NULL DEFAULT ''")
            if self._add_column("items", "saved_order", "REAL"):
                self._guess_order()
            self._db.execute("INSERT INTO settings VALUES ('library_id', ?) ON CONFLICT DO NOTHING", (secrets.token_hex(4),))
        self.id = self.get("library_id")
        self.release_interrupted()

    def _add_column(self, table: str, name: str, kind: str) -> bool:
        if name in {row["name"] for row in self._db.execute(f"PRAGMA table_info({table})")}:
            return False
        self._db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
        return True

    def _guess_order(self) -> None:
        """The save order of Facebook items from before it was kept, until the next import reads the real one.

        Lists are read from the newest save down. So a page that follows shortly after another holds older saves,
        and the first page after a pause holds newer ones.
        """
        top, bottom, last, page, first_page = 0.0, 0.0, None, 0, True
        for row in self._db.execute("SELECT id, added_at FROM items WHERE site='facebook' ORDER BY id").fetchall():
            added = row["added_at"]
            if last is None or added - last > 1800:
                top, page = added, 0
                bottom = bottom or added
                first_page = True
            elif added - last > 2:
                first_page = False
            last = added
            if first_page:
                order = top - page * STEP
                page += 1
                bottom = min(bottom, order)
            else:
                bottom -= STEP
                order = bottom
            self._db.execute("UPDATE items SET saved_order=? WHERE id=?", (order, row["id"]))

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

    # AI agents. Their keys are apart from the browsers' on purpose: one never opens the other's door.
    def add_agent(self, name: str, token_hash: str) -> int:
        """An earlier key of that name that was never used is replaced."""
        with self._lock, self._db:
            self._db.execute("DELETE FROM agents WHERE name=? AND used_at IS NULL", (name,))
            return self._db.execute(
                "INSERT INTO agents (name, token_hash, created_at) VALUES (?, ?, ?)", (name, token_hash, time.time())
            ).lastrowid

    def agents(self) -> list[dict]:
        return self._rows("SELECT id, name, created_at, used_at FROM agents ORDER BY id")

    def agent_with(self, token_hash: str) -> dict | None:
        """Also remembers when it was last here, to the minute."""
        rows = self._rows("SELECT id, name, used_at FROM agents WHERE token_hash=?", (token_hash,))
        if not rows:
            return None
        now = time.time()
        if not 0 <= now - (rows[0]["used_at"] or 0) < 60:
            self._write("UPDATE agents SET used_at=? WHERE id=?", (now, rows[0]["id"]))
        return {"id": rows[0]["id"], "name": rows[0]["name"]}

    def remove_agent(self, agent_id: int) -> bool:
        return self._write("DELETE FROM agents WHERE id=?", (agent_id,)).rowcount > 0

    def log_agent(self, agent: str, what: str, outcome: str) -> None:
        with self._lock, self._db:
            last = self._db.execute(
                "INSERT INTO agent_log (at, agent, what, outcome) VALUES (?, ?, ?, ?)", (time.time(), agent, what, outcome)
            ).lastrowid
            self._db.execute("DELETE FROM agent_log WHERE id<=?", (last - AGENT_LOG_KEPT,))

    def agent_log(self, most: int = 10) -> list[dict]:
        return self._rows("SELECT at, agent, what, outcome FROM agent_log ORDER BY id DESC LIMIT ?", (most,))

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

    def adopt(self, site: str, site_id: str, source_url: str, same: Callable[[str], bool]) -> None:
        """A video that was sent from this page before belongs to the site's own list, so it is not saved twice."""
        with self._lock, self._db:
            if self._db.execute("SELECT 1 FROM items WHERE site=? AND site_id=?", (site, site_id)).fetchone():
                return
            for row in self._db.execute(
                "SELECT id, source_url FROM items WHERE site='web' AND CASE WHEN json_valid(request) THEN json_extract(request, '$.how') END='page' "
                "AND instr(source_url, ?) > 0 ORDER BY status<>'done', id", (site_id,)
            ).fetchall():
                if same(row["source_url"]):
                    self._db.execute("UPDATE items SET site=?, site_id=?, source_url=?, request='' WHERE id=?", (site, site_id, source_url, row["id"]))
                    return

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
                "UPDATE items SET status='queued', request=?, error='', attempts=0, next_try_at=0, skipped=0 WHERE id=?", (request, row["id"])
            )
            return "again"

    def order_saves(self, site: str, site_ids: list[str], at: float) -> None:
        """The site's list, or its first part, read at that moment: the newest save first.

        Only items that are out of place move, so what was saved elsewhere in between keeps its place too.
        """
        self._put_in_order(site, site_ids, lambda placed: _longest_falling(site_ids, placed), at)

    def slot_in(self, site: str, site_ids: list[str], full: set[str] | None = None) -> None:
        """The same for a collection. The full list leaves some items out; those go next to their neighbours here.

        full: everything in the full list, when it was read to the end. Without it every item that has a place stays.
        """
        self._put_in_order(site, site_ids, lambda placed: {one for one in placed if full is None or one in full}, None, lonely=full is not None)

    def _put_in_order(self, site: str, site_ids: list[str], choose: Callable[[dict[str, float]], set[str]], top: float | None,
                      lonely: bool = False) -> None:
        """Items that choose() leaves out move right below the one before them, or above the first one that stays.
        top: the moment for those at the top; None: just above. lonely: without any that stays, they go below everything else."""
        with self._lock, self._db:
            now = {}
            for site_id in site_ids:
                if row := self._db.execute("SELECT saved_order FROM items WHERE site=? AND site_id=?", (site, site_id)).fetchone():
                    now[site_id] = row["saved_order"]
            stay = choose({one: value for one, value in now.items() if value is not None})
            if not stay and top is None and not lonely:
                return  # nothing to hold on to yet
            runs: list[tuple[str | None, list[str]]] = [(None, [])]  # the one that stays, and what follows it
            for site_id in now:
                if site_id in stay:
                    runs.append((site_id, []))
                else:
                    runs[-1][1].append(site_id)
            # Out of the way first, so they don't take up room themselves.
            self._db.executemany(
                "UPDATE items SET saved_order=NULL WHERE site=? AND site_id=?", [(site, one) for _, run in runs for one in run]
            )
            for anchor, run in runs:
                if not run:
                    continue
                if anchor is not None:
                    high = self._value(site, anchor)
                    low = self._next(site, high, "MAX", "<")
                else:
                    first = self._value(site, runs[1][0]) if len(runs) > 1 else None
                    if first is None and top is None:
                        high = self._db.execute(
                            "SELECT COALESCE(MIN(CASE WHEN site_id NOT IN (SELECT value FROM json_each(?)) THEN COALESCE(saved_order, added_at) END), "
                            "MIN(added_at)) FROM items WHERE site=?", (json.dumps(run), site)).fetchone()[0]
                        low = None
                    elif top is not None and (first is None or top - len(run) * STEP > first):
                        high, low = top + STEP, None
                    else:
                        low = first
                        high = self._next(site, first, "MIN", ">") if top is None else None
                        if high is not None:
                            high = min(high, low + (len(run) + 1) * STEP)  # close to its neighbour
                self._squeeze_in(site, run, high, low)

    def _value(self, site: str, site_id: str) -> float:
        return self._db.execute("SELECT saved_order FROM items WHERE site=? AND site_id=?", (site, site_id)).fetchone()[0]

    def _next(self, site: str, value: float, which: str, side: str) -> float | None:
        return self._db.execute(f"SELECT {which}(saved_order) FROM items WHERE site=? AND saved_order{side}?", (site, value)).fetchone()[0]

    def _squeeze_in(self, site: str, run: list[str], high: float | None, low: float | None) -> None:
        """Gives these items places below high and above low. One of the two may be open."""
        places = len(run) + 1
        if high is None:
            high = low + places * STEP
        gap = STEP if low is None else min(STEP, (high - low) / places)
        if gap < TINY:  # no room left: everything older moves down a little
            self._db.execute("UPDATE items SET saved_order=saved_order-? WHERE site=? AND saved_order<=?", (places * STEP, site, low))
            gap = STEP
        self._db.executemany(
            "UPDATE items SET saved_order=? WHERE site=? AND site_id=?", [(high - (n + 1) * gap, site, one) for n, one in enumerate(run)]
        )

    def retry_logins(self, reason: str) -> int:
        """Items that only waited for a login start again."""
        return self._write(
            "UPDATE items SET status='queued', attempts=0, next_try_at=0 WHERE status IN ('queued', 'failed') AND NOT skipped AND error LIKE ? || '%'", (reason,)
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
        """Every collection that holds a saved video, with how many. original: its name on the site."""
        return self._rows(
            f"SELECT collections.id, collections.site, {SHOWN} AS name, collections.name AS original, COUNT(*) AS count FROM collections "
            "JOIN item_collections ON collection_id=collections.id JOIN items ON items.id=item_id "
            f"WHERE status='done' GROUP BY collections.id ORDER BY plain({SHOWN}), collections.id"
        )

    def groups(self) -> list[dict]:
        """Every site with something saved, and how many videos and posts with pictures."""
        labels = {row["site"]: row["label"] for row in self._rows("SELECT site, label FROM site_labels")}
        found = []
        for row in self._rows(
            f"SELECT {SITE_OF} AS site, COUNT(*) AS count, SUM(id IN (SELECT item_id FROM pictures)) AS pictures FROM items WHERE status='done' GROUP BY 1"
        ):
            original = SITE_NAMES.get(row["site"], row["site"])
            found.append({**row, "videos": row["count"] - row["pictures"], "name": labels.get(row["site"]) or original, "original": original})
        return sorted(found, key=lambda one: (one["site"] != "facebook", plain(one["name"]), one["site"]))

    def name_site(self, site: str, label: str) -> None:
        if label in ("", SITE_NAMES.get(site, site)):
            self._write("DELETE FROM site_labels WHERE site=?", (site,))
        else:
            self._write("INSERT INTO site_labels VALUES (?, ?) ON CONFLICT (site) DO UPDATE SET label=excluded.label", (site, label))

    def collections_of(self, item_ids: list[int]) -> dict[int, list[str]]:
        """The names of the collections each item is in."""
        names: dict[int, list[str]] = {item_id: [] for item_id in item_ids}
        marks = ",".join("?" * len(item_ids))
        for row in self._rows(
            f"SELECT item_id, {SHOWN} AS shown FROM item_collections JOIN collections ON collections.id=collection_id "
            f"WHERE item_id IN ({marks}) ORDER BY shown", tuple(item_ids),
        ):
            names[row["item_id"]].append(row["shown"])
        return names

    # the user's own lists. They hold saved items; one that is deleted stays filed, in case it is brought back
    def lists(self) -> list[dict]:
        """Every list by name, and how many saved items it holds."""
        return self._rows(
            "SELECT lists.id, name, COUNT(items.id) AS count FROM lists LEFT JOIN list_items ON list_id=lists.id "
            "LEFT JOIN items ON items.id=item_id AND status='done' GROUP BY lists.id ORDER BY plain(name), lists.id"
        )

    def _free_name(self, name: str, besides: int = 0) -> None:
        """With the lock held. Two lists that read the same could not be told apart by word of mouth."""
        wanted = looks(name)
        if not wanted:
            raise ValueError("A list needs a name.")
        if any(looks(row["name"]) == wanted for row in self._db.execute("SELECT name FROM lists WHERE id<>?", (besides,))):
            raise ValueError("There is a list with that name already.")

    def _known_list(self, list_id: int) -> None:
        if not self._db.execute("SELECT 1 FROM lists WHERE id=?", (list_id,)).fetchone():
            raise ValueError("That list is not there any more.")

    def _file(self, list_id: int, item_ids: list[int]) -> int:
        return self._db.execute(
            "INSERT INTO list_items SELECT ?, id, ? FROM items WHERE status='done' AND id IN (SELECT value FROM json_each(?)) ON CONFLICT DO NOTHING",
            (list_id, time.time(), json.dumps(item_ids)),
        ).rowcount

    def make_list(self, name: str, item_ids: list[int] = ()) -> int:
        with self._lock, self._db:
            self._free_name(name)
            if self._db.execute("SELECT COUNT(*) FROM lists").fetchone()[0] >= MOST_LISTS:
                raise ValueError(f"There are {MOST_LISTS} lists already. Delete one first.")
            list_id = self._db.execute("INSERT INTO lists (name, created_at) VALUES (?, ?)", (name, time.time())).lastrowid
            self._file(list_id, list(item_ids))
            return list_id

    def rename_list(self, list_id: int, name: str) -> None:
        with self._lock, self._db:
            self._known_list(list_id)
            self._free_name(name, besides=list_id)
            self._db.execute("UPDATE lists SET name=? WHERE id=?", (name, list_id))

    def remove_list(self, list_id: int) -> None:
        """Only the list: what is in it stays saved."""
        with self._lock, self._db:
            self._db.execute("DELETE FROM list_items WHERE list_id=?", (list_id,))
            self._db.execute("DELETE FROM lists WHERE id=?", (list_id,))

    def put_in_list(self, list_id: int, item_ids: list[int]) -> int:
        """How many were not in it yet."""
        with self._lock, self._db:
            self._known_list(list_id)
            return self._file(list_id, item_ids)

    def take_out_of_list(self, list_id: int, item_ids: list[int]) -> int:
        with self._lock, self._db:
            self._known_list(list_id)
            return self._db.execute(
                "DELETE FROM list_items WHERE list_id=? AND item_id IN (SELECT value FROM json_each(?))", (list_id, json.dumps(item_ids))
            ).rowcount

    def lists_of(self, item_id: int) -> list[int]:
        return [row["list_id"] for row in self._rows("SELECT list_id FROM list_items WHERE item_id=?", (item_id,))]

    def release_interrupted(self) -> None:
        """A download that was cut off, by a crash or a failed write, starts again."""
        self._write("UPDATE items SET status='queued' WHERE status='downloading'")
        self._write("UPDATE items SET skipped=0 WHERE skipped AND status='done'")  # saved by an older version, which knows no skipping

    def only_waits_for(self, sites: list[str]) -> bool:
        """Whether everything in the queue is from these sites."""
        rows = self._rows("SELECT DISTINCT site FROM items WHERE status='queued' AND NOT skipped")
        return bool(rows) and all(row["site"] in sites for row in rows)

    def take_next(self, without: list[str] | None = None) -> dict | None:
        """Claim the oldest item that is due and mark it as downloading. without: sites that have to rest."""
        with self._lock, self._db:
            row = self._db.execute(
                "SELECT * FROM items WHERE status='queued' AND NOT skipped AND next_try_at<=? AND site NOT IN (SELECT value FROM json_each(?)) "
                "ORDER BY next_try_at>0, id LIMIT 1",
                (time.time(), json.dumps(without or [])),
            ).fetchone()
            if row is None:
                return None
            self._db.execute(
                "UPDATE items SET status='downloading', attempts=attempts+1, error='' WHERE id=?", (row["id"],)
            )
            return {**dict(row), "attempts": row["attempts"] + 1}

    def finish(self, item_id: int, *, title: str, creator: str, file_path: str, size: int, duration: float | None,
               sha256: str, creator_url: str = "", note: str = "") -> None:
        self._write(
            "UPDATE items SET status='done', title=?, creator=?, file_path=?, size=?, duration=?, "
            "sha256=?, creator_url=?, skipped=0, error=?, finished_at=? WHERE id=?",
            (title, creator, file_path, size, duration, sha256, creator_url, note, time.time(), item_id),
        )

    # posts with pictures
    def posts_to_read(self, most: int = 500, site: str = "facebook") -> list[dict]:
        """Saved posts whose pictures are not here: new ones and those that failed, or else the ones without a result."""
        sql = f"SELECT id, site_id, source_url FROM items WHERE {self._POST}" if site == "instagram" else (
            "SELECT id, site_id, source_url FROM items WHERE site='facebook' AND site_id LIKE 'link-%' AND NOT skipped "
            "AND status IN ('unsupported', 'failed') AND source_url LIKE 'https://www.facebook.com/%' "
            # posts and photos, not the groups, pages, events and things for sale that were saved
            "AND (source_url LIKE '%/posts/%' OR source_url LIKE '%/permalink/%' OR source_url LIKE '%/permalink.php%' "
            "OR source_url LIKE '%/story.php%' OR source_url LIKE '%/photo/%' OR source_url LIKE '%/photo.php%' OR source_url LIKE '%/photo?%' OR source_url LIKE '%/photos/%')"
        )
        return (self._rows(f"{sql} AND (status='failed' OR error='') ORDER BY {SAVED} DESC LIMIT ?", (most,))
                or self._rows(f"{sql} ORDER BY finished_at LIMIT ?", (most,)))  # the one looked at longest ago first

    # Instagram posts share their kind of id with the videos there. Only a post waits outside the queue, or knows its pictures.
    _POST = ("site='instagram' AND NOT skipped AND (status='unsupported' OR status='failed' "
             "AND CASE WHEN json_valid(request) THEN json_extract(request, '$.pictures') END IS NOT NULL)")

    def waiting_posts(self) -> int:
        """Instagram posts that the browser still has to read."""
        return self._rows(f"SELECT COUNT(*) AS n FROM items WHERE {self._POST}")[0]["n"]

    def stale_posts(self) -> int:
        """Posts whose pictures did not arrive, so the browser has to read them again."""
        return self._rows("SELECT COUNT(*) AS n FROM items WHERE site='facebook' AND site_id LIKE 'link-%' AND status='failed' AND NOT skipped")[0]["n"]

    def want_post(self, site_id: str, request: str, title: str = "", parts: list[tuple[str, str, str]] | None = None) -> bool:
        """The browser read an Instagram post, so it waits for its download: its pictures, or its only video.
        parts: id, address and request of its other videos, which become items of their own. All of it or nothing."""
        with self._lock, self._db:
            found = self._db.execute(
                "UPDATE items SET status='queued', request=?, title=COALESCE(NULLIF(?, ''), title), error='', attempts=0, next_try_at=0 "
                f"WHERE site_id=? AND {self._POST}", (request, title, site_id),
            ).rowcount > 0
            if found:
                self._db.executemany(
                    "INSERT INTO items (site, site_id, status, source_url, title, added_at, request) VALUES ('instagram', ?, 'queued', ?, ?, ?, ?) "
                    "ON CONFLICT (site, site_id) DO NOTHING", [(part, url, title, time.time(), wanted) for part, url, wanted in parts or []],
                )
            return found

    def as_post(self, site_id: str) -> None:
        """A link the user sent turns out to be a post with several items, so the browser has to read it first."""
        self._write(
            "UPDATE items SET status='unsupported', error='' WHERE site='instagram' AND site_id=? AND request='' AND NOT skipped "
            "AND status IN ('queued', 'failed')", (site_id,),
        )

    def no_video(self, site_id: str) -> None:
        """An Instagram post that was taken for a video joins the posts."""
        self._write("UPDATE items SET status='unsupported', error='' WHERE site='instagram' AND site_id=?", (site_id,))

    def want_pictures(self, site_id: str, request: str) -> bool:
        """The addresses of a post's pictures arrived, so it waits for its download."""
        return self._write(
            "UPDATE items SET status='queued', request=?, error='', attempts=0, next_try_at=0 "
            "WHERE site='facebook' AND site_id=? AND site_id LIKE 'link-%' AND NOT skipped AND status IN ('unsupported', 'failed')", (request, site_id),
        ).rowcount > 0

    def no_pictures(self, site_id: str, reason: str, site: str = "facebook") -> None:
        if site == "instagram":
            self._write(f"UPDATE items SET status='unsupported', error=?, finished_at=? WHERE site_id=? AND {self._POST}", (reason, time.time(), site_id))
            return
        self._write(
            "UPDATE items SET status='unsupported', error=?, finished_at=? WHERE site='facebook' AND site_id=? AND site_id LIKE 'link-%' "
            "AND status IN ('unsupported', 'failed')", (reason, time.time(), site_id)
        )

    def finish_pictures(self, item_id: int, *, title: str, creator: str, creator_url: str, files: list[tuple[str, int, str]],
                        note: str = "") -> None:
        """files: path, size and SHA-256 of every picture, in order. note: what the user should know about it."""
        with self._lock, self._db:
            self._db.execute("DELETE FROM pictures WHERE item_id=?", (item_id,))
            self._db.executemany("INSERT INTO pictures VALUES (?, ?, ?, ?, ?)", [(item_id, n, *file) for n, file in enumerate(files, 1)])
            self.finish(item_id, title=title, creator=creator, file_path=files[0][0], size=sum(file[1] for file in files), duration=None,
                        sha256=files[0][2], creator_url=creator_url, note=note)

    def picture_files(self) -> dict[int, list[str]]:
        """Where the pictures of each post are."""
        result: dict[int, list[str]] = {}
        for row in self._rows("SELECT item_id, path FROM pictures ORDER BY item_id, number"):
            result.setdefault(row["item_id"], []).append(row["path"])
        return result

    def set_creator_url(self, item_id: int, url: str) -> None:
        self._write("UPDATE items SET creator_url=? WHERE id=?", (url, item_id))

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

    def skip(self, item_id: int) -> bool:
        """Takes an item off the lists for good. It stays known, so the next import does not bring it back.

        It also counts as failed, so an older version of the app does not download it either.
        """
        return self._write(
            "UPDATE items SET skipped=1, status=CASE status WHEN 'queued' THEN 'failed' ELSE status END, finished_at=? "
            "WHERE id=? AND NOT skipped AND status IN ('queued', 'failed', 'unsupported')", (time.time(), item_id),
        ).rowcount > 0

    def skip_failed(self) -> int:
        return self._write("UPDATE items SET skipped=1 WHERE status='failed' AND NOT skipped").rowcount

    def files_of(self, item_id: int) -> list[str]:
        """The video, or every picture of a post."""
        return [row["path"] for row in self._rows(
            "SELECT path FROM pictures WHERE item_id=? UNION SELECT file_path FROM items WHERE id=? AND file_path IS NOT NULL", (item_id, item_id))]

    def delete(self, item_id: int) -> bool:
        """The files of a saved item are gone. Like a skipped one it stays known, so the next import does not bring it back."""
        with self._lock, self._db:
            gone = self._db.execute(
                "UPDATE items SET status='failed', skipped=1, error='Deleted from the library', file_path=NULL, size=NULL, sha256=NULL, finished_at=? "
                "WHERE id=? AND status='done'", (time.time(), item_id),
            ).rowcount > 0
            if gone:
                self._db.execute("DELETE FROM pictures WHERE item_id=?", (item_id,))
            return gone

    def bring_back(self, item_id: int) -> bool:
        """The opposite of skip: videos wait for their download again."""
        return self._write(
            "UPDATE items SET skipped=0, error='', attempts=0, next_try_at=0, "
            "status=CASE status WHEN 'failed' THEN 'queued' ELSE status END WHERE id=? AND skipped", (item_id,),
        ).rowcount > 0

    def retry(self, item_id: int) -> bool:
        return (
            self._write(
                "UPDATE items SET status='queued', error='', attempts=0, next_try_at=0, skipped=0 WHERE id=? AND status='failed'",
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
            "UPDATE items SET status='queued', error='', attempts=0, next_try_at=0 WHERE status='failed' AND NOT skipped"
        ).rowcount

    def version(self) -> str:
        """Changes whenever an item is added, finished, filed or put in another place, or a name or a list changes."""
        row = self._rows("SELECT COUNT(*) AS n, MAX(added_at) AS added, MAX(finished_at) AS finished, SUM(skipped) AS skipped FROM items")[0]
        filed = self._rows("SELECT COUNT(*) AS n FROM item_collections")[0]["n"]
        names = json.dumps([list(row.values()) for row in self._rows("SELECT name, label FROM collections ORDER BY id")]
                           + [list(row.values()) for row in self._rows("SELECT site, label FROM site_labels ORDER BY site")])
        order = zlib.crc32(repr([row["id"] for row in self._rows(f"SELECT id FROM items ORDER BY {SAVED}, id")]).encode())
        lists = zlib.crc32(repr([tuple(row.values()) for row in self._rows(
            "SELECT lists.id, name, item_id FROM lists LEFT JOIN list_items ON list_id=lists.id ORDER BY lists.id, item_id")]).encode())
        return f"{row['n']}:{row['added']}:{row['finished']}:{row['skipped']}:{filed}:{order}:{lists}:{names}"

    def copy_to(self, path: Path) -> None:
        """A copy of the items only: no settings, no paired browsers and nothing about agents."""
        path.unlink(missing_ok=True)
        copy = sqlite3.connect(path)
        try:
            with self._lock:
                self._db.backup(copy)
            with copy:
                copy.execute("DELETE FROM clients")
                copy.execute("DELETE FROM agents")
                copy.execute("DELETE FROM agent_log")
                copy.execute("DELETE FROM settings")
            copy.execute("PRAGMA journal_mode=DELETE")
            copy.execute("VACUUM")
        finally:
            copy.close()

    def item(self, item_id: int) -> dict | None:
        rows = self._rows("SELECT * FROM items WHERE id=?", (item_id,))
        return rows[0] if rows else None

    def items(self, status: str, *, search: str = "", collection: int | None = None, group: str = "", kind: str = "",
              ids: list[int] | None = None, in_list: int = 0) -> list[dict]:
        """Items in one state: saved videos by when they were saved, newest first; failed ones by when they failed; else in the order of the queue. Every word of the search must be in the title or creator. kind: videos, pictures or "" for both. ids: only these. in_list: one of the user's lists, 0 for any."""
        sql, args = ("SELECT * FROM items WHERE skipped", []) if status == "skipped" else ("SELECT * FROM items WHERE status=? AND NOT skipped", [status])
        for word in plain(search).split():
            sql += " AND instr(plain(title || ' ' || creator), ?) > 0"
            args.append(word)
        if collection is not None:
            sql += " AND id IN (SELECT item_id FROM item_collections WHERE collection_id=?)"
            args.append(collection)
        if kind:
            sql += f" AND id {'' if kind == 'pictures' else 'NOT '}IN (SELECT item_id FROM pictures)"
        if group:
            sql += f" AND {SITE_OF}=?"
            args.append(group)
        if in_list:
            sql += " AND id IN (SELECT item_id FROM list_items WHERE list_id=?)"
            args.append(in_list)
        if ids is not None:
            sql += " AND id IN (SELECT value FROM json_each(?))"
            args.append(json.dumps(ids))
        order = {"done": f"{SAVED} DESC, id DESC", "failed": "finished_at DESC, id DESC", "skipped": "finished_at DESC, id DESC"}.get(status, "next_try_at>0, id")  # as the queue goes
        return self._rows(f"{sql} ORDER BY {order}", tuple(args))

    def counts(self) -> dict[str, int]:
        counts = dict.fromkeys(("queued", "downloading", "done", "failed", "unsupported", "skipped"), 0)
        counts.update({r["status"]: r["n"] for r in self._rows(
            "SELECT CASE WHEN skipped THEN 'skipped' ELSE status END AS status, COUNT(*) AS n FROM items GROUP BY 1")})
        return counts
