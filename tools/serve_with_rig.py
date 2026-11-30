"""The Hub and a rig, together, for trying Duet end to end without hardware.

    python tools/serve_with_rig.py [--host 0.0.0.0] [--port 8000]

Builds the firmware as a PC program (firmware/build/duet_device: the rig's own C++ core,
on simulated hardware), starts it, and starts the Hub's server with that rig as its own
(DUET_RIG_LINK), with the example songs. Open the server's address in a browser to play a
duet: GET / is the page. The port is $PORT when it is set (as hosting services set it).
If either stops, so does the other, so that whatever runs them can start both again.
"""

from __future__ import annotations

import argparse
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIRMWARE = ROOT / "firmware"
RIG = FIRMWARE / "build" / "duet_device"


def start_rig() -> tuple[subprocess.Popen, str]:
    """The rig, running, and the link the Hub reaches it by."""
    subprocess.run(["make", "-s", "-C", str(FIRMWARE), "build/duet_device"], check=True)
    rig = subprocess.Popen(
        [str(RIG), "--port", "0", "--http-port", "0"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        text=True,
    )
    first = rig.stdout.readline().split()  # "listening <port>", then "http <port>"
    if first[:1] != ["listening"]:
        rig.kill()
        raise SystemExit(f"the rig did not start: {first}")

    def drain() -> None:  # the rig prints what its hardware does: read it, or the pipe
        for _ in rig.stdout:  # fills and the rig stops
            pass

    threading.Thread(target=drain, daemon=True).start()
    return rig, f"tcp://127.0.0.1:{first[1]}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    args = parser.parse_args()

    # Stopped (as a host stops a container), the cleanup below still runs.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    rig, link = start_rig()
    env = {**os.environ, "DUET_RIG_LINK": link}
    env.setdefault("DUET_EXAMPLES", str(ROOT / "examples"))
    hub = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "--factory", "duet.studio.api:create_app",
         "--host", args.host, "--port", str(args.port)],
        env=env,
    )  # fmt: skip
    print(f"the rig is at {link}; open http://{args.host}:{args.port}/", flush=True)
    try:
        while rig.poll() is None and hub.poll() is None:
            time.sleep(0.5)
        if rig.returncode is not None:
            sys.exit(f"the rig stopped (exit status {rig.returncode})")
        sys.exit(hub.returncode)
    finally:
        for process in (hub, rig):
            process.terminate()
            process.wait(timeout=10)


if __name__ == "__main__":
    main()
