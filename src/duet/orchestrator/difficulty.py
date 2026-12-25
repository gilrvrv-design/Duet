"""How hard is the pianist part? (spec §5.2 FR-S5)

Each level has plain rules. A part's difficulty is the lowest level whose rules it
meets, so the score is easy to explain ("level 3 because it has a 6-note jump").
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from itertools import pairwise
from statistics import median

from duet.instruments.profile import KeyboardProfile
from duet.music.pitch import CLASHING, is_black_key, midi_to_name
from duet.music.song import MAX_LEVEL, MIN_LEVEL, Event, Song
from duet.music.timing import (
    EPSILON,
    TimedEvent,
    beat_index,
    onset_groups,
    polyphony,
    timed_events,
)
from duet.orchestrator.passages import Note, hands


@dataclass(frozen=True)
class LevelRules:
    level: int
    max_notes_per_s: float
    max_jump: int  # semitones between one hand's consecutive onsets
    max_polyphony: int
    offbeats: bool  # onsets between beats
    black_keys: bool


PLACES_SHOWN = 8  # of the jumps too big for a level
HANDS_APART = 12  # semitones: what lies nearer than an octave, one hand can play

LEVELS = (
    LevelRules(1, 1.0, 4, 1, offbeats=False, black_keys=False),
    LevelRules(2, 1.5, 5, 1, offbeats=True, black_keys=False),
    LevelRules(3, 2.5, 7, 2, offbeats=True, black_keys=True),
    LevelRules(4, 4.0, 12, 3, offbeats=True, black_keys=True),
    LevelRules(5, 1e9, 127, 10, offbeats=True, black_keys=True),
)
assert [r.level for r in LEVELS] == list(range(MIN_LEVEL, MAX_LEVEL + 1))


def rules_for(level: int) -> LevelRules:
    if not MIN_LEVEL <= level <= MAX_LEVEL:
        raise ValueError(f"difficulty level {level} is outside {MIN_LEVEL}..{MAX_LEVEL}")
    return LEVELS[level - MIN_LEVEL]


def clamp_level(level: int) -> int:
    return max(MIN_LEVEL, min(MAX_LEVEL, level))


@dataclass(frozen=True)
class PartStats:
    notes: int
    notes_per_s: float
    max_jump: int
    max_polyphony: int
    has_offbeats: bool
    has_black_keys: bool
    low: int | None
    high: int | None


def by_hand(score: Song, timed: list[TimedEvent]) -> list[list[TimedEvent]]:
    """``timed``, a human part's notes, as each hand plays them, the left's first: one hand
    all of a line, and of notes together that lie within its reach; else each hand its own
    (duet.orchestrator.passages.hands)."""
    beats = score.meta.beats_per_bar
    starts = [beat_index(t.event.bar, t.event.beat, beats) for t in timed]
    notes = [
        Note(start, start + t.event.dur, t.event.pitch)
        for start, t in zip(starts, timed, strict=True)
    ]
    played = hands(notes)
    middles = [median(notes[i].pitch for i in hand) for hand in played]
    if middles[-1] - middles[0] < HANDS_APART:
        return [timed]
    return [[timed[i] for i in sorted(hand)] for hand in played]


def _jumps(hand: list[TimedEvent]) -> list[tuple[int, Event]]:
    """How far one hand moves between its onsets, by their top notes, and to which note."""
    tops = [max((t.event for t in g), key=lambda e: e.pitch) for g in onset_groups(hand)]
    return [(abs(b.pitch - a.pitch), b) for a, b in pairwise(tops)]


def _largest_jump(hand: list[TimedEvent]) -> int:
    return max((semitones for semitones, _ in _jumps(hand)), default=0)


def pianist_stats(score: Song, *, part: str) -> PartStats:
    """What makes a human's part hard."""
    timed = timed_events(score, part)
    if not timed:
        return PartStats(0, 0.0, 0, 0, False, False, None, None)
    groups = onset_groups(timed)
    # Speed between notes: what makes a part hard. One note has no speed.
    span = groups[-1][0].start_s - groups[0][0].start_s
    pitches = [t.event.pitch for t in timed]
    return PartStats(
        notes=len(groups),
        notes_per_s=(len(groups) - 1) / span if span > 0 else 0.0,
        max_jump=max(_largest_jump(hand) for hand in by_hand(score, timed)),
        max_polyphony=polyphony(timed),
        has_offbeats=any(abs(t.event.beat - round(t.event.beat)) > EPSILON for t in timed),
        has_black_keys=any(is_black_key(p) for p in pitches),
        low=min(pitches),
        high=max(pitches),
    )


