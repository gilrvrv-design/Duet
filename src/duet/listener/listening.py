"""Hearing the pianist (spec §5.6): key input.

Key input comes from a MIDI keyboard (``MidiKeys``, opened with ``midi_keys``), the keys
of a web page (``BrowserKeyboard``) or, for demos and tests, a simulated pianist
(``SimulatedPianist``). Both record what was played so the
performance can be graded afterwards (FR-H4, FR-E4) by the teacher (duet.teacher.grading).
"""

from __future__ import annotations

import queue
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from typing import ClassVar, Protocol

from duet.clock import Clock
from duet.music.timing import seconds_per_beat
from duet.record import Expected, PlayedNote

Onset = tuple[int, frozenset[int]]  # a time, and the keys pressed or due then


class KeyInput(Protocol):
    played: list[PlayedNote]
    # Whether a note on a key not expected is the pianist's wrong note (a keyboard: it is),
    # which keeps their place in follow mode; else it is ignored.
    hears_wrong_notes: ClassVar[bool] = True
    # Wait mode: how often to ask ``pressed`` between the waits, for a key pressed before
    # its wait (None: never, it answers only when waited for, as a simulated pianist).
    asked_every_us: ClassVar[int | None] = None

    def counts_from(self, answered: Onset, due: Onset, freed_us: int) -> int:
        """Wait mode: from when a key is the next note's (``due``), however early: after
        the keys that ``answered`` the note before (never this note's too). ``freed_us``:
        when the last note on its own key ends as written."""
        return answered[0] + 1

    def pressed(self, pitches: frozenset[int], since_us: int, clock: Clock) -> int | None:
        """Wait mode: when the last of ``pitches``, which ``listen_for`` named, was pressed
        at or after ``since_us``; None until all were."""

    def wait_for(self, pitches: frozenset[int], since_us: int, clock: Clock) -> int:
        """Wait mode: block until every pitch was pressed at or after ``since_us``."""
        ...

    def poll(self, clock: Clock) -> list[PlayedNote]:
        """Follow mode: notes played since the last poll."""
        ...

    def next_event_us(self, clock: Clock) -> int | None:
        """Follow mode: when to poll next (None: nothing expected)."""
        ...

    # What the conductor tells a key input as it goes. A simulated pianist plays from
    # these cues and a microphone tells the robot's sounds from the piano's; a keyboard
    # needs none of them, so by default they do nothing (implementations subclass
    # KeyInput to inherit that).

    def begin(self, expected: list[Expected]) -> None:
        """Follow mode: the performance starts, and these are the pianist's notes."""

    def start_turn(self, number: int, start_us: int) -> None:
        """Call and response: the pianist's turn ``number`` starts at ``start_us``."""

    def robot_strike(self, t_us: int, pitch: int) -> None:
        """A bot will sound ``pitch`` at ``t_us``."""

    def listen_for(self, pitches: frozenset[int], since_us: int) -> None:
        """Wait mode: the next wait is for ``pitches``, pressed at or after ``since_us``
        (maybe still to come). A microphone listens for them from then, so it hears a key
        pressed long before the wait; keys are kept, so a keyboard needs nothing."""


# A note waited for is heard before it is named (naming takes the sound after its
# attack): the name, when it comes this near, is the same press.
SAME_PRESS_US = 100_000


class Presses:
    """What a microphone heard played, in ``played``. Its wait mode hears the notes it
    waits for before it names them: each is played when heard, and takes its name (and
    velocity) when that comes, so that a press is played once."""

    def __init__(self) -> None:
        self.played: list[PlayedNote] = []
        self._unnamed: dict[int, int] = {}  # pitch -> its place in played

    def waited(self, pitch: int, t_us: int, since_us: int) -> None:
        """``pitch``, waited for since ``since_us``, was heard pressed at ``t_us``."""
        if not any(n.pitch == pitch and n.t_us >= since_us for n in self.played):
            self._unnamed[pitch] = len(self.played)
            self.played.append(PlayedNote(t_us, pitch))

    def named(self, note: PlayedNote) -> None:
        """A note named at its attack."""
        at = self._unnamed.pop(note.pitch, None)
        if at is not None and abs(self.played[at].t_us - note.t_us) < SAME_PRESS_US:
            self.played[at] = note
        else:
            self.played.append(note)


