"""The opening of a long piece, to where the music comes home: what the composer is given
of a piece too long to arrange. The piece itself is kept whole.

Music comes home where the tune and the bass land together on the key's home note, best
from the bass's fifth above it and with a rest after. The next phrase may lead in before
that bar is over: its notes are left out. A tune with nothing under it (a recording's)
comes home where it reaches the note the whole of it ends on, and rests.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from duet.music.song import Event, Song
from duet.orchestrator.accompaniment import key_of

SHORTEST = 0.5  # an excerpt has at least this share of the bars allowed
OCTAVE = 12  # semitones: a tune is at least this far over its bass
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
    allowed = range(max(1, round(SHORTEST * most_bars)), most_bars + 1)
    beats = piece.meta.beats_per_bar
    if any(_together(notes) for notes in bars.values()):
        home = key_of([(e.pitch, e.dur) for e in piece.events])[1]
        landings = [
            landing
            for bar in allowed
            for landing in _landings(bars[bar], bars[bar - 1], home, beats)
        ]
    else:
        landings = [at for at in _rests(bars, beats) if at.bar in allowed]
    if not landings:
        return _to(piece, most_bars)
    end = max(landings, key=lambda at: at.good + LATER * at.bar / most_bars)
    return _to(piece, end.bar, end)


def _to(piece: Song, bar: int, end: _Landing | None = None) -> Song:
    """``piece`` to the end of ``bar``, without what leads on from its ``end``: the notes
    after it on the tune's side. A note held past the end stops there."""
    beats = piece.meta.beats_per_bar
    kept = tuple(
        e.revised({"dur": min(e.dur, (bar - e.bar + 1) * beats + 1 - e.beat)})
        for e in piece.events
        if e.bar <= bar
        and not (end and e.bar == bar and e.beat > end.beat and e.pitch > end.middle)
    )
    return piece.revised({"events": kept, "sections": (), "turns": ()})


def _rests(bars: dict[int, list[Event]], beats_per_bar: int) -> list[_Landing]:
    """Where a tune alone comes to the note it ends on, its home note (no chords tell the
    key), each as good as the time to its next note is long, up to a bar."""
    tune = [e for bar in sorted(bars) for e in bars[bar]]
    starts = [(e.bar - 1) * beats_per_bar + e.beat for e in tune]
    return [
        _Landing(e.bar, e.beat, 0, min(1, (after - start) / beats_per_bar))
        for e, start, after in zip(tune, starts, starts[1:], strict=False)
        if e.pitch % 12 == tune[-1].pitch % 12
    ]


def _together(bar: list[Event]) -> bool:
    """Whether a bass note and a tune note are struck together in ``bar``."""
    return any(_apart([e.pitch for e in bar if e.beat == beat]) for beat in {e.beat for e in bar})


def _apart(struck: list[int]) -> bool:
    """Whether the notes ``struck`` are a tune over its bass, not one hand's."""
    return max(struck) - min(struck) >= OCTAVE


def _landings(
    bar: list[Event], before: list[Event], home: int, beats_per_bar: int
) -> list[_Landing]:
    """The moments of ``bar`` where a bass note and a tune note are struck together, after
    the bar ``before``; ``home``: the key's home note (0-11)."""
    found = []
    for beat in sorted({e.beat for e in bar}):
        struck = [e.pitch for e in bar if e.beat == beat]
        bass, tune = min(struck), max(struck)
        if not _apart(struck):
            continue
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
