"""Checking the listeners on recordings of the Record step's script (duet.listener.recording,
duet.listener.hearing_check, ``duet hearing-check``): the script, a recording's labels and
the scores, on synthetic recordings (tests/hearing_recordings.py), and every recording in
tests/data/hearing heard at least as well as when it was added (docs/testing.md)."""

import json
from pathlib import Path

import numpy as np
import pytest

from duet.instruments.profile import robot_profile
from duet.listener.hearing_check import (
    Heard,
    Report,
    bottle_times,
    check,
    report_text,
    score,
)
from duet.listener.recording import (
    BETWEEN_MS,
    PRESS_MS,
    SCRIPT,
    Played,
    Recording,
    RecordingError,
    Struck,
    Tape,
    script_view,
)
from duet.music.pitch import HEARD_RANGE
from duet.rig_sim.firmware_ears import firmware_heard
from duet.studio.cli import main
from hearing_recordings import (
    C3,
    RATE,
    SILENCE,
    THIN_C3,
    chord_step,
    key_step,
    learned,
    regression,
    synthetic,
)

DATA = Path(__file__).parent / "data" / "hearing"
C4, E4, G4, C5, G5 = 60, 64, 67, 72, 79


def scores(recording: Recording, **others) -> dict:
    return {s.ears: s for s in check(recording, others).scores}


def results(score) -> list[tuple[int, str]]:
    return [(k.pitch, k.result) for k in score.keys]


# The script -------------------------------------------------------------------------


def test_the_script_lights_every_key_a_microphone_names_then_chords_then_the_room():
    low, high = HEARD_RANGE
    keys = [s for s in SCRIPT if s.kind == "key"]
    assert [s.pitches for s in keys] == [(p,) for p in range(low, high + 1)]  # lowest first
    chords = [s for s in SCRIPT if s.kind == "chord"]
    assert {len(s.pitches) for s in chords} == {2, 3}
    assert [s.kind for s in SCRIPT] == ["key"] * len(keys) + ["chord"] * len(chords) + ["silence"]
    assert SCRIPT[-1].bottles == ()  # the room alone, even with bottles


def test_the_script_s_bottles_try_each_case_on_the_rig_s_bottles():
    robot = robot_profile()
    cues = [(s, c) for s in SCRIPT for c in s.bottles]
    assert all(robot.bottle_index(c.pitch) is not None for _, c in cues)
    cases = {c.case for _, c in cues}
    assert {"between keys", "as the key is played", "on the key's note"} <= cases
    assert any("octave" in c for c in cases) and any("chord" in c for c in cases)
    for step, cue in cues:
        assert cue.at_ms < step.ms + 500  # before the next step lights
        if cue.case == "between keys":
            assert cue.at_ms == BETWEEN_MS > step.ms  # in the dark
        if cue.case == "on the key's note":
            assert step.pitches == (cue.pitch,) and cue.at_ms == PRESS_MS


def test_the_page_plays_the_script_as_it_is_defined():
    view = script_view()
    assert [tuple(s["pitches"]) for s in view["steps"]] == [s.pitches for s in SCRIPT]
    assert [[b["pitch"] for b in s["bottles"]] for s in view["steps"]] == [
        [c.pitch for c in s.bottles] for s in SCRIPT
    ]


# A recording's labels ----------------------------------------------------------------


def test_a_recording_keeps_its_sound_and_labels_in_one_zip():
    made = regression()
    kept = Recording.from_zip(made.to_zip())
    assert np.array_equal(kept.sound, made.sound) and kept.rate == RATE
    assert kept.played == made.played and kept.bottles == made.bottles
    assert kept.keyboard == made.keyboard and kept.keyboard.knows(C3)
    assert (kept.device_id, kept.robot, kept.commit) == ("piano-1", "bottles-v1", "abc123")
    labels = made.labels()
    assert [p["kind"] for p in labels["played"]] == ["key", "key", "silence"]
    with pytest.raises(RecordingError):
        Recording.from_zip(b"not a zip")


