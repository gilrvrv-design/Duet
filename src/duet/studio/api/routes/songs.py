"""The repertoire: songs, their versions and forks, and search (spec §5.9)."""

from __future__ import annotations

from functools import partial
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, File, Form, Query, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import Base64Bytes, BaseModel, Field, Json, ValidationError

from duet.conductor.link.limits import as_it_says
from duet.instruments.profile import RobotProfile, keyboard_profile, physical
from duet.music.song import MAX_LEVEL, MIN_LEVEL, Level, Song
from duet.orchestrator.accompaniment import PIANIST_LEVEL
from duet.orchestrator.fitting import for_the_rig
from duet.orchestrator.for_piano import PianoSplit, song_for_piano, with_the_bottles
from duet.orchestrator.performers import performers, repair_bots
from duet.orchestrator.planfile import BOARDS, BoardName, PlanError, plan_file
from duet.progress import Progress
from duet.repertoire import songs as repertoire
from duet.repertoire.songs import KIND as SONG
from duet.songwriter.compose.service import revise
from duet.songwriter.melody.kept import Melody, Tunes
from duet.songwriter.midi_io import read_piece, song_to_midi_bytes
from duet.songwriter.variations import VariationError, is_built_in, vary
from duet.studio.api.context import WRITES, AppContext, Ctx
from duet.studio.api.errors import Problem, composer_problems
from duet.studio.api.limits import MIDI_BYTES, read_upload, within
from duet.studio.api.rig import (
    DescribedBoard,
    carriage_instrument,
    own_carriage,
)
from duet.studio.api.trial import (
    Making,
    duet_from_midi,
    has_its_parts,
    midi_problems,
    not_too_long,
    trial_view,
    tried,
    try_on_the_rig,
)
from duet.studio.api.views import song_view, summary_view
from duet.studio.jobs import Lane

router = APIRouter()
MIDI = "audio/midi"
PLAN_FILE = "text/plain; charset=utf-8"  # one JSON object per line


class VariationIn(BaseModel):
    instruction: str = Field(min_length=1, max_length=500)


class RigIn(DescribedBoard):
    """The rig a song is for, as its /api/info says, and the instrument its carriage
    plays."""

    profile: str = Field(min_length=1, max_length=64)


class PlanIn(BaseModel):
    """A song sent to be planned (as POST /v1/songs/try gives it), the carriage instrument
    of the rig it is for (none: the server's rig's), and the board the plan is for: one
    as the firmware builds it, by name (``BOARDS``), or as it describes itself."""

    song: Song
    profile: str | None = Field(default=None, min_length=1, max_length=64)
    board: BoardName | DescribedBoard = "rig"


class PianoIn(BaseModel):
    """How a song's piano part is played: both hands, the left at ``difficulty``
    ("piano"), or the tune alone ("tune"); on the piano alone, or with ``bottles`` as
    written."""

    split: PianoSplit = "piano"
    difficulty: Level = PIANIST_LEVEL
    bottles: bool = False


class PianoSongIn(PianoIn):
    """A song sent to have its piano part made so (as POST /v1/songs/try gives it), and
    the MIDI file it was arranged from (base64), if its page has it: with the bottles, the
    left hand is chosen from it; and the ``melody`` its page keeps with it."""

    song: Song
    original: Base64Bytes | None = None
    melody: Melody = {}


class PublishIn(BaseModel):
    own_work: bool = False  # the user wrote this music or holds the rights


@router.get("/v1/songs")
def search_songs(
    ctx: Ctx,
    q: Annotated[str, Query(max_length=200)] = "",
    difficulty: Annotated[int | None, Query(ge=MIN_LEVEL, le=MAX_LEVEL)] = None,
    max_bars: Annotated[int | None, Query(ge=1)] = None,
    featured: bool | None = None,
    public: bool | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
):
    found = repertoire.search(ctx.store, q, difficulty, max_bars, featured, public, limit)
    return [summary_view(r) for r in found]


@router.post("/v1/songs", status_code=201, dependencies=WRITES)
def create_song(ctx: Ctx, song: dict):
    try:
        parsed = Song.model_validate(song)
    except ValidationError as exc:
        raise Problem("SONG_INVALID", str(exc)) from exc
    performers(parsed)  # every part has an instrument that its performer can play
    return song_view(repertoire.add_song(ctx.store, parsed, source="json"), ctx.guard)


def _title(file: UploadFile) -> str:
    return Path(file.filename or "imported").stem


