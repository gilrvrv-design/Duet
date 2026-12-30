"""The system check: the deployed system, end to end, on the server's own rig (the System
check page, ``/v1/system-check``; ``tests/test_system_check.py`` runs the same scenarios
in CI, against a local Hub and rig).

Each scenario is a practice, started as the play page starts one (``Practices.start``
with the server's rig): the stored example song is checked and repaired for the rig,
planned, and conducted over the device protocol to the firmware's C++ core on simulated
hardware, which reports what its hardware does. Where the pianist is listened to, a
scripted pianist presses the keys through the page's input (``BROWSER``): each key
reaches the conductor as the page's WebSocket hands it over. Then what the hardware did
is compared with what the Hub planned and sent, in the firmware lab's terms
(``rig_sim.firmware.check``).

As a scenario goes, what each of the system's components (``studio.architecture``) is
doing is told as a progress stage, and each check, once in, settles the component it
tests (``CHECKED``): the page draws the system with them.

A rig takes one Hub at a time, so the scenarios run one after another; a practice someone
else is playing is never interrupted: the check says the rig is busy, and stops there.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from duet.conductor.practice import Practice
from duet.conductor.practices import BROWSER, Practices
from duet.conductor.rigs import Rig
from duet.conductor.stopping import Stopped
from duet.errors import Problem
from duet.instruments.lights import COLORS, StripLights, led_span
from duet.instruments.profile import KeyboardProfile, RobotProfile, keyboard_profile
from duet.music.song import Song
from duet.orchestrator.fitting import for_the_rig, on_the_keys
from duet.orchestrator.performers import Instruments, piano_under
from duet.orchestrator.plan import Plan, build_plan, human_onsets
from duet.progress import Progress
from duet.protocol import (
    TIMED,
    Home,
    LedFrameAt,
    Light,
    LightAt,
    Message,
    MoveAt,
    NoteAt,
    Stop,
    StrikeAt,
)
from duet.record import Mode
from duet.rig_sim.firmware import check
from duet.studio.architecture import COMPONENTS, LATE_US
from duet.teacher.grading import graded_record, summary

WRONG_FIX_MS = 300  # after a wrong key, the right one this much later
PRESS_SLACK_US = 50_000  # per note: a key pressed on time still costs the rig this wait
SCENARIO_LIMIT_S = 120  # no scenario takes longer: the song is a few bars
STOP_AFTER_STRIKES = 3  # the stop scenario stops the song after this many strikes
FOLLOW_US = 120_000  # sped up, the pianist's key and the bot's note due with it are this close
WATCH_S = 0.5  # how often what the components do is looked at, while a practice plays
RETELL_S = 1.0  # a component's new count is told at most this often (a new state at once)


@dataclass(frozen=True)
class Pianist:
    """A scripted pianist, who reads the song and counts in from the rig's count-in
    lights, as a person does, then presses each key ``offset_ms`` after its time
    (negative: early). ``wrong_at``: at that note (0 is the first), a neighbouring key
    first, the right one ``WRONG_FIX_MS`` later. ``stretch``: the pianist's own tempo,
    the time from each note to the next multiplied by these in turn (follow mode)."""

    offset_ms: int = 0
    wrong_at: int | None = None
    stretch: tuple[float, ...] = ()


@dataclass
class Run:
    """What one scenario's practice did, and what the Hub planned for it."""

    scenario: Scenario
    practice: Practice
    plan: Plan  # bar 1 at 0
    robot: RobotProfile
    presses: list[tuple[int, int, bool]] = field(default_factory=list)  # (Hub µs, pitch, right)
    refused: Problem | None = None  # the second practice's answer (the busy scenario)

    @property
    def sent(self) -> list[tuple[int, Message]]:
        """(when it was sent, the message as sent), on the rig's clock."""
        return self.practice.gateways[0].sent

    @property
    def keyboard(self) -> KeyboardProfile:
        """The piano, its keys and strip as the rig is set up."""
        return piano_under(self.practice.gateways[0].strip, keyboard_profile())

    def reports(self, *kinds: str) -> list[dict]:
        return [r for r in self.practice.rig if r["kind"] in kinds]

    def to_hub(self, device_us: int) -> int:
        return self.practice.gateways[0].sync.to_hub(device_us)

    @property
    def stopped_at(self) -> int | None:
        """When a stop reached the rig (its clock), if one was sent."""
        return next((t for t, m in self.sent if isinstance(m, Stop)), None)


