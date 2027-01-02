"""The user's own lists: in the library, and for AI agents."""

import json
import sqlite3

import pytest

from agent_helpers import ONE, TWO, NotingWindow, failed, make_hub
from candy_hub import library as library_module
from candy_hub.library import Library
from helpers import add, finish

pytestmark = pytest.mark.usefixtures("free_space")


def save(library, count, start=10000):
    return [finish(library, str(start + n), title=f"Video {start + n}") for n in range(count)]


def named(library):
    return [(one["name"], one["count"]) for one in library.lists()]


def inside(library, list_id):
    return sorted(row["id"] for row in library.items("done", in_list=list_id))


# the library
def test_lists_come_by_name_without_regard_to_capitals_and_accents(library):
    for name in ("beta", "Éclairs", "Alpha"):
        library.make_list(name)
    assert named(library) == [("Alpha", 0), ("beta", 0), ("Éclairs", 0)]


@pytest.mark.parametrize("first, second", [("Cooking", "COOKING"), ("Café", "cafe"), ("Γλυκά", "ΓΛΥΚΑ")])
def test_two_lists_cannot_read_the_same(library, first, second):
    library.make_list(first)
    other = library.make_list("Other")
    with pytest.raises(ValueError, match="already"):
        library.make_list(second)
    with pytest.raises(ValueError, match="already"):
        library.rename_list(other, second)
    assert sorted(named(library)) == sorted([(first, 0), ("Other", 0)])


def test_a_list_can_be_written_another_way_under_its_own_name(library):
    made = library.make_list("cafe")
    library.rename_list(made, "Café")
    assert named(library) == [("Café", 0)]


def test_a_list_needs_a_name(library):
    made = library.make_list("Kept")
    with pytest.raises(ValueError, match="needs a name"):
        library.make_list("")
    with pytest.raises(ValueError, match="needs a name"):
        library.rename_list(made, "")
    assert named(library) == [("Kept", 0)]


def test_only_saved_items_go_in_and_only_once(library):
    [saved] = save(library, 1)
    waiting = failed(library, 20000)
    made = library.make_list("A", [saved, saved, waiting, 999, 2**70])
    assert inside(library, made) == [saved] and named(library) == [("A", 1)]
    assert library.put_in_list(made, [saved, waiting]) == 0
    assert library.lists_of(saved) == [made] and library.lists_of(waiting) == []


def test_putting_in_and_taking_out_tell_how_many_changed(library):
    one, two = save(library, 2)
    made = library.make_list("A", [one])
    assert library.put_in_list(made, [one, two]) == 1
    assert library.take_out_of_list(made, [one, 999]) == 1
    assert library.take_out_of_list(made, [one]) == 0
    assert inside(library, made) == [two] and library.item(one)["status"] == "done"


def test_a_deleted_item_leaves_the_list_and_is_back_after_a_new_download(library):
    [saved] = save(library, 1)
    made = library.make_list("A", [saved])
    library.delete(saved)
    assert named(library) == [("A", 0)] and inside(library, made) == []
    library.bring_back(saved)
    assert library.take_next()["id"] == saved
    assert named(library) == [("A", 0)]  # not yet saved again
    library.finish(saved, title="t", creator="", file_path="x.mp4", size=1, duration=None, sha256="s")
    assert named(library) == [("A", 1)] and inside(library, made) == [saved]


def test_removing_a_list_deletes_no_item(library):
    ids = save(library, 2)
    gone, kept = library.make_list("Gone", ids), library.make_list("Kept", ids[:1])
    library.remove_list(gone)
    assert named(library) == [("Kept", 1)] and len(library.items("done")) == 2
    assert library.lists_of(ids[0]) == [kept] and library._rows("SELECT * FROM list_items WHERE list_id=?", (gone,)) == []


def test_the_number_of_a_removed_list_is_never_reused(library):
    first = library.make_list("A")
    library.remove_list(first)
    assert library.make_list("A") > first


