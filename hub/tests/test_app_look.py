"""The Screening Room look where it changes what is shown or where: capitals, the header, tiles, the question card."""

import json

import pytest
from PySide6.QtCore import QPointF, QRectF

from conftest import pump
from helpers import finish
from test_app_agents import ask, card, show, shown
from test_app_photos import posts  # noqa: F401 (fixture)
from test_app_qml import (clip, filled, items, one, open_player, ready, run, settle, texts,  # noqa: F401 (fixtures)
                          warnings, window)

pytestmark = pytest.mark.usefixtures("free_space")

LONG = "W" * 60  # the longest an agent may send, in the widest letter


def header(desktop):
    return one(desktop, "Library").childItems()[0]


def title(desktop):
    return next(i for i in header(desktop).childItems() if isinstance(i.property("text"), str) and i.isVisible())


def box(item):
    return item.mapRectToScene(QRectF(0, 0, item.width(), item.height()))


def resize(qapp, desktop, width, height):
    desktop.window.resize(width, height)
    settle(qapp)
    assert (desktop.window.width(), desktop.window.height()) == (width, height)


# capitals
@pytest.mark.parametrize("words, drawn", [
    ("", ""),
    ("Videos / Reels", "VIDEOS / REELS"),
    ("Βίντεο", "ΒΙΝΤΕΟ"),
    ("Άλλα Ώρες", "ΑΛΛΑ ΩΡΕΣ"),
    ("Ταΐζω", "ΤΑΪΖΩ"),
    ("Café", "CAFÉ"),
    ("Καφές at the Café", "ΚΑΦΕΣ AT THE CAFÉ"),
    ("video.example 12 🍬", "VIDEO.EXAMPLE 12 🍬"),
])
def test_caps_drops_greek_accents_only(qapp, window, words, drawn):  # noqa: F811
    desktop = window(show=False)
    item = desktop.window.contentItem().childItems()[0]
    assert run(item, f"Theme.caps({json.dumps(words, ensure_ascii=False)})") == drawn


def test_caps_takes_a_number(qapp, window):  # noqa: F811
    desktop = window(show=False)
    assert run(desktop.window.contentItem().childItems()[0], "Theme.caps(12)") == "12"


@pytest.mark.parametrize("place, kind, name", [
    ("downloads", "Downloads", "Downloads"),
    ("settings", "Preferences", "Settings"),
    ("library", "Sidebar", "Candy Snatcher"),
])
def test_a_fixed_title_is_drawn_in_capitals_and_read_out_as_written(qapp, window, warnings, place, kind, name):  # noqa: F811
    desktop = window()
    ready(qapp, desktop, 0)
    run(one(desktop, "Sidebar"), f"window.go('{place}')")
    settle(qapp, 0.2)
    [found] = [i for i in texts(one(desktop, kind)) if i.property("text") == name.upper()]
    assert found.isVisible() and run(found, "Accessible.name") == name
    assert warnings == []


def test_an_agents_heading_is_drawn_in_capitals_and_read_out_as_written(qapp, window, warnings, filled):  # noqa: F811
    desktop = window()
    ready(qapp, desktop)
    show(qapp, desktop, [filled[0]], heading="Βίντεο από το Café")
    pump(qapp, lambda: shown(desktop) == [filled[0]])
    assert title(desktop).property("text") == "ΒΙΝΤΕΟ ΑΠΟ ΤΟ CAFÉ"
    assert run(title(desktop), "Accessible.name") == "Βίντεο από το Café"
    assert warnings == []


def test_an_empty_search_says_so_without_capitals(qapp, window, warnings, filled):  # noqa: F811
    desktop = window()
    ready(qapp, desktop)
    one(desktop, "SearchField").setProperty("text", "zzz")
    pump(qapp, lambda: desktop.lists["videos"].count == 0)
    settle(qapp)
    [empty] = [e for e in items(one(desktop, "Library"), "Empty") if e.isVisible()]
    assert "Nothing found for “zzz”" in [i.property("text") for i in texts(empty) if i.isVisible()]
    assert warnings == []


# the library's header
def outside(desktop):
    """What of the header sticks out of the window."""
    return [(i.metaObject().className(), i.property("text"), box(i).right()) for i in header(desktop).childItems()
            if i.isVisible() and (box(i).left() < 0 or box(i).right() > desktop.window.width())]


def sort_button(desktop):
    [found] = [i for i in header(desktop).childItems() if i.property("text") == "Newest saved"]
    return found


