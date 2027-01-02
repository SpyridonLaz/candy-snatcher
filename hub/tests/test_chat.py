"""The chat behind the window (agent/chat.py), with a program that only notes; the links the user typed; the keys."""

import logging
import sys
import threading
import time

import pytest

from candy_hub import __main__ as app
from candy_hub import config
from candy_hub.agent import chat as module
from candy_hub.agent import claude
from candy_hub.agent.chat import Chat
from agent_helpers import ONE, failed, make_hub
from chat_helpers import Bearer, Engines
from helpers import FakeDownload, finish, make_worker

pytestmark = pytest.mark.usefixtures("free_space")
A = "https://www.facebook.com/watch/?v=111"
B = "https://www.facebook.com/watch/?v=222"


@pytest.fixture
def hub(library, monkeypatch):
    monkeypatch.setattr(config, "find_ffmpeg", lambda: None)
    return make_hub(library)


@pytest.fixture
def engines():
    return Engines()


@pytest.fixture
def chat(hub, engines):
    hub.chat = Chat(hub, start=engines, find=lambda: "claude")
    hub.chat.turn_on()
    return hub.chat


def said(chat):
    return [(one.who, one.text) for one in chat.messages()]


def who(hub, engine):
    return hub.access.agent_of(Bearer(engine.key))


def answer(engine, *words):
    engine.says(*words)
    engine.on_end("")


# off until turned on
def test_the_chat_is_off_until_the_user_turns_it_on(hub, engines):
    chat = Chat(hub, start=engines, find=lambda: "claude")
    assert chat.state() == {
        "offered": True, "on": False, "installed": True, "busy": False, "writing": False,
        "agent": "claude", "name": "Claude", "program": "Claude Code",
        "agents": [{"key": "claude", "name": "Claude", "on": False}, {"key": "gemini", "name": "Gemini", "on": False}],
    }
    chat.warm()
    with pytest.raises(ValueError, match="turned off"):
        chat.send("hello")
    assert engines == [] and chat.messages() == []


def test_turning_it_on_starts_the_program_and_is_remembered(hub, engines, chat):
    assert chat.state()["on"] and len(engines) == 1 and engines[0].sent == []
    assert Chat(hub, start=engines, find=lambda: "claude").state()["on"]


def test_opening_an_open_chat_again_starts_no_second_program(chat, engines):
    chat.warm()
    chat.warm()
    assert len(engines) == 1


def test_turning_it_off_ends_the_program_its_key_and_its_questions(hub, engines, chat):
    chat.send("hello")
    engine, agent = engines[0], who(hub, engines[0])
    hub.agents._ask(agent, "Skip 1 item", ["x"], lambda: "")
    chat.turn_off()
    assert engine.closed and who(hub, engine) is None and hub.agents.requests.waiting() == []
    assert chat.messages() == [] and not chat.state()["on"] and not chat.state()["busy"]
    with pytest.raises(ValueError, match="turned off"):
        chat.send("hello")
    assert len(engines) == 1


def test_a_new_chat_ends_the_program_its_key_and_its_questions(hub, engines, chat):
    chat.send("hello")
    engine, agent = engines[0], who(hub, engines[0])
    hub.agents._ask(agent, "Skip 1 item", ["x"], lambda: "")
    chat.new()
    assert engine.closed and who(hub, engine) is None and hub.agents.requests.waiting() == []
    assert chat.messages() == [] and agent["id"] not in hub.agents.listeners


def test_closing_the_app_ends_the_program_and_its_key(hub, engines, chat):
    chat.close()
    assert engines[0].closed and engines[0].waited and who(hub, engines[0]) is None and hub.agents.listeners == {}


def test_source_runs_offer_the_chat(monkeypatch):
    monkeypatch.delattr(sys, "frozen", raising=False)
    assert config.chat_offered()


