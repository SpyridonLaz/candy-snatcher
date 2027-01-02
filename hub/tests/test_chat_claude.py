"""Running Claude Code (agent/claude.py) for real, as a process, with a stand-in in its place."""

import json
import logging
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from candy_hub import config
from candy_hub.agent import claude, program
from candy_hub.agent.chat import Chat
from candy_hub.web import create_app
from agent_helpers import make_hub
from chat_helpers import StandIn, alive, kill, standin, wait  # noqa: F401 (fixture)

pytestmark = [pytest.mark.usefixtures("free_space"), pytest.mark.skipif(sys.platform != "win32", reason="the app is for Windows")]


@pytest.fixture
def hub(library, monkeypatch):
    monkeypatch.setattr(config, "find_ffmpeg", lambda: None)
    monkeypatch.setattr(config, "PORT", 8765)
    return make_hub(library)


@pytest.fixture
def chat(hub, standin):
    hub.chat = Chat(hub, find=lambda: standin.program)
    hub.chat.turn_on()
    yield hub.chat
    for pid in standin.pids():  # first, so that a program that does not read can not block close()
        if alive(pid):
            kill(pid)
    hub.chat.close()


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


def test_an_answer_arrives_through_the_program(chat, standin):
    tell(chat, "hello Ünï 🍬")
    assert said(chat) == [("you", "hello Ünï 🍬"), ("agent", "Hello there.")]
    assert standin.messages() == [["hello Ünï 🍬"]] and len(standin.starts()) == 1


def test_the_next_message_goes_to_the_same_program(chat, standin):
    tell(chat, "hello")
    tell(chat, "again")
    assert len(standin.starts()) == 1 and len(standin.messages()) == 2


# the key and the limits
def test_the_program_is_started_with_nothing_but_candy_snatchers_tools(chat, standin):
    tell(chat, "hello")
    argv = standin.starts()[0]["argv"]

    def after(name):
        return argv[argv.index(name) + 1]

    assert after("--tools") == "" and after("--setting-sources") == "" and after("--permission-mode") == "dontAsk"
    assert after("--allowedTools") == "mcp__candy-snatcher__*"
    assert {"--strict-mcp-config", "--disable-slash-commands", "--no-chrome", "--no-session-persistence"} <= set(argv)
    assert not any("dangerously" in one for one in argv)
    room = Path(standin.starts()[0]["cwd"])
    assert room == (config.data_dir() / "claude-chat" / "empty").resolve() and list(room.iterdir()) == []
    assert after("--system-prompt-file") == os.path.join("..", "prompt.txt") and after("--mcp-config") == os.path.join("..", "tools.json")
    assert (room / after("--system-prompt-file")).read_text("utf-8") == claude.PROMPT
    server = json.loads((room / after("--mcp-config")).read_text("utf-8"))["mcpServers"]
    assert server == {"candy-snatcher": {"type": "http", "url": "http://127.0.0.1:8765/mcp", "headers": {"Authorization": "Bearer ${CANDY_KEY}"}}}


def test_the_data_folder_may_have_any_name_and_is_not_on_the_command_line(hub, standin, tmp_path, monkeypatch):
    monkeypatch.setenv("CANDY_HOME", str(tmp_path / "A&B^C%PATH%"))  # cmd.exe would cut or change these
    chat = Chat(hub, find=lambda: standin.program)
    chat.turn_on()
    try:
        tell(chat, "hello")
        assert said(chat)[-1] == ("agent", "Hello there.")
        start = standin.starts()[0]
        assert not any("A&B" in one or os.path.isabs(one) for one in start["argv"])
        argv = start["argv"]
        assert (Path(start["cwd"]) / argv[argv.index("--system-prompt-file") + 1]).read_text("utf-8") == claude.PROMPT
    finally:
        chat.close()


def test_the_key_is_only_in_the_environment(chat, standin, hub):
    tell(chat, "hello")
    start = standin.starts()[0]
    key = start["env"]["CANDY_KEY"]
    assert len(key) > 30 and hub.access.agent_of(type("R", (), {"headers": {"authorization": f"Bearer {key}"}}))["name"] == "Claude"
    assert not any(key in one for one in start["argv"])
    for path in config.data_dir().rglob("*"):
        if path.is_file():
            assert key.encode() not in path.read_bytes(), path


