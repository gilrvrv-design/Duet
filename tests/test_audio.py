import io
import itertools
import json
import subprocess
import threading

import numpy as np
import pytest
import soundfile

from duet.songwriter.audio import sheetsage
from duet.songwriter.audio.io import AudioError, load_audio
from duet.songwriter.audio.pipeline import (
    NoteEvent,
    TranscriberUnavailable,
    Transcription,
    quantize,
    transcription_to_midi,
)
from duet.songwriter.midi_io import read_midi
from helpers import FakeSheetSage2, hearing, synth

SR = 22050
TUNE = [(72, 0.5, 0.45), (76, 1.0, 0.45), (79, 1.5, 0.45), (84, 2.0, 0.9)]


def stages():
    said = []
    return said, lambda stage, fraction=None: said.append((stage, fraction))


def tune_file(tmp_path, name="tune.wav"):
    path = tmp_path / name
    soundfile.write(path, synth(TUNE), SR)
    return path


def test_sheetsage2_hears_the_melody_its_key_and_its_tempo(tmp_path):
    """Its melody, vocal and instrumental, is one line; the tempo is the most common
    time between its beats; the key the one it heard longest, said as Duet says keys."""
    said, progress = stages()
    heard = hearing(TUNE, key="Eb:major", bpm=96).transcribe(tune_file(tmp_path), progress)
    assert [(n.pitch, n.start_s, n.end_s) for n in heard.notes] == [
        (72, 0.5, 0.95),
        (76, 1.0, 1.45),
        (79, 1.5, 1.95),
        (84, 2.0, 2.9),
    ]
    assert (heard.key, heard.tempo_bpm, heard.model) == ("Eb major", 96.0, "SheetSage2")
    assert heard.duration_s == pytest.approx(3.2) and heard.warnings == []
    assert said == [
        ("decoding", 0.0),
        ("loading", 0.05),
        ("listening", 0.1),
        ("transcribing", 0.18),  # once, however many steps the model reports
        ("ready", 1.0),
    ]


def test_the_longest_key_and_the_models_warnings():
    labs = {
        "melody_full": "0.5\t1.0\t62\t0\n1.0\t1.5\t64\t1\n",
        "key": "0.0\t1.0\tD:major\n1.0\t9.0\tB:minor\n",
        "beat": "0.5\t1\t4\t4\n",
    }
    heard = sheetsage.transcription({"labs": labs, "warnings": ["window 1"]}, 9.0, "SheetSage2")
    assert heard.key == "B minor" and heard.warnings == ["window 1"]
    assert heard.tempo_bpm == sheetsage.NO_BEATS_BPM  # one beat is no tempo


def test_the_key_heard_longest_adds_up_all_its_stretches():
    labs = {
        "melody_full": "0.5\t1.0\t62\t0\n",
        "key": "0\t20\tG:major\n20\t50\tD:major\n50\t75\tG:major\n",
        "beat": "",
    }
    assert sheetsage.transcription({"labs": labs, "warnings": []}, 75.0, "x").key == "G major"


def test_a_transcription_saved_before_sheetsage2_still_loads():
    saved = {
        "notes": [
            {
                "start_s": 0.0,
                "end_s": 0.5,
                "pitch": 60,
                "velocity": 80,
                "confidence": 0.9,
                "track": "melody",
            }
        ],
        "tempo_bpm": 100.0,
        "key": "C major",
        "duration_s": 1.0,
        "model": "pyin",
        "route": "melody",
        "warnings": [],
    }
    old = Transcription.from_dict(saved)
    assert old.notes == [NoteEvent(0.0, 0.5, 60)] and old.model == "pyin"
    assert Transcription.from_dict(old.to_dict()) == old


def test_silence_has_no_notes_and_says_so(tmp_path):
    silence = tmp_path / "silence.wav"
    soundfile.write(silence, np.zeros(SR, np.float32), SR)
    heard = hearing().transcribe(silence, lambda *_: None)
    assert heard.notes == [] and heard.key == "C major"
    assert heard.warnings == [sheetsage.SILENT]


