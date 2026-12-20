"""The microphone on the rig as key input (spec §5.6 FR-H1, FR-H2). Where the pianist is
heard in its sound is a setting (``Hearing``, ``DUET_HEARING``):

- "rig" (the default): the board with the microphone hears the pianist itself (firmware
  duet_hearing) and sends the Hub each note it hears (``Heard``); the Hub asks it to
  listen, tells it which notes wait mode waits for (``Expect``) and, when the bottles are
  struck by another board, when each one sounds (``Bottle``), so it does not take a
  bottle for the pianist (``RigEars``).
- "hub": the board sends the Hub the sound (``Sound``, over a WebSocket: a serial link
  is too slow), and the Hub's own listeners hear the pianist in it (``MicKeys``), as
  the rig's are a port of: where the rig has too little time or memory to spare.
"""

from __future__ import annotations

import base64
import os
import queue
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import ClassVar, Literal, Protocol, get_args

import numpy as np

from duet.clock import Clock
from duet.instruments.profile import RobotProfile
from duet.listener.listening import KeyInput, UnnamedPresses
from duet.listener.mic import MIC_SR, MicKeys, MicListener
from duet.protocol import MICROPHONE, Bottle, Expect, Heard, Listen, Message, Sound
from duet.record import PlayedNote

Hearing = Literal["rig", "hub"]  # where the pianist is heard in the microphone's sound
HEARING: tuple[Hearing, ...] = get_args(Hearing)


def hearing_setting() -> Hearing:
    """Where the pianist is heard: ``DUET_HEARING``, "rig" unless it says "hub"."""
    where = os.environ.get("DUET_HEARING", "rig")
    if where not in HEARING:
        raise ValueError(f"DUET_HEARING={where!r}: one of {', '.join(HEARING)}")
    return where


POLL_US = 10_000


class Ears(Protocol):
    """The board with the microphone, through its gateway: what it drives, by kind, and
    what it heard so far, on the Hub's clock."""

    channels: Mapping[str, int]
    heard: list[Heard]

    def send(self, msg: Message) -> None: ...

    def on_received(self, listener: Callable[[Message, int], None]) -> None: ...

    def to_hub(self, device_us: int) -> int: ...


@dataclass
class RigEars(KeyInput):
    """The pianist, as the board with the microphone hears them. ``strikes_itself``: that
    board also strikes the bottles, so it knows when each sounds; else the Hub tells it.
    ``timeout_s``: how long wait mode waits for a note (None: as long as it takes)."""

    hears_wrong_notes: ClassVar[bool] = False  # another sound, more likely than a wrong key
    ears: Ears
    strikes_itself: bool = False
    timeout_s: float | None = None
    played: list[PlayedNote] = field(default_factory=list)
    _read: int = 0  # how many of ears.heard were taken
    _unnamed: UnnamedPresses = field(default_factory=UnnamedPresses)

    def __post_init__(self) -> None:
        self._mic = self.ears.channels[MICROPHONE]
        self.ears.send(Listen(ch=self._mic, on=True))

    def close(self) -> None:
        self.ears.send(Listen(ch=self._mic, on=False))

    def robot_strike(self, t_us: int, pitch: int) -> None:
        if not self.strikes_itself:
            self.ears.send(Bottle(ch=self._mic, t_us=t_us, pitch=pitch))

    def poll(self, clock: Clock) -> list[PlayedNote]:
        """The notes named at their attack since the last poll."""
        new = self._take()
        return [PlayedNote(h.t_us, h.pitch, h.vel) for h in new if not h.expected]

    def next_event_us(self, clock: Clock) -> int:
        return clock.now_us() + POLL_US

    def wait_for(self, pitches, since_us, clock) -> int:
        """Wait mode: until the board heard every one of ``pitches`` pressed at or after
        ``since_us``; when the last one was. After ``timeout_s``, the time now, so the
        music plays on. A note the board waited for but has not named is played too, and
        takes its name when it comes."""
        self.ears.send(Expect(ch=self._mic, t_us=since_us, pitches=tuple(sorted(pitches))))
        deadline = None if self.timeout_s is None else clock.now_us() + round(self.timeout_s * 1e6)
        times: dict[int, int] = {}
        while True:
            for h in self._take():
                if h.expected and h.pitch in pitches and h.t_us >= since_us:
                    times.setdefault(h.pitch, h.t_us)
            if len(times) == len(pitches):
                for pitch, t_us in times.items():
                    self._unnamed.waited(self.played, pitch, t_us, since_us)
                return max(times.values())
            now = clock.now_us()
            if deadline is not None and now >= deadline:
                return now
            clock.sleep_until(now + POLL_US if deadline is None else min(now + POLL_US, deadline))

    def _take(self) -> list[Heard]:
        """What the board heard since the last look; its named notes go to ``played``."""
        new = self.ears.heard[self._read :]
        self._read += len(new)
        for h in new:
            if not h.expected:
                self._unnamed.named(self.played, PlayedNote(h.t_us, h.pitch, h.vel))
        return new


class RigSound:
    """The sound the board with the microphone sends (``Sound``), as a source for the
    Hub's listeners (``MicKeys``): ``read()`` gives the samples heard without a break
    since the last read, and when the first was heard, on the Hub's clock. After a break,
    the next read starts at it, so the listeners take up the new times."""

    def __init__(self, board: Ears) -> None:
        self._mic = board.channels[MICROPHONE]
        self._board = board
        self._frames: queue.SimpleQueue[tuple[np.ndarray, int]] = queue.SimpleQueue()
        self._next: tuple[np.ndarray, int] | None = None  # after a break: the next read's
        self._open = True
        board.on_received(self._received)
        board.send(Listen(ch=self._mic, on=True, sound=True))

    def _received(self, msg: Message, _: int) -> None:
        if self._open and isinstance(msg, Sound):
            pcm = np.frombuffer(base64.b64decode(msg.pcm), "<i2").astype(np.float32) / 32768
            self._frames.put((pcm, self._board.to_hub(msg.t_us)))

    def read(self) -> tuple[np.ndarray, int | None]:
        blocks = [self._next] if self._next is not None else []
        self._next = None
        while not self._frames.empty():
            frame = self._frames.get()
            if blocks and abs(frame[1] - _end_us(blocks[-1])) > BREAK_US:
                self._next = frame
                break
            blocks.append(frame)
        if not blocks:
            return np.zeros(0, np.float32), None
        return np.concatenate([b for b, _ in blocks]), blocks[0][1]

    def close(self) -> None:
        self._open = False
        self._board.send(Listen(ch=self._mic, on=False))


BREAK_US = 2_000  # the sound's next frame this far from where the last ended: a break


def _end_us(block: tuple[np.ndarray, int]) -> int:
    samples, t0 = block
    return t0 + round(len(samples) * 1_000_000 / MIC_SR)


@contextmanager
def rig_keys(
    board: Ears, robot: RobotProfile, hearing: Hearing, *, strikes_itself: bool
) -> Iterator[KeyInput]:
    """The pianist, as the microphone on ``board`` hears them, heard where ``hearing``
    says. ``strikes_itself``: that board also strikes the bottles (``robot``'s)."""
    if hearing == "rig":
        ears = RigEars(board, strikes_itself=strikes_itself)
        try:
            yield ears
        finally:
            ears.close()
    else:
        source = RigSound(board)
        try:
            yield MicKeys(MicListener(MIC_SR, robot=robot), source)
        finally:
            source.close()