@router.post("/v1/songs/import", status_code=201, dependencies=WRITES)
async def import_midi(
    ctx: Ctx,
    file: Annotated[UploadFile, File()],
    split: Annotated[Making, Form()] = "top",
    difficulty: Annotated[Level, Form()] = PIANIST_LEVEL,
):
    """A MIDI file as a stored duet: as written, or arranged, with what arranging it found;
    the rig that plays it fits it."""
    data = await read_upload(file, MIDI_BYTES)

    def work():
        tunes = Tunes()
        score, arrangement, warnings, _ = duet_from_midi(
            data, _title(file), split, difficulty, ctx.arranger, find=tunes.find
        )
        arranged = arrangement.record() if arrangement else {}
        song = arrangement.song if arrangement else score
        record = repertoire.add_song(
            ctx.store,
            song,
            source="midi",
            warnings=warnings,
            **arranged,
            **repertoire.with_original(data),
            **repertoire.with_melody(tunes),
        )
        return song_view(record, ctx.guard)

    return await run_in_threadpool(work)  # parsing must not block other requests


@router.post("/v1/songs/try")
async def try_midi(
    ctx: Ctx,
    file: Annotated[UploadFile, File()],
    split: Annotated[Making, Form()] = "top",
    difficulty: Annotated[Level, Form()] = PIANIST_LEVEL,
    melody: Annotated[Json[Melody] | None, Form()] = None,
    background: bool = False,
):
    """The duet a MIDI file makes, tried as a practice on the server's rig would play it
    (duet.studio.api.trial), and not stored: a page plays it by sending it with the
    practice. A file whose tune its page keeps comes with it (``melody``, as an earlier
    answer gave it), and it is not looked for again. ``background``: as a job kept by
    nobody (``JobRunner.submit``), so a page that lost its connection while ChatGPT wrote
    (a phone locked) follows it again."""
    data = await read_upload(file, MIDI_BYTES)

    def work(progress: Progress) -> dict:
        progress("arranging", 0.0)
        return tried(ctx, data, _title(file), split, difficulty, Tunes(melody), progress)

    lane = Lane.LONG if split == "chatgpt" else Lane.QUICK
    return await run_in_threadpool(
        ctx.run_or_submit, "arrangement", work, background, kept=False, lane=lane
    )


@router.post("/v1/songs/plan")
def plan_sent(ctx: Ctx, body: PlanIn):
    """A song that is not stored as a plan file, as ``duet plan`` writes it, for the
    board the page names, and stored nowhere."""
    not_too_long(body.song)
    if body.profile is None:
        robot = own_carriage(ctx)
    else:
        robot = carriage_instrument(body.profile, "PLAN_INVALID")
    return _plan(body.song, robot, body.board)


@router.post("/v1/songs/piano")
def sent_for_the_piano(ctx: Ctx, body: PianoSongIn):
    """A song that is not stored, its piano part made as ``song_for_the_piano`` makes a
    stored one's from the song: for a song whose original its page does not have (a
    composed one), or a duet."""
    not_too_long(body.song)
    original = within(body.original, MIDI_BYTES, "MIDI files") if body.original else None
    return _for_the_piano(ctx, body.song, body, original, Tunes(body.melody))


@router.get("/v1/songs/{song_id}")
def get_song(ctx: Ctx, song_id: str):
    return song_view(ctx.store.get(SONG, song_id), ctx.guard)


@router.delete("/v1/songs/{song_id}", status_code=204, dependencies=WRITES)
def delete_song(ctx: Ctx, song_id: str):
    ctx.store.delete(SONG, song_id)
    return Response(status_code=204)


@router.get("/v1/songs/{song_id}/midi")
def song_midi(ctx: Ctx, song_id: str):
    return Response(song_to_midi_bytes(ctx.store.get(SONG, song_id).data), media_type=MIDI)


@router.post("/v1/songs/{song_id}/plan")
def song_plan(ctx: Ctx, song_id: str, rig: RigIn):
    """The duet as a plan file for that rig (docs/device-api.md): repaired so its bots can
    play it, then compiled for the rig's channels. The rig's page stores it with
    PUT /api/setlist/<k> and plays it with no server."""
    score = ctx.store.get(SONG, song_id).data
    return _plan(score, carriage_instrument(rig.profile, "PLAN_INVALID"), rig)


@router.post("/v1/songs/{song_id}/piano")
def song_for_the_piano(ctx: Ctx, song_id: str, body: PianoIn):
    """The stored song with its piano part made as asked: with the bottles, from the duet,
    its left hand from the MIDI file it was arranged from where it has one
    (duet.orchestrator.for_piano.with_the_bottles); for the piano alone, from that file
    where it has one (its tune whole, as it was before it was shared
    out in a duet), else from the duet; tried as ``POST /v1/songs/try`` tries a file, and
    not stored: a page plays it by sending it with the practice."""
    song = ctx.store.get(SONG, song_id)
    original, tunes = repertoire.original(song), repertoire.melody(song)
    if original and not body.bottles:
        view = tried(ctx, original, song.data.meta.title, body.split, body.difficulty, tunes)
    else:
        view = _for_the_piano(ctx, song.data, body, original, tunes)
    repertoire.keep_melody(ctx.store, song, tunes)
    return view


