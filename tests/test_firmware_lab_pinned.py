"""The firmware lab's parts that need no sandbox (duet.rig_sim.firmware_lab, its route
in duet.studio.api.routes.firmware), pinned: a performance played on the core's command
line, run here as the checkout's own code; and what an upload asks the lab to try.
test_firmware_lab builds and runs them in the sandbox."""

import pytest
from fastapi.testclient import TestClient

from duet.rig_sim import firmware, firmware_lab
from duet.rig_sim.firmware import FirmwareFailed
from duet.rig_sim.firmware_lab import LabReport, Trial, _performance
from duet.studio.api import create_app
from duet.studio.api.codecs import new_store
from duet.studio.api.context import AppContext
from duet.studio.api.routes import firmware as firmware_routes
from duet.studio.jobs import Busy
from helpers import ROOT
from pinned import digest, pinned


@pytest.fixture
def unsandboxed(monkeypatch):
    """The lab's replays run as the checkout's own code: the core is the checkout's."""
    real = firmware.replay

    def replay(rig, start_steps, cli, inputs, midi, sandboxed):
        return real(rig, start_steps, cli, inputs, midi)

    monkeypatch.setattr(firmware_lab, "replay", replay)


def reported(report: LabReport) -> dict:
    """The report, but for how long each step took; each view by what it shows and a
    digest of the rest (rig-views pins views whole)."""
    summary = report.summary()
    for step in summary["steps"]:
        step.pop("seconds")
    return {**summary, "views": [shown(v) for v in report.views]}


def shown(view: dict) -> dict:
    """What a view is of: its run, the run it is compared with, what was struck and when
    it ends; and a digest of all of it."""
    reference = view["reference"] and view["reference"]["name"]
    kept = ("title", "rig_name", "source", "mode", "end_us")
    return {
        **{k: view[k] for k in kept},
        "reference": reference,
        "strikes": len(view["strikes"]),
        "digest": digest(view),
    }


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

    def fails(*args, **kwargs):
        raise FirmwareFailed("the replay stopped (exit status 1):\nboom")

    monkeypatch.setattr(firmware_lab, "replay", fails)
    report = LabReport()
    _performance(report, firmware_cli, Trial(), True, "core", None)
    performed["the core fails"] = reported(report)
    now, then = pinned("lab-performances", performed)
    assert now == then


# What an upload asks the lab: each form a page or a person might send, answered, and
# (when it is taken) the files and trials the lab's job is given.
CORE_FILE = ("files", ("duet_json.cpp", b"// a change\n", "text/x-c"))
FORMS = {
    "nothing chosen": ({}, []),
    "a file": ({}, [CORE_FILE]),
    "a form with no file chosen": ({}, [("files", ("", b"", "application/octet-stream"))]),
    "an example": ({"example": "faster-homing"}, []),
    "an example that is not one": ({"example": "faster"}, []),
    "a file and an example": ({"example": "faster-homing"}, [CORE_FILE]),
    "a file not the core's": ({}, [("files", ("main.cpp", b"int main(){}", "text/x-c"))]),
    "too many files": ({}, [CORE_FILE] * 33),
    "a song, waiting, from afar": (
        {"song_id": "Sunrise", "mode": "wait", "carriage": "8000"},
        [CORE_FILE],
    ),
    "stored, waiting": ({"source": "stored", "mode": "wait"}, []),
    "every way, waiting": ({"compare": "true", "mode": "wait", "source": "rig"}, []),
    "the carriage past the rail": ({"carriage": "2000000"}, []),
}


def lab_client(enabled: bool) -> TestClient:
    app = create_app(store=new_store(), examples_dir=ROOT / "examples", firmware_lab=enabled)
    return TestClient(app)


def asked(trials: list[Trial]) -> list[dict]:
    return [
        {
            "song": t.song and t.song.meta.title,
            "source": t.source,
            "mode": t.mode,
            "carriage": t.carriage,
            "robot": t.robot.id,
        }
        for t in trials
    ]


@pytest.fixture
def lab_now(monkeypatch):
    """A server started with the lab has it on, whether or not this machine can sandbox;
    its job is run at once and gives what it was given; ``busy`` (a list) made true,
    another upload is running."""
    busy = []
    off = firmware_routes._why_off
    monkeypatch.setattr(
        firmware_routes, "_why_off", lambda ctx: None if ctx.firmware_lab else off(ctx)
    )

    def run(ctx, files, trials, progress):
        return {"files": {n: d.decode() for n, d in files.items()}, "trials": asked(trials)}

    def run_or_submit(ctx, kind, work, background, **submit):
        if busy:
            raise Busy(kind)
        return {"kind": kind, "background": background, **submit, "result": work(None)}

    monkeypatch.setattr(firmware_routes, "_run", run)
    monkeypatch.setattr(AppContext, "run_or_submit", run_or_submit)
    return busy


def test_what_an_upload_asks_the_lab_is_as_pinned(lab_now):
    client = lab_client(enabled=True)
    songs = {s["title"]: s["id"] for s in client.get("/v1/songs").json()}
    answered = {}
    for name, (form, files) in FORMS.items():
        form = {k: songs.get(v, v) if k == "song_id" else v for k, v in form.items()}
        answer = client.post("/v1/firmware-tests", data=form, files=files or None)
        answered[name] = [answer.status_code, answer.json()]
    lab_now.append(True)
    answer = client.post("/v1/firmware-tests", data={})
    answered["while another runs"] = [answer.status_code, answer.json()]
    answer = lab_client(enabled=False).post("/v1/firmware-tests", data={})
    answered["the lab off"] = [answer.status_code, answer.json()]
    now, then = pinned("firmware-test-requests", answered)
    assert now == then