Outcome = Callable[[Run], list[dict]]


@dataclass(frozen=True)
class Scenario:
    name: str
    title: str
    expect: str  # what should happen, in a line
    mode: Mode
    outcome: Outcome  # the checks of what the scenario is about (the hardware's are shared)
    pianist: Pianist | None = None
    ends: str = "done"  # the practice's state at the end
    fault: str | None = None  # "busy": a second practice is asked for; "stop": it is stopped


# The outcomes: checked once the practice ended as the scenario expects ----------------


def nobody_listened(run: Run) -> list[dict]:
    record = run.practice.record
    sent = sum(
        isinstance(m, StrikeAt | MoveAt | LightAt | LedFrameAt | NoteAt) for _, m in run.sent
    )
    return [
        check("nobody listened", not record.played, f"{len(record.played)} keys heard"),
        check("teacher", record.sent == sent, summary(record)),
    ]


def graded(result: str, extras: int = 0, wrong_at: int | None = None) -> Outcome:
    """The teacher grades every note ``result`` (hit, early, ...) but the one at
    ``wrong_at`` (a wrong key first: wrong), with ``extras`` extra notes besides."""

    def outcome(run: Run) -> list[dict]:
        record = run.practice.record
        report = graded_record(record)
        got = [g.result for g in report.grades]
        return [
            check(
                "teacher",
                got == _results(result, len(got), wrong_at) and len(report.extras) == extras,
                f"{', '.join(got)}; {len(report.extras)} extra; mean "
                f"{report.mean_offset_ms:+.0f} ms",
            )
        ]

    return outcome


def _results(result: str, count: int, wrong_at: int | None) -> list[str]:
    return ["wrong" if i == wrong_at else result for i in range(count)]


def waited(per_note_ms: int, notes: int | None = None) -> Outcome:
    """The rig waited ``per_note_ms`` for each of ``notes`` of the pianist's notes (all,
    by default), give or take the press slack, and sounded each of its notes due with a
    key only after the right key."""

    def outcome(run: Run) -> list[dict]:
        onsets = len(human_onsets(run.plan.planned))
        want = (onsets if notes is None else notes) * per_note_ms * 1000
        took = run.practice.record.waited_us
        before = [-a for a in _with_the_keys(run) if a is not None and a < -LATE_US]
        return [
            check(
                "waited",
                want - PRESS_SLACK_US <= took <= want + onsets * PRESS_SLACK_US,
                f"{took / 1000:.0f} ms; {want / 1000:.0f} ms meant",
            ),
            check(
                "waited for the right key",
                not before,
                ", ".join(f"a note {b / 1000:.0f} ms before its key" for b in before)
                or "each of the bot's notes due with a key after it",
            ),
        ]

    return outcome


def followed(run: Run) -> list[dict]:
    """The rig kept the pianist's tempo: once it had heard them speed up (a note sooner
    than written), the bot's note due with each next key sounded close to it (one already
    on its way when the key came cannot be called back); once they slowed down, the
    rig's tempo slowed too."""
    record = run.practice.record
    stretch = (1.0, *run.scenario.pianist.stretch)  # each note's interval from the last
    apart = _with_the_keys(run)
    faster = [
        abs(a)
        for i, a in enumerate(apart)
        if a is not None and stretch[i] < 1 and stretch[i - 1] < 1 and i > 1
    ]
    return [
        check(
            "kept up",
            bool(faster) and max(faster) <= FOLLOW_US,
            "notes " + ", ".join(f"{a / 1000:.0f}" for a in faster) + " ms from the keys",
        ),
        check(
            "slowed down",
            record.final_rate > 1,
            f"tempo at the end {100 / record.final_rate:.0f}% of written",
        ),
        check("teacher", summary(record).startswith("followed the pianist"), summary(record)),
    ]


def refused_second(run: Run) -> list[dict]:
    code = run.refused.code if run.refused else "accepted"
    return [check("second practice refused", code == "PRACTICE_BUSY", code)]


