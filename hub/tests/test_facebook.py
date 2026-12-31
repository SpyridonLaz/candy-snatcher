import pytest

from candy_hub import facebook


@pytest.mark.parametrize("value", ["12345", "1" * 25])
def test_is_video_id_accepts_5_to_25_digits(value):
    assert facebook.is_video_id(value)


@pytest.mark.parametrize("value", ["1234", "1" * 26, "", None, 123456, "12345a", "12345\n", " 12345",
                                   "١٢٣٤٥", "１２３４５", "12345&x=1"])
def test_is_video_id_rejects_everything_else(value):
    assert not facebook.is_video_id(value)


def test_video_url_is_built_from_the_id():
    assert facebook.video_url("12345") == "https://www.facebook.com/watch/?v=12345"


def test_link_id_is_stable_and_distinct():
    a = facebook.link_id("https://example.com/a")
    assert a == facebook.link_id("https://example.com/a") and a.startswith("link-")
    assert a != facebook.link_id("https://example.com/b")


@pytest.mark.parametrize("url", [None, 5, "", "javascript:alert(1)", "file:///c:/x", "ftp://a/b", "/relative",
                                 "https://", "http://[", "https://a/" + "x" * 2000])
def test_link_id_rejects_unusable_links(url):
    assert facebook.link_id(url) is None
