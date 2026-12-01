"""The firmware lab: changed firmware core files, uploaded, built and tested here
(duet.rig_sim.firmware_lab), with the animated view of the core playing a song.

Building and running uploaded C++ runs that code with the server's rights, so the lab is
off unless the server was started with it (``DUET_FIRMWARE_LAB=1``). The page and the
core's current files can be read either way.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import HTMLResponse, PlainTextResponse

from duet.instruments.profile import robot_profile
from duet.repertoire.songs import KIND as SONG
from duet.rig_sim.firmware_lab import (
    DEFAULT_CARRIAGE,
    EXAMPLES,
    MAX_FILE_BYTES,
    MAX_FILES,
    LabError,
    Trial,
    check_files,
    core_files,
    example_files,
    firmware_dir,
    try_firmware,
)
from duet.rig_sim.play import SOURCES, Source
from duet.rig_sim.view import LAB_ABOUT_PLACEHOLDER, lab_about, standalone
from duet.studio.api.context import AppContext, Ctx
from duet.studio.api.errors import Problem
from duet.studio.api.pages import nav, page, with_status_bar
from duet.studio.api.rig import for_the_rig

router = APIRouter()
KIND = "firmware_test"
Mode = Literal["play", "wait"]


@router.get("/v1/firmware-lab", response_class=HTMLResponse)
def lab_page():
    return page("firmware_lab.html", "/v1/firmware-lab", {LAB_ABOUT_PLACEHOLDER: lab_about()})


@router.get("/v1/firmware-lab/files")
def lab_files(ctx: Ctx):
    """Whether this server runs the lab, and the core's files that can be replaced."""
    try:
        files = core_files()
    except LabError as exc:
        return {"enabled": False, "reason": str(exc), "files": []}
    return {
        "enabled": ctx.firmware_lab,
        "reason": None if ctx.firmware_lab else "the server runs without DUET_FIRMWARE_LAB=1",
        "files": files,
        "examples": {
            name: {"what": e.what, "caught_by": e.caught_by} for name, e in EXAMPLES.items()
        },
        "sources": SOURCES,
        "defaults": {"source": "hub", "mode": "play", "carriage": DEFAULT_CARRIAGE},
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
    files: Annotated[list[UploadFile] | None, File()] = None,
    example: Annotated[str | None, Form()] = None,
    song_id: Annotated[str | None, Form()] = None,
    source: Annotated[Source, Form()] = "hub",
    mode: Annotated[Mode, Form()] = "play",
    carriage: Annotated[int, Form(ge=0, le=1_000_000)] = DEFAULT_CARRIAGE,
):
    """Build and test the core with ``files`` (or a ready-made ``example``; neither:
    the core as it is) in place of its own, and play a song on it (by default Rain on
    the Bottles, with the Hub): a job, whose result links the report and the view."""
    if not ctx.firmware_lab:
        raise Problem(
            "FIRMWARE_LAB_OFF",
            "this server does not build uploaded firmware code: start it with "
            "DUET_FIRMWARE_LAB=1, on a trusted machine",
        )
    files = [f for f in files or [] if f.filename]  # a form with no file chosen sends one
    if files and example:
        raise Problem("FIRMWARE_FILES_INVALID", "give uploaded files or an example, not both")
    if source != "hub" and mode != "play":
        raise Problem("FIRMWARE_FILES_INVALID", f"without the Hub nobody waits: {mode} mode")
    if len(files) > MAX_FILES:
        raise Problem("FIRMWARE_FILES_INVALID", f"{len(files)} files; at most {MAX_FILES}")
    uploaded = {f.filename: await f.read(MAX_FILE_BYTES + 1) for f in files}
    robot = robot_profile()
    song = for_the_rig(ctx.store.get(SONG, song_id).data, robot)[0] if song_id else None
    try:
        if example:
            uploaded = example_files(example)
        check_files(uploaded, firmware_dir())  # said now, not after a queue
    except LabError as exc:
        raise Problem("FIRMWARE_FILES_INVALID", str(exc)) from exc
    trial = Trial(song=song, source=source, mode=mode, carriage=carriage, robot=robot)

    def work(progress) -> dict:
        return _run(ctx, uploaded, trial, progress)

    return ctx.run_or_submit("firmware_test", work, background=True)


def _run(ctx: AppContext, files, trial: Trial, progress) -> dict:
    try:
        report = try_firmware(files, [trial], progress)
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
    return served_view(html)


def served_view(html: str) -> str:
    """The view, as the Hub serves it: with the status bar and the site's nav bar, under
    the lab that ran it."""
    return with_status_bar(html).replace(
        '<div class="wrap">', '<div class="wrap">\n' + nav("/v1/firmware-lab"), 1
    )
