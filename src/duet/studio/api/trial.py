"""A song tried before it is played, and never stored (``POST /v1/songs/try``, and a
practice of a song sent with it): made into a duet, checked, repaired and planned for the
rig as a practice would be, so a song that would fail at Start fails here, saying what
stops it, with its numbers."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Literal

from duet.instruments.profile import RobotProfile
from duet.music.pitch import midi_to_name
from duet.music.song import DUO, Level, Song
from duet.music.timing import timed_events
from duet.orchestrator.performers import Human, Instruments, human_difficulty, performers
from duet.orchestrator.plan import build_plan
from duet.orchestrator.repair import MAX_DROP_RATIO, RepairResult
from duet.songwriter.arrange_midi import Arrangement
from duet.songwriter.compose.service import ComposerError, CompositionError
from duet.songwriter.copyright import MATCH, CopyrightGuard
from duet.songwriter.midi_io import (
    Source,
    Split,
    arrange_midi_file,
    piano_midi_file,
    read_midi,
)
from duet.studio.api.arranger import Arranger
from duet.studio.api.context import AppContext
from duet.studio.api.errors import Problem
from duet.studio.api.rig import carriage_instrument, repaired_for_the_rig

MAX_NOTES = 20_000  # a song sent with a practice is no bigger
MAX_PLAYING_S = 15 * 60


Making = Split | Literal["chatgpt"]  # how a MIDI file becomes the duet


def duet_from_midi(
    data: Source, title: str, making: Making, difficulty: Level, arranger: Arranger
) -> tuple[Song, Arrangement | None, list[str], str | None]:
    """The duet a MIDI file makes (duet.songwriter.midi_io): as written ("top"),
    arranged by the rules with the pianist's part at ``difficulty`` ("line"; the song is
    as arranged, before repair, and the arrangement is given too), or by ChatGPT
    (``arranged_by_chatgpt``, which also says who arranged it); or, for the piano alone
    ("piano"), the tune and a left hand at ``difficulty``; and what reading it had to
    ignore or change. A file that cannot be read is a MIDI_INVALID problem
    (``midi_problems``)."""
    with midi_problems():
        if making == "top":
            score, warnings = read_midi(data, title=title)
            return score, None, warnings, None
        if making == "piano":
            score, warnings = piano_midi_file(data, title=title, level=difficulty)
            return score, None, warnings, None
        if making == "chatgpt":
            return arranged_by_chatgpt(data, title, difficulty, arranger)
        arrangement, warnings = arrange_midi_file(data, title=title, level=difficulty)
        return arrangement.written, arrangement, warnings, None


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
    data: Source, title: str, difficulty: Level, arranger: Arranger
) -> tuple[Song, Arrangement | None, list[str], str]:
    """The duet ChatGPT arranges from the file as written; when it cannot (unavailable,
    past this server's budget, or no playable duet), the rules' ("line"), saying why;
    and who arranged it ("ChatGPT (1 round)", "the rules: why"), a warning too."""
    written, warnings = read_midi(data, title=title)
    try:
        result = arranger.arrange(written, difficulty)
    except (ComposerError, CompositionError) as exc:
        arrangement, read = arrange_midi_file(data, title=title, level=difficulty)
        by = f"the rules: {exc}"
        return arrangement.written, arrangement, [*read, f"arranged by {by}"], by
    by = f"ChatGPT ({result.rounds} round{'s' if result.rounds > 1 else ''})"
    return result.song, None, [*warnings, *result.warnings, f"arranged by {by}"], by


def tried(ctx: AppContext, midi: Source, title: str, making: Making, difficulty: Level) -> dict:
    """The duet ``midi`` makes (``duet_from_midi``), tried on the server's rig (its own,
    or one whose carriage plays the duo's bot's instrument), as ``trial_view`` says it."""
    score, _, warnings, by = duet_from_midi(midi, title, making, difficulty, ctx.arranger)
    return trial_view(try_on_the_rig(score, rig_robot(ctx), ctx.guard), warnings, by)


def rig_robot(ctx: AppContext) -> RobotProfile:
    """The carriage instrument of the server's rig, or the duo's bot's without one."""
    return carriage_instrument(
        ctx.rig.profile if ctx.rig else DUO.bot_instrument, "SONG_UNPLAYABLE"
    )


