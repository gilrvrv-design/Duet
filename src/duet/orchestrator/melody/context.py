"""The first trees' chances read again in the music around each note, for the second
trees (``chances_around``): a note is likelier the tune's where its line and its player
have it, bar after bar. The trees know a number by its place."""

from __future__ import annotations

from dataclasses import replace

import numpy as np

from duet.orchestrator.melody.clues import BARS_AWAY
from duet.orchestrator.melody.notes import Notes, by_group, highest_by

BARS_WIDE = (0.7, 2, 6)  # how far around a note is looked, and then the whole piece
OUT_OF_SIGHT = 5  # widths away, where a note no longer counts
NOBODY = -20.0  # the evidence of a note that is not there
COUNTED_BEATS = (0.1, 2)  # a note counts by its length, within these
ROWS = 256  # notes looked around at a time, to keep memory small


def chances_around(notes: Notes, chance: np.ndarray) -> np.ndarray:
    """A row of numbers for each note: as its player's note, and as if one player played
    them all (so that a tune passed between players reads as one line)."""
    chance = np.clip(chance, 0.002, 0.998)
    evidence = np.log(chance / (1 - chance))
    together = replace(notes, player=np.zeros(len(notes), int))
    together.__dict__["voice"] = notes.shared_voice  # the same voices: not found twice
    return np.hstack([_around(notes, evidence), _around(together, evidence)])


def _around(notes: Notes, evidence: np.ndarray) -> np.ndarray:
    likeliest = highest_by(
        list(zip(notes.slot.tolist(), notes.player.tolist(), strict=True)), evidence.__getitem__
    )
    top = np.zeros(len(notes), bool)
    top[list(likeliest.values())] = True
    rows = [slice(r, min(r + ROWS, len(notes))) for r in range(0, len(notes), ROWS)]
    near = np.vstack([_nearby(notes, evidence, top, r) for r in rows])
    widths, sounding = near[:, :-2], near[:, -2:]
    other_bars = np.array(
        [
            [
                max(evidence[likeliest[place]], NOBODY) if place in likeliest else np.nan
                for place in ((slot + k * notes.slots_a_bar, player) for k in BARS_AWAY)
            ]
            for slot, player in zip(notes.slot.tolist(), notes.player.tolist(), strict=True)
        ]
    )
    there = (~np.isnan(other_bars)).sum(1)
    again = np.where(there > 0, np.nansum(other_bars, axis=1) / np.maximum(there, 1), np.nan)
    before, after = np.full(len(notes), np.nan), np.full(len(notes), np.nan)
    for voice in by_group(notes.voice):
        before[voice[1:]], after[voice[:-1]] = evidence[voice[:-1]], evidence[voice[1:]]
    high = notes.pitch - notes.pitch.mean()
    return np.column_stack(
        [
            evidence,
            widths,
            _in_all(notes, evidence, top),
            sounding,
            again,
            other_bars,
            before,
            after,
            notes.dur,
            notes.start % 1,
            high,
        ]
    ).astype(np.float32)


def _nearby(notes: Notes, evidence: np.ndarray, likeliest: np.ndarray, rows: slice) -> np.ndarray:
    """For the notes at ``rows``: what ``_line_and_rivals`` says of them near and far; and
    the best evidence among the notes that sound with each, and among other players'."""
    start, end, player = notes.start, notes.end, notes.player
    sight = OUT_OF_SIGHT * BARS_WIDE[-1] * notes.bar
    seen = slice(
        int(np.searchsorted(start, start[rows.start] - sight)),
        int(np.searchsorted(start, start[rows.stop - 1] + sight)),
    )
    away = start[rows, None] - start[None, seen]
    same_voice = notes.voice[rows, None] == notes.voice[None, seen]
    lasting = np.clip(notes.dur[seen], *COUNTED_BEATS)
    lines = [likeliest[seen] & (player[seen] == k) for k in range(notes.players)]
    numbers = []
    for bars in BARS_WIDE:
        weight = np.exp(-0.5 * (away / (bars * notes.bar)) ** 2) * lasting
        players = [_mean(weight[:, line], evidence[seen][line]) for line in lines]
        voice = _mean(weight * same_voice, evidence[seen])
        numbers += _line_and_rivals(evidence[rows], player[rows], np.column_stack(players), voice)
    with_it = (start[seen] < end[rows, None] - 0.05) & (end[seen] > start[rows, None] + 0.05)
    with_it[np.arange(with_it.shape[0]), np.arange(rows.start, rows.stop) - seen.start] = False
    sounding = np.where(with_it, evidence[seen], NOBODY)
    others = np.where(player[rows, None] != player[seen], sounding, NOBODY)
    return np.column_stack([*numbers, sounding.max(1), others.max(1)])


def _in_all(notes: Notes, evidence: np.ndarray, likeliest: np.ndarray) -> np.ndarray:
    """What ``_line_and_rivals`` says of each note over the whole piece."""
    weight = np.clip(notes.dur, *COUNTED_BEATS)
    voices = np.bincount(notes.voice, weight * evidence) / np.bincount(notes.voice, weight)
    line = np.where(likeliest, weight, 0)
    players = np.bincount(notes.player, line * evidence) / np.bincount(notes.player, line)
    table = np.tile(players, (len(notes), 1))
    voice = voices[notes.voice]
    return np.column_stack(_line_and_rivals(evidence, notes.player, table, voice))


def _mean(weight: np.ndarray, evidence: np.ndarray) -> np.ndarray:
    """The mean of ``evidence`` by each row of ``weight``; NaN where there is next to none."""
    total = weight.sum(1)
    return np.where(total > 1e-4, weight @ evidence / np.maximum(total, 1e-9), np.nan)


def _line_and_rivals(
    evidence: np.ndarray, player: np.ndarray, players: np.ndarray, voice: np.ndarray
) -> list[np.ndarray]:
    """The evidence for each note's player (``players`` has every player's), for the best
    of the others, and between them; for its voice; and how the note stands out of it."""
    here = np.arange(len(player))
    mine = players[here, player]
    others = np.where(np.isnan(players), NOBODY, players)
    others[here, player] = NOBODY
    best = others.max(1)
    best[best <= NOBODY + 1] = np.nan
    return [mine, best, mine - best, voice, evidence - voice]
