import subprocess

import numpy as np
import pytest
import soundfile

from duet.songwriter.audio.analysis import estimate_key, estimate_tempo, quantize
from duet.songwriter.audio.io import AudioError, load_audio
from duet.songwriter.audio.melody import PyinTranscriber
from duet.songwriter.audio.notes import NoteEvent
from duet.songwriter.audio.pipeline import (
    Transcription,
    transcribe,
    transcribe_file,
    transcription_to_midi,
)
from helpers import synth

SR = 22050
TUNE = [(72, 0.0, 0.45), (76, 0.5, 0.45), (79, 1.0, 0.45), (84, 1.5, 0.9)]


def test_melody_transcription_finds_pitches_and_timing():
    notes = PyinTranscriber().transcribe(synth(TUNE), SR)
    assert [n.pitch for n in notes] == [72, 76, 79, 84]
    for found, (_, start, dur) in zip(notes, TUNE, strict=True):
        assert found.start_s == pytest.approx(start, abs=0.05)
        assert found.duration_s == pytest.approx(dur, abs=0.08)
        assert found.confidence > 0.5


def test_repeated_notes_are_split():
    repeated = [(74, 0.0, 0.3), (74, 0.4, 0.3), (74, 0.8, 0.3)]
    assert [n.pitch for n in PyinTranscriber().transcribe(synth(repeated), SR)] == [74, 74, 74]


def test_silence_gives_no_notes_and_a_warning():
    result = transcribe(np.zeros(SR, dtype=np.float32), SR)
    assert result.notes == [] and "no notes found" in result.warnings[0]


def test_key_estimate():
    scale = [
        NoteEvent(i * 0.5, i * 0.5 + 0.4, p)
        for i, p in enumerate([60, 62, 64, 65, 67, 69, 71, 72, 67, 60])
    ]
    assert estimate_key(scale)[0] == "C major"
    a_minor = [
        NoteEvent(i * 0.5, i * 0.5 + 0.4, p)
        for i, p in enumerate([57, 60, 64, 57, 59, 60, 62, 64, 57, 52])
    ]
    assert estimate_key(a_minor)[0] == "A minor"
    assert estimate_key([])[0] == "C major"


def test_tempo_from_onsets_and_audio():
    at_120 = [NoteEvent(i * 0.5, i * 0.5 + 0.3, 72) for i in range(8)]
    assert estimate_tempo(at_120) == pytest.approx(120, abs=1)
    at_240 = [NoteEvent(i * 0.25, i * 0.25 + 0.2, 72) for i in range(8)]
    assert estimate_tempo(at_240) == pytest.approx(120, abs=1)  # folded into 60-180
    clicks = synth([(84, i * 0.5, 0.1) for i in range(16)])
    assert estimate_tempo([], clicks, SR) == pytest.approx(120, rel=0.05)


def test_quantize_strength():
    notes = [NoteEvent(1.0, 1.5, 60), NoteEvent(1.55, 2.0, 62)]
    full = quantize(notes, 120, grid_beats=0.25, strength=1.0)
    assert [(s, d) for s, d, _ in full] == [(0.0, 1.0), (1.0, 1.0)]
    none = quantize(notes, 120, grid_beats=0.25, strength=0.0)
    assert none[1][0] == pytest.approx(1.1)


def test_file_formats_and_midi(tmp_path):
    wav = tmp_path / "tune.wav"
    soundfile.write(wav, synth(TUNE), 44100 // 2)
    result = transcribe_file(wav)
    assert [n.pitch for n in result.notes] == [72, 76, 79, 84]
    assert result.model == "pyin" and result.key.endswith("major")
    midi = transcription_to_midi(result)
    pitches = [m.note for m in midi.tracks[1] if m.type == "note_on"]
    assert pitches == [72, 76, 79, 84]

    mp3 = tmp_path / "tune.mp3"
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(wav), str(mp3)], check=True)
    assert [n.pitch for n in transcribe_file(mp3).notes] == [72, 76, 79, 84]


def test_midi_tracks_keep_their_places_in_time():
    """Beat 0 is the first note heard in any track: a stem that comes in later does so in
    the MIDI too."""
    heard = [NoteEvent(1.0, 1.5, 48, track="bass"), NoteEvent(2.0, 2.5, 72, track="vocals")]
    midi = transcription_to_midi(Transcription(heard, 120, "C major", 3, "test", "full"))
    first = {t.name: next(m.time for m in t if m.type == "note_on") for t in midi.tracks[1:]}
    assert first == {"bass": 0, "vocals": 960}  # two beats at 120 bpm


def test_bad_files(tmp_path):
    with pytest.raises(AudioError, match="no such file"):
        load_audio(tmp_path / "missing.wav")
    junk = tmp_path / "junk.mp3"
    junk.write_bytes(b"not audio")
    with pytest.raises(AudioError, match="cannot decode"):
        load_audio(junk)
    broken = tmp_path / "broken.wav"
    broken.write_bytes(b"RIFF")
    with pytest.raises(AudioError, match="cannot read"):
        load_audio(broken)


def test_long_files_are_refused_without_decoding_them_whole(tmp_path):
    wav = tmp_path / "long.wav"
    soundfile.write(wav, np.zeros(SR * 3, dtype=np.float32), SR)
    with pytest.raises(AudioError, match="longer than"):
        load_audio(wav, max_seconds=2)
    mp3 = tmp_path / "long.mp3"
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(wav), str(mp3)], check=True)
    with pytest.raises(AudioError, match="longer than"):
        load_audio(mp3, max_seconds=1)
    assert load_audio(mp3, max_seconds=5)[0].size > 0


def test_cli_transcribe(tmp_path, capsys):
    from duet.studio.cli import main

    wav = tmp_path / "hum.wav"
    soundfile.write(wav, synth(TUNE), SR)
    out = tmp_path / "hum.mid"
    assert main(["transcribe", str(wav), str(out)]) == 0
    assert out.exists() and "4 notes" in capsys.readouterr().out
    duet = tmp_path / "hum.json"
    assert main(["transcribe", str(wav), str(out), "--duet", str(duet)]) == 0
    assert "melody on bottles 100% -> 100%" in capsys.readouterr().out
    assert main(["play", str(duet), "--sim"]) == 0


def test_cli_transcribe_of_silence_writes_the_midi_and_no_duet(tmp_path):
    from duet.studio.cli import main

    wav = tmp_path / "silence.wav"
    soundfile.write(wav, np.zeros(SR, np.float32), SR)
    out, duet = tmp_path / "silence.mid", tmp_path / "silence.json"
    with pytest.raises(SystemExit, match="no notes to arrange"):
        main(["transcribe", str(wav), str(out), "--duet", str(duet)])
    assert out.exists() and not duet.exists()
