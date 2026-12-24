"""Notes arranged for the duet by rules (docs/design/arranging.md, step 1): the one place
where notes become a duet, whether they come from a MIDI file or from a recording (which
is first transcribed to MIDI, duet.songwriter.audio). The notes come as the tune, from
which the bottles' line is taken, and the rest (duet.songwriter.midi_io chooses them):

1. The bottles take the melody line of the tune (FR-A20): the top note of each onset,
   but not one that starts under a higher note of the line still sounding (the classic
   "skyline": what starts under a held melody note is accompaniment), nor one more than
   an octave below the line's recent notes (where the tune rests, the accompaniment
   under it is the top), unless the line has been silent two bars (the tune itself
   moved down).
2. The whole song moves to the key that puts the most of that line on the bottles
   (FR-A21).
3. The pianist's part is written anew from the chords of every note, at a level, below
   the bottles (FR-A22, duet.songwriter.accompaniment).
4. Repair folds, shifts and drops what the bottles still cannot play, as for any song.
5. Retuning a bottle is suggested when it would put more of the line on the bottles
   (FR-A24).

For the piano alone (``for_piano``) the same line is the right hand's, in the octave it
was written in, over a left hand written from the same chords at the level, in an octave
below it (``arrange_for_piano``): one part, no bottles, no repair. What keys there are,
and which a microphone hears, is not known here: a practice fits the part to them
(duet.orchestrator.performers.fitted_to_keys). A stored song's tune is then its
melody parts' notes (``song_for_piano``). The tune alone (``tune_for_piano``) is found
note by note instead, whoever plays it (duet.songwriter.melody).

Measured on POP909 songs merged into one track (their MELODY track as the answer), songs
1-30 to choose the rules and 31-60 to check them: the line finds 86% and 93% of the
melody notes, and 55% and 61% of its notes are melody; the top note of every onset finds
97% and 95%, with 36% and 54%. The "closest-pitch" rule (Dong et al., Arranger, ISMIR
2021) did worse (songs 1-30: 76% and 40%), and so did leaving out notes much softer than
the line's (songs 31-60: 68% of the melody found).
"""

from __future__ import annotations

import statistics
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import Literal

from duet.instruments.profile import RobotProfile
from duet.music.pitch import (
    best_transpose,
    cents_between,
    coverage,
    midi_to_hz,
    midi_to_name,
    name_to_midi,
)
from duet.music.song import Duo, PartInfo, Song
from duet.music.timing import beat_index, position
from duet.orchestrator.repair import Change, RepairResult, repair_robot
from duet.songwriter.accompaniment import (
    PIANIST_RANGE,
    Chord,
    bar_chords,
    key_of,
    pianist_part,
)
from duet.songwriter.melody import tune_notes

PIANIST_LEVEL = 1  # the part a beginner starts with
LEGATO_BEATS = 1 / 8  # a line note this close to its end has ended (players overlap notes)
RECENT_NOTES = 8  # the line's register: the median of this many of its latest notes
BELOW_SEMITONES = 12  # a note further below it is accompaniment
SILENT_BEATS = 8  # after this long without a note, the line takes any register
RETUNE_CENTS = 200  # a bottle is retuned by at most this much
RETUNINGS = 2  # suggested at most
# The octaves of keys, by their lowest, C to B, that the left hand's chords are written in
# for the piano alone, the highest under the tune (every chord tone is in an octave, and
# so is a level-4 triad, up to a fifth above its root)
LEFT_HANDS = (48, 36, 24)  # C3, C2, C1
NEARER = 0.5  # a player's notes change octave if that leaves at most this much of the leaps


@dataclass(frozen=True)
class Placed:
    start: float  # beats from the start
    dur: float
    pitch: int
    vel: int


@dataclass(frozen=True)
class Retuning:
    bottle: str
    to: str
    cents: float
    coverage_after: float

    def advice(self) -> str:
        direction = "add water to" if self.cents < 0 else "pour water out of"
        return (
            f"retune bottle {self.bottle} to {self.to} ({self.cents:+.0f} cents: {direction} it); "
            f"melody coverage becomes {self.coverage_after:.0%}"
        )


@dataclass(frozen=True)
class Arrangement:
    written: Song  # as arranged, before repair
    repaired: RepairResult  # ``written`` made playable by the bot
    transpose: int  # semitones the whole song moved
    coverage_before: float  # share of the line's notes on the bottles, before moving
    coverage_after: float  # and after
    chords: list[str]  # one per bar ("rest" for a bar without notes)
    retuning: list[Retuning]

    @property
    def song(self) -> Song:
        return self.repaired.song

    @property
    def repairs(self) -> list[Change]:
        return self.repaired.changes

    def record(self) -> dict:
        """What a stored duet says about how it was arranged."""
        return {
            "transpose": self.transpose,
            "coverage_before": self.coverage_before,
            "coverage_after": self.coverage_after,
            "chords": self.chords,
            "repairs": [str(c) for c in self.repairs],
            "retuning": [r.advice() for r in self.retuning],
        }