def test_a_packaged_app_offers_the_chat_only_with_the_users_file(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert not config.chat_offered()
    config.data_dir().mkdir(parents=True, exist_ok=True)
    (config.data_dir() / "claude-chat.on").write_text("")
    assert config.chat_offered()


def test_a_packaged_app_without_the_file_refuses_and_starts_nothing_even_when_it_was_on(hub, engines, library, monkeypatch):
    library.set("claude_chat", "1")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    chat = Chat(hub, start=engines, find=lambda: "claude")
    assert chat.state()["offered"] is False and chat.state()["on"] is False
    chat.warm()
    chat.turn_on()
    with pytest.raises(ValueError):
        chat.send("hello")
    assert engines == []


def test_the_hub_has_a_chat_that_started_nothing(hub):
    assert isinstance(Chat(hub), Chat) and hub.chat._engine is None and hub.access._guests == {}


# sending
def test_a_message_goes_to_the_program_and_the_answer_grows(chat, engines):
    chat.send("  hello  ")
    assert engines[0].sent == [["hello"]] and said(chat) == [("you", "hello")]
    assert chat.state()["busy"] and not chat.state()["writing"]
    engines[0].says("Hi", " there ", "friend")
    assert said(chat)[1] == ("agent", "Hi there friend") and chat.state()["writing"]
    engines[0].on_end("")
    assert not chat.state()["busy"] and not chat.state()["writing"]


@pytest.mark.parametrize("text", ["", "   \n ", "\ud800"])
def test_an_empty_message_is_not_sent(chat, engines, text):
    chat.send(text)
    assert engines[0].sent == [] and chat.messages() == []


def test_the_longest_message_goes_and_one_more_character_does_not(chat, engines):
    with pytest.raises(ValueError, match="too long"):
        chat.send("x" * 10_001)
    assert engines[0].sent == [] and chat.messages() == []
    chat.send("x" * 10_000)
    assert len(engines[0].sent[0][0]) == 10_000


def test_half_an_emoji_is_dropped_from_a_message(chat, engines):
    chat.send("a\ud800b")
    assert engines[0].sent == [["ab"]]


def test_a_second_message_while_claude_answers_is_refused(chat, engines):
    chat.send("one")
    with pytest.raises(ValueError, match="still answering"):
        chat.send("two")
    assert engines[0].sent == [["one"]] and said(chat) == [("you", "one")]


def test_of_two_sends_at_once_one_is_refused(chat, engines):
    for _ in range(20):
        start, refused = threading.Barrier(2), []

        def send():
            start.wait(5)
            try:
                chat.send("hello")
            except ValueError as error:
                refused.append(str(error))

        threads = [threading.Thread(target=send) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(5)
        assert refused == ["Claude is still answering."] and len(engines[-1].sent) == 1
        engines[-1].sent.clear()
        engines[-1].on_end("")


def test_stop_asks_the_program_only_while_it_answers(chat, engines):
    chat.stop()
    chat.send("hello")
    chat.stop()
    engines[0].on_end("")
    chat.stop()
    assert engines[0].stopped == 1


def test_a_missing_claude_code_is_said_and_leaves_no_key(hub, engines):
    chat = Chat(hub, start=engines, find=lambda: None)
    chat.turn_on()
    assert chat.state()["installed"] is False
    chat.send("hello")
    assert said(chat) == [("you", "hello"), ("problem", "Claude Code is not on this PC. Install it and sign in, then try again.")]
    assert not chat.state()["busy"] and engines == [] and hub.access._guests == {}


def test_claude_code_found_after_being_installed_is_used(hub, engines):
    place = [None]
    chat = Chat(hub, start=engines, find=lambda: place[0])
    chat.turn_on()
    place[0] = "claude"
    chat.warm()
    assert chat.state()["installed"] and len(engines) == 1


@pytest.mark.parametrize("error", [OSError, ImportError, RuntimeError])
def test_a_program_that_can_not_be_started_is_said_and_leaves_no_key(hub, error):
    def start(*args):
        raise error("no")

    chat = Chat(hub, start=start, find=lambda: "claude")
    chat.turn_on()
    chat.send("hello")
    assert said(chat)[-1] == ("problem", "Claude Code could not be started. The details are in the log.")
    assert not chat.state()["busy"] and hub.access._guests == {} and hub.agents.listeners == {}


def test_after_the_program_ended_the_next_message_starts_a_new_one_and_says_so(chat, engines):
    chat.send("hello")
    engines[0].says("Half")
    engines[0].on_gone(claude.ENDED)
    assert said(chat) == [("you", "hello"), ("agent", "Half"), ("problem", claude.ENDED)] and not chat.state()["busy"]
    chat.send("again")
    assert len(engines) == 2 and engines[1].sent == [["again"]]
    assert said(chat)[-2:] == [("did", "Claude was started again. It does not know what was said above."), ("you", "again")]


def test_nothing_from_an_ended_program_reaches_the_new_chat(hub, engines, chat):
    chat.send("hello")
    old, agent = engines[0], who(hub, engines[0])
    chat.new()
    chat.send("fresh")
    changes = []
    chat.on_change = lambda: changes.append(1)
    old.says("late words")
    old.on_end("late problem")
    old.on_gone("late end")
    hub.agents.note(agent, "Late call")
    assert said(chat) == [("you", "fresh")] and chat.state()["busy"] and changes == []
    assert not engines[1].closed


def test_a_late_call_of_an_ended_program_can_not_ask_the_user(hub, engines, chat):
    chat.send("hello")
    agent = who(hub, engines[0])
    chat.new()
    with pytest.raises(ValueError, match="not connected"):
        hub.agents._ask(agent, "Skip 1 item", ["x"], lambda: "")
    assert hub.agents.requests.waiting() == []


# what the words look like
@pytest.mark.parametrize("raw, shown", [
    ("See Cake [#12] now.", "See Cake now."),
    ("Two [#12, #13] here", "Two here"),
    ("Two [#12,13].", "Two."),
    ("**Bold** and `code`", "Bold and code"),
    ("Cake [#1", "Cake"),
    ("Cake [#12,", "Cake"),
    ("Cake [#12, #", "Cake"),
    ("Cake [", "Cake"),
    ("An [old] list [1]", "An [old] list [1]"),
    ("<img src=http://example.com/x.png>", "<img src=http://example.com/x.png>"),
])
def test_ids_and_markdown_never_show(chat, engines, raw, shown):
    chat.send("hello")
    engines[0].says(raw)
    assert said(chat)[-1] == ("agent", shown)


def test_an_id_written_letter_by_letter_never_shows(chat, engines):
    chat.send("hello")
    raw = "Look: Cake [#12, #13] and more"
    for number, letter in enumerate(raw):
        engines[0].says(letter, new=number == 0)
        texts = [text for kind, text in said(chat) if kind == "agent"]
        assert not any("[" in text or "#" in text for text in texts), texts
    assert said(chat)[-1] == ("agent", "Look: Cake and more")


def test_only_saved_items_become_buttons_with_the_hubs_own_titles(chat, engines, library):
    saved = finish(library, "11111", title="The  real\ntitle")
    untitled = finish(library, "22222", title="")
    waiting = failed(library, 33333)
    chat.send("hello")
    engines[0].says(f"Made up name [#{saved}], other [#{untitled}, #{waiting}] and [#999] [#{saved}] [#99999999999999999999999]")
    assert chat.messages()[-1].items == []  # not while it is being written
    engines[0].on_end("")
    assert chat.messages()[-1].items == [{"id": saved, "title": "The real title"}, {"id": untitled, "title": "Untitled"}]


def test_at_most_twelve_buttons_stand_under_one_answer(chat, engines, library):
    ids = [finish(library, str(10000 + n), title=f"V{n}") for n in range(14)]
    chat.send("hello")
    answer(engines[0], " ".join(f"[#{one}]" for one in ids) + " all")
    assert [item["id"] for item in chat.messages()[-1].items] == ids[:12]


def test_each_paragraph_gets_its_own_buttons(chat, engines, library):
    first, second = finish(library, "11111", title="One"), finish(library, "22222", title="Two")
    chat.send("hello")
    engines[0].says(f"First [#{first}]")
    engines[0].says(f"Second [#{second}]")
    engines[0].on_end("")
    assert [(one.text, [item["id"] for item in one.items]) for one in chat.messages()[1:]] == [("First", [first]), ("Second", [second])]


def test_an_answer_cut_off_by_the_end_of_the_program_keeps_its_buttons(chat, engines, library):
    saved = finish(library, "11111", title="One")
    chat.send("hello")
    engines[0].says(f"This [#{saved}]")
    engines[0].on_gone("")
    assert said(chat)[-1] == ("problem", claude.ENDED)
    assert chat.messages()[-2].items == [{"id": saved, "title": "One"}]


def test_a_program_that_ends_just_as_a_message_goes_out_is_said(chat, engines):
    chat.send("hello")
    engines[0].on_gone("")
    assert said(chat) == [("you", "hello"), ("problem", claude.ENDED)] and not chat.state()["busy"]


@pytest.mark.parametrize("stopped", [True, False], ids=["after-stop", "between-messages"])
def test_an_end_nobody_waits_for_an_answer_of_is_not_a_problem(chat, engines, stopped):
    chat.send("hello")
    if stopped:
        chat.stop()
    else:
        engines[0].on_end("")
    engines[0].on_gone("")
    assert said(chat) == [("you", "hello")] and not chat.state()["busy"]


def test_half_an_emoji_in_claudes_words_is_dropped(chat, engines):
    chat.send("hello")
    engines[0].says("a\ud800", "b")
    assert said(chat)[-1] == ("agent", "ab")


def test_long_runs_of_spaces_are_cleaned_fast(chat, engines):
    chat.send("hello")
    began = time.perf_counter()
    answer(engines[0], "a" + " " * 100_000 + "b")
    assert len(said(chat)[-1][1]) == 100_002
    assert time.perf_counter() - began < 2  # it took over 20 s when each space began a new try


def test_the_words_are_cleaned_when_they_are_asked_for_not_for_every_piece(chat, engines, monkeypatch):
    cleaned = []
    real = module._shown
    monkeypatch.setattr(module, "_shown", lambda raw: cleaned.append(len(raw)) or real(raw))
    chat.send("hello")
    engines[0].says(*["word "] * 200)
    assert len(cleaned) <= 1
    assert said(chat)[-1] == ("agent", " ".join(["word"] * 200))


def test_a_number_too_long_to_be_an_id_does_no_harm(chat, engines, library):
    saved = finish(library, "11111", title="One")
    chat.send("hello")
    answer(engines[0], f"This [#{'9' * 5000}, #{saved}]")
    assert said(chat)[-1] == ("agent", "This") and chat.messages()[-1].items == [{"id": saved, "title": "One"}]
    assert not chat.state()["busy"]


# what the agent did
def test_what_the_agent_does_shows_in_order_between_its_words(hub, engines, chat):
    chat.send("hello")
    engines[0].says("I look.")
    hub.agents.note(who(hub, engines[0]), "Looked at the overview")
    engines[0].says("Done.")
    engines[0].on_end("")
    assert said(chat) == [("you", "hello"), ("agent", "I look."), ("did", "Looked at the overview"), ("agent", "Done.")]
    assert engines[0].sent == [["hello"]]


def test_what_outside_agents_do_does_not_show_in_the_chat(hub, chat):
    hub.agents.note(ONE, "Looked at the overview")
    assert chat.messages() == []


@pytest.mark.parametrize("allow, line", [(True, "You allowed: Skip 1 item. Skipped."), (False, "You said no to: Skip 1 item")])
def test_the_answer_on_a_card_shows_and_goes_with_the_next_message_once(hub, engines, chat, allow, line):
    chat.send("hello")
    question = hub.agents._ask(who(hub, engines[0]), "Skip 1 item", ["x"], lambda: "Skipped.")
    engines[0].on_end("")
    assert said(chat)[-1] == ("did", "Asked you: Skip 1 item")
    hub.agents.answer(question["request"], allow)
    assert said(chat)[-1] == ("did", line)
    chat.send("next")
    assert engines[0].sent[-1] == [f"(From the app, not from the user: {line})", "next"]
    engines[0].on_end("")
    chat.send("more")
    assert engines[0].sent[-1] == ["more"]


def test_an_allowed_change_that_did_not_work_is_told(hub, engines, chat):
    def work():
        raise ValueError("The file is gone.")

    chat.send("hello")
    question = hub.agents._ask(who(hub, engines[0]), "Skip 1 item", ["x"], work)
    engines[0].on_end("")
    with pytest.raises(ValueError):
        hub.agents.answer(question["request"], True)
    assert said(chat)[-1] == ("did", "Did not work: Skip 1 item. The file is gone.")
    chat.send("next")
    assert "Did not work: Skip 1 item. The file is gone." in engines[0].sent[-1][0]


@pytest.mark.parametrize("fails", [False, True], ids=["done", "failed"])
def test_claude_is_told_a_result_without_the_folders_in_it(hub, engines, chat, fails):
    outcome = r"Could not write C:\Users\someone\Videos\cake.mp4"

    def work():
        if fails:
            raise ValueError(outcome)
        return outcome

    chat.send("hello")
    question = hub.agents._ask(who(hub, engines[0]), "Skip 1 item", ["x"], work)
    engines[0].on_end("")
    try:
        hub.agents.answer(question["request"], True)
    except ValueError:
        assert fails
    chat.send("next")
    told = engines[0].sent[-1][0]
    assert "Could not write (a file)" in told and "someone" not in told
    assert not any("someone" in text for _, text in said(chat))


def test_a_new_chat_does_not_carry_the_old_answers_along(hub, engines, chat):
    chat.send("hello")
    question = hub.agents._ask(who(hub, engines[0]), "Skip 1 item", ["x"], lambda: "")
    hub.agents.answer(question["request"], False)
    chat.new()
    chat.send("fresh")
    assert engines[-1].sent == [["fresh"]]


# links the user typed
def add(hub, engine, *links):
    return hub.agents.add_links(who(hub, engine), list(links))


def asked(hub):
    return len(hub.agents.requests.waiting())


def queued(library):
    return [row["source_url"] for row in library.items("queued")]


@pytest.mark.parametrize("typed", [A, f"get {A}.", f"({A})", f'"{A}", please!', f"<{A}>", f"first line\n{A}\nlast"])
def test_a_link_the_user_typed_is_downloaded_without_asking(hub, engines, chat, library, typed):
    chat.send(typed)
    assert add(hub, engines[0], A)["state"] == "done"
    assert asked(hub) == 0 and len(queued(library)) == 1
    assert said(chat)[-1] == ("did", "Download 1 link")


def test_some_of_the_typed_links_are_free_too(hub, engines, chat):
    chat.send(f"{A} {B}")
    assert add(hub, engines[0], B)["state"] == "done" and asked(hub) == 0


def test_a_link_typed_in_an_earlier_message_of_this_chat_is_free(hub, engines, chat):
    chat.send(A)
    engines[0].on_end("")
    chat.send("yes, that one")
    assert add(hub, engines[0], A)["state"] == "done"


@pytest.mark.parametrize("given", ["https://www.facebook.com/watch/?v=111&ref=\u03ba\u03b1\u03c6\u03ad",
                                   "https://www.facebook.com/watch/?v=111&ref=%CE%BA%CE%B1%CF%86%CE%AD"], ids=["letters", "percent"])
def test_a_typed_link_with_other_than_plain_letters_is_free_in_either_writing(hub, engines, chat, given):
    chat.send("get https://www.facebook.com/watch/?v=111&ref=\u03ba\u03b1\u03c6\u03ad")
    assert add(hub, engines[0], given)["state"] == "done" and asked(hub) == 0


@pytest.mark.parametrize("links", [[B], [A, B], [A + "&secret=cooking"], [A + "1"], [A, "https://www.youtube.com/watch?v=dQw4w9WgXcQ"]],
                         ids=["other", "mix", "extra", "longer", "other-site"])
def test_anything_the_user_did_not_type_asks(hub, engines, chat, library, links):
    chat.send(f"get {A}")
    assert add(hub, engines[0], *links)["state"] == "waiting"
    assert asked(hub) == 1 and queued(library) == []


def test_a_link_that_can_not_be_saved_is_left_out_and_the_typed_one_goes(hub, engines, chat, library):
    chat.send(f"get {A}")
    got = add(hub, engines[0], A, A.replace("facebook.com", "facebook.com.example.com"))
    assert got["state"] == "done" and len(got["left_out"]) == 1 and len(queued(library)) == 1


def test_a_link_the_app_or_claude_wrote_is_not_a_typed_one(hub, engines, chat):
    chat.send("hello")
    engines[0].says(f"Try {A}")
    question = hub.agents._ask(who(hub, engines[0]), f"Look at {B}", ["x"], lambda: B)
    hub.agents.answer(question["request"], True)
    engines[0].on_end("")
    chat.send("ok")
    assert add(hub, engines[0], A)["state"] == "waiting" and add(hub, engines[0], B)["state"] == "waiting"


def test_links_typed_in_a_refused_message_do_not_count(hub, engines, chat):
    chat.send("hello")
    with pytest.raises(ValueError):
        chat.send(A)
    assert add(hub, engines[0], A)["state"] == "waiting"


def test_typed_links_of_an_earlier_chat_do_not_count(hub, engines, chat):
    chat.send(A)
    chat.new()
    chat.send("hello")
    assert add(hub, engines[-1], A)["state"] == "waiting"


def test_ten_typed_links_are_free_and_an_eleventh_asks(hub, engines, chat):
    links = [f"https://www.facebook.com/watch/?v={n}" for n in range(500, 511)]
    chat.send(" ".join(links))
    assert add(hub, engines[0], *links)["state"] == "waiting"
    assert add(hub, engines[0], *links[:10])["state"] == "done"
    assert add(hub, engines[0], links[10])["state"] == "waiting"


def test_outside_agents_never_get_typed_links_free(hub, chat, library):
    chat.send(f"get {A}")
    assert hub.agents.add_links(ONE, [A])["state"] == "waiting" and queued(library) == []


# keys
def test_a_lent_key_is_known_and_never_stored(hub, library):
    key, agent = hub.access.lend("Claude")
    assert hub.access.agent_of(Bearer(key)) is agent and agent["name"] == "Claude" and agent["id"] < 0 and agent["links"] == set()
    assert library.agents() == []
    hub.access.take_back(agent)
    assert hub.access.agent_of(Bearer(key)) is None


def test_lent_ids_are_never_used_again_and_taking_one_back_leaves_the_others(hub):
    first_key, first = hub.access.lend("Claude")
    hub.access.take_back(first)
    second_key, second = hub.access.lend("Claude")
    third_key, third = hub.access.lend("Claude")
    assert len({first["id"], second["id"], third["id"]}) == 3
    hub.access.take_back(second)
    hub.access.take_back(second)
    assert hub.access.agent_of(Bearer(third_key)) is third


def test_outside_agents_are_still_known_beside_a_lent_one(hub):
    outside = hub.access.new_agent("Codex")
    hub.access.lend("Claude")
    assert hub.access.agent_of(Bearer(outside))["name"] == "Codex" and hub.access.agent_of(Bearer("nope")) is None


# the end of the app
def test_a_chat_that_fails_to_close_does_not_keep_the_downloads_and_the_library_open(monkeypatch, caplog):
    steps = []

    class Server:
        def __init__(self, settings):
            self.should_exit = False

        def run(self, sockets):
            pass

    def worker(library):
        made = make_worker(library, FakeDownload())
        made.start = lambda: None
        made.stop = lambda: steps.append("downloads") or True
        return made

    class NotedLibrary(app.Library):
        def close(self):
            steps.append("library")
            super().close()

    def close(self):
        raise RuntimeError("the chat will not end")

    monkeypatch.setattr(sys, "argv", ["candy-snatcher", "--headless"])
    monkeypatch.setattr(app, "claim_port", lambda: object())
    monkeypatch.setattr(app, "RotatingFileHandler", lambda *args, **kwargs: logging.NullHandler())
    monkeypatch.setattr(app.logging, "basicConfig", lambda **kwargs: None)
    monkeypatch.setattr(app.logging, "shutdown", lambda: None)
    monkeypatch.setattr(app.os, "_exit", lambda code: steps.append(f"exit {code}"))
    monkeypatch.setattr(app.uvicorn, "Server", Server)
    monkeypatch.setattr(app, "Worker", worker)
    monkeypatch.setattr(app, "Library", NotedLibrary)
    monkeypatch.setattr(Chat, "close", close)
    app.main()
    assert steps == ["downloads", "library", "exit 0"]
    assert "The chat did not end as it should" in caplog.text
