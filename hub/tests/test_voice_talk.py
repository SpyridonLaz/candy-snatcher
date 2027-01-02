"""One spoken conversation (voice/talk.py): turns, interrupting, what is read aloud, and how it ends. Fed with made-up sound."""

import threading

import numpy as np
import pytest

from candy_hub.voice import mouth as speech
from candy_hub.voice import talk as module
from candy_hub.voice.ears import BLOCK
from candy_hub.voice.signal import LOW, RATE
from candy_hub.voice.talk import BEFORE, EARLY, LONGEST, PAUSE, THINKS, Sentences
from chat_helpers import wait
from voice_helpers import QUIET, SPEECH, FakeChat, Rig, sound_of

ANSWER = "I found seven videos of cats in your library."


@pytest.fixture
def rig():
    made = Rig()
    yield made
    made.close()
    assert not made.talk._thread.is_alive()


def speaking(rig, words=ANSWER, seconds=10, played=2.0):
    """Claude is in the middle of an answer; after `played` seconds the echo removal has learned the room."""
    rig.mouth.seconds = seconds
    rig.claude(words)
    rig.play(played)
    assert rig.phase == "speaking"


def loudness(rig):
    rig.play(0.1)  # past the fade
    return float(abs(rig.play(0.05)).max())


# sentences
def test_sentences_come_as_soon_as_each_is_complete():
    one = Sentences()
    assert one.add("Hello the") == []
    assert one.add("re. How are") == ["Hello there."]
    assert one.add(" you? Fine") == ["How are you?"]
    assert one.end() == ["Fine"]
    assert one.end() == []


def test_sentences_are_cut_at_new_lines_and_not_inside_numbers():
    one = Sentences()
    assert one.add("Version 1.5 is here\n\nTake it") == ["Version 1.5 is here"]


# when a turn begins
def test_three_of_five_blocks_of_speech_begin_a_turn(rig):
    for chance in (SPEECH, QUIET, SPEECH, QUIET):
        rig.hear(chance)
    assert rig.phase == "listening"
    rig.hear(SPEECH)
    assert rig.phase == "hearing"


def test_two_blocks_of_speech_begin_no_turn(rig):
    rig.hear(SPEECH, 2)
    rig.hear(QUIET, 10)
    assert rig.phase == "listening" and rig.ears.looked == []


def test_a_chance_of_one_half_is_not_speech(rig):
    rig.hear(0.5, 20)
    assert rig.phase == "listening"


def test_half_a_second_from_before_the_speech_is_kept(rig):
    rig.hear(QUIET, 40)
    rig.speak_up("Hello", blocks=3)
    rig.hear(QUIET, EARLY)
    assert rig.ears.looked == [(BEFORE + EARLY) * BLOCK]


# when it ends
def test_the_words_are_looked_at_after_a_short_silence(rig):
    rig.speak_up("Hello")
    rig.hear(QUIET, EARLY - 1)
    assert rig.ears.looked == []
    rig.hear(QUIET)
    assert len(rig.ears.looked) == 1 and rig.chat.sent == []


def test_the_words_are_sent_after_the_pause_as_spoken(rig):
    rig.speak_up("Find my cat videos.")
    rig.hear(QUIET, EARLY)
    rig.hear(QUIET, PAUSE - EARLY - 1)
    assert rig.chat.sent == []
    rig.hear(QUIET)
    assert rig.chat.sent == [("Find my cat videos.", True, "")]
    assert rig.phase == "thinking"


@pytest.mark.parametrize("words", ["Show me the cats and", "Show me the cats,", "Show me the cats...", "Δείξε μου τις γάτες και"])
def test_an_unfinished_sentence_gets_more_time(rig, words):
    rig.user(words, silence=THINKS - 1)
    assert rig.chat.sent == [] and rig.phase == "hearing"
    rig.hear(QUIET)
    assert [one[0] for one in rig.chat.sent] == [words]


