"""The voice parts without their models: the files to install, what the mouth is given to say, and the shapes of the ears."""

import re

import numpy as np
import numpy.testing  # noqa: F401  (loaded now: a first load inside a test meets the faked registry)
import pytest

from candy_hub import config
from candy_hub.voice.ears import BLOCK, Ears, Hearing
from candy_hub.voice.mouth import language, spoken
from candy_hub.voice.parts import TERMS, VOICE, VOICES


# the files
def test_sixteen_files_with_a_size_a_checksum_and_a_fixed_version():
    assert len(VOICE.parts) == 16
    assert len({part.file for part in VOICE.parts}) == 16
    for part in VOICE.parts:
        assert part.url.startswith("https://huggingface.co/")
        assert re.search(r"/resolve/[0-9a-f]{40}/", part.url), part.url
        assert re.fullmatch(r"[0-9a-f]{64}", part.sha256), part.file
        assert part.size > 0 and part.url.endswith(part.file.split("/")[-1])


def test_the_four_voices_are_among_the_files():
    assert VOICES == ("F1", "F3", "M1", "M3")
    for voice in VOICES:
        assert any(part.file.endswith(f"/{voice}.json") for part in VOICE.parts)


def test_the_files_go_below_the_voice_folder():
    assert VOICE.folder() == config.voice_dir() == config.data_dir() / "voice"
    assert VOICE.size == sum(part.size for part in VOICE.parts) > 1_000_000_000
    assert not VOICE.complete()
    assert re.search(r"/blob/[0-9a-f]{40}/LICENSE$", TERMS)


# what is read aloud
@pytest.mark.parametrize("text,expected", [("Hello there", "en"), ("Καλημέρα σας", "el"), ("Η ταινία My Cat είναι εδώ", "el"), ("123", "en"), ("", "en")])
def test_the_language_follows_the_letters(text, expected):
    assert language(text) == expected


@pytest.mark.parametrize("text,expected", [
    ("Hello there", "Hello there."),
    ("Is it here?", "Is it here?"),
    ("See https://example.com/a?b=1.", "See a link."),
    ("Look at www.example.com now", "Look at a link now."),
    ("Δες αυτή τη σελίδα https://a.io", "Δες αυτή τη σελίδα ένας σύνδεσμος."),
    ("cats & dogs", "cats and dogs."),
    ("γάτες & σκύλοι", "γάτες και σκύλοι."),
    ("me@example", "me at example."),
    ("Done \U0001F600 !", "Done!"),
    ("one_two | three", "one two three."),
    ("many     spaces\nand lines", "many spaces and lines."),
])
def test_text_is_made_speakable(text, expected):
    assert spoken(text) == expected


@pytest.mark.parametrize("text", ["", "   ", "...", "\U0001F600", "- * #"])
def test_text_with_nothing_to_say_is_empty(text):
    assert spoken(text) == ""


# the ears
class Writer:
    def __init__(self, text):
        self.text, self.given = text, []

    def recognize(self, sound, sample_rate):
        self.given.append((sound, sample_rate))
        return self.text


def ears(text):
    made = Ears.__new__(Ears)  # without the models
    made._writer = Writer(text)
    return made


@pytest.mark.parametrize("written,expected", [
    ("οι γάτε<unk> μου", "οι γάτες μου"),
    ("Καλό<unk>.", "Καλός."),
    ("hello<unk> there", "hello there"),
    ("<unk> yes  <unk> ", "yes"),
    ("", ""),
])
def test_the_missing_greek_final_s_is_put_back(written, expected):
    assert ears(written).words(np.zeros(100, np.float32)) == expected


def test_the_words_are_looked_for_with_a_little_silence_around():
    made = ears("x")
    made.words(np.ones(1600, np.float32))
    ((sound, rate),) = made._writer.given
    assert rate == 16000 and len(sound) == 1600 + 2 * 3200
    assert not sound[:3200].any() and not sound[-3200:].any() and sound[3200:-3200].all()


class Detector:
    def __init__(self):
        self.inputs, self.states = [], []

    def run(self, names, feed):
        self.inputs.append(feed["input"].copy())
        self.states.append(float(feed["state"].flat[0]))
        return [np.array([[len(self.inputs) / 10]], np.float32), feed["state"] + 1]


def test_sound_in_any_pieces_comes_out_in_blocks_of_512():
    detector = Detector()
    hearing = Hearing(detector)
    sound = np.sin(np.arange(BLOCK * 5) / 20).astype(np.float32) * 0.3
    blocks, at = [], 0
    for size in (100, 160, 1, 700, 1500, 99):
        piece = sound[at:at + size]
        blocks += hearing(piece, np.zeros_like(piece))
        at += size
    assert at == len(sound) and len(blocks) == 5
    assert all(len(block) == BLOCK and isinstance(chance, float) for block, chance in blocks)
    assert [round(chance, 1) for _, chance in blocks] == [0.1, 0.2, 0.3, 0.4, 0.5]


def test_the_detector_gets_the_end_of_the_block_before_and_its_own_state():
    detector = Detector()
    hearing = Hearing(detector)
    piece = np.sin(np.arange(BLOCK * 5) / 20).astype(np.float32) * 0.3
    hearing(piece, np.zeros_like(piece))
    assert all(given.shape == (1, 576) for given in detector.inputs)
    assert not detector.inputs[0][0, :64].any()
    np.testing.assert_array_equal(detector.inputs[1][0, :64], detector.inputs[0][0, -64:])
    assert detector.states == [0.0, 1.0, 2.0, 3.0, 4.0]


def test_a_greek_sentence_stays_greek_with_a_long_link():
    text = spoken("Εδώ είναι: https://www.facebook.com/watch/?v=123456789")
    assert language(text) == "el" and "σύνδεσμος" in text
