"""The system check (duet.studio.system_check): the deployed system tried end to end on
the server's own rig, from its page. A run is a background job, its scenarios played one
at a time; each run is kept, and the last few are listed."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from duet import __version__
from duet.conductor.rigs import LinkedRig
from duet.music.song import REFERENCE_SONG
from duet.repertoire.songs import KIND as SONG
from duet.repertoire.storage import Entry
from duet.studio.api.context import AppContext, Ctx
from duet.studio.api.errors import Problem
from duet.studio.api.pages import page, shared_scripts
from duet.studio.api.rig import own_carriage, own_rig
from duet.studio.architecture import COMPONENTS
from duet.studio.jobs import TERMINAL
from duet.studio.release import commit
from duet.studio.system_check.components import IN_A_SCENARIO
from duet.studio.system_check.running import run_check
from duet.studio.system_check.scenarios import SCENARIOS, scenarios_named

router = APIRouter()
KIND = "system_check"
HISTORY = 8  # runs listed


class CheckIn(BaseModel):
    scenarios: list[str] | None = None  # by name; None: all of them


@router.get("/v1/system-check", response_class=HTMLResponse)
def check_page():
    return page("system_check.html", "/v1/system-check", shared_scripts("calls"))


@router.get("/v1/system-check/scenarios")
def scenarios(ctx: Ctx):
    """The scenarios a check plays, the stored song they play, and what they go through.
    What runs here (the Hub, its rig) is ``GET /v1/deployed``, as on every page."""
    song = _song(ctx)
    return {
        "song": song.id if song else None,
        "scenarios": [{"name": s.name, "title": s.title, "expect": s.expect} for s in SCENARIOS],
        "components": [
            {"key": c.key, "name": c.name, "what": IN_A_SCENARIO[c.key]} for c in COMPONENTS
        ],
    }


def _song(ctx: AppContext) -> Entry | None:
    """The stored example the scenarios play, if it is stored here (DUET_EXAMPLES)."""
    return next((e for e in ctx.store.list(SONG) if e.data.meta.title == REFERENCE_SONG), None)


@router.post("/v1/system-checks", status_code=202)
def start_check(ctx: Ctx, asked: CheckIn | None = None):
    """Run the scenarios (``scenarios``: some of them, by name) on the server's rig: a job,
    whose result is the run. Refused while someone plays (``PRACTICE_BUSY``), or while
    another check runs."""
    rig = own_rig(ctx).rig
    scenarios = scenarios_named(asked.scenarios if asked else None)
    robot = own_carriage(ctx)
    song = _song(ctx)
    if song is None:
        raise Problem("NOT_FOUND", f"no song {REFERENCE_SONG!r} stored here (DUET_EXAMPLES)")
    if ctx.live.busy_on(rig):
        raise Problem("PRACTICE_BUSY", "the rig is playing someone's practice: try again after it")
    running = [
        j.id
        for j in ctx.store.list("job")
        if j.meta["type"] == KIND and j.meta["state"] not in TERMINAL
    ]
    if running:
        raise Problem("PRACTICE_BUSY", f"a system check is running (job {running[0]})")

    def work(progress) -> dict:
        started = datetime.now(UTC).isoformat(timespec="seconds")
        with rig.opened() as at:  # one rig for them all: a second practice is refused
            results = run_check(ctx.live, LinkedRig(at), robot, song.data, scenarios, progress)
        run = {"started": started, "version": __version__, "commit": commit(), "results": results}
        return _view(ctx.store.add(KIND, run))

    return ctx.run_or_submit(KIND, work, background=True)


@router.get("/v1/system-checks")
def list_checks(ctx: Ctx):
    """The last runs, newest first: when, at which commit, and how many scenarios passed."""
    runs = sorted(ctx.store.list(KIND), key=lambda e: e.data["started"], reverse=True)
    return [_summary(e) for e in runs[:HISTORY]]


@router.get("/v1/system-checks/{check_id}")
def get_check(ctx: Ctx, check_id: str):
    return _view(ctx.store.get(KIND, check_id))


def _summary(run: Entry) -> dict:
    results = run.data["results"]
    return {
        "id": run.id,
        "started": run.data["started"],
        "version": run.data["version"],
        "commit": run.data["commit"],
        "passed": sum(r["verdict"] == "passed" for r in results),
        "failed": sum(r["verdict"] == "failed" for r in results),
        "busy": any(r["verdict"] == "busy" for r in results),
        "scenarios": len(results),
    }


def _view(run: Entry) -> dict:
    return {**_summary(run), "results": run.data["results"]}
