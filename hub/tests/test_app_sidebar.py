"""Clicking a creator's name, and the sites, videos and pictures of the sidebar, on the real screens."""

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest

from candy_hub import downloader
from candy_hub.app import bridge as bridge_module
from conftest import pump
from helpers import finish
from test_app_photos import post
from test_app_qml import (clip, filled, items, one, open_player, ready, run, settle,  # noqa: F401
                          warnings, window)

pytestmark = pytest.mark.usefixtures("free_space")

PAGE = "https://www.facebook.com/100000001"
NONE = Qt.KeyboardModifier.NoModifier


@pytest.fixture
def opened(monkeypatch):
    found = []
    monkeypatch.setattr(bridge_module.QDesktopServices, "openUrl", lambda url: found.append(url.toString()))
    monkeypatch.setattr(downloader, "find_creator", lambda *args, **more: PAGE)
    return found


@pytest.fixture
def desktop(qapp, window, filled):  # noqa: F811
    made = window()
    ready(qapp, made)
    return made


def click(qapp, desktop, item, x=None, button=Qt.MouseButton.LeftButton):
    point = item.mapToScene(QPointF(item.width() / 2 if x is None else x, item.height() / 2)).toPoint()
    QTest.mouseMove(desktop.window, point)
    settle(qapp, 0.1)
    QTest.mouseClick(desktop.window, button, NONE, point)
    settle(qapp)


def key(qapp, desktop, code):
    QTest.keyClick(desktop.window, code)
    settle(qapp)


def screen(desktop, kind):
    return [item for item in items(desktop.window.contentItem(), kind) if item.isVisible()]


def names_in(root):
    return [item for item in items(root, "CreatorName") if item.isVisible()]


def entry(desktop, text, site=None):
    found = [item for item in screen(desktop, "NavItem") if item.property("text") == text]
    if site:
        found = [item for item in found if run(item, "modelData.site") == site]
    [one_found] = found
    return one_found


def entries(desktop):
    found = sorted(screen(desktop, "NavItem"), key=lambda item: item.mapToScene(QPointF(0, 0)).y())
    return [item.property("text") for item in found]


# the creator's name
def test_a_click_on_the_name_on_a_tile_opens_the_page_and_not_the_video(qapp, desktop, opened, warnings):  # noqa: F811
    [name] = names_in(screen(desktop, "Tile")[0])
    click(qapp, desktop, name, 4)
    assert opened == [PAGE]
    assert not one(desktop, "Player").isVisible()
    assert warnings == []


def test_a_click_beside_the_name_on_a_tile_opens_the_video(qapp, desktop, opened):
    [name] = names_in(screen(desktop, "Tile")[0])
    assert name.width() > name.property("contentWidth") + 20
    click(qapp, desktop, name, name.width() - 4)
    assert one(desktop, "Player").isVisible() and opened == []


def playing_player(qapp, desktop, filled):  # noqa: F811
    player = open_player(qapp, desktop, filled[0])
    pump(qapp, lambda: player.property("playing"))
    return player


@pytest.mark.parametrize("info", [False, True], ids=["top bar", "about panel"])
def test_a_click_on_the_name_in_the_player_does_not_pause(qapp, desktop, filled, opened, warnings, info):  # noqa: F811
    player = playing_player(qapp, desktop, filled)
    player.setProperty("info", info)
    settle(qapp)
    found = names_in(player)
    assert len(found) == (2 if info else 1)
    name = max(found, key=lambda item: item.mapToScene(QPointF(0, 0)).x()) if info else found[0]
    click(qapp, desktop, name, 4)
    assert opened == [PAGE]
    assert player.property("playing") is True
    assert warnings == []


# the sidebar
VIDEOS, PICTURES = "Videos / Reels", "Pictures"
FB_VIDEOS = ["Video 0", "Video 1", "Video 2"]
FB_POSTS = ["Post link-one", "Post link-two"]


@pytest.fixture
def mixed(library, archive, clock, filled):  # noqa: F811
    """Facebook: three videos (filed in a collection) and two posts. Another site: one video, no pictures."""
    for key, count in (("link-one", 1), ("link-two", 2)):
        clock.now += 10
        post(library, archive, key, count)
    clock.now += 10
    library.add_item("web", "a", "https://video.example/a", "Elsewhere", True)
    library._write("UPDATE items SET request=? WHERE site_id='a'", ('{"how":"page","site":"video.example"}',))
    [item] = library._rows("SELECT id FROM items WHERE site_id='a'")  # others are still waiting
    library.finish(item["id"], title="Elsewhere", creator="", file_path=str(archive / "11111.mp4"), size=1, duration=None, sha256="a")


@pytest.fixture
def both(qapp, window, mixed):  # noqa: F811
    made = window()
    ready(qapp, made, 6)
    return made


