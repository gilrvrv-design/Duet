"""Follow mode (spec §5.6 FR-H3, FR-H5): the robot keeps the pianist's tempo.

``Follower`` maps score time to clock time. Every pianist note that matches the next
expected note re-anchors the map at that moment (phase), and the tempo estimate is
updated from the last two matches, smoothed and limited (rate). Times are microseconds;
"score time" means the planned clock time at the score's own tempo.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from duet.orchestrator.feasibility import MAX_SPEED_UP
from duet.record import Expected, PlayedNote

MATCH_WINDOW_US = 400_000  # a played note this close to the expected time can match
SMOOTHING = 0.5  # weight of the newest tempo measurement
MAX_SLOW_DOWN = 1.6  # rate = clock time per score time; > 1 is slower


@dataclass
class Follower:
    expected: list[Expected]  # in score time, sorted
    min_rate: float = 1 / MAX_SPEED_UP  # fastest allowed (set from max_speed_up)
    max_rate: float = MAX_SLOW_DOWN
    rate: float = 1.0
    anchor_score_us: int = 0
    anchor_clock_us: int = 0
    position: int = 0  # index of the next expected note
    matches: list[tuple[int, int]] = field(default_factory=list)  # (score us, clock us)

    def __post_init__(self) -> None:
        self.expected = sorted(self.expected, key=lambda e: (e.t_us, e.pitch))

    def to_clock(self, score_us: int) -> int:
        return round(self.anchor_clock_us + (score_us - self.anchor_score_us) * self.rate)

    def hear(self, note: PlayedNote) -> bool:
        """Feed one played note. Returns True if it moved the follower.

        It matches one of the next few expected notes: the right key, or any key for the
        very next note, close to when the map expects it. Close is MATCH_WINDOW_US, or the
        time until the note after it, when that is longer: a pianist slower than the map
        still matches the note they are on. The first note matches however late it is:
        the pianist starts when they start."""
        for k in range(self.position, min(self.position + 3, len(self.expected))):
            exp = self.expected[k]
            due = self.to_clock(exp.t_us)
            starting = not self.matches and k == self.position
            close = (
                note.t_us >= due - MATCH_WINDOW_US
                if starting
                else abs(note.t_us - due) <= max(MATCH_WINDOW_US, self._gap_after(k))
            )
            if close and (note.pitch == exp.pitch or k == self.position):
                self._match(k, note.t_us)
                return True
        return False

    def _gap_after(self, k: int) -> int:
        """Clock time, by the map, from expected note ``k`` to the next later one."""
        later = (e.t_us for e in self.expected[k + 1 :] if e.t_us > self.expected[k].t_us)
        nxt = next(later, None)
        return 0 if nxt is None else self.to_clock(nxt) - self.to_clock(self.expected[k].t_us)

    def _match(self, k: int, clock_us: int) -> None:
        score_us = self.expected[k].t_us
        if self.matches and score_us > self.matches[-1][0]:
            last_score, last_clock = self.matches[-1]
            measured = (clock_us - last_clock) / (score_us - last_score)
            blended = (1 - SMOOTHING) * self.rate + SMOOTHING * measured
            self.rate = min(self.max_rate, max(self.min_rate, blended))
        self.matches.append((score_us, clock_us))
        self.anchor_score_us, self.anchor_clock_us = score_us, clock_us
        # Skip notes of the same chord and anything we jumped past.
        self.position = k + 1
        while self.position < len(self.expected) and self.expected[self.position].t_us == score_us:
            self.position += 1
