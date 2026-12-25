"""What the left hand plays under a tune, chosen from the piece itself: ``left_hand``.

The orchestrator has the piece as written and its tune (duet.orchestrator.melody). What is
left is the accompaniment, for as many players as the piece has. A hand cannot play it all,
so notes are chosen from it, none made up:

- when: where the accompaniment strikes, at most once in each step of the bar; the step is
  as short as the level's hand is fast (``Hand``), so the piece's own rhythm shows more
  at each level, and where the accompaniment rests, the hand does;
- which: the bass first, on the strong beats and wherever the piece goes below it; then
  the notes above it, before others those the tune does not have already;
- where: the bass in one octave, so the hand stays in place (two at the harder levels,
  nearer to where it was written), and the others in the octave above it, all under the
  tune.

What to keep first, the bass, and to choose under a limit on the hand, not to rewrite, is
after Nakamura and Yoshii, "Statistical piano reduction controlling performance
difficulty" (arXiv 1808.05006).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from itertools import groupby, pairwise
from statistics import quantiles

from duet.music.song import MAX_LEVEL, MIN_LEVEL
from duet.music.timing import seconds_per_beat
from duet.music.track import TrackNote
from duet.orchestrator.accompaniment import LEFT_VEL
from duet.orchestrator.passages import OCTAVE, folded_onto

EARLY = 0.1  # beats: a note struck this little before a step is the step's (players rush)
DOUBLES = 0.8  # a player with this share of their notes the tune's, in any octave, doubles it
# The octaves of keys, by their lowest, that a left hand is placed in: the highest under
# (nearly all of) the tune. C3, C2, C1.
PLACES = (48, 36, 24)
BASS_BELOW = 5  # semitones the bass's octave starts under the place: from the G below it


@dataclass(frozen=True)
class Hand:
    """What a left hand does at a level, under a right hand busy with the whole tune."""

    strikes_per_s: float  # at most
    together: int  # notes struck at once, at most
    # Between the strong beats, the notes above the bass alone: bass, chord, bass, chord
    alternates: bool
    octaves: int  # the bass's: in one, the hand stays in place; in two, it goes lower


HANDS = (
    Hand(1.25, 1, alternates=False, octaves=1),  # the bass, held
    Hand(2.5, 1, alternates=True, octaves=1),
    Hand(2.5, 2, alternates=True, octaves=1),
    Hand(5.0, 3, alternates=False, octaves=2),
    Hand(10.0, 4, alternates=False, octaves=2),
)
assert len(HANDS) == MAX_LEVEL - MIN_LEVEL + 1


def left_hand(
    accompaniment: Sequence[TrackNote],
    tune: Sequence[TrackNote],
    level: int,
    beats_per_bar: int,
    tempo_bpm: float,
) -> list[TrackNote]:
    """The left hand under ``tune`` at ``level``, chosen from the ``accompaniment``."""
    hand = HANDS[level - MIN_LEVEL]
    steps = _steps(hand, beats_per_bar, tempo_bpm)
    strong = {0, strong_beat(beats_per_bar)}
    place = _place(tune)
    basses = range(place - BASS_BELOW - OCTAVE * (hand.octaves - 1), place - BASS_BELOW + OCTAVE)
    struck: list[_Struck] = []
    bass: _Bass | None = None
    for (bar, step), notes in groupby(
        sorted(accompaniment, key=lambda n: (n.beat, n.pitch)),
        key=lambda n: _step_of(n.beat, steps, beats_per_bar),
    ):
        start, end = steps[step]
        ends = bar * beats_per_bar + end
        first = _first_struck(list(notes))
        over = [t for t in tune if t.beat < ends and first[0].beat < t.beat + t.dur]
        ceiling = min((t.pitch for t in over), default=place + 2 * OCTAVE)
        lowest = first[0].pitch
        on_strong = any(start <= beat < end for beat in strong)
        below = bass is None or (lowest < bass.written and not hand.alternates)
        pitches = set()
        if on_strong or below:
            bass = _Bass(lowest, _under(lowest, basses, ceiling))
            pitches = {bass.key}
        above = range(bass.key + 1, bass.key + 1 + OCTAVE)
        for note in _chord(first, over, bass, whole=not (pitches or hand.alternates)):
            if len(pitches) < hand.together:
                pitches.add(_under(note.pitch, above, ceiling))
        keys = pitches or {_under(lowest, basses, ceiling)}
        struck.append(_Struck(first, ends, tuple(sorted(keys))))
    if hand.together == 1 and not hand.alternates:
        struck = _held_over(struck, beats_per_bar)
    return _played(struck)


def without_doubles(
    players: Sequence[Sequence[TrackNote]], tune: Sequence[tuple[int, int]]
) -> list[TrackNote]:
    """The accompaniment: the notes of ``players`` that are not the ``tune``'s (each as its
    player and place in their notes), but for a player who doubles it, in any octave."""
    in_tune = set(tune)
    sung = {_heard(players[player][i]) for player, i in tune}
    kept: list[TrackNote] = []
    for player, notes in enumerate(players):
        others = [n for i, n in enumerate(notes) if (player, i) not in in_tune]
        if sum(_heard(n) in sung for n in others) < DOUBLES * len(others):
            kept += others
    return kept


def strong_beat(beats_per_bar: int) -> int:
    """The bar's strong beat after its first, counted from 0: its middle (0: it has none)."""
    return (beats_per_bar + 1) // 2 if beats_per_bar > 1 else 0


