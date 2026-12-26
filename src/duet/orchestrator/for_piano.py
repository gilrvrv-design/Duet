"""A song played on the piano alone: a way to play it, as the tempo is, so the
orchestrator's to adapt, and stored nowhere. By rules only.

The tune is the song's own, which the songwriter found (duet.songwriter.melody) and is kept
with it: each function here is given what finds it (``find``). It is the
person's right hand, whole, where the piano's profile has a tune lie (its ``tune`` keys,
middle C to the E two octaves up): moved by the whole octaves that put the most of its notes
there, else in the octave it was written in: alone ("tune"), or over a left
hand at a level ("piano"), chosen from the piece's other notes (duet.orchestrator.left_hand).
A tune that comes alone, as a recording's does, has no left hand at any level: none is made
up. The left hand is in the octave under the tune's lowest note, so a level adds no more
than that octave to the keys the part needs.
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
from dataclasses import dataclass, replace
from itertools import pairwise
from statistics import median
from typing import Literal

from duet.instruments.profile import keyboard_profile
from duet.music.pitch import to_midi
from duet.music.song import DUO, Duo, PartInfo, Song
from duet.music.timing import beat_index
from duet.music.track import Find, Found, TrackNote, events
from duet.orchestrator.accompaniment import PIANIST_LEVEL, Chord, harmony
from duet.orchestrator.left_hand import heard, left_hand, without_doubles
from duet.orchestrator.passages import OCTAVE
from duet.orchestrator.performers import performer

PianoSplit = Literal["piano", "tune"]  # both hands, or the tune alone
Players = Sequence[Sequence[TrackNote]]  # each player's notes, whoever has the tune
SAME_TUNE = 0.5  # of an original's tune, the share its duet has at the same times, at least
EASED = 0.05  # beats: a note this little over a bar line does not sound in the next bar
NEAR = 0.125  # beats: a duet's note at most this far from the piece's is that note, played
MOVED = 0.25  # beats: the tune's note, moved at most this far, is no other note beside it
SHORTEST = 0.25  # beats: a note cut shorter than this, and by more than half, is not struck
LOWEST_KEY = to_midi("A0")  # a piano's
NEARER = 0.5  # a player's notes change octave if that leaves at most this much of the leaps


@dataclass(frozen=True)
class Read:
    """What ``players`` play, read for the piano: the song's key, the chord of each bar
    (None: a bar with no notes), its tune as one line, as written, and its accompaniment:
    the other notes, but for those that only double the tune."""

    key: str
    chords: list[Chord | None]
    tune: list[TrackNote]
    accompaniment: list[TrackNote]


def read(players: Players, meta: dict, find: Find) -> Read:
    """The key, chords, tune and accompaniment of what the ``players`` play, their tune as
    ``find`` finds it; ``meta`` is the song's."""
    return read_with(players, meta, tune_of(players, meta["time_signature"], find))


def tune_of(players: Players, time_signature: tuple[int, int], find: Find) -> Found:
    """The tune ``find`` finds in what the ``players`` play."""
    return find(
        [[(n.beat, n.dur, n.pitch, n.vel) for n in notes] for notes in players], time_signature
    )


def read_with(players: Players, meta: dict, found: Found) -> Read:
    """``read``, the tune ``found`` already."""
    key, chords = harmony([n for notes in players for n in notes], meta["time_signature"][0])
    tune = _joined([(player, players[player][i]) for player, i in found])
    return Read(key, chords, tune, without_doubles(players, found))


# A level above the first is offered where the song's own notes beside the tune do what it
# adds, in at least this share of the bars that have a chord.
SUPPORTED = 0.5
LEVELS = (1, 2, 4)  # the left hand's: a note a bar, a note each half bar, a chord each half bar


def levels(played: Read, beats_per_bar: int) -> tuple[int, ...]:
    """The levels of the left hand the song's own music has, besides its tune: 1 where
    it has any (the bars with nothing under the tune stay blank); 2 where it strikes in
    both halves of the bar and 4 where three pitch classes sound together (a chord), each in
    at least SUPPORTED of the bars with a chord."""
    tune = {(n.beat, n.pitch % 12) for n in played.tune}
    beside = [n for n in played.accompaniment if (n.beat, n.pitch % 12) not in tune]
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
        if sum(has[level](by_bar[b], b * beats_per_bar) for b in bars)
        >= (1 if level == 1 else SUPPORTED * len(bars))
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


