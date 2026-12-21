"""Live practice on a rig, started from a page (docs/device-api.md, "Practice"): the
server plays a song from the repertoire on the rig while it listens to the pianist. A
page can follow a practice and play the piano part on it (``/v1/live/{id}/stream``)."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field, ValidationError, model_validator

from duet.conductor.link.dialed import SCHEME as DIALED_SCHEME
from duet.conductor.link.dialed import rig_id
from duet.conductor.live import BROWSER, RIG_MIC, VIRTUAL
from duet.instruments.profile import RobotProfile, keyboard_profile
from duet.music.song import Song, clamp_tempo
from duet.orchestrator.performers import played_by_bots
from duet.record import Mode
from duet.repertoire.songs import KIND as SONG
from duet.rig_sim.view import stage
from duet.studio.api.context import Ctx, ServerRig
from duet.studio.api.errors import Problem
from duet.studio.api.rig import carriage_instrument, for_the_rig, greeting
from duet.studio.api.trial import try_on_the_rig
from duet.teacher.grading import graded_record, summary

router = APIRouter()


BOARD_LINK = r"(ws|tcp)://[^\s/]+:\d+|rig://[A-Za-z0-9-]+"  # a board on a network, or dialed in


class BoardsIn(BaseModel):
    """The boards a practice plays on, as the Play page's fragment gives them."""

    # the rig's link, as its page says, or a serial port; none: the server's own rig,
    # as it is now (its port changes each time the server starts it); rig://<device id>:
    # a rig that dialed this server (the WebSocket /v1/rigs/link), played only with its key
    link: str | None = Field(default=None, pattern=rf"^({BOARD_LINK}|serial://\S+)$")
    rig_key: str | None = Field(default=None, max_length=128)  # a rig:// link's key
    # A piano's own board with an LED strip (the SP805E's), which shows the pianist's
    # lights while the rig plays the bot parts; its link and, for rig://, its key.
    lights: str | None = Field(default=None, pattern=rf"^({BOARD_LINK})$")
    lights_key: str | None = Field(default=None, max_length=128)
    profile: str | None = Field(default=None, min_length=1, max_length=64)  # its carriage


class PracticeIn(BoardsIn):
    """A practice of a stored song (``song_id``) or of one sent with it (``song``, as
    POST /v1/songs/try gives it), which is tried as that route tries it and not stored."""

    song_id: str | None = None
    song: Song | None = None
    mode: Mode
    # how fast, as a share of the song's tempo (KeyGlow's 30-200%): slower to learn it
    tempo: float = Field(default=1.0, ge=0.3, le=2.0)
    input: str | None = None  # how the server hears the pianist (GET /v1/live/inputs)
    take_over: bool = False  # stop the practice that plays, if one does, instead of refusing

    @model_validator(mode="after")
    def _one_song(self) -> PracticeIn:
        if (self.song_id is None) == (self.song is None):
            raise ValueError("a practice plays one song: give song_id or song")
        return self


class BoardIn(BaseModel):
    """A board a page would practise with, as its link's fragment gives it."""

    link: str = Field(pattern=rf"^({BOARD_LINK})$")
    key: str | None = Field(default=None, max_length=128)  # a rig:// link's key
    profile: str | None = Field(default=None, min_length=1, max_length=64)  # its carriage


class KeyIn(BaseModel):
    """A key the pianist pressed on the page."""

    press: int = Field(ge=0, le=127)  # its MIDI pitch
    velocity: int = Field(default=80, ge=1, le=127)
    # When, in ms from the practice's start, as the page maps its clock onto the log's
    # ``at_ms``; without it, when it arrives.
    at_ms: float | None = Field(default=None, ge=0)


STREAM_EVERY_S = 0.02
# How long a practice the page plays (or only listens with) waits for its stream to come
# back once it drops (a phone's network): the page opens it again within a second or two.
STREAM_GRACE_S = 5.0


