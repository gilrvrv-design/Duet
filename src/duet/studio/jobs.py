"""Background jobs for long tasks: composition, transcription and variations (spec §6.2).

A job is a store entry of kind "job". Its meta holds the state, the progress events
and, at the end, the result or the error. Anyone can follow a job by reading the store,
so the same mechanism works with one process or many.
"""

from __future__ import annotations

import threading
import time
import traceback
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from enum import StrEnum
from typing import Any

from duet.errors import Problem
from duet.progress import Progress
from duet.repertoire.storage import Entry, Store
from duet.rig_sim import sandbox


class JobState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


TERMINAL = frozenset({JobState.SUCCEEDED, JobState.FAILED})


Work = Callable[[Progress], dict]
LIMIT_S = 3600  # a job's time, from when it was asked for, unless it says otherwise
MAX_OPEN = 8  # jobs queued or running at once; more are refused (JOBS_BUSY)


class Busy(Exception):
    """A job of a type that runs alone is queued or running already."""


class JobRunner:
    """Jobs, each ended by its time limit at the latest: failed (JOB_TIMEOUT), and the
    processes it started (through ``sandbox``) killed. So the runner is never busy for
    ever, whatever a job does.

    A runner runs its store's jobs: one that starts ends those a stopped server left
    unfinished, failed (JOB_INTERRUPTED), as nothing runs them any more."""

    def __init__(self, store: Store, workers: int = 2) -> None:
        self.store = store
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="duet-job")
        self._lock = threading.RLock()
        self._open: dict[str, str] = {}  # unfinished jobs: id -> type
        for job in store.list("job"):
            if job.meta["state"] not in TERMINAL:
                self._open[job.id] = job.meta["type"]
                self._fail(job.id, "JOB_INTERRUPTED", "the server stopped before it ended")

    def submit(
        self, job_type: str, work: Work, *, limit_s: float = LIMIT_S, alone: bool = False
    ) -> Entry:
        """Start ``work(progress) -> result dict`` in the background; returns the job record.
        It fails if it has not ended ``limit_s`` after this. ``alone``: raises ``Busy`` if a
        job of ``job_type`` is queued or running already; and JOBS_BUSY if MAX_OPEN are."""
        with self._lock:
            if alone and job_type in self._open.values():
                raise Busy(job_type)
            if len(self._open) >= MAX_OPEN:
                raise Problem("JOBS_BUSY", f"{MAX_OPEN} jobs are queued or running: try later")
            record = self.store.add(
                "job", {"type": job_type}, type=job_type, state=JobState.QUEUED, events=[]
            )
            self._open[record.id] = job_type
        self._add_event(record.id, "queued", 0.0)
        processes = sandbox.Processes()
        timer = threading.Timer(limit_s, self._expire, (record.id, limit_s, processes))
        timer.daemon = True
        timer.start()
        self._pool.submit(self._run, record.id, work, processes, timer)
        return self.store.get("job", record.id)

    def _record(
        self, job_id: str, stage: str, fraction: float | None, end: bool = False, **fields: Any
    ) -> bool:
        """An event of a job still open (and, with ``end``, its last: whoever ends the job
        first records how). False, and nothing recorded, if the job had ended."""
        with self._lock:
            if job_id not in self._open:
                return False
            if end:
                del self._open[job_id]
            self._add_event(job_id, stage, fraction, **fields)
            return True

    def _fail(self, job_id: str, code: str, detail: str) -> bool:
        error = {"code": code, "detail": detail}
        return self._record(job_id, "failed", None, True, state=JobState.FAILED, error=error)

    def _expire(self, job_id: str, limit_s: float, processes: sandbox.Processes) -> None:
        if self._fail(job_id, "JOB_TIMEOUT", f"stopped: not done after {limit_s:g} s"):
            processes.stop()

    def _add_event(self, job_id: str, stage: str, fraction: float | None, **fields: Any) -> None:
        def append(job: Entry) -> Entry:
            events = job.meta["events"]
            event = {"seq": len(events), "stage": stage, "progress": fraction, "t": time.time()}
            return replace(job, meta={**job.meta, **fields, "events": [*events, event]})

        self.store.update("job", job_id, append)  # one step: no event is ever lost

    @property
    def busy(self) -> bool:
        """A job is queued or running."""
        with self._lock:
            return bool(self._open)

    def _run(
        self, job_id: str, work: Work, processes: sandbox.Processes, timer: threading.Timer
    ) -> None:
        if not self._record(job_id, "started", 0.0, state=JobState.RUNNING):
            return  # it ran out of time in the queue
        owner = sandbox.OWNER.set(processes)
        try:
            result = work(lambda stage, fraction=None: self._record(job_id, stage, fraction))
        except Problem as exc:
            self._fail(job_id, exc.code, exc.detail)
        except Exception as exc:  # report every failure on the job, never lose it
            if self._fail(job_id, "INTERNAL", f"{type(exc).__name__}: {exc}"):
                traceback.print_exc()
        else:
            self._record(job_id, "done", 1.0, True, state=JobState.SUCCEEDED, result=result)
        finally:
            sandbox.OWNER.reset(owner)
            with self._lock:
                if job_id not in self._open:  # else the timer ends it
                    timer.cancel()

    def wait(self, job_id: str, timeout_s: float = 30.0) -> Entry:
        """Block until a job ends (for tests and the CLI)."""
        deadline = time.monotonic() + timeout_s
        while True:
            job = self.store.get("job", job_id)
            if job.meta["state"] in TERMINAL:
                return job
            if time.monotonic() > deadline:
                raise TimeoutError(f"job {job_id} still {job.meta['state']}")
            time.sleep(0.01)

    def shutdown(self) -> None:
        self._pool.shutdown(wait=True)


def job_view(job: Entry) -> dict:
    meta = job.meta
    view = {
        "id": job.id,
        "type": meta["type"],
        "state": meta["state"],
        "progress": next(
            (e["progress"] for e in reversed(meta["events"]) if e["progress"] is not None), 0.0
        ),
        "stage": meta["events"][-1]["stage"] if meta["events"] else None,
    }
    if "result" in meta:
        view["result"] = meta["result"]
    if "error" in meta:
        view["error"] = meta["error"]
    return view
