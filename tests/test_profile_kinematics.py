import pytest
from pydantic import ValidationError

from duet.instruments.instrument import Instrument, instrument
from duet.instruments.kinematics import move_time_s, reachability, strike_interval_s, travel_time_s
from duet.instruments.profile import (
    KeyboardProfile,
    RobotProfile,
    keyboard_profile,
    load_profile,
    load_profile_file,
    robot_profile,
)
from helpers import SLOW_BOTTLES


def test_builtin_profiles_load():
    bottles = robot_profile()
    assert bottles.pitches == [72, 74, 76, 77, 79, 81, 83, 84]
    piano = keyboard_profile()
    assert (piano.low, piano.high) == (21, 108)
    assert piano.contains(60) and not piano.contains(110)
    with pytest.raises(KeyError):
        load_profile("kazoo")
    with pytest.raises(TypeError):
        robot_profile("piano-88")


def test_profile_from_file(tmp_path):
    path = tmp_path / "p.yaml"
    path.write_text(
        "schema: duet-instrument/1\nid: k\nname: Keys\nrange: [C4, C5]\n"
        "human: {guide: {guide: led_strip, leds_per_m: 60, white_key_mm: 23}}\n"
    )
    assert isinstance(load_profile_file(path), KeyboardProfile)


def test_bottle_lookup_uses_measured_pitch():
    bottles = robot_profile()
    assert bottles.bottle_index(72) == 0
    assert bottles.bottle_index(84) == 7
    assert bottles.bottle_index(73) is None  # C#5 is not a bottle
    notes = bottles.instrument.notes
    sharp = (notes[0].revised({"hz": 535.0}), *notes[1:])  # C5, 38 cents sharp
    shifted = RobotProfile(bottles.instrument.revised({"notes": sharp}))
    assert shifted.bottle_index(72) == 0
    with pytest.raises(ValueError, match="cents off its name"):  # beyond any lookup
        bottles.instrument.revised({"notes": sharp, "tolerance_cents": 30})


def test_a_bottle_far_from_its_name_is_rejected():
    """Planning maps notes by name and plays by pitch: they must agree. The rule lives
    in the instrument; the profile is only a view of it."""
    data = instrument("bottles-v1").model_dump(mode="json", by_alias=True, exclude_none=True)
    data["notes"][0]["hz"] = 540.0  # 55 cents sharp of C5
    with pytest.raises(ValidationError, match="cents off its name"):
        Instrument.model_validate(data)
    data["tolerance_cents"] = 60
    assert RobotProfile(Instrument.model_validate(data)).bottle_index(72) == 0


def test_velocity_to_pulse():
    striker = robot_profile().striker
    assert striker.pulse_for_velocity(1) == 15000
    assert striker.pulse_for_velocity(127) == 30000


def test_travel_time_trapezoid_and_triangle():
    # v=500 mm/s, a=5000 mm/s2: top speed reached after 50 mm of accel+decel.
    assert travel_time_s(80, 500, 5000) == pytest.approx(0.26)
    assert travel_time_s(560, 500, 5000) == pytest.approx(1.22)
    assert travel_time_s(20, 500, 5000) == pytest.approx(2 * (20 / 5000) ** 0.5)
    assert travel_time_s(-80, 500, 5000) == travel_time_s(80, 500, 5000)
    assert travel_time_s(0, 500, 5000) == 0


def test_move_time_adds_settle():
    kin = SLOW_BOTTLES.kinematics
    assert move_time_s(1200, 7600, kin) == pytest.approx(0.26 + 0.015)
    assert move_time_s(100, 100, kin) == 0


def test_reachability_matrix():
    bottles = SLOW_BOTTLES
    matrix = reachability(bottles)
    assert matrix.min_interval(0, 0) == pytest.approx(0.06)
    assert matrix.min_interval(0, 1) == 0.195  # 30 + 149.7 + 15 ms, to the next whole one
    assert matrix.min_interval(0, 7) == pytest.approx(0.03 + 0.492 + 0.015)
    assert matrix.min_interval(3, 5) == matrix.min_interval(5, 3)
    assert 0 <= matrix.min_interval(0, 1) - strike_interval_s(bottles, 0, 1) < 0.001
    assert matrix.home_ms[0] == 137  # 109.5 + 15 ms to C5, and 12 until it sounds
    table = matrix.as_table()
    assert table.splitlines()[0].split()[1:] == ["C5", "D5", "E5", "F5", "G5", "A5", "B5", "C6"]
    assert "537" in table
