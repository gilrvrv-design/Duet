"""A performance replayed on the firmware's own core: the C++ the ESP32 runs
(firmware/lib/duet_core), on its simulated hardware, fed every message the Hub sent at the
moment it arrived (``SimulatedRig.wire``).

The core runs in the firmware's command line tool, ``duet_core_cli --replay``, built from
the firmware's sources (``make -C firmware build/duet_core_cli``). What it reports is read
back into the same records the Hub's simulated rig keeps, so the animated view and the
sound can be made from either, and the two compared (``differences``).
"""

from __future__ import annotations

import json
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from duet.instruments.kinematics import travel_time_s
from duet.instruments.profile import RobotProfile
from duet.protocol import MIDI_OUT, RIG_CHANNELS, RIG_LEDS, Message, NoteAt
from duet.rig_sim import sandbox
from duet.rig_sim.rig import (
    Homing,
    LedFrame,
    Move,
    RigRecords,
    SimFault,
    SimulatedRig,
    Sound,
    Strike,
)
from duet.rig_sim.sandbox import MB, Limits, View

NOTE_ON, NOTE_OFF = 0x90, 0x80
TICK_US = 50  # the core's loop runs every 50 µs (duet_core_cli)


@dataclass
class FirmwareRun:
    """What the firmware core did with a performance: the records ``SimulatedRig`` keeps,
    and where its simulated carriage was every 10 ms."""

    profile: RobotProfile
    wire: list[tuple[int, Message]]
    strikes: list[Strike] = field(default_factory=list)
    sounds: list[Sound] = field(default_factory=list)
    struck: list[tuple[Strike, Sound | None]] = field(default_factory=list)  # None: no bottle
    led_frames: list[LedFrame] = field(default_factory=list)
    notes: list[NoteAt] = field(default_factory=list)
    faults: list[SimFault] = field(default_factory=list)
    homings: list[Homing] = field(default_factory=list)
    moves: list[Move] = field(default_factory=list)
    samples: tuple[np.ndarray, np.ndarray] = (np.zeros(0), np.zeros(0))  # (t_us, steps)
    late: int = 0  # commands it ran later than their time
    refused: list[str] = field(default_factory=list)  # why, for each command it refused

    def carriage_at(self, t_us) -> np.ndarray:
        times, steps = self.samples
        return np.interp(np.asarray(t_us, dtype=float), times, steps)


class FirmwareFailed(Exception):
    """The firmware's program stopped with an error (a sanitizer's report, say) or ran
    out of time; the message is what it printed."""


def contained(
    command: list[str], *, view: View, limits: Limits, stdin: bytes = b""
) -> tuple[int, str, str]:
    """Run ``command`` in the sandbox (``sandbox.run_sandboxed``: code nobody vouched
    for, as the firmware lab builds and runs), seeing ``view``, within ``limits``. Its
    exit status, standard output and error; ``FirmwareFailed`` if it was stopped or
    cannot be sandboxed here."""
    try:
        result = sandbox.run_sandboxed(command, view, limits, stdin=stdin)
    except (sandbox.Stopped, sandbox.Unavailable) as exc:
        raise FirmwareFailed(f"{Path(command[0]).name}: {exc}") from None
    return result.status, result.out, result.err


# The core's command line tool replaying a performance: built with AddressSanitizer (no
# limit on its address space: its allocator's instead); it prints a line per event.
REPLAY_LIMITS = Limits(wall_s=120, cpu_s=120, address_space_bytes=None, output_bytes=64 * MB)


def replay(
    rig: SimulatedRig,
    start_steps: int,
    cli: str | Path,
    inputs: list[tuple[int, str]] | None = None,
    midi: bytes | None = None,
    sandboxed: bool = False,
) -> FirmwareRun:
    """What ``rig`` played, played again on the firmware core, whose carriage stands at
    ``start_steps`` before it is homed: by default the messages ``rig`` received, at the
    moments they arrived; or ``inputs`` (``(t_us, "<json>")``, ``(t_us, "press")`` for
    the play button), with ``midi`` for the rig's own planner (``play.Played``).
    ``sandboxed``: ``cli`` was built from code nobody vouched for (the firmware lab);
    else it is the checkout's own."""
    lines = inputs if inputs is not None else [(t, m.to_json()) for t, m in rig.wire]
    stdin = "".join(f"{t} {text}\n" for t, text in lines).encode()
    with tempfile.TemporaryDirectory(prefix="duet-replay-") as scratch:
        song = Path(scratch) / "song.mid"
        if midi is not None:
            song.write_bytes(midi)
        if sandboxed:
            Path(scratch).chmod(0o755)  # for the sandbox's user, which is not this one
            read = {"/in/duet_core_cli": Path(cli)} | ({"/in/song.mid": song} if midi else {})
            command = ["/in/duet_core_cli", "--replay", str(start_steps)]
            command += ["/in/song.mid"] if midi is not None else []
            status, out, err = contained(
                command, view=View(read=read), limits=REPLAY_LIMITS, stdin=stdin
            )
        else:
            command = [str(cli), "--replay", str(start_steps)]
            command += [str(song)] if midi is not None else []
            try:
                done = sandbox.run_trusted(command, REPLAY_LIMITS, stdin=stdin)
            except sandbox.Stopped as exc:
                raise FirmwareFailed(f"{Path(cli).name}: {exc}") from None
            status, out, err = done.status, done.out, done.err
    if status != 0:
        raise FirmwareFailed(f"the replay stopped (exit status {status}):\n{err or out}")
    return _read(rig, [json.loads(line) for line in out.splitlines()])


