"""The server stops itself when nobody uses it (duet.studio.api.idle,
DUET_IDLE_STOP_S): never while a request, a WebSocket, a job or a practice is open."""

import threading

from duet.studio.api.codecs import new_store
from duet.studio.api.idle import Activity, IdleStop
from duet.studio.jobs import JobRunner
from helpers import eventually


class Clock:
    now = 0.0

    def __call__(self) -> float:
        return self.now


def idle(busy=False, after_s=60.0):
    clock = Clock()
    activity = Activity(clock)
    return clock, activity, IdleStop(activity, lambda: busy, after_s, stop=lambda: None)


def test_due_only_after_the_quiet_time():
    clock, _, stop = idle()
    clock.now = 59
    assert not stop.due()
    clock.now = 60
    assert stop.due()


def test_an_open_request_or_websocket_keeps_it_up_however_long():
    clock, activity, stop = idle()
    activity.begin()
    clock.now = 3600
    assert not stop.due()
    activity.end()  # the quiet time starts when it ends
    clock.now = 3600 + 59
    assert not stop.due()
    clock.now = 3600 + 60
    assert stop.due()


def test_background_work_keeps_it_up():
    clock, _, stop = idle(busy=True)
    clock.now = 3600
    assert not stop.due()


def test_a_job_is_busy_until_it_ends():
    jobs = JobRunner(new_store())
    release = threading.Event()
    jobs.submit("test", lambda progress: release.wait(5) and {})
    assert jobs.busy
    release.set()
    assert eventually(lambda: not jobs.busy, 5)
    jobs.shutdown()


def test_the_server_calls_stop_once_quiet(monkeypatch):
    from fastapi.testclient import TestClient

    from duet.studio.api.app import create_app

    monkeypatch.setenv("DUET_IDLE_STOP_S", "0.2")
    stopped = threading.Event()
    app = create_app(store=new_store(), live_inputs={}, idle_stop=stopped.set)
    with TestClient(app) as client:
        assert client.get("/v1/health").status_code == 200
        assert stopped.wait(5)


def test_the_status_bar_s_poll_does_not_keep_it_up(monkeypatch):
    """An open page's status bar asks GET /v1/deployed, and each board linked to the page,
    every few seconds by itself: the server stops all the same."""
    from fastapi.testclient import TestClient

    from duet.studio.api.app import create_app

    monkeypatch.setenv("DUET_IDLE_STOP_S", "0.2")
    stopped = threading.Event()
    app = create_app(store=new_store(), live_inputs={}, idle_stop=stopped.set)
    with TestClient(app) as client:
        board = {"link": "tcp://127.0.0.1:9"}

        def polled() -> bool:
            asked = client.get("/v1/deployed"), client.post("/v1/live/board", json=board)
            return all(r.is_success for r in asked)

        assert eventually(lambda: polled() and stopped.is_set(), 5)
