"""What a rig says of itself when a Hub connects, and checking it against a profile.

Its carriage channel's message, right after ``hello``, gives the solenoid's duty limit its
firmware enforces; ``describe`` gives the notes it has and how soon one can follow another
(``Reachability``), which songs are fitted to. A song planned with another duty limit
would be refused part way, so the gateway checks it at connect, and the conformance test
checks the firmware's against ``bottles-v1``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from duet.instruments.kinematics import reachability
from duet.instruments.profile import RobotProfile
from duet.instruments.reachability import Reachability
from duet.music.pitch import midi_to_name
from duet.protocol import CARRIAGE_STRIKER, Channel, Reach

STRIKE_HISTORY = 256  # firmware kDutySlots: strikes remembered for the duty limit
# How the firmware homes (Config): toward the motor end at this speed and acceleration
# until the home sensor triggers, and HOMING_TIMEOUT after this long without it.
HOMING_SPEED_STEPS_S = 4000
HOMING_ACCEL_STEPS_S2 = 16_000
HOMING_TIMEOUT_US = 20_000_000
# The piano setups the firmware accepts (piano_problem in duet_piano.cpp, kMaxLeds).
MAX_LEDS = 600
LEDS_PER_M = (10, 400)
WHITE_KEY_MM = (15, 30)  # kMinWhiteKeyMm, kMaxWhiteKeyMm


@dataclass(frozen=True)
class DutyLimit:
    """The solenoid is on for at most this share of any window so long."""

    duty_limit: float
    duty_window_us: int

    @classmethod
    def from_profile(cls, profile: RobotProfile) -> DutyLimit:
        striker = profile.striker
        return cls(striker.duty_limit, round(striker.duty_window_s * 1_000_000))

    @classmethod
    def from_channel(cls, channel: Channel) -> DutyLimit:
        """A carriage-striker channel's, as the device described it."""
        return cls(channel.duty_limit, channel.duty_window_us)


def mismatches(device: DutyLimit, profile: RobotProfile) -> list[str]:
    """Where the device's duty limit differs from what the Hub plans with."""
    expected = DutyLimit.from_profile(profile)
    problems = []
    for name in ("duty_limit", "duty_window_us"):
        got, want = getattr(device, name), getattr(expected, name)
        if abs(got - want) > 1e-6 * max(1.0, abs(want)):
            problems.append(f"{name}: device {got:g}, profile {profile.id} {want:g}")
    return problems


def carriage_channel(robot: RobotProfile, ch: int) -> Channel:
    """The carriage channel of a rig that is ``robot``."""
    duty = DutyLimit.from_profile(robot)
    return Channel(
        ch=ch,
        kind=CARRIAGE_STRIKER,
        count=len(robot.notes),
        latency_ms=robot.striker.latency_ms,
        duty_limit=duty.duty_limit,
        duty_window_us=duty.duty_window_us,
    )


def reaches_of(robot: RobotProfile, ch: int) -> list[Reach]:
    """What a rig that is ``robot`` answers when asked to describe itself."""
    table = reachability(robot)
    return [
        Reach(ch, pitch, table.home_ms[to], tuple(row[to] for row in table.jump_ms))
        for to, pitch in enumerate(table.pitches)
    ]


def reachability_said(channel: Channel, reaches: list[Reach]) -> Reachability:
    """What a rig's answers, one for each note its carriage ``channel`` counts, say
    together. ValueError for answers that are no table."""
    if any(len(r.after_ms) != len(reaches) for r in reaches):
        raise ValueError("it does not say how soon each of its notes can follow each other")
    if not all(type(ms) is int and ms >= 0 for r in reaches for ms in (r.home_ms, *r.after_ms)):
        raise ValueError("the times between its notes are not in milliseconds")
    return Reachability(
        tuple(r.pitch for r in reaches),
        tuple(zip(*(r.after_ms for r in reaches), strict=True)),
        tuple(r.home_ms for r in reaches),
        channel.latency_ms,
    )


def as_it_says(robot: RobotProfile, said: Reachability | None) -> RobotProfile:
    """``robot`` with the notes its rig says it has, and as fast as it says; as its profile
    has them for a rig that was not asked. ValueError for a note the profile has not. What
    another rig, or this one before, said of itself no longer counts."""
    if said is None:
        return robot
    profiled = robot.profiled or robot
    inst = profiled.instrument
    places = {n.midi: (n, at) for n, at in zip(inst.notes, inst.bot.positions, strict=True)}
    if unknown := [midi_to_name(p) for p in said.pitches if p not in places]:
        raise ValueError(
            f"{robot.id}, as the Hub has it, has no bottle for the rig's {', '.join(unknown)}. "
            "A bottle renamed by calibrating is renamed on the rig too: docs/rig-guide.md, "
            "A renamed bottle"
        )
    notes, positions = zip(*(places[p] for p in said.pitches), strict=True)
    bot = inst.bot.revised({"positions": positions, "said": said})
    return RobotProfile(inst.revised({"notes": notes, "bot": bot}), profiled)


def strip_problem(strip: Channel) -> str | None:
    """Why an LED strip's channel cannot be lit by, or None. ``leds_per_m`` 0: the board
    gives no setup of its own (the profile's strip is used). A board's message is read
    as JSON, so its fields may be anything: each is checked for its kind first."""
    wholes = (strip.count, strip.strip_key, strip.low, strip.high)
    reals = (strip.leds_per_m, strip.nudge_mm, strip.white_key_mm)
    if not all(type(n) is int for n in wholes) or not all(
        type(n) in (int, float) and math.isfinite(n) for n in reals
    ):
        return "its strip's setup is not in numbers"
    if not 0 <= strip.count <= MAX_LEDS:
        return f"its strip has {strip.count} LEDs, not 0-{MAX_LEDS}"
    if not strip.says_setup:
        return None
    lo, hi = LEDS_PER_M
    if not lo <= strip.leds_per_m <= hi:
        return f"its strip has {lo}-{hi} LEDs a metre"
    if abs(strip.nudge_mm) > strip.count * 1000 / strip.leds_per_m:
        return "its strip is nudged further than its length"
    if not 0 <= strip.strip_key <= 127:
        return "its strip starts at no key"
    # an octave at least, as the firmware's piano_problem has it: a note off them folds
    # onto them (duet.orchestrator.performers.fitted_to_keys)
    if not (strip.low >= 0 and strip.high <= 127 and strip.high - strip.low >= 11):
        return f"its piano's keys, {strip.low}-{strip.high}, are not an octave of keys"
    narrow, wide = WHITE_KEY_MM
    if not narrow <= strip.white_key_mm <= wide:
        return f"its white keys are {strip.white_key_mm:g} mm wide, not {narrow}-{wide}"
    return None
