"""Live practice on a real rig (docs/design/esp-first.md, step 6): the Hub plays a duet
on the rig while it listens to the pianist, and can be stopped at any moment.

Modes: "play" (the bot plays in time, nobody is listened to), "wait" (the bot waits for
each of the pianist's notes) and "follow" (the bot keeps the pianist's tempo). Every wait
in a performance goes through its clock, so a ``StoppableClock`` stops it cleanly; the
rig is then told to stop, which clears what it has queued (protocol 5).
"""

from __future__ import annotations

import contextlib
import queue
import threading
import uuid
from collections.abc import Callable, Iterable, Mapping
from contextlib import AbstractContextManager, ExitStack, nullcontext
from dataclasses import asdict, dataclass, field
from typing import NoReturn

from duet.clock import hub_now_us
from duet.conductor.link.dialed import is_dialed
from duet.conductor.link.gateway import DeviceFault, DeviceGateway, DeviceMismatch, Interrupted
from duet.conductor.link.reports import rig_report
from duet.conductor.perform import (
    LOOKAHEAD_US,
    Performance,
    RealClock,
    Timing,
    lights_apart,
    one_rig,
    perform,
    send_to,
)
from duet.errors import Problem
from duet.instruments.kinematics import move_time_s
from duet.instruments.profile import RobotProfile, keyboard_profile, robot_profile
from duet.listener.keyboard import Keyboards, KeyLearner, KeySound, MemoryKeyboards
from duet.listener.listening import BrowserKeyboard, KeyInput, VirtualPianist, midi_keys
from duet.listener.mic import POLL_US
from duet.listener.recording import SCRIPT, Tape
from duet.listener.rig_ears import (
    Hearing,
    PageSound,
    hearing_setting,
    hearings,
    keys_in,
    rig_keys,
    rig_sound,
)
from duet.music.pitch import HEARD_RANGE, WAITED_RANGE, midi_to_name
from duet.music.song import Song
from duet.music.timing import seconds_per_beat
from duet.orchestrator.performers import (
    Instruments,
    KeysFit,
    fitted_to_keys,
    keyboards_set_up,
    piano_under,
)
from duet.orchestrator.plan import PlannedNote
from duet.orchestrator.planfile import Board
from duet.orchestrator.timelines import HOME_STEPS, OFF, PLAY_NOW, led_span
from duet.protocol import SIMULATED_BOARDS, Hello, LedFrameAt, Message, MoveAt, Sound
from duet.record import Mode, PlayedNote, Record

RING_OUT_US = 1_000_000  # after the last command is sent, the last notes still sound
GREET_TIMEOUT_S = 2.0  # a rig asked who it is answers within this
TAKE_OVER_S = 10.0  # a stopped practice ends within this; if not, the next is refused
GRADE_ALL = 2**62  # a time after every note: the end of a practice, when all are graded
OVERHEAR_S = 0.01  # how often the keys an input heard are looked at, while a practice plays
LEARN_S = 6.0  # how long a key to learn is listened for, from when it lights
RECORD_MAX_S = 240.0  # a recording of the script is at most this long: its sound kept small


class Stopped(Exception):
    """The performance was stopped before its end."""


class StoppableClock(RealClock):
    """The Hub's clock; once stopped, any wait on it raises Stopped."""

    def __init__(self) -> None:
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()

    def sleep_until(self, t_us: int) -> None:
        if self._stop.wait(max(0.0, (t_us - self.now_us()) / 1_000_000)):
            raise Stopped


def park(rig: DeviceGateway, robot: RobotProfile, clock: RealClock, at_steps: int) -> None:
    """Drive the carriage home at full speed once the song is over: the next practice's
    homing, which creeps toward the sensor, then starts beside it, not across the rail.
    Connected until it is there: a rig its Hub has left stops a moving carriage."""
    kin = robot.kinematics
    start = clock.now_us() + LOOKAHEAD_US
    send_to(rig, MoveAt(start, HOME_STEPS, kin.v_max_mm_s, kin.a_max_mm_s2))
    rig.wait_acked()
    clock.sleep_until(start + round(move_time_s(at_steps, HOME_STEPS, kin) * 1_000_000))


def play_live(
    score: Song,
    url: str,
    robot: RobotProfile,
    instruments: Instruments,
    *,
    mode: Mode,
    keys: KeyInput | None,
    clock: StoppableClock,
    hearing: Hearing | None = None,
    on_connect=lambda gateway: None,
    on_listening=lambda keys, listening: None,
    on_planned=lambda perf, score, fit: None,
    on_timing=lambda timing: None,
    lights_url: str | None = None,
    show_next: bool = False,
    keyboards: Keyboards | None = None,
) -> Performance:
    """Play ``score`` on the rig at ``url`` in ``mode``, hearing the pianist through ``keys``
    or, with ``hearing``, through the microphone on the piano's board, heard where it
    says (duet.listener.rig_ears; wait and follow modes need one or the other, and
    ``on_listening`` is told of the microphone's keys, and which it is, once open); with
    ``lights_url``, the pianist's lights on that board instead (a piano with its own LED
    strip), which then has the microphone too; with ``show_next``, the lights show the
    pianist's next keys too; ``keyboards``: the pianos' own sound, as learned, which the
    Hub's listeners hear the microphone's piano by. Each person's part is fitted onto the
    keys of the board's piano, those a microphone hears if one listens
    (``fitted_to_keys``). Stopped through ``clock``, or by
    Ctrl-C, it stops every device too and raises. ``on_planned``: as ``perform`` calls
    it, with the score as played (fitted) and how it was fitted; ``on_timing``: as
    ``perform`` calls it."""
    if needs_ears(mode) and (keys is None) == (hearing is None):
        raise ValueError(
            f"{mode} mode listens to the pianist: a key input, or the rig's microphone"
        )
    with ExitStack() as devices:
        played = boards(devices, url, robot, lights_url, on_connect)
        rig = played.rig
        routes = (
            one_rig(score, played.all)
            if played.lights is None
            else lights_apart(score, rig, played.lights, instruments)
        )
        instruments = keyboards_set_up(score, instruments, played.lighting.strip)
        # the board's piano may be smaller than the song, and what a microphone hears is
        heard = None if hearing is None else heard_in(mode)
        score, fit = fitted_to_keys(score, instruments, heard)
        if hearing is not None:
            keys = microphone_keys(devices, played, robot, hearing, on_listening, keyboards)
        try:
            perf = perform(
                score,
                routes,
                clock,
                instruments=instruments,
                keys=keys,
                mode=mode,
                show_next=show_next,
                on_planned=lambda perf: on_planned(perf, score, fit),
                on_timing=on_timing,
            )
            for gateway in played.all:
                gateway.wait_acked()
            clock.sleep_until(clock.now_us() + RING_OUT_US)
            # the rig's one carriage, unless the song is the piano's alone (not homed)
            for at_steps in perf.end_steps.values():
                park(rig, robot, clock, at_steps)
                perf.sent += 1  # the park: one more command the rig was sent
        except (Stopped, Interrupted, KeyboardInterrupt):
            silenced(played)
            raise
    return perf