POLL_US = 10_000  # how often a microphone is asked what it heard
OVERTONES = (12, 19, 24)  # semitones above a note: its 2nd, 3rd and 4th
# How long a key's attack may be taken for another press of it, or of a key that is its
# overtone or has it as one: measured on piano samples, 64 ms, an octave and a fifth away.
ATTACK_US = 100_000


def sound_alike(some: Iterable[int], others: frozenset[int]) -> bool:
    """Whether the attack of a key of ``some`` may be taken for one of ``others``."""
    return any(abs(a - b) in (0, *OVERTONES) for a in some for b in others)


class MicrophoneKeys(KeyInput):
    """What every microphone's key input does; each hears in its own way (``_listen``,
    ``_answers``). ``timeout_s``: how long wait mode waits for a note (None: as long as it
    takes)."""

    hears_wrong_notes: ClassVar[bool] = False  # another sound, more likely than a wrong key
    asked_every_us: ClassVar[int | None] = POLL_US
    timeout_s: float | None
    presses: Presses
    _waiting: tuple[frozenset[int], int] | None  # the notes listened for, and since

    def _listen(self, pitches: frozenset[int], since_us: int) -> None:
        """Listen for ``pitches`` from now, in the moments before too."""
        raise NotImplementedError

    def _answers(self, clock: Clock) -> dict[int, int]:
        """The notes listened for that were heard so far -> when each was pressed."""
        raise NotImplementedError

    @property
    def played(self) -> list[PlayedNote]:
        return self.presses.played

    def next_event_us(self, clock: Clock) -> int:
        return clock.now_us() + POLL_US

    def counts_from(self, answered: Onset, due: Onset, freed_us: int) -> int:
        """From the key that answered, as two keys pressed in quick succession may be heard
        at one moment. One that may sound as this note's (``sound_alike``): not before its
        attack is over (``ATTACK_US``) or the note is due. Nor before the last note on its
        own key has ended, which may be heard as pressed again."""
        (answered_us, last), (due_us, pitches) = answered, due
        if sound_alike(last, pitches):
            answered_us = max(answered_us + 1, min(answered_us + ATTACK_US, due_us))
        return max(answered_us, freed_us)

    def listen_for(self, pitches: frozenset[int], since_us: int) -> None:
        self._waiting = (frozenset(pitches), since_us)
        self._listen(*self._waiting)

    def pressed(self, pitches: frozenset[int], since_us: int, clock: Clock) -> int | None:
        times = self._answers(clock)
        if len(times) < len(pitches):
            return None
        for pitch, t_us in times.items():
            self.presses.waited(pitch, t_us, since_us)
        return max(times.values())

    def wait_for(self, pitches: frozenset[int], since_us: int, clock: Clock) -> int:
        """Until every one of ``pitches`` was heard pressed at or after ``since_us``
        (listened for from ``listen_for``, else from now); when the last one was (as
        wait_until). One not named yet is played too, and takes its name when it comes."""
        if self._waiting != (pitches, since_us):
            self.listen_for(pitches, since_us)
        return wait_until(
            lambda: self.pressed(pitches, since_us, clock), clock, self.timeout_s, POLL_US
        )


@dataclass
class SimulatedPianist(KeyInput):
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


MIDI_POLL_US = 2000


class MidiPort(Protocol):
    def iter_pending(self) -> Iterable: ...


