"""What can be told of each note, for the first trees (``note_clues``): numbers about its
line, its player and the others in the bars around it, and about the note itself. The
trees know a clue by its place, so the order here is the order they were learned in."""

from __future__ import annotations

from collections import Counter, defaultdict

import numpy as np

from duet.songwriter.melody.notes import SLOTS, TOGETHER, Notes, by_group

ABOUT_LINE = 25  # the numbers ``_about`` gives
RECENT_BEATS = 8  # how far back a sounding note is looked for
BARS_BESIDE = (-2, -1, 1, 2)
BARS_AWAY = (-16, -8, -4, 4, 8, 16)  # where a phrase comes again


def note_clues(notes: Notes) -> np.ndarray:
    """A row of clues for each note; NaN where a note has no such clue."""
    bar = notes.bar
    return np.hstack(
        [
            _lines(notes, notes.voice, bar, (1, 4)),
            _lines(notes, notes.player, bar, (2,)),
            _of_the_note(notes),
            _beside(notes),
            _lines(notes, notes.player, bar, (0,)),
            _lines(notes, notes.shared_voice, bar, (0, 2)),
            _lines(notes, notes.player, bar / 2, (0,)),
            _changing_places(notes),
        ]
    ).astype(np.float32)


def _lines(notes: Notes, line: np.ndarray, length: float, around: tuple[int, ...]) -> np.ndarray:
    """What ``_about`` says of each note's line (``line``, a number a note) near it, and
    how that differs from the other lines there. Near is the note's stretch of ``length``
    beats and, for each of ``around``, that many stretches on either side."""
    stretch = notes.bar_of(length)
    last = int(stretch[-1])
    lines = by_group(line)
    column = np.zeros(len(notes), int)
    for k, members in enumerate(lines):
        column[members] = k
    clues = []
    for beside in around:
        table = np.full((last + 1, len(lines), ABOUT_LINE), np.nan)
        for k, members in enumerate(lines):
            at = stretch[members]
            for s in np.unique(at):
                low, high = max(0, s - beside), min(last, s + beside)
                near = members[np.searchsorted(at, low) : np.searchsorted(at, high, side="right")]
                table[s, k] = _about(notes, near, high - low + 1, length)
        weight = np.nan_to_num(table[:, :, 3])  # a line counts by how often it plays
        total = np.einsum("skn,sk->sn", np.nan_to_num(table), weight)
        mine, my_weight = table[stretch, column], weight[stretch, column]
        others = weight.sum(1)[stretch] - my_weight
        rest = (total[stretch] - mine * my_weight[:, None]) / np.maximum(others, 1e-6)[:, None]
        rest[others < 1e-6] = np.nan
        clues += [mine, mine - rest]
    return np.hstack(clues)