def silenced(played: Boards) -> None:
    """Each board clears what it has queued and goes quiet, its lights off; one that has
    failed already must not keep the others playing."""
    for gateway in played.all:
        with contextlib.suppress(DeviceFault, TimeoutError, ConnectionError):
            gateway.stop()


def needs_ears(mode: Mode) -> bool:
    """Whether a practice in ``mode`` listens to the pianist: wait and follow modes do;
    play mode plays in time, whoever plays along."""
    return mode != "play"


def heard_in(mode: Mode) -> tuple[int, int]:
    """The lowest and highest keys a microphone hears in ``mode``: more where it is told
    which to wait for than where it names whatever is played."""
    return WAITED_RANGE if mode == "wait" else HEARD_RANGE


# Virtual bottles as a page strikes them: when the Hub heard of each, and its pitch.
Strikes = queue.SimpleQueue[tuple[int, int]]


def listen_live(
    url: str,
    robot: RobotProfile,
    *,
    clock: StoppableClock,
    hearing: Hearing,
    on_connect=lambda gateway: None,
    on_listening=lambda keys, listening: None,
    lights_url: str | None = None,
    keyboards: Keyboards | None = None,
    bottles: Strikes | None = None,
) -> NoReturn:
    """Hear the pianist through the microphone a practice on the same boards hears them
    with (``play_live``'s), naming each note as play and follow modes do (none is
    expected: only wait mode tells the microphone what to wait for), until stopped
    through ``clock``, which raises. The rig plays nothing. ``keyboards``: as ``play_live``
    takes them. ``bottles``: each virtual bottle the page strikes meanwhile, which the
    microphone is told of as a practice tells it of the rig's, so that it is not taken for
    the pianist."""
    with ExitStack() as devices:
        played = boards(devices, url, robot, lights_url, on_connect)
        keys = microphone_keys(
            devices, played, robot, hearing, on_listening, keyboards, page_bottles=True
        )
        _hear(keys, bottles, clock)


def listen_page(
    sound: PageSound,
    robot: RobotProfile,
    *,
    clock: StoppableClock,
    hearing: Hearing,
    bottles: Strikes,
    on_listening=lambda keys, listening: None,
) -> NoReturn:
    """Hear the pianist in ``sound``, a page's own microphone, as ``listen_live`` does
    through a rig's: no rig is there. The page strikes ``bottles`` (``robot``'s)."""
    heard_on = heard_where(PAGE, hearing)
    with keys_in(sound, robot, heard_on, virtual_bottles=True) as keys:
        on_listening(keys, Listening(None, heard_on))
        _hear(keys, bottles, clock)


def _hear(keys: KeyInput, bottles: Strikes | None, clock: StoppableClock) -> NoReturn:
    """Hear the pianist until stopped, told of each of ``bottles`` as it is struck."""
    while True:
        while bottles is not None and not bottles.empty():
            keys.robot_strike(*bottles.get())
        keys.poll(clock)
        clock.sleep_until(keys.next_event_us(clock))


def learn_live(
    url: str,
    robot: RobotProfile,
    pitch: int,
    *,
    clock: StoppableClock,
    on_connect=lambda gateway: None,
    on_listening=lambda listening: None,
    lights_url: str | None = None,
    listen_s: float = LEARN_S,
) -> tuple[str, KeySound | None]:
    """Light the key ``pitch`` and listen for its press, through the microphone a
    practice on the same boards hears the pianist with, for at most ``listen_s``: the
    device id of the board whose microphone it is, and how the key sounded (None: no
    press of it was heard). Its sound is heard on the Hub, wherever a practice hears it:
    only the Hub learns a key. ``on_listening`` is told which microphone it is, once it
    listens; stopped through ``clock``, which raises. The light goes out at the end."""
    with ExitStack() as devices:
        played = boards(devices, url, robot, lights_url, on_connect)
        board = listening_board(played)
        sound = devices.enter_context(rig_sound(board))
        on_listening(Listening(board, "hub"))
        try:
            light_key(played.lighting, pitch, clock)
            learner = KeyLearner(sound.rate, pitch)
            until_us, key = clock.now_us() + round(listen_s * 1e6), None
            while key is None and clock.now_us() < until_us:
                clock.sleep_until(clock.now_us() + POLL_US)
                key = learner.feed(*sound.read())
        finally:
            silenced(played)
    return board.hello.device_id, key


def light_key(board: DeviceGateway, pitch: int, clock: RealClock) -> None:
    """Light the key ``pitch`` on ``board``'s strip, as a key to play now is lit; a key
    the strip does not reach, or a board with no strip, stays dark. Its piano is as the
    board is set up; a key off it is refused."""
    spans = key_spans(board, (pitch,))
    if spans:  # else nothing is sent
        show_keys(board, spans, (), clock)


Span = tuple[int, int]  # LEDs on a strip: the first, and how many


def key_spans(board: DeviceGateway, pitches: Iterable[int]) -> tuple[Span, ...]:
    """The LEDs over the keys ``pitches`` on ``board``'s strip (none for a key it does not
    reach, or a board with no strip). Its piano is as the board is set up; a key off it is
    refused."""
    piano = piano_under(board.strip, keyboard_profile())
    for pitch in pitches:
        if not piano.contains(pitch):
            keys = f"{midi_to_name(piano.low)}-{midi_to_name(piano.high)}"
            raise DeviceMismatch(f"{midi_to_name(pitch)} is not on the piano's keys ({keys})")
    if board.strip is None:
        return ()
    return tuple(span for p in pitches if (span := led_span(p, piano)) is not None)


