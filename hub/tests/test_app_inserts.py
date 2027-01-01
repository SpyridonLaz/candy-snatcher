"""When the grid's list changes, new rows slide in where they belong; anything else starts the list again."""

import pytest
from PySide6.QtCore import Qt

from candy_hub.app.videos import VideoList
from helpers import Manual, finish

ID = Qt.ItemDataRole.UserRole  # the role of itemId


@pytest.fixture
def save(library, clock):
    def save(*numbers):
        """A saved video each; a higher number is a newer one."""
        for number in numbers:
            clock.now = 1_000_000 + number * 100
            finish(library, str(10000 + number), title=f"v{number}")

    return save


def shown(videos):
    return [videos.data(videos.index(n), ID + 1) for n in range(videos.rowCount())]


@pytest.fixture
def videos(qapp, library):
    return VideoList(library, Manual(auto=True))


def watch(videos):
    """Every signal with what data() gives right after it."""
    seen = []
    videos.rowsInserted.connect(lambda parent, first, last: seen.append(("insert", first, last, shown(videos))))
    videos.modelReset.connect(lambda: seen.append(("reset", shown(videos))))
    videos.rowsRemoved.connect(lambda *a: seen.append(("remove",)))
    return seen


def titles(*numbers):
    return [f"v{number}" for number in numbers]


def start(videos, save, *numbers):
    save(*numbers)
    videos.show("", "", "newest")
    assert shown(videos) == titles(*sorted(numbers, reverse=True))
    return watch(videos)


@pytest.mark.parametrize("new, signals", [
    ((9,), [("insert", 0, 0, titles(9, 6, 4, 2))]),
    ((5,), [("insert", 1, 1, titles(6, 5, 4, 2))]),
    ((1,), [("insert", 3, 3, titles(6, 4, 2, 1))]),
    ((7, 8), [("insert", 0, 1, titles(8, 7, 6, 4, 2))]),
    ((9, 5, 3, 1), [("insert", 0, 0, titles(9, 6, 4, 2)), ("insert", 2, 2, titles(9, 6, 5, 4, 2)),
                    ("insert", 4, 4, titles(9, 6, 5, 4, 3, 2)), ("insert", 6, 6, titles(9, 6, 5, 4, 3, 2, 1))]),
])
def test_new_rows_anywhere_arrive_as_inserts(videos, save, new, signals):
    seen = start(videos, save, 2, 4, 6)
    counted = []
    videos.countChanged.connect(lambda: counted.append(videos.rowCount()))
    save(*new)
    videos.refresh(True)
    assert seen == signals
    assert counted == [3 + len(new)]


def remove(library, number):
    library._write("UPDATE items SET status='failed' WHERE site_id=?", (str(10000 + number),))


def retitle(library, number):
    library._write("UPDATE items SET title='other' WHERE site_id=?", (str(10000 + number),))


def move(library, number):
    library._write("UPDATE items SET saved_order=1 WHERE site_id=?", (str(10000 + number),))


@pytest.mark.parametrize("change", [remove, retitle, move])
@pytest.mark.parametrize("also_new", [False, True])
def test_any_other_change_is_a_reset(library, videos, save, change, also_new):
    seen = start(videos, save, 2, 4, 6)
    change(library, 4)
    if also_new:
        save(9)
    videos.refresh(True)
    assert [signal[0] for signal in seen] == ["reset"]
    assert seen[0][1] == shown(videos) and len(shown(videos)) == videos.rowCount()


def test_the_first_videos_of_an_empty_list_are_a_reset(videos, save):
    videos.show("", "", "newest")
    seen = watch(videos)
    save(1, 2)
    videos.refresh(True)
    assert seen == [("reset", titles(2, 1))]


def test_nothing_new_sends_nothing(videos, save):
    seen = start(videos, save, 2, 4)
    videos.refresh(True)
    assert seen == []


def test_waiting_rows_in_the_middle_are_counted_and_inserted_when_asked(videos, save):
    seen = start(videos, save, 2, 4)
    save(3)
    videos.refresh(False)
    assert seen == [] and videos.newer == 1
    videos.showNewer()
    assert seen == [("insert", 1, 1, titles(4, 3, 2))] and videos.newer == 0
