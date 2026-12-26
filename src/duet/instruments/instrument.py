"""Instruments (docs/design/esp-first.md): what sounds, and how it can be played.

An instrument file says what the instrument is (its notes, as measured, and its sound)
and how it can be played: by a bot (``bot:``, a mechanism with its physical limits) and
by a human (``human:``, how the notes are shown to them). An instrument offers only the
performers it has a section for. Instrument facts live in YAML, not in code; a new
instrument is a new file, and a new way of playing is a new mechanism or guide here.
"""

from __future__ import annotations

from functools import cache
from importlib import resources
from pathlib import Path
from typing import Annotated, Literal, get_args

import yaml
from pydantic import Field, model_validator

from duet.music.pitch import cents_between, midi_to_hz, midi_to_name
from duet.music.song import FrozenModel, Pitch

SCHEMA = "duet-instrument/1"


class Note(FrozenModel):
    """One sounding note: its name, and its measured pitch where that can drift (a
    bottle's water level); an equal-tempered key needs no ``hz``."""

    name: Pitch
    hz: float | None = Field(None, gt=0)

    @property
    def midi(self) -> int:
        return self.name

    @property
    def sounding_hz(self) -> float:
        return self.hz if self.hz is not None else midi_to_hz(self.name)


class Sound(FrozenModel):
    decay_ms: float = Field(gt=0)
    # Overtones as multiples of the fundamental. Struck glass is not harmonic; the
    # listener masks these while a bottle rings (FR-H2).
    partials: tuple[float, ...] = (1.0, 2.0, 3.0)


class CalibrationInfo(FrozenModel):
    version: int = Field(ge=1)
    date: str  # ISO 8601
    source: str = ""


# How a bot plays ------------------------------------------------------------------


class Kinematics(FrozenModel):
    steps_per_mm: float = Field(gt=0)
    v_max_mm_s: float = Field(gt=0)
    a_max_mm_s2: float = Field(gt=0)
    settle_ms: float = Field(0, ge=0)
    travel_steps: int = Field(gt=0)
    # A setting, not a fact (DUET_CARRIAGE_SPEED): False, moves take no time. Never saved.
    limited: bool = Field(True, exclude=True)


class Striker(FrozenModel):
    pulse_us: tuple[int, int]
    recovery_ms: float = Field(ge=0)
    latency_ms: float = Field(0, ge=0)
    duty_limit: float = Field(0.2, gt=0, le=1)
    duty_window_s: float = Field(10.0, gt=0)  # the limit is on-time over any window this long

    @model_validator(mode="after")
    def _check_pulse(self) -> Striker:
        if not 0 < self.pulse_us[0] <= self.pulse_us[1]:
            raise ValueError("pulse_us must be (min, max) with 0 < min <= max")
        return self

    def pulse_for_velocity(self, vel: int) -> int:
        low, high = self.pulse_us
        return round(low + (high - low) * (vel - 1) / 126)


class CarriageStriker(FrozenModel):
    """One striker on a carriage that slides along the notes: one note at a time, and
    moving between notes takes time (duet.instruments.kinematics)."""

    mechanism: Literal["carriage_striker"]
    positions: tuple[int, ...] = Field(min_length=1)  # carriage steps, one per note
    kinematics: Kinematics
    striker: Striker

    @model_validator(mode="after")
    def _check_positions(self) -> CarriageStriker:
        steps = list(self.positions)
        if steps != sorted(steps) or len(set(steps)) != len(steps):
            raise ValueError("note positions must be strictly increasing")
        if steps[-1] > self.kinematics.travel_steps:
            raise ValueError("a note lies beyond the carriage travel")
        return self


class MidiOut(FrozenModel):
    """The instrument plays MIDI (a digital piano, a synth): the board sends it notes.
    Nothing moves, so any note in range can follow any other; ``polyphony`` limits how
    many sound at once."""

    mechanism: Literal["midi_out"]
    midi_channel: int = Field(0, ge=0, le=15)
    polyphony: int = Field(16, ge=1, le=128)


Mechanism = Annotated[CarriageStriker | MidiOut, Field(discriminator="mechanism")]


# How a human is guided --------------------------------------------------------------


class LedStrip(FrozenModel):
    """A strip of LEDs above a piano-style keyboard: each key lights the LEDs over it."""

    guide: Literal["led_strip"]
    leds_per_m: float = Field(gt=0)
    white_key_mm: float = Field(gt=0)
    black_key_mm: float = Field(11.0, gt=0)  # a black key's width
    key_gap_mm: float = Field(1.5, ge=0)  # dark between neighbouring keys' lights
    first_led_mm: float = 0.0  # how far the strip starts past the lowest key's left edge
    # LEDs on the strip; None: as many as reach the highest key. Keys it does not reach
    # stay dark.
    leds: int | None = Field(None, ge=1)
    # How many LEDs a white key and a black key light, the middle ones of those over it,
    # so every key looks the same; the highest key lights all over it. None: all over it.
    white_key_leds: int | None = Field(None, ge=1)
    black_key_leds: int | None = Field(None, ge=1)


Guide = Annotated[LedStrip, Field(discriminator="guide")]


