"""Posts with pictures in the window: the small picture, the tiles, the player and the Save pictures button."""

import pytest
from PySide6.QtCore import QObject, QPoint, Qt, QUrl
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest

from candy_hub import photos
from candy_hub.app import pictures
from candy_hub.app.videos import FIELDS, entry
from conftest import pump
from helpers import finish
from test_app_browser import FakeLink, bridge_with
from test_app_qml import clip, items, media, one, open_player, ready, run, settle, warnings, window  # noqa: F401  (fixtures)

pytestmark = pytest.mark.usefixtures("free_space")


def picture(path, width=90, height=160):
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(0x336699)
    assert image.save(str(path), "JPG")
    return path


# pictures.grab / shrink
def test_grab_makes_a_small_copy_of_a_jpg_without_ffmpeg(monkeypatch, tmp_path):
    monkeypatch.setattr(pictures.config, "find_ffmpeg", lambda: None)
    source = picture(tmp_path / "a.JPG", 2000, 1000)
    assert pictures.grab(source, tmp_path / "small.jpg", 5)
    small = QImage(str(tmp_path / "small.jpg"))
    assert (small.width(), small.height()) == (pictures.WIDTH, pictures.WIDTH // 2)
    assert list(tmp_path.glob("*.part.jpg")) == []


def test_grab_does_not_enlarge_a_small_picture(tmp_path):
    assert pictures.grab(picture(tmp_path / "a.jpg", 50, 60), tmp_path / "small.jpg", 0)
    assert QImage(str(tmp_path / "small.jpg")).width() == 50


@pytest.mark.parametrize("content", [None, b"", b"not a picture"])
def test_grab_says_no_for_a_picture_it_cannot_read(tmp_path, content):
    if content is not None:
        (tmp_path / "a.jpg").write_bytes(content)
    assert not pictures.grab(tmp_path / "a.jpg", tmp_path / "small.jpg", 0)
    assert not (tmp_path / "small.jpg").exists()


# videos.entry
ROW = {"id": 1, "title": "", "creator": "", "duration": None, "file_path": "", "source_url": "u", "error": "", "next_try_at": 0}


def test_entry_gives_the_pictures_as_file_addresses(tmp_path):
    made = entry(ROW, [str(tmp_path / "a #1.jpg")])
    assert made["pictures"] == [QUrl.fromLocalFile(str(tmp_path / "a #1.jpg"))]
    assert tuple(made) == FIELDS


def test_entry_of_a_video_has_no_pictures():
    assert entry(ROW)["pictures"] == []


# bridge
def test_bridge_tells_the_browser_to_get_pictures(qapp, library):
    link = FakeLink([1])
    bridge_with(qapp, library, link)[0].tellBrowser("pictures")
    assert link.sent == ["pictures"]


# window
def post(library, archive, key, count):
    library.add_item("facebook", key, f"https://www.facebook.com/groups/1/posts/{key}/", f"Post {key}", False)
    [row] = library._rows("SELECT id FROM items WHERE site_id=?", (key,))
    paths = [picture(archive / f"{key}-{n}.jpg") for n in range(1, count + 1)]
    library.finish_pictures(row["id"], title=f"Post {key}", creator="Ann", creator_url="",
                            files=[(str(p), p.stat().st_size, f"{key}{n}") for n, p in enumerate(paths)])
    return row["id"]


@pytest.fixture
def posts(library, archive, clock, clip):
    """Oldest first: a video, a post with one picture, a post with three."""
    video = archive / "v.mp4"
    video.write_bytes(clip.read_bytes() if clip else b"x")
    ids = [finish(library, "11111", title="Video", path=video, duration=2)]
    for key, count in (("link-one", 1), ("link-three", 3)):
        clock.now += 10
        ids.append(post(library, archive, key, count))
    return ids


def shown(player):
    return run(player, "String(pictures[picture])").rsplit("/", 1)[-1] if player.property("still") else ""


def press(qapp, desktop, key):
    QTest.keyClick(desktop.window, key)
    settle(qapp, 0.15)


def test_a_tile_of_a_post_says_how_many_pictures_it_has(qapp, window, posts):
    desktop = window()
    ready(qapp, desktop)
    names = [run(tile, "Accessible.name") for tile in items(desktop.window.contentItem(), "Tile")]
    assert names[0].endswith(", 3 pictures") and ", 1 picture" in names[1] and names[2].endswith(", 0:02"), names


def test_the_player_turns_the_pictures_of_a_post_round(qapp, window, warnings, posts):
    desktop = window()
    ready(qapp, desktop)
    player = open_player(qapp, desktop, posts[2])
    assert player.property("still") and media(player).property("source").isEmpty()
    seen = [shown(player)]
    for key in (Qt.Key.Key_Right, Qt.Key.Key_Space, Qt.Key.Key_Right, Qt.Key.Key_Left):
        press(qapp, desktop, key)
        seen.append(shown(player))
    assert seen == [f"link-three-{n}.jpg" for n in (1, 2, 3, 1, 3)]
    assert warnings == []


def test_stepping_from_a_later_picture_to_a_shorter_post_and_a_video_gives_no_warning(qapp, window, warnings, posts):
    desktop = window()
    ready(qapp, desktop)
    player = open_player(qapp, desktop, posts[2])
    run(player, "turn(2)")
    settle(qapp, 0.2)
    run(player, "step(1)")
    settle(qapp, 0.2)
    assert player.property("itemId") == posts[1] and shown(player) == "link-one-1.jpg"
    run(player, "step(1)")
    settle(qapp, 0.2)
    assert player.property("itemId") == posts[0] and not player.property("still")
    assert warnings == []


def test_a_post_has_no_seek_bar_speed_or_picture_arrows_for_a_single_picture(qapp, window, posts):
    desktop = window()
    ready(qapp, desktop)

    def visible_buttons():
        return {b.property("text") for b in items(player, "IconButton") if b.isVisible()}

    player = open_player(qapp, desktop, posts[2])
    three = visible_buttons()
    assert {"Previous picture", "Next picture"} <= three
    assert not any(t.startswith(("Speed", "Repeats", "Plays", "Play", "Pause")) for t in three), three
    assert not any(r.isVisible() for r in items(player, "Range"))
    run(player, "step(1)")
    settle(qapp)
    assert not {"Previous picture", "Next picture"} & visible_buttons()


def save_buttons(desktop):
    return [b for b in items(desktop.window.contentItem(), "Press") if b.property("text") == "Save pictures" and b.isVisible()]


def downloads(qapp, desktop, tab):
    run(desktop.window.contentItem().childItems()[0], "window.go('downloads')")
    settle(qapp)
    page = one(desktop, "Downloads")
    page.setProperty("list", tab)
    settle(qapp)


def test_save_pictures_is_offered_for_saved_posts(qapp, window, warnings, library, archive):
    library.add_item("facebook", "link-a", "https://www.facebook.com/groups/1/posts/1/", "A post", False)
    library.add_client("Chrome", "made-up-hash")
    desktop = window()
    settle(qapp)
    downloads(qapp, desktop, "unsupported")
    assert len(save_buttons(desktop)) == 1
    assert warnings == []


def test_a_post_with_expired_addresses_still_offers_save_pictures(qapp, window, library, archive):
    """The error tells the user to press Save pictures, so the button must be somewhere on Downloads."""
    library.add_item("facebook", "link-a", "https://www.facebook.com/groups/1/posts/1/", "A post", False)
    library.want_pictures("link-a", photos.request_for([{"id": "111111", "url": "https://x.fbcdn.net/a.jpg"}], "", ""))
    library.fail(library.take_next()["id"], photos.EXPIRED)
    library.add_client("Chrome", "made-up-hash")
    desktop = window()
    settle(qapp)
    found = []
    for tab in ("failed", "unsupported"):
        downloads(qapp, desktop, tab)
        found += save_buttons(desktop)
    assert found, "no visible Save pictures button on any tab"


@pytest.mark.parametrize("note", [photos.INCOMPLETE, ""])
def test_the_player_info_says_when_pictures_are_missing(qapp, window, warnings, library, archive, note):
    item = post(library, archive, "link-two", 2)
    library._write("UPDATE items SET error=? WHERE id=?", (note, item))
    desktop = window()
    ready(qapp, desktop, count=1)
    player = open_player(qapp, desktop, item)
    player.setProperty("info", True)
    settle(qapp)
    notes = [fact for fact in items(player, "Fact") if fact.property("name") == "Note" and fact.isVisible()]
    assert [fact.property("value") for fact in notes] == ([note] if note else [])
    assert warnings == []


# the controls of the player
def controls_timer(player):
    [found] = [c for c in player.children() if "Timer" in c.metaObject().className() and c.property("interval") == 2600]
    return found


@pytest.mark.parametrize("how", ["the player", "hide", "close"])
def test_the_controls_timer_does_not_run_once_the_player_is_closed(qapp, window, warnings, posts, how):
    desktop = window()
    ready(qapp, desktop)
    player = open_player(qapp, desktop, posts[0])
    rest = controls_timer(player)
    assert rest.property("running")
    run(player, "hide()") if how == "the player" else getattr(desktop.window, how)()
    pump(qapp, lambda: not player.property("visible"))
    settle(qapp, 0.2)  # the video reports that it stopped
    assert not rest.property("running")
    for script in ("playingChanged()", "info = true", "wake()"):
        run(player, script)
        assert not rest.property("running"), script
    assert warnings == []


@pytest.mark.parametrize("number", [0, 2], ids=["video", "pictures"])
def test_the_controls_hide_by_themselves_and_come_back(qapp, window, warnings, posts, clip, number):
    if number == 0 and not clip:
        pytest.skip("no ffmpeg, so there is no video to play")
    desktop = window()
    ready(qapp, desktop)
    player = one(desktop, "Player")
    rest = controls_timer(player)
    rest.setProperty("interval", 400)  # 100 ms can fire at once: Qt's animation clock may be that far ahead
    run(player, f"show({posts[number]})")

    def awake():
        return player.property("awake")

    def tick():
        """The timer's turn, made by hand: nothing can wake the controls again between it and the look."""
        player.setProperty("awake", True)
        rest.metaObject().invokeMethod(rest, "triggered")
        return awake()

    def stay():
        settle(qapp, 1.0)  # two and a half times the interval
        return awake() and rest.property("running") and tick()

    pump(qapp, lambda: not awake())
    assert not rest.property("running")

    QTest.keyClick(desktop.window, Qt.Key.Key_M)
    assert awake()
    pump(qapp, lambda: not awake())

    middle = desktop.window.contentItem().boundingRect().center().toPoint()
    for x in (0, 30):
        QTest.mouseMove(desktop.window, middle + QPoint(x, 0))
    pump(qapp, awake, seconds=1)
    pump(qapp, lambda: not awake())

    QTest.keyClick(desktop.window, Qt.Key.Key_I)
    assert stay()
    QTest.keyClick(desktop.window, Qt.Key.Key_I)
    pump(qapp, lambda: not awake())

    if number == 0:
        [speed] = [b for b in items(player, "IconButton") if b.property("text").startswith("Speed")]
        run(player, "wake()")
        run(speed, "clicked()")  # its menu holds the bar
        assert stay()
        [menu] = [c for c in speed.children() if "Menu" in c.metaObject().className()]
        menu.metaObject().invokeMethod(menu, "close")
        pump(qapp, lambda: not awake())

        run(player, "toggle()")  # paused
        assert not player.property("playing") and stay()
    assert warnings == []


def test_a_pointer_resting_over_a_playing_video_lets_the_controls_hide(qapp, window, warnings, posts, clip):
    """Qt reports the pointer's point again with every frame of the video, which is not a move."""
    if not clip:
        pytest.skip("no ffmpeg, so there is no video to play")
    desktop = window()
    ready(qapp, desktop)
    player = one(desktop, "Player")
    rest = controls_timer(player)
    rest.setProperty("interval", 400)  # four frames of the clip: a wake by every frame never lets it run out
    run(player, f"show({posts[0]})")
    pump(qapp, lambda: player.property("playing"))

    middle = desktop.window.contentItem().boundingRect().center().toPoint()
    for x in (30, 0):
        QTest.mouseMove(desktop.window, middle + QPoint(x, 0))
    [over_video] = [h for h in player.findChildren(QObject) if "HoverHandler" in h.metaObject().className()
                    and any("VideoOutput" in c.metaObject().className() for c in h.parent().childItems())]

    def resting_over_the_playing_video():
        before = media(player).property("position")
        pump(qapp, lambda: media(player).property("position") != before, seconds=2)  # frames keep coming
        return over_video.property("hovered") and player.property("playing")

    def hidden():
        return not player.property("awake") and not rest.property("running")

    assert resting_over_the_playing_video()
    pump(qapp, hidden, seconds=4)
    settle(qapp, 0.6)
    assert hidden() and resting_over_the_playing_video()

    QTest.mouseMove(desktop.window, middle + QPoint(40, 20))  # a real move
    pump(qapp, lambda: player.property("awake"), seconds=1)
    assert rest.property("running")
    pump(qapp, hidden, seconds=4)
    assert resting_over_the_playing_video()
    assert warnings == []