def show_keys(board: DeviceGateway, lit: tuple[Span, ...], dark: tuple[Span, ...], clock) -> int:
    """Light the LEDs ``lit`` as keys to play now and put out ``dark``, at one moment: when
    it shows, on the Hub's clock (now, if nothing is sent)."""
    if not lit and not dark:
        return clock.now_us()
    t_us = clock.now_us() + LOOKAHEAD_US
    for span in dark:
        send_to(board, LedFrameAt(t_us, *span, OFF))
    for span in lit:
        send_to(board, LedFrameAt(t_us, *span, PLAY_NOW))
    board.wait_acked()
    return t_us


@dataclass(frozen=True)
class Mark:
    """What the page did while it records: lit the script's step ``step``, put the keys
    out (``dark``), sounded a bottle on ``bottle``, or came to the script's end (``done``);
    ``hub_us``: when the Hub heard of it."""

    hub_us: int
    step: int | None = None
    dark: bool = False
    bottle: int | None = None
    done: bool = False


# the most marks the script makes: each step lit and put out, its bottles, and its end
MOST_MARKS = sum(2 + len(step.bottles) for step in SCRIPT) + 1


class Marks:
    """The page's marks as they come (from its stream), for the recording to take: no
    more than the script makes (a page sending more is not playing it)."""

    def __init__(self) -> None:
        self._marks: queue.SimpleQueue[Mark] = queue.SimpleQueue()
        self._count = 0

    def put(self, mark: Mark) -> None:
        if self._count < MOST_MARKS:
            self._count += 1
            self._marks.put(mark)

    def take(self) -> list[Mark]:
        """The marks since the last take, in order."""
        taken = []
        while not self._marks.empty():
            taken.append(self._marks.get())
        return taken


def record_live(
    url: str,
    robot: RobotProfile,
    marks: Marks,
    *,
    clock: StoppableClock,
    on_connect=lambda gateway: None,
    on_listening=lambda listening: None,
    lights_url: str | None = None,
    max_s: float = RECORD_MAX_S,
) -> tuple[str, Tape]:
    """Keep the sound of the microphone a practice on the same boards hears the pianist
    with, as the page plays the script: each step it lights (``marks``) lit on the board's
    strip and kept with when it showed, each bottle it sounds kept with when the Hub heard
    of it, until the page says the script is done or ``max_s`` of sound is kept. The
    device id of the board whose microphone it is, and the sound with its labels.
    ``on_listening`` is told which microphone it is, once it listens; stopped through
    ``clock``, which raises. The lights go out at the end."""
    with ExitStack() as devices:
        played = boards(devices, url, robot, lights_url, on_connect)
        board = listening_board(played)
        sound = devices.enter_context(rig_sound(board))
        on_listening(Listening(board, "hub"))
        tape, lit = Tape(sound.rate, max_s), ()
        try:
            while not tape.full:
                clock.sleep_until(clock.now_us() + POLL_US)
                tape.add(*sound.read())
                for mark in marks.take():
                    if mark.done:
                        return board.hello.device_id, tape
                    if mark.bottle is not None:
                        tape.struck(mark.bottle, mark.hub_us)
                    elif mark.dark:
                        show_keys(played.lighting, (), lit, clock)
                        lit = ()
                    else:
                        spans = key_spans(played.lighting, SCRIPT[mark.step].pitches)
                        tape.lit(mark.step, show_keys(played.lighting, spans, lit, clock))
                        lit = spans
        finally:
            silenced(played)
    return board.hello.device_id, tape


@dataclass(frozen=True)
class Boards:
    """The boards a practice plays on: the rig, and the piano's own board that lights the
    keys (None: the rig lights them)."""

    rig: DeviceGateway
    lights: DeviceGateway | None = None

    @property
    def all(self) -> list[DeviceGateway]:
        """Every board, the rig first."""
        return [self.rig] if self.lights is None else [self.rig, self.lights]

    @property
    def lighting(self) -> DeviceGateway:
        """The board whose strip lights the keys."""
        return self.rig if self.lights is None else self.lights


def boards(
    devices: ExitStack,
    url: str,
    robot: RobotProfile,
    lights_url: str | None,
    on_connect: Callable[[DeviceGateway], None],
) -> Boards:
    """The rig at ``url`` and, with ``lights_url``, the piano's own board, connected until
    ``devices`` closes; ``on_connect`` is told of each as it connects."""
    rig = devices.enter_context(DeviceGateway(url, profile=robot))
    on_connect(rig)
    if not lights_url:
        return Boards(rig)
    lights = devices.enter_context(DeviceGateway(lights_url))  # its carriage unused
    on_connect(lights)
    return Boards(rig, lights)


@dataclass(frozen=True)
class Listening:
    """The microphone that hears the pianist: the board it is on (None: it is the page's),
    and where its sound is heard (``heard_where``)."""

    board: DeviceGateway | None
    heard_on: Hearing


def microphone_keys(
    devices: ExitStack,
    played: Boards,
    robot: RobotProfile,
    hearing: Hearing,
    on_listening: Callable[[KeyInput, Listening], None],
    keyboards: Keyboards | None = None,
    *,
    page_bottles: bool = False,
) -> KeyInput:
    """The pianist, as the microphone on these boards hears them, where ``heard_where``
    says, open until ``devices`` closes; ``on_listening`` is told of the keys, and which
    microphone it is, once open. Heard on the Hub, the piano is heard by its own sound
    where ``keyboards`` has it learned for that board, unless ``hearing`` is
    "hub-typical". ``page_bottles``: the bottles are a page's virtual ones, whatever the
    rig is: it does not strike them itself."""
    board = listening_board(played)
    mic = Listening(board, heard_where(board.url, hearing))
    by_its_sound = keyboards is not None and mic.heard_on == "hub"
    keyboard = keyboards.sound(board.hello.device_id) if by_its_sound else None
    keys = devices.enter_context(
        rig_keys(
            board,
            robot,
            mic.heard_on,
            strikes_itself=board is played.rig and not page_bottles,
            keyboard=keyboard,
            virtual_bottles=page_bottles or played.rig.hello.board in SIMULATED_BOARDS,
        )
    )
    on_listening(keys, mic)
    return keys


def listening_board(played: Boards) -> DeviceGateway:
    """The board whose microphone hears the pianist: the piano's, else the rig's."""
    for gateway in reversed(played.all):
        if gateway.mic_rate:
            return gateway
    names = ", ".join(g.hello.device_id for g in played.all)
    raise DeviceMismatch(f"no microphone wired to hear the pianist on {names}")


