"""Synthetic recordings of the Record step's script (duet.listener.recording), as the
Microphone page and the Hub would make them on a rig: the keys lit in turn, a pianist
playing each a moment after it lights, and with bottles, each bottle sounding when the
page plays it (late by the speaker's delay). The regression recording in tests/data/hearing
is one of them (``regression``)."""

from __future__ import annotations

import numpy as np

from duet.instruments.profile import robot_profile
from duet.listener.keyboard import KeyboardSound, KeyLearner
from duet.listener.recording import GAP_MS, SCRIPT, Played, Recording, Struck
from duet.music.pitch import HEARD_RANGE, midi_to_hz
from duet.rig_sim.audio import bottle_tone, piano_tone

RATE = 22050  # the rig's microphone's, as its ears hear
PLAYED_S = 0.65  # the pianist plays each key this long after it lights
C3 = 48
# A small keyboard's speaker playing C3 thinly: its odd overtones under a tenth of its even
# ones, as of the octave above (tests/test_keyboard_sound.py's WEAK_THIRD).
WEAK_THIRD = (0.2, 1, 0.2, 0.3, 0.15)


def key_step(pitch: int) -> int:
    """The script's step that lights ``pitch`` alone."""
    return pitch - HEARD_RANGE[0]


def chord_step(pitches: tuple[int, ...]) -> int:
    return next(i for i, s in enumerate(SCRIPT) if s.pitches == pitches)


SILENCE = len(SCRIPT) - 1


def thin(pitch: int, seconds: float = 1.2) -> np.ndarray:
    """A key whose odd overtones are weak, struck and dying away."""
    t = np.arange(round(seconds * RATE)) / RATE
    f = midi_to_hz(pitch)
    wave = sum(a * np.sin(2 * np.pi * f * (k + 1) * t) for k, a in enumerate(WEAK_THIRD))
    return 0.3 * wave * np.exp(-t / 0.6) * np.minimum(1, t / 0.002)


def tone(pitch: int, thin_keys: frozenset[int]) -> np.ndarray:
    return thin(pitch) if pitch in thin_keys else piano_tone(pitch, 90, RATE)


def synthetic(
    steps: list[int],
    *,
    with_bottles: bool,
    thin_keys: frozenset[int] = frozenset(),
    unplayed: frozenset[int] = frozenset(),
    speaker_delay_s: float = 0.0,
    keyboard: KeyboardSound | None = None,
    lead_s: float = 0.5,
) -> Recording:
    """The script's ``steps`` as recorded: each lit in turn (after ``lead_s`` of the room),
    its keys played ``PLAYED_S`` after (but those ``unplayed``; ``thin_keys`` thinly), and
    with bottles, each sounding ``speaker_delay_s`` after the Hub heard of it."""
    robot = robot_profile()
    starts, t = [], lead_s
    for i in steps:
        starts.append(t)
        t += (SCRIPT[i].ms + GAP_MS) / 1000
    audio = np.random.default_rng(1).normal(0, 0.002, round((t + 0.5) * RATE))

    def add(sound: np.ndarray, at_s: float) -> None:
        start = round(at_s * RATE)
        audio[start : start + sound.size] += sound[: audio.size - start]

    bottles = []
    for i, at in zip(steps, starts, strict=True):
        for pitch in SCRIPT[i].pitches:
            if pitch not in unplayed:
                add(tone(pitch, thin_keys), at + PLAYED_S)
        for cue in SCRIPT[i].bottles if with_bottles else ():
            bottle = robot.notes[robot.bottle_index(cue.pitch)]
            decay_s = robot.sound.decay_ms / 1000
            sound = 0.5 * bottle_tone(bottle.hz, robot.sound.partials, decay_s, RATE)
            add(sound, at + cue.at_ms / 1000 + speaker_delay_s)
            bottles.append(Struck(cue.pitch, round(at + cue.at_ms / 1000, 6), i))
    ends = [*starts[1:], audio.size / RATE]
    played = tuple(
        Played(i, SCRIPT[i].pitches, at, end)
        for i, at, end in zip(steps, starts, ends, strict=True)
    )
    sound = np.round(np.clip(audio, -1, 32767 / 32768) * 32768).astype(np.int16)
    return Recording(
        RATE, sound, with_bottles, played, tuple(bottles), "piano-1", robot.id, keyboard, "abc123"
    )


def learned(pitch: int, thin_keys: frozenset[int]) -> KeyboardSound:
    """The keyboard with ``pitch`` learned from one press of it, as the Learn step learns it."""
    audio = np.random.default_rng(2).normal(0, 0.002, RATE * 2)
    sound = tone(pitch, thin_keys)
    audio[RATE // 2 : RATE // 2 + sound.size] += sound[: audio.size - RATE // 2]
    learner = KeyLearner(RATE, pitch)
    for start in range(0, audio.size, 512):
        key = learner.feed(audio[start : start + 512].astype(np.float32), round(start / RATE * 1e6))
        if key is not None:
            return KeyboardSound({pitch: key})
    raise AssertionError(f"{pitch} was not learned")


THIN_C3 = frozenset({C3})
# The regression case, short to keep it small: a thin C3, C5 with a bottle on its note, and
# the room; with bottles, heard late by the speaker's delay, and C3 learned.
REGRESSION_STEPS = [key_step(C3), key_step(72), SILENCE]


def regression() -> Recording:
    return synthetic(
        REGRESSION_STEPS,
        with_bottles=True,
        thin_keys=THIN_C3,
        speaker_delay_s=0.12,
        keyboard=learned(C3, THIN_C3),
    )
