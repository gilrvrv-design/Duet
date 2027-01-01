"""The safety limits a rig's firmware enforces, and checking them against a profile.

The firmware reports its limits in its carriage channel's message, right after ``hello``
(firmware/lib/duet_core/src/duet_config.hpp).
The Hub plans with an instrument profile. If they disagree, a song the Hub thinks is
playable would be refused mid-song, so the gateway checks them at connect, and the
conformance test checks the firmware's defaults against ``bottles-v1``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from duet.instruments.profile import RobotProfile
from duet.protocol import CARRIAGE_STRIKER, Carriage, Channel

# The firmware's per-pulse cap (Config::max_pulse_us). It is a device safety limit, not
# a musical fact, so it is not in the profile; the conformance test keeps this in step.
FIRMWARE_MAX_PULSE_US = 50_000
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
class DeviceLimits:
    steps_per_mm: float
    travel_steps: int
    duty_limit: float
    duty_window_us: int
    max_pulse_us: int = FIRMWARE_MAX_PULSE_US

    @classmethod
    def from_profile(cls, profile: RobotProfile) -> DeviceLimits:
        return cls(
            steps_per_mm=profile.kinematics.steps_per_mm,
            travel_steps=profile.kinematics.travel_steps,
            duty_limit=profile.striker.duty_limit,
            duty_window_us=round(profile.striker.duty_window_s * 1_000_000),
        )

    @classmethod
    def from_channel(cls, channel: Channel) -> DeviceLimits:
        """A carriage-striker channel's limits, as the device described them."""
        return cls(
            channel.steps_per_mm,
            channel.travel_steps,
            channel.duty_limit,
            channel.duty_window_us,
            channel.max_pulse_us,
        )

    def to_channel(self, ch: int) -> Channel:
        return Channel(
            ch=ch,
            kind=CARRIAGE_STRIKER,
            steps_per_mm=self.steps_per_mm,
            travel_steps=self.travel_steps,
            duty_limit=self.duty_limit,
            duty_window_us=self.duty_window_us,
            max_pulse_us=self.max_pulse_us,
        )


def mismatches(device: DeviceLimits, profile: RobotProfile) -> list[str]:
    """Where the device's limits differ from what the Hub plans with."""
    expected = DeviceLimits.from_profile(profile)
    problems = []
    for name in ("steps_per_mm", "travel_steps", "duty_limit", "duty_window_us"):
        got, want = getattr(device, name), getattr(expected, name)
        if abs(got - want) > 1e-6 * max(1.0, abs(want)):
            problems.append(f"{name}: device {got:g}, profile {profile.id} {want:g}")
    return problems


def carriage_said(robot: RobotProfile, ch: int) -> Carriage:
    """What a rig whose carriage is ``robot``, on channel ``ch``, says of it."""
    return Carriage(
        ch=ch,
        v_max_mm_s=robot.kinematics.v_max_mm_s,
        a_max_mm_s2=robot.kinematics.a_max_mm_s2,
        settle_ms=robot.kinematics.settle_ms,
        recovery_ms=robot.striker.recovery_ms,
        latency_ms=robot.striker.latency_ms,
        positions=tuple(note.steps for note in robot.notes),
    )


def as_it_says(robot: RobotProfile, said: Carriage | None) -> RobotProfile:
    """``robot`` with the numbers its rig gives for its carriage; as its profile has them
    for a rig that gives none. One with fewer bottles than the profile has the profile's
    lowest notes. ValueError for numbers no carriage can have."""
    if said is None:
        return robot
    inst, bot = robot.instrument, robot.instrument.bot
    kinematics = bot.kinematics.revised(
        {
            "v_max_mm_s": said.v_max_mm_s,
            "a_max_mm_s2": said.a_max_mm_s2,
            "settle_ms": said.settle_ms,
        }
    )
    striker = bot.striker.revised({"recovery_ms": said.recovery_ms, "latency_ms": said.latency_ms})
    notes = inst.notes[: len(said.positions)]
    moved = {"positions": said.positions, "kinematics": kinematics, "striker": striker}
    return RobotProfile(inst.revised({"notes": notes, "bot": bot.revised(moved)}))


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