def test_the_tape_keeps_the_sound_on_its_timeline_and_each_mark_on_it():
    tape = Tape(rate=1000, max_s=1.0)
    tape.lit(key_step(C4), hub_us=5_000_000)  # before the first sound: on its timeline too
    tape.add(np.full(100, 0.5, np.float32), 5_100_000)
    tape.add(np.full(100, 0.5, np.float32), 5_300_000)  # 100 ms lost on the way
    tape.struck(C5, hub_us=5_250_000)
    tape.lit(SILENCE, hub_us=5_350_000)
    tape.add(np.full(900, 0.5, np.float32), 5_400_000)  # past the cap
    assert tape.full
    made = tape.recording(with_bottles=True, device_id="d", robot="bottles-v1", keyboard=None,
                          commit=None)  # fmt: skip
    assert made.sound.size == 1000 and made.sound[150] == 0 and made.sound[250] == 16384
    assert made.played == (
        Played(key_step(C4), (C4,), -0.1, 0.25),
        Played(SILENCE, (), 0.25, 1.0),
    )
    assert made.bottles == (Struck(C5, 0.15, key_step(C4)),)


# Scoring -----------------------------------------------------------------------------


def test_a_thin_c3_is_heard_only_by_the_learned_keyboard():
    """A C3 whose odd overtones are weak: as a typical piano's, wait mode misses it and
    naming names it C4; with the keyboard's learned sound, both hear C3."""
    recording = synthetic(
        [key_step(C3), SILENCE], with_bottles=False, thin_keys=THIN_C3,
        keyboard=learned(C3, THIN_C3),
    )  # fmt: skip
    by = scores(recording)
    assert results(by["wait mode (typical piano)"]) == [(C3, "missed")]
    (named,) = by["naming (typical piano)"].keys
    assert (named.result, named.heard_as) == ("other", (C4,))
    for ears in ("wait mode (learned keyboard)", "naming (learned keyboard)"):
        (key,) = by[ears].keys
        assert key.result == "heard" and 0 < key.after_ms < 400, ears
    assert by["naming (learned keyboard)"].in_silence == ()


def test_a_recording_without_a_learned_keyboard_is_heard_as_a_typical_piano():
    recording = synthetic([key_step(C4), chord_step((60, 64, 67)), SILENCE], with_bottles=False)
    by = scores(recording)
    assert list(by) == ["wait mode (typical piano)", "naming (typical piano)"]
    assert results(by["wait mode (typical piano)"]) == [(c, "heard") for c in (C4, C4, E4, G4)]
    assert results(by["naming (typical piano)"])[0] == (C4, "heard")
    assert "Learned keyboard: none in the recording" in report_text(check(recording))


def test_a_bottle_on_the_key_s_note_as_it_is_played_is_seen():
    """C5 with a bottle on C5 as it is played: what the listeners make of it is said, and
    a key heard at a bottle's moment is marked so."""
    recording = synthetic([key_step(C5), SILENCE], with_bottles=True)
    (bottle,) = recording.bottles
    assert bottle.pitch == C5
    for s in check(recording).scores:
        (key,) = s.keys
        (said,) = s.bottles
        assert said.case == "on the key's note"
        if key.result == "heard":
            assert key.at_bottle
        assert said.taken_as in ((), (C5,))


def test_a_bottle_between_keys_is_not_taken_for_the_pianist_by_the_hub():
    recording = synthetic([key_step(C3), key_step(52), SILENCE], with_bottles=True)
    by = scores(recording)
    for ears in ("wait mode (typical piano)", "naming (typical piano)"):
        bottles = {b.case: b for b in by[ears].bottles}
        assert bottles["between keys"].taken_as == (), ears


def test_a_note_named_at_a_bottle_s_moment_not_lit_is_the_bottle_taken():
    recording = synthetic([key_step(C3), SILENCE], with_bottles=True)
    (bottle,) = recording.bottles
    heard = Heard(named=[Report(bottle.at_s + 0.01, G5, bottle.at_s + 0.1)])
    scored = score("ears", recording, heard, recording.bottles, waiting=False)
    assert scored.bottles[0].taken_as == (G5,) and results(scored) == [(C3, "missed")]
    heard = Heard(named=[Report(recording.played[1].from_s + 1, C4, None)])
    scored = score("ears", recording, heard, recording.bottles, waiting=False)
    assert scored.in_silence == (C4,) and scored.totals()["in_silence"] == 1