@pytest.mark.parametrize("call", [
    lambda lib: lib.rename_list(999, "New"), lambda lib: lib.put_in_list(999, [1]), lambda lib: lib.take_out_of_list(999, [1])])
def test_an_unknown_list_gives_a_readable_reason(library, call):
    with pytest.raises(ValueError, match="not there"):
        call(library)


def test_there_is_a_most_number_of_lists(library, monkeypatch):
    monkeypatch.setattr(library_module, "MOST_LISTS", 2)
    first = library.make_list("A")
    library.make_list("B")
    with pytest.raises(ValueError, match="2 lists"):
        library.make_list("C")
    library.remove_list(first)
    library.make_list("C")
    assert named(library) == [("B", 0), ("C", 0)]


def test_a_list_narrows_a_search(library):
    ids = save(library, 3)
    made = library.make_list("A", ids[:2])
    assert [row["id"] for row in library.items("done", search="10001", in_list=made)] == [ids[1]]
    assert library.items("done", search="10002", in_list=made) == []
    assert len(library.items("done", in_list=0)) == 3


def test_the_version_changes_with_every_list_change(library):
    one, two = save(library, 2)
    seen = [library.version()]
    made = library.make_list("A")
    seen.append(library.version())
    library.rename_list(made, "B")
    seen.append(library.version())
    library.put_in_list(made, [one])
    seen.append(library.version())
    library.put_in_list(made, [two])
    library.take_out_of_list(made, [one])  # as many as before, but another one
    seen.append(library.version())
    library.remove_list(made)
    seen.append(library.version())
    assert all(before != after for before, after in zip(seen, seen[1:]))
    assert library.version() == seen[-1]


def test_the_archive_copy_keeps_the_lists(library, tmp_path):
    ids = save(library, 2)
    library.make_list("A", ids)
    library.copy_to(tmp_path / "copy.db")
    copy = Library(tmp_path / "copy.db")
    try:
        assert named(copy) == [("A", 2)]
    finally:
        copy.close()


def test_a_library_from_before_lists_opens_and_keeps_everything(tmp_path):
    path = tmp_path / "old.db"
    old = Library(path)
    [saved] = save(old, 1)
    add(old, "55555")
    old.set("archive_dir", "somewhere")
    old.close()
    database = sqlite3.connect(path)
    database.executescript("DROP TABLE list_items; DROP TABLE lists;")
    database.close()
    new = Library(path)
    try:
        assert [row["id"] for row in new.items("done")] == [saved] and len(new.items("queued")) == 1
        assert (new.get("archive_dir"), new.lists()) == ("somewhere", [])
        assert new.put_in_list(new.make_list("A"), [saved]) == 1
    finally:
        new.close()


# agents
@pytest.fixture
def hub(library, monkeypatch):
    monkeypatch.setattr("candy_hub.config.find_ffmpeg", lambda: "ffmpeg")
    return make_hub(library)


@pytest.fixture
def agents(hub):
    return hub.agents


@pytest.fixture
def window(agents):
    agents.window = NotingWindow()
    return agents.window


@pytest.fixture
def saved(library, archive, clock):
    return save(library, 12)


def test_an_agent_makes_a_list_and_is_told_its_id(agents, library, saved):
    waiting = failed(library, 20000)
    answer = agents.make_list(ONE, " Nice\n\u202edishes ", [saved[0], waiting, 999])
    [made] = library.lists()
    assert (answer["state"], answer["list"]) == ("done", made["id"])
    assert (made["name"], made["count"]) == ("Nice dishes", 1)


def test_an_agents_name_is_cut_at_sixty(agents, library):
    made = agents.make_list(ONE, "a" * 100, [])["list"]
    assert named(library) == [("a" * 60, 0)]
    agents.rename_list(ONE, made, "b" * 100)
    assert named(library) == [("b" * 60, 0)]


@pytest.mark.parametrize("name, ids, reason", [
    ("  \u200b ", [], "needs a name"), ("COOKING", [], "with the id 1"), ("New", [999], "None of these")])
