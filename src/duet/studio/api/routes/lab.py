"""The arranging lab (``/v1/arrange-lab``): ChatGPT arranging a piece in words edited on
the page, each try scored and heard at once, so the words that make good duets are found
without a deploy for each (docs/design/arranging.md). A piece is read once, from a MIDI
file or a recording, and kept by the page; the server keeps nothing. Tries have their own
budget an hour, apart from MIDI import's (duet.studio.api.arranger)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, ConfigDict, Field

from duet.music.song import Level, Song
from duet.orchestrator.accompaniment import PIANIST_LEVEL
from duet.progress import Progress
from duet.rig_sim.view import SOUND_PLACEHOLDER, sound_js
from duet.songwriter.audio.pipeline import transcription_to_midi
from duet.songwriter.compose.arranging import (
    ARRANGING,
    ARRANGING_STYLE,
    ArrangingPrompts,
    arranged_part,
)
from duet.songwriter.compose.chatgpt import Effort
from duet.songwriter.compose.faithful import arrangement_scores
from duet.songwriter.midi_io import Source, read_with_tune
from duet.studio.api.context import Ctx
from duet.studio.api.errors import composer_problems
from duet.studio.api.limits import MIDI_BYTES, read_upload
from duet.studio.api.pages import page
from duet.studio.api.rig import own_carriage, repaired_for_the_rig
from duet.studio.api.routes.play import (
    CALLS_PLACEHOLDER,
    KEPT_PLACEHOLDER,
    PIANO_PLACEHOLDER,
    calls_js,
    kept_js,
    piano_js,
)
from duet.studio.api.routes.transcriptions import arrangeable, recording
from duet.studio.api.streams import progress_stream
from duet.studio.api.transcriber import transcribed
from duet.studio.api.trial import midi_problems, not_too_long

router = APIRouter()
PATH = "/v1/arrange-lab"
PROMPTS_PLACEHOLDER = "/*DUET_LAB_PROMPTS*/"
WORDS = 8000  # the most characters in each of a try's texts


class Try(BaseModel):
    """One try: the piece as written, the pianist's level, and the words."""

    model_config = ConfigDict(extra="forbid")

    piece: Song
    difficulty: Level = PIANIST_LEVEL
    style: str = Field(ARRANGING_STYLE, min_length=1, max_length=WORDS)
    instructions: str = Field(ARRANGING, min_length=1, max_length=WORDS)
    effort: Effort | None = None  # how hard ChatGPT thinks; None: as on Play


@router.get(PATH, response_class=HTMLResponse)
def lab_page():
    words = {"style": ARRANGING_STYLE, "instructions": ARRANGING}
    return page(
        "arrange_lab.html",
        PATH,
        {
            SOUND_PLACEHOLDER: sound_js(),
            PIANO_PLACEHOLDER: piano_js(),
            CALLS_PLACEHOLDER: calls_js(),
            KEPT_PLACEHOLDER: kept_js(),
            PROMPTS_PLACEHOLDER: json.dumps(words).replace("</", "<\\/"),
        },
    )


@router.post(f"{PATH}/pieces/midi")
async def piece_from_midi(file: Annotated[UploadFile, File()]):
    """A MIDI file as written: the piece ChatGPT is given."""
    data = await read_upload(file, MIDI_BYTES)
    return as_written(data, _title(file))


@router.post(f"{PATH}/pieces/recording")
async def piece_from_recording(
    ctx: Ctx, file: Annotated[UploadFile, File()], rights_confirmed: Annotated[bool, Form()]
):
    """A recording transcribed (its tune alone), as written: what the Play page gives
    ChatGPT for a recording. Answered as it goes (duet.studio.api.streams)."""
    data = await recording(file, rights_confirmed)

    def work(progress: Progress) -> dict:
        heard = arrangeable(transcribed(ctx.transcriber, data, file.filename, progress))
        return as_written(transcription_to_midi(heard), _title(file))

    return progress_stream(work)


@router.post(f"{PATH}/tries")
async def try_words(ctx: Ctx, attempt: Try):
    """The piece arranged by ChatGPT in the try's words, repaired for the rig as Play
    would, with its scores (``arrangement_scores``), the rounds it took and what each
    round sent back. Answered as it goes."""
    not_too_long(attempt.piece)  # each note is paid for, in every round sent to ChatGPT
    robot = own_carriage(ctx)
    prompts = ArrangingPrompts(attempt.style, attempt.instructions)

    def work(progress: Progress) -> dict:
        with composer_problems():
            result = ctx.lab_arranger.arrange(
                attempt.piece, attempt.difficulty, prompts, progress, attempt.effort
            )
        repaired, _ = repaired_for_the_rig(result.song, robot)
        return {
            "song": repaired.song.to_dict(),
            "scores": arrangement_scores(arranged_part(attempt.piece), result.song),
            "rounds": result.rounds,
            "feedback": result.feedback,
            "repairs": len(result.repairs) + len(repaired.changes),
            "explanation": result.explanation,
            "warnings": result.warnings,
        }

    return progress_stream(work)


def as_written(data: Source, title: str) -> dict:
    """The piece in ``data`` as written, and what reading it ignored."""
    with midi_problems():
        piece, warnings = read_with_tune(data, title=title)
    return {"piece": piece.to_dict(), "warnings": warnings}


def _title(file: UploadFile) -> str:
    return Path(file.filename or "piece").stem