def test_speaking_on_makes_the_early_look_worthless(rig):
    rig.ears.answers.extend(["Show me", "Show me the dogs"])
    rig.hear(SPEECH, 10)
    rig.hear(QUIET, EARLY)
    rig.hear(SPEECH, 10)
    rig.hear(QUIET, EARLY)
    rig.hear(QUIET, PAUSE - EARLY)
    assert [one[0] for one in rig.chat.sent] == ["Show me the dogs"]


def test_a_turn_ends_after_a_minute_even_without_silence(rig, monkeypatch):
    rig.speak_up("A very long story", blocks=LONGEST - 1)
    ready = threading.Event()  # understanding a minute of speech takes longer than one block of sound

    def words(sound):
        assert ready.wait(10)
        return "A very long story"

    monkeypatch.setattr(rig.ears, "words", words)
    for _ in range(6):
        near = sound_of(SPEECH)
        rig.talk.sound(near, near)
    rig._mark()
    ready.set()
    rig.settle()
    assert [one[0] for one in rig.chat.sent] == ["A very long story"]


@pytest.mark.parametrize("words", ["", "Hmm.", "Uh, um...", "Χμμ.", "mm-hmm", "?!"])
def test_noises_are_not_sent(rig, words):
    rig.user(words, silence=THINKS)
    assert rig.chat.sent == [] and rig.phase == "listening"


def test_what_is_said_while_a_full_turn_is_understood_begins_the_next_turn(rig, monkeypatch):
    rig.speak_up("A very long story", blocks=LONGEST - 1)
    ready, heard = threading.Event(), []

    def words(sound):
        assert ready.wait(10)
        heard.append(sound)
        return "A very long story" if len(heard) == 1 else "and one more thing."

    monkeypatch.setattr(rig.ears, "words", words)
    rig.talk.sound(sound_of(SPEECH), sound_of(SPEECH))  # the turn is full
    meanwhile = sound_of(0.8, blocks=60)  # about two seconds, told apart by its loudness
    rig.talk.sound(meanwhile, meanwhile)
    rig._mark()
    ready.set()
    rig.settle()
    rig.hear(SPEECH, 10)
    rig.hear(QUIET, EARLY)
    rig.hear(QUIET, PAUSE - EARLY)
    assert len(heard) == 2 and np.isclose(heard[1], meanwhile[0]).sum() == len(meanwhile)  # none of it is lost


# reading aloud
def test_an_answer_is_spoken_sentence_by_sentence_in_the_chosen_voice(rig):
    rig.voice = "M3"
    rig.claude("One is here. Two is there. Three")
    assert rig.mouth.said == [("One is here.", "M3"), ("Two is there.", "M3"), ("Three", "M3")]
    assert rig.phase == "speaking"


def test_a_complete_sentence_is_spoken_before_the_answer_ends(rig):
    rig.claude("Let me look. Then I", ends=False)
    assert rig.texts() == ["Let me look."]


def test_new_words_of_claude_finish_the_sentence_before(rig):
    rig.claude("Let me look", ends=False)
    rig.tell("words", "I found it. ", True)
    assert rig.texts() == ["Let me look", "I found it."]


def test_ids_and_markdown_are_not_spoken(rig):
    rig.claude("I saved **the cat** [#12] for you.")
    (text,) = rig.texts()
    assert "12" not in text and "*" not in text and "the cat" in text


def test_a_problem_is_read_aloud(rig):
    rig.claude("", problem="Claude cannot be reached.")
    assert rig.texts() == ["Claude cannot be reached."]


def test_listening_again_after_the_answer_was_played(rig):
    rig.claude("Done.")
    rig.play(2)
    rig.hear(QUIET)
    assert rig.phase == "listening"


def test_the_state_changes_are_announced(rig):
    rig.user("Hello there")
    assert [one["phase"] for one in rig.changes] == ["hearing", "thinking"]


# interrupting
def test_while_claude_speaks_four_blocks_of_speech_are_not_enough(rig):
    speaking(rig)
    rig.hear(0.9, 4)
    rig.hear(QUIET, 4)
    assert rig.phase == "speaking"


def test_while_claude_speaks_five_of_eight_blocks_pause_him(rig):
    speaking(rig)
    rig.hear(0.55, 5)
    assert rig.phase == "hearing"
    assert loudness(rig) == 0


