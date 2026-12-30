"""Performance: the conductor runs a song's plan on the players.

``perform`` has the orchestrator build the plan (``duet.orchestrator.plan``) and plays it
on the players in play, wait or follow mode (``Mode`` in ``duet.record``). Each message
is sent ahead of time, so jitter on the link does not reach the music.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import Protocol

from duet.clock import Clock, hub_now_us
from duet.conductor.follow import Follower
from duet.conductor.link.limits import HOMING_TIMEOUT_US
from duet.conductor.watcher import NOBODY, Watcher
from duet.listener.listening import KeyInput, listen_until
from duet.music.song import Song
from duet.music.timing import seconds_per_beat
from duet.orchestrator.feasibility import max_speed_up
from duet.orchestrator.performers import NO_OVERRIDES, Instruments, carriage_bots, people
from duet.orchestrator.plan import Plan, PlannedNote, build_plan, human_onsets
from duet.orchestrator.timelines import COUNT_IN_BARS, HOME_STEPS
from duet.protocol import (
    CHANNEL_KIND,
    Home,
    LightAt,
    Message,
    MoveAt,
    StrikeAt,
    message_time_us,
)
from duet.record import MODES, Expected, Mode, Record

LOOKAHEAD_US = 500_000  # how long before its time each message is sent
# The conductor waits for homing longer than the firmware tries (it gives up after
# HOMING_TIMEOUT_US with a HOMING_TIMEOUT fault), so the device's fault arrives and says
# why, rather than the conductor timing out first; the margin covers the report's way back.
HOMING_REPORT_MARGIN_S = 10.0
HOMING_TIMEOUT_S = HOMING_TIMEOUT_US / 1_000_000 + HOMING_REPORT_MARGIN_S
# How long a key's attack may be taken, by a microphone, for a press of another key whose
# overtones it shares (an octave and a fifth away): measured on piano samples, 64 ms.
ATTACK_US = 100_000
FOLLOW_LOOKAHEAD_US = 150_000  # short, so tempo changes reach the robot quickly


class State(StrEnum):
    IDLE = "IDLE"
    PREPARING = "PREPARING"
    COUNT_IN = "COUNT_IN"
    PLAYING = "PLAYING"
    WAITING = "WAITING"
    ENDING = "ENDING"
    REVIEW = "REVIEW"


class Player(Protocol):
    """Anything that plays messages: a rig over the gateway, a simulator, a recorder.
    ``channels`` is what it drives, by kind (its greeting): the conductor sends each
    timed message to the device's channel of that message's kind. Which LEDs a light
    (``LightAt``) is, the device's side knows."""

    channels: Mapping[str, int]

    def send(self, msg: Message) -> None: ...

    def wait_ready(self, timeout_s: float) -> object:
        """Block until the device reports it is homed; raise if it cannot home within
        ``timeout_s``. A device without a carriage is ready at once."""
        ...


class RealClock:
    def now_us(self) -> int:
        return hub_now_us()

    def sleep_until(self, t_us: int) -> None:
        delay = (t_us - self.now_us()) / 1_000_000
        if delay > 0:
            time.sleep(delay)


@dataclass
class VirtualClock:
    t_us: int = 0

    def now_us(self) -> int:
        return self.t_us

    def sleep_until(self, t_us: int) -> None:
        self.t_us = max(self.t_us, t_us)


@dataclass(frozen=True)
class Timing:
    """Where a performance is in its score from a moment on: at ``clock_us`` the score is
    at ``score_us`` (from bar 1 beat 1, at the score's own tempo), and from then it moves
    ``rate`` score time per clock time (0: the bots wait for the pianist)."""

    clock_us: int
    score_us: int
    rate: float


@dataclass(frozen=True)
class BackToBack:
    """How a piece goes on from the one before it (call and response): with no homing, no
    count-in and no glow at its end; where each bot's carriage is now, when it is to start
    (or as soon after as it can), and how long before that its first message is ready."""

    start_steps: Mapping[str, int]  # bot part -> steps
    start_us: int
    buffer_s: float


BUFFER_S = 0.3  # from when a piece is planned to its start, besides the count-in


