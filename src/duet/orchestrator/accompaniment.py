"""A pianist's part written from a song's harmony (spec §5.14.3 FR-A22): the key, a
chord per bar, and a simple accompaniment at a level. Used for a duet
arranged by rules (duet.songwriter.arrange_midi) and for a song on the piano alone
(duet.orchestrator.for_piano).

A note here is (start, duration, pitch), times in beats from the song's start.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np

from duet.music.pitch import PITCH_CLASSES
from duet.music.track import TrackNote

Note = tuple[float, float, int]
Chord = tuple[str, tuple[int, ...]]  # name, pitch classes (root first)

PIANIST_LEVEL = 1  # the part a beginner starts with
PIANIST_RANGE = ("C3", "C5")  # below the bottles: the two parts stay apart
# Diatonic triads used for simple accompaniment: (root offset from tonic, is minor).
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


def nearest(pitch_classes, near: int, low: int, high: int) -> int:
    """The pitch in [low, high] with one of the pitch classes, closest to ``near``."""
    candidates = [p for p in range(low, high + 1) if p % 12 in pitch_classes]
    return min(candidates, key=lambda p: (abs(p - near), p)) if candidates else low


def _above(pitch_class: int, root: int, low: int, high: int) -> int:
    """The pitch of ``pitch_class`` nearest above ``root`` within an octave, else, past
    ``high``, the nearest below it, on [low, high]."""
    up = root + (pitch_class - root) % 12
    return up if up <= high else nearest({pitch_class}, root, low, high)


def pianist_part(
    part: str,
    chords: Sequence[Chord | None],
    difficulty: int,
    low: int,
    high: int,
    beats_per_bar: int,
) -> list[dict]:
    """Simple accompaniment with smooth voice leading (each note is the chord tone nearest
    the previous one); a bar without a chord is a rest.

    Level 1: one chord tone held for the bar. Level 2-3: the chord's root for the first half
    of the bar and its fifth for the second, as a bass line walks. Level 4-5: the full triad
    on each half bar, its root nearest the previous note and the others the nearest above
    it, or below where the keys end (an inversion): every chord tone is in an octave of
    keys.
    """
    half = (beats_per_bar + 1) // 2  # 3/4: beats 1 and 3
    halves = [(1, half), (1 + half, beats_per_bar - half)] if beats_per_bar > 1 else [(1, 1)]
    first_chord = next((c for c in chords if c), None)
    previous = nearest({first_chord[1][0]}, (low + high) // 2, low, high) if first_chord else low
    events = []
    for bar, chord in enumerate(chords, start=1):
        if chord is None:
            continue
        triad = chord[1]
        first = nearest(set(triad), previous, low, high)
        if difficulty <= 1:
            notes = [(1, beats_per_bar, [first])]
        elif difficulty <= 3:
            root = nearest({triad[0]}, previous, low, high)
            fifth = nearest({triad[2]}, root, low, high)
            notes = [
                (beat, dur, [p]) for (beat, dur), p in zip(halves, (root, fifth), strict=False)
            ]
        else:
            root = nearest({triad[0]}, previous, low, high)
            voicing = sorted({root, *(_above(pc, root, low, high) for pc in triad[1:])})
            notes = [(beat, dur, voicing) for beat, dur in halves]
        previous = notes[-1][2][0]
        for beat, dur, pitches in notes:
            events += [
                {"part": part, "bar": bar, "beat": beat, "dur": dur, "pitch": p, "vel": 70}
                for p in pitches
            ]
    return events
