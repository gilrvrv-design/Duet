"""Who plays each part (docs/design/esp-first.md): a bot or a human, on an instrument.

Each performer owns the rule for what it can play. A bot's rule comes from its
mechanism (a carriage-striker cannot be in two places at once); a human's from the
skill levels (duet.orchestrator.difficulty). Code asks the part's performer and never asks whether a
part is "the robot".
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from functools import cached_property
from types import MappingProxyType

from duet.instruments.instrument import CarriageStriker, Instrument, MidiOut, instrument
from duet.instruments.profile import KeyboardProfile, RobotProfile
from duet.music.pitch import midi_to_name
from duet.music.song import MIN_LEVEL, Event, LineUpError, Song
from duet.music.timing import timed_events
from duet.orchestrator import midi_bot
from duet.orchestrator.difficulty import check_pianist, pianist_difficulty
from duet.orchestrator.feasibility import check_robot
from duet.orchestrator.repair import RepairResult, repair_robot
from duet.orchestrator.timelines import white_keys
from duet.protocol import Channel

NO_OVERRIDES: Mapping[str, Instrument] = MappingProxyType({})


@dataclass(frozen=True)
class Bot:
    """A bot playing ``part``; what it can play depends on its mechanism: a carriage with
    a striker (travel time, one note at a time, duty cycle) or MIDI out (range and
    polyphony)."""

    part: str
    instrument: Instrument

    @property
    def mechanism(self) -> CarriageStriker | MidiOut:
        return self.instrument.bot

    @property
    def moves(self) -> bool:
        """Has a carriage: one per device, and it must be homed before playing."""
        return isinstance(self.mechanism, CarriageStriker)

    @cached_property
    def profile(self) -> RobotProfile:  # how the planner sees a carriage-striker bot
        return RobotProfile(self.instrument)

    def problems(self, score: Song) -> list[str]:
        if self.moves:
            return check_robot(score, self.profile, part=self.part).feedback().splitlines()
        return midi_bot.problems(score, self.part, self.instrument)

    def repair(self, score: Song, keep_tempo: bool = False) -> RepairResult:
        if self.moves:
            return repair_robot(score, self.profile, part=self.part, keep_tempo=keep_tempo)
        return midi_bot.repair(score, self.part, self.instrument)


@dataclass(frozen=True)
class Human:
    part: str
    instrument: Instrument
    level: int | None  # the target skill level; None: any

    @cached_property
    def profile(self) -> KeyboardProfile:  # how the light guide sees a keyboard
        return KeyboardProfile(self.instrument)

    def problems(self, score: Song) -> list[str]:
        return check_pianist(score, self.profile, part=self.part, target_level=self.level)

    def difficulty(self, score: Song) -> int:
        return pianist_difficulty(score, part=self.part)


Performer = Bot | Human


Instruments = Mapping[str, Instrument]  # by id: the ones in use, e.g. a calibrated rig


def in_use(*profiles: RobotProfile | KeyboardProfile) -> dict[str, Instrument]:
    """The instruments a command plays, by id (say, a calibrated rig from a file)."""
    return {p.id: p.instrument for p in profiles}


def performer(score: Song, part: str, instruments: Instruments = NO_OVERRIDES) -> Performer:
    """The part's performer, on the instrument in use: ``instruments`` (say, a rig's
    a calibrated instrument) before the built-in one with the same id."""
    info = score.parts[part]
    try:
        inst = instruments.get(info.instrument) or instrument(info.instrument)
    except KeyError:
        raise LineUpError(f"part {part!r}: unknown instrument {info.instrument!r}") from None
    if info.performer not in inst.performers:
        raise LineUpError(
            f"part {part!r}: {inst.name} cannot be played by a {info.performer} "
            f"(it can by: {', '.join(inst.performers)})"
        )
    if info.performer == "bot":
        return Bot(part, inst)
    return Human(part, inst, score.meta.difficulty_target)


def performers(score: Song, instruments: Instruments = NO_OVERRIDES) -> list[Performer]:
    return [performer(score, name, instruments) for name in score.parts]


def people(score: Song, instruments: Instruments = NO_OVERRIDES) -> list[Human]:
    """The performers of the parts a person plays."""
    return [p for p in performers(score, instruments) if isinstance(p, Human)]


def carriage_bots(score: Song, instruments: Instruments = NO_OVERRIDES) -> list[Bot]:
    """The performers of the parts a bot with a carriage plays (one carriage per device,
    homed before playing)."""
    return [p for p in performers(score, instruments) if isinstance(p, Bot) and p.moves]


@dataclass(frozen=True)
class OffTheKeys:
    """A person's notes that are not on their keyboard: their part, the keyboard, and
    those notes, in time order."""

    part: str
    keys: KeyboardProfile
    notes: list[Event]

    def __str__(self) -> str:
        first, notes = self.notes[0], "note" if len(self.notes) == 1 else "notes"
        return (
            f"the {self.part} part has {len(self.notes)} {notes} outside the lit keys "
            f"({midi_to_name(self.keys.low)}–{midi_to_name(self.keys.high)}), the first "
            f"{midi_to_name(first.pitch)} in bar {first.bar} beat {first.beat:g}"
        )


def off_the_keyboard(score: Song, instruments: Instruments = NO_OVERRIDES) -> OffTheKeys | None:
    """The first person's part with notes off their keyboard (the keys the light guide
    shows), or None when every person's note is on it."""
    for person in people(score, instruments):
        timed = timed_events(score, person.part)
        off = [t.event for t in timed if not person.profile.contains(t.event.pitch)]
        if off:
            return OffTheKeys(person.part, person.profile, off)
    return None


