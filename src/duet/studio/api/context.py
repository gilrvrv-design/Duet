"""What every route needs: the store, the job runner, the copyright guard, the composer,
the transcriber, and the shared ways of running work and reading uploads."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Annotated

from fastapi import Depends, Request
from fastapi import Path as PathParam
from fastapi.responses import JSONResponse

from duet.conductor.link.dialed import RigKeys
from duet.conductor.practices import Practices
from duet.conductor.rigs import Rig
from duet.progress import no_progress
from duet.repertoire.storage import Store
from duet.songwriter.audio.pipeline import Transcriber
from duet.songwriter.compose.composer import Composer
from duet.songwriter.copyright import CopyrightGuard
from duet.studio.api.arranger import Arranger
from duet.studio.api.budget import Budget
from duet.studio.api.errors import Problem
from duet.studio.api.followers import Followers
from duet.studio.jobs import JobRunner, Work, job_view
from duet.teacher.learning import USER_PATTERN


@dataclass(frozen=True)
class ServerRig:
    """A rig the server plays on, which its pages offer."""

    rig: Rig  # a linked board, or a simulated one for each practice
    profile: str  # its carriage instrument

    @property
    def link(self) -> str:
        return self.rig.link


@dataclass
class AppContext:
    store: Store
    jobs: JobRunner
    guard: CopyrightGuard
    composer_factory: Callable[[], Composer]
    composing: Budget  # compositions an hour, each paid for
    live: Practices
    transcriber: Transcriber  # recordings to MIDI: SheetSage2, here or as a service
    arranger: Arranger  # MIDI files to duets by ChatGPT, within a budget
    lab_arranger: Arranger  # the arrange lab's tries, within a budget of their own
    firmware_lab: bool = False  # firmware code may be uploaded, built and run here
    rig: ServerRig | None = None  # the rig this server plays on, offered to its pages
    rig_keys: RigKeys = field(default_factory=RigKeys)  # the rigs that may dial in (rig://)
    read_only: bool = False  # no route stores what it is sent
    melody_only: bool = False  # the Play page offers no Difficulty but Melody
    followers: Followers = field(default_factory=Followers)  # the streams practices follow

    def composer(self) -> Composer:
        """A composer for one more composition, within the hour's budget (``composing``;
        past it, ComposerUnavailable)."""
        composer = self.composer_factory()
        self.composing.spend()
        return composer

    def run_or_submit(self, kind: str, work: Work, background: bool, **submit):
        """Run ``work`` now (a Problem it raises is the answer), or as a job
        (``JobRunner.submit``, with ``submit``)."""
        if background:
            job = self.jobs.submit(kind, work, **submit)
            view = job_view(job)
            view["links"] = {"self": f"/v1/jobs/{job.id}", "stream": f"/v1/jobs/{job.id}/stream"}
            return JSONResponse(view, status_code=202)
        return work(no_progress)


def get_context(request: Request) -> AppContext:
    return request.app.state.ctx


Ctx = Annotated[AppContext, Depends(get_context)]


def _writable(ctx: Ctx) -> None:
    if ctx.read_only:
        raise Problem("READ_ONLY", "this site is read-only: it keeps nothing sent to it")


# A route that stores what it is sent (songs, transcriptions, lessons, what a user played):
# refused while the server is read-only, before the route reads an upload.
WRITES = [Depends(_writable)]
UserId = Annotated[str, PathParam(pattern=USER_PATTERN)]
