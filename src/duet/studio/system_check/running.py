"""Runs the system check: each scenario a practice on the rig, and its verdict."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Sequence

from duet.conductor.practice import Practice
from duet.conductor.practices import BROWSER, Practices
from duet.conductor.rigs import Rig
from duet.errors import Problem
from duet.instruments.profile import RobotProfile
from duet.music.song import Song
from duet.orchestrator.fitting import for_the_rig, on_the_keys
from duet.orchestrator.performers import Instruments
from duet.orchestrator.plan import Plan, build_plan
from duet.progress import Progress
from duet.rig_sim.firmware import check
from duet.studio.system_check.components import NOW, PASSED, Components, watch
from duet.studio.system_check.hardware import hardware_checks
from duet.studio.system_check.pianist import play_piano
from duet.studio.system_check.run import Run, Scenario, until
from duet.studio.system_check.scenarios import SCENARIOS
from duet.teacher.grading import summary

STOP_AFTER_STRIKES = 3  # the stop scenario stops the song after this many strikes


def run_check(
    live: Practices,
    rig: Rig,
    robot: RobotProfile,
    score: Song,
    scenarios: Sequence[Scenario] = SCENARIOS,
    progress: Progress = lambda stage, fraction=None: None,
) -> list[dict]:
    """Each scenario in turn on the rig at ``link``: its result. When the rig is busy with
    someone else's practice, that scenario says so and the rest are not run."""
    results = []
    for i, scenario in enumerate(scenarios):
        result = run_scenario(live, rig, robot, score, scenario, progress)
        results.append(result)
        progress(f"{scenario.name} · {result['verdict']}", (i + 1) / len(scenarios))
        if result["verdict"] == "busy":
            break
    return results


def run_scenario(
    live: Practices,
    rig: Rig,
    robot: RobotProfile,
    score: Song,
    scenario: Scenario,
    progress: Progress = lambda stage, fraction=None: None,
) -> dict:
    """Play ``score`` on the rig in ``scenario``'s way: its result, with every check."""
    start = time.monotonic()
    components = Components(scenario.name, progress)
    components.tell("repertoire", PASSED, "song read")
    components.tell("orchestrator", NOW, "planning")
    repaired, instruments = for_the_rig(score, robot)
    playable = repaired.song
    heard = BROWSER if scenario.pianist else None
    result = {"name": scenario.name, "title": scenario.title, "expect": scenario.expect}
    components.tell("conductor", NOW, "starting the practice")
    components.tell("link", NOW, f"connecting · {rig.link.split(':', 1)[0].upper()}")

    def started() -> Practice:
        return live.start(playable, rig, robot, instruments, scenario.mode, heard)

    try:
        practice = started()
    except Problem as exc:
        if exc.code != "PRACTICE_BUSY":
            raise
        return {**result, "verdict": "busy", "ok": False, "detail": exc.detail, "checks": []}
    progress(f"{scenario.name} · practice {practice.id}")
    until(lambda: bool(practice.gateways), practice)
    plan = planned_for(playable, instruments, practice)
    components.tell("orchestrator", PASSED, f"planned · {len(plan.messages)} msgs")
    run = Run(scenario, practice, plan, robot)
    _drive(run, live, components, started)
    return {**result, **_verdict(run, components), "seconds": round(time.monotonic() - start, 1)}


def planned_for(playable: Song, instruments: Instruments, practice: Practice) -> Plan:
    """What ``practice`` plays: ``playable`` on the keys of its rig's piano, as the rig is
    set up (as it is, where no rig answered)."""
    strip = practice.gateways[0].strip if practice.gateways else None
    fitted, playing, _ = on_the_keys(playable, instruments, strip)
    return build_plan(fitted, instruments=playing)


def _drive(
    run: Run, live: Practices, components: Components, start_again: Callable[[], Practice]
) -> None:
    """Play the scenario's part in the practice until it is over, while its components
    are watched: refused a second start (``start_again``, fault "busy"), the scripted
    pianist, a stop mid-song (fault "stop"); stopped if it outlasts SCENARIO_LIMIT_S."""
    scenario, practice = run.scenario, run.practice
    stop = threading.Event()
    watcher = threading.Thread(target=watch, args=(run, components, stop), daemon=True)
    watcher.start()
    try:
        if scenario.fault == "busy":
            try:
                start_again()
            except Problem as exc:
                run.refused = exc
        if scenario.pianist:
            play_piano(run)
        if scenario.fault == "stop":
            until(lambda: len(run.reports("strike")) >= STOP_AFTER_STRIKES, practice)
            live.stop(practice.id)
        until(lambda: practice.over, practice)
        if not practice.over:
            live.stop(practice.id)
            until(lambda: practice.over, practice)
    finally:
        stop.set()
        watcher.join()


def _verdict(run: Run, components: Components) -> dict:
    """How the scenario's practice went: passed or failed, and every check."""
    scenario, practice = run.scenario, run.practice
    ended = practice.state == scenario.ends
    if ended and practice.record:  # a practice played to its end is graded
        components.tell("teacher", NOW, "grading")
    checks = [
        check("ended", ended, practice.detail or practice.state),
        *(hardware_checks(run) if practice.gateways else []),
        *(scenario.outcome(run) if ended else []),  # what is left to check, if it ended so
    ]
    ok = all(c["ok"] for c in checks)
    return {
        "verdict": "passed" if ok else "failed",
        "ok": ok,
        "practice": practice.id,
        "detail": summary(practice.record) if practice.record else practice.detail,
        "checks": checks,
        "components": components.settle(checks),
    }
