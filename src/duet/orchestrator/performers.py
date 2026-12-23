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
        timed = [t.event for t in timed_events(score, person.part)]
        if off := off_keys(timed, person.profile):
            return OffTheKeys(person.part, person.profile, off)
    return None


OCTAVE = 12
SHIFTS = range(-10, 11)  # whole octaves: enough to bring any MIDI pitch to any key


@dataclass(frozen=True)
class KeysFit:
    """How a person's part was fitted onto their keyboard (``fitted_to_keys``): moved
    ``octaves`` whole octaves (up when positive), then ``folded`` notes still off the keys
    moved by octaves onto them, and ``dropped`` notes that, folded, doubled another; the
    keys ``low`` to ``high``."""

    part: str
    octaves: int
    folded: int
    dropped: int
    low: int
    high: int


def fitted_to_keys(
    score: Song, instruments: Instruments = NO_OVERRIDES
) -> tuple[Song, list[KeysFit]]:
    """``score`` with each person's part on their keyboard's keys, and how each part that
    was not was fitted. A part is moved by the whole octaves that put the most of its notes
    on the keys (of those, the smallest move, then upward); each note still off them is
    folded to its nearest octave on them, and dropped where it would sound while another
    note of the part sounds on that key. The bots' parts are left as they are."""
    fits = []
    for person in people(score, instruments):
        if not off_keys(score.part_events(person.part), person.profile):
            continue
        score, fit = _fitted(score, person.part, person.profile)
        fits.append(fit)
    return score, fits


def off_keys(notes: list[Event], keys: KeyboardProfile) -> list[Event]:
    """Those of ``notes`` that are not on ``keys``."""
    return [e for e in notes if not keys.contains(e.pitch)]


def _fitted(score: Song, part: str, keys: KeyboardProfile) -> tuple[Song, KeysFit]:
    """``score`` with ``part`` fitted onto ``keys`` (as ``fitted_to_keys`` does it)."""
    octaves = best_shift([e.pitch for e in score.part_events(part)], keys)
    moved = {i: e.pitch + OCTAVE * octaves for i, e in enumerate(score.events) if e.part == part}
    # a folded note gives way to one already on the keys, never the other way round
    bar = score.meta.beats_per_bar
    sounding: dict[int, list[tuple[float, float]]] = {}  # a key -> when its notes sound
    for i, p in moved.items():
        if keys.contains(p):
            sounding.setdefault(p, []).append(_beats(score.events[i], bar))
    events, folded, dropped = [], 0, 0
    for i, e in enumerate(score.events):
        if i not in moved:
            events.append(e)
            continue
        on = folded_onto(moved[i], keys)
        if on != moved[i]:
            start, end = _beats(e, bar)
            if any(s < end and start < t for s, t in sounding.get(on, [])):  # its key is held
                dropped += 1
                continue
            sounding.setdefault(on, []).append((start, end))
            folded += 1
        events.append(e.revised({"pitch": on}))
    fit = KeysFit(part, octaves, folded, dropped, keys.low, keys.high)
    return score.with_events(events), fit


def _beats(e: Event, beats_per_bar: int) -> tuple[float, float]:
    """When ``e`` sounds, in beats from bar 1 beat 1: its start and its end."""
    start = (e.bar - 1) * beats_per_bar + e.beat - 1
    return start, start + e.dur


def best_shift(pitches: list[int], keys: KeyboardProfile) -> int:
    """The whole octaves that put the most of ``pitches`` on ``keys``: of those, the
    smallest, then upward."""

    def on_keys(octaves: int) -> int:
        return sum(keys.contains(p + OCTAVE * octaves) for p in pitches)

    return max(SHIFTS, key=lambda octaves: (on_keys(octaves), -abs(octaves), octaves))


def folded_onto(pitch: int, keys: KeyboardProfile) -> int:
    """``pitch`` moved by whole octaves to its nearest octave on ``keys`` (a keyboard has
    an octave of keys at least, so it has one)."""
    if pitch < keys.low:
        return pitch + OCTAVE * -(-(keys.low - pitch) // OCTAVE)
    if pitch > keys.high:
        return pitch - OCTAVE * -(-(pitch - keys.high) // OCTAVE)
    return pitch


def keyboards_set_up(score: Song, instruments: Instruments, strip: Channel | None) -> Instruments:
    """``instruments`` with each person's keyboard under the strip of the board that lights
    it, as that board is set up; unchanged for a board that does not say (the simulated
    rig: its strip is the keyboard's own)."""
    if strip is None or not strip.leds_per_m:
        return instruments
    humans = [p.instrument for p in people(score, instruments)]
    return {**instruments, **{k.id: strip_over(k, strip) for k in humans}}


def piano_under(strip: Channel | None, keyboard: KeyboardProfile) -> KeyboardProfile:
    """The piano a board lights: ``keyboard`` under ``strip``, as the board is set up;
    ``keyboard`` itself for a board that does not say (as ``keyboards_set_up`` has it)."""
    if strip is None or not strip.leds_per_m:
        return keyboard
    return KeyboardProfile(strip_over(keyboard.instrument, strip))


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
