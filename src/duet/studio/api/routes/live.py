"""Live practice on a rig, started from a page (docs/device-api.md, "Practice"): the
server plays a song from the repertoire on the rig while it listens to the pianist. A
page can follow a practice and play the piano part on it (``/v1/live/{id}/stream``)."""

from __future__ import annotations

import asyncio
import math
import struct
from collections.abc import Callable

from fastapi import APIRouter, Query, Response, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field, ValidationError, model_validator

from duet.conductor.link.dialed import is_dialed, rig_id
from duet.conductor.microphone import PAGE, heard_in, heard_where, ways_to_hear
from duet.conductor.practice import Practice
from duet.conductor.practice_log import planned_score
from duet.conductor.practices import BROWSER, RIG_MIC, VIRTUAL
from duet.conductor.recording import Mark
from duet.conductor.rigs import LinkedRig, Rig
from duet.instruments.profile import KeyboardProfile, RobotProfile, keyboard_profile, robot_profile
from duet.listener.recording import SCRIPT
from duet.listener.rig_ears import Hearing
from duet.music.pitch import PIANO_RANGE
from duet.music.song import Song, clamp_tempo
from duet.orchestrator.fitting import on_the_keys
from duet.orchestrator.performers import (
    Instruments,
    played_by_bots,
)
from duet.record import Mode
from duet.repertoire.songs import KIND as SONG
from duet.rig_sim.view import stage
from duet.studio.api.context import AppContext, Ctx
from duet.studio.api.errors import Problem
from duet.studio.api.rig import (
    DescribedBoard,
    SitePiano,
    carriage_instrument,
    greeting,
    own_carriage,
    own_rig,
)
from duet.studio.api.trial import at_its_tempo, plannable, sent_to_practise
from duet.studio.release import commit
from duet.teacher.grading import graded_record, summary

router = APIRouter()

BOARD = "/v1/live/board"  # whether a board answers: the status bar asks every few seconds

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


class ListenIn(BoardsIn):
    """The boards whose microphone listens, and how it is heard."""

    # as BoardsIn's, or PAGE: no board, the microphone of the device the page is open on
    link: str | None = Field(default=None, pattern=rf"^({BOARD_LINK}|serial://\S+|{PAGE})$")
    # one of GET /v1/live/inputs's hearings; none: DUET_HEARING
    hearing: Hearing | None = None


class LearnIn(BoardsIn):
    """A key to learn the sound of, on the boards: its MIDI pitch, a piano's."""

    pitch: int = Field(ge=PIANO_RANGE[0], le=PIANO_RANGE[1])


class RecordIn(BoardsIn):
    """A recording of the script on the boards: with the page's bottles sounding, or not."""

    with_bottles: bool = False


class SongIn(BoardsIn):
    """A song a practice would play on the boards: a stored song (``song_id``) or one sent
    with it (``song``, as POST /v1/songs/try gives it), which is tried as that route tries
    it and not stored; at a tempo, the pianist heard by ``input``."""

    song_id: str | None = None
    song: Song | None = None
    # how fast, as a share of the song's tempo (KeyGlow's 30-200%): slower to learn it
    tempo: float = Field(default=1.0, ge=0.3, le=2.0)
    input: str | None = None  # how the server hears the pianist (GET /v1/live/inputs)
    # how the rig's microphone is heard (GET /v1/live/inputs, hearings); none: DUET_HEARING
    hearing: Hearing | None = None
    # the site's piano the pianist plays, of a size (SITE_PIANOS); none: the keyboard the
    # song is written for. A board that lights the keys (``lights``) has its own piano's:
    # with one, a size is LIVE_INVALID.
    piano: SitePiano | None = None

    @model_validator(mode="after")
    def _one_song(self) -> SongIn:
        if (self.song_id is None) == (self.song is None):
            raise ValueError("a practice plays one song: give song_id or song")
        return self


class PlannedIn(SongIn):
    """A song a practice would play, and the board that would light the keys as it
    describes itself (``board`` of POST /v1/live/board; none: the keyboard profile's)."""

    board: DescribedBoard | None = None
    mode: Mode = "wait"  # the practice's: a microphone hears more keys in some


