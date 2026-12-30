"""A scenario of the system check, and what its practice did."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field

from duet.conductor.practice import Practice
from duet.errors import Problem
from duet.instruments.profile import KeyboardProfile, RobotProfile, keyboard_profile
from duet.orchestrator.performers import piano_under
from duet.orchestrator.plan import Plan
from duet.protocol import (
    Message,
    Stop,
)
from duet.record import Mode

SCENARIO_LIMIT_S = 120  # no scenario takes longer: the song is a few bars


@dataclass
class Run:
    """What one scenario's practice did, and what the Hub planned for it."""

    scenario: Scenario
    practice: Practice
    plan: Plan  # bar 1 at 0
    robot: RobotProfile
    presses: list[tuple[int, int, bool]] = field(default_factory=list)  # (Hub µs, pitch, right)
    refused: Problem | None = None  # the second practice's answer (the busy scenario)

    @property
    def sent(self) -> list[tuple[int, Message]]:
        """(when it was sent, the message as sent), on the rig's clock."""
        return self.practice.gateways[0].sent

    @property
    def keyboard(self) -> KeyboardProfile:
        """The piano, its keys and strip as the rig is set up."""
        return piano_under(self.practice.gateways[0].strip, keyboard_profile())

    def reports(self, *kinds: str) -> list[dict]:
        return [r for r in self.practice.rig if r["kind"] in kinds]

    def to_hub(self, device_us: int) -> int:
        return self.practice.gateways[0].sync.to_hub(device_us)

    @property
    def stopped_at(self) -> int | None:
        """When a stop reached the rig (its clock), if one was sent."""
        return next((t for t, m in self.sent if isinstance(m, Stop)), None)


Outcome = Callable[[Run], list[dict]]


@dataclass(frozen=True)
class Scenario:
    name: str
    title: str
    expect: str  # what should happen, in a line
    mode: Mode
    outcome: Outcome  # the checks of what the scenario is about (the hardware's are shared)
    pianist: Pianist | None = None
    ends: str = "done"  # the practice's state at the end
    fault: str | None = None  # "busy": a second practice is asked for; "stop": it is stopped


@dataclass(frozen=True)
class Pianist:
    """A scripted pianist, who reads the song and counts in from the rig's count-in
    lights, as a person does, then presses each key ``offset_ms`` after its time
    (negative: early). ``wrong_at``: at that note (0 is the first), a neighbouring key
    first, the right one ``WRONG_FIX_MS`` later. ``stretch``: the pianist's own tempo,
    the time from each note to the next multiplied by these in turn (follow mode)."""

    offset_ms: int = 0
    wrong_at: int | None = None
    stretch: tuple[float, ...] = ()


def until(done: Callable[[], bool], practice: Practice) -> None:
    """Wait until ``done``, the practice is over or SCENARIO_LIMIT_S has passed."""
    deadline = time.monotonic() + SCENARIO_LIMIT_S
    while not done() and not practice.over and time.monotonic() < deadline:
        time.sleep(0.01)