def both_hands(played: Read, level: int, meta: dict) -> list[TrackNote]:
    """``played`` with both hands: its tune in the right, over a left hand at ``level``
    chosen from its accompaniment, in the octave under the tune's lowest note, or the
    piano's lowest where the tune goes that low, its keys given up to the tune where it
    plays them; the right hand alone where it has none."""
    beats_per_bar = meta["time_signature"][0]
    low = max(LOWEST_KEY, min(n.pitch for n in played.tune) - OCTAVE)
    left = left_hand(
        played.accompaniment,
        played.tune,
        level,
        range(low, low + OCTAVE),
        beats_per_bar,
        meta["tempo_bpm"],
    )
    return played.tune + [kept for n in left if (kept := _until(n, played.tune))]


def _until(note: TrackNote, tune: Sequence[TrackNote]) -> TrackNote | None:
    """``note`` until ``tune`` plays its key; None where that leaves too little (SHORTEST)."""
    ends = note.beat + note.dur
    taken = [
        max(t.beat, note.beat)
        for t in tune
        if t.pitch == note.pitch and t.beat < ends and note.beat < t.beat + t.dur
    ]
    if not taken:
        return note
    left = min(taken) - note.beat
    return replace(note, dur=left) if left >= min(SHORTEST, note.dur / 2) else None


def for_piano(
    players: Players,
    meta: dict,
    split: PianoSplit,
    level: int = PIANIST_LEVEL,
    duo: Duo = DUO,
    *,
    find: Find,
) -> Song:
    """What the ``players`` play, for the person's part of ``duo`` alone, as ``split`` asks.
    ``meta`` is the song's (its time signature and tempo, and its title if it has one);
    ``level`` is the left hand's: the tune is whole."""
    played, beats_per_bar = read(players, meta, find), meta["time_signature"][0]
    notes = _hands(played, split, level, meta, duo.human_instrument)
    part = PartInfo(
        instrument=duo.human_instrument,
        performer="human",
        hand=hand(split, played),
        levels=levels(played, beats_per_bar),
    )
    return Song.model_validate(
        {
            "meta": {**meta, "key": played.key},
            "parts": {duo.human: part},
            "events": _from_their_first_bar(events(duo.human, notes, beats_per_bar)),
        }
    )


def _from_their_first_bar(notes: Sequence[dict]) -> list[dict]:
    """The events ``notes`` without the whole bars before the first of them: the piano
    alone opens with no silence where others had an introduction. A pickup keeps its place
    in its bar."""
    before = min((e["bar"] for e in notes), default=1) - 1
    return [{**e, "bar": e["bar"] - before} for e in notes]


def song_for_piano(
    score: Song, split: PianoSplit, level: int = PIANIST_LEVEL, *, find: Find
) -> Song:
    """``score`` for its person's part alone, as ``split`` asks (``for_piano``), the tune
    found in all its parts."""
    human = score.part_played_by("human")
    duo = Duo(human=human, human_instrument=_piano(score, human))
    return for_piano(list(_players(score).values()), _meta(score), split, level, duo, find=find)


def with_the_bottles(
    score: Song,
    split: PianoSplit,
    level: int = PIANIST_LEVEL,
    original: Read | None = None,
    *,
    find: Find,
) -> Song:
    """``score``, a duet, its bots' parts as written and its person's played as ``split``
    asks: the tune, alone or over a left hand at ``level``. The tune is that of the
    ``original`` it was arranged from, all the way through, also where a bot has it
    (``_whole_tune``), but for the bars the duet leaves the person silent
    (``_silent_with``), or, with no original of the same tune, that of the person's own part
    (found note by note: as written, where it is one line). The left hand is chosen from
    what the original has under its tune (``_in_the_duet``), or, where that is nothing,
    from the person's own other notes, as its songwriter (ChatGPT, say) wrote them; the
    tune alone where there are none. The duet begins in the bar the person or the
    original's tune does, whichever is first (``_first_bar``): an introduction the person
    has nothing to play in, and nobody the tune of, is left out, unless a bot plays in
    nothing else."""
    players, meta, human = _players(score), _meta(score), score.part_played_by("human")
    key, chords = harmony(
        [n for notes in players.values() for n in notes], score.meta.beats_per_bar
    )
    own = read([players[human]], meta, find)
    piece = _in_the_duet(original, score) if original else None
    begins = _first_bar(piece.tune, score.meta.beats_per_bar) if piece else 1
    if piece:
        piece = _silent_with(piece, players[human], score.meta.beats_per_bar)
        bots = [n for part, notes in players.items() if part != human for n in notes]
        own = _whole_tune(own, piece, bots, score.meta.beats_per_bar)
    under = piece.accompaniment if piece else []
    played = Read(key, chords, own.tune, under or own.accompaniment)
    piano = _piano(score, human)
    hands = _hands(played, split, level, meta, piano)
    first = min(begins, _first_bar(hands, score.meta.beats_per_bar))
    notes = events(human, hands, score.meta.beats_per_bar)
    offered = levels(played, score.meta.beats_per_bar)
    part = score.parts[human].revised(
        {"hand": hand(split, played), "range": None, "levels": offered}
    )
    bots = [e for e in score.events if e.part != human]
    duet = score.rewritten([*notes, *bots], {**score.parts, human: part})
    in_it = all(any(e.bar >= first for e in duet.part_events(p)) for p in players if p != human)
    return duet.from_bar(first) if in_it else duet