def keyboards_set_up(score: Song, instruments: Instruments, strip: Channel | None) -> Instruments:
    """``instruments`` with each person's keyboard under the strip of the board that lights
    it, as that board is set up; unchanged for a board that does not say (the simulated
    rig: its strip is the keyboard's own)."""
    if strip is None or not strip.leds_per_m:
        return instruments
    humans = [p.instrument for p in people(score, instruments)]
    return {**instruments, **{k.id: strip_over(k, strip) for k in humans}}


def strip_over(keyboard: Instrument, strip: Channel) -> Instrument:
    """``keyboard`` with ``strip`` over it, its white keys ``white_key_mm`` wide (the black
    keys and the gaps scaled with them): its first LED ``nudge_mm`` past the left edge of
    ``strip_key``, so ``first_led_mm`` past the board's piano's lowest key; its keys the
    board's piano's, ``low`` to ``high`` (as the board's piano_keyboard has it)."""
    guide = keyboard.human.guide
    w = strip.white_key_mm
    whites = white_keys(strip.low, strip.strip_key)
    led = {
        "leds_per_m": strip.leds_per_m,
        "white_key_mm": w,
        "black_key_mm": guide.black_key_mm * w / guide.white_key_mm,
        "key_gap_mm": guide.key_gap_mm * w / guide.white_key_mm,
        "first_led_mm": whites * w + strip.nudge_mm,
        "leds": strip.count,
    }
    return keyboard.revised(
        {"range": [strip.low, strip.high], "human": {"guide": guide.revised(led)}}
    )


def played_by_bots(score: Song) -> Song:
    """Every part played by a bot, as when nobody plays along and everything is heard
    (a piano part through the rig's MIDI out)."""
    parts = {name: info.revised({"performer": "bot"}) for name, info in score.parts.items()}
    return score.revised({"parts": parts})


def song_problems(score: Song, instruments: Instruments = NO_OVERRIDES) -> dict[str, list[str]]:
    """What each part's performer cannot play; empty lists when the score is playable."""
    return {p.part: p.problems(score) for p in performers(score, instruments)}


def human_difficulty(score: Song) -> int:
    """How hard the score is for the people playing it: its hardest human part."""
    return max((h.difficulty(score) for h in people(score)), default=MIN_LEVEL)


def repair_bots(
    score: Song, instruments: Instruments = NO_OVERRIDES, keep_tempo: bool = False
) -> RepairResult:
    """Make every bot part playable; humans' parts are left as written."""
    changes = []
    for bot in (p for p in performers(score, instruments) if isinstance(p, Bot)):
        result = bot.repair(score, keep_tempo)
        score, changes = result.song, changes + result.changes
    return RepairResult(score, changes)
