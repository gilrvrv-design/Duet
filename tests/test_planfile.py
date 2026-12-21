import json

import pytest

from duet.instruments.profile import keyboard_profile, robot_profile
from duet.music.song import load_song
from duet.orchestrator.planfile import RIG, Board, PlanError, plan_file, plan_title
from duet.protocol import TITLE_BYTES
from helpers import EXAMPLE, make_song

RAIN = EXAMPLE


def test_a_title_fits_the_device():
    assert plan_title("Rain  on\nthe Bottles") == "Rain on the Bottles"  # one line
    long = plan_title("Über " * 30)
    assert len(long.encode()) <= TITLE_BYTES and long.endswith("…")
    assert long.startswith("Über Über")


def test_a_plan_file_is_its_title_then_its_commands():
    song = plan_file(load_song(RAIN), robot_profile(), keyboard_profile(), RIG)
    lines = song.text().splitlines()
    assert json.loads(lines[0]) == {"title": "Rain on the Bottles"}
    assert lines[1:] == [m.to_json() for m in song.commands]


def test_a_board_gets_only_the_parts_it_has_a_channel_for():
    """A piano's own board (a light strip, no carriage) lights the pianist's keys and
    plays no bottles; a carriage with no strip plays only the bottles."""
    rain, robot, keyboard = load_song(RAIN), robot_profile(), keyboard_profile()
    lights = plan_file(rain, robot, keyboard, Board({"led_strip": 4})).commands
    assert lights and {(m.type, m.ch) for m in lights} == {("led_frame_at", 4)}
    bottles = plan_file(rain, robot, keyboard, Board({"carriage_striker": 0})).commands
    assert {m.type for m in bottles} == {"move_at", "strike_at"}
    whole = plan_file(rain, robot, keyboard, RIG).commands
    assert len(lights) + len(bottles) == len(whole)


def test_a_board_with_no_channel_for_any_part_is_refused():
    needs = "no channel for any part: they need carriage_striker, led_strip"
    with pytest.raises(PlanError, match=needs):
        plan_file(load_song(RAIN), robot_profile(), keyboard_profile(), Board({"midi_out": 2}))


def test_a_title_keeps_any_letter_but_no_control_character():
    assert plan_title("Rain\x07 on\tthe 🎵") == "Rain on the 🎵"


def test_a_plan_over_an_hour_is_refused_before_it_reaches_the_rig():
    song = make_song(robot=[(1, 1, 1, "C5"), (1801, 1, 1, "D5")], tempo=120.0)  # 7200 beats
    with pytest.raises(PlanError, match="over an hour"):
        plan_file(song, robot_profile(), keyboard_profile(), RIG)


def test_the_people_s_onsets_are_their_keys_at_each_time_in_order():
    from duet.orchestrator.plan import PlannedNote, human_onsets

    planned = [
        PlannedNote("pianist", "human", 500, 100, 64),
        PlannedNote("robot", "bot", 0, 100, 72),
        PlannedNote("pianist", "human", 0, 100, 60),
        PlannedNote("pianist", "human", 500, 100, 67),
    ]
    assert human_onsets(planned) == [(0, [60]), (500, [64, 67])]
