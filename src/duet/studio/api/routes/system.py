from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter

from duet import __version__
from duet.conductor.link.gateway import DeviceFault, DeviceMismatch
from duet.instruments.kinematics import reachability
from duet.protocol import PROTOCOL
from duet.studio.api.context import AppContext, Ctx
from duet.studio.api.errors import Problem
from duet.studio.api.rig import carriage_instrument
from duet.studio.release import built_at, commit

router = APIRouter()
STARTED = datetime.now(UTC).isoformat(timespec="seconds")


@router.get("/v1/health")
def health(ctx: Ctx):
    """Up, its version, and whether its songs are read-only (the Songs page asks)."""
    return {"status": "ok", "version": __version__, "songs_read_only": ctx.songs_read_only}


@router.get("/v1/deployed")
def deployed(ctx: Ctx):
    """What runs here: the Hub's version and commit, when its image was built (the
    release; None outside an image) and when the server started, the protocol, and the
    server's rig and whether it answers. The status bar on every page shows it, and the
    system check."""
    rig = None
    if ctx.rig is not None:
        rig = {"link": ctx.rig.link, "profile": ctx.rig.profile, **_greeting(ctx)}
    return {
        "version": __version__,
        "commit": commit(),
        "built": built_at(),
        "started": STARTED,
        "protocol": PROTOCOL,
        "rig": rig,
    }


def _greeting(ctx: AppContext) -> dict:
    """Whether the rig answers, and who it says it is. While a practice plays, the rig is
    not asked: it takes one Hub at a time (``answers`` None: busy)."""
    robot = carriage_instrument(ctx.rig.profile, "LIVE_INVALID")
    try:
        hello = ctx.live.greet(ctx.rig.link, robot)
    except Problem as exc:  # PRACTICE_BUSY
        return {"answers": None, "detail": f"busy: {exc.detail}"}
    except (OSError, ConnectionError, TimeoutError, DeviceFault, DeviceMismatch) as exc:
        return {"answers": False, "detail": str(exc) or type(exc).__name__}
    return {
        "answers": True,
        "detail": f"{hello.board} {hello.device_id}, protocol {hello.protocol}",
    }


@router.get("/v1/profiles/{profile_id}/reachability")
def profile_reachability(profile_id: str):
    matrix = reachability(carriage_instrument(profile_id, "NOT_FOUND"))
    return {"pitches": list(matrix.pitches), "min_interval_s": matrix.seconds}
