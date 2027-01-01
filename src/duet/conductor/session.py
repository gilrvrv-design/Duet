"""A call-and-response session (spec §5.5 FR-P2 "call & response", §5.7).

Turns alternate: the pianist plays a phrase while the light strip glows "your turn";
the robot answers right after with a variation of it. Repeat.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol

from duet.clock import Clock
from duet.conductor.perform import BackToBack, Player, home_all, one_rig, perform, send_to
from duet.instruments.kinematics import reachability
from duet.instruments.profile import KeyboardProfile, RobotProfile
from duet.listener.listening import KeyInput, listen_until
from duet.music.song import COMMON_TIME, Song
from duet.music.timing import seconds_per_beat
from duet.orchestrator.performers import in_use, repair_bots
from duet.protocol import Light, LightAt, ReadyAt
from duet.record import PlayedNote

REPOSITION_LEAD_US = 20_000  # a move is sent this far ahead of when it should start
REPLY_BUFFER_S = 0.05  # the answer starts this soon after the pianist's turn ends


class Note(Protocol):
    """A note of a phrase or its answer."""

    pitch: int


class Answer(Protocol):
    """What the robot answers a phrase with."""

    phrase: Sequence[Note]  # the pianist's, as it was taken
    kind: str  # how it is answered, in a word
    reply: Sequence[Note]
    song: Song | None  # the reply, to play; None: nothing to answer


class Answers(Protocol):
    """Answers the pianist's phrases (the songwriter's, given by the studio: the conductor
    writes no music)."""

    def predict_first(self, heard: list[int]) -> int | None:
        """The bottle the answer will probably start on, from the pitches heard so far."""

    def answer(self, played: list[PlayedNote], start_us: int) -> Answer:
        """The answer to what was ``played`` in the turn that began at ``start_us``."""


@dataclass
class Turn:
    phrase: Sequence[Note]
    kind: str
    reply: Sequence[Note]
    pianist_start_us: int
    pianist_end_us: int
    reply_start_us: int


@dataclass(frozen=True)
class TurnLength:
    """How long a turn is: ``bars`` of ``beats_per_bar`` at ``tempo_bpm``."""

    tempo_bpm: float = 90
    bars: int = 2
    beats_per_bar: int = COMMON_TIME[0]

    @property
    def beats(self) -> int:
        return self.bars * self.beats_per_bar

    @property
    def bar_us(self) -> int:
        return self.beats_per_bar * self._beat_us

    @property
    def turn_us(self) -> int:
        return self.beats * self._beat_us

    @property
    def _beat_us(self) -> int:
        return round(seconds_per_beat(self.tempo_bpm) * 1_000_000)


@dataclass
class Session:
    turns: list[Turn] = field(default_factory=list)
    played: list[PlayedNote] = field(default_factory=list)


def call_and_response(
    robot: RobotProfile,
    keyboard: KeyboardProfile,
    devices: list[Player],
    clock: Clock,
    keys: KeyInput,
    answers: Answers,
    length: TurnLength,
    turns: int = 4,
) -> Session:
    """``turns`` phrases of the pianist, each answered by ``answers`` at once."""
    home_all(devices)
    duet = _Duet(robot, keyboard, devices, clock, keys, answers, length)
    session = Session()
    start = clock.now_us() + length.bar_us  # one bar to get ready
    for number in range(turns):
        turn = duet.play(number, start)
        session.turns.append(turn)
        start = turn.reply_start_us + length.turn_us  # the pianist's next turn follows the answer
    session.played = list(keys.played)
    return session


@dataclass
class _Duet:
    """What every turn shares, and where the robot's carriage is between turns."""

    robot: RobotProfile
    keyboard: KeyboardProfile
    devices: list[Player]
    clock: Clock
    keys: KeyInput
    answers: Answers
    length: TurnLength
    at: int | None = None  # the bottle, by its note; None: home

    def play(self, number: int, start: int) -> Turn:
        """One turn: light the strip and listen to the pianist's phrase (moving the
        carriage to where the answer will probably start), then answer it."""
        end = start + self.length.turn_us
        for device in self.devices:
            send_to(device, LightAt(start, Light.YOUR_TURN, True))
            send_to(device, LightAt(end, Light.YOUR_TURN, False))
        self.keys.start_turn(number, start)  # a scripted pianist's cue
        self.at = _listen_and_preposition(
            self.keys, self.clock, start, end, self.answers, self.robot, self.devices,
            self.at,
        )  # fmt: skip
        answer = self.answers.answer(self.keys.played, start)
        reply_at = end if answer.song is None else self._play(answer.song, end)
        return Turn(answer.phrase, answer.kind, answer.reply, start, end, reply_at)

    def _play(self, answer: Song, end: int) -> int:
        """Play the robot's answer right after the turn ends, fitted to the rig at the
        session's beat; when it starts."""
        playing = in_use(self.robot, self.keyboard)
        answer = repair_bots(answer, playing, keep_tempo=True).song
        bot = answer.part_played_by("bot")
        perf = perform(
            answer,
            one_rig(answer, self.devices),
            self.clock,
            instruments=playing,
            after=BackToBack({bot: self.at} if self.at else {}, end, REPLY_BUFFER_S),
        )
        self.at = perf.ends_on[bot]
        return perf.start_us


def _listen_and_preposition(
    keys, clock, start, end, answers, robot, devices, at: int | None
) -> int | None:
    """Listen until the turn ends. Meanwhile move the carriage to where the answer will
    probably start, so the robot can answer within a beat (FR-G1). Returns its note then."""
    table = reachability(robot)
    busy_until = 0

    def reposition() -> None:
        nonlocal at, busy_until
        heard = [p.pitch for p in keys.played if p.t_us >= start]
        guess = answers.predict_first(heard)
        now = clock.now_us()
        if guess is None or now < busy_until:
            return
        target = table.pitches[guess]
        if target == at:
            return
        t = now + REPOSITION_LEAD_US
        for device in devices:
            send_to(device, ReadyAt(t, target))
        takes_s = table.lead_s(None if at is None else table.pitches.index(at), guess)
        busy_until = t + round(takes_s * 1_000_000)
        at = target

    reposition()  # a recall answer is known before the pianist plays anything
    while clock.now_us() < end:
        if listen_until(keys, clock, end) and clock.now_us() < end:
            reposition()
    return at
