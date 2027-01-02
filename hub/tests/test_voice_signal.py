"""Rates and what is on its way to the speakers (voice/signal.py)."""

import numpy as np
import numpy.testing  # noqa: F401  (loaded now: a first load inside a test meets the faked registry)
import pytest

from candy_hub.voice.signal import BACK, FADE, LOW, Resampler, Speaker, resample

RATE = 1000  # the speaker's rate here: easy numbers
PAIRS = [(48000, 16000), (44100, 16000), (16000, 48000), (44100, 48000), (8000, 16000)]


def tone(rate, seconds=0.5, hertz=440):
    return np.sin(2 * np.pi * hertz * np.arange(int(rate * seconds)) / rate).astype(np.float32)


def ramp(seconds=1.0):
    return np.linspace(0.1, 0.9, int(seconds * RATE), dtype=np.float32)


def speaker(*sentences, seconds=1.0):
    made = Speaker(RATE)
    for text in sentences:
        made.add(text, ramp(seconds))
    return made


# other rates
@pytest.mark.parametrize("source,target", PAIRS)
def test_pieces_give_the_same_sound_as_one_go(source, target):
    sound = tone(source, 0.1)
    whole = Resampler(source, target)(sound)
    change = Resampler(source, target)
    sizes, at, made = [1, 0, 7, 160, 3, 1000], 0, []
    while at < len(sound):
        size = sizes[len(made) % len(sizes)]
        made.append(change(sound[at:at + size]))
        at += size
    joined = np.concatenate(made)
    assert len(joined) == len(whole)
    np.testing.assert_allclose(joined, whole, atol=1e-6)


@pytest.mark.parametrize("source,target", PAIRS)
def test_a_clip_keeps_its_length_and_its_tone(source, target):
    made = resample(tone(source), source, target)
    assert made.dtype == np.float32
    assert abs(len(made) - target / 2) <= target / 100 + 2
    middle = slice(target // 10, target // 5 * 2)
    np.testing.assert_allclose(made[middle], tone(target)[middle], atol=0.03)


def test_the_same_rate_changes_nothing():
    sound = tone(16000)
    assert resample(sound, 16000, 16000) is sound
    assert Resampler(16000, 16000)(sound) is sound


# the speaker
def test_nothing_to_say_gives_silence():
    made = Speaker(RATE)
    assert not made.busy and made.heard() == "" and made.recent == ""
    assert not made.read(100).any() and made.played == 0


def test_sentences_come_out_one_after_the_other():
    made = speaker("One.", "Two.")
    out = made.read(2500)
    np.testing.assert_allclose(out[:1000], ramp())
    np.testing.assert_allclose(out[1000:2000], ramp())
    assert not out[2000:].any() and not made.busy
    assert made.played == pytest.approx(2.0)


def test_heard_is_about_the_part_of_the_words_that_came_out():
    made = speaker("one two three four", "five six")
    made.read(500)
    assert made.heard() == "one two"
    made.read(500)
    assert made.heard() == "one two three four"
    made.read(2000)
    assert made.heard() == "one two three four five six"


def test_recent_is_the_last_three_sentences():
    made = speaker("A.", "B.", "C.", "D.", seconds=0.01)
    made.read(100)
    assert made.recent == "B. C. D."


def test_pause_fades_out_and_holds_the_place():
    made = speaker("A long one.", seconds=2)
    made.read(500)
    made.pause()
    fading = made.read(int(FADE * RATE) + 10)
    assert fading[0] > 0 and fading[-1] == 0
    for _ in range(5):
        assert not made.read(1000).any()
    assert made.busy


def test_going_on_repeats_a_little():
    made = Speaker(RATE)
    sound = ramp(2)
    made.add("A long one.", sound)
    made.read(1000)
    made.pause()
    made.read(40)
    made.resume()
    again = made.read(200)
    at = 1040 - int(BACK * RATE)
    np.testing.assert_allclose(again[50:], sound[at + 50:at + 200], rtol=1e-6)


def test_the_voice_is_lowered_and_comes_back():
    made = Speaker(RATE)
    made.add("x", np.full(5000, 0.5, np.float32))
    made.lower(True)
    assert made.read(100)[-1] == pytest.approx(0.5 * LOW)
    made.lower(False)
    assert made.read(100)[-1] == pytest.approx(0.5)


def test_lowering_does_not_undo_a_pause():
    made = speaker("x", seconds=3)
    made.pause()
    made.read(100)
    made.lower(True)
    made.lower(False)
    assert not made.read(100).any()


def test_clear_cuts_with_a_short_fade_and_forgets_what_was_heard():
    made = speaker("One.", "Two.")
    made.read(500)
    made.clear()
    assert not made.busy and made.heard() == ""
    out = made.read(200)
    assert out[0] > 0.4 and not out[int(FADE * RATE):].any()
    assert made.recent == "One.", "still known as Claude's own voice"


def test_clear_while_paused_makes_no_sound_and_the_next_sentence_is_full():
    made = speaker("One.")
    made.read(500)
    made.pause()
    made.read(100)
    made.clear()
    assert not made.read(100).any()
    made.add("Two.", ramp())
    np.testing.assert_allclose(made.read(1000), ramp())


def test_resuming_a_sentence_paused_at_its_start_does_not_count_it_as_heard():
    made = speaker("Hello my friend.")
    made.read(100)
    made.pause()
    made.read(40)
    made.resume()
    assert made.heard() == ""


def test_a_pause_right_at_the_start_of_a_sentence_counts_it_only_once():
    made = speaker("Hello my friend.")
    made.read(100)  # less than what is said again
    made.pause()
    made.read(40)
    made.resume()
    made.read(2000)
    assert made.heard() == "Hello my friend."
    assert made.recent == "Hello my friend."
