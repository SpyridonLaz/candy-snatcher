"""Running Gemini's program (agent/gemini.py) for real, as a process, with a stand-in in its place."""

import json
import logging
import shutil
import sys
from pathlib import Path

import pytest

from candy_hub import config
from candy_hub.agent import gemini, mcp, program
from candy_hub.agent.chat import Chat
from agent_helpers import make_hub
from chat_helpers import Bearer, agy, alive, kill, wait  # noqa: F401 (fixture)

pytestmark = [pytest.mark.usefixtures("free_space"), pytest.mark.skipif(sys.platform != "win32", reason="the app is for Windows")]


@pytest.fixture
def hub(library, monkeypatch):
    monkeypatch.setattr(config, "find_ffmpeg", lambda: None)
    monkeypatch.setattr(config, "PORT", 8765)
    return make_hub(library)


@pytest.fixture
def chat(hub, agy):
    """With Gemini chosen, not turned on yet: a test sets the stand-in's mode first, if it needs one."""
    hub.chat = Chat(hub, find=lambda: agy.program)
    hub.chat.choose("gemini")
    yield hub.chat
    for pid in agy.pids():  # first, so that a program that does not read can not block close()
        if alive(pid):
            kill(pid)
    hub.chat.close()


@pytest.fixture
def on(chat):
    chat.turn_on()
    return chat


def said(chat):
    return [(one.who, one.text) for one in chat.messages()]


def idle(chat):
    wait(lambda: not chat.state()["busy"])


def tell(chat, text):
    chat.send(text)
    idle(chat)


def problems(chat):
    return [one.text for one in chat.messages() if one.who == "problem"]


def gone(pids):
    wait(lambda: not any(alive(pid) for pid in pids))


def homes():
    return list((config.data_dir() / "gemini-chat").glob("*"))


def after(argv, name):
    return argv[argv.index(name) + 1]


# a session and a message
def test_an_answer_arrives_through_the_program(on, agy):
    tell(on, "hello Ünï 🍬")
    assert said(on) == [("you", "hello Ünï 🍬"), ("agent", "Hello there.")]
    assert agy.methods() == ["initialize", "session/new", "session/set_model", "session/prompt"]
    assert agy.messages() == [["hello Ünï 🍬"]]


def test_the_next_message_goes_to_the_same_program(on, agy):
    tell(on, "hello")
    tell(on, "again")
    assert len(agy.starts()) == 1 and agy.messages() == [["hello"], ["again"]] and len(agy.asked("session/new")) == 1


@pytest.mark.parametrize("has, chosen", [
    (["gemini-4-carbon-low", "gemini-4-hydrogen-low"], ["gemini-4-hydrogen-low"]),
    (["other", "gemini-4-carbon-low"], ["gemini-4-carbon-low"]),
    (["other"], []),
])
def test_the_first_wanted_model_that_the_account_has_is_chosen(chat, agy, has, chosen):
    agy.mode(models=has)
    chat.turn_on()
    tell(chat, "hello")
    assert [one["modelId"] for one in agy.asked("session/set_model")] == chosen
    assert said(chat)[-1] == ("agent", "Hello there.")


def test_a_model_that_is_refused_does_not_stop_the_chat(chat, agy):
    agy.mode(refuses_model=True)
    chat.turn_on()
    tell(chat, "hello")
    assert said(chat) == [("you", "hello"), ("agent", "Hello there.")]


def test_a_message_from_before_it_is_ready_waits_and_goes_out_once(chat, agy):
    agy.mode(new="hold")
    chat.turn_on()
    chat.send("hello")
    wait(lambda: agy.asked("session/new"))
    assert chat.state()["busy"] and agy.messages() == []
    agy.go()
    idle(chat)
    assert agy.messages() == [["hello"]] and said(chat)[-1] == ("agent", "Hello there.")


def test_stopping_before_it_is_ready_ends_the_answer_and_the_message_is_never_sent(chat, agy):
    agy.mode(new="hold")
    chat.turn_on()
    chat.send("never")
    wait(lambda: agy.asked("session/new"))
    chat.stop()
    assert not chat.state()["busy"] and said(chat) == [("you", "never")]
    agy.go()
    wait(lambda: agy.asked("session/set_model"))
    tell(chat, "again")
    assert agy.messages() == [["again"]] and "session/cancel" not in agy.methods() and len(agy.starts()) == 1


