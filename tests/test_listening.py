from dataclasses import dataclass
from types import SimpleNamespace
from typing import ClassVar

import pytest

from duet.conductor.perform import State, VirtualClock, one_rig, perform
from duet.instruments.profile import keyboard_profile, robot_profile
from duet.listener.listening import (
    MIDI_POLL_US,
    MicrophoneKeys,
    MidiKeys,
    ScriptedPianist,
    SimulatedPianist,
    VirtualPianist,
    wait_for_pitches,
)
from duet.orchestrator.performers import in_use
from duet.record import Expected, PlayedNote
from duet.rig_sim.rig import SimulatedRig
from duet.teacher.grading import ON_THE_BEAT, final, grade, graded_for_good, strictness
from helpers import make_song

ROBOT, PIANO = robot_profile(), keyboard_profile()


def expected(*notes):
    return [Expected(t * 1000, p, bar) for t, p, bar in notes]


def played(*notes):
    return [PlayedNote(t * 1000, p) for t, p in notes]


def test_grading_categories():
    exp = expected((0, 60, 1), (500, 62, 1), (1000, 64, 2), (1500, 65, 2), (2000, 67, 3))
    report = grade(
        exp,
        played((30, 60), (300, 62), (1050, 66), (2600, 67), (2900, 72)),
    )
    assert [g.result for g in report.grades] == ["hit", "early", "wrong", "missed", "missed"]
    assert report.grades[1].offset_ms == -200
    assert report.grades[2].played_pitch == 66
    assert [p.pitch for p in report.extras] == [67, 72]  # 600 ms late is too late to count
    assert report.accuracy == pytest.approx(0.4)
    assert report.hardest_bars() == [2, 3]


def test_a_wrong_key_while_a_note_is_due_makes_it_wrong_even_if_the_right_one_follows():
    exp = expected((0, 60, 1), (500, 62, 1))
    report = grade(exp, played((-50, 61), (40, 60), (500, 62), (520, 64)))
    assert [g.result for g in report.grades] == ["wrong", "hit"]  # 64 came after 62: extra
    assert [p.pitch for p in report.extras] == [64]


@pytest.mark.parametrize("mode", ["wait", "play", "follow"])
def test_a_key_heard_with_its_octave_is_right_whichever_comes_first(mode):
    """Basic Pitch may name A3 and A4 when A3 alone is played, the octave a moment before."""
    note, strict = [Expected(1_000_000, 57, 1, from_us=0)], strictness(mode, 500_000)
    for octave_ms in (-50, -11, 11):
        report = grade(note, played((1060, 57), (1060 + octave_ms, 69)), strict)
        assert [g.result for g in report.grades] == ["hit"]
        assert [p.pitch for p in report.extras] == [69]
    apart = grade(note, played((1060, 57), (1009, 69)), strict)  # before it, not with it
    assert [g.result for g in apart.grades] == ["wrong"]
    alone = grade(note, played((1060, 69)), strict)  # the octave is no answer for the key
    assert [g.result for g in alone.grades] == ["wrong"]


@pytest.mark.parametrize("octave_ms", [-20, 20])
@pytest.mark.parametrize("mode", ["wait", "play", "follow"])
def test_a_key_s_octave_is_not_the_next_note_s_wrong_key_either(mode, octave_ms):
    notes = expected((1000, 57, 1), (1250, 60, 1))
    heard = played((1010 + octave_ms, 69), (1010, 57), (1260, 60))
    report = grade(notes, heard, strictness(mode, 500_000))
    assert [g.result for g in report.grades] == ["hit", "hit"]
    assert [p.pitch for p in report.extras] == [69]


def test_a_wrong_key_in_a_chord_is_the_wrong_one_of_the_key_not_played():
    report = grade(expected((0, 60, 1), (0, 64, 1)), played((10, 60), (15, 65)))
    assert [g.result for g in report.grades] == ["hit", "wrong"]


