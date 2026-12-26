import itertools

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from duet.instruments.instrument import Instrument, instrument
from duet.instruments.profile import keyboard_profile
from duet.music.song import LineUpError
from duet.orchestrator.passages import Note, hands, onto_keys
from duet.orchestrator.performers import (
    Bot,
    Human,
    KeysFit,
    at_keyboard,
    carriage_bots,
    fitted_to_keys,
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


# a 25-key keyboard, C3-C5 (the piano board's, as its strip's channel sets it up)
TWENTY_FIVE = {"piano-88": instrument("piano-88").revised({"range": (48, 72)})}


def fitted_pitches(pianist):
    fitted, fits = fitted_to_keys(make_song(robot=[(1, 1, 1, "C6")], pianist=pianist), TWENTY_FIVE)
    assert fitted.part_events("robot")[0].pitch == 84  # a bot's part is never moved
    return [e.pitch for e in fitted.part_events("pianist")], fits


def test_a_part_off_the_keys_moves_by_the_octaves_that_put_most_on_them():
    pitches, fits = fitted_pitches([(1, 1, 1, "G4"), (1, 2, 1, "C5"), (1, 3, 1, "G5")])
    assert pitches == [55, 60, 67]
    assert fits == [KeysFit("pianist", -1, 0, 0, 48, 72)]
    pitches, fits = fitted_pitches([(1, 1, 1, "C1"), (1, 2, 1, "E1")])
    assert pitches == [48, 52] and fits[0].octaves == 2


def test_of_moves_that_put_as_many_on_the_keys_the_smallest_then_upward_is_taken():
    # C3 and C6: as written, C3 is on; an octave down, C5 is: no move, C6 folds to C5
    assert fitted_pitches([(1, 1, 1, "C3"), (1, 2, 1, "C6")]) == (
        [48, 72],
        [KeysFit("pianist", 0, 1, 0, 48, 72)],
    )
    # C2 and C6: one is on an octave up or an octave down: up, and C7 folds to C5
    pitches, fits = fitted_pitches([(1, 1, 1, "C2"), (1, 2, 1, "C6")])
    assert pitches == [48, 72] and (fits[0].octaves, fits[0].folded) == (1, 1)


def test_a_note_moved_onto_another_of_the_part_at_the_same_time_is_dropped():
    pitches, fits = fitted_pitches([(1, 1, 1, "D4"), (1, 1, 1, "D6"), (1, 2, 1, "C4")])
    assert pitches == [62, 60]  # D6 goes to D4 or D5; of one on D4, the other goes


def test_a_passage_moves_whole_and_the_tune_keeps_its_steps():
    """B4 C5 D5 E5 D5 C5 B4, off C3-C5 from D5 on: moved a note at a time it would leap a
    seventh twice; it moves whole, to where all of it is on the keys."""
    low = [(b, 1, 4, "C3") for b in range(1, 4)]  # which keeps the whole part from moving
    up = ["B4", "C5", "D5", "E5", "D5", "C5", "B4"]
    tune = [(5 + i // 4, 1 + i % 4, 1, p) for i, p in enumerate(up)]
    pitches, (fit,) = fitted_pitches(low + tune)
    steps = [b - a for a, b in itertools.pairwise(pitches[3:])]
    assert steps == [1, 2, 2, -2, -2, -1] and fit.dropped == 0


def test_a_passage_begins_after_a_rest_and_ends_at_one():
    """C3 C5, a rest, D5 E5 D5, a rest, C3: only the phrase between the rests moves."""
    part = [(1, 1, 1, "C3"), (1, 2, 1, "C5")]
    part += [(2, 1, 1, "C5"), (2, 2, 1, "E5"), (2, 3, 1, "D5"), (3, 1, 1, "C3"), (3, 2, 1, "C5")]
    pitches, _ = fitted_pitches(part)
    assert pitches == [48, 72, 60, 64, 62, 48, 72]


def test_the_left_hand_gives_way_where_the_tune_comes_down_onto_its_key():
    held = [Note(0, 4, 60), Note(0, 4, 48), Note(0, 4, 52)]
    tune = [Note(0, 1, 74), Note(1, 2, 72), Note(2, 3, 74)]
    assert hands([*held, *tune]) == [[1, 2, 0], [3, 4, 5]]
    assert onto_keys([*held, *tune], range(48, 73), None) == [None, 48, 52, 62, 60, 62]


def test_where_a_microphone_listens_only_the_keys_it_hears_are_played():
    song = make_song(pianist=[(1, 1, 1, "G2"), (1, 2, 1, "A2")])
    assert fitted_to_keys(song) == (song, [])
    fitted, (fit,) = fitted_to_keys(song, heard=(48, 84))
    assert [e.pitch for e in fitted.events] == [55, 57] and (fit.low, fit.high) == (48, 84)
    # a piano with less than an octave of the keys it hears: the piano's own are used
    high = {"piano-88": instrument("piano-88").revised({"range": (80, 104)})}
    assert fitted_to_keys(song, high, heard=(48, 84))[1][0].high == 104


def test_a_part_on_the_keys_is_left_as_it_is():
    assert fitted_to_keys(PLAYABLE) == (PLAYABLE, [])
    on_them = make_song(pianist=[(1, 1, 1, "C3"), (1, 2, 1, "C5")])
    assert fitted_to_keys(on_them, TWENTY_FIVE) == (on_them, [])


SITE_25 = keyboard_profile("piano-25")


def test_the_site_s_25_keys_are_two_octaves_c_to_c():
    assert (SITE_25.low, SITE_25.high) == (48, 72)  # C3 to C5


def test_a_person_at_the_25_keys_has_their_part_fitted_onto_them():
    """``at_keyboard``: the part written for the 88 keys is played on the 25 of the site's
    smallest piano; the bot's part stays on its own instrument."""
    score = make_song(robot=[(1, 1, 1, "C6")], pianist=[(1, 1, 1, "G4"), (1, 2, 1, "G5")])
    playing = at_keyboard(score, {}, SITE_25)
    assert playing == {"piano-88": SITE_25.instrument}
    fitted, fits = fitted_to_keys(score, playing)
    assert [e.pitch for e in fitted.part_events("pianist")] == [55, 67]
    assert fits == [KeysFit("pianist", -1, 0, 0, 48, 72)]
    assert fitted.part_events("robot")[0].pitch == 84


# (bar, beat, dur, pitch): anywhere on the 88 keys
notes = st.tuples(
    st.integers(1, 4), st.sampled_from([1, 1.5, 2, 3]), st.sampled_from([0.5, 1]),
    st.integers(21, 108),
)  # fmt: skip


@settings(max_examples=60, deadline=None)
@given(st.lists(notes, min_size=1, max_size=24))
def test_every_note_of_any_part_on_the_88_keys_fits_onto_the_25(pianist):
    """Whatever a part written for the 88 keys has, each of its notes is on the 25 once
    fitted: moved by octaves, or dropped where it would sound with another on its key."""
    score = make_song(pianist=pianist)
    fitted, _ = fitted_to_keys(score, at_keyboard(score, {}, SITE_25))
    assert all(48 <= e.pitch <= 72 for e in fitted.part_events("pianist"))
    assert fitted.part_events("pianist")
