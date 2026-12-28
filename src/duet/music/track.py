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


# What finds the tune in players' notes, each (start, duration, pitch, velocity), its times
# in beats of the time signature: the tune's, in time order, as (player, index in that
# player's notes). The songwriter has one (duet.songwriter.melody); the orchestrator is given it.
# One given a file's notes also takes ``lead``, the player its track names say has the tune.
PlayedNotes = Sequence[Sequence[tuple[float, float, int, int]]]
Found = list[tuple[int, int]]
Find = Callable[[PlayedNotes, tuple[int, int]], Found]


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
