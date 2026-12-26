"""FastAPI application: wiring only (spec §6.1). Routes live in ``duet.studio.api.routes``.

Errors use RFC 9457 problem details with stable codes (spec §6.3).
"""

from __future__ import annotations

import asyncio
import os
import signal
from collections.abc import Callable
from contextlib import asynccontextmanager
from functools import partial
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from duet import __version__
from duet.conductor.link.dialed import RigKeys, parse_keys
from duet.conductor.perform import Performance
from duet.conductor.practices import KeyInputs, Practices, machine_inputs
from duet.conductor.rigs import SIMULATED_AT_ONCE, LinkedRig, SimulatedRigs
from duet.instruments.instrument import CARRIAGE_SPEED, plan_carriages
from duet.music.song import DUO, LineUpError
from duet.record import Mode, PlayedNote
from duet.repertoire.songs import seed_featured
from duet.repertoire.storage import NotFound, Store
from duet.rig_sim.program import simulated_rig
from duet.songwriter.audio.pipeline import Transcriber
from duet.songwriter.compose.chatgpt import KEY as CHATGPT_KEY
from duet.songwriter.compose.chatgpt import ChatGPTComposer
from duet.songwriter.compose.composer import Composer
from duet.songwriter.copyright import CopyrightGuard
from duet.studio.api.arranger import Arranger, chatgpt_arranger, lab_arranger
from duet.studio.api.budget import Budget
from duet.studio.api.codecs import store_from_env
from duet.studio.api.context import AppContext, ServerRig
from duet.studio.api.errors import Problem, problem_response
from duet.studio.api.idle import Activity, IdleStop, TrackActivity
from duet.studio.api.keyboards import StoredKeyboards
from duet.studio.api.limits import LimitBody
from duet.studio.api.routes import (
    architecture,
    compositions,
    firmware,
    firmware_objects,
    how,
    jobs,
    lab,
    learning,
    live,
    mic,
    play,
    rigs,
    setup,
    songs,
    system,
    system_check,
    transcriptions,
)
from duet.studio.api.transcriber import transcriber_from_env
from duet.studio.jobs import JobRunner
from duet.teacher.grading import graded_for_good

COMPOSE_PER_HOUR = 20  # DUET_COMPOSE_PER_HOUR: compositions an hour, at most


def composer_from_env() -> Composer:
    """ChatGPT, where the server has its key (``CHATGPT_Midi_Converter``); else the problem
    COMPOSER_NOT_SET_UP."""
    if not os.environ.get(CHATGPT_KEY):
        raise Problem(
            "COMPOSER_NOT_SET_UP", f"Composing needs an API key on the site ({CHATGPT_KEY})"
        )
    return ChatGPTComposer()


# The rig's web page calls the server from its own origin (docs/device-api.md): a .local
# name, or an address on the local network, on any port. DUET_DEVICE_ORIGINS replaces it.
DEVICE_ORIGINS = (
    r"https?://("
    r"[a-z0-9-]+\.local"
    r"|localhost|127(\.\d{1,3}){3}"
    r"|10(\.\d{1,3}){3}|192\.168(\.\d{1,3}){2}|172\.(1[6-9]|2\d|3[01])(\.\d{1,3}){2}"
    r")(:\d{1,5})?"
)


def _graded_live(perf: Performance, played: list[PlayedNote], mode: Mode, now_us: int):
    """The teacher grades a practice's pianist as they play (Practices' grader)."""
    return graded_for_good(perf.expected_notes(), played, mode, perf.beat_us, now_us)


def _rig_from_env() -> ServerRig | None:
    """The rig the site plays on: the one at ``DUET_RIG_LINK``, or for each practice one of
    its own, simulated by ``DUET_RIG_PROGRAM``, at most ``DUET_RIGS`` at once."""
    profile = os.environ.get("DUET_RIG_PROFILE", DUO.bot_instrument)
    if link := os.environ.get("DUET_RIG_LINK"):
        return ServerRig(LinkedRig(link), profile)
    if program := os.environ.get("DUET_RIG_PROGRAM"):
        return simulated_rigs(Path(program), profile)
    return None


