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
from duet.instruments.kinematics import move_time_s
from duet.instruments.profile import KeyboardProfile, RobotProfile
from duet.listener.listening import KeyInput, listen_until
from duet.music.song import COMMON_TIME, Song
from duet.music.timing import seconds_per_beat
from duet.orchestrator.performers import in_use, repair_bots
from duet.orchestrator.timelines import HOME_STEPS, OFF, led_count
from duet.protocol import LedFrameAt, MoveAt
from duet.record import PlayedNote

YOUR_TURN = (0, 40, 90)  # a soft blue over the whole strip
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
    position: int = HOME_STEPS

    def play(self, number: int, start: int) -> Turn:
        """One turn: light the strip and listen to the pianist's phrase (moving the
        carriage to where the answer will probably start), then answer it."""
        end = start + self.length.turn_us
        for device in self.devices:
            send_to(device, LedFrameAt(start, 0, led_count(self.keyboard), YOUR_TURN))
            send_to(device, LedFrameAt(end, 0, led_count(self.keyboard), OFF))
        self.keys.start_turn(number, start)  # a scripted pianist's cue
        self.position = _listen_and_preposition(
            self.keys, self.clock, start, end, self.answers, self.robot, self.devices,
            self.position,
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
            after=BackToBack({bot: self.position}, end, REPLY_BUFFER_S),
        )
        self.position = perf.end_steps[bot]
        return perf.start_us


def _listen_and_preposition(keys, clock, start, end, answers, robot, devices, position) -> int:
    """Listen until the turn ends. Meanwhile move the carriage to where the answer will
    probably start, so the robot can answer within a beat (FR-G1). Returns its position."""
    kin = robot.kinematics
    busy_until = 0

    def reposition() -> None:
        nonlocal position, busy_until
        heard = [p.pitch for p in keys.played if p.t_us >= start]
        guess = answers.predict_first(heard)
        now = clock.now_us()
        if guess is None or now < busy_until:
            return
        target = robot.notes[guess].steps
        if target == position:
            return
        t = now + REPOSITION_LEAD_US
        for device in devices:
            send_to(device, MoveAt(t, target, kin.v_max_mm_s, kin.a_max_mm_s2))
        busy_until = t + round(move_time_s(position, target, kin) * 1_000_000)
        position = target

    reposition()  # a recall answer is known before the pianist plays anything
    while clock.now_us() < end:
        if listen_until(keys, clock, end) and clock.now_us() < end:
            reposition()
    return position
