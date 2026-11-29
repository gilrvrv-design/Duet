"""The simulated rig's home sensor and homing, as the firmware does them."""

import numpy as np
import pytest

from duet.conductor.link.gateway import DeviceFault
from duet.conductor.link.limits import HOMING_SPEED_STEPS_S
from duet.conductor.perform import VirtualClock, one_rig, perform
from duet.instruments.profile import keyboard_profile, robot_profile
from duet.music.song import load_song
from duet.orchestrator.performers import in_use
from duet.protocol import Estop, Home, MoveAt, StrikeAt
from duet.rig_sim.audio import MICROSTEPS, RATE, homing_hum
from duet.rig_sim.rig import SimulatedRig, homing_travel_us
from helpers import ROOT

BOTTLES = robot_profile()
INSTRUMENTS = in_use(BOTTLES, keyboard_profile())
EXAMPLE = load_song(ROOT / "examples" / "rain-on-the-bottles.json")
MIDDLE = BOTTLES.kinematics.travel_steps // 2


@pytest.mark.parametrize(
    "steps, us",
    [
        (0, 0),  # already on the sensor: homed at once, as the firmware
        (500, 250_000),  # just reaches homing speed
        (2_500, 750_000),  # then 2000 steps at 4000 steps/s
        (MIDDLE, 6_125_000),
    ],
)
def test_homing_takes_the_firmware_s_speed_and_acceleration(steps, us):
    assert homing_travel_us(steps) == us


def test_the_conductor_waits_for_the_carriage_to_find_home():
    clock = VirtualClock()
    rig = SimulatedRig(BOTTLES, clock=clock, position=MIDDLE)
    perf = perform(EXAMPLE, one_rig(EXAMPLE, [rig]), clock, instruments=INSTRUMENTS)
    rig.run()
    (homing,) = rig.homings
    assert homing.found and homing.end_us == homing.start_us + homing_travel_us(MIDDLE)
    assert perf.start_us > homing.end_us  # the count-in began once homed
    assert rig.faults == []
    assert len(rig.sounds) == 9  # every note


def test_a_home_sensor_that_never_triggers_stops_the_performance():
    clock = VirtualClock()
    rig = SimulatedRig(BOTTLES, clock=clock, position=MIDDLE, home_sensor=False)
    with pytest.raises(DeviceFault, match="HOMING_TIMEOUT"):
        perform(EXAMPLE, one_rig(EXAMPLE, [rig]), clock, instruments=INSTRUMENTS)
    assert rig.fault_codes == ["HOMING_TIMEOUT"]
    assert not rig.homed
    assert clock.now_us() == rig.homing_timeout_us  # it waited as long as the firmware


def test_what_is_due_while_homing_is_reported():
    rig = SimulatedRig(BOTTLES, position=MIDDLE)
    rig.send(Home(seq=1))  # at 0: about 6 s to find home
    rig.send(StrikeAt(1_000_000, 15_000, seq=2, ch=0))
    rig.run()
    assert rig.fault_codes == ["WHILE_HOMING"]
    assert rig.sounds == []


def test_home_and_estop_drop_what_is_queued_as_the_firmware_does():
    kin = BOTTLES.kinematics
    for stop in (Home, Estop):
        clock = VirtualClock()
        rig = SimulatedRig(BOTTLES, clock=clock)
        rig.send(Home(seq=1))
        rig.send(MoveAt(2_000_000, 7_600, kin.v_max_mm_s, kin.a_max_mm_s2, seq=2, ch=0))
        clock.sleep_until(1_000_000)
        rig.send(stop(seq=3))  # before the move was due
        rig.run()
        assert rig.moves == [] and rig.faults == []


def test_homing_hums_up_to_the_homing_speed():
    rig = SimulatedRig(BOTTLES, position=MIDDLE)
    rig.send(Home(seq=1))
    hum = homing_hum(rig.homings[0])
    assert len(hum) == round(homing_travel_us(MIDDLE) / 1e6 * RATE)
    window = hum[RATE : RATE + RATE // 10]  # 1 s in: at homing speed
    spectrum = np.abs(np.fft.rfft(window * np.hanning(len(window))))
    loudest = np.fft.rfftfreq(len(window), 1 / RATE)[np.argmax(spectrum)]
    assert abs(loudest - HOMING_SPEED_STEPS_S / MICROSTEPS) < 15
