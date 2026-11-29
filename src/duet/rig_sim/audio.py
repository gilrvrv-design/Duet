"""What the simulated rig sounds like, mixed with the piano, as a WAV file.

- Each bottle rings at its measured pitch (``hz`` in the instrument file) with the
  instrument's overtones (``sound.partials``), dying away over ``sound.decay_ms``.
- The solenoid clicks when it fires; its bottle sounds ``striker.latency_ms`` later.
- The stepper whines at its full-step rate while the carriage travels, rising and falling
  with the carriage's speed profile (trapezoidal, as ``instruments.kinematics`` plans it);
  homing is a lower hum, up to the firmware's homing speed, until the carriage reaches
  the motor end.
- The piano (the pianist's notes, and any notes a bot sends to MIDI out) is a plain
  synthesized tone: enough to hear the duet, not to judge a piano.

Everything is computed from what the simulated rig did, so a late strike sounds late and
a refused one is not heard.
"""

from __future__ import annotations

import math
import wave
from collections.abc import Iterable
from pathlib import Path

import numpy as np

from duet.conductor.link.limits import HOMING_ACCEL_STEPS_S2, HOMING_SPEED_STEPS_S
from duet.music.pitch import midi_to_hz
from duet.record import PlayedNote
from duet.rig_sim.rig import Homing, Move, SimulatedRig

RATE = 44_100  # samples per second
MICROSTEPS = 16  # the driver's microstepping (docs/rig-guide.md): full steps make the whine
LEAD_S = 0.25  # silence before the first sound
TAIL_S = 2.0  # time after the last event for the last notes to ring out
PIANO_DECAY_S = 1.6
CLICK_S = 0.004
LEVELS = {"bottle": 0.5, "piano": 0.35, "click": 0.12, "stepper": 0.03}
SIXTY_DB = math.log(1000)  # a decay time is the time to fall by 60 dB


def _decaying(freqs: Iterable[tuple[float, float, float]], seconds: float, rate: int):
    """A sum of sines, each (hz, amplitude, decay time in s), with a 2 ms attack."""
    t = np.arange(round(seconds * rate)) / rate
    tone = np.zeros_like(t)
    for hz, amp, decay_s in freqs:
        if hz < rate / 2:  # above Nyquist it would alias
            tone += amp * np.sin(2 * np.pi * hz * t) * np.exp(-SIXTY_DB * t / decay_s)
    return tone * np.minimum(1.0, t / 0.002)


def bottle_tone(hz: float, partials: tuple[float, ...], decay_s: float, rate: int = RATE):
    """A struck bottle: each overtone weaker and shorter than the one below it."""
    return _decaying(
        ((hz * p, 1 / (i + 1), decay_s / p) for i, p in enumerate(partials)), decay_s, rate
    )


def piano_tone(pitch: int, velocity: int, rate: int = RATE):
    hz = midi_to_hz(pitch)
    partials = ((hz * k, 1 / k, PIANO_DECAY_S / math.sqrt(k)) for k in range(1, 7))
    return velocity / 127 * _decaying(partials, PIANO_DECAY_S, rate)


def click(rate: int = RATE):
    """The solenoid's plunger hitting home: a short burst of noise."""
    n = round(CLICK_S * rate)
    noise = np.random.default_rng(0).uniform(-1, 1, n)  # the same click every time
    return noise * np.exp(-np.arange(n) / (n / 5))


def carriage_speeds_mm_s(distance_mm: float, v_max: float, a_max: float, n: int):
    """The carriage's speed at ``n`` evenly spaced moments of a rest-to-rest move: up at
    ``a_max``, along at ``v_max`` if it gets there, then down."""
    peak = min(v_max, math.sqrt(distance_mm * a_max))
    ramp_s = peak / a_max
    total_s = 2 * ramp_s + max(0.0, distance_mm - peak * ramp_s) / peak
    t = np.linspace(0, total_s, n, endpoint=False)
    return np.minimum.reduce([a_max * t, np.full(n, peak), a_max * (total_s - t)])


def stepper_whine(move: Move, rig: SimulatedRig, rate: int = RATE):
    kin = rig.profile.kinematics
    n = round((move.end_us - move.start_us) / 1e6 * rate)
    distance = abs(move.to_steps - move.from_steps) / kin.steps_per_mm
    speeds = carriage_speeds_mm_s(distance, kin.v_max_mm_s, kin.a_max_mm_s2, n)
    return _whine(speeds * kin.steps_per_mm / MICROSTEPS, rate)


def homing_hum(homing: Homing, rate: int = RATE):
    """Up to homing speed, then along it, until the carriage reaches the motor end."""
    n = round((homing.reached_end_us - homing.start_us) / 1e6 * rate)
    t = np.arange(n) / rate
    steps_s = np.minimum(HOMING_ACCEL_STEPS_S2 * t, HOMING_SPEED_STEPS_S)
    return _whine(steps_s / MICROSTEPS, rate)


def _whine(hz: np.ndarray, rate: int):
    """A stepper's tone at its full-step rate ``hz`` (one value per sample)."""
    hz = np.minimum(hz, rate / 2)
    phase = 2 * np.pi * np.cumsum(hz) / rate
    return (np.sin(phase) + 0.3 * np.sin(3 * phase)) * np.minimum(1.0, hz / 50)


def render(rig: SimulatedRig, piano: Iterable[PlayedNote] = (), rate: int = RATE):
    """The performance as mono samples in [-1, 1]: what the rig did (after ``run()``),
    with ``piano`` (clock times, like the rig's) on the piano."""
    profile = rig.profile
    bottle_hz = {b.midi: b.hz for b in profile.notes}
    decay_s = profile.sound.decay_ms / 1000
    piano = list(piano) + [PlayedNote(n.t_us, n.pitch, n.vel) for n in rig.notes if n.vel > 0]
    sounds: list[tuple[int, str, np.ndarray]] = [
        (s.t_us, "bottle", bottle_tone(bottle_hz[s.pitch], profile.sound.partials, decay_s, rate))
        for s in rig.sounds
    ]
    sounds += [(s.t_us, "click", click(rate)) for s in rig.strikes]
    sounds += [(m.start_us, "stepper", stepper_whine(m, rig, rate)) for m in rig.moves]
    sounds += [(h.start_us, "stepper", homing_hum(h, rate)) for h in rig.homings]
    sounds += [(p.t_us, "piano", piano_tone(p.pitch, p.velocity, rate)) for p in piano]
    if not sounds:
        return np.zeros(0)

    start_us = min(t for t, _, _ in sounds) - round(LEAD_S * 1e6)
    end = max(round((t - start_us) / 1e6 * rate) + len(x) for t, _, x in sounds)
    mix = np.zeros(end + round(TAIL_S * rate))
    for t_us, kind, samples in sounds:
        at = round((t_us - start_us) / 1e6 * rate)
        mix[at : at + len(samples)] += LEVELS[kind] * samples
    peak = np.max(np.abs(mix))
    return mix * (0.9 / peak) if peak > 0.9 else mix


def write_wav(path: str | Path, samples: np.ndarray, rate: int = RATE) -> None:
    """16-bit mono PCM."""
    pcm = np.round(np.clip(samples, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(pcm.tobytes())
