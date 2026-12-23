"""Notes made into a duet (duet.songwriter.arrange_midi, through midi_io.arrange_midi_file):
the one way a duet is arranged, from a MIDI file or from a recording's transcription."""

import mido
import pytest

from duet.instruments.instrument import instrument
from duet.instruments.profile import keyboard_profile, robot_profile
from duet.music.pitch import HEARD_RANGE, best_transpose, coverage, fold_into
from duet.music.song import load_song
from duet.orchestrator.difficulty import check_pianist, pianist_difficulty
from duet.orchestrator.feasibility import check_robot
from duet.orchestrator.performers import fitted_to_keys
from duet.songwriter.arrange_midi import LEFT_HAND, TUNE_RANGE, song_for_piano, suggest_retuning
from duet.songwriter.audio.pipeline import NoteEvent, Transcription, transcription_to_midi
from duet.songwriter.midi_io import arrange_midi_file, piano_midi_file
from helpers import ROOT, timed_midi

BOTTLES = robot_profile()
PIANO = keyboard_profile()

# "Twinkle" in G major, an octave below the bottles.
TWINKLE_G = [55, 55, 62, 62, 64, 64, 62, 60, 60, 59, 59, 57, 57, 55]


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


def test_transpose_finds_the_bottle_key():
    assert best_transpose([60, 64, 67], BOTTLES.pitches) == 12
    assert best_transpose([72, 76, 79], BOTTLES.pitches) == 0
    assert coverage([], BOTTLES.pitches) == 1.0


def test_arrangement_is_playable_and_easy():
    result = arrange_midi_file(tune(TWINKLE_G))[0]
    assert result.coverage_before < 0.5
    assert result.coverage_after == 1.0
    assert result.transpose == 17  # G major down here becomes C major on the bottles
    assert check_robot(result.song, BOTTLES, part="robot").ok
    assert check_pianist(result.song, PIANO, part="pianist") == []
    assert pianist_difficulty(result.song, part="pianist") == 1
    assert len(result.chords) == result.song.bar_count


@pytest.mark.parametrize("level", [1, 2, 4])
def test_pianist_part_follows_level(level):
    result = arrange_midi_file(tune(TWINKLE_G), level=level)[0]
    assert result.song.meta.difficulty_target == level
    assert pianist_difficulty(result.song, part="pianist") <= max(level, 2)
    pianist = result.song.part_events("pianist")
    if level >= 4:
        assert any(
            sum(1 for o in pianist if (o.bar, o.beat) == (e.bar, e.beat)) == 3 for e in pianist
        )


def test_chords_follow_the_melody():
    # Bar 1 outlines C major, bar 2 outlines G major (in the bottles' octave).
    result = arrange_midi_file(tune([72, 76, 79, 76, 79, 83, 74, 79]))[0]
    assert result.chords[:2] == ["C", "G"]


def test_retuning_suggestion():
    # A melody that keeps using F#5, which the bottles do not have.
    pitches = [72, 74, 76, 78, 79, 78, 76, 74, 72, 78]
    (tip,) = suggest_retuning(pitches, BOTTLES)[:1]
    assert (tip.bottle, tip.to) == ("F5", "F#5")
    assert tip.cents == 100 and tip.coverage_after == 1.0
    assert "pour water out of" in tip.advice()

    # The C major scale up an octave with F#5 too: no key puts it all on the bottles.
    result = arrange_midi_file(tune([72, 74, 76, 77, 78, 79, 81, 83, 84, 78]))[0]
    assert (result.transpose, result.coverage_after) == (0, 0.8)
    assert result.record()["retuning"] == [
        "retune bottle F5 to F#5 (+100 cents: pour water out of it); melody coverage becomes 90%"
    ]


def test_what_the_bottles_cannot_play_is_repaired_and_said():
    """A run faster than the carriage: repair changes the arranged song, and says how."""
    run = [72, 84, 72, 84, 72, 84, 72, 84]
    fast = timed_midi(*((i / 4, 0.25, p) for i, p in enumerate(run)))
    result = arrange_midi_file(fast)[0]
    assert not check_robot(result.written, BOTTLES, part="robot").ok
    assert check_robot(result.song, BOTTLES, part="robot").ok
    assert result.repairs and result.record()["repairs"] == [str(c) for c in result.repairs]


def test_the_tune_is_the_bot_s_track_and_the_others_are_harmony():
    """Of several tracks, the one named after the bot's part, else the highest, is the
    tune; the others only shape the chords."""
    sung = [(i, 0.9, p) for i, p in enumerate([72, 76, 79, 76, 79, 83, 86, 83])]
    bass = [(0, 3.9, 48), (4, 3.9, 43)]
    result = arrange_midi_file(tracks(120, vocals=sung, bass=bass))[0]
    assert [e.pitch for e in result.written.part_events("robot")] == [p for _, _, p in sung]
    assert result.chords[:2] == ["C", "G"]
    named = arrange_midi_file(tracks(120, high=[(0, 1, 84)], robot=[(0, 1, 72)]))[0]
    assert [e.pitch for e in named.song.part_events("robot")] == [72]


# The piano alone (split=piano): the tune and its chords, both the person's ---------------

