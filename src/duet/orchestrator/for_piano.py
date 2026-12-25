"""A song played on the piano alone: a way to play it, as the tempo is, so the
orchestrator's to adapt, and stored nowhere. By rules only.

The tune is found note by note, whoever plays it (duet.orchestrator.melody), and is the
person's right hand, whole, in the octave it was written in: alone ("tune"), or over a left
hand written from the chords of every note at a level, in the octave under its lowest note
("piano"), so a level adds no more than that octave to the keys the part needs.
One part, no bottles, no repair. A duet's piano part is the same both hands
(``both_hands``), the bottles beside it (duet.songwriter.arrange_midi), and a duet may be
played with its piano part made so from the tune of its own, at any level, its bottles as
written (``with_the_bottles``). The part says the levels the song's own music has
(``levels``): a level it has nothing for would only add notes it never plays. What keys there
are, and which a microphone hears, is not known here: a practice fits the part to them
(duet.orchestrator.performers.fitted_to_keys).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import Literal

from duet.music.song import DUO, Duo, PartInfo, Song
from duet.music.timing import beat_index
from duet.music.track import TrackNote, events
from duet.orchestrator.accompaniment import PIANIST_LEVEL, Chord, harmony, pianist_part
from duet.orchestrator.melody import tune_notes

PianoSplit = Literal["piano", "tune"]  # both hands, or the tune alone
Players = Sequence[Sequence[TrackNote]]  # each player's notes, whoever has the tune
NEARER = 0.5  # a player's notes change octave if that leaves at most this much of the leaps


@dataclass(frozen=True)
class Read:
    """What ``players`` play, read for the piano: the song's key, the chord of each bar
    (None: a bar with no notes), and its tune as one line, as written."""

    key: str
    chords: list[Chord | None]
    tune: list[TrackNote]


def read(players: Players, meta: dict) -> Read:
    """The key, chords and tune of what the ``players`` play; ``meta`` is the song's."""
    key, chords = harmony([n for notes in players for n in notes], meta["time_signature"][0])
    return Read(key, chords, _tune_of(players, meta))


# A level is offered where the song's own notes beside the tune do what it adds, in at
# least this share of the bars that have a chord: else the level's left hand is filled in
# by the rule, not heard in the song.
SUPPORTED = 0.5
LEVELS = (1, 2, 4)  # the left hand's: a note a bar, a note each half bar, a chord each half bar


