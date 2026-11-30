"""Live practice on a rig, started from a page (docs/device-api.md, "Practice"): the
server plays a song from the repertoire on the rig while it listens to the pianist. A
page can follow a practice and play the piano part on it (``/v1/live/{id}/stream``)."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field, ValidationError

from duet.instruments.profile import keyboard_profile
from duet.record import Mode
from duet.repertoire.songs import KIND as SONG
from duet.rig_sim.view import stage
from duet.studio.api.context import Ctx
from duet.studio.api.errors import Problem
from duet.studio.api.rig import carriage_instrument, for_the_rig
from duet.teacher.grading import summary

router = APIRouter()


class PracticeIn(BaseModel):
    song_id: str
    link: str = Field(pattern=r"^(ws|tcp)://[^\s/]+:\d+$")  # the rig's link, as its page says
    profile: str = Field(min_length=1, max_length=64)  # the rig's carriage instrument
    mode: Mode
    input: str | None = None  # how the server hears the pianist (GET /v1/live/inputs)


class KeyIn(BaseModel):
    """A key the pianist pressed on the page."""

    press: int = Field(ge=0, le=127)  # its MIDI pitch
    velocity: int = Field(default=80, ge=1, le=127)


STREAM_EVERY_S = 0.02


@router.get("/v1/live/rig")
def server_rig(ctx: Ctx):
    """The rig this server plays on, as a page draws it."""
    if ctx.rig is None:
        raise Problem("NOT_FOUND", "this server has no rig of its own (DUET_RIG_LINK)")
    robot = carriage_instrument(ctx.rig.profile, "LIVE_INVALID")
    return {"link": ctx.rig.link, "profile": ctx.rig.profile, **stage(robot, keyboard_profile())}


@router.get("/v1/live/inputs")
def live_inputs(ctx: Ctx):
    return {"inputs": list(ctx.live.inputs)}


@router.post("/v1/live", status_code=201)
def start_practice(ctx: Ctx, practice: PracticeIn):
    score = ctx.store.get(SONG, practice.song_id).data
    robot = carriage_instrument(practice.profile, "LIVE_INVALID")
    playable, playing = for_the_rig(score, robot)
    started = ctx.live.start(
        playable,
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


@router.websocket("/v1/live/{practice_id}/stream")
async def stream_practice(websocket: WebSocket, practice_id: str):
    """Follow a practice: the server sends what the rig's hardware does (``{"rig": ...}``),
    its state as it changes (``{"practice": ...}``, with the teacher's summary at the end),
    and hears each key the pianist presses on the page (``{"press": pitch}``)."""
    ctx = websocket.app.state.ctx
    await websocket.accept()
    try:
        practice = ctx.live.get(practice_id)
    except KeyError:
        await websocket.send_json({"error": {"code": "NOT_FOUND", "detail": practice_id}})
        await websocket.close()
        return
    keys = asyncio.create_task(_hear_keys(websocket, ctx.live.browser))
    sent, state = 0, None
    try:
        while True:
            for event in practice.rig[sent:]:
                await websocket.send_json({"rig": event})
                sent += 1
            if practice.state != state:  # once done, the record is there: it is set first
                state = practice.state
                await websocket.send_json({"practice": _view(practice)})
            if practice.over:
                break
            await asyncio.sleep(STREAM_EVERY_S)
        await websocket.close()
    except WebSocketDisconnect:
        pass
    finally:
        keys.cancel()


async def _hear_keys(websocket: WebSocket, browser) -> None:
    while True:
        try:
            key = KeyIn.model_validate_json(await websocket.receive_text())
        except ValidationError:
            continue  # not a key: nothing to hear
        browser.press(key.press, key.velocity)
