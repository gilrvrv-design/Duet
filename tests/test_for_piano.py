"""A piano part made from a tune (duet.orchestrator.for_piano): its left hand in the
octave under the tune at every level, and the part fitted by the orchestrator onto the
keys of the piano that plays it (performers.fitted_to_keys), as a two-octave piano board
has them."""

from itertools import pairwise

import pytest

from duet.instruments.profile import KeyboardProfile, keyboard_profile
from duet.music.pitch import midi_to_name
from duet.music.song import load_song
from duet.orchestrator.performers import fitted_to_keys, in_use
from duet.songwriter.midi_io import piano_midi_file, read_piece
from helpers import ROOT, found_once, make_song, song_for_piano, with_the_bottles

SONGS = sorted((ROOT / "examples").glob("*.json"))
ORIGINALS = sorted((ROOT / "examples" / "originals").glob("*.mid"))
LEVELS = [("piano", 1), ("piano", 2), ("piano", 4)]  # Easy, Medium, Hard
MELODY = ("tune", 1)
KEYBOARD = keyboard_profile()  # the site's piano: on screen, and the virtual pianist's
# a piano board set up over a 25-key keyboard, C3 to C5 (its strip's lowest and highest)
TWO_OCTAVES = in_use(KeyboardProfile(KEYBOARD.instrument.revised({"range": [48, 72]})))


def made(path, bottles: bool, split: str, level: int):
    """The song at ``path`` as the Play page has it made: with the bottles from the duet and
    its original, else on the piano alone from its original, where it has one."""
    song = load_song(path)
    original = path.parent / "originals" / f"{path.stem}.mid"
    if bottles:
        piece = read_piece(original.read_bytes(), found_once) if original.exists() else None
        return with_the_bottles(song, split, level, piece)
    if original.exists():
        return piano_midi_file(original.read_bytes(), level=level, split=split, find=found_once)[0]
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


@pytest.mark.parametrize("path", ORIGINALS, ids=lambda p: p.stem)
def test_with_the_bottles_the_piano_has_the_tune_all_the_way_through(path):
    """Also where the duet gives it to the bottles (Twinkle's bars 5 to 8), when the bass the
    pianist has there is no tune: every note of the original's until the duet's last, in one
    register, leaping as the original does."""
    written = load_song(ROOT / "examples" / f"{path.stem}.json")
    last = max((e.bar, e.beat) for e in written.events)  # the duet ends there
    duet = made(ROOT / "examples" / f"{path.stem}.json", True, *MELODY)
    human = [e for e in duet.events if e.part == duet.part_played_by("human")]
    alone = piano_midi_file(path.read_bytes(), split="tune")[0]
    times = lambda events: [  # noqa: E731
        (e.bar, e.beat, e.pitch) for e in events if (e.bar, e.beat) <= last
    ]
    tune, played = times(alone.events), times(human)
    moved = {(p - t[2]) % 12 for t in tune for *at, p in played if at == [*t[:2]]}
    assert [t[:2] for t in tune] == [p[:2] for p in played] and len(moved) == 1
    leaps = lambda notes: [b[2] - a[2] for a, b in pairwise(notes)]  # noqa: E731
    assert leaps(played) == leaps(tune)  # no leap to the bass, nor one lost


def test_twinkle_s_bass_is_its_left_hand_where_the_bottles_have_the_tune():
    easy = made(ROOT / "examples" / "twinkle-twinkle.json", True, "piano", 1)
    bar = [(e.beat, midi_to_name(e.pitch)) for e in easy.part_events("pianist") if e.bar == 5]
    assert sorted(bar) == [(1, "C4"), (1, "G5"), (2, "G5"), (3, "F5"), (3, "G4"), (4, "F5")]


def test_easy_is_offered_for_any_left_hand_and_the_other_bars_stay_blank():
    """Night Walk's pianist has notes under the tune in 7 of 16 bars: Easy alone, playing in
    those bars and resting in the others."""
    path = ROOT / "examples" / "night-walk.json"
    assert offered(path, True) == (1,)
    melody, easy = (made(path, True, *way) for way in (MELODY, ("piano", 1)))
    tune = {(e.bar, e.beat, e.pitch) for e in melody.part_events("pianist")}
    left = [e for e in easy.part_events("pianist") if (e.bar, e.beat, e.pitch) not in tune]
    assert {e.bar for e in left} == {5, 6, 7, 8, 13, 14, 16}
    assert all(e.beat + e.dur <= 5 for e in left)  # none held into the next bar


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


def test_a_tune_is_played_where_a_tune_lies_on_the_piano():
    """The piano's profile has a tune lie from C4 to E6: a tune written above it (C6 to
    A6) is played an octave down, one there as written, one wider than it where the
    most of it is on those keys (none of it moved, as here, if that is as many)."""
    from duet.music.track import TrackNote
    from duet.orchestrator.for_piano import placed

    def at(*pitches):
        return [TrackNote(i, 1, p, 80) for i, p in enumerate(pitches)]

    keys = KEYBOARD.tune
    assert keys == (60, 88)
    assert [n.pitch for n in placed(at(84, 91, 93), keys)] == [72, 79, 81]
    assert [n.pitch for n in placed(at(72, 86), keys)] == [72, 86]
    assert [n.pitch for n in placed(at(55, 60, 72, 84, 96), keys)] == [55, 60, 72, 84, 96]
    assert [n.pitch for n in placed(at(84, 91), None)] == [84, 91]


