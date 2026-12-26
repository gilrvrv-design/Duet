"""Notes made into a duet (duet.songwriter.arrange_midi, through midi_io.arrange_midi_file):
the one way a duet is arranged, from a MIDI file or from a recording's transcription."""

import mido
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from duet.instruments.instrument import instrument
from duet.instruments.profile import keyboard_profile, robot_profile
from duet.music.pitch import best_transpose, coverage, fold_into
from duet.music.song import load_song
from duet.orchestrator.difficulty import check_pianist
from duet.orchestrator.feasibility import check_robot
from duet.orchestrator.for_piano import song_for_piano
from duet.orchestrator.performers import fitted_to_keys
from duet.songwriter.arrange_midi import suggest_retuning
from duet.songwriter.audio.pipeline import NoteEvent, Transcription, transcription_to_midi
from duet.songwriter.compose.faithful import clashes
from duet.songwriter.midi_io import arrange_midi_file, piano_midi_file
from helpers import ROOT, bottles_on_a_carriage, timed_midi

BOTTLES = robot_profile()
PIANO = keyboard_profile()

# "Twinkle" in G major, an octave below the bottles.
TWINKLE_G = [55, 55, 62, 62, 64, 64, 62, 60, 60, 59, 59, 57, 57, 55]
# as the right hand plays it: an octave up, where the piano's profile has a tune lie
TWINKLE_G_PLAYED = [p + 12 for p in TWINKLE_G]


def tune(pitches):
    """One track, a note a beat."""
    return timed_midi(*((i, 0.9, p) for i, p in enumerate(pitches)))


def tracks(bpm, **named):
    """A Type 1 file with a track of (start beat, beats, pitch) notes per name."""
    midi = mido.MidiFile(type=1, ticks_per_beat=480)
    midi.tracks.append(mido.MidiTrack([mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(bpm))]))
    for channel, (name, notes) in enumerate(named.items()):
        messages = []
        for start, dur, pitch in notes:
            messages += [(round(start * 480), 1, pitch), (round((start + dur) * 480), 0, pitch)]
        track, now = mido.MidiTrack([mido.MetaMessage("track_name", name=name)]), 0
        for at, on, pitch in sorted(messages):
            kind = "note_on" if on else "note_off"
            velocity = 80 if on else 0
            track.append(mido.Message(kind, channel=channel, note=pitch, velocity=velocity,
                                      time=at - now))  # fmt: skip
            now = at
        midi.tracks.append(track)
    return midi


def with_chords(pitches):
    """``tune``, over a chord of G held for each half bar."""
    chords = [(at, 1.9, p) for at in range(0, len(pitches), 2) for p in (43, 47, 50)]
    return tracks(120, sung=[(i, 0.9, p) for i, p in enumerate(pitches)], chords=chords)


def test_transpose_finds_the_bottle_key():
    assert best_transpose([60, 64, 67], BOTTLES.pitches) == 12
    assert best_transpose([72, 76, 79], BOTTLES.pitches) == 0
    assert coverage([], BOTTLES.pitches) == 1.0


def tune_and_bottles(result):
    """The arranged duet's pianist notes as (beat, pitch), and its bottle notes."""
    song = result.song
    at = lambda e: (e.bar - 1) * song.meta.beats_per_bar + e.beat - 1  # noqa: E731
    piano = {(at(e), e.pitch) for e in song.part_events("pianist")}
    return piano, [(at(e), e.pitch) for e in song.part_events("robot")]


def test_the_pianist_plays_the_tune_and_the_bottles_a_second_voice():
    twinkle_d = [p + 7 for p in TWINKLE_G]  # its F#s are on no bottle
    result = arrange_midi_file(tune(twinkle_d))[0]
    assert result.transpose == -2  # D major becomes C major, the bottles' key
    assert result.coverage_before < result.coverage_after == 1.0
    piano, bottles = tune_and_bottles(result)
    moved = [(i, p - 2) for i, p in enumerate(twinkle_d)]
    assert result.song.parts["pianist"].role == "melody"
    assert piano == set(moved)  # and nothing else: a tune alone is given no left hand
    assert result.song.parts["pianist"].hand == "right"
    assert bottles and all(p in BOTTLES.pitches for _, p in bottles)
    tune_at = dict(moved)
    assert all((p - tune_at[b]) % 12 != 0 for b, p in bottles if b in tune_at)  # not the tune
    assert check_robot(result.song, BOTTLES, part="robot").ok  # no repair needed
    assert check_pianist(result.song, PIANO, part="pianist") == []
    assert clashes(result.song) == []
    assert len(result.chords) == result.song.bar_count