def levels(players: Players, played: Read, beats_per_bar: int) -> tuple[int, ...]:
    """The levels of the left hand the song's own music has, besides its tune: 1 where
    something sounds under the tune in a bar, 2 where it strikes in both halves of the bar,
    4 where three pitch classes sound together (a chord), each in at least SUPPORTED of the
    bars with a chord. A level the song has nothing for would add notes it never plays."""
    tune = {(n.beat, n.pitch % 12) for n in played.tune}
    beside = [n for notes in players for n in notes if (n.beat, n.pitch % 12) not in tune]
    bars = [b for b, chord in enumerate(played.chords) if chord]
    by_bar: dict[int, list[TrackNote]] = {b: [] for b in bars}
    for n in beside:
        by_bar.get(int(n.beat // beats_per_bar), []).append(n)
    has = {
        1: lambda notes, start: bool(notes),
        2: lambda notes, start: _in_both_halves(notes, start, beats_per_bar),
        4: lambda notes, start: _a_chord(notes),
    }
    return tuple(
        level
        for level in LEVELS
        if sum(has[level](by_bar[b], b * beats_per_bar) for b in bars) >= SUPPORTED * len(bars)
    )


def _in_both_halves(notes: Sequence[TrackNote], start: float, beats_per_bar: int) -> bool:
    """Whether ``notes``, of the bar from ``start``, strike in both its halves."""
    half = start + (beats_per_bar + 1) // 2
    return (
        beats_per_bar > 1
        and any(n.beat < half for n in notes)
        and any(n.beat >= half for n in notes)
    )


def _a_chord(notes: Sequence[TrackNote]) -> bool:
    """Whether three pitch classes of ``notes`` sound together, as a note of them begins."""
    return any(
        len({o.pitch % 12 for o in notes if o.beat <= n.beat < o.beat + o.dur}) >= 3 for n in notes
    )


def both_hands(played: Read, part: str, level: int, beats_per_bar: int) -> list[dict]:
    """The events of ``part`` playing ``played`` with both hands: its tune in the right,
    over a left hand at ``level`` from its chords, in the octave under the tune's lowest
    note (every chord tone is in an octave, and so is a triad, as an inversion)."""
    right = events(part, played.tune, beats_per_bar)
    high = min(n.pitch for n in played.tune) - 1
    return right + pianist_part(part, played.chords, level, high - 11, high, beats_per_bar)


def for_piano(
    players: Players, meta: dict, split: PianoSplit, level: int = PIANIST_LEVEL, duo: Duo = DUO
) -> Song:
    """What the ``players`` play, for the person's part of ``duo`` alone, as ``split`` asks.
    ``meta`` is the song's (its time signature and tempo, and its title if it has one);
    ``level`` is the left hand's: the tune is whole."""
    played, beats_per_bar = read(players, meta), meta["time_signature"][0]
    notes = _hands(played, split, level, duo.human, beats_per_bar)
    part = PartInfo(
        instrument=duo.human_instrument,
        performer="human",
        hand=_hand(split),
        levels=levels(players, played, beats_per_bar),
    )
    return Song.model_validate(
        {
            "meta": {**meta, "key": played.key},
            "parts": {duo.human: part},
            "events": _from_their_first_bar(notes),
        }
    )


def _from_their_first_bar(notes: Sequence[dict]) -> list[dict]:
    """The events ``notes`` without the whole bars before the first of them: the piano
    alone opens with no silence where others had an introduction. A pickup keeps its place
    in its bar."""
    before = min((e["bar"] for e in notes), default=1) - 1
    return [{**e, "bar": e["bar"] - before} for e in notes]


def song_for_piano(score: Song, split: PianoSplit, level: int = PIANIST_LEVEL) -> Song:
    """``score`` for its person's part alone, as ``split`` asks (``for_piano``), the tune
    found in all its parts."""
    human = score.part_played_by("human")
    duo = Duo(human=human, human_instrument=score.parts[human].instrument)
    return for_piano(list(_players(score).values()), _meta(score), split, level, duo)


def with_the_bottles(score: Song, split: PianoSplit, level: int = PIANIST_LEVEL) -> Song:
    """``score``, a duet, its bots' parts as written and its person's played as ``split``
    asks: the tune of the person's own part (found note by note: as written, where it is
    one line), alone or over a left hand at ``level`` from the chords of all the parts."""
    players, meta, human = _players(score), _meta(score), score.part_played_by("human")
    key, chords = harmony(
        [n for notes in players.values() for n in notes], score.meta.beats_per_bar
    )
    played = Read(key, chords, _tune_of([players[human]], meta))
    notes = _hands(played, split, level, human, score.meta.beats_per_bar)
    offered = levels(list(players.values()), played, score.meta.beats_per_bar)
    part = score.parts[human].revised({"hand": _hand(split), "range": None, "levels": offered})
    bots = [e for e in score.events if e.part != human]
    return score.revised({"parts": {**score.parts, human: part}, "events": (*notes, *bots)})


def _hands(played: Read, split: PianoSplit, level: int, part: str, beats_per_bar: int) -> list:
    """The events of ``part`` playing ``played`` as ``split`` asks."""
    if split == "piano":
        return both_hands(played, part, level, beats_per_bar)
    return events(part, played.tune, beats_per_bar)


def _hand(split: PianoSplit) -> str:
    return "both" if split == "piano" else "right"


def _players(score: Song) -> dict[str, list[TrackNote]]:
    """Each part's notes, as one player's."""
    players: dict[str, list[TrackNote]] = {part: [] for part in score.parts}
    for e in score.events:
        start = beat_index(e.bar, e.beat, score.meta.beats_per_bar)
        players[e.part].append(TrackNote(start, e.dur, e.pitch, e.vel))
    return players


def _meta(score: Song) -> dict:
    """What ``for_piano`` reads of ``score``'s meta."""
    return {
        "title": score.meta.title,
        "tempo_bpm": score.meta.tempo_bpm,
        "time_signature": score.meta.time_signature,
    }


def _tune_of(players: Players, meta: dict) -> list[TrackNote]:
    """The tune of all the ``players``, as written, whoever has it: duet.orchestrator.melody
    finds it."""
    found = tune_notes(
        [[(n.beat, n.dur, n.pitch, n.vel) for n in notes] for notes in players],
        meta["time_signature"],
    )
    return _joined([(player, players[player][i]) for player, i in found])


def _joined(line: Sequence[tuple[int, TrackNote]]) -> list[TrackNote]:
    """The notes of ``line``, each with its player, as one tune. Players may play it octaves
    apart: each one's notes move, all alike, by the octaves that bring them nearest to the
    others' where the tune passes between them (``_nearest_octaves``). The
    player with the most of it stays where they are."""
    first, *others = [player for player, _ in Counter(player for player, _ in line).most_common()]
    octaves = {first: 0}
    for player in others:
        leaps = [  # from the player's note to the other's, already in place
            other.pitch + 12 * octaves[who] - own.pitch
            for a, b in pairwise(line)
            for (at, own), (who, other) in ((a, b), (b, a))
            if at == player and who in octaves
        ]
        octaves[player] = _nearest_octaves(leaps) if leaps else 0
    return [TrackNote(n.beat, n.dur, n.pitch + 12 * octaves[p], n.vel) for p, n in line]


def _nearest_octaves(leaps: Sequence[int]) -> int:
    """The octaves up that make ``leaps`` (semitones up to other notes) least in all, if
    much less (NEARER) than they are; else none."""

    def left(octaves: int) -> int:
        return sum(abs(leap - 12 * octaves) for leap in leaps)

    best = min(range(min(leaps) // 12, max(leaps) // 12 + 2), key=left)
    return best if left(best) <= NEARER * left(0) else 0
