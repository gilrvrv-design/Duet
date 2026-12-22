"""The firmware lab: changed firmware core files, uploaded, built and tested here
(duet.rig_sim.firmware_lab), with the animated view of the core playing a song.

The lab is off unless the server was started with it (``DUET_FIRMWARE_LAB=1``) and can
sandbox what it builds and runs (``duet.rig_sim.sandbox``); one upload is built at a time
(a second is refused with FIRMWARE_LAB_BUSY). The page and the core's current files can be
read either way.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import HTMLResponse, PlainTextResponse

from duet.instruments.profile import robot_profile
from duet.music.song import REFERENCE_SONG
from duet.repertoire.songs import KIND as SONG
from duet.rig_sim import sandbox
from duet.rig_sim.firmware_lab import (
    DEFAULT_CARRIAGE,
    EXAMPLES,
    LAB_JOB_LIMIT_S,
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
from duet.rig_sim.play import DEFAULT_SOURCE, SOURCE_LABELS, SOURCES, Source
from duet.rig_sim.view import (
    CODE_EDITOR_PLACEHOLDER,
    LAB_ABOUT_PLACEHOLDER,
    code_editor,
    lab_about,
    standalone,
)
from duet.studio.api.context import AppContext, Ctx
from duet.studio.api.errors import Problem
from duet.studio.api.pages import nav, page, with_status_bar
from duet.studio.api.rig import for_the_rig
from duet.studio.api.routes.play import CALLS_PLACEHOLDER, calls_js
from duet.studio.jobs import Busy

router = APIRouter()
KIND = "firmware_test"
Mode = Literal["play", "wait"]


@router.get("/v1/firmware-lab", response_class=HTMLResponse)
def lab_page():
    parts = {
        LAB_ABOUT_PLACEHOLDER: lab_about(),
        CODE_EDITOR_PLACEHOLDER: code_editor(),
        CALLS_PLACEHOLDER: calls_js(),
    }
    return page("firmware_lab.html", "/v1/firmware-lab", parts)


@router.get("/v1/firmware-lab/files")
def lab_files(ctx: Ctx):
    """Whether this server runs the lab, and the core's files that can be replaced."""
    try:
        files = core_files()
    except LabError as exc:
        return {"enabled": False, "reason": str(exc), "files": []}
    why = _why_off(ctx)
    return {
        "enabled": why is None,
        "reason": why,
        "sandbox": sandbox.describe() if why is None else None,  # who the code runs as
        "files": files,
        "examples": {
            name: {"what": e.what, "caught_by": e.caught_by} for name, e in EXAMPLES.items()
        },
        "sources": SOURCES,
        "source_labels": SOURCE_LABELS,
        "defaults": {
            "song": REFERENCE_SONG,
            "source": DEFAULT_SOURCE,
            "mode": "play",
            "carriage": DEFAULT_CARRIAGE,
        },
        "max_files": MAX_FILES,
        "max_file_bytes": MAX_FILE_BYTES,
    }


@router.get("/v1/firmware-lab/files/{name}", response_class=PlainTextResponse)
def lab_file(name: str):
    """The core's current version of a file, to start from."""
    if name not in core_files():
        raise Problem("NOT_FOUND", f"{name}: not one of the core's files")
    return (firmware_dir() / "lib/duet_core/src" / name).read_text(encoding="utf-8")


@router.get("/v1/firmware-lab/examples/{name}")
def lab_example(name: str):
    """A ready-made change's files (name -> text), to read and edit before trying it."""
    try:
        files = example_files(name)
    except LabError as exc:
        raise Problem("NOT_FOUND", str(exc)) from exc
    return {"files": {file: data.decode() for file, data in files.items()}}


@router.post("/v1/firmware-tests", status_code=202)
async def create_firmware_test(
    ctx: Ctx,
    files: Annotated[list[UploadFile] | None, File()] = None,
    example: Annotated[str | None, Form()] = None,
    song_id: Annotated[str | None, Form()] = None,
    source: Annotated[Source, Form()] = DEFAULT_SOURCE,
    mode: Annotated[Mode, Form()] = "play",
    carriage: Annotated[int, Form(ge=0, le=1_000_000)] = DEFAULT_CARRIAGE,
    compare: Annotated[bool, Form()] = False,
):
    """Build and test the core with ``files`` (or a ready-made ``example``; neither:
    the core as it is) in place of its own, and play a song on it (by default Rain on
    the Bottles, with the Hub): a job, whose result links the report and the view.
    ``compare``: the song is played all three ways (play.SOURCES) instead of ``source``'s,
    ``mode`` the Hub's."""
    chosen = [f for f in files or [] if f.filename]  # a form with no file chosen sends one
    _check_form(ctx, chosen, example, source, mode, compare)
    uploaded = {f.filename: await f.read(MAX_FILE_BYTES + 1) for f in chosen}
    robot = robot_profile()
    song = for_the_rig(ctx.store.get(SONG, song_id).data, robot)[0] if song_id else None
    tried = _files_to_try(uploaded, example)
    trials = [
        Trial(
            song=song,
            source=way,
            mode=mode if way == "hub" else "play",
            carriage=carriage,
            robot=robot,
        )
        for way in (SOURCES if compare else [source])
    ]
    return _submit(ctx, tried, trials)


def _check_form(
    ctx: AppContext,
    files: list[UploadFile],
    example: str | None,
    source: Source,
    mode: Mode,
    compare: bool,
) -> None:
    """Refuses a test this server cannot run, or a form that asks for one that cannot
    be: files and an example both, waiting without the Hub, too many files."""
    why = _why_off(ctx)
    if why:
        raise Problem("FIRMWARE_LAB_OFF", f"this site does not build uploaded firmware code: {why}")
    if files and example:
        raise Problem("FIRMWARE_FILES_INVALID", "give uploaded files or an example, not both")
    if source != "hub" and mode != "play" and not compare:
        raise Problem("FIRMWARE_FILES_INVALID", f"without the Hub nobody waits: {mode} mode")
    if len(files) > MAX_FILES:
        raise Problem("FIRMWARE_FILES_INVALID", f"{len(files)} files; at most {MAX_FILES}")


def _files_to_try(uploaded: dict[str, bytes], example: str | None) -> dict[str, bytes]:
    """The files the lab tries: ``example``'s, or those uploaded; checked now, not after
    a queue."""
    try:
        files = example_files(example) if example else uploaded
        check_files(files, firmware_dir())
    except LabError as exc:
        raise Problem("FIRMWARE_FILES_INVALID", str(exc)) from exc
    return files


def _submit(ctx: AppContext, files: dict[str, bytes], trials: list[Trial]):
    """The lab's job for ``files`` and ``trials``, in the background: one at a time."""

    def work(progress) -> dict:
        return _run(ctx, files, trials, progress)

    try:
        return ctx.run_or_submit(
            "firmware_test", work, background=True, limit_s=LAB_JOB_LIMIT_S, alone=True
        )
    except Busy:
        raise Problem(
            "FIRMWARE_LAB_BUSY",
            "the lab is building and testing another upload (one at a time, a few minutes "
            "each): try again when it is done",
        ) from None


def _why_off(ctx: AppContext) -> str | None:
    """Why this server's lab is off, or None."""
    if not ctx.firmware_lab:
        return "the site runs without DUET_FIRMWARE_LAB=1"
    why = sandbox.unavailable()
    return f"it cannot sandbox the code it would build and run ({why})" if why else None


def _run(ctx: AppContext, files, trials: list[Trial], progress) -> dict:
    try:
        report = try_firmware(files, trials, progress)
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
