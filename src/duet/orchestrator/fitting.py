"""A song fitted to the rig that plays it: its bots' parts repaired for the carriage, and
each person's part on the keys of the piano the board lights. The one place a practice,
its preview, a plan file and the site's checks fit a song; the song as written stays as
it was (docs/internals.md, check → repair → plan)."""

from __future__ import annotations

from duet.instruments.profile import KeyboardProfile, RobotProfile, keyboard_profile
from duet.music.song import Song
from duet.orchestrator.performers import (
    Instruments,
    KeysFit,
    fitted_to_keys,
    in_use,
    keyboards_set_up,
    repair_bots,
)
from duet.orchestrator.repair import RepairResult
from duet.protocol import Channel


def for_the_rig(
    score: Song, robot: RobotProfile, keyboard: KeyboardProfile | None = None
) -> tuple[RepairResult, Instruments]:
    """``score`` with its bots' parts repaired for the carriage on ``robot``, the person at
    ``keyboard`` (the piano's profile if none), with what repair changed; and what plays
    each part."""
    playing = in_use(robot, keyboard or keyboard_profile())
    return repair_bots(score, playing), playing


def on_the_keys(
    score: Song,
    playing: Instruments,
    strip: Channel | None,
    heard: tuple[int, int] | None = None,
    piano: KeyboardProfile | None = None,
) -> tuple[Song, Instruments, list[KeysFit]]:
    """``score`` with each person's part on the keys of the piano under ``strip`` (the
    board's light strip, as it is set up; None: the keyboard's own), only those ``heard``
    where a microphone listens, and those of the site's ``piano`` of a size where one is
    played; what plays each part, the keyboards so set up; and how each part that was off
    the keys was fitted."""
    playing = keyboards_set_up(score, playing, strip)
    score, fit = fitted_to_keys(score, playing, heard, piano)
    return score, playing, fit
