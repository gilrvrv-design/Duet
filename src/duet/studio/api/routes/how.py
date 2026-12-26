"""The How page: a practice step by step, what a lab run and a
system check scenario go through, and how fast the carriage moves. Each number on it is
read, as the page is served, from the code that uses it or from the instrument profile
of the server's rig (the built-in bot instrument where the server has no rig). It also
shows the bench's wiring, as the docs draw it (docs/bench-wiring.html), served from the
checkout this package is in (the container copies it in: Dockerfile)."""

from __future__ import annotations

from html import escape
from importlib import resources
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

import duet
from duet.conductor.live import RING_OUT_US
from duet.conductor.perform import (
    FOLLOW_LOOKAHEAD_US,
    HOMING_TIMEOUT_S,
    LOOKAHEAD_US,
)
from duet.instruments.instrument import as_set
from duet.instruments.kinematics import reachability
from duet.instruments.profile import RobotProfile
from duet.music.pitch import midi_to_name
from duet.orchestrator.timelines import (
    COUNT_IN_BARS,
    DARK_GAP_S,
    EARLY_LIGHT_BEATS,
    FINISH_FLASH_S,
    FINISH_FLASHES,
)
from duet.rig_sim.view import lab_about
from duet.studio.api.context import Ctx
from duet.studio.api.errors import Problem
from duet.studio.api.pages import page
from duet.studio.api.rig import own_carriage
from duet.studio.architecture import COMPONENTS
from duet.studio.system_check import IN_A_SCENARIO, SCENARIOS
from duet.teacher.grading import HIT_MS, WINDOW_MS

router = APIRouter()
PATH = "/v1/how"
# The page's anchors.
SECTIONS = ("simulated", "practice", "lab-run", "scenario", "carriage", "wiring")
DOCS = Path(__file__).resolve().parents[5] / "docs"
WIRING = ("bench-wiring",)  # the wiring pages the How page shows
HEAT_MAX = 45  # % of the accent in the slowest cell: its digits stay readable on it


@router.get(PATH, response_class=HTMLResponse)
def how_page(ctx: Ctx):
    robot = own_carriage(ctx)
    parts = {**_numbers(robot), **_carriage(robot)}
    parts["lab_about"] = f'<div id="lab-run">{lab_about(unfolded=True)}</div>'
    parts["scenario_count"] = str(len(SCENARIOS))
    parts["scenario_titles"] = escape(" · ".join(s.title for s in SCENARIOS))
    parts["chain"] = "\n".join(
        f"<li><b>{escape(c.name)}</b><span> · {escape(IN_A_SCENARIO[c.key])}</span></li>"
        for c in COMPONENTS
    )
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
    kin, striker = robot.kinematics, robot.striker
    return {
        "profile": escape(robot.id),
        "homing_timeout": _s(HOMING_TIMEOUT_S),
        "count_in": "one bar" if COUNT_IN_BARS == 1 else f"{COUNT_IN_BARS} bars",
        "lookahead": _s(LOOKAHEAD_US / 1e6),
        "follow_lookahead": _s(FOLLOW_LOOKAHEAD_US / 1e6),
        "early_light": "a beat" if EARLY_LIGHT_BEATS == 1 else f"{EARLY_LIGHT_BEATS:g} beats",
        "dark_gap": _ms(DARK_GAP_S * 1000),
        "finish": f"{FINISH_FLASHES} times, {_ms(FINISH_FLASH_S * 1000)} on and as long off",
        "latency": _ms(striker.latency_ms),
        "hit": _ms(HIT_MS),
        "window": _ms(WINDOW_MS),
        "ring_out": _s(RING_OUT_US / 1e6),
        "v_max": f"{kin.v_max_mm_s:,g} mm/s",
        "a_max": f"{kin.a_max_mm_s2:,g} mm/s²",
        "settle": _ms(kin.settle_ms),
        "pulse": _ms(striker.pulse_us[1] / 1000),
        "recovery": _ms(striker.recovery_ms),
    }


def profile_file(robot: RobotProfile) -> str:
    """Where the built-in profile is set, in the repository."""
    file = Path(str(resources.files("duet.instruments.profiles") / f"{robot.id}.yaml"))
    return "src/" + file.relative_to(Path(duet.__file__).resolve().parents[1]).as_posix()


def _carriage(robot: RobotProfile) -> dict[str, str]:
    """How long the carriage really takes, whatever the songs are planned for: the
    reachability table, each cell coloured by its time, and where its numbers come from;
    and what the planner makes of it."""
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
    file = profile_file(robot)
    calibration = robot.calibration
    measured = (
        f"last on {escape(calibration.date)}"
        if calibration
        else "not run for this profile yet, so those are the profile's too"
    )
    return {
        "reach_table": table,
        "planned": (
            "The planner keeps every song to these."
            if robot.kinematics.limited
            else "For now this site plans songs as if the travel and settling took no time, so "
            "none is slowed for the motor; a real rig then strikes late on fast leaps."
        ),
        "heat_max": str(HEAT_MAX),
        "fastest": f"{round(fastest * 1000)} ms",
        "slowest": f"{round(slowest * 1000)} ms",
        "profile_file": escape(file),
        "profile_url": f"{duet.REPO_URL}/blob/main/{file}",
        "measured": (
            f"Speed, acceleration and settling are set by hand in <code>{escape(file)}</code>, "
            "not measured on the rig. Calibration (<code>duet calibrate</code>) measures the "
            f"bottles' pitches and the striker's latency: {measured}."
        ),
    }
