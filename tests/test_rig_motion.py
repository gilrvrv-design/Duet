"""Where the simulated rig's carriage is between events: the motion the view draws and
the stepper's sound is made from."""

import numpy as np

from duet.conductor.perform import VirtualClock, one_rig, perform
from duet.instruments.kinematics import move_time_s
from duet.instruments.profile import keyboard_profile, robot_profile
from duet.music.song import load_song
from duet.orchestrator.performers import in_use
from duet.orchestrator.timelines import HOME_STEPS
from duet.rig_sim.rig import Move, SimulatedRig, homing_travel_us
from helpers import EXAMPLE

BOTTLES = robot_profile()
KIN = BOTTLES.kinematics


def test_a_move_ends_where_it_was_going_after_the_time_the_planner_gives_it():
    move = Move(1_000, 0, 200, 3_000)
    travel_us = (move_time_s(200, 3_000, KIN) - KIN.settle_ms / 1000) * 1e6
    steps, speed = move.motion(np.array([1_000, 1_000 + travel_us / 2, 1_000 + travel_us]), KIN)
    assert steps[0] == 200 and np.isclose(steps[2], 3_000)
    assert np.isclose(steps[1], 1_600)  # halfway in time is halfway there: it is symmetric
    assert speed[0] == 0 and speed[1] > 0 and np.isclose(speed[2], 0, atol=1e-6)


def test_a_move_back_goes_down_the_rail():
    steps, _ = Move(0, 0, 3_000, 200).motion(np.array([0.0, 1e9]), KIN)
    assert steps.tolist() == [3_000, 200]


def test_the_carriage_is_on_its_bottle_whenever_the_solenoid_fires():
    clock = VirtualClock()
    song = load_song(EXAMPLE)
    rig = SimulatedRig(BOTTLES, clock=clock, position=1_500)
    perform(song, one_rig(song, [rig]), clock, instruments=in_use(BOTTLES, keyboard_profile()))
    rig.run()
    assert rig.strikes and not rig.faults
    homing = rig.homings[0]
    at = rig.carriage_at([homing.start_us, homing.start_us + homing_travel_us(1_500)])
    assert at.tolist() == [1_500, HOME_STEPS]
    bottle = {b.midi: b.steps for b in BOTTLES.notes}
    latency = round(BOTTLES.striker.latency_ms * 1000)
    strikes = rig.carriage_at([s.t_us for s in rig.strikes])
    assert np.allclose(strikes, [bottle[s.pitch] for s in rig.sounds])
    pairs = zip(rig.strikes, rig.sounds, strict=True)
    assert all(strike.t_us + latency == sound.t_us for strike, sound in pairs)


def test_the_wire_log_holds_every_message_as_it_arrived():
    clock = VirtualClock()
    song = load_song(EXAMPLE)
    rig = SimulatedRig(BOTTLES, clock=clock)
    perform(song, one_rig(song, [rig]), clock, instruments=in_use(BOTTLES, keyboard_profile()))
    times = [t for t, _ in rig.wire]
    assert times == sorted(times)
    assert rig.wire[0][1].type == "home"
    assert {m.type for _, m in rig.wire} >= {"home", "move_at", "strike_at", "led_frame_at"}
