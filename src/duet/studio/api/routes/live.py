"""Live practice on a rig, started from its page (docs/device-api.md, "Practice"): the
server plays a song from the repertoire on the rig while it listens to the pianist."""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, Field

from duet.instruments.profile import keyboard_profile, robot_profile
from duet.orchestrator.performers import in_use, repair_bots
from duet.record import Mode
from duet.repertoire.songs import KIND as SONG
from duet.studio.api.context import Ctx
from duet.studio.api.errors import Problem
from duet.teacher.grading import summary

router = APIRouter()


class PracticeIn(BaseModel):
    song_id: str
    link: str = Field(pattern=r"^(ws|tcp)://[^\s/]+:\d+$")  # the rig's link, as its page says
    profile: str = Field(min_length=1, max_length=64)  # the rig's carriage instrument
    mode: Mode
    input: str | None = None  # how the server hears the pianist (GET /v1/live/inputs)


@router.get("/v1/live/inputs")
def live_inputs(ctx: Ctx):
    return {"inputs": list(ctx.live.inputs)}


@router.post("/v1/live", status_code=201)
def start_practice(ctx: Ctx, practice: PracticeIn):
    score = ctx.store.get(SONG, practice.song_id).data
    try:
        robot = robot_profile(practice.profile)
    except (KeyError, TypeError) as exc:
        raise Problem("LIVE_INVALID", f"no carriage instrument {practice.profile!r}") from exc
    playing = in_use(robot, keyboard_profile())
    started = ctx.live.start(
        repair_bots(score, playing).song,
        practice.link,
        robot,
        playing,
        practice.mode,
        practice.input,
    )
    return _view(started)


@router.get("/v1/live/{practice_id}")
def get_practice(ctx: Ctx, practice_id: str):
    return _view(_practice(ctx, practice_id))


@router.post("/v1/live/{practice_id}/stop")
def stop_practice(ctx: Ctx, practice_id: str):
    _practice(ctx, practice_id)
    return _view(ctx.live.stop(practice_id))


def _practice(ctx: Ctx, practice_id: str):
    try:
        return ctx.live.get(practice_id)
    except KeyError as exc:
        raise Problem("NOT_FOUND", f"no practice {practice_id!r}") from exc


def _view(practice) -> dict:
    """The practice as the page sees it; once done, the teacher says how it went."""
    view = practice.view()
    if practice.record is not None:
        view["detail"] = summary(practice.record)
    return view