def heard_where(link: str, hearing: Hearing) -> Hearing:
    """Where the pianist is heard in the sound of the microphone on the board at ``link``:
    on the Hub for a board that dialed in, not on it, else where ``hearing`` says. A board
    dials a server over TLS, whose memory leaves its ears none (firmware duet_hearing: "not
    enough memory to listen"); its dialed WebSocket carries the sound instead. A page's own
    microphone (``PAGE``) has no rig, nor a piano whose sound is learned."""
    if link == PAGE:
        return hearing if hearing == "basic-pitch" else "hub-typical"
    return "hub" if is_dialed(link) and hearing == "rig" else hearing


def ways_to_hear(link: str) -> list[Hearing]:
    """The ways this server can hear the microphone of the board at ``link``: those
    installed, less the ears of a board that dialed in (``heard_where``)."""
    return [h for h in hearings() if heard_where(link, h) == h]


# Live sessions on a server ---------------------------------------------------------
# A page asks a server to run a practice (docs/device-api.md, "Practice"): the server
# drives the rig over its link and listens to the pianist through an input on its own
# machine (a MIDI keyboard), the rig's microphone, or the keys of a web page.

BROWSER = "Browser"  # a web page's keys (Practice.browser): asked for by the page that has them
RIG_MIC = "Rig microphone"  # the microphone on the rig, heard where DUET_HEARING says
PAGE_MIC = "Page microphone"  # the microphone of the device a page is open on
VIRTUAL = "Virtual pianist"  # the Hub plays the pianist's part, heard like a person's keys
PAGE = "page"  # in a link's place: the microphone of the device the page is open on
SIMULATED = "simulated"  # in a link's place: a simulated rig started for this practice alone
SIMULATED_AT_ONCE = 4  # simulated rigs playing at once, at most, unless the server says
LISTENING = "Listening"  # the title of a practice that only listens (Practices.listen)
LEARNING = "Learning"  # the title of one that learns a key (Practices.learn), and the key
RECORDING = "Recording keys"  # the title of one that records the script (Practices.record)

# Grades the pianist as they play: the performance (its due times), what was heard, the
# mode, and the time now -> each note whose grade can no longer change (its index in
# ``Performance.planned`` -> hit, early, late, wrong or missed), and the time until which
# only a key or a note more can settle another (None: only they can). The teacher's,
# given by the studio: the conductor does not grade.
Grader = Callable[[Performance, list[PlayedNote], Mode, int], tuple[dict[int, str], float | None]]

# name -> opens it; it closes when the practice ends
KeyInputs = Mapping[str, Callable[[RobotProfile], AbstractContextManager[KeyInput]]]

# Starts a simulated rig, which stops when the practice ends: its link. The rig is the
# studio's to give (duet.rig_sim.program): the conductor plays on any.
Simulator = Callable[[], AbstractContextManager[str]]


def machine_inputs() -> KeyInputs:
    """What this machine can hear the pianist with: each MIDI input port. There may be
    none. (The microphone is on the rig: RIG_MIC.)"""
    inputs: dict[str, Callable[[RobotProfile], AbstractContextManager[KeyInput]]] = {}
    try:
        import mido

        names = mido.get_input_names()
    except ImportError:  # no MIDI backend installed
        names = []
    for name in names:
        inputs[f"MIDI: {name}"] = lambda _robot, name=name: midi_keys(name)
    return inputs


class PracticeLog(list[dict]):
    """A practice's conversation with the rig, in order, as a page follows it (the
    stream route sends each entry as it comes): one dict per entry, keyed by its kind,
    each with ``at_ms``: when, from the practice's start. One method logs each kind."""

    def __init__(self, started_us: int) -> None:
        super().__init__()
        self.started_us = started_us  # the practice's start, on the Hub's clock

    def since_start_ms(self, hub_us: int) -> int:
        """``hub_us`` on the Hub's clock, as ms from the practice's start."""
        return (hub_us - self.started_us) // 1000

    def hub_us(self, at_ms: float) -> int:
        """The Hub's clock at ``at_ms`` from the practice's start (as the log counts)."""
        return self.started_us + round(at_ms * 1000)

    def sent(self, msg: Message, hub_us: int) -> None:
        """``{"sent": {"message", "hub_us", "at_ms"}}``: a message the Hub wrote to the rig
        (its fields; ``hub_us``: when, on the Hub's clock, as its ``t_us``)."""
        entry = {"message": msg.to_dict(), "hub_us": hub_us, "at_ms": self.since_start_ms(hub_us)}
        self.append({"sent": entry})

    def reply(self, msg: Message, hub_us: int) -> None:
        """``{"reply": {"message", "at_ms"}}``: a message the rig wrote back."""
        self.append({"reply": {"message": msg.to_dict(), "at_ms": self.since_start_ms(hub_us)}})

    def rig(self, report: dict, done_us: int, now_us: int) -> None:
        """``{"rig": {...report, "at_ms", "done_ms"}}``: what the rig's hardware did, as a
        simulated rig reports it (rig_report; a real rig reports none); ``done_ms``: when
        it did it (``done_us``: its own clock read on the Hub's)."""
        done_ms = (done_us - self.started_us) / 1000
        self.append({"rig": {**report, "at_ms": self.since_start_ms(now_us), "done_ms": done_ms}})

    def heard(self, note: PlayedNote) -> None:
        """``{"heard": {"pitch", "at_ms", "dur_ms"}}``: a key the pianist played, as the Hub
        heard it (``at_ms``: when it was played; ``dur_ms``: how long it is held, known of
        the pianist the Hub plays, null of a person)."""
        self.append({"heard": {
            "pitch": note.pitch,
            "at_ms": self.since_start_ms(note.t_us),
            "dur_ms": None if note.dur_us is None else note.dur_us / 1000,
        }})  # fmt: skip

    def listening(self, mic: Listening) -> None:
        """``{"listening": {"board", "device_id", "link", "heard_on", "at_ms"}}``, once the
        microphone listens (``at_ms``): the board whose microphone it is (null, with the
        link ``PAGE``: the page's own), and where its sound is heard (``Hearing``)."""
        board = mic.board
        self.append({"listening": {
            "board": None if board is None else board.hello.board,
            "device_id": None if board is None else board.hello.device_id,
            "link": PAGE if board is None else board.url,
            "heard_on": mic.heard_on,
            "at_ms": self.since_start_ms(hub_now_us()),
        }})  # fmt: skip

    def planned(self, perf: Performance, score: Song, fit: list[KeysFit]) -> None:
        """``{"planned": ...}``, once, before the count-in: the song as the rig plays it
        (repaired for it, fitted onto the keys, and in listen mode with the piano part on
        MIDI out), as ``planned_score`` gives it. ``start_ms``: when bar 1 beat 1 is due,
        from the practice's start."""
        self.append({"planned": {
            "start_ms": self.since_start_ms(perf.start_us),
            **planned_score(score, perf.planned, fit, perf.start_us),
        }})  # fmt: skip

    def timing(self, timing: Timing) -> None:
        """``{"timing": {"at_ms", "score_ms", "rate"}}`` at each change of where the
        practice is in the song, the first at the start: from ``at_ms`` (maybe still to
        come), it is at ``score_ms`` (from bar 1 beat 1, at its tempo) and moves ``rate``
        score time per clock time: 0 while the rig waits for the pianist."""
        self.append({"timing": {
            "at_ms": self.since_start_ms(timing.clock_us),
            "score_ms": timing.score_us / 1000,
            "rate": timing.rate,
        }})  # fmt: skip

    def learned(self, pitch: int, device_id: str, key: KeySound | None) -> None:
        """``{"learned": {"pitch", "device_id", "key"}}``: how the key ``pitch`` sounded
        through the microphone of the board ``device_id`` (``key_view``), learned for
        it; ``key`` null: no press of it was heard."""
        view = None if key is None else key_view(key)
        self.append({"learned": {"pitch": pitch, "device_id": device_id, "key": view}})

    def graded(self, note: int, result: str) -> None:
        """``{"graded": {"note", "result"}}``: one of the pianist's notes (its index in the
        planned notes) graded for good: hit, early, late, wrong or missed."""
        self.append({"graded": {"note": note, "result": result}})


