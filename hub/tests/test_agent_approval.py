"""The limits of AI agents: what is free, what waits for Allow, and how a question is answered."""

import threading
import time
import types

import pytest

from agent_helpers import ONE, TWO, failed, make_hub, statuses
from candy_hub.agent import approval, tools
from helpers import add, finish

pytestmark = pytest.mark.usefixtures("free_space")


@pytest.fixture
def hub(library, clock):
    return make_hub(library)


@pytest.fixture
def agents(hub):
    return hub.agents


@pytest.fixture
def ticks(clock, monkeypatch):
    """The clock that is never set back, which the limits go by. Only the agent modules see it."""
    ticks = type(clock)(1000.0)
    fake = types.SimpleNamespace(monotonic=ticks, time=time.time, strftime=time.strftime, localtime=time.localtime)
    monkeypatch.setattr(approval, "time", fake)
    monkeypatch.setattr(tools, "time", fake)
    return ticks


def ask(agents, who, n, ids=None, title="Skip 1 item"):
    request, new = agents.requests.ask(who, title, [f"line {n}"], lambda: "ok", ids or [n])
    return request.id


def many_failed(library, count, start=10000):
    return [failed(library, start + n) for n in range(count)]


def test_ten_retries_are_done_without_asking(library, agents):
    ids = many_failed(library, 10)
    assert agents.retry(ONE, ids)["state"] == "done"
    assert statuses(library, ids) == ["queued"] * 10 and agents.requests.waiting() == []


def test_eleven_retries_wait_and_change_nothing_before_allow(library, agents):
    ids = many_failed(library, 11)
    answer = agents.retry(ONE, ids)
    assert answer["state"] == "waiting" and answer["request"]
    assert statuses(library, ids) == ["failed"] * 11
    [question] = agents.requests.waiting()
    assert question["agent"] == "Claude Code" and len(question["lines"]) == 11


def test_allow_does_the_work(library, agents):
    ids = many_failed(library, 11)
    request = agents.retry(ONE, ids)["request"]
    assert agents.answer(request, True) == "11 downloads waiting again."
    assert statuses(library, ids) == ["queued"] * 11
    assert agents.check(ONE, request) == {"state": "done", "message": "11 downloads waiting again."}


def test_no_changes_nothing(library, agents):
    ids = many_failed(library, 11)
    request = agents.retry(ONE, ids)["request"]
    assert agents.answer(request, False) == "Nothing was changed."
    assert statuses(library, ids) == ["failed"] * 11
    assert agents.check(ONE, request) == {"state": "refused"}


def test_single_calls_add_up_to_the_same_limit(library, agents):
    ids = many_failed(library, 12)
    answers = [agents.retry(ONE, [one])["state"] for one in ids]
    assert answers == ["done"] * 10 + ["waiting"] * 2
    assert statuses(library, ids) == ["queued"] * 10 + ["failed"] * 2


def test_the_same_item_again_and_again_uses_up_the_free_changes(library, agents):
    item = failed(library, 10000)
    answers = []
    for _ in range(11):
        answers.append(agents.retry(ONE, [item])["state"])
        if answers[-1] == "done":
            library.fail(item, "again")
    assert answers == ["done"] * 10 + ["waiting"]


def test_repeated_ids_in_one_call_count_as_one_item(library, agents):
    ids = many_failed(library, 10)
    assert agents.retry(ONE, ids * 3)["state"] == "done"


def test_all_agents_share_the_free_changes(library, agents):
    ids = many_failed(library, 11)
    assert agents.retry(ONE, ids[:6])["state"] == "done"
    assert agents.retry(TWO, ids[6:10])["state"] == "done"
    assert agents.retry(TWO, ids[10:])["state"] == "waiting"


def test_parallel_calls_cannot_get_past_the_limit(library, agents):
    ids = many_failed(library, 30)
    start, answers = threading.Barrier(30), []

    def call(item):
        start.wait(5)
        try:
            answers.append(agents.retry(ONE, [item])["state"])
        except ValueError:  # more than ten questions open
            answers.append("too many")

    threads = [threading.Thread(target=call, args=(item,)) for item in ids]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert len(answers) == 30 and answers.count("done") == 10
    assert statuses(library, ids).count("queued") == 10


