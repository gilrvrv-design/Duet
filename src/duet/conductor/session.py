"""A call-and-response session (spec §5.5 FR-P2 "call & response", §5.7).

Turns alternate: the pianist plays a phrase while the light strip glows "your turn";
the robot answers right after with a variation of it. Repeat.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from duet.clock import Clock
from duet.conductor.perform import Player, home_all, one_rig, perform, send_to
from duet.instruments.kinematics import move_time_s
from duet.instruments.profile import KeyboardProfile, RobotProfile
from duet.listener.listening import KeyInput, listen_until
from duet.music.song import COMMON_TIME
from duet.music.timing import seconds_per_beat
from duet.orchestrator.performers import in_use
from duet.orchestrator.timelines import HOME_STEPS, OFF, led_count
from duet.protocol import LedFrameAt, MoveAt
from duet.record import PlayedNote
from duet.songwriter.respond import PhraseNote, Responder, capture, reply_song

YOUR_TURN = (0, 40, 90)  # a soft blue over the whole strip
REPOSITION_LEAD_US = 20_000  # a move is sent this far ahead of when it should start
REPLY_BUFFER_S = 0.05  # the answer starts this soon after the pianist's turn ends


@dataclass
class Turn:
    phrase: list[PhraseNote]
    kind: str
    reply: list[PhraseNote]
    pianist_start_us: int
    pianist_end_us: int
    reply_start_us: int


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
    tempo_bpm: float = 90,
    bars_per_turn: int = 2,
    turns: int = 4,
    beats_per_bar: int = COMMON_TIME[0],
) -> Session:
    home_all(devices)
    duet = _Turns(robot, keyboard, devices, clock, keys, tempo_bpm, bars_per_turn * beats_per_bar,
                  beats_per_bar)  # fmt: skip
    session = Session()
    start = clock.now_us() + beats_per_bar * duet.beat_us  # one bar to get ready
    for number in range(turns):
        turn = duet.play(number, start)
        session.turns.append(turn)
        start = turn.reply_start_us + duet.turn_us  # the pianist's next turn follows the answer
    session.played = list(keys.played)
    return session


@dataclass
class _Turns:
    """What every turn shares, and where the robot's carriage is between turns."""

    robot: RobotProfile
    keyboard: KeyboardProfile
    devices: list[Player]
    clock: Clock
    keys: KeyInput
    tempo_bpm: float
    turn_beats: int
    beats_per_bar: int
    position: int = HOME_STEPS
    responder: Responder = field(init=False)

    def __post_init__(self) -> None:
        self.responder = Responder(self.robot)

    @property
    def beat_us(self) -> int:
        return round(seconds_per_beat(self.tempo_bpm) * 1_000_000)

    @property
    def turn_us(self) -> int:
        return self.turn_beats * self.beat_us

    def play(self, number: int, start: int) -> Turn:
        """One turn: light the strip and listen to the pianist's phrase (moving the
        carriage to where the answer will probably start), then answer it."""
        end = start + self.turn_us
        for device in self.devices:
            send_to(device, LedFrameAt(start, 0, led_count(self.keyboard), YOUR_TURN))
            send_to(device, LedFrameAt(end, 0, led_count(self.keyboard), OFF))
        begin = getattr(self.keys, "start_turn", None)  # a scripted pianist's cue
        if begin is not None:
            begin(number, start)
        self.position = _listen_and_preposition(
            self.keys, self.clock, start, end, self.responder, self.robot, self.devices,
            self.position,
        )  # fmt: skip
        phrase = capture(self.keys.played, start, self.tempo_bpm, self.turn_beats)
        kind, notes = self.responder.respond(phrase)
        reply_at = self._answer(notes, end) if notes else end
        return Turn(phrase, kind, notes, start, end, reply_at)

    def _answer(self, notes: list[PhraseNote], end: int) -> int:
        """Play the robot's answer right after the turn ends; when it starts."""
        answer = reply_song(notes, self.tempo_bpm, self.robot, self.beats_per_bar)
        bot = answer.part_played_by("bot")
        perf = perform(
            answer,
            one_rig(answer, self.devices),
            self.clock,
            instruments=in_use(self.robot, self.keyboard),
            home=False,
            count_in=False,
            start_steps={bot: self.position},
            start_at_us=end,
            buffer_s=REPLY_BUFFER_S,
        )
        self.position = perf.end_steps[bot]
        return perf.start_us


def _listen_and_preposition(keys, clock, start, end, responder, robot, devices, position) -> int:
    """Listen until the turn ends. Meanwhile move the carriage to where the answer will
    probably start, so the robot can answer within a beat (FR-G1). Returns its position."""
    kin = robot.kinematics
    busy_until = 0

    def reposition() -> None:
        nonlocal position, busy_until
        heard = [p.pitch for p in keys.played if p.t_us >= start]
        guess = responder.predict_first(heard)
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
