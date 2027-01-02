"""A stand-in for Claude Code that speaks the same lines on stdin and stdout. The real one costs the user's plan.

The first word of the user's message says what it does. It notes how it was started and every line it got in
the folder named by CANDY_STANDIN."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

NOTES = Path(os.environ["CANDY_STANDIN"])
OURS = ["mcp__candy-snatcher__overview", "mcp__candy-snatcher__search_library"]


def note(name, data):
    with (NOTES / f"{name}.jsonl").open("a", encoding="utf-8") as file:
        file.write(json.dumps(data) + "\n")


def emit(*events):
    sys.stdout.write("".join(json.dumps(event) + "\n" for event in events))
    sys.stdout.flush()


def init(tools=OURS):
    return {"type": "system", "subtype": "init", "tools": tools}


def block():
    return {"type": "stream_event", "event": {"type": "content_block_start", "content_block": {"type": "text", "text": ""}}}


def delta(words):
    return {"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": words}}}


def result(error=False, text=""):
    return {"type": "result", "subtype": "error_during_execution" if error else "success", "is_error": error, "result": text}


def main():
    sys.stdin.reconfigure(encoding="utf-8")
    note("starts", {"pid": os.getpid(), "argv": sys.argv[1:], "env": dict(os.environ), "cwd": os.getcwd()})
    first, deaf, linger, trailing = True, False, False, False
    pending = False  # an answer is begun and has no result yet
    for line in sys.stdin:
        message = json.loads(line)
        note("lines", {"pid": os.getpid(), "message": message})
        if message["type"] == "control_request":
            if not deaf:  # like the real one: a stop when nothing is being answered is only acknowledged
                emit({"type": "control_response", "response": {"subtype": "success", "request_id": message["request_id"]}})
                if pending:
                    if trailing:  # what was already on its way
                        emit(delta(" and more"))
                    emit(result(True))
                    pending = False
            continue
        command, _, rest = message["message"]["content"][-1]["text"].partition(" ")
        if command == "foreign":  # everything at once: nothing after the first line may count
            emit(init(OURS + ["Bash"]), block(), delta("I ran a command."), result())
            continue
        if command == "notools":
            emit(init([]), block(), delta("I have no tools."), result())
            continue
        if first:
            emit(init())
            first = False
        pending = command in ("slow", "trailing", "deaf", "offline", "overloaded")
        if command in ("slow", "trailing"):
            trailing = command == "trailing"
            emit(block(), delta("So "), delta("far"))
        elif command == "deaf":
            deaf = True
            emit(block(), delta("Still"))
        elif command == "auth":
            text = "Not logged in · Please run /login"
            emit({"type": "assistant", "error": "authentication_failed", "message": {"content": [{"type": "text", "text": text}]}}, result(True, text))
        elif command in ("offline", "overloaded", "retrying"):
            deaf = command == "offline" and rest == "deaf"
            attempts = 3 if command == "retrying" else 5
            for attempt in range(1, attempts + 1):
                emit({"type": "system", "subtype": "api_retry", "attempt": attempt, "error_status": 529 if command == "overloaded" else None})
            if command == "retrying":
                emit(block(), delta("Back again."), result())
        elif command == "limit":
            emit({"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": float(rest) if rest else None}},
                 {"type": "assistant", "error": "rate_limit", "message": {"content": [{"type": "text", "text": "Limit reached"}]}},
                 result(True, "Limit reached"))
        elif command == "fail":
            emit(result(True, rest))
        elif command == "crash":
            emit(block(), delta("Half an ans"))
            print(f"stand-in: {rest}", file=sys.stderr, flush=True)
            os._exit(3)
        elif command == "raw":
            emit(*json.loads(rest))
        else:
            if command == "linger":  # a child of its own, and it stays when its input closes
                child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)"],
                                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                         creationflags=subprocess.CREATE_NO_WINDOW)
                note("children", {"pid": child.pid})
                linger = True
            emit(block(), delta("Hello "), delta("there."), {"type": "assistant", "message": {"content": [{"type": "text", "text": "Hello there."}]}}, result())
            if command == "stall":  # reads nothing any more
                time.sleep(300)
    if linger or deaf:
        time.sleep(300)


main()
