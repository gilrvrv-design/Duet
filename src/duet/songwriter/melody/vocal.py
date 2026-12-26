"""Evidence for leaving a dominant vocal part with the regular carrier."""

from functools import cache
from pathlib import Path

import numpy as np

from duet.songwriter.melody.notes import Notes

DOMINANT_SHARE = 2 / 3


@cache
def _weights():
    with np.load(Path(__file__).with_name("vocal.npz")) as z:
        return z["arrangement"], z["line"]


def vocal_lead(notes: Notes, leaders: np.ndarray) -> bool:
    """Each occupied bar has one vote. Both classifiers must favor a band with a singer."""
    votes = np.bincount(leaders)
    if votes.max() <= len(leaders) * DOMINANT_SHARE:
        return False
    arrangement, line = _weights()
    return bool(
        arrangement[0] + arrangement[1:] @ _texture(notes) > 0
        and line[0] + line[1:] @ _line_features(notes, int(votes.argmax())) > 0
    )


def _texture(notes):
    """How chordal, repetitive or fast are the individual parts?"""
    part = notes.player
    _, inverse, counts = np.unique(
        notes.slot * notes.players + part, return_inverse=True, return_counts=True
    )
    chord = counts[inverse] > 1
    features = []
    for k in range(notes.players):
        mask = part == k
        pitch = notes.pitch[mask]
        if len(pitch) < 3:
            continue
        jumps = np.abs(np.diff(pitch))
        starts = np.unique(notes.slot[mask])
        features.append(
            [
                chord[mask].mean(),
                np.mean(jumps == 0),
                np.mean(jumps > 7),
                np.mean(np.diff(starts) <= 3) if len(starts) > 1 else 0,
                np.median(notes.dur[mask]),
            ]
        )
    if not features:
        return np.zeros(16)
    return np.r_[
        chord.mean(), np.mean(features, axis=0), np.std(features, axis=0), np.max(features, axis=0)
    ]


def _line_features(n, part):
    """Compare the lead to the arrangement and summarize its rhythm and intervals."""
    ix = n.player == part
    t = n.slot[ix]
    p = n.pitch[ix]
    gaps = np.diff(t)
    step = np.abs(np.diff(p))

    def mean(v):
        return np.mean(v) if len(v) else 0.0

    def share(x):
        return mean(np.isin(x[ix], x[~ix]))

    key = n.slot * 12 + n.pitch % 12
    beat = n.slot % 12
    onsets = np.unique(t)
    dur = n.dur[ix]
    return np.array(
        [
            share(key),
            share(n.slot),
            share(256 * n.slot + n.pitch),
            mean(step == 0),
            mean(step > 7),
            mean(step <= 2),
            mean(gaps == 0),
            mean(gaps > n.slots_a_bar),
            mean(beat[ix] == 0),
            mean(beat[ix] % 6 == 0),
            mean(beat[ix] % 3 == 0),
            mean(dur < 0.25),
            mean(dur >= 1),
            np.std(dur) / max(np.mean(dur), 1e-6),
            mean(gaps % 6 == 0),
            mean(gaps % 3 == 0),
            mean(gaps == 6),
            len(onsets) / len(np.unique(n.slot)),
            len(np.unique(p)) / len(p),
            np.std(p),
            mean(np.diff(gaps) == 0),
            mean(np.diff(step) == 0),
            mean(np.abs(p - np.median(p)) > 7),
            mean(dur[:-1] * 12 > gaps + 1),
        ]
    )
