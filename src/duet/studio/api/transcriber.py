"""Recordings to transcriptions: SheetSage2 where it is installed, else the transcription
service, which runs it on a machine of its own (Dockerfile.transcriber, fly.transcriber.toml).

The service is one route, ``POST /v1/transcribe``: a recording (multipart ``file``, at
most AUDIO_BYTES) in, a stream of its progress out (duet.studio.api.streams) whose last
line is the transcription (``Transcription.to_dict``), or what stopped it. It keeps
nothing: the recording is on its disk only while it is transcribed.

    uvicorn --factory duet.studio.api.transcriber:create_service --port 8080

The Hub and the command line use it when DUET_TRANSCRIBER_URL names it
(``transcriber_from_env``).
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated

import httpx
from fastapi import FastAPI, File, Request, UploadFile

from duet import __version__
from duet.errors import Problem
from duet.progress import Progress
from duet.songwriter.audio import sheetsage
from duet.songwriter.audio.io import AudioError
from duet.songwriter.audio.pipeline import (
    Transcriber,
    TranscriberUnavailable,
    Transcription,
    TranscriptionFailed,
)
from duet.studio.api.errors import problem_response
from duet.studio.api.limits import AUDIO_BYTES, LimitBody, read_upload
from duet.studio.api.streams import STARTED, progress_stream

ENV = "DUET_TRANSCRIBER_URL"  # e.g. http://duet-p8mykg-transcriber.flycast
ROUTE = "/v1/transcribe"
CONNECT_S = 30.0
# Between two lines of the answer: the first comes once the service's machine has started
# (seconds, when it was stopped), then one at least every HEARTBEAT_S.
READ_S = 120.0


def transcriber_from_env() -> Transcriber:
    """The transcription service DUET_TRANSCRIBER_URL names, else SheetSage2 here."""
    url = os.environ.get(ENV)
    return RemoteTranscriber(url) if url else sheetsage.SheetSage2()


def transcribed(
    transcriber: Transcriber, data: bytes, filename: str | None, progress: Progress
) -> Transcription:
    """The recording ``data`` (named ``filename``) transcribed, kept on disk only while it
    is (spec FR-A10); what stops it is a problem (AUDIO_INVALID, TRANSCRIBER_UNAVAILABLE,
    TRANSCRIPTION_FAILED)."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / f"recording{Path(filename or '').suffix or '.wav'}"
        path.write_bytes(data)
        try:
            return transcriber.transcribe(path, progress)
        except AudioError as exc:
            raise Problem("AUDIO_INVALID", str(exc)) from exc
        except TranscriberUnavailable as exc:
            raise Problem("TRANSCRIBER_UNAVAILABLE", str(exc)) from exc
        except TranscriptionFailed as exc:
            raise Problem("TRANSCRIPTION_FAILED", str(exc)) from exc


def create_service(transcriber: Transcriber | None = None) -> FastAPI:
    """The transcription service, with SheetSage2 (loaded at the first recording) unless
    given another ``transcriber``."""
    transcriber = transcriber or sheetsage.SheetSage2()
    app = FastAPI(title="Duet transcription service", version=__version__)
    app.add_middleware(LimitBody)

    @app.exception_handler(Problem)
    async def _problem(_: Request, exc: Problem):
        return problem_response(exc)

    @app.get("/v1/health")
    def health():
        return {"model": sheetsage.MODEL, "revision": sheetsage.REVISION, "licence": "CC BY-NC 4.0"}

    @app.post(ROUTE)
    async def transcribe(file: Annotated[UploadFile, File()]):
        data = await read_upload(file, AUDIO_BYTES)
        return progress_stream(
            lambda progress: transcribed(transcriber, data, file.filename, progress).to_dict()
        )

    return app


def _client() -> httpx.Client:
    return httpx.Client(timeout=httpx.Timeout(READ_S, connect=CONNECT_S))


@dataclass
class RemoteTranscriber:
    """The transcription service at ``url``, as a Transcriber."""

    url: str
    client: httpx.Client = field(default_factory=_client)

    def transcribe(self, path: Path, progress: Progress) -> Transcription:
        progress("connecting", 0.0)
        try:
            with (
                path.open("rb") as recording,
                self.client.stream(
                    "POST", self.url + ROUTE, files={"file": (path.name, recording)}
                ) as answer,
            ):
                if answer.is_error:
                    raise TranscriptionFailed(
                        f"the transcription service answered {answer.status_code} "
                        f"{answer.reason_phrase}"
                    )
                return Transcription.from_dict(_follow(answer.iter_lines(), progress))
        except httpx.TransportError as exc:
            raise TranscriberUnavailable(
                f"the transcription service ({self.url}) cannot be reached: {exc}"
            ) from exc


def _follow(lines: Iterable[str], progress: Progress) -> dict:
    """The result a stream ends with; each new stage on the way told to ``progress``."""
    said = STARTED
    for text in lines:
        line = json.loads(text)
        if "result" in line:
            return line["result"]
        if "problem" in line:
            problem = line["problem"]
            failure = AudioError if problem["code"] == "AUDIO_INVALID" else TranscriptionFailed
            raise failure(problem["detail"])
        if line != said:
            progress(line["stage"], line["progress"])
            said = line
    raise TranscriptionFailed("the transcription service stopped before it answered")