class PracticeIn(SongIn):
    """A practice of a song, in a mode."""

    mode: Mode
    take_over: bool = False  # stop the practice that plays, if one does, instead of refusing
    # light the pianist's next keys too, in a colour of their own (the Play page's "Show
    # next key")
    show_next: bool = False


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


class MarkIn(BaseModel):
    """What the page did while it records the script: lit a step (its index in the
    script), put the keys out, sounded a bottle (its MIDI pitch), or came to the end."""

    step: int | None = Field(default=None, ge=0, lt=len(SCRIPT))
    dark: bool = False
    bottle: int | None = Field(default=None, ge=0, le=127)
    done: bool = False

    @model_validator(mode="after")
    def _one(self) -> MarkIn:
        if [self.step is not None, self.dark, self.bottle is not None, self.done].count(True) != 1:
            raise ValueError("a mark is one of step, dark, bottle and done")
        return self


class BottleIn(BaseModel):
    """A virtual bottle the page struck while it only listens: its MIDI pitch, and when it
    sounded, as ``KeyIn`` has it."""

    bottle: int = Field(ge=0, le=127)
    at_ms: float | None = Field(default=None, ge=0)


STREAM_EVERY_S = 0.02


@router.get("/v1/live/rig")
def server_rig(ctx: Ctx, profile: str | None = None):
    """The rig a page draws: the one this server plays on, or a board's own whose carriage
    instrument is ``profile`` (a board that opened the page to practise with it)."""
    if profile is None:
        rig = own_rig(ctx)
        link, profile, robot = rig.rig.link, rig.profile, own_carriage(ctx)
    else:
        link, robot = None, carriage_instrument(profile, "LIVE_INVALID")
    return {"link": link, "profile": profile, **stage(robot, keyboard_profile())}


@router.get("/v1/live/inputs")
def live_inputs(ctx: Ctx, board: str = ""):
    """What a rig's own page may practise with; ``rig_microphone`` names the rig's
    microphone among them, which a page of a rig without one leaves out. ``browser`` and
    ``virtual`` name the two inputs only the site's pages ask for: a page's keys, and the
    virtual pianist. ``hearings``: the ways this server can hear the microphone of the
    ``board`` at that link (none: its own rig's), and ``hearing`` the one it uses unless a
    practice asks for another."""
    return {
        "inputs": ctx.live.for_rigs,
        "rig_microphone": RIG_MIC,
        "browser": BROWSER,
        "virtual": VIRTUAL,
        "hearings": ways_to_hear(board),
        "hearing": heard_where(board, ctx.live.hearing),
    }


@router.post("/v1/live", status_code=201)
def start_practice(ctx: Ctx, practice: PracticeIn):
    piano = _site_piano(practice)
    rig, robot = _rig(ctx, practice)
    playable, playing = _practised(ctx, practice, robot)
    started = ctx.live.start(
        playable,
        rig,
        robot,
        playing,
        practice.mode,
        practice.input,
        practice.take_over,
        lights=practice.lights,
        show_next=practice.show_next,
        hearing=practice.hearing,
        piano=piano,
    )
    return _begun(ctx, started)


@router.post("/v1/live/planned")
def planned(ctx: Ctx, asked: PlannedIn):
    """The song as a practice of it would plan it, before one starts: as its stream's
    ``{"planned"}`` gives it, without ``start_ms``, fitted onto the keys of ``board`` as
    the practice fits it. Nothing connects: only the carriage instrument the practice
    would play on is needed (as ``_rig`` chooses it)."""
    piano = _site_piano(asked)
    score, playing = _practised(ctx, asked, _carriage(ctx, asked))
    strip = asked.board.board("LIVE_INVALID").strip if asked.board is not None else None
    heard = _heard(ctx, asked) if asked.input == RIG_MIC else None
    score, playing, fit = on_the_keys(score, playing, strip, heard, piano)
    return planned_score(score, plannable(score, playing).planned, fit)


def _heard(ctx: Ctx, asked: PlannedIn) -> tuple[int, int]:
    """The keys the microphone on the boards hears in the practice ``asked`` for: the
    piano's own board's, else the rig's, heard as asked or the server's own way."""
    hearing = heard_where(asked.lights or asked.link or "", asked.hearing or ctx.live.hearing)
    return heard_in(asked.mode, hearing)


