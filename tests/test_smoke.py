"""tools/smoke.py: the check a deploy job runs on the site it deployed."""

import http.client
import sys

import httpx
import pytest

import native_device
from duet.conductor.rigs import LinkedRig
from duet.studio.api.context import ServerRig
from helpers import ROOT
from test_web_servers import LibraryServer

sys.path.insert(0, str(ROOT / "tools"))
import smoke  # noqa: E402

# The tests marked timing play a scenario, whose checks judge the rig's timing to the
# millisecond: on a busy processor a strike or a light comes late, and "0 of 1 passed".


@pytest.fixture(scope="module")
def site():
    rig = native_device.start()
    server = LibraryServer(rig=ServerRig(LinkedRig(rig.serial_url), "bottles-virtual"))
    yield server.url
    server.stop()
    rig.stop()


@pytest.mark.timing
def test_a_site_running_the_commit_passes(site, capsys):
    commit = httpx.get(f"{site}/v1/deployed").json()["commit"]
    assert smoke.main(site, commit) == 0
    assert capsys.readouterr().out == "deployed: ok\ncheck: ok\n"


def test_a_site_running_another_commit_fails_before_the_check(site, capsys, monkeypatch):
    monkeypatch.setattr(smoke, "WAIT_S", 0)
    assert smoke.main(site, "not-this-one") == 1
    assert capsys.readouterr().out.startswith("deployed: runs ")


def test_a_site_still_starting_is_asked_again(site, monkeypatch):
    """A deploy job asks as soon as the deploy ends; the new machine answers seconds later."""
    commit = httpx.get(f"{site}/v1/deployed").json()["commit"]
    answers = [TimeoutError("The read operation timed out"), {"commit": "the-old-one"}]
    real = smoke.ask

    def ask(url):
        answer = answers.pop(0) if answers else real(url)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(smoke, "ask", ask)
    monkeypatch.setattr(smoke, "AGAIN_S", 0)
    assert smoke.deployed(site, commit) == ""


def test_a_site_that_never_answers_fails(monkeypatch):
    monkeypatch.setattr(smoke, "WAIT_S", 0)
    assert smoke.deployed("http://127.0.0.1:9", "any").startswith("does not answer")


@pytest.mark.timing
def test_a_check_cut_off_by_the_switch_over_is_started_again(site, monkeypatch):
    """Right after a deploy, the first request of the check can lose its connection."""
    real, cut = smoke.ask, []

    def ask(url, body=None):
        if body is not None and not cut:
            cut.append(url)
            raise OSError("EOF occurred in violation of protocol")
        return real(url, body)

    monkeypatch.setattr(smoke, "ask", ask)
    monkeypatch.setattr(smoke, "AGAIN_S", 0)
    assert smoke.checked(site) == "" and cut


@pytest.mark.timing
def test_a_poll_cut_off_asks_the_same_job_again(site, monkeypatch):
    """A drop after the check started does not start a second one (it would find the
    rig busy), and a reply cut while it is read counts as a drop."""
    real, posts, cut = smoke.ask, [], []

    def ask(url, body=None):
        if body is not None:
            posts.append(url)
        elif "/v1/jobs/" in url and not cut:
            cut.append(url)
            raise http.client.IncompleteRead(b"")
        return real(url, body)

    monkeypatch.setattr(smoke, "ask", ask)
    monkeypatch.setattr(smoke, "AGAIN_S", 0)
    assert smoke.checked(site) == "" and cut and len(posts) == 1


@pytest.mark.timing
def test_a_restart_during_the_check_is_said(site, monkeypatch):
    """A second deploy (Fly's own, from GitHub) replaces the machine while the check
    plays: the rig stops under it, and the next server answers the job as failed."""
    real, posted = smoke.ask, []

    def ask(url, body=None):
        answer = real(url, body)
        if body is not None:
            posted.append(url)
        elif url.endswith("/v1/deployed") and posted:
            answer = {**answer, "started": "a moment later"}
        return answer

    monkeypatch.setattr(smoke, "ask", ask)
    assert smoke.checked(site).startswith("the site restarted during the check")


def test_a_scenario_not_passed_says_why():
    found = {"verdict": "busy", "detail": "a practice is running", "checks": []}
    played = {
        "verdict": "failed",
        "detail": "3 of 4 hit",
        "checks": [
            {"what": "ended", "ok": True, "detail": "ended"},
            {"what": "bottles", "ok": False, "detail": "1 late"},
        ],
    }
    assert smoke.failure(found) == "busy: a practice is running"
    assert smoke.failure(played) == "failed: bottles (1 late)"
