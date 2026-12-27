"""Pitch maths: note names, MIDI numbers, frequencies and cents.

This is the only place that knows how pitch names map to numbers (DRY).
"""

from __future__ import annotations

import math
import re

A4_MIDI = 69
A4_HZ = 440.0

_STEPS = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
_ACCIDENTALS = {"": 0, "#": 1, "##": 2, "b": -1, "bb": -2}
# Pitch-class names, as the project spells them everywhere: notes, keys and chords.
PITCH_CLASSES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
# Intervals (semitones, in any octave) that clash when two notes sound together: a
# semitone, a tritone, a major seventh.
CLASHING = frozenset({1, 6, 11})
_NAME_RE = re.compile(r"^([A-Ga-g])(##|#|bb|b)?(-?\d+)$")


class PitchError(ValueError):
    """Raised when a pitch name or number is not valid."""


PIANO_RANGE = (21, 108)  # A0..C8: a full piano's keys
COMFORTABLE_RANGE = (48, 84)  # C3..C6: where a pianist plays without stretching
# The keys a rig's own ears name (the board's duet_hearing: its kPianoLow and kPianoHigh,
# checked against it). The Hub's listeners hear a full piano's (duet.listener.rig_ears,
# ``keys_heard``).
HEARD_RANGE = COMFORTABLE_RANGE
# The keys a rig's own ears hear when they are waited for by name: C2..C7. Of recorded
# piano notes, all from C3 up and most of C2 to B2; few below or above.
WAITED_RANGE = (36, 96)


def name_to_midi(name: str) -> int:
    """Convert scientific pitch notation (``"C4"``, ``"F#5"``, ``"Bb3"``) to a MIDI number.

    C4 is middle C (MIDI 60).
    """
    match = _NAME_RE.match(name.strip())
    if not match:
        raise PitchError(f"not a pitch name: {name!r}")
    letter, accidental, octave = match.groups()
    midi = (int(octave) + 1) * 12 + _STEPS[letter.upper()] + _ACCIDENTALS[accidental or ""]
    if not 0 <= midi <= 127:
        raise PitchError(f"pitch out of MIDI range: {name!r}")
    return midi


def midi_to_name(midi: int) -> str:
    """Convert a MIDI number to a pitch name, spelled with sharps."""
    if not 0 <= midi <= 127:
        raise PitchError(f"MIDI number out of range: {midi}")
    return f"{PITCH_CLASSES[midi % 12]}{midi // 12 - 1}"


def to_midi(pitch: str | int) -> int:
    """Accept a pitch name or a MIDI number and return a MIDI number."""
    if isinstance(pitch, bool):
        raise PitchError(f"not a pitch: {pitch!r}")
    if isinstance(pitch, int):
        midi_to_name(pitch)  # range check
        return pitch
    return name_to_midi(pitch)


def midi_to_hz(midi: float) -> float:
    """Equal-tempered frequency of a (possibly fractional) MIDI number."""
    return A4_HZ * 2.0 ** ((midi - A4_MIDI) / 12.0)


def hz_to_midi(hz: float) -> float:
    """Fractional MIDI number for a frequency."""
    if hz <= 0:
        raise PitchError(f"frequency must be positive: {hz}")
    return A4_MIDI + 12.0 * math.log2(hz / A4_HZ)


def cents_between(hz_a: float, hz_b: float) -> float:
    """Signed distance from ``hz_a`` to ``hz_b`` in cents."""
    return 1200.0 * math.log2(hz_b / hz_a)


def is_black_key(midi: int) -> bool:
    return midi % 12 in (1, 3, 6, 8, 10)


def coverage(pitches: list[int], available: list[int]) -> float:
    if not pitches:
        return 1.0
    return sum(p in available for p in pitches) / len(pitches)


def best_transpose(
    pitches: list[int], available: list[int], max_shift: int = 24, step: int = 1
) -> int:
    """Shift (semitones, a multiple of ``step``) that puts the most melody notes on the
    instrument; smaller shifts win ties."""
    return max(
        range(-max_shift, max_shift + 1, step),
        key=lambda k: (coverage([p + k for p in pitches], available), -abs(k), k < 0),
    )


def fold_into(pitch: int, available: list[int]) -> int:
    """``pitch`` moved onto ``available``: its own pitch class in the nearest octave if
    there is one, else the nearest available pitch (lower on a tie)."""
    same_class = [p for p in available if p % 12 == pitch % 12]
    return min(same_class or available, key=lambda p: (abs(p - pitch), p))