def key_view(key: KeySound) -> dict:
    """A key's learned sound, as a page shows it: its four measures (``measured``), the
    bar it must now clear (``bar``), and whether a typical piano's bar hears it too
    (``typical``: if not, only learned is it heard)."""
    return {"measured": asdict(key.measured), "bar": asdict(key.bar), "typical": key.typical}


def planned_score(
    score: Song, planned: Iterable[PlannedNote], fit: list[KeysFit], start_us: int = 0
) -> dict:
    """The song as a page draws its score: its parts, bars and sections, every note
    ``planned``, ``at_ms`` from bar 1 beat 1 (due at ``start_us``) at the song's tempo,
    and how each person's part was fitted onto the keys (``fit_view``; none: as written)."""
    bar_ms = score.meta.beats_per_bar * seconds_per_beat(score.meta.tempo_bpm) * 1000
    return {
        "bar_ms": bar_ms,
        "bars": score.bar_count,
        "beats_per_bar": score.meta.beats_per_bar,
        "parts": {name: {"instrument": p.instrument, "performer": p.performer}
                  for name, p in score.parts.items()},
        "sections": [{"name": s.name, "bars": list(s.bars)} for s in score.sections],
        "notes": [
            {"part": n.part, "pitch": n.pitch, "bar": n.bar,
             "at_ms": (n.t_us - start_us) / 1000, "dur_ms": n.dur_us / 1000}
            for n in planned
        ],
        "fit": [fit_view(f) for f in fit],
    }  # fmt: skip


def fit_view(fit: KeysFit) -> dict:
    """How a person's part was fitted onto the keys, as a page says it: ``octaves`` moved
    (up when positive), notes ``folded`` and ``dropped``, and the ``keys`` by name."""
    return {
        "part": fit.part,
        "octaves": fit.octaves,
        "folded": fit.folded,
        "dropped": fit.dropped,
        "keys": [midi_to_name(fit.low), midi_to_name(fit.high)],
    }


@dataclass
class Take:
    """A recording of the script, as a practice makes it: whether the page sounds bottles,
    the bottles' robot, the page's marks as they come and, once done, the board whose
    microphone it is and the sound with its labels (dropped when a newer one begins)."""

    with_bottles: bool
    robot: str
    marks: Marks = field(default_factory=Marks)
    device_id: str | None = None
    tape: Tape | None = None