def test_in_wait_mode_a_wrong_key_before_a_right_one_far_ahead_makes_it_wrong():
    """The note takes its key from long before it is due: a wrong key just before it is as
    wrong as one just before the note; one before the key could be the note's is not."""
    note = [Expected(5_000_000, 60, 1, from_us=1_000_000)]
    strict = strictness("wait", 500_000)
    wrong = grade(note, played((2000, 61), (2300, 60)), strict)
    assert [g.result for g in wrong.grades] == ["wrong"] and wrong.extras == []
    before = grade(note, played((900, 61), (1200, 60)), strict)
    assert [g.result for g in before.grades] == ["early"]


def test_a_chord_s_keys_are_each_right_not_wrong_for_the_other():
    report = grade(expected((0, 60, 1), (0, 64, 1)), played((10, 64), (20, 60)))
    assert [g.result for g in report.grades] == ["hit", "hit"]


def test_wait_mode_allows_a_beat_s_hesitation_and_never_misses():
    """The bottles wait: a note is due when they start to wait (its cue). Within a beat
    it is a hit, later it is late; a wrong key while waiting is wrong; not yet played, it
    is not yet decided."""
    wait = strictness("wait", beat_us=500_000)
    exp = expected((0, 60, 1), (1000, 62, 1), (3000, 64, 2), (5000, 65, 2))
    report = grade(exp, played((400, 60), (2700, 62), (3100, 66), (3300, 64)), wait)
    assert [g.result for g in report.grades] == ["hit", "late", "wrong", "missed"]
    decided = [final(g, now_us=9_000_000, strict=wait) for g in report.grades]
    assert decided == [True, True, True, False]  # the last is still waited for


def test_play_and_follow_grades_are_final_once_their_window_passes():
    (g,) = grade(expected((0, 60, 1)), []).grades
    assert g.result == "missed"
    assert not final(g, now_us=200_000, strict=ON_THE_BEAT)
    assert final(g, now_us=301_000, strict=strictness("play", beat_us=500_000))


def test_grades_as_the_pianist_plays_say_until_when_time_alone_settles_no_other():
    """Graded again before that time with nothing more heard, nothing more is settled:
    so a practice grades again only after it, or on a key or a note more."""
    notes = {e: i for i, e in enumerate(expected((0, 60, 1), (1000, 62, 1), (2000, 64, 2)))}
    heard = played((10, 60))
    settled, until = graded_for_good(notes, heard, "play", 500_000, now_us=500_000)
    assert settled == {0: "hit"}
    assert until == 1_000_000 + ON_THE_BEAT.window_ms * 1000  # the second note's window
    assert graded_for_good(notes, heard, "play", 500_000, now_us=until)[0] == settled
    assert graded_for_good(notes, heard, "play", 500_000, now_us=until + 1)[0] == {
        0: "hit",
        1: "missed",
    }
    assert graded_for_good(notes, heard, "wait", 500_000, now_us=500_000) == ({0: "hit"}, None)


def test_feedback_words():
    exp = expected((0, 60, 1), (500, 62, 1), (1000, 64, 2), (1500, 65, 2))
    late = grade(exp, played((60, 60), (560, 62), (1060, 64), (1560, 65)))
    assert late.feedback() == (
        "The pianist played 4 of 4 notes right (100%). The pianist tends to play 60 ms late."
    )
    rough = grade(exp, played((0, 60), (500, 62)))
    assert rough.feedback().startswith(
        "The pianist played 2 of 4 notes right (50%). Hardest: bar 2,"
    )
    assert grade([], []).accuracy == 1.0


SCORE = make_song(
    robot=[(1, 1, 1, "E5"), (1, 3, 1, "G5"), (2, 1, 1, "E5")],
    pianist=[(1, 2, 1, "C4"), (2, 2, 1, "G4")],
    tempo=60,
)


def run(keys):
    return run_in("wait", keys)


