"""Basic Pitch as a listener (duet.listener.basic_pitch), on synthesized keys and bottles:
it names each key pressed, chords too, and leaves out a bottle it is told of, however late
it sounds."""

import numpy as np
import pytest

from duet.conductor.perform import RealClock
from duet.instruments.profile import robot_profile
from duet.listener.basic_pitch import (
    LONGEST_LOOK,
    LOWEST,
    OVERTONES,
    RATE,
    VIRTUAL,
    BasicPitch,
    BasicPitchKeys,
    BasicPitchListener,
    BottleDelay,
    BottleTone,
    doubtful,
    has,
    started,
)
from duet.listener.mic import RobotSound
from duet.rig_sim.audio import bottle_tone, piano_tone

PRESSED_S = 0.6
ROBOT = robot_profile()
C5 = 72


@pytest.fixture(scope="module")
def model():
    return BasicPitch()


def heard(listener, *sounds, at_s=PRESSED_S, room=0.001):
    """What ``listener`` names in a room of this noise where ``sounds`` start together."""
    audio = np.random.default_rng(1).normal(0, room, round((at_s + 0.5) * RATE))
    for sound in sounds:
        start = round(at_s * RATE)
        audio[start:] += 0.35 * sound[: audio.size - start]
    notes = []
    for i in range(0, audio.size, 512):
        notes += listener.feed(audio[i : i + 512], round(i / RATE * 1e6))
    return notes


def bottle(partials=(1, 2.76, 5.4)):
    """C5's bottle, by default as the page plays it: with none of a key's overtones."""
    return bottle_tone(ROBOT.notes[ROBOT.bottle_index(C5)].hz, partials, 1.8, RATE)


def told(model, **known):
    """A listener told of C5's strike, which is heard on time."""
    strike = RobotSound(round(PRESSED_S * 1e6), C5)
    return BasicPitchListener(model, robot_sounds=[strike], delay=BottleDelay(us=0), **known)


@pytest.mark.parametrize("chord", [(60,), (60, 64, 67), (43,), (91,)])  # and past C3 to C6
def test_every_key_of_a_chord_is_named_when_it_was_pressed(model, chord):
    notes = heard(BasicPitchListener(model), *(piano_tone(p, 90, RATE) for p in chord))
    pitches = {n.pitch for n in notes}
    assert set(chord) <= pitches
    # the synthesized keys' strong overtones may be named too, and nothing else
    assert all(any(p - low in OVERTONES for low in chord) for p in pitches - set(chord))
    assert all(n.t_us == pytest.approx(PRESSED_S * 1e6, abs=40_000) for n in notes)


def test_sound_that_comes_in_a_lump_after_a_little_is_all_judged():
    looked = []

    class Looks(BasicPitchListener):
        def _look(self, new):
            looked.append(new)
            return []

    listener = Looks(model=None)
    listener.feed(np.zeros(1000), 0)  # too little for a look: carried over
    listener.feed(np.zeros(3 * RATE), round(1000 / RATE * 1e6))  # a hearing fallen behind
    assert sum(looked) + listener._new == 1000 + 3 * RATE
    assert max(looked) <= LONGEST_LOOK


def test_a_bottle_is_a_key_unless_told_of_its_strike(model):
    like_a_key = bottle((1, 2, 3))
    assert C5 in {n.pitch for n in heard(BasicPitchListener(model), like_a_key)}
    listener = told(model, tone=BottleTone())  # its tone is not known: only its strike
    assert C5 not in {n.pitch for n in heard(listener, like_a_key)}


def test_a_page_s_bottle_is_not_taken_for_its_key(model):
    assert C5 not in {n.pitch for n in heard(told(model), bottle())}


def test_a_key_pressed_as_its_own_bottle_sounds_is_what_is_left_over_the_bottle(model):
    assert C5 in {n.pitch for n in heard(told(model), bottle(), piano_tone(C5, 90, RATE))}


def test_a_tone_is_learned_as_the_least_heard_of_each_bottle():
    tone = BottleTone()
    assert not tone.left_over(C5, {2: -10})  # the first: maybe the bottle's own
    assert not tone.left_over(C5, {2: -40})  # less: the bottle's own was no more than this
    assert tone.left_over(C5, {2: -10})
    assert not tone.left_over(C5 + 2, {2: -10})  # another bottle
    assert BottleTone(VIRTUAL).left_over(C5, {2: -40})  # known from the start


def test_a_key_not_waited_for_takes_two_overtones_over_its_bottle(model):
    one, two = {2: -10, 3: -60}, {2: -10, 3: -10}
    assert BottleTone(VIRTUAL).left_over(C5, one, enough=1)
    assert not BottleTone(VIRTUAL).left_over(C5, one, enough=2)
    assert BottleTone(VIRTUAL).left_over(C5, two, enough=2)
    assert BottleTone(VIRTUAL).left_over(C5, {2: -10}, enough=2)  # all there is to judge by
    assert not BottleTone(VIRTUAL).left_over(C5, {}, enough=2)  # nothing tells them apart
    listener = told(model)
    BasicPitchKeys(listener, Recorded(np.zeros(0))).listen_for(frozenset({C5}), 0)
    assert listener.waited == {C5}