def test_the_free_changes_come_back_after_an_hour(library, agents, ticks):
    ids = many_failed(library, 12)
    agents.retry(ONE, ids[:10])
    ticks.now += 3599
    assert agents.retry(ONE, ids[10:11])["state"] == "waiting"
    ticks.now += 1
    assert agents.retry(ONE, ids[11:])["state"] == "done"


def test_allowed_changes_leave_the_free_ones(library, agents):
    ids = many_failed(library, 21)
    agents.answer(agents.retry(ONE, ids[:11])["request"], True)
    assert agents.retry(ONE, ids[11:])["state"] == "done"


def test_bring_back_shares_the_limit_with_retry(library, agents):
    ids = many_failed(library, 11)
    for item in ids:
        library.skip(item)
    assert agents.bring_back(ONE, ids[:10])["state"] == "done"
    assert agents.bring_back(ONE, [ids[10]])["state"] == "waiting"
    assert statuses(library, ids)[10] == "skipped"


def test_skip_asks_even_for_one_item(library, agents):
    item = failed(library, 10000)
    assert agents.skip(ONE, [item])["state"] == "waiting"
    assert statuses(library, [item]) == ["failed"]


def test_an_allowed_skip_skips(library, agents):
    item = failed(library, 10000)
    agents.answer(agents.skip(ONE, [item])["request"], True)
    assert statuses(library, [item]) == ["skipped"]


def test_saved_videos_cannot_be_skipped(library, agents):
    item = finish(library, "11111")
    with pytest.raises(ValueError):
        agents.skip(ONE, [item])
    assert agents.requests.waiting() == []


@pytest.mark.parametrize("tool", ["retry", "skip", "bring_back"])
@pytest.mark.parametrize("ids", [[], [0], [-1], [999], [2**80]])
def test_ids_of_nothing_give_a_reason(agents, tool, ids):
    with pytest.raises(ValueError):
        getattr(agents, tool)(ONE, ids)


def test_a_request_is_answered_once(library, agents):
    request = agents.skip(ONE, [failed(library, 10000)])["request"]
    agents.answer(request, False)
    with pytest.raises(ValueError, match="no longer open"):
        agents.answer(request, True)
    assert agents.check(ONE, request) == {"state": "refused"}


