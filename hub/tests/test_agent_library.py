"""Agent keys and the record of what agents did, in the library."""

import sqlite3

import pytest

from candy_hub.access import Access
from candy_hub.library import Library
from helpers import add


@pytest.fixture
def access(library, clock):
    return Access(library)


def test_only_the_hash_of_a_key_is_kept(library, access):
    key = access.new_agent("Codex")
    rows = library._rows("SELECT * FROM agents")
    assert key not in str(rows)


def test_a_key_that_was_never_used_is_replaced_by_the_next(library, access):
    access.new_agent("Codex")
    access.new_agent("Codex")
    assert [one["name"] for one in library.agents()] == ["Codex"]


def test_a_used_key_stays_when_another_is_made(library, access):
    first = access.new_agent("Codex")
    library.agent_with(library._rows("SELECT token_hash FROM agents")[0]["token_hash"])
    access.new_agent("Codex")
    assert len(library.agents()) == 2 and first


def test_the_last_visit_is_written_at_most_once_a_minute(library, access, clock):
    access.new_agent("Codex")
    [row] = library._rows("SELECT token_hash FROM agents")
    seen = []
    for later in (0, 59, 1):
        clock.now += later
        library.agent_with(row["token_hash"])
        seen.append(library.agents()[0]["used_at"])
    assert seen == [clock.now - 60, clock.now - 60, clock.now]


def test_the_record_keeps_a_thousand_and_shows_the_newest(library):
    for n in range(1002):
        library.log_agent("Codex", str(n), "done")
    assert len(library.agent_log(5000)) == 1000
    assert [one["what"] for one in library.agent_log()][:2] == ["1001", "1000"] and len(library.agent_log()) == 10


def test_an_older_library_opens_and_keeps_everything(tmp_path):
    path = tmp_path / "old.db"
    old = Library(path)
    add(old, "11111")
    old.set("archive_dir", "somewhere")
    old.add_client("Chrome", "made-up")
    old.close()
    database = sqlite3.connect(path)
    database.executescript("DROP TABLE agents; DROP TABLE agent_log;")
    database.close()
    new = Library(path)
    try:
        assert [item["site_id"] for item in new.items("queued")] == ["11111"]
        assert (new.get("archive_dir"), len(new.clients()), new.agents(), new.agent_log()) == ("somewhere", 1, [], [])
    finally:
        new.close()


def test_the_archive_copy_has_no_agents_and_no_record(library, access, tmp_path):
    add(library, "11111")
    access.new_agent("Codex")
    library.log_agent("Codex", "Looked", "done")
    library.copy_to(tmp_path / "copy.db")
    copy = sqlite3.connect(tmp_path / "copy.db")
    try:
        counts = [copy.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in ("items", "agents", "agent_log")]
    finally:
        copy.close()
    assert counts == [1, 0, 0] and len(library.agents()) == 1


@pytest.mark.parametrize("ids, found", [([], 0), ([1], 1), ([1, 1, 2, 99], 2)])
def test_items_can_be_limited_to_ids(library, ids, found):
    add(library, "11111")
    add(library, "22222")
    assert len(library.items("queued", ids=ids)) == found
