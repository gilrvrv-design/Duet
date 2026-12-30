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
from duet.instruments.lights import led_count, white_keys
from duet.instruments.profile import KeyboardProfile, RobotProfile
from duet.music.pitch import midi_to_name
from duet.music.song import MIN_LEVEL, Event, LineUpError, Song
from duet.music.timing import timed_events
from duet.orchestrator import midi_bot
from duet.orchestrator.difficulty import check_pianist, pianist_difficulty
from duet.orchestrator.feasibility import check_robot, check_written
from duet.orchestrator.passages import OCTAVE, SHIFTS, Note, onto_keys
from duet.orchestrator.repair import RepairResult, for_the_bottles, repair_robot
from duet.protocol import LED_STRIP, Channel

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

    def written_problems(self, score: Song) -> list[str]:
        """What ``part`` asks that the instrument does not have, whatever rig plays it."""
        if self.moves:
            return check_written(score, self.profile, part=self.part).feedback().splitlines()
        return midi_bot.problems(score, self.part, self.instrument)

    def written(self, score: Song) -> RepairResult:
        """``part`` as the instrument can play it on any rig (``written_problems`` gone)."""
        if self.moves:
            return for_the_bottles(score, self.profile, part=self.part)
        return midi_bot.repair(score, self.part, self.instrument)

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

    written_problems = problems  # the piano's keys and the level: no rig in them

    def difficulty(self, score: Song) -> int:
        return pianist_difficulty(score, part=self.part)


Performer = Bot | Human


Instruments = Mapping[str, Instrument]  # by id: the ones in use, e.g. a calibrated rig


def in_use(*profiles: RobotProfile | KeyboardProfile) -> dict[str, Instrument]:
    """The instruments a command plays, by the id songs name them by (say, a calibrated
    rig from a file, or the virtual xylophone for the physical one)."""
    return {p.instrument.named_in_songs: p.instrument for p in profiles}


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
    return [performer(score, part, instruments) for part in score.parts_played_by("human")]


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


@dataclass(frozen=True)
class KeysFit:
    """How a person's part was fitted onto their keys (``fitted_to_keys``): moved
    ``octaves`` whole octaves (up when positive), then ``folded`` notes moved by octaves
    besides, in passages, and ``dropped`` notes that, so moved, doubled another; the keys
    ``low`` to ``high``."""

    part: str
    octaves: int
    folded: int
    dropped: int
    low: int
    high: int


def fitted_to_keys(
    score: Song,
    instruments: Instruments = NO_OVERRIDES,
    heard: tuple[int, int] | None = None,
    piano: KeyboardProfile | None = None,
) -> tuple[Song, list[KeysFit]]:
    """``score`` with each person's part on their keyboard's keys, and how each part that
    was not was fitted. ``heard``: the lowest and highest keys a microphone that listens to
    them hears: only those are used, as a key it misses is graded as not played, or waited
    for in vain. ``piano``: the site's piano of a size, on the screen: only its keys are
    used, as only they are drawn. A
    part is moved by the whole octaves that put the most of its notes on the keys (of
    those, the smallest move, then upward); where notes are still off them, whole passages
    move (``passages.onto_keys``), and of two notes that would then sound at once on one
    key, one is dropped. The bots' parts are left as they are."""
    fits = []
    for person in people(score, instruments):
        keys = keys_to_play(person.profile, heard, piano)
        if all(e.pitch in keys for e in score.part_events(person.part)):
            continue
        score, fit = _fitted(score, person.part, keys)
        fits.append(fit)
    return score, fits


def keys_to_play(
    keyboard: KeyboardProfile,
    heard: tuple[int, int] | None,
    piano: KeyboardProfile | None = None,
) -> range:
    """The pitches of ``keyboard``'s keys, of those only the ones of the site's ``piano``
    of a size if one is played, and of those only the ones ``heard`` (lowest, highest)
    where a microphone listens, if there is an octave of them: with fewer, a note may have
    nowhere to go."""
    keys = range(keyboard.low, keyboard.high + 1)
    if piano is not None:
        keys = range(max(keys.start, piano.low), min(keys.stop, piano.high + 1))
    if heard is None:
        return keys
    both = range(max(keys.start, heard[0]), min(keys.stop, heard[1] + 1))
    return both if len(both) >= OCTAVE else keys


def off_keys(notes: list[Event], keys: KeyboardProfile) -> list[Event]:
    """Those of ``notes`` that are not on ``keys``."""
    return [e for e in notes if not keys.contains(e.pitch)]


