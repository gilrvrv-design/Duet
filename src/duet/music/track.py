"""A note on one track of a multi-track source, before it is cast to a part."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TrackNote:
    beat: float  # 0-based, in beats of the time signature
    dur: float
    pitch: int
    vel: int