def test_in_the_first_moments_of_claudes_voice_a_quiet_chance_never_interrupts(rig):
    speaking(rig, played=0.5)
    rig.hear(0.6, 12)
    assert rig.phase == "speaking"


def test_in_the_first_moments_seven_of_eight_clear_blocks_are_needed(rig):
    speaking(rig, played=0.5)
    rig.hear(0.7, 6)
    assert rig.phase == "speaking"
    rig.hear(0.7)
    assert rig.phase == "hearing"


def test_suspicion_lowers_claudes_voice_and_it_comes_back(rig):
    speaking(rig)
    rig.hear(0.3, 2)
    assert loudness(rig) == pytest.approx(0.5 * LOW, rel=0.01)
    rig.hear(QUIET, module.DOUBT + 3)
    assert loudness(rig) == pytest.approx(0.5, rel=0.01)


@pytest.mark.parametrize("words", ["", "Hmm."])
def test_after_a_noise_claude_goes_on(rig, words):
    speaking(rig)
    rig.user(words)
    assert rig.phase == "speaking" and rig.chat.sent == [] and rig.chat.stops == 0
    assert loudness(rig) == pytest.approx(0.5, rel=0.01)


@pytest.mark.parametrize("words", ["seven videos of cats", "I found seven videos of dogs"])
def test_claudes_own_words_do_not_interrupt_him(rig, words):
    speaking(rig)
    rig.user(words)
    assert rig.chat.sent == [] and rig.phase == "speaking"


def test_a_short_answer_that_repeats_claude_counts_as_the_users(rig):
    speaking(rig)
    rig.user("seven videos")
    assert [one[0] for one in rig.chat.sent] == ["seven videos"]


def test_in_the_first_moments_even_two_of_claudes_words_are_his_own(rig):
    speaking(rig, played=0.5)
    rig.user("seven videos")
    assert rig.chat.sent == [] and rig.phase == "speaking"


def test_claudes_words_count_as_the_users_when_he_is_silent(rig):
    speaking(rig)
    rig.play(20)
    rig.hear(QUIET, 10)
    rig.user("seven videos of cats")
    assert [one[0] for one in rig.chat.sent] == ["seven videos of cats"]


def test_real_words_stop_the_answer_and_say_how_much_was_heard(rig):
    speaking(rig, played=5.0)
    rig.user("No, show me the dogs")
    ((words, spoken, note),) = rig.chat.sent
    assert words == "No, show me the dogs" and spoken
    assert 'heard only this much of your answer: "I found' in note and "library" not in note
    assert not rig.speaker.busy


def test_interrupting_before_any_sound_says_the_answer_was_not_heard(rig):
    rig.mouth.gate.clear()
    rig.claude(ANSWER)
    rig.user("Stop, show me the dogs")
    rig.mouth.gate.set()
    rig.settle()
    assert rig.chat.sent == [("Stop, show me the dogs", True, "The user spoke before your answer was heard.")]
    assert not rig.speaker.busy, "a sentence that got ready later is not spoken"


def test_while_claude_still_works_he_is_stopped_and_gets_the_words_when_free(rig):
    rig.claude("Let me look. ", ends=False)
    rig.user("Never mind, show the dogs")
    assert rig.chat.stops == 1 and rig.chat.sent == [] and rig.phase == "thinking"
    rig.tell("words", "Here are the cats. ", True)
    rig.end()
    assert [one[0] for one in rig.chat.sent] == ["Never mind, show the dogs"]
    assert "Here are the cats." not in rig.texts() and not rig.speaker.busy


def test_two_things_said_while_claude_works_are_sent_together(rig):
    rig.claude("Let me look. ", ends=False)
    rig.play(3)
    rig.user("Show the dogs")
    rig.user("and the birds too")
    rig.end()
    assert [one[0] for one in rig.chat.sent] == ["Show the dogs and the birds too"]


def test_a_typed_message_silences_the_old_answer(rig):
    speaking(rig)
    rig.mouth.seconds = 1
    rig.tell("sent")
    assert not rig.speaker.busy and rig.phase == "thinking"
    rig.tell("words", "The new answer. ", True)
    assert rig.speaker.busy and rig.speaker.heard() == ""