@dataclass
class MidiKeys(KeyInput):
    """A MIDI keyboard (any mido input port; ``midi_keys`` opens one by name)."""

    asked_every_us: ClassVar[int | None] = MIDI_POLL_US
    port: MidiPort
    timeout_s: float | None = None  # None: wait as long as it takes
    played: list[PlayedNote] = field(default_factory=list)

    def poll(self, clock: Clock) -> list[PlayedNote]:
        new = [
            PlayedNote(self.pressed_at(msg, clock), msg.note, msg.velocity)
            for msg in self.port.iter_pending()
            if msg.type == "note_on" and msg.velocity > 0
        ]
        self.played += new
        return new

    def pressed_at(self, msg, clock: Clock) -> int:
        """When ``msg``'s key was pressed: a port's messages carry no time, so when it is
        heard, every MIDI_POLL_US while listening."""
        return clock.now_us()

    def next_event_us(self, clock: Clock) -> int:
        return clock.now_us() + MIDI_POLL_US

    def pressed(self, pitches, since_us, clock) -> int | None:
        return pressed_since(self, pitches, since_us, clock)

    def wait_for(self, pitches, since_us, clock) -> int:
        return wait_for_pitches(self, pitches, since_us, clock, self.timeout_s, MIDI_POLL_US)


@contextmanager
def midi_keys(port_name: str) -> Iterator[MidiKeys]:
    """A MIDI keyboard by its input port's name, closed when done with."""
    import mido

    with mido.open_input(port_name) as port:
        yield MidiKeys(port)


@dataclass(frozen=True)
class KeyPress:
    """A key pressed, as a MIDI keyboard's note-on message has it, and when."""

    note: int
    velocity: int
    t_us: int  # on the Hub's clock
    type: str = "note_on"


KEY_AGE_US = 1_000_000  # a key a page says it pressed longer ago is heard this long ago


class BrowserKeyboard:
    """The keys of a web page: the page sends each key pressed (``press``, from any
    thread), and the performance hears them as it hears a MIDI keyboard (``keys``), each
    at the moment it was pressed: wait mode does not listen between its notes."""

    def __init__(self, clock: Clock) -> None:
        self.clock = clock  # the performance's
        self._pressed: queue.SimpleQueue[KeyPress] = queue.SimpleQueue()

    def press(self, pitch: int, velocity: int, at_us: int | None = None) -> None:
        """A key pressed at ``at_us`` on the clock, as the page tells it (so the network's
        delay is not the pianist's), or now: never in the future, nor older than
        KEY_AGE_US."""
        now = self.clock.now_us()
        t_us = now if at_us is None else min(now, max(now - KEY_AGE_US, at_us))
        self._pressed.put(KeyPress(pitch, velocity, t_us))

    def iter_pending(self) -> Iterator[KeyPress]:
        while True:
            try:
                yield self._pressed.get_nowait()
            except queue.Empty:
                return

    @contextmanager
    def keys(self) -> Iterator[MidiKeys]:
        """Keys for one performance: what was pressed before it began is not heard."""
        for _ in self.iter_pending():
            pass
        yield BrowserKeys(self)


class BrowserKeys(MidiKeys):
    """A page's keys, each heard at the time it was pressed."""

    def pressed_at(self, msg: KeyPress, clock: Clock) -> int:
        return msg.t_us


def listen_until(keys, clock, deadline_us: int) -> list[PlayedNote]:
    """Wait until the next key event or ``deadline_us``, whichever comes first, then
    return what was played since the last listen."""
    upcoming = keys.next_event_us(clock)
    clock.sleep_until(deadline_us if upcoming is None else min(upcoming, deadline_us))
    return keys.poll(clock)


def first_played(played: Iterable[PlayedNote], pitches, since_us: int) -> dict[int, int]:
    """Each of ``pitches`` ``played`` since ``since_us`` -> when it first was."""
    times: dict[int, int] = {}
    for note in played:
        if note.t_us >= since_us and note.pitch in pitches:
            times.setdefault(note.pitch, note.t_us)
    return times


