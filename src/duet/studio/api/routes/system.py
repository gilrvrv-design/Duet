from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter

from duet import __version__
from duet.instruments.kinematics import reachability
from duet.protocol import PROTOCOL
from duet.studio.api.context import Ctx
from duet.studio.api.rig import carriage_instrument, greeting
from duet.studio.release import built_at, commit

router = APIRouter()
STARTED = datetime.now(UTC).isoformat(timespec="seconds")
DEPLOYED = "/v1/deployed"  # what runs here: the status bar asks every few seconds


@router.get("/v1/health")
def health():
    return {"status": "ok", "version": __version__}


@router.get(DEPLOYED)
def deployed(ctx: Ctx):
    """What runs here: the Hub's version and commit, when its image was built (the
    release; None outside an image) and when the server started, the protocol, and the
    server's rig and whether it answers. The status bar on every page shows it, and the
    system check."""
    rig = None
    if ctx.rig is not None:
        robot = carriage_instrument(ctx.rig.profile, "LIVE_INVALID")
        answers = greeting(ctx.live, ctx.rig.link, robot)
        rig = {"link": ctx.rig.link, "profile": ctx.rig.profile, **answers}
    return {
        "version": __version__,
        "commit": commit(),
        "built": built_at(),
        "started": STARTED,
        "protocol": PROTOCOL,
        "rig": rig,
    }


@router.get("/v1/profiles/{profile_id}/reachability")
def profile_reachability(profile_id: str):
    matrix = reachability(carriage_instrument(profile_id, "NOT_FOUND"))
    return {"pitches": list(matrix.pitches), "min_interval_s": matrix.seconds}
