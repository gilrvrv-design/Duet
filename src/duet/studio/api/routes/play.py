"""The page for playing a duet with the server's rig: pick a song, play the piano part on
the page while the rig plays the bottles (``/v1/live/rig``, ``/v1/live/{id}/stream``)."""

from __future__ import annotations

from importlib import resources

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from duet.rig_sim.view import SOUND_PLACEHOLDER, sound_js

router = APIRouter()


@router.get("/", response_class=HTMLResponse)
def play_page():
    page = (resources.files("duet.studio.api") / "play.html").read_text(encoding="utf-8")
    return page.replace(SOUND_PLACEHOLDER, sound_js())