def arrange(
    tune: Sequence[Placed],
    rest: Sequence[Placed],
    meta: dict,
    duo: Duo,
    robot: RobotProfile,
    level: int = PIANIST_LEVEL,
) -> Arrangement:
    """The duet for ``duo`` whose bot is ``robot``: the melody line of ``tune`` for the bot,
    a part at ``level`` for the person from the chords of every note. ``meta`` is the
    song's (its time signature and tempo, and its title if it has one)."""
    line = [tune[i] for i in melody_line(tune)]
    shift = best_transpose([n.pitch for n in line], robot.pitches)
    moved_line = _shifted(line, shift)
    key, chords = harmony(_shifted([*tune, *rest], shift), meta["time_signature"][0])
    written = _written(moved_line, key, chords, meta, duo, level)
    on_bottles = [n.pitch for n in moved_line]
    return Arrangement(
        written=written,
        repaired=repair_robot(written, robot, part=duo.bot),
        transpose=shift,
        coverage_before=round(coverage([n.pitch for n in line], robot.pitches), 3),
        coverage_after=round(coverage(on_bottles, robot.pitches), 3),
        chords=[chord[0] if chord else "rest" for chord in chords],
        retuning=suggest_retuning(on_bottles, robot),
    )


def _written(
    line: Sequence[Placed],
    key: str,
    chords: list[Chord | None],
    meta: dict,
    duo: Duo,
    level: int,
) -> Song:
    """The duet as arranged, before repair: ``line`` on the bot, and the person's part at
    ``level`` from ``chords``, in ``key``."""
    beats_per_bar = meta["time_signature"][0]
    low, high = (name_to_midi(p) for p in PIANIST_RANGE)
    events = _events(duo.bot, line, beats_per_bar)
    events += pianist_part(duo.human, chords, level, low, high, beats_per_bar)
    return Song.model_validate(
        {
            "meta": {**meta, "key": key, "difficulty_target": level},
            "parts": duo.parts(human_range=PIANIST_RANGE, hand="left"),
            "events": events,
        }
    )


PianoSplit = Literal["piano", "tune"]  # the piano alone: both hands, or the tune alone


def arrange_for_piano(
    tune: Sequence[Placed],
    rest: Sequence[Placed],
    meta: dict,
    duo: Duo,
    level: int = PIANIST_LEVEL,
) -> Song:
    """The song for the piano alone, the person's part of ``duo`` and no other: the
    melody line of ``tune`` in the right hand, as written, over a left hand at ``level``
    from the chords of every note (``_left_hand``). The level is the left hand's: the tune
    is whole."""
    beats_per_bar = meta["time_signature"][0]
    key, chords = harmony([*tune, *rest], beats_per_bar)
    line = [tune[i] for i in melody_line(tune)]
    events = _events(duo.human, line, beats_per_bar)
    events += pianist_part(duo.human, chords, level, *_left_hand(line), beats_per_bar)
    return _piano_song(meta, key, duo, events, "both")


def tune_for_piano(players: Sequence[Sequence[Placed]], meta: dict, duo: Duo) -> Song:
    """The song for the piano alone with the tune alone: the tune of all the ``players``
    (duet.songwriter.melody finds it, whoever has it) in the person's right hand, as
    written, in the key of every note, and no left hand."""
    signature = meta["time_signature"]
    found = tune_notes(
        [[(n.start, n.dur, n.pitch, n.vel) for n in notes] for notes in players], signature
    )
    line = _joined([(player, players[player][i]) for player, i in found])
    key = key_of([(n.pitch, n.dur) for notes in players for n in notes])[0]
    events = _events(duo.human, line, signature[0])
    return _piano_song(meta, key, duo, events, "right")


def _joined(line: Sequence[tuple[int, Placed]]) -> list[Placed]:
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
    return [Placed(n.start, n.dur, n.pitch + 12 * octaves[p], n.vel) for p, n in line]