def _about(notes: Notes, near: np.ndarray, stretches: int, length: float) -> list[float]:
    """The numbers of a line whose notes, over ``stretches`` of ``length`` beats, are at
    ``near``: how high, how busy, how even and how songlike it is."""
    if len(near) == 1:
        # Single-note windows have no intervals or variation. Use the same
        # within-window defaults without allocating arrays for these reductions.
        j = near[0]
        duration = notes.dur[j]
        return [
            notes.pitch[j],
            0.0,
            0.0,
            1.0 / stretches,
            duration / (stretches * length),
            1.0,
            0.0,
            1.0,
            0.0,
            0.0,
            max(round(length * SLOTS), 1),
            0.0,
            0.0,
            1.0,
            0.0,
            0.4,
            0.4,
            notes.vel[j],
            0.0,
            duration,
            0.0,
            float(notes.slot[j] % SLOTS != 0),
            1.0,
            0.5,
            1.0 / stretches,
        ]
    pitch, dur, vel = notes.pitch[near], notes.dur[near], notes.vel[near]
    slot = notes.slot[near]
    slots = max(round(length * SLOTS), 1)
    onset, first = np.unique(slot, return_index=True)
    top = pitch[first]
    moves = np.diff(top)
    alone = len(onset) == 1
    step = np.zeros(1) if alone else np.abs(moves)
    gap = np.array([slots]) if alone else np.diff(onset)
    names, times = defaultdict(set), defaultdict(set)
    for at, name in zip(slot.tolist(), (pitch % 12).tolist(), strict=True):
        names[at // slots].add((at % slots, name))
        times[at // slots].add(at % slots)
    held = 1.0 if alone else np.minimum(dur[first][:-1] * SLOTS / np.maximum(gap, 1), 1.5).mean()
    turns = np.mean(np.sign(moves)[1:] * np.sign(moves)[:-1] < 0) if len(top) > 2 else 0.5
    return [
        pitch.mean(),
        top.std(),
        np.ptp(top),
        len(onset) / stretches,
        dur.sum() / (stretches * length),
        len(near) / len(onset),
        step.mean(),
        np.mean(step == 0),
        np.mean((step > 0) & (step <= 2)),
        np.mean(step > 4),
        gap.mean(),
        gap.std(),
        _entropy(gap),
        len(set(top.tolist())) / len(top) ** 0.5,
        _entropy(top % 12),
        _alike(names),
        _alike(times),
        vel.mean(),
        vel.std(),
        dur.mean(),
        dur.std(),
        np.mean(onset % SLOTS != 0),
        held,
        turns,
        len(names) / stretches,
    ]


def _entropy(values: np.ndarray) -> float:
    share = np.unique(values, return_counts=True)[1] / len(values)
    return float(-(share * np.log2(share)).sum())


def _alike(stretches: dict[int, set]) -> float:
    """How much of each stretch is in the next one too, 0 to 1."""
    pairs = [(now, stretches[k + 1]) for k, now in stretches.items() if k + 1 in stretches]
    return float(np.mean([len(a & b) / len(a | b) for a, b in pairs])) if pairs else 0.4


def _of_the_note(notes: Notes) -> np.ndarray:
    """The note itself: against what sounds with it, the bar around it, and the same
    place in other bars."""
    start, end, dur, pitch, vel = notes.start, notes.end, notes.dur, notes.pitch, notes.vel
    player, slot, bar = notes.player, notes.slot, notes.slots_a_bar
    which_bar = notes.bar_of(notes.bar)
    in_bar = np.bincount(which_bar)
    name = (pitch % 12).astype(int)
    named = Counter(zip(which_bar.tolist(), name.tolist(), strict=True))
    played = set(zip(slot.tolist(), name.tolist(), player.tolist(), strict=True))
    struck = set(zip(slot.tolist(), player.tolist(), strict=True))
    first = np.searchsorted(start, start - TOGETHER)
    after = np.searchsorted(start, start + TOGETHER)
    recent = np.searchsorted(start, start - RECENT_BEATS)
    around = np.searchsorted(start, start - notes.bar), np.searchsorted(start, start + notes.bar)
    usual = np.median(vel)
    clues = np.zeros((len(notes), 22))
    for i in range(len(notes)):
        at, n, p = int(slot[i]), int(name[i]), int(player[i])
        chord = pitch[first[i] : after[i]]
        own_chord = chord[player[first[i] : after[i]] == p]
        held = np.arange(recent[i], first[i])
        held = held[end[held] > start[i] + 0.05]
        sounding = np.concatenate([chord, pitch[held]])
        own_sounding = np.concatenate([own_chord, pitch[held[player[held] == p]]])
        near = slice(around[0][i], around[1][i])
        beat = start[i] % notes.bar
        clues[i] = [
            len(chord),
            len(own_chord),
            (chord > pitch[i]).sum(),
            (own_chord > pitch[i]).sum(),
            (sounding > pitch[i]).sum(),
            (own_sounding > pitch[i]).sum(),
            (sounding < pitch[i]).sum(),
            dur[i],
            beat % 1,
            beat < 0.05,
            vel[i] - usual,
            vel[i] - vel[near].mean(),
            pitch[i] - pitch[near].mean(),
            (pitch[near] > pitch[i]).mean(),
            (dur[near] > dur[i]).mean(),
            named[int(which_bar[i]), n] / in_bar[which_bar[i]],
            np.mean([(at + k * bar, n, p) in played for k in BARS_BESIDE]),
            np.mean([(at + k * bar, p) in struck for k in BARS_BESIDE]),
            np.mean([(at + k * bar, n, p) in played for k in BARS_AWAY]),
            notes.players,
            pitch[i],
            len(np.unique(player[near])),
        ]
    return clues


def _beside(notes: Notes) -> np.ndarray:
    """The steps to the notes before and after it in its voice, and how much of the piece
    that voice is."""
    pitch, start, end, dur = notes.pitch, notes.start, notes.end, notes.dur
    clues = np.full((len(notes), 6), np.nan)
    for voice in by_group(notes.voice):
        now, then = voice[1:], voice[:-1]
        clues[now, 0] = clues[then, 1] = pitch[now] - pitch[then]
        clues[now, 2] = clues[then, 3] = start[now] - end[then]
        clues[now, 4] = dur[now] - dur[then]
        clues[voice, 5] = len(voice) / len(notes)
    return np.hstack([clues, np.abs(clues[:, :2])])


def _changing_places(notes: Notes) -> np.ndarray:
    """The note's player in this bar against the same player, and the others, in the bars
    beside it: what another player did a bar ago, this one may be doing now."""
    which_bar = notes.bar_of(notes.bar)
    bars = int(which_bar[-1]) + 1
    table = np.full((bars, notes.players, 4), np.nan)
    for group in by_group(which_bar * notes.players + notes.player):
        pitch = notes.pitch[group]
        onsets = len(np.unique(notes.slot[group]))
        table[which_bar[group[0]], notes.player[group[0]]] = [
            pitch.mean(),
            pitch.max(),
            len(group),
            onsets / len(group),
        ]
    playing = (~np.isnan(table)).sum(1)
    total = np.nansum(table, axis=1)
    mine = table[which_bar, notes.player]
    clues = []
    for beside in BARS_BESIDE:
        there = np.clip(which_bar + beside, 0, bars - 1)
        own = table[there, notes.player]
        others = playing[there] - ~np.isnan(own)
        sums = total[there] - np.nan_to_num(own)
        rest = np.where(others > 0, sums / np.maximum(others, 1), np.nan)
        clues += [mine - own, mine - rest]
    return np.hstack(clues)