def _for_the_piano(
    ctx: AppContext, song: Song, body: PianoIn, original: bytes | None, tunes: Tunes
) -> dict:
    if body.bottles:
        has_its_parts(song, own_carriage(ctx))  # before its parts are read: each has notes
        with midi_problems():
            piece = read_piece(original, tunes.find) if original else None
        score = with_the_bottles(song, body.split, body.difficulty, piece, find=tunes.find)
    else:
        score = song_for_piano(song, body.split, body.difficulty, find=tunes.find)
    return trial_view(try_on_the_rig(score, own_carriage(ctx), ctx.guard), [], tunes)


def _plan(score: Song, robot: RobotProfile, described: BoardName | DescribedBoard) -> Response:
    """The song repaired for the rig whose carriage is ``robot``, as a plan file for the
    board ``described`` (by name, or as it describes itself); what stops it is the problem
    PLAN_INVALID. A real board loads it, so in place of the virtual xylophone it is planned
    for the physical rig."""
    board = BOARDS[described] if isinstance(described, str) else described.board("PLAN_INVALID")
    try:
        robot = as_it_says(physical(robot), board.carriage)
    except ValueError as exc:
        raise Problem("PLAN_INVALID", f"the rig's carriage: {exc}") from exc
    try:
        repaired, _ = for_the_rig(score, robot)
        plan = plan_file(repaired.song, robot, keyboard_profile(), board)
    except PlanError as exc:
        raise Problem("PLAN_INVALID", str(exc)) from exc
    return Response(plan.text(), media_type=PLAN_FILE)


@router.post("/v1/songs/{song_id}/repair", status_code=201, dependencies=WRITES)
def repair_song(ctx: Ctx, song_id: str):
    song = ctx.store.get(SONG, song_id)
    result = repair_bots(song.data)
    record = repertoire.add_version(
        ctx.store, song_id, result.song, source="repair", **repertoire.same_music(song)
    )
    return {**song_view(record, ctx.guard), "changes": result.summary().splitlines()}


@router.post("/v1/songs/{song_id}/variations", status_code=201, dependencies=WRITES)
def create_variation(ctx: Ctx, song_id: str, body: VariationIn, background: bool = False):
    parent = ctx.store.get(SONG, song_id)

    def work(progress):
        edit = None
        try:
            with composer_problems():
                if not is_built_in(body.instruction):
                    edit = partial(
                        revise, composer=ctx.composer(), guard=ctx.guard, progress=progress
                    )
                score, note = vary(parent.data, body.instruction, edit=edit)
        except VariationError as exc:
            raise Problem("VARIATION_INVALID", str(exc)) from exc
        record = repertoire.add_version(
            ctx.store, song_id, score, source="variation", instruction=body.instruction, change=note
        )
        return song_view(record, ctx.guard)

    return ctx.run_or_submit("variation", work, background)


@router.get("/v1/songs/{song_id}/versions")
def song_versions(ctx: Ctx, song_id: str):
    return [summary_view(r) for r in repertoire.versions(ctx.store, song_id)]


@router.post("/v1/songs/{song_id}/publish", dependencies=WRITES)
def publish_song(ctx: Ctx, song_id: str, body: PublishIn | None = None):
    """Make a duet public (spec FR-B2, FR-C5, FR-A11)."""
    body = body or PublishIn()
    record = ctx.store.get(SONG, song_id)
    status = ctx.guard.check(record.data).status
    if status == "protected" and not body.own_work:
        raise Problem("COPYRIGHT_MATCH", "this melody matches a protected work")
    from_recording = record.meta.get("source") == "transcription"
    if from_recording and status != "public_domain" and not body.own_work:
        raise Problem(
            "RIGHTS_NOT_CONFIRMED",
            "an arrangement of a recording is shared only as the uploader's own work "
            "or of a public-domain tune",
        )
    record = ctx.store.update_meta(SONG, song_id, visibility="public", own_work=body.own_work)
    return song_view(record, ctx.guard)


@router.post("/v1/songs/{song_id}/fork", status_code=201, dependencies=WRITES)
def fork_song(ctx: Ctx, song_id: str):
    song = ctx.store.get(SONG, song_id)
    record = repertoire.add_song(
        ctx.store,
        song.data,
        source="fork",
        forked_from=song_id,
        **repertoire.same_music(song),
    )
    return song_view(record, ctx.guard)
