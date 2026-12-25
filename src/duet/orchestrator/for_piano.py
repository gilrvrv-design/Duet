"""A song played on the piano alone: a way to play it, as the tempo is, so the
orchestrator's to adapt, and stored nowhere. By rules only.

The tune is found note by note, whoever plays it (duet.orchestrator.melody), and is the
person's right hand: alone ("tune"), or over a left hand written from the chords of every
note at a level, under it ("piano"). Both hands are made on the keys a person's part is
made on (the keyboard profile's ``part_keys``, two octaves): those that hold the most of
the tune as written (``keys_for``), its passages off them moved on by octaves, the left
hand in the octave below it there, else in their lowest octave. The part's ``range`` is
those keys, whatever the level. One part, no bottles, no repair. A duet's piano part is
the same both hands (``both_hands``), the bottles beside it (duet.songwriter.arrange_midi),
and a duet may be played with its piano part made so from the tune of its own, at any
level, its bottles as written (``with_the_bottles``). What keys a board's piano has, and
which a microphone hears, is not known here: a practice fits the part to them
(duet.orchestrator.performers.fitted_to_keys).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, replace
from itertools import pairwise
from typing import Literal

from duet.instruments.profile import KeyboardProfile, keyboard_profile
from duet.music.pitch import is_black_key
from duet.music.song import DUO, Duo, PartInfo, Song
from duet.music.timing import beat_index
from duet.music.track import TrackNote, events
from duet.orchestrator.accompaniment import PIANIST_LEVEL, Chord, harmony, pianist_part
from duet.orchestrator.melody import tune_notes
from duet.orchestrator.passages import OCTAVE, Note, onto_keys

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


def keys_for(tune: Sequence[TrackNote], keyboard: KeyboardProfile) -> range:
    """The keys a part with ``tune`` is made on: ``keyboard.part_keys`` of them side by
    side, from a white key to a white key, those that hold the most of the tune's notes;
    of those, the lowest, so the left hand has room under it."""
    n = keyboard.part_keys
    starts = [k for k in range(keyboard.low, keyboard.high - n + 2) if not is_black_key(k)]

    def holds(low: int) -> int:
        return sum(low <= note.pitch < low + n for note in tune)

    low = max(starts, key=lambda k: (holds(k), -k))
    return range(low, low + n)


def tune_on(tune: Sequence[TrackNote], keys: range) -> list[TrackNote]:
    """``tune`` on ``keys``: its passages off them moved on by octaves, every interval in
    one kept (``passages.onto_keys``)."""
    notes = [Note(n.beat, n.beat + n.dur, n.pitch) for n in tune]
    pitches = onto_keys(notes, keys, "right")
    return [replace(n, pitch=p) for n, p in zip(tune, pitches, strict=True) if p is not None]


def both_hands(
    played: Read, part: str, level: int, beats_per_bar: int, keyboard: KeyboardProfile
) -> list[dict]:
    """The events of ``part`` playing ``played`` with both hands, on the keys of
    ``keyboard`` a part is made on (``keys_for``), as ``_both_hands`` plays it."""
    keys = keys_for(played.tune, keyboard)
    return _both_hands(played, part, level, beats_per_bar, keys)


def _both_hands(played: Read, part: str, level: int, beats_per_bar: int, keys: range) -> list[dict]:
    """The events of ``part`` playing ``played`` with both hands on ``keys``: its tune in
    the right (``tune_on``), over a left hand at ``level`` from its chords, in the octave
    below the tune's lowest note, else in the keys' lowest octave (``_beside``)."""
    tune = tune_on(played.tune, keys)
    low = max(keys[0], min(n.pitch for n in tune) - OCTAVE)
    left = pianist_part(part, played.chords, level, low, low + OCTAVE - 1, beats_per_bar)
    return events(part, tune, beats_per_bar) + _beside(left, tune, keys, beats_per_bar)


def _beside(
    left: list[dict], tune: Sequence[TrackNote], keys: range, beats_per_bar: int
) -> list[dict]:
    """The events ``left``, each under the notes of ``tune`` sounding with it: as written,
    or moved down by octaves, so the harmony stays, to the nearest key of ``keys`` under
    them; left out where none is (the keys' lowest are the tune's then)."""
    beside = []
    for e in left:
        start = beat_index(e["bar"], e["beat"], beats_per_bar)
        sounding = [n.pitch for n in tune if n.beat < start + e["dur"] and start < n.beat + n.dur]
        under = min(sounding, default=keys.stop)
        pitch = e["pitch"] - OCTAVE * max(0, -(-(e["pitch"] - under + 1) // OCTAVE))
        if pitch >= keys[0]:
            beside.append({**e, "pitch": pitch})
    return beside


def for_piano(
    players: Players, meta: dict, split: PianoSplit, level: int = PIANIST_LEVEL, duo: Duo = DUO
) -> Song:
    """What the ``players`` play, for the person's part of ``duo`` alone, as ``split`` asks.
    ``meta`` is the song's (its time signature and tempo, and its title if it has one);
    ``level`` is the left hand's: the tune is whole."""
    played = read(players, meta)
    keys = keys_for(played.tune, keyboard_profile(duo.human_instrument))
    notes = _hands(played, split, level, duo.human, meta["time_signature"][0], keys)
    part = PartInfo(
        instrument=duo.human_instrument,
        performer="human",
        hand=_hand(split),
        range=(keys[0], keys[-1]),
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
    keys = keys_for(played.tune, keyboard_profile(score.parts[human].instrument))
    notes = _hands(played, split, level, human, score.meta.beats_per_bar, keys)
    part = score.parts[human].revised({"hand": _hand(split), "range": (keys[0], keys[-1])})
    bots = [e for e in score.events if e.part != human]
    return score.revised({"parts": {**score.parts, human: part}, "events": (*notes, *bots)})


def _hands(
    played: Read, split: PianoSplit, level: int, part: str, beats_per_bar: int, keys: range
) -> list:
    """The events of ``part`` playing ``played`` on ``keys`` as ``split`` asks."""
    if split == "piano":
        return _both_hands(played, part, level, beats_per_bar, keys)
    return events(part, tune_on(played.tune, keys), beats_per_bar)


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