@dataclass
class Performance:
    start_us: int = 0  # clock time of bar 1 beat 1
    planned: list[PlannedNote] = field(default_factory=list)
    states: list[State] = field(default_factory=lambda: [State.IDLE])
    sent: int = 0
    waited_us: int = 0  # total time spent waiting for the pianist (wait mode)
    played: list = field(default_factory=list)  # what the pianist played, if heard
    final_rate: float = 1.0  # follow mode: clock time per score time at the end
    end_steps: dict[str, int] = field(default_factory=dict)  # bot part -> carriage at the end
    beat_us: int = 0  # one beat at the song's tempo
    # When each of the pianist's notes was due (its index in ``planned`` -> clock time),
    # once known: as planned in play mode, when the bots began to wait for it in wait
    # mode, by the pianist's own tempo in follow mode. Only for a pianist who is heard.
    due_us: dict[int, int] = field(default_factory=dict)
    # Wait mode: from when a key was each note's (as ``due_us``), set with its due time.
    keys_from_us: dict[int, int] = field(default_factory=dict)

    def pianist(self) -> list[tuple[int, PlannedNote]]:
        """The pianist's notes, each with its index in ``planned``."""
        return [(i, p) for i, p in enumerate(self.planned) if p.performer == "human"]

    def as_written(self) -> list[Expected]:
        """The pianist's notes at their planned times (score time, for the follower)."""
        return [Expected(p.t_us, p.pitch, p.bar, dur_us=p.dur_us) for _, p in self.pianist()]

    def expected_notes(self) -> dict[Expected, int]:
        """The pianist's notes whose due times are known, at those times (for the teacher),
        each with its index in ``planned``."""
        due = dict(self.due_us)  # a copy: the performance may add to it meanwhile
        since = dict(self.keys_from_us)
        notes = ((i, self.planned[i]) for i in sorted(due))
        return {Expected(due[i], p.pitch, p.bar, since.get(i), p.dur_us): i for i, p in notes}

    def expected_pianist(self) -> list[Expected]:
        return list(self.expected_notes())

    def record(self, title: str, mode: str) -> Record:
        """The performance record for the teacher, with times from the start."""
        return Record(
            title,
            mode,
            [_from_start(e, self.start_us) for e in self.expected_pianist()],
            [replace(p, t_us=p.t_us - self.start_us) for p in self.played],
            self.sent,
            self.waited_us,
            self.final_rate,
            self.beat_us,
        )


def _from_start(e: Expected, start_us: int) -> Expected:
    since = None if e.from_us is None else e.from_us - start_us
    return replace(e, t_us=e.t_us - start_us, from_us=since)


def send_to(device: Player, msg: Message) -> None:
    """Send a timed message on the device's channel of its kind (the one place a
    message's ``ch`` is filled in)."""
    device.send(replace(msg, ch=device.channels[CHANNEL_KIND[type(msg)]]))


def home_all(devices: list[Player], timeout_s: float = HOMING_TIMEOUT_S) -> None:
    """Home every device and wait until each reports it is homed (FR-R5)."""
    for device in devices:
        device.send(Home())
    for device in devices:  # a real carriage takes time to find home
        device.wait_ready(timeout_s)


Routes = Mapping[str, Sequence[Player]]  # part -> the devices that play it


def one_rig(score: Song, devices: Sequence[Player]) -> dict[str, list[Player]]:
    """Every part on the same devices: the usual rig, where one board drives the bot and
    lights the keys for the person."""
    return {part: list(devices) for part in score.parts}


def lights_apart(
    score: Song, rig: Player, lights: Player, instruments: Instruments = NO_OVERRIDES
) -> dict[str, list[Player]]:
    """The bots on the rig and the people's lights on a board of their own: a piano with
    its own LED strip and board, apart from the xylophone's."""
    by_people = {p.part for p in people(score, instruments)}
    return {part: [lights] if part in by_people else [rig] for part in score.parts}


def _check_routes(score: Song, routes: Routes, instruments: Instruments) -> None:
    """Every part has its devices, and no device carries two bots that move: one
    carriage cannot be in two places. (MIDI parts can share a device's MIDI out.)"""
    missing = [part for part in score.parts if part not in routes]
    if missing:
        raise ValueError(f"no devices for part(s) {missing}: route every part, even to []")
    owner: dict[int, str] = {}
    for part in _moving_bots(score, instruments):
        for device in routes[part]:
            other = owner.setdefault(id(device), part)
            if other != part:
                raise ValueError(f"parts {other!r} and {part!r} would drive the same device")


