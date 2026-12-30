"""The scenarios, and what each expects: its outcome, checked once the practice ended."""

from __future__ import annotations

from collections.abc import Sequence

from duet.errors import Problem
from duet.orchestrator.plan import human_onsets
from duet.protocol import (
    LedFrameAt,
    LightAt,
    MoveAt,
    NoteAt,
    StrikeAt,
)
from duet.rig_sim.firmware import check
from duet.studio.architecture import LATE_US
from duet.studio.system_check.pianist import WRONG_FIX_MS
from duet.studio.system_check.run import Outcome, Pianist, Run, Scenario
from duet.teacher.grading import graded_record, summary

PRESS_SLACK_US = 50_000  # per note: a key pressed on time still costs the rig this wait
FOLLOW_US = 120_000  # sped up, the pianist's key and the bot's note due with it are this close


def nobody_listened(run: Run) -> list[dict]:
    record = run.practice.record
    sent = sum(
        isinstance(m, StrikeAt | MoveAt | LightAt | LedFrameAt | NoteAt) for _, m in run.sent
    )
    return [
        check("nobody listened", not record.played, f"{len(record.played)} keys heard"),
        check("teacher", record.sent == sent + run.practice.gateways[0].unlit, summary(record)),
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
