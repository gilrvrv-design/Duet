"""How the orchestrator, the conductor and the checks see an instrument: thin, read-only views
of a ``duet.instruments.Instrument``. The instrument holds every fact and every rule;
a view only presents them the way its users need.

``RobotProfile``: an instrument played by a carriage-striker bot (notes with their
carriage positions, kinematics, striker). ``KeyboardProfile``: a keyboard played by a
human who follows an LED strip.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

from duet.instruments.instrument import (
    CalibrationInfo,
    CarriageStriker,
    Instrument,
    Kinematics,
    LedStrip,
    Sound,
    Striker,
    instrument,
    load_instrument_file,
    save_instrument_file,
)
from duet.instruments.reachability import Reachability
from duet.music.pitch import cents_between, midi_to_hz
from duet.music.song import DUO

__all__ = [
    "VIRTUAL_XYLOPHONE",
    "physical",
    "Bottle",
    "CalibrationInfo",
    "KeyboardProfile",
    "Kinematics",
    "RobotProfile",
    "Sound",
    "Striker",
    "keyboard_profile",
    "load_profile",
    "load_profile_file",
    "robot_profile",
    "save_profile_file",
]


VIRTUAL_XYLOPHONE = "bottles-virtual"  # what the emulated rig (firmware/boards/native) plays


@dataclass(frozen=True)
class Bottle:
    """One note of a carriage-striker bot: what it sounds, and where the carriage stops."""

    name: int  # MIDI number
    hz: float
    steps: int

    @property
    def midi(self) -> int:
        return self.name


@dataclass(frozen=True)
class RobotProfile:
    instrument: Instrument
    # as its profile has it, where a rig's own notes and times were put in since
    profiled: RobotProfile | None = field(default=None, compare=False, repr=False)

    def __post_init__(self) -> None:
        if not isinstance(self.instrument.bot, CarriageStriker):
            raise TypeError(f"{self.instrument.id} is not played by a carriage-striker bot")
        if self.instrument.sound is None:
            raise ValueError(f"{self.instrument.id}: a bot's instrument needs its sound")

    @property
    def id(self) -> str:
        return self.instrument.id

    @property
    def name(self) -> str:
        return self.instrument.name

    @property
    def kinematics(self) -> Kinematics:
        return self.instrument.bot.kinematics

    @property
    def striker(self) -> Striker:
        return self.instrument.bot.striker

    @property
    def said(self) -> Reachability | None:
        return self.instrument.bot.said

    @property
    def sound(self) -> Sound:
        return self.instrument.sound

    @property
    def calibration(self) -> CalibrationInfo | None:
        return self.instrument.calibration

    @property
    def tolerance_cents(self) -> float:
        return self.instrument.tolerance_cents

    @cached_property
    def notes(self) -> tuple[Bottle, ...]:
        return tuple(
            Bottle(n.midi, n.sounding_hz, steps)
            for n, steps in zip(self.instrument.notes, self.instrument.bot.positions, strict=True)
        )

    @property
    def pitches(self) -> list[int]:
        return self.instrument.pitches

    def bottle_index(self, midi: int) -> int | None:
        """Index of the note that sounds ``midi`` within the instrument's tolerance, using
        measured pitch."""
        target = midi_to_hz(midi)
        best = min(
            range(len(self.notes)), key=lambda i: abs(cents_between(target, self.notes[i].hz))
        )
        if abs(cents_between(target, self.notes[best].hz)) <= self.tolerance_cents:
            return best
        return None


@dataclass(frozen=True)
class KeyboardProfile:
    instrument: Instrument

    def __post_init__(self) -> None:
        inst = self.instrument
        if inst.range is None or inst.human is None or not isinstance(inst.human.guide, LedStrip):
            raise TypeError(f"{inst.id} is not a keyboard played by a human with an LED strip")

    @property
    def id(self) -> str:
        return self.instrument.id

    @property
    def low(self) -> int:
        return self.instrument.range[0]

    @property
    def high(self) -> int:
        return self.instrument.range[1]

    @property
    def led(self) -> LedStrip:
        return self.instrument.human.guide

    @property
    def tune(self) -> tuple[int, int] | None:
        """Where a tune lies for the right hand, lowest and highest key; None: anywhere."""
        return self.instrument.human.tune

    def contains(self, midi: int) -> bool:
        return self.low <= midi <= self.high


Profile = RobotProfile | KeyboardProfile


def _view(inst: Instrument) -> Profile:
    """A carriage-striker bot's instrument as a RobotProfile, else a keyboard."""
    if isinstance(inst.bot, CarriageStriker):
        return RobotProfile(inst)
    return KeyboardProfile(inst)


def load_profile_file(path: str | Path) -> Profile:
    return _view(load_instrument_file(path))


def save_profile_file(profile: Profile, path: str | Path) -> None:
    save_instrument_file(profile.instrument, path)


def load_profile(profile_id: str) -> Profile:
    """Load a built-in instrument's view by id, such as ``"bottles-v1"``."""
    return _view(instrument(profile_id))


def robot_profile(profile_id: str = DUO.bot_instrument) -> RobotProfile:
    return RobotProfile(instrument(profile_id))


def keyboard_profile(profile_id: str = DUO.human_instrument) -> KeyboardProfile:
    return KeyboardProfile(instrument(profile_id))


def physical(robot: RobotProfile) -> RobotProfile:
    """``robot``, or the physical rig's instrument it stands in for: what a real board plays
    by, where the virtual xylophone is faster than its motor."""
    stood_for = robot.instrument.stands_in_for
    return robot_profile(stood_for) if stood_for else robot
