"""What the tests of AI agents share: a hub on the temporary library, two agents and a window that only notes."""

import json

from candy_hub.access import Access
from candy_hub.service import Hub
from helpers import FakeDownload, make_worker

ONE = {"id": 1, "name": "Claude Code"}
TWO = {"id": 2, "name": "Codex"}


class NotingWindow:
    def __init__(self):
        self.presented, self.played = [], []

    def present(self, view):
        self.presented.append(view)

    def play(self, item_id):
        self.played.append(item_id)


def make_hub(library):
    return Hub(library, make_worker(library, FakeDownload()), Access(library))


def failed(library, site_id, title="", reason="It is private"):
    """A failed download. Items queued before it must not exist."""
    library.add_item("facebook", str(site_id), f"https://www.facebook.com/watch/?v={site_id}", title or f"Video {site_id}", True)
    item = library.take_next()
    assert item["site_id"] == str(site_id)
    library.fail(item["id"], reason)
    return item["id"]


def statuses(library, ids):
    return [("skipped" if library.item(one)["skipped"] else library.item(one)["status"]) for one in ids]


def text_of(value):
    return json.dumps(value, ensure_ascii=False)
