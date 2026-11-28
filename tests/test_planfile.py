import json

import pytest

from duet.instruments.profile import keyboard_profile, robot_profile
from duet.music.song import load_song
from duet.orchestrator.planfile import PlanError, plan_file, plan_title
from duet.protocol import TITLE_BYTES
from duet.rig_sim.rig import RIG_CHANNELS
from helpers import ROOT, make_score

RAIN = ROOT / "examples" / "rain-on-the-bottles.json"


def test_a_title_fits_the_device():
    assert plan_title("Rain  on\nthe Bottles") == "Rain on the Bottles"  # one line
    long = plan_title("Über " * 30)
    assert len(long.encode()) <= TITLE_BYTES and long.endswith("…")
    assert long.startswith("Über Über")


def test_a_song_file_is_its_title_then_its_commands():
    song = plan_file(load_song(RAIN), robot_profile(), keyboard_profile(), RIG_CHANNELS)
    lines = song.text().splitlines()
    assert json.loads(lines[0]) == {"title": "Rain on the Bottles"}
    assert lines[1:] == [m.to_json() for m in song.commands]


def test_a_rig_without_a_needed_channel_is_refused():
    with pytest.raises(PlanError, match="the rig has no channel for: led_strip"):
        plan_file(load_song(RAIN), robot_profile(), keyboard_profile(), {"carriage_striker": 0})


def test_a_title_keeps_any_letter_but_no_control_character():
    assert plan_title("Rain\x07 on\tthe 🎵") == "Rain on the 🎵"


def test_a_plan_over_an_hour_is_refused_before_it_reaches_the_rig():
    song = make_score(robot=[(1, 1, 1, "C5"), (1801, 1, 1, "D5")], tempo=120.0)  # 7200 beats
    with pytest.raises(PlanError, match="over an hour"):
        plan_file(song, robot_profile(), keyboard_profile(), RIG_CHANNELS)
