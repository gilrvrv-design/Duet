"""Background jobs for long tasks: composition, transcription and variations (spec §6.2).

A job is a store entry of kind "job". Its meta holds the state, the progress events
and, at the end, the result or the error. Anyone can follow a job by reading the store,
so the same mechanism works with one process or many. A job kept by nobody (the work of
a visitor to a read-only site) is an entry of the runner's own store in memory instead,
followed the same way for FORGET_S after it ends, then forgotten.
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

from duet.clock import later
from duet.errors import Problem
from duet.progress import Progress
from duet.repertoire.storage import Entry, NotFound, Store
from duet.rig_sim import sandbox


class JobState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


TERMINAL = frozenset({JobState.SUCCEEDED, JobState.FAILED})


Work = Callable[[Progress], dict]
LIMIT_S = 3600  # a job's time, from when it was asked for, unless it says otherwise
MAX_OPEN = 8  # jobs of a lane queued or running at once; more are refused (JOBS_BUSY)


class Lane(StrEnum):
    """Jobs wait only for those of their own lane, each with a few workers."""

    LONG = "long"  # songs written, checks and builds: minutes each
    QUICK = "quick"  # a MIDI file made a song by the rules: seconds
    HEARD = "heard"  # recordings, as many at once as the transcription service takes


FORGET_S = 3600  # a job kept by nobody: followed for this long after it ends


def _same(value):
    return value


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
        self._pools = {
            lane: ThreadPoolExecutor(max_workers=workers, thread_name_prefix=f"duet-{lane}")
            for lane in Lane
        }
        self._lock = threading.RLock()
        self._open: dict[str, str] = {}  # unfinished jobs: id -> type
        self._lanes: dict[str, Lane] = {}  # theirs: id -> lane
        self._passing = Store(":memory:", {"job": (_same, _same)})  # jobs kept by nobody
        self._forgetting: threading.Timer | None = None  # until the next of them is due
        for job in store.list("job"):
            if job.meta["state"] not in TERMINAL:
                self._open[job.id] = job.meta["type"]
                self._fail(job.id, "JOB_INTERRUPTED", "the site stopped before it ended")

    def submit(
        self,
        job_type: str,
        work: Work,
        *,
        limit_s: float = LIMIT_S,
        alone: bool = False,
        kept: bool = True,
        lane: Lane = Lane.LONG,
    ) -> Entry:
        """Start ``work(progress) -> result dict`` in the background; returns the job record.
        It fails if it has not ended ``limit_s`` after this. ``alone``: raises ``Busy`` if a
        job of ``job_type`` is queued or running already; and JOBS_BUSY if MAX_OPEN
        of its ``lane`` are.
        ``kept=False``: the job is kept by nobody, in memory (above), not in the store."""
        with self._lock:
            if alone and job_type in self._open.values():
                raise Busy(job_type)
            if list(self._lanes.values()).count(lane) >= MAX_OPEN:
                raise Problem("JOBS_BUSY", f"{MAX_OPEN} jobs are queued or running: try later")
            home = self.store if kept else self._passing
            record = home.add(
                "job", {"type": job_type}, type=job_type, state=JobState.QUEUED, events=[]
            )
            self._open[record.id] = job_type
            self._lanes[record.id] = lane
        self._add_event(record.id, "queued", 0.0)
        processes = sandbox.Processes()
        timer = later(limit_s, self._expire, record.id, limit_s, processes)
        self._pools[lane].submit(self._run, record.id, work, processes, timer)
        return self.get(record.id)

    def get(self, job_id: str) -> Entry:
        """The job ``job_id``, kept or not; NotFound if there is none (or it was forgotten)."""
        return self._home(job_id).get("job", job_id)

    def _home(self, job_id: str) -> Store:
        try:
            self._passing.get("job", job_id)
        except NotFound:
            return self.store
        return self._passing

    def _forget_ended(self) -> None:
        """Forget the jobs kept by nobody that ended FORGET_S ago, and the others once each
        is due, whether or not anyone uses the site."""
        with self._lock:
            now = time.time()
            left = {
                job.id: job.meta["events"][-1]["t"] + FORGET_S - now
                for job in self._passing.list("job")
                if job.meta["state"] in TERMINAL
            }
            for job_id in (id for id, wait_s in left.items() if wait_s <= 0):
                self._passing.delete("job", job_id)
            waits = [wait_s for wait_s in left.values() if wait_s > 0]
            self._forgetting = later(min(waits), self._forget_ended) if waits else None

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
                self._lanes.pop(job_id, None)  # none for one a stopped server left
            self._add_event(job_id, stage, fraction, **fields)
            if end and self._forgetting is None:
                self._forget_ended()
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

        self._home(job_id).update("job", job_id, append)  # one step: no event is ever lost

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
            job = self.get(job_id)
            if job.meta["state"] in TERMINAL:
                return job
            if time.monotonic() > deadline:
                raise TimeoutError(f"job {job_id} still {job.meta['state']}")
            time.sleep(0.01)

    def shutdown(self) -> None:
        for pool in self._pools.values():
            pool.shutdown(wait=True)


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
