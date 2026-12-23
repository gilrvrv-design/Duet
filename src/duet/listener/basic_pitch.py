"""Basic Pitch (Spotify's note model) as a listener: on trial beside ``MicListener`` and
``ExpectedNotes`` (docs/design/basic-pitch.md), for a practice that asks for it
(``BasicPitchKeys``).

The model gives, for each 12 ms of two seconds of sound, how likely each of the 88 keys is
to be starting and to be sounding. ``BasicPitchListener`` runs it on the last two seconds
as the sound arrives and names every key that starts, so it hears chords in every mode. Its
own mistakes, a note's overtone or its ringing on taken for another press, are left out by
how sure it is of them.

The model knows no bottles: those are left out by when each sounds. A page's virtual bottles
sound late, by the page's playout, the network and its speaker, so how late is learned from
the sound itself (``BottleDelay``). A key pressed as its own bottle sounds is what is left of
the sound over the tone expected of that bottle (``BottleTone``).
"""

from __future__ import annotations

import queue
import threading
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from importlib.util import find_spec
from pathlib import Path
from typing import ClassVar, Protocol

import numpy as np

from duet.listener.listening import KeyInput, Presses, wait_until
from duet.listener.mic import POLL_US, RobotSound
from duet.music.pitch import midi_to_hz
from duet.record import PlayedNote

MODEL = Path(__file__).parent / "basic_pitch_model" / "nmp.onnx"
RATE = 22050  # samples a second
WINDOW = 43844  # samples the model takes: two seconds, less a frame
FRAME = 256  # samples a frame of its answer covers
LOWEST = 21  # the MIDI pitch of its first key
HOP = 5 * FRAME  # a new look this often at most: 58 ms
LEAD = 8 * FRAME  # the first sound, taken for the room before it: 0.1 s
DEAF = 2 * LEAD  # what starts this soon after may be where the two meet
LONGEST_LOOK = 86 * FRAME  # the most new sound one look judges: a second
SETTLE = 9  # frames of sound after a start before it is judged: 0.1 s
MOMENT = SETTLE * FRAME  # the sound each loudness is measured in
STARTS = 0.6  # how likely a key must be to be starting,
SOUNDS = 0.45  # and to be sounding just after;
CLEARLY = 0.7  # this likely to be starting, and no overtone,
FAINT = 0.25  # it need only sound this much: a short or soft note
SURE = 0.8  # the same to be starting, where it may be an overtone or a note ringing on
OVERTONES = (12, 19, 24)  # semitones above a note: its 2nd, 3rd and 4th
TOGETHER = 3  # frames within which two starts are one press
RINGS = 0.3  # how likely a key is to be sounding, if it still rings,
BEFORE = (12, 8)  # so many frames before its start: nearer, the model already hears it
OVER_ROOM = 3  # a press is this many times as loud as the quietest moment heard
BOTTLE_US = 60_000  # a start this close to when a bottle sounds is the bottle
KEY_OVERTONES = (2, 3, 4)  # those a key has, which tell it from its bottle
SILENT_DB = -60.0  # an overtone this far under its note is none
OVER_DB = 10  # this much over what the bottle alone would sound, an overtone is a key's
CLEAR_DB = 10  # and over the sound around it
SAME_CENTS = 40  # frequencies this close are one
MIN_GAP_US = 80_000  # two starts of a key closer than this are one


def installed() -> bool:
    """Whether the optional extra "pitch" is, which runs the model."""
    return find_spec("onnxruntime") is not None


