"""Boosted decision trees, read from arrays (``Trees``): numpy alone runs them, with no
machine-learning library."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np

ROWS = 512  # judged at a time, to keep memory small


@dataclass(frozen=True)
class Trees:
    """All the trees' nodes one after another; a leaf leads to itself."""

    roots: np.ndarray  # each tree's first node
    clue: np.ndarray  # the clue a node asks about
    limit: np.ndarray  # left when the clue is at most this
    missing_left: np.ndarray  # where a missing clue (NaN) goes
    left: np.ndarray
    right: np.ndarray
    value: np.ndarray  # what a leaf adds
    start: float  # what the leaves are added to
    depth: int

    @classmethod
    def kept(cls, arrays: Mapping[str, np.ndarray], name: str) -> Trees:
        """The trees kept in ``arrays`` as ``name``.<field>."""
        fields = {f: arrays[f"{name}.{f}"] for f in cls.__dataclass_fields__}
        return cls(**{**fields, "start": float(fields["start"]), "depth": int(fields["depth"])})

    def chance(self, clues: np.ndarray) -> np.ndarray:
        """The chance, 0 to 1, that each row of ``clues`` is one of the melody's notes."""
        rows = [self._sum(clues[i : i + ROWS]) for i in range(0, len(clues), ROWS)]
        return 1 / (1 + np.exp(-np.concatenate(rows)))

    def _sum(self, clues: np.ndarray) -> np.ndarray:
        row = np.arange(len(clues))[:, None]
        node = np.broadcast_to(self.roots, (len(clues), len(self.roots)))
        has_missing = np.isnan(clues).any()
        for _ in range(self.depth):
            asked = clues[row, self.clue[node]]
            left = asked <= self.limit[node]
            if has_missing:
                left = np.where(np.isnan(asked), self.missing_left[node], left)
            node = np.where(left, self.left[node], self.right[node])
        return self.start + self.value[node].sum(axis=1)
