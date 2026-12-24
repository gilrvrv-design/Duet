"""The notes of a piece as arrays, and the voices they make (``Notes``)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import cached_property

import numpy as np

TOGETHER = 0.03  # notes this close, in beats, start together
OVERLAP = 0.12  # beats a player may hold a note into the next one of a line
LINE_NOTES = 3  # fewer than this alone are no line: a held bass, before the tune comes in
SLOTS = 12  # places in a beat that a start is rounded to: halves, thirds and quarters
BAR_BEATS = (2, 6)  # a bar is counted in this many beats, however it is written
# Joining a note to a voice costs a semitone's worth for each semitone of the step and
# each beat of silence; more than NEW_VOICE, and it starts a voice of its own.
NEW_VOICE = 13.0
SILENCE_BEATS = 8  # a voice silent this long has ended
VOICES_OPEN = 24  # the latest voices a note may join


@dataclass(frozen=True)
class Notes:
    """A piece's notes by start, the highest first of those that start together."""

    start: np.ndarray
    dur: np.ndarray
    pitch: np.ndarray
    vel: np.ndarray
    player: np.ndarray  # 0, 1, ...
    bar: float  # beats in a bar
    source: list[tuple[int, int]]  # each note's (player, index) as it was given

    @classmethod
    def of(
        cls,
        players: list[list[tuple[float, float, int, int]]],
        time_signature: tuple[int, int],
    ) -> Notes:
        """The notes of ``players``, its bar made BAR_BEATS long by halving or doubling."""
        beats, unit = time_signature
        scale = 4 / unit
        while beats * scale < BAR_BEATS[0]:
            scale *= 2
        while beats * scale > BAR_BEATS[1]:
            scale /= 2
        playing = [p for p, notes in enumerate(players) if notes]
        source = [(p, i) for p in playing for i in range(len(players[p]))]
        table = np.array([players[p][i] for p, i in source], float)
        order = np.lexsort((-table[:, 2], table[:, 0]))
        start, dur, pitch, vel = table[order].T
        return cls(
            start=start * scale,
            dur=dur * scale,
            pitch=pitch,
            vel=vel,
            player=np.array([playing.index(p) for p, _ in source])[order],
            bar=beats * scale,
            source=[source[i] for i in order],
        )

    def __len__(self) -> int:
        return len(self.start)

    @cached_property
    def end(self) -> np.ndarray:
        return self.start + self.dur

    @cached_property
    def alone(self) -> np.ndarray:
        """Whether each note is in a stretch where one line plays alone: no note starts with
        another, or while one is held (players overlap notes a little), for a bar or more of
        one player's, LINE_NOTES of them at least, or for as long as the piece is."""
        held = np.maximum.accumulate(self.end - np.minimum(OVERLAP, self.dur / 2))
        clash = held[:-1] > self.start[1:]  # between each note and the next
        single = ~(np.append(False, clash) | np.append(clash, False))
        if single.all():
            return single
        changes = np.diff(single) | (np.diff(self.player) != 0)
        for run in by_group(np.append(0, np.cumsum(changes))):
            short = self.end[run[-1]] - self.start[run[0]] < self.bar - OVERLAP
            if short or len(run) < LINE_NOTES:
                single[run] = False
        return single

    @cached_property
    def slot(self) -> np.ndarray:
        """Each note's start on the grid of SLOTS a beat."""
        return np.round(self.start * SLOTS).astype(int)

    @cached_property
    def slots_a_bar(self) -> int:
        return round(self.bar * SLOTS)

    @cached_property
    def players(self) -> int:
        return int(self.player.max()) + 1

    @cached_property
    def voice(self) -> np.ndarray:
        """Each note's voice among its player's own notes."""
        voice, voices = np.zeros(len(self), int), 0
        for p in range(self.players):
            mine = self.player == p
            found = _voices(self.start[mine], self.end[mine], self.pitch[mine])
            voice[mine] = found + voices
            voices += found.max() + 1
        return voice

    @cached_property
    def shared_voice(self) -> np.ndarray:
        """Each note's voice among all the notes, whoever plays them."""
        return _voices(self.start, self.end, self.pitch)

    def bar_of(self, length: float) -> np.ndarray:
        """The stretch of ``length`` beats each note starts in, from 0."""
        return (self.start / length + 1e-6).astype(int)


def _voices(start: np.ndarray, end: np.ndarray, pitch: np.ndarray) -> np.ndarray:
    """Each note's voice: the notes that start together each join the voice nearest in
    pitch that is free (or nearly: players overlap notes), or start one."""
    voice = np.zeros(len(start), int)
    last: list[tuple[float, float, float]] = []  # each voice's last pitch, end and start
    i = 0
    while i < len(start):
        j = int(np.searchsorted(start, start[i] + TOGETHER))
        now = start[i]
        free = [
            v
            for v, (_, ended, began) in enumerate(last)
            if ended <= now + max(0.12, 0.3 * (ended - began)) and now - ended < SILENCE_BEATS
        ][-VOICES_OPEN:]
        cost = [
            [abs(last[v][0] - pitch[a]) + (now - last[v][1]) for v in free]
            + [NEW_VOICE + 0.01 * k for k in range(j - i)]
            for a in range(i, j)
        ]
        for a, k in enumerate(cheapest(cost), start=i):
            joined = free[k] if k < len(free) else len(last)
            if joined == len(last):
                last.append((0.0, 0.0, 0.0))
            last[joined] = (pitch[a], end[a], start[a])
            voice[a] = joined
        i = j
    return voice


def cheapest(cost: list[list[float]]) -> list[int]:
    """The column of each row, no column twice, that make the least cost in all (the
    assignment problem, by shortest augmenting paths). At least as many columns as rows."""
    if len(cost) == 1:
        return [min(range(len(cost[0])), key=cost[0].__getitem__)]
    rows, columns = len(cost), len(cost[0])
    row_price, column_price = [0.0] * rows, [0.0] * (columns + 1)
    row_of = [-1] * (columns + 1)  # the last column is where each search starts
    for row in range(rows):
        row_of[columns] = row
        at = columns
        least = [float("inf")] * columns
        came = [columns] * columns
        seen = [False] * (columns + 1)
        while row_of[at] != -1:
            seen[at] = True
            r = row_of[at]
            for c in range(columns):
                if not seen[c]:
                    more = cost[r][c] - row_price[r] - column_price[c]
                    if more < least[c]:
                        least[c], came[c] = more, at
            nearest = min((c for c in range(columns) if not seen[c]), key=least.__getitem__)
            step = least[nearest]
            for c in range(columns + 1):
                if seen[c]:
                    row_price[row_of[c]] += step
                    column_price[c] -= step
                elif c < columns:
                    least[c] -= step
            at = nearest
        while at != columns:
            row_of[at] = row_of[came[at]]
            at = came[at]
    column = [0] * rows
    for c in range(columns):
        if row_of[c] != -1:
            column[row_of[c]] = c
    return column


def by_group(group: np.ndarray) -> list[np.ndarray]:
    """The positions of each value of ``group``, in order of the values."""
    order = np.argsort(group, kind="stable")
    return np.split(order, np.flatnonzero(np.diff(group[order])) + 1)


def highest_by(keys: list, value: Callable[[int], float]) -> dict:
    """For each key, the position whose ``value`` is highest (the first of equals)."""
    best: dict = {}
    for i, key in enumerate(keys):
        if key not in best or value(best[key]) < value(i):
            best[key] = i
    return best