def test_the_bottles_answer_where_the_tune_holds_a_note():
    """A tune note held for a bar: the bottles play on each beat it holds."""
    held = timed_midi((0, 4, 72), (4, 1, 74), (5, 1, 76), (6, 1, 77), (7, 1, 79))
    _, bottles = tune_and_bottles(arrange_midi_file(held)[0])
    assert [b for b, _ in bottles] == [0, 1, 2, 3, 4, 6]  # bar 1 all through; bar 2 strong


@pytest.mark.parametrize("level", [1, 2, 4])
def test_the_level_is_the_left_hand_s(level):
    result = arrange_midi_file(with_chords(TWINKLE_G), level=level)[0]
    sung = min(TWINKLE_G) + result.transpose
    left = [e for e in result.song.part_events("pianist") if e.pitch < sung]
    assert result.song.parts["pianist"].hand == "both"
    at_once = max(sum((o.bar, o.beat) == (e.bar, e.beat) for o in left) for e in left)
    assert at_once == (3 if level >= 4 else 1)
    assert result.song.meta.difficulty_target is None  # the tune sets the piano's level


def test_chords_follow_the_melody():
    # Bar 1 outlines C major, bar 2 outlines G major (in the bottles' octave).
    result = arrange_midi_file(tune([72, 76, 79, 76, 79, 83, 74, 79]))[0]
    assert result.chords[:2] == ["C", "G"]


def test_retuning_suggestion():
    # Pitches that keep using F#5, which the bottles do not have.
    pitches = [72, 74, 76, 78, 79, 78, 76, 74, 72, 78]
    (tip,) = suggest_retuning(pitches, BOTTLES)[:1]
    assert (tip.bottle, tip.to) == ("F5", "F#5")
    assert tip.cents == 100 and tip.coverage_after == 1.0
    assert "pour water out of" in tip.advice()

    # A minor tune's E major bar has G#, which no key gives the bottles with the others.
    result = arrange_midi_file(tune([69, 72, 76, 72, 68, 71, 76, 71] * 2))[0]
    assert result.transpose == 0 and result.coverage_after < 1.0
    assert any("to G#5" in tip and "chord coverage" in tip for tip in result.record()["retuning"])


def test_the_duet_is_written_for_the_instruments_and_fitted_by_the_rig_that_plays_it():
    """Bottles' notes faster than a slow carriage moves: the arranger writes them as
    arranged, for the bottles; the orchestrator repairs them for that carriage."""
    from duet.orchestrator.fitting import for_the_rig

    slow = bottles_on_a_carriage(40, 200)
    held = [(i * 4, 4, 60 + 2 * (i % 2)) for i in range(4)]  # the bottles answer each beat
    result = arrange_midi_file(tracks(240, tune=held), robot=slow)[0]
    assert not check_robot(result.song, slow, part="robot").ok
    assert "repairs" not in result.record()
    repaired, _ = for_the_rig(result.song, slow)
    assert repaired.changes and check_robot(repaired.song, slow, part="robot").ok


def test_the_tune_is_found_whoever_plays_it_and_the_rest_is_harmony():
    """Of several tracks, the tune is the piano's right hand; a bass track only shapes
    the chords."""
    sung = [(i, 0.9, p) for i, p in enumerate([72, 76, 79, 76, 79, 83, 86, 83])]
    bass = [(0, 3.9, 48), (4, 3.9, 43)]
    result = arrange_midi_file(tracks(120, vocals=sung, bass=bass))[0]
    piano, bottles = tune_and_bottles(result)
    assert {(s, p) for s, _, p in sung} <= piano
    assert result.chords[:2] == ["C", "G"]


