"""How the simulated rig makes a move and a strike of a note asked of it: the same rules as
the firmware's duet_carriage_plan.cpp, which the conformance tests hold it to."""

from __future__ import annotations

import math
from dataclasses import dataclass

from duet.instruments.kinematics import move_time_s
from duet.instruments.profile import RobotProfile
from duet.protocol import ReadyAt, RingAt

HOME_STEPS = 0


@dataclass(frozen=True)
class Leave:
    """The carriage is to leave for ``to_steps`` at ``t_us``."""

    t_us: int
    to_steps: int


@dataclass(frozen=True)
class Fire:
    """The striker is to fire at ``t_us``, for ``pulse_us``: ``late_us`` after it would have
    had to, for its bottle to sound when it was asked to."""

    t_us: int
    pulse_us: int
    late_us: int


class CarriagePlan:
    """The carriage's way through the notes asked of it, in the order they come."""

    def __init__(self, robot: RobotProfile) -> None:
        self.robot = robot
        self.steps_of = {note.midi: note.steps for note in robot.notes}
        self.start_from(HOME_STEPS)

    def start_from(self, steps: int) -> None:
        """What was planned is forgotten: the carriage is at ``steps``."""
        self.at = steps
        self.free_us = -math.inf  # from when the carriage may leave again
        self.recovered_us = -math.inf  # from when the solenoid may fire again

    def commands_for(self, note: RingAt | ReadyAt, now_us: int) -> list[Leave | Fire]:
        """What ``note`` asks of the carriage and the striker: a move, if it is elsewhere,
        just in time, and, to ring, a strike. As soon as they can, if it is asked for too
        late."""
        striker = self.robot.striker
        fires = note.t_us - round(striker.latency_ms * 1000)
        asked: list[Leave | Fire] = []
        to = self.steps_of[note.pitch]
        if to != self.at:
            takes = math.ceil(move_time_s(self.at, to, self.robot.kinematics) * 1_000_000)
            leaves = note.t_us if isinstance(note, ReadyAt) else fires - takes
            leaves = max(leaves, self.free_us, now_us)
            asked.append(Leave(leaves, to))
            self.free_us, self.at = leaves + takes, to
        if isinstance(note, RingAt):
            t = max(fires, self.free_us, self.recovered_us, now_us)
            pulse = striker.pulse_for_velocity(note.vel)
            asked.append(Fire(t, pulse, t - fires))
            self.free_us = t + pulse
            self.recovered_us = t + round(striker.recovery_ms * 1000)
        return asked
