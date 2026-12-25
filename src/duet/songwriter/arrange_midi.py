"""Notes arranged for the duet by rules (docs/design/arranging.md, step 1): the one place
where notes become a duet, whether they come from a MIDI file or from a recording (which
is first transcribed to MIDI, duet.songwriter.audio). The notes come as each player's
(duet.songwriter.midi_io reads them):

1. The whole song moves to the key that puts the most of its notes on the bottles'
   pitch classes (FR-A21), so its chords are the bottles' too.
2. The pianist plays the song (FR-A20, FR-A22): its tune in the right hand, found note
   by note whoever plays it (duet.orchestrator.melody), over a light left hand the
   orchestrator chooses from the piece's other notes, where it has any
   (duet.orchestrator.for_piano.both_hands, the same both hands as on the piano alone).
3. The bottles play a second voice from the harmony (``second_voice``): chord tones a
   third or a sixth from the tune on the strong beats, and answers where the tune holds
   a note or rests; never the tune itself, nor a note that clashes with the left hand.
4. Repair folds, shifts and drops what the bottles still cannot play, as for any song.
5. Retuning a bottle is suggested when it would put more of the chords on the bottles
   (FR-A24).

A song for the piano alone is no duet and is not made here: it is a way to play a song, the
orchestrator's to adapt (duet.orchestrator.for_piano).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from duet.instruments.profile import RobotProfile
from duet.music.pitch import (
    CLASHING,
    best_transpose,
    cents_between,
    coverage,
    midi_to_hz,
    midi_to_name,
)
from duet.music.song import Duo, Song
from duet.music.track import TrackNote, events
from duet.orchestrator.accompaniment import PIANIST_LEVEL, Chord, harmony
from duet.orchestrator.for_piano import Players, Read, both_hands, hand, read
from duet.orchestrator.repair import Change, RepairResult, repair_robot

KEY_SHIFTS = 6  # the song moves at most this many semitones, up or down, to a key
THIRDS_AND_SIXTHS = frozenset({3, 4, 8, 9})  # semitones, in any octave: the sweetest beside a tune
SECOND_VOICE_VEL = 62  # softer than the tune: the bottles accompany it
RETUNE_CENTS = 200  # a bottle is retuned by at most this much
RETUNINGS = 2  # suggested at most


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
            f"chord coverage becomes {self.coverage_after:.0%}"
        )


@dataclass(frozen=True)
class Arrangement:
    written: Song  # as arranged, before repair
    repaired: RepairResult  # ``written`` made playable by the bot
    transpose: int  # semitones the whole song moved
    coverage_before: float  # share of the chords' notes on the bottles, before moving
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
    players: Players,
    meta: dict,
    duo: Duo,
    robot: RobotProfile,
    level: int = PIANIST_LEVEL,
) -> Arrangement:
    """The duet for ``duo`` whose bot is ``robot``, from what the ``players`` play: the
    song for the person, its tune over a left hand at ``level``, and a second voice for
    the bot. ``meta`` is the song's (its time signature and tempo, and its title if it
    has one)."""
    bottle_classes = {p % 12 for p in robot.pitches}
    in_classes = [p for p in range(128) if p % 12 in bottle_classes]
    shift = best_transpose(
        [n.pitch for notes in players for n in notes], in_classes, max_shift=KEY_SHIFTS
    )
    _, before = harmony([n for notes in players for n in notes], meta["time_signature"][0])
    played = read([_shifted(notes, shift) for notes in players], meta)
    written = _written(played, meta, duo, robot, level)
    on_bottles = chord_pitches(played.chords, robot)
    return Arrangement(
        written=written,
        repaired=repair_robot(written, robot, part=duo.bot),
        transpose=shift,
        coverage_before=round(coverage(chord_pitches(before, robot), robot.pitches), 3),
        coverage_after=round(coverage(on_bottles, robot.pitches), 3),
        chords=[chord[0] if chord else "rest" for chord in played.chords],
        retuning=suggest_retuning(on_bottles, robot),
    )


def _written(played: Read, meta: dict, duo: Duo, robot: RobotProfile, level: int) -> Song:
    """The duet as arranged, before repair: ``played`` with both hands for the person, and
    the bot's second voice beside it."""
    beats_per_bar = meta["time_signature"][0]
    piano = both_hands(played, level, meta)
    bottles = second_voice(played.tune, piano, played.chords, beats_per_bar, robot.pitches)
    written = events(duo.human, piano, beats_per_bar) + events(duo.bot, bottles, beats_per_bar)
    return Song.model_validate(
        {
            "meta": {**meta, "key": played.key},
            "parts": duo.parts(hand=hand("piano", played), lead="human"),
            "events": written,
        }
    )