@dataclass
class Practice:
    """One practice on a rig, as the page sees it: its log (PracticeLog), the keys it
    overhears, and its grades as the pianist plays."""

    id: str
    title: str
    mode: Mode | None  # None: nothing is played, the pianist is only listened to
    link: str  # the rig's link, ws://... or tcp://..., or SIMULATED
    input: str | None = None  # how the pianist is heard (None: not listened to)
    lights: str | None = None  # the piano's own board, which shows the pianist's lights
    show_next: bool = False  # the lights show the pianist's next keys too
    state: str = "connecting"  # then "playing"; at the end "done", "stopped" or "failed"
    # Why it stopped or failed; once done, the studio fills it with the teacher's summary.
    detail: str = ""
    record: Record | None = None  # when done: the performance record, for the teacher
    take: Take | None = None  # a recording of the script: its marks, then its sound
    bottles: Strikes | None = None  # while only listened to: the page's virtual bottles
    sound: PageSound | None = None  # the page's own microphone's, where that is what hears
    clock: StoppableClock = field(default_factory=StoppableClock, repr=False)
    gateways: list[DeviceGateway] = field(default_factory=list, repr=False)  # once connected
    grader: Grader | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        self.log = PracticeLog(self.clock.now_us())
        self.browser = BrowserKeyboard(self.clock)  # the keys of the page that follows it
        self._overhearing: threading.Thread | None = None  # while the pianist is listened to
        self._all_heard = threading.Event()
        self._perf: Performance | None = None  # once planned
        self._graded: set[int] = set()

    def hub_us(self, at_ms: float) -> int:
        """The Hub's clock at ``at_ms`` from the practice's start (as its log counts)."""
        return self.log.hub_us(at_ms)

    def reported(self, line: str, to_hub: Callable[[int], int]) -> None:
        """A line the rig wrote: a hardware report is logged; ``to_hub`` reads the rig's
        clock on the Hub's."""
        report = rig_report(line)
        if report is not None:
            self.log.rig(report, to_hub(report["t_us"]), self.clock.now_us())

    def overhear(self, keys: KeyInput) -> None:
        """Log each key ``keys`` hears, every OVERHEAR_S, until ``overheard``."""
        self._overhearing = threading.Thread(
            target=self._overhear, args=(keys,), name=f"keys-{self.id}", daemon=True
        )
        self._overhearing.start()

    def _overhear(self, keys: KeyInput) -> None:
        heard, graded_on, settles_by = 0, None, None
        while True:
            done = self._all_heard.wait(OVERHEAR_S)  # read first: then one last look
            played = list(keys.played)
            for note in played[heard:]:
                self.log.heard(note)
            heard = len(played)
            now_us = GRADE_ALL if done else self.clock.now_us()
            # Graded again only when it can tell more: a key more, a due time known or moved
            # (wait mode moves a note's to when the rig began to wait), or a window closed.
            known = (heard, None if self._perf is None else dict(self._perf.due_us))
            if done or known != graded_on or (settles_by is not None and now_us > settles_by):
                graded_on, settles_by = known, self._grade(played, now_us)
            if done:
                return

    def _grade(self, played: list[PlayedNote], now_us: int) -> float | None:
        """Log each of the pianist's notes graded for good by ``now_us``, once; until when
        no other can be settled without a key or a note more (None: none can)."""
        if self.grader is None or self._perf is None:  # nobody grades; not yet planned
            return None
        grades, settles_by = self.grader(self._perf, played, self.mode, now_us)
        for note, result in sorted(grades.items()):
            if note not in self._graded:
                self._graded.add(note)
                self.log.graded(note, result)
        return settles_by

    def listened(self, keys: KeyInput, mic: Listening) -> None:
        """The microphone ``mic`` hears the pianist through ``keys``: log which it is,
        then each key it hears."""
        self.log.listening(mic)
        self.overhear(keys)

    def overheard(self) -> None:
        """Stop overhearing the pianist, once every key heard so far is logged: before the
        practice ends, so that a page following it hears of every key."""
        if self._overhearing is not None:  # the pianist was listened to
            self._all_heard.set()
            self._overhearing.join()

    def told(self, msg: Message, hub_us: int) -> None:
        self.log.sent(msg, hub_us)

    def answered(self, msg: Message, hub_us: int) -> None:
        if isinstance(msg, Sound):  # the microphone's sound, many a second: the Hub hears it
            return
        self.log.reply(msg, hub_us)

    def planned(self, perf: Performance, score: Song, fit: list[KeysFit]) -> None:
        self._perf = perf  # graded from now on
        self.log.planned(perf, score, fit)

    def timed(self, timing: Timing) -> None:
        self.log.timing(timing)

    def board(self, link: str | None) -> str:
        """The board at ``link``, as a failure names it: the piano rig (``lights``), or
        else the bottle rig. None: the bottle rig."""
        if link is not None and link == self.lights:
            return f"the piano rig at {link}"
        return "the simulated rig" if self.link == SIMULATED else f"the bottle rig at {self.link}"

    @property
    def boards(self) -> set[str]:
        """The boards it holds while it plays, by link: each takes one Hub at a time. A
        simulated rig is the practice's own, so it is none."""
        return {self.link, self.lights} - {None, SIMULATED}

    @property
    def rig(self) -> list[dict]:
        """What the rig's hardware did, in order."""
        return [entry["rig"] for entry in self.log if "rig" in entry]

    @property
    def over(self) -> bool:
        return self.state in ("done", "stopped", "failed")

    def view(self) -> dict:
        keep = ("id", "title", "mode", "link", "lights", "state", "detail")
        return {k: getattr(self, k) for k in keep}