def went_quiet(run: Run) -> list[dict]:
    """Stopped mid-song, the rig did nothing more and put its lights out."""
    stop = run.stopped_at
    after = [r for r in run.reports("strike", "move", "led") if r["t_us"] > stop + LATE_US]
    after = [r for r in after if r["kind"] != "led" or any(r["rgb"])]
    cleared = any(r["t_us"] >= stop - LATE_US for r in run.reports("clear"))
    struck = len(run.reports("strike"))
    bots = sum(n.performer == "bot" for n in run.plan.planned)
    return [
        check("stopped mid-song", 0 < struck < bots, f"{struck} of {bots} notes struck"),
        check("went quiet", not after, f"{len(after)} things done after the stop"),
        check("strip dark", cleared, "cleared at the stop" if cleared else "left lit"),
    ]


def both(*outcomes: Outcome) -> Outcome:
    return lambda run: [c for o in outcomes for c in o(run)]


def _with_the_keys(run: Run) -> list[int | None]:
    """For each of the pianist's notes, how long after its right key the bot's note due
    with it sounded (Hub µs; None: no bot note is due with it)."""
    latency = round(run.robot.striker.latency_ms * 1000)
    sounds = [run.to_hub(r["t_us"]) + latency for r in run.reports("strike")]
    bot = sorted(n.t_us for n in run.plan.planned if n.performer == "bot")
    keys = [t for t, _, right in run.presses if right]
    return [
        sounds[bot.index(t)] - key if t in bot and bot.index(t) < len(sounds) else None
        for (t, _), key in zip(human_onsets(run.plan.planned), keys, strict=False)
    ]


SCENARIOS: tuple[Scenario, ...] = (
    Scenario(
        "listen",
        "Listen",
        "The rig plays both parts in time; nobody is listened to.",
        "play",
        nobody_listened,
    ),
    Scenario(
        "wait-on-time",
        "Wait: on time",
        "Each key on its beat: the rig hardly waits, every note a hit.",
        "wait",
        both(graded("hit"), waited(0)),
        Pianist(),
    ),
    Scenario(
        "wait-early",
        "Wait: early",
        "Each key 150 ms early: still heard, the rig does not wait, graded early.",
        "wait",
        both(graded("early"), waited(0)),
        Pianist(offset_ms=-150),
    ),
    Scenario(
        "wait-late",
        "Wait: late",
        "Each key 400 ms late: the rig waits for every note, then carries on.",
        "wait",
        both(graded("hit"), waited(400)),
        Pianist(offset_ms=400),
    ),
    Scenario(
        "wait-wrong-note",
        "Wait: a wrong note",
        "A wrong key at the second note, then the right one: the rig waits for the right one;"
        " the note is graded wrong.",
        "wait",
        both(graded("hit", wrong_at=1), waited(WRONG_FIX_MS, notes=1)),
        Pianist(wrong_at=1),
    ),
    Scenario(
        "follow",
        "Follow",
        "The pianist speeds up, then slows down: the rig follows the tempo.",
        "follow",
        followed,
        Pianist(stretch=(0.92, 0.92, 1.1)),
    ),
    Scenario(
        "busy",
        "Fault: rig busy",
        "A second practice while one plays: refused with PRACTICE_BUSY; the first plays on.",
        "play",
        both(refused_second, nobody_listened),
        fault="busy",
    ),
    Scenario(
        "stop",
        "Fault: stopped mid-song",
        "Stopped after three notes: the rig goes quiet, the practice ends stopped.",
        "play",
        went_quiet,
        ends="stopped",
        fault="stop",
    ),
)

# The ones CI runs (tests/test_system_check.py), in a minute or so: each kind of thing the
# check looks at once. The page runs them all.
QUICK = ("listen", "wait-wrong-note", "follow", "stop")

# The system's components in a scenario ---------------------------------------------------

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
# reads the checks this module makes).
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


def _watch(run: Run, components: Components, stop: threading.Event) -> None:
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


# Running ------------------------------------------------------------------------------


