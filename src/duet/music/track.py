"""A note on one track of a multi-track source, before it is cast to a part; and the
skyline of any notes: the top note of each onset."""

from __future__ import annotations

from collections.abc import Callable, Hashable, Sequence
from dataclasses import dataclass

from duet.music.timing import position


@dataclass(frozen=True)
class TrackNote:
    beat: float  # 0-based, in beats of the time signature
    dur: float
    pitch: int
    vel: int


def events(part: str, notes: Sequence[TrackNote], beats_per_bar: int) -> list[dict]:
    """``notes`` as a song's events of ``part``."""
    return [
        {"part": part, **position(n.beat, beats_per_bar), "dur": n.dur, "pitch": n.pitch,
         "vel": n.vel}
        for n in notes
    ]  # fmt: skip


def skyline[N](
    notes: Sequence[N], onset: Callable[[N], Hashable], pitch: Callable[[N], int]
) -> list[int]:
    """The index of the top note of each onset, in the order of the onsets: the line one
    striker can play, or what a listener hears as the tune. By index, not by value, so a
    doubled note is one note; on a tie the first wins."""
    tops: dict[Hashable, int] = {}
    for i, n in enumerate(notes):
        at = onset(n)
        if at not in tops or pitch(n) > pitch(notes[tops[at]]):
            tops[at] = i
    return [tops[at] for at in sorted(tops)]