def pressed_since(keys, pitches, since_us: int, clock) -> int | None:
    """Poll ``keys``: when the last of ``pitches`` was played since ``since_us``, once every
    one was."""
    keys.poll(clock)
    times = first_played(keys.played, pitches, since_us)
    return max(times.values()) if len(times) == len(pitches) else None


def wait_for_pitches(keys, pitches, since_us: int, clock, timeout_s: float | None, poll_us: int):
    """Poll ``keys`` until every pitch was played since ``since_us``; return when the last
    of them was (as ``wait_until``)."""
    return wait_until(
        lambda: pressed_since(keys, pitches, since_us, clock), clock, timeout_s, poll_us
    )


def wait_until(pressed: Callable[[], int | None], clock, timeout_s: float | None, poll_us: int):
    """Wait mode: ask ``pressed`` every ``poll_us`` when the notes waited for were all
    pressed, until it knows. After ``timeout_s`` give up on them and return the time now,
    so the music plays on. Waits on ``clock``, so a virtual clock never really sleeps."""
    deadline = None if timeout_s is None else clock.now_us() + round(timeout_s * 1_000_000)
    while (when := pressed()) is None:
        now = clock.now_us()
        if deadline is not None and now >= deadline:
            return now
        wake = now + poll_us
        clock.sleep_until(wake if deadline is None else min(wake, deadline))
    return when


@dataclass
class ScriptedPianist(KeyInput):
    """A simulated pianist who plays notes set out in advance (``schedule``), each when
    its time comes, whatever the robot does."""

    played: list[PlayedNote] = field(default_factory=list, kw_only=True)
    schedule: list[PlayedNote] = field(default_factory=list, kw_only=True)

    def next_event_us(self, clock) -> int | None:
        return self.schedule[0].t_us if self.schedule else None

    def poll(self, clock) -> list[PlayedNote]:
        due = [n for n in self.schedule if n.t_us <= clock.now_us()]
        self.schedule = self.schedule[len(due) :]
        self.played += due
        return due


@dataclass
class TempoPianist(ScriptedPianist):
    """A simulated pianist who ignores the robot and plays at their own tempo:
    ``stretch`` 1.1 is 10% slower than written; ``accelerate`` changes it per note."""

    stretch: float = 1.0
    accelerate: float = 0.0

    def begin(self, expected: list[Expected]) -> None:
        notes = sorted(expected, key=lambda e: (e.t_us, e.pitch))
        if not notes:
            return
        clock, last, factor = notes[0].t_us, notes[0].t_us, self.stretch
        for e in notes:
            if e.t_us > last:
                factor *= 1 + self.accelerate
            clock += round((e.t_us - last) * factor)
            last = e.t_us
            held = None if e.dur_us is None else round(e.dur_us * factor)
            self.schedule.append(PlayedNote(clock, e.pitch, dur_us=held))


@dataclass
class VirtualPianist(TempoPianist):
    """The pianist the Hub plays: the part as written, and the notes the bots wait for
    as soon as they wait."""

    def wait_for(self, pitches, since_us, clock) -> int:
        now = clock.now_us()
        for pitch in sorted(pitches):
            note = next(n for n in self.schedule if n.pitch == pitch)
            self.schedule.remove(note)
            self.played.append(replace(note, t_us=now))
        return now


@dataclass
class PhrasePianist(ScriptedPianist):
    """A simulated pianist who plays a prepared phrase in each turn (beat, pitch)."""

    phrases: list[list[tuple[float, int]]]
    tempo_bpm: float

    def start_turn(self, number: int, start_us: int) -> None:
        spb = seconds_per_beat(self.tempo_bpm) * 1_000_000
        phrase = self.phrases[number % len(self.phrases)]
        self.schedule += [PlayedNote(start_us + round(b * spb), p) for b, p in phrase]
