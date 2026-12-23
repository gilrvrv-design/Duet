"""A keyboard's own sound: how each of its keys sounds through the microphone, learned
from one press of it, so that a key that sounds unlike a typical piano's is still heard.

The listeners judge a note alone by four measures (``Ratios``) against a typical piano's
bar (duet.listener.expected's ``TYPICAL``). A small keyboard's speaker can play a low key
thinly: its third overtone so weak that the key passes for the octave above. Learned, a
key's bar is half of what it measured (``MARGIN``), never higher than a typical piano's,
and never lower than ``FLOOR``, which still tells a key from its neighbouring semitones
and from the octave above (whose odd overtones are next to nothing). An unlearned key
keeps a typical piano's bar.

Kept per rig, by the device id of the board whose microphone heard it (``Keyboards``).
It applies where the Hub hears the pianist (always for a board that dialed in); the
board's own ears (firmware duet_hearing) do not use it yet.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, astuple, dataclass, field
from statistics import median
from typing import Protocol

import numpy as np

from duet.listener.expected import CHORD_SHARE, HOP_S, TYPICAL, ExpectedNotes, Ratios

MARGIN = 0.5  # a learned key's bar: this share of what it measured
# The lowest bar a learned key gets. A neighbouring semitone puts its power beside the
# key's (match well under 1), the octave above has almost no odd overtones (odd near 0),
# and another note leaves the key's frequencies nearly empty (share near 0).
FLOOR = Ratios(match=1.5, octave=3.0, odd=0.02, share=CHORD_SHARE)
MEASURED_FRAMES = 4  # the looks at the sound after a press that it is learned from
MOST = 1e6  # a measure past this (nothing beside the key at all) is kept as this


@dataclass(frozen=True)
class KeySound:
    """How one key sounded when it was learned: its four measures (``Ratios``)."""

    measured: Ratios

    @property
    def bar(self) -> Ratios:
        """What the key must clear to be heard: ``MARGIN`` of what it measured, between
        ``FLOOR`` and a typical piano's bar."""
        return Ratios(
            *(
                min(typical, max(floor, MARGIN * measured))
                for typical, floor, measured in zip(
                    astuple(TYPICAL), astuple(FLOOR), astuple(self.measured), strict=True
                )
            )
        )

    @property
    def typical(self) -> bool:
        """Whether a typical piano's bar hears it too: the key sounds as a piano's does."""
        return all(m > t for m, t in zip(astuple(self.measured), astuple(TYPICAL), strict=True))


@dataclass(frozen=True)
class KeyboardSound:
    """The sound of a keyboard's learned keys, by MIDI pitch."""

    keys: Mapping[int, KeySound] = field(default_factory=dict)

    def bar(self, pitch: int) -> Ratios:
        """What ``pitch`` alone must clear: its learned bar, else a typical piano's."""
        key = self.keys.get(pitch)
        return TYPICAL if key is None else key.bar

    def knows(self, pitch: int) -> bool:
        """Whether ``pitch``'s own sound was learned."""
        return pitch in self.keys

    def with_key(self, pitch: int, key: KeySound) -> KeyboardSound:
        """The same keyboard with ``pitch`` learned (again) as ``key``."""
        return KeyboardSound({**self.keys, pitch: key})

    def to_dict(self) -> dict:
        return {"keys": {str(p): asdict(k.measured) for p, k in sorted(self.keys.items())}}

    @classmethod
    def from_dict(cls, data: dict) -> KeyboardSound:
        return cls({int(p): KeySound(Ratios(**m)) for p, m in data["keys"].items()})


class Keyboards(Protocol):
    """The keyboards learned so far, each by the device id of the board whose microphone
    hears it."""

    def sound(self, device_id: str) -> KeyboardSound | None:
        """The keyboard ``device_id`` hears, as learned so far; None: nothing learned."""

    def learned(self, device_id: str, pitch: int, key: KeySound) -> None:
        """Keep ``key`` as how ``pitch`` sounds on the keyboard ``device_id`` hears."""

    def forget(self, device_id: str) -> None:
        """Forget all that was learned of the keyboard ``device_id`` hears."""


@dataclass
class MemoryKeyboards:
    """Keyboards kept while the program runs."""

    kept: dict[str, KeyboardSound] = field(default_factory=dict)

    def sound(self, device_id: str) -> KeyboardSound | None:
        return self.kept.get(device_id)

    def learned(self, device_id: str, pitch: int, key: KeySound) -> None:
        self.kept[device_id] = self.kept.get(device_id, KeyboardSound()).with_key(pitch, key)

    def forget(self, device_id: str) -> None:
        del self.kept[device_id]


class _Lenient(ExpectedNotes):
    """Wait mode's ears with every key's bar at ``FLOOR``: they hear a press of a key
    that sounds unlike a typical piano's, and still not another key's."""

    def _bar(self, pitch: int) -> Ratios:
        return FLOOR

    def looks_since(self, t_us: int) -> list[tuple[np.ndarray, float]]:
        """The looks at the sound (each windowed frame and its energy) from the one in
        which a press at ``t_us`` was found."""
        attack_end_us = t_us + round(HOP_S * 1e6)
        return [(frame, energy) for frame, energy, _, end_us in self._history
                if end_us >= attack_end_us]  # fmt: skip


@dataclass
class KeyLearner:
    """Learns how ``pitch`` sounds from audio fed as it arrives (``feed``): from the
    first press of it, in the looks at the sound just after its attack."""

    sr: int
    pitch: int

    def __post_init__(self) -> None:
        self._ears = _Lenient(self.sr)
        self._ears.expect([self.pitch], 0)

    def feed(self, samples: np.ndarray, t0_us: int | None) -> KeySound | None:
        """Add mono samples that start at clock time ``t0_us`` (None: just after the last
        ones); how the key sounds, once it was pressed and enough was heard after."""
        self._ears.feed(samples, t0_us)
        pressed_us = self._ears.heard.get(self.pitch)
        if pressed_us is None:
            return None
        looks = self._ears.looks_since(pressed_us)[:MEASURED_FRAMES]
        if len(looks) < MEASURED_FRAMES:
            return None
        each = [self._measured(frame, energy) for frame, energy in looks]
        return KeySound(Ratios(*(median(m) for m in zip(*each, strict=True))))

    def _measured(self, frame: np.ndarray, energy: float) -> tuple[float, ...]:
        """The four measures (``Ratios``) of the key in one look at the sound."""
        on, side, low, odd, even = self._ears._features(frame, self.pitch, ())
        return tuple(min(MOST, a / max(b, 1e-12)) for a, b in
                     ((on, side), (on, low), (odd, even), (on, energy)))  # fmt: skip
