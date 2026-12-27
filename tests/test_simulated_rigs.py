"""A simulated rig for each practice (duet.rig_sim.program, SimulatedRigs): people play at the
same time on one server, none stopping another, up to a limit."""

import os
import subprocess
import threading
import time
from contextlib import contextmanager, nullcontext

import pytest
from fastapi.testclient import TestClient

import native_device
from duet.conductor.practice import Practice
from duet.conductor.practices import KEPT_ENDED, Practices
from duet.conductor.recording import Take
from duet.conductor.rigs import SimulatedRigs
from duet.errors import Problem
from duet.instruments.profile import robot_profile
from duet.rig_sim.program import simulated_rig
from duet.studio.api.app import create_app, simulated_rigs
from duet.studio.api.codecs import new_store
from helpers import ROOT, eventually
from test_live_api import rain, two_notes, until_over


def rigs_running() -> int:
    """This process's simulated rigs."""
    found = subprocess.run(
        ["pgrep", "-P", str(os.getpid()), "-f", "start-steps"], capture_output=True, text=True
    )
    return len(found.stdout.split())


@pytest.fixture
def client(monkeypatch):
    native_device.build()
    monkeypatch.setenv("DUET_RIGS", "2")
    app = create_app(
        store=new_store(), examples_dir=ROOT / "examples", live_inputs={}, read_only=False,
        rig=simulated_rigs(native_device.BINARY),
    )  # fmt: skip
    with TestClient(app) as client:
        yield client


def play(client, song: str, **asked):
    return client.post("/v1/live", json={"song_id": song, "mode": "play", **asked})


def test_two_people_play_at_once_and_neither_stops_the_other(client):
    song = two_notes(client)
    first = play(client, song, take_over=True)  # as the Play page's Start asks
    second = play(client, song, take_over=True)
    assert (first.status_code, second.status_code) == (201, 201)
    assert first.json()["link"] == second.json()["link"] == "simulated"
    ended = [until_over(client, p.json()["id"]) for p in (first, second)]
    assert [p["state"] for p in ended] == ["done", "done"], ended
    assert eventually(lambda: rigs_running() == 0, 10)  # each stopped with its practice


def test_past_the_most_at_once_the_next_is_told_to_wait(client):
    song = rain(client)
    playing = [play(client, song).json()["id"] for _ in range(2)]
    refused = play(client, song, take_over=True)
    assert refused.status_code == 409 and refused.json()["code"] == "PRACTICE_BUSY"
    assert refused.json()["detail"].startswith("2 people play here now")
    client.post(f"/v1/live/{playing[0]}/stop")
    assert until_over(client, playing[0])["state"] == "stopped"
    assert client.get(f"/v1/live/{playing[1]}").json()["state"] in ("connecting", "playing")
    again = play(client, song)
    assert again.status_code == 201
    for practice in (playing[1], again.json()["id"]):
        client.post(f"/v1/live/{practice}/stop")
        assert until_over(client, practice)["state"] == "stopped"


def test_each_hears_only_its_own_page(client):
    """Two people wait for their pianist: the key one page presses is not the other's."""
    song = two_notes(client)
    ids = [play(client, song, mode="wait", input="Browser").json()["id"] for _ in range(2)]
    state = lambda i: client.get(f"/v1/live/{i}").json()["state"]  # noqa: E731
    with (
        client.websocket_connect(f"/v1/live/{ids[0]}/stream") as page,
        client.websocket_connect(f"/v1/live/{ids[1]}/stream"),
    ):

        def pressed_until_done() -> bool:
            page.send_json({"press": 60})
            return state(ids[0]) == "done"

        assert eventually(pressed_until_done, 30, every_s=0.3)
        assert state(ids[1]) == "playing"  # it still waits: no key was pressed on its page
        client.post(f"/v1/live/{ids[1]}/stop")
        assert until_over(client, ids[1])["state"] == "stopped"


def test_a_practice_no_page_ever_follows_gives_its_rig_back(client):
    """A page closed before its stream opened: nobody will press the keys it waits for."""
    client.app.state.ctx.followers.first_s = 1.0
    song = two_notes(client)
    ids = [play(client, song, mode="wait", input="Browser").json()["id"] for _ in range(2)]
    assert [until_over(client, i)["state"] for i in ids] == ["stopped", "stopped"]