class Followers:
    """The stream each practice the page plays is followed on: the latest to connect,
    whose keys are heard. When it drops, the practice is stopped after STREAM_GRACE_S,
    unless a new stream follows it first."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._latest: dict[str, object] = {}
        self._stops: dict[str, threading.Timer] = {}

    def follow(self, practice_id: str, stream: object) -> None:
        """``stream`` now follows the practice: a stop waiting for its last one is called off."""
        with self._lock:
            self._latest[practice_id] = stream
            stop = self._stops.pop(practice_id, None)
        if stop is not None:
            stop.cancel()

    def heard(self, practice_id: str, stream: object) -> bool:
        """Whether ``stream`` is the one the practice is followed on (its keys count)."""
        with self._lock:
            return self._latest.get(practice_id) is stream

    def left(self, practice_id: str, stream: object, stop: Callable[[], None]) -> None:
        """``stream`` went away: if the practice was followed on it, ``stop`` it after the
        grace, unless a new stream follows it before."""
        with self._lock:
            if self._latest.get(practice_id) is not stream:
                return  # an older stream, or one already gone
            del self._latest[practice_id]
            timer = threading.Timer(STREAM_GRACE_S, lambda: self._stop(practice_id, timer, stop))
            self._stops[practice_id] = timer
        timer.daemon = True
        timer.start()

    def _stop(self, practice_id: str, timer: threading.Timer, stop: Callable[[], None]) -> None:
        with self._lock:
            if self._stops.get(practice_id) is not timer:
                return  # a new stream followed it
            del self._stops[practice_id]
        stop()


followers = Followers()


def _own_rig(ctx: Ctx) -> ServerRig:
    if ctx.rig is None:
        raise Problem("NOT_FOUND", "this server has no rig of its own (DUET_RIG_LINK)")
    return ctx.rig


@router.get("/v1/live/rig")
def server_rig(ctx: Ctx, profile: str | None = None):
    """The rig a page draws: the one this server plays on, or a board's own whose carriage
    instrument is ``profile`` (a board that opened the page to practise with it)."""
    link = None
    if profile is None:
        rig = _own_rig(ctx)
        link, profile = rig.link, rig.profile
    robot = carriage_instrument(profile, "LIVE_INVALID")
    return {"link": link, "profile": profile, **stage(robot, keyboard_profile())}


@router.get("/v1/live/inputs")
def live_inputs(ctx: Ctx):
    """What a rig's own page may practise with; ``rig_microphone`` names the rig's
    microphone among them, which a page of a rig without one leaves out. ``browser`` and
    ``virtual`` name the two inputs only the site's pages ask for: a page's keys, and the
    virtual pianist."""
    return {
        "inputs": ctx.live.for_rigs,
        "rig_microphone": RIG_MIC,
        "browser": BROWSER,
        "virtual": VIRTUAL,
    }


@router.post("/v1/live", status_code=201)
def start_practice(ctx: Ctx, practice: PracticeIn):
    link, robot = _rig(ctx, practice)
    if practice.song is None:
        score = ctx.store.get(SONG, practice.song_id).data
    else:
        score = try_on_the_rig(practice.song, robot, ctx.guard).score
    score = score.with_tempo(clamp_tempo(score.meta.tempo_bpm * practice.tempo))
    if practice.input is None and practice.lights is None:
        score = played_by_bots(score)  # nobody plays: the rig plays every part, the piano's too
    # (with the piano's own board, the pianist plays along by its lights, unheard)
    playable, playing = for_the_rig(score, robot)
    started = ctx.live.start(
        playable,
        link,
        robot,
        playing,
        practice.mode,
        practice.input,
        practice.take_over,
        lights=practice.lights,
    )
    return _view(started)


@router.post("/v1/live/listen", status_code=201)
def start_listening(ctx: Ctx, boards: BoardsIn):
    """Hear the pianist through the microphone a practice on these boards would hear them
    with, until stopped; followed and stopped as a practice is."""
    link, robot = _rig(ctx, boards)
    return _view(ctx.live.listen(link, robot, boards.lights))


def _rig(ctx: Ctx, boards: BoardsIn) -> tuple[str, RobotProfile]:
    """The rig's link and carriage instrument: the boards', or this server's own rig;
    refused for a board this server may not play."""
    link, profile = boards.link, boards.profile
    if link is None:
        rig = _own_rig(ctx)
        link, profile = rig.link, rig.profile
    else:
        _may_play(ctx, link, boards.rig_key)
    if boards.lights is not None:
        _may_play(ctx, boards.lights, boards.lights_key)
    if profile is None:
        raise Problem("LIVE_INVALID", "a rig's link needs its carriage instrument (profile)")
    return link, carriage_instrument(profile, "LIVE_INVALID")


@router.post("/v1/live/board")
def board_answers(ctx: Ctx, board: BoardIn):
    """Whether a board answers this server and who its firmware says it is, before a
    practice plays on it."""
    _may_play(ctx, board.link, board.key)
    robot = None if board.profile is None else carriage_instrument(board.profile, "LIVE_INVALID")
    return greeting(ctx.live, board.link, robot)


def _may_play(ctx: Ctx, link: str, key: str | None) -> None:
    """Refuses a board this server may not play: one that dialed in, without its key; on a
    public server, any but its own rig and the boards that dialed in."""
    if link.startswith(f"{DIALED_SCHEME}://"):
        if not ctx.rig_keys.admits(rig_id(link), key):
            raise Problem("RIG_KEY_INVALID", f"{link} is played only with its key")
    elif ctx.read_only and (ctx.rig is None or link != ctx.rig.link):
        # a public server: it does not connect wherever a visitor says
        raise Problem("READ_ONLY", "this server plays only on its own rig")


@router.get("/v1/live/{practice_id}")
def get_practice(ctx: Ctx, practice_id: str):
    return _view(_practice(ctx, practice_id))


@router.post("/v1/live/{practice_id}/stop")
def stop_practice(ctx: Ctx, practice_id: str):
    _practice(ctx, practice_id)
    return _view(ctx.live.stop(practice_id))


def _practice(ctx: Ctx, practice_id: str):
    try:
        return ctx.live.get(practice_id)
    except KeyError as exc:
        raise Problem("NOT_FOUND", f"no practice {practice_id!r}") from exc


def _view(practice) -> dict:
    """The practice as the page sees it. Once done, the teacher says how it went, and
    grades each of the pianist's notes (``grades``: in the order of their planned time,
    then pitch)."""
    view = practice.view()
    if practice.record is not None:
        view["detail"] = summary(practice.record)
        view["grades"] = [
            {"pitch": g.expected.pitch, "bar": g.expected.bar, "result": g.result,
             "offset_ms": g.offset_ms}
            for g in graded_record(practice.record).grades
        ]  # fmt: skip
    return view


@router.websocket("/v1/live/{practice_id}/stream")
async def stream_practice(websocket: WebSocket, practice_id: str, watch: bool = False):
    """Follow a practice: the server sends its conversation with the rig as it happens
    (``Practice.log``: each message the Hub sent, ``{"sent": ...}``, each the rig answered,
    ``{"reply": ...}``, and what its hardware did, ``{"rig": ...}``; each key the
    pianist played, as the Hub heard it, ``{"heard": ...}`` (and once, which board's
    microphone hears them, ``{"listening": ...}``), and each of their notes once
    graded for good, ``{"graded": ...}``; the song as it is
    played, ``{"planned": ...}``, and where the practice is in it, ``{"timing": ...}``),
    from its start, its state as it changes (``{"practice": ...}``, with the teacher's
    summary at the end), and hears each key the pianist presses on the page (``{"press":
    pitch, "at_ms": when}``, KeyIn) while it is the latest stream to follow the practice.
    A page that played the piano part or only listened and leaves stops the practice,
    unless a new stream follows it within STREAM_GRACE_S (Followers). ``watch``: only
    watch it (the system check's page): no key is heard, and leaving stops nothing."""
    ctx = websocket.app.state.ctx
    await websocket.accept()
    try:
        practice = ctx.live.get(practice_id)
    except KeyError:
        await websocket.send_json({"error": {"code": "NOT_FOUND", "detail": practice_id}})
        await websocket.close()
        return

    def stop() -> None:  # nobody followed it again: if the page played the piano part,
        # nobody will; if it only listened, nobody hears
        if not practice.over:
            ctx.live.stop(practice_id)

    def gone() -> None:
        followers.left(practice_id, websocket, stop)

    if (practice.input == BROWSER or practice.mode is None) and not watch:
        followers.follow(practice_id, websocket)  # its keys are heard; leaving stops it
    keys = asyncio.create_task(_hear_keys(websocket, practice, ctx.live.browser, gone))
    sent, state = 0, None
    try:
        while True:
            over = practice.over  # read first: every report before the end is sent below
            for entry in practice.log[sent:]:
                await websocket.send_json(entry)
                sent += 1
            if practice.state != state:  # once done, the record is there: it is set first
                state = practice.state
                await websocket.send_json({"practice": _view(practice)})
            if over:
                break
            await asyncio.sleep(STREAM_EVERY_S)
        await websocket.close()
    except WebSocketDisconnect:
        pass  # it went away
    finally:
        keys.cancel()
        gone()


async def _hear_keys(websocket: WebSocket, practice, browser, gone) -> None:
    """Hear the keys the page presses on the ``browser`` keyboard, while the practice is
    followed on this stream, and notice when it goes away (``gone``)."""
    while True:
        try:
            key = KeyIn.model_validate_json(await websocket.receive_text())
        except ValidationError:
            continue  # not a key: nothing to hear
        except WebSocketDisconnect:
            gone()
            return
        if followers.heard(practice.id, websocket):
            at_us = None if key.at_ms is None else practice.hub_us(key.at_ms)
            browser.press(key.press, key.velocity, at_us)