def test_the_speaker_s_delay_is_found_in_the_bottles_onsets():
    """The Hub stamps each bottle as the page tells it; the speaker sounds it later. The
    bottles' onsets give the delay, and the bottles are moved to them; a bottle on a lit
    key's note is not looked for, and moves by the delay."""
    steps = [key_step(C3), key_step(52), key_step(C4), SILENCE]
    late = synthetic(steps, with_bottles=True, speaker_delay_s=0.15)
    times = bottle_times(late)
    assert times.moved and times.delay_s == pytest.approx(0.15, abs=0.02)
    assert times.onsets == 2  # the C5 an octave over C4 is not looked for
    for stamped, moved in zip(late.bottles, times.bottles, strict=True):
        assert moved.at_s - stamped.at_s == pytest.approx(0.15, abs=0.02)
    assert "moved by the speaker's delay" in report_text(check(late))
    on_time = bottle_times(synthetic(steps, with_bottles=True))
    assert not on_time.moved and on_time.bottles == synthetic(steps, with_bottles=True).bottles


def test_the_command_reports_each_listener_and_saves_their_totals(tmp_path, capsys):
    path = tmp_path / "recording.zip"
    path.write_bytes(regression().to_zip())
    assert main(["hearing-check", str(path), "--totals", str(tmp_path / "totals.json")]) == 0
    out = capsys.readouterr().out
    assert "wait mode (learned keyboard):" in out and "C3 heard" in out
    assert "The rig's own ears: not run" in out
    totals = json.loads((tmp_path / "totals.json").read_text())
    assert totals["naming (typical piano)"]["other"] == 1  # C3 heard as C4
    (tmp_path / "bad.zip").write_bytes(b"x")
    assert main(["hearing-check", str(tmp_path / "bad.zip")]) == 2


def test_the_rig_s_own_ears_are_scored_the_same_two_ways(firmware_cli):
    recording = regression()
    rig = firmware_heard(firmware_cli, recording)
    by = scores(recording, **{"rig": rig})
    assert results(by["rig, wait mode"]) == [(C3, "missed"), (C5, "heard")]
    assert by["rig, naming"].keys[0].result == "other"  # the rig's ears learn no keyboard


# Regression: each recording in tests/data/hearing ---------------------------------------

RECORDINGS = sorted(DATA.glob("*.zip"))


@pytest.mark.parametrize("path", RECORDINGS, ids=[p.stem for p in RECORDINGS])
def test_each_kept_recording_is_heard_at_least_as_well_as_when_it_was_added(path):
    kept = json.loads(path.with_suffix(".totals.json").read_text())
    now = {s.ears: s.totals() for s in check(Recording.from_zip(path.read_bytes())).scores}
    assert set(now) == set(kept)
    for ears, was in kept.items():
        is_ = now[ears]
        assert is_["heard"] >= was["heard"], ears
        assert is_["bottles_taken"] <= was["bottles_taken"], ears
        assert is_["in_silence"] <= was["in_silence"], ears


def test_the_regression_recording_is_the_synthetic_one():
    """tests/data/hearing's synthetic recording is ``regression()``'s, as made now: its
    learned keyboard to the last digits a machine's arithmetic may change."""
    kept = Recording.from_zip((DATA / "synthetic-thin-c3-with-bottles.zip").read_bytes())
    made = regression()
    assert np.array_equal(kept.sound, made.sound)
    was, now = kept.labels(), made.labels()
    assert {**was, "keyboard": None} == {**now, "keyboard": None}
    for pitch, key in was["keyboard"]["keys"].items():
        assert key == pytest.approx(now["keyboard"]["keys"][pitch], rel=1e-9)
