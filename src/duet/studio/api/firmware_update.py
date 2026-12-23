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
LATEST = "git pull"  # the newest code from GitHub, in the Duet code's folder
UPLOADED = "[SUCCESS]"  # how PlatformIO ends a good upload
# What the rig says once it is on its Wi-Fi (firmware/src/main.cpp, start_web), in words.
ONLINE = "duet: <name> on ws://<IP address>:8765"


def upload(environment: str, port: str | None = None) -> str:
    """The command, run in the ``firmware`` folder, that builds and uploads the firmware
    of ``environment`` to the board on USB, then shows what the rig says.
    ``port``: the board's, where it is not found by itself."""
    if port is None:
        return f"pio run -e {environment} -t upload && pio device monitor"
    return (
        f"pio run -e {environment} -t upload --upload-port {port}"
        f" && pio device monitor --port {port}"
    )


# An example, whole: the piano rig, updated from a Mac with the code in ~/Duet.
MAC_PORTS = "ls /dev/cu.*"  # the ports there, the board's among them
MAC_PORT = "/dev/cu.usbserial-110"
MAC_LATEST = f"cd ~/Duet && {LATEST}"
MAC_UPLOAD = f"cd ~/Duet/firmware && {upload('piano-sp805e')}"
MAC_UPLOAD_TO_PORT = f"cd ~/Duet/firmware && {upload('piano-sp805e', MAC_PORT)}"