RIGHT = range(TUNE_RANGE[0], TUNE_RANGE[1] + 1)
LEFT = range(LEFT_HAND[0], LEFT_HAND[1] + 1)
HEARD = range(HEARD_RANGE[0], HEARD_RANGE[1] + 1)


@pytest.mark.parametrize("level", [1, 2, 4])
def test_for_the_piano_alone_the_tune_is_over_the_chords_in_one_part(level):
    """Both hands within the keys a microphone hears (every note is graded), the left
    under the right."""
    song, warnings = piano_midi_file(tune(TWINKLE_G), title="Twinkle", level=level)
    assert warnings == []
    (name,) = song.parts
    info = song.parts[name]
    assert (name, info.instrument, info.performer, info.hand) == (
        "pianist",
        "piano-88",
        "human",
        "both",
    )
    right = [e for e in song.part_events(name) if e.pitch in RIGHT]
    left = [e for e in song.part_events(name) if e.pitch in LEFT]
    assert len(right) + len(left) == len(song.events)  # the hands apart
    assert max(e.pitch for e in left) < min(e.pitch for e in right)
    assert all(e.pitch in HEARD for e in song.events)
    assert [e.pitch for e in right] == [p + 12 for p in TWINKLE_G]  # whole, an octave up
    assert song.meta.key == "G major" and song.meta.difficulty_target is None
    at_once = max(sum((o.bar, o.beat) == (e.bar, e.beat) for o in left) for e in left)
    assert at_once == (3 if level >= 4 else 1)  # the level is the left hand's
    assert check_pianist(song, PIANO, part=name) == []  # on the keys, in its range


def test_for_the_piano_alone_the_tune_is_the_track_a_duet_s_bottles_take():
    sung = [(i, 0.9, p) for i, p in enumerate([72, 76, 79, 76, 79, 83, 86, 83])]
    bass = [(0, 3.9, 48), (4, 3.9, 43)]
    song = piano_midi_file(tracks(120, vocals=sung, bass=bass))[0]
    # an octave down, to keep its top D6 under C6
    assert [e.pitch for e in song.events if e.pitch in RIGHT] == [p - 12 for _, _, p in sung]


def test_for_the_piano_alone_the_tune_alone_is_the_right_hand_and_no_left():
    song, warnings = piano_midi_file(tune(TWINKLE_G), title="Twinkle", split="tune")
    assert warnings == []
    (name,) = song.parts
    assert song.parts[name].hand == "right"
    assert [e.pitch for e in song.part_events(name)] == [p + 12 for p in TWINKLE_G]
    assert song.meta.key == "G major"
    assert check_pianist(song, PIANO, part=name) == []


MARY = load_song(ROOT / "examples" / "mary-had-a-little-lamb.json")
# a 25-key keyboard, C3-C5: the piano rig's lit keys
TWENTY_FIVE = {"piano-88": instrument("piano-88").revised({"range": (48, 72)})}


def octaves_apart(pitches, tune):
    """Whether ``pitches`` are ``tune`` moved by one whole number of octaves."""
    moves = {p - t for p, t in zip(pitches, tune, strict=True)}
    return len(moves) == 1 and moves.pop() % 12 == 0


def test_a_stored_song_s_tune_alone_on_the_piano_is_its_melody_part():
    """Mary's melody is the pianist's part (the bottles accompany it): the tune alone is
    that melody, moved by whole octaves only, and on C3-C5 it stays that tune, nothing
    folded or dropped."""
    melody = [e.pitch for e in MARY.part_events("pianist")]  # E4 D4 C4 D4 E4 E4 E4 ...
    assert MARY.parts["pianist"].role == "melody"
    song = song_for_piano(MARY, "tune")
    assert list(song.parts) == ["pianist"] and song.parts["pianist"].hand == "right"
    right = [e.pitch for e in song.part_events("pianist")]
    assert octaves_apart(right, melody)
    assert all(TUNE_RANGE[0] <= p <= TUNE_RANGE[1] for p in right)
    fitted, fits = fitted_to_keys(song, TWENTY_FIVE)
    assert all(fit.folded == fit.dropped == 0 for fit in fits)
    keys = [e.pitch for e in fitted.part_events("pianist")]
    assert all(48 <= p <= 72 for p in keys) and octaves_apart(keys, melody)


def test_a_stored_song_on_the_piano_puts_its_melody_part_in_the_right_hand():
    melody = [e.pitch for e in MARY.part_events("pianist")]
    song = song_for_piano(MARY, "piano", level=1)
    right = [e.pitch for e in song.part_events("pianist") if e.pitch in RIGHT]
    left = [e for e in song.part_events("pianist") if e.pitch in LEFT]
    assert octaves_apart(right, melody) and left  # over a left hand from the chords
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
    assert from_audio[1] == from_file[1] == ["moved +3 semitones to fit the bottles"]


def test_end_to_end_from_audio(tmp_path):
    import soundfile

    from helpers import hearing, synth

    tune = [(p, i * 0.5, 0.45) for i, p in enumerate([60, 64, 67, 72, 67, 64, 60])]
    soundfile.write(tmp_path / "hum.wav", synth(tune), 22050)
    heard = hearing(tune).transcribe(tmp_path / "hum.wav", lambda *_: None)
    result = arrange_midi_file(transcription_to_midi(heard))[0]
    assert result.coverage_after == 1.0
    assert check_robot(result.song, BOTTLES, part="robot").ok
