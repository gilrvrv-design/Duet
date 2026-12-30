"""The microphone on the rig as key input (spec §5.6 FR-H1, FR-H2). Where the pianist is
heard in its sound is a setting (``Hearing``, ``DUET_HEARING``):

- "rig" (the default): the board with the microphone hears the pianist itself (firmware
  duet_hearing) and sends the Hub each note it hears (``Heard``); the Hub asks it to
  listen, tells it which notes wait mode waits for (``Expect``) and, when the bottles are
  struck by another board, when each one sounds (``Bottle``), so it does not take a
  bottle for the pianist (``RigEars``).
- "hub": the board sends the Hub the sound (``Sound``, over a WebSocket: a serial link
  is too slow), and the Hub's own listeners hear the pianist in it (``MicKeys``), as
  the rig's are a port of: where the rig has too little time or memory to spare. Each
  key is heard by its own sound, where learned (duet.listener.keyboard).
- "hub-typical": as "hub", but every key heard as a typical piano's, whatever was learned.
- "basic-pitch": as "hub", but heard by Basic Pitch (``BasicPitchKeys``): needs
  the optional extra "pitch" (``hearings`` says whether it is there).
"""

from __future__ import annotations

import base64
import os
import queue
from collections.abc import Callable, Iterator, Mapping
from contextlib import AbstractContextManager, contextmanager, suppress
from dataclasses import dataclass, field
from typing import ClassVar, Literal, Protocol, get_args

import numpy as np

from duet.clock import Clock
from duet.instruments.profile import RobotProfile
from duet.listener.basic_pitch import (
    RATE,
    VIRTUAL,
    BasicPitch,
    BasicPitchKeys,
    BasicPitchListener,
    BottleTone,
    installed,
)
from duet.listener.keyboard import KeyboardSound
from duet.listener.listening import KeyInput, Presses, wait_until
from duet.listener.mic import POLL_US, REANCHOR_US, MicKeys, MicListener
from duet.music.pitch import HEARD_RANGE, PIANO_RANGE, WAITED_RANGE
from duet.protocol import MICROPHONE, Bottle, Expect, Heard, Listen, Message, Sound
from duet.record import PlayedNote

# where the pianist is heard in the microphone's sound, and by which listener
Hearing = Literal["rig", "hub", "hub-typical", "basic-pitch"]
HEARING: tuple[Hearing, ...] = get_args(Hearing)


# The keys heard as a typical piano's: C2..C7. Of a grand piano's keys and a small
# speaker's, each one from C2 to C7 was named; below, a small speaker's keys were named as
# other keys, and above, a grand's top keys were missed.
TYPICAL_RANGE = (36, 96)


def keys_heard(hearing: Hearing, waited: bool = False) -> tuple[int, int]:
    """The lowest and highest keys ``hearing`` hears. On the Hub each key has a look of
    its own length (duet.listener.expected): Basic Pitch hears a full piano's keys, a
    typical piano's bar ``TYPICAL_RANGE``, which is also what a piano's own learned sound
    hears of the keys not learned (``with_learned`` adds those that were). A rig's own
    ears hear the middle, and more where they are told which keys to wait for
    (``waited``)."""
    if hearing == "rig":
        return WAITED_RANGE if waited else HEARD_RANGE
    return PIANO_RANGE if hearing == "basic-pitch" else TYPICAL_RANGE


def with_learned(heard: tuple[int, int], keyboard: KeyboardSound | None) -> tuple[int, int]:
    """``heard`` reaching to the keys of ``keyboard`` that were learned: each of those is
    heard by its own sound, wherever it is."""
    learned = keyboard.keys if keyboard is not None else ()
    return min((heard[0], *learned)), max((heard[1], *learned))


def hearings() -> list[Hearing]:
    """The ways to hear the pianist this machine can run."""
    return [h for h in HEARING if h != "basic-pitch" or installed()]


def hearing_setting() -> Hearing:
    """Where the pianist is heard: ``DUET_HEARING``, "rig" unless it says otherwise."""
    where = os.environ.get("DUET_HEARING", "rig")
    if where not in HEARING:
        raise ValueError(f"DUET_HEARING={where!r}: one of {', '.join(HEARING)}")
    return where


class Ears(Protocol):
    """The board with the microphone, through its gateway: what it drives, by kind, how
    many samples a second its microphone gives, and the messages it sends, on the Hub's
    clock."""

    channels: Mapping[str, int]
    mic_rate: int

    def send(self, msg: Message) -> None: ...

    def wait_acked(self) -> None: ...

    def on_received(self, listener: Callable[[Message, int], None]) -> None: ...


