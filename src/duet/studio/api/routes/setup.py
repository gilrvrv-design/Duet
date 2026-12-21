"""The connect page (``/v1/connect``): how to connect a rig, one section each. Its first puts
a rig on a new Wi-Fi, with a QR code that joins the rig's own setup network, drawn
here as inline SVG."""

from __future__ import annotations

from html import escape

import segno
from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from duet.protocol import JOIN_TIMEOUT_MS, SETUP_SSID
from duet.studio.api.pages import page

router = APIRouter()
PATH = "/v1/connect"
# The Wi-Fi join of an open network, as phones' cameras read it.
JOIN_SETUP = f"WIFI:T:nopass;S:{SETUP_SSID};;"


def qr_svg(content: str, title: str) -> str:
    """A QR code of ``content`` as inline SVG: black on white, with its quiet zone, sized by
    the page."""
    code = segno.make(content, micro=False)
    return code.svg_inline(dark="#000", light="#fff", omitsize=True, title=title)


@router.get(PATH, response_class=HTMLResponse)
def setup_page():
    return page(
        "setup.html",
        PATH,
        {
            "<!--DUET_SETUP_SSID-->": escape(SETUP_SSID),
            "<!--DUET_JOIN_SECONDS-->": str(JOIN_TIMEOUT_MS // 1000),
            "<!--DUET_JOIN_SETUP_QR-->": qr_svg(JOIN_SETUP, f"Join {SETUP_SSID}"),
        },
    )
