"""Carriage motion (spec §5.3 FR-R1): how long the striker needs between two bottles.

The carriage follows a trapezoidal (or, for short moves, triangular) speed profile.
"""

from __future__ import annotations

import math
from functools import lru_cache

from duet.instruments.profile import Kinematics, RobotProfile
from duet.instruments.reachability import Reachability


def travel_time_s(distance_mm: float, v_max: float, a_max: float) -> float:
    """Time to move ``distance_mm`` from rest to rest."""
    distance_mm = abs(distance_mm)
    if distance_mm == 0:
        return 0.0
    if distance_mm <= v_max**2 / a_max:  # never reaches top speed
        return 2.0 * math.sqrt(distance_mm / a_max)
    return distance_mm / v_max + v_max / a_max


def move_time_s(from_steps: int, to_steps: int, kin: Kinematics) -> float:
    """Travel plus settle time between two carriage positions (0 if they are the same)."""
    if from_steps == to_steps:
        return 0.0
    distance = (to_steps - from_steps) / kin.steps_per_mm
    return travel_time_s(distance, kin.v_max_mm_s, kin.a_max_mm_s2) + kin.settle_ms / 1000


def strike_interval_s(profile: RobotProfile, i: int, j: int) -> float:
    """Minimum time from a strike on bottle ``i`` to a strike on bottle ``j``.

    The striker must finish its pulse before the carriage moves; a repeat on the
    same bottle needs the solenoid recovery time.
    """
    move = move_time_s(profile.notes[i].steps, profile.notes[j].steps, profile.kinematics)
    return strike_gap_s(profile, move)


def strike_gap_s(profile: RobotProfile, move_s: float) -> float:
    """Minimum time from one strike to the next when the carriage moves ``move_s`` between
    them (0 on the same bottle): the longest pulse and the move, or the solenoid's
    recovery, whichever is longer."""
    pulse = profile.striker.pulse_us[1] / 1_000_000
    return max(profile.striker.recovery_ms / 1000, pulse + move_s)


def _whole_ms(seconds: float) -> int:
    """Rounded up, as the firmware rounds its own (whole_ms in duet_carriage_plan.cpp)."""
    return math.ceil(seconds * 1000)


@lru_cache(maxsize=32)  # profiles are immutable; planning asks for the same one often
def reachability(profile: RobotProfile) -> Reachability:
    """What the rig says of itself; worked out from the profile's numbers, as its firmware
    does, for one that has not been asked."""
    if profile.said is not None:
        return profile.said
    places, latency = range(len(profile.notes)), profile.striker.latency_ms
    home = (
        move_time_s(0, note.steps, profile.kinematics) + latency / 1000 for note in profile.notes
    )
    return Reachability(
        tuple(profile.pitches),
        tuple(tuple(_whole_ms(strike_interval_s(profile, i, j)) for j in places) for i in places),
        tuple(_whole_ms(s) for s in home),
        latency,
    )