def _moving_bots(score: Song, instruments: Instruments) -> list[str]:
    """The parts played by a bot with a carriage."""
    return [p.part for p in carriage_bots(score, instruments)]


def _check_channels(plan: Plan, routes: Routes) -> None:
    """Every device a part is routed to drives what that part's messages need: a
    carriage for a bot's strikes, an LED strip for a person's lights."""
    needs: dict[str, set[str]] = {}
    for msg in plan.messages:
        needs.setdefault(plan.part_of[msg.seq], set()).add(CHANNEL_KIND[type(msg)])
    for part, kinds in needs.items():
        for device in routes[part]:
            missing = kinds - set(device.channels)
            if missing:
                raise ValueError(
                    f"part {part!r}: a device it is routed to has no {sorted(missing)}"
                )


def perform(
    score: Song,
    routes: Routes,
    clock: Clock,
    *,
    instruments: Instruments = NO_OVERRIDES,
    keys: KeyInput | None = None,
    mode: Mode = "wait",
    show_next: bool = False,
    after: BackToBack | None = None,
    watcher: Watcher = NOBODY,
) -> Performance:
    """Play a score: home, count in, then stream every part's messages to its devices
    (``routes``) ahead of time; the strip glows once the song has ended. ``instruments``:
    the ones in use, before the built-in ones (say, a calibrated rig). ``watcher`` is told
    when it is ``planned``, and each time it is ``timed``. ``after``: it follows another
    piece at once (``BackToBack``).

    With ``keys``: in "wait" mode the performance pauses at every note of the human
    parts until it is played, and everything after shifts by the wait; in "follow" mode
    the bots follow the humans' tempo. With ``show_next``, the lights show the pianist's
    next keys too."""
    if mode not in MODES:
        raise ValueError(f"mode {mode!r}: one of {', '.join(MODES)}")
    perf = Performance()
    plan = _prepared(perf, score, routes, clock, instruments, after, show_next)
    if keys is not None and mode == "play":  # due as planned, never waited for
        perf.due_us = {i: p.t_us for i, p in perf.pianist()}
    if keys is not None:
        keys.begin(perf.as_written())  # a simulated pianist needs to know when to play
    watcher.planned(perf)
    watcher.timed(Timing(perf.start_us, 0, 1.0))
    _enter(perf, State.COUNT_IN)
    start_steps = after.start_steps if after else {}
    sender = _Sender(routes, plan, keys, perf, score, instruments, start_steps)
    if keys is not None and mode == "follow":
        return _follow(perf, plan, score, instruments, sender, clock, keys, watcher)
    gates = (
        _WaitGates(perf, clock, keys, plan, watcher)
        if keys is not None and mode == "wait"
        else None
    )
    _streamed(perf, plan, clock, sender, keys, gates)
    return _finished(perf, clock, keys, gates)


def _prepared(
    perf: Performance, score: Song, routes: Routes, clock: Clock, instruments: Instruments,
    after: BackToBack | None, show_next: bool,
) -> Plan:  # fmt: skip
    """The plan, its routes and channels checked, the carriages homed (unless it comes
    ``after`` another piece) and its messages at the times the performance plays them;
    ``perf`` told when it starts, its notes, and its beat."""
    _check_routes(score, routes, instruments)
    _enter(perf, State.PREPARING)
    plan = build_plan(
        score, instruments=instruments, start_steps=after.start_steps if after else None,
        count_in=after is None, show_next=show_next, finish=after is None,
    )  # fmt: skip
    _check_channels(plan, routes)  # before anything moves
    if after is None:
        _home_carriages(score, routes, instruments, HOMING_TIMEOUT_S)
    plan = _schedule(plan, score, perf, clock, after)
    perf.beat_us = round(seconds_per_beat(score.meta.tempo_bpm) * 1_000_000)
    return plan