def _shifted(notes: Sequence[TrackNote], semitones: int) -> list[TrackNote]:
    return [TrackNote(n.beat, n.dur, n.pitch + semitones, n.vel) for n in notes]


def second_voice(
    tune: Sequence[TrackNote],
    piano: Sequence[TrackNote],
    chords: Sequence[Chord | None],
    beats_per_bar: int,
    bottles: Sequence[int],
) -> list[TrackNote]:
    """The bottles' line beside ``tune``, at most a note a beat, from the chord of each bar:
    on the bar's strong beats (its first and middle), a chord tone a third or a sixth
    from the tune note sounding (``_beside``); and on a beat where the tune strikes
    nothing (it holds a note or rests), an answer. Never the tune note's own pitch
    class, nor one that clashes with it or with another note the ``piano`` has sounding."""
    strong = {0, (beats_per_bar + 1) // 2} if beats_per_bar > 1 else {0}
    line: list[TrackNote] = []
    previous = bottles[len(bottles) // 2]
    for bar, chord in enumerate(chords):
        if chord is None:
            continue
        for beat in range(beats_per_bar):
            at = bar * beats_per_bar + beat
            answering = not any(at <= n.beat < at + 1 for n in tune)
            if not answering and beat not in strong:
                continue
            pitch = _beside(_sounding(tune, at), _sounding(piano, at), chord, bottles, previous)
            if pitch is not None:
                line.append(TrackNote(at, 1, pitch, SECOND_VOICE_VEL))
                previous = pitch
    return line


def _sounding(notes: Sequence[TrackNote], at: float) -> list[TrackNote]:
    """The ``notes`` sounding at beat ``at``, the latest started last."""
    return sorted((n for n in notes if n.beat <= at < n.beat + n.dur), key=lambda n: n.beat)


def _beside(
    sounding: Sequence[TrackNote],
    piano: Sequence[TrackNote],
    chord: Chord,
    bottles: Sequence[int],
    previous: int,
) -> int | None:
    """The bottle for the second voice: a tone of ``chord``, neither the pitch class of a
    ``sounding`` tune note nor clashing with a note of the ``piano``, a third or
    a sixth from the latest where one is, and the nearest ``previous`` of another pitch
    class where one fits, so the line moves; None if no bottle has a chord tone that fits."""
    fits = [
        p
        for p in bottles
        if p % 12 in chord[1]
        and all((p - n.pitch) % 12 for n in sounding)
        and all((p - n.pitch) % 12 not in CLASHING for n in piano)
    ]
    if sounding:
        fits = [p for p in fits if (p - sounding[-1].pitch) % 12 in THIRDS_AND_SIXTHS] or fits
    fits = [p for p in fits if p % 12 != previous % 12] or fits
    return min(fits, key=lambda p: (abs(p - previous), p)) if fits else None


def chord_pitches(chords: Sequence[Chord | None], robot: RobotProfile) -> list[int]:
    """Each bar's chord tones in the bottles' octave: the pitches the second voice would
    take, if the bottles had them."""
    low = min(robot.pitches)
    return [low + (pc - low) % 12 for chord in chords if chord for pc in chord[1]]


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