def _read(rig: SimulatedRig, events: list[dict]) -> FirmwareRun:
    run = FirmwareRun(rig.profile, rig.wire)
    by = {kind: [e for e in events if e["event"] == kind] for kind in {e["event"] for e in events}}
    samples = by.get("carriage", [])
    run.samples = (
        np.array([e["t_us"] for e in samples], dtype=float),
        np.array([e["steps"] for e in samples], dtype=float),
    )
    releases = [e["t_us"] for e in by.get("release", [])]
    bottle_at = {b.steps: b.midi for b in rig.profile.notes}
    latency = round(rig.profile.striker.latency_ms * 1000)
    for e in by.get("strike", []):
        let_go = min((t for t in releases if t >= e["t_us"]), default=e["t_us"])
        strike = Strike(e["t_us"], let_go - e["t_us"])
        pitch = bottle_at.get(e["position"])
        sound = None if pitch is None else Sound(e["t_us"] + latency, pitch)
        run.strikes.append(strike)
        run.sounds += [sound] if sound else []
        run.struck.append((strike, sound))
    frames = [
        LedFrame(e["t_us"], e["first"], e["count"], tuple(e["rgb"])) for e in by.get("led", [])
    ]
    frames += [LedFrame(e["t_us"], 0, RIG_LEDS, (0, 0, 0)) for e in by.get("clear", [])]
    run.led_frames = sorted(frames, key=lambda f: f.t_us)  # stable: as the core showed them
    run.notes = [_note(e) for e in by.get("midi", []) if e["status"] & 0xE0 == NOTE_OFF]
    run.faults = [
        SimFault(e["t_us"], e["message"]["code"], e["message"]["detail"])
        for e in by.get("fault", [])
    ]
    run.homings = _homings(rig, run, by)
    run.moves = _moves(rig.profile, by.get("move", []))
    run.late = by["stats"][0]["late"]
    run.refused = [e["message"]["status"].removeprefix("error: ") for e in by.get("refused", [])]
    run.refused += [
        f"the rig's planner: {e['answer'].get('error', e['answer'])}"
        for e in by.get("planned", [])
        if e["status"] >= 300
    ]
    return run


def _note(e: dict) -> NoteAt:
    vel = e["data2"] if e["status"] & 0xF0 == NOTE_ON else 0
    return NoteAt(e["t_us"], e["status"] & 0x0F, e["data1"], vel, ch=RIG_CHANNELS[MIDI_OUT])


def _homings(rig: SimulatedRig, run: FirmwareRun, by: dict) -> list[Homing]:
    """Each homing the performance started (a home message, or the play button), and when
    the core reported the carriage homed (or gave up)."""
    homed = [e["t_us"] for e in by.get("homed", [])]
    gave_up = [f["t_us"] for f in by.get("fault", []) if f["message"]["code"] == "HOMING_TIMEOUT"]
    homings = []
    for t in (h.start_us for h in rig.homings):
        found = min((h for h in homed if h >= t), default=None)
        end = found if found is not None else min((g for g in gave_up if g >= t), default=t)
        homings.append(Homing(t, end, round(float(run.carriage_at(t))), found is not None))
    return homings


def _moves(profile: RobotProfile, moves: list[dict]) -> list[Move]:
    """The carriage's moves to a target on the rail (homing drives past the end, to find
    the sensor: that is a homing, not a move)."""
    kin = profile.kinematics
    out = []
    for m in moves:
        if m["to"] < 0 or m["to"] == m["from"]:
            continue
        distance_mm = abs(m["to"] - m["from"]) / kin.steps_per_mm
        travel = travel_time_s(distance_mm, kin.v_max_mm_s, kin.a_max_mm_s2)
        out.append(Move(m["t_us"], m["t_us"] + round(travel * 1e6), m["from"], m["to"]))
    return out


