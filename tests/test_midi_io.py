import mido
import pytest

from duet.music.song import load_song
from duet.songwriter.midi_io import (
    arrange_midi_file,
    read_midi,
    save_midi,
    song_to_midi,
    song_to_midi_bytes,
)
from helpers import make_song, timed_midi


def notes(score):
    return sorted((e.part, e.bar, e.beat, e.dur, e.pitch, e.vel) for e in score.events)


@pytest.mark.parametrize("signature", [(4, 4), (3, 4), (6, 8)])
def test_round_trip(signature, tmp_path):
    score = make_song(
        robot=[(1, 1, 1, "E5"), (1, 2.5, 0.5, "G5"), (2, 1, 2, "C6")],
        pianist=[(1, 1, 2, "C4"), (1, 1, 2, "G4"), (2, 2, 1, "F4")],
        tempo=96,
        time_signature=signature,
        title="Round trip",
    )
    path = tmp_path / "duet.mid"
    save_midi(score, path)
    back = read_midi(path)[0]
    assert notes(back) == notes(score)
    assert back.meta.tempo_bpm == pytest.approx(96)
    assert back.meta.time_signature == signature
    assert read_midi(song_to_midi_bytes(score), title="X")[0].meta.title == "X"


def test_export_layout():
    data = make_song(robot=[(1, 1, 1, "C5")], pianist=[(2, 1, 1, "C4")]).to_dict()
    data["sections"] = [{"name": "A", "bars": [1, 2]}]
    data["turns"] = [{"bars": [2, 2], "lead": "pianist"}]
    midi = song_to_midi(load_song(data))
    assert midi.type == 1 and len(midi.tracks) == 3
    markers = [m.text for m in midi.tracks[0] if m.type == "marker"]
    assert markers == ["section:A", "lead:pianist"]
    robot_on = [m for m in midi.tracks[1] if m.type == "note_on"]
    assert robot_on[0].channel == 0 and robot_on[0].note == 72
    tempo = next(m for m in midi.tracks[0] if m.type == "set_tempo")
    assert tempo.tempo == 500_000  # 120 bpm


def _file(*tracks, ticks=480):
    midi = mido.MidiFile(type=1, ticks_per_beat=ticks)
    for name, pitches in tracks:
        track = mido.MidiTrack()
        if name:
            track.append(mido.MetaMessage("track_name", name=name))
        for chord in pitches:
            for p in chord:
                track.append(mido.Message("note_on", note=p, velocity=64, time=0))
            for i, p in enumerate(chord):
                track.append(
                    mido.Message("note_off", note=p, velocity=0, time=ticks if i == 0 else 0)
                )
        midi.tracks.append(track)
    return midi


def test_unnamed_tracks_highest_goes_to_robot():
    score = read_midi(_file((None, [[48], [50]]), (None, [[76], [79]])))[0]
    assert [e.pitch for e in score.part_events("robot")] == [76, 79]
    assert [e.pitch for e in score.part_events("pianist")] == [48, 50]


def test_named_tracks_win():
    score = read_midi(_file(("Robot", [[48]]), ("Pianist", [[76]])))[0]
    assert [e.pitch for e in score.part_events("robot")] == [48]


def test_single_track_skyline_split():
    score = read_midi(_file((None, [[60, 64, 72], [62, 74]])))[0]
    assert [e.pitch for e in score.part_events("robot")] == [72, 74]
    assert sorted(e.pitch for e in score.part_events("pianist")) == [60, 62, 64]


def test_quantize_and_running_status_note_on_zero():
    midi = mido.MidiFile(ticks_per_beat=480)
    track = mido.MidiTrack(
        [
            mido.Message("note_on", note=72, velocity=90, time=10),
            mido.Message("note_on", note=72, velocity=0, time=470),
        ]
    )
    midi.tracks.append(track)
    score = read_midi(midi, quantize_beats=0.25)[0]
    (event,) = score.events
    assert (event.beat, event.dur, event.vel) == (1.0, 1.0, 90)


# A melody note held for a bar over a broken chord below it, then a step up.
HELD = timed_midi(
    (0, 4, 64), (0, 1, 48), (1, 1, 55), (2, 1, 52), (3, 1, 55), (4, 4, 65), (4, 4, 53)
)


def test_the_line_split_gives_the_pianist_the_tune_and_the_bottles_another_line():
    top = read_midi(HELD)[0]
    assert [e.pitch for e in top.part_events("robot")] == [64, 55, 52, 55, 65]
    arranged, warnings = arrange_midi_file(HELD)
    line = arranged.written
    right = [e.pitch for e in line.part_events("pianist") if e.pitch >= 64]
    assert right == [64, 65]  # E4 F4, as written: C major already
    assert warnings == []
    bottles = line.part_events("robot")
    assert bottles and all(e.pitch % 12 not in (4, 5) for e in bottles if e.beat == 1)


def test_the_piano_rests_in_a_bar_with_no_notes():
    gap = timed_midi((0, 2, 72), (8, 2, 79))  # bars 1 and 3
    duet = arrange_midi_file(gap)[0].written
    assert {e.bar for e in duet.part_events("pianist")} == {1, 3}
    assert {e.bar for e in duet.part_events("robot")} == {1, 3}
