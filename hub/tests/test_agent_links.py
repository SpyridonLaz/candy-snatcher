"""Links an agent wants downloaded: which are taken, and that each waits for Allow."""

import pytest

from agent_helpers import ONE, make_hub

pytestmark = pytest.mark.usefixtures("free_space")
REEL = "https://www.facebook.com/reel/1234567890"
YOUTUBE = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


@pytest.fixture
def agents(library):
    return make_hub(library).agents


def test_links_wait_for_allow_and_the_card_shows_them_whole(agents, library):
    long = YOUTUBE + "&list=" + "a" * 500
    assert agents.add_links(ONE, [long])["state"] == "waiting"
    assert library.items("queued") == []
    [question] = agents.requests.waiting()
    assert question["lines"] == [long] and question["title"] == "Download 1 link"


def test_an_allowed_link_is_queued_once(agents, library):
    assert agents.answer(agents.add_links(ONE, [YOUTUBE, YOUTUBE])["request"], True) == "1 link added to the downloads."
    [item] = library.items("queued")
    assert (item["site"], item["source_url"]) == ("web", YOUTUBE)


def test_a_refused_link_is_not_queued(agents, library):
    agents.answer(agents.add_links(ONE, [YOUTUBE])["request"], False)
    assert library.items("queued") == []


def test_a_known_link_is_said_to_be_known(agents):
    agents.answer(agents.add_links(ONE, [REEL])["request"], True)
    assert agents.answer(agents.add_links(ONE, [REEL])["request"], True) == "0 links added to the downloads. 1 already known."


def test_a_facebook_video_link_becomes_a_facebook_item(agents, library):
    agents.answer(agents.add_links(ONE, [REEL])["request"], True)
    [item] = library.items("queued")
    assert (item["site"], item["site_id"]) == ("facebook", "1234567890")


@pytest.mark.parametrize("link", [
    "http://localhost/x", "http://127.0.0.1:8765/ext/ping", "http://192.168.1.1/video", "http://10.0.0.2/v", "http://[::1]/v",
    "http://2130706433/", "http://router.local/v", "http://nas/v", "https://user:pw@www.youtube.com/watch?v=dQw4w9WgXcQ",
    "file:///C:/x.mp4", "ftp://example.com/v.mp4", "javascript:alert(1)", "https://www.yоutube.com/watch?v=dQw4w9WgXcQ",
    "https://example.com/some/page", "https://www.youtube.com/watch?v=dQw4w9WgXcQ\nHost: x", "not a link", "",
    "https://www.youtube.com/" + "a" * 2000])
def test_a_link_that_cannot_be_saved_is_left_out_with_a_reason(agents, link):
    answer = agents.add_links(ONE, [link, YOUTUBE])
    [left] = answer["left_out"]
    assert left["reason"] and len(left["link"]) <= 300
    assert agents.requests.waiting()[0]["lines"] == [YOUTUBE]


def test_only_bad_links_ask_nothing(agents):
    with pytest.raises(ValueError, match="None of these"):
        agents.add_links(ONE, ["http://localhost/x"])
    assert agents.requests.waiting() == []


@pytest.mark.parametrize("links", [[], [YOUTUBE] * 21])
def test_one_to_twenty_links_at_a_time(agents, links):
    with pytest.raises(ValueError, match="1 to 20"):
        agents.add_links(ONE, links)


def test_letters_outside_the_name_are_encoded(agents):
    agents.add_links(ONE, [YOUTUBE + "&t=é"])
    assert agents.requests.waiting()[0]["lines"] == [YOUTUBE + "&t=%C3%A9"]


def test_a_site_name_that_is_not_in_plain_letters_is_left_out(agents):
    """yt-dlp would take it, but on the card it could pass for another site."""
    with pytest.raises(ValueError, match="plain letters"):
        agents.add_links(ONE, ["https://b\u00e4nd.bandcamp.com/track/song"])
    assert agents.requests.waiting() == []
