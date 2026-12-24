"""A pianist's part brought onto fewer keys than it was written for, passage by passage.

A note moved alone to another octave breaks the tune it is in: a step becomes a leap. So
notes move in passages, each as long as the keys allow, by whole octaves: inside one,
every interval stays as written. Each hand has passages of its own (``hands``), and one
begins where it is heard least: after a rest, or where the tune leaps anyway
(``onto_keys``).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, replace
from itertools import groupby, pairwise
from statistics import mean, quantiles
from typing import Literal

OCTAVE = 12
SHIFTS = range(-10, 11)  # whole octaves: enough to bring any MIDI pitch to any key
OVERLAP_BEATS = 1 / 8  # notes of one line overlap by no more (players hold them over)
REST_BEATS = 0.5  # a hand silent this long rests
# What a hand's moves cost, against each other: the fewest passages, then the best places
NEW_PASSAGE = 4.0  # a passage that begins in the middle of a line
AFTER_A_REST = 1.0  # or after a rest
AWAY = 0.1  # each onset, for each octave it is from where it was written
ON_A_HELD_KEY = 1.0  # each note on a key the other hand holds then
HAND_FOLLOWS = 0.3  # how far a hand's place moves toward the notes it plays


@dataclass(frozen=True)
class Note:
    """A key held from ``start`` to ``end``, in beats."""

    start: float
    end: float
    pitch: int


@dataclass(frozen=True)
class _Onset:
    """The notes one hand strikes together: which they are, the notes themselves, and
    until when the hand is busy (its earlier notes too)."""

    start: float
    busy_until: float
    notes: tuple[int, ...]
    struck: tuple[Note, ...]

    @property
    def place(self) -> float:
        """Where the hand is: the middle of its notes."""
        return mean(n.pitch for n in self.struck)


def onto_keys(
    notes: Sequence[Note], keys: range, hand: Literal["left", "right"] | None
) -> list[int | None]:
    """The pitch each of ``notes`` is played at on ``keys`` (an octave of them at least),
    and None for one left out: moved, it would sound on a key another note holds then. Of
    two such notes the right hand's stays, which mostly has the tune; of one hand's, the
    one not moved, else the earlier. A chord moves whole, but for the notes of one too
    wide for the keys. ``hand``: the one that plays them all; None: either may."""
    pitches: list[int | None] = [n.pitch for n in notes]
    placed = _Held()
    by_hand = [list(range(len(notes)))] if hand else hands(notes)
    for played in by_hand:  # the left first: the right keeps off what it holds
        onsets = _onsets(notes, played)
        for onset, octaves in zip(onsets, _passages(onsets, keys, placed), strict=True):
            for i in onset.notes:
                pitches[i] = folded_onto(notes[i].pitch + OCTAVE * octaves, keys)
        for i in played:
            placed.hold(replace(notes[i], pitch=pitches[i]))
    kept = {False: _Held(), True: _Held()}  # the notes that stay, those moved apart
    for played in reversed(by_hand):
        for i in sorted(played, key=lambda i: (pitches[i] != notes[i].pitch, notes[i].start)):
            note, moved = replace(notes[i], pitch=pitches[i]), pitches[i] != notes[i].pitch
            # two notes neither of which moved are as written, on one key or not
            if kept[True].holds(note) or (moved and kept[False].holds(note)):
                pitches[i] = None
            else:
                kept[moved].hold(note)
    return pitches


class _Held:
    """Which keys are held when, by the notes given it."""

    def __init__(self) -> None:
        self._by_key: dict[int, list[Note]] = defaultdict(list)

    def hold(self, note: Note) -> None:
        self._by_key[note.pitch].append(note)

    def holds(self, note: Note) -> bool:
        """Whether ``note``'s key is held at any time ``note`` sounds."""
        return any(n.start < note.end and note.start < n.end for n in self._by_key[note.pitch])