def test_an_agent_cannot_make_a_list_that_makes_no_sense(agents, library, saved, name, ids, reason):
    library.make_list("Cooking")
    with pytest.raises(ValueError, match=reason):
        agents.make_list(ONE, name, ids)
    assert named(library) == [("Cooking", 0)] and agents.requests.waiting() == []


def test_adding_leaves_out_what_is_there_already_and_what_is_not_saved(agents, library, saved):
    made = library.make_list("A", saved[:9])
    waiting = failed(library, 20000)
    answer = agents.add_to_list(ONE, made, [*saved[:10], waiting])
    assert answer == {"state": "done", "message": "1 item put in “A”."}
    assert len(inside(library, made)) == 10
    assert agents.add_to_list(ONE, made, saved[10:])["state"] == "done"  # only one of the ten free ones was used


@pytest.mark.parametrize("call, reason", [
    (lambda a, made, ids: a.add_to_list(ONE, made, ids[:1]), "in that list already"),
    (lambda a, made, ids: a.remove_from_list(ONE, made, ids[1:2]), "None of these is in that list"),
    (lambda a, made, ids: a.add_to_list(ONE, 999, ids), "no list with that id"),
    (lambda a, made, ids: a.remove_from_list(ONE, 999, ids), "no list with that id"),
    (lambda a, made, ids: a.rename_list(ONE, 999, "New"), "no list with that id"),
    (lambda a, made, ids: a.rename_list(ONE, made, " "), "needs a name"),
    (lambda a, made, ids: a.search(ONE, "", "", "all", "newest", 0, 999), "no list with that id")])
def test_a_request_about_lists_that_cannot_work_gives_the_reason(agents, library, saved, call, reason):
    made = library.make_list("A", saved[:1])
    with pytest.raises(ValueError, match=reason):
        call(agents, made, saved)
    assert named(library) == [("A", 1)]


def test_taking_out_deletes_nothing(agents, library, saved):
    made = library.make_list("A", saved[:2])
    answer = agents.remove_from_list(ONE, made, [saved[0], saved[5]])
    assert answer["message"] == "1 item taken out of “A”. Nothing was deleted."
    assert inside(library, made) == [saved[1]] and library.item(saved[0])["status"] == "done"


def test_the_ten_free_changes_are_shared_by_lists_and_all_agents(agents, library, saved):
    made = agents.make_list(ONE, "A", saved[:6])["list"]  # 6
    agents.make_list(TWO, "B", [])                       # 1: a list without items counts too
    agents.rename_list(ONE, made, "C")                   # 1
    agents.remove_from_list(TWO, made, saved[:2])        # 2
    over = [agents.rename_list(ONE, made, "D"), agents.make_list(TWO, "E", []),
            agents.add_to_list(ONE, made, saved[6:7]), agents.remove_from_list(TWO, made, saved[2:3])]
    assert [one["state"] for one in over] == ["waiting"] * 4
    assert "list" not in over[1]
    assert named(library) == [("B", 0), ("C", 4)]  # nothing is done before Allow


def test_what_was_allowed_is_done(agents, library, saved):
    asked = agents.make_list(ONE, "A", saved[:11])
    assert (asked["state"], library.lists()) == ("waiting", [])
    agents.answer(asked["request"], True)
    assert named(library) == [("A", 11)]


def test_items_deleted_before_allow_are_not_filed(agents, library, saved):
    made = library.make_list("A")
    asked = agents.add_to_list(ONE, made, saved)
    library.delete(saved[0])
    request = agents.requests.answer(asked["request"], True)
    assert (request.state, request.result) == ("done", "11 items put in “A”.")


@pytest.mark.parametrize("call", [
    lambda a, made, ids: a.add_to_list(ONE, made, ids[1:]),
    lambda a, made, ids: a.remove_from_list(ONE, made, ids[:1]),
    lambda a, made, ids: a.rename_list(ONE, made, "New")])