@settings(max_examples=40, deadline=None)
@given(
    st.lists(st.sampled_from([60, 62, 64, 65, 67, 69, 71, 72]), min_size=4, max_size=24),
    st.lists(st.sampled_from([0.5, 1, 2]), min_size=24, max_size=24),
)
def test_any_tune_is_the_piano_s_and_the_bottles_play_another_line(pitches, lengths):
    """Property: a tune of a MIDI file, in a duet, is every note in the piano part; the
    bottles play a line of chord tones the rig can play, none of them the tune's note."""
    starts = [sum(lengths[:i]) for i in range(len(pitches))]
    notes = [(s, d * 0.9, p) for s, d, p in zip(starts, lengths, pitches, strict=False)]
    result = arrange_midi_file(timed_midi(*notes))[0]
    piano, bottles = tune_and_bottles(result)
    assert {(s, p + result.transpose) for s, _, p in notes} <= piano
    assert check_robot(result.song, BOTTLES, part="robot").ok
    assert clashes(result.song) == []
    sounding = {s + k / 2: p + result.transpose for s, d, p in notes for k in range(int(d * 2) + 1)}
    assert all((p - sounding[b]) % 12 for b, p in bottles if b in sounding)


# The piano alone (split=piano): the tune and its accompaniment, both the person's ---------------


@pytest.mark.parametrize("level", [1, 2, 4])
def test_for_the_piano_alone_the_tune_is_over_its_chords_in_one_part(level):
    """The tune whole, an octave up from G3 where a tune lies for the right hand, the left
    hand in the octave under it."""
    song, warnings = piano_midi_file(with_chords(TWINKLE_G), title="Twinkle", level=level)
    assert warnings == []
    (name,) = song.parts
    info = song.parts[name]
    assert (name, info.instrument, info.performer, info.hand) == (
        "pianist",
        "piano-88",
        "human",
        "both",
    )
    right = [e for e in song.part_events(name) if e.pitch >= min(TWINKLE_G_PLAYED)]
    left = [e for e in song.part_events(name) if e.pitch < min(TWINKLE_G_PLAYED)]
    assert [e.pitch for e in right] == TWINKLE_G_PLAYED  # whole
    assert all(min(TWINKLE_G_PLAYED) - 12 <= e.pitch for e in left)  # the octave under it
    assert song.meta.key == "G major" and song.meta.difficulty_target is None
    at_once = max(sum((o.bar, o.beat) == (e.bar, e.beat) for o in left) for e in left)
    assert at_once == (3 if level >= 4 else 1)  # the level is the left hand's
    assert check_pianist(song, PIANO, part=name) == []  # on the keys, in its range


@pytest.mark.parametrize("name", ["brahms-lullaby", "fur-elise", "the-entertainer"])
def test_both_hands_have_the_tune_the_tune_alone_is(name):
    """The right hand's tune is the same one with a left hand under it as without."""
    file = ROOT / "examples" / "originals" / f"{name}.mid"
    alone, both = (piano_midi_file(file, split=split)[0] for split in ("tune", "piano"))
    tune, notes = ({(e.bar, e.beat, e.pitch, e.dur) for e in song.events} for song in (alone, both))
    assert tune < notes


def test_for_the_piano_alone_the_tune_is_over_its_accompaniment():
    sung = [(i, 0.9, p) for i, p in enumerate([72, 76, 79, 76, 79, 83, 86, 83])]
    bass = [(0, 3.9, 48), (4, 3.9, 43)]
    song = piano_midi_file(tracks(120, vocals=sung, bass=bass))[0]
    tune = min(p for _, _, p in sung)  # the left hand is under it
    assert [e.pitch for e in song.events if e.pitch >= tune] == [p for _, _, p in sung]