def places(desktop):
    """Every entry of the list of sites, top to bottom: words and count."""
    sidebar = one(desktop, "Sidebar")
    found = sorted([i for i in items(sidebar, "NavItem") if i.isVisible() and run(i, "typeof modelData") != "undefined"
                    and run(i, "modelData.site") != "own lists"],  # "Your lists" is not a site
                   key=lambda item: item.mapToScene(QPointF(0, 0)).y())
    return [(run(i, "modelData.site"), i.property("text"), i.property("count")) for i in found]


def titles(desktop):
    videos = desktop.lists["videos"]
    return sorted(videos.at(n)["title"] for n in range(videos.count))


def heading(desktop):
    """The page title: the words as drawn (capitals) and as read out."""
    title = next(i for i in one(desktop, "Library").childItems()[0].childItems()
                 if isinstance(i.property("text"), str) and i.isVisible())
    return title.property("text"), run(title, "Accessible.name")


def checked(desktop):
    return [(i.property("text"), run(i, "typeof modelData") != "undefined" and run(i, "modelData.site") or "")
            for i in screen(desktop, "NavItem") if i.property("checked")]


def test_the_sidebar_lists_each_site_with_its_videos_and_pictures(both, warnings):  # noqa: F811
    assert entries(both)[0] == "Everything"
    assert places(both) == [
        ("facebook", "Facebook", 5), ("facebook", VIDEOS, 3), ("facebook", PICTURES, 2),
        ("video.example", "video.example", 1), ("video.example", VIDEOS, 1),  # no pictures, no entry
    ]
    assert entry(both, "Everything").property("count") == 6
    assert "Cooking" not in entries(both)
    assert warnings == []


def test_a_site_with_only_pictures_has_no_videos_entry(qapp, window, library, archive):  # noqa: F811
    post(library, archive, "link-one", 1)
    made = window()
    ready(qapp, made, 1)
    assert places(made) == [("facebook", "Facebook", 1), ("facebook", PICTURES, 1)]


def test_the_first_saved_post_brings_the_pictures_entry(qapp, desktop, library, archive):
    assert PICTURES not in entries(desktop)
    post(library, archive, "link-one", 1)
    desktop.bridge.look()
    pump(qapp, lambda: PICTURES in entries(desktop))
    assert places(desktop) == [("facebook", "Facebook", 4), ("facebook", VIDEOS, 3), ("facebook", PICTURES, 1)]


@pytest.mark.parametrize("text, site, kind, listed, title", [
    ("Facebook", "facebook", "", FB_POSTS + FB_VIDEOS, ("FACEBOOK", "Facebook")),
    (VIDEOS, "facebook", "videos", FB_VIDEOS, ("VIDEOS / REELS", VIDEOS)),
    (PICTURES, "facebook", "pictures", FB_POSTS, ("PICTURES", PICTURES)),
    ("video.example", "video.example", "", ["Elsewhere"], ("VIDEO.EXAMPLE", "video.example")),
    (VIDEOS, "video.example", "videos", ["Elsewhere"], ("VIDEOS / REELS", VIDEOS)),
])
def test_a_click_on_an_entry_shows_what_it_names(qapp, both, warnings, text, site, kind, listed, title):  # noqa: F811
    click(qapp, both, entry(both, text, site))
    assert (both.window.property("site"), both.window.property("kind")) == (site, kind)
    assert titles(both) == listed and heading(both) == title
    assert checked(both) == [(text, site)]
    assert warnings == []


def test_everything_shows_all_again(qapp, both):
    click(qapp, both, entry(both, PICTURES))
    click(qapp, both, entry(both, "Everything"))
    assert (both.window.property("site"), both.window.property("kind")) == ("", "")
    assert len(titles(both)) == 6 and heading(both) == ("EVERYTHING", "Everything")
    assert checked(both) == [("Everything", "")]


def test_a_search_stays_within_the_chosen_kind_and_is_cleared_by_another(qapp, both):
    click(qapp, both, entry(both, PICTURES))
    [search] = screen(both, "SearchField")
    search.setProperty("text", "two")
    pump(qapp, lambda: titles(both) == ["Post link-two"])
    search.setProperty("text", "video")
    pump(qapp, lambda: titles(both) == [])
    click(qapp, both, entry(both, VIDEOS, "facebook"))
    assert search.property("text") == "" and titles(both) == FB_VIDEOS