def _streamed(
    perf: Performance,
    plan: Plan,
    clock: Clock,
    sender: _Sender,
    keys: KeyInput | None,
    gates: _WaitGates | None,
) -> None:
    """Every message of ``plan`` sent ahead of its time, waiting at the ``gates`` (wait
    mode) or hearing ``keys`` as it goes (play mode)."""

    def listen(msg: Message) -> None:  # play mode: each key heard as it is played
        while (due := message_time_us(msg) - LOOKAHEAD_US) > clock.now_us():
            listen_until(keys, clock, due)

    def send(msg: Message) -> None:
        if clock.now_us() >= perf.start_us - LOOKAHEAD_US:
            _enter(perf, State.PLAYING)
        sender.send(msg)

    before = gates.wait_before if gates else listen if keys is not None else None
    stream(
        gates.in_order(plan.messages) if gates else plan.messages,
        clock,
        LOOKAHEAD_US,
        send,
        before=before,
        time_of=gates.time_of if gates else message_time_us,
    )


def _finished(
    perf: Performance, clock: Clock, keys: KeyInput | None, gates: _WaitGates | None
) -> Performance:
    """``perf`` once every message is sent: what was played, how long the pianist was
    waited for and when each note was then due, and its last states."""
    _enter(perf, State.PLAYING)
    if keys is not None:
        keys.poll(clock)
        perf.played = list(keys.played)
    if gates is not None:
        perf.waited_us = gates.delay
        perf.planned = [_shifted(p, gates.shifts) for p in perf.planned]
    perf.states += [State.ENDING, State.REVIEW]
    return perf


def _enter(perf: Performance, state: State) -> None:
    """Record reaching ``state``: once, except WAITING and PLAYING, which alternate in
    wait mode and are recorded at each change."""
    repeats = state in (State.WAITING, State.PLAYING)
    if (perf.states[-1] != state) if repeats else (state not in perf.states):
        perf.states.append(state)


def _home_carriages(score, routes: Routes, instruments: Instruments, timeout_s: float) -> None:
    """Home the devices of every bot that moves (each device once)."""
    devices = {id(d): d for part in _moving_bots(score, instruments) for d in routes[part]}
    home_all(list(devices.values()), timeout_s)


def _schedule(
    plan: Plan, score: Song, perf: Performance, clock: Clock, after: BackToBack | None
) -> Plan:
    """When the performance starts (after the count-in, and the carriages' way to their
    first notes), the ``plan``'s messages at that time, and where each carriage ends up."""
    count_in_beats = 0 if after else score.meta.beats_per_bar * COUNT_IN_BARS
    buffer_s = after.buffer_s if after else BUFFER_S
    count_in_s = count_in_beats * seconds_per_beat(score.meta.tempo_bpm)
    preroll_s = max((t.preroll_s for t in plan.timelines.values()), default=0.0)
    earliest = clock.now_us() + round((buffer_s + max(count_in_s, preroll_s)) * 1_000_000)
    perf.start_us = max(after.start_us, earliest) if after else earliest
    start_steps = after.start_steps if after else {}
    plan = plan.at(perf.start_us)
    perf.planned = plan.planned
    perf.end_steps = {
        part: timeline.commands[-1].target_steps
        if timeline.commands
        else start_steps.get(part, HOME_STEPS)
        for part, timeline in plan.timelines.items()
    }
    return plan