def test_a_list_deleted_before_allow_fails_with_a_reason(agents, library, saved, call):
    made = library.make_list("A", saved[:1])
    for n in range(10):
        agents.make_list(TWO, f"free {n}", [])
    asked = call(agents, made, saved)
    library.remove_list(made)
    request = agents.requests.answer(asked["request"], True)
    assert (request.state, request.result) == ("failed", "That list is not there any more.")


def test_a_name_taken_before_allow_fails_with_a_reason(agents, library, saved):
    asked = agents.make_list(ONE, "A", saved[:11])
    library.make_list("a")
    request = agents.requests.answer(asked["request"], True)
    assert (request.state, request.result) == ("failed", "There is a list with that name already.")
    assert named(library) == [("a", 0)]


def test_an_agent_has_no_way_to_delete_a_list(agents):
    assert [name for name in dir(agents) if "list" in name and any(word in name for word in ("delete", "drop"))] == []
    assert not hasattr(agents, "remove_list")


def test_the_overview_names_the_lists(agents, library, saved):
    made = library.make_list("Nice\n\u202elist", saved[:2])
    assert agents.overview(ONE)["lists"] == [{"id": made, "name": "Nice list", "items": 2}]


def test_the_details_name_the_lists_of_the_item(agents, library, saved):
    first = library.make_list("A", saved[:1])
    library.make_list("B", saved[1:2])
    assert agents.details(ONE, saved[0], False)["lists"] == [{"id": first, "name": "A"}]
    assert agents.details(ONE, saved[5], False)["lists"] == []


def test_search_and_show_stay_within_a_list(agents, library, saved, window):
    made = library.make_list("A", saved[:2])
    found = agents.search(ONE, "", "", "all", "oldest", 0, made)
    assert (found["total"], [one["id"] for one in found["items"]]) == (2, saved[:2])
    assert library.agent_log(1)[0]["what"] == "Looked at what is in “A”"
    assert agents.show(ONE, [], "", "", "all", "", made) == {"shown": 2}
    assert agents.show(ONE, [saved[0], saved[5]], "", "", "all", "x", made) == {"shown": 1}
    assert [(view["list"], view["ids"]) for view in window.presented] == [(made, []), (made, [saved[0]])]


@pytest.mark.parametrize("made", [999, None], ids=["unknown", "empty"])
def test_showing_an_unknown_or_empty_list_leaves_the_window_alone(agents, library, saved, window, made):
    made = made or library.make_list("Empty")
    with pytest.raises(ValueError):
        agents.show(ONE, [], "", "", "all", "", made)
    assert window.presented == []


# a page that has only so much room
def pages(agents, who):
    start, found = 0, []
    while start is not None:
        page = agents.search(who, "", "", "all", "oldest", start)
        found.append(page)
        start = page.get("next_start")
    return found


def size(entry):
    return len(json.dumps(entry, ensure_ascii=False).encode()) + 1


def test_a_page_ends_where_the_room_ends_and_the_next_goes_on_there(agents, library, archive):
    ids = [finish(library, str(10000 + n), title="Σοκολάτα " * 5) for n in range(7)]  # two bytes a letter
    entries = agents.search(ONE, "", "", "all", "oldest", 0)["items"]
    room = sum(size(entry) for entry in entries[:3])
    found = pages(agents, ONE | {"room": room})
    assert [[one["id"] for one in page["items"]] for page in found] == [ids[:3], ids[3:6], ids[6:]]
    assert [page.get("next_start") for page in found] == [3, 6, None]
    assert len(pages(agents, ONE | {"room": room - 1})[0]["items"]) == 2


def test_a_page_is_never_empty(agents, saved):
    found = pages(agents, ONE | {"room": 1})
    assert [page["items"][0]["id"] for page in found] == saved and all(len(page["items"]) == 1 for page in found)