def simulated_rigs(program: Path, profile: str = DUO.bot_instrument) -> ServerRig:
    """A simulated rig for each practice, the firmware as a PC program (``program``)."""
    at_once = int(os.environ.get("DUET_RIGS", SIMULATED_AT_ONCE))
    return ServerRig(SimulatedRigs(partial(simulated_rig, program), at_once), profile)


def create_app(
    composer_factory: Callable[[], Composer] | None = None,
    store: Store | None = None,
    guard: CopyrightGuard | None = None,
    examples_dir: Path | str | None = None,
    live_inputs: KeyInputs | None = None,
    firmware_lab: bool | None = None,
    read_only: bool | None = None,
    rig: ServerRig | None = None,
    idle_stop: Callable[[], None] | None = None,
    transcriber: Transcriber | None = None,
    arranger: Arranger | None = None,
    rig_keys: RigKeys | None = None,
    carriage_speed: str | None = None,
    melody_only: bool | None = None,
) -> FastAPI:
    """The app, on the context ``context_from_env`` makes of the arguments (all but
    ``idle_stop``), answering pages' origins from ``DUET_DEVICE_ORIGINS`` (a regular
    expression for the origins of rigs' pages). ``DUET_IDLE_STOP_S``: once nothing has
    happened for this long (no request or WebSocket open, no job, no practice),
    ``idle_stop`` is called (default: the site stops, as if asked to)."""
    ctx = context_from_env(
        composer_factory=composer_factory,
        store=store,
        guard=guard,
        examples_dir=examples_dir,
        live_inputs=live_inputs,
        firmware_lab=firmware_lab,
        read_only=read_only,
        rig=rig,
        transcriber=transcriber,
        arranger=arranger,
        rig_keys=rig_keys,
        carriage_speed=carriage_speed,
        melody_only=melody_only,
    )
    activity = Activity()
    app = FastAPI(title="Duet", version=__version__, lifespan=_lifespan(ctx, activity, idle_stop))
    origins = os.environ.get("DUET_DEVICE_ORIGINS") or DEVICE_ORIGINS
    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=origins,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
    )
    app.add_middleware(TrackActivity, activity=activity, unwatched=frozenset({system.DEPLOYED}))
    app.add_middleware(LimitBody)
    app.state.ctx = ctx
    _answer_problems(app)
    _include_routes(app)
    return app


