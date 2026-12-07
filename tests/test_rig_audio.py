"""What the simulated rig sounds like (duet.rig_sim.audio)."""

import wave

import numpy as np

from duet.instruments.profile import robot_profile
from duet.protocol import Home, MoveAt, StrikeAt
from duet.record import PlayedNote
from duet.rig_sim.audio import LEAD_S, MICROSTEPS, RATE, render, write_wav
from duet.rig_sim.rig import SimulatedRig

PROFILE = robot_profile()
E5 = PROFILE.notes[2]  # the third bottle
MOVE_US, STRIKE_US = 100_000, 1_200_000


def played(*messages) -> SimulatedRig:
    rig = SimulatedRig(PROFILE)
    for msg in messages:
        rig.send(msg)
    rig.run()
    return rig


def to_e5(homed: bool = True) -> SimulatedRig:
    kin = PROFILE.kinematics
    head = [Home(seq=1)] if homed else []
    return played(
        *head,
        MoveAt(MOVE_US, E5.steps, kin.v_max_mm_s, kin.a_max_mm_s2, seq=2, ch=0),
        StrikeAt(STRIKE_US, 15_000, seq=3, ch=0),
    )


def loudest_hz(samples: np.ndarray, from_s: float, to_s: float) -> float:
    window = samples[round(from_s * RATE) : round(to_s * RATE)]
    spectrum = np.abs(np.fft.rfft(window * np.hanning(len(window))))
    return float(np.fft.rfftfreq(len(window), 1 / RATE)[np.argmax(spectrum)])


def seconds(t_us: int, rig: SimulatedRig) -> float:
    """Where a rig time lands in the rendering (it starts LEAD_S before the first sound)."""
    first = min(
        [h.start_us for h in rig.homings]
        + [m.start_us for m in rig.moves]
        + [s.t_us for s in rig.strikes]
    )
    return (t_us - first) / 1e6 + LEAD_S


def test_a_struck_bottle_rings_at_its_measured_pitch_after_the_latency():
    rig = to_e5()
    samples = render(rig)
    sound_us = STRIKE_US + round(PROFILE.striker.latency_ms * 1000)
    assert [s.t_us for s in rig.sounds] == [sound_us]
    at = seconds(sound_us, rig)
    assert abs(loudest_hz(samples, at + 0.05, at + 0.35) - E5.hz) < 5
    quiet = samples[
        round((seconds(rig.moves[0].end_us, rig) + 0.05) * RATE) : round(
            (seconds(STRIKE_US, rig) - 0.01) * RATE
        )
    ]
    assert np.max(np.abs(quiet)) < 1e-6  # nothing between the arrival and the strike


def test_the_stepper_whines_at_its_full_step_rate_while_the_carriage_travels():
    kin = PROFILE.kinematics
    far = PROFILE.notes[-1].steps  # far enough to reach the top speed on the way
    rig = played(Home(seq=1), MoveAt(MOVE_US, far, kin.v_max_mm_s, kin.a_max_mm_s2, seq=2, ch=0))
    (move,) = rig.moves
    top_hz = kin.v_max_mm_s * kin.steps_per_mm / MICROSTEPS
    start, end = seconds(move.start_us, rig), seconds(move.end_us, rig)
    middle = (start + end) / 2
    assert abs(loudest_hz(render(rig), middle - 0.01, middle + 0.01) - top_hz) < 120


def test_a_refused_strike_is_not_heard():
    rig = to_e5(homed=False)  # never homed: the move and the strike are refused
    assert rig.fault_codes == ["NOT_HOMED", "NOT_HOMED"]
    assert len(render(rig)) == 0


def test_the_piano_sounds_with_the_rig():
    rig = to_e5()
    samples = render(rig, [PlayedNote(STRIKE_US + 1_000_000, 48, 100)])  # C3
    at = seconds(STRIKE_US + 1_000_000, rig)
    assert abs(loudest_hz(samples, at + 0.02, at + 0.3) - 130.81) < 5


def test_a_rendering_is_a_wav_file(tmp_path):
    path = tmp_path / "duet.wav"
    samples = render(to_e5())
    write_wav(path, samples)
    with wave.open(str(path)) as wav:
        assert (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) == (1, 2, RATE)
        assert wav.getnframes() == len(samples)
    assert np.max(np.abs(samples)) <= 0.9