def test_no_api_key_or_setting_of_another_claude_passes(monkeypatch, hub, standin):
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "CLAUDECODE", "CLAUDE_CODE_USE_BEDROCK",
                 "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_OAUTH_TOKEN"):
        monkeypatch.setenv(name, "secret")
    switches = {f"CLAUDE_CODE_DISABLE_{name}" for name in ("ENVIRONMENT_INFO", "CLAUDE_MDS", "AUTO_MEMORY", "NONESSENTIAL_TRAFFIC")}
    for name in switches:
        monkeypatch.setenv(name, "0")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "C:\\elsewhere")
    monkeypatch.setenv("CLAUDE_CODE_GIT_BASH_PATH", "C:\\bash.exe")
    chat = Chat(hub, find=lambda: standin.program)
    chat.turn_on()
    try:
        tell(chat, "hello")
        env = standin.starts()[0]["env"]
        kept = {name.upper() for name in env if name.upper().startswith(("CLAUDE", "ANTHROPIC"))}
        assert kept == {"CLAUDE_CONFIG_DIR", "CLAUDE_CODE_GIT_BASH_PATH", "CLAUDE_CODE_OAUTH_TOKEN"} | switches
        assert {env[name] for name in switches} == {"1"} and env["CLAUDE_CODE_OAUTH_TOKEN"] == "secret"
    finally:
        chat.close()


@pytest.mark.parametrize("ending", ["new", "turn_off", "close"])
def test_the_key_the_program_got_stops_working_over_http(chat, standin, hub, library, ending):
    tell(chat, "hello")
    headers = {"authorization": f"Bearer {standin.starts()[0]['env']['CANDY_KEY']}", "accept": "application/json, text/event-stream"}
    call = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "overview", "arguments": {}}}
    app = create_app(hub.library, hub.worker, hub.access, link=hub.link, agents=hub.agents)
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        assert client.post("/mcp", json=call, headers=headers).status_code == 200
        assert said(chat)[-1] == ("did", "Looked at the overview")
        getattr(chat, ending)()
        assert client.post("/mcp", json=call, headers=headers).status_code == 401


@pytest.mark.parametrize("word, problem", [("foreign", claude.NOT_LIMITED), ("notools", claude.NO_TOOLS)])
def test_the_wrong_tools_stop_the_program_before_anything_else(chat, standin, word, problem):
    chat.send(word)
    wait(lambda: problems(chat) and chat._engine is None)
    gone(standin.pids())
    time.sleep(0.2)
    assert said(chat) == [("you", word), ("problem", problem)] and not chat.state()["busy"]


