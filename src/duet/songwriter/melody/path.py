"""The melody as the best line through the notes (``best_line``)."""

from __future__ import annotations

import numpy as np

from duet.songwriter.melody.notes import OVERLAP, TOGETHER, Notes, highest_by

LEAN = 0.5  # added to each note's evidence: rather a note too many than too few
NOTES_A_BAR = 1  # a line with fewer, over the bars with notes, is no melody
ONSETS_BESIDE = 0.1  # where all chances are low: the share of the onsets taken not to be its
LEAP = 0.05  # what each semitone of a step past a whole tone costs
STEP = 2  # semitones
REST_BEATS = 16  # after a rest this long, the line starts afresh
FEW = 4  # no more notes than this before or after such a rest are no line


def best_line(notes: Notes, chance: np.ndarray) -> list[int]:
    """The positions of the notes, one at a time, with the most evidence for them:
    ``chance`` is each note's of being the melody's. In music unlike what the chances were
    learned from every one may be low, though the highest are still the melody's: a line of
    fewer than NOTES_A_BAR is found again, each note judged against the likeliest ones of
    the piece."""
    chance = np.clip(chance, 1e-3, 1 - 1e-3)
    evidence = np.log(chance / (1 - chance))
    line = _line(notes, evidence + LEAN, 0, len(notes))
    if len(line) >= NOTES_A_BAR * len(np.unique(notes.bar_of(notes.bar))):
        return line
    likeliest = list(highest_by(notes.slot.tolist(), evidence.__getitem__).values())
    usual = np.quantile(evidence[likeliest], ONSETS_BESIDE)
    return _line(notes, evidence - usual + LEAN, 0, len(notes))


def _line(notes: Notes, evidence: np.ndarray, first: int, stop: int) -> list[int]:
    """The best line within ``first``:``stop``, and those before and after it where it
    leaves a long rest."""
    start, end, pitch = notes.start, notes.end, notes.pitch
    best, before = evidence.copy(), np.full(len(notes), -1)
    for i in range(first, stop):
        near = np.arange(max(first, np.searchsorted(start, start[i] - REST_BEATS)), i)
        over = end[near] <= start[i] + np.maximum(OVERLAP, 0.5 * notes.dur[near])
        near = near[(start[near] < start[i] - TOGETHER) & over]
        if len(near):
            leap = np.maximum(np.abs(pitch[near] - pitch[i]) - STEP, 0)
            line = best[near] - LEAP * leap
            if line.max() > 0:
                best[i] += line.max()
                before[i] = near[line.argmax()]
    at = first + int(best[first:stop].argmax())
    line = []
    while at >= 0:
        line.append(at)
        at = int(before[at])
    line.reverse()
    earlier = int(np.searchsorted(start, start[line[0]] - REST_BEATS))
    later = int(np.searchsorted(start, start[line[-1]] + REST_BEATS, side="right"))
    if earlier - first > FEW:
        line = _line(notes, evidence, first, earlier) + line
    if stop - later > FEW:
        line = line + _line(notes, evidence, later, stop)
    return line
