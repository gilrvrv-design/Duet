"""Stopping the server when nobody uses it (``DUET_IDLE_STOP_S``), so that a host which
starts it on the next visit (Fly.io) runs it only while it is used. The server decides,
not the host: the host sees only connections, and would stop it in the middle of a
firmware build or a practice that holds none open."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass, field


@dataclass
class Activity:
    """The requests and WebSockets open now, and when the last one began or ended."""

    clock: Callable[[], float] = time.monotonic
    open: int = 0
    last: float = field(init=False)

    def __post_init__(self) -> None:
        self.last = self.clock()

    def begin(self) -> None:
        self.open += 1
        self.last = self.clock()

    def end(self) -> None:
        self.open -= 1
        self.last = self.clock()


class TrackActivity:
    """ASGI middleware: every request and WebSocket counts as activity while it is open,
    except those to ``unwatched`` paths: what a page asks on its own while it is open (the
    status bar's poll), which would keep an unused server up."""

    def __init__(self, app, activity: Activity, unwatched: frozenset[str]) -> None:
        self.app = app
        self.activity = activity
        self.unwatched = unwatched

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] not in ("http", "websocket") or scope["path"] in self.unwatched:
            await self.app(scope, receive, send)
            return
        self.activity.begin()
        try:
            await self.app(scope, receive, send)
        finally:
            self.activity.end()


@dataclass
class IdleStop:
    """Calls ``stop`` once nothing is open, nothing ``busy`` says it works, and nothing
    has happened for ``after_s``."""

    activity: Activity
    busy: Callable[[], bool]  # background work (a job, a practice) that holds no connection
    after_s: float
    stop: Callable[[], None]

    def due(self) -> bool:
        quiet_s = self.activity.clock() - self.activity.last
        return self.activity.open == 0 and not self.busy() and quiet_s >= self.after_s

    async def watch(self) -> None:
        while not self.due():
            await asyncio.sleep(min(30.0, self.after_s / 4))
        self.stop()