def test_sheetsage2_listens_at_24_khz_to_any_format(tmp_path):
    transcriber = hearing(TUNE)
    mp3 = tmp_path / "tune.mp3"
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(tune_file(tmp_path)), str(mp3)], check=True)
    assert len(transcriber.transcribe(mp3, lambda *_: None).notes) == 4
    seconds, rate = transcriber.model.heard[0]
    assert rate == 24_000 and seconds == pytest.approx(3.2, abs=0.1)


def test_one_recording_at_a_time(tmp_path):
    """The model takes 3.7 GB at its peak: a second recording waits for the first."""
    started, release = threading.Event(), threading.Event()

    class Slow(FakeSheetSage2):
        def transcribe(self, audio, sampling_rate, progress):
            started.set()
            release.wait(10)
            return super().transcribe(audio, sampling_rate, progress)

    transcriber = sheetsage.SheetSage2(loader=lambda: Slow(TUNE))
    first = threading.Thread(
        target=transcriber.transcribe, args=(tune_file(tmp_path), lambda *_: None)
    )
    first.start()
    assert started.wait(10)
    said, progress = stages()
    threading.Timer(0.2, release.set).start()
    assert len(transcriber.transcribe(tune_file(tmp_path, "again.wav"), progress).notes) == 4
    first.join()
    assert ("waiting", 0.0) in said


@pytest.fixture
def not_installed(monkeypatch):
    """As without the sheetsage extra: no transformers."""
    find_spec = sheetsage.importlib.util.find_spec
    monkeypatch.setattr(
        sheetsage.importlib.util,
        "find_spec",
        lambda name, *rest: None if name == "transformers" else find_spec(name, *rest),
    )


def test_without_the_extra_sheetsage2_says_how_to_install_it(not_installed, tmp_path):
    with pytest.raises(TranscriberUnavailable, match=r"duet\[sheetsage\].*DUET_TRANSCRIBER_URL"):
        sheetsage.SheetSage2().transcribe(tune_file(tmp_path), lambda *_: None)


def test_quantize_strength():
    notes = [NoteEvent(1.0, 1.5, 60), NoteEvent(1.55, 2.0, 62)]
    heard = Transcription(notes, 120, "C major", 2, "t")
    full = quantize(heard, grid_beats=0.25, strength=1.0)
    assert [(s, d) for s, d, _ in full] == [(0.0, 1.0), (1.0, 1.0)]
    none = quantize(heard, grid_beats=0.25, strength=0.0)
    assert none[1][0] == pytest.approx(1.1)


def test_the_midi_is_the_melody_on_the_beat_grid():
    """Beat 0 is the first note heard; the tempo and key are the transcription's."""
    heard = Transcription(
        [NoteEvent(1.0, 1.5, 72), NoteEvent(2.0, 2.5, 76)], 120, "G major", 3, "t"
    )
    midi = transcription_to_midi(heard)
    meta = {m.type: m for m in midi.tracks[0]}
    assert meta["set_tempo"].tempo == 500_000 and meta["marker"].text == "key:G major"
    assert midi.tracks[1].name == "melody"
    ticks = np.cumsum([m.time for m in midi.tracks[1]])
    ons = [(m.note, t) for m, t in zip(midi.tracks[1], ticks, strict=True) if m.type == "note_on"]
    assert ons == [(72, 0), (76, 960)]  # two beats at 120 bpm


def test_a_tune_that_starts_before_its_first_bar_line_keeps_its_bar_lines():
    """Happy Birthday's two short notes come before the first strong beat: the bar lines
    fall where the transcriber heard them, not on the first note."""
    labs = {
        "melody_full": "0.5\t0.8\t67\t0\n0.8\t1.0\t67\t0\n1.0\t1.5\t69\t0\n",
        "key": "0\t9\tC:major\n",
        "beat": "0.5\t3\t3\t4\n1.0\t1\t3\t4\n1.5\t2\t3\t4\n2.0\t3\t3\t4\n",
    }
    heard = sheetsage.transcription({"labs": labs, "warnings": []}, 9.0, "SheetSage2")
    assert heard.meter == (3, 4) and heard.downbeat_s == 1.0 and heard.tempo_bpm == 120
    song, _ = read_midi(_bytes(transcription_to_midi(heard)))
    assert song.meta.time_signature == (3, 4)
    assert [(e.bar, e.beat) for e in song.events] == [(1, 3.0), (1, 3.5), (2, 1.0)]


