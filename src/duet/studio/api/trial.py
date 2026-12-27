"""A song tried before it is played, and never stored (``POST /v1/songs/try``, and a
practice of a song sent with it): made into a duet, checked, repaired and planned for the
rig as a practice would be. What is no song to play (too long, a part with no notes, a
protected work) is refused; one that is, but that this rig cannot play, is given all the
same, saying why, with its numbers: it can be kept, and played on another rig or on the
piano alone. A practice of it is refused."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Literal

from duet.instruments.profile import RobotProfile, keyboard_profile
from duet.music.pitch import midi_to_name
from duet.music.song import Level, Song
from duet.music.timing import timed_events
from duet.music.track import Find
from duet.orchestrator.fitting import for_the_rig
from duet.orchestrator.for_piano import find_tunes
from duet.orchestrator.performers import Instruments, human_difficulty, in_use, off_the_keyboard
from duet.orchestrator.plan import Plan, build_plan
from duet.orchestrator.repair import MAX_DROP_RATIO, RepairResult
from duet.progress import Progress, no_progress
from duet.songwriter.arrange_midi import Arrangement
from duet.songwriter.compose.composer import ComposerError
from duet.songwriter.compose.conversation import CompositionError
from duet.songwriter.copyright import MATCH, CopyrightGuard
from duet.songwriter.melody import tune_notes
from duet.songwriter.melody.kept import Tunes
from duet.songwriter.midi_io import (
    Source,
    Split,
    arrange_midi_file,
    piano_midi_file,
    read_midi,
    read_with_tune,
)
from duet.studio.api.arranger import Arranger
from duet.studio.api.context import AppContext
from duet.studio.api.errors import Problem
from duet.studio.api.rig import own_carriage

MAX_NOTES = 20_000  # a song sent with a practice is no bigger
MAX_PLAYING_S = 15 * 60


Making = Split | Literal["chatgpt"]  # how a MIDI file becomes the duet


@dataclass(frozen=True)
class Arranged:
    """Who arranged a file ChatGPT was asked to: ``by``, in words ("ChatGPT (1 round)",
    "the rules: why"); and the file's bars, where only its opening was (``opening_of``)."""

    by: str
    opening_of: int | None = None


def duet_from_midi(
    data: Source,
    title: str,
    making: Making,
    difficulty: Level,
    arranger: Arranger,
    progress: Progress = no_progress,
    find: Find = tune_notes,
) -> tuple[Song, Arrangement | None, list[str], Arranged | None]:
    """The duet a MIDI file makes (duet.songwriter.midi_io): as written ("top"),
    arranged by the rules ("line"; the song is as arranged, before repair, and the
    arrangement is given too), or by ChatGPT (``arranged_by_chatgpt``, which also says who
    arranged it), the pianist playing the tune in both; or, for the piano alone, the tune
    and a left hand at ``difficulty`` ("piano") or the tune alone ("tune"); and what
    reading it had to ignore or change. A file that cannot be read is a MIDI_INVALID problem
    (``midi_problems``)."""
    with midi_problems():
        if making == "top":
            score, warnings = read_midi(data, title=title)
            return score, None, warnings, None
        if making in ("piano", "tune"):
            score, warnings = piano_midi_file(
                data, title, level=difficulty, split=making, find=find
            )
            return score, None, warnings, None
        if making == "chatgpt":
            return arranged_by_chatgpt(data, title, arranger, progress, find)
        arrangement, warnings = arrange_midi_file(data, title=title, find=find)
        return arrangement.song, arrangement, warnings, None


@contextmanager
def midi_problems() -> Iterator[None]:
    """A MIDI file that cannot be read, as the problem MIDI_INVALID."""
    try:
        yield
    except EOFError as exc:  # mido says nothing more
        raise Problem(
            "MIDI_INVALID", "cannot read the MIDI file: it ends early (cut short, or not MIDI)"
        ) from exc
    except (OSError, ValueError) as exc:
        raise Problem("MIDI_INVALID", f"cannot read the MIDI file: {exc}") from exc


