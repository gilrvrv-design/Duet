"""The Hub's pages, each read from its file in this package with its shared parts put in:
the site's nav bar on every page (``nav.html``), and whatever else the page shares with
another (the rig's sound, what the firmware lab does)."""

from __future__ import annotations

from collections.abc import Mapping
from html import escape
from importlib import resources

PAGES = (  # (path, name): the nav bar, in order
    ("/", "Play"),
    ("/v1/firmware-lab", "Firmware lab"),
)
NAV_PLACEHOLDER = "<!--DUET_NAV-->"


def _text(name: str) -> str:
    return (resources.files("duet.studio.api") / name).read_text(encoding="utf-8")


def nav(current: str) -> str:
    """The nav bar, with the page at ``current`` marked."""
    links = "".join(
        f'<a href="{path}"{' aria-current="page"' if path == current else ""}>{escape(name)}</a>'
        for path, name in PAGES
    )
    return _text("nav.html").replace("<!--DUET_NAV_LINKS-->", links)


def page(file: str, path: str, parts: Mapping[str, str] | None = None) -> str:
    """The page in ``file``, served at ``path``, with its nav bar and each placeholder in
    ``parts`` replaced by its text."""
    html = _text(file).replace(NAV_PLACEHOLDER, nav(path))
    for placeholder, text in (parts or {}).items():
        html = html.replace(placeholder, text)
    return html
