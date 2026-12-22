"""The firmware lab's parts that need no sandbox (duet.rig_sim.firmware_lab, its route
in duet.studio.api.routes.firmware), pinned: a performance played on the core's command
line, run here as the checkout's own code; and what an upload asks the lab to try.
test_firmware_lab builds and runs them in the sandbox."""

import hashlib
import json

import pytest

from duet.rig_sim import firmware, firmware_lab
from duet.rig_sim.firmware import FirmwareFailed
from duet.rig_sim.firmware_lab import LabReport, Trial, _performance
from pinned import pinned, plain


@pytest.fixture
def unsandboxed(monkeypatch):
    """The lab's replays run as the checkout's own code: the core is the checkout's."""
    real = firmware.replay

    def replay(rig, start_steps, cli, inputs, midi, sandboxed):
        return real(rig, start_steps, cli, inputs, midi)

    monkeypatch.setattr(firmware_lab, "replay", replay)


def reported(report: LabReport) -> dict:
    """The report, but for how long each step took; its views by a digest (rig-views
    pins views whole)."""
    summary = report.summary()
    for step in summary["steps"]:
        step.pop("seconds")
    views = json.dumps(plain(report.views), sort_keys=True).encode()
    return {**summary, "views": len(report.views), "digest": hashlib.sha256(views).hexdigest()}


def test_the_lab_s_performances_are_as_pinned(unsandboxed, firmware_cli, monkeypatch):
    performed = {}
    report = LabReport()
    _performance(report, firmware_cli, Trial(mode="wait", carriage=8000), False, "core", None)
    performed["with the Hub, waiting"] = reported(report)
    report = LabReport(against="HEAD")
    for source in ("stored", "rig"):  # several trials: each named after its way
        trial = Trial(source=source, carriage=8000)
        _performance(report, firmware_cli, trial, True, "core", firmware_cli)
    performed["without the Hub, against HEAD"] = reported(report)

    def fails(*args):
        raise FirmwareFailed("the replay stopped (exit status 1):\nboom")

    monkeypatch.setattr(firmware_lab, "replay", fails)
    report = LabReport()
    _performance(report, firmware_cli, Trial(), True, "core", None)
    performed["the core fails"] = reported(report)
    now, then = pinned("lab-performances", performed)
    assert now == then
