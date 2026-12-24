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
from duet.studio.api.errors import Problem
from duet.studio.api.pages import page
from duet.studio.architecture import FAULT_PART, LATE_US, NOTE_PARTS

router = APIRouter()
WAY_PLACEHOLDER = "/*DUET_WAY*/"
PIANO_PLACEHOLDER = "/*DUET_PIANO*/"
CALLS_PLACEHOLDER = "/*DUET_CALLS*/"
KEPT_PLACEHOLDER = "/*DUET_KEPT*/"
HEARING_PLACEHOLDER = "/*DUET_HEARING*/"
# The page's own script, by concern, each a file in play/ put in at its placeholder
# (/*DUET_PLAY_STAGE*/, ...), in this order: each uses what the ones before it declare.
PLAY_SCRIPTS = ("stage", "score", "wire", "way", "keys", "midi", "songs", "compose", "practice")
# The parts a note goes through, which part each of the rig's faults is about, and how
# late a part may be.
WAY = {
    "parts": [{"key": p.key, "name": p.name, "what": p.what} for p in NOTE_PARTS],
    "faults": FAULT_PART,
    "late_ms": LATE_US / 1000,
}


@router.get("/", response_class=HTMLResponse)
def play_page():
    return play_html()


@cache
def play_html() -> str:
    """The Play page, put together once: none of its parts changes while the server runs."""
    return page(
        "play.html",
        "/",
        {
            SOUND_PLACEHOLDER: sound_js(),
            PIANO_PLACEHOLDER: piano_js(),
            CALLS_PLACEHOLDER: calls_js(),
            KEPT_PLACEHOLDER: kept_js(),
            HEARING_PLACEHOLDER: hearing_js(),
            **{f"/*DUET_PLAY_{name.upper()}*/": play_js(name) for name in PLAY_SCRIPTS},
            WAY_PLACEHOLDER: json.dumps(WAY),  # in way.js: put in after it
        },
    )


PIANO = resources.files("duet.studio.api") / "piano"  # Salamander Grand: see its README


def calls_js() -> str:
    """The pages' calls to the Hub: ``api``, ``answered``, ``streamed`` and ``stream``, a
    problem and a practice's state in words, and the board a page was given."""
    return (resources.files("duet.studio.api") / "calls.js").read_text(encoding="utf-8")


def play_js(name: str) -> str:
    """One part of the Play page's script (``PLAY_SCRIPTS``)."""
    return (resources.files("duet.studio.api") / "play" / f"{name}.js").read_text(encoding="utf-8")


def kept_js() -> str:
    """What the pages keep in the browser between visits: ``kept.get`` and ``kept.set``."""
    return (resources.files("duet.studio.api") / "kept.js").read_text(encoding="utf-8")


def hearing_js() -> str:
    """The ways a microphone hears the piano, in words, and the one kept as chosen:
    ``HEARINGS``, ``HEARING_KEPT``, ``micInputs`` and ``defaultHearing``."""
    return (resources.files("duet.studio.api") / "hearing.js").read_text(encoding="utf-8")


def piano_js() -> str:
    """The pages' piano, ``piano.load()`` and ``piano.press(pitch, vel)``: the recordings
    below, played through the rig's sound (``sound_js``); and its keys' names
    (``nameOf``, ``midiOf``, ``black``)."""
    return (resources.files("duet.studio.api") / "piano.js").read_text(encoding="utf-8")


@router.get("/piano/{name}.mp3")
def piano_sample(name: str):
    """One of the page's piano recordings (C4, Ds4, Fs4, A4, ...)."""
    sample = PIANO / f"{name}.mp3"
    if not name.isalnum() or not sample.is_file():
        raise Problem("NOT_FOUND", f"no piano sample {name!r}")
    headers = {"Cache-Control": "public, max-age=86400"}
    return Response(sample.read_bytes(), media_type="audio/mpeg", headers=headers)
