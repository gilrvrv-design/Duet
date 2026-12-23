"""How a rig's firmware is updated, written once: the setup page shows it, a board on
other firmware is sent to it, and the rig guide (docs/rig-guide.md, "Update the
firmware") gives the same, as tests/test_docs.py checks."""

from __future__ import annotations

SETUP_PATH = "/v1/setup"  # the page that shows it
SECTION_ID = "update-firmware"
LINK = f"{SETUP_PATH}#{SECTION_ID}"  # where a board on other firmware is sent
INSTALL = "pip install platformio"  # once, on the computer the board is plugged into
# Each rig's board, as the site names it, and its PlatformIO environment
# (firmware/platformio.ini).
BOARDS = {"The bottle rig": "esp32-bench", "The piano rig (SP805E)": "piano-sp805e"}
UPLOADED = "[SUCCESS]"  # how PlatformIO ends a good upload


def upload(environment: str) -> str:
    """The command, run in the ``firmware`` folder, that builds and uploads the firmware
    of ``environment`` to the board on USB."""
    return f"pio run -e {environment} -t upload"