def _site_piano(asked: SongIn) -> KeyboardProfile | None:
    """The site's piano of the size asked for, on whose keys the pianist plays; None:
    the keys of the piano under the board, or the keyboard the song is written for. With
    the piano's own board (``lights``) the pianist plays its keys, and a size asked for is
    LIVE_INVALID."""
    if asked.piano is None:
        return None
    if asked.lights is not None:
        raise Problem(
            "LIVE_INVALID",
            f"the pianist plays the piano the board at {asked.lights} lights, "
            f"not the site's {asked.piano}",
        )
    return keyboard_profile(asked.piano)


def _practised(ctx: Ctx, asked: SongIn, robot: RobotProfile) -> tuple[Song, Instruments]:
    """The song a practice plays, at its tempo, repaired for the rig whose carriage is
    ``robot``, and what plays each part. Whether the rig can play it is asked at that
    tempo, of a stored song as of one sent; one sent must have a plan too
    (SONG_UNPLAYABLE), where a stored one is planned once it is fitted to the keys."""
    if asked.song is None:
        score = ctx.store.get(SONG, asked.song_id).data
    else:
        score = asked.song
        sent_to_practise(score, robot, ctx.guard)
    score = score.with_tempo(clamp_tempo(score.meta.tempo_bpm * asked.tempo))
    if asked.input is None and asked.lights is None:
        score = played_by_bots(score)  # nobody plays: the rig plays every part, the piano's too
    # (with the piano's own board, the pianist plays along by its lights, unheard)
    score, playing = at_its_tempo(score, robot)
    if asked.song is not None:
        plannable(score, playing)  # one sent that has no plan is refused, not started
    return score, playing


@router.post("/v1/live/listen", status_code=201)
def start_listening(ctx: Ctx, boards: ListenIn):
    """Hear the pianist through the microphone a practice on these boards would hear them
    with, until stopped; followed and stopped as a practice is. Through the page's own
    microphone (``PAGE``), the page sends its sound on the practice's stream
    (``_hear_sound``)."""
    if boards.link == PAGE:
        return _begun(ctx, ctx.live.listen_page(robot_profile(), boards.hearing))
    rig, robot = _rig(ctx, boards)
    return _begun(ctx, ctx.live.listen(rig, robot, boards.lights, boards.hearing))


@router.post("/v1/live/learn", status_code=201)
def start_learning(ctx: Ctx, key: LearnIn):
    """Learn how a key sounds on the piano the microphone a practice on these boards
    would hear: it lights, its press is heard, and its sound is kept for that board
    (``Practices.learn``); followed, stopped and refused as a practice is. On a site that
    keeps nothing sent to it, only for a board that dialed in, played with its key."""
    heard_by = key.lights or key.link  # the board whose microphone hears; None: the site's
    if ctx.read_only and (heard_by is None or not is_dialed(heard_by)):
        raise Problem("READ_ONLY", "this site learns only the keyboard of a rig that dialed in")
    rig, robot = _rig(ctx, key)
    return _begun(ctx, ctx.live.learn(rig, robot, key.pitch, key.lights))


@router.post("/v1/live/record", status_code=201)
def start_recording(ctx: Ctx, asked: RecordIn):
    """Record the script (duet.listener.recording) as the page plays it on these boards:
    the microphone's sound kept with when each step lit and each bottle sounded, as the
    page tells it on the practice's stream (``MarkIn``); followed, stopped and refused as
    a practice is. Kept in memory only, the last recording's, for an hour: ``GET
    /v1/live/{id}/recording`` gives it."""
    rig, robot = _rig(ctx, asked)
    return _begun(ctx, ctx.live.record(rig, robot, asked.with_bottles, asked.lights))


