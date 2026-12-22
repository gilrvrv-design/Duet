from collections import Counter

import pytest

from duet.instruments.profile import robot_profile
from duet.music.song import load_song
from duet.orchestrator.feasibility import check_robot
from duet.orchestrator.repair import (
    folded_and_timed,
    grid_point_after,
    highest_first,
    repair_robot,
)
from helpers import ROOT, make_song
from helpers import SLOW_BOTTLES as BOTTLES
from pinned import pinned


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


def timing_fixed(score, profile, part: str) -> dict:
    """``part`` folded onto ``profile``'s bottles, then its timing fixed: how many notes
    are left and were folded, what the fix did to each note it moved or dropped, and
    where each it moved went (each note of the result in no place a note was before)."""
    changes = []
    fixed = folded_and_timed(score, profile, part, changes)
    folds = sum(c.kind == "fold" for c in changes)
    places = Counter(_place(e) for e in score.with_events(score.events).part_events(part))
    moved = []
    for e in fixed.part_events(part):
        if places[_place(e)]:
            places[_place(e)] -= 1
        else:
            moved.append([*_place(e), e.pitch])
    return {
        "notes": len(fixed.part_events(part)),
        "folds": folds,
        "fixed": [str(c) for c in changes[folds:]],
        "moved": moved,
    }


def _place(event) -> tuple:
    """Where a note is, and how long (a fold changes only its pitch): as a song keeps it."""
    return event.bar, event.beat, event.dur


def test_fixed_timing_is_as_pinned():
    """Every example, on each carriage (the slow one too), as written and much faster."""
    fixed = {}
    for path in sorted((ROOT / "examples").glob("*.json")):
        score = load_song(path)
        bots = [name for name, info in score.parts.items() if info.performer == "bot"]
        for profile in (robot_profile("bottles-v1"), robot_profile("glock-v1"), BOTTLES):
            slow = " (slow)" if profile is BOTTLES else ""
            for factor in (1, 2.5):
                faster = score.with_tempo(min(300, score.meta.tempo_bpm * factor))
                for part in bots:
                    key = f"{path.stem}, {part}, {profile.id}{slow}, x{factor}"
                    fixed[key] = timing_fixed(faster, profile, part)
    now, then = pinned("fixed-timing", fixed)
    assert now == then


def test_the_grid_point_after_a_time_is_the_next_quarter_beat_or_that_one():
    spb = 0.5  # 120 bpm: a quarter beat is 0.125 s
    assert grid_point_after(0.25, spb) == 0.5  # on a grid point: that one
    assert grid_point_after(0.25 + 1e-12, spb) == 0.5  # a hair past: still that one
    assert grid_point_after(0.26, spb) == 0.75
    assert grid_point_after(0.0, spb) == 0.0


def test_among_notes_at_once_the_highest_comes_first():
    score = make_song(robot=[(1, 2, 1, "C5"), (1, 1, 1, "C5"), (1, 1, 1, "G5"), (1, 1, 1, "E5")])
    pitches = [score.events[s.index].pitch for s in highest_first(score, BOTTLES, "robot")]
    assert pitches == [79, 76, 72, 72]  # beat 1 high to low, then beat 2
