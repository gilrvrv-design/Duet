"""Where a practice is: on a board at its link, on a simulated rig started for it, or on the
device a page is open on. Each kind knows how it is opened, how many practices it takes at
once, and what it is called; whoever uses one need not know which it is."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, field

from duet.conductor.link.gateway import DeviceGateway
from duet.conductor.microphone import PAGE
from duet.instruments.profile import RobotProfile
from duet.orchestrator.planfile import Board
from duet.protocol import Hello

GREET_TIMEOUT_S = 2.0  # a rig asked who it is answers within this
SIMULATED_AT_ONCE = 4  # simulated rigs playing at once, at most, unless the server says

Greeting = tuple[Hello, Board]  # who a rig says it is, and the board it describes


class Place(ABC):
    """Where a practice is: one at a time there, unless its kind says otherwise."""

    link: str  # as a page names it
    exclusive = True  # the next practice there waits for this one, or stops it

    @property
    @abstractmethod
    def name(self) -> str:
        """As a failure names it."""

    @abstractmethod
    def opened(self) -> AbstractContextManager[str]:
        """The place, ready for one practice while this is open: the link it answers at."""

    def refusal(self, playing: list[str]) -> str | None:
        """Why it takes no practice more while those titled ``playing`` are there; None if
        it does."""
        return f"practice {playing[0]!r} is running on {self.link}" if playing else None


class Rig(Place):
    """A place with a rig, which says who it is."""

    @abstractmethod
    def greeting(self, robot: RobotProfile | None) -> Greeting:
        """Who it says it is (``robot``: its carriage; None for a board without one)."""


@dataclass(frozen=True)
class LinkedRig(Rig):
    """A board at a link of its own (``ws://``, ``tcp://``, ``serial://``, ``rig://``): it
    takes one Hub at a time."""

    link: str

    @property
    def name(self) -> str:
        return f"the bottle rig at {self.link}"

    def opened(self) -> AbstractContextManager[str]:
        return nullcontext(self.link)

    def greeting(self, robot: RobotProfile | None) -> Greeting:
        return greeted(self.link, robot)


@dataclass
class SimulatedRigs(Rig):
    """A simulated rig for each practice, started for it and stopped after it, so none
    stops another: ``at_once`` of them at most. ``start`` starts one, which stops as it
    closes, and gives its link (duet.rig_sim.program: the studio's to give, as the
    conductor plays on any)."""

    start: Callable[[], AbstractContextManager[str]]
    at_once: int = SIMULATED_AT_ONCE
    link: str = field(default="simulated", init=False)
    exclusive = False
    _greeting: Greeting | None = field(default=None, init=False)

    @property
    def name(self) -> str:
        return "the simulated rig"

    def opened(self) -> AbstractContextManager[str]:
        return self.start()

    def greeting(self, robot: RobotProfile | None) -> Greeting:
        """One is started to be asked, once: every one is the same program."""
        if self._greeting is None:
            with self.start() as link:
                self._greeting = greeted(link, robot)
        return self._greeting

    def refusal(self, playing: list[str]) -> str | None:
        if len(playing) < self.at_once:
            return None
        return f"{len(playing)} people play here now, the most at once: try again in a few minutes"


@dataclass(frozen=True)
class PageDevice(Place):
    """The device a page is open on, where only its microphone is used: no rig. One at a
    time, as hearing the notes in its sound is heavy work for the Hub."""

    link: str = PAGE

    @property
    def name(self) -> str:
        return "the page"

    def opened(self) -> AbstractContextManager[str]:
        return nullcontext(self.link)


def greeted(link: str, robot: RobotProfile | None, timeout_s: float = GREET_TIMEOUT_S) -> Greeting:
    """Who the board at ``link`` says it is, asked now."""
    with DeviceGateway(link, timeout_s, resync_every_s=None, profile=robot) as rig:
        return rig.hello, rig.board