def run_in(mode, keys):
    rig = SimulatedRig(ROBOT)
    perf = perform(
        SCORE, one_rig(SCORE, [rig]), VirtualClock(), instruments=in_use(ROBOT, PIANO),
        keys=keys, mode=mode,
    )  # fmt: skip
    rig.run()
    return perf, rig


def test_wait_mode_takes_a_key_before_its_note_and_grades_it_early():
    """From when the rig took keys as its (``from_us``) a key is the note's: sooner than
    HIT_MS before its cue, early; from then, within a beat, a hit. One before is not."""
    wait = strictness("wait", beat_us=500_000)
    note = Expected(1_000_000, 60, 1, from_us=500_000)
    graded = lambda t_ms: grade([note], played((t_ms, 60)), wait).grades[0]  # noqa: E731
    assert (graded(600).result, graded(600).offset_ms) == ("early", -400)
    assert graded(500).result == "early"
    assert graded(1000).result == graded(900).result == "hit"  # on time, as in play mode
    assert graded(899).result == "early"
    assert graded(499).result == "missed"
    assert final(graded(600), now_us=600_000, strict=wait)  # an early key settles it


def test_wait_mode_takes_the_first_key_the_rig_took_not_the_nearest():
    wait = strictness("wait", beat_us=500_000)
    note = Expected(1_000_000, 60, 1, from_us=500_000)
    report = grade([note], played((600, 60), (1010, 60)), wait)
    assert report.grades[0].result == "early" and report.extras == [PlayedNote(1_010_000, 60)]


def test_wait_mode_never_counts_one_key_for_two_notes_on_it():
    """C4 C4: the second takes keys only once the first has ended (its ``from_us``), so
    the key that played the first, or one while it sounds, is not the second's."""
    wait = strictness("wait", beat_us=500_000)
    notes = [Expected(0, 60, 1, from_us=-500_000), Expected(500_000, 60, 1, from_us=500_000)]
    once = grade(notes, played((-200, 60)), wait)
    assert [g.result for g in once.grades] == ["early", "missed"]
    ringing = grade(notes, played((0, 60), (300, 60)), wait)
    assert [g.result for g in ringing.grades] == ["hit", "missed"]
    assert ringing.extras == [PlayedNote(300_000, 60)]


@dataclass
class EarlyPianist(ScriptedPianist):
    """Presses each note's key ``early_s`` before it is written, and gives up waiting
    after a second, should the rig wait on."""

    early_s: float = 0.0

    def begin(self, expected: list[Expected]) -> None:
        early = round(self.early_s * 1_000_000)
        presses = (PlayedNote(e.t_us - early, e.pitch) for e in expected)
        self.schedule = sorted(presses, key=lambda p: p.t_us)

    def wait_for(self, pitches, since_us, clock) -> int:
        return wait_for_pitches(self, pitches, since_us, clock, 1.0, MIDI_POLL_US)


@pytest.mark.parametrize("early_s", [0.0, 0.5, 1.0, 1.5, 3.0])
def test_wait_mode_goes_on_with_a_key_however_early_as_the_teacher_grades_it(early_s):
    """The rig takes a key pressed before its note, also before the note before it is due,
    and does not wait (it once took one only from a beat before, and waited on for a key
    the pianist had pressed). The teacher grades the key as the rig took it."""
    perf, rig = run(EarlyPianist(early_s=early_s))
    assert rig.faults == []
    assert perf.waited_us == 0
    report = grade(perf.expected_pianist(), perf.played, strictness("wait", perf.beat_us))
    results = {"hit"} if early_s == 0 else {"early"}
    assert {g.result for g in report.grades} == results


TWO_KEYS = make_song(pianist=[(1, 1, 1, "C4"), (1, 2, 1, "E4")], tempo=60)


def run_two_keys(keys, clock):
    return perform(
        TWO_KEYS, one_rig(TWO_KEYS, [SimulatedRig(ROBOT)]), clock,
        instruments=in_use(ROBOT, PIANO), keys=keys, mode="wait",
    )  # fmt: skip


