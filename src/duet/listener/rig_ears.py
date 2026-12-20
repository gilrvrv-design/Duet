"""The rig's own ears as key input (spec §5.6 FR-H1, FR-H2): the board with the
microphone by the piano hears the pianist itself (firmware duet_hearing) and sends the
Hub each note it hears (``Heard``); the Hub asks it to listen, tells it which notes wait
mode waits for (``Expect``) and, when the bottles are struck by another board, when
each one sounds (``Bottle``), so it does not take a bottle for the pianist.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import ClassVar, Protocol

from duet.clock import Clock
from duet.listener.listening import KeyInput
from duet.protocol import MICROPHONE, Bottle, Expect, Heard, Listen, Message
from duet.record import PlayedNote

POLL_US = 10_000
# A note waited for is heard before it is named (naming takes the sound after its
# attack): the name, when it comes this near, is the same press.
SAME_PRESS_US = 100_000


class Ears(Protocol):
    """The board with the microphone, through its gateway: what it drives, by kind, and
    what it heard so far, on the Hub's clock."""

    channels: Mapping[str, int]
    heard: list[Heard]

    def send(self, msg: Message) -> None: ...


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
    _unnamed: dict[int, int] = field(default_factory=dict)  # pitch -> its place in played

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
                    if not any(n.pitch == pitch and n.t_us >= since_us for n in self.played):
                        self._unnamed[pitch] = len(self.played)  # not named yet
                        self.played.append(PlayedNote(t_us, pitch))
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
            if h.expected:
                continue
            note = PlayedNote(h.t_us, h.pitch, h.vel)
            at = self._unnamed.pop(h.pitch, None)
            if at is not None and abs(self.played[at].t_us - h.t_us) < SAME_PRESS_US:
                self.played[at] = note  # the press waited for, now named
            else:
                self.played.append(note)
        return new
