import pytest

from duet.orchestrator.feasibility import check_robot
from duet.orchestrator.repair import repair_robot
from helpers import SLOW_BOTTLES as BOTTLES
from helpers import make_song


def robot_notes(score):
    return [(e.bar, e.beat, e.pitch) for e in score.part_events("robot")]


def test_playable_score_is_unchanged():
    score = make_song(robot=[(1, 1, 1, "C5"), (1, 2, 1, "D5")], pianist=[(1, 1, 2, "C4")])
    result = repair_robot(score, BOTTLES, part="robot")
    assert result.changes == []
    assert result.song == score


def test_octave_fold_and_nearest_bottle():
    score = make_song(robot=[(1, 1, 1, "E4"), (2, 1, 1, "C7"), (3, 1, 1, "F#5")])
    result = repair_robot(score, BOTTLES, part="robot")
    assert robot_notes(result.song) == [(1, 1, 76), (2, 1, 84), (3, 1, 77)]
    assert result.count("fold") == 3
    assert "E4 -> E5" in result.summary()


def test_simultaneous_keeps_highest():
    score = make_song(robot=[(1, 1, 1, "C5"), (1, 1, 1, "E5")])
    result = repair_robot(score, BOTTLES, part="robot")
    assert robot_notes(result.song) == [(1, 1, 76)]
    assert result.count("drop") == 1


def test_small_shift_instead_of_drop():
    # C5 -> E5 needs 0.27 s; at 120 bpm an eighth note gives 0.25 s; the next grid point,
    # three quarters of a beat after C5, is in reach.
    score = make_song(robot=[(1, 1, 1, "C5"), (1, 1.5, 1, "E5"), (2, 1, 1, "C5")])
    result = repair_robot(score, BOTTLES, part="robot")
    assert robot_notes(result.song) == [(1, 1, 72), (1, 1.75, 76), (2, 1, 72)]
    assert result.count("shift") == 1
    assert result.song.part_events("robot")[1].dur == 0.75


def test_big_jump_is_dropped():
    score = make_song(
        robot=[
            (1, 1, 1, "C5"),
            (1, 1.5, 1, "C6"),
            (1, 3, 1, "D5"),
            (2, 1, 1, "E5"),
            (3, 1, 1, "F5"),
        ]
    )
    result = repair_robot(score, BOTTLES, part="robot")
    assert (1, 1.5, 84) not in robot_notes(result.song)
    assert result.count("drop") == 1
    assert check_robot(result.song, BOTTLES, part="robot").ok


def test_tempo_lowered_when_too_much_would_be_dropped():
    # A fast arpeggio over the full span: dropping would lose most notes, so slow down.
    pitches = ["C5", "C6"] * 4
    score = make_song(robot=[(1, 1 + i * 0.5, 0.5, p) for i, p in enumerate(pitches)])
    result = repair_robot(score, BOTTLES, part="robot")
    assert result.changes[0].kind == "tempo"
    assert result.song.meta.tempo_bpm < 120
    assert result.count("drop") < 4
    assert check_robot(result.song, BOTTLES, part="robot").ok


def test_an_unlimited_carriage_keeps_the_tempo():
    """DUET_CARRIAGE_SPEED=unlimited: the arpeggio that is slowed above plays as written."""
    from duet.instruments.instrument import as_set, plan_carriages

    pitches = ["C5", "C6"] * 4
    score = make_song(robot=[(1, 1 + i * 0.5, 0.5, p) for i, p in enumerate(pitches)])
    free = type(BOTTLES)(as_set(BOTTLES.instrument, "unlimited"))
    result = repair_robot(score, free, part="robot")
    assert result.changes == []
    assert result.song.meta.tempo_bpm == 120
    with pytest.raises(ValueError, match="limited or unlimited"):
        plan_carriages("fast")


def test_the_carriage_speed_set_applies_to_instruments_loaded_after():
    """The CLI and the app set the carriage speed as they start; a built-in instrument
    already loaded is loaded again at the new speed."""
    from duet.instruments.instrument import instrument, plan_carriages

    assert instrument(BOTTLES.id).bot.kinematics.limited
    try:
        plan_carriages("unlimited")
        assert not instrument(BOTTLES.id).bot.kinematics.limited
    finally:
        plan_carriages("limited")
    assert instrument(BOTTLES.id).bot.kinematics.limited
