"""The system check (duet.studio.system_check), as the page runs it: the Hub's server and
the firmware as a PC program, each scenario a practice on that rig, through the API. CI
runs the module's quick ones (QUICK); the page runs them all."""

import re
import time
from datetime import UTC, datetime

import httpx
import pytest

import native_device
from duet import __version__
from duet.protocol import PROTOCOL
from duet.studio import release
from duet.studio.api.context import ServerRig
from duet.studio.system_check import QUICK, SCENARIOS
from test_web_servers import LibraryServer


@pytest.fixture(scope="module")
def hub():
    rig = native_device.start()
    server = LibraryServer(rig=ServerRig(rig.serial_url, "bottles-v1"))
    yield server.url
    server.stop()
    rig.stop()


def run(hub: str, *names: str) -> dict:
    job = httpx.post(f"{hub}/v1/system-checks", json={"scenarios": list(names)})
    assert job.status_code == 202, job.text
    while (state := httpx.get(f"{hub}/v1/jobs/{job.json()['id']}").json())["state"] not in (
        "succeeded",
        "failed",
    ):
        time.sleep(0.2)
    assert state["state"] == "succeeded", state
    return state["result"]


def test_the_quick_scenarios_are_scenarios():
    assert set(QUICK) <= {s.name for s in SCENARIOS}


@pytest.mark.timeout(150)
@pytest.mark.parametrize("name", QUICK)
def test_each_scenario_passes_on_the_rig(hub, name):
    checked = run(hub, name)
    result = checked["results"][0]
    failed = [f"{c['what']}: {c['detail']}" for c in result["checks"] if not c["ok"]]
    assert result["verdict"] == "passed", failed
    assert {"ended", "bottles struck", "strike times", "LED frames", "faults", "accepted"} <= {
        c["what"] for c in result["checks"]
    }
    listed = httpx.get(f"{hub}/v1/system-checks").json()[0]  # the newest first, kept
    assert listed["id"] == checked["id"] and listed["passed"] == 1
    assert httpx.get(f"{hub}/v1/system-checks/{checked['id']}").json() == checked


def test_what_is_deployed(hub):
    """What every page's status bar shows, and the system check."""
    deployed = httpx.get(f"{hub}/v1/deployed").json()
    assert deployed["rig"]["answers"] is True and deployed["protocol"] == PROTOCOL
    assert deployed["version"] == __version__ and deployed["commit"] == release.commit()
    assert re.fullmatch(r"[0-9a-f]{40}", deployed["commit"])  # this checkout's
    assert deployed["built"] is None  # not an image
    assert datetime.fromisoformat(deployed["started"]) <= datetime.now(UTC)
    plan = httpx.get(f"{hub}/v1/system-check/scenarios").json()
    assert [s["name"] for s in plan["scenarios"]] == [s.name for s in SCENARIOS]
    assert plan["song"] and plan["chain"]


def test_a_person_playing_is_not_interrupted(hub):
    rig = httpx.get(f"{hub}/v1/live/rig").json()
    song = httpx.get(f"{hub}/v1/songs").json()[0]["id"]
    body = {"song_id": song, "link": rig["link"], "profile": rig["profile"], "mode": "play"}
    playing = httpx.post(f"{hub}/v1/live", json=body).json()
    try:
        refused = httpx.post(f"{hub}/v1/system-checks", json={})
        assert refused.status_code == 409 and refused.json()["code"] == "PRACTICE_BUSY"
        busy = httpx.get(f"{hub}/v1/deployed").json()["rig"]
        assert busy["answers"] is None and busy["detail"].startswith("busy")
        assert httpx.get(f"{hub}/v1/live/{playing['id']}").json()["state"] != "stopped"
    finally:
        httpx.post(f"{hub}/v1/live/{playing['id']}/stop")
    assert httpx.post(f"{hub}/v1/system-checks", json={"scenarios": ["nope"]}).status_code == 422
