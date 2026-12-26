"""The page for playing a duet with the server's rig: pick a song, play the piano part on
the page while the rig plays the bottles (``/v1/live/rig``, ``/v1/live/{id}/stream``), and
see the parts of the system a note goes through work (``WAY``)."""

from __future__ import annotations

import json
from functools import cache
from importlib import resources

from fastapi import APIRouter
from fastapi.responses import HTMLResponse, Response

from duet.rig_sim.view import SOUND_PLACEHOLDER, sound_js
from duet.studio.api.context import Ctx
from duet.studio.api.errors import Problem
from duet.studio.api.pages import own_scripts, page, shared_scripts
from duet.studio.api.rig import site_pianos
from duet.studio.architecture import FAULT_PART, LATE_US, NOTE_PARTS

router = APIRouter()
WAY_PLACEHOLDER = "/*DUET_WAY*/"
PIANOS_PLACEHOLDER = "/*DUET_PIANOS*/"
MELODY_ONLY_PLACEHOLDER = "/*DUET_MELODY_ONLY*/"
# The page's own script, by concern (play/), in this order: each uses what the ones before
# it declare.
PLAY_SCRIPTS = (
    "stage", "score", "wire", "way", "keys", "midi", "making", "songs", "compose", "practice",
)  # fmt: skip
# The parts a note goes through, which part each of the rig's faults is about, and how
# late a part may be.
WAY = {
    "parts": [{"key": p.key, "name": p.name, "what": p.what} for p in NOTE_PARTS],
    "faults": FAULT_PART,
    "late_ms": LATE_US / 1000,
}


@router.get("/", response_class=HTMLResponse)
def play_page(ctx: Ctx):
    return play_html(ctx.melody_only)


@cache
def play_html(melody_only: bool) -> str:
    """The Play page, put together once: none of its parts changes while the server runs.
    ``melody_only``: it offers no Difficulty but Melody."""
    return page(
        "play.html",
        "/",
        {
            SOUND_PLACEHOLDER: sound_js(),
            **shared_scripts("piano", "calls", "kept", "hearing"),
            **own_scripts("play", PLAY_SCRIPTS),
            WAY_PLACEHOLDER: json.dumps(WAY),  # in way.js: put in after it
            PIANOS_PLACEHOLDER: json.dumps(site_pianos()),  # in practice.js: likewise
            MELODY_ONLY_PLACEHOLDER: json.dumps(melody_only),  # in songs.js: likewise
        },
    )


PIANO = resources.files("duet.studio.api") / "piano"  # Salamander Grand: see its README


@router.get("/piano/{name}.mp3")
def piano_sample(name: str):
    """One of the page's piano recordings (C4, Ds4, Fs4, A4, ...)."""
    sample = PIANO / f"{name}.mp3"
    if not name.isalnum() or not sample.is_file():
        raise Problem("NOT_FOUND", f"no piano sample {name!r}")
    headers = {"Cache-Control": "public, max-age=86400"}
    return Response(sample.read_bytes(), media_type="audio/mpeg", headers=headers)
