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
    LedFrameAt,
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
    timed message to the device's channel of that message's kind. ``leds``: how many
    LEDs its strip has (0 without one)."""

    channels: Mapping[str, int]
    leds: int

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


def _unheard(_: object) -> None:
    """Nobody follows the performance as it goes."""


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
    carriage for a bot's strikes, an LED strip for a person's cues, as long as the
    keyboard's (a plan for another strip would light the wrong keys)."""
    needs: dict[str, set[str]] = {}
    leds: dict[str, int] = {}
    for msg in plan.messages:
        part = plan.part_of[msg.seq]
        needs.setdefault(part, set()).add(CHANNEL_KIND[type(msg)])
        if isinstance(msg, LedFrameAt):
            leds[part] = max(leds.get(part, 0), msg.first + msg.count)
    for part, kinds in needs.items():
        for device in routes[part]:
            missing = kinds - set(device.channels)
            if missing:
                raise ValueError(
                    f"part {part!r}: a device it is routed to has no {sorted(missing)}"
                )
            if leds.get(part, 0) > device.leds:
                raise ValueError(
                    f"part {part!r}: its lights need {leds[part]} LEDs; the device's strip "
                    f"has {device.leds}: is the keyboard's LED strip (--leds-per-m) the rig's?"
                )


def perform(
    score: Song,
    routes: Routes,
    clock: Clock,
    *,
    instruments: Instruments = NO_OVERRIDES,
    buffer_s: float = 0.3,
    keys: KeyInput | None = None,
    mode: Mode = "wait",
    home: bool = True,
    count_in: bool = True,
    finish: bool = True,
    show_next: bool = False,
    start_steps: Mapping[str, int] | None = None,
    start_at_us: int | None = None,
    on_planned: Callable[[Performance], None] = _unheard,
    on_timing: Callable[[Timing], None] = _unheard,
) -> Performance:
    """Play a score: home, count in, then stream every part's messages to its devices
    (``routes``) ahead of time. ``instruments``: the ones in use, before
    the built-in ones (say, a calibrated rig).

    Followed as it goes: ``on_planned`` once its start and its planned notes are known
    (``Performance.start_us``, ``Performance.planned``), before the count-in;
    ``on_timing`` with each change of where it is in the score (``Timing``), from the
    start: in wait mode as it waits for the pianist and goes on, in follow mode as it
    follows them.

    With ``keys``: in "wait" mode the performance pauses at every note of the human
    parts until it is played, and everything after shifts by the wait; in "follow" mode
    the bots follow the humans' tempo. With ``show_next``, the lights show the pianist's
    next keys too; with ``finish``, the strip glows once the song has ended.

    For back-to-back pieces (call and response), pass ``home=False``, ``count_in=False``,
    ``finish=False``, where each bot's carriage is (``start_steps``), and when to start.
    """
    if mode not in MODES:
        raise ValueError(f"mode {mode!r}: one of {', '.join(MODES)}")
    if home:
        start_steps = None
    perf = Performance()
    plan = _prepared(
        perf, score, routes, clock, instruments, home, count_in, start_steps, buffer_s,
        start_at_us, show_next=show_next, finish=finish,
    )  # fmt: skip
    if keys is not None and mode == "play":  # due as planned, never waited for
        perf.due_us = {i: p.t_us for i, p in perf.pianist()}
    if keys is not None:
        keys.begin(perf.as_written())  # a simulated pianist needs to know when to play
    on_planned(perf)
    on_timing(Timing(perf.start_us, 0, 1.0))
    _enter(perf, State.COUNT_IN)
    sender = _Sender(routes, plan, keys, perf, score, instruments, start_steps or {})
    if keys is not None and mode == "follow":
        return _follow(perf, plan, score, instruments, sender, clock, keys, on_timing)
    gates = (
        _WaitGates(perf, clock, keys, plan, on_timing)
        if keys is not None and mode == "wait"
        else None
    )
    _streamed(perf, plan, clock, sender, keys, gates)
    return _finished(perf, clock, keys, gates)


def _prepared(
    perf: Performance, score: Song, routes: Routes, clock: Clock, instruments: Instruments,
    home: bool, count_in: bool, start_steps: Mapping[str, int] | None, buffer_s: float,
    start_at_us: int | None, *, show_next: bool, finish: bool,
) -> Plan:  # fmt: skip
    """The plan, its routes and channels checked, the carriages homed (with ``home``) and
    its messages at the times the performance plays them; ``perf`` told when it starts,
    its notes, and its beat."""
    _check_routes(score, routes, instruments)
    _enter(perf, State.PREPARING)
    plan = build_plan(
        score, instruments=instruments, start_steps=start_steps, count_in=count_in,
        show_next=show_next, finish=finish,
    )  # fmt: skip
    _check_channels(plan, routes)  # before anything moves
    if home:
        _home_carriages(score, routes, instruments, HOMING_TIMEOUT_S)
    plan = _schedule(plan, score, perf, clock, start_steps, count_in, buffer_s, start_at_us)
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
    plan: Plan, score, perf: Performance, clock: Clock, start_steps, count_in, buffer_s,
    start_at_us,
) -> Plan:  # fmt: skip
    """When the performance starts (after the count-in, and the carriages' way to their
    first notes), the ``plan``'s messages at that time, and where each carriage ends up."""
    count_in_beats = score.meta.beats_per_bar * COUNT_IN_BARS if count_in else 0
    count_in_s = count_in_beats * seconds_per_beat(score.meta.tempo_bpm)
    preroll_s = max((t.preroll_s for t in plan.timelines.values()), default=0.0)
    earliest = clock.now_us() + round((buffer_s + max(count_in_s, preroll_s)) * 1_000_000)
    perf.start_us = earliest if start_at_us is None else max(start_at_us, earliest)
    plan = plan.at(perf.start_us)
    perf.planned = plan.planned
    perf.end_steps = {
        part: timeline.commands[-1].target_steps
        if timeline.commands
        else (start_steps or {}).get(part, HOME_STEPS)
        for part, timeline in plan.timelines.items()
    }
    return plan


