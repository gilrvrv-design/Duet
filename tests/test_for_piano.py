"""A piano part made from a tune (duet.orchestrator.for_piano): its left hand in the
octave under the tune at every level, and the part fitted by the orchestrator onto the
keys of the piano that plays it (performers.fitted_to_keys), as a two-octave piano board
has them."""

import pytest

from duet.instruments.profile import KeyboardProfile, keyboard_profile
from duet.music.song import load_song
from duet.orchestrator.accompaniment import _triad, pianist_part
from duet.orchestrator.for_piano import song_for_piano, with_the_bottles
from duet.orchestrator.performers import fitted_to_keys, in_use
from duet.songwriter.midi_io import piano_midi_file
from helpers import ROOT

SONGS = sorted((ROOT / "examples").glob("*.json"))
LEVELS = [("piano", 1), ("piano", 2), ("piano", 4)]  # Easy, Medium, Hard
MELODY = ("tune", 1)
KEYBOARD = keyboard_profile()  # the site's piano: on screen, and the virtual pianist's
# a piano board set up over a 25-key keyboard, C3 to C5 (its strip's lowest and highest)
TWO_OCTAVES = in_use(KeyboardProfile(KEYBOARD.instrument.revised({"range": [48, 72]})))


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


def pianist(song) -> list[int]:
    return [e.pitch for e in song.part_events(song.part_played_by("human"))]


@pytest.mark.parametrize("bottles", [False, True], ids=["alone", "with-bottles"])
@pytest.mark.parametrize("path", SONGS, ids=lambda p: p.stem)
def test_a_level_adds_at_most_the_octave_under_the_tune(path, bottles):
    """On the site's piano a level's left hand is in the octave under the tune, so each
    level needs the keys of the tune and that octave at most."""
    tune = pianist(made(path, bottles, *MELODY))
    for split, level in LEVELS:
        both = pianist(made(path, bottles, split, level))
        assert min(tune) - 12 <= min(both) and max(both) == max(tune), level


@pytest.mark.parametrize("bottles", [False, True], ids=["alone", "with-bottles"])
@pytest.mark.parametrize("path", SONGS, ids=lambda p: p.stem)
def test_every_level_is_fitted_onto_a_two_octave_piano(path, bottles):
    """The orchestrator fits each level's part, both hands, onto the keys of the piano
    that plays it: a board's 25 keys, C3 to C5."""
    for split, level in [MELODY, *LEVELS]:
        fitted, _ = fitted_to_keys(made(path, bottles, split, level), TWO_OCTAVES)
        notes = pianist(fitted)
        assert notes and all(48 <= p <= 72 for p in notes), (split, level)


def test_the_left_hand_is_in_the_octave_under_the_tune():
    """Sunrise's tune is C5 to C6: every level's left hand is C4 to B4, the octave under
    it, where it was C3 to B3 before."""
    path = ROOT / "examples" / "sunrise.json"
    tune = {(e.bar, e.beat, e.pitch) for e in made(path, False, *MELODY).events}
    for split, level in LEVELS:
        left = [e for e in made(path, False, split, level).events
                if (e.bar, e.beat, e.pitch) not in tune]  # fmt: skip
        assert left and all(60 <= e.pitch < 72 for e in left)


@pytest.mark.parametrize("root", range(12))
def test_a_hard_left_hand_plays_every_triad_whole_in_an_octave(root):
    for minor in (False, True):
        triad = _triad(root, minor)
        notes = pianist_part("p", [("x", triad)], 4, 47, 58, 4)
        pitches = [e["pitch"] for e in notes[:3]]
        assert sorted(p % 12 for p in pitches) == sorted(triad)
        assert all(47 <= p <= 58 for p in pitches)


def offered(path, bottles: bool) -> tuple[int, ...]:
    song = made(path, bottles, *MELODY)
    return song.parts[song.part_played_by("human")].levels


def test_a_level_is_offered_only_where_the_song_has_it():
    """Für Elise's original has a bass note under the tune most bars, but neither one in
    each half bar nor chords: Easy alone besides Melody. The Entertainer's written left hand
    has all three; the tune alone (Twinkle's original) has none."""
    examples = ROOT / "examples"
    assert offered(examples / "fur-elise.json", False) == (1,)
    assert offered(examples / "the-entertainer.json", False) == (1, 2, 4)
    assert offered(examples / "twinkle-twinkle.json", False) == ()


@pytest.mark.parametrize("bottles", [False, True], ids=["alone", "with-bottles"])
@pytest.mark.parametrize("path", SONGS, ids=lambda p: p.stem)
def test_every_offered_level_keeps_the_tune_and_fits_the_keys(path, bottles):
    """At each level offered, the part has the tune as Melody plays it, whole, and fits a
    two-octave piano; a level is offered the same whichever is asked."""
    melody = made(path, bottles, *MELODY)
    tune = {
        (e.bar, e.beat, e.pitch) for e in melody.events if e.part == melody.part_played_by("human")
    }
    for level in offered(path, bottles):
        song = made(path, bottles, "piano", level)
        human = song.part_played_by("human")
        assert song.parts[human].levels == offered(path, bottles)
        assert tune <= {(e.bar, e.beat, e.pitch) for e in song.part_events(human)}, level
        fitted, _ = fitted_to_keys(song, TWO_OCTAVES)
        assert all(48 <= p <= 72 for p in pianist(fitted))


@pytest.mark.parametrize("root", range(12))
def test_a_medium_left_hand_plays_each_chords_root_then_its_fifth(root):
    for minor in (False, True):
        triad = _triad(root, minor)
        notes = pianist_part("p", [("x", triad), ("x", triad)], 2, 47, 58, 4)
        assert [e["pitch"] % 12 for e in notes] == [triad[0], triad[2]] * 2
        assert [e["beat"] for e in notes] == [1, 3, 1, 3]


def left_hand(song, tune) -> dict[int, list]:
    """The notes of ``song``'s person's part that are not the ``tune``, by bar."""
    bars: dict[int, list] = {}
    for e in song.part_events(song.part_played_by("human")):
        if (e.bar, e.beat, e.pitch) not in tune:
            bars.setdefault(e.bar, []).append(e)
    return bars


@pytest.mark.parametrize("bottles", [False, True], ids=["alone", "with-bottles"])
@pytest.mark.parametrize("path", SONGS, ids=lambda p: p.stem)
def test_every_level_plays_the_notes_of_hards_chords(path, bottles):
    """Each bar's left hand at Easy and Medium is of the chord Hard plays whole there, and
    Medium's is its root, then its fifth: no level plays a note the chords do not have."""
    melody = made(path, bottles, *MELODY)
    tune = {(e.bar, e.beat, e.pitch) for e in melody.part_events(melody.part_played_by("human"))}
    hard = {
        b: {e.pitch % 12 for e in notes}
        for b, notes in left_hand(made(path, bottles, "piano", 4), tune).items()
    }
    for level in (1, 2):
        for bar, notes in left_hand(made(path, bottles, "piano", level), tune).items():
            assert {e.pitch % 12 for e in notes} <= hard[bar], (level, bar)
            if level == 2 and len(notes) == 2:
                low, high = (e.pitch % 12 for e in sorted(notes, key=lambda e: e.beat))
                assert (high - low) % 12 == 7, bar  # root, then fifth
