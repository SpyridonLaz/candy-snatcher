"""A stand-in for Gemini's program (agy acp) that speaks the same lines on stdin and stdout. The real one costs the user's plan.

The first word of the user's message says what it does. mode.json, in the folder named by CANDY_STANDIN, says how it
opens a session. It notes in that folder how it was started, what it found in its settings folder and every line it got."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

NOTES = Path(os.environ["CANDY_STANDIN"])
MODELS = ["gemini-4-hydrogen-low", "gemini-4-carbon-low"]


def note(name, data):
    with (NOTES / f"{name}.jsonl").open("a", encoding="utf-8") as file:
        file.write(json.dumps(data) + "\n")


def emit(*messages):
    sys.stdout.write("".join((one if isinstance(one, str) else json.dumps(one)) + "\n" for one in messages))
    sys.stdout.flush()


def reply(number, result=None, error=None):
    emit({"jsonrpc": "2.0", "id": number, **({"error": error} if error else {"result": result})})


def update(**what):
    return {"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": "s1", "update": what}}


def chunk(words):
    return update(sessionUpdate="agent_message_chunk", content={"type": "text", "text": words})


def ended(number, why="end_turn", answered=True):
    """An answer has "usage"; the end of a turn that only told a problem of its own has none."""
    reply(number, {"stopReason": why, **({"usage": {"inputTokens": 1}} if answered else {})})


def main():
    sys.stdin.reconfigure(encoding="utf-8")
    path = NOTES / "mode.json"
    mode = json.loads(path.read_text("utf-8")) if path.is_file() else {}
    home = Path(sys.argv[sys.argv.index("--gemini-dir") + 1])
    found = {one.relative_to(home).as_posix(): one.read_text("utf-8") for one in home.rglob("*") if one.is_file() and one.name != "errors.txt"}
    note("gemini_starts", {"pid": os.getpid(), "argv": sys.argv[1:], "env": dict(os.environ), "cwd": os.getcwd(), "files": found,
                           "in_room": [one.name for one in Path.cwd().iterdir()]})
    models = mode.get("models", MODELS)
    pending, deaf, trailing, linger, question = None, False, False, False, None
    for line in sys.stdin:
        message = json.loads(line)
        note("gemini_lines", {"pid": os.getpid(), "message": message})
        method, number = message.get("method"), message.get("id")
        if method is None:  # the answer to what was asked of the window
            if question is not None:
                emit(chunk("Asked."))
                ended(question)
                question = None
        elif method == "initialize":
            reply(number, {"protocolVersion": 1, "agentCapabilities": {}, "authMethods": []})
        elif method == "session/new":
            how = mode.get("new", "")
            while how == "hold" and not (NOTES / "go").is_file():
                time.sleep(0.01)
            if how == "signedout":
                reply(number, error={"code": -32000, "message": "Authentication required"})
            elif how == "broken":
                reply(number, error={"code": -32603, "message": "no room\n  at the inn"})
            elif how == "nomodels":
                reply(number, {"sessionId": "s1"})
            else:
                reply(number, {"sessionId": "s1", "models": {"availableModels": [{"modelId": one, "name": one} for one in models]}})
        elif method == "session/set_model":
            if mode.get("refuses_model"):
                reply(number, error={"code": -32602, "message": "Invalid params"})
            else:
                reply(number, None)
        elif method == "session/cancel":
            if pending is not None and not deaf:
                if trailing:  # what was already on its way
                    emit(chunk(" and more"))
                ended(pending, "cancelled")
                pending = None
        elif method == "session/prompt":
            command, _, rest = message["params"]["prompt"][-1]["text"].partition(" ")
            if command in ("slow", "trailing"):
                trailing, pending = command == "trailing", number
                emit(chunk("So "), chunk("far"))
            elif command == "deaf":
                deaf, pending = True, number
                emit(chunk("Still"))
            elif command == "silent":
                deaf, pending = rest == "deaf", number
            elif command == "thinks":  # no words for a while, but signs of life
                for _ in range(int(rest)):
                    time.sleep(0.1)
                    emit(update(sessionUpdate="agent_thought_chunk", content={"type": "text", "text": "hm"}))
                emit(chunk("Done."))
                ended(number)
            elif command == "error":  # its own problems come as if the model said them
                emit(chunk(f"\n⚠ {rest}\n"))
                ended(number, answered=False)
            elif command == "error_and_nothing_more":
                emit(chunk(f"\n⚠ {rest}\n"))
                pending = number
            elif command == "fail":
                reply(number, error={"code": -32603, "message": rest})
            elif command == "crash":
                emit(chunk("Half an ans"))
                print(f"stand-in: {rest}", file=sys.stderr, flush=True)
                os._exit(3)
            elif command == "ask":
                question = number
                emit({"jsonrpc": "2.0", "id": 900, **json.loads(rest)})
            elif command == "raw":
                emit(*json.loads(rest))
                ended(number)
            else:
                if command == "linger":  # a child of its own, and it stays when its input closes
                    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)"],
                                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                             creationflags=subprocess.CREATE_NO_WINDOW)
                    note("gemini_children", {"pid": child.pid})
                    linger = True
                emit(chunk("Hello "), chunk("there."))
                ended(number)
    if linger or deaf:
        time.sleep(300)


main()
