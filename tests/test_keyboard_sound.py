"""A keyboard's own sound (duet.listener.keyboard): a key learned from one press of it is
heard by its own bar, in wait mode (ExpectedNotes) and when named (MicListener), and is
still told from the key above and from its neighbouring semitones; an unlearned key keeps
a typical piano's bar."""

import numpy as np
import pytest

from duet.listener.expected import TYPICAL, ExpectedNotes, Ratios
from duet.listener.keyboard import (
    FLOOR,
    KeyboardSound,
    KeyLearner,
    KeySound,
    MemoryKeyboards,
)
from duet.listener.mic import MicListener
from duet.music.pitch import midi_to_hz
from duet.rig_sim.audio import piano_tone

SR = 22050
B2, C3, CS3, D3, C4, E4 = 47, 48, 49, 50, 60, 64
# A small keyboard's speaker playing C3 thinly: its fundamental or its third overtone
# weak, so its odd overtones are under a tenth of its even ones, as of the octave above.
WEAK_THIRD = (0.2, 1, 0.2, 0.3, 0.15)
WEAK_FUNDAMENTAL = (0.05, 1, 0.2, 0.3, 0.15)
THIN = pytest.mark.parametrize("overtones", [WEAK_THIRD, WEAK_FUNDAMENTAL])


def tone(pitch: int, overtones, seconds: float = 1.2) -> np.ndarray:
    """A key with overtones of these amplitudes, struck and dying away."""
    t = np.arange(round(seconds * SR)) / SR
    f = midi_to_hz(pitch)
    wave = sum(a * np.sin(2 * np.pi * f * (k + 1) * t) for k, a in enumerate(overtones))
    return 0.3 * wave * np.exp(-t / 0.6) * np.minimum(1, t / 0.002)


def room(sound: np.ndarray, at_s: float = 0.5, seconds: float = 2.0) -> np.ndarray:
    """A quiet room in which ``sound`` starts at ``at_s``."""
    audio = np.random.default_rng(1).normal(0, 0.002, round(seconds * SR))
    start = round(at_s * SR)
    audio[start : start + sound.size] += sound[: audio.size - start]
    return audio.astype(np.float32)


def piano(pitch: int) -> np.ndarray:
    return room(piano_tone(pitch, 90, SR))


def blocks(audio: np.ndarray):
    """``audio`` in blocks as a microphone gives it, each with its start time."""
    for start in range(0, audio.size, 512):
        yield audio[start : start + 512], round(start / SR * 1e6)


def heard(audio: np.ndarray, pitch: int, keyboard=None) -> bool:
    ears = ExpectedNotes(SR, keyboard=keyboard)
    ears.expect([pitch], 0)
    for samples, t0 in blocks(audio):
        ears.feed(samples, t0)
    return pitch in ears.heard


def named(audio: np.ndarray, keyboard=None) -> list[int]:
    listener = MicListener(SR, keyboard=keyboard)
    return [n.pitch for samples, t0 in blocks(audio) for n in listener.feed(samples, t0)]


def learned(audio: np.ndarray, pitch: int) -> KeySound | None:
    learner = KeyLearner(SR, pitch)
    for samples, t0 in blocks(audio):
        if (key := learner.feed(samples, t0)) is not None:
            return key
    return None


def keyboard_with(pitch: int, audio: np.ndarray) -> KeyboardSound:
    return KeyboardSound().with_key(pitch, learned(audio, pitch))


@THIN
def test_a_thin_low_key_is_not_heard_as_a_typical_piano_s_but_is_once_learned(overtones):
    thin = room(tone(C3, overtones))
    assert not heard(thin, C3)
    assert named(thin) == [C4]  # taken for the octave above
    keyboard = keyboard_with(C3, thin)
    assert heard(thin, C3, keyboard)
    assert named(thin, keyboard) == [C3]


@THIN
def test_once_learned_the_key_above_and_the_neighbours_are_still_not_it(overtones):
    keyboard = keyboard_with(C3, room(tone(C3, overtones)))
    for other in (C4, CS3, D3, B2):
        assert not heard(piano(other), C3, keyboard), other
    assert named(piano(C4), keyboard) == [C4]


@THIN
def test_a_learned_key_s_bar_is_half_what_it_measured_within_the_floor(overtones):
    key = learned(room(tone(C3, overtones)), C3)
    assert not key.typical
    assert key.bar.odd == pytest.approx(key.measured.odd / 2)
    assert FLOOR.odd < key.bar.odd < TYPICAL.odd
    # what it measured well above a typical piano's bar: the bar stays a typical piano's
    assert (key.bar.match, key.bar.octave, key.bar.share) == (
        TYPICAL.match, TYPICAL.octave, TYPICAL.share
    )  # fmt: skip


def test_the_bar_is_never_stricter_than_a_typical_piano_s_nor_under_the_floor():
    assert KeySound(Ratios(1e6, 1e6, 1e6, 1.0)).bar == TYPICAL
    assert KeySound(Ratios(0, 0, 0, 0)).bar == FLOOR


def test_another_key_s_press_teaches_nothing():
    """Learning C3, a press of C4 or a semitone away is not taken for it."""
    for other in (C4, CS3):
        assert learned(piano(other), C3) is None
    assert learned(room(np.zeros(0)), C3) is None  # nobody plays


def test_a_piano_key_learned_sounds_typical_and_unlearned_keys_keep_the_typical_bar():
    key = learned(piano(C3), C3)
    assert key.typical
    keyboard = KeyboardSound().with_key(C3, key)
    assert keyboard.bar(C4) == TYPICAL and not keyboard.knows(C4)
    assert heard(piano(E4), E4, keyboard) and not heard(piano(C4), E4, keyboard)


def test_a_keyboard_survives_json_and_is_kept_by_device_id():
    keyboard = keyboard_with(C3, room(tone(C3, WEAK_THIRD)))
    assert KeyboardSound.from_dict(keyboard.to_dict()) == keyboard
    kept = MemoryKeyboards()
    assert kept.sound("piano-1") is None
    kept.learned("piano-1", C3, keyboard.keys[C3])
    kept.learned("piano-1", C4, learned(piano(C4), C4))
    assert set(kept.sound("piano-1").keys) == {C3, C4} and kept.sound("rig-2") is None
