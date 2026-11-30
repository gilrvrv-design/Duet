"""The page for playing a duet with the server's rig: pick a song, play the piano part on
the page while the rig plays the bottles (``/v1/live/rig``, ``/v1/live/{id}/stream``)."""

from __future__ import annotations

from importlib import resources

from fastapi import APIRouter
from fastapi.responses import HTMLResponse, Response

from duet.rig_sim.view import SOUND_PLACEHOLDER, sound_js
from duet.studio.api.errors import Problem

router = APIRouter()


@router.get("/", response_class=HTMLResponse)
def play_page():
    page = (resources.files("duet.studio.api") / "play.html").read_text(encoding="utf-8")
    return page.replace(SOUND_PLACEHOLDER, sound_js())


PIANO = resources.files("duet.studio.api") / "piano"  # Salamander Grand: see its README


@router.get("/piano/{name}.mp3")
def piano_sample(name: str):
    """One of the page's piano recordings (C4, Ds4, Fs4, A4, ...)."""
    sample = PIANO / f"{name}.mp3"
    if not name.isalnum() or not sample.is_file():
        raise Problem("NOT_FOUND", f"no piano sample {name!r}")
    headers = {"Cache-Control": "public, max-age=86400"}
    return Response(sample.read_bytes(), media_type="audio/mpeg", headers=headers)
