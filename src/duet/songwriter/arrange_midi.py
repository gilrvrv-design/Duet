"""A MIDI file arranged for the duet by rules (docs/design/arranging.md, step 1), rather
than split as written:

1. The bottles take the melody line: the top note of each onset, but not one that starts
   under a higher note of the line still sounding (the classic "skyline": what starts
   under a held melody note is accompaniment), nor one more than an octave below the
   line's recent notes (where the tune rests, the accompaniment under it is the top),
   unless the line has been silent two bars (the tune itself moved down).
2. The whole song moves to the key that puts the most of that line on the bottles; repair
   folds and drops what is still off them, as for any song.
3. The pianist's part is written anew from the chords of every note, at a level, below
   the bottles (duet.songwriter.accompaniment).

Measured on POP909 songs merged into one track (their MELODY track as the answer), songs
1-30 to choose the rules and 31-60 to check them: the line finds 86% and 93% of the
melody notes, and 55% and 61% of its notes are melody; the top note of every onset finds
97% and 95%, with 36% and 54%. The "closest-pitch" rule (Dong et al., Arranger, ISMIR
2021) did worse (songs 1-30: 76% and 40%), and so did leaving out notes much softer than
the line's (songs 31-60: 68% of the melody found).
"""

from __future__ import annotations

import statistics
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
RECENT_NOTES = 8  # the line's register: the median of this many of its latest notes
BELOW_SEMITONES = 12  # a note further below it is accompaniment
SILENT_BEATS = 8  # after this long without a note, the line takes any register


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
            top = max(candidates, key=lambda i: notes[i].pitch)
            if not _below_the_line(notes, line, notes[top]):
                line.append(top)
    return line


def _below_the_line(notes: Sequence[Placed], line: list[int], note: Placed) -> bool:
    """Whether ``note`` is more than BELOW_SEMITONES below the line's register: the median
    of its latest RECENT_NOTES notes since it was last silent SILENT_BEATS (until it has
    that many, any note is in it)."""
    recent: list[int] = []
    after = note
    for i in reversed(line):
        if after.start - (notes[i].start + notes[i].dur) > SILENT_BEATS:
            break
        recent.append(notes[i].pitch)
        if len(recent) == RECENT_NOTES:
            return note.pitch < statistics.median(recent) - BELOW_SEMITONES
        after = notes[i]
    return False
