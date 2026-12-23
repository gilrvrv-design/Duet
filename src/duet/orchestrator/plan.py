"""The plan: every part's timed messages, built from a song for the instruments
(spec FR-S6). Times count from bar 1 beat 1 at 0; :meth:`Plan.at` moves them."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, replace

from duet.music.song import PerformerKind, Song
from duet.music.timing import timed_events
from duet.orchestrator import midi_bot
from duet.orchestrator.performers import NO_OVERRIDES, Bot, Instruments, performers
from duet.orchestrator.timelines import (
    COUNT_IN_BARS,
    HOME_STEPS,
    OFF,
    CarriageTimeline,
    LedCue,
    carriage_timeline,
    early_lights,
    led_plan,
)
from duet.protocol import LedFrameAt, Message, MoveAt, StrikeAt, message_time_us


@dataclass(frozen=True)
class PlannedNote:
    part: str
    performer: PerformerKind
    t_us: int
    dur_us: int  # as written: a bottle rings on, but the score holds the note this long
    pitch: int
    bar: int = 0


def human_onsets(planned: list[PlannedNote]) -> list[tuple[int, list[int]]]:
    """The people's onsets among ``planned``, in time order: (its t_us, the keys played
    at it, as planned)."""
    keys: dict[int, list[int]] = {}
    for n in planned:
        if n.performer == "human":
            keys.setdefault(n.t_us, []).append(n.pitch)
    return sorted(keys.items())


@dataclass(frozen=True)
class Plan:
    """Everything a performance sends, in time order, and which part each message is for."""

    messages: list[Message]
    part_of: dict[int, str]  # message seq -> part
    planned: list[PlannedNote]
    timelines: dict[str, CarriageTimeline]  # bot part -> its carriage timeline
    # A message that lights or puts out a key as a note is played (its "play now" light
    # goes out, a "next key" light comes on or goes out) -> that note's start: wait mode
    # sends it as soon as the note is heard.
    lit_since: dict[int, int]
    # Wait mode, each of the people's onsets (its time) -> when its early light comes on,
    # and when the note before on each of its keys ends as written (``keys_from``).
    keys_from: dict[int, int]
    keys_free: dict[int, int]

    def at(self, start_us: int) -> Plan:
        """The same plan with bar 1 beat 1 at ``start_us`` (it was built for 0)."""
        return Plan(
            [replace(m, t_us=message_time_us(m) + start_us) for m in self.messages],
            self.part_of,
            [replace(n, t_us=n.t_us + start_us) for n in self.planned],
            self.timelines,
            {seq: t + start_us for seq, t in self.lit_since.items()},
            {t + start_us: since + start_us for t, since in self.keys_from.items()},
            {t + start_us: free + start_us for t, free in self.keys_free.items()},
        )


def build_plan(
    score: Song,
    *,
    instruments: Instruments = NO_OVERRIDES,
    start_steps: Mapping[str, int] | None = None,
    count_in: bool = True,
    show_next: bool = False,
    finish: bool = True,
    stored: bool = False,
) -> Plan:
    """Every part's messages: each bot part's moves and strikes, each human part's light
    cues (the first human part's lights also count everyone in; with ``finish``, the last
    one's glow once the song has ended; with ``show_next``, each lights the next keys
    too; ``stored``: lit as the rig's own planner lights a stored plan). ``start_steps``:
    where each bot's carriage is now (default: home). Times count from bar 1 beat 1 at 0;
    see :meth:`Plan.at`."""
    start_steps = start_steps or {}
    tagged: list[tuple[str, Message, int | None]] = []  # part, message, lit since
    planned: list[PlannedNote] = []
    timelines: dict[str, CarriageTimeline] = {}
    early: dict[int, int] = {}  # a person's note's start -> when its early light comes on
    counted_in = not count_in
    line_up = performers(score, instruments)
    last_human = next((p for p in reversed(line_up) if not isinstance(p, Bot)), None)
    for p in line_up:
        if isinstance(p, Bot) and not p.moves:
            messages, notes = _midi_part(score, p)
            entries = [(m, None) for m in messages]
        elif isinstance(p, Bot):
            start = start_steps.get(p.part, HOME_STEPS)
            timelines[p.part] = carriage_timeline(score, p.profile, start, part=p.part)
            messages, notes = _carriage_part(p, timelines[p.part])
            entries = [(m, None) for m in messages]
        else:
            lights_for = _Lights(not counted_in, show_next, finish and p is last_human, stored)
            entries, notes, lights = _light_part(score, p, lights_for)
            early |= {t: max(on, early.get(t, on)) for t, on in lights.items()}
            counted_in = True
        tagged += [(p.part, m, since) for m, since in entries]
        planned += notes
    tagged.sort(key=lambda pm: message_time_us(pm[1]))
    messages = [replace(m, seq=i) for i, (_, m, _) in enumerate(tagged)]
    part_of = {i: part for i, (part, _, _) in enumerate(tagged)}
    lit_since = {i: since for i, (_, _, since) in enumerate(tagged) if since is not None}
    planned.sort(key=lambda n: (n.t_us, n.part))
    return Plan(messages, part_of, planned, timelines, lit_since, *keys_from(planned, early))


def keys_from(
    planned: list[PlannedNote], early: Mapping[int, int]
) -> tuple[dict[int, int], dict[int, int]]:
    """For wait mode, each of the people's onsets (its time) -> from when a key pressed
    may be its note's: its early light (``early``: a note's start -> when that light comes
    on; a note without one, from its start; a chord's, when every one of its notes' is
    on). And, for an onset with a note on a key the part played before, -> when that
    note before ends as written (no later than the onset): a microphone may still hear
    it, as if pressed again."""
    lit: dict[int, int] = {}
    free: dict[int, int] = {}
    ended: dict[tuple[str, int], int] = {}  # (part, key) -> when its last note ends
    for n in sorted((n for n in planned if n.performer == "human"), key=lambda n: n.t_us):
        on = early.get(n.t_us, n.t_us)
        lit[n.t_us] = max(lit.get(n.t_us, on), on)
        if (n.part, n.pitch) in ended:
            end = min(n.t_us, ended[n.part, n.pitch])
            free[n.t_us] = max(free.get(n.t_us, end), end)
        ended[n.part, n.pitch] = n.t_us + n.dur_us
    return lit, free


def _us(seconds: float) -> int:
    return round(seconds * 1_000_000)


def _midi_part(score: Song, p: Bot) -> tuple[list[Message], list[PlannedNote]]:
    """A bot on MIDI out: a note on and a note off for each of its notes."""
    return midi_bot.messages(score, p.part, p.instrument, _us), _planned(score, p.part, "bot")


def _carriage_part(p: Bot, timeline: CarriageTimeline) -> tuple[list[Message], list[PlannedNote]]:
    """A bot on a carriage: a move to each bottle (where it has to move), then a strike;
    each note is heard when its bottle sounds."""
    robot = p.profile
    kin = robot.kinematics
    messages: list[Message] = []
    planned = []
    for cmd in timeline.commands:
        fire = _us(cmd.fire_s)
        if cmd.move_s > 0:
            # Leave a whole number of microseconds ahead, rounded up: rounding the start and
            # the strike apart could put the carriage a microsecond late (NOT_ARRIVED).
            start = fire - math.ceil(cmd.move_s * 1_000_000)
            messages.append(MoveAt(start, cmd.target_steps, kin.v_max_mm_s, kin.a_max_mm_s2))
        messages.append(StrikeAt(fire, cmd.pulse_us))
        pitch = robot.pitches[cmd.bottle]
        planned.append(PlannedNote(p.part, "bot", _us(cmd.sound_s), _us(cmd.dur_s), pitch, cmd.bar))
    return messages, planned


@dataclass(frozen=True)
class _Lights:
    """Which of the light cues a person's part has besides its notes'."""

    count_in: bool  # the count-in
    show_next: bool  # the next keys
    finish: bool  # the glow once the song has ended
    stored: bool  # lit as the rig's own planner lights a stored plan


def _light_part(
    score: Song, p, lights_for: _Lights
) -> tuple[list[tuple[Message, int | None]], list[PlannedNote], dict[int, int]]:
    """A person guided by lights: each note's lights on, then off, and the others
    ``lights_for`` asks for. With each message, for one sent as a note is played, that
    note's start (else None). And for each note's start with an early window, when it
    opens."""
    bars = COUNT_IN_BARS if lights_for.count_in else 0
    cues = led_plan(
        score, p.profile, count_in_bars=bars, part=p.part,
        show_next=lights_for.show_next, finish=lights_for.finish, stored=lights_for.stored,
    )  # fmt: skip
    lights: list[tuple[Message, int | None]] = []
    for cue in cues:
        on, off = _led_messages(cue)
        lights += [(on, _with(cue.on_with)), (off, _with(cue.off_with))]
    early = early_lights(score, p.profile, count_in_bars=bars, part=p.part)
    windows = {_us(start): _us(on) for start, on in early.items()}
    return lights, _planned(score, p.part, "human"), windows


def _with(note_s: float | None) -> int | None:
    return None if note_s is None else _us(note_s)


def _planned(score: Song, part: str, performer: PerformerKind) -> list[PlannedNote]:
    """When each of the part's notes is due, as written."""
    return [
        PlannedNote(part, performer, _us(t.start_s), _us(t.duration_s), t.event.pitch, t.event.bar)
        for t in timed_events(score, part)
    ]


def _led_messages(cue: LedCue) -> list[Message]:
    return [
        LedFrameAt(_us(cue.on_s), cue.first_led, cue.count, cue.color),
        LedFrameAt(_us(cue.off_s), cue.first_led, cue.count, OFF),
    ]
