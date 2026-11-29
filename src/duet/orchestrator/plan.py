"""The plan: every part's timed messages, built from a song for the instruments
(spec FR-S6). Times count from bar 1 beat 1 at 0; :meth:`Plan.at` moves them."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace

from duet.music.song import PerformerKind, Song
from duet.music.timing import timed_events
from duet.orchestrator import midi_bot
from duet.orchestrator.performers import NO_OVERRIDES, Bot, Instruments, performers
from duet.orchestrator.timelines import (
    HOME_STEPS,
    CarriageTimeline,
    LedCue,
    carriage_timeline,
    led_plan,
)
from duet.protocol import LedFrameAt, Message, MoveAt, StrikeAt, message_time_us

OFF = (0, 0, 0)


@dataclass(frozen=True)
class PlannedNote:
    part: str
    performer: PerformerKind
    t_us: int
    pitch: int
    bar: int = 0


@dataclass(frozen=True)
class Plan:
    """Everything a performance sends, in time order, and which part each message is for."""

    messages: list[Message]
    part_of: dict[int, str]  # message seq -> part
    planned: list[PlannedNote]
    timelines: dict[str, CarriageTimeline]  # bot part -> its carriage timeline

    def at(self, start_us: int) -> Plan:
        """The same plan with bar 1 beat 1 at ``start_us`` (it was built for 0)."""
        return Plan(
            [replace(m, t_us=message_time_us(m) + start_us) for m in self.messages],
            self.part_of,
            [replace(n, t_us=n.t_us + start_us) for n in self.planned],
            self.timelines,
        )


def build_plan(
    score: Song,
    *,
    instruments: Instruments = NO_OVERRIDES,
    start_steps: Mapping[str, int] | None = None,
    count_in: bool = True,
) -> Plan:
    """Every part's messages: each bot part's moves and strikes, each human part's light
    cues (the first human part's lights also count everyone in). ``start_steps``: where
    each bot's carriage is now (default: home). Times count from bar 1 beat 1 at 0; see
    :meth:`Plan.at`."""
    start_steps = start_steps or {}

    def us(seconds: float) -> int:
        return round(seconds * 1_000_000)

    tagged: list[tuple[str, Message]] = []
    planned: list[PlannedNote] = []
    timelines: dict[str, CarriageTimeline] = {}
    counted_in = not count_in
    for p in performers(score, instruments):
        if isinstance(p, Bot) and not p.moves:  # MIDI out: a note on and a note off each
            tagged += [(p.part, m) for m in midi_bot.messages(score, p.part, p.instrument, us)]
            planned += [
                PlannedNote(p.part, "bot", us(t.start_s), t.event.pitch, t.event.bar)
                for t in timed_events(score, p.part)
            ]
        elif isinstance(p, Bot):
            robot = p.profile
            timeline = carriage_timeline(
                score, robot, start_steps.get(p.part, HOME_STEPS), part=p.part
            )
            timelines[p.part] = timeline
            kin = robot.kinematics
            for cmd in timeline.commands:
                if cmd.move_s > 0:
                    move = MoveAt(
                        us(cmd.move_start_s), cmd.target_steps, kin.v_max_mm_s, kin.a_max_mm_s2
                    )
                    tagged.append((p.part, move))
                tagged.append((p.part, StrikeAt(us(cmd.fire_s), cmd.pulse_us)))
                pitch = robot.pitches[cmd.bottle]
                planned.append(PlannedNote(p.part, "bot", us(cmd.sound_s), pitch, cmd.bar))
        else:
            cues = led_plan(score, p.profile, count_in_bars=0 if counted_in else 1, part=p.part)
            counted_in = True
            tagged += [(p.part, m) for cue in cues for m in _led_messages(cue, us)]
            planned += [
                PlannedNote(p.part, "human", us(t.start_s), t.event.pitch, t.event.bar)
                for t in timed_events(score, p.part)
            ]
    tagged.sort(key=lambda pm: message_time_us(pm[1]))
    messages = [replace(m, seq=i) for i, (_, m) in enumerate(tagged)]
    part_of = {i: part for i, (part, _) in enumerate(tagged)}
    planned.sort(key=lambda n: (n.t_us, n.part))
    return Plan(messages, part_of, planned, timelines)


def _led_messages(cue: LedCue, us) -> list[Message]:
    return [
        LedFrameAt(us(cue.on_s), cue.first_led, cue.count, cue.color),
        LedFrameAt(us(cue.off_s), cue.first_led, cue.count, OFF),
    ]