def context_from_env(
    composer_factory: Callable[[], Composer] | None = None,
    store: Store | None = None,
    guard: CopyrightGuard | None = None,
    examples_dir: Path | str | None = None,
    live_inputs: KeyInputs | None = None,
    firmware_lab: bool | None = None,
    read_only: bool | None = None,
    rig: ServerRig | None = None,
    transcriber: Transcriber | None = None,
    arranger: Arranger | None = None,
    rig_keys: RigKeys | None = None,
    carriage_speed: str | None = None,
    melody_only: bool | None = None,
) -> AppContext:
    """What every route needs. Everything can be passed in; the defaults read
    ``DUET_DB``, ``DUET_EXAMPLES`` and ``DUET_PROTECTED_MELODIES``.
    ``live_inputs``: how practices hear the pianist (default: this machine's MIDI
    inputs; the rig's microphone is offered besides, ``RIG_MIC``). ``firmware_lab``:
    firmware code may be uploaded, built and run here (default: ``DUET_FIRMWARE_LAB=1``),
    in its sandbox (``duet.rig_sim.sandbox``).
    ``composer_factory``: a new composer for each composition (default:
    ``composer_from_env``), at most ``DUET_COMPOSE_PER_HOUR`` an hour.
    ``read_only``: no route stores what it is sent (default: ``DUET_READ_ONLY=1``); songs
    are still read and practised.
    ``rig``: a rig the site plays on, which its pages offer (default: ``DUET_RIG_LINK``,
    or a simulated one for each practice, ``DUET_RIG_PROGRAM``, with its carriage instrument
    in ``DUET_RIG_PROFILE``, the duo's bot's if unset).
    ``transcriber``: turns recordings into MIDI (default: the
    transcription service at ``DUET_TRANSCRIBER_URL``, else SheetSage2 on this machine;
    duet.studio.api.transcriber). ``arranger``: arranges MIDI files when asked (default:
    ChatGPT, with the key in ``CHATGPT_Midi_Converter``, at most ``DUET_CHATGPT_PER_HOUR``
    an hour, and the arrange lab at most ``DUET_LAB_PER_HOUR``, a budget of its own;
    duet.studio.api.arranger). ``rig_keys``: the rigs that may dial the site
    and be played as ``rig://<device id>`` (default: ``DUET_RIG_KEYS``,
    duet.conductor.link.dialed). ``carriage_speed``: how carriages are planned for
    (``plan_carriages``; default: ``DUET_CARRIAGE_SPEED``, else limited).
    ``melody_only``: the Play page offers no Difficulty but Melody (default:
    ``DUET_MELODY_ONLY=1``)."""
    plan_carriages(carriage_speed or os.environ.get(CARRIAGE_SPEED, "limited"))
    store = store or store_from_env(os.environ.get("DUET_DB"))
    if examples_dir is None and os.environ.get("DUET_EXAMPLES"):
        examples_dir = os.environ["DUET_EXAMPLES"]
    examples = Path(examples_dir) if examples_dir else None
    seed_featured(store, examples)
    arranger = arranger or chatgpt_arranger(examples)
    return AppContext(
        store=store,
        jobs=JobRunner(store),
        guard=guard or CopyrightGuard.load(),
        composer_factory=composer_factory or composer_from_env,
        composing=composing_budget(),
        live=Practices(
            machine_inputs() if live_inputs is None else live_inputs,
            grader=_graded_live,
            keyboards=StoredKeyboards(store),
        ),
        transcriber=transcriber or transcriber_from_env(),
        arranger=arranger,
        lab_arranger=lab_arranger(arranger),
        firmware_lab=os.environ.get("DUET_FIRMWARE_LAB") == "1"
        if firmware_lab is None
        else firmware_lab,
        read_only=os.environ.get("DUET_READ_ONLY") == "1" if read_only is None else read_only,
        melody_only=os.environ.get("DUET_MELODY_ONLY") == "1"
        if melody_only is None
        else melody_only,
        rig=rig or _rig_from_env(),
        rig_keys=rig_keys or RigKeys(parse_keys(os.environ.get("DUET_RIG_KEYS", ""))),
    )


def composing_budget() -> Budget:
    """Compositions an hour, at most ``DUET_COMPOSE_PER_HOUR``: each is paid for."""
    per_hour = int(os.environ.get("DUET_COMPOSE_PER_HOUR", COMPOSE_PER_HOUR))
    return Budget(
        per_hour, f"the site composed {per_hour} songs in the last hour, the most allowed"
    )


def _lifespan(ctx: AppContext, activity: Activity, idle_stop: Callable[[], None] | None):
    """The app's lifespan: watching for idleness (``DUET_IDLE_STOP_S``) while it runs,
    and its jobs and practices shut down at the end."""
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

    return lifespan


def _answer_problems(app: FastAPI) -> None:
    """Every error a route raises answered as a problem (RFC 9457)."""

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


def _include_routes(app: FastAPI) -> None:
    """Every area's routes (``duet.studio.api.routes``)."""
    for module in (
        system,
        songs,
        compositions,
        transcriptions,
        learning,
        jobs,
        live,
        rigs,
        firmware,
        firmware_objects,
        system_check,
        architecture,
        how,
        lab,
        mic,
        setup,
        play,
    ):
        app.include_router(module.router)
