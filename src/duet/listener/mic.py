"""Microphone input (spec §5.6 FR-H1, FR-H2): hear an acoustic piano while the bottles ring.

``MicListener`` takes audio in blocks, finds note attacks (spectral flux) and names the
note at each attack (harmonic sum over the piano range). A named note counts only if it
then passes wait mode's test for that note, twice (``_holds``): speech, knocks and coughs
do not, and they do not raise the bar for the next attack. Bottles are filtered out using
what the conductor already knows: when each one was struck (onset attribution) and what
it sounds like (spectral masking of its partials while it rings).

With a keyboard's own sound learned (``keyboard``, duet.listener.keyboard), a learned key
is judged by its own bar, and a sound named as the key above a learned one is that lower
key if it holds as it: a key whose odd overtones are weak sounds like the octave above.

Naming any note suits one pianist note at a time (follow mode). Wait mode knows the notes
it waits for, and asks whether it was those (duet.listener.expected), which also hears
chords.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import ClassVar

import numpy as np

from duet.instruments.profile import RobotProfile
from duet.listener.expected import (
    MIDDLE,
    ExpectedNotes,
    bottle_partials,
    ringing,
    struck_on,
)
from duet.listener.keyboard import KeyboardSound
from duet.listener.listening import KeyInput, Presses, wait_until
from duet.music.pitch import PIANO_RANGE, midi_to_hz
from duet.record import PlayedNote

FRAME = 2048  # pitch analysis window
ONSET_FRAME = 1024  # attack detection window: shorter, so attacks are found sooner
HOP = 256
ROBOT_WINDOW_US = 50_000  # an attack this close to a strike may be the bottle
MIN_GAP_US = 80_000  # two attacks closer than this are one note
MASK_SEMITONES = 0.6
SETTLE_S = 0.04  # a note is named this long after its attack, once the hammer noise fades
HOLD = 1024  # samples after an attack at which the note must still be that note
KEEP_S = 1.0  # audio kept behind the analysis point; older audio is dropped
REANCHOR_US = 20_000  # a block this far from where it should start means audio was lost
POLL_US = 10_000


@dataclass(frozen=True)
class RobotSound:
    t_us: int
    pitch: int


@dataclass
class MicListener:
    sr: int
    robot: RobotProfile | None = None
    piano_range: tuple[int, int] = PIANO_RANGE  # the keys it names
    flux_threshold: float = 0.5  # relative to the attacks of the last notes heard
    residual_ratio: float = 0.35  # what must remain after masking to count as piano
    keyboard: KeyboardSound | None = None  # its keys' own sound, where learned
    robot_sounds: list[RobotSound] = field(default_factory=list)
    _buffer: np.ndarray = field(default_factory=lambda: np.zeros(0, np.float32))
    _buffer_t0: int = 0
    _dropped: int = 0  # samples trimmed from the front; all positions are absolute
    _prev_mag: np.ndarray | None = None
    _frame_index: int = 0
    _note_flux: deque = field(default_factory=lambda: deque(maxlen=5))  # of the last notes
    _floor: float | None = None
    _last_onset_us: int = -(10**12)
    _pending: list[tuple[int, float]] = field(default_factory=list)  # (attack, its flux)
    _judge: ExpectedNotes = field(init=False)  # whether a named note is a piano note

    def __post_init__(self) -> None:
        self._judge = ExpectedNotes(self.sr, robot=self.robot, keyboard=self.keyboard)

    # streaming ----------------------------------------------------------------
    def feed(self, samples: np.ndarray, t0_us: int | None = None) -> list[PlayedNote]:
        """Add a block of mono samples starting at clock time ``t0_us``; return new notes."""
        if t0_us is not None:
            self._anchor(t0_us)
        self._buffer = np.concatenate([self._buffer, samples.astype(np.float32)])
        notes = []
        window = np.hanning(ONSET_FRAME)
        while (self._frame_index + 1) * HOP + ONSET_FRAME <= self._end:
            start = self._frame_index * HOP
            mag = np.abs(np.fft.rfft(self._audio(start, start + ONSET_FRAME) * window))
            if self._prev_mag is not None:
                flux = self._attack_flux(mag, self._prev_mag)
                if flux:
                    self._pending.append((self._attack_sample(start), flux))
            self._prev_mag = mag
            self._frame_index += 1
            notes += self._resolve_pending()
        self._trim()
        return notes

    def _attack_flux(self, mag: np.ndarray, prev_mag: np.ndarray) -> float:
        """How sharply a frame (its spectrum ``mag``, after ``prev_mag``) got louder, if
        that may be a key being struck, else 0. It also updates the room's level. The bar
        is set by the notes heard so far (``_name_note``), so a knock or a shout, however
        loud, does not make the listener deaf to the piano."""
        flux = float(np.sum(np.maximum(0, np.log1p(mag) - np.log1p(prev_mag))))
        energy = float(np.sum(mag**2))
        louder = energy > 1.1 * float(np.sum(prev_mag**2))
        # Quietest level heard, rising slowly, so it tracks the room, not the music.
        # Compare first, then update, so an attack cannot raise its own bar.
        above_room = self._floor is None or energy > 10 * self._floor  # +10 dB
        quiet = max(energy, 1e-10)  # digital silence must not pin the floor at 0
        self._floor = quiet if self._floor is None else min(self._floor * 1.002, quiet)
        attack = (
            louder  # an attack gets louder; a cut-off or a fade does not
            and above_room
            and flux > self.flux_threshold * float(np.median(self._note_flux or [0.0]))
            and flux > 5.0
        )
        return flux if attack else 0.0

    # buffer --------------------------------------------------------------------
    @property
    def _end(self) -> int:
        """Absolute position just after the last sample received."""
        return self._dropped + self._buffer.size

    def _audio(self, start: int, stop: int) -> np.ndarray:
        """Samples at absolute positions ``start``..``stop`` (what is still kept)."""
        return self._buffer[max(0, start - self._dropped) : max(0, stop - self._dropped)]

    def _anchor(self, t0_us: int) -> None:
        """Pin the clock to a block's start time: at the first block, and again whenever
        the source says a block starts somewhere else than where the audio got to (the
        driver dropped samples), so timing does not slip for the rest of the session."""
        if self._end == 0:
            self._buffer_t0 = t0_us
            return
        slip = t0_us - self._time_of(self._end)
        if abs(slip) > REANCHOR_US:
            self._buffer_t0 += slip

    def _trim(self) -> None:
        """Drop audio nothing will read again, so a long session uses constant memory."""
        keep = [self._frame_index * HOP - HOP] + [p - FRAME for p, _ in self._pending]
        cut = min(keep) - round(KEEP_S * self.sr)
        if cut - self._dropped > 0:
            self._buffer = self._buffer[cut - self._dropped :].copy()
            self._dropped = cut

    def _attack_sample(self, frame_start: int) -> int:
        """Where in the window the attack really is: the first sample above half of the
        level the attack reaches (the window only says "somewhere in here")."""
        lo = max(0, frame_start - HOP)
        region = np.abs(self._audio(lo, frame_start + ONSET_FRAME + HOP))
        if region.size == 0:
            return frame_start
        before = float(np.percentile(region[:HOP], 90)) if region.size > HOP else 0.0
        peak = float(region.max())
        threshold = before + 0.5 * (peak - before)
        return lo + int(np.argmax(region >= threshold))

    def _time_of(self, sample: int) -> int:
        return self._buffer_t0 + round(sample / self.sr * 1_000_000)

    def _resolve_pending(self) -> list[PlayedNote]:
        """Name each attack, in turn, once enough sound after it has arrived: 40 ms and
        a frame to find its key, then that key's looks (``_holds``), longer for a low key."""
        out = []
        settle = int(SETTLE_S * self.sr)
        while self._pending:
            start, flux = self._pending[0]
            if start + settle + FRAME > self._end:
                break
            note = None
            if self._time_of(start) - self._last_onset_us > MIN_GAP_US:  # else: still rising
                pitch, only_bottle = self._key_at(start)
                lowest = min(pitch, self._learned_below(pitch))
                if start + HOLD + self._judge.look(lowest) > self._end:
                    break
                note = self._name_note(start, pitch, only_bottle)
            self._pending.pop(0)
            if note is not None:
                self._last_onset_us = note.t_us
                if not self._bottle_struck(note.t_us):  # the bottle's attack is no piano's
                    self._note_flux.append(flux)
                out.append(note)
        return out

    # pitch --------------------------------------------------------------------
    def _key_at(self, start: int) -> tuple[int, bool]:
        """The key the new sound at the attack at ``start`` is nearest, and whether that
        sound may be only a bottle's (one was struck, and little is left without it)."""
        t_us = self._time_of(start)
        settle = int(SETTLE_S * self.sr)
        segment = self._audio(start + settle, start + settle + FRAME)
        window = np.hanning(FRAME)
        after = np.abs(np.fft.rfft(segment * window, 4 * FRAME))
        before_audio = self._audio(max(0, start - FRAME), start)
        before = np.zeros_like(after)
        if before_audio.size == FRAME:
            before = np.abs(np.fft.rfft(before_audio * window, 4 * FRAME))
        # Only what is new at this attack: notes that were already ringing are not it.
        spectrum = np.maximum(0.0, after - before)
        freqs = np.fft.rfftfreq(4 * FRAME, 1 / self.sr)
        if not self._bottle_struck(t_us):
            # Nothing was struck, so the new energy is all piano: bottles that were already
            # ringing are removed by the before/after difference, even on the same note.
            return self._best_pitch(spectrum, freqs)[0], False
        # The new energy includes the bottle: mask its partials and see what is left.
        _, full = self._best_pitch(spectrum, freqs)
        pitch, residual = self._best_pitch(self._mask_ringing(spectrum, freqs, t_us), freqs)
        return pitch, residual < self.residual_ratio * full

    def _name_note(self, start: int, pitch: int, only_bottle: bool) -> PlayedNote | None:
        """The note at the attack at ``start``, whose new sound is nearest ``pitch``, if
        it is a piano's: it holds as that key (or as the learned key an octave below).
        With a bottle struck, a note that is not ``only_bottle`` need not hold: a piano
        note quieter than the bottle leaves little, but still holds."""
        t_us = self._time_of(start)
        lower = self._learned_below(pitch)
        if lower != pitch and self._holds(start, lower):
            pitch = lower
        if pitch < MIDDLE[0] and not self._holds(start, pitch) and self._holds(start, pitch + 12):
            # a chord's upper notes can pass for the overtones of the key an octave below
            # its lowest (``_best_pitch``'s octave check): that key does not hold
            pitch += 12
        if (only_bottle or not self._bottle_struck(t_us)) and not self._holds(start, pitch):
            return None  # only the bottle; or speech, a knock, a cough: not a piano note
        strikes = [(s.t_us, s.pitch) for s in self.robot_sounds]
        heard_until = self._time_of(start + HOLD + self._judge.look(pitch))
        if struck_on(self.robot, strikes, pitch, t_us, heard_until, overtones=1):
            return None  # a bottle struck meanwhile, on this very note, is what holds
        settle = int(SETTLE_S * self.sr)
        segment = self._audio(start + settle, start + settle + FRAME)
        level = float(np.sqrt(np.mean(segment**2)))
        velocity = int(np.clip(30 + 97 * min(1.0, level / 0.3), 1, 127))
        return PlayedNote(t_us, pitch, velocity)

    def _bottle_struck(self, t_us: int) -> bool:
        """Whether a bottle was struck close enough to ``t_us`` to be heard as its attack."""
        return any(abs(s.t_us - t_us) <= ROBOT_WINDOW_US for s in self.robot_sounds)

    def _holds(self, start: int, pitch: int) -> bool:
        """Whether the sound from the attack at ``start`` is ``pitch`` on a piano: the
        note and its overtones stand clear of everything else, at once and still a moment
        later. A string holds its pitch; a voice glides and a knock is gone."""
        frame = self._judge.look(pitch)
        strikes = [(s.t_us, s.pitch) for s in self.robot_sounds]
        return all(
            self._judge.is_note(
                self._audio(start + at, start + at + frame),
                pitch,
                ringing(self.robot, strikes, self._time_of(start + at + frame)),
            )
            for at in (0, HOLD)
        )

    def _learned_below(self, pitch: int) -> int:
        """The key an octave below ``pitch`` if its own sound was learned, else ``pitch``:
        a key whose odd overtones are weak is named as the octave above, so a sound named
        ``pitch`` that holds as the learned key below is that key. A real key above has
        next to no odd overtones of the lower one, so it does not hold as it."""
        lower = pitch - 12
        known = self.keyboard is not None and self.keyboard.knows(lower)
        return lower if known and lower >= self.piano_range[0] else pitch

    def _best_pitch(self, spectrum, freqs) -> tuple[int, float]:
        def peak(hz: float) -> float:
            lo, hi = hz * 2 ** (-0.5 / 12), hz * 2 ** (0.5 / 12)
            band = spectrum[(freqs >= lo) & (freqs <= hi)]
            return float(band.max()) if band.size else 0.0

        best, best_salience = self.piano_range[0], 0.0
        for midi in range(self.piano_range[0], self.piano_range[1] + 1):
            f0 = midi_to_hz(midi)
            fundamental = peak(f0)
            # Harmonic sum; a candidate with almost nothing at its own fundamental is
            # discounted, which stops a note from being heard an octave too low.
            salience = fundamental + sum(peak(f0 * h) / h for h in (2, 3, 4, 5))
            if fundamental < 0.1 * spectrum.max():
                salience *= 0.5
            if salience > best_salience:
                best, best_salience = midi, salience
        # Octave check: the fundamental can be cancelled (for example by a ringing bottle
        # on the same note). If the note an octave down has its 3rd harmonic, which the
        # higher note cannot produce, the lower note is the one being played.
        lower = best - 12
        if lower >= self.piano_range[0]:
            f_low = midi_to_hz(lower)
            if peak(3 * f_low) >= 0.3 * peak(midi_to_hz(best)) and peak(5 * f_low) > 0:
                return lower, best_salience
        return best, best_salience

    def _mask_ringing(self, spectrum, freqs, t_us: int):
        spectrum = spectrum.copy()
        if self.robot is None:
            return spectrum
        ring_us = self.robot.sound.decay_ms * 1000
        for s in self.robot_sounds:
            if s.t_us - ROBOT_WINDOW_US <= t_us <= s.t_us + ring_us:  # struck or ringing
                for centre in bottle_partials(self.robot, s.pitch):
                    lo = centre * 2 ** (-MASK_SEMITONES / 12)
                    hi = centre * 2 ** (MASK_SEMITONES / 12)
                    spectrum[(freqs >= lo) & (freqs <= hi)] = 0.0
        return spectrum


