"""The Hub's pages, each read from its file in this package with its shared parts put in:
the status bar at the top of every page (``status_bar.html``: what runs here, and whether
the rig answers), the site's nav bar on every page (``nav.html``), the look of the
engineering pages (``lab_style.html``), the working diagram where a page draws one
(``working_diagram.html``), and whatever else a page shares with another (the rig's
sound, what the firmware lab does)."""

from __future__ import annotations

import re
from collections.abc import Mapping
from functools import cache
from html import escape
from importlib import resources

import duet

PAGES = (  # (path, name): the nav bar, in order
    ("/", "Play"),
    ("/v1/mic", "Microphone"),
    ("/v1/setup", "Setup"),
    ("/v1/firmware-lab", "Firmware lab"),
    ("/v1/system-check", "System check"),
    ("/v1/how", "How it works"),
)
# The pages that take a board from the address (calls.js boardGiven): between them, the
# nav keeps it, so the board a page was opened from stays chosen.
BOARD_PAGES = {"/", "/v1/mic"}
NAV_PLACEHOLDER = "<!--DUET_NAV-->"
LAB_STYLE_PLACEHOLDER = "<!--DUET_LAB_STYLE-->"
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
        f'<a href="{path}"{" data-board" if path in BOARD_PAGES else ""}'
        f"{' aria-current="page"' if path == current else ''}>{escape(name)}</a>"
        for path, name in PAGES
    )
    return _text("nav.html").replace("<!--DUET_NAV_LINKS-->", links)


def with_status_bar(html: str) -> str:
    """The page ``html`` with the status bar at its top, and the source's link put in."""
    bar = _text("status_bar.html")
    html = STATUS_BAR_AT.sub(lambda at: at.group(0) + bar, html, count=1)
    return html.replace(duet.REPO_PLACEHOLDER, duet.REPO_URL)


def page(file: str, path: str, parts: Mapping[str, str] | None = None) -> str:
    """The page in ``file``, served at ``path``, with the status bar, its nav bar, the
    engineering pages' look and the working diagram where it asks for them, and each
    placeholder in ``parts`` replaced by its text."""
    html = with_status_bar(_text(file)).replace(NAV_PLACEHOLDER, nav(path))
    html = html.replace(LAB_STYLE_PLACEHOLDER, _text("lab_style.html"))
    html = html.replace(DIAGRAM_PLACEHOLDER, _text("working_diagram.html"))
    for placeholder, text in (parts or {}).items():
        html = html.replace(placeholder, text)
    return html