def arranged_by_chatgpt(
    data: Source, title: str, arranger: Arranger, progress: Progress, find: Find
) -> tuple[Song, Arrangement | None, list[str], Arranged]:
    """The duet ChatGPT arranges from the file as written; when it cannot (unavailable,
    past this server's budget, or no playable duet), the rules' ("line"), saying why;
    and who arranged it, a warning too."""
    written, warnings = read_with_tune(data, title=title, find=find)
    try:
        result = arranger.arrange(written, progress=progress)
    except (ComposerError, CompositionError) as exc:
        arrangement, read = arrange_midi_file(data, title=title, find=find)
        by = f"the rules: {exc}"
        return arrangement.song, arrangement, [*read, f"arranged by {by}"], Arranged(by)
    by = f"ChatGPT ({result.rounds} round{'s' if result.rounds > 1 else ''})"
    if result.opening_of is not None:
        by += f", only the opening: {result.song.bar_count} of its {result.opening_of} bars"
    arranged = Arranged(by, result.opening_of)
    return result.song, None, [*warnings, *result.warnings, f"arranged by {by}"], arranged


def tried(
    ctx: AppContext,
    midi: Source,
    title: str,
    making: Making,
    difficulty: Level,
    tunes: Tunes,
    progress: Progress = no_progress,
) -> dict:
    """The duet ``midi`` makes (``duet_from_midi``), tried on the site's rig (its own,
    or one whose carriage plays the duo's bot's instrument), as ``trial_view`` says it;
    ``progress`` is told of each of ChatGPT's tries; ``tunes`` has the file's tune, or is
    given it, and a duet's own, to keep with it."""
    score, _, warnings, arranged = duet_from_midi(
        midi, title, making, difficulty, ctx.arranger, progress, tunes.find
    )
    trial = try_on_the_rig(score, own_carriage(ctx), ctx.guard)
    if score.parts_played_by("bot"):
        find_tunes(score, tunes.find, alone=False)
    return trial_view(trial, warnings, tunes, arranged)


@dataclass(frozen=True)
class Trial:
    score: Song  # as it was given
    repaired: RepairResult  # for the rig
    stopped: Problem | None  # what stops a practice of it on the rig


def not_too_long(score: Song) -> None:
    """Refuses (SONG_TOO_LONG) a song of more than MAX_NOTES notes."""
    if len(score.events) > MAX_NOTES:
        raise Problem(
            "SONG_TOO_LONG", f"the song has {len(score.events):,} notes; at most {MAX_NOTES:,}"
        )


def try_on_the_rig(score: Song, robot: RobotProfile, guard: CopyrightGuard) -> Trial:
    """``score`` as a practice on the rig whose carriage is ``robot`` would play it, and what
    would stop that; no song to play on any rig is a problem (SONG_TOO_LONG,
    COPYRIGHT_MATCH, SONG_UNPLAYABLE)."""
    _a_song_to_play(score, guard)
    repaired, playing = for_the_rig(score, robot)
    try:
        _on_the_carriage(score, robot)
        _on_the_lit_keys(score, playing)
        _fits_the_time(repaired.song)
        _played_whole(score, repaired, playing)
    except Problem as problem:
        return Trial(score, repaired, problem)
    return Trial(score, repaired, None)


def sent_to_practise(score: Song, robot: RobotProfile, guard: CopyrightGuard) -> None:
    """Refuses a song sent with a practice that is not one for the rig whose carriage is
    ``robot``, however fast it is played."""
    _a_song_to_play(score, guard)
    _on_the_carriage(score, robot)
    _on_the_lit_keys(score, in_use(robot, keyboard_profile()))


def at_its_tempo(score: Song, robot: RobotProfile) -> tuple[Song, Instruments]:
    """``score``, at the tempo it is practised at, repaired for the rig whose carriage is
    ``robot``, and what plays each part; SONG_UNPLAYABLE where too much of it would be
    lost at that tempo."""
    repaired, playing = for_the_rig(score, robot)
    _played_whole(score, repaired, playing)
    return repaired.song, playing


def _a_song_to_play(score: Song, guard: CopyrightGuard) -> None:
    """Refuses what is no song to play on any rig."""
    not_too_long(score)
    has_its_parts(score)
    _not_protected(score, guard)
    _fits_the_time(score)


def _played_whole(score: Song, repaired: RepairResult, playing: Instruments) -> None:
    """Refuses a song that ``repaired`` loses too much of, or that has no plan."""
    _keeps_its_notes(score, repaired)
    plannable(repaired.song, playing)


def plannable(score: Song, playing: Instruments) -> Plan:
    """``score``'s plan on ``playing``; one that cannot be built is SONG_UNPLAYABLE."""
    try:
        return build_plan(score, instruments=playing)
    except ValueError as exc:
        raise Problem("SONG_UNPLAYABLE", f"the plan for the rig cannot be built: {exc}") from exc