@pytest.mark.parametrize("level", [1, 2, 4])
def test_a_duet_s_left_hand_ends_where_the_duet_does(level):
    """An original that goes on under the duet's last note (Twinkle's, a chord a beat
    after it) gives the left hand nothing after it: the tune and the bottles have ended."""
    from dataclasses import replace

    from duet.music.timing import beat_index
    from duet.music.track import TrackNote

    song = load_song(ROOT / "examples" / "twinkle-twinkle.json")
    piece = read_piece((ROOT / "examples" / "originals" / "twinkle-twinkle.mid").read_bytes())
    bar = song.meta.beats_per_bar
    last = max(beat_index(e.bar, e.beat, bar) for e in song.events)
    on = [TrackNote(last + 1, 1, p, 80) for p in (48, 52, 55)]  # still in the duet's bars
    piece = replace(piece, accompaniment=[*piece.accompaniment, *on])
    duet = with_the_bottles(song, "piano", level, piece)
    assert max(beat_index(e.bar, e.beat, bar) for e in duet.part_events("pianist")) <= last


def test_a_duet_begins_where_its_original_s_tune_does():
    """Twinkle after a two-bar introduction, the bottles alone in it as an arranger leaves
    them: the duet played is Twinkle from its first note, the introduction left out. An
    introduction the person has a left hand in is played."""
    from dataclasses import replace

    from duet.music.track import TrackNote

    song = load_song(ROOT / "examples" / "twinkle-twinkle.json")
    piece = read_piece((ROOT / "examples" / "originals" / "twinkle-twinkle.mid").read_bytes())
    bar = song.meta.beats_per_bar
    late = lambda notes: [replace(n, beat=n.beat + 2 * bar) for n in notes]  # noqa: E731
    introduced = replace(piece, tune=late(piece.tune), accompaniment=late(piece.accompaniment))
    bottles = song.part_played_by("bot")
    alone = [{"part": bottles, "bar": b, "beat": 1, "dur": 1, "pitch": 72} for b in (1, 2)]
    later = [e.revised({"bar": e.bar + 2}) for e in song.events]
    duet = song.rewritten([*later, *alone], song.parts)
    for way in (MELODY, ("piano", 2)):
        assert with_the_bottles(duet, *way, introduced) == with_the_bottles(song, *way, piece)
    under = [TrackNote(beat, 2, 48, 80) for beat in range(0, song.bar_count * bar + 2 * bar, 2)]
    accompanied = replace(introduced, accompaniment=under)
    assert with_the_bottles(duet, *MELODY, accompanied).bar_count == song.bar_count
    assert with_the_bottles(duet, "piano", 2, accompanied).bar_count == song.bar_count + 2
    # a few notes an arranger gives the person in the introduction are no tune: with the
    # tune alone they are not played, and the duet begins at the tune
    pianist = song.part_played_by("human")
    stray = [{"part": pianist, "bar": b, "beat": 3, "dur": 1, "pitch": 48} for b in (1, 2)]
    strewn = song.rewritten([*later, *alone, *stray], song.parts)
    assert with_the_bottles(strewn, *MELODY, introduced) == with_the_bottles(song, *MELODY, piece)


def test_a_song_from_a_bar_on():
    """Its notes, annotations, sections and turns from that bar, counted from 1 again;
    what ends before it is gone, and what goes on past it begins at bar 1."""
    from duet.music.song import Annotation, Section

    song = load_song(ROOT / "examples" / "twinkle-twinkle.json").revised(
        {
            "annotations": (Annotation(bar=1, text="in"), Annotation(bar=5, text="tune")),
            "sections": (Section(name="in", bars=(1, 2)), Section(name="all", bars=(1, 8))),
        }
    )
    cut = song.from_bar(3)
    assert [(a.bar, a.text) for a in cut.annotations] == [(3, "tune")]
    assert [(s.name, s.bars) for s in cut.sections] == [("all", (1, 6))]
    assert [(e.bar + 2, e.beat, e.pitch) for e in cut.events] == [
        (e.bar, e.beat, e.pitch) for e in song.events if e.bar >= 3
    ]
    assert cut.bar_count == song.bar_count - 2
    assert all(s.bars[0] >= 1 for s in (*cut.sections, *cut.turns))
    assert song.from_bar(1) == song


def shared_out(bottles, pianist):
    """A tune of four bars, one note each: the original's, and a duet of it that gives the
    ``bottles`` and the ``pianist`` the bars named."""
    from duet.music.track import TrackNote
    from duet.orchestrator.for_piano import Read

    pitch = {1: 72, 2: 74, 3: 76, 4: 77}
    song = make_song(
        robot=[(b, 1, 2, midi_to_name(pitch[b])) for b in bottles],
        pianist=[(b, 1, 2, midi_to_name(pitch[b] - 12)) for b in pianist],
    )
    return song, lambda bars: Read(
        "C:major", [], [TrackNote(4 * (b - 1), 2, pitch[b], 80) for b in bars], []
    )


def test_what_the_pianist_answers_the_bottles_tune_with_is_kept():
    """The original's tune all the bottles': the pianist's own notes stay, in bar 1 too."""
    song, original = shared_out(bottles=(2, 4), pianist=(1, 3))
    made = with_the_bottles(song, *MELODY, original((2, 4)))
    assert [e.bar for e in made.part_events("pianist")] == [1, 3]
    song, original = shared_out(bottles=(2, 3, 4), pianist=(1,))
    assert with_the_bottles(song, *MELODY, original((2, 3, 4))).part_events("pianist")


def test_an_introduction_that_is_all_the_bottles_play_is_kept():
    song, original = shared_out(bottles=(1, 2), pianist=(3, 4))
    made = with_the_bottles(song, *MELODY, original((3, 4)))
    assert [e.bar for e in made.part_events("robot")] == [1, 2]