def test_wait_mode_takes_two_midi_keys_both_pressed_before_the_first_is_due():
    """A MIDI port's messages carry no time: each key is heard as it is pressed, not both
    at the first note, where the second would seem pressed with it."""

    class Port:
        coming: ClassVar = [(3_600_000, 60), (3_900_000, 64)]  # C4 is due at 4.3 s

        def iter_pending(self):
            while self.coming and self.coming[0][0] <= clock.now_us():
                yield SimpleNamespace(type="note_on", note=self.coming.pop(0)[1], velocity=70)

    clock = VirtualClock()
    perf = run_two_keys(MidiKeys(Port(), timeout_s=1.0), clock)
    assert perf.waited_us == 0
    assert [p.t_us for p in perf.played] == [3_600_000, 3_900_000]


REPEATED = make_song(pianist=[(1, 1, 1, "C4"), (1, 2, 1, "C4")], tempo=60)  # back to back


def run_repeated(keys):
    return perform(
        REPEATED, one_rig(REPEATED, [SimulatedRig(ROBOT)]), VirtualClock(),
        instruments=in_use(ROBOT, PIANO), keys=keys, mode="wait",
    )  # fmt: skip


def test_wait_mode_takes_a_fresh_key_for_a_note_right_after_one_on_the_same_key():
    """C4 C4, back to back: a fresh press a little before the second is its own, once the
    rig no longer waits for the first (the learner is never left stuck)."""
    perf = run_repeated(EarlyPianist(early_s=0.05))
    report = grade(perf.expected_pianist(), perf.played, strictness("wait", perf.beat_us))
    assert [g.result for g in report.grades] == ["hit", "hit"]  # 50 ms: within HIT_MS
    assert perf.waited_us == 0


@dataclass
class OncePianist(EarlyPianist):
    """Presses only the first note's key, ``late_s`` after it."""

    late_s: float = 0.0

    def begin(self, expected: list[Expected]) -> None:
        first = min(expected, key=lambda e: e.t_us)
        self.schedule = [PlayedNote(first.t_us + round(self.late_s * 1_000_000), first.pitch)]


@pytest.mark.parametrize("late_s", [0.0, 0.3, 0.9])  # the pianist gives up after 1 s
def test_wait_mode_never_takes_the_key_that_answered_a_note_for_the_next_on_that_key(late_s):
    """Pressed once, however late (on the second's early light too): the second C4 waits
    for a key of its own, until the pianist gives up."""
    perf = run_repeated(OncePianist(late_s=late_s))
    report = grade(perf.expected_pianist(), perf.played, strictness("wait", perf.beat_us))
    assert [g.result for g in report.grades][1] == "missed"
    first, second = sorted(perf.keys_from_us.values())
    assert second > perf.played[0].t_us  # after the key that answered the first
    assert perf.waited_us == round(late_s * 1_000_000) + 1_000_000


@dataclass
class HeardPianist(EarlyPianist):
    """As a microphone hears the pianist: a note still sounding may seem pressed again."""

    counts_from = MicrophoneKeys.counts_from


@pytest.mark.parametrize(
    "last, due, from_ms",
    [
        ({60}, {64}, 1000),  # no attack of C4 is taken for E4
        ({60}, {41}, 1100),  # F2's 3rd overtone is C4
        ({60}, {72}, 1100),  # C5 is C4's 2nd
        ({60, 64}, {67, 71}, 1000),
        ({60, 64}, {67, 76}, 1100),
        (set(), {60}, 1000),  # the first note
    ],
)
def test_by_microphone_a_key_that_sounds_as_the_last_counts_once_its_attack_is_over(
    last, due, from_ms
):
    answered = (1_000_000, frozenset(last))
    since = MicrophoneKeys().counts_from(answered, (2_000_000, frozenset(due)), 0)
    assert since == from_ms * 1000


