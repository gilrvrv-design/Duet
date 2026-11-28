"""Hearing the pianist (spec §5.6): key input, and what the pianist was expected to play.

Key input comes from a MIDI keyboard (``MidiKeys``) or, for demos and tests, a
simulated pianist (``SimulatedPianist``). Both record what was played so the
performance can be graded afterwards (FR-H4, FR-E4) by the teacher (duet.teacher.grading).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class PlayedNote:
    t_us: int
    pitch: int
    velocity: int = 80


class Clock(Protocol):
    def now_us(self) -> int: ...
    def sleep_until(self, t_us: int) -> None: ...


class KeyInput(Protocol):
    played: list[PlayedNote]

    def wait_for(self, pitches: frozenset[int], since_us: int, clock: Clock) -> int:
        """Wait mode: block until every pitch was pressed at or after ``since_us``."""
        ...

    def poll(self, clock: Clock) -> list[PlayedNote]:
        """Follow mode: notes played since the last poll."""
        ...

    def next_event_us(self, clock: Clock) -> int | None:
        """Follow mode: when to poll next (None: nothing expected)."""
        ...


@dataclass
class SimulatedPianist:
    """Presses the right keys ``reaction_s`` after each cue. ``wrong_first`` makes it hit a
    neighbouring key first at those cue numbers, to exercise wrong-note handling."""

    reaction_s: float = 0.3
    wrong_first: set[int] = field(default_factory=set)
    played: list[PlayedNote] = field(default_factory=list)
    _cues: int = 0

    def wait_for(self, pitches, since_us, clock) -> int:
        cue = clock.now_us()
        if self._cues in self.wrong_first:
            self.played.append(PlayedNote(cue + 100_000, min(pitches) + 1))
        self._cues += 1
        press = cue + round(self.reaction_s * 1_000_000)
        clock.sleep_until(press)
        self.played += [PlayedNote(press, p) for p in sorted(pitches)]
        return press


class MidiPort(Protocol):
    def iter_pending(self) -> Iterable: ...


@dataclass
class MidiKeys:
    """A MIDI keyboard (any mido input port). Use ``mido.open_input(name)`` for the port."""

    port: MidiPort
    timeout_s: float | None = None  # None: wait as long as it takes
    played: list[PlayedNote] = field(default_factory=list)

    def poll(self, clock: Clock) -> list[PlayedNote]:
        new = [
            PlayedNote(clock.now_us(), msg.note, msg.velocity)
            for msg in self.port.iter_pending()
            if msg.type == "note_on" and msg.velocity > 0
        ]
        self.played += new
        return new

    def next_event_us(self, clock: Clock) -> int:
        return clock.now_us() + MIDI_POLL_US

    def wait_for(self, pitches, since_us, clock) -> int:
        return wait_for_pitches(self, pitches, since_us, clock, self.timeout_s, MIDI_POLL_US)


MIDI_POLL_US = 2000


def listen_until(keys, clock, deadline_us: int) -> list[PlayedNote]:
    """Wait until the next key event or ``deadline_us``, whichever comes first, then
    return what was played since the last listen."""
    upcoming = keys.next_event_us(clock)
    clock.sleep_until(deadline_us if upcoming is None else min(upcoming, deadline_us))
    return keys.poll(clock)


def wait_for_pitches(keys, pitches, since_us: int, clock, timeout_s: float | None, poll_us: int):
    """Poll ``keys`` until every pitch was played since ``since_us``; return when the last
    of them was. After ``timeout_s`` give up on the note and return the time now, so the
    music plays on. Waits on ``clock``, so a virtual clock never really sleeps."""
    deadline = None if timeout_s is None else clock.now_us() + round(timeout_s * 1_000_000)
    wanted = set(pitches)
    while True:
        keys.poll(clock)
        times: dict[int, int] = {}
        for note in keys.played:
            if note.t_us >= since_us and note.pitch in wanted:
                times.setdefault(note.pitch, note.t_us)
        if len(times) == len(wanted):
            return max(times.values())
        now = clock.now_us()
        if deadline is not None and now >= deadline:
            return now
        wake = now + poll_us
        clock.sleep_until(wake if deadline is None else min(wake, deadline))


@dataclass(frozen=True)
class Expected:
    t_us: int
    pitch: int
    bar: int
