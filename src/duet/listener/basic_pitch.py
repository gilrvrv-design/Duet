"""Basic Pitch (Spotify's note model) as a listener: on trial beside ``MicListener`` and
``ExpectedNotes`` (docs/design/basic-pitch.md); no practice uses it yet.

The model gives, for each 12 ms of two seconds of sound, how likely each of the 88 keys is
to be starting and to be sounding. ``BasicPitchListener`` runs it on the last two seconds
as the sound arrives and names every key that starts, so it hears chords in every mode. Its
own mistakes, a note's overtone or its ringing on taken for another press, are left out by
how sure it is of them.

The model knows no bottles: those are left out by when each sounds. A page's virtual bottles
sound late, by the page's playout, the network and its speaker, so how late is learned from
the sound itself (``BottleDelay``).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from duet.listener.mic import RobotSound
from duet.music.pitch import HEARD_RANGE
from duet.record import PlayedNote

MODEL = Path(__file__).parent / "basic_pitch_model" / "nmp.onnx"
RATE = 22050  # samples a second
WINDOW = 43844  # samples the model takes: two seconds, less a frame
FRAME = 256  # samples a frame of its answer covers
LOWEST = 21  # the MIDI pitch of its first key
HOP = 5 * FRAME  # a new look this often: 58 ms
SETTLE = 9  # frames of sound after a start before it is judged: 0.1 s
STARTS = 0.6  # how likely a key must be to be starting,
SOUNDS = 0.45  # and to be sounding just after
SURE = 0.8  # the same to be starting, where it may be an overtone or a note ringing on
OVERTONES = (12, 19, 24)  # semitones above a note: its 2nd, 3rd and 4th
TOGETHER = 3  # frames within which two starts are one press
RINGS = 0.3  # how likely a key is to be sounding, if it still rings
BOTTLE_US = 60_000  # a start this close to when a bottle sounds is the bottle
MIN_GAP_US = 80_000  # two starts of a key closer than this are one


class BasicPitch:
    """The model: ``starts`` and ``sounds``, each (frames, 88 keys), for ``WINDOW`` samples."""

    def __init__(self) -> None:
        import onnxruntime  # the optional extra "pitch"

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


@dataclass
class BasicPitchListener:
    """Names every key pressed in the sound fed as it arrives (``feed``). A key that starts
    as a bottle of that pitch sounds (``robot_sounds``: when each was told to, ``delay``
    after which it is heard) is the bottle. It names nothing in its first two seconds: the
    model takes the room's noise, coming after nothing, for a key."""

    model: BasicPitch
    piano_range: tuple[int, int] = HEARD_RANGE
    robot_sounds: list[RobotSound] = field(default_factory=list)
    delay: BottleDelay = field(default_factory=BottleDelay)
    _audio: np.ndarray = field(default_factory=lambda: np.zeros(WINDOW, np.float32))
    _new: int = HOP - WINDOW  # samples since the last look; the first needs a whole window
    _end_us: int = 0  # the time of the last sample
    _last: dict[int, int] = field(default_factory=dict)  # key -> its last start

    def feed(self, samples: np.ndarray, t0_us: int) -> list[PlayedNote]:
        """Add mono samples that start at clock time ``t0_us``; the notes they complete."""
        notes = []
        for i in range(0, samples.size, FRAME):
            block = samples[i : i + FRAME]
            self._audio = np.concatenate([self._audio[block.size :], block])
            self._new += block.size
            self._end_us = t0_us + round((i + block.size) / RATE * 1e6)
            if self._new >= HOP:
                self._new -= HOP
                notes += self._look()
        return notes

    def _look(self) -> list[PlayedNote]:
        """The keys that started in the hop just settled."""
        starts, sounds = self.model(self._audio)
        last = WINDOW // FRAME - SETTLE
        notes = []
        for frame in range(last - HOP // FRAME - 1, last):  # one more: a look may begin late
            t_us = self._end_us - round((WINDOW - frame * FRAME) / RATE * 1e6)
            sounding = sounds[frame : frame + SETTLE].max(axis=0)
            for key in np.flatnonzero(started(starts, sounding, frame)):
                pitch = int(key) + LOWEST
                if not self._new_start(pitch, t_us):
                    continue
                self.delay.start_heard(t_us, pitch, self.robot_sounds)
                if self._is_bottle(pitch, t_us) or doubtful(starts, sounds, frame, key):
                    continue
                self._last[pitch] = t_us
                notes.append(PlayedNote(t_us, pitch, round(127 * float(sounding[key]))))
        return notes

    def _new_start(self, pitch: int, t_us: int) -> bool:
        """Whether a start of ``pitch`` at ``t_us`` is in the piano's range, and not one
        already named."""
        low, high = self.piano_range
        return low <= pitch <= high and t_us - self._last.get(pitch, -MIN_GAP_US) >= MIN_GAP_US

    def _is_bottle(self, pitch: int, t_us: int) -> bool:
        return any(s.pitch == pitch and self.delay.is_bottle(t_us, s) for s in self.robot_sounds)


def started(starts: np.ndarray, sounding: np.ndarray, frame: int) -> np.ndarray:
    """For each key, whether it starts at ``frame``, and sounds just after (``sounding``)."""
    around = starts[frame - 1 : frame + 2].max(axis=0)
    return (starts[frame] >= STARTS) & (starts[frame] == around) & (sounding >= SOUNDS)


def doubtful(starts: np.ndarray, sounds: np.ndarray, frame: int, key: int) -> bool:
    """Whether ``key``'s start at ``frame`` is likely no press: the model is not ``SURE`` of
    it, and a note it is an overtone of starts with it, or it was still ringing."""
    if starts[frame, key] >= SURE:
        return False
    together = starts[frame - TOGETHER : frame + TOGETHER + 1]
    overtone = any(together[:, key - o].max() >= STARTS for o in OVERTONES if key >= o)
    return overtone or sounds[frame - 4 : frame - 1, key].max() > RINGS