def test_wait_mode_by_microphone_takes_a_key_for_the_next_note_only_once_one_has_ended():
    """By microphone, the first C4 still sounding may be heard as pressed again: the
    second takes a key only from when the first ends as written, its own start here."""
    early = run_repeated(HeardPianist(early_s=0.05))
    first, second = sorted(early.keys_from_us.items())
    assert second[1] == early.due_us[second[0]]  # from its start, not from the key before
    report = grade(early.expected_pianist(), early.played, strictness("wait", early.beat_us))
    assert [g.result for g in report.grades] == ["hit", "missed"]
    assert early.waited_us == 1_000_000  # the 50 ms early key was not the second's


def test_wait_mode_shifts_everything_after_each_pianist_note():
    fixed, fixed_rig = run(None)
    waited, rig = run(SimulatedPianist(reaction_s=0.4))
    assert rig.faults == []
    assert waited.waited_us == 800_000  # two cues, 0.4 s each
    assert State.WAITING in waited.states
    shift = [w.t_us - f.t_us for w, f in zip(rig.sounds, fixed_rig.sounds, strict=True)]
    # Robot note before the first cue is unchanged; after cue 1 +0.4 s; after cue 2 +0.8 s.
    assert shift == [0, 400_000, 400_000]
    report = grade(waited.expected_pianist(), waited.played, strictness("wait", waited.beat_us))
    assert [g.result for g in report.grades] == ["hit", "hit"]  # 0.4 s: within a beat


def test_wait_mode_holds_the_bot_s_note_due_with_the_pianist_s_until_the_key():
    """A strike fires its latency before its bottle sounds: it waits with the note it
    sounds, so the bot's note due with the pianist's comes as soon as it can after the
    key (its strike's latency), not before it."""
    together = make_song(
        robot=[(1, 1, 1, "E5"), (1, 2, 1, "G5")], pianist=[(1, 2, 1, "C4")], tempo=60
    )
    rig = SimulatedRig(ROBOT)
    keys = SimulatedPianist(reaction_s=0.4)
    perf = perform(
        together,
        one_rig(together, [rig]),
        VirtualClock(),
        instruments=in_use(ROBOT, PIANO),
        keys=keys,
    )
    rig.run()
    assert rig.faults == []
    key = perf.played[0].t_us
    assert rig.sounds[1].t_us - key == round(ROBOT.striker.latency_ms * 1000)


def test_each_mode_grades_the_pianist_at_the_time_each_note_was_due():
    """Play mode: as planned. Wait mode: when the bottles began to wait for it, so a long
    hesitation is late. Nobody heard: nothing is due, nothing graded."""
    played_along, _ = run_in("play", SimulatedPianist(reaction_s=0.0))
    assert sorted(played_along.due_us.values()) == [p.t_us for _, p in played_along.pianist()]
    slow, _ = run_in("wait", SimulatedPianist(reaction_s=1.5))  # a beat is 1 s here
    report = grade(slow.expected_pianist(), slow.played, strictness("wait", slow.beat_us))
    assert [g.result for g in report.grades] == ["late", "late"]
    unheard, _ = run_in("play", None)
    assert unheard.due_us == {} and unheard.expected_pianist() == []


@pytest.mark.parametrize("mode", ["play", "wait", "follow"])
def test_the_virtual_pianist_plays_its_part_on_time_in_every_mode(mode):
    perf, rig = run_in(mode, VirtualPianist())
    assert rig.faults == []
    report = grade(perf.expected_pianist(), perf.played, strictness(mode, perf.beat_us))
    assert [g.result for g in report.grades] == ["hit", "hit"]
    assert report.extras == [] and perf.waited_us == 0
    # each key is held as long as its note is planned
    assert [n.dur_us for n in perf.played] == [p.dur_us for _, p in perf.pianist()]


