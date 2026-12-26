"""The left hand the orchestrator chooses under a tune (duet.orchestrator.left_hand)."""

from itertools import groupby

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from duet.music.song import Song
from duet.music.track import TrackNote
from duet.orchestrator.for_piano import Read, both_hands
from duet.orchestrator.left_hand import HANDS, left_hand, without_doubles
from helpers import read, with_the_bottles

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


@pytest.mark.parametrize("tempo_bpm", [40, 60, 100, 180, 280])
@pytest.mark.parametrize("beats_per_bar", [2, 3, 4])
def test_easy_holds_the_bass_and_medium_strikes_twice_a_bar_at_any_tempo(beats_per_bar, tempo_bpm):
    """As their buttons say, however slow or fast the piece."""
    beats = notes(*((i, 1, 55 if i % beats_per_bar else 48) for i in range(2 * beats_per_bar)))
    tune = notes((0, 2 * beats_per_bar, 76))
    easy, medium = (
        [int(at // beats_per_bar) for at, _, _ in chosen(beats, tune, level, beats_per_bar, bpm)]
        for level, bpm in ((1, tempo_bpm), (2, tempo_bpm))
    )
    assert len(easy) <= 4 and medium == [0, 0, 1, 1]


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


def test_where_the_bottles_have_the_tune_the_pianist_s_note_of_its_name_is_accompaniment():
    """The bottles play the tune's octave leap (C5 C5 C6) while the pianist has chords under
    it, their top a C5 with the C6: Melody plays the tune's C6, not that C5 (Brahms'
    Lullaby's "Morgen früh")."""
    tune = [(0, 1, 76), (1, 1, 79), (2, 0.5, 72), (2.5, 0.5, 72), (3, 1, 84), (4, 1, 81)]
    under = [(3, 1, 72), (4, 1, 77)]  # the pianist's, under the bottles' C6 and A5
    song = Song.model_validate(
        {
            "meta": {"title": "Leap", "tempo_bpm": 100, "time_signature": (4, 4)},
            "parts": {
                "pianist": {"instrument": "piano-88", "performer": "human"},
                "robot": {"instrument": "bottles-v1", "performer": "bot"},
            },
            "events": [
                {"part": part, "bar": int(at // 4) + 1, "beat": at % 4 + 1, "dur": dur, "pitch": p}
                for part, played in (("pianist", [*tune[:2], *under]), ("robot", tune[2:]))
                for at, dur, p in played
            ],
        }
    )
    piece = read([notes(*tune), notes((3, 2, 53))], META)  # the tune over an F
    melody = with_the_bottles(song, "tune", 1, piece)
    assert [e.pitch for e in melody.part_events("pianist")] == [p for _, _, p in tune]


def test_a_duet_that_ends_before_its_piece_ends_its_tune_there():
    """The piece goes on from the duet's last note (Für Elise's into its second part): its
    tune is played until that note, not after it in the same bar."""
    song = duet(0)
    ending = song.with_events([e for e in song.events if (e.bar, e.beat) <= (2, 2)])
    melody = with_the_bottles(ending, "tune", 1, read([SUNG], META))
    assert [e.pitch for e in melody.part_events("pianist")] == [n.pitch for n in SUNG[:6]]


def test_a_duet_with_no_original_or_another_piece_s_has_its_own_left_hand():
    other = notes(*((i, 1, p) for i, p in enumerate([60, 61, 66, 71, 70, 63, 61, 68])))
    for original in (None, read([other, STRIDE], META)):
        left = left_of(with_the_bottles(duet(0), "piano", 1, original))
        assert {p % 12 for _, _, p in left} == {41 % 12}


def test_a_note_the_tune_repeats_fast_is_played_each_time():
    """Three in half a beat, closer than the ear places them: each once."""
    fast = notes(*((bar * 4 + i / 6, 1 / 6, 72) for bar in range(2) for i in range(3)))
    song = duet(0)
    own = [
        song.events[0].model_copy(
            update={"part": "pianist", "bar": int(n.beat // 4) + 1, "beat": n.beat % 4 + 1}
            | {"pitch": 72, "dur": n.dur}
        )
        for n in fast
    ]
    bass = notes((0, 4, 48), (4, 4, 48))
    made = with_the_bottles(
        song.with_events([*own, *song.part_events("robot")]), "tune", 1, read([fast, bass], META)
    )
    beats = [(e.bar - 1) * 4 + e.beat - 1 for e in made.part_events("pianist")]
    assert beats == pytest.approx([n.beat for n in fast], abs=1e-5)


def test_a_section_and_a_turn_past_the_notes_left_go():
    """The held bass is not in the tune alone, which ends a bar sooner."""
    song = duet(0)
    held = song.events[0].model_copy(update={"bar": 2, "beat": 1, "pitch": 41, "dur": 8})
    spans = [{"name": "A", "bars": (1, 2)}, {"name": "B", "bars": (1, 3)}]
    turns = [{"bars": (1, 3), "lead": "pianist"}]
    longer = Song.model_validate(
        song.with_events([*song.events, held]).to_dict() | {"sections": spans, "turns": turns}
    )
    assert longer.bar_count == 3
    made = with_the_bottles(longer, "tune", 1, read([SUNG, STRIDE], META))
    assert made.bar_count == 2
    assert [s.name for s in made.sections] == ["A"] and not made.turns


def test_under_a_tune_at_the_piano_s_lowest_keys_the_left_hand_is_on_the_piano():
    low = notes(*((i, 1, p) for i, p in enumerate([28, 31, 33, 28, 76, 79, 77, 74])))
    hand = both_hands(Read("C major", [], low, STRIDE), 1, META)[len(low) :]
    assert hand and all(21 <= n.pitch < 33 for n in hand)
    assert not any(
        n.pitch == t.pitch and t.beat < n.beat + n.dur and n.beat < t.beat + t.dur
        for n in hand
        for t in low
    )


def test_a_bass_held_on_a_key_the_tune_takes_later_sounds_until_then():
    low = notes((0, 1, 45), (1, 1, 47), (2, 1, 48), (3, 1, 28))
    hand = both_hands(Read("C major", [], low, notes((0, 4, 52))), 1, META)[len(low) :]
    assert [(n.beat, n.dur, n.pitch) for n in hand] == [(0, 3, 28)]


def test_a_short_note_the_tune_cuts_a_little_is_still_struck():
    low = notes((0.25, 4, 28))
    hand = both_hands(
        Read("C major", [], low, notes((0.02, 0.25, 52))), 4, META | {"tempo_bpm": 40}
    )[len(low) :]
    assert [(n.beat, round(n.dur, 2)) for n in hand] == [(0.02, 0.23)]


def test_a_note_repeated_beside_the_tune_s_is_the_left_hand_s():
    """The piece holds one note where the pianist's part repeats it: the others are kept."""
    song = duet(0)
    line = notes((0, 1, 72), (1, 1, 76), (2, 1, 79), (3, 1, 74))
    played = [*notes(*((i / 4, 0.25, 72) for i in range(4))), *line[1:]]
    own = [
        song.events[0].model_copy(
            update={"bar": 1, "beat": n.beat + 1, "pitch": n.pitch, "dur": n.dur}
        )
        for n in played
    ]
    made = with_the_bottles(
        song.with_events([*own, *song.part_events("robot")]), "piano", 5, read([line], META)
    )
    assert [e.beat for e in made.part_events("pianist") if e.pitch % 12 == 0] == [
        1,
        1.25,
        1.5,
        1.75,
    ]


def test_a_bass_whose_key_the_tune_takes_at_once_is_not_struck():
    low = notes((0.02, 4, 28))
    assert both_hands(Read("C major", [], low, notes((0, 4, 52))), 1, META) == low


def test_a_syncopation_the_duet_straightened_is_the_piece_s():
    """No note of the piece's is moved onto its next."""
    line = notes((0, 0.75, 72), (0.75, 0.25, 76), (1, 1, 79), (2, 1, 76), (3, 1, 74))
    song = duet(0)
    own = [
        song.events[0].model_copy(update={"bar": 1, "beat": at, "pitch": p, "dur": 1})
        for at, p in ((1, 72), (2, 76), (3, 76), (4, 74))
    ]
    shared = song.with_events([*own, *song.part_events("robot")])
    for split in ("tune", "piano"):  # nor is the note moved a left hand
        made = with_the_bottles(shared, split, 1, read([line], META))
        assert [(e.beat, e.pitch) for e in made.part_events("pianist")] == [
            (n.beat + 1, n.pitch) for n in line
        ]
