import time

import pytest

from duet.errors import Problem
from duet.repertoire.storage import NotFound
from duet.studio import jobs
from duet.studio.api.codecs import new_store
from duet.studio.jobs import JobRunner, job_view


@pytest.fixture
def runner():
    runner = JobRunner(new_store())
    yield runner
    runner.shutdown()


def test_job_reports_progress_and_result(runner):
    def work(progress):
        progress("step one", 0.25)
        progress("step two", None)
        return {"answer": 42}

    job = runner.wait(runner.submit("test", work).id)
    view = job_view(job)
    assert view["state"] == "succeeded" and view["result"] == {"answer": 42}
    assert [e["stage"] for e in job.meta["events"]] == [
        "queued",
        "started",
        "step one",
        "step two",
        "done",
    ]
    assert view["progress"] == 1.0


def test_a_job_kept_by_nobody_is_followed_as_any(runner):
    passing = runner.wait(runner.submit("test", lambda progress: {"answer": 42}, kept=False).id)
    assert job_view(passing)["result"] == {"answer": 42}
    assert runner.store.list("job") == []  # not in the store


def test_a_job_kept_by_nobody_is_forgotten_on_time_with_no_other_job_after_it(monkeypatch):
    monkeypatch.setattr(jobs, "FORGET_S", 0.3)
    runner = JobRunner(new_store())
    ids = []
    for _ in range(2):  # the second ends while the first waits to be forgotten
        ids.append(runner.wait(runner.submit("test", lambda progress: {}, kept=False).id).id)
        time.sleep(0.1)
    stored = runner.wait(runner.submit("test", lambda progress: {}).id)
    time.sleep(0.5)
    for job_id in ids:
        with pytest.raises(NotFound):
            runner.get(job_id)
    assert runner.get(stored.id)
    runner.shutdown()


def test_job_failures_are_recorded(runner, capsys):
    def coded(progress):
        raise Problem("AUDIO_INVALID", "no good")

    def crash(progress):
        raise ValueError("boom")

    assert job_view(runner.wait(runner.submit("t", coded).id))["error"] == {
        "code": "AUDIO_INVALID",
        "detail": "no good",
    }
    error = job_view(runner.wait(runner.submit("t", crash).id))["error"]
    assert error == {"code": "INTERNAL", "detail": "ValueError: boom"}


def test_compose_and_transcribe_report_stages(tmp_path):
    import soundfile

    from duet.songwriter.compose import compose
    from helpers import GOOD, REQUEST, ScriptedComposer, hearing, synth

    stages = []
    compose(REQUEST, ScriptedComposer(GOOD), progress=lambda s, f=None: stages.append(s))
    assert stages == ["drafting", "checking", "ready"]

    stages.clear()
    soundfile.write(tmp_path / "one.wav", synth([(72, 0, 0.4)]), 22050)
    hearing([(72, 0, 0.4)]).transcribe(tmp_path / "one.wav", lambda s, f=None: stages.append(s))
    assert stages == ["decoding", "loading", "listening", "transcribing", "ready"]


def test_a_job_a_stopped_server_left_running_fails_when_the_next_starts(tmp_path):
    """The machine stopped mid-job: nothing runs it any more, so it must not stay
    "running" (and hold the lab, which runs one job at a time) for ever."""
    store = new_store(str(tmp_path / "duet.db"))
    left = store.add("job", {"type": "lab"}, type="lab", state="running", events=[])
    done = store.add("job", {"type": "lab"}, type="lab", state="succeeded", events=[])
    runner = JobRunner(store)
    try:
        assert job_view(store.get("job", left.id))["error"]["code"] == "JOB_INTERRUPTED"
        assert store.get("job", done.id).meta["state"] == "succeeded"
        assert not runner.busy
    finally:
        runner.shutdown()


def test_a_file_added_does_not_wait_for_songs_being_written():
    import threading

    from duet.studio.jobs import MAX_OPEN, Lane

    release, runner = threading.Event(), JobRunner(new_store(), workers=1)
    try:
        for _ in range(MAX_OPEN):
            runner.submit("composition", lambda progress: release.wait(20) and {})
        added = runner.submit("arrangement", lambda progress: {}, kept=False, lane=Lane.QUICK)
        assert runner.wait(added.id, 5).meta["state"] == "succeeded"
    finally:
        release.set()
        runner.shutdown()


def test_jobs_past_the_cap_are_refused_until_one_ends():
    import threading

    from duet.studio.jobs import MAX_OPEN

    release = threading.Event()
    runner = JobRunner(new_store(), workers=1)
    try:
        held = [
            runner.submit("t", lambda progress: release.wait(5) and {}) for _ in range(MAX_OPEN)
        ]
        with pytest.raises(Problem) as refused:
            runner.submit("t", lambda progress: {})
        assert refused.value.code == "JOBS_BUSY"
        release.set()
        for job in held:
            runner.wait(job.id)
        assert runner.wait(runner.submit("t", lambda progress: {}).id).meta["state"] == "succeeded"
    finally:
        release.set()
        runner.shutdown()