def has_its_parts(score: Song) -> None:
    """A part for the person, and notes in each part."""
    if not score.parts_played_by("human"):
        raise Problem("SONG_UNPLAYABLE", "no part is for the pianist: a bot plays every part")
    for name in score.parts:
        if not score.part_events(name):
            raise Problem(
                "SONG_UNPLAYABLE", f"the {name} part has no notes: a duet needs notes in each part"
            )


def _on_the_carriage(score: Song, robot: RobotProfile) -> None:
    """A part for the rig's carriage, unless the song is for the piano alone."""
    bots = score.parts_played_by("bot")
    if bots and not any(score.parts[b].instrument == robot.instrument.named_in_songs for b in bots):
        raise Problem(
            "SONG_UNPLAYABLE", f"no part is for the rig's {robot.instrument.name} ({robot.id})"
        )


def _not_protected(score: Song, guard: CopyrightGuard) -> None:
    for m in guard.check(score).matches:
        if m.protected and m.length >= MATCH:
            raise Problem(
                "COPYRIGHT_MATCH",
                f'the {m.part} part copies {m.length + 1} notes of "{m.title}", a protected work',
            )


def _keeps_its_notes(score: Song, repaired: RepairResult) -> None:
    """Repair drops what a bot cannot play, slowing the song first when it would drop more
    than MAX_DROP_RATIO of a part; a part that still loses more is not the song."""
    slower = repaired.song.meta.tempo_bpm != score.meta.tempo_bpm
    for name in score.parts:
        before = len(score.part_events(name))
        lost = before - len(repaired.song.part_events(name))
        if lost / before > MAX_DROP_RATIO:
            even = (
                f", even slowed from {score.meta.tempo_bpm:g} to "
                f"{repaired.song.meta.tempo_bpm:g} bpm"
                if slower
                else ""
            )
            raise Problem(
                "SONG_UNPLAYABLE",
                f"the {name} part would lose {lost} of {before} notes ({lost / before:.0%}) "
                f"to fit the rig{even}; at most {MAX_DROP_RATIO:.0%}",
            )


def _fits_the_time(score: Song) -> None:
    playing_s = max(t.end_s for t in timed_events(score))
    if playing_s > MAX_PLAYING_S:
        minutes, seconds = divmod(round(playing_s), 60)
        raise Problem(
            "SONG_TOO_LONG",
            f"the song plays for {minutes} min {seconds} s; at most {MAX_PLAYING_S // 60} min",
        )


def _on_the_lit_keys(score: Song, playing: Instruments) -> None:
    if off := off_the_keyboard(score, playing):
        raise Problem("SONG_UNPLAYABLE", str(off))


def trial_view(
    trial: Trial, warnings: list[str], tunes: Tunes, arranged: Arranged | None = None
) -> dict:
    """The song as tried: as a stored one is sent, with what repair changed for the rig and
    what would stop a practice of it there (``stopped``, in words; None: nothing),
    what reading it had to ignore (``warnings``), its ``tunes`` for the page to keep with it
    and send back (``melody``), and, when ChatGPT was asked to arrange it, who did
    (``arranger``) and of how many bars this is the opening (``opening_of``; else None)."""
    score, repaired = trial.score, trial.repaired
    people = [e.pitch for e in score.events if score.parts[e.part].performer == "human"]
    tempo = repaired.song.meta.tempo_bpm
    return {
        "song": score.to_dict(),
        "title": score.meta.title,
        "bars": score.bar_count,
        "tempo_bpm": score.meta.tempo_bpm,
        "pianist_range": [midi_to_name(min(people)), midi_to_name(max(people))],
        "difficulty": human_difficulty(score),
        "melody": tunes.to_dict(),
        "report": {
            "shifted": repaired.count("shift"),
            "dropped": repaired.count("drop"),
            "folded": repaired.count("fold"),
            "tempo": {"from": score.meta.tempo_bpm, "to": tempo}
            if tempo != score.meta.tempo_bpm
            else None,
            "stopped": trial.stopped.detail if trial.stopped else None,
            "changes": repaired.summary().splitlines(),
            "warnings": warnings,
            "arranger": arranged and arranged.by,
            "opening_of": arranged and arranged.opening_of,
        },
    }
