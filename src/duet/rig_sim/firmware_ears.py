"""A recording of the Record step's script (duet.listener.recording) heard by the rig's own
ears: the firmware's duet_hearing, in its command line tool (``duet_core_cli --hear``,
``make -C firmware build/duet_core_cli``), fed the sound in blocks as the conformance tests
feed it, told of each bottle as the rig is (its strike, ahead of its sound by the
striker's latency) and of each step's keys as wait mode waits for them. The tool hears at
the rig's microphone's rate, which a recording from the rig is at."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from duet.instruments.profile import robot_profile
from duet.listener.hearing_check import Heard, Report
from duet.listener.recording import Recording
from duet.rig_sim import sandbox
from duet.rig_sim.firmware import REPLAY_LIMITS, FirmwareFailed


def firmware_heard(cli: str | Path, recording: Recording) -> Heard:
    """What the rig's ears heard in ``recording``: the notes they named, and each step's
    keys they heard waited for (the first time each, in its window). When they said so is
    not known."""
    robot = robot_profile(recording.robot)
    latency_us = round(robot.striker.latency_ms * 1000)
    positions = robot.instrument.bot.positions
    strikes = [
        (round(b.at_s * 1e6) - latency_us, {"strike_steps": positions[robot.bottle_index(b.pitch)]})
        for b in recording.bottles
    ]
    expects = [
        (round(p.from_s * 1e6), {"expect": sorted(p.pitches), "since_us": round(p.from_s * 1e6)})
        for p in recording.played
    ]
    events = sorted(strikes + expects, key=lambda e: e[0])
    stdin = "\n".join(json.dumps({"at_us": at, **e}) for at, e in events).encode()
    with tempfile.TemporaryDirectory(prefix="duet-hear-") as scratch:
        raw = Path(scratch) / "heard.raw"
        raw.write_bytes(recording.sound.astype("<i2").tobytes())
        try:
            done = sandbox.run_trusted([str(cli), "--hear", str(raw)], REPLAY_LIMITS, stdin=stdin)
        except sandbox.Stopped as exc:
            raise FirmwareFailed(f"{Path(cli).name}: {exc}") from None
    if done.status != 0:
        raise FirmwareFailed(f"the rig's ears stopped (exit status {done.status}):\n{done.err}")
    return _heard(recording, [json.loads(line) for line in done.out.splitlines()])


def _heard(recording: Recording, lines: list[dict]) -> Heard:
    heard = Heard(waited={i: {} for i in range(len(recording.played))})
    for line in lines:
        report = Report(line["t_us"] / 1e6, line["pitch"])
        if not line["expected"]:
            heard.named.append(report)
            continue
        for i, step in enumerate(recording.played):
            if line["pitch"] in step.pitches and step.from_s <= report.t_s < step.to_s:
                heard.waited[i].setdefault(line["pitch"], report)
    return heard