@dataclass(frozen=True)
class Trial:
    score: Song  # as it was given
    repaired: RepairResult  # for the rig
    playing: Instruments  # what plays each part


def not_too_long(score: Song) -> None:
    """Refuses (SONG_TOO_LONG) a song of more than MAX_NOTES notes."""
    if len(score.events) > MAX_NOTES:
        raise Problem(
            "SONG_TOO_LONG", f"the song has {len(score.events):,} notes; at most {MAX_NOTES:,}"
        )


def try_on_the_rig(score: Song, robot: RobotProfile, guard: CopyrightGuard) -> Trial:
    """Everything a practice of ``score`` on the rig whose carriage is ``robot`` needs,
    done once; the first thing that would stop it is a problem (SONG_TOO_LONG,
    COPYRIGHT_MATCH, SONG_UNPLAYABLE)."""
    not_too_long(score)
    _has_its_parts(score, robot)
    _not_protected(score, guard)
    repaired, playing = repaired_for_the_rig(score, robot)
    _keeps_its_notes(score, repaired)
    _fits_the_time(repaired.song)
    _on_the_lit_keys(repaired.song, playing)
    try:
        build_plan(repaired.song, instruments=playing)
    except ValueError as exc:
        raise Problem("SONG_UNPLAYABLE", f"the plan for the rig cannot be built: {exc}") from exc
    return Trial(score, repaired, playing)


def _has_its_parts(score: Song, robot: RobotProfile) -> None:
    """A part for the person, and, unless the song is for the piano alone, one for the
    rig's carriage; notes in each."""
    bots = score.parts_played_by("bot")
    if bots and not any(score.parts[b].instrument == robot.id for b in bots):
        raise Problem(
            "SONG_UNPLAYABLE", f"no part is for the rig's {robot.instrument.name} ({robot.id})"
        )
    if not score.parts_played_by("human"):
        raise Problem("SONG_UNPLAYABLE", "no part is for the pianist: a bot plays every part")
    for name in score.parts:
        if not score.part_events(name):
            raise Problem(
                "SONG_UNPLAYABLE", f"the {name} part has no notes: a duet needs notes in each part"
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
    for person in (p for p in performers(score, playing) if isinstance(p, Human)):
        keys = person.profile
        off = [e for e in score.part_events(person.part) if not keys.contains(e.pitch)]
        if off:
            first, notes = off[0], "note" if len(off) == 1 else "notes"
            raise Problem(
                "SONG_UNPLAYABLE",
                f"the {person.part} part has {len(off)} {notes} outside the lit keys "
                f"({midi_to_name(keys.low)}–{midi_to_name(keys.high)}), the first "
                f"{midi_to_name(first.pitch)} in bar {first.bar} beat {first.beat:g}",
            )


def trial_view(trial: Trial, warnings: list[str], arranger: str | None = None) -> dict:
    """The song as tried: as a stored one is sent, with what repair changed for the rig,
    what reading it had to ignore (``warnings``) and who arranged it when ChatGPT was
    asked to (``arranger``: "ChatGPT (1 round)", "the rules: why"; else None)."""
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
        "report": {
            "shifted": repaired.count("shift"),
            "dropped": repaired.count("drop"),
            "folded": repaired.count("fold"),
            "tempo": {"from": score.meta.tempo_bpm, "to": tempo}
            if tempo != score.meta.tempo_bpm
            else None,
            "changes": repaired.summary().splitlines(),
            "warnings": warnings,
            "arranger": arranger,
        },
    }
