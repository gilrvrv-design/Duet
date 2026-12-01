"""What every route needs: the store, the job runner, the copyright guard, the composer,
and the shared ways of running work and reading uploads."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request, UploadFile
from fastapi import Path as PathParam
from fastapi.responses import JSONResponse

from duet.conductor.live import Practices
from duet.progress import no_progress
from duet.repertoire.storage import Store
from duet.songwriter.compose.service import Composer
from duet.songwriter.copyright import CopyrightGuard
from duet.studio.api.errors import Problem
from duet.studio.jobs import JobRunner, Work, job_view
from duet.teacher.learning import USER_PATTERN

MAX_UPLOAD_BYTES = 200 * 1024 * 1024


@dataclass(frozen=True)
class ServerRig:
    """A rig the server plays on, which its pages offer."""

    link: str  # tcp://host:port or ws://host:port
    profile: str  # its carriage instrument
    http: str | None = None  # http://host:port: its own web app and device API, if reachable


@dataclass
class AppContext:
    store: Store
    jobs: JobRunner
    guard: CopyrightGuard
    composer_factory: Callable[[], Composer]
    live: Practices
    firmware_lab: bool = False  # firmware code may be uploaded, built and run here
    rig: ServerRig | None = None  # a rig this server plays on, offered to its pages
    songs_read_only: bool = False  # no route adds or changes a stored song
    rig_proxy_full: bool = False  # /rig/ passes every request to the rig's web app

    def run_or_submit(self, kind: str, work: Work, background: bool):
        """Run ``work`` now (a Problem it raises is the answer), or as a job."""
        if background:
            job = self.jobs.submit(kind, work)
            view = job_view(job)
            view["links"] = {"self": f"/v1/jobs/{job.id}", "stream": f"/v1/jobs/{job.id}/stream"}
            return JSONResponse(view, status_code=202)
        return work(no_progress)


def get_context(request: Request) -> AppContext:
    return request.app.state.ctx


Ctx = Annotated[AppContext, Depends(get_context)]


def _songs_writable(ctx: Ctx) -> None:
    if ctx.songs_read_only:
        raise Problem("SONGS_READ_ONLY", "this server's songs are read-only")


# A route that adds or changes stored songs: refused while the server's songs are read-only.
CHANGES_SONGS = [Depends(_songs_writable)]
UserId = Annotated[str, PathParam(pattern=USER_PATTERN)]


async def read_upload(file: UploadFile) -> bytes:
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise Problem("FILE_TOO_LARGE", f"uploads are limited to {MAX_UPLOAD_BYTES // 2**20} MB")
    if not data:
        raise Problem("FILE_EMPTY", "the uploaded file is empty")
    return data
