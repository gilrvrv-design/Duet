"""The tunes found for a song, kept with it (``Tunes``), so each is looked for once: what a
song's arrangement took for its tune is what a pianist plays, whatever finder comes later."""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping, Sequence
from itertools import pairwise

from pydantic import BaseModel, NonNegativeInt

from duet.melody import tune_notes

FINDER = "trees-1"  # this finder's name, kept with what it finds: another's has another

Players = Sequence[Sequence[tuple[float, float, int, int]]]
Found = list[tuple[int, int]]  # as ``tune_notes`` gives a tune
Find = Callable[[Players, tuple[int, int]], Found]  # what finds one: ``tune_notes``, ``Tunes.find``


class KeptTune(BaseModel):
    finder: str
    notes: list[tuple[NonNegativeInt, NonNegativeInt]]

    def is_of(self, players: Players) -> bool:
        """Whether it is a line through the notes of ``players``. One a browser kept comes
        back from outside, so it may be anything."""
        if not self.notes or not all(
            p < len(players) and i < len(players[p]) for p, i in self.notes
        ):
            return False
        starts = [players[p][i][0] for p, i in self.notes]
        return len(set(self.notes)) == len(self.notes) and all(a <= b for a, b in pairwise(starts))


Melody = dict[str, KeptTune]  # a song's tunes, each by the ``notes_id`` it was found in


class Tunes:
    """The tunes found, each by the notes it was found in (``notes_id``): a tune is never
    taken for other notes', and notes that changed have theirs found anew."""

    def __init__(self, kept: Melody | None = None) -> None:
        self.kept = dict(kept or {})

    @classmethod
    def of(cls, stored: Mapping[str, dict]) -> Tunes:
        """Those ``to_dict`` gave."""
        return cls({key: KeptTune.model_validate(tune) for key, tune in stored.items()})

    def to_dict(self) -> dict[str, dict]:
        return {key: tune.model_dump(mode="json") for key, tune in self.kept.items()}

    def find(self, players: Players, time_signature: tuple[int, int]) -> Found:
        """The tune of ``players``' notes: the one kept, else found now and kept."""
        key = notes_id(players, time_signature)
        tune = self.kept.get(key)
        if tune is None or not tune.is_of(players):
            tune = KeptTune(finder=FINDER, notes=tune_notes(players, time_signature))
            self.kept[key] = tune
        return tune.notes


def notes_id(players: Players, time_signature: tuple[int, int]) -> str:
    """What tells these notes from others: the same whether they come from a file, a store
    or a page (which writes 1.0 as 1)."""
    exact = [[tuple(map(float, note)) for note in notes] for notes in players]
    return hashlib.sha256(repr((exact, tuple(time_signature))).encode()).hexdigest()[:16]
