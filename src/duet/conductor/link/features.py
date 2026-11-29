"""What a board can do beyond the core, as it reports in ``hello``.

The firmware's list is ``firmware/lib/duet_core/src/duet_features.hpp``; the conformance
test keeps the two in step. Every board has the core: the instruments and their safety
rules, the serial link, and stored plans (in RAM when the board has no flash storage).
"""

WIFI = "wifi"  # the WebSocket link over Wi-Fi
FLASH = "flash"  # stored plans survive power-off
PLAY_BUTTON = "play_button"  # a button that plays stored plans without the Hub
ESTOP_BUTTON = "estop_button"  # a hardware emergency stop
WEB = "web"  # the web app and the device API over HTTP (docs/device-api.md)
ORCHESTRATOR_LITE = "orchestrator-lite"  # the optional module: MIDI files planned on the rig

KNOWN = (WIFI, FLASH, PLAY_BUTTON, ESTOP_BUTTON, WEB, ORCHESTRATOR_LITE)
