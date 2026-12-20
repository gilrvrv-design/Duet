"""Long work answered as it goes, and nothing kept: a stream of JSON lines (NDJSON). Each
line is a stage, ``{"stage", "progress"}`` (``duet.progress``), said again every
HEARTBEAT_S while nothing new happens, so no proxy on the way takes the connection for
idle; the last line is ``{"result": ...}``, or ``{"problem": ...}`` (a problem's details,
as an error answer has them). Unlike a background job (``duet.studio.jobs``), the work,
its progress and its result are not stored: they go to whoever asked, and only to them.
"""

from __future__ import annotations

import asyncio
import json
import traceback
from collections.abc import AsyncIterator

from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse

from duet.errors import Problem
from duet.studio.api.errors import problem_body
from duet.studio.jobs import Work

MEDIA_TYPE = "application/x-ndjson"
STARTED = {"stage": "started", "progress": 0.0}  # the first line, at once
HEARTBEAT_S = 10.0  # Fly's proxy closes a connection idle for 60 s
_running: set[asyncio.Task] = set()  # work whose asker may have left: held until it ends
MAX_STREAMS = 2  # work running at once, its asker gone or not; more is refused (JOBS_BUSY)


def progress_stream(work: Work) -> StreamingResponse:
    """``work(progress) -> result`` run in a thread, answered as a stream (above). Call
    it from the route itself (on the server's event loop). JOBS_BUSY when MAX_STREAMS are
    running: each holds a server thread, and the work runs on after its asker leaves."""
    if len(_running) >= MAX_STREAMS:
        raise Problem("JOBS_BUSY", f"{MAX_STREAMS} requests are being worked on already: try later")
    loop = asyncio.get_running_loop()
    lines: asyncio.Queue[dict] = asyncio.Queue()

    def progress(stage: str, fraction: float | None = None) -> None:
        loop.call_soon_threadsafe(lines.put_nowait, {"stage": stage, "progress": fraction})

    async def run() -> None:
        try:
            last = {"result": await run_in_threadpool(work, progress)}
        except Problem as exc:
            last = {"problem": problem_body(exc)}
        except Exception as exc:  # a bug: said as every other error is, and logged
            traceback.print_exc()
            last = {"problem": problem_body(Problem("INTERNAL", f"{type(exc).__name__}: {exc}"))}
        lines.put_nowait(last)

    running = asyncio.create_task(run())  # counted at once; runs on if the asker leaves
    _running.add(running)
    running.add_done_callback(_running.discard)

    async def answer() -> AsyncIterator[bytes]:
        said = STARTED
        yield _line(said)
        while True:
            try:
                line = await asyncio.wait_for(lines.get(), HEARTBEAT_S)
            except TimeoutError:
                yield _line(said)
                continue
            yield _line(line)
            if "stage" not in line:
                return
            said = line

    return StreamingResponse(answer(), media_type=MEDIA_TYPE)


def _line(value: dict) -> bytes:
    return json.dumps(value).encode() + b"\n"
