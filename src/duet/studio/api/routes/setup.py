"""The setup page (``/v1/setup``): how to set up the system, one section each. Its first puts
a rig on a new Wi-Fi, with a QR code that joins the rig's own setup network, drawn
here as inline SVG."""

from __future__ import annotations

import segno
from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from duet.protocol import JOIN_TIMEOUT_MS, SETUP_SSID
from duet.studio.api.pages import page

router = APIRouter()
PATH = "/v1/setup"
# The Wi-Fi join of an open network, as phones' cameras read it.
JOIN_SETUP = f"WIFI:T:nopass;S:{SETUP_SSID};;"


def join_qr() -> str:
    """The QR code that joins the setup network, as inline SVG: black on white, with its
    quiet zone, sized by the page."""
    code = segno.make(JOIN_SETUP, micro=False)
    return code.svg_inline(dark="#000", light="#fff", omitsize=True, title=f"Join {SETUP_SSID}")


# The page's parts, the same for every request.
PARTS = {
    "<!--DUET_SETUP_SSID-->": SETUP_SSID,
    "<!--DUET_JOIN_SECONDS-->": str(JOIN_TIMEOUT_MS // 1000),
    "<!--DUET_JOIN_SETUP_QR-->": join_qr(),
}


@router.get(PATH, response_class=HTMLResponse)
def setup_page():
    return page("setup.html", PATH, PARTS)