class _WaitGates:
    """Wait mode (FR-P2): nothing at or after the next human note is sent until that
    note is played, because its time is not known until then; everything after shifts
    by how long the pianist took. The lights due with the note are the exception: they
    show the pianist what to play, so they are on while the performance waits, and they go
    out as soon as the note is played. A bot's note due with the pianist's waits too, and
    sounds as soon as its strike can after the key: the wait counts that strike's lead.

    A key is the note's from its early light (the plan's ``keys_from``), once the rig no
    longer waits for the note before, after the key that answered it: pressed on that
    light, the rig does not wait. A microphone, which may hear a note still sounding as
    pressed again (``KeyInput.hears_ringing``), takes a key as the next note's on the same
    key only once the one before has ended as written (``keys_free``). The keys are
    listened for from then (``KeyInput.listen_for``), one note at a time."""

    def __init__(
        self, perf: Performance, clock: Clock, keys: KeyInput, plan: Plan, on_timing
    ) -> None:
        self.perf, self.clock, self.keys, self.on_timing = perf, clock, keys, on_timing
        self.lit_since = plan.lit_since  # a light sent as a note is played -> its start
        self.keys_from = plan.keys_from  # a gate's time -> its early light
        # a gate's time -> when the note before on its key ends, for a microphone
        self.keys_free = plan.keys_free if keys.hears_ringing else {}
        self.answered = -1  # when the rig stopped waiting for the last note (none yet)
        self.played_at: dict[int, int] = {}  # gate time -> when it was played, lit or later
        # (time, pitches) of each human onset
        self.pending = [(t, frozenset(keys)) for t, keys in human_onsets(perf.planned)]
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
        sounds, and waits with the note it sounds, not with the time it fires; a note's
        "play now" light goes out just after the note is played, not when it ends, and the
        "next key" lights change then too."""
        if msg.seq in self.lit_since:
            return self.lit_since[msg.seq] + 1
        return self.sounds.get(msg.seq, message_time_us(msg))

    def in_order(self, messages: list[Message]) -> list[Message]:
        """Lights first among messages heard at the same time, so that a note's own cue
        is not held behind a bot's note due with it."""
        return sorted(messages, key=lambda m: (self.heard_at(m), not isinstance(m, LedFrameAt)))

    def wait_before(self, msg: Message) -> None:
        while self.pending and self._held(msg):
            gate_t, pitches = self.pending.pop(0)
            cue, since = gate_t + self.delay, self._since(gate_t)
            score_us = gate_t - self.perf.start_us
            self.on_timing(Timing(cue, score_us, 0.0))  # the score holds at the note
            self.perf.due_us |= dict.fromkeys(self.at_gate[gate_t], cue)  # due as it waits
            self.perf.keys_from_us |= dict.fromkeys(self.at_gate[gate_t], since)
            self.clock.sleep_until(cue)
            _enter(self.perf, State.WAITING)
            pressed = self.keys.wait_for(pitches, since, self.clock)
            self.played_at[gate_t] = self.answered = max(pressed, cue)  # never before its cue
            self.delay += max(0, pressed + self.leads.get(gate_t, 0) - cue)
            self.shifts.append((gate_t, self.delay))
            self.on_timing(Timing(gate_t + self.delay, score_us, 1.0))  # and goes on
            _enter(self.perf, State.PLAYING)
            self._listen()

    def _since(self, gate_t: int) -> int:
        """From when a key is the note at ``gate_t``'s: its early light, shifted as the
        performance has waited so far, after the key that answered the note before (that
        key is never this note's too), and for a microphone once the note before on its
        key has ended."""
        lit = self.keys_from[gate_t]
        return max(max(lit, self.keys_free.get(gate_t, lit)) + self.delay, self.answered + 1)

    def _listen(self) -> None:
        """Have the keys listened for the next note from when a key is its."""
        if self.pending:
            gate_t, pitches = self.pending[0]
            self.keys.listen_for(pitches, self._since(gate_t))

    def _held(self, msg: Message) -> bool:
        gate_t, t = self.pending[0][0], self.heard_at(msg)
        return t > gate_t or (t == gate_t and not isinstance(msg, LedFrameAt))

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


def _follow(perf, plan, score, instruments, sender, clock, keys, on_timing) -> Performance:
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
                    on_timing(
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
