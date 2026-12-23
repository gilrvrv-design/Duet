"""Recordings for checking how the Hub hears a real keyboard (the Microphone page's Record
step): a fixed script played on the rig's piano, each key lit in turn, then chords, then
the room alone; with bottles, the page also sounds virtual bottles through the computer's
speaker at set moments. A recording keeps the rig microphone's sound and its labels: when
each step was lit and each bottle sounded, on the sound's own timeline.

The script is defined once, here: the page plays it (given to it as data, ``script_view``)
and ``duet hearing-check`` reads the same steps (duet.listener.hearing_check).
"""

from __future__ import annotations

import io
import json
import wave
import zipfile
from dataclasses import dataclass, field

import numpy as np

from duet.listener.keyboard import KeyboardSound
from duet.music.pitch import HEARD_RANGE

KEY_MS = 2000  # each key is lit this long: time to see it and play it once
CHORD_MS = 3000  # a chord is lit longer: its keys found together
GAP_MS = 500  # dark between one step and the next
SILENCE_MS = 4000  # the room alone: its noise, with no key played
PRESS_MS = 600  # about when a person plays a key after it lights
BETWEEN_MS = KEY_MS + GAP_MS // 2  # in the dark after a key, before the next lights
SCHEMA = "duet-hearing-recording/1"
LABELS, SOUND = "labels.json", "sound.wav"  # the files in a recording's zip


class RecordingError(ValueError):
    """Not a recording of the script, as the Record step downloads it."""


@dataclass(frozen=True)
class BottleCue:
    """A bottle the page sounds during a step, only in a recording with bottles: its
    pitch, when (ms from the step's start) and the case it tries, in words."""

    pitch: int
    at_ms: int
    case: str


@dataclass(frozen=True)
class Step:
    """One step of the script: the keys lit (none: the room alone) and for how long, and
    the bottles sounded during it, with bottles."""

    pitches: tuple[int, ...]
    ms: int
    bottles: tuple[BottleCue, ...] = ()

    @property
    def kind(self) -> str:
        """ "key", "chord" or "silence"."""
        return {0: "silence", 1: "key"}.get(len(self.pitches), "chord")


def _cue(pitch: int, at_ms: int, case: str) -> tuple[BottleCue, ...]:
    return (BottleCue(pitch, at_ms, case),)


# The bottles' notes are C5-C6: a key an octave below one, a key on one's note, and keys
# far from them, each with a bottle between keys or at about the moment it is played.
KEY_CUES = {
    48: _cue(79, BETWEEN_MS, "between keys"),
    52: _cue(81, PRESS_MS, "as the key is played"),
    55: _cue(84, PRESS_MS, "as the key is played"),
    57: _cue(81, PRESS_MS, "two octaves above the key"),
    60: _cue(72, PRESS_MS, "an octave above the key"),
    62: _cue(74, PRESS_MS, "an octave above the key"),
    64: _cue(77, BETWEEN_MS, "between keys"),
    67: _cue(79, PRESS_MS, "an octave above the key"),
    71: _cue(83, PRESS_MS, "an octave above the key"),
    72: _cue(72, PRESS_MS, "on the key's note"),
    76: _cue(76, PRESS_MS, "on the key's note"),
    79: _cue(79, PRESS_MS, "on the key's note"),
}
CHORDS = (
    ((48, 52, 55), ()),
    ((57, 60), _cue(72, PRESS_MS, "with a chord, an octave above its note")),
    ((60, 64, 67), _cue(76, PRESS_MS + 400, "during a chord")),
    ((60, 72), ()),
    ((64, 67), _cue(84, PRESS_MS, "with a chord")),
    ((65, 69, 72), ()),
)


def _script() -> tuple[Step, ...]:
    keys = tuple(
        Step((p,), KEY_MS, KEY_CUES.get(p, ())) for p in range(HEARD_RANGE[0], HEARD_RANGE[1] + 1)
    )
    chords = tuple(Step(pitches, CHORD_MS, cues) for pitches, cues in CHORDS)
    return (*keys, *chords, Step((), SILENCE_MS))


# Every key a microphone names, lowest first; the chords; the room. The page plays the
# steps whose keys are all on the rig's piano.
SCRIPT = _script()


def script_view() -> dict:
    """The script as the page plays it: each step's keys, how long it is lit, its
    bottles, and the dark between steps (ms)."""
    return {
        "gap_ms": GAP_MS,
        "steps": [
            {
                "pitches": list(s.pitches),
                "ms": s.ms,
                "bottles": [{"pitch": b.pitch, "at_ms": b.at_ms} for b in s.bottles],
            }
            for s in SCRIPT
        ],
    }


@dataclass(frozen=True)
class Played:
    """A step as it was played: its index in the script, its keys, and when it was lit
    until the next step was (s from the sound's start): the window its keys are played in."""

    step: int
    pitches: tuple[int, ...]
    from_s: float
    to_s: float


@dataclass(frozen=True)
class Struck:
    """A bottle the page sounded: its pitch, when the Hub heard of it (s from the sound's
    start), and the step lit then (None: before the first)."""

    pitch: int
    at_s: float
    step: int | None