class _WaitGates:
    """Wait mode (FR-P2): nothing at or after the next human note is sent until that
    note is played, because its time is not known until then; everything after shifts
    by how long the pianist took. The lights due with the note are the exception: they
    show the pianist what to play, so they are on while the performance waits; each goes
    out at its note's end, shifted as the rest, so a held key stays lit while it is held,
    and a key to press again goes dark just before. A bot's note due with the pianist's
    waits too, and sounds as soon as its strike can after the key: the wait counts that
    strike's lead.

    A key is the note's however early it was pressed, after the key that answered the note
    before (that key is never this note's too; the first note's, from when the performance
    is scheduled): the rig then does not wait. A microphone, which may hear a note still
    sounding as pressed again (``KeyInput.hears_ringing``), takes a key as the next note's
    on the same key only once the one before has ended as written (``keys_free``), and on
    any key once the attack of the one before is over (``ATTACK_US``). The keys
    are listened for from then (``KeyInput.listen_for``), one note at a time, also while the
    performance goes on: played several notes ahead, each key is its note's."""

    def __init__(
        self, perf: Performance, clock: Clock, keys: KeyInput, plan: Plan, watcher: Watcher
    ) -> None:
        self.perf, self.clock, self.keys, self.watcher = perf, clock, keys, watcher
        self.lit_since = plan.lit_since  # a light lit as a note is played -> its start
        # a gate's time -> when the note before on its key ends, for a microphone
        self.keys_free = plan.keys_free
        self.answered = clock.now_us()  # when the key that answered the last note was pressed
        self.played_at: dict[int, int] = {}  # gate time -> when it was played, lit or later
        # (time, pitches) of each human onset
        self.pending = [(t, frozenset(keys)) for t, keys in human_onsets(perf.planned)]
        self.unheard = list(self.pending)  # those not played yet: the first is listened for
        self.since = self.answered  # from when a key is the note's that is listened for
        self.ahead: list[tuple[int, int]] = []  # played, not waited for yet: (since, when)
        self.at_gate: dict[int, list[int]] = {}  # gate time -> its notes' indices
        for i, p in perf.pianist():
            self.at_gate.setdefault(p.t_us, []).append(i)
        self.delay = 0  # how long the pianist has been waited for so far
        self.shifts: list[tuple[int, int]] = []  # (original gate time, delay from then on)
        self.sounds = _strike_sounds(plan)
        self.leads: dict[int, int] = {}  # sound time -> how long before it a strike fires
        for m in plan.messages:
            if m.seq in self.sounds:
                t = self.sounds[m.seq]
                self.leads[t] = max(self.leads.get(t, 0), t - message_time_us(m))
        self._listen()

    def heard_at(self, msg: Message) -> int:
        """When a message is heard or seen: a strike fires its latency before its bottle
        sounds, and waits with the note it sounds, not with the time it fires; a "next key"
        light comes on just after the note it waits for is played."""
        if msg.seq in self.lit_since:
            return self.lit_since[msg.seq] + 1
        return self.sounds.get(msg.seq, message_time_us(msg))

    def in_order(self, messages: list[Message]) -> list[Message]:
        """Lights first among messages heard at the same time, so that a note's own cue
        is not held behind a bot's note due with it."""
        return sorted(messages, key=lambda m: (self.heard_at(m), not isinstance(m, LightAt)))

    def wait_before(self, msg: Message) -> None:
        """Wait for each note ``msg`` is held for, then hear the keys until it is sent."""
        while self.pending and self._held(msg):
            self._wait()
        self._hear_until(self.time_of(msg) - LOOKAHEAD_US)

    def _wait(self) -> None:
        """Hold the performance at the next note until it is played, if it is not yet."""
        gate_t, pitches = self.pending.pop(0)
        cue, score_us = gate_t + self.delay, gate_t - self.perf.start_us
        since = self.ahead[0][0] if self.ahead else self.since
        self.watcher.timed(Timing(cue, score_us, 0.0))  # the score holds at the note
        self.perf.due_us |= dict.fromkeys(self.at_gate[gate_t], cue)  # due as it waits
        self.perf.keys_from_us |= dict.fromkeys(self.at_gate[gate_t], since)
        self._hear_until(cue)
        _enter(self.perf, State.WAITING)
        waited = not self.ahead
        if waited:
            self._answered(self.keys.wait_for(pitches, since, self.clock))
        _, pressed = self.ahead.pop(0)
        self.played_at[gate_t] = max(pressed, cue)  # never before its cue
        self.delay += max(0, pressed + self.leads.get(gate_t, 0) - cue)
        self.shifts.append((gate_t, self.delay))
        self.watcher.timed(Timing(gate_t + self.delay, score_us, 1.0))  # and goes on
        _enter(self.perf, State.PLAYING)
        if waited:
            self._listen()

    def _hear_until(self, until_us: int) -> None:
        """Until ``until_us``, hear the notes played ahead of their waits: once one is, the
        next is listened for."""
        every_us = self.keys.asked_every_us
        while every_us is not None and self.unheard and self.clock.now_us() < until_us:
            _, pitches = self.unheard[0]
            pressed = self.keys.pressed(pitches, self.since, self.clock)
            if pressed is None:
                self.clock.sleep_until(min(until_us, self.clock.now_us() + every_us))
            else:
                self._answered(pressed)
                self._listen()
        self.clock.sleep_until(until_us)

    def _answered(self, pressed_us: int) -> None:
        """The note listened for was played at ``pressed_us``."""
        self.unheard.pop(0)
        self.ahead.append((self.since, pressed_us))
        self.answered = pressed_us

    def _since(self, gate_t: int) -> int:
        """From when a key is the note at ``gate_t``'s: after the key that answered the
        note before; for a microphone, once that key's attack is over (or the note is due),
        and the note before on its own key has ended, shifted as the performance has waited
        so far."""
        since = self.answered + 1
        if not self.keys.hears_ringing:
            return since
        attacked = min(self.answered + ATTACK_US, gate_t + self.delay)
        return max(since, attacked, self.keys_free.get(gate_t, 0) + self.delay)

    def _listen(self) -> None:
        """Have the keys listened for the next note from when a key is its."""
        if self.unheard:
            gate_t, pitches = self.unheard[0]
            self.since = self._since(gate_t)
            self.keys.listen_for(pitches, self.since)

    def _held(self, msg: Message) -> bool:
        gate_t, t = self.pending[0][0], self.heard_at(msg)
        return t > gate_t or (t == gate_t and not isinstance(msg, LightAt))

    def time_of(self, msg: Message) -> int:
        if msg.seq in self.lit_since:
            return self.played_at[self.lit_since[msg.seq]] + 1
        return message_time_us(msg) + self.delay


