"""The tune found note by note, whoever plays it (duet.orchestrator.melody)."""

import itertools

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from duet.music.song import load_song
from duet.music.track import TrackNote
from duet.orchestrator.for_piano import _joined, for_piano, song_for_piano
from duet.orchestrator.melody import tune_notes
from duet.orchestrator.melody.notes import cheapest
from duet.songwriter.midi_io import MOST_NOTES, piano_midi_file, song_to_midi
from helpers import ROOT, timed_midi

ODE = load_song(ROOT / "tests" / "data" / "songs" / "ode-to-joy.json")
# its first eight bars, as everyone knows them, as semitones above C
ODE_TUNE = [4, 4, 5, 7, 7, 5, 4, 2, 0, 0, 2, 4, 4, 2, 2]
ODE_TUNE += [4, 4, 5, 7, 7, 5, 4, 2, 0, 0, 2, 4, 2, 0, 0]

# "Twinkle", a note a beat, and a bass in half notes under it
TWINKLE = [60, 60, 67, 67, 69, 69, 67, 65, 65, 64, 64, 62, 62, 60, 60, 60] * 2
BASS = [48, 52, 53, 52, 50, 48, 47, 48] * 2


def notes(pitches, length=1.0, start=0.0):
    return [(start + i * length, length * 0.9, p, 80) for i, p in enumerate(pitches)]


def pitches(players, signature=(4, 4)):
    return [players[p][i][2] for p, i in tune_notes(players, signature)]


def names(song, bars):
    return [e.pitch % 12 for e in song.events if e.bar <= bars]


def test_a_tune_over_a_bass_is_found():
    """Even one unlike what was learned from: note after note, without a pause."""
    assert pitches([notes(TWINKLE), notes(BASS, 2.0)]) == TWINKLE
    assert pitches([notes(BASS, 2.0), notes(TWINKLE)]) == TWINKLE  # whoever comes first


def test_a_tune_passed_between_the_players_is_followed():
    """The players change places every two bars; the tune is the same."""
    phrases = [[60, 60, 67, 67, 69, 69, 67], [65, 65, 64, 64, 62, 62, 60]] * 3
    tune = [n for i, phrase in enumerate(phrases) for n in notes(phrase, start=8.0 * i)]
    bass = notes(BASS + BASS[:8], 2.0)
    here = [n for n in tune if n[0] % 16 < 8] + [n for n in bass if n[0] % 16 >= 8]
    there = [n for n in tune if n[0] % 16 >= 8] + [n for n in bass if n[0] % 16 < 8]
    players = [sorted(here), sorted(there)]
    found = {players[p][i] for p, i in tune_notes(players, (4, 4))}
    assert len(found & set(tune)) >= 0.9 * len(tune)
    assert len(found & set(bass)) <= 0.1 * len(tune)


def test_music_of_one_note_at_a_time_is_all_tune():
    """A recording's transcription: even notes no tune would have, as nothing else is there."""
    odd = [60, 84, 61, 30, 90, 45, 60, 61] * 4
    assert pitches([notes(odd)]) == odd


def test_a_line_that_plays_alone_for_a_bar_is_all_tune():
    """The low player answers the tune alone, twice; in between it is a bass, and is not."""
    answer = [45, 52, 47, 50]
    high = notes(TWINKLE[:8], start=4.0) + notes(TWINKLE[:8], start=16.0)
    low = notes(answer) + notes(BASS[:4], 2.0, 4.0) + notes(answer, start=12.0)
    low += notes(BASS[:4], 2.0, 16.0)
    assert pitches([low, high]) == answer + TWINKLE[:8] + answer + TWINKLE[:8]


def test_a_bass_note_before_a_line_alone_is_no_part_of_it():
    """The low player's last note leads into the high player's bar alone, as in Für Elise."""
    high = notes(TWINKLE[:8]) + notes(TWINKLE[8:12], start=9.0)
    low = [*notes(BASS[:4], 2.0), (8.0, 0.9, 40, 80)]
    assert pitches([high, low]) == TWINKLE[:12]


def test_a_bass_held_alone_before_the_tune_is_no_part_of_it():
    held = [(0.0, 4.0, 36, 80), *notes(BASS[:4], 2.0, 4.0)]
    assert pitches([notes(TWINKLE[:8], start=4.0), held]) == TWINKLE[:8]


def test_two_long_notes_alone_are_a_line():
    answer = [(8.0, 2.0, 55, 80), (10.0, 2.0, 57, 80)]
    high = notes(TWINKLE[:8]) + notes(TWINKLE[8:16], start=12.0)
    low = notes(BASS[:4], 2.0) + answer + notes(BASS[4:8], 2.0, 12.0)
    assert [p for p in pitches([high, low]) if p < 60] == [55, 57]


def test_the_songs_written_for_duet_keep_the_bars_the_piano_plays_alone():
    song = song_for_piano(load_song(ROOT / "examples" / "rain.json"), "tune")
    assert {e.bar for e in song.events} == set(range(1, 15))


