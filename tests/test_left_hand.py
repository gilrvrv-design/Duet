"""The left hand the orchestrator chooses under a tune (duet.orchestrator.left_hand)."""

from itertools import groupby

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from duet.music.song import Song
from duet.music.track import TrackNote
from duet.orchestrator.for_piano import with_the_bottles
from duet.orchestrator.left_hand import HANDS, left_hand, without_doubles

LEVELS = range(1, len(HANDS) + 1)


def notes(*played):
    """Notes of (start, beats, pitch)."""
    return [TrackNote(start, dur, pitch, 80) for start, dur, pitch in played]


def chosen(accompaniment, tune, level, beats_per_bar=4, tempo_bpm=100):
    hand = left_hand(accompaniment, tune, level, beats_per_bar, tempo_bpm)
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
    hand = chosen(STRIDE, HIGH, 2)
    assert [(at, p) for at, _, p in hand] == [
        (0, 48), (1, 55), (2, 48), (3, 55), (4, 50), (5, 55), (6, 50), (7, 55),
    ]  # fmt: skip


def test_at_a_hard_level_the_chords_are_whole():
    assert [p for at, _, p in chosen(STRIDE, HIGH, 4) if at == 1] == [52, 55, 60]
    assert [p for at, _, p in chosen(STRIDE, HIGH, 3) if at == 1] == [52, 55]  # C is the bass's


def test_a_bass_that_walks_goes_down_as_written():
    walking = notes(*((i, 1, p) for i, p in enumerate([48, 47, 45, 43])))
    assert [p for _, _, p in chosen(walking, HIGH, 4)] == [48, 47, 45, 43]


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


def test_a_low_tune_moves_the_hand_down_only_under_it():
    tune = notes(
        *((i, 1, 72) for i in range(16)), (16, 1, 50), *((i, 1, 72) for i in range(17, 32))
    )
    hand = chosen(notes(*((i, 4, 48) for i in range(0, 32, 4)), (16, 4, 52)), tune, 1)
    assert {p for at, _, p in hand if at != 16} == {48}
    assert all(p < 50 for at, _, p in hand if at == 16)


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
def test_any_left_hand_is_the_piece_s_notes_under_the_tune_within_its_level(
    under, tune, level, beats_per_bar, tempo_bpm
):
    """Property: every note is one the piece strikes then, in some octave; under the tune
    as it is struck; no more at once than the level's, and none struck while held."""
    accompaniment = notes(*((s / 4, d / 4, p) for s, d, p in under))
    line = notes(*((i, 1, p) for i, p in enumerate(tune)))
    hand = left_hand(accompaniment, line, level, beats_per_bar, tempo_bpm)
    written = {(n.beat, n.pitch % 12) for n in accompaniment}
    assert hand and {(n.beat, n.pitch % 12) for n in hand} <= written
    for n in hand:
        assert all(n.pitch < t.pitch for t in line if t.beat <= n.beat < t.beat + t.dur)
    strikes = [list(group) for _, group in groupby(hand, key=lambda n: n.beat)]
    assert max(len(s) for s in strikes) <= HANDS[level - 1].together
    for before, after in zip(strikes, strikes[1:], strict=False):
        assert all(n.dur > 0 and n.beat + n.dur <= after[0].beat + 1e-6 for n in before)


@pytest.mark.parametrize("level", LEVELS)
def test_a_harder_level_never_plays_less(level):
    if level > 1:
        assert len(chosen(STRIDE, HIGH, level)) >= len(chosen(STRIDE, HIGH, level - 1))


# In a duet arranged from a piece ----------------------------------------------------------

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
    return [(e.bar, e.beat, e.pitch) for e in song.part_events("pianist") if e.pitch < 60]


def test_a_duet_s_left_hand_is_chosen_from_the_piece_it_was_arranged_from():
    """In the duet's key, two semitones up, and for its bars; its bottles as written."""
    longer = [*STRIDE, *notes((8, 1, 48))]
    made = with_the_bottles(duet(2), "piano", 1, [SUNG, longer])
    assert left_of(made) == [(1, 1, 50), (2, 1, 52)]
    assert made.part_events("robot") == duet(2).part_events("robot")


def test_a_duet_with_no_original_or_another_piece_s_has_its_own_left_hand():
    other = notes(*((i, 1, p) for i, p in enumerate([60, 61, 66, 71, 70, 63, 61, 68])))
    for original in (None, [other, STRIDE]):
        left = left_of(with_the_bottles(duet(0), "piano", 1, original))
        assert {p % 12 for _, _, p in left} == {41 % 12}