def broken_rules(stats: PartStats, rules: LevelRules) -> list[str]:
    problems = []
    if stats.notes_per_s > rules.max_notes_per_s + EPSILON:
        problems.append(f"{stats.notes_per_s:.1f} notes per second (max {rules.max_notes_per_s:g})")
    if stats.max_jump > rules.max_jump:
        problems.append(f"a jump of {stats.max_jump} semitones in one hand (max {rules.max_jump})")
    if stats.max_polyphony > rules.max_polyphony:
        problems.append(f"{stats.max_polyphony} notes at once (max {rules.max_polyphony})")
    if stats.has_offbeats and not rules.offbeats:
        problems.append("notes between beats")
    if stats.has_black_keys and not rules.black_keys:
        problems.append("black keys")
    return problems


def pianist_difficulty(score: Song, *, part: str) -> int:
    stats = pianist_stats(score, part=part)
    # A part beyond even the top level's rules (say, 11 notes at once) is top level.
    return next((r.level for r in LEVELS if not broken_rules(stats, r)), MAX_LEVEL)


def check_pianist(
    score: Song,
    keyboard: KeyboardProfile,
    *,
    part: str,
    target_level: int | None = None,
) -> list[str]:
    """What a human cannot play in ``part``: keys off the keyboard or outside the part's
    range, and rules above the target level."""
    problems = []
    part_range = score.parts[part].range
    for e in score.part_events(part):
        where = f"bar {e.bar} beat {e.beat:g}"
        if not keyboard.contains(e.pitch):
            problems.append(f"{where}: {midi_to_name(e.pitch)} is not on the keyboard")
        elif part_range and not part_range[0] <= e.pitch <= part_range[1]:
            low, high = (midi_to_name(p) for p in part_range)
            problems.append(f"{where}: {midi_to_name(e.pitch)} is outside {low}-{high}")
    level = target_level or score.meta.difficulty_target
    return problems + (level_problems(score, part=part, level=level) if level else [])


def level_problems(score: Song, *, part: str, level: int) -> list[str]:
    """What makes a human's ``part`` harder than ``level``."""
    rules = rules_for(level)
    problems = [
        f"too hard for level {level}: {p}"
        for p in broken_rules(pianist_stats(score, part=part), rules)
    ]
    if far := _too_far(score, part, rules.max_jump):
        shown = ", ".join(f"bar {e.bar} beat {e.beat:g}" for e in far[:PLACES_SHOWN])
        problems.append(f"jumps too big for level {level} lead to {shown}")
    return problems


def _too_far(score: Song, part: str, semitones: int) -> list[Event]:
    """The notes of a human's ``part`` that a hand jumps more than ``semitones`` to."""
    timed = timed_events(score, part)
    if not timed:
        return []
    return [e for hand in by_hand(score, timed) for far, e in _jumps(hand) if far > semitones]


def held_until(note: Note, piano: list[Note], robot: list[Note], level: int) -> float:
    """The beat until which a piano ``note`` may be held, over the ``piano``'s other notes
    and the ``robot``'s: until its key is needed again, more keys would be held at once than
    ``level`` allows, or a robot's note would clash with it."""
    keys = rules_for(level).max_polyphony

    def full(start: float) -> bool:
        return sum(n.start <= start < n.end for n in piano) >= keys

    ends = [n.start for n in piano if n.pitch == note.pitch or full(n.start)]
    ends += [n.start for n in robot if abs(n.pitch - note.pitch) % 12 in CLASHING]
    return min((end for end in ends if end > note.start), default=math.inf)
