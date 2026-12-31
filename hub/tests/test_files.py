import os

import pytest

from candy_hub import files


@pytest.mark.parametrize("raw, expected", [
    ('a<b>c:d"e/f\\g|h?i*j', "a b c d e f g h i j"),
    ("name...  ", "name"),
    ("  spaced \t\n out  ", "spaced out"),
    ("bell\x07\x7f", "bell"),
    ("Καλημέρα κόσμε 🎉", "Καλημέρα κόσμε 🎉"),
])
def test_safe_name_cleans_text(raw, expected):
    assert files.safe_name(raw, 80, "x") == expected


@pytest.mark.parametrize("raw", ["CON", "nul", "com1", "LPT9", "aux.txt"])
def test_safe_name_escapes_reserved_names(raw):
    assert files.safe_name(raw, 80, "x") == "_" + raw


@pytest.mark.parametrize("raw", ["", "   ", "...", "??**", ".."])
def test_safe_name_uses_fallback_when_nothing_is_left(raw):
    assert files.safe_name(raw, 80, "Untitled") == "Untitled"


def test_safe_name_truncates_without_leaving_trailing_dot_or_space():
    assert files.safe_name("abc . def", 5, "x") == "abc"


def test_check_archive_creates_missing_folder_and_strips_quotes(tmp_path):
    path = files.check_archive(f'  "{tmp_path / "new" / "deep"}" ')
    assert path.is_dir() and sorted(p.name for p in path.iterdir()) == [".burrowlink", ".candy-snatcher"]


@pytest.mark.parametrize("raw", ["", "   ", '""', "relative\\folder"])
def test_check_archive_rejects_empty_or_relative(raw):
    with pytest.raises(ValueError):
        files.check_archive(raw)


def test_check_archive_rejects_a_file(tmp_path):
    (tmp_path / "f").write_text("x")
    with pytest.raises(ValueError, match="Can't write"):
        files.check_archive(str(tmp_path / "f"))


def test_partial_dir_is_emptied_before_use(tmp_path):
    first = files.partial_dir(tmp_path, 7)
    (first / "old.part").write_text("x")
    assert list(files.partial_dir(tmp_path, 7).iterdir()) == []


def test_drop_partial_keeps_other_downloads(tmp_path):
    files.partial_dir(tmp_path, 1)
    other = files.partial_dir(tmp_path, 2)
    files.drop_partial(tmp_path, 1)
    assert other.is_dir()
    files.drop_partial(tmp_path, 2)
    assert list((tmp_path / ".candy-snatcher" / "incoming").iterdir()) == []


def source_file(folder, data=b"new"):
    path = folder / "video.mp4"
    path.write_bytes(data)
    return path


def test_store_moves_file_to_site_creator_date_title_id(tmp_path):
    source = source_file(tmp_path)
    target = files.store(source, tmp_path, "Facebook", "Ann", "2026-01-02", "Cats", "12345")
    assert target == tmp_path / "Facebook" / "Ann" / "2026-01-02 Cats [12345].mp4"
    assert target.read_bytes() == b"new" and not source.exists()


def test_store_uses_fallback_names(tmp_path):
    target = files.store(source_file(tmp_path), tmp_path, "Facebook", "", "2026-01-02", "", "12345")
    assert target.parent.name == "Unknown creator" and "Untitled" in target.name


def test_store_keeps_path_traversal_inside_the_archive(tmp_path):
    archive = tmp_path / "a"
    target = files.store(source_file(tmp_path), archive, "Facebook", "..", "2026-01-02", "..\\..\\x", "12345")
    assert target.resolve().parent.parent == (archive / "Facebook").resolve()


def test_store_never_overwrites_an_existing_file(tmp_path):
    first = files.store(source_file(tmp_path, b"one"), tmp_path, "Facebook", "A", "2026-01-02", "T", "12345")
    second = files.store(source_file(tmp_path, b"two"), tmp_path, "Facebook", "A", "2026-01-02", "T", "12345")
    assert second.name.endswith(" (2).mp4")
    assert (first.read_bytes(), second.read_bytes()) == (b"one", b"two")


def test_store_removes_reserved_name_when_the_move_fails(tmp_path, monkeypatch):
    def refuse(a, b):
        raise OSError("locked")

    monkeypatch.setattr(os, "replace", refuse)
    source = source_file(tmp_path)
    with pytest.raises(OSError):
        files.store(source, tmp_path, "Facebook", "A", "2026-01-02", "T", "12345")
    assert list((tmp_path / "Facebook" / "A").iterdir()) == [] and source.exists()


def units(path):
    """Length as Windows counts it (UTF-16 code units)."""
    return len(str(path).encode("utf-16-le")) // 2


@pytest.fixture
def deep(tmp_path_factory):
    """An archive whose path is exactly 120 long, the longest the hub accepts."""
    base = tmp_path_factory.mktemp("a")
    pad = 120 - units(base) - 1
    if pad < 1:
        pytest.skip("temporary folder is already too long for this test")
    folder = base / ("a" * pad)
    folder.mkdir()
    return folder


@pytest.mark.parametrize("creator, title, tag", [
    ("Γ" * 60, "α" * 300, "fb-" + "1" * 25),
    ("🎉" * 60, "🎉" * 300, "fb-12345"),
    ("c" * 100, "t" * 300, "fb-" + "1" * 16),
    ("CON", "nul", "fb-12345"),
])
def test_store_keeps_path_under_200_and_name_at_most_120(tmp_path, deep, creator, title, tag):
    target = files.store(source_file(tmp_path), deep, "Facebook", creator, "2026-01-02", title, tag)
    assert target.is_file() and units(target) < 200 and units(target.name) <= 120
    assert target.name.endswith(f"[{tag}].mp4")


def test_store_limits_the_name_to_120_in_a_short_archive(tmp_path_factory, tmp_path):
    archive = tmp_path_factory.mktemp("s")
    target = files.store(source_file(tmp_path), archive, "Facebook", "A", "2026-01-02", "t" * 300, "fb-12345")
    assert units(target.name) <= 120 and units(target) < 200


def test_duplicate_number_still_fits_in_a_deep_archive(tmp_path, deep):
    for _ in range(3):
        target = files.store(source_file(tmp_path), deep, "Facebook", "c" * 99, "2026-01-02", "t" * 300, "fb-" + "1" * 25)
    assert target.name.endswith(" (3).mp4") and units(target) < 200
