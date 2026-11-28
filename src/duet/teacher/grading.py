"""Grading a performance (spec §5.6 FR-H4, FR-E4): each expected note hit, early, late,
wrong or missed."""

from __future__ import annotations

import statistics
from dataclasses import dataclass, replace

from duet.record import Expected, PlayedNote, Record

HIT_MS = 100
WINDOW_MS = 300


@dataclass(frozen=True)
class Grade:
    expected: Expected
    result: str  # hit, early, late, wrong, missed
    offset_ms: float | None = None
    played_pitch: int | None = None


@dataclass
class Report:
    grades: list[Grade]
    extras: list[PlayedNote]
    part: str | None = None  # the score part graded (grade_take); None for bare note lists

    def count(self, result: str) -> int:
        return sum(g.result == result for g in self.grades)

    @property
    def accuracy(self) -> float:
        """Share of notes with the right key at about the right time."""
        if not self.grades:
            return 1.0
        return sum(g.result in ("hit", "early", "late") for g in self.grades) / len(self.grades)

    @property
    def mean_offset_ms(self) -> float:
        offsets = [
            g.offset_ms for g in self.grades if g.offset_ms is not None and g.result != "wrong"
        ]
        return statistics.mean(offsets) if offsets else 0.0

    def hardest_bars(self, n: int = 2) -> list[int]:
        misses: dict[int, int] = {}
        for g in self.grades:
            if g.result in ("wrong", "missed"):
                misses[g.expected.bar] = misses.get(g.expected.bar, 0) + 1
        return [bar for bar, _ in sorted(misses.items(), key=lambda kv: (-kv[1], kv[0]))[:n]]

    def feedback(self) -> str:
        """Plain words for the pianist (FR-E4)."""
        total = len(self.grades)
        good = round(self.accuracy * total)
        lines = [f"You played {good} of {total} notes right ({self.accuracy:.0%})."]
        hardest = self.hardest_bars()
        if hardest:
            bars = " and ".join(str(b) for b in hardest)
            lines.append(
                f"Hardest: bar {bars}. Try {'it' if len(hardest) == 1 else 'them'} slower."
            )
        offset = self.mean_offset_ms
        if abs(offset) >= 40:
            lines.append(
                f"You tend to play {abs(offset):.0f} ms {'late' if offset > 0 else 'early'}."
            )
        if self.extras:
            lines.append(f"{len(self.extras)} extra note(s).")
        return " ".join(lines)


def _closest(played, exp: Expected, limit_ms: float, same_pitch: bool) -> PlayedNote | None:
    pool = [
        p
        for p in played
        if abs(p.t_us - exp.t_us) <= limit_ms * 1000 and (p.pitch == exp.pitch) == same_pitch
    ]
    return min(pool, key=lambda p: abs(p.t_us - exp.t_us)) if pool else None


def grade(
    expected: list[Expected], played: list[PlayedNote], hit_ms=HIT_MS, window_ms=WINDOW_MS
) -> Report:
    """Match each expected note with what was played (spec FR-H4).

    The right key within ``hit_ms`` is a hit, within ``window_ms`` early or late. If no
    right key came but another key did within ``hit_ms``, it is a wrong note. Played notes
    left over are extras.
    """
    unused = sorted(played, key=lambda p: p.t_us)
    grades = []
    for exp in sorted(expected, key=lambda e: (e.t_us, e.pitch)):
        match = _closest(unused, exp, window_ms, same_pitch=True)
        if match is not None:
            offset = (match.t_us - exp.t_us) / 1000
            result = "hit" if abs(offset) <= hit_ms else ("early" if offset < 0 else "late")
            grades.append(Grade(exp, result, offset, match.pitch))
            unused.remove(match)
            continue
        wrong = _closest(unused, exp, hit_ms, same_pitch=False)
        if wrong is not None:
            grades.append(Grade(exp, "wrong", (wrong.t_us - exp.t_us) / 1000, wrong.pitch))
            unused.remove(wrong)
        else:
            grades.append(Grade(exp, "missed"))
    return Report(grades, unused)


def grade_take(score, played: list[PlayedNote], part: str) -> Report:
    """Grade a recorded take of a human's ``part`` at the score's tempo. Recordings start
    at any moment, so the first played note is lined up with the first expected one."""
    from duet.music.timing import timed_events

    expected = [
        Expected(round(t.start_s * 1e6), t.event.pitch, t.event.bar)
        for t in timed_events(score, part)
    ]
    if played and expected:
        shift = expected[0].t_us - min(p.t_us for p in played)
        played = [PlayedNote(p.t_us + shift, p.pitch, p.velocity) for p in played]
    return replace(grade(expected, played), part=part)


def summary(record: Record) -> str:
    """How it went, for the pianist: how long the bot waited or how it followed, and the
    grade of what was heard."""
    if record.mode == "play":
        return f"played {record.sent} commands"
    pace = (
        f"waited {record.waited_us / 1e6:.1f} s for you"
        if record.mode == "wait"
        else f"followed you: tempo now {100 / record.final_rate:.0f}% of written"
    )
    return f"{pace}\n{grade(record.expected, record.played).feedback()}"
