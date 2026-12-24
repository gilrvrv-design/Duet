"""The tune of a piece, found note by note, whoever plays it: ``tune_notes``.

A duet's tune passes between its players, often inside a bar, so no part, and no track of
a MIDI file, need be the tune. Each note is judged on its own, in three steps:

1. Clues about it: its line, its player and the other players in the bars around it
   (duet.orchestrator.melody.clues), from which trees give the chance that it is the tune's.
2. The same chances read again over the phrases around (duet.orchestrator.melody.context),
   from which other trees give a better one.
3. The line through the notes, one at a time, that has the most evidence for it
   (duet.orchestrator.melody.path).

Where one line plays alone for a bar or more, whoever plays it, it is all tune, as it is; so
is music that is one line throughout (a recording's transcription).

The trees (``trees.npz``) were learned from other people's music, never from Duet's
songs; how, and how well it does, is in experiments/melody/README.md.
"""

from __future__ import annotations

from functools import cache
from pathlib import Path

import numpy as np

from duet.orchestrator.melody.clues import note_clues
from duet.orchestrator.melody.context import chances_around
from duet.orchestrator.melody.notes import Notes
from duet.orchestrator.melody.path import best_line
from duet.orchestrator.melody.trees import Trees

MISSING = -99.0  # what the first trees were given for a clue that a note does not have


@cache
def _trees() -> tuple[Trees, Trees]:
    with np.load(Path(__file__).with_name("trees.npz")) as kept:
        return Trees.kept(kept, "first"), Trees.kept(kept, "second")


def tune_notes(
    players: list[list[tuple[float, float, int, int]]], time_signature: tuple[int, int]
) -> list[tuple[int, int]]:
    """The tune's notes, in time order, as (player, index in that player's notes). Each
    note is (start, duration, pitch, velocity), its times in beats of ``time_signature``."""
    notes = Notes.of(players, time_signature)
    if notes.alone.all():
        return notes.source
    first, second = _trees()
    chance = first.chance(np.nan_to_num(note_clues(notes), nan=MISSING))
    chance = second.chance(chances_around(notes, chance))
    tune = {*best_line(notes, chance), *np.flatnonzero(notes.alone).tolist()}
    return [notes.source[i] for i in sorted(tune)]