@dataclass
class MicKeys(KeyInput):
    """A microphone as key input for wait and follow modes. ``source.read()`` returns
    (samples, t0_us) for audio that arrived since the last call (the rig's microphone:
    duet.listener.rig_ears.RigSound).

    Follow mode names whatever the pianist plays (``listener``); wait mode knows the notes
    it waits for and asks whether it was those (``expected``), which also hears chords.
    Both hear every sound, so the record has every note."""

    hears_wrong_notes: ClassVar[bool] = False  # another sound, more likely than a wrong key
    hears_ringing: ClassVar[bool] = True
    asked_every_us: ClassVar[int | None] = POLL_US
    listener: MicListener
    source: object
    timeout_s: float | None = None  # None: wait as long as it takes
    expected: ExpectedNotes | None = None
    presses: Presses = field(default_factory=Presses)
    _waiting: tuple[frozenset[int], int] | None = None  # the notes listened for, and since

    def __post_init__(self) -> None:
        if self.expected is None:
            self.expected = ExpectedNotes(
                self.listener.sr, robot=self.listener.robot, keyboard=self.listener.keyboard
            )

    @property
    def played(self) -> list[PlayedNote]:
        return self.presses.played

    def poll(self, clock) -> list[PlayedNote]:
        samples, t0 = self.source.read()
        if not samples.size:
            return []
        new = self.listener.feed(samples, t0)
        self.expected.feed(samples, t0)
        for note in new:
            self.presses.named(note)
        return new

    def robot_strike(self, t_us: int, pitch: int) -> None:
        self.listener.robot_sounds.append(RobotSound(t_us, pitch))
        self.expected.bottle_struck(t_us, pitch)

    def next_event_us(self, clock) -> int:
        return clock.now_us() + POLL_US

    def listen_for(self, pitches, since_us) -> None:
        """Listen for ``pitches`` pressed at or after ``since_us``, in the sound from now
        (and the moments before)."""
        self.expected.expect(pitches, since_us)
        self._waiting = (frozenset(pitches), since_us)

    def pressed(self, pitches, since_us, clock) -> int | None:
        self.poll(clock)
        if not self.expected.all_heard:
            return None
        for pitch, t_us in self.expected.heard.items():
            self.presses.waited(pitch, t_us, since_us)
        return max(self.expected.heard.values())

    def wait_for(self, pitches, since_us, clock) -> int:
        """Wait mode: until every one of ``pitches`` was pressed at or after ``since_us``
        (listened for from ``listen_for``, else from now); when the last one was (as
        listening.wait_until)."""
        if self._waiting != (pitches, since_us):
            self.listen_for(pitches, since_us)
        return wait_until(
            lambda: self.pressed(pitches, since_us, clock), clock, self.timeout_s, POLL_US
        )
