"""The tune of a piece, found note by note, whoever plays it: ``tune_notes``.

A duet's tune passes between its players, often inside a bar, so no part, and no track of
a MIDI file, need be the tune. Each note is judged on its own, in four steps:

1. Clues about it: its line, its player and the other players in the bars around it
   (duet.songwriter.melody.clues), from which trees give the chance that it is the tune's.
2. The same chances read again over the phrases around (duet.songwriter.melody.context),
   from which other trees give a better one.
3. By how many play. With two players, further trees compare the two parts around each
   note (duet.songwriter.melody.duets). With three or more, the player who carries the
   tune in each bar has their notes made likelier, the others' less
   (duet.songwriter.melody.carrier); in large ensembles extra trees also weigh doubled
   lines (duet.songwriter.melody.orchestra), unless one part leads and looks like a band's
   singer (duet.songwriter.melody.vocal).
4. The line through the notes, one at a time, that has the most evidence for it
   (duet.songwriter.melody.path).

Where one line plays alone for a bar or more, whoever plays it, it is all tune, as it is; so
is music that is one line throughout (a recording's transcription).

This is melodyline 1.3.0 (github.com/gilrvrv-design/melodyline, commit 68d524d), its modules
as they are there. The trees (the ``.npz`` files) were learned from other people's music,
never from Duet's songs; how, and how well it does, is in that repository's README.md and
BENCHMARK.md. The first of them, which Duet used until then, are described in
experiments/melody/README.md.
"""

from __future__ import annotations

from functools import cache
from pathlib import Path

import numpy as np

from duet.songwriter.melody.carrier import carried
from duet.songwriter.melody.clues import note_clues
from duet.songwriter.melody.context import chances_around
from duet.songwriter.melody.duets import duet_chance
from duet.songwriter.melody.notes import Notes
from duet.songwriter.melody.path import best_line
from duet.songwriter.melody.trees import Trees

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
    clues = note_clues(notes)
    clean = np.nan_to_num(clues, nan=MISSING)
    initial = first.chance(clean)
    around = chances_around(notes, initial)
    chance = second.chance(around)
    if notes.players == 2:
        chance = duet_chance(notes, clean, initial, around, chance)
    else:
        chance = carried(notes, chance, clues)
    tune = {*best_line(notes, chance), *np.flatnonzero(notes.alone).tolist()}
    return [notes.source[i] for i in sorted(tune)]
