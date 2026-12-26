import pytest
from pydantic import ValidationError

from duet.instruments.instrument import (
    Instrument,
    instrument,
    load_instrument_file,
    save_instrument_file,
)
from duet.instruments.profile import (
    VIRTUAL_XYLOPHONE,
    KeyboardProfile,
    RobotProfile,
    keyboard_profile,
    robot_profile,
)
from duet.music.pitch import midi_to_name
from duet.music.song import load_song
from duet.orchestrator.fitting import for_the_rig
from helpers import ROOT

BOTTLES = instrument("bottles-v1")


def data(**changes) -> dict:
    return {**BOTTLES.model_dump(mode="json", by_alias=True, exclude_none=True), **changes}


def test_built_in_instruments_and_who_can_play_them():
    assert BOTTLES.name == "Bottle xylophone" and BOTTLES.pitches == [
        72,
        74,
        76,
        77,
        79,
        81,
        83,
        84,
    ]
    assert BOTTLES.performers == ("bot",)
    piano = instrument("piano-88")
    assert piano.performers == ("bot", "human")  # a person, or a bot over MIDI
    assert piano.pitches[0] == 21 and piano.pitches[-1] == 108 and len(piano.pitches) == 88
    assert instrument("glock-v1").performers == ("bot",)
    with pytest.raises(KeyError, match="unknown instrument: kazoo"):
        instrument("kazoo")


def without(key: str) -> dict:
    raw = data()
    del raw[key]
    return raw


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        (data(range=["C4", "C5"]), "either notes or a range"),
        ({**without("notes"), "range": ["C5", "C4"]}, "low note is above the high note"),
        (without("bot"), "nothing can play it"),
        (data(notes=[{"name": "C5"}, {"name": "C5"}]), "share a pitch"),
        (data(notes=[{"name": "C5", "hz": 540.0}]), "cents off its name"),
    ],
)
def test_an_instrument_breaking_a_rule_is_refused(raw, message):
    with pytest.raises(ValidationError, match=message):
        Instrument.model_validate(raw)


def test_a_bot_needs_a_position_for_every_note():
    raw = data()
    raw["bot"] = {**raw["bot"], "positions": raw["bot"]["positions"][:-1]}
    with pytest.raises(ValidationError, match="one position per note"):
        Instrument.model_validate(raw)
    raw = data()
    raw["bot"] = {**raw["bot"], "positions": list(reversed(raw["bot"]["positions"]))}
    with pytest.raises(ValidationError, match="strictly increasing"):
        Instrument.model_validate(raw)


def test_files_round_trip(tmp_path):
    for name in ("bottles-v1", "bottles-virtual", "glock-v1", "piano-88"):
        path = tmp_path / f"{name}.yaml"
        save_instrument_file(instrument(name), path)
        assert load_instrument_file(path) == instrument(name)


def test_profiles_are_read_only_views_of_an_instrument():
    """Every fact and rule is the instrument's; a profile only presents it."""
    view = robot_profile()
    assert view.instrument == BOTTLES
    assert view.notes[2].steps == BOTTLES.bot.positions[2]
    assert view.notes[2].hz == BOTTLES.notes[2].hz and view.striker == BOTTLES.bot.striker
    piano = instrument("piano-88")
    assert KeyboardProfile(piano).instrument == piano
    assert keyboard_profile().led.leds_per_m == 144
    with pytest.raises(TypeError, match="not played by a carriage-striker bot"):
        RobotProfile(piano)
    with pytest.raises(TypeError, match="not a keyboard"):
        KeyboardProfile(BOTTLES)


def test_the_virtual_xylophone_plays_the_physical_rig_s_songs_on_its_own_carriage():
    """A song names the physical rig's instrument; the virtual one plays it by its own
    numbers, and a duet made for the virtual one is the physical rig's to play too."""
    virtual, physical = robot_profile(VIRTUAL_XYLOPHONE), robot_profile()
    assert virtual.id != physical.id and virtual.pitches == physical.pitches
    slow = virtual.kinematics.revised({"v_max_mm_s": 100})
    bot = virtual.instrument.bot.revised({"kinematics": slow})
    slowed = RobotProfile(virtual.instrument.revised({"bot": bot}))
    song = load_song(ROOT / "examples/ode-to-joy.json")
    assert song.parts["robot"].instrument == physical.id
    changes = lambda robot: for_the_rig(song, robot)[0].changes  # noqa: E731
    assert changes(slowed) and not changes(virtual) and not changes(physical)
    assert virtual.instrument.named_in_songs == physical.instrument.named_in_songs == physical.id


def test_an_instrument_that_stands_in_for_another_is_it_but_for_what_its_file_says():
    virtual, physical = robot_profile(VIRTUAL_XYLOPHONE), robot_profile()
    assert virtual.notes == physical.notes and virtual.sound == physical.sound
    assert virtual.kinematics.travel_steps == physical.kinematics.travel_steps
    assert virtual.striker.duty_limit == physical.striker.duty_limit
    assert virtual.kinematics != physical.kinematics and virtual.striker != physical.striker


def test_the_virtual_xylophone_is_faster_than_the_physical_rig():
    """A run up and down every bottle, sixteenths at 240 to the minute (16 notes a second,
    more than the physical rig can strike), is played as written."""
    virtual, physical = robot_profile(VIRTUAL_XYLOPHONE), robot_profile()
    up = virtual.pitches
    run = [up[i] if i < 8 else up[15 - i] for i in range(16)] * 12
    song = load_song(
        {
            "meta": {"tempo_bpm": 240},
            "events": [
                {"part": "robot", "bar": 1 + i // 16, "beat": 1 + i % 16 / 4, "dur": 0.25,
                 "pitch": midi_to_name(p)}
                for i, p in enumerate(run)
            ],
        }
    )  # fmt: skip
    fitted, _ = for_the_rig(song, virtual)
    assert not fitted.changes and fitted.song.events == song.events
    assert for_the_rig(song, physical)[0].changes
