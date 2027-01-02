"""The Instagram Saved part of the window, and the orders it sends to the browser."""

import json

import pytest

from candy_hub import instagram
from conftest import pump
from test_app_browser import FakeLink, bridge_with, go, make_hub
from test_app_qml import items, ready, run, settle, warnings, window  # noqa: F401  (fixtures)

pytestmark = pytest.mark.usefixtures("free_space")


class Orders(FakeLink):
    def send(self, command, **more):
        self.sent.append((command, more))
        return bool(self.here)


@pytest.mark.parametrize("what", ["check", "import", "pictures"])
def test_an_instagram_order_goes_as_a_site_order(library, what):
    link = Orders([1])
    make_hub(library, link).tell_browser(what, "instagram")
    assert link.sent == [("site", {"site": "instagram", "what": what})]


def test_a_facebook_order_is_sent_as_before(library):
    link = Orders([1])
    make_hub(library, link).tell_browser("import")
    assert link.sent == [("import", {})]


def test_an_instagram_order_says_when_no_browser_is_connected(library):
    with pytest.raises(ValueError, match="not connected"):
        make_hub(library, Orders()).tell_browser("check", "instagram")


def test_bridge_takes_a_site_and_refuses_an_unknown_one(qapp, library):
    link = Orders([1])
    bridge, _ = bridge_with(qapp, library, link)
    bridge.tellBrowser("check", "youtube")
    bridge.tellBrowser("login", "instagram")
    bridge.tellBrowser("check", "instagram")
    assert link.sent == [("site", {"site": "instagram", "what": "check"})]


def test_state_counts_waiting_posts_and_carries_the_instagram_report(library):
    library.add_item("instagram", "AAAAAAAA1", instagram.video_url("AAAAAAAA1"), "p", False)
    library.set("report_instagram", '{"kind": "check", "text": "ig", "at": 1}')
    state = make_hub(library).state()
    assert (state["instagram_posts"], state["instagram_report"]["text"], state["report"]) == (1, "ig", None)


def screen(qapp, window, library, *, here=True, facebook="", report="", posts=0):
    client = library.add_client("Chrome", "made-up-hash")
    for key, text in (("report", facebook), ("report_instagram", report)):
        if text:
            library.set(key, json.dumps({"kind": "import", "text": text, "at": 1}))
    for n in range(posts):
        library.add_item("instagram", f"POSTCODE{n}", instagram.video_url(f"POSTCODE{n}"), "p", False)
    desktop = window()
    desktop.hub.link.connected = lambda: [client] if here else []
    sent = []
    desktop.hub.link.send = lambda command, **more: sent.append((command, more)) or True
    pump(qapp, lambda: desktop.bridge.look() or [c["here"] for c in desktop.bridge._state.get("clients", [])] == [here])
    ready(qapp, desktop, 0)
    go(qapp, desktop, "downloads")
    return desktop, sent


def buttons_of(desktop, title):
    """The visible buttons of one section, by their text."""
    [section] = [s for s in items(desktop.window.contentItem(), "Section") if str(s.property("title")).startswith(title)]
    return {b.property("text"): b for b in items(section, "Press") if b.isVisible()}


def test_the_instagram_section_sends_its_orders(qapp, window, warnings, library):
    desktop, sent = screen(qapp, window, library, posts=2)
    found = buttons_of(desktop, "Instagram Saved")
    assert sorted(found) == ["Check now", "Import everything", "Save posts (2)"]
    for name in ("Check now", "Import everything", "Save posts (2)"):
        assert found[name].isEnabled()
        found[name].clicked.emit()
    pump(qapp, lambda: len(sent) == 3)
    assert sorted(more["what"] for _, more in sent) == ["check", "import", "pictures"]
    assert {(command, more["site"]) for command, more in sent} == {("site", "instagram")}
    assert warnings == []


def test_the_instagram_buttons_wait_for_the_browser(qapp, window, warnings, library):
    desktop, _ = screen(qapp, window, library, here=False)
    found = buttons_of(desktop, "Instagram Saved")
    assert sorted(found) == ["Check now", "Import everything"]
    assert not any(button.isEnabled() for button in found.values())
    assert warnings == []


@pytest.mark.parametrize("report", [
    "Import starting. Keep the Instagram tab that opens in view.", "Reading all saved items.", "Saving posts: 1 of 3 posts.",
])
def test_a_running_instagram_job_offers_stop_and_holds_facebook(qapp, window, warnings, library, report):
    desktop, sent = screen(qapp, window, library, report=report, posts=1)
    assert list(buttons_of(desktop, "Instagram Saved")) == ["Stop"]
    assert [b.isEnabled() for b in buttons_of(desktop, "Facebook Saved").values()] == [False, False]
    buttons_of(desktop, "Instagram Saved")["Stop"].clicked.emit()
    pump(qapp, lambda: sent == [("stop", {})])
    assert warnings == []


def test_a_running_facebook_import_holds_the_instagram_buttons(qapp, window, warnings, library):
    desktop, _ = screen(qapp, window, library, facebook="Reading all saved items.")
    assert [b.isEnabled() for b in buttons_of(desktop, "Instagram Saved").values()] == [False, False]
    assert list(buttons_of(desktop, "Facebook Saved")) == ["Stop"]
    assert warnings == []
