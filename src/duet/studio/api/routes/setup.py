"""The setup page (``/v1/setup``): how to set up the system, one section each. Its first puts
a rig on a new Wi-Fi, with a QR code that joins the rig's own setup network, drawn
here as inline SVG; its second updates a rig's firmware, as
duet.studio.api.firmware_update has it."""

from __future__ import annotations

from html import escape

import segno
from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from duet.protocol import BOTTLES_SETUP_SSID, JOIN_TIMEOUT_MS, PROTOCOL, SETUP_SSID
from duet.studio.api.firmware_update import (
    BOARDS,
    INSTALL,
    LATEST,
    MAC_LATEST,
    MAC_PORT,
    MAC_PORTS,
    MAC_UPLOAD,
    MAC_UPLOAD_TO_PORT,
    ONLINE,
    SECTION_ID,
    SETUP_PATH,
    UPLOADED,
    upload,
)
from duet.studio.api.pages import page

router = APIRouter()
PATH = SETUP_PATH
# The Wi-Fi join of an open network, as phones' cameras read it.
JOIN_SETUP = f"WIFI:T:nopass;S:{SETUP_SSID};;"


def join_qr() -> str:
    """The QR code that joins the setup network, as inline SVG: black on white, with its
    quiet zone, sized by the page."""
    code = segno.make(JOIN_SETUP, micro=False)
    return code.svg_inline(dark="#000", light="#fff", omitsize=True, title=f"Join {SETUP_SSID}")


def board_commands() -> str:
    """Each board's upload command, as the page's list items."""
    return "".join(
        f"<li>{escape(name)}: <code>{escape(upload(env))}</code></li>"
        for name, env in BOARDS.items()
    )


# The page's parts, the same for every request.
PARTS = {
    "<!--DUET_SETUP_SSID-->": SETUP_SSID,
    "<!--DUET_BOTTLES_SETUP_SSID-->": BOTTLES_SETUP_SSID,
    "<!--DUET_JOIN_SECONDS-->": str(JOIN_TIMEOUT_MS // 1000),
    "<!--DUET_JOIN_SETUP_QR-->": join_qr(),
    "<!--DUET_UPDATE_FIRMWARE_ID-->": SECTION_ID,
    "<!--DUET_INSTALL-->": escape(INSTALL),
    "<!--DUET_BOARD_COMMANDS-->": board_commands(),
    "<!--DUET_UPLOADED-->": escape(UPLOADED),
    "<!--DUET_LATEST-->": escape(LATEST),
    "<!--DUET_MAC_LATEST-->": escape(MAC_LATEST),
    "<!--DUET_MAC_UPLOAD-->": escape(MAC_UPLOAD),
    "<!--DUET_MAC_PORT-->": escape(MAC_PORT),
    "<!--DUET_MAC_PORTS-->": escape(MAC_PORTS),
    "<!--DUET_MAC_UPLOAD_TO_PORT-->": escape(MAC_UPLOAD_TO_PORT),
    "<!--DUET_BOTTLE_RIG-->": escape(BOARDS["The bottle rig"]),
    "<!--DUET_ONLINE-->": escape(ONLINE),
    "<!--DUET_PROTOCOL-->": str(PROTOCOL),
}


@router.get(PATH, response_class=HTMLResponse)
def setup_page():
    return page("setup.html", PATH, PARTS)