# over MCP
def test_the_list_tools_work_over_mcp(library, monkeypatch, saved):
    from starlette.testclient import TestClient

    from candy_hub import config
    from candy_hub.web import create_app
    from test_agent_door import rpc

    monkeypatch.setattr(config, "PORT", 8765)
    monkeypatch.setattr(config, "find_ffmpeg", lambda: None)
    hub = make_hub(library)
    key = hub.access.new_agent("Claude Code")
    app = create_app(library, hub.worker, hub.access, link=hub.link, agents=hub.agents)
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        def tool(tool_name, **arguments):
            result = rpc(client, key, "tools/call", name=tool_name, arguments=arguments)
            error, text = result["isError"], result["content"][0]["text"]
            assert not error, text
            return json.loads(text)

        made = tool("make_list", name="A")["list"]
        tool("add_to_list", list=made, ids=saved[:3])
        tool("remove_from_list", list=made, ids=saved[:1])
        tool("rename_list", list=made, name="B")
        assert tool("overview")["lists"] == [{"id": made, "name": "B", "items": 2}]
        assert tool("search_library", in_list=made)["total"] == 2
        for name, arguments in (("make_list", {"name": ""}), ("make_list", {"name": "x" * 61}), ("add_to_list", {"list": made, "ids": []}),
                                ("rename_list", {"list": 0, "name": "C"}), ("search_library", {"in_list": -1})):
            answer = client.post("/mcp", headers={"authorization": f"Bearer {key}", "accept": "application/json, text/event-stream"},
                                 json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}}).json()
            assert "error" in answer or answer["result"]["isError"], name
    assert named(library) == [("B", 2)]


# names that look the same
@pytest.mark.parametrize("other", [
    "Coo\u200dking", "Cook\u200cing", "Cooking\u3164", "\u115fCooking", "Cook\u2800ing", "Cooking\ufe0f",
    "  COOKING  ", "Cooking\u00a0",
])
def test_a_name_that_only_looks_new_is_taken(agents, library, other):
    library.make_list("Cooking")
    second = library.make_list("Other")
    with pytest.raises(ValueError, match="already"):
        library.make_list(other)
    with pytest.raises(ValueError, match="already"):
        library.rename_list(second, other)
    with pytest.raises(ValueError, match="already"):
        agents.make_list(ONE, other, [])
    assert sorted(named(library)) == [("Cooking", 0), ("Other", 0)]


def test_spaces_between_words_count_once(library):
    library.make_list("Slow food")
    with pytest.raises(ValueError, match="already"):
        library.make_list("Slow  \u00a0food")
    library.make_list("Slowfood")  # another name
    assert len(library.lists()) == 2


@pytest.mark.parametrize("unseen", ["\u200d", "\u3164", "\u2800\u2800", " \u115f\u1160 ", "\uffa0\ufe0f"])
def test_a_name_nobody_can_see_is_refused(agents, library, unseen):
    made = library.make_list("Kept")
    for refused in (lambda: library.make_list(unseen), lambda: library.rename_list(made, unseen),
                    lambda: agents.make_list(ONE, unseen, []), lambda: agents.rename_list(ONE, made, unseen)):
        with pytest.raises(ValueError, match="needs a name"):
            refused()
    assert named(library) == [("Kept", 0)]


# free changes
def test_a_change_that_fails_gives_only_its_own_free_changes_back(agents, library):
    one, _ = library.make_list("A"), library.make_list("B")
    for n in range(9):
        assert agents.rename_list(ONE, one, f"A{n}")["state"] == "done"
    for _ in range(12):
        with pytest.raises(ValueError, match="already"):
            agents.rename_list(ONE, one, "B")
    assert agents.rename_list(ONE, one, "Last free")["state"] == "done"
    assert agents.rename_list(ONE, one, "Too many")["state"] == "waiting"


@pytest.mark.parametrize("gone, told", [(0, "with 12 items."), (5, "with 7 items."), (11, "with 1 item."), (12, "with 0 items.")])
def test_the_number_told_after_allow_is_what_the_list_holds(agents, library, gone, told):
    ids = save(library, 12)
    asked = agents.make_list(ONE, "Big", ids)
    assert asked["state"] == "waiting"
    for item_id in ids[:gone]:
        library.delete(item_id)
    assert agents.answer(asked["request"], True) == f"The list “Big” is made, {told}"
    assert named(library) == [("Big", 12 - gone)]
