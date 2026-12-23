"""The setup page (``/v1/setup``): how to set up the system, one section each. Its first puts
a rig on a new Wi-Fi, with a QR code that joins the rig's own setup network, drawn
here as inline SVG; its second updates a rig's firmware. The firmware's commands are
written here once: the rig guide (docs/rig-guide.md, "Update the firmware") gives the
same, as tests/test_docs.py checks."""

from __future__ import annotations

from html import escape

import segno
from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from duet.protocol import JOIN_TIMEOUT_MS, PROTOCOL, SETUP_SSID
from duet.studio.api.pages import page

router = APIRouter()
PATH = "/v1/setup"
# The Wi-Fi join of an open network, as phones' cameras read it.
JOIN_SETUP = f"WIFI:T:nopass;S:{SETUP_SSID};;"

UPDATE_FIRMWARE_ID = "update-firmware"
UPDATE_FIRMWARE = f"{PATH}#{UPDATE_FIRMWARE_ID}"  # where a board on other firmware is sent
INSTALL = "pip install platformio"  # once, on the computer the board is plugged into
# Each rig's board, as the site names it, and its PlatformIO environment
# (firmware/platformio.ini).
BOARDS = {"The bottle rig": "esp32-bench", "The piano rig (SP805E)": "piano-sp805e"}
UPLOADED = "[SUCCESS]"  # how PlatformIO ends a good upload


def upload(environment: str) -> str:
    """The command, run in the ``firmware`` folder, that builds and uploads the firmware
    of ``environment`` to the board on USB."""
    return f"pio run -e {environment} -t upload"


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
    "<!--DUET_JOIN_SECONDS-->": str(JOIN_TIMEOUT_MS // 1000),
    "<!--DUET_JOIN_SETUP_QR-->": join_qr(),
    "<!--DUET_UPDATE_FIRMWARE_ID-->": UPDATE_FIRMWARE_ID,
    "<!--DUET_INSTALL-->": escape(INSTALL),
    "<!--DUET_BOARD_COMMANDS-->": board_commands(),
    "<!--DUET_UPLOADED-->": escape(UPLOADED),
    "<!--DUET_PROTOCOL-->": str(PROTOCOL),
}


@router.get(PATH, response_class=HTMLResponse)
def setup_page():
    return page("setup.html", PATH, PARTS)
