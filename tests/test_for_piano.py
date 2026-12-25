"""A piano part made from a tune (duet.orchestrator.for_piano) is made on the keys a
person's part is made on, the keyboard profile's ``part_keys``: two octaves, at every
level, with the bottles or on the piano alone."""

import pytest

from duet.instruments.profile import keyboard_profile
from duet.music.song import load_song
from duet.music.track import TrackNote
from duet.orchestrator.accompaniment import _triad, pianist_part
from duet.orchestrator.for_piano import (
    Read,
    _both_hands,
    keys_for,
    song_for_piano,
    tune_on,
    with_the_bottles,
)
from duet.songwriter.midi_io import piano_midi_file
from helpers import ROOT

SONGS = sorted((ROOT / "examples").glob("*.json"))
KEYBOARD = keyboard_profile()
WAYS = [("tune", 1), ("piano", 1), ("piano", 2), ("piano", 4)]  # Melody, Easy, Medium, Hard


def made(path, bottles: bool, split: str, level: int):
    """The song at ``path`` as the Play page has it made: with the bottles from the duet,
    else on the piano alone from its original where it has one."""
    song = load_song(path)
    if bottles:
        return with_the_bottles(song, split, level)
    original = path.parent / "originals" / f"{path.stem}.mid"
    if original.exists():
        return piano_midi_file(original.read_bytes(), level=level, split=split)[0]
    return song_for_piano(song, split, level)


def test_a_person_s_part_is_made_on_two_octaves_of_keys():
    assert KEYBOARD.part_keys == 25  # C to C


@pytest.mark.parametrize("bottles", [False, True], ids=["alone", "with-bottles"])
@pytest.mark.parametrize("path", SONGS, ids=lambda p: p.stem)
def test_every_level_of_a_site_song_is_on_the_same_two_octaves(path, bottles):
    """Each level's part, both hands, lies on the part's range, ``part_keys`` keys from a
    white key, the same at every level (the Play page shows them)."""
    ranges = set()
    for split, level in WAYS:
        song = made(path, bottles, split, level)
        human = song.part_played_by("human")
        low, high = song.parts[human].range
        pitches = [e.pitch for e in song.part_events(human)]
        assert low <= min(pitches) and max(pitches) <= high, (split, level)
        ranges.add((low, high))
    ((low, high),) = ranges
    assert high - low + 1 == KEYBOARD.part_keys


def test_the_left_hand_is_under_the_tune_where_the_keys_leave_room():
    """Sunrise's tune is C5 to C6: the left hand is in the octave below it."""
    path = ROOT / "examples" / "sunrise.json"
    tune = {(e.bar, e.beat, e.pitch) for e in made(path, False, "tune", 1).events}
    for level in (1, 2, 4):
        left = [e for e in made(path, False, "piano", level).events
                if (e.bar, e.beat, e.pitch) not in tune]  # fmt: skip
        assert left and all(60 <= e.pitch < 72 for e in left)


def test_a_tune_wider_than_the_keys_moves_by_passages_onto_them():
    """Two octaves and a fifth: the notes past the keys move an octave, as a passage."""
    pitches = [60, 64, 67, 72, 76, 79, 84, 88, 91]
    tune = [TrackNote(i, 1, p, 80) for i, p in enumerate(pitches)]
    keys = keys_for(tune, KEYBOARD)
    on = [n.pitch for n in tune_on(tune, keys)]
    assert all(p in keys for p in on) and len(on) == len(tune)
    assert all(a - b in (0, 12, -12) for a, b in zip(on, pitches, strict=True))


def test_the_left_hand_moves_down_an_octave_where_the_tune_comes_down_to_it():
    """C3 to C5, the tune E4 then C4, the left hand's C chord in the octave under E4: under
    C4, its C moves down an octave, and the chord stays whole."""
    tune = [TrackNote(0, 4, 64, 80), TrackNote(4, 4, 60, 80)]
    played = Read("C major", [("C", _triad(0, False))] * 2, tune)
    notes = _both_hands(played, "p", 4, 4, range(48, 73))
    for bar, top in ((1, 64), (2, 60)):
        left = [e["pitch"] for e in notes if e["bar"] == bar and e["vel"] != 80]
        assert {p % 12 for p in left} == {0, 4, 7} and all(48 <= p < top for p in left)


@pytest.mark.parametrize("root", range(12))
def test_a_hard_left_hand_plays_every_triad_whole_in_an_octave(root):
    for minor in (False, True):
        triad = _triad(root, minor)
        notes = pianist_part("p", [("x", triad)], 4, 47, 58, 4)
        pitches = [e["pitch"] for e in notes[:3]]
        assert sorted(p % 12 for p in pitches) == sorted(triad)
        assert all(47 <= p <= 58 for p in pitches)
