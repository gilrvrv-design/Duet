"""Audio to MIDI (spec §5.14) and arrangements of what was heard."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, File, Form, Query, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, Field

from duet.music.song import Level
from duet.orchestrator.accompaniment import PIANIST_LEVEL
from duet.progress import Progress
from duet.repertoire.songs import add_song, with_melody, with_original
from duet.repertoire.storage import Entry
from duet.songwriter.audio.pipeline import Transcription, transcription_to_midi
from duet.songwriter.melody.kept import Tunes
from duet.songwriter.midi_io import arrange_midi_file, midi_bytes
from duet.studio.api.context import WRITES, AppContext, Ctx
from duet.studio.api.errors import Problem
from duet.studio.api.limits import AUDIO_BYTES, read_upload
from duet.studio.api.streams import progress_stream
from duet.studio.api.transcriber import transcribed
from duet.studio.api.trial import Making, tried
from duet.studio.api.views import heard_view, song_view, transcription_view
from duet.studio.jobs import Lane

router = APIRouter()


class ArrangementOptions(BaseModel):
    title: str | None = Field(None, max_length=200)


async def recording(file: UploadFile, rights_confirmed: bool) -> bytes:
    """An uploaded recording, once its sender says they may use it (spec FR-A11)."""
    if not rights_confirmed:
        raise Problem(
            "RIGHTS_NOT_CONFIRMED",
            "the right to use this audio is not confirmed (rights_confirmed)",
        )
    return await read_upload(file, AUDIO_BYTES)


@router.post("/v1/transcriptions", status_code=201, dependencies=WRITES)
async def create_transcription(
    ctx: Ctx,
    file: Annotated[UploadFile, File()],
    rights_confirmed: Annotated[bool, Form()],
    background: bool = False,
):
    data = await recording(file, rights_confirmed)

    def work(progress: Progress) -> dict:
        transcription = transcribed(ctx.transcriber, data, file.filename, progress)
        record = ctx.store.add("transcription", transcription, filename=file.filename)
        return transcription_view(record)

    if background:
        return ctx.run_or_submit("transcription", work, background=True)
    # Transcription takes a minute or so: keep it off the event loop.
    return await run_in_threadpool(ctx.run_or_submit, "transcription", work, False)


@router.post("/v1/transcriptions/try")
async def try_recording(
    ctx: Ctx,
    file: Annotated[UploadFile, File()],
    split: Annotated[Making, Form()] = "line",
    difficulty: Annotated[Level, Form()] = PIANIST_LEVEL,
    background: bool = False,
):
    """A recording transcribed, its MIDI made into the duet as ``POST /v1/songs/try``
    makes a file's (``split``: by the rules, by ChatGPT, as written, or for the piano
    alone), and tried on the server's rig; answered as it goes (duet.studio.api.streams),
    or with ``background`` as a job kept by nobody, as that route's. Nothing is stored: a
    page plays it by sending it with the practice, and keeps the MIDI heard (``midi``) to
    make the song another way from. As nothing is kept, no rights confirmation is asked
    for (FR-A11 is about recordings kept)."""
    data = await read_upload(file, AUDIO_BYTES)
    title = Path(file.filename or "recording").stem

    def work(progress: Progress) -> dict:
        transcription = arrangeable(transcribed(ctx.transcriber, data, file.filename, progress))
        progress("arranging", 0.95)
        midi = midi_bytes(transcription_to_midi(transcription))
        trial = tried(
            ctx, midi, title, split, difficulty, Tunes(), lambda stage, _: progress(stage, 0.95)
        )
        heard = {"heard": heard_view(transcription), "midi": base64.b64encode(midi).decode()}
        return {**trial, **heard}

    if background:
        return ctx.run_or_submit("transcription", work, background, kept=False, lane=Lane.HEARD)
    return progress_stream(work)


@router.get("/v1/transcriptions/{tid}")
def get_transcription(ctx: Ctx, tid: str):
    return transcription_view(ctx.store.get("transcription", tid))


@router.get("/v1/transcriptions/{tid}/midi")
def transcription_midi(ctx: Ctx, tid: str, quantize: Annotated[float, Query(ge=0, le=1)] = 1.0):
    midi = transcription_to_midi(ctx.store.get("transcription", tid).data, strength=quantize)
    return Response(midi_bytes(midi), media_type="audio/midi")


def arrangeable(heard: Transcription) -> Transcription:
    """A transcription to make duets of: one with no notes is SONG_UNPLAYABLE."""
    if not heard.notes:
        raise Problem("SONG_UNPLAYABLE", "the recording has no notes to arrange")
    return heard


def heard(ctx: AppContext, tid: str) -> Entry:
    """The stored transcription ``tid``, to make duets of (``arrangeable``)."""
    record = ctx.store.get("transcription", tid)
    arrangeable(record.data)
    return record


@router.post("/v1/transcriptions/{tid}/arrangements", status_code=201, dependencies=WRITES)
def create_arrangement(ctx: Ctx, tid: str, options: ArrangementOptions | None = None):
    """The transcription's MIDI (as GET .../midi sends it) arranged as MIDI import arranges
    a file with split=line (duet.songwriter.midi_io)."""
    options = options or ArrangementOptions()
    record = heard(ctx, tid)
    title = options.title or Path(record.meta.get("filename") or "Transcribed duet").stem
    midi = midi_bytes(transcription_to_midi(record.data))
    tunes = Tunes()
    arrangement, warnings = arrange_midi_file(midi, title=title, find=tunes.find)
    duet = add_song(
        ctx.store,
        arrangement.song,
        source="transcription",
        transcription=tid,
        warnings=warnings,
        **arrangement.record(),
        **with_original(midi),
        **with_melody(tunes),
    )
    return song_view(duet, ctx.guard)