@dataclass(frozen=True)
class _Bass:
    """The bass the hand struck last: its pitch in the piece, and its key."""

    written: int
    key: int


@dataclass(frozen=True)
class _Struck:
    """What the hand strikes in a step: the piece's notes it stands for, when the step
    ends, and the keys."""

    written: list[TrackNote]
    ends: float
    pitches: tuple[int, ...]

    @property
    def start(self) -> float:
        return self.written[0].beat


def _heard(note: TrackNote) -> tuple[int, int]:
    """A note as the ear places it: when, to a quarter of a beat, and its pitch class."""
    return round(note.beat * 4), note.pitch % OCTAVE


def _steps(hand: Hand, beats_per_bar: int, tempo_bpm: float) -> list[tuple[float, float]]:
    """The bar in steps (start, end), in beats: the shortest that ``hand`` is fast enough
    for, of quarters, halves and whole beats, half bars and bars."""
    middle = strong_beat(beats_per_bar)
    halves = [0, middle, beats_per_bar] if middle else [0, beats_per_bar]
    ways = [[i / n for i in range(beats_per_bar * n + 1)] for n in (4, 2, 1)]
    ways += [halves, [0, beats_per_bar]]
    shortest = 1 / hand.strikes_per_s / seconds_per_beat(tempo_bpm)
    fits = [w for w in ways if min(b - a for a, b in pairwise(w)) >= shortest]
    return list(pairwise(fits[0] if fits else ways[-1]))


def _step_of(beat: float, steps: list[tuple[float, float]], beats_per_bar: int) -> tuple[int, int]:
    """The bar, from 0, and the step in it that a note struck at ``beat`` is in."""
    bar, at = divmod(beat + EARLY, beats_per_bar)
    return int(bar), max(i for i, (start, _) in enumerate(steps) if start <= at)


def _first_struck(notes: list[TrackNote]) -> list[TrackNote]:
    """The first of a step's ``notes``, struck together (EARLY apart at most), lowest first."""
    return sorted(
        (n for n in notes if n.beat <= notes[0].beat + EARLY), key=lambda n: (n.pitch, n.beat)
    )


def _place(tune: Sequence[TrackNote]) -> int:
    """The highest of PLACES an octave under nearly all of ``tune`` (a few low notes do not
    send the hand down for the whole piece: under them it moves, ``_under``)."""
    pitches = [n.pitch for n in tune]
    lowest = quantiles(pitches, n=10)[0] if len(pitches) > 1 else pitches[0]
    return next((low for low in PLACES if low + OCTAVE <= lowest), PLACES[-1])


def _under(pitch: int, keys: range, ceiling: int) -> int:
    """``pitch`` in the octave of ``keys`` nearest its own, or as far under it as brings it
    below ``ceiling``."""
    placed = folded_onto(pitch, keys)
    while placed >= ceiling:
        placed -= OCTAVE
    return placed


def _chord(
    first: list[TrackNote], over: Sequence[TrackNote], bass: _Bass, whole: bool
) -> list[TrackNote]:
    """The notes struck to play above the ``bass``: all of them (``whole``), or those that
    are not its note in another octave; those the tune ``over`` them has too come last."""
    sung = {t.pitch % OCTAVE for t in over}
    notes = first if whole else [n for n in first if (n.pitch - bass.key) % OCTAVE]
    return sorted(notes, key=lambda n: n.pitch % OCTAVE in sung)


def _held_over(struck: list[_Struck], beats_per_bar: int) -> list[_Struck]:
    """``struck``, a key struck again in the same bar held instead."""
    held: list[_Struck] = []
    for s in struck:
        last = held[-1] if held else None
        same_bar = last and last.ends % beats_per_bar and s.ends - last.ends < beats_per_bar
        if same_bar and last.pitches == s.pitches:
            held[-1] = _Struck(last.written, s.ends, s.pitches)
        else:
            held.append(s)
    return held


def _played(struck: list[_Struck]) -> list[TrackNote]:
    """The notes of ``struck``, held to the end of their step, or for as long as the piece
    holds them, until the hand strikes again."""
    nexts = [s.start for s in struck[1:]] + [float("inf")]
    return [
        TrackNote(
            s.start,
            round(min(following, max(s.ends, *(n.beat + n.dur for n in s.written))) - s.start, 6),
            pitch,
            LEFT_VEL,
        )
        for s, following in zip(struck, nexts, strict=True)
        for pitch in s.pitches
    ]