def folded_onto(pitch: int, keys: range) -> int:
    """``pitch`` moved by whole octaves to its nearest octave on ``keys``, an octave of
    them at least (itself when it is on them)."""
    if pitch < keys[0]:
        return pitch + OCTAVE * -(-(keys[0] - pitch) // OCTAVE)
    if pitch > keys[-1]:
        return pitch - OCTAVE * -(-(pitch - keys[-1]) // OCTAVE)
    return pitch


def hands(notes: Sequence[Note]) -> list[list[int]]:
    """Which of ``notes`` each hand plays: one hand all of them when they come one at a
    time, a line; else the lower ones the left and the upper ones the right, each note
    the hand's whose place on the keyboard is nearer, which follows what it plays."""
    order = sorted(range(len(notes)), key=lambda i: (notes[i].start, notes[i].pitch))
    if all(notes[b].start >= notes[a].end - OVERLAP_BEATS for a, b in pairwise(order)):
        return [order]
    low, _, high = quantiles((n.pitch for n in notes), n=4)
    left: list[int] = []
    right: list[int] = []
    for _, together in groupby(order, key=lambda i: notes[i].start):
        struck = list(together)
        lefts = min(
            range(len(struck) + 1),
            key=lambda k: (
                sum(abs(notes[i].pitch - low) for i in struck[:k])
                + sum(abs(notes[i].pitch - high) for i in struck[k:])
            ),
        )
        if lower := struck[:lefts]:
            low += HAND_FOLLOWS * (mean(notes[i].pitch for i in lower) - low)
        if upper := struck[lefts:]:
            high += HAND_FOLLOWS * (mean(notes[i].pitch for i in upper) - high)
        left += lower
        right += upper
    return [played for played in (left, right) if played]


def _onsets(notes: Sequence[Note], played: Sequence[int]) -> list[_Onset]:
    """The onsets of the notes ``played`` by one hand, in time."""
    onsets, busy_until = [], 0.0
    in_time = sorted(played, key=lambda i: notes[i].start)
    for start, together in groupby(in_time, key=lambda i: notes[i].start):
        struck = tuple(together)
        busy_until = max(busy_until, *(notes[i].end for i in struck))
        onsets.append(_Onset(start, busy_until, struck, tuple(notes[i] for i in struck)))
    return onsets


def _passages(onsets: Sequence[_Onset], keys: range, held: _Held) -> list[int]:
    """The octaves each of one hand's ``onsets`` moves by: of the ways that leave the
    fewest notes off ``keys``, the one that costs least, the other hand's keys ``held``."""
    costs = _costs(onsets[0], keys, held)
    came_from: list[dict[int, int]] = []
    for before, onset in pairwise(onsets):
        best = {
            now: (*min((costs[was] + _change(before, was, onset, now), was) for was in costs), own)
            for now, own in _costs(onset, keys, held).items()
        }
        costs = {now: cost + own for now, (cost, _, own) in best.items()}
        came_from.append({now: was for now, (_, was, _) in best.items()})
    path = [min(costs, key=lambda octaves: (costs[octaves], abs(octaves), -octaves))]
    for step in reversed(came_from):
        path.append(step[path[-1]])
    return path[::-1]


def _costs(onset: _Onset, keys: range, held: _Held) -> dict[int, float]:
    """What it costs ``onset`` to be where it is, moved by each of the octaves that leave
    the fewest of its notes off ``keys``."""
    moved = {o: [replace(n, pitch=n.pitch + OCTAVE * o) for n in onset.struck] for o in SHIFTS}
    off = {o: sum(n.pitch not in keys for n in notes) for o, notes in moved.items()}
    fewest = min(off.values())
    return {
        o: AWAY * abs(o) + ON_A_HELD_KEY * sum(held.holds(n) for n in notes)
        for o, notes in moved.items()
        if off[o] == fewest
    }


def _change(before: _Onset, was: int, onset: _Onset, now: int) -> float:
    """What it costs a hand to go from ``before``, moved by ``was`` octaves, to ``onset``,
    moved by ``now``: nothing in one passage; in a new one, more the further its octave
    and the wider the leap heard into it."""
    if was == now:
        return 0.0
    rests = onset.start - before.busy_until >= REST_BEATS
    leap = onset.place + OCTAVE * now - before.place - OCTAVE * was
    return (AFTER_A_REST if rests else NEW_PASSAGE) + abs(now - was) + abs(leap) / OCTAVE
