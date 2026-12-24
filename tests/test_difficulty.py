import pytest

from duet.instruments.profile import keyboard_profile
from duet.music.song import load_song
from duet.orchestrator.difficulty import (
    check_pianist,
    held_until,
    level_problems,
    pianist_difficulty,
    pianist_stats,
)
from duet.orchestrator.passages import Note
from helpers import make_song

PIANO = keyboard_profile()


def test_empty_part_is_level_1():
    assert pianist_difficulty(make_song(), part="pianist") == 1


def test_whole_notes_on_white_keys_are_level_1():
    score = make_song(pianist=[(1, 1, 4, "C4"), (2, 1, 4, "E4"), (3, 1, 4, "D4")], tempo=60)
    assert pianist_difficulty(score, part="pianist") == 1


def test_levels_rise_with_features():
    offbeat = make_song(pianist=[(1, 1, 1.5, "C4"), (1, 2.5, 1.5, "D4")], tempo=60)
    assert pianist_difficulty(offbeat, part="pianist") == 2
    black = make_song(pianist=[(1, 1, 2, "C4"), (1, 3, 2, "F#4")], tempo=60)
    assert pianist_difficulty(black, part="pianist") == 3
    chord = make_song(pianist=[(1, 1, 2, "C4"), (1, 1, 2, "E4"), (1, 1, 2, "G4")], tempo=60)
    assert pianist_difficulty(chord, part="pianist") == 4
    fast = make_song(pianist=[(1, 1 + i * 0.25, 0.25, "C4") for i in range(16)], tempo=120)
    assert pianist_difficulty(fast, part="pianist") == 5


def test_stats():
    score = make_song(pianist=[(1, 1, 1, "C4"), (1, 2, 1, "G4"), (1, 3, 2, "E4")], tempo=60)
    stats = pianist_stats(score, part="pianist")
    assert (stats.notes, stats.max_jump, stats.max_polyphony) == (3, 7, 1)
    assert stats.notes_per_s == 1.0  # onsets at 0, 1 and 2 s
    assert (stats.low, stats.high) == (60, 67)


def test_check_pianist_range_and_level():
    data = make_song(pianist=[(1, 1, 1, "C4"), (1, 2, 1, "C6"), (1, 3, 1, "C9")]).to_dict()
    data["parts"]["pianist"]["range"] = ["C4", "C5"]
    data["meta"]["difficulty_target"] = 1
    problems = check_pianist(load_song(data), PIANO, part="pianist")
    assert "bar 1 beat 2: C6 is outside C4-C5" in problems
    assert "bar 1 beat 3: C9 is not on the keyboard" in problems
    assert any(p.startswith("too hard for level 1: a jump of") for p in problems)
    assert check_pianist(make_song(pianist=[(1, 1, 4, "C4")]), PIANO, part="pianist") == []


def test_a_part_beyond_every_rule_is_top_level():
    from duet.orchestrator.difficulty import MAX_LEVEL, rules_for

    chord = [(1, 1, 1, p) for p in range(60, 71)]  # eleven notes at once
    assert pianist_difficulty(make_song(pianist=chord), part="pianist") == MAX_LEVEL
    with pytest.raises(ValueError, match="outside 1..5"):
        rules_for(6)


def over_a_bass(*tune: str) -> list:
    """``tune``, a note a beat, over a bass note held in each bar, struck after the first."""
    notes = [(1 + i // 4, 1 + i % 4, 1, p) for i, p in enumerate(tune)]
    return notes + [(bar, 2.5, 2, "C3") for bar in range(1, 2 + (len(tune) - 1) // 4)]


def test_each_hand_s_jumps_are_its_own():
    """A bass note struck alone, two octaves under the tune, is not a jump of the tune."""
    score = make_song(pianist=over_a_bass("C5", "D5", "E5", "D5", "C5", "D5", "E5", "G5"))
    assert pianist_stats(score, part="pianist").max_jump == 3  # E5 to G5


def test_a_hand_s_leap_is_found_under_a_steady_tune():
    bass = [(1, 1, 4, "C2"), (2, 1, 4, "C4")]
    tune = [(bar, beat, 1, "C6") for bar in (1, 2) for beat in (1, 2, 3, 4)]
    assert pianist_stats(make_song(pianist=bass + tune), part="pianist").max_jump == 24


def test_a_line_and_chords_within_reach_are_one_hand_s():
    """However far they leap: leaps are not hidden by giving them to another hand."""
    line = make_song(pianist=[(1, 1, 1, "C4"), (1, 2, 1, "C6"), (1, 3, 1, "C4")])
    assert pianist_stats(line, part="pianist").max_jump == 24
    thirds = [(1, 1, 1, "C4"), (1, 1, 1, "E4"), (1, 2, 1, "B4"), (1, 3, 1, "C4")]
    assert pianist_stats(make_song(pianist=thirds), part="pianist").max_jump == 11


def test_a_jump_too_big_for_the_level_is_said_with_its_place():
    line = make_song(pianist=[(1, 1, 1, "C4"), (1, 2, 1, "D4"), (2, 1, 1, "A4")])
    assert "jumps too big for level 2 lead to bar 2 beat 1" in level_problems(
        line, part="pianist", level=2
    )


def test_a_key_is_held_until_the_level_or_another_note_ends_it():
    """Until the same key is needed again, one key more than the level allows is pressed,
    or a robot's note that would clash with it starts; else with no end."""
    c4 = Note(0, 1, 60)
    assert held_until(c4, [], [Note(1, 2, 64)], level=1) == float("inf")  # a third: no clash
    assert held_until(c4, [Note(2, 3, 64)], [], level=1) == 2  # one key at a time
    assert held_until(c4, [Note(2, 3, 64)], [], level=5) == float("inf")
    assert held_until(c4, [Note(2, 3, 64), Note(3, 4, 60)], [], level=5) == 3
    assert held_until(c4, [], [Note(1.5, 2, 73)], level=5) == 1.5  # a semitone, octaves aside