@dataclass(frozen=True)
class Recording:
    """A recording of the script: the rig microphone's sound (16-bit, at its rate) and its
    labels, as a zip keeps them (``to_zip``, ``from_zip``)."""

    rate: int
    sound: np.ndarray  # int16
    with_bottles: bool
    played: tuple[Played, ...]
    bottles: tuple[Struck, ...]
    device_id: str
    robot: str  # the robot profile whose bottles sounded: their partials
    keyboard: KeyboardSound | None = None  # the keyboard's sound as learned, if it was
    commit: str | None = None  # the Hub's

    @property
    def seconds(self) -> float:
        return self.sound.size / self.rate

    def labels(self) -> dict:
        """What was played and when, as ``labels.json`` keeps it."""
        return {
            "schema": SCHEMA,
            "with_bottles": self.with_bottles,
            "rate": self.rate,
            "seconds": self.seconds,
            "device_id": self.device_id,
            "robot": self.robot,
            "keyboard": None if self.keyboard is None else self.keyboard.to_dict(),
            "commit": self.commit,
            "played": [
                {"step": p.step, "kind": SCRIPT[p.step].kind, "pitches": list(p.pitches),
                 "from_s": p.from_s, "to_s": p.to_s}
                for p in self.played
            ],
            "bottles": [{"pitch": b.pitch, "at_s": b.at_s, "step": b.step} for b in self.bottles],
        }  # fmt: skip

    def to_zip(self) -> bytes:
        """The recording as one zip: ``sound.wav`` and ``labels.json``."""
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr(SOUND, wav_bytes(self.sound, self.rate))
            z.writestr(LABELS, json.dumps(self.labels(), indent=1))
        return out.getvalue()

    @classmethod
    def from_zip(cls, data: bytes) -> Recording:
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                labels = json.loads(z.read(LABELS))
                sound, rate = read_wav(z.read(SOUND))
        except (zipfile.BadZipFile, KeyError) as exc:
            raise RecordingError(f"not a recording of the script: {exc}") from None
        if labels.get("schema") != SCHEMA:
            raise RecordingError(f"not a recording of the script (schema {labels.get('schema')!r})")
        keyboard = labels["keyboard"]
        return cls(
            rate=rate,
            sound=sound,
            with_bottles=labels["with_bottles"],
            played=tuple(
                Played(p["step"], tuple(p["pitches"]), p["from_s"], p["to_s"])
                for p in labels["played"]
            ),
            bottles=tuple(Struck(b["pitch"], b["at_s"], b["step"]) for b in labels["bottles"]),
            device_id=labels["device_id"],
            robot=labels["robot"],
            keyboard=None if keyboard is None else KeyboardSound.from_dict(keyboard),
            commit=labels["commit"],
        )


def wav_bytes(sound: np.ndarray, rate: int) -> bytes:
    """16-bit mono samples as a WAV file."""
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(sound.astype("<i2").tobytes())
    return out.getvalue()


def read_wav(data: bytes) -> tuple[np.ndarray, int]:
    """A 16-bit mono WAV file's samples, and its rate."""
    with wave.open(io.BytesIO(data)) as w:
        if (w.getnchannels(), w.getsampwidth()) != (1, 2):
            raise RecordingError("a recording's sound is 16-bit mono")
        return np.frombuffer(w.readframes(w.getnframes()), "<i2").copy(), w.getframerate()


@dataclass
class Tape:
    """A recording as it is made: the sound as it comes (on the Hub's clock), at most
    ``max_s`` of it, and when each step lit and each bottle sounded (``lit``,
    ``struck``); ``recording`` gives it, on the sound's timeline."""

    rate: int
    max_s: float
    _blocks: list[np.ndarray] = field(default_factory=list)
    _samples: int = 0
    _t0_us: int | None = None  # the first sample's time
    _lit: list[tuple[int, int]] = field(default_factory=list)  # (step, hub_us)
    _struck: list[tuple[int, int, int | None]] = field(default_factory=list)  # (pitch, us, step)

    @property
    def full(self) -> bool:
        return self._samples >= self._room

    @property
    def _room(self) -> int:
        return round(self.max_s * self.rate)

    def add(self, samples: np.ndarray, t0_us: int | None) -> None:
        """Samples (floats, as the rig's sound gives them) heard from ``t0_us`` on (None:
        none heard). After a break, the sound lost is kept as silence: every sample stays
        at its time."""
        if t0_us is None:
            return
        if self._t0_us is None:
            self._t0_us = t0_us
        lost = round((t0_us - self._t0_us) * self.rate / 1e6) - self._samples
        if lost > 0:
            self._keep(np.zeros(lost, np.int16))
        self._keep(np.round(np.clip(samples, -1, 32767 / 32768) * 32768).astype(np.int16))

    def _keep(self, block: np.ndarray) -> None:
        block = block[: self._room - self._samples]
        self._blocks.append(block)
        self._samples += block.size

    def lit(self, step: int, hub_us: int) -> None:
        """The step ``step`` lit at ``hub_us``."""
        self._lit.append((step, hub_us))

    def struck(self, pitch: int, hub_us: int) -> None:
        """A bottle on ``pitch`` sounded at ``hub_us``, during the step lit last."""
        self._struck.append((pitch, hub_us, self._lit[-1][0] if self._lit else None))

    def recording(
        self,
        *,
        with_bottles: bool,
        device_id: str,
        robot: str,
        keyboard: KeyboardSound | None,
        commit: str | None,
    ) -> Recording:
        """What was recorded, each time on the sound's timeline."""
        sound = np.concatenate([np.zeros(0, np.int16), *self._blocks])
        t0 = self._t0_us or 0

        def at_s(hub_us: int) -> float:
            return round((hub_us - t0) / 1e6, 6)

        # each step until the next lit, the last until the sound's end (if one was lit)
        ends = [at_s(us) for _, us in self._lit[1:]] + [sound.size / self.rate]
        played = tuple(
            Played(step, SCRIPT[step].pitches, at_s(us), end)
            for (step, us), end in zip(self._lit, ends, strict=False)
        )
        bottles = tuple(Struck(p, at_s(us), step) for p, us, step in self._struck)
        return Recording(
            self.rate, sound, with_bottles, played, bottles, device_id, robot, keyboard, commit
        )
