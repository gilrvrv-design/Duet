"""The microphone test (``/v1/mic``): the board whose microphone a practice hears the
pianist with listens, as in a practice (``POST /v1/live/listen``), and each note it hears
lights on a piano on the page. A test tool, out of the nav bar; the Play page links to it
when a board with a microphone opened it."""

from __future__ import annotations

import json
from functools import cache

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from duet.instruments.profile import keyboard_profile, robot_profile
from duet.music.pitch import HEARD_RANGE
from duet.rig_sim.view import stage
from duet.studio.api.pages import page
from duet.studio.api.routes.play import CALLS_PLACEHOLDER, PIANO_PLACEHOLDER, calls_js, piano_js

router = APIRouter()
PATH = "/v1/mic"
KEYS_PLACEHOLDER = "/*DUET_MIC_KEYS*/"


def keys() -> dict:
    """The piano the page draws, as the Play page draws it (``stage``'s piano: its lowest
    and highest key, and where each key is), and the keys a microphone names (the lowest
    and highest), as MIDI pitches."""
    return {
        "piano": stage(robot_profile(), keyboard_profile())["piano"],
        "heard": list(HEARD_RANGE),
    }


@router.get(PATH, response_class=HTMLResponse)
def mic_page():
    return mic_html()


@cache
def mic_html() -> str:
    """The microphone test's page, put together once: none of its parts changes while the
    server runs."""
    parts = {
        # its keys' names; nothing is played: the microphone would hear it
        PIANO_PLACEHOLDER: piano_js(),
        CALLS_PLACEHOLDER: calls_js(),
        KEYS_PLACEHOLDER: json.dumps(keys()),
    }
    return page("mic.html", PATH, parts)
