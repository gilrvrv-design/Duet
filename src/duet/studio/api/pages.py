"""The Hub's pages, each read from its file in this package with its shared parts put in:
the status bar at the top of every page (``status_bar.html``: what runs here, and whether
the rig answers), the site's nav bar on every page (``nav.html``), the look of the
engineering pages (``lab_style.html``) and what theirs and the Play page's share
(``look.css``), the working diagram where a page draws one
(``working_diagram.html``), and whatever else a page shares with another (the rig's
sound, what the firmware lab does)."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from functools import cache
from html import escape
from importlib import resources
from typing import Literal

import duet

PAGES = (  # (path, name): the nav bar, in order
    ("/", "Play"),
    ("/v1/mic", "Microphone"),
    ("/v1/setup", "Setup"),
    ("/v1/firmware-lab", "Firmware lab"),
    ("/v1/system-check", "System check"),
    ("/v1/how", "How it works"),
)
NAV_PLACEHOLDER = "<!--DUET_NAV-->"
LAB_STYLE_PLACEHOLDER = "<!--DUET_LAB_STYLE-->"
LOOK_PLACEHOLDER = "/*DUET_LOOK*/"
DIAGRAM_PLACEHOLDER = "<!--DUET_WORKING_DIAGRAM-->"
# Where the status bar goes: first in the body, or, in a page without a <body> tag (a
# firmware test's view, a standalone file), before its content.
STATUS_BAR_AT = re.compile(r'<body[^>]*>|(?=<div class="wrap">)')


@cache
def _text(name: str) -> str:
    """The file ``name`` in this package, read once: it does not change while the server
    runs."""
    return (resources.files("duet.studio.api") / name).read_text(encoding="utf-8")


def nav(current: str) -> str:
    """The nav bar, with the page at ``current`` marked."""
    links = "".join(
        f'<a href="{path}"{' aria-current="page"' if path == current else ""}>{escape(name)}</a>'
        for path, name in PAGES
    )
    return _text("nav.html").replace("<!--DUET_NAV_LINKS-->", links)


def with_status_bar(html: str) -> str:
    """The page ``html`` with the status bar at its top, and the source's link put in."""
    bar = _text("status_bar.html")
    for placeholder, script in shared_scripts("kept", "boards").items():
        bar = bar.replace(placeholder, script)
    html = STATUS_BAR_AT.sub(lambda at: at.group(0) + bar, html, count=1)
    return html.replace(duet.REPO_PLACEHOLDER, duet.REPO_URL)


# The scripts pages share, each a file of its name: ``piano`` (``piano.load()`` and
# ``piano.press(pitch, vel)``: recordings played through the rig's sound; and its keys'
# names), ``calls`` (the calls to the Hub, a problem and a practice's state in words),
# ``kept`` (what a page keeps in the browser between visits), ``boards`` (the boards a page
# is linked to) and ``hearing`` (the ways a microphone hears the piano, in words, and the
# one chosen).
Shared = Literal["piano", "calls", "kept", "boards", "hearing"]


def shared_scripts(*names: Shared) -> dict[str, str]:
    """Those scripts, each by its placeholder (``/*DUET_CALLS*/``)."""
    return {f"/*DUET_{name.upper()}*/": _text(f"{name}.js") for name in names}


def own_scripts(of: str, concerns: Iterable[str]) -> dict[str, str]:
    """A page's own script, by concern: each a file in the folder ``of``, by its placeholder
    (``/*DUET_PLAY_STAGE*/``: play/stage.js)."""
    return {f"/*DUET_{of.upper()}_{c.upper()}*/": _text(f"{of}/{c}.js") for c in concerns}


def page(file: str, path: str, parts: Mapping[str, str] | None = None) -> str:
    """The page in ``file``, served at ``path``, with the status bar, its nav bar, the
    engineering pages' look and the working diagram where it asks for them, and each
    placeholder in ``parts`` replaced by its text."""
    html = with_status_bar(_text(file)).replace(NAV_PLACEHOLDER, nav(path))
    html = html.replace(LAB_STYLE_PLACEHOLDER, _text("lab_style.html"))
    html = html.replace(LOOK_PLACEHOLDER, _text("look.css"))
    html = html.replace(DIAGRAM_PLACEHOLDER, _text("working_diagram.html"))
    for placeholder, text in (parts or {}).items():
        html = html.replace(placeholder, text)
    return html
