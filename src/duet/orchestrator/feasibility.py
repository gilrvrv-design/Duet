"""Can the robot play this score? (spec §5.2 FR-S3)

Returns structured violations. The same list feeds deterministic repair and the
feedback sent back to the LLM.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from enum import StrEnum

from duet.instruments.kinematics import reachability
from duet.instruments.profile import RobotProfile
from duet.music.pitch import midi_to_name
from duet.music.song import Song
from duet.music.timing import EPSILON, beat_index, seconds_per_beat

MARGIN_S = 0.010  # spare time on top of the carriage's travel time
MAX_SPEED_UP = 1.5  # follow mode never plays the robot part faster than this


class Code(StrEnum):
    NOT_ON_BOTTLE = "NOT_ON_BOTTLE"
    SIMULTANEOUS = "SIMULTANEOUS"
    TOO_FAST = "TOO_FAST"
    DUTY_CYCLE = "DUTY_CYCLE"


# What a part written for the bottles must not ask, whatever rig plays it: a note they do
# not have, or two at once. How soon one note may follow another is the rig's.
WRITTEN = frozenset({Code.NOT_ON_BOTTLE, Code.SIMULTANEOUS})


@dataclass(frozen=True)
class Violation:
    code: Code
    event_index: int
    bar: int
    beat: float
    message: str
    needed_s: float | None = None
    available_s: float | None = None

    @property
    def shortfall_s(self) -> float:
        if self.needed_s is None or self.available_s is None:
            return 0.0
        return self.needed_s - self.available_s


@dataclass
class Report:
    violations: list[Violation] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.violations

    def codes(self) -> list[Code]:
        return [v.code for v in self.violations]

    def feedback(self) -> str:
        """One line per problem, worded for a composer (human or LLM)."""
        return "\n".join(f"bar {v.bar} beat {v.beat:g}: {v.message}" for v in self.violations)


@dataclass(frozen=True)
class _Strike:
    index: int
    bottle: int
    time_s: float
    bar: int
    beat: float
    vel: int


def robot_strikes(score: Song, profile: RobotProfile, *, part: str):
    """Map a bot part's events to its notes. Returns (strikes sorted by time, unmapped
    event indices)."""
    spb = seconds_per_beat(score.meta.tempo_bpm)
    per_bar = score.meta.beats_per_bar
    strikes, unmapped = [], []
    for i, event in enumerate(score.events):
        if event.part != part:
            continue
        bottle = profile.bottle_index(event.pitch)
        if bottle is None:
            unmapped.append(i)
            continue
        t = beat_index(event.bar, event.beat, per_bar) * spb
        strikes.append(_Strike(i, bottle, t, event.bar, event.beat, event.vel))
    strikes.sort(key=lambda s: (s.time_s, s.index))
    return strikes, unmapped


@dataclass(frozen=True)
class StrikeGap:
    """Two strikes in a row: how far apart they are and how far apart they must be."""

    prev: _Strike
    cur: _Strike
    gap_s: float
    needed_s: float  # carriage travel between the two bottles, plus the margin

    @property
    def simultaneous(self) -> bool:
        return self.gap_s <= EPSILON


def needed_s(matrix, prev_bottle: int, bottle: int) -> float:
    """The one rule for what the robot can play: how soon after a strike on
    ``prev_bottle`` the next can be on ``bottle`` (travel, the striker, and a margin)."""
    return matrix.min_interval(prev_bottle, bottle) + MARGIN_S


def strike_gaps(strikes: list[_Strike], profile: RobotProfile) -> list[StrikeGap]:
    """The one rule for what the robot can play: every gap against its travel time."""
    matrix = reachability(profile)
    return [
        StrikeGap(
            prev,
            cur,
            cur.time_s - prev.time_s,
            needed_s(matrix, prev.bottle, cur.bottle),
        )
        for prev, cur in zip(strikes, strikes[1:], strict=False)
    ]


def max_speed_up(score: Song, robot: RobotProfile, *, part: str) -> float:
    """How much faster than written a bot part can go and still be playable
    (1.0 to ``MAX_SPEED_UP``)."""
    strikes, _ = robot_strikes(score, robot, part=part)
    slack = min(
        (g.gap_s / g.needed_s for g in strike_gaps(strikes, robot) if not g.simultaneous),
        default=float("inf"),
    )
    return max(1.0, min(slack, MAX_SPEED_UP))


def check_robot(
    score: Song,
    profile: RobotProfile,
    *,
    part: str,
) -> Report:
    """What a carriage-striker bot cannot play in ``part``."""
    strikes, unmapped = robot_strikes(score, profile, part=part)
    violations = (
        _unmapped(score, profile, unmapped)
        + _too_close(strikes, profile)
        + _check_duty(strikes, profile)
    )
    return Report(sorted(violations, key=lambda v: (v.bar, v.beat, v.code)))


def check_written(score: Song, profile: RobotProfile, *, part: str) -> Report:
    """What ``part`` asks of ``profile``'s bottles that they cannot give on any rig: notes
    they do not have, notes that start together (``WRITTEN``)."""
    found = check_robot(score, profile, part=part).violations
    return Report([v for v in found if v.code in WRITTEN])


def _unmapped(score: Song, profile: RobotProfile, unmapped: list[int]) -> list[Violation]:
    """Notes the instrument does not have."""
    available = ", ".join(midi_to_name(p) for p in profile.pitches)
    return [
        Violation(
            Code.NOT_ON_BOTTLE,
            i,
            score.events[i].bar,
            score.events[i].beat,
            f"robot has no bottle for {midi_to_name(score.events[i].pitch)} (bottles: {available})",
        )
        for i in unmapped
    ]


def _too_close(strikes, profile: RobotProfile) -> list[Violation]:
    """Notes that start together, or too soon after the one before for the carriage."""
    found = []
    for gap in strike_gaps(strikes, profile):
        prev, cur, needed = gap.prev, gap.cur, gap.needed_s
        target = midi_to_name(profile.pitches[cur.bottle])
        if gap.simultaneous:
            message = f"robot can only play one note at a time; {target} starts with another note"
            found.append(
                Violation(Code.SIMULTANEOUS, cur.index, cur.bar, cur.beat, message, needed, 0.0)
            )
        elif gap.gap_s < needed - EPSILON:  # as repair: float noise is not a shortfall
            source = midi_to_name(profile.pitches[prev.bottle])
            message = (
                f"robot needs {needed:.2f} s to go from {source} to {target} "
                f"but has {gap.gap_s:.2f} s"
            )
            found.append(
                Violation(Code.TOO_FAST, cur.index, cur.bar, cur.beat, message, needed, gap.gap_s)
            )
    return found


def _check_duty(strikes: list[_Strike], profile: RobotProfile) -> list[Violation]:
    """Solenoid on-time over any window must stay under the duty limit (FR-R6)."""
    window_s = profile.striker.duty_window_s
    limit = profile.striker.duty_limit * window_s
    window: deque[tuple[float, float]] = deque()
    on_time = 0.0
    found = []
    for strike in strikes:
        pulse = profile.striker.pulse_for_velocity(strike.vel) / 1_000_000
        window.append((strike.time_s, pulse))
        on_time += pulse
        while window and window[0][0] <= strike.time_s - window_s:
            on_time -= window.popleft()[1]
        if on_time > limit + 1e-12:
            found.append(
                Violation(
                    Code.DUTY_CYCLE,
                    strike.index,
                    strike.bar,
                    strike.beat,
                    f"too many robot notes in {window_s:g} s: solenoid would be on {on_time:.2f} s "
                    f"(limit {limit:.2f} s)",
                )
            )
            on_time -= window.pop()[1]  # count as if this strike were dropped
    return found
