"""The microphone test (``/v1/mic``): the board whose microphone a practice hears the
pianist with listens, as in a practice (``POST /v1/live/listen``), and each note it hears
lights on a piano on the page, named the way chosen there (``hearing.js``), which the
practices this browser starts then use. It also learns the piano's own sound, key by key (``POST
/v1/live/learn``), which practices then hear it by, and shows and forgets what was learned
(``/v1/mic/keyboards/{device_id}``). A test tool, out of the nav bar; the Play page links
to it when a board with a microphone opened it. It also records a fixed script on the
board's piano, with or without virtual bottles sounding (``POST /v1/live/record``), for
``duet hearing-check`` to score the listeners on."""

from __future__ import annotations

import json
from functools import cache

from fastapi import APIRouter
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from duet.conductor.microphone import PAGE
from duet.conductor.practice_log import key_view
from duet.instruments.profile import keyboard_profile, robot_profile
from duet.listener.keyboard import KeyboardSound
from duet.listener.recording import script_view
from duet.listener.rig_ears import PageSound
from duet.music.pitch import HEARD_RANGE
from duet.rig_sim.audio import SCRIPTED_PIANIST
from duet.rig_sim.view import SOUND_PLACEHOLDER, sound_js, stage
from duet.studio.api.context import Ctx
from duet.studio.api.errors import Problem
from duet.studio.api.pages import page
from duet.studio.api.routes.play import (
    CALLS_PLACEHOLDER,
    HEARING_PLACEHOLDER,
    KEPT_PLACEHOLDER,
    PIANO_PLACEHOLDER,
    calls_js,
    hearing_js,
    kept_js,
    piano_js,
)

router = APIRouter()
PATH = "/v1/mic"
KEYS_PLACEHOLDER = "/*DUET_MIC_KEYS*/"
SCRIPT_PLACEHOLDER = "/*DUET_MIC_SCRIPT*/"
KEYBOARD = "/v1/mic/keyboards/{device_id}"


class ForgetIn(BaseModel):
    """Who asks to forget a keyboard: for a rig that dialed in, its key."""

    key: str | None = Field(default=None, max_length=128)


def keys() -> dict:
    """The piano the page draws, as the Play page draws it (``stage``'s piano: its lowest
    and highest key, and where each key is), and the keys a microphone names (the lowest
    and highest) and the bottles, as MIDI pitches;
    and how many samples a second of its own microphone the page sends,
    and the link that asks for it (``PAGE``); and what the
    virtual pianist plays, from when the microphone listens."""
    return {
        "piano": stage(robot_profile(), keyboard_profile())["piano"],
        "heard": list(HEARD_RANGE),
        "bottles": robot_profile().pitches,
        "rate": PageSound().rate,
        "page": PAGE,
        "scripted": [{"pitch": p, "at_ms": round(s * 1000)} for p, s in SCRIPTED_PIANIST],
    }


def script() -> dict:
    """The Record step's script, as the page plays it (``script_view``), and how long a
    bottle rings (s), as the Play page sounds it."""
    return {**script_view(), "decay_s": robot_profile().sound.decay_ms / 1000}


@router.get(PATH, response_class=HTMLResponse)
def mic_page():
    return mic_html()


@cache
def mic_html() -> str:
    """The microphone test's page, put together once: none of its parts changes while the
    server runs."""
    parts = {
        # its keys' names; no key is played: the microphone would hear it
        PIANO_PLACEHOLDER: piano_js(),
        CALLS_PLACEHOLDER: calls_js(),
        KEPT_PLACEHOLDER: kept_js(),
        HEARING_PLACEHOLDER: hearing_js(),
        SOUND_PLACEHOLDER: sound_js(),  # the bottles a recording with bottles sounds
        KEYS_PLACEHOLDER: json.dumps(keys()),
        SCRIPT_PLACEHOLDER: json.dumps(script()),
    }
    return page("mic.html", PATH, parts)


@router.get(KEYBOARD)
def learned_keyboard(ctx: Ctx, device_id: str):
    """What was learned of the piano the board ``device_id``'s microphone hears: each key
    learned, by MIDI pitch, as ``key_view`` gives it (none: nothing learned)."""
    return keyboard_view(device_id, ctx.live.keyboards.sound(device_id) or KeyboardSound())


@router.post(KEYBOARD + "/forget")
def forget_keyboard(ctx: Ctx, device_id: str, asking: ForgetIn):
    """Forget all that was learned of that piano: it is heard as a typical piano again.
    A rig that dialed in only with its key, as it is played; on a site that keeps nothing
    sent to it, only such a rig."""
    admitted = ctx.rig_keys.admits(device_id, asking.key)
    if ctx.read_only and not admitted:
        raise Problem("READ_ONLY", "this site forgets only a dialed rig's keyboard, with its key")
    if device_id in ctx.rig_keys.keys and not admitted:
        raise Problem("RIG_KEY_INVALID", "a dialed rig's keyboard is forgotten only with its key")
    ctx.live.keyboards.forget(device_id)
    return keyboard_view(device_id, KeyboardSound())


def keyboard_view(device_id: str, keyboard: KeyboardSound) -> dict:
    return {
        "device_id": device_id,
        "keys": {str(p): key_view(k) for p, k in sorted(keyboard.keys.items())},
    }
