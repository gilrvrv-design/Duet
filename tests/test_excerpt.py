"""The opening of a long piece, to where the music comes home (duet.songwriter.excerpt)."""

from collections.abc import Collection

from duet.songwriter.excerpt import opening
from helpers import make_song

BROKEN = ("E5", "C5", "G5", "E5")


def phrases(bars: int, home: Collection[int]):
    """A piece of ``bars`` bars in C: the tune on E over G, but home, on C over C, in the
    bars ``home``, where the next phrase leads in on the last beat."""
    tune, bass = [], []
    for bar in range(1, bars + 1):
        if bar in home:
            tune += [(bar, 1, 2, "C5"), (bar, 4, 1, "E5")]
            bass += [(bar, 1, 2, "C3"), (bar, 3, 1, "E3")]
        else:
            tune += [(bar, 1, 1, "E5"), (bar, 2, 1, "F5"), (bar, 3, 2, "C5")]
            bass += [(bar, 1, 4, "G2")]
    return make_song(robot=tune, pianist=bass)


def test_a_piece_short_enough_is_whole():
    piece = phrases(16, home=(8, 16))
    assert opening(piece, 16) is piece


def test_it_ends_where_the_music_comes_home_and_the_next_phrase_s_lead_in_is_left_out():
    cut = opening(phrases(40, home=(5, 11, 24)), 16)
    last = [(e.beat, e.pitch) for e in cut.events if e.bar == 11]
    assert cut.bar_count == 11 and max(e.bar for e in cut.events) == 11
    assert sorted(last) == [(1, 48), (1, 72), (3, 52)]  # not E5, which leads on


def test_of_two_endings_as_good_the_later_is_taken():
    assert opening(phrases(40, home=(9, 15)), 16).bar_count == 15


def test_a_tune_alone_ends_where_it_reaches_home_and_rests():
    moving = [(bar, beat, 1, p) for bar in range(1, 41) for beat, p in enumerate(BROKEN, 1)]
    line = [n for n in moving if n[0] != 13]
    line += [(13, 1, 3, "C5"), (13, 4, 1, "G4"), (41, 1, 4, "C5")]
    cut = opening(make_song(robot=line), 16)
    assert cut.bar_count == 13
    assert [e.pitch for e in cut.events if e.bar == 13] == [72]  # not G4, which leads on


def test_a_note_held_past_the_end_stops_there():
    held = [(bar, 1, 12, "E5") for bar in range(1, 41, 3)]
    assert opening(make_song(robot=held), 16).bar_count <= 16
