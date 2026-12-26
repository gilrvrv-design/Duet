"""Composing with the LLM (spec §5.1): stored, or tried for the rig and kept by the page."""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from duet.orchestrator.for_piano import find_tunes
from duet.progress import Progress
from duet.repertoire.songs import add_song
from duet.songwriter.compose import CompositionRequest, compose
from duet.songwriter.melody.kept import Tunes
from duet.studio.api.arranger import ROUNDS
from duet.studio.api.context import WRITES, AppContext, Ctx
from duet.studio.api.errors import composer_problems
from duet.studio.api.rig import own_carriage
from duet.studio.api.trial import trial_view, try_on_the_rig
from duet.studio.api.views import song_view

router = APIRouter()
DESCRIBED_BARS = 16  # a described song: long enough to practise, quick to write
# A described song's piano part is its tune over a light left hand (prompts.STYLE): two
# notes at once at most, at a beginner's pace, on the keys from C3 to C6.
DESCRIBED_LEVEL = 3
DESCRIBED_RANGE = ("C3", "C6")


class Description(BaseModel):
    """A song described in a few words."""

    model_config = ConfigDict(extra="forbid")

    prompt: str = Field(min_length=1, max_length=300)


def run_composition(ctx: AppContext, request: CompositionRequest, progress: Progress) -> dict:
    with composer_problems():
        result = compose(request, ctx.composer(), progress=progress, guard=ctx.guard)
    record = add_song(
        ctx.store,
        result.song,
        source="composition",
        explanation=result.explanation,
        rounds=result.rounds,
        repairs=[str(c) for c in result.repairs],
        warnings=result.warnings,
    )
    return song_view(record, ctx.guard)


@router.post("/v1/compositions", status_code=201, dependencies=WRITES)
def create_composition(ctx: Ctx, request: CompositionRequest, background: bool = False):
    return ctx.run_or_submit("composition", lambda p: run_composition(ctx, request, p), background)


@router.post("/v1/compositions/try", status_code=202)
def try_description(ctx: Ctx, description: Description):
    """The duet a description makes, composed and tried on the server's rig as
    ``POST /v1/songs/try`` tries a file, and not stored: a page plays it by sending it with
    the practice. A job kept by nobody (``JobRunner.submit``), so a page that lost its
    connection (a phone locked) follows it again, and the song is composed once; with as
    few rounds as ChatGPT arranges in: each is paid for."""
    with composer_problems():
        composer = ctx.composer()  # before the stream: no key, or no budget, is the answer
    request = CompositionRequest(
        prompt=description.prompt,
        difficulty=DESCRIBED_LEVEL,
        bars=DESCRIBED_BARS,
        pianist_range=DESCRIBED_RANGE,
    )

    def work(progress: Progress) -> dict:
        with composer_problems():
            result = compose(
                request, composer, progress=progress, guard=ctx.guard, max_rounds=ROUNDS
            )
        trial = try_on_the_rig(result.song, own_carriage(ctx), ctx.guard)
        composed = {"rounds": result.rounds, "explanation": result.explanation}
        tunes = Tunes()
        find_tunes(result.song, tunes.find, alone=True)
        return {**trial_view(trial, result.warnings, tunes), "composed": composed}

    return ctx.run_or_submit("composition", work, background=True, kept=False)
