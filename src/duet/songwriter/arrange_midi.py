"""A MIDI file arranged for the duet by rules (docs/design/arranging.md, step 1), rather
than split as written:

1. The bottles take the melody line: the top note of each onset, but not one that starts
   under a higher note of the line still sounding (the classic "skyline": what starts
   under a held melody note is accompaniment).
2. The whole song moves to the key that puts the most of that line on the bottles; repair
   folds and drops what is still off them, as for any song.
3. The pianist's part is written anew from the chords of every note, at a level, below
   the bottles (duet.songwriter.accompaniment).

Measured on 30 POP909 songs merged into one track (their MELODY track as the answer):
the line finds 86% of the melody notes, and 48% of its notes are melody; the top note of
every onset finds 97%, with 36%. The "closest-pitch" rule (Dong et al., Arranger, ISMIR
2021) did worse on both counts, 76% and 40%.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from duet.instruments.profile import robot_profile
from duet.music.pitch import best_transpose, name_to_midi
from duet.music.song import Duo
from duet.music.timing import position
from duet.songwriter.accompaniment import PIANIST_RANGE, bar_chords, key_of, pianist_part

PIANIST_LEVEL = 1  # the part a beginner starts with
LEGATO_BEATS = 1 / 8  # a line note this close to its end has ended (players overlap notes)


@dataclass(frozen=True)
class Placed:
    start: float  # beats from the start
    dur: float
    pitch: int
    vel: int


@dataclass(frozen=True)
class Arranged:
    events: list[dict]
    key: str
    transpose: int  # semitones the whole song moved


def arrange(notes: Sequence[Placed], beats_per_bar: int, duo: Duo) -> Arranged:
    line = melody_line(notes)
    shift = best_transpose(
        [notes[i].pitch for i in line], robot_profile(duo.bot_instrument).pitches
    )
    moved = [Placed(n.start, n.dur, n.pitch + shift, n.vel) for n in notes]
    events = [
        {
            "part": duo.bot,
            **position(moved[i].start, beats_per_bar),
            "dur": moved[i].dur,
            "pitch": moved[i].pitch,
            "vel": moved[i].vel,
        }
        for i in line
    ]
    key, tonic, mode = key_of([(n.pitch, n.dur) for n in moved])
    bars = int(max(n.start for n in moved) // beats_per_bar) + 1
    sounding = [(n.start, n.dur, n.pitch) for n in moved]
    chords = bar_chords(sounding, tonic, mode, bars, beats_per_bar)
    low, high = (name_to_midi(p) for p in PIANIST_RANGE)
    events += pianist_part(duo.human, chords, PIANIST_LEVEL, low, high, beats_per_bar)
    return Arranged(events, key, shift)


def melody_line(notes: Sequence[Placed]) -> list[int]:
    """The indices of the melody's notes, in time order: at most one per onset."""
    onsets: dict[float, list[int]] = defaultdict(list)
    for i, n in enumerate(notes):
        onsets[n.start].append(i)
    line: list[int] = []
    for start in sorted(onsets):
        candidates = onsets[start]
        if line:
            last = notes[line[-1]]
            if start < last.start + last.dur - LEGATO_BEATS:  # under the held note: hidden
                candidates = [i for i in candidates if notes[i].pitch > last.pitch]
        if candidates:
            line.append(max(candidates, key=lambda i: notes[i].pitch))
    return line
