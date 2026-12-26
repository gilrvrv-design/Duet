"""The player who carries the melody, bar by bar (``carried``).

After Z. Jiang and R. B. Dannenberg, "Melody Identification in Standard MIDI Files" (SMC
2019): in music for several players one of them carries the melody in each bar, and it
seldom changes hands."""

from __future__ import annotations

import numpy as np

from duet.songwriter.melody.notes import Notes
from duet.songwriter.melody.orchestra import MIN_PLAYERS, blend, needs_orchestra
from duet.songwriter.melody.vocal import vocal_lead

PLAYERS = 3  # with fewer the melody is as often inside one player's part as passed along
SILENT = -4.0  # the evidence for a player in a bar without a note of theirs
CHANGE = 3.0  # what it costs the melody to change hands, as evidence
LIFT = 1.5  # the evidence added to the carrier's notes and taken from the others'


def carried(notes: Notes, chance: np.ndarray, clues: np.ndarray | None = None) -> np.ndarray:
    """``chance``, each note's of being the melody's, raised for the notes of the player who
    carries the melody in their bar and lowered for the others'; where the carrier is
    silent for a bar, the others' are as they were. With fewer than PLAYERS all is.
    If raw clues are available, large ensembles can also draw on doubled parts."""
    if notes.players < PLAYERS:
        return chance
    chance = np.clip(chance, 1e-3, 1 - 1e-3)
    evidence = np.log(chance / (1 - chance))
    bar = notes.bar_of(notes.bar)
    leaders = _carriers(_by_bar(evidence, bar, notes.player, notes.players))
    carrier = leaders[bar]
    plays = np.zeros((bar.max() + 1, notes.players), bool)
    plays[bar, notes.player] = True
    evidence += np.where(notes.player == carrier, LIFT, -LIFT * plays[bar, carrier])
    result = 1 / (1 + np.exp(-evidence))
    large = clues is not None and notes.players >= MIN_PLAYERS
    if large and needs_orchestra(notes, chance) and not vocal_lead(notes, leaders[np.unique(bar)]):
        return blend(notes, clues, result)
    return result


def _by_bar(evidence: np.ndarray, bar: np.ndarray, player: np.ndarray, players: int) -> np.ndarray:
    """The mean evidence of each player's notes in each bar, a row a bar."""
    total, count = np.zeros((2, bar.max() + 1, players))
    np.add.at(total, (bar, player), evidence)
    np.add.at(count, (bar, player), 1)
    return np.where(count > 0, total / np.maximum(count, 1), SILENT)


def _carriers(evidence: np.ndarray) -> np.ndarray:
    """The player of each bar with the most evidence in all, each change of player costing
    CHANGE."""
    bars, players = evidence.shape
    best, before = evidence[0].copy(), np.zeros((bars, players), int)
    for b in range(1, bars):
        leader = int(best.argmax())
        stays = best >= best[leader] - CHANGE
        before[b] = np.where(stays, np.arange(players), leader)
        best = np.where(stays, best, best[leader] - CHANGE) + evidence[b]
    carrier = np.empty(bars, int)
    carrier[-1] = best.argmax()
    for b in range(bars - 1, 0, -1):
        carrier[b - 1] = before[b, carrier[b]]
    return carrier