def test_hush_silences_the_rest_of_the_answer_and_keeps_the_conversation(rig):
    rig.claude("The first one. ", ends=False)
    rig.talk.hush()
    rig.settle()
    rig.tell("words", "The second one. ", False)
    rig.end("A problem.")
    assert rig.texts() == ["The first one."] and not rig.speaker.busy and rig.ended == []
    rig.user("Thank you very much")
    assert [one[0] for one in rig.chat.sent] == ["Thank you very much"]


def test_an_emptied_chat_drops_what_was_waiting_to_be_sent(rig):
    rig.claude("Let me look. ", ends=False)
    rig.user("Show the dogs")
    rig.chat.busy = False
    rig.tell("new")
    rig.end()
    assert rig.chat.sent == [] and rig.ended == [] and rig.phase == "listening"


def test_a_message_the_chat_cannot_take_yet_is_sent_after_the_answer(rig):
    rig.chat.refuses, rig.chat.busy = "Claude is still answering.", True
    rig.user("Show the dogs")
    assert rig.ended == []
    rig.chat.refuses = ""
    rig.end()
    assert [one[0] for one in rig.chat.sent] == ["Show the dogs"]


def test_a_refused_message_ends_the_conversation_with_the_reason(rig):
    rig.chat.refuses = "The chat is turned off."
    rig.user("Show the dogs")
    wait(lambda: rig.ended)
    assert rig.ended == ["The chat is turned off."]


# how it ends
def test_turning_the_chat_off_ends_it_without_a_message(rig):
    rig.chat.on = False
    rig.tell("new")
    wait(lambda: rig.ended)
    assert rig.ended == [""]


