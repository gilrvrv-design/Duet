import pytest

from duet.instruments.instrument import Instrument, instrument
from duet.music.song import LineUpError
from duet.orchestrator.performers import (
    Bot,
    Human,
    carriage_bots,
    human_difficulty,
    off_the_keyboard,
    people,
    performer,
    performers,
    played_by_bots,
    repair_bots,
    song_problems,
)
from helpers import make_song

PLAYABLE = make_song(robot=[(1, 1, 1, "C5"), (1, 3, 1, "E5")], pianist=[(1, 1, 4, "C4")])
TOO_FAST = make_song(robot=[(1, 1, 0.25, "C5"), (1, 1.25, 0.25, "C6")], pianist=[])


def test_each_part_gets_its_performer():
    bot, human = performers(PLAYABLE)
    assert isinstance(bot, Bot) and bot.part == "robot" and bot.instrument.id == "bottles-v1"
    assert isinstance(human, Human) and human.part == "pianist"
    assert human.instrument.id == "piano-88"


def test_each_performer_judges_its_own_part():
    assert song_problems(PLAYABLE) == {"robot": [], "pianist": []}
    problems = song_problems(TOO_FAST)
    assert problems["pianist"] == [] and "needs" in problems["robot"][0]
    hard = make_song(pianist=[(1, 1, 1, "C#4")], difficulty_target=1)
    assert song_problems(hard)["pianist"] == ["too hard for level 1: black keys"]
    assert human_difficulty(hard) >= 3


def test_repair_fixes_every_bot_part_and_leaves_people_alone():
    result = repair_bots(TOO_FAST)
    assert result.changes and song_problems(result.song)["robot"] == []
    assert result.song.part_events("pianist") == TOO_FAST.part_events("pianist")


def test_the_instruments_in_use_come_before_the_built_in_ones():
    """A rig's calibrated bottles: here one bottle drifted and was renamed C#5."""
    data = instrument("bottles-v1").model_dump(mode="json", by_alias=True, exclude_none=True)
    data["notes"][0] = {"name": "C#5", "hz": 554.37}
    calibrated = Instrument.model_validate(data)
    in_use = {"bottles-v1": calibrated}
    assert performer(PLAYABLE, "robot", in_use).instrument == calibrated
    assert song_problems(PLAYABLE)["robot"] == []
    assert "no bottle for C5" in song_problems(PLAYABLE, in_use)["robot"][0]


def test_a_performer_the_instrument_cannot_have_is_refused():
    data = PLAYABLE.to_dict()
    data["parts"]["robot"]["performer"] = "human"  # nobody plays bottles by hand yet
    with pytest.raises(LineUpError, match="cannot be played by a human"):
        performers(PLAYABLE.revised({"parts": data["parts"]}))


def test_people_and_carriage_bots_are_the_performers_of_each_kind():
    assert [p.part for p in people(PLAYABLE)] == ["pianist"]
    assert [b.part for b in carriage_bots(PLAYABLE)] == ["robot"]
    everything_by_bots = played_by_bots(PLAYABLE)  # the piano through MIDI out: no carriage
    assert people(everything_by_bots) == []
    assert [b.part for b in carriage_bots(everything_by_bots)] == ["robot"]


def test_off_the_keyboard_gives_a_person_s_notes_past_its_keys_in_time_order():
    assert off_the_keyboard(PLAYABLE) is None
    score = make_song(pianist=[(2, 1, 1, 10), (1, 1, 1, "C4"), (1, 3, 1, 12), (1, 3, 1, 11)])
    off = off_the_keyboard(score)
    assert off.part == "pianist" and off.keys.low == 21
    assert [(n.bar, n.beat, n.pitch) for n in off.notes] == [(1, 3, 11), (1, 3, 12), (2, 1, 10)]
