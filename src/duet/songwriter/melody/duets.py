"""Additional evidence for a melody shared between two players."""

from functools import cache
from pathlib import Path

import numpy as np

from duet.songwriter.melody.context import chances_around
from duet.songwriter.melody.notes import Notes
from duet.songwriter.melody.trees import Trees


@cache
def _trees() -> tuple[Trees, ...]:
    names = ("model", "first", "second", "balanced", "light", "gate")
    with np.load(Path(__file__).with_name("duets.npz")) as kept:
        return tuple(Trees.kept(kept, name) for name in names)


def _high(group: np.ndarray, values: np.ndarray) -> np.ndarray:
    top = np.full(group.max() + 1, -np.inf)
    np.maximum.at(top, group, values)
    return top[group]


def _features(notes: Notes, clues: np.ndarray) -> np.ndarray:
    """Per-note clues in training order, followed by chord and player statistics."""
    columns = list(range(150, 180))
    for start in (0, 100, 180, 230, 330):
        for shift in (0, 25):
            columns.extend(
                start + shift + j for j in (0, 1, 3, 4, 5, 6, 7, 9, 10, 11, 13, 15, 19, 22)
            )
    player = notes.player
    _, chord, count = np.unique(notes.slot * 2 + player, return_inverse=True, return_counts=True)
    _, time = np.unique(notes.slot, return_inverse=True)
    size = count[chord]

    pitch = notes.pitch
    cols = [
        clues[:, columns],
        size,
        _high(time, pitch) - pitch,
        _high(chord, pitch) - pitch,
        pitch + _high(time, -pitch),
    ]
    totals = np.bincount(player)
    fractions = np.bincount(player, weights=size > 1) / totals
    centers = np.bincount(player, weights=pitch) / totals
    lengths = np.bincount(player, weights=notes.dur) / totals
    for part in (player, 1 - player):
        cols.extend([fractions[part], centers[part] - pitch, lengths[part]])
    return np.column_stack(cols).astype(np.float32)


def _summary(n, p, q, u, v, newer, local):
    """Compare the four estimates by onset, chord, player, bar and whole piece."""
    lead = n.player
    _, t = np.unique(n.slot, return_inverse=True)
    _, chord, k = np.unique(n.slot * 2 + lead, return_inverse=True, return_counts=True)
    volume = np.bincount(lead)
    cols = [q, p, local, newer, v, u]
    estimates = [q, local, newer, v]
    pitch = n.pitch
    cols.extend([_high(t, pitch) - pitch, _high(chord, pitch) - pitch, n.dur, k[chord], n.alone])
    for a in estimates:
        cols.extend([_high(t, a) - a, _high(chord, a) - a])
    for a in [k[chord] > 1, n.dur, n.vel, pitch, *estimates]:
        mu = np.bincount(lead, weights=a) / volume
        cols.extend([a - mu[lead], a - mu[1 - lead], mu[lead], mu[1 - lead]])
    bar = n.bar_of(n.bar)
    g = bar * 2 + lead
    counts = np.bincount(g, minlength=int(bar.max() + 1) * 2)
    cols.extend([counts[g], counts[g ^ 1], volume[lead] / len(n), np.full(len(n), len(n))])
    for z in [pitch, n.dur, n.vel, *estimates]:
        val = np.bincount(g, weights=z, minlength=len(counts)) / np.maximum(counts, 1)
        cols.extend([val[g], val[g ^ 1]])
    return np.column_stack(cols).astype("f")


def _context(n):
    """Local movement, entrance order, contrast in articulation and dynamics."""
    cols = []
    start = n.start
    for player in (n.player, 1 - n.player):
        c = np.bincount(n.player)
        lo = np.full(2, np.inf)
        hi = np.full(2, -np.inf)
        np.minimum.at(lo, n.player, start)
        np.maximum.at(hi, n.player, n.end)
        cols.extend([(start - lo[player]) / n.bar, (hi[player] - start) / n.bar])
        for a in (n.dur, n.pitch, n.vel):
            m = np.bincount(n.player, weights=a) / c
            sd = np.sqrt(np.maximum(0, np.bincount(n.player, weights=a * a) / c - m * m))
            cols.extend([sd[player], a / np.maximum(m[player], 1e-6)])
        for j in range(2):
            idx = np.flatnonzero(n.player == j)
            t = start[idx]
            mask = player == j
            u = start[mask]
            left = np.searchsorted(t, u - 0.03)
            right = np.searchsorted(t, u + 0.03, side="right")
            bl = np.searchsorted(t, u - n.bar)
            br = np.searchsorted(t, u + n.bar)
            peak = np.maximum.accumulate(n.end[idx])
            values = [
                left,
                len(t) - right,
                left - bl,
                br - right,
                right - left,
                u - np.r_[-10 * n.bar, t][left],
                np.r_[t, hi[j] + 10 * n.bar][right] - u,
                np.r_[-10 * n.bar, peak][left] - u,
            ]
            if j == 0:
                local = [np.empty(len(n)) for _ in values]
            for v, a in zip(local, values, strict=True):
                v[mask] = a
        cols.extend(local)
    return np.column_stack(cols).astype("f")