def test_ctrl_f_keeps_the_chosen_kind(qapp, both):
    click(qapp, both, entry(both, PICTURES))
    QTest.keyClick(both.window, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
    settle(qapp)
    assert (both.window.property("site"), both.window.property("kind")) == ("facebook", "pictures")
    assert screen(both, "SearchField")[0].property("activeFocus")


@pytest.mark.parametrize("text, count", [(VIDEOS, 3), (PICTURES, 2)])
def test_stepping_in_the_player_stays_within_the_chosen_kind(qapp, both, warnings, text, count):  # noqa: F811
    click(qapp, both, entry(both, text, "facebook"))
    listed = both.lists["videos"]
    chosen = [listed.at(n)["itemId"] for n in range(listed.count)]
    assert len(chosen) == count
    player = open_player(qapp, both, chosen[0])
    seen = [player.property("itemId")]
    for _ in range(count + 1):  # once more than there are
        run(player, "step(1)")
        settle(qapp, 0.2)
        seen.append(player.property("itemId"))
    assert seen == chosen + [chosen[-1]] * 2
    assert warnings == []


def test_the_chevron_folds_one_site_without_choosing_it(qapp, both):
    click(qapp, both, entry(both, "Facebook"), 19)
    assert [(s, t) for s, t, _ in places(both)] == [
        ("facebook", "Facebook"), ("video.example", "video.example"), ("video.example", VIDEOS)]
    assert (both.window.property("site"), both.window.property("kind")) == ("", "")
    click(qapp, both, entry(both, "Facebook"), 19)
    assert len(places(both)) == 5


def test_left_folds_and_right_unfolds_from_the_keyboard(qapp, desktop):
    entry(desktop, "Facebook").forceActiveFocus(Qt.FocusReason.TabFocusReason)
    key(qapp, desktop, Qt.Key.Key_Left)
    assert VIDEOS not in entries(desktop)
    key(qapp, desktop, Qt.Key.Key_Right)
    assert VIDEOS in entries(desktop)


def test_folding_keeps_the_chosen_kind_on_screen(qapp, both):
    click(qapp, both, entry(both, PICTURES))
    click(qapp, both, entry(both, "Facebook"), 19)
    assert both.window.property("kind") == "pictures" and titles(both) == FB_POSTS


def test_a_folded_site_stays_folded_when_the_app_opens_again(qapp, window, filled):  # noqa: F811
    first = window()
    ready(qapp, first)
    run(one(first, "Sidebar"), "sidebar.fold('facebook', true)")
    settle(qapp)
    first.window.hide()
    first.engine.deleteLater()
    first._server.close()
    settle(qapp, 1)
    second = window()
    ready(qapp, second)
    assert "Facebook" in entries(second) and VIDEOS not in entries(second)


def type_name(qapp, desktop, text):
    for character in text:
        QTest.keyClick(desktop.window, character)
    key(qapp, desktop, Qt.Key.Key_Return)


@pytest.mark.parametrize("how", ["F2", "right click", "pencil"])
def test_a_site_can_be_renamed(qapp, desktop, library, how, warnings):  # noqa: F811
    site = entry(desktop, "Facebook")
    if how == "F2":
        site.forceActiveFocus(Qt.FocusReason.TabFocusReason)
        key(qapp, desktop, Qt.Key.Key_F2)
    elif how == "right click":
        click(qapp, desktop, site, button=Qt.MouseButton.RightButton)
    else:
        click(qapp, desktop, site, site.width() - 19)
    type_name(qapp, desktop, "FB")
    assert library.groups()[0]["name"] == "FB" and "FB" in entries(desktop)
    assert desktop.window.property("site") == ""  # renaming does not choose it
    assert warnings == []


@pytest.mark.parametrize("text", [VIDEOS, PICTURES])
@pytest.mark.parametrize("how", ["F2", "right click", "pencil"])
def test_videos_and_pictures_cannot_be_renamed(qapp, both, library, how, text):
    place = entry(both, text, "facebook")
    if how == "F2":
        place.forceActiveFocus(Qt.FocusReason.TabFocusReason)
        key(qapp, both, Qt.Key.Key_F2)
    elif how == "right click":
        click(qapp, both, place, button=Qt.MouseButton.RightButton)
    else:
        click(qapp, both, place, place.width() - 19)  # where a site has its pencil
    assert not any(b.isVisible() for b in items(place, "IconButton"))
    type_name(qapp, both, "Food")  # would be taken by a rename box, had one opened
    assert library._rows("SELECT * FROM site_labels") == []


def test_a_site_can_be_renamed_and_given_its_name_back(qapp, desktop, library):
    for name, typed in (("Facebook", "FB"), ("FB", "")):
        click(qapp, desktop, entry(desktop, name), button=Qt.MouseButton.RightButton)
        if typed:
            type_name(qapp, desktop, typed)
        else:
            key(qapp, desktop, Qt.Key.Key_Backspace)
            key(qapp, desktop, Qt.Key.Key_Return)
    assert library.groups()[0]["name"] == "Facebook" and "Facebook" in entries(desktop)


def test_escape_keeps_the_name(qapp, desktop, library):
    click(qapp, desktop, entry(desktop, "Facebook"), button=Qt.MouseButton.RightButton)
    QTest.keyClick(desktop.window, "x")
    key(qapp, desktop, Qt.Key.Key_Escape)
    assert library.groups()[0]["name"] == "Facebook"


def test_the_sort_choices_say_saved():
    from pathlib import Path

    text = (Path(bridge_module.__file__).parent / "qml" / "Candy" / "Library.qml").read_text(encoding="utf-8")
    assert "Newest saved" in text and "Oldest saved" in text
