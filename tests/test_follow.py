import statistics

import pytest

from duet.conductor.follow import Follower
from duet.conductor.perform import VirtualClock, one_rig, perform
from duet.instruments.profile import keyboard_profile, robot_profile
from duet.listener.listening import TempoPianist
from duet.orchestrator.feasibility import max_speed_up
from duet.orchestrator.performers import in_use
from duet.record import Expected, PlayedNote
from duet.rig_sim.rig import SimulatedRig
from helpers import SLOW_BOTTLES, make_song

ROBOT, PIANO = robot_profile(), keyboard_profile()
# Robot and pianist play together on every beat for 8 bars.
SCORE = make_song(
    robot=[(b, beat, 1, "E5" if beat % 2 else "G5") for b in range(1, 9) for beat in (1, 2, 3, 4)],
    pianist=[(b, beat, 1, "C4") for b in range(1, 9) for beat in (1, 2, 3, 4)],
    tempo=90,
)


def test_follower_learns_tempo_and_phase():
    expected = [Expected(i * 500_000, 60, 1) for i in range(8)]
    f = Follower(expected)
    for i in range(8):  # the pianist plays 20% slower
        assert f.hear(PlayedNote(round(i * 600_000), 60))
    assert f.rate == pytest.approx(1.2, abs=0.01)
    assert f.to_clock(8 * 500_000) == pytest.approx(8 * 600_000, abs=2000)
    assert not f.hear(PlayedNote(99_000_000, 60))  # nothing left to match


def test_follower_limits_and_wrong_notes():
    expected = [Expected(i * 500_000, 60 + i, 1) for i in range(6)]
    f = Follower(expected, min_rate=0.9)
    for i in range(6):  # rushing at twice the speed is capped
        f.hear(PlayedNote(i * 250_000, 60 + i))
    assert f.rate == pytest.approx(0.9)
    g = Follower(expected)
    assert g.hear(PlayedNote(10_000, 99))  # wrong key, right time: still advances
    assert g.position == 1
    h = Follower(expected, wrong_notes=False)  # a microphone: a wrong key is another sound
    assert not h.hear(PlayedNote(10_000, 99)) and h.position == 0
    assert h.hear(PlayedNote(20_000, 60)) and h.position == 1


def test_follower_keeps_a_pianist_who_starts_late_plays_slowly_and_misses_a_note():
    """As a person on the Play page does: the first key a second late (and a network
    away), 60% slower than written, one note left out. Each used to lose the pianist
    for good, and the bottles played on at the written tempo."""
    beat = 667_000
    expected = [Expected(i * beat, 60 + i % 5, 1) for i in range(16)]

    def follow(start_us: int, slower: float, missed: set[int]) -> Follower:
        f = Follower(expected)
        for i in range(16):
            if i not in missed:
                assert f.hear(PlayedNote(start_us + round(i * beat * slower), 60 + i % 5)), i
        return f

    assert follow(1_000_000, 1.3, set()).rate == pytest.approx(1.3, abs=0.01)
    assert follow(0, 1.6, {3}).rate == pytest.approx(1.6, abs=0.01)  # the slowest it follows
    # twice as slow, the second key a little later still: it is still the second note
    late = follow(0, 2.0, set())
    assert late.rate == pytest.approx(2.0) and late.position == 16
    f = Follower(expected)
    f.hear(PlayedNote(0, 60))
    f.hear(PlayedNote(round(beat * 2.0) + 30_000, 61))
    assert f.position == 2 and f.rate == pytest.approx(2.0)
    assert follow(300_000, 1.2, {3, 9}).position == 16