def _nearest_octaves(leaps: Sequence[int]) -> int:
    """The octaves up that make ``leaps`` (semitones up to other notes) least in all, if
    much less (NEARER) than they are; else none."""

    def left(octaves: int) -> int:
        return sum(abs(leap - 12 * octaves) for leap in leaps)

    best = min(range(min(leaps) // 12, max(leaps) // 12 + 2), key=left)
    return best if left(best) <= NEARER * left(0) else 0


def _left_hand(line: Sequence[Placed]) -> tuple[int, int]:
    """The lowest and highest keys of the left hand under the tune ``line``: the highest
    of LEFT_HANDS wholly below its lowest note, else the lowest."""
    lowest = min(n.pitch for n in line)
    start = next((low for low in LEFT_HANDS if low + 12 <= lowest), LEFT_HANDS[-1])
    return start, start + 11


def _piano_song(meta: dict, key: str, duo: Duo, events: list[dict], hand: str) -> Song:
    """The song of ``events``, one part, the person's of ``duo``, played with ``hand``."""
    part = PartInfo(instrument=duo.human_instrument, performer="human", hand=hand)
    return Song.model_validate(
        {"meta": {**meta, "key": key}, "parts": {duo.human: part}, "events": events}
    )


def song_for_piano(score: Song, split: PianoSplit, level: int = PIANIST_LEVEL) -> Song:
    """A stored song made for the piano alone as ``split`` asks, for its person's part: the
    tune alone, found in all its parts (``tune_for_piano``), or both hands at ``level``
    (``arrange_for_piano``), the tune then the notes of its parts whose role is "melody",
    whoever plays them, and the others its harmony."""
    beats_per_bar = score.meta.beats_per_bar
    players: dict[str, list[Placed]] = {part: [] for part in score.parts}
    for e in score.events:
        start = beat_index(e.bar, e.beat, beats_per_bar)
        players[e.part].append(Placed(start, e.dur, e.pitch, e.vel))
    human = score.part_played_by("human")
    duo = Duo(human=human, human_instrument=score.parts[human].instrument)
    meta = {
        "title": score.meta.title,
        "tempo_bpm": score.meta.tempo_bpm,
        "time_signature": score.meta.time_signature,
    }
    if split == "tune":
        return tune_for_piano(list(players.values()), meta, duo)
    tune, rest = [], []
    for part, notes in players.items():
        (tune if score.parts[part].role == "melody" else rest).extend(notes)
    return arrange_for_piano(tune, rest, meta, duo, level)


def harmony(notes: Sequence[Placed], beats_per_bar: int) -> tuple[str, list[Chord | None]]:
    """The key of ``notes`` and the chord of each bar (None: a bar with no notes)."""
    key, tonic, mode = key_of([(n.pitch, n.dur) for n in notes])
    bars = int(max(n.start for n in notes) // beats_per_bar) + 1
    sounding = [(n.start, n.dur, n.pitch) for n in notes]
    return key, bar_chords(sounding, tonic, mode, bars, beats_per_bar)


def _events(part: str, notes: Sequence[Placed], beats_per_bar: int) -> list[dict]:
    """``notes`` as the song's events of ``part``."""
    return [
        {"part": part, **position(n.start, beats_per_bar), "dur": n.dur, "pitch": n.pitch,
         "vel": n.vel}
        for n in notes
    ]  # fmt: skip


def _shifted(notes: Sequence[Placed], semitones: int) -> list[Placed]:
    return [Placed(n.start, n.dur, n.pitch + semitones, n.vel) for n in notes]


def melody_line(notes: Sequence[Placed]) -> list[int]:
    """The indices of the melody's notes, in time order: at most one per onset."""
    onsets: dict[float, list[int]] = defaultdict(list)
    for i, n in enumerate(notes):
        onsets[n.start].append(i)
    line: list[int] = []
    for start in sorted(onsets):
        candidates = onsets[start]
        if line:
            last = notes[line[-1]]
            if start < last.start + last.dur - LEGATO_BEATS:  # under the held note: hidden
                candidates = [i for i in candidates if notes[i].pitch > last.pitch]
        if candidates:
            top = max(candidates, key=lambda i: notes[i].pitch)
            if not _below_the_line(notes, line, notes[top]):
                line.append(top)
    return line


def _below_the_line(notes: Sequence[Placed], line: list[int], note: Placed) -> bool:
    """Whether ``note`` is more than BELOW_SEMITONES below the line's register: the median
    of its latest RECENT_NOTES notes since it was last silent SILENT_BEATS (until it has
    that many, any note is in it)."""
    recent: list[int] = []
    after = note
    for i in reversed(line):
        if after.start - (notes[i].start + notes[i].dur) > SILENT_BEATS:
            break
        recent.append(notes[i].pitch)
        if len(recent) == RECENT_NOTES:
            return note.pitch < statistics.median(recent) - BELOW_SEMITONES
        after = notes[i]
    return False


def suggest_retuning(pitches: list[int], robot: RobotProfile) -> list[Retuning]:
    """Retune the least-used bottle to the most-missed pitch, when that bottle is within
    RETUNE_CENTS of it: the RETUNINGS that put the most of ``pitches`` on the bottles."""
    available = robot.pitches
    missing: dict[int, int] = {}
    for p in pitches:
        if p not in available:
            missing[p] = missing.get(p, 0) + 1
    base = coverage(pitches, available)
    use = {b: pitches.count(b) for b in available}
    suggestions = []
    for target, _ in sorted(missing.items(), key=lambda kv: -kv[1]):
        candidates = [
            b
            for b in available
            if abs(cents_between(midi_to_hz(b), midi_to_hz(target))) <= RETUNE_CENTS
        ]
        if not candidates:
            continue
        bottle = min(candidates, key=lambda b: (use[b], abs(b - target)))
        after = coverage(pitches, [target if b == bottle else b for b in available])
        if after > base:
            suggestions.append(
                Retuning(
                    midi_to_name(bottle),
                    midi_to_name(target),
                    round(cents_between(midi_to_hz(bottle), midi_to_hz(target))),
                    round(after, 3),
                )
            )
    return sorted(suggestions, key=lambda r: -r.coverage_after)[:RETUNINGS]
