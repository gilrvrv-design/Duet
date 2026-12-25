"""The left hand the orchestrator chooses under a tune (duet.orchestrator.left_hand)."""

from itertools import groupby

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from duet.music.song import Song
from duet.music.track import TrackNote
from duet.orchestrator.for_piano import read, with_the_bottles
from duet.orchestrator.left_hand import HANDS, left_hand, without_doubles

KEYS = range(48, 60)  # the octave the hand is given here: C3 to B3
LEVELS = range(1, len(HANDS) + 1)


def notes(*played):
    """Notes of (start, beats, pitch)."""
    return [TrackNote(start, dur, pitch, 80) for start, dur, pitch in played]


def chosen(accompaniment, tune, level, beats_per_bar=4, tempo_bpm=100):
    hand = left_hand(accompaniment, tune, level, KEYS, beats_per_bar, tempo_bpm)
    return [(n.beat, n.dur, n.pitch) for n in hand]


HIGH = notes((0, 4, 76), (4, 4, 74))
# C, then G over D: a bass on beats 1 and 3, the rest of the chord on 2 and 4
STRIDE = notes(
    *((beat, 1, p) for beat in (0, 2) for p in (48,)),
    *((beat, 1, p) for beat in (1, 3) for p in (55, 60, 64)),
    *((beat, 1, p) for beat in (4, 6) for p in (50,)),
    *((beat, 1, p) for beat in (5, 7) for p in (55, 59, 62)),
)


def test_at_the_first_level_it_is_the_piece_s_bass_held():
    """The bass as written, D under G too, not the chord's root; a key struck again in the
    bar is held."""
    assert chosen(STRIDE, HIGH, 1) == [(0, 4, 48), (4, 4, 50)]


def test_at_the_second_level_the_bass_and_the_chord_take_turns():
    """Two a bar, as Medium's caption says: the bass on the bar's first beat, then the first
    note of its chord struck in the second half, whatever the tempo lets a faster hand do."""
    hand = chosen(STRIDE, HIGH, 2)
    assert [(at, p) for at, _, p in hand] == [(0, 48), (3, 55), (4, 50), (7, 55)]


def test_at_a_hard_level_the_chords_are_whole():
    assert [p for at, _, p in chosen(STRIDE, HIGH, 4) if at == 1] == [48, 52, 55]
    assert [p for at, _, p in chosen(STRIDE, HIGH, 3) if at == 1] == [52, 55]  # C is the bass's


def test_the_bass_is_the_lowest_note_struck_with_it():
    """Over A, C and E would lie under it on these keys: left out."""
    chord = notes((0, 1, 45), (0, 1, 60), (0, 1, 64), (1, 1, 60), (1, 1, 64), (1, 1, 69))
    hand = chosen(chord, notes((0, 4, 83)), 4)
    assert [(at, p) for at, _, p in hand] == [(0, 57), (1, 48), (1, 52), (1, 57)]


def test_it_rests_where_the_accompaniment_does():
    hand = chosen(notes((0, 1, 48), (8, 1, 53)), notes((0, 12, 76)), 1)
    assert [(at, p) for at, _, p in hand] == [(0, 48), (8, 53)]
    assert hand[0][1] == 2  # to the end of its step, not over the silent bar


def test_a_fast_piece_is_struck_less_often():
    eighths = notes(*((i / 2, 0.5, 48 + 7 * (i % 2)) for i in range(16)))
    slow, fast = (
        {at for at, _, _ in chosen(eighths, HIGH, 4, tempo_bpm=bpm)} for bpm in (100, 200)
    )
    assert len(slow) == 16 and len(fast) == 8


def test_a_player_who_doubles_the_tune_is_not_its_accompaniment():
    sung = notes((0, 1, 72), (1, 1, 74), (2, 1, 76), (3, 1, 77))
    strings = notes((0, 1, 60), (1, 1, 62), (2, 1, 64), (3, 1, 65))
    bass = notes((0, 2, 48), (2, 2, 43))  # its C is the tune's too
    tune = [(0, i) for i in range(4)]
    assert without_doubles([sung, strings, bass], tune) == bass


@settings(max_examples=60, deadline=None)
@given(
    st.lists(
        st.tuples(st.integers(0, 63), st.integers(1, 16), st.integers(30, 90)),
        min_size=1,
        max_size=60,
    ),
    st.lists(st.integers(55, 88), min_size=1, max_size=16),
    st.sampled_from(LEVELS),
    st.sampled_from([2, 3, 4, 6]),
    st.sampled_from([50, 100, 180]),
)
def test_any_left_hand_is_the_piece_s_notes_on_the_keys_within_its_level(
    under, tune, level, beats_per_bar, tempo_bpm
):
    """Property: every note is one the piece strikes then, in some octave; on the keys
    given; no more at once than the level's, and none struck while held."""
    accompaniment = notes(*((s / 4, d / 4, p) for s, d, p in under))
    line = notes(*((i, 1, p) for i, p in enumerate(tune)))
    hand = left_hand(accompaniment, line, level, KEYS, beats_per_bar, tempo_bpm)
    written = {(n.beat, n.pitch % 12) for n in accompaniment}
    assert hand and {(n.beat, n.pitch % 12) for n in hand} <= written
    assert all(n.pitch in KEYS for n in hand)
    strikes = [list(group) for _, group in groupby(hand, key=lambda n: n.beat)]
    assert max(len(s) for s in strikes) <= HANDS[level - 1].together
    for before, after in zip(strikes, strikes[1:], strict=False):
        assert all(n.dur > 0 and n.beat + n.dur <= after[0].beat + 1e-6 for n in before)


