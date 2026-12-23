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
FAILED = "[FAILED]"  # how PlatformIO ends a failed upload
# What the rig says once it is on its Wi-Fi (firmware/src/main.cpp, start_web), in words.
ONLINE = "duet: <name> on ws://<IP address>:8765"


def upload(environment: str) -> str:
    """The command, run in the ``firmware`` folder, that builds and uploads the firmware
    of ``environment`` to the board on USB, then shows what the rig says."""
    return f"pio run -e {environment} -t upload -t monitor"
