"""The opening of a long piece, to where the music comes home: what the composer is given
of a piece too long to arrange. The piece itself is kept whole.

Music comes home where the tune and the bass land together on the key's home note, best
from the bass's fifth above it and with a rest after. The next phrase may lead in before
that bar is over: its notes are left out.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from duet.music.song import Event, Song
from duet.songwriter.accompaniment import key_of

SHORTEST = 0.5  # an excerpt has at least this share of the bars allowed
FIFTH = 7  # semitones: the bass note that leads home
LATER = 0.25  # what the longest excerpt allowed gains over none, against a landing's 1s


@dataclass(frozen=True)
class _Landing:
    """The tune and the bass struck together in ``bar`` at ``beat``: the best such moment
    of its bar to end on, and how good."""

    bar: int
    beat: float
    middle: float  # the pitch halfway from the bass to the tune
    good: float


def opening(piece: Song, most_bars: int) -> Song:
    """``piece``, or, if it is longer than ``most_bars`` bars, its first ones to the best
    ending among them."""
    if piece.bar_count <= most_bars:
        return piece
    bars: dict[int, list[Event]] = defaultdict(list)
    for e in sorted(piece.events, key=lambda e: (e.bar, e.beat)):
        bars[e.bar].append(e)
    home = key_of([(e.pitch, e.dur) for e in piece.events])[1]
    fewest = max(1, round(SHORTEST * most_bars))
    landings = [
        landing
        for bar in range(fewest, most_bars + 1)
        for landing in _landings(bars[bar], bars[bar - 1], home, piece.meta.beats_per_bar)
    ]
    if not landings:
        return _to(piece, most_bars)
    end = max(landings, key=lambda at: at.good + LATER * at.bar / most_bars)
    return _to(piece, end.bar, end)


def _to(piece: Song, bar: int, end: _Landing | None = None) -> Song:
    """``piece`` to the end of ``bar``, without what leads on from its ``end``: the notes
    after it on the tune's side."""
    kept = tuple(
        e
        for e in piece.events
        if e.bar <= bar
        and not (end and e.bar == bar and e.beat > end.beat and e.pitch > end.middle)
    )
    return piece.revised({"events": kept, "sections": (), "turns": ()})


def _landings(
    bar: list[Event], before: list[Event], home: int, beats_per_bar: int
) -> list[_Landing]:
    """The moments of ``bar`` where a bass note and a tune note are struck together, after
    the bar ``before``; ``home``: the key's home note (0-11)."""
    found = []
    for beat in sorted({e.beat for e in bar}):
        struck = [e.pitch for e in bar if e.beat == beat]
        bass, tune = min(struck), max(struck)
        if tune - bass < 12:
            continue  # one hand's notes, not the tune over its bass
        earlier = [e for e in bar if e.beat < beat] or before
        from_the_fifth = bool(earlier) and min(e.pitch for e in earlier) % 12 == (home + FIFTH) % 12
        middle = (bass + tune) / 2
        next_tune = min(
            (e.beat for e in bar if e.beat > beat and e.pitch > middle), default=beats_per_bar + 1
        )
        rest = (next_tune - beat) / beats_per_bar
        good = (bass % 12 == home) + (tune % 12 == home) + from_the_fifth + rest
        found.append(_Landing(bar[0].bar, beat, middle, good))
    return found