@router.get("/v1/live/{practice_id}/recording")
def recording(ctx: Ctx, practice_id: str):
    """A recording practice's sound and labels, once done, as one zip (``Recording``):
    the labels with the board's learned keyboard, if any, and the Hub's commit."""
    take = _practice(ctx, practice_id).take
    tape = take and take.tape  # read once: it may be forgotten meanwhile
    if tape is None:
        raise Problem("NOT_FOUND", f"practice {practice_id!r} has no recording (or no longer)")
    kept = tape.recording(
        with_bottles=take.with_bottles,
        device_id=take.device_id,
        robot=take.robot,
        keyboard=ctx.live.keyboards.sound(take.device_id),
        commit=commit(),
    )
    which = "keys-with-bottles" if take.with_bottles else "keys"
    name = f"duet-hearing-{which}-{take.device_id}-{practice_id}.zip"
    return Response(
        kept.to_zip(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


def _needs_a_page(practice: Practice) -> bool:
    """Whether it goes on only while a page follows it: the page plays the piano part, or
    is what the listening is for."""
    return practice.input == BROWSER or practice.mode is None


def _stop_unfollowed(ctx: AppContext, practice: Practice) -> Callable[[], None]:
    """Stops ``practice``, as no page follows it: nobody will press its keys, nor hears."""

    def stop() -> None:
        if not practice.over:
            ctx.live.stop(practice.id)

    return stop


def _begun(ctx: Ctx, practice: Practice) -> dict:
    """A practice just started, as the page that asked sees it, and is to follow it."""
    if _needs_a_page(practice):
        ctx.followers.expect(practice.id, _stop_unfollowed(ctx, practice))
    return _view(practice)


def _rig(ctx: Ctx, boards: BoardsIn) -> tuple[Rig, RobotProfile]:
    """The rig and its carriage instrument: the boards', or the site's own rig;
    refused for a board the site may not play."""
    if boards.link is not None:
        _may_play(ctx, boards.link, boards.rig_key)
    if boards.lights is not None:
        _may_play(ctx, boards.lights, boards.lights_key)
    if boards.link is None:
        return own_rig(ctx).rig, own_carriage(ctx)
    return LinkedRig(boards.link), _carriage(ctx, boards)


def _carriage(ctx: Ctx, boards: BoardsIn) -> RobotProfile:
    """The carriage instrument a practice on ``boards`` plays on: the site's own rig's
    without a link (its profile is the rig's, whatever is asked), else ``profile``, with
    the numbers the rig gives for itself."""
    if boards.link is None:
        return own_carriage(ctx)
    if boards.profile is None:
        raise Problem("LIVE_INVALID", "a rig's link needs its carriage instrument (profile)")
    robot = carriage_instrument(boards.profile, "LIVE_INVALID")
    return ctx.live.carriage_on(LinkedRig(boards.link), robot)


@router.post(BOARD)
def board_answers(ctx: Ctx, board: BoardIn):
    """Whether a board answers this server and who its firmware says it is, before a
    practice plays on it."""
    _may_play(ctx, board.link, board.key)
    robot = None if board.profile is None else carriage_instrument(board.profile, "LIVE_INVALID")
    return greeting(ctx.live, LinkedRig(board.link), robot)


def _may_play(ctx: Ctx, link: str, key: str | None) -> None:
    """Refuses a board this server may not play: one that dialed in, without its key; on a
    public server, any but its own rig and the boards that dialed in."""
    if is_dialed(link):
        if not ctx.rig_keys.admits(rig_id(link), key):
            raise Problem("RIG_KEY_INVALID", f"{link} is played only with its key")
    elif ctx.read_only and (ctx.rig is None or link != ctx.rig.link):
        # a public server: it does not connect wherever a visitor says
        raise Problem("READ_ONLY", "this site plays only on its own rig")


@router.get("/v1/live/{practice_id}")
def get_practice(ctx: Ctx, practice_id: str):
    return _view(_practice(ctx, practice_id))


@router.post("/v1/live/{practice_id}/stop")
def stop_practice(ctx: Ctx, practice_id: str):
    _practice(ctx, practice_id)
    return _view(ctx.live.stop(practice_id))


def _practice(ctx: Ctx, practice_id: str) -> Practice:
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
async def stream_practice(
    websocket: WebSocket,
    practice_id: str,
    watch: bool = False,
    from_: int = Query(0, alias="from", ge=0),
):
    """Follow a practice: the site sends its log as it grows (``PracticeLog``, whose
    methods give each kind of entry: what the Hub sent the rig and what it answered,
    what its hardware did, the keys heard and which microphone hears them, the song as
    it is played and where the practice is in it, each grade), from its start, its
    state as it changes (``{"practice": ...}``, with the teacher's summary at the end),
    and hears each key the pianist presses on the page (``{"press": pitch, "at_ms":
    when}``, KeyIn), or while it records the script, what the page does (MarkIn), or while
    it only listens, each virtual bottle the page strikes (BottleIn), while it is the
    latest stream to follow the practice. A page that
    played the piano part or only listened and leaves stops the practice, unless a new
    stream follows it within its grace (Followers). ``watch``: only watch it (the
    system check's page): no key is heard, and leaving stops nothing. ``from``: its log
    from that entry (a page that follows it again has heard the ones before)."""
    ctx = websocket.app.state.ctx
    await websocket.accept()
    try:
        practice = ctx.live.get(practice_id)
    except KeyError:
        await websocket.send_json({"error": {"code": "NOT_FOUND", "detail": practice_id}})
        await websocket.close()
        return

    def gone() -> None:
        ctx.followers.left(practice_id, websocket, _stop_unfollowed(ctx, practice))

    if _needs_a_page(practice) and not watch:
        ctx.followers.follow(practice_id, websocket)  # its keys are heard; leaving stops it
    keys = asyncio.create_task(_hear_keys(websocket, practice, ctx, gone))
    sent, state = from_, None
    try:
        while True:
            over = practice.over  # read first: every report before the end is sent below
            # Read before the log, which grows before the state changes: a state is sent
            # after every entry made before it (a page may stop reading at "done").
            # Once done, the record is there: it is set first.
            view = _view(practice) if practice.state != state else None
            for entry in practice.log[sent:]:
                await websocket.send_json(entry)
                sent += 1
            if view is not None:
                state = view["state"]
                await websocket.send_json({"practice": view})
            if over:
                break
            await asyncio.sleep(STREAM_EVERY_S)
        await websocket.close()
    except WebSocketDisconnect:
        pass  # it went away
    finally:
        keys.cancel()
        gone()


FRAME_AT = struct.Struct("<d")  # a sound frame's start: when it was heard, as KeyIn's at_ms
MOST_FRAME = 1 << 16  # bytes: over a second of sound


def _hear_sound(practice: Practice, frame: bytes) -> None:
    """A frame of the page's own microphone's sound, where that is what hears: when its
    first sample was heard (``FRAME_AT``), then the samples, 16-bit little-endian, at the
    rate a page is given (``PageSound``). What is no such frame is not heard."""
    pcm = frame[FRAME_AT.size :]
    if practice.sound is None or not pcm or len(pcm) % 2 or len(frame) > MOST_FRAME:
        return
    [at_ms] = FRAME_AT.unpack_from(frame)
    if math.isfinite(at_ms) and at_ms >= 0:
        practice.sound.put(pcm, practice.hub_us(at_ms))


async def _hear_keys(websocket: WebSocket, practice: Practice, ctx: AppContext, gone) -> None:
    """Hear the keys the page presses on its browser keyboard, or while it records
    the script what it does, or while it only listens the bottles it strikes,
    while the practice is followed on this stream, and notice
    when it goes away (``gone``)."""
    heard = KeyIn
    if practice.take is not None:
        heard = MarkIn
    elif practice.bottles is not None:
        heard = BottleIn
    while True:
        sent = await websocket.receive()
        if sent["type"] == "websocket.disconnect":
            gone()
            return
        if not ctx.followers.heard(practice.id, websocket):
            continue
        if sent.get("bytes") is not None:
            _hear_sound(practice, sent["bytes"])
            continue
        try:
            said = heard.model_validate_json(sent["text"])
        except ValidationError:
            continue  # not a key, nor a mark: nothing to hear
        if isinstance(said, MarkIn):  # stamped as it arrives, on the Hub's clock
            marked = said.model_dump()
            practice.take.marks.put(Mark(practice.clock.now_us(), **marked))
        elif isinstance(said, BottleIn):
            now_us = practice.clock.now_us()
            at_us = now_us if said.at_ms is None else practice.hub_us(said.at_ms)
            practice.bottles.put((at_us, said.bottle))
        else:
            at_us = None if said.at_ms is None else practice.hub_us(said.at_ms)
            practice.browser.press(said.press, said.velocity, at_us)