def stream(
    messages: list[Message],
    clock: Clock,
    lookahead_us: int,
    send: Callable[[Message], None],
    before: Callable[[Message], None] | None = None,
    time_of: Callable[[Message], int] = message_time_us,
) -> None:
    """Send each message ``lookahead_us`` before its time. ``before`` runs first for each
    message (wait mode blocks there for the pianist); ``time_of`` gives its final time."""
    for msg in messages:
        if before is not None:
            before(msg)
        t = time_of(msg)
        clock.sleep_until(t - lookahead_us)
        send(msg if t == message_time_us(msg) else replace(msg, t_us=t))


class _Sender:
    """Sends each message to its part's devices, and tells a listening key input when
    each bot will sound, so a microphone can tell the instruments from the piano (FR-H2).

    A strike's pitch is the note the bot's carriage was last sent to: what will really
    sound, whatever order or timing the messages are sent in."""

    def __init__(self, routes, plan, keys, perf, score, instruments, start_steps) -> None:
        self.routes = routes
        self.part_of = plan.part_of
        self.perf = perf
        self.keys = keys
        self.carriages: dict[str, _Carriage] = {}
        for bot in carriage_bots(score, instruments):
            robot = bot.profile
            self.carriages[bot.part] = _Carriage(
                pitch_at={
                    n.steps: pitch for pitch, n in zip(robot.pitches, robot.notes, strict=True)
                },
                position=start_steps.get(bot.part, HOME_STEPS),
                latency_us=round(robot.striker.latency_ms * 1000),
            )

    def send(self, msg: Message) -> None:
        part = self.part_of[msg.seq]
        for device in self.routes[part]:
            send_to(device, msg)
        self.perf.sent += 1
        carriage = self.carriages.get(part)
        if carriage is None:
            return
        if isinstance(msg, MoveAt):
            carriage.position = msg.target_steps
        elif isinstance(msg, StrikeAt) and self.keys is not None:
            pitch = carriage.pitch_at.get(carriage.position)
            if pitch is not None:
                self.keys.robot_strike(msg.t_us + carriage.latency_us, pitch)


@dataclass
class _Carriage:
    pitch_at: dict[int, int]  # steps -> the note there
    position: int
    latency_us: int


