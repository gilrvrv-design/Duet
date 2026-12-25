from pathlib import Path

import pytest

from duet.record import Expected
from duet.teacher.grading import Grade, Report
from duet.teacher.pedagogy import SkillModel, current_step, note_features, step_passes, teach_song
from helpers import make_song


def report(score, results):
    from duet.music.timing import timed_events

    grades = [
        Grade(Expected(round(t.start_s * 1e6), t.event.pitch, t.event.bar), r)
        for t, r in zip(timed_events(score, "pianist"), results, strict=True)
    ]
    return Report(grades, [], part="pianist")


EASY = make_song(pianist=[(b, 1, 4, "C4") for b in range(1, 9)], tempo=60)
JUMPY = make_song(
    pianist=[
        (b, beat, 1, p)
        for b in range(1, 5)
        for beat, p in ((1, "C4"), (2, "G4"), (3, "F#4"), (4, "D4"))
    ],
    tempo=60,
)


def test_note_features():
    feats = note_features(JUMPY, "pianist")
    assert feats[0] == {"steps"}
    assert "jump7" in feats[1]  # C4 -> G4
    assert "black_keys" in feats[2]  # F#4
    assert "jump5" not in feats[2]  # G4 -> F#4 is one step
    chords = make_song(
        pianist=[(1, 1, 2, "C4"), (1, 1, 2, "E4"), (1, 1, 2, "G4"), (1, 2.5, 1, "D4")]
    )
    feats = note_features(chords, "pianist")
    assert all("big_chords" in f for f in feats[:3]) and "offbeats" in feats[3]


def test_mastery_grows_with_evidence_and_unlocks_levels():
    model = SkillModel()
    assert model.level == 1 and model.next_request()[0] == 2
    newly = model.update(EASY, report(EASY, ["hit"] * 8))
    assert newly == ["steps"]
    assert model.skills["steps"].mastery == (8 + 1) / (8 + 2)
    offbeat = make_song(
        pianist=[
            (b, beat, 1, p) for b in range(1, 5) for beat, p in ((1, "C4"), (1.5, "D4"), (3, "G4"))
        ],
        tempo=60,
    )
    assert model.update(offbeat, report(offbeat, ["hit"] * 12)) == []  # 4 tries: not yet sure
    assert model.level == 1
    model.update(offbeat, report(offbeat, ["hit"] * 12))  # 8 tries: now it counts
    assert model.level == 2  # offbeats and five-key jumps mastered
    level, focus = model.next_request()
    assert level == 3 and focus in {
        "black keys",
        "two notes at once",
        "quicker notes",
        "jumps of up to seven keys",
    }


def test_mistakes_point_at_the_weak_feature():
    model = SkillModel()
    results = ["hit", "hit", "missed", "hit"] * 4  # always misses the black key
    model.update(JUMPY, report(JUMPY, results))
    assert model.skills["black_keys"].mastery < 0.2
    assert model.skills["jump7"].known is False  # only 4 tries so far
    assert model.skills["steps"].mastery > 0.7


def test_composition_request_carries_the_focus():
    from duet.songwriter.compose import CompositionRequest
    from duet.songwriter.compose.prompts import request_message

    request = CompositionRequest(prompt="x", focus="black keys")
    text = request_message(
        "x",
        difficulty=3,
        bars=4,
        lead="bot",
        pianist_range=("C4", "C5"),
        tempo_bpm=None,
        time_signature=None,
        focus=request.focus,
    )
    assert "Practice focus: include a few black keys" in text


def test_teach_me_this_song():
    from duet.songwriter.audio.pipeline import NoteEvent, Transcription, transcription_to_midi

    tune = [55, 55, 62, 62, 64, 64, 62, 60, 60, 59, 59, 57, 57, 55]
    t = Transcription(
        [NoteEvent(i * 0.6, i * 0.6 + 0.5, p) for i, p in enumerate(tune)],
        100,
        "G major",
        9,
        "test",
    )
    path = teach_song(transcription_to_midi(t), target_level=2, title="Twinkle")
    # a tune alone: no left hand to make harder, so no second level
    assert [(s.difficulty, s.tempo_factor) for s in path.steps] == [(1, 0.7), (1, 1.0)]
    assert path.steps[0].song.meta.tempo_bpm == 70 and path.steps[1].song.meta.tempo_bpm == 100
    notes = len(path.steps[0].song.part_events("pianist"))
    assert not step_passes(report(path.steps[0].song, ["missed"] * notes))
    assert step_passes(report(path.steps[0].song, ["hit"] * notes))
    assert current_step([True, False]) == 1 and current_step([True, True]) is None


def test_a_song_with_a_left_hand_is_taught_a_level_at_a_time():
    midi = Path(__file__).parents[1] / "examples" / "originals" / "brahms-lullaby.mid"
    path = teach_song(midi, target_level=2, title="Lullaby")
    assert [s.difficulty for s in path.steps] == [1, 1, 2, 2]
    easy, medium = (len(path.steps[i].song.part_events("pianist")) for i in (0, 2))
    assert easy < medium


def test_cli_teach(tmp_path, monkeypatch):
    import soundfile

    from duet.studio.cli import main
    from helpers import hearing, synth

    wav = tmp_path / "song.wav"
    tune = [(p, i * 0.5, 0.45) for i, p in enumerate([60, 64, 67, 72, 67])]
    monkeypatch.setattr("duet.studio.api.transcriber.transcriber_from_env", lambda: hearing(tune))
    soundfile.write(wav, synth(tune), 22050)
    assert main(["teach", str(wav), "--target", "2", "--out", str(tmp_path / "lesson")]) == 0
    files = sorted(p.name for p in (tmp_path / "lesson").iterdir())
    assert files == [
        "01-level1-70pct.json",
        "02-level1-100pct.json",
    ]


def test_a_skill_comes_from_a_graded_part():
    with pytest.raises(ValueError, match="grading a part"):
        SkillModel().update(EASY, Report([], []))


def test_a_jump_is_from_the_same_hand_s_last_note():
    tune = [(1, beat, 1, p) for beat, p in ((1, "C5"), (2, "D5"), (3, "C5"), (4, "D5"))]
    features = note_features(make_song(pianist=[*tune, (1, 2.5, 2, "C3")], tempo=60), "pianist")
    assert not any(f & {"jump5", "jump7", "jump12"} for f in features)