def test_silence_before_it_is_ready_is_said_and_the_message_is_never_sent(chat, agy, monkeypatch):
    monkeypatch.setattr(gemini, "SILENCE", 0.3)
    agy.mode(new="hold")
    chat.turn_on()
    tell(chat, "never")
    assert problems(chat) == [gemini.SILENT] and agy.messages() == []


def test_closing_while_the_session_opens_leaves_nothing(chat, agy):
    agy.mode(new="hold")
    chat.turn_on()
    chat.send("never")
    wait(lambda: agy.asked("session/new"))
    chat.close()
    assert not any(alive(pid) for pid in agy.pids()) and homes() == []


# what it is allowed
def test_the_program_is_started_limited_and_in_an_empty_folder(on, agy):
    tell(on, "hello")
    start = agy.starts()[0]
    argv = start["argv"]
    assert argv[0] == "acp" and {"--sandbox", "--disable-telemetry", "--include-default-customizations=false"} <= set(argv)
    assert after(argv, "--agent") == "candy-snatcher" and not any("dangerously" in one for one in argv)
    home = Path(after(argv, "--gemini-dir"))
    assert home.parent == (config.data_dir() / "gemini-chat").resolve()
    assert Path(start["cwd"]) == home / "empty" and start["in_room"] == []
    assert agy.asked("session/new")[0]["cwd"] == start["cwd"]


def test_the_rules_allow_our_tools_only(on, agy):
    tell(on, "hello")
    files = agy.starts()[0]["files"]
    assert files["settings.json"] == files["antigravity-cli/settings.json"]
    rules = json.loads(files["settings.json"])["permissions"]
    assert rules["allow"] == ["mcp(candy-snatcher/*)"]
    assert set(rules["deny"]) == {f"{one}(*)" for one in ("command", "write_file", "read_file", "read_url", "execute_url", "download_url")}


def test_the_agent_has_no_tools_of_its_own_and_is_told_about_ours(on, agy):
    tell(on, "hello")
    text = agy.starts()[0]["files"]["config/agents/candy-snatcher.md"]
    front = text.split("---\n")[1].splitlines()
    assert {"name: candy-snatcher", "tools: []", "mainAgent: true", "subagent: false", "excludeDefaultComponents: true"} <= set(front)
    assert program.PROMPT in text and mcp.described() in text and "call_mcp_tool" in text


def test_the_key_is_only_told_to_it_over_the_pipe(on, agy, hub):
    tell(on, "hello")
    start = agy.starts()[0]
    [server] = agy.asked("session/new")[0]["mcpServers"]
    assert server["type"] == "http" and server["name"] == "candy-snatcher" and server["url"] == "http://127.0.0.1:8765/mcp"
    [header] = server["headers"]
    key = header["value"].removeprefix("Bearer ")
    assert header["name"] == "Authorization" and len(key) > 30
    who = hub.access.agent_of(Bearer(key))
    assert who["name"] == "Gemini" and who["room"] == gemini.ROOM
    assert not any(key in one for one in [*start["argv"], *start["env"].values(), *start["files"].values()])
    for path in config.data_dir().rglob("*"):
        if path.is_file():
            assert key.encode() not in path.read_bytes(), path
    on.new()
    assert hub.access.agent_of(Bearer(key)) is None


def test_no_api_key_or_setting_of_another_gemini_passes(chat, agy, monkeypatch):
    names = ("GEMINI_API_KEY", "GEMINI_HOME", "GOOGLE_API_KEY", "GOOGLE_APPLICATION_CREDENTIALS", "ANTIGRAVITY_TOKEN", "AGY_CONFIG", "google_lower")
    for name in names:
        monkeypatch.setenv(name, "secret")
    monkeypatch.setenv("CANDY_OTHER", "kept")
    chat.turn_on()
    tell(chat, "hello")
    env = agy.starts()[0]["env"]
    assert [name for name in env if name.upper().startswith(("GEMINI", "GOOGLE", "ANTIGRAVITY", "AGY"))] == []
    assert env["CANDY_OTHER"] == "kept"


def question(kinds):
    options = [{"optionId": f"id-{kind}", "kind": kind, "name": kind} for kind in kinds]
    return {"method": "session/request_permission", "params": {"sessionId": "s1", "options": options}}


