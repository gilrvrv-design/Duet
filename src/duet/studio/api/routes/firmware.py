"""The firmware lab: changed firmware core files, uploaded, built and tested here
(duet.rig_sim.firmware_lab), with the animated view of the core playing a song.

Building and running uploaded C++ runs that code with the server's rights, so the lab is
off unless the server was started with it (``DUET_FIRMWARE_LAB=1``). The page and the
core's current files can be read either way.
"""

from __future__ import annotations

from importlib import resources
from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import HTMLResponse, PlainTextResponse

from duet.instruments.profile import keyboard_profile, robot_profile
from duet.listener.listening import SimulatedPianist
from duet.repertoire.songs import KIND as SONG
from duet.rig_sim.firmware_lab import (
    MAX_FILE_BYTES,
    MAX_FILES,
    LabError,
    check_files,
    core_files,
    firmware_dir,
    try_firmware,
)
from duet.rig_sim.view import standalone
from duet.studio.api.context import AppContext, Ctx
from duet.studio.api.errors import Problem

router = APIRouter()
KIND = "firmware_test"
Mode = Literal["play", "wait"]


@router.get("/v1/firmware-lab", response_class=HTMLResponse)
def lab_page():
    return (resources.files("duet.studio.api") / "firmware_lab.html").read_text(encoding="utf-8")


@router.get("/v1/firmware-lab/files")
def lab_files(ctx: Ctx):
    """Whether this server runs the lab, and the core's files that can be replaced."""
    try:
        files = core_files()
    except LabError as exc:
        return {"enabled": False, "reason": str(exc), "files": []}
    return {
        "enabled": ctx.firmware_lab,
        "reason": None if ctx.firmware_lab else "start the server with DUET_FIRMWARE_LAB=1",
        "files": files,
        "max_files": MAX_FILES,
        "max_file_bytes": MAX_FILE_BYTES,
    }


@router.get("/v1/firmware-lab/files/{name}", response_class=PlainTextResponse)
def lab_file(name: str):
    """The core's current version of a file, to start from."""
    if name not in core_files():
        raise Problem("NOT_FOUND", f"{name}: not one of the core's files")
    return (firmware_dir() / "lib/duet_core/src" / name).read_text(encoding="utf-8")


@router.post("/v1/firmware-tests", status_code=202)
async def create_firmware_test(
    ctx: Ctx,
    files: Annotated[list[UploadFile], File()],
    song_id: Annotated[str, Form()],
    mode: Annotated[Mode, Form()] = "play",
    carriage: Annotated[int, Form(ge=0, le=1_000_000)] = 12_000,
):
    """Build and test the core with ``files`` in place of its own, and play the song on
    it: a job, whose result links the report and the animated view."""
    if not ctx.firmware_lab:
        raise Problem(
            "FIRMWARE_LAB_OFF",
            "this server does not build uploaded firmware code: start it with "
            "DUET_FIRMWARE_LAB=1, on a machine you trust",
        )
    if len(files) > MAX_FILES:
        raise Problem("FIRMWARE_FILES_INVALID", f"{len(files)} files; at most {MAX_FILES}")
    uploaded = {}
    for f in files:
        data = await f.read(MAX_FILE_BYTES + 1)
        uploaded[f.filename or ""] = data
    song = ctx.store.get(SONG, song_id).data
    try:
        check_files(uploaded, firmware_dir())  # said now, not after a queue
    except LabError as exc:
        raise Problem("FIRMWARE_FILES_INVALID", str(exc)) from exc

    def work(progress) -> dict:
        return _run(ctx, uploaded, song, mode, carriage, progress)

    return ctx.run_or_submit("firmware_test", work, background=True)


def _run(ctx: AppContext, files, song, mode, carriage, progress) -> dict:
    keys = SimulatedPianist(reaction_s=0.3) if mode == "wait" else None
    try:
        report = try_firmware(
            files,
            song,
            robot_profile(),
            keyboard_profile(),
            keys=keys,
            mode=mode,
            carriage=carriage,
            progress=progress,
        )
    except LabError as exc:
        raise Problem("FIRMWARE_FILES_INVALID", str(exc)) from exc
    html = standalone(report.views) if report.views else None
    record = ctx.store.add(KIND, {"summary": report.summary(), "html": html})
    return _view(record.id, report.summary(), html is not None)


def _view(test_id: str, summary: dict, has_view: bool) -> dict:
    links = {"self": f"/v1/firmware-tests/{test_id}"}
    if has_view:
        links["view"] = f"/v1/firmware-tests/{test_id}/view"
    return {"id": test_id, **summary, "links": links}


@router.get("/v1/firmware-tests/{test_id}")
def get_firmware_test(ctx: Ctx, test_id: str):
    data = ctx.store.get(KIND, test_id).data
    return _view(test_id, data["summary"], data["html"] is not None)


@router.get("/v1/firmware-tests/{test_id}/view", response_class=HTMLResponse)
def firmware_test_view(ctx: Ctx, test_id: str):
    html = ctx.store.get(KIND, test_id).data["html"]
    if html is None:
        raise Problem("NOT_FOUND", f"firmware test {test_id} has no view: it did not get to play")
    return html
