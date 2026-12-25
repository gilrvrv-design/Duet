"""The lengths of an arrangement's piano notes, given back from the piece it was made of."""

from __future__ import annotations

from dataclasses import replace

from duet.music.song import Level, Song
from duet.orchestrator.difficulty import held_until
from duet.songwriter.compose.faithful import (
    LEFT_HAND_BELOW,
    in_beats,
    note_heard,
    onset,
    transposed,
    tune_of,
)

CUT_SHORT = 0.5  # a note held for less of its written length than this was not meant so


def held_as_written(source: Song, duet: Song, level: Level) -> Song:
    """``duet``, an arrangement of ``source``, with the piece's notes that the piano cuts
    short (CUT_SHORT) held as long as in ``source``: composers get a piece's keys and
    times right and its lengths wrong. Held only as long as the pianist may at ``level``
    (``held_until``); no note is moved, added, taken out or made shorter."""
    human, beats = duet.part_played_by("human"), duet.meta.beats_per_bar
    events = list(duet.events)
    notes = [in_beats(e, beats) for e in events]
    piano = [i for i, e in enumerate(events) if e.part == human]
    robot = [n for n, e in zip(notes, events, strict=True) if e.part != human]
    for i, length in sorted(
        _written_lengths(source, duet).items(), key=lambda at: notes[at[0]].start
    ):
        note, dur = notes[i], events[i].dur
        if dur < CUT_SHORT * length:
            others = [notes[j] for j in piano if j != i]
            held = max(dur, min(length, held_until(note, others, robot, level) - note.start))
            notes[i] = replace(note, end=note.start + held)
            events[i] = events[i].model_copy(update={"dur": round(held, 6)})
    return duet.with_events(events)


def _written_lengths(source: Song, duet: Song) -> dict[int, float]:
    """Where in ``duet``'s events the piano has a note of ``source`` -> how long it is
    written: as the tune's note where the piano leads, else as the accompaniment's, though
    it may be the tune's note in another octave."""
    shift, human = transposed(source, duet), duet.part_played_by("human")
    tune = {note_heard(e, shift): e.dur for e in tune_of(source)}
    under, leading = _accompaniment_lengths(source, shift), _leading(duet)
    lengths = {}
    for i, e in enumerate(duet.events):
        n = note_heard(e)
        length = (tune.get(n) if i in leading else None) or under.get(n)
        if e.part == human and length is not None:
            lengths[i] = length
    return lengths


def _accompaniment_lengths(source: Song, shift: int) -> dict[tuple[tuple[int, float], int], float]:
    """Each note of ``source``'s accompaniment, as heard ``shift`` semitones up -> its
    length: the shortest, where it is in more than one octave."""
    lengths: dict[tuple[tuple[int, float], int], float] = {}
    for e in source.part_events(source.part_played_by("human")):
        n = note_heard(e, shift)
        lengths[n] = min(e.dur, lengths.get(n, e.dur))
    return lengths


def _leading(duet: Song) -> set[int]:
    """Where in ``duet``'s events the piano's right hand leads: the highest key the piano
    starts then."""
    human = duet.part_played_by("human")
    top: dict[tuple[int, float], int] = {}
    for e in duet.part_events(human):
        top[onset(e)] = max(e.pitch, top.get(onset(e), LEFT_HAND_BELOW))
    return {i for i, e in enumerate(duet.events) if e.part == human and e.pitch == top[onset(e)]}
