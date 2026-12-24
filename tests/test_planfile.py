import json

import pytest

from duet.instruments.profile import keyboard_profile, robot_profile
from duet.music.song import load_song
from duet.orchestrator.planfile import RIG, Board, PlanError, plan_file, plan_title
from duet.protocol import TITLE_BYTES
from helpers import EXAMPLE, ROOT, make_song

EXAMPLES = ROOT / "examples"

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


def test_a_plan_for_a_smaller_piano_lights_the_part_fitted_onto_its_keys():
    """A piano board over a 25-key keyboard (C3-C5): Brahms' Lullaby, up to G5, is
    planned an octave down (fitted_to_keys), as a practice on it plays it."""
    from dataclasses import replace

    from duet.orchestrator.performers import fitted_to_keys, in_use, keyboards_set_up
    from duet.protocol import PIANO_CHANNELS, PIANO_STRIP

    board = Board(PIANO_CHANNELS, replace(PIANO_STRIP, low=48, high=72, strip_key=48))
    brahms = load_song(EXAMPLES.parent / "tests" / "data" / "songs" / "brahms-lullaby.json")
    robot, keyboard = robot_profile(), keyboard_profile()
    playing = keyboards_set_up(brahms, in_use(robot, keyboard), board.strip)
    fitted, (fit,) = fitted_to_keys(brahms, playing)
    assert fit.octaves == -1
    assert plan_file(brahms, robot, keyboard, board) == plan_file(fitted, robot, keyboard, board)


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


def test_a_key_is_a_note_s_from_its_early_light_and_the_note_before_on_it_ends_as_written():
    """Wait mode takes a key as a note's from its early light (a beat before it; a chord's
    once all its notes' are on); for a microphone, which may hear a note still sounding
    as pressed again, the plan also says when the note before on that key ends."""
    from duet.orchestrator.plan import build_plan

    song = make_song(pianist=[(1, 1, 1, "C4"), (1, 2, 1, "C4"), (1, 3, 0.5, "E4"),
                              (1, 4, 1, "E4"), (2, 1, 1, "G4"), (2, 1, 1, "E4")])  # fmt: skip
    plan = build_plan(song)  # 120 bpm: a beat is half a second
    assert plan.keys_from == {
        0: -250_000,  # the count-in's last flash ends a quarter second before bar 1
        500_000: 0,
        1_000_000: 500_000,
        1_500_000: 1_000_000,
        2_000_000: 1_500_000,
    }
    assert plan.keys_free == {
        500_000: 500_000,  # the C4 before ends as it starts
        1_500_000: 1_250_000,  # after a rest
        2_000_000: 2_000_000,  # E4 again, back to back: the chord's
    }
