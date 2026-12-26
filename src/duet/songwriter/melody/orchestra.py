"""Extra evidence from parts that double one another in a large ensemble."""

from __future__ import annotations

from functools import cache
from pathlib import Path

import numpy as np

from duet.songwriter.melody.notes import Notes, by_group
from duet.songwriter.melody.trees import Trees

MIN_PLAYERS = 12
STRONG = 0.8
STRONG_SHARE = 0.1
DOUBLED_SHARE = 0.5
WEIGHT = 0.75

# Columns in note_clues from _of_the_note and _beside, in training order.
ABOVE, SOUNDING_ABOVE, SOUNDING_BELOW = 152, 154, 156
RELATIVE, HIGHER, LONGER = 162, 163, 164
DURATION_CHANGE, STEP_IN, STEP_OUT = 176, 178, 179


@cache
def _trees() -> Trees:
    with np.load(Path(__file__).with_name("orchestra.npz")) as kept:
        return Trees.kept(kept, "section")


def _groups(notes: Notes) -> tuple[np.ndarray, np.ndarray]:
    """Notes sharing an onset and pitch class, including octave doublings."""
    key = notes.slot * 12 + notes.pitch.astype(int) % 12
    _, group, count = np.unique(key, return_inverse=True, return_counts=True)
    return group.ravel(), count


def needs_orchestra(notes: Notes, chance: np.ndarray) -> bool:
    """Use the extra trees only for dense scores where few notes are sure and most are doubled."""
    if notes.players < MIN_PLAYERS:
        return False
    strong = np.unique(notes.slot[chance > STRONG])
    if len(strong) >= STRONG_SHARE * len(np.unique(notes.slot)):
        return False
    group, count = _groups(notes)
    return bool(np.mean(count[group] > 1) >= DOUBLED_SHARE)


def blend(notes: Notes, clues: np.ndarray, carried: np.ndarray) -> np.ndarray:
    """Blend log odds so the bar's carrier still counts when a section takes over."""
    section = _trees().chance(support(notes, clues))

    def log_odds(p):
        p = np.clip(p, 1e-3, 1 - 1e-3)
        return np.log(p / (1 - p))

    evidence = (1 - WEIGHT) * log_odds(carried) + WEIGHT * log_odds(section)
    return 1 / (1 + np.exp(-evidence))


def support(notes: Notes, clues: np.ndarray) -> np.ndarray:
    """Append the 41 doubling and neighbourhood clues used by the orchestral trees."""
    _, at, total = np.unique(notes.slot, return_inverse=True, return_counts=True)
    at = at.ravel()
    group, count = _groups(notes)

    def high(key, value):
        out = np.full(key.max() + 1, -np.inf)
        np.maximum.at(out, key, value)
        return out[key]

    top = high(group, notes.pitch)
    highest = high(at, notes.pitch)
    share = count[group] / total[at]
    values = [
        count[group],
        share,
        highest - top,
        top,
        top - notes.pitch,
        notes.pitch + high(group, -notes.pitch),
        high(group, notes.dur),
        (np.bincount(group, notes.dur) / count)[group],
        high(at, notes.dur) - notes.dur,
    ]
    for column in (
        ABOVE,
        SOUNDING_ABOVE,
        RELATIVE,
        HIGHER,
        LONGER,
        DURATION_CHANGE,
        STEP_IN,
        STEP_OUT,
    ):
        values.append(-high(group, -clues[:, column]))

    # A sustained doubling is more informative than a single shared chord tone.
    context = np.column_stack(
        [
            count[group] > 1,
            share,
            highest - top,
            highest - notes.pitch,
            notes.pitch,
            notes.dur,
            clues[:, SOUNDING_ABOVE],
            clues[:, HIGHER],
            clues[:, SOUNDING_BELOW],
        ]
    )
    players = by_group(notes.player)
    for width in (0.5, 2):
        local = np.empty_like(context)
        for idx in players:
            t = notes.start[idx]
            a = np.searchsorted(t, t - width * notes.bar)
            b = np.searchsorted(t, t + width * notes.bar, side="right")
            sums = np.vstack([np.zeros(context.shape[1]), np.cumsum(context[idx], axis=0)])
            local[idx] = (sums[b] - sums[a]) / (b - a)[:, None]
        values.extend(local.T)
        values.extend(high(group, local[:, j]) for j in (0, 1, 4))
    return np.column_stack([clues, *values]).astype(np.float32)
