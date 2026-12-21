"""What the API needs to know about a rig: its carriage instrument, and a song repaired
so the rig can play it."""

from __future__ import annotations

from duet.conductor.link.gateway import DeviceFault, DeviceMismatch
from duet.conductor.live import Practices
from duet.instruments.profile import RobotProfile, keyboard_profile, robot_profile
from duet.music.song import Song
from duet.orchestrator.performers import Instruments, in_use, repair_bots
from duet.orchestrator.repair import RepairResult
from duet.studio.api.errors import Problem


def carriage_instrument(profile_id: str, code: str) -> RobotProfile:
    """The rig's carriage instrument, or the Problem ``code`` if there is none by that id."""
    try:
        return robot_profile(profile_id)
    except (KeyError, TypeError) as exc:  # unknown id, or not a carriage instrument
        raise Problem(code, f"no carriage instrument {profile_id!r}") from exc


def repaired_for_the_rig(score: Song, robot: RobotProfile) -> tuple[RepairResult, Instruments]:
    """The song with its bots' parts repaired for the rig, the carriage on ``robot`` and
    the person at the piano, with what repair changed. Also what plays each part."""
    playing = in_use(robot, keyboard_profile())
    return repair_bots(score, playing), playing


def for_the_rig(score: Song, robot: RobotProfile) -> tuple[Song, Instruments]:
    """The song with its bots' parts repaired for the rig, and what plays each part."""
    repaired, playing = repaired_for_the_rig(score, robot)
    return repaired.song, playing


def greeting(live: Practices, link: str, robot: RobotProfile | None) -> dict:
    """Whether the board at ``link`` answers, and who it says it is: its firmware's board,
    device id and protocol. While a practice plays, it is not asked: a board takes one Hub
    at a time (``answers`` None: busy)."""
    try:
        hello = live.greet(link, robot)
    except Problem as exc:  # PRACTICE_BUSY
        return {"answers": None, "detail": f"busy: {exc.detail}"}
    except (OSError, ConnectionError, TimeoutError, DeviceFault, DeviceMismatch) as exc:
        return {"answers": False, "detail": str(exc) or type(exc).__name__}
    return {
        "answers": True,
        "detail": f"{hello.board} {hello.device_id}, protocol {hello.protocol}",
    }