def differences(model: RigRecords, firmware: FirmwareRun, name: str = "the model") -> list[dict]:
    """Where a firmware core's run of a performance differs from ``model``'s (``name``):
    the Hub's simulated rig, or another firmware's run, such as the code before a change.
    One line per thing compared, ``ok`` or not, with what was found."""
    return [
        _bottles_struck(model, firmware, name),
        _strike_times(model, firmware),
        _solenoid_pulses(model, firmware),
        _led_frames(model, firmware, name),
        _homing(model, firmware),
        _carriage(model, firmware),
        check(
            "faults",
            [f.code for f in firmware.faults] == [f.code for f in model.faults],
            ", ".join(f.code for f in firmware.faults) or "none",
        ),
        check("on time", firmware.late == 0, f"{firmware.late} commands late"),
        _accepted(firmware),
    ]


def _struck(rig: RigRecords) -> list[tuple[int, int | None]]:
    """Each strike's time, and the bottle it sounded (None: none)."""
    return [(s.t_us, getattr(sound, "pitch", None)) for s, sound in rig.struck]


def _bottles_struck(model: RigRecords, firmware: FirmwareRun, name: str) -> dict:
    strikes, hub = _struck(firmware), _struck(model)
    return check(
        "bottles struck",
        [p for _, p in strikes] == [p for _, p in hub],
        f"{len(strikes)} strikes; {name} {len(hub)}",
    )


def _strike_times(model: RigRecords, firmware: FirmwareRun) -> dict:
    strikes, hub = _struck(firmware), _struck(model)
    same = len(strikes) == len(hub)
    return check(
        "strike times",
        same and _worst(strikes, hub) <= 2 * TICK_US,
        f"at most {_worst(strikes, hub)} µs apart" if same else "–",
    )


def _solenoid_pulses(model: RigRecords, firmware: FirmwareRun) -> dict:
    pairs = zip(firmware.strikes, model.strikes, strict=False)
    gap = max((abs(a.pulse_us - b.pulse_us) for a, b in pairs), default=0)
    return check(
        "solenoid pulses",
        len(firmware.strikes) == len(model.strikes) and gap <= 2 * TICK_US,
        f"at most {gap} µs apart",
    )


def _led_frames(model: RigRecords, firmware: FirmwareRun, name: str) -> dict:
    frames = [(f.first, f.count, f.rgb) for f in firmware.led_frames]
    hub_frames = [(f.first, f.count, f.rgb) for f in model.led_frames]
    return check(
        "LED frames", frames == hub_frames, f"{len(frames)} frames; {name} {len(hub_frames)}"
    )


def _homing(model: RigRecords, firmware: FirmwareRun) -> dict:
    apart = _worst(_ends(firmware), _ends(model))
    return check(
        "homing",
        [h.found for h in firmware.homings] == [h.found for h in model.homings]
        and apart <= 2 * TICK_US,
        f"home found {apart} µs apart",
    )


def _carriage(model: RigRecords, firmware: FirmwareRun) -> dict:
    apart = carriage_apart(model, firmware)
    ok = apart <= carriage_tolerance(model.profile)
    return check("carriage", ok, f"at most {apart:.0f} steps apart")


def carriage_apart(model: RigRecords, firmware: FirmwareRun) -> float:
    """The most steps ``model``'s carriage was from the core's, at each moment the core
    said where its carriage was."""
    times, steps = firmware.samples
    return np.max(np.abs(model.carriage_at(times) - steps), initial=0)


def carriage_tolerance(profile: RobotProfile) -> float:
    """How many steps two runs' carriages may be apart and still agree: a tick at speed
    each for when the core started (a stored plan's clock starts at the tick it sees
    home) and when it was sampled, and a step for rounding."""
    kin = profile.kinematics
    return 2 * kin.v_max_mm_s * kin.steps_per_mm * TICK_US / 1e6 + 1


def _accepted(firmware: FirmwareRun) -> dict:
    refused = firmware.refused
    return check(
        "accepted",
        not refused,
        f"{len(refused)} refused: {', '.join(sorted(set(refused)))}"
        if refused
        else "every command",
    )


def _ends(rig) -> list[tuple[int, None]]:
    return [(h.end_us, None) for h in rig.homings]


def _worst(a: list[tuple[int, object]], b: list[tuple[int, object]]) -> int:
    return max((abs(x[0] - y[0]) for x, y in zip(a, b, strict=False)), default=0)


def check(what: str, ok: bool, detail: str) -> dict:
    """One thing compared: what, whether it agrees, and what was found (the lab's and the
    system check's line)."""
    return {"what": what, "ok": bool(ok), "detail": detail}