@pytest.mark.parametrize("asked", [{"split": "tune"}, {"split": "piano", "level": 4}])
def test_for_the_piano_alone_a_tune_alone_is_the_right_hand_and_no_left(asked):
    """Whatever is asked: a left hand the piece does not have is never made up."""
    song, warnings = piano_midi_file(tune(TWINKLE_G), title="Twinkle", **asked)
    assert warnings == []
    (name,) = song.parts
    assert song.parts[name].hand == "right" and song.parts[name].levels == ()
    assert [e.pitch for e in song.part_events(name)] == TWINKLE_G_PLAYED
    assert song.meta.key == "G major"
    assert check_pianist(song, PIANO, part=name) == []


MARY = load_song(ROOT / "tests" / "data" / "songs" / "mary-had-a-little-lamb.json")
# a 25-key keyboard, C3-C5: the piano rig's lit keys
TWENTY_FIVE = {"piano-88": instrument("piano-88").revised({"range": (48, 72)})}


def test_a_stored_song_s_tune_alone_on_the_piano_is_its_melody_part():
    """Mary's melody is the pianist's part (the bottles accompany it): the tune alone is
    that melody, as written, and on C3-C5 too."""
    melody = [e.pitch for e in MARY.part_events("pianist")]  # E4 D4 C4 D4 E4 E4 E4 ...
    assert MARY.parts["pianist"].role == "melody"
    song = song_for_piano(MARY, "tune")
    assert list(song.parts) == ["pianist"] and song.parts["pianist"].hand == "right"
    right = [e.pitch for e in song.part_events("pianist")]
    assert right == melody
    assert fitted_to_keys(song, TWENTY_FIVE) == (song, [])


def test_a_stored_song_on_the_piano_puts_its_melody_part_in_the_right_hand():
    melody = [e.pitch for e in MARY.part_events("pianist")]
    song = song_for_piano(MARY, "piano", level=1)
    right = [e.pitch for e in song.part_events("pianist") if e.pitch >= 60]
    left = [e for e in song.part_events("pianist") if e.pitch < 60]
    assert right == melody and left  # over a left hand from the bottles' notes
    assert song.meta.title == MARY.meta.title and song.meta.difficulty_target is None


def test_a_line_moves_by_octaves_into_a_range():
    c4_to_c6 = list(range(60, 85))
    assert best_transpose([40, 45, 50], c4_to_c6, step=12) == 24
    assert best_transpose([60, 90], c4_to_c6, step=12) == 0  # ties: the smaller shift
    assert [fold_into(p, c4_to_c6) for p in (36, 60, 84, 97)] == [60, 60, 84, 73]


def test_a_transcription_makes_the_duet_its_notes_make_as_a_midi_file():
    """Audio to MIDI, then MIDI to a duet: a recording's melody arranges as a MIDI file
    with the same notes does."""
    beat_s = 0.5  # 120 bpm
    sung = [(i, 0.75, p) for i, p in enumerate([67, 71, 74, 71, 74, 78, 81, 78])]
    heard = Transcription(
        notes=[NoteEvent(s * beat_s, (s + d) * beat_s, p) for s, d, p in sung],
        tempo_bpm=120,
        key="G major",
        duration_s=4.0,
        model="test",
    )
    from_audio = arrange_midi_file(transcription_to_midi(heard), "Song", level=2)
    from_file = arrange_midi_file(tracks(120, melody=sung), "Song", level=2)
    assert from_audio[0].song == from_file[0].song
    assert from_audio[0].record() == from_file[0].record()
    assert from_audio[1] == from_file[1] == ["moved -2 semitones to fit the bottles"]


def test_end_to_end_from_audio(tmp_path):
    import soundfile

    from helpers import hearing, synth

    tune = [(p, i * 0.5, 0.45) for i, p in enumerate([60, 64, 67, 72, 67, 64, 60])]
    soundfile.write(tmp_path / "hum.wav", synth(tune), 22050)
    heard = hearing(tune).transcribe(tmp_path / "hum.wav", lambda *_: None)
    result = arrange_midi_file(transcription_to_midi(heard))[0]
    assert result.song.part_events("robot")
    assert check_robot(result.song, BOTTLES, part="robot").ok