def test_wait_mode_keeps_waiting_through_a_wrong_key():
    perf, rig = run(SimulatedPianist(reaction_s=0.4, wrong_first={0}))
    assert rig.faults == []
    report = grade(perf.expected_pianist(), perf.played, strictness("wait", perf.beat_us))
    assert [g.result for g in report.grades] == ["wrong", "hit"]  # a wrong key, then the right
    assert report.extras == []


def test_wait_mode_needs_every_key_of_a_chord():
    class Port:
        def __init__(self, notes):
            self.notes = notes

        def iter_pending(self):
            out, self.notes = self.notes, []
            return out

    clock = VirtualClock(1_000_000)
    note = lambda n: SimpleNamespace(type="note_on", note=n, velocity=70)  # noqa: E731
    keys = MidiKeys(Port([note(60), SimpleNamespace(type="note_on", note=64, velocity=0)]))
    keys.port.notes.append(note(67))
    assert keys.wait_for(frozenset({60, 67}), 0, clock) == 1_000_000
    timeout = MidiKeys(Port([note(60)]), timeout_s=0)
    assert timeout.wait_for(frozenset({60, 64}), 0, clock) == 1_000_000  # gives up, plays on


def test_cli_wait_mode_and_grade(tmp_path, capsys):
    import mido

    from duet.studio.cli import main

    score = tmp_path / "s.json"
    score.write_text(SCORE.to_json())
    assert main(["play", str(score), "--sim", "--wait", "--reaction", "0.2"]) == 0
    out = capsys.readouterr().out
    assert "waited 0.4 s" in out and "The pianist played 2 of 2 notes right (100%)" in out

    # A recording that starts 1 s late, plays C4 on time and G4 1.5 s late (missed).
    midi = mido.MidiFile(ticks_per_beat=480)
    track = mido.MidiTrack()
    track.append(mido.MetaMessage("set_tempo", tempo=1_000_000))  # 60 bpm: 480 ticks = 1 s
    for delta, note in ((960, 60), (2400, 67)):
        track.append(mido.Message("note_on", note=note, velocity=80, time=delta))
        track.append(mido.Message("note_off", note=note, velocity=0, time=240))
    midi.tracks.append(track)
    played = tmp_path / "played.mid"
    midi.save(played)
    assert main(["grade", str(score), str(played)]) == 0
    out = capsys.readouterr().out
    assert "bar 2: missed" in out and "The pianist played 1 of 2 notes right (50%)" in out


def test_a_page_s_keys_are_heard_when_pressed_not_when_listened_to():
    """Wait mode listens only at its cues: a key pressed long before one keeps its time."""
    from duet.listener.listening import BrowserKeyboard

    clock = VirtualClock()
    page = BrowserKeyboard(clock)
    page.press(59, 80)  # before the performance: not heard
    with page.keys() as keys:
        clock.t_us = 1_000_000
        page.press(60, 90)
        clock.t_us = 3_000_000  # the cue, two seconds later
        heard = keys.poll(clock)
    assert [(n.t_us, n.pitch, n.velocity) for n in heard] == [(1_000_000, 60, 90)]


def test_a_page_s_key_keeps_the_time_the_page_gives_it_within_reason():
    """The page sends when it pressed a key, so the network's delay is not the pianist's;
    a time to come is now, and one too long ago is KEY_AGE_US ago."""
    from duet.listener.listening import KEY_AGE_US, BrowserKeyboard

    clock = VirtualClock()
    page = BrowserKeyboard(clock)
    with page.keys() as keys:
        clock.t_us = 5_000_000
        page.press(60, 80, at_us=4_900_000)
        page.press(62, 80, at_us=6_000_000)
        page.press(64, 80, at_us=1_000_000)
        page.press(65, 80)
        heard = keys.poll(clock)
    assert [n.t_us for n in heard] == [4_900_000, 5_000_000, 5_000_000 - KEY_AGE_US, 5_000_000]
