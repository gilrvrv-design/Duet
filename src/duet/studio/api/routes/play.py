"""The page for playing a duet with the server's rig: pick a song, play the piano part on
the page while the rig plays the bottles (``/v1/live/rig``, ``/v1/live/{id}/stream``), and
see the parts of the system a note goes through work (``WAY``)."""

from __future__ import annotations

import gzip
import json
from functools import cache
from importlib import resources

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, Response

from duet.rig_sim.view import SOUND_PLACEHOLDER, sound_js
from duet.studio.api.errors import Problem
from duet.studio.api.pages import own_scripts, page, shared_scripts
from duet.studio.architecture import FAULT_PART, LATE_US, NOTE_PARTS

router = APIRouter()
WAY_PLACEHOLDER = "/*DUET_WAY*/"
THREE_PLACEHOLDER = "/*DUET_THREE*/"
VENDOR = resources.files("duet.studio.api") / "vendor"  # libraries the pages load: see its README
THREE = "three-r128.min.js"  # three.js, for the Play page's view in 3D
# The page's own script, by concern (play/), in this order: each uses what the ones before
# it declare.
PLAY_SCRIPTS = (
    "stage", "score", "wire", "way", "keys", "midi", "making", "songs", "compose", "practice",
    "view3d", "score3d",
)  # fmt: skip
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
            **shared_scripts("piano", "calls", "kept", "hearing"),
            **own_scripts("play", PLAY_SCRIPTS),
            WAY_PLACEHOLDER: json.dumps(WAY),  # in way.js: put in after it
            THREE_PLACEHOLDER: json.dumps(f"/vendor/{THREE}"),  # in view3d.js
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


@cache
def three_js() -> tuple[bytes, bytes]:
    """three.js, as it is and gzipped: read and packed once."""
    raw = (VENDOR / THREE).read_bytes()
    return raw, gzip.compress(raw, 9)


@router.get(f"/vendor/{THREE}")
def three_script(request: Request):
    """three.js, which the Play page loads for its view in 3D, gzipped where the browser
    takes it. Its name carries its version, so a browser keeps it."""
    raw, packed = three_js()
    headers = {"Cache-Control": "public, max-age=31536000, immutable", "Vary": "Accept-Encoding"}
    if "gzip" in request.headers.get("accept-encoding", ""):
        headers["Content-Encoding"] = "gzip"
        return Response(packed, media_type="text/javascript", headers=headers)
    return Response(raw, media_type="text/javascript", headers=headers)