def _fitted(score: Song, part: str, keys: range) -> tuple[Song, KeysFit]:
    """``score`` with ``part`` fitted onto ``keys`` (as ``fitted_to_keys`` does it)."""
    of_part = [i for i, e in enumerate(score.events) if e.part == part]
    octaves = best_shift([score.events[i].pitch for i in of_part], keys)
    bar = score.meta.beats_per_bar
    whole = [_note(score.events[i], OCTAVE * octaves, bar) for i in of_part]
    hand = score.parts[part].hand
    pitches = onto_keys(whole, keys, None if hand == "both" else hand)
    on = dict(zip(of_part, pitches, strict=True))
    events = [
        e.revised({"pitch": on[i]}) if i in on else e
        for i, e in enumerate(score.events)
        if on.get(i, e.pitch) is not None
    ]
    folded = sum(p not in (None, n.pitch) for p, n in zip(pitches, whole, strict=True))
    fit = KeysFit(part, octaves, folded, pitches.count(None), keys[0], keys[-1])
    return score.with_events(events), fit


def _note(e: Event, semitones: int, beats_per_bar: int) -> Note:
    """``e`` moved by ``semitones``, in beats from bar 1 beat 1."""
    start = (e.bar - 1) * beats_per_bar + e.beat - 1
    return Note(start, start + e.dur, e.pitch + semitones)


def best_shift(pitches: list[int], keys: range) -> int:
    """The whole octaves that put the most of ``pitches`` on ``keys``: of those, the
    smallest, then upward."""

    def on_keys(octaves: int) -> int:
        return sum(p + OCTAVE * octaves in keys for p in pitches)

    return max(SHIFTS, key=lambda octaves: (on_keys(octaves), -abs(octaves), octaves))


def keyboards_set_up(score: Song, instruments: Instruments, strip: Channel | None) -> Instruments:
    """``instruments`` with each person's keyboard under the strip of the board that lights
    it, as that board is set up; unchanged for a board that does not say (the simulated
    rig: its strip is the keyboard's own)."""
    if strip is None or not strip.says_setup:
        return instruments
    humans = [p.instrument for p in people(score, instruments)]
    return {**instruments, **{k.id: strip_over(k, strip) for k in humans}}


def piano_under(strip: Channel | None, keyboard: KeyboardProfile) -> KeyboardProfile:
    """The piano a board lights: ``keyboard`` under ``strip``, as the board is set up;
    ``keyboard`` itself for a board that does not say (the simulated rig: its strip is the
    keyboard's own)."""
    if strip is None or not strip.says_setup:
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


def strip_said(keyboard: KeyboardProfile, ch: int, lights: bool) -> Channel:
    """The LED strip over ``keyboard`` as a board says it is set up, on channel ``ch``
    (``strip_over``'s inverse); ``lights``: whether its firmware takes them."""
    led = keyboard.led
    return Channel(
        ch=ch, kind=LED_STRIP, count=led_count(keyboard), strip_key=keyboard.low,
        nudge_mm=led.first_led_mm, leds_per_m=led.leds_per_m, white_key_mm=led.white_key_mm,
        low=keyboard.low, high=keyboard.high, lights=lights,
    )  # fmt: skip


def played_by_bots(score: Song) -> Song:
    """Every part played by a bot, as when nobody plays along and everything is heard
    (a piano part through the rig's MIDI out)."""
    parts = {name: info.revised({"performer": "bot"}) for name, info in score.parts.items()}
    return score.revised({"parts": parts})


def song_problems(score: Song, instruments: Instruments = NO_OVERRIDES) -> dict[str, list[str]]:
    """What each part's performer cannot play; empty lists when the score is playable."""
    return {p.part: p.problems(score) for p in performers(score, instruments)}


def written_problems(score: Song, instruments: Instruments = NO_OVERRIDES) -> dict[str, list[str]]:
    """What each part asks that its instrument does not have, whatever rig plays it (the
    songwriter's check; ``song_problems`` adds what a rig cannot play)."""
    return {p.part: p.written_problems(score) for p in performers(score, instruments)}


def written_for(score: Song, instruments: Instruments = NO_OVERRIDES) -> RepairResult:
    """Every bot part as its instrument can play it on any rig; humans' parts as written
    (the songwriter's last resort; ``repair_bots`` fits a rig)."""
    changes = []
    for bot in (p for p in performers(score, instruments) if isinstance(p, Bot)):
        result = bot.written(score)
        score, changes = result.song, changes + result.changes
    return RepairResult(score, changes)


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
