"""The Hub and its simulated rigs, together, for trying Duet end to end without hardware.

    python tools/serve_with_rig.py [--host 0.0.0.0] [--port 8000]

Builds the firmware as a PC program (firmware/build/duet_device: the rig's own C++ core,
on simulated hardware) and starts the Hub's server, which starts one of them for each
practice and stops it after (DUET_RIG_PROGRAM), with the example songs. Open the server's
address in a browser to play a duet: GET / is the page. The port is $PORT when it is set
(as hosting services set it). Stopped (a signal), it stops the Hub. If the Hub stops by
itself, the script fails, so that whatever runs it (a restart policy) can start it again;
except when it stopped because nobody used it (DUET_IDLE_STOP_S): then the script ends
well, and a host that starts it on the next visit does so.
"""

from __future__ import annotations

import argparse
import os
import signal
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIRMWARE = ROOT / "firmware"
RIG = FIRMWARE / "build" / "duet_device"
STOP_S = 10  # the Hub is given this long to stop, then killed


def stop_on_signals() -> threading.Event:
    """Set when a signal asks the script to stop. Only that: nothing is interrupted, so
    the Hub is stopped again, however many signals come and when."""
    asked = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: asked.set())
    signal.signal(signal.SIGINT, lambda *_: asked.set())
    return asked


def stop(hub: subprocess.Popen) -> None:
    hub.terminate()
    try:
        hub.wait(timeout=STOP_S)
    except subprocess.TimeoutExpired:
        hub.kill()
        hub.wait()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    args = parser.parse_args()

    asked = stop_on_signals()
    subprocess.run(["make", "-s", "-C", str(FIRMWARE), "build/duet_device"], check=True)
    env = {**os.environ, "DUET_RIG_PROGRAM": str(RIG)}
    env.setdefault("DUET_EXAMPLES", str(ROOT / "examples"))
    hub = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "--factory", "duet.studio.api:create_app",
         "--host", args.host, "--port", str(args.port)],
        env=env,
    )  # fmt: skip
    try:
        print(f"open http://{args.host}:{args.port}/", flush=True)
        while not asked.wait(0.5):
            if hub.poll() == -signal.SIGTERM:  # it stopped itself, as if asked: idle
                # (DUET_IDLE_STOP_S); this script asks it only once this loop is over
                print("the Hub stopped: nobody uses it", flush=True)
                return
            if hub.returncode is not None:
                raise SystemExit("the Hub stopped by itself: stopping")
    finally:
        stop(hub)


if __name__ == "__main__":
    main()