def _follow(perf, plan, score, instruments, sender, clock, keys, watcher) -> Performance:
    """Follow mode: every command is timed through the follower's current tempo map."""
    follower = _follower(perf, score, instruments, keys)
    timing = _FollowTiming(plan, follower, clock)
    _enter(perf, State.PLAYING)
    for msg in plan.messages:
        # Listen until it is time to send: the tempo, and so the time, may change meanwhile.
        while (target := timing.when(msg) - FOLLOW_LOOKAHEAD_US) > clock.now_us():
            for note in listen_until(keys, clock, target):
                if follower.hear(note):
                    _follow_due(perf, follower, follower.position)
                    watcher.timed(
                        Timing(
                            follower.anchor_clock_us,
                            follower.anchor_score_us - perf.start_us,
                            1 / follower.rate,
                        )
                    )
        sender.send(timing.sent(msg, max(clock.now_us(), timing.when(msg))))
    perf.played = list(keys.played)
    perf.final_rate = follower.rate
    _follow_due(perf, follower, len(follower.expected))
    perf.states += [State.ENDING, State.REVIEW]
    return perf


def _follow_due(perf: Performance, follower: Follower, upto: int) -> None:
    """The pianist's notes before ``upto`` (the follower's order) are due by the tempo it
    followed: each when it was heard, or passed."""
    order = sorted(perf.pianist(), key=lambda ip: (ip[1].t_us, ip[1].pitch))
    for k in range(upto):
        passed = follower.to_clock(follower.expected[k].t_us)  # never heard: by the map now
        perf.due_us.setdefault(order[k][0], follower.due_at.get(k, passed))


def _follower(perf: Performance, score, instruments, keys) -> Follower:
    """A follower of the human parts, never faster than the slowest bot can go."""
    bots = carriage_bots(score, instruments)
    fastest = min((max_speed_up(score, b.profile, part=b.part) for b in bots), default=1.0)
    follower = Follower(perf.as_written(), min_rate=1 / fastest, wrong_notes=keys.hears_wrong_notes)
    follower.anchor_score_us = follower.anchor_clock_us = perf.start_us
    return follower


class _FollowTiming:
    """When each command goes, through the follower's tempo. A move's travel time is
    physical: it is timed back from its own strike, never scaled; a strike waits for
    its carriage to arrive."""

    def __init__(self, plan: Plan, follower: Follower, clock: Clock) -> None:
        self.plan, self.follower, self.clock = plan, follower, clock
        self.lead_of = _move_leads(plan)
        self.arrival: dict[str, int] = {}  # part -> when its carriage reaches its target

    def when(self, msg: Message) -> int:
        if isinstance(msg, MoveAt):
            strike_t, lead = self.lead_of[msg.seq]
            return self.follower.due(strike_t, self.clock.now_us()) - lead
        t = self.follower.due(message_time_us(msg), self.clock.now_us())
        if isinstance(msg, StrikeAt):
            return max(t, self.arrival.get(self.plan.part_of[msg.seq], 0))
        return t

    def sent(self, msg: Message, t: int) -> Message:
        if isinstance(msg, MoveAt):
            self.arrival[self.plan.part_of[msg.seq]] = t + self.lead_of[msg.seq][1]
        return replace(msg, t_us=t)


def _move_leads(plan: Plan) -> dict[int, tuple[int, int]]:
    """For each move: (time of the strike it serves, how long before it the move
    starts). A move serves the next strike of the same bot."""
    leads, pending = {}, {}
    for msg in plan.messages:
        part = plan.part_of[msg.seq]
        if isinstance(msg, MoveAt):
            pending[part] = msg
        elif isinstance(msg, StrikeAt) and part in pending:
            move = pending.pop(part)
            leads[move.seq] = (msg.t_us, msg.t_us - move.t_us)
    return leads


def _strike_sounds(plan: Plan) -> dict[int, int]:
    """When each strike's bottle sounds (by the strike's seq): each carriage bot's planned
    notes, in turn, as its strikes play them."""
    notes: dict[str, list[int]] = {}
    for n in plan.planned:
        if n.performer == "bot":
            notes.setdefault(n.part, []).append(n.t_us)
    strikes: dict[str, list[int]] = {}
    for m in plan.messages:
        if isinstance(m, StrikeAt):
            strikes.setdefault(plan.part_of[m.seq], []).append(m.seq)
    return {
        seq: t for part, seqs in strikes.items() for seq, t in zip(seqs, notes[part], strict=True)
    }


def _shifted(p: PlannedNote, shifts: list[tuple[int, int]]) -> PlannedNote:
    applied = 0
    for gate_t, total in shifts:
        if p.t_us >= gate_t:
            applied = total
    return replace(p, t_us=p.t_us + applied) if applied else p