def test_the_keys_of_a_chord_are_one_onset_not_the_next_notes():
    """Each key heard after the chord's first moves nothing, though the next note may be on
    it; a key of the chord that was missed is the next note's once that is due."""
    beat = 500_000
    chords = [Expected(i * beat, p, 1) for i in range(4) for p in (48, 64)]
    f = Follower(chords)
    for i in range(4):
        assert f.hear(PlayedNote(i * beat, 64)) and not f.hear(PlayedNote(i * beat + 20_000, 48))
        assert f.position == 2 * (i + 1)
    assert f.rate == 1.0
    g = Follower(chords)
    assert g.hear(PlayedNote(0, 64))  # its 48 is never played
    assert g.hear(PlayedNote(beat, 48)) and g.position == 4


def test_the_bottles_hold_back_while_the_pianist_is_late_on_a_note():
    """A bottle note after the pianist's next note waits as long as they are late on it,
    up to that note's window; one before it does not."""
    beat = 500_000
    f = Follower([Expected(i * 2 * beat, 60, 1) for i in range(4)])  # the pianist: every 2 beats
    assert f.hear(PlayedNote(0, 60))
    assert f.due(beat, now_us=1_300_000) == beat  # before their next note: on time
    assert f.due(3 * beat, now_us=1_300_000) == 3 * beat + 300_000  # they are 0.3 s late
    assert f.due(3 * beat, now_us=9_000_000) == 3 * beat + 2 * beat  # missed: at most a gap


def test_max_speed_up_comes_from_robot_slack():
    # On the slow test carriage (helpers.SLOW_BOTTLES):
    # C5 -> C6 needs 0.547 s with margin; at 109 bpm a beat is 0.550 s: almost no slack.
    tight = make_song(robot=[(1, 1, 1, "C5"), (1, 2, 1, "C6")], tempo=109)
    assert max_speed_up(tight, SLOW_BOTTLES, part="robot") == pytest.approx(1.0, abs=0.01)
    # E5 -> G5 needs 0.267 s; a beat at 160 bpm is 0.375 s, so the robot can go 1.40x faster.
    loose = make_song(robot=[(1, 1, 1, "E5"), (1, 2, 1, "G5")], tempo=160)
    assert max_speed_up(loose, SLOW_BOTTLES, part="robot") == pytest.approx(1.40, abs=0.01)


def perform_with(pianist):
    rig = SimulatedRig(ROBOT)
    perf = perform(
        SCORE,
        one_rig(SCORE, [rig]),
        VirtualClock(1_000_000),
        instruments=in_use(ROBOT, PIANO),
        keys=pianist,
        mode="follow",
    )
    rig.run()
    return perf, rig


@pytest.mark.parametrize("args", [{"stretch": 1.15}, {"stretch": 0.9}, {"accelerate": -0.01}])
def test_robot_stays_with_a_pianist_who_changes_tempo(args):
    pianist = TempoPianist(**args)
    perf, rig = perform_with(pianist)
    assert rig.faults == []
    robot = [s.t_us for s in rig.sounds]
    piano = [p.t_us for p in pianist.played]
    assert len(robot) == len(piano) == 32
    errors = [abs(r - p) for r, p in zip(robot[4:], piano[4:], strict=True)]  # after 1 bar
    assert statistics.median(errors) < 40_000, errors
    assert max(errors) < 120_000


def test_without_follow_the_robot_drifts_away():
    rig = SimulatedRig(ROBOT)
    perf = perform(
        SCORE, one_rig(SCORE, [rig]), VirtualClock(1_000_000), instruments=in_use(ROBOT, PIANO)
    )
    rig.run()
    pianist = TempoPianist(stretch=1.15)
    pianist.begin(perf.as_written())
    drift = abs(rig.sounds[-1].t_us - pianist.schedule[-1].t_us)
    assert drift > 2_000_000  # over 2 s apart by the end of 8 bars


def test_cli_follow(tmp_path, capsys):
    from duet.studio.cli import main

    score = tmp_path / "s.json"
    score.write_text(SCORE.to_json())
    assert main(["play", str(score), "--sim", "--follow", "--stretch", "1.25"]) == 0
    out = capsys.readouterr().out
    assert "tempo now 8" in out and "faults: 0" in out  # about 80% of written