@pytest.mark.parametrize("level", LEVELS)
def test_a_harder_level_never_plays_less(level):
    if level > 1:
        assert len(chosen(STRIDE, HIGH, level)) >= len(chosen(STRIDE, HIGH, level - 1))


# In a duet arranged from a piece ----------------------------------------------------------

META = {"tempo_bpm": 100, "time_signature": (4, 4)}
SUNG = notes(*((i, 1, p) for i, p in enumerate([76, 74, 72, 74, 76, 79, 77, 74])))


def duet(shift):
    """A duet of SUNG ``shift`` semitones up, its pianist's own left hand one held note."""
    piano = [("pianist", n.beat, n.dur, n.pitch + shift) for n in SUNG]
    return Song.model_validate(
        {
            "meta": {"title": "Sung", "tempo_bpm": 100, "time_signature": (4, 4)},
            "parts": {
                "pianist": {"instrument": "piano-88", "performer": "human"},
                "robot": {"instrument": "bottles-v1", "performer": "bot"},
            },
            "events": [
                {"part": part, "bar": int(at // 4) + 1, "beat": at % 4 + 1, "dur": dur, "pitch": p}
                for part, at, dur, p in [*piano, ("pianist", 0, 8, 41), ("robot", 0, 1, 72)]
            ],
        }
    )


def left_of(song):
    return [(e.bar, e.beat, e.pitch) for e in song.part_events("pianist") if e.pitch < 72]


def test_a_duet_s_left_hand_is_chosen_from_the_piece_it_was_arranged_from():
    """In the duet's key, two semitones up, and for its bars; its bottles as written."""
    longer = [*STRIDE, *notes((8, 1, 48))]
    made = with_the_bottles(duet(2), "piano", 1, read([SUNG, longer], META))
    assert left_of(made) == [(1, 1, 62), (2, 1, 64)]
    assert made.part_events("robot") == duet(2).part_events("robot")


def test_a_bar_the_duet_leaves_the_pianist_silent_has_no_tune_only_a_left_hand():
    """The bottles have the tune. In bar 1 the pianist has only a bass, and gets the tune; in
    bar 2 nothing, so no tune, and at a level the left hand the piece has there."""
    whole = duet(0)
    bass = whole.events[0].model_copy(update={"pitch": 48, "dur": 2})
    sung = [e.model_copy(update={"part": "robot"}) for e in whole.part_events("pianist")]
    shared = whole.with_events([bass, *(e for e in sung if e.pitch != 41)])
    piece = read([SUNG, STRIDE], META)
    melody, easy = (with_the_bottles(shared, split, 1, piece) for split in ("tune", "piano"))
    assert [e.pitch % 12 for e in melody.part_events("pianist")] == [n.pitch % 12 for n in SUNG[:4]]
    assert {e.bar for e in melody.part_events("pianist")} == {1}
    tune = {(e.bar, e.beat, e.pitch) for e in melody.part_events("pianist")}
    left = {(e.bar, e.beat, e.pitch) for e in easy.part_events("pianist")} - tune
    assert {bar for bar, _, _ in left} == {1, 2}


def test_a_duet_of_a_tune_alone_keeps_the_left_hand_its_songwriter_wrote():
    made = with_the_bottles(duet(0), "piano", 1, read([SUNG], META))
    assert {p % 12 for _, _, p in left_of(made)} == {41 % 12}


def test_a_duet_with_no_left_hand_written_or_in_its_piece_is_given_none():
    whole = duet(0)
    bare = whole.with_events([e for e in whole.events if e.pitch != 41])
    made = with_the_bottles(bare, "piano", 4, read([SUNG], META))
    assert [e.pitch for e in made.part_events("pianist")] == [n.pitch for n in SUNG]
    assert (made.parts["pianist"].hand, made.parts["pianist"].levels) == ("right", ())


def test_a_duet_with_no_original_or_another_piece_s_has_its_own_left_hand():
    other = notes(*((i, 1, p) for i, p in enumerate([60, 61, 66, 71, 70, 63, 61, 68])))
    for original in (None, read([other, STRIDE], META)):
        left = left_of(with_the_bottles(duet(0), "piano", 1, original))
        assert {p % 12 for _, _, p in left} == {41 % 12}
