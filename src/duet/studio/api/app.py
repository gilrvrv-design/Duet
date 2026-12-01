"""FastAPI application: wiring only (spec §6.1). Routes live in ``duet.studio.api.routes``.

Errors use RFC 9457 problem details with stable codes (spec §6.3).
"""

from __future__ import annotations

import asyncio
import os
import signal
from collections.abc import Callable
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from duet import __version__
from duet.conductor.live import KeyInputs, Practices, machine_inputs
from duet.music.song import LineUpError
from duet.repertoire.songs import seed_featured
from duet.repertoire.storage import NotFound, Store
from duet.songwriter.compose.service import Composer
from duet.songwriter.copyright import CopyrightGuard
from duet.studio.api.codecs import store_from_env
from duet.studio.api.context import AppContext, ServerRig
from duet.studio.api.errors import Problem, problem_response
from duet.studio.api.idle import Activity, IdleStop, TrackActivity
from duet.studio.api.routes import (
    architecture,
    compositions,
    firmware,
    jobs,
    learning,
    live,
    play,
    rig_page,
    songs,
    system,
    system_check,
    transcriptions,
)
from duet.studio.jobs import JobRunner


def _claude() -> Composer:
    from duet.songwriter.compose.claude import ClaudeComposer

    return ClaudeComposer()


# The rig's web page calls the server from its own origin (docs/device-api.md): a .local
# name, or an address on the local network, on any port. DUET_DEVICE_ORIGINS replaces it.
DEVICE_ORIGINS = (
    r"https?://("
    r"[a-z0-9-]+\.local"
    r"|localhost|127(\.\d{1,3}){3}"
    r"|10(\.\d{1,3}){3}|192\.168(\.\d{1,3}){2}|172\.(1[6-9]|2\d|3[01])(\.\d{1,3}){2}"
    r")(:\d{1,5})?"
)


def _rig_from_env() -> ServerRig | None:
    link = os.environ.get("DUET_RIG_LINK")
    profile = os.environ.get("DUET_RIG_PROFILE", "bottles-v1")
    return ServerRig(link, profile, os.environ.get("DUET_RIG_HTTP")) if link else None


def create_app(
    composer_factory: Callable[[], Composer] | None = None,
    store: Store | None = None,
    guard: CopyrightGuard | None = None,
    examples_dir: Path | str | None = None,
    live_inputs: KeyInputs | None = None,
    firmware_lab: bool | None = None,
    songs_read_only: bool | None = None,
    rig: ServerRig | None = None,
    rig_proxy_full: bool | None = None,
    idle_stop: Callable[[], None] | None = None,
) -> FastAPI:
    """Build the app. Everything it depends on can be passed in; the defaults read
    ``DUET_DB``, ``DUET_EXAMPLES``, ``DUET_PROTECTED_MELODIES`` and
    ``DUET_DEVICE_ORIGINS`` (a regular expression for the origins of rigs' pages).
    ``live_inputs``: how practices hear the pianist (default: this machine's MIDI inputs
    and microphone). ``firmware_lab``: firmware code may be uploaded, built and run here
    (default: ``DUET_FIRMWARE_LAB=1``): only on a machine, and for people, you trust.
    ``songs_read_only``: no route adds or changes a stored song (default:
    ``DUET_SONGS_READ_ONLY=1``); songs are still read and practised.
    ``rig``: a rig this server plays on, which its pages offer (default: ``DUET_RIG_LINK``,
    with its carriage instrument in ``DUET_RIG_PROFILE``, bottles-v1 if unset, and its web
    app's address in ``DUET_RIG_HTTP``, which the Rig page shows through ``/rig/``).
    ``rig_proxy_full``: ``/rig/`` passes every request to the rig, its settings, uploads
    and emergency stop too (default: ``DUET_RIG_PROXY_FULL=1``); otherwise only reads,
    play and stop, so that no visitor changes or stops a shared rig for everyone.
    ``DUET_IDLE_STOP_S``: once nothing has happened for this long (no request or
    WebSocket open, no job, no practice), ``idle_stop`` is called (default: the server
    stops, as if asked to)."""
    store = store or store_from_env(os.environ.get("DUET_DB"))
    if examples_dir is None and os.environ.get("DUET_EXAMPLES"):
        examples_dir = os.environ["DUET_EXAMPLES"]
    seed_featured(store, Path(examples_dir) if examples_dir else None)
    ctx = AppContext(
        store=store,
        jobs=JobRunner(store),
        guard=guard or CopyrightGuard.load(),
        composer_factory=composer_factory or _claude,
        live=Practices(machine_inputs() if live_inputs is None else live_inputs),
        firmware_lab=os.environ.get("DUET_FIRMWARE_LAB") == "1"
        if firmware_lab is None
        else firmware_lab,
        songs_read_only=os.environ.get("DUET_SONGS_READ_ONLY") == "1"
        if songs_read_only is None
        else songs_read_only,
        rig=rig or _rig_from_env(),
        rig_proxy_full=os.environ.get("DUET_RIG_PROXY_FULL") == "1"
        if rig_proxy_full is None
        else rig_proxy_full,
    )

    activity = Activity()
    idle_after_s = os.environ.get("DUET_IDLE_STOP_S")

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        watching = None
        if idle_after_s:
            idle = IdleStop(
                activity,
                busy=lambda: ctx.jobs.busy or ctx.live.busy,
                after_s=float(idle_after_s),
                stop=idle_stop or (lambda: os.kill(os.getpid(), signal.SIGTERM)),
            )
            watching = asyncio.create_task(idle.watch())
        yield
        if watching:
            watching.cancel()
        ctx.jobs.shutdown()
        ctx.live.shutdown()

    app = FastAPI(title="Duet", version=__version__, lifespan=lifespan)
    origins = os.environ.get("DUET_DEVICE_ORIGINS") or DEVICE_ORIGINS
    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=origins,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
    )
    app.add_middleware(TrackActivity, activity=activity)
    app.state.ctx = ctx

    @app.exception_handler(Problem)
    async def _problem(_: Request, exc: Problem):
        return problem_response(exc)

    @app.exception_handler(LineUpError)
    async def _line_up(_: Request, exc: LineUpError):
        return problem_response(Problem("LINE_UP_INVALID", str(exc)))

    @app.exception_handler(Exception)
    async def _internal(_: Request, exc: Exception):
        # A bug: answered as a problem like every other error (it is still logged).
        return problem_response(Problem("INTERNAL", f"internal error: {type(exc).__name__}"))

    @app.exception_handler(NotFound)
    async def _not_found(_: Request, exc: NotFound):
        return problem_response(Problem("NOT_FOUND", str(exc.args[0])))

    for module in (
        system,
        songs,
        compositions,
        transcriptions,
        learning,
        jobs,
        live,
        firmware,
        system_check,
        architecture,
        rig_page,
        play,
    ):
        app.include_router(module.router)
    return app