@dataclass
class RigEars(KeyInput):
    """The pianist, as the board with the microphone hears them. ``strikes_itself``: that
    board also strikes the bottles, so it knows when each sounds; else the Hub tells it.
    ``timeout_s``: how long wait mode waits for a note (None: as long as it takes)."""

    hears_wrong_notes: ClassVar[bool] = False  # another sound, more likely than a wrong key
    hears_ringing: ClassVar[bool] = True
    asked_every_us: ClassVar[int | None] = POLL_US
    ears: Ears
    strikes_itself: bool = False
    timeout_s: float | None = None
    presses: Presses = field(default_factory=Presses)
    _heard: queue.SimpleQueue[Heard] = field(default_factory=queue.SimpleQueue)
    _waiting: tuple[frozenset[int], int] | None = None  # the notes listened for, and since
    _times: dict[int, int] = field(default_factory=dict)  # each of them heard -> when

    def __post_init__(self) -> None:
        self._mic = self.ears.channels[MICROPHONE]
        self.ears.on_received(self._received)
        self.ears.send(Listen(ch=self._mic, on=True))

    @property
    def played(self) -> list[PlayedNote]:
        return self.presses.played

    def _received(self, msg: Message, _: int) -> None:
        if isinstance(msg, Heard):
            self._heard.put(msg)

    def close(self) -> None:
        self.ears.send(Listen(ch=self._mic, on=False))

    def robot_strike(self, t_us: int, pitch: int) -> None:
        if not self.strikes_itself:
            self.ears.send(Bottle(ch=self._mic, t_us=t_us, pitch=pitch))

    def poll(self, clock: Clock) -> list[PlayedNote]:
        """The notes named at their attack since the last poll."""
        return [PlayedNote(h.t_us, h.pitch, h.vel) for h in self._take() if not h.expected]

    def next_event_us(self, clock: Clock) -> int:
        return clock.now_us() + POLL_US

    def listen_for(self, pitches, since_us) -> None:
        """The board listens for ``pitches`` pressed at or after ``since_us`` from now."""
        self._take()  # what answered the last wait
        # Before the board is told: it looks back at once, and may answer before its ack.
        self._waiting, self._times = (frozenset(pitches), since_us), {}
        self.ears.send(Expect(ch=self._mic, t_us=since_us, pitches=tuple(sorted(pitches))))
        self.ears.wait_acked()

    def pressed(self, pitches, since_us, clock) -> int | None:
        self._take()
        if len(self._times) < len(pitches):
            return None
        for pitch, t_us in self._times.items():
            self.presses.waited(pitch, t_us, since_us)
        return max(self._times.values())

    def wait_for(self, pitches, since_us, clock) -> int:
        """Wait mode: until the board heard every one of ``pitches`` pressed at or after
        ``since_us`` (listened for from ``listen_for``, else from now); when the last one
        was (as listening.wait_until). A note the board waited for but has not named is
        played too, and takes its name when it comes."""
        if self._waiting != (pitches, since_us):
            self.listen_for(pitches, since_us)
        return wait_until(
            lambda: self.pressed(pitches, since_us, clock), clock, self.timeout_s, POLL_US
        )

    def _take(self) -> list[Heard]:
        """What the board heard since the last look: its named notes are played, and the
        notes listened for kept with when they were pressed."""
        new = []
        while not self._heard.empty():
            new.append(self._heard.get())
        for h in new:
            if not h.expected:
                self.presses.named(PlayedNote(h.t_us, h.pitch, h.vel))
            elif self._waiting is not None and self._listened_for(h):
                self._times.setdefault(h.pitch, h.t_us)
        return new

    def _listened_for(self, h: Heard) -> bool:
        pitches, since_us = self._waiting
        return h.pitch in pitches and h.t_us >= since_us