def test_two_threads_allowing_one_request_do_the_work_once(agents):
    done, start, results = [], threading.Barrier(8), []
    request, _ = agents.requests.ask(ONE, "Do it", ["x"], lambda: done.append(1) or "ok")

    def allow():
        start.wait(5)
        results.append(agents.requests.answer(request.id, True))

    threads = [threading.Thread(target=allow) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    assert done == [1] and sum(one is not None for one in results) == 1


def test_a_question_expires_after_an_hour(library, agents, ticks):
    item = failed(library, 10000)
    request = agents.skip(ONE, [item])["request"]
    ticks.now += 3599
    assert len(agents.requests.waiting()) == 1
    ticks.now += 1
    assert agents.requests.waiting() == []
    with pytest.raises(ValueError):
        agents.answer(request, True)
    assert agents.check(ONE, request) == {"state": "expired"} and statuses(library, [item]) == ["failed"]


def test_at_most_five_questions_of_one_agent_are_open(library, agents):
    ids = many_failed(library, 6)
    for item in ids[:5]:
        agents.skip(ONE, [item])
    with pytest.raises(ValueError, match="Too many"):
        agents.skip(ONE, [ids[5]])
    assert len(agents.requests.waiting()) == 5


def test_one_agents_open_questions_do_not_keep_another_out(agents):
    for n in range(5):
        ask(agents, ONE, n)
    ask(agents, TWO, 5)
    assert len(agents.requests.waiting()) == 6


def test_an_open_question_asked_again_is_not_counted_against_the_limit(agents):
    made = [ask(agents, ONE, n) for n in range(5)]
    assert ask(agents, ONE, 0) == made[0]


def test_the_same_question_twice_is_one_request(library, agents):
    asked = []
    agents.on_request = lambda: asked.append(1)
    item = failed(library, 10000)
    assert agents.skip(ONE, [item])["request"] == agents.skip(ONE, [item])["request"]
    assert len(agents.requests.waiting()) == 1 and asked == [1]


def test_items_with_the_same_title_are_separate_questions(library, agents):
    first, second = failed(library, 10000, title="Reel"), failed(library, 10001, title="Reel")
    one = agents.skip(ONE, [first])["request"]
    other = agents.skip(ONE, [second])["request"]
    assert one != other
    agents.answer(other, True)
    assert statuses(library, [first, second]) == ["failed", "skipped"]


def test_only_the_asking_agent_can_check(library, agents):
    request = agents.skip(ONE, [failed(library, 10000)])["request"]
    with pytest.raises(ValueError):
        agents.check(TWO, request)


def test_an_item_downloaded_between_asking_and_allow_is_left_alone(library, agents):
    add(library, "11111")
    [item] = library.items("queued")
    request = agents.skip(ONE, [item["id"]])["request"]
    library.take_next()
    assert agents.answer(request, True) == "0 items skipped. They can be brought back."
    assert library.item(item["id"])["status"] == "downloading"


def test_items_already_retried_between_asking_and_allow_cause_no_error(library, agents):
    ids = many_failed(library, 11)
    request = agents.retry(ONE, ids)["request"]
    for item in ids:
        library.retry(item)
    agents.answer(request, True)
    assert agents.check(ONE, request)["state"] == "done"


def test_allowing_a_retry_leaves_what_the_user_skipped_meanwhile(library, agents):
    ids = many_failed(library, 11)
    request = agents.retry(ONE, ids)["request"]
    library.skip(ids[0])
    agents.answer(request, True)
    assert statuses(library, ids) == ["skipped"] + ["queued"] * 10


def test_work_that_crashes_says_nothing_about_why(agents):
    def work():
        raise RuntimeError(r"C:\Users\secret\thing")

    request, _ = agents.requests.ask(ONE, "Do it", ["x"], work)
    with pytest.raises(ValueError) as error:
        agents.answer(request.id, True)
    assert "secret" not in str(error.value)
    assert agents.check(ONE, request.id)["state"] == "failed"


def test_a_disconnected_agents_questions_cannot_be_allowed(library, hub, agents):
    hub.access.new_agent("Claude Code")
    item = failed(library, 10000)
    request = agents.skip(ONE, [item])["request"]
    agents.disconnect(ONE["id"])
    with pytest.raises(ValueError):
        agents.answer(request, True)
    assert statuses(library, [item]) == ["failed"] and library.agents() == []


def test_an_agent_connected_later_cannot_see_a_removed_agents_requests(library, hub, agents):
    hub.access.new_agent("Claude Code")
    [old] = library.agents()
    request = agents.skip(old, [failed(library, 10000)])["request"]
    agents.disconnect(old["id"])
    hub.access.new_agent("Codex")
    [new] = library.agents()
    with pytest.raises(ValueError):
        agents.check(new, request)


def test_an_agents_resume_does_not_end_a_hold(library, hub, agents, archive, clock, monkeypatch):
    monkeypatch.setattr("candy_hub.config.find_ffmpeg", lambda: "ffmpeg")
    hub.worker._hold_until, hub.worker._hold_reason = clock.now + 600, "The site asks us to slow down."
    agents.pause(ONE, True)
    assert agents.pause(ONE, False) == {"paused": False, "why_nothing_starts": "The site asks us to slow down."}
    assert hub.worker.waiting_reason()[0] == "hold"


def test_the_users_resume_still_ends_a_hold(hub, archive, clock, monkeypatch):
    monkeypatch.setattr("candy_hub.config.find_ffmpeg", lambda: "ffmpeg")
    hub.worker._hold_until, hub.worker._hold_reason = clock.now + 600, "Slow down."
    hub.worker.set_paused(False)
    assert hub.worker.waiting_reason() is None


@pytest.mark.parametrize("step", [-100_000, 100_000])
def test_setting_the_pcs_clock_neither_ends_questions_nor_frees_changes(library, agents, clock, step):
    ids = many_failed(library, 11)
    agents.retry(ONE, ids[:10])
    request = agents.skip(ONE, [ids[10]])["request"]
    clock.now += step
    assert agents.check(ONE, request) == {"state": "waiting"}
    assert agents.retry(ONE, ids[10:])["state"] == "waiting"


def test_the_same_question_is_not_asked_again_for_ten_minutes_after_a_no(agents, ticks):
    agents.answer(ask(agents, ONE, 1), False)
    ticks.now += 599
    with pytest.raises(ValueError, match="said no"):
        ask(agents, ONE, 1)
    assert agents.requests.waiting() == []
    ticks.now += 1
    ask(agents, ONE, 1)
    assert len(agents.requests.waiting()) == 1


def test_after_one_no_another_question_can_be_asked(agents, ticks):
    agents.answer(ask(agents, ONE, 1), False)
    ask(agents, ONE, 2)
    assert len(agents.requests.waiting()) == 1


def test_a_no_to_one_item_does_not_block_another_of_the_same_title(library, agents):
    first, second = failed(library, 10000, title="Reel"), failed(library, 10001, title="Reel")
    agents.answer(agents.skip(ONE, [first])["request"], False)
    assert agents.skip(ONE, [second])["state"] == "waiting"


def test_after_three_nos_no_question_is_asked_for_ten_minutes(agents, ticks):
    for n in range(3):
        agents.answer(ask(agents, ONE, n), False)
    ticks.now += 599
    with pytest.raises(ValueError, match="said no"):
        ask(agents, ONE, 99)
    ask(agents, TWO, 99)
    ticks.now += 1
    ask(agents, ONE, 99)
    assert len(agents.requests.waiting()) == 2


def test_a_disconnected_agents_running_call_cannot_ask_any_more(library, agents):
    item = failed(library, 10000)
    asked = []
    agents.on_request = lambda: asked.append(1)
    agents.disconnect(ONE["id"])
    with pytest.raises(ValueError, match="not connected"):
        agents.skip(ONE, [item])
    assert agents.requests.waiting() == [] and asked == []


def test_only_the_oldest_answered_questions_are_forgotten(agents):
    made = []
    for n in range(approval.KEPT + 2):
        made.append(ask(agents, ONE, n))
        agents.requests.answer(made[-1], True)
    assert agents.requests.find(ONE, made[0]) is None
    assert agents.requests.find(ONE, made[1]) is not None and agents.requests.find(ONE, made[-1]) is not None


def test_a_waiting_question_is_never_forgotten(agents, monkeypatch):
    monkeypatch.setattr(approval, "KEPT", 1)
    first = ask(agents, TWO, 0)
    for n in range(1, 6):
        agents.requests.answer(ask(agents, ONE, n), True)
    assert agents.requests.find(TWO, first).state == "waiting"


def test_calls_that_count_at_the_same_moment_cannot_both_take_the_free_changes(agents, monkeypatch):
    def slow_sum(numbers):
        total = sum(numbers)
        time.sleep(0.05)  # room for another thread to count before this one adds
        return total

    monkeypatch.setattr(tools, "sum", slow_sum, raising=False)
    start, got = threading.Barrier(5), []

    def take():
        start.wait(5)
        got.append(agents._may(3))

    threads = [threading.Thread(target=take) for _ in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    assert sorted(got) == [False, False, True, True, True]


def test_bringing_back_wakes_the_downloads(library, hub, agents, monkeypatch):
    item = failed(library, 10000)
    library.skip(item)
    woken = []
    monkeypatch.setattr(hub.worker, "wake", lambda: woken.append(library.item(item)["skipped"]))
    agents.bring_back(ONE, [item])
    assert woken == [0]