class BasicPitch:
    """The model: ``starts`` and ``sounds``, each (frames, 88 keys), for ``WINDOW`` samples."""

    def __init__(self) -> None:
        import onnxruntime  # the optional extra "pitch" (installed)

        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = 1  # beside a practice, which needs the processor too
        self._session = onnxruntime.InferenceSession(MODEL, options)
        self._input = self._session.get_inputs()[0].name

    def __call__(self, window: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        starts, sounds = self._session.run(
            ["StatefulPartitionedCall:2", "StatefulPartitionedCall:1"],
            {self._input: window.astype(np.float32)[None, :, None]},
        )
        return starts[0], sounds[0]


@dataclass
class BottleDelay:
    """How long after the time told each bottle is heard: the delay most of the last
    strikes agree on, from the starts heard at each one's pitch. None until enough do."""

    LONGEST_US = 600_000  # a page's playout, a slow network and a wireless speaker
    LAST = 12  # strikes it is judged by
    ENOUGH = 3  # strikes that agree
    _heard: dict[RobotSound, list[int]] = field(default_factory=dict)  # strike -> delays
    us: int | None = None

    def start_heard(self, t_us: int, pitch: int, strikes: Iterable[RobotSound]) -> None:
        """A start at ``t_us`` of ``pitch``: maybe one of the bottles of ``strikes``."""
        for s in strikes:
            if s.pitch == pitch and -BOTTLE_US <= t_us - s.t_us <= self.LONGEST_US:
                self._heard.setdefault(s, []).append(t_us - s.t_us)
        self._heard = dict(list(self._heard.items())[-self.LAST :])
        agreed = max(
            (self._near(d) for ds in self._heard.values() for d in ds), key=len, default=[]
        )
        if len(agreed) >= max(self.ENOUGH, len(self._heard) / 2):
            self.us = round(float(np.median(agreed)))

    def _near(self, delay_us: int) -> list[int]:
        """Each strike's delay nearest to ``delay_us``, of those near it."""
        nearest = [min(ds, key=lambda d: abs(d - delay_us)) for ds in self._heard.values()]
        return [d for d in nearest if abs(d - delay_us) <= BOTTLE_US / 2]

    def is_bottle(self, t_us: int, strike: RobotSound) -> bool:
        """Whether a start at ``t_us`` is ``strike``'s; until the delay is known, any that
        could be."""
        late = t_us - strike.t_us
        if self.us is None:
            return -BOTTLE_US <= late <= self.LONGEST_US
        return abs(late - self.us) <= BOTTLE_US


VIRTUAL = dict.fromkeys(KEY_OVERTONES, SILENT_DB)  # a page's bottle has none of a key's


@dataclass
class BottleTone:
    """The tone expected of each bottle: how loud each of ``KEY_OVERTONES`` is against its
    note (dB). ``known``: every bottle's, where the Hub knows how they sound; else it is
    learned, as the least heard at each bottle's strikes (a key only adds to it)."""

    known: dict[int, float] | None = None
    _least: dict[tuple[int, int], float] = field(default_factory=dict)  # (bottle, overtone)

    def left_over(self, pitch: int, levels: dict[int, float], enough: int = 1) -> bool:
        """Whether a sound with overtones of these ``levels`` is more than the bottle:
        ``enough`` of them are, or all there are."""
        over = 0
        for h, level in levels.items():
            expected = self.known[h] if self.known else self._least.get((pitch, h), level)
            over += level > expected + OVER_DB
            self._least[pitch, h] = max(SILENT_DB, min(expected, level))
        return over >= max(1, min(enough, len(levels)))


@dataclass
class BasicPitchListener:
    """Names every key pressed in the sound fed as it arrives (``feed``). A key that starts
    as a bottle of that pitch sounds (``robot_sounds``: when each was told to, ``delay``
    after which it is heard) is the bottle. Before its first sound, it hears that
    sound's first moment (``LEAD``) over and over: the model takes a room's noise, coming
    after nothing, for a key."""

    model: BasicPitch
    robot_sounds: list[RobotSound] = field(default_factory=list)
    delay: BottleDelay = field(default_factory=BottleDelay)
    tone: BottleTone = field(default_factory=lambda: BottleTone(VIRTUAL))
    waited: frozenset[int] = frozenset()  # the keys wait mode waits for: likely a press
    _audio: np.ndarray = field(default_factory=lambda: np.zeros(0, np.float32))
    _new: int = 0  # samples since the last look
    _first_us: int | None = None  # the time of the first sample
    _end_us: int = 0  # the time of the last sample
    _room: float = np.inf  # how loud the quietest moment heard was
    _last: dict[int, int] = field(default_factory=dict)  # key -> its last start

    def feed(self, samples: np.ndarray, t0_us: int) -> list[PlayedNote]:
        """Add mono samples that start at clock time ``t0_us``; the notes they complete."""
        if self._first_us is None:
            self._first_us = t0_us
        notes = []
        i = 0
        while i < samples.size:  # blocks that fill a look, with what the last one left
            block = samples[i : i + LONGEST_LOOK - self._new]
            i += block.size
            self._audio = np.concatenate([self._audio, block])[-WINDOW:]
            self._new += block.size
            self._room = min([self._room, *map(loudness, moments(self._audio, block.size))])
            self._end_us = t0_us + round(i / RATE * 1e6)
            if self._new >= HOP and self._audio.size > LEAD:
                notes += self._look(self._new)
                self._new = 0
        return notes

    def _look(self, new: int) -> list[PlayedNote]:
        """The keys that started in the ``new`` samples just settled."""
        if self._audio.size < WINDOW:
            room = np.resize(self._audio[:LEAD], WINDOW - self._audio.size)
            self._audio = np.concatenate([room, self._audio])
        starts, sounds = self.model(self._audio)
        last = WINDOW // FRAME - SETTLE
        notes = []
        for frame in range(last - new // FRAME - 1, last):  # one more: a look may begin late
            t_us = self._end_us - round((WINDOW - frame * FRAME) / RATE * 1e6)
            sounding = sounds[frame : frame + SETTLE].max(axis=0)
            for key in np.flatnonzero(started(starts, sounding, frame)):
                pitch = int(key) + LOWEST
                if not self._new_start(pitch, t_us) or not self._over_room(frame):
                    continue
                strikes = tuple(self.robot_sounds)  # the conductor adds to them meanwhile
                self.delay.start_heard(t_us, pitch, strikes)
                if any(s.pitch == pitch and self.delay.is_bottle(t_us, s) for s in strikes):
                    pressed = self._key_too(starts, frame, pitch)
                else:
                    pressed = not doubtful(starts, sounds, frame, key)
                if pressed:
                    self._last[pitch] = t_us
                    notes.append(PlayedNote(t_us, pitch, round(127 * float(sounding[key]))))
        return notes

    def _key_too(self, starts: np.ndarray, frame: int, pitch: int) -> bool:
        """Whether the piano's ``pitch`` was pressed as its own bottle sounded at ``frame``:
        an overtone that no other key pressed then has is over the bottle's own. (A key that
        is itself an overtone of the note is one only if the model is ``SURE``.) One is enough
        for a key waited for; for any other, which is less likely pressed, it takes two."""
        together = starts[frame - TOGETHER : frame + TOGETHER + 1].max(axis=0)
        sure = np.full(together.size, STARTS)
        sure[[pitch - LOWEST + o for o in OVERTONES if pitch - LOWEST + o < sure.size]] = SURE
        others = [k for k in np.flatnonzero(together >= sure) + LOWEST if k != pitch]
        overtones = [h for h in KEY_OVERTONES if not any(has(k, pitch, h) for k in others)]
        at, n = frame * FRAME, SETTLE * FRAME
        after = spectrum(self._audio[at : at + n])
        before = spectrum(self._audio[at - 3 * n // 2 : at - n // 2])
        levels = overtone_levels(after, before, pitch, overtones)
        return self.tone.left_over(pitch, levels, enough=1 if pitch in self.waited else 2)

    def _over_room(self, frame: int) -> bool:
        """Whether the sound from ``frame`` on is louder than the room alone."""
        at = frame * FRAME
        return loudness(self._audio[at : at + MOMENT]) > OVER_ROOM * self._room

    def _new_start(self, pitch: int, t_us: int) -> bool:
        """Whether a start of ``pitch`` at ``t_us`` is not one already named, nor where the
        sound began."""
        if t_us < self._first_us + DEAF / RATE * 1e6:
            return False
        return t_us - self._last.get(pitch, -MIN_GAP_US) >= MIN_GAP_US


def started(starts: np.ndarray, sounding: np.ndarray, frame: int) -> np.ndarray:
    """For each key, whether it starts at ``frame``, and sounds just after (``sounding``)."""
    start = starts[frame]
    first = (start >= STARTS) & (start == starts[frame - 1 : frame + 2].max(axis=0))
    clearly = (start >= CLEARLY) & ~overtone_of_another(starts, frame)
    return first & (sounding >= np.where(clearly, FAINT, SOUNDS))


def overtone_of_another(starts: np.ndarray, frame: int) -> np.ndarray:
    """For each key, whether it is an overtone of a key that starts with it at ``frame``."""
    together = starts[frame - TOGETHER : frame + TOGETHER + 1].max(axis=0) >= STARTS
    overtone = np.zeros(together.size, bool)
    for o in OVERTONES:
        overtone[o:] |= together[:-o]
    return overtone


def loudness(sound: np.ndarray) -> float:
    return float(np.std(sound))


def moments(audio: np.ndarray, new: int) -> Iterator[np.ndarray]:
    """Each whole ``MOMENT`` of ``audio`` that ends in its last ``new`` samples."""
    for end in range(max(MOMENT, audio.size - new + 1), audio.size + 1, FRAME):
        yield audio[end - MOMENT : end]


def doubtful(starts: np.ndarray, sounds: np.ndarray, frame: int, key: int) -> bool:
    """Whether ``key``'s start at ``frame`` is likely no press: the model is not ``SURE`` of
    it, and a note it is an overtone of starts with it, or it was still ringing."""
    if starts[frame, key] >= SURE:
        return False
    ringing = sounds[frame - BEFORE[0] : frame - BEFORE[1], key].max() > RINGS
    return bool(overtone_of_another(starts, frame)[key] or ringing)


def has(key: int, pitch: int, overtone: int) -> bool:
    """Whether ``key`` has an overtone where ``pitch`` has its ``overtone``."""
    times = overtone * 2 ** ((pitch - key) / 12)  # that frequency over the key's
    return round(times) >= 1 and abs(1200 * np.log2(times / round(times))) < SAME_CENTS


def spectrum(sound: np.ndarray) -> np.ndarray:
    return np.abs(np.fft.rfft(sound * np.hanning(sound.size), 4 * sound.size))


def overtone_levels(
    after: np.ndarray, before: np.ndarray, pitch: int, overtones: Iterable[int]
) -> dict[int, float]:
    """How loud each of ``overtones`` of ``pitch`` became, from the spectrum ``before`` to
    ``after``, against its note (dB): ``SILENT_DB`` where it is not clear of the sound around."""
    hz = np.arange(1, after.size) * RATE / 2 / (after.size - 1)
    cents = 1200 * np.log2(hz / midi_to_hz(pitch))

    def loud(spectrum: np.ndarray, at: float) -> float:
        return float(spectrum[1:][np.abs(cents - at) < SAME_CENTS].max())

    levels = {}
    for h in overtones:
        at = 1200 * np.log2(h)
        heard, around = loud(after, at), max(loud(after, at - 130), loud(after, at + 130))
        risen = (heard - loud(before, at)) / loud(after, 0)
        clear = heard > around * 10 ** (CLEAR_DB / 20)
        levels[h] = 20 * np.log10(max(risen, 10 ** (SILENT_DB / 20))) if clear else SILENT_DB
    return levels


class Source(Protocol):
    """A microphone's sound: the samples since the last read, and when the first was heard
    (duet.listener.rig_ears.RigSound)."""

    def read(self) -> tuple[np.ndarray, int | None]: ...


@dataclass
class BasicPitchKeys(KeyInput):
    """A microphone's sound heard by Basic Pitch, as key input for every mode. The model
    takes longer than the conductor can wait, so it hears in a thread of its own
    (``hearing``); behind, it judges more sound at each look, and answers later."""

    hears_wrong_notes: ClassVar[bool] = False  # another sound, more likely than a wrong key
    hears_ringing: ClassVar[bool] = True
    listener: BasicPitchListener
    source: Source
    timeout_s: float | None = None  # None: wait as long as it takes
    presses: Presses = field(default_factory=Presses)
    _heard: queue.SimpleQueue[PlayedNote] = field(default_factory=queue.SimpleQueue)
    _failed: Exception | None = None  # what ended the hearing, for the conductor's thread

    @property
    def played(self) -> list[PlayedNote]:
        return self.presses.played

    def hear(self) -> bool:
        """Hear what the microphone gave since the last time; whether it gave anything."""
        samples, t0_us = self.source.read()
        if samples.size:
            for note in self.listener.feed(samples, t0_us):
                self._heard.put(note)
        return samples.size > 0

    @contextmanager
    def hearing(self) -> Iterator[None]:
        """Hears, in its own thread, until the context ends."""
        over = threading.Event()

        def run() -> None:
            try:
                while not over.is_set():
                    if not self.hear():
                        over.wait(POLL_US / 1e6)
            except Exception as exc:  # raised where the practice is told (poll)
                self._failed = exc

        thread = threading.Thread(target=run, name="basic-pitch", daemon=True)
        thread.start()
        try:
            yield
        finally:
            over.set()
            thread.join()

    def poll(self, clock) -> list[PlayedNote]:
        if self._failed is not None:
            raise self._failed
        new = []
        while not self._heard.empty():
            new.append(self._heard.get())
        for note in new:
            self.presses.named(note)
        return new

    def next_event_us(self, clock) -> int:
        return clock.now_us() + POLL_US

    def robot_strike(self, t_us: int, pitch: int) -> None:
        self.listener.robot_sounds.append(RobotSound(t_us, pitch))

    def listen_for(self, pitches, since_us) -> None:
        self.listener.waited = frozenset(pitches)

    def wait_for(self, pitches, since_us, clock) -> int:
        """Wait mode: until every one of ``pitches`` was named, pressed at or after
        ``since_us``; when the last one was."""
        self.listen_for(pitches, since_us)

        def pressed() -> int | None:
            self.poll(clock)
            times = {n.pitch: n.t_us for n in reversed(self.played) if n.t_us >= since_us}
            return max(times[p] for p in pitches) if set(pitches) <= times.keys() else None

        return wait_until(pressed, clock, self.timeout_s, POLL_US)
