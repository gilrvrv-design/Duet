"""The system's components in a scenario: what each is doing, and how its checks settle it."""

from __future__ import annotations

import threading
import time

from duet.progress import Progress
from duet.studio.architecture import COMPONENTS
from duet.studio.system_check.run import Run

WATCH_S = 0.5  # how often what the components do is looked at, while a practice plays
RETELL_S = 1.0  # a component's new count is told at most this often (a new state at once)


# What each component does in a scenario: the page says it until the component's turn.
IN_A_SCENARIO = {
    "repertoire": "the stored example song",
    "orchestrator": "checks, repairs and plans it for the rig",
    "conductor": "plays, waits and follows, in real time",
    "listener": "the page's keys, from a scripted pianist",
    "link": "the device protocol, with clock sync",
    "rig": "the firmware's C++ core, on simulated hardware",
    "teacher": "grades at the end",
}

# The component each check tests: a failed check fails it. Every check has one (a test
# reads the checks the package makes).
CHECKED = {
    "ended": "conductor",
    "waited": "conductor",
    "waited for the right key": "conductor",
    "kept up": "conductor",
    "slowed down": "conductor",
    "second practice refused": "conductor",
    "stopped mid-song": "conductor",
    "nobody listened": "listener",
    "connected": "link",
    "homing": "rig",
    "bottles struck": "rig",
    "strike times": "rig",
    "carriage": "rig",
    "LED frames": "rig",
    "lights over the keys": "rig",
    "MIDI out": "rig",
    "faults": "rig",
    "accepted": "rig",
    "went quiet": "rig",
    "strip dark": "rig",
    "teacher": "teacher",
}

WAITING, NOW, PASSED, FAILED = "waiting", "now", "passed", "failed"  # a component's states
CONDUCTING = {  # what the Conductor does while the song plays, by mode
    "play": "plays both parts in time",
    "wait": "waiting for the pianist",
    "follow": "following the pianist's tempo",
}


def stage(scenario: str, component: str, state: str, detail: str) -> str:
    """A component's state as a progress stage: ``scenario · component=state · detail``."""
    return f"{scenario} · {component}={state} · {detail}"


class Components:
    """What each component is doing in a scenario, told (``progress``) as it changes: a
    new state at once, a new detail in the same state (a count) at most every RETELL_S."""

    def __init__(self, scenario: str, progress: Progress) -> None:
        self.scenario, self.progress = scenario, progress
        self.states: dict[str, tuple[str, str]] = {}
        self._told_at: dict[str, float] = {}
        self._lock = threading.Lock()  # told by the scenario and by its watcher

    def tell(self, key: str, state: str, detail: str, at_once: bool = False) -> None:
        with self._lock:
            was, now = self.states.get(key), time.monotonic()
            if was == (state, detail) or (
                not at_once and was and was[0] == state and now - self._told_at[key] < RETELL_S
            ):
                return
            self.states[key], self._told_at[key] = (state, detail), now
            self.progress(stage(self.scenario, key, state, detail))

    def settle(self, checks: list[dict]) -> dict[str, dict]:
        """Each component once the checks are in, told: failed with its first failed
        check, passed with what its checks found; one with no check stays passed if it
        did its part (the Repertoire), else it had none in this scenario."""
        settled = {}
        for c in COMPONENTS:
            mine = [k for k in checks if CHECKED[k["what"]] == c.key]
            failed = next((k for k in mine if not k["ok"]), None)
            if failed:
                state, detail = FAILED, f"{failed['what']}: {failed['detail']}"
            elif mine:
                one = len(mine) == 1
                state, detail = PASSED, mine[0]["detail"] if one else f"{len(mine)} checks passed"
            elif self.states.get(c.key, (WAITING,))[0] == PASSED:
                state, detail = self.states[c.key]
            else:
                state, detail = WAITING, "not in this scenario"
            self.tell(c.key, state, detail, at_once=True)
            settled[c.key] = {"state": state, "detail": detail}
        return settled


def watch(run: Run, components: Components, stop: threading.Event) -> None:
    """While the practice plays, every WATCH_S: the link, the rig, the pianist and the
    Conductor."""
    scenario, practice = run.scenario, run.practice
    while not stop.wait(WATCH_S):
        if not practice.gateways:
            continue
        components.tell("link", PASSED, f"connected · {_many(len(run.sent), 'message')} sent")
        did = practice.rig  # read once a look: the log grows as the song plays
        homed = any(r["kind"] == "position" and r["steps"] == 0 for r in did)
        struck = _many(sum(r["kind"] == "strike" for r in did), "strike")
        components.tell("rig", NOW, f"playing · {struck}" if homed else "homing")
        if scenario.pianist:
            heard = len(run.presses)
            components.tell(
                "listener", NOW, f"{_many(heard, 'key')} heard" if heard else "count-in"
            )
        doing = CONDUCTING[scenario.mode] if homed else "the rig homes first"
        stopped = run.stopped_at is not None
        components.tell("conductor", NOW, "stopped mid-song" if stopped else doing)


def _many(n: int, thing: str) -> str:
    return f"{n} {thing}{'' if n == 1 else 's'}"