FRAME, KEY = 20, 40


def answer(start, sounding, others=()):
    """What the model says where ``KEY`` starts at ``FRAME``, and each of ``others`` too."""
    starts, sounds = np.zeros((40, 88)), np.zeros((40, 88))
    starts[FRAME, KEY], sounds[FRAME:, KEY] = start, sounding
    for other in others:
        starts[FRAME, other], sounds[FRAME:, other] = 0.9, 0.9
    return starts, sounds


@pytest.mark.parametrize(
    ("start", "sounding", "others", "is_start"),
    [
        (0.65, 0.5, [], True),
        (0.65, 0.3, [], False),
        (0.75, 0.3, [], True),  # clearly starting: it may sound faintly
        (0.75, 0.3, [KEY - 12], False),  # but not where it may be an overtone
        (0.75, 0.2, [], False),
    ],
)
def test_a_key_that_clearly_starts_may_sound_faintly(start, sounding, others, is_start):
    starts, sounds = answer(start, sounding, others)
    assert started(starts, sounds[FRAME:].max(axis=0), FRAME)[KEY] == is_start


def test_a_note_rings_on_only_if_it_sounded_well_before_its_start():
    starts, sounds = answer(0.7, 0.9)
    assert not doubtful(starts, sounds, FRAME, KEY)
    sounds[FRAME - 5 : FRAME, KEY] = 0.9  # the model hears a press a little early
    assert not doubtful(starts, sounds, FRAME, KEY)
    sounds[FRAME - 12 : FRAME, KEY] = 0.9
    assert doubtful(starts, sounds, FRAME, KEY)


def test_a_sound_no_louder_than_the_room_is_no_press(model):
    key = piano_tone(60, 90, RATE)
    assert {n.pitch for n in heard(BasicPitchListener(model), key)} >= {60}
    # as faint beside a louder room, with a model that names it all the same
    assert heard(BasicPitchListener(lambda _: loud_answer()), 0.01 * key, room=0.05) == []


def loud_answer():
    """A model sure that C4 starts at every other look's frame."""
    starts, sounds = np.zeros((172, 88)), np.ones((172, 88))
    starts[::3, 60 - LOWEST] = 0.95
    return starts, sounds


def test_the_keys_with_an_overtone_where_the_bottles_is():
    assert has(C5 - 12, C5, 2) and has(C5 - 7, C5, 2) and has(C5 + 12, C5, 2)
    assert not has(C5 - 7, C5, 3) and not has(C5 + 1, C5, 2) and not has(C5 + 24, C5, 2)


LATE_US = 240_000


def test_how_late_the_bottles_sound_is_what_most_strikes_agree_on():
    strikes = [RobotSound(i * 1_000_000, pitch) for i, pitch in enumerate((72, 74, 76, 77))]
    delay = BottleDelay()
    for i, s in enumerate(strikes):
        assert (delay.us is None) == (i < BottleDelay.ENOUGH)
        delay.start_heard(s.t_us + 90_000 * i, s.pitch, strikes)  # the pianist, on its note
        delay.start_heard(s.t_us + LATE_US + 5_000 * i, s.pitch, strikes)
    assert delay.us == pytest.approx(LATE_US, abs=15_000)


def test_a_start_may_be_any_late_bottle_until_the_delay_is_known():
    strike = RobotSound(1_000_000, C5)
    assert BottleDelay().is_bottle(1_400_000, strike)
    known = BottleDelay(us=LATE_US)
    assert known.is_bottle(strike.t_us + LATE_US, strike)
    assert not known.is_bottle(1_400_000, strike)


class Recorded:
    """A microphone that gives ``sound`` at once, then nothing."""

    def __init__(self, sound):
        self.sound = sound

    def read(self):
        sound, self.sound = self.sound, np.zeros(0, np.float32)
        return sound, 0 if sound.size else None


def test_a_practice_waits_for_a_key_heard_in_a_thread_of_its_own(model):
    audio = np.random.default_rng(1).normal(0, 0.001, RATE).astype(np.float32)
    start = round(PRESSED_S * RATE)
    audio[start:] += 0.35 * piano_tone(60, 90, RATE)[: audio.size - start]
    keys = BasicPitchKeys(BasicPitchListener(model), Recorded(audio), timeout_s=20)
    with keys.hearing():
        pressed = keys.wait_for(frozenset({60}), 0, RealClock())
    assert pressed == pytest.approx(PRESSED_S * 1e6, abs=40_000)
    assert [n.pitch for n in keys.played] == [60]


def test_what_ends_the_hearing_is_told_to_the_practice():
    class Broken:
        def read(self):
            raise ConnectionError("the board left")

    keys = BasicPitchKeys(BasicPitchListener(None), Broken(), timeout_s=20)
    with keys.hearing(), pytest.raises(ConnectionError, match="the board left"):
        keys.wait_for(frozenset({60}), 0, RealClock())