META = {"title": "A song", "tempo_bpm": 100, "time_signature": (4, 4)}


def after_two_silent_bars(pickup=0.0):
    """The song "Twinkle" over a bass from the third bar, the tune ``pickup`` beats early."""
    tune = [TrackNote(*n) for n in notes(TWINKLE, start=8.0 - pickup)]
    return [tune, [TrackNote(*n) for n in notes(BASS, 2.0, start=8.0)]]


@pytest.mark.parametrize("split", ["tune", "piano"])
def test_the_piano_alone_opens_at_the_bar_of_its_first_note(split):
    song = for_piano(after_two_silent_bars(), META, split)
    assert min((e.bar, e.beat) for e in song.events) == (1, 1)
    assert [e.pitch for e in song.events if e.pitch >= 60] == TWINKLE


def test_a_pickup_keeps_its_place_in_its_bar():
    song = for_piano(after_two_silent_bars(pickup=1.0), META, "tune")
    assert (song.events[0].bar, song.events[0].beat) == (1, 4)


def test_one_doubled_note_does_not_hide_a_line():
    """A transcription's stray second note leaves the bars around it the tune's."""
    line = notes([60, 84, 61, 30, 90, 45, 60, 61] * 4)
    found = pitches([[*line, (17.0, 0.9, 33, 80)]])
    assert found[:16] == [n[2] for n in line[:16]] and found[-14:] == [n[2] for n in line[-14:]]


def test_a_player_without_notes_is_no_player():
    assert pitches([[], notes(TWINKLE), notes(BASS, 2.0)]) == TWINKLE
    assert tune_notes([[], notes(TWINKLE)], (4, 4))[0] == (1, 0)


def test_ode_to_joy_s_tune_is_found_where_the_bottles_have_it():
    """In bars 5-8 the bottles have the tune and the piano, labelled the melody, a bass. It
    is one tune on the piano: the bottles' notes come down an octave, all alike, to the
    piano's, though their one octave wraps the tune round once (a leap of ten)."""
    song = song_for_piano(ODE, "tune")
    assert names(song, 8) == ODE_TUNE
    keys = [e.pitch for e in song.events]
    assert max(abs(b - a) for a, b in itertools.pairwise(keys)) <= 10


def test_a_midi_file_gives_the_tune_its_song_gives():
    from_file, _ = piano_midi_file(song_to_midi(ODE), split="tune")
    assert names(from_file, 16) == names(song_for_piano(ODE, "tune"), 16)


def test_drums_have_no_tune():
    drums = timed_midi(*((i, 0.5, 38) for i in range(8)))
    for message in drums.tracks[-1]:
        if message.type in ("note_on", "note_off"):
            message.channel = 9
    with pytest.raises(ValueError, match="no notes but drums"):
        piano_midi_file(drums, split="tune")


def test_a_file_with_too_many_notes_is_refused():
    with pytest.raises(ValueError, match=str(MOST_NOTES)):
        piano_midi_file(timed_midi(*((i, 0.5, 60) for i in range(MOST_NOTES + 1))), split="tune")


@given(
    st.integers(1, 4).flatmap(
        lambda rows: st.lists(
            st.lists(st.integers(0, 20), min_size=5, max_size=5), min_size=rows, max_size=rows
        )
    )
)
def test_the_cheapest_columns_are_the_cheapest_there_are(cost):
    chosen = cheapest(cost)
    assert len(set(chosen)) == len(cost)
    least = min(
        sum(row[c] for row, c in zip(cost, columns, strict=True))
        for columns in itertools.permutations(range(5), len(cost))
    )
    assert sum(row[c] for row, c in zip(cost, chosen, strict=True)) == least


note = st.tuples(
    st.integers(0, 60).map(lambda t: t / 4), st.sampled_from([0.25, 0.5, 1.0, 3.0]),
    st.integers(21, 108), st.integers(1, 127),
)  # fmt: skip


@given(
    st.lists(st.lists(note, max_size=12), min_size=1, max_size=3).filter(any),
    st.sampled_from([(4, 4), (3, 4), (3, 8), (6, 8), (12, 8), (2, 2)]),
)
def test_any_notes_have_a_tune_one_note_at_a_time(players, signature):
    found = tune_notes(players, signature)
    starts = [players[p][i][0] for p, i in found]
    assert found and len(set(found)) == len(found)
    assert np.all(np.diff(starts) > 0)


def test_a_tune_passed_to_and_fro_does_not_drift_from_its_octave():
    """Each time the tune comes back a little higher than it left: brought to the nearest
    octave each time, it would climb off the piano."""
    up, down = [60, 62, 64], [55, 57, 59]
    line, t = [], 0.0
    for _ in range(40):
        for player, run in enumerate((up, down)):
            for p in run:
                line.append((player, TrackNote(t, 1, p, 80)))
                t += 1
    assert _joined(line) == [n for _, n in line]
    apart = [(player, TrackNote(n.beat, 1, n.pitch + 24 * player, 80)) for player, n in line]
    assert _joined(apart) == [n for _, n in line]