def _first_bar(tune: Sequence[TrackNote], beats_per_bar: int) -> int:
    """The bar (1-based) the notes ``tune`` begin in. What a piece plays before its tune,
    an introduction, is an accompaniment with nothing over it: where the person has the
    tune alone, they are silent in it, and the bots strike a note or two a bar."""
    return int(min(n.beat for n in tune) // beats_per_bar) + 1


def find_tunes(score: Song, find: Find, alone: bool) -> None:
    """Has ``find`` look for the tunes that playing ``score`` asks for: its person's
    (``with_the_bottles``), and, where it is made for the piano ``alone`` from the song
    itself (``song_for_piano``), that of all its parts. A song that no one person plays,
    or with nothing for them, has none."""
    players, people = _players(score), score.parts_played_by("human")
    if len(people) != 1 or not players[people[0]]:
        return
    tune_of([players[people[0]]], score.meta.time_signature, find)
    if alone:
        tune_of(list(players.values()), score.meta.time_signature, find)


def _piano(score: Song, part: str) -> str:
    """The id of the piano ``part`` of ``score`` is played on; an instrument there is
    none of, or one no person plays, is a LineUpError (``performer``)."""
    return performer(score, part).instrument.id


def _in_the_duet(original: Read, duet: Song) -> Read | None:
    """The ``original`` that ``duet`` was arranged from, in the duet's key and for its bars
    (it may be the piece's opening), until the duet's last note: a duet that ends on a
    note the piece goes on from ends its tune there, and its accompaniment, so the left
    hand plays on no more than the tune and the bots do. None where the duet's players
    have less than SAME_TUNE of its tune at the same times, so its bars are others."""
    struck = [n for notes in _players(duet).values() for n in notes]
    last = max(n.beat for n in struck)
    tune = [n for n in original.tune if n.beat <= last + NEAR]
    played = {heard(n) for n in struck}

    def kept(shift: int) -> int:
        return sum(heard(n) in played for n in _moved(tune, shift))

    shift = max(range(-OCTAVE // 2, OCTAVE // 2), key=lambda s: (kept(s), -abs(s)))
    if not tune or kept(shift) < SAME_TUNE * len(tune):
        return None
    under = [n for n in original.accompaniment if n.beat <= last + NEAR]
    return replace(original, tune=_moved(tune, shift), accompaniment=_moved(under, shift))


def _silent_with(piece: Read, notes: Sequence[TrackNote], beats_per_bar: int) -> Read:
    """``piece``, its tune silent in the bars where the person's ``notes`` are: a duet that
    leaves them a bar with nothing, as a bot answers them, means it. Its accompaniment
    stays, for the left hand."""
    theirs = {bar for n in notes for bar in _bars_of(n, beats_per_bar)}
    return replace(piece, tune=[n for n in piece.tune if n.beat // beats_per_bar in theirs])


def _whole_tune(own: Read, piece: Read, bots: Sequence[TrackNote], beats_per_bar: int) -> Read:
    """``own``, the person's part of a duet, with the tune of the ``piece`` all the way
    through: duets share a tune out, and what the person has while another player plays it
    is accompaniment, though it was read as a tune. Each note is as the person plays it, or
    the piece's own where they have none, or have it far from the rest of their tune: a
    bass note of the same name, or where the ``bots`` play it: a note of its name under
    the bots' is the person's accompaniment, and the tune leaps as written. In the bars where
    the piece's tune is silent, theirs stays, but before it begins: what they have in an
    introduction is accompaniment, however it was read."""
    middle = median(n.pitch for n in own.tune)
    whole = _moved(piece.tune, OCTAVE * _octaves_apart(own.tune, piece.tune))
    played = _same_notes(whole, bots)
    theirs = {i: n for i, n in _same_notes(whole, own.tune).items() if i not in played}
    tune = [
        min(theirs.get(i, n), n, key=lambda either: abs(either.pitch - middle))
        for i, n in enumerate(whole)
    ]
    sung = {bar for n in tune for bar in _bars_of(n, beats_per_bar)}
    begun = min(sung, default=-1)  # none left: the bots have all of it, and theirs stays
    tune += [
        n
        for n in own.tune
        if sung.isdisjoint(_bars_of(n, beats_per_bar)) and n.beat // beats_per_bar > begun
    ]
    moved = [n for i, n in _same_notes(tune, own.tune, MOVED).items() if n.pitch == tune[i].pitch]
    others = [n for n in own.tune if n not in moved]
    return replace(
        own,
        tune=sorted(tune, key=lambda n: n.beat),
        accompaniment=[*own.accompaniment, *others],
    )


def _same_notes(
    tune: Sequence[TrackNote], other: Sequence[TrackNote], within: float = NEAR
) -> dict[int, TrackNote]:
    """The note of ``other`` that each note of ``tune`` (by its place) is, in any octave:
    those struck ``within`` beats of each other, the nearest first, each once."""
    by_class: dict[int, list[int]] = {}
    for j, n in enumerate(other):
        by_class.setdefault(n.pitch % OCTAVE, []).append(j)
    near = sorted(
        (apart, i, j)
        for i, n in enumerate(tune)
        for j in by_class.get(n.pitch % OCTAVE, [])
        if (apart := abs(other[j].beat - n.beat)) <= within
    )
    same: dict[int, TrackNote] = {}
    taken: set[int] = set()
    for _, i, j in near:
        if i not in same and j not in taken:
            same[i] = other[j]
            taken.add(j)
    return same


def _bars_of(note: TrackNote, beats_per_bar: int) -> range:
    """The bars ``note`` sounds in, counted from 0."""
    last = max(note.beat, note.beat + note.dur - EASED)
    return range(int(note.beat // beats_per_bar), int(last // beats_per_bar) + 1)


def _octaves_apart(tune: Sequence[TrackNote], other: Sequence[TrackNote]) -> int:
    """How many octaves ``tune`` is above ``other``, by most of the notes both have."""
    pitches = {heard(n): n.pitch for n in tune}
    apart = Counter((pitches[heard(n)] - n.pitch) // OCTAVE for n in other if heard(n) in pitches)
    return apart.most_common(1)[0][0] if apart else 0


def _moved(notes: Sequence[TrackNote], semitones: int) -> list[TrackNote]:
    return [replace(n, pitch=n.pitch + semitones) for n in notes]


def _hands(played: Read, split: PianoSplit, level: int, meta: dict, piano: str) -> list[TrackNote]:
    """The notes of ``played`` as ``split`` asks, on the ``piano`` (its profile's id), its
    tune where a tune lies on it (``placed``)."""
    played = replace(played, tune=placed(played.tune, keyboard_profile(piano).tune))
    return both_hands(played, level, meta) if split == "piano" else played.tune


def placed(tune: Sequence[TrackNote], keys: tuple[int, int] | None) -> list[TrackNote]:
    """``tune`` moved by the whole octaves that put the most of its notes on ``keys`` (a
    piano's tune keys, lowest and highest), the fewest octaves of those; as it is where
    ``keys`` is None or it has no notes."""
    if keys is None or not tune:
        return list(tune)
    low, high = keys

    def off(octaves: int) -> int:
        return sum(not low <= n.pitch + OCTAVE * octaves <= high for n in tune)

    octaves = min(range(-4, 5), key=lambda o: (off(o), abs(o)))
    return _moved(tune, OCTAVE * octaves)


def hand(split: PianoSplit, played: Read) -> str:
    """The hands that play ``played`` as ``split`` asks: a tune alone takes the right."""
    return "both" if split == "piano" and played.accompaniment else "right"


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