@pytest.mark.parametrize("asked, answer", [
    (question(["allow_once", "reject_once", "reject_always"]), {"result": {"outcome": {"outcome": "selected", "optionId": "id-reject_once"}}}),
    (question(["allow_once", "allow_always"]), {"result": {"outcome": {"outcome": "cancelled"}}}),
    (question([]), {"result": {"outcome": {"outcome": "cancelled"}}}),
    ({"method": "session/request_permission"}, {"result": {"outcome": {"outcome": "cancelled"}}}),
    ({"method": "fs/read_text_file", "params": {"path": "C:/secret"}}, {"error": {"code": -32601, "message": "Not offered here."}}),
])
def test_whatever_it_asks_for_is_refused(on, agy, asked, answer):
    tell(on, f"ask {json.dumps(asked)}")
    [reply] = [one for one in agy.lines() if "method" not in one]
    assert reply == {"jsonrpc": "2.0", "id": 900} | answer
    assert said(on)[-1] == ("agent", "Asked.")


def chunk(words):
    return {"method": "session/update", "params": {"update": {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": words}}}}


def tool(name, status, server="candy-snatcher", kind="tool_call_update"):
    used = {"ServerName": server, "ToolName": "overview", "Arguments": {}}
    return {"method": "session/update", "params": {"update": {"sessionUpdate": kind, "name": name, "status": status, "rawInput": used}}}


def raw(*lines):
    return f"raw {json.dumps(lines)}"


@pytest.mark.parametrize("status", ["in_progress", "completed"])
@pytest.mark.parametrize("name, server", [("run_command", ""), ("view_file", "candy-snatcher"), ("call_mcp_tool", "another-server")])
def test_a_tool_that_is_not_ours_ends_the_chat_as_soon_as_it_starts(on, agy, hub, name, server, status, caplog):
    tell(on, raw(chunk("Let me see."), tool(name, status, server), chunk("I saw.")))
    assert said(on)[1:] == [("agent", "Let me see."), ("problem", gemini.NOT_LIMITED)]
    gone(agy.pids())
    wait(lambda: hub.agents.listeners == {})
    assert f"Gemini used {name}" in caplog.text


@pytest.mark.parametrize("update", [
    tool("run_command", "failed", ""), tool("call_mcp_tool", "in_progress"), tool("call_mcp_tool", "completed"),
    *[tool(name, "completed", "") for name in ("manage_task", "list_resources", "read_resource")],
])
def test_our_tools_harmless_ones_and_refused_ones_are_fine(on, agy, update):
    tell(on, raw(update, chunk("Fine.")))
    assert said(on)[1:] == [("agent", "Fine.")] and alive(agy.pids()[0])


def test_words_after_a_tool_call_begin_a_new_paragraph(on):
    heard = []
    on.listener = lambda what, *args: heard.append(args) if what == "words" else None
    tell(on, raw(chunk("One"), chunk(" and"), tool("call_mcp_tool", "in_progress", kind="tool_call"), tool("call_mcp_tool", "completed"), chunk("Two")))
    assert heard == [("One", True), (" and", False), ("Two", True)]


def test_lines_without_params_or_without_sense_are_passed_over(on):
    odd = ["not json", "[1, 2]", {"method": "session/other"}, {"method": "session/update"}, {"id": 12345, "result": None},
           {"method": "session/update", "params": {"update": {"sessionUpdate": "agent_message_chunk"}}}]
    tell(on, raw(*odd, chunk("Still here.")))
    assert said(on)[1:] == [("agent", "Still here.")]


# problems
@pytest.mark.parametrize("error, told", [
    ("UNAUTHENTICATED (code 401): no", gemini.NOT_SIGNED_IN),
    ("PERMISSION_DENIED (code 403): no", gemini.NOT_SIGNED_IN),
    ("RESOURCE_EXHAUSTED (code 429): no", gemini.LIMIT),
    ("Quota is used up", gemini.LIMIT),
    ("UNAVAILABLE (code 503): no", gemini.BUSY),
    ("INTERNAL (code 500): no", gemini.BUSY),
    ("The model is overloaded", gemini.BUSY),
    ("something  odd", "Gemini could not answer. something odd"),
])
def test_its_own_problems_are_explained_and_are_not_an_answer(on, error, told):
    tell(on, f"error {error}")
    assert said(on)[1:] == [("problem", told)]


def test_a_long_unknown_problem_is_cut(on):
    tell(on, "error " + "x" * 1000)
    assert problems(on) == ["Gemini could not answer. " + "x" * 300]


def test_a_warning_sign_inside_an_answer_is_part_of_it(on):
    tell(on, raw(chunk("Careful: "), chunk("⚠ hot")))
    assert said(on)[1:] == [("agent", "Careful: ⚠ hot")]


def test_the_next_message_after_a_problem_is_answered(on, agy):
    tell(on, "error UNAVAILABLE (code 503): no")
    tell(on, "hello")
    assert said(on)[-1] == ("agent", "Hello there.") and len(agy.starts()) == 1


def test_after_a_missing_sign_in_a_new_program_is_started(on, agy):
    tell(on, "error UNAUTHENTICATED (code 401): no")
    gone(agy.pids())
    wait(lambda: on._engine is None)
    tell(on, "hello")
    assert len(agy.starts()) == 2 and said(on)[-1] == ("agent", "Hello there.")


def test_a_request_that_fails_is_explained(on):
    tell(on, "fail RESOURCE_EXHAUSTED (code 429)")
    assert said(on)[1:] == [("problem", gemini.LIMIT)]


@pytest.mark.parametrize("how, told", [
    ("signedout", gemini.NOT_SIGNED_IN),
    ("nomodels", gemini.NO_MODELS),
    ("broken", "Gemini could not answer. no room at the inn"),
])
def test_a_session_that_does_not_open_is_explained_and_leaves_nothing(chat, agy, hub, how, told):
    agy.mode(new="hold")
    chat.turn_on()
    chat.send("hello")  # waits for the session, so the reason reaches this message
    wait(lambda: agy.asked("session/new"))
    (agy.notes / "mode.json").write_text(json.dumps({"new": how}), "utf-8")
    chat.new()  # the held one goes
    tell_when_it_fails(chat, agy)
    assert problems(chat) == [told] and agy.messages() == []
    gone(agy.pids())
    wait(lambda: homes() == [] and hub.agents.listeners == {})


def tell_when_it_fails(chat, agy):
    """The message is taken before the program answers, as long as the chat's lock is held."""
    with chat._lock:
        chat.send("hello")
    idle(chat)


def test_a_program_that_can_not_open_a_session_says_nothing_until_asked(chat, agy):
    agy.mode(new="nomodels")
    chat.turn_on()
    wait(lambda: agy.starts() and chat._engine is None)
    assert said(chat) == []


def test_silence_while_answering_calls_the_answer_off_and_says_so(on, agy, monkeypatch):
    tell(on, "hello")
    monkeypatch.setattr(gemini, "SILENCE", 0.4)
    tell(on, "silent")
    assert problems(on) == [gemini.SILENT] and agy.methods()[-1] == "session/cancel"
    tell(on, "again")
    assert said(on)[-1] == ("agent", "Hello there.") and len(agy.starts()) == 1


def test_a_silent_program_that_ignores_that_is_ended(on, agy, monkeypatch):
    tell(on, "hello")
    monkeypatch.setattr(gemini, "SILENCE", 0.4)
    monkeypatch.setattr(program, "PATIENCE", 0.3)
    tell(on, "silent deaf")
    assert problems(on) == [gemini.SILENT]
    gone(agy.pids())


def test_any_line_is_a_sign_of_life(on, agy, monkeypatch):
    tell(on, "hello")
    monkeypatch.setattr(gemini, "SILENCE", 1.0)
    tell(on, "thinks 20")  # two seconds without a word of the answer
    assert problems(on) == [] and said(on)[-1] == ("agent", "Done.") and "session/cancel" not in agy.methods()


def test_a_program_that_crashes_is_said_and_the_next_message_starts_anew(on, agy, caplog):
    caplog.set_level(logging.WARNING)
    tell(on, "crash boom")
    assert said(on)[1:] == [("agent", "Half an ans"), ("problem", gemini.ENDED)]
    assert "boom" in caplog.text
    tell(on, "hello")
    assert len(agy.starts()) == 2 and ("did", "Gemini was started again. It does not know what was said above.") in said(on)


# stop
def answering(chat, text):
    chat.send(text)
    wait(lambda: len(chat.messages()) > 1 and chat.messages()[-1].who == "agent")


@pytest.mark.parametrize("how", ["slow", "trailing"])
def test_stop_cancels_the_answer_and_keeps_what_was_said(on, agy, how):
    answering(on, how)
    wait(lambda: on.messages()[-1].text == "So far")
    on.stop()
    idle(on)
    assert agy.asked("session/cancel") == [{"sessionId": "s1"}]
    assert said(on)[1:] == [("agent", "So far")]
    tell(on, "hello")
    assert said(on)[-1] == ("agent", "Hello there.") and len(agy.starts()) == 1


def test_a_program_that_does_not_stop_is_ended_without_a_problem(on, agy, monkeypatch):
    monkeypatch.setattr(program, "PATIENCE", 0.3)
    answering(on, "deaf")
    on.stop()
    idle(on)
    gone(agy.pids())
    assert problems(on) == []


# the folder of one chat
def test_every_chat_has_a_fresh_folder_that_goes_with_its_program(on, agy):
    tell(on, "hello")
    [first] = homes()
    on.new()
    tell(on, "hello")
    wait(lambda: not first.exists())
    [second] = homes()
    assert second != first and Path(after(agy.starts()[1]["argv"], "--gemini-dir")).name == second.name


def test_closing_waits_until_the_program_its_child_and_the_folder_are_gone(on, agy):
    tell(on, "linger")
    assert len(agy.pids()) == 2 and all(alive(pid) for pid in agy.pids())
    on.close()
    assert not any(alive(pid) for pid in agy.pids()) and homes() == []


def test_what_a_crash_left_behind_is_removed():
    folder = config.data_dir() / "gemini-chat"
    (folder / "old" / "antigravity-cli").mkdir(parents=True)
    (folder / "old" / "antigravity-cli" / "conversation.db").write_text("what was said")
    (folder / "older").mkdir()
    (config.data_dir() / "keep.txt").write_text("mine")
    gemini.clean()
    assert homes() == [] and (config.data_dir() / "keep.txt").read_text() == "mine"


def test_cleaning_without_a_folder_does_nothing():
    gemini.clean()


# finding agy; nothing found is run
@pytest.fixture
def pc(monkeypatch, tmp_path):
    """A local application folder and a folder the app was started in, both empty, and an empty PATH."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("PATH", "")
    (tmp_path / "started").mkdir()
    monkeypatch.chdir(tmp_path / "started")
    return tmp_path


def plant(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("")
    return str(path)


def test_agy_is_looked_for_in_its_usual_place_before_the_path(pc, monkeypatch):
    assert gemini.find() is None
    on_path = plant(pc / "tools" / "agy.exe")
    monkeypatch.setenv("PATH", str(pc / "tools"))
    assert gemini.find() == on_path
    usual = plant(pc / "local" / "agy" / "bin" / "agy.exe")
    assert gemini.find() == usual


def test_agy_is_not_taken_from_the_folder_the_app_was_started_in(pc, monkeypatch):
    plant(pc / "started" / "agy.exe")
    plant(pc / "started" / "agy" / "bin" / "agy.exe")
    monkeypatch.setenv("PATH", ".")
    monkeypatch.delenv("LOCALAPPDATA")
    assert gemini.find() is None


@pytest.mark.parametrize("parts", [
    ["\n⚠ Two of these are private."], ["\n⚠ Careful: this quota video is long."],
    ["\n⚠ Two of these are private.", " The rest are in the list Cooking."], ["Here.", "\n⚠ Careful: it is long.", " Enjoy."],
])
def test_an_answer_that_begins_a_part_with_a_warning_sign_loses_nothing(on, parts):
    tell(on, raw(*map(chunk, parts)))
    assert said(on)[1:] == [("agent", "".join(parts).strip())]


def test_a_warning_followed_by_a_tool_call_is_part_of_the_answer(on):
    tell(on, raw(chunk("\n⚠ One is private."), tool("call_mcp_tool", "completed"), chunk("Done.")))
    assert [text for who, text in said(on)[1:] if who != "agent"] == []
    assert "One is private." in " ".join(text for _, text in said(on)[1:])


@pytest.mark.parametrize("fails, left", [(5, False), (19, False), (20, True)])
def test_a_folder_windows_still_holds_is_tried_again(monkeypatch, caplog, fails, left):
    folder = config.data_dir() / "gemini-chat" / "old"
    folder.mkdir(parents=True)
    real, tries = shutil.rmtree, []

    def held(path, **more):
        tries.append(path)
        if len(tries) > fails:
            real(path, **more)

    monkeypatch.setattr(gemini.shutil, "rmtree", held)
    monkeypatch.setattr(gemini.time, "sleep", lambda seconds: None)
    gemini.clean()
    assert folder.exists() is left and ("could not be removed" in caplog.text) is left


def test_a_program_that_can_not_be_run_leaves_no_folder(hub, tmp_path):
    broken = tmp_path / "broken.exe"
    broken.write_bytes(b"MZ not a program")
    with pytest.raises(OSError):
        gemini.Gemini(str(broken), "key", lambda *args: None, lambda *args: None, lambda *args: None)
    assert list((config.data_dir() / "gemini-chat").glob("*")) == []
