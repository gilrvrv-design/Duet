"""The architecture page: the system and firmware diagrams, as the docs draw them
(docs/images, made by tools/make_architecture_diagram.py), served from the checkout this
package is in, as the firmware lab serves the firmware's sources (the container copies
them in: Dockerfile)."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import HTMLResponse, Response

from duet.studio.api.errors import Problem
from duet.studio.api.pages import page

router = APIRouter()
IMAGES = Path(__file__).resolve().parents[5] / "docs" / "images"
DIAGRAMS = ("system-architecture", "firmware-objects")  # the ones the page shows


@router.get("/v1/architecture", response_class=HTMLResponse)
def architecture_page():
    return page("architecture.html", "/v1/architecture")


@router.get("/v1/architecture/{name}.svg")
def diagram(name: str):
    """One of the page's diagrams."""
    if name not in DIAGRAMS:
        raise Problem("NOT_FOUND", f"no diagram {name!r}: one of {', '.join(DIAGRAMS)}")
    headers = {"Cache-Control": "public, max-age=3600"}
    return Response(
        (IMAGES / f"{name}.svg").read_bytes(), media_type="image/svg+xml", headers=headers
    )
