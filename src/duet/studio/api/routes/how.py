"""The How page: a practice step by step, the system diagram, the rig emulator, what the
firmware lab does, and how fast the carriage moves. Each number on it is read, as the page
is served, from the code that uses it or from the instrument profile of the server's rig
(the physical rig's where the server has a simulated one, or none). It also shows the bench's
wiring, as the docs draw it (docs/bench-wiring.html), served from the checkout this
package is in (the container copies it in: Dockerfile)."""

from __future__ import annotations

from html import escape
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from duet.conductor.perform import LOOKAHEAD_US
from duet.instruments.instrument import as_set
from duet.instruments.kinematics import reachability
from duet.instruments.profile import RobotProfile, physical
from duet.music.pitch import midi_to_name
from duet.orchestrator.timelines import COUNT_IN_BARS
from duet.rig_sim.view import lab_about
from duet.studio.api.context import Ctx
from duet.studio.api.errors import Problem
from duet.studio.api.pages import page
from duet.studio.api.rig import own_carriage
from duet.teacher.grading import HIT_MS, WINDOW_MS

router = APIRouter()
PATH = "/v1/how"
# The page's anchors.
SECTIONS = ("practice", "system", "emulator", "lab-run", "carriage", "wiring")
DOCS = Path(__file__).resolve().parents[5] / "docs"
WIRING = ("bench-wiring",)  # the wiring pages the How page shows
HEAT_MAX = 45  # % of the accent in the slowest cell: its digits stay readable on it


@router.get(PATH, response_class=HTMLResponse)
def how_page(ctx: Ctx):
    robot = physical(own_carriage(ctx))
    parts = {**_numbers(robot), **_carriage(robot)}
    parts["lab_about"] = f'<div id="lab-run">{lab_about(unfolded=True)}</div>'
    return page("how.html", PATH, {f"<!--HOW {key}-->": text for key, text in parts.items()})


@router.get(PATH + "/wiring/{name}.html", response_class=HTMLResponse)
def wiring_page(name: str):
    """One of the docs' wiring pages, as it is: diagrams, photos and tables."""
    if name not in WIRING:
        raise Problem("NOT_FOUND", f"no wiring page {name!r}: one of {', '.join(WIRING)}")
    return (DOCS / f"{name}.html").read_text(encoding="utf-8")


def _s(seconds: float) -> str:
    return f"{seconds:g} s"


def _ms(ms: float) -> str:
    return f"{ms:g} ms"


def _numbers(robot: RobotProfile) -> dict[str, str]:
    """The practice's numbers: the conductor's, the teacher's and the profile's."""
    return {
        "count_in": "one bar" if COUNT_IN_BARS == 1 else f"{COUNT_IN_BARS} bars",
        "lookahead": _s(LOOKAHEAD_US / 1e6),
        "latency": _ms(robot.striker.latency_ms),
        "hit": _ms(HIT_MS),
        "window": _ms(WINDOW_MS),
    }


def _carriage(robot: RobotProfile) -> dict[str, str]:
    """How long the carriage really takes, whatever the songs are planned for: the
    reachability table, each cell coloured by its time; and what the orchestrator makes of
    it."""
    matrix = reachability(RobotProfile(as_set(robot.instrument, "limited")))
    names = [escape(midi_to_name(p)) for p in matrix.pitches]
    slowest = max(max(row) for row in matrix.seconds)
    fastest = min(min(row) for row in matrix.seconds)

    def cell(i: int, j: int, s: float) -> str:
        same = ' class="same"' if i == j else ""
        return f'<td{same} style="--heat: {round(HEAT_MAX * s / slowest)}%">{round(s * 1000)}</td>'

    head = "".join(f'<th scope="col">{n}</th>' for n in names)
    rows = "\n".join(
        f'<tr><th scope="row">{name}</th>{"".join(cell(i, j, s) for j, s in enumerate(row))}</tr>'
        for i, (name, row) in enumerate(zip(names, matrix.seconds, strict=True))
    )
    table = (
        '<table class="reach"><thead><tr><th scope="col">from \\ to</th>'
        f"{head}</tr></thead><tbody>\n{rows}\n</tbody></table>"
    )
    return {
        "reach_table": table,
        "planned": (
            "The orchestrator fits every song for the physical rig to these times."
            if robot.kinematics.limited
            else "This server's orchestrator does not fit songs to these times "
            "(<code>DUET_CARRIAGE_SPEED</code>)."
        ),
        "heat_max": str(HEAT_MAX),
        "fastest": f"{round(fastest * 1000)} ms",
        "slowest": f"{round(slowest * 1000)} ms",
    }
