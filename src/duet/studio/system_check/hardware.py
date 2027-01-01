"""What the hardware did, against what the Hub planned and sent."""

from __future__ import annotations

from duet.instruments.lights import COLORS, StripLights, led_span
from duet.instruments.profile import KeyboardProfile
from duet.protocol import (
    TIMED,
    Home,
    LedFrameAt,
    Light,
    LightAt,
    Message,
    NoteAt,
    ReadyAt,
    RingAt,
)
from duet.rig_sim.firmware import check
from duet.studio.architecture import LATE_US
from duet.studio.system_check.run import Run


def hardware_checks(run: Run) -> list[dict]:
    """The rig's hardware reports against the plan (the bottles, the lit keys) and against
    the commands the Hub sent (each done at its time: a command that arrived after its
    time, at once), up to a stop; and the rig's own word (faults, refusals)."""
    gateway = run.practice.gateways[0]
    end = run.stopped_at
    sent = due(run.sent, end, round(run.robot.striker.latency_ms * 1000))
    strikes = run.reports("strike")
    bottle_at = {b.steps: b.midi for b in run.robot.notes}
    struck, planned = struck_and_planned(run, strikes, end)
    homed = any(r["steps"] == 0 for r in run.reports("position"))
    told = any(isinstance(m, Home) for _, m in run.sent)
    return [
        check("connected", True, f"{gateway.hello.board} · protocol {gateway.hello.protocol}"),
        check("homing", told and homed, "home found" if homed else "never homed"),
        check(
            "bottles struck", struck == planned, f"{len(struck)} strikes; planned {len(planned)}"
        ),
        _same("strike times", sent, RingAt, strikes, lambda m: (), lambda r: ()),
        _same(
            "carriage",
            _to_another_bottle(sent),
            ReadyAt,
            [r for r in run.reports("move") if r["to"] >= 0],  # homing drives past the end
            lambda m: m.pitch,
            lambda r: bottle_at.get(r["to"]),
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


def due(
    sent: list[tuple[int, Message]], end: int | None, latency_us: int
) -> list[tuple[int, Message]]:
    """The timed commands ``sent``, each with when the rig was to act on it, by its clock (when
    it arrived, if that was after its time), in that order, up to a stop at ``end``. A bottle
    is struck ``latency_us`` before it sounds."""
    timed = [
        (max(m.t_us - (latency_us if isinstance(m, RingAt) else 0), at), m)
        for at, m in sent
        if isinstance(m, TIMED)
    ]
    return [(t, m) for t, m in sorted(timed, key=lambda s: s[0]) if end is None or t < end]


def _to_another_bottle(sent: list[tuple[int, Message]]) -> list[tuple[int, Message]]:
    """Each word to leave ``sent`` that has the carriage move: not to where it is."""
    readies = [(t, m) for t, m in sent if isinstance(m, ReadyAt)]
    before = [None, *(m.pitch for _, m in readies)]
    return [(t, m) for (t, m), at in zip(readies, before, strict=False) if m.pitch != at]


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
