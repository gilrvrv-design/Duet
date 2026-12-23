"""Basic Pitch (Spotify's note model) as a listener: on trial beside ``MicListener`` and
``ExpectedNotes`` (docs/design/basic-pitch.md); no practice uses it yet.

The model gives, for each 12 ms of two seconds of sound, how likely each of the 88 keys is
to be starting and to be sounding. ``BasicPitchListener`` runs it on the last two seconds
as the sound arrives and names every key that starts, so it hears chords in every mode. The
model knows no bottles: those are left out by when each was struck, as ``MicListener`` does.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from duet.instruments.profile import RobotProfile
from duet.listener.expected import struck_on
from duet.listener.mic import ROBOT_WINDOW_US, RobotSound
from duet.music.pitch import HEARD_RANGE
from duet.record import PlayedNote

MODEL = Path(__file__).parent / "basic_pitch_model" / "nmp.onnx"
RATE = 22050  # samples a second
WINDOW = 43844  # samples the model takes: two seconds, less a frame
FRAME = 256  # samples a frame of its answer covers
LOWEST = 21  # the MIDI pitch of its first key
HOP = 5 * FRAME  # a new look this often: 58 ms
SETTLE = 9  # frames of sound after a start before it is judged: 0.1 s
STARTS = 0.5  # how likely a key must be to be starting, and to be sounding just after:
SOUNDS = 0.3  # Basic Pitch's own defaults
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
class BasicPitchListener:
    """Names every key pressed in the sound fed as it arrives (``feed``). With ``robot``,
    a key a bottle struck at that moment sounds like (``robot_sounds``) is the bottle. It
    names nothing in its first two seconds: the model takes the room's noise, coming after
    nothing, for a key."""

    model: BasicPitch
    robot: RobotProfile | None = None
    piano_range: tuple[int, int] = HEARD_RANGE
    robot_sounds: list[RobotSound] = field(default_factory=list)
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
            around = starts[frame - 1 : frame + 2].max(axis=0)
            sounding = sounds[frame : frame + SETTLE].max(axis=0)
            here = (starts[frame] >= STARTS) & (starts[frame] == around) & (sounding >= SOUNDS)
            for pitch in np.flatnonzero(here) + LOWEST:
                if self._pressed(int(pitch), t_us):
                    self._last[int(pitch)] = t_us
                    loud = float(sounding[pitch - LOWEST])
                    notes.append(PlayedNote(t_us, int(pitch), round(127 * loud)))
        return notes

    def _pressed(self, pitch: int, t_us: int) -> bool:
        """Whether a start of ``pitch`` at ``t_us`` is a new press by the pianist."""
        low, high = self.piano_range
        if not low <= pitch <= high or t_us - self._last.get(pitch, -MIN_GAP_US) < MIN_GAP_US:
            return False
        near = [
            (s.t_us, s.pitch) for s in self.robot_sounds if abs(s.t_us - t_us) <= ROBOT_WINDOW_US
        ]
        return not struck_on(self.robot, near, pitch, t_us, t_us, overtones=1)
