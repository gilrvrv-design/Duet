"""A song's harmony (spec §5.14.3 FR-A21): the key and a chord per bar, read from its notes,
for the bottles' second voice. No piano part is written from them: a left hand is only ever
chosen from a piece's own accompaniment (duet.orchestrator.left_hand).

A note here is (start, duration, pitch), times in beats from the song's start.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np

from duet.music.pitch import PITCH_CLASSES
from duet.music.track import TrackNote

Note = tuple[float, float, int]
Chord = tuple[str, tuple[int, ...]]  # name, pitch classes (root first)

LEFT_VEL = 70  # the left hand's loudness, softer than the tune
PIANIST_LEVEL = 1  # the part a beginner starts with
# The diatonic triads a bar is read as: (root offset from tonic, is minor).
MAJOR_TRIADS = ((0, False), (5, False), (7, False), (9, True), (2, True))  # I IV V vi ii
MINOR_TRIADS = (
    (0, True),
    (5, True),
    (7, False),
    (8, False),
    (3, False),
    (10, False),
)  # i iv V VI III VII
_MAJOR = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
_MINOR = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])


def key_of(weighted: Sequence[tuple[int, float]]) -> tuple[str, int, str]:
    """Krumhansl-Schmuckler key estimate from (pitch, duration) pairs: (name, tonic pitch
    class, mode)."""
    histogram = np.zeros(12)
    for pitch, duration in weighted:
        histogram[pitch % 12] += duration
    if not histogram.any():
        return "C major", 0, "major"
    _, tonic, mode = max(
        (
            (np.corrcoef(histogram, np.roll(profile, tonic))[0, 1], tonic, mode)
            for tonic in range(12)
            for mode, profile in (("major", _MAJOR), ("minor", _MINOR))
        ),
        key=lambda r: r[0],
    )
    return f"{PITCH_CLASSES[tonic]} {mode}", tonic, mode


def _triad(root: int, minor: bool) -> tuple[int, int, int]:
    return (root % 12, (root + (3 if minor else 4)) % 12, (root + 7) % 12)


def bar_chords(
    notes: Sequence[Note], tonic: int, mode: str, bars: int, beats_per_bar: int
) -> list[Chord | None]:
    """For each bar, the triad of the key that covers the most sounding time; None for a
    bar with no notes. Ties go to the earlier chord in the list (tonic first)."""
    options = [
        (f"{PITCH_CLASSES[(tonic + r) % 12]}{'m' if minor else ''}", _triad(tonic + r, minor))
        for r, minor in (MAJOR_TRIADS if mode == "major" else MINOR_TRIADS)
    ]
    chords: list[Chord | None] = []
    for bar in range(bars):
        weight = [0.0] * 12
        for start, dur, pitch in notes:
            if bar * beats_per_bar <= start < (bar + 1) * beats_per_bar:
                weight[pitch % 12] += dur
        chords.append(
            max(options, key=lambda o: sum(weight[pc] for pc in o[1])) if any(weight) else None
        )
    return chords


def harmony(notes: Sequence[TrackNote], beats_per_bar: int) -> tuple[str, list[Chord | None]]:
    """The key of ``notes`` and the chord of each bar (None: a bar with no notes)."""
    key, tonic, mode = key_of([(n.pitch, n.dur) for n in notes])
    bars = int(max(n.beat for n in notes) // beats_per_bar) + 1
    sounding = [(n.beat, n.dur, n.pitch) for n in notes]
    return key, bar_chords(sounding, tonic, mode, bars, beats_per_bar)