def labs(notes, beats):
    """SheetSage2's answer: notes as (start, end, pitch), beats as (time, in bar, beats, unit)."""
    rows = lambda rows: "".join("\t".join(map(str, r)) + "\n" for r in rows)  # noqa: E731
    melody = rows([(*n, 0) for n in notes])
    return {
        "labs": {"melody_full": melody, "key": "0\t9\tC:major\n", "beat": rows(beats)},
        "warnings": [],
    }


def test_a_tune_played_slower_and_slower_stays_on_the_beat():
    """No player keeps to one tempo. Each note is where it was among the beats heard, not
    where a clock at the usual tempo would have it, 5 beats out by the end."""
    times = [0.0]
    for i in range(32):
        times.append(round(times[-1] + 0.5 + 0.01 * i, 3))
    notes = [
        n
        for a, b in itertools.pairwise(times)
        for n in ((a, (a + b) / 2, 60), ((a + b) / 2, b, 62))
    ]
    beats = [(at, i % 4 + 1, 4, 4) for i, at in enumerate(times)]
    heard = sheetsage.transcription(labs(notes, beats), times[-1], "SheetSage2")
    placed = [(start, dur) for start, dur, _ in quantize(heard)]
    assert placed == [(i / 2, 0.5) for i in range(64)]
    assert quantize(Transcription.from_dict(json.loads(json.dumps(heard.to_dict())))) == [
        (*at, n) for at, n in zip(placed, heard.notes, strict=True)
    ]


@pytest.mark.parametrize(
    "change", ["missed", "missed bar line", "short bar", "one-beat bar", "held"]
)
def test_a_beat_heard_wrong_moves_no_other(change):
    """16 bars at 120 bpm, a note on each beat: a beat missed in bar 5 leaves the notes
    where they are, and a beat held long is still one beat."""
    beats = [(0.5 * i, i % 4 + 1, 4, 4) for i in range(64)]
    at = [0.5 * i for i in range(64)]
    want = [float(i) for i in range(64)]
    if change == "missed":
        del beats[18]
    elif change == "missed bar line":
        del beats[16]
    elif change == "one-beat bar":  # the first, as SheetSage2 often hears a song begin
        beats = [(0.5 * i, (i - 1) % 4 + 1 if i else 1, 4, 4) for i in range(64)]
        want = [i + 3.0 for i in range(64)]
    elif change == "short bar":  # of three beats, the fifth: the bar lines of the many after it
        beats = [(0.5 * i, (i if i < 19 else i + 1) % 4 + 1, 4, 4) for i in range(64)]
        want = [i + 1.0 for i in range(64)]
    else:
        beats = [(t + (i > 18) * 0.5, *rest) for i, (t, *rest) in enumerate(beats)]
        at = [t for t, *_ in beats]
    heard = sheetsage.transcription(labs([(t, t + 0.2, 60) for t in at], beats), 33.0, "x")
    assert [start for start, _, _ in quantize(heard)] == want
    assert heard.tempo_bpm == 120


def test_with_beats_but_no_bar_line_a_song_starts_with_its_first_note():
    beats = [(0.0, 2, 4, 4), (0.5, 3, 4, 4), (1.0, 4, 4, 4)]
    heard = sheetsage.transcription(labs([(1.0, 1.4, 60), (1.5, 1.9, 62)], beats), 2.0, "x")
    assert heard.downbeat_s is None
    assert [start for start, _, _ in quantize(heard)] == [0.0, 1.0]
    offbeat = sheetsage.transcription(labs([(0.75, 0.9, 60), (1.0, 1.4, 62)], beats), 2.0, "x")
    assert [start for start, _, _ in quantize(offbeat)] == [0.5, 1.0]


