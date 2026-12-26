"""How an arrangement compares with the piece it was made of: the tune it keeps, what it
plays where the tune rests, and the robot's notes that clash with the piano."""

from __future__ import annotations

import math

from duet.music.pitch import CLASHING
from duet.music.song import Event, Song
from duet.music.timing import beat_index, sounding_at, timed_events
from duet.orchestrator.passages import Note
from duet.orchestrator.performers import human_difficulty

TUNE_KEPT = 0.8  # the share of a piece's tune an arrangement must keep
RESTS_LOST = 0.2  # the share of the bars where a piece's tune rests that one may lose
FITS = 0.8  # the share of a bar's notes that must be on the piece's chords, to keep it
CLASHES_ALLOWED = 0.05  # the share of the robot's notes that may clash with the piano
CLASHES_SHOWN = 5
# what an arrangement must reach, by the score it is of (``arrangement_scores``)
LIMITS = {"tune_kept": TUNE_KEPT, "rests_lost": RESTS_LOST, "clashes": CLASHES_ALLOWED}
LEFT_HAND_BELOW = 60  # C4: a piano note under it is the left hand's


def arrangement_problems(source: Song, duet: Song) -> list[str]:
    """What an arrangement of ``source`` must still fix: the tune it drops, the bars it does
    not keep where the tune rests, and the robot's notes that clash with the piano."""
    problems = []
    if (kept := tune_kept(source, duet)) < TUNE_KEPT:
        problems.append(
            f"the duet keeps {kept:.0%} of the piece's tune; keep at least {TUNE_KEPT:.0%} "
            "(at its times, in either part, in any octave)"
        )
    lost, rests = rests_lost(source, duet), _tune_rests(source)
    if len(lost) > RESTS_LOST * len(rests):
        problems.append(
            f"in bar{'s' if len(lost) > 1 else ''} {', '.join(map(str, lost))} the tune rests "
            "and the piece plays on: the piano plays what the piece plays there (its "
            "introduction or break), and the notes of both parts are ones it sounds in that beat"
        )
    bot_notes = len(duet.part_events(duet.part_played_by("bot")))
    if (clashing := clashes(duet)) and len(clashing) > CLASHES_ALLOWED * bot_notes:
        shown = ", ".join(f"bar {e.bar} beat {e.beat:g}" for e in clashing[:CLASHES_SHOWN])
        problems.append(
            f"{len(clashing)} robot notes clash with the piano notes sounding with them "
            f"(a semitone, a tritone or a major seventh apart): {shown}"
            f"{', ...' if len(clashing) > CLASHES_SHOWN else ''}; change them"
        )
    return problems


def arrangement_scores(source: Song, duet: Song) -> dict:
    """How an arrangement of ``source`` came out, in numbers: the tune it keeps, the
    robot's clashes with the piano and how busy each part is, how often the left hand
    plays, and how hard the piano part is."""
    bot, human = duet.part_played_by("bot"), duet.part_played_by("human")
    robot, piano = duet.part_events(bot), duet.part_events(human)
    bars = max(1, duet.bar_count)
    playing_s = max((t.end_s for t in timed_events(duet)), default=0.0) or 1.0
    return {
        "tune_kept": round(tune_kept(source, duet), 3),
        "tune_rests": len(_tune_rests(source)),
        "rests_lost": len(rests_lost(source, duet)),
        "clashes": len(clashes(duet)),
        "robot_notes": len(robot),
        "robot_notes_per_bar": round(len(robot) / bars, 2),
        "robot_silent_bars": bars - len({e.bar for e in robot}),
        "piano_notes": len(piano),
        "piano_notes_per_s": round(len(piano) / playing_s, 2),
        "left_hand_bars": len({e.bar for e in piano if e.pitch < LEFT_HAND_BELOW}),
        "bars": bars,
        "piano_level": human_difficulty(duet),
    }


def tune_kept(source: Song, duet: Song) -> float:
    """The share of ``source``'s tune (its bot's part) that ``duet`` sounds at its time, in
    either part, in any octave, under the one transposition that keeps the most."""
    tune = tune_of(source)
    if not tune:
        return 1.0
    shift, sounded = transposed(source, duet), {note_heard(e) for e in duet.events}
    return sum(note_heard(e, shift) in sounded for e in tune) / len(tune)


def rests_lost(source: Song, duet: Song) -> list[int]:
    """The bars of ``source`` where its tune rests and other parts play (an introduction, a
    break, an ending) that ``duet`` does not keep: its piano is silent there, or too few of
    its notes (FITS) are ones ``source`` sounds in the same beat, in any octave."""
    beats, shift = source.meta.beats_per_bar, transposed(source, duet)
    sounding: dict[int, set[int]] = {}  # beat of the piece -> the pitch classes in it
    for e in source.events:
        note = in_beats(e, beats)
        for beat in range(int(note.start), math.ceil(note.end)):
            sounding.setdefault(beat, set()).add((e.pitch + shift) % 12)
    human, played = duet.part_played_by("human"), dict[int, list[Event]]()
    for e in duet.events:
        played.setdefault(e.bar, []).append(e)
    lost = []
    for bar in _tune_rests(source):
        notes = played.get(bar, [])
        fit = [e.pitch % 12 in sounding.get(int(in_beats(e, beats).start), ()) for e in notes]
        if all(e.part != human for e in notes) or sum(fit) < FITS * len(fit):
            lost.append(bar)
    return lost


def _tune_rests(source: Song) -> list[int]:
    """The bars where ``source``'s other parts start notes and its tune neither starts one
    nor holds one past the middle."""
    beats = source.meta.beats_per_bar
    tune = [in_beats(e, beats) for e in tune_of(source)]
    others = {e.bar for e in source.part_events(source.part_played_by("human"))}
    return [
        bar
        for bar in sorted(others)
        if not any(n.start < bar * beats and n.end > (bar - 0.5) * beats for n in tune)
        and not any((bar - 1) * beats <= n.start < bar * beats for n in tune)
    ]


def clashes(score: Song) -> list[Event]:
    """The robot's notes a semitone, a tritone or a major seventh (in any octave) from a
    piano note sounding as they start."""
    bot, human = score.part_played_by("bot"), score.part_played_by("human")
    piano = timed_events(score, human)
    return [
        t.event
        for t in timed_events(score, bot)
        if any(
            abs(p.event.pitch - t.event.pitch) % 12 in CLASHING
            for p in sounding_at(piano, t.start_s)
        )
    ]


def tune_of(source: Song) -> list[Event]:
    return source.part_events(source.part_played_by("bot"))


def transposed(source: Song, duet: Song) -> int:
    """How far up ``duet`` moves ``source`` (0-11 semitones, octaves aside): as keeps the
    most of its tune."""
    tune, sounded = tune_of(source), {note_heard(e) for e in duet.events}
    return max(range(12), key=lambda shift: sum(note_heard(e, shift) in sounded for e in tune))


def note_heard(event: Event, shift: int = 0) -> tuple[tuple[int, float], int]:
    return onset(event), (event.pitch + shift) % 12


def onset(event) -> tuple[int, float]:
    return event.bar, round(event.beat, 3)


def in_beats(event: Event, beats_per_bar: int) -> Note:
    start = beat_index(event.bar, event.beat, beats_per_bar)
    return Note(start, start + event.dur, event.pitch)