def scenarios_named(names: Sequence[str] | None) -> list[Scenario]:
    """The scenarios by name, in their own order (all of them for None)."""
    if names is None:
        return list(SCENARIOS)
    known = {s.name for s in SCENARIOS}
    unknown = [n for n in names if n not in known]
    if unknown:
        raise Problem(
            "LIVE_INVALID", f"no scenario {', '.join(unknown)}: one of {', '.join(known)}"
        )
    return [s for s in SCENARIOS if s.name in names]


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
    _until(lambda: bool(practice.gateways), practice)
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
    watcher = threading.Thread(target=_watch, args=(run, components, stop), daemon=True)
    watcher.start()
    try:
        if scenario.fault == "busy":
            try:
                start_again()
            except Problem as exc:
                run.refused = exc
        if scenario.pianist:
            _play_piano(run)
        if scenario.fault == "stop":
            _until(lambda: len(run.reports("strike")) >= STOP_AFTER_STRIKES, practice)
            live.stop(practice.id)
        _until(lambda: practice.over, practice)
        if not practice.over:
            live.stop(practice.id)
            _until(lambda: practice.over, practice)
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


def _until(done: Callable[[], bool], practice: Practice) -> None:
    deadline = time.monotonic() + SCENARIO_LIMIT_S
    while not done() and not practice.over and time.monotonic() < deadline:
        time.sleep(0.01)


# The scripted pianist ------------------------------------------------------------------


def _play_piano(run: Run) -> None:
    """Count in from the rig's lights, then press each key at its time, as the page's
    WebSocket hands a person's keys to the conductor (``Practice.browser``)."""
    practice, pianist, mode = run.practice, run.scenario.pianist, run.scenario.mode
    count_in = next(m.t_us for m in run.plan.messages if isinstance(m, LightAt))
    flash = None

    def counting() -> bool:
        nonlocal flash
        flash = next(
            (r for r in run.reports("led") if tuple(r["rgb"]) == COLORS[Light.COUNT_IN]), None
        )
        return flash is not None

    _until(counting, practice)
    if flash is None:
        return
    bar_one = run.to_hub(flash["t_us"]) - count_in
    delay, previous = 0, None
    for i, (t, keys) in enumerate(human_onsets(run.plan.planned)):
        if mode == "follow":
            when = (
                bar_one + t
                if previous is None
                else previous[1]
                + round((t - previous[0]) * pianist.stretch[min(i - 1, len(pianist.stretch) - 1)])
            )
            previous, cue = (t, when), when
        else:
            cue = bar_one + t + delay
            when = cue + pianist.offset_ms * 1000
        try:
            if i == pianist.wrong_at:
                _press(run, [min(keys) + 1], cue, right=False)
                when = cue + WRONG_FIX_MS * 1000
            _press(run, keys, when, right=True)
        except Stopped:
            return
        if mode == "wait":
            delay += max(0, when - cue)


def _press(run: Run, keys: list[int], at_us: int, right: bool) -> None:
    run.practice.clock.sleep_until(at_us)
    if run.practice.over:
        raise Stopped
    for key in keys:
        run.practice.browser.press(key, 80)
        run.presses.append((run.practice.clock.now_us(), key, right))


# What the hardware did, against what the Hub planned and sent ----------------------------


def hardware_checks(run: Run) -> list[dict]:
    """The rig's hardware reports against the plan (the bottles, the lit keys) and against
    the commands the Hub sent (each done at its time: a command that arrived after its
    time, at once), up to a stop; and the rig's own word (faults, refusals)."""
    gateway = run.practice.gateways[0]
    end = run.stopped_at
    sent = due(run.sent, end)
    strikes = run.reports("strike")
    struck, planned = struck_and_planned(run, strikes, end)
    homed = any(r["steps"] == 0 for r in run.reports("position"))
    told = any(isinstance(m, Home) for _, m in run.sent)
    return [
        check("connected", True, f"{gateway.hello.board} · protocol {gateway.hello.protocol}"),
        check("homing", told and homed, "home found" if homed else "never homed"),
        check(
            "bottles struck", struck == planned, f"{len(struck)} strikes; planned {len(planned)}"
        ),
        _same("strike times", sent, StrikeAt, strikes, lambda m: (), lambda r: ()),
        _same(
            "carriage",
            sent,
            MoveAt,
            [r for r in run.reports("move") if r["to"] >= 0],  # homing drives past the end
            lambda m: m.target_steps,
            lambda r: r["to"],
        ),
        _same(
            "LED frames",
            as_frames(sent, run.keyboard),
            LedFrameAt,
            run.reports("led"),
            lambda m: (m.first, m.count, tuple(m.rgb)),
            lambda r: (r["first"], r["count"], tuple(r["rgb"])),
        ),
        _lights_over_the_keys(run, end),
        _same(
            "MIDI out",
            sent,
            NoteAt,
            [r for r in run.reports("midi") if r["bytes"][0] & 0xE0 == 0x80],  # notes on, off
            lambda m: (m.pitch, m.vel > 0),
            lambda r: (r["bytes"][1], r["bytes"][0] & 0xF0 == 0x90 and r["bytes"][2] > 0),
        ),
        check("faults", not gateway.faults, ", ".join(f.code for f in gateway.faults) or "none"),
        _accepted(gateway),
    ]


