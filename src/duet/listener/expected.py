"""Hearing the notes the pianist is expected to play (wait mode, spec §5.6 FR-H1).

In wait mode the conductor knows which notes it waits for, so the question is not
"which note is this?" but "was it this note?", which is far more reliable, and works for
chords. The method is KeyGlow's (github.com/gilrvrv-design/KeyGlow, firmware/KeyGlow_mic/
mic.h), tested there on recordings of a grand piano: every 64 ms, the last 128 ms of sound
is checked for each expected note. A note counts as played when

1. its frequency and overtones are much louder than the neighbouring semitones' (so D
   does not count as C#),
2. it is not the same note in another octave: the octave below would add energy at 0.5,
   1.5 and 2.5 times its frequency, and the octave above has only its even overtones,
3. it just got louder: a fresh press, so the previous note fading does not count,
4. the sound is clearly louder than the room.

In a chord, each note is judged only on the overtones no other expected note makes. A
note an octave, an octave and a fifth or two octaves above another hides in its
overtones: those overtones must then be clearly louder than the lower note makes them
alone, which is learned from this piano each time the lower note is heard alone (until
then, careful defaults: it waits rather than moving on early).

For Duet, two more rules: the bottles ring in the piano's range, so a note whose overtones
a bottle's sound shares does not count when that bottle was just struck; and a bottle
still ringing is no evidence of a neighbouring semitone (rule 1) or of the octave below
(rule 2), so a bottle a semitone from one of the note's overtones, or a fifth above the
note, does not hide it.

One look of 128 ms suits the middle of the keyboard (``MIDDLE``), where KeyGlow tested
it. Outside it each key has a look of its own length (``look_s``): a low key a longer one,
since its neighbouring semitones are too close to tell apart in 128 ms, and a high key a
shorter one, since a piano's high strings are tuned sharp, further than a long look
allows.

A note alone is judged against a typical piano's bar (``TYPICAL``), or, for a key whose
own sound was learned (``keyboard``, duet.listener.keyboard), against a bar set by how
that key really sounds.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from functools import cache
from typing import TYPE_CHECKING

import numpy as np

from duet.instruments.profile import RobotProfile
from duet.music.pitch import PIANO_RANGE, midi_to_hz

if TYPE_CHECKING:
    from duet.listener.keyboard import KeyboardSound

FRAME_S = 0.128  # each look at the sound
HOP_S = 0.064  # a new look this often
MATCH_RATIO = 2.5  # the note against the neighbouring semitones
OCTAVE_RATIO = 10.0  # the note against what the octave below would add
ODD_RATIO = 0.1  # odd overtones against even ones (else it is the octave above)
ATTACK_RATIO = 1.5  # how much louder a note must get to count as a fresh press
MIN_SHARE = 0.06  # the note's share of all the sound
CHORD_SHARE = 0.02  # the same, for one note of a chord
HIDDEN_VS_LEARNED = 2.0  # a hidden note's overtones against the lower note alone
HIDDEN_DEFAULT = {2: 3.5, 3: 0.6, 4: 0.25}  # before the lower note was heard alone
HIDDEN_FRAMES = 6  # a hidden note is judged in the first frames after the press
SENSITIVITY = 4.0  # the sound against the room's noise
SEMITONE = 2 ** (1 / 12)
BOTTLE_WINDOW_US = 80_000  # a rise this close to a strike may be the bottle
HISTORY_S = 0.5  # looks kept, to judge a press that came just before the wait began
PLAYED_FRAMES = 8  # a press is judged in the frames (~0.5 s) after it
REANCHOR_US = 20_000  # audio that starts this far from where it should: some was lost
SHARED_CENTS = 0.012  # overtones this close (as a fraction) are the same frequency
SAME_HZ = 0.03  # a bottle's partial this close (as a fraction) to a frequency is on it
LOWEST = PIANO_RANGE[0]  # the key with the longest look
MIDDLE = (48, 84)  # C3..C6: the keys a look of FRAME_S suits
STRETCH = 2 ** (30 / 1200) - 1  # a piano's top strings are tuned up to 30 cents sharp


def look_s(pitch: int) -> float:
    """How long a look at the sound judges ``pitch`` (s). Below the middle, as many of
    the key's waves as the middle's lowest key gets, which tells it from its neighbouring
    semitones; above it, short enough to take a string tuned ``STRETCH`` sharp for its
    key (a look of T seconds takes frequencies 1/T Hz around the one asked for)."""
    if pitch < MIDDLE[0]:
        return FRAME_S * midi_to_hz(MIDDLE[0]) / midi_to_hz(pitch)
    if pitch > MIDDLE[1]:
        return min(FRAME_S, 1 / (STRETCH * midi_to_hz(pitch)))
    return FRAME_S


@cache
def _window(n: int) -> tuple[np.ndarray, float, np.ndarray]:
    """A look of ``n`` samples: its window, the window's sum and the samples' numbers."""
    window = np.hanning(n)
    return window, float(window.sum()), np.arange(n)


class Sound:
    """The newest sound, as long as the longest look: each look at it is its last
    samples, as many as the look is long."""

    def __init__(self, raw: np.ndarray) -> None:
        self._raw = raw
        self._looks: dict[int, tuple[np.ndarray, float]] = {}

    def look(self, n: int) -> tuple[np.ndarray, float]:
        """The last ``n`` samples (fewer, where no more were heard yet), windowed, and
        their energy."""
        if n not in self._looks:
            raw = self._raw[-n:]
            centred = raw - raw.mean()
            self._looks[n] = centred * _window(raw.size)[0], float(np.mean(centred**2))
        return self._looks[n]


@dataclass(frozen=True)
class Ratios:
    """The four measures a note alone is judged by: its power against its neighbouring
    semitones' (``match``, rule 1), against what the octave below would add
    (``octave``, rule 2), its odd overtones against its even ones (``odd``: else it is
    the octave above, rule 2), and its share of all the sound (``share``)."""

    match: float
    octave: float
    odd: float
    share: float


TYPICAL = Ratios(MATCH_RATIO, OCTAVE_RATIO, ODD_RATIO, MIN_SHARE)  # a typical piano's bar


def bottle_partials(robot: RobotProfile, pitch: int) -> list[float]:
    """The frequencies a bottle tuned to ``pitch`` sounds."""
    index = robot.bottle_index(pitch)
    hz = robot.notes[index].hz if index is not None else midi_to_hz(pitch)
    return [hz * r for r in robot.sound.partials]


def struck_on(
    robot: RobotProfile | None, strikes, pitch: int, from_us: int, to_us: int, overtones: int = 3
) -> bool:
    """Whether a bottle struck from ``from_us`` to ``to_us`` (give or take a moment), from
    ``strikes`` (t_us, pitch) pairs, could be what sounds at ``pitch``: one whose sound
    shares its frequency or its first ``overtones`` (1: the frequency alone)."""
    if robot is None:
        return False
    f = midi_to_hz(pitch)
    return any(
        abs(p - f * h) < SAME_HZ * f * h
        for struck_us, bottle_pitch in strikes
        if from_us - BOTTLE_WINDOW_US <= struck_us <= to_us + BOTTLE_WINDOW_US
        for p in bottle_partials(robot, bottle_pitch)
        for h in range(1, overtones + 1)
    )


def ringing(robot: RobotProfile | None, strikes, t_us: int) -> list[float]:
    """The frequencies of the bottles still ringing at ``t_us``, from ``strikes``
    (t_us, pitch) pairs."""
    if robot is None:
        return []
    ring_us = robot.sound.decay_ms * 1000
    return [
        hz
        for struck_us, pitch in strikes
        if struck_us <= t_us <= struck_us + ring_us
        for hz in bottle_partials(robot, pitch)
    ]


@dataclass
class ExpectedNotes:
    """Listens for the notes in ``expect`` (call it again for the next notes) in audio
    fed as it arrives (``feed``); ``heard`` holds each expected note heard, and when."""

    sr: int
    robot: RobotProfile | None = None
    sensitivity: float = SENSITIVITY
    keyboard: KeyboardSound | None = None  # its keys' own sound, where learned
    heard: dict[int, int] = field(default_factory=dict)  # pitch -> when pressed (us)
    _targets: tuple[int, ...] = ()
    _since_us: int = 0  # presses before this are not the ones waited for
    _strikes: list[tuple[int, int]] = field(default_factory=list)  # (t_us, bottle pitch)
    _audio: np.ndarray = field(default_factory=lambda: np.zeros(0, np.float32))
    _t0_us: int = 0  # the time of _audio[0]
    _floor: float = 0.0
    _past: np.ndarray = field(default_factory=lambda: np.zeros(0, np.float32))  # before _audio
    _history: deque = field(default_factory=deque)  # (sound, energy, loud, end_us)
    _attack: dict[int, int] = field(default_factory=dict)  # pitch -> frames since its press
    _learned: dict[tuple[int, int], float] = field(default_factory=dict)  # (pitch, m)
    _learning: tuple[int, int] | None = None  # (pitch, frames left)

    def __post_init__(self) -> None:
        self._n = self.frame = round(FRAME_S * self.sr)  # samples in one look
        self._hop = round(HOP_S * self.sr)

    def look(self, pitch: int) -> int:
        """The samples in a look that judges ``pitch``."""
        return round(look_s(pitch) * self.sr)

    def _cut(self, sound: Sound, pitch: int) -> tuple[np.ndarray, float]:
        """``pitch``'s look at ``sound``, and its energy."""
        return sound.look(self.look(pitch))

    # what to listen for ---------------------------------------------------------------
    def expect(self, pitches, since_us: int) -> None:
        """Listen for these notes, pressed at ``since_us`` or later: what was heard in the
        last moments is judged again, so a press just before the wait began counts, and
        one before ``since_us`` (the previous note, still sounding) does not."""
        self._targets = tuple(sorted(set(pitches)))
        self._since_us = since_us
        self.heard = {}
        self._attack = {}
        looks = list(self._history)
        for prev, look in zip([None, *looks], looks, strict=False):
            sound, _, loud, end_us = look
            if prev is not None:
                self._judge_all(sound, loud, end_us, prev)

    def bottle_struck(self, t_us: int, pitch: int) -> None:
        self._strikes.append((t_us, pitch))

    @property
    def all_heard(self) -> bool:
        return bool(self._targets) and set(self._targets) <= set(self.heard)

    # the sound ------------------------------------------------------------------------
    def feed(self, samples: np.ndarray, t0_us: int | None) -> None:
        """Add mono samples that start at clock time ``t0_us`` (None: just after the last
        ones), and look at every frame they complete."""
        expected_us = self._t0_us + round(self._audio.size / self.sr * 1e6)
        if t0_us is not None and (self._audio.size == 0 or abs(t0_us - expected_us) > REANCHOR_US):
            # the first audio, or audio after some was lost: what is kept is dropped, so
            # its time stays right
            self._audio, self._t0_us = np.zeros(0, np.float32), t0_us
            self._past = np.zeros(0, np.float32)
        self._audio = np.concatenate([self._audio, samples.astype(np.float32)])
        longest = self.look(LOWEST)
        while self._audio.size >= self._n:
            newest = np.concatenate([self._past, self._audio[: self._n]])[-longest:]
            self._frame(Sound(newest), self._t0_us + round(self._n / self.sr * 1e6))
            self._past = np.concatenate([self._past, self._audio[: self._hop]])[-longest:]
            self._audio = self._audio[self._hop :]
            self._t0_us += round(self._hop / self.sr * 1e6)

    def _frame(self, sound: Sound, end_us: int) -> None:
        energy = sound.look(self._n)[1]
        self._floor = energy if self._floor <= 0 else min(energy, self._floor)
        if energy > self._floor:
            self._floor += (energy - self._floor) * 0.002  # the room: down fast, up slowly
        loud = energy > self.sensitivity * max(self._floor, 1e-9)
        prev = self._history[-1] if self._history else None
        self._learn(sound, energy, prev)
        if prev is not None:
            self._judge_all(sound, loud, end_us, prev)
        self._history.append((sound, energy, loud, end_us))
        while self._history and self._history[0][3] < end_us - HISTORY_S * 1e6:
            self._history.popleft()
        self._strikes = [s for s in self._strikes if s[0] > end_us - 1_000_000]

    def _judge_all(self, sound: Sound, loud: bool, end_us: int, prev) -> None:
        rings = ringing(self.robot, self._strikes, end_us)
        for pitch in self._targets:
            if pitch not in self.heard:
                self._judge(pitch, sound, loud, end_us, prev, rings)

    def _judge(self, pitch: int, sound: Sound, loud, end_us: int, prev, rings) -> None:
        strength, ok, hidden = self._evidence(sound, pitch, rings)
        before = self._evidence(prev[0], pitch, rings)[0]
        pressed_us = end_us - round(HOP_S * 1e6)  # the press came within the newest hop
        if pressed_us < self._since_us:
            return  # before the wait: the note before, still sounding
        # a look longer than a frame fills with the note over this many hops more: it
        # grows louder at each, which is one press, and it is full that much later
        fills = max(0, self.look(pitch) - self._n) // self._hop
        filling = self._attack.get(pitch, fills) < fills
        if loud and strength > ATTACK_RATIO * before and not filling:
            self._attack[pitch] = 0  # a fresh press
        elif pitch in self._attack:
            self._attack[pitch] += 1
        since = self._attack.get(pitch)
        if since is None or since > (HIDDEN_FRAMES if hidden else PLAYED_FRAMES) + fills:
            return  # no press, or long ago: a later sound is not that press
        when = pressed_us - round(since * HOP_S * 1e6)
        if loud and ok and not struck_on(self.robot, self._strikes, pitch, when, pressed_us):
            self.heard[pitch] = when
            if len(self._targets) == 1:
                self._learning = (pitch, 5)  # heard alone: learn how this piano sounds it

    # evidence ---------------------------------------------------------------------------
    def _power(self, frame: np.ndarray, hz: float) -> float:
        """The power of one frequency in the frame (a sine of amplitude A: about A²/2)."""
        if hz < 25 or hz > 0.47 * self.sr:
            return 0.0
        _, total, index = _window(frame.size)
        wave = np.exp(-2j * np.pi * hz * index / self.sr)
        return float(2 * abs(np.dot(frame, wave)) ** 2 / total**2)

    def _evidence(self, sound: Sound, pitch: int, rings) -> tuple[float, bool, bool]:
        """How strongly ``pitch`` is in the sound, whether it counts as played there, and
        whether it hides in a lower expected note's overtones. ``rings``: the frequencies
        of the bottles ringing."""
        others = [t for t in self._targets if t != pitch]
        if not others:
            on, ok = self._alone(sound, pitch, rings)
            return on, ok, False
        for lower in others:
            m = {12: 2, 19: 3, 24: 4}.get(pitch - lower)
            if m:
                ratio, shared = self._hidden_ratio(sound, lower, m)
                base = self._learned_ratio(lower, m)
                need = HIDDEN_VS_LEARNED * base if base else HIDDEN_DEFAULT[m]
                energy = self._cut(sound, lower)[1]
                return shared, ratio > need and shared > CHORD_SHARE * energy, True
        frame, energy = self._cut(sound, pitch)
        on = side = odd = even = 0.0
        used, any_odd = 0, False
        f = midi_to_hz(pitch)
        for h in range(1, 6):
            if f * h > 0.45 * self.sr or self._shared(pitch, h, others):
                continue
            p = self._power(frame, f * h)
            on += p
            used += 1
            side += max(self._power(frame, f * h * SEMITONE), self._power(frame, f * h / SEMITONE))
            if h % 2:
                odd, any_odd = odd + p, True
            else:
                even += p
        odd_ok = not any_odd or odd > ODD_RATIO * even
        ok = used > 0 and on > CHORD_SHARE * energy and on > MATCH_RATIO * side and odd_ok
        return on, ok, False

    def _alone(self, sound: Sound, pitch: int, rings) -> tuple[float, bool]:
        """How strongly ``pitch`` is in the sound, and whether it counts as that one note
        played there (rules 1 and 2 above, and a fair share of all the sound)."""
        frame, energy = self._cut(sound, pitch)
        on, side, low, odd, even = self._features(frame, pitch, rings)
        bar = self._bar(pitch)
        ok = (
            on > bar.share * energy
            and on > bar.match * side
            and odd >= bar.odd * even
            and on >= bar.octave * low
        )
        return on, ok

    def _bar(self, pitch: int) -> Ratios:
        """What ``pitch`` alone must clear: its learned key's bar, else a typical piano's."""
        return TYPICAL if self.keyboard is None else self.keyboard.bar(pitch)

    def is_note(self, raw: np.ndarray, pitch: int, rings=()) -> bool:
        """Whether one look of sound (``look(pitch)`` samples) is ``pitch`` played on a
        piano, and not speech, a knock or another note, while bottles ring at ``rings``
        (Hz): for a listener that named the note."""
        return self._alone(Sound(raw), pitch, rings)[1]

    def _features(self, frame, pitch: int, rings):
        """The note's power, its neighbouring semitones', the octave below's and its odd and
        even overtones'. A bottle ringing at ``rings`` (Hz) is no evidence of another note:
        where it sounds, a neighbour or the octave below is not listened to."""

        def other(hz: float) -> float:
            return 0.0 if any(abs(r - hz) < SAME_HZ * hz for r in rings) else self._power(frame, hz)

        f = midi_to_hz(pitch)
        p = {h: self._power(frame, f * h) for h in range(1, 6)}
        on = side = 0.0
        for h in range(1, 4):
            if f * h > 0.45 * self.sr:
                break
            on += p[h]
            side += max(other(f * h * SEMITONE), other(f * h / SEMITONE))
        low = sum(other(f * k) for k in (0.5, 1.5, 2.5))
        return on, side, low, p[1] + p[3] + p[5], p[2] + p[4]

    @staticmethod
    def _shared(pitch: int, h: int, others) -> bool:
        """Whether ``pitch``'s h-th overtone is also an overtone of another expected note."""
        fh = midi_to_hz(pitch) * h
        return any(
            abs(midi_to_hz(q) * k - fh) < SHARED_CENTS * fh for q in others for k in range(1, 11)
        )

    def _hidden_ratio(self, sound: Sound, lower: int, m: int) -> tuple[float, float]:
        """For the lower note: its overtones that are multiples of m (shared with the note
        m times higher) over its other overtones; and the shared ones' power."""
        f = midi_to_hz(lower)
        frame = self._cut(sound, lower)[0]
        shared = own = 0.0
        for k in range(1, 9):
            if f * k > 0.45 * self.sr:
                break
            if k % m == 0:
                shared += self._power(frame, f * k)
            else:
                own += self._power(frame, f * k)
        return shared / (own + 1e-12), shared

    def _learn(self, sound: Sound, energy: float, prev) -> None:
        """After a note heard alone, learn its natural overtone balance for a few frames,
        unless a new key is pressed meanwhile."""
        if self._learning is None:
            return
        pitch, left = self._learning
        if prev is not None and energy > ATTACK_RATIO * prev[1]:
            self._learning = None
            return
        for m in (2, 3, 4):
            ratio = self._hidden_ratio(sound, pitch, m)[0]
            self._learned[pitch, m] = max(ratio, self._learned.get((pitch, m), 0.0))
        self._learning = (pitch, left - 1) if left > 1 else None

    def _learned_ratio(self, pitch: int, m: int) -> float:
        """The balance learned for this note, or one up to 3 semitones away; 0 if none."""
        for d in range(4):
            for q in (pitch - d, pitch + d):
                if self._learned.get((q, m)):
                    return self._learned[q, m]
        return 0.0