def test_the_next_practice_waits_for_one_told_to_stop_to_give_its_rig_back():
    """A page's own last practice, still closing its rig, does not make the site full for
    it; and never are more rigs open than the most at once."""
    practices, open_now, most = Practices({}), [], []

    @contextmanager
    def started():
        open_now.append(1)
        most.append(len(open_now))
        try:
            yield "tcp://rig:1"
        finally:
            time.sleep(0.3)  # as it closes
            open_now.pop()

    rig, robot = SimulatedRigs(started, at_once=1), robot_profile()
    first, following = (Practice(name, name, "play", rig) for name in ("first", "next"))
    practices._begin(
        first, robot, lambda _: first.clock.sleep_until(first.clock.now_us() + 60_000_000)
    )
    with pytest.raises(Problem, match="the most at once"):
        practices._begin(following, robot, lambda _: None)
    first.stop()
    practices._begin(following, robot, lambda _: None)
    assert eventually(lambda: following.over, 5)
    assert (first.state, following.state, max(most)) == ("stopped", "done", 1)


def test_only_the_latest_practices_that_ended_are_kept():
    """Each holds its whole log: a server open for weeks must not keep them all. One that
    plays is kept, however many ended since."""
    practices, robot, hold = Practices({}), robot_profile(), threading.Event()
    rig = SimulatedRigs(lambda: nullcontext("tcp://rig:1"), at_once=2)

    def begin(name, work=lambda _: None):
        return practices._begin(Practice(name, name, "play", rig), robot, work)

    playing = begin("playing", lambda _: hold.wait(60))
    for n in range(KEPT_ENDED + 5):
        begin(str(n))
        practices._threads[str(n)].join(5)
    begin("last")
    practices._threads["last"].join(5)
    assert set(practices._all) == {"playing", "last", *map(str, range(6, KEPT_ENDED + 5))}
    assert set(practices._threads) == set(practices._all) and not playing.over
    hold.set()  # begun first and ended last: kept
    practices._threads["playing"].join(5)
    assert "playing" in practices._all


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_practices_that_failed_inside_are_forgotten_too():
    practices, robot = Practices({}), robot_profile()
    rig = SimulatedRigs(lambda: nullcontext("tcp://rig:1"), at_once=1)
    for n in range(KEPT_ENDED + 5):
        failing = practices._begin(Practice(str(n), "", "play", rig), robot, lambda _: 1 / 0)
        practices._threads[failing.id].join(5)
        assert failing.state == "failed"
    assert len(practices._all) == KEPT_ENDED


def test_the_last_recording_is_kept_however_many_practices_end_after_it():
    practices, robot = Practices({}), robot_profile()
    rig = SimulatedRigs(lambda: nullcontext("tcp://rig:1"), at_once=1)
    recorded = Practice("recorded", "Recording keys", None, rig, take=Take(False, robot.id))
    recorded.take.tape = object()  # its sound
    for practice in [recorded, *(Practice(str(n), "", "play", rig) for n in range(KEPT_ENDED + 5))]:
        practices._begin(practice, robot, lambda _: None)
        practices._threads[practice.id].join(5)
    assert "recorded" in practices._all and len(practices._all) == KEPT_ENDED + 1


def test_the_site_says_its_simulated_rig_answers_and_keeps_none_running(client):
    rig = client.get("/v1/deployed").json()["rig"]
    assert rig["answers"] and rig["simulated"] and rig["link"] == "simulated"
    assert rigs_running() == 0
    song = play(client, rain(client)).json()["id"]
    assert client.get("/v1/deployed").json()["rig"]["answers"]  # while someone plays, too
    client.post(f"/v1/live/{song}/stop")
    assert until_over(client, song)["state"] == "stopped"


def test_a_check_plays_while_someone_does_on_one_rig_of_its_own(client):
    """The check after a deploy is stopped by nobody, and its second practice on its own
    rig is still refused (its scenario "busy")."""
    playing = play(client, rain(client)).json()["id"]
    job = client.post("/v1/system-checks", json={"scenarios": ["busy"]}).json()
    client.post(f"/v1/live/{playing}/stop")
    view = lambda: client.get(job["links"]["self"]).json()  # noqa: E731
    assert eventually(lambda: view()["state"] in ("succeeded", "failed"), 60, every_s=0.2)
    assert view()["result"]["passed"] == 1, view()


def test_a_rig_that_stops_by_itself_fails_only_its_practice(client):
    song = play(client, rain(client)).json()["id"]
    assert eventually(lambda: client.get(f"/v1/live/{song}").json()["state"] == "playing", 10)
    subprocess.run(["pkill", "-9", "-P", str(os.getpid()), "-f", "start-steps"], check=True)
    ended = until_over(client, song)
    assert ended["state"] == "failed" and ended["detail"].startswith("the simulated rig")
    assert client.get("/v1/health").status_code == 200


def test_a_simulated_rig_is_gone_once_it_is_closed():
    native_device.build()
    with simulated_rig(native_device.BINARY) as link:
        assert link.startswith("tcp://127.0.0.1:") and rigs_running() == 1
    assert rigs_running() == 0
