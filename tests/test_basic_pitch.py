"""Basic Pitch as a listener (duet.listener.basic_pitch), on synthesized keys and bottles:
it names each key pressed, chords too, and leaves out a bottle it is told of, however late
it sounds."""

import numpy as np
import pytest

from duet.instruments.profile import robot_profile
from duet.listener.basic_pitch import RATE, BasicPitch, BasicPitchListener, BottleDelay
from duet.listener.mic import RobotSound
from duet.rig_sim.audio import bottle_tone, piano_tone

PRESSED_S = 2.2  # past the two seconds it only listens
ROBOT = robot_profile()
C5 = 72


@pytest.fixture(scope="module")
def model():
    return BasicPitch()


def heard(listener, *sounds, at_s=PRESSED_S):
    """What ``listener`` names in a quiet room where ``sounds`` start together at ``at_s``."""
    audio = np.random.default_rng(1).normal(0, 0.001, round((at_s + 0.5) * RATE))
    for sound in sounds:
        start = round(at_s * RATE)
        audio[start:] += 0.35 * sound[: audio.size - start]
    notes = []
    for i in range(0, audio.size, 512):
        notes += listener.feed(audio[i : i + 512], round(i / RATE * 1e6))
    return notes


@pytest.mark.parametrize("chord", [(60,), (60, 64, 67)])
def test_every_key_of_a_chord_is_named_when_it_was_pressed(model, chord):
    notes = heard(BasicPitchListener(model), *(piano_tone(p, 90, RATE) for p in chord))
    assert sorted(n.pitch for n in notes) == sorted(chord)
    assert all(n.t_us == pytest.approx(PRESSED_S * 1e6, abs=40_000) for n in notes)


def test_a_bottle_is_a_key_unless_told_of_its_strike(model):
    bottle = bottle_tone(ROBOT.notes[ROBOT.bottle_index(C5)].hz, ROBOT.sound.partials, 1.8, RATE)
    assert C5 in {n.pitch for n in heard(BasicPitchListener(model), bottle)}
    strike = RobotSound(round(PRESSED_S * 1e6), C5)
    told = BasicPitchListener(model, robot_sounds=[strike])
    assert C5 not in {n.pitch for n in heard(told, bottle)}


def test_the_first_two_seconds_name_nothing(model):
    assert heard(BasicPitchListener(model), piano_tone(60, 90, RATE), at_s=0.6) == []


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
