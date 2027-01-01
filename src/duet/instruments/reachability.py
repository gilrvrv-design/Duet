"""What a planner knows of a carriage-striker rig: the notes it has, and how soon one can
follow another. A rig says so of itself when asked (``describe``); where its bottles are,
how fast its carriage goes and when its striker fires stay its own business."""

from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property

from duet.music.pitch import midi_to_name


@dataclass(frozen=True)
class Reachability:
    """Minimum times between consecutive strikes for every pair of bottles, in whole
    milliseconds, rounded up, as the rig gives them. Bottles go by their place in
    ``pitches``."""

    pitches: tuple[int, ...]
    jump_ms: tuple[tuple[int, ...], ...]  # [from][to], strike to strike
    home_ms: tuple[int, ...]  # from the home position until each sounds
    latency_ms: float  # from a strike until its bottle sounds

    @cached_property
    def seconds(self) -> tuple[tuple[float, ...], ...]:
        return tuple(tuple(ms / 1000 for ms in row) for row in self.jump_ms)

    def min_interval(self, i: int, j: int) -> float:
        return self.seconds[i][j]

    def lead_s(self, at: int | None, to: int) -> float:
        """How long before ``to`` sounds the carriage is to leave for it: from the bottle
        ``at``, or from home (None)."""
        if at is None:
            return self.home_ms[to] / 1000
        return self.min_interval(at, to) + self.latency_ms / 1000

    def way_s(self, at: int, to: int, pulse_s: float) -> float:
        """``lead_s`` for a carriage that waits at the bottle ``at`` with nothing just struck:
        no strike's recovery to sit out, nor its pulse (``pulse_s`` at most)."""
        latency_s = self.latency_ms / 1000
        return latency_s if at == to else self.min_interval(at, to) - pulse_s + latency_s

    @property
    def nearest_home(self) -> int:
        """The bottle reached soonest from home."""
        return min(range(len(self.pitches)), key=lambda i: self.home_ms[i])

    @property
    def longest_ms(self) -> int:
        """The longest of them all."""
        return max(*self.home_ms, *(max(row) for row in self.jump_ms))

    def as_table(self) -> str:
        """Plain-text table in milliseconds (docs/internals.md has one)."""
        names = [midi_to_name(p) for p in self.pitches]
        lines = ["from\\to " + " ".join(f"{n:>5}" for n in names)]
        for name, row in zip(names, self.jump_ms, strict=True):
            lines.append(f"{name:>7} " + " ".join(f"{ms:>5}" for ms in row))
        return "\n".join(lines)
