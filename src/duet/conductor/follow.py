"""Follow mode (spec §5.6 FR-H3, FR-H5): the robot keeps the pianist's tempo.

``Follower`` maps score time to clock time. Every pianist note that matches the next
expected note re-anchors the map at that moment (phase), and the tempo is the line that
best fits the last few matches, limited (rate): it settles after two notes, and one
uneven note moves it a little. Times are microseconds; "score time" means the planned
clock time at the score's own tempo.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from duet.orchestrator.feasibility import MAX_SPEED_UP
from duet.record import Expected, PlayedNote

MATCH_WINDOW_US = 400_000  # a played note this close to the expected time can match
FIT_NOTES = 3  # the tempo fits this many of the latest matches: few, to follow a change soon
MAX_SLOW_DOWN = 2.0  # rate = clock time per score time; > 1 is slower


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
    # the keys of the chord matched last not heard yet
    chord: list[int] = field(default_factory=list)
    wrong_notes: bool = True  # whether a wrong key is the pianist's (KeyInput.hears_wrong_notes)
    # When each note was due, by the map as it stood until the note was heard or passed
    # (its index in ``expected`` -> clock time): the pianist's own beat, for the teacher.
    due_at: dict[int, int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.expected = sorted(self.expected, key=lambda e: (e.t_us, e.pitch))

    def to_clock(self, score_us: int) -> int:
        return round(self.anchor_clock_us + (score_us - self.anchor_score_us) * self.rate)

    def due(self, score_us: int, now_us: int) -> int:
        """When ``score_us`` is due, now: at the map's time, and later by as long as the
        pianist is late on the next note they have to play, if it comes before it (up to
        that note's window: then it is missed, and the music goes on)."""
        if self.position >= len(self.expected) or score_us < self.expected[self.position].t_us:
            return self.to_clock(score_us)
        late = now_us - self.to_clock(self.expected[self.position].t_us)
        return self.to_clock(score_us) + min(max(0, late), self._window(self.position))

    def hear(self, note: PlayedNote) -> bool:
        """Feed one played note. Returns True if it moved the follower.

        It matches one of the next few expected notes close to when the map expects it:
        the right key first, else any key for the very next note (a wrong note still
        keeps the place), unless wrong keys are not heard as the pianist's
        (``wrong_notes``). Close is MATCH_WINDOW_US, or the time until the note after it,
        when that is longer: a pianist slower than the map still matches the note they
        are on. The first note matches however late it is: the pianist starts when they
        start; the second, as late as the slowest tempo followed (max_rate), as there is
        no tempo yet to expect it by. The other keys of the chord it matched last are that
        chord's: they move nothing."""
        if self._of_the_chord(note):
            self.chord.remove(note.pitch)
            return False
        upcoming = range(self.position, min(self.position + 3, len(self.expected)))
        close = [k for k in upcoming if self._close(k, note.t_us)]
        k = next((k for k in close if self.expected[k].pitch == note.pitch), None)
        if k is None and self.wrong_notes and self.position in close:
            k = self.position
        if k is None:
            return False
        self._match(k, note.t_us)
        self.chord = [e.pitch for e in self.expected if e.t_us == self.anchor_score_us]
        if note.pitch in self.chord:
            self.chord.remove(note.pitch)
        return True

    def _of_the_chord(self, note: PlayedNote) -> bool:
        """Whether ``note`` is one more key of the chord matched last: one not heard yet,
        and nearer to it than to the next note, which may be on the same key."""
        if note.pitch not in self.chord:
            return False
        if self.position == len(self.expected):
            return True
        following = self.to_clock(self.expected[self.position].t_us)
        return note.t_us - self.anchor_clock_us < following - note.t_us

    def _close(self, k: int, t_us: int) -> bool:
        due = self.to_clock(self.expected[k].t_us)
        if k == self.position and not self.matches:
            return t_us >= due - MATCH_WINDOW_US
        if k == self.position and len(self.matches) == 1:  # no tempo yet: up to the slowest
            slowest = (
                self.anchor_clock_us
                + (self.expected[k].t_us - self.anchor_score_us) * self.max_rate
            )
            return due - self._window(k) <= t_us <= slowest + MATCH_WINDOW_US
        return abs(t_us - due) <= self._window(k)

    def _window(self, k: int) -> int:
        """How far from its time expected note ``k`` still matches."""
        return max(MATCH_WINDOW_US, self._gap_after(k))

    def _gap_after(self, k: int) -> int:
        """Clock time, by the map, from expected note ``k`` to the next later one."""
        later = (e.t_us for e in self.expected[k + 1 :] if e.t_us > self.expected[k].t_us)
        nxt = next(later, None)
        return 0 if nxt is None else self.to_clock(nxt) - self.to_clock(self.expected[k].t_us)

    def _match(self, k: int, clock_us: int) -> None:
        score_us = self.expected[k].t_us
        if not self.matches:  # the pianist starts when they start: the first note sets the beat
            self.due_at.setdefault(k, clock_us)
        for j in range(self.position, k + 1):  # those passed, and this one, by the old map
            self.due_at.setdefault(j, self.to_clock(self.expected[j].t_us))
        self.matches.append((score_us, clock_us))
        fitted = _slope(self.matches[-FIT_NOTES:])
        if fitted is not None:
            self.rate = min(self.max_rate, max(self.min_rate, fitted))
        self.anchor_score_us, self.anchor_clock_us = score_us, clock_us
        # Skip notes of the same chord and anything we jumped past.
        self.position = k + 1
        while self.position < len(self.expected) and self.expected[self.position].t_us == score_us:
            self.due_at.setdefault(self.position, self.due_at[k])  # its chord, due with it
            self.position += 1


def _slope(points: list[tuple[int, int]]) -> float | None:
    """Clock time per score time: the least-squares slope through ``points`` (score us,
    clock us); None until they span some score time."""
    mean_s = sum(s for s, _ in points) / len(points)
    mean_c = sum(c for _, c in points) / len(points)
    spread = sum((s - mean_s) ** 2 for s, _ in points)
    if spread == 0:
        return None
    return sum((s - mean_s) * (c - mean_c) for s, c in points) / spread