@pytest.mark.parametrize("width, height", [(820, 560), (1000, 700), (1100, 700), (1280, 820), (1920, 1080)])
def test_a_long_heading_leaves_the_sort_button_and_slider_in_the_window(qapp, window, warnings, filled, width, height):  # noqa: F811
    desktop = window()
    resize(qapp, desktop, width, height)
    ready(qapp, desktop)
    show(qapp, desktop, [filled[0]], heading=LONG)
    pump(qapp, lambda: shown(desktop) == [filled[0]])
    settle(qapp)
    assert title(desktop).property("truncated")  # the heading really is too long
    assert sort_button(desktop).isVisible() and outside(desktop) == []
    assert all(box(r).right() <= width for r in items(header(desktop), "Range") if r.isVisible())
    if width == 1280:
        assert [r for r in items(header(desktop), "Range") if r.isVisible()]
    assert warnings == []


def test_everything_is_not_cut_short_in_a_small_window(qapp, window, warnings, filled):  # noqa: F811
    desktop = window()
    resize(qapp, desktop, 820, 560)
    ready(qapp, desktop)
    assert title(desktop).property("text") == "EVERYTHING"
    assert title(desktop).property("truncated") is False and outside(desktop) == []
    assert warnings == []


@pytest.mark.parametrize("width", [820, 924, 1064, 1065, 1100, 1280])
@pytest.mark.parametrize("kind, drawn", [("", "EVERYTHING"), ("videos", "VIDEOS / REELS")])
def test_a_built_in_title_is_whole_at_every_window_width(qapp, window, filled, width, kind, drawn):  # noqa: F811
    desktop = window()
    resize(qapp, desktop, width, 700)
    ready(qapp, desktop)
    run(one(desktop, "Sidebar"), f"window.go('library', '{kind}')")
    ready(qapp, desktop)
    assert title(desktop).property("text") == drawn
    assert title(desktop).property("truncated") is False and outside(desktop) == []


# the question card
def bottom_margin(desktop):
    return desktop.window.height() - box(card(desktop)).bottom()


def xl(desktop):
    return run(card(desktop), "Theme.xl")


def test_the_card_sits_in_the_corner_without_the_player(qapp, window, warnings, filled):  # noqa: F811
    desktop = window()
    ready(qapp, desktop)
    ask(qapp, desktop, "Skip", [])
    settle(qapp)
    assert bottom_margin(desktop) == xl(desktop)
    assert desktop.window.width() - box(card(desktop)).right() == xl(desktop)
    assert warnings == []


@pytest.mark.parametrize("width, height", [(820, 560), (1280, 820)])
def test_the_card_stays_above_the_players_bar_and_comes_down_again(qapp, window, warnings, filled, width, height):  # noqa: F811
    desktop = window()
    resize(qapp, desktop, width, height)
    ready(qapp, desktop)
    ask(qapp, desktop, "Skip", [])
    player = open_player(qapp, desktop, filled[0])
    controls = player.property("controls")
    assert controls > 0 and bottom_margin(desktop) == xl(desktop) + controls
    ranges = [r for r in items(player, "Range") if r.isVisible()]
    assert ranges and all(box(card(desktop)).bottom() < box(r).top() for r in ranges)
    assert box(card(desktop)).top() >= 0
    run(player, "hide()")
    settle(qapp)
    assert bottom_margin(desktop) == xl(desktop)
    assert warnings == []


# tiles
def tile_of(desktop, item_id):
    [found] = [t for t in items(desktop.window.contentItem(), "Tile") if t.property("itemId") == item_id]
    return found


def corner(tile):
    """The words shown in the corner, and the dark backing behind them."""
    frame = tile.childItems()[0]
    [row] = [i for i in frame.childItems() if i.metaObject().className().startswith("QQuickRow")]
    [backing] = [i for i in frame.childItems() if i.metaObject().className().startswith("QQuickRectangle")
                 and run(tile, "Theme.shade") == i.property("color")]
    return [i.property("text") for i in row.childItems() if i.isVisible() and i.property("text")], backing, row


def test_a_tile_shows_the_time_or_the_number_of_pictures_on_a_dark_backing(qapp, window, warnings, posts):  # noqa: F811
    desktop = window()
    ready(qapp, desktop)
    video, single, three = posts
    for item_id, words in ((video, ["0:02"]), (single, ["\ue91b"]), (three, ["\ue91b", "3"])):
        found, backing, row = corner(tile_of(desktop, item_id))
        assert found == words
        assert backing.isVisible() and box(backing).contains(box(row))
    assert warnings == []


@pytest.mark.parametrize("duration", [None, 0])
def test_a_video_of_unknown_length_has_no_backing(qapp, window, warnings, library, archive, duration):  # noqa: F811
    path = archive / "v.mp4"
    path.write_bytes(b"x")
    item_id = finish(library, "11111", title="Video", path=path, duration=duration)
    desktop = window()
    ready(qapp, desktop, 1)
    found, backing, _ = corner(tile_of(desktop, item_id))
    assert found == [] and not backing.isVisible()
    assert warnings == []