def test_past_the_beats_heard_the_tempo_goes_on():
    notes = [(0.5, 1.0, 60), (1.0, 1.5, 62), (3.0, 3.5, 64)]
    heard = sheetsage.transcription(
        labs(notes, [(1.0, 1, 4, 4), (1.5, 2, 4, 4), (2.0, 3, 4, 4)]), 4.0, "SheetSage2"
    )
    assert [start for start, _, _ in quantize(heard)] == [3.0, 4.0, 8.0]


def test_a_pickup_heard_as_a_bar_of_its_own_moves_no_bar_line():
    """The Lullaby's: a short bar of 3/8, then bars of 3/4. The bar lines are those of the
    many, and an eighth counts as half a beat."""
    beats = [(0.0, 1, 3, 8), (0.25, 2, 3, 8), (0.5, 3, 3, 8)]
    beats += [(0.75 + 0.5 * i, i % 3 + 1, 3, 4) for i in range(9)]
    heard = sheetsage.transcription(labs([(0.5, 0.75, 64), (0.75, 1.25, 67)], beats), 6.0, "x")
    assert heard.meter == (3, 4) and heard.downbeat_s == 0.75 and heard.tempo_bpm == 120
    assert [start for start, _, _ in quantize(heard)] == [2.5, 3.0]


def test_bars_heard_before_the_tune_are_left_out():
    heard = Transcription([NoteEvent(8.5, 9.0, 72)], 120, "C major", 10, "t", downbeat_s=0.5)
    song, _ = read_midi(_bytes(transcription_to_midi(heard)))
    assert [(e.bar, e.beat) for e in song.events] == [(1, 1.0)]


def _bytes(midi) -> bytes:
    buffer = io.BytesIO()
    midi.save(file=buffer)
    return buffer.getvalue()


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


@pytest.fixture
def cli_hears(monkeypatch):
    """The command line's transcriber, SheetSage2 here, with a fake model."""

    def hears(tune):
        monkeypatch.setattr(
            "duet.studio.api.transcriber.transcriber_from_env", lambda: hearing(tune)
        )

    return hears


def test_cli_transcribe(tmp_path, capsys, cli_hears):
    from duet.studio.cli import main

    cli_hears(TUNE)
    out = tmp_path / "hum.mid"
    assert main(["transcribe", str(tune_file(tmp_path)), str(out)]) == 0
    said = capsys.readouterr()
    assert out.exists() and said.out.startswith("4 notes, 120 bpm, C major, 3.2 s (SheetSage2)")
    assert "transcribing…" in said.err
    duet = tmp_path / "hum.json"
    assert main(["transcribe", str(tune_file(tmp_path)), str(out), "--duet", str(duet)]) == 0
    assert "melody on bottles 100% -> 100%" in capsys.readouterr().out
    assert main(["play", str(duet), "--sim"]) == 0


def test_cli_transcribe_of_silence_writes_the_midi_and_no_duet(tmp_path, cli_hears):
    from duet.studio.cli import main

    cli_hears([])
    wav = tmp_path / "silence.wav"
    soundfile.write(wav, np.zeros(SR, np.float32), SR)
    out, duet = tmp_path / "silence.mid", tmp_path / "silence.json"
    with pytest.raises(SystemExit, match="no notes to arrange"):
        main(["transcribe", str(wav), str(out), "--duet", str(duet)])
    assert out.exists() and not duet.exists()


def test_cli_without_sheetsage2(tmp_path, capsys, monkeypatch, not_installed):
    from duet.studio.cli import main

    monkeypatch.delenv("DUET_TRANSCRIBER_URL", raising=False)
    assert main(["transcribe", str(tune_file(tmp_path)), str(tmp_path / "out.mid")]) == 2
    assert "pip install 'duet[sheetsage]'" in capsys.readouterr().err
