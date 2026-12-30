"""Plan files: plans stored on the device (its setlist), to play without the Hub.

The orchestrator does all the thinking once: it plans a song into the same timed
commands the conductor would stream live (moves, strikes, LED frames, count-in
included), with times counted from the start, and uploads them. The device homes, then plays them
from its own clock (firmware/lib/duet_core/src/duet_player.hpp).
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Literal

from duet.instruments.lights import led_frame
from duet.instruments.profile import KeyboardProfile, RobotProfile
from duet.music.song import Song
from duet.orchestrator.fitting import on_the_keys
from duet.orchestrator.performers import (
    Human,
    Instruments,
    Performer,
    carriage_bots,
    in_use,
    people,
    performers,
)
from duet.orchestrator.plan import Plan, build_plan
from duet.orchestrator.timelines import PlanError
from duet.protocol import (
    CHANNEL_KIND,
    PIANO_CHANNELS,
    PIANO_STRIP,
    RIG_CHANNELS,
    TITLE_BYTES,
    Carriage,
    Channel,
    LightAt,
    Message,
    NoteAt,
    StrikeAt,
    message_time_us,
)

SLOTS = 8  # firmware kSetlistSlots
MAX_LINES = 4000  # firmware kMaxPlanLines
MAX_PLAN_US = 3_600_000_000  # firmware kMaxPlanUs: nothing later than an hour


@dataclass(frozen=True)
class Board:
    """A board a plan file is for, as it describes itself (its greeting's channels, as its
    /api/info gives them): its channel of each kind, and its LED strip as it is set up
    (None: the keyboard profile's strip), and its carriage's own numbers (None: the
    profile's)."""

    channels: Mapping[str, int]
    strip: Channel | None = None
    carriage: Carriage | None = None


RIG = Board(RIG_CHANNELS)  # the bottle rig: its strip is the keyboard profile's
PIANO_BOARD = Board(PIANO_CHANNELS, PIANO_STRIP)  # the piano's own board, as built
BoardName = Literal["rig", "piano"]  # as a page names them
BOARDS: dict[BoardName, Board] = {"rig": RIG, "piano": PIANO_BOARD}


@dataclass(frozen=True)
class PlanFile:
    title: str
    commands: list[Message]  # timed commands, t_us from 0, in time order

    @property
    def duration_s(self) -> float:
        return message_time_us(self.commands[-1]) / 1e6 if self.commands else 0.0

    def text(self) -> str:
        """The plan as the device keeps it, and as its API takes it (PUT /api/setlist/<k>,
        docs/device-api.md): the title line, then one command per line."""
        lines = [json.dumps({"title": self.title}, ensure_ascii=False)]
        return "\n".join(lines + [m.to_json() for m in self.commands]) + "\n"


def plan_title(title: str) -> str:
    """The title as the device keeps it: one line of printable text, at most TITLE_BYTES
    of UTF-8 (the firmware refuses control characters)."""
    line = " ".join("".join(ch for ch in title if ch.isprintable() or ch.isspace()).split())
    if len(line.encode()) <= TITLE_BYTES:
        return line
    cut = line.encode()[: TITLE_BYTES - len("…".encode())].decode(errors="ignore")
    return cut.rstrip() + "…"


def plan_file(
    score: Song,
    robot: RobotProfile,
    keyboard: KeyboardProfile,
    board: Board,
) -> PlanFile:
    """The commands a live performance would send, from the home position, shifted so
    the first one is at t_us 0, for ``board``: on its channels, of the parts it has a
    channel for (``on_the_board``), its light cues on its strip as it is set up (as the
    rig's own planner lights them), each person's part fitted onto its piano's keys (as a
    practice fits it, ``fitted_to_keys``). A song lives on one device, which has one
    carriage: at most one bot part, and it must already be fitted to the rig
    (``fitting.for_the_rig``)."""
    playing = in_use(robot, keyboard)
    score = on_the_board(score, playing, board.channels)
    _one_carriage(score, playing)
    score, playing, _ = on_the_keys(score, playing, board.strip)
    # lit as the rig's own planner lights a song it is sent (Orchestrator Lite): no finish
    plan = build_plan(score, instruments=playing, finish=False, stored=True)
    messages = _as_led_frames(plan, score, playing)
    _fits_the_device(messages)
    return PlanFile(plan_title(score.meta.title), _from_zero(messages, board.channels))


def _as_led_frames(plan: Plan, score: Song, playing: Instruments) -> list[Message]:
    """``plan``'s messages with each light as the LED frame that shows it on the strip over
    its part's keyboard (none for a key past the strip): every firmware plays those."""
    keyboards = {p.part: p.profile for p in people(score, playing)}
    messages = [
        led_frame(m, keyboards[plan.part_of[m.seq]]) if isinstance(m, LightAt) else m
        for m in plan.messages
    ]
    return [m for m in messages if m is not None]


def _one_carriage(score: Song, playing: Instruments) -> None:
    """A song lives on one device, which has one carriage: at most one bot part with one."""
    carriages = [p.part for p in carriage_bots(score, playing)]
    if len(carriages) > 1:
        raise PlanError(f"a plan plays on one rig, which has one carriage: {carriages}")


def _fits_the_device(messages: list[Message]) -> None:
    """Something to play, within the lines and the time a stored plan holds."""
    if not messages:
        raise PlanError("the song has nothing to play")
    if len(messages) > MAX_LINES:
        raise PlanError(f"{len(messages)} commands; a stored plan holds at most {MAX_LINES}")
    if message_time_us(messages[-1]) - message_time_us(messages[0]) > MAX_PLAN_US:
        raise PlanError("the plan lasts over an hour: a stored plan holds at most one")


def _from_zero(messages: list[Message], channels: Mapping[str, int]) -> list[Message]:
    """``messages`` shifted so the first is at t_us 0, numbered from 0, each on the
    board's channel of its kind."""
    first = message_time_us(messages[0])
    return [
        replace(m, t_us=message_time_us(m) - first, seq=i, ch=channels[CHANNEL_KIND[type(m)]])
        for i, m in enumerate(messages)
    ]


def channel_kind(p: Performer) -> str:
    """The kind of channel a performer's commands play on: that of what it is sent
    (``CHANNEL_KIND``), a person's light cues, a carriage's strikes, or notes."""
    sent = LightAt if isinstance(p, Human) else StrikeAt if p.moves else NoteAt
    return CHANNEL_KIND[sent]


def on_the_board(score: Song, playing: Instruments, channels: Mapping[str, int]) -> Song:
    """The song with only the parts the device has a channel for: a board with a light
    strip and no carriage, say, lights the pianist's keys and plays no bottles. None at
    all is a PlanError."""
    kinds = {p.part: channel_kind(p) for p in performers(score, playing)}
    gone = [part for part, kind in kinds.items() if kind not in channels]
    if len(gone) == len(kinds):
        needs = ", ".join(sorted(set(kinds.values())))
        raise PlanError(f"the rig has no channel for any part: they need {needs}")
    return score.without(gone)


def check_slot(slot: int) -> int:
    if not 0 <= slot < SLOTS:
        raise PlanError(f"slot {slot} is outside 0..{SLOTS - 1}")
    return slot