def due(sent: list[tuple[int, Message]], end: int | None) -> list[tuple[int, Message]]:
    """The timed commands ``sent``, each with when it was due on the rig's clock (when it
    arrived, if that was after its time), in that order, up to a stop at ``end``."""
    timed = [(max(m.t_us, at), m) for at, m in sent if isinstance(m, TIMED)]
    return [(t, m) for t, m in sorted(timed, key=lambda s: s[0]) if end is None or t < end]


def as_frames(
    sent: list[tuple[int, Message]], keyboard: KeyboardProfile
) -> list[tuple[int, Message]]:
    """What was ``sent``, its lights as the LED frames that show them on the strip over
    ``keyboard`` (as the gateway sent them already, to older firmware)."""
    strip = StripLights(keyboard)
    frames = [(t, strip.frame(m) if isinstance(m, LightAt) else m) for t, m in sent]
    return [(t, frame) for t, frame in frames if frame is not None]


def struck_and_planned(
    run: Run, strikes: list[dict], end: int | None
) -> tuple[list[int | None], list[int]]:
    """The bottles the rig struck (``strikes``, its reports; None: no bottle where it
    struck), and the bot's notes as planned, in time; after a stop at ``end``, as many as
    it struck."""
    bottle_at = {b.steps: b.midi for b in run.robot.notes}
    struck = [bottle_at.get(r["position"]) for r in strikes]
    planned = [n.pitch for n in sorted(run.plan.planned, key=lambda n: n.t_us)
               if n.performer == "bot"]  # fmt: skip
    return struck, planned if end is None else planned[: len(struck)]


def _lights_over_the_keys(run: Run, end: int | None) -> dict:
    keys = [n.pitch for n in run.plan.planned if n.performer == "human"]
    if end is not None:  # stopped: not every key had its time
        return check("lights over the keys", True, "–")
    lit = unlit(run, keys)
    return check(
        "lights over the keys",
        not lit,
        f"{len(keys) - len(lit)} of {len(keys)} of the pianist's keys lit",
    )


def unlit(run: Run, keys: list[int]) -> list[int]:
    """The ``keys`` on the strip whose LEDs the rig never lit to play now (a key past the
    strip's end is played unlit)."""
    lit = {
        (r["first"], r["count"])
        for r in run.reports("led")
        if tuple(r["rgb"]) == COLORS[Light.PLAY]
    }
    spans = [led_span(k, run.keyboard) for k in keys]  # None: past the strip
    return [k for k, span in zip(keys, spans, strict=True) if span and span not in lit]


def _accepted(gateway) -> dict:
    errors = gateway.errors
    return check(
        "accepted",
        not errors,
        f"{len(errors)} refused: {errors[0]}" if errors else "every command",
    )


def _same(what, sent, kind, reports, key_sent, key_report) -> dict:
    """The rig did the commands of ``kind`` it was sent (``key_*``: what must agree), each
    within LATE_US of when it was due."""
    due = [(t, key_sent(m)) for t, m in sent if isinstance(m, kind)]
    done = [(r["t_us"], key_report(r)) for r in reports]
    if [k for _, k in due] != [k for _, k in done]:
        return check(what, False, f"{len(done)} done; sent {len(due)}")
    worst = max((abs(a - b) for (a, _), (b, _) in zip(due, done, strict=True)), default=0)
    return check(
        what, worst <= LATE_US, f"{len(done)} of {len(due)}, at most {worst / 1000:.1f} ms off"
    )
