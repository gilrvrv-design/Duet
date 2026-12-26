"""How much a request may send: each file kind's cap (``read_upload``), and every
request's body (``LimitBody``), refused as soon as it is seen to be more, before the
server has stored it: Starlette reads a whole upload before a route sees it."""

from __future__ import annotations

from fastapi import UploadFile

from duet.studio.api.errors import Problem, problem_response

MIDI_BYTES = 2 * 2**20  # a song of 20,000 notes (trial.MAX_NOTES) is far less
AUDIO_BYTES = 64 * 2**20  # six minutes of CD-quality WAV
BODY_BYTES = AUDIO_BYTES + 2**20  # the largest file, and the form around it


def _too_large(limit: int, what: str) -> Problem:
    return Problem("FILE_TOO_LARGE", f"{what} are limited to {limit / 2**20:g} MB")


def within(data: bytes, limit: int, what: str) -> bytes:
    """``data``, at most ``limit`` bytes (FILE_TOO_LARGE, ``what`` it is)."""
    if len(data) > limit:
        raise _too_large(limit, what)
    return data


async def read_upload(file: UploadFile, limit: int) -> bytes:
    """The file, at most ``limit`` bytes (FILE_TOO_LARGE), and not empty (FILE_EMPTY)."""
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise _too_large(limit, "these files")
    if not data:
        raise Problem("FILE_EMPTY", "the uploaded file is empty")
    return data


class LimitBody:
    """ASGI middleware: a request whose body is over ``max_bytes`` is refused with
    FILE_TOO_LARGE: by its Content-Length before any of it is read, else as soon as more
    has come. Then the app is told the client left (its body ends there), and the
    refusal is the answer."""

    def __init__(self, app, max_bytes: int = BODY_BYTES) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        refusal = problem_response(_too_large(self.max_bytes, "requests"))
        declared = dict(scope["headers"]).get(b"content-length", b"")
        if declared.isdigit() and int(declared) > self.max_bytes:
            await refusal(scope, receive, send)
            return
        seen, over, answered = 0, False, False

        async def counted():
            nonlocal seen, over
            if over:
                return {"type": "http.disconnect"}
            message = await receive()
            seen += len(message.get("body", b""))
            if seen > self.max_bytes:
                over = True
                return {"type": "http.disconnect"}
            return message

        async def sent(message) -> None:
            nonlocal answered
            if over:
                return  # the app's answer to a body cut short: the refusal goes instead
            answered = True
            await send(message)

        try:
            await self.app(scope, counted, sent)
        except Exception:
            if not over:
                raise
        if over and not answered:
            await refusal(scope, receive, send)