class Practices:
    """The server's practices: one at a time on each board, as a board takes one Hub at a
    time. On the simulator each has a rig of its own (SIMULATED), as many as
    ``simulated_at_once``."""

    def __init__(
        self,
        inputs: KeyInputs,
        hearing: Hearing | None = None,
        grader: Grader | None = None,
        keyboards: Keyboards | None = None,
        simulator: Simulator | None = None,
        simulated_at_once: int = SIMULATED_AT_ONCE,
    ) -> None:
        self.simulator = simulator  # starts the rigs of practices on SIMULATED
        self.simulated_at_once = simulated_at_once
        self.inputs = inputs  # this machine's: offered to every page, with RIG_MIC
        self.grader = grader  # grades the pianist as they play (None: not graded live)
        # the pianos' own sound, as learned (Practices.learn), which the Hub hears them by
        self.keyboards = MemoryKeyboards() if keyboards is None else keyboards
        self.learn_s = LEARN_S  # how long a key to learn is listened for
        self.hearing = hearing_setting() if hearing is None else hearing  # where RIG_MIC is heard
        self._lock = threading.Lock()  # held only briefly: never while the rig is asked
        self._all: dict[str, Practice] = {}
        # A rig takes one Hub at a time: one greeting at a time, and a practice connects
        # once the greeting asked before it began has ended.
        self._greeting: set[str] = set()  # the links being asked
        self._simulated: tuple[Hello, Board] | None = None  # who a simulated rig said it is
        self._greeted = threading.Condition(self._lock)
        self._threads: dict[str, threading.Thread] = {}  # by practice id

    @property
    def for_rigs(self) -> list[str]:
        """The inputs a rig's own page may ask for: this machine's and the rig's
        microphone (refused by a rig with none wired)."""
        return [*self.inputs, RIG_MIC]

    @property
    def offered(self) -> list[str]:
        """Every input a practice can hear the pianist with: those, a page's keys (asked
        for by the Hub's page that has them), and the virtual pianist."""
        return [*self.for_rigs, BROWSER, VIRTUAL]

    @property
    def busy(self) -> bool:
        """A practice is playing."""
        with self._lock:
            return bool(self._playing())

    def busy_on(self, link: str) -> bool:
        """A practice is playing on the board at ``link`` (on SIMULATED: never, as the next
        has its own)."""
        with self._lock:
            return bool(self._playing({link}))

    def _playing(self, boards: set[str] | None = None) -> list[Practice]:
        """The practices that play, on any of ``boards`` (None: on any at all)."""
        playing = [p for p in self._all.values() if not p.over]
        return playing if boards is None else [p for p in playing if p.boards & boards]

    def start(
        self,
        score: Song,
        link: str,
        robot: RobotProfile,
        instruments: Instruments,
        mode: Mode,
        input_name: str | None,
        take_over: bool = False,
        lights: str | None = None,
        show_next: bool = False,
        hearing: Hearing | None = None,
    ) -> Practice:
        """Start a practice; refused while another plays on its boards, unless
        ``take_over``: then that one is stopped first, and this one starts once it has
        ended. ``show_next``: the lights show the pianist's next keys too; ``hearing``: how
        the rig's microphone is heard, instead of the server's own way."""
        offered = ", ".join(self.offered)
        if input_name is not None and input_name not in self.offered:
            raise Problem("LIVE_INVALID", f"no input {input_name!r} here (offered: {offered})")
        if input_name is None and needs_ears(mode):
            raise Problem(
                "LIVE_INVALID",
                f"{mode} mode listens to the pianist: it needs an input (offered: {offered})",
            )
        practice = Practice(
            uuid.uuid4().hex[:12], score.meta.title, mode, link, input_name, lights,
            show_next, grader=self.grader,
        )  # fmt: skip
        return self._begin(
            practice,
            take_over,
            self._run,
            score,
            robot,
            instruments,
            input_name,
            self._hearing(hearing),
        )

    def _hearing(self, asked: Hearing | None) -> Hearing:
        """How the rig's microphone is heard: as ``asked``, else the server's own way;
        refused if it is not installed."""
        if asked is not None and asked not in hearings():
            raise Problem("LIVE_INVALID", f"{asked} hearing is not installed on this server")
        return asked or self.hearing

    def listen(
        self,
        link: str,
        robot: RobotProfile,
        lights: str | None = None,
        hearing: Hearing | None = None,
    ) -> Practice:
        """Hear the pianist through the microphone a practice on these boards would hear
        them with, and log each note heard, until stopped (``listen_live``); refused while
        a practice plays, as one is while this listens. ``hearing``: as ``start`` takes it."""
        practice = Practice(uuid.uuid4().hex[:12], LISTENING, None, link, RIG_MIC, lights)
        practice.bottles = queue.SimpleQueue()
        return self._begin(practice, False, self._listen, robot, self._hearing(hearing))

    def listen_page(self, robot: RobotProfile, hearing: Hearing | None = None) -> Practice:
        """As ``listen``, through the microphone of the device the page is open on, whose
        sound the page sends (``Practice.sound``). Its virtual bottles are ``robot``'s."""
        practice = Practice(uuid.uuid4().hex[:12], LISTENING, None, PAGE, PAGE_MIC)
        practice.bottles, practice.sound = queue.SimpleQueue(), PageSound()
        return self._begin(practice, False, self._listen_page, robot, self._hearing(hearing))

    def learn(
        self, link: str, robot: RobotProfile, pitch: int, lights: str | None = None
    ) -> Practice:
        """Learn how the key ``pitch`` sounds on the piano the microphone a practice on
        these boards would hear: light it, hear its press (``learn_live``), keep it in
        ``keyboards`` for that microphone's board, and log it (``PracticeLog.learned``);
        refused while a practice plays, as one is while this listens."""
        title = f"{LEARNING} {midi_to_name(pitch)}"
        practice = Practice(uuid.uuid4().hex[:12], title, None, link, RIG_MIC, lights)
        return self._begin(practice, False, self._learn, robot, pitch)

    def record(
        self, link: str, robot: RobotProfile, with_bottles: bool, lights: str | None = None
    ) -> Practice:
        """Record the script as the page plays it, through the microphone a practice on
        these boards would hear the pianist with (``record_live``): the sound and its
        labels kept in memory (``Practice.take``), the last recording's only; refused while
        a practice plays, as one is while this records."""
        title = RECORDING + (" with bottles" if with_bottles else "")
        practice = Practice(uuid.uuid4().hex[:12], title, None, link, RIG_MIC, lights)
        # the page's virtual bottles are the script's, whatever the rig's carriage
        practice.take = Take(with_bottles, robot_profile().id)
        begun = self._begin(practice, False, self._record, robot)
        with self._lock:
            others = list(self._all.values())
        for other in others:  # a recording's sound is large: one is kept
            if other.take is not None and other is not begun:
                other.take.tape = None
        return begun

    def _begin(self, practice: Practice, take_over: bool, run: Callable, *args) -> Practice:
        """Run ``practice`` (``run(practice, *args)``, on its own thread); refused while
        another plays on its boards, unless ``take_over``: then that one is stopped first;
        and past the simulated rigs there may be at once."""
        if take_over:
            self._stop_playing(practice.boards)
        with self._lock:
            self._refuse_while_playing(practice.boards)
            if practice.link == SIMULATED:
                self._refuse_past_the_simulated()
            self._all[practice.id] = practice
        thread = threading.Thread(
            target=run, args=(practice, *args), name=f"practice-{practice.id}", daemon=True
        )
        self._threads[practice.id] = thread
        thread.start()
        return practice

    def _stop_playing(self, boards: set[str]) -> None:
        """Stop what plays on ``boards``, and wait for it to end (up to TAKE_OVER_S)."""
        with self._lock:
            playing = self._playing(boards)
        for practice in playing:
            self.stop(practice.id)
        for practice in playing:
            self._threads[practice.id].join(TAKE_OVER_S)

    def _refuse_while_playing(self, boards: set[str]) -> None:
        for busy in self._playing(boards):
            raise Problem("PRACTICE_BUSY", f"practice {busy.title!r} is running on {busy.link}")

    def _refuse_past_the_simulated(self) -> None:
        playing = sum(p.link == SIMULATED for p in self._playing())
        if playing >= self.simulated_at_once:
            raise Problem(
                "PRACTICE_BUSY",
                f"{playing} people play here now, the most at once: try again in a few minutes",
            )

    def rig_at(self, link: str) -> AbstractContextManager[str]:
        """The rig at ``link``, while this is open: the link it answers at. SIMULATED: one
        started for this, and stopped after."""
        return self.simulator() if link == SIMULATED else nullcontext(link)

    def greet(self, link: str, robot: RobotProfile | None) -> tuple[Hello, Board]:
        """Who the rig at ``link`` says it is (``robot``: its carriage; None for a board
        without one), and the board it describes, asked only while no practice plays on it.
        A practice started meanwhile starts at once, and connects once the rig has answered.
        A simulated rig is started to be asked, once: every one is the same program."""
        if link == SIMULATED:
            self._simulated = self._simulated or self._asked(link, robot)
            return self._simulated
        with self._lock:
            self._greeted.wait_for(lambda: link not in self._greeting)
            self._refuse_while_playing({link})
            self._greeting.add(link)
        try:
            return self._asked(link, robot)
        finally:
            with self._lock:
                self._greeting.discard(link)
                self._greeted.notify_all()

    def _asked(self, link: str, robot: RobotProfile | None) -> tuple[Hello, Board]:
        with (
            self.rig_at(link) as at,
            DeviceGateway(at, GREET_TIMEOUT_S, resync_every_s=None, profile=robot) as rig,
        ):
            return rig.hello, rig.board

    def _opened(self, practice: Practice, robot: RobotProfile) -> AbstractContextManager[KeyInput]:
        """The input ``practice`` hears the pianist with, to open."""
        input_name = practice.input
        if input_name == BROWSER:
            return practice.browser.keys()
        if input_name == VIRTUAL:
            return nullcontext(VirtualPianist())
        return self.inputs[input_name](robot)

    def _after_greeting(self, practice: Practice) -> None:
        """Once the greetings its boards were asked before the practice began have ended."""
        with self._lock:
            self._greeted.wait_for(lambda: not self._greeting & practice.boards)

    def _run(self, practice, score, robot, instruments, input_name, hearing) -> None:
        """Open the input (if the pianist is heard) and overhear it, play, and close the
        input again."""
        self._after_greeting(practice)
        with ExitStack() as stack:
            keys = None
            if input_name not in (None, RIG_MIC):  # the microphone opens on the rig
                try:
                    keys = stack.enter_context(self._opened(practice, robot))
                except Exception as exc:  # MIDI and audio backends raise their own kinds
                    practice.state = "failed"
                    practice.detail = f"could not open {input_name}: {exc}"
                    return
                practice.overhear(keys)
            mic = hearing if input_name == RIG_MIC else None
            self._perform(practice, score, robot, instruments, keys, mic)

    def _perform(self, practice, score, robot, instruments, keys, hearing) -> None:
        def play(connected, link) -> None:
            perf = play_live(
                score, link, robot, instruments,
                mode=practice.mode, keys=keys, clock=practice.clock, hearing=hearing,
                lights_url=practice.lights, show_next=practice.show_next,
                keyboards=self.keyboards,
                on_connect=connected, on_listening=practice.listened,
                on_planned=practice.planned, on_timing=practice.timed,
            )  # fmt: skip
            practice.record = perf.record(practice.title, practice.mode)

        self._on_the_boards(practice, play)

    def _listen(self, practice: Practice, robot: RobotProfile, hearing: Hearing) -> None:
        def listen(connected, link) -> None:
            listen_live(
                link, robot, clock=practice.clock, hearing=hearing,
                lights_url=practice.lights, keyboards=self.keyboards,
                on_connect=connected, on_listening=practice.listened,
                bottles=practice.bottles,
            )  # fmt: skip

        self._after_greeting(practice)
        self._on_the_boards(practice, listen)

    def _listen_page(self, practice: Practice, robot: RobotProfile, hearing: Hearing) -> None:
        def listen(*_) -> None:
            practice.state = "playing"
            listen_page(
                practice.sound, robot, clock=practice.clock, hearing=hearing,
                bottles=practice.bottles, on_listening=practice.listened,
            )  # fmt: skip

        self._on_the_boards(practice, listen)

    def _learn(self, practice: Practice, robot: RobotProfile, pitch: int) -> None:
        def learn(connected, link) -> None:
            device_id, key = learn_live(
                link, robot, pitch, clock=practice.clock,
                lights_url=practice.lights, listen_s=self.learn_s,
                on_connect=connected, on_listening=practice.log.listening,
            )  # fmt: skip
            if key is not None:
                self.keyboards.learned(device_id, pitch, key)
            practice.log.learned(pitch, device_id, key)

        self._after_greeting(practice)
        self._on_the_boards(practice, learn)

    def _record(self, practice: Practice, robot: RobotProfile) -> None:
        def record(connected, link) -> None:
            take = practice.take
            take.device_id, take.tape = record_live(
                link, robot, take.marks, clock=practice.clock,
                lights_url=practice.lights,
                on_connect=connected, on_listening=practice.log.listening,
            )  # fmt: skip

        self._after_greeting(practice)
        self._on_the_boards(practice, record)

    def _on_the_boards(self, practice: Practice, run: Callable[[Callable, str], None]) -> None:
        """``run(connected, link)`` on the practice's boards, ``connected`` told of each as it
        connects, ``link`` its rig's, and the practice's state set as it ends."""

        def connected(gateway) -> None:
            gateway.on_console(lambda line: practice.reported(line, gateway.sync.to_hub))
            gateway.on_sent(practice.told)
            gateway.on_received(practice.answered)
            practice.gateways.append(gateway)
            if practice.clock.stopped:  # stopped while it connected
                gateway.interrupt()
            practice.state = "playing"

        try:
            with self.rig_at(practice.link) as link:
                run(connected, link)
        except (Stopped, Interrupted):
            ending = "stopped", "stopped before the end"
        except DeviceFault as exc:  # the rig, or the piano's board, said no
            ending = "failed", f"{practice.board(exc.link)}: {exc}"
        except (OSError, ConnectionError, TimeoutError, DeviceMismatch) as exc:
            # The rig is the outside world: it may be off, busy with another Hub, or say no.
            ending = "failed", f"{practice.board(practice.link)}: {exc}"
        except BaseException as exc:  # a bug: say so, and still free the server for the next
            practice.overheard()
            practice.state, practice.detail = "failed", f"internal error: {exc!r}"
            raise
        else:
            ending = "done", ""
        practice.overheard()  # every key in the log before it ends
        practice.state, practice.detail = ending

    def get(self, practice_id: str) -> Practice:
        return self._all[practice_id]

    def stop(self, practice_id: str) -> Practice:
        """Stop a practice, even while its rig is homing."""
        practice = self._all[practice_id]
        practice.clock.stop()
        for gateway in practice.gateways:
            gateway.interrupt()
        return practice

    def shutdown(self) -> None:
        with self._lock:
            started = list(self._all)
        for practice_id in started:
            self.stop(practice_id)
        for thread in self._threads.values():
            thread.join(timeout=10)