def _continuity(n, z):
    """Compare the parts before and after each note, excluding the current attack."""
    player = n.player
    tone = n.pitch
    start = n.start
    matrix = np.column_stack([tone, n.dur, n.vel, z[:, 0], z[:, 2], z[:, 3], z[:, 4]])
    sides = []
    for who in (player, 1 - player):
        for j in range(2):
            part = player == j
            mask = who == j
            s = start[part]
            a = matrix[part]
            u = start[mask]
            left = np.searchsorted(s, u - 0.03)
            right = np.searchsorted(s, u + 0.03, side="right")
            c = np.r_[np.zeros((1, a.shape[1])), a.cumsum(0)]
            local = []
            for lo, hi, next_note in [
                (np.searchsorted(s, u - 2 * n.bar), left, np.maximum(0, left - 1)),
                (
                    right,
                    np.searchsorted(s, u + 2 * n.bar, side="right"),
                    np.minimum(len(s) - 1, right),
                ),
            ]:
                mu = (c[hi] - c[lo]) / np.maximum(1, hi - lo)[:, None]
                mu[hi == lo] = 0
                local.extend(
                    [
                        tone[mask] - a[next_note, 0],
                        n.dur[mask] - a[next_note, 1],
                        n.vel[mask] - a[next_note, 2],
                        np.abs(tone[mask] - a[next_note, 0]),
                        (hi > lo).astype(float),
                    ]
                )
                local.extend(mu.T)
            if j == 0:
                columns = np.zeros((len(n), len(local)))
            columns[mask] = np.column_stack(local)
        sides.append(columns)
    return np.column_stack([z, *sides, sides[0] - sides[1]]).astype("f")


def _texture(n):
    """One row per piece, invariant to absolute key, start time and part order."""
    out = [
        np.log1p(len(n)),
        np.log1p((n.end.max() - n.start.min()) / n.bar),
        np.std(n.vel),
        np.mean(n.alone),
    ]
    values = []
    for i in range(2):
        idx = n.player == i
        t, counts = np.unique(n.slot[idx], return_counts=True)
        dur = n.dur[idx]
        vel = n.vel[idx]

        def variation(a):
            return np.std(a) / max(np.mean(a), 1.0e-6) if len(a) else 0.0

        values.append(
            [
                len(t) / len(n),
                np.mean(counts > 1),
                np.std(vel),
                variation(dur),
                variation(np.diff(t)),
                len(np.unique(vel)) / len(vel),
                len(np.unique(np.round(dur, 2))) / len(dur),
            ]
        )
    return np.r_[out, np.min(values, axis=0), np.max(values, axis=0)]


def duet_chance(
    notes: Notes, clues: np.ndarray, first: np.ndarray, context: np.ndarray, chance: np.ndarray
) -> np.ndarray:
    """Combine two estimates trained with different proportions of short exchanges.

    A piece classifier estimates how much the short examples resemble this duet.
    For more chordal music the longer model yields some weight to the original
    probability, with additional support where both other estimates agree.
    """
    direct, earlier_first, earlier_second, balanced, light, gate = _trees()
    local = direct.chance(_features(notes, clues))
    earlier = earlier_second.chance(context)
    other = earlier_first.chance(clues)
    old = earlier_second.chance(chances_around(notes, other))
    summary = _summary(notes, first, chance, other, old, earlier, local)
    z = _continuity(notes, np.column_stack([summary, _context(notes)]))
    short = gate.chance(_texture(notes)[None, :])[0]
    # Column 9 counts notes played by the same player at this onset.
    single = np.mean(summary[:, 9] == 1)
    prior = np.maximum(chance, np.minimum(earlier, local))
    longer = single**2 * light.chance(z) + (1 - single**2) * prior
    return short * balanced.chance(z) + (1 - short) * longer