class SentSound:
    """A microphone's sound as it is sent, a frame at a time, as a source for the Hub's
    listeners (``MicKeys``): ``read()`` gives the samples heard without a break since the
    last read, and when the first was heard. After a break, the next read starts at it, so
    the listeners take up the new times."""

    def __init__(self, rate: int) -> None:
        self.rate = rate
        self._frames: queue.SimpleQueue[tuple[np.ndarray, int]] = queue.SimpleQueue()
        self._next: tuple[np.ndarray, int] | None = None  # after a break: the next read's

    def put(self, pcm: bytes, t0_us: int) -> None:
        """A frame, as 16-bit samples, the first heard at ``t0_us``."""
        self._frames.put((np.frombuffer(pcm, "<i2").astype(np.float32) / 32768, t0_us))

    def read(self) -> tuple[np.ndarray, int | None]:
        blocks = [self._next] if self._next is not None else []
        self._next = None
        while not self._frames.empty():
            frame = self._frames.get()
            if blocks and abs(frame[1] - self._end_us(blocks[-1])) > REANCHOR_US:
                self._next = frame
                break
            blocks.append(frame)
        if not blocks:
            return np.zeros(0, np.float32), None
        return np.concatenate([b for b, _ in blocks]), blocks[0][1]

    def _end_us(self, block: tuple[np.ndarray, int]) -> int:
        samples, t0 = block
        return t0 + round(len(samples) * 1_000_000 / self.rate)


class PageSound(SentSound):
    """The sound of the microphone of the device a page is open on, as the page sends it."""

    MOST_FRAMES = 500  # kept unread: more is a page sending faster than it hears

    def __init__(self) -> None:
        super().__init__(RATE)

    def put(self, pcm: bytes, t0_us: int) -> None:
        if self._frames.qsize() < self.MOST_FRAMES:
            super().put(pcm, t0_us)


class RigSound(SentSound):
    """The sound the board with the microphone sends (``Sound``)."""

    def __init__(self, board: Ears) -> None:
        super().__init__(board.mic_rate)
        self._mic = board.channels[MICROPHONE]
        self._board = board
        self._open = True
        board.on_received(self._received)
        board.send(Listen(ch=self._mic, on=True, sound=True))

    def _received(self, msg: Message, _: int) -> None:
        if self._open and isinstance(msg, Sound):
            self.put(base64.b64decode(msg.pcm), msg.t_us)

    def close(self) -> None:
        self._open = False
        self._board.send(Listen(ch=self._mic, on=False))


@contextmanager
def rig_keys(
    board: Ears,
    robot: RobotProfile,
    hearing: Hearing,
    *,
    strikes_itself: bool,
    keyboard: KeyboardSound | None = None,
    virtual_bottles: bool = False,
) -> Iterator[KeyInput]:
    """The pianist, as the microphone on ``board`` hears them, heard where ``hearing``
    says. ``strikes_itself``: that board also strikes the bottles (``robot``'s).
    ``keyboard``: the piano's own sound, as learned, for the Hub's listeners (the board's
    own ears do not use it yet). ``virtual_bottles``: a page plays the bottles' sound (Basic
    Pitch knows their tone)."""
    if hearing == "rig":
        ears = RigEars(board, strikes_itself=strikes_itself)
        with _until_closed(ears):
            yield ears
        return
    with (
        rig_sound(board) as sound,
        keys_in(sound, robot, hearing, keyboard=keyboard, virtual_bottles=virtual_bottles) as keys,
    ):
        yield keys


@contextmanager
def keys_in(
    sound: SentSound,
    robot: RobotProfile,
    hearing: Hearing,
    *,
    keyboard: KeyboardSound | None = None,
    virtual_bottles: bool = False,
) -> Iterator[KeyInput]:
    """The pianist, as the Hub's own listeners hear them in ``sound``: by Basic Pitch if
    ``hearing`` says so, else the standard way. The rest as ``rig_keys``."""
    if hearing != "basic-pitch":
        heard = with_learned(keys_heard(hearing), keyboard)
        names = MicListener(sound.rate, robot, heard, keyboard=keyboard)
        yield MicKeys(names, sound)
        return
    tone = BottleTone(VIRTUAL if virtual_bottles else None)
    keys = BasicPitchKeys(BasicPitchListener(BasicPitch(), tone=tone), sound)
    with keys.hearing():
        yield keys


def rig_sound(board: Ears) -> AbstractContextManager[RigSound]:
    """The sound of ``board``'s microphone, sent to the Hub until the context ends."""
    return _until_closed(RigSound(board))


@contextmanager
def _until_closed(listening: RigEars | RigSound) -> Iterator[RigEars | RigSound]:
    """``listening``, closed (the board stops listening) as the context ends."""
    try:
        yield listening
    except BaseException:
        # What ended the performance is the error to tell, not a refused or lost
        # stop: a board stops listening by itself once the Hub falls silent.
        with suppress(Exception):
            listening.close()
        raise
    listening.close()