def test_silence_ends_the_conversation_counted_in_sound_received(rig, monkeypatch):
    monkeypatch.setattr(module, "IDLE", 2)
    rig.hear(QUIET, 2 * RATE // BLOCK - 1)
    assert rig.ended == []
    rig.hear(QUIET, 3)
    wait(lambda: rig.ended)
    assert rig.ended == [module.IDLE_TEXT]


def test_speaking_starts_the_two_minutes_again(rig, monkeypatch):
    monkeypatch.setattr(module, "IDLE", 2)
    rig.hear(QUIET, 50)
    rig.user("Hello there")
    rig.end()
    rig.hear(QUIET, 50)
    assert rig.ended == []


def test_a_claude_that_never_answers_does_not_keep_the_microphone_open(rig, monkeypatch):
    monkeypatch.setattr(module, "IDLE", 2)
    rig.claude("", ends=False)
    rig.hear(QUIET, 2 * RATE // BLOCK + 2)
    wait(lambda: rig.ended)
    assert rig.ended == [module.IDLE_TEXT]


@pytest.mark.parametrize("who", ["claude speaks", "a sentence is being made", "the user speaks"])
def test_the_two_minutes_do_not_run_while(rig, monkeypatch, who):
    monkeypatch.setattr(module, "IDLE", 2)
    if who == "claude speaks":
        speaking(rig)
    elif who == "a sentence is being made":
        rig.mouth.gate.clear()
        rig.claude(ANSWER)
    rig.hear(SPEECH if who == "the user speaks" else QUIET, 200)  # more than six seconds
    assert rig.ended == []


def test_a_sentence_dropped_while_it_was_made_is_not_waited_for(rig):
    rig.mouth.gate.clear()
    rig.claude("One is here. ")
    rig.talk.hush()
    rig.mouth.gate.set()
    rig.settle()
    assert rig.phase == "listening"


@pytest.mark.parametrize("words,sent", [("videos of cats", False), ("seven videos of dogs now", True)])
def test_how_much_must_be_claudes_own_to_be_ignored(rig, words, sent):
    speaking(rig)
    rig.user(words)
    assert bool(rig.chat.sent) is sent


@pytest.mark.parametrize("later,sent", [(0, False), (module.ECHO + 2, True)])
def test_claudes_words_right_after_his_sound_ended_are_still_his(rig, later, sent):
    speaking(rig)
    rig.hear(QUIET)
    rig.play(20)  # the sound is over
    rig.hear(QUIET, later)
    rig.user("videos of cats in your library")
    assert bool(rig.chat.sent) is sent


def test_a_send_refused_by_an_answer_that_just_ended_is_tried_again(rig, monkeypatch):
    send, refused = rig.chat.send, []

    def once(text, **how):
        if not refused:
            refused.append(text)
            raise ValueError("Claude is still answering.")  # and a moment later it is free
        send(text, **how)

    monkeypatch.setattr(rig.chat, "send", once)
    rig.user("Show the dogs")
    assert refused == ["Show the dogs"] and rig.chat.sent == [("Show the dogs", True, "")] and rig.ended == []


def test_an_answer_that_ends_while_the_conversation_begins_is_not_missed():
    class Ending(FakeChat):
        def state(self):
            if self.busy:
                self.busy = False
                self.tell("ended", "")
                return {"busy": True, "on": True, "installed": True}
            return super().state()

    chat = Ending()
    chat.busy = True
    rig = Rig(chat)
    rig.settle()
    rig.hear(QUIET)
    phase = rig.phase
    rig.close()
    assert phase == "listening"


def test_a_very_long_sentence_is_spoken_whole_in_parts(rig):
    text = " ".join(f"word{number}" for number in range(150)) + "."
    rig.claude(text)
    assert len(rig.texts()) > 1 and max(map(len, rig.texts())) <= speech.LONGEST
    assert " ".join(rig.texts()) == text


def test_no_sound_from_the_microphone_ends_it(monkeypatch):
    monkeypatch.setattr(module, "NO_SOUND", 0.1)
    rig = Rig()
    wait(lambda: rig.ended)
    rig.close()
    assert rig.ended == [module.NO_SOUND_TEXT]


def test_perfect_silence_shows_a_hint_until_sound_comes(rig):
    import numpy as np

    zeros = np.zeros(RATE, np.float32)
    for _ in range(module.MUTE - 1):
        rig.talk.sound(zeros, zeros)
    rig.settle()
    assert rig.talk.state()["hint"] == ""
    rig.talk.sound(zeros, zeros)
    rig.settle()
    assert rig.talk.state()["hint"] == module.MUTE_TEXT and rig.ended == []
    rig.hear(QUIET)
    assert rig.talk.state()["hint"] == ""


def test_the_level_follows_how_loud_the_user_is(rig):
    assert rig.talk.level == 0
    rig.hear(SPEECH, 3)
    assert 0 < rig.talk.level <= 1


def test_while_deaf_nothing_is_heard(rig):
    rig.talk.deaf = True
    rig.user("Show the dogs", silence=THINKS)
    assert rig.phase == "deaf" and rig.chat.sent == [] and rig.ears.looked == []


def test_going_deaf_during_a_turn_drops_it_and_claude_goes_on(rig):
    speaking(rig)
    rig.speak_up("Show the dogs")
    rig.talk.deaf = True
    rig.hear(QUIET, THINKS)
    assert rig.chat.sent == [] and rig.phase == "deaf"
    assert loudness(rig) == pytest.approx(0.5, rel=0.01)


@pytest.mark.parametrize("where", ["understanding", "speaking", "hearing"])
def test_an_error_ends_it_with_a_readable_reason(rig, where):
    if where == "understanding":
        rig.ears.fails = RuntimeError("boom")
        rig.user("Hello there")
    elif where == "speaking":
        rig.mouth.fails = RuntimeError("boom")
        rig.claude("Hello there.")
    else:
        rig.ears.deaf_fails = RuntimeError("boom")
        rig.hear(QUIET)
    wait(lambda: rig.ended)
    assert rig.ended == [module.BROKEN_TEXT] and rig.chat.listener is None


def test_closing_ends_it_once_and_lets_go_of_the_chat(rig):
    speaking(rig)
    rig.talk.close()
    rig.talk.close()
    rig.talk._thread.join(10)
    assert rig.ended == [""] and rig.chat.listener is None and not rig.speaker.busy