def test_tools_that_appear_in_a_later_answer_stop_the_program(chat, standin):
    tell(chat, "hello")
    later = [{"type": "system", "subtype": "init", "tools": ["mcp__candy-snatcher__overview", "Bash"]},
             {"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "I ran a command."}}},
             {"type": "result"}]
    chat.send(f"raw {json.dumps(later)}")
    wait(lambda: problems(chat) and chat._engine is None)
    gone(standin.pids())
    assert problems(chat) == [claude.NOT_LIMITED] and ("agent", "I ran a command.") not in said(chat)


# problems in words
def test_no_sign_in_is_said_and_the_next_message_starts_a_fresh_program(chat, standin):
    chat.send("auth")
    wait(lambda: chat._engine is None)
    assert problems(chat) == [claude.NOT_SIGNED_IN] and not chat.state()["busy"]
    gone(standin.pids())
    tell(chat, "hello")
    assert len(standin.starts()) == 2 and problems(chat) == [claude.NOT_SIGNED_IN]
    assert said(chat)[-1] == ("agent", "Hello there.")


def test_a_reached_limit_is_said_with_the_time(chat):
    when = time.time() + 3600
    tell(chat, f"limit {when}")
    text = time.strftime("It works again on %d %b at %H:%M.", time.localtime(when))
    assert problems(chat) == [f"You have used up what your Claude plan allows for now. {text}"]


def test_a_reached_limit_without_a_time_says_to_try_later(chat):
    tell(chat, "limit")
    assert problems(chat) == ["You have used up what your Claude plan allows for now. Try again later."]


def test_a_failure_after_the_limit_time_has_passed_is_not_called_the_limit(chat):
    tell(chat, f"limit {time.time() - 60}")
    tell(chat, "fail API Error: 500")
    assert problems(chat)[-1] == "Claude could not answer. API Error: 500"


def test_a_limit_of_an_earlier_answer_is_not_blamed_for_the_next_failure(chat):
    tell(chat, f"limit {time.time() + 3600}")
    tell(chat, "fail API Error: 500")
    assert problems(chat)[-1] == "Claude could not answer. API Error: 500"


def test_a_warning_about_the_limit_is_not_the_limit(chat):
    events = [{"type": "rate_limit_event", "rate_limit_info": {"status": "allowed_warning", "resetsAt": time.time() + 3600}},
              {"type": "result", "is_error": True, "result": "API Error: 500"}]
    tell(chat, f"raw {json.dumps(events)}")
    assert problems(chat) == ["Claude could not answer. API Error: 500"]


def test_another_failure_is_said_with_its_reason_cut_short(chat):
    tell(chat, "fail " + "x" * 1000)
    [problem] = problems(chat)
    assert problem.startswith("Claude could not answer. xxx") and len(problem) < 330


@pytest.mark.parametrize("word, problem", [("offline", claude.OFFLINE), ("overloaded", claude.BUSY)])
def test_after_four_retries_the_user_hears_about_it_and_the_program_is_interrupted(chat, standin, word, problem):
    tell(chat, word)
    assert problems(chat) == [problem] and len(standin.interrupts()) == 1 and len(standin.starts()) == 1
    tell(chat, "hello")
    assert said(chat)[-1] == ("agent", "Hello there.") and len(standin.starts()) == 1


def test_three_retries_are_not_mentioned(chat, standin):
    tell(chat, "retrying")
    assert problems(chat) == [] and standin.interrupts() == [] and said(chat)[-1] == ("agent", "Back again.")


def test_a_program_that_ignores_the_offline_interrupt_is_ended(chat, standin, monkeypatch):
    monkeypatch.setattr(program, "PATIENCE", 0.3)
    chat.send("offline deaf")
    wait(lambda: problems(chat))
    assert problems(chat) == [claude.OFFLINE]
    gone(standin.pids())


def test_an_unexpected_end_is_said_and_the_next_message_starts_anew(chat, standin):
    chat.send("crash")
    wait(lambda: chat._engine is None)
    assert said(chat) == [("you", "crash"), ("agent", "Half an ans"), ("problem", claude.ENDED)] and not chat.state()["busy"]
    tell(chat, "hello")
    assert len(standin.starts()) == 2
    assert said(chat)[-3:] == [("did", "Claude was started again. It does not know what was said above."), ("you", "hello"), ("agent", "Hello there.")]


def test_what_the_program_says_about_its_end_goes_to_the_log(chat, caplog):
    with caplog.at_level(logging.WARNING, logger=claude.__name__):
        chat.send("crash out of memory")
        wait(lambda: chat._engine is None)
    assert "stand-in: out of memory" in caplog.text


def test_lines_that_are_no_events_are_passed_over(chat):
    events = [5, None, "text", [], {"type": "unknown"}, {"type": "stream_event"}, {"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"partial_json": "{"}}},
              {"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Fine."}}}, {"type": "result"}]
    tell(chat, f"raw {json.dumps(events)}")
    assert said(chat)[1:] == [("agent", "Fine.")]


# stopping
def test_stop_keeps_the_words_so_far_and_shows_no_problem(chat, standin):
    chat.send("slow")
    wait(lambda: chat.state()["writing"] and said(chat)[-1] == ("agent", "So far"))
    chat.stop()
    idle(chat)
    assert said(chat) == [("you", "slow"), ("agent", "So far")] and len(standin.interrupts()) == 1
    tell(chat, "hello")
    assert len(standin.starts()) == 1 and said(chat)[-1] == ("agent", "Hello there.")


def test_words_that_arrive_after_stop_are_not_shown(chat):
    chat.send("trailing")
    wait(lambda: chat.state()["writing"] and said(chat)[-1] == ("agent", "So far"))
    chat.stop()
    idle(chat)
    assert said(chat) == [("you", "trailing"), ("agent", "So far")]


def test_a_program_that_does_not_stop_is_ended_without_a_problem(chat, standin, monkeypatch):
    monkeypatch.setattr(program, "PATIENCE", 0.3)
    chat.send("deaf")
    wait(lambda: chat.state()["writing"])
    chat.stop()
    idle(chat)
    gone(standin.pids())
    assert said(chat) == [("you", "deaf"), ("agent", "Still")]
    tell(chat, "hello")
    assert len(standin.starts()) == 2 and problems(chat) == []


def test_the_forced_stop_never_hits_a_later_answer(chat, standin, monkeypatch):
    monkeypatch.setattr(program, "PATIENCE", 0.5)
    chat.send("slow")
    wait(lambda: chat.state()["writing"])
    chat.stop()
    idle(chat)
    chat.send("slow")
    time.sleep(1.0)  # past the patience of the first stop
    assert chat.state()["busy"] and all(alive(pid) for pid in standin.pids()) and len(standin.starts()) == 1


# the processes
def lingering(chat, standin):
    """A program with a child of its own, which stays when its input closes."""
    tell(chat, "linger")
    pids = standin.pids()
    assert len(pids) == 2 and all(alive(pid) for pid in pids)
    return pids


@pytest.mark.parametrize("ending", ["close", "new", "turn_off"])
def test_the_program_and_its_child_are_gone_after_the_end(chat, standin, ending):
    pids = lingering(chat, standin)
    getattr(chat, ending)()
    gone(pids)


def test_no_thread_keeps_waiting_to_write_to_an_ended_program(chat):
    def writers():
        return {thread for thread in threading.enumerate() if thread.name == "to-claude" and thread.is_alive()}

    before = writers()
    chat.new()  # the one the fixture started
    wait(lambda: not writers() & before)
    tell(chat, "hello")
    [writer] = writers() - before
    chat.new()
    writer.join(5)
    assert not writer.is_alive()


def test_the_program_and_its_child_are_gone_when_the_hub_is_killed(standin, tmp_path):
    script = tmp_path / "a_hub.py"
    script.write_text(
        "import sys, time\n"
        "from candy_hub.agent import claude\n"
        "program = claude.Claude(sys.argv[1], 'key', lambda *a: None, lambda *a: None, lambda *a: None)\n"
        "program.send(['linger'])\n"
        "time.sleep(300)\n", "utf-8")
    env = os.environ | {"PYTHONPATH": os.pathsep.join([str(Path(claude.__file__).parents[2]), os.environ.get("PYTHONPATH", "")])}
    hub = subprocess.Popen([sys.executable, str(script), standin.program], env=env, creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        wait(lambda: len(standin.pids()) == 2, 20)
        pids = standin.pids()
        assert all(alive(pid) for pid in pids)
        # the venv's python.exe only starts the real one: end what runs the hub's code
        import win32com.client

        query = f"SELECT ProcessId FROM Win32_Process WHERE ParentProcessId = {hub.pid} AND Name = 'python.exe'"
        real = [one.ProcessId for one in win32com.client.GetObject("winmgmts:").ExecQuery(query)]
        for pid in real:
            kill(pid)
        hub.kill()
        hub.wait(10)
        gone(pids)
    finally:
        hub.kill()


# nothing waits for the program
def within(seconds, work):
    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(seconds)
    return not thread.is_alive()


@pytest.fixture
def stalled(chat, standin):
    """The program reads no more, and a long message is on its way to it."""
    tell(chat, "stall")
    sender = threading.Thread(target=chat.send, args=("é" * 10_000,), daemon=True)
    sender.start()
    time.sleep(0.5)
    yield chat
    for pid in standin.pids():
        kill(pid)
    sender.join(10)


def test_the_window_can_read_the_chat_while_the_program_does_not_read(stalled):
    assert within(2, lambda: (stalled.state(), stalled.messages()))


@pytest.mark.parametrize("what", ["stop", "new", "close"])
def test_the_user_can_end_a_program_that_does_not_read(stalled, what):
    assert within(2, getattr(stalled, what))


# finding Claude Code; nothing found is run
@pytest.fixture
def pc(monkeypatch, tmp_path):
    """A home folder, a npm folder and a folder the app was started in, all empty, and an empty PATH."""
    monkeypatch.setattr(claude.Path, "home", classmethod(lambda cls: tmp_path / "me"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "data"))
    monkeypatch.setenv("PATH", "")
    (tmp_path / "started").mkdir()
    monkeypatch.chdir(tmp_path / "started")
    return tmp_path


def plant(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("")
    return str(path)


def test_claude_code_is_looked_for_in_its_usual_places_before_the_path(pc, monkeypatch):
    assert claude.find() is None
    on_path = plant(pc / "tools" / "claude.exe")
    monkeypatch.setenv("PATH", str(pc / "tools"))
    assert claude.find() == on_path
    npm = plant(pc / "data" / "npm" / "claude.cmd")
    assert claude.find() == npm
    native = plant(pc / "me" / ".local" / "bin" / "claude.exe")
    assert claude.find() == native


def test_a_quoted_folder_on_the_path_works(pc, monkeypatch):
    found = plant(pc / "my tools" / "claude.cmd")
    monkeypatch.setenv("PATH", os.pathsep.join(["", '"', f'"{pc / "my tools"}"']))
    assert claude.find() == found


@pytest.mark.parametrize("entry", ["", ".", '"."', "bin", r".\bin", r"..\started", "{here}", "{here}\\", "{HERE}"])
def test_a_claude_in_the_folder_the_app_was_started_in_is_never_found(pc, monkeypatch, entry):
    here = pc / "started"
    for folder in (here, here / "bin"):
        plant(folder / "claude.exe")
        plant(folder / "claude.cmd")
    monkeypatch.setenv("PATH", entry.replace("{here}", str(here)).replace("{HERE}", str(here).upper()))
    assert claude.find() is None


def test_without_an_appdata_folder_none_is_made_up_beside_the_app(pc, monkeypatch):
    monkeypatch.delenv("APPDATA")
    plant(pc / "started" / "npm" / "claude.cmd")
    assert claude.find() is None
