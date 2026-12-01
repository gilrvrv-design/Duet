from __future__ import annotations

from fastapi import APIRouter

from duet import __version__
from duet.instruments.kinematics import reachability
from duet.studio.api.context import Ctx
from duet.studio.api.rig import carriage_instrument

router = APIRouter()


@router.get("/v1/health")
def health(ctx: Ctx):
    """Up, its version, and whether its songs are read-only (the Songs page asks)."""
    return {"status": "ok", "version": __version__, "songs_read_only": ctx.songs_read_only}


@router.get("/v1/profiles/{profile_id}/reachability")
def profile_reachability(profile_id: str):
    matrix = reachability(carriage_instrument(profile_id, "NOT_FOUND"))
    return {"pitches": list(matrix.pitches), "min_interval_s": matrix.seconds}