class HumanPlay(FrozenModel):
    guide: Guide
    # Where a tune lies for the right hand, lowest and highest: a tune written elsewhere is
    # played whole octaves nearer (duet.orchestrator.for_piano). None: where written.
    tune: tuple[Pitch, Pitch] | None = None


# The instrument ---------------------------------------------------------------------


class Instrument(FrozenModel):
    schema_id: Literal["duet-instrument/1"] = Field(SCHEMA, alias="schema")
    id: str
    # The instrument whose songs it plays, where it is another rig of it (the virtual
    # xylophone); None: its own.
    stands_in_for: str | None = None
    name: str
    # Either the notes one by one (tuned bottles, bars), or every semitone in a range.
    notes: tuple[Note, ...] = ()
    range: tuple[Pitch, Pitch] | None = None
    sound: Sound | None = None
    midi_program: int = Field(0, ge=0, le=127)  # General MIDI program (0-based) for export
    # How far a note may sound from its name and still play that note. Calibration
    # renames a note that drifts further (calibration.RENAME_CENTS).
    tolerance_cents: float = Field(50.0, gt=0, le=100)
    calibration: CalibrationInfo | None = None
    bot: Mechanism | None = None
    human: HumanPlay | None = None

    model_config = FrozenModel.model_config | {"populate_by_name": True}

    @model_validator(mode="after")
    def _check(self) -> Instrument:
        if bool(self.notes) == (self.range is not None):
            raise ValueError("give either notes or a range")
        if self.range is not None and self.range[0] > self.range[1]:
            raise ValueError("range: the low note is above the high note")
        if self.bot is None and self.human is None:
            raise ValueError("nothing can play it: give a bot or a human section")
        if len({n.midi for n in self.notes}) != len(self.notes):
            raise ValueError("two notes share a pitch")
        for n in self.notes:
            off = cents_between(midi_to_hz(n.midi), n.sounding_hz)
            if abs(off) > self.tolerance_cents:
                raise ValueError(
                    f"note {midi_to_name(n.midi)} sounds {n.sounding_hz:g} Hz, {off:+.0f} "
                    f"cents off its name (tolerance {self.tolerance_cents:g}); rename or "
                    "retune it"
                )
        if isinstance(self.bot, CarriageStriker) and len(self.bot.positions) != len(self.notes):
            raise ValueError("the bot needs one position per note")
        return self

    @property
    def named_in_songs(self) -> str:
        """The id a song's part gives for what this instrument plays."""
        return self.stands_in_for or self.id

    @property
    def pitches(self) -> list[int]:
        if self.range is not None:
            return list(range(self.range[0], self.range[1] + 1))
        return [n.midi for n in self.notes]

    @property
    def performers(self) -> tuple[str, ...]:
        """Who can play it: "bot", "human", or both."""
        return tuple(p for p in ("bot", "human") if getattr(self, p) is not None)


CARRIAGE_SPEED = "DUET_CARRIAGE_SPEED"  # the setting the CLI and the app read as they start
CarriageSpeed = Literal["limited", "unlimited"]
_planned_speed: CarriageSpeed = "limited"  # as plan_carriages last set it


def plan_carriages(speed: str) -> None:
    """Plan every carriage instrument loaded from now on as ``speed`` says ("limited" or
    "unlimited", ``as_set``): the CLI and the app set it from DUET_CARRIAGE_SPEED as they
    start."""
    global _planned_speed
    if speed not in get_args(CarriageSpeed):
        raise ValueError(f"{CARRIAGE_SPEED} is {speed!r}: give limited or unlimited")
    _planned_speed = speed  # type: ignore[assignment]  # one of CarriageSpeed, checked above
    instrument.cache_clear()  # the built-in ones, loaded as it was before


def parse_instrument(data: dict) -> Instrument:
    return as_set(Instrument.model_validate(data), _planned_speed)


def as_set(inst: Instrument, speed: CarriageSpeed) -> Instrument:
    """``inst`` planned for at ``speed``: "unlimited", its carriage moves in no time, so
    neither the planner, the repair nor the composer is held back by the motor (the real
    rig then arrives late on fast leaps)."""
    if not isinstance(inst.bot, CarriageStriker):
        return inst
    kinematics = inst.bot.kinematics.revised({"limited": speed == "limited"})
    return inst.revised({"bot": inst.bot.revised({"kinematics": kinematics})})


def load_instrument_file(path: str | Path) -> Instrument:
    return parse_instrument(yaml.safe_load(Path(path).read_text(encoding="utf-8")))


def save_instrument_file(instrument: Instrument, path: str | Path) -> None:
    data = instrument.model_dump(mode="json", by_alias=True, exclude_none=True)
    Path(path).write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


@cache
def instrument(instrument_id: str) -> Instrument:
    """A built-in instrument by id, such as ``"bottles-v1"``."""
    resource = resources.files("duet.instruments.profiles") / f"{instrument_id}.yaml"
    if not resource.is_file():
        raise KeyError(f"unknown instrument: {instrument_id}")
    return parse_instrument(yaml.safe_load(resource.read_text(encoding="utf-8")))
