"""The Hub and a rig, together, for trying Duet end to end without hardware.

    python tools/serve_with_rig.py [--host 0.0.0.0] [--port 8000]

Builds the firmware as a PC program (firmware/build/duet_device: the rig's own C++ core,
on simulated hardware), starts it as an owner leaves it at home (joined to the home
network, the example songs in its setlist), and starts the Hub's server with that rig as
its own (DUET_RIG_LINK, and its web app: DUET_RIG_HTTP), with the example songs. Open the
server's address in a browser to play a duet: GET / is the page. The port is $PORT when
it is set (as hosting services set it). Stopped (a signal), it stops both. If either stops by itself, so does the other, and the
script fails, so that whatever runs it (a restart policy) can start both again; except
when the Hub stopped because nobody used it (DUET_IDLE_STOP_S): then the script ends
well, and a host that starts it on the next visit does so.
"""

from __future__ import annotations

import argparse
import json
import os
import selectors
import signal
import subprocess
import sys
import tempfile
import threading
import urllib.request
from pathlib import Path

from duet.orchestrator.planfile import SLOTS
from duet.studio import cli

ROOT = Path(__file__).resolve().parents[1]
FIRMWARE = ROOT / "firmware"
RIG = FIRMWARE / "build" / "duet_device"
RIG_START_S = 60  # to print its first line; and to answer its page's requests
HOME_NETWORK = "home"  # the Wi-Fi network the simulated rig joins
STOP_S = 10  # each is given this long to stop, then killed


def stop_on_signals() -> threading.Event:
    """Set when a signal asks the script to stop. Only that: nothing is interrupted, so
    every process started is stopped again, however many signals come and when."""
    asked = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: asked.set())
    signal.signal(signal.SIGINT, lambda *_: asked.set())
    return asked


def start_rig(processes: list[subprocess.Popen]) -> tuple[str, str]:
    """Start the rig (into ``processes``, so it is stopped with the rest), and return the
    link the Hub reaches it by and the address of its web app."""
    subprocess.run(["make", "-s", "-C", str(FIRMWARE), "build/duet_device"], check=True)
    rig = subprocess.Popen(
        [str(RIG), "--port", "0", "--http-port", "0"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,  # bytes: whatever it prints cannot fail to be read
    )
    processes.append(rig)
    with selectors.DefaultSelector() as ready:
        ready.register(rig.stdout, selectors.EVENT_READ)
        if not ready.select(RIG_START_S):
            raise SystemExit(f"the rig printed nothing in {RIG_START_S} s")
    first = rig.stdout.readline().split()  # "listening <port>", then "http <port>", ...
    if first[:1] != [b"listening"]:
        raise SystemExit(f"the rig did not start: {first}")
    http = int(rig.stdout.readline().split()[1])

    def drain() -> None:  # it prints what its hardware does: read it, or the pipe fills
        for _ in rig.stdout:  # and the rig stops
            pass

    threading.Thread(target=drain, daemon=True).start()
    return f"tcp://127.0.0.1:{int(first[1])}", f"http://127.0.0.1:{http}"


def join_home(http: str) -> None:
    """Join the rig to a home network, as its owner does on its page (docs/device-api.md):
    its page then shows the setlist first, as at home, and the settings last."""
    settings = json.dumps({"wifi_ssid": HOME_NETWORK, "servers": []}).encode()
    urllib.request.urlopen(f"{http}/api/settings", settings, timeout=RIG_START_S).close()


def store_setlist(http: str, examples: Path, profile: str) -> None:
    """Store each example song in the rig's setlist, a slot each, as its owner does: a plan
    file from `duet plan`, loaded on the rig's page (PUT /api/setlist/<k>). Its page then
    plays them (the Hub's Rig page shows it)."""
    with tempfile.TemporaryDirectory() as plans:
        for slot, song in enumerate(sorted(examples.glob("*.json"))[:SLOTS]):
            plan = Path(plans) / f"{song.stem}.plan"
            if cli.main(["--robot", profile, "plan", str(song), "-o", str(plan)]) != 0:
                raise SystemExit(f"could not plan {song.name} for the rig")
            request = urllib.request.Request(
                f"{http}/api/setlist/{slot}", plan.read_bytes(), method="PUT"
            )
            urllib.request.urlopen(request, timeout=RIG_START_S).close()


def stop_all(processes: list[subprocess.Popen]) -> None:
    """Stop every process, each given STOP_S, then killed."""
    for process in processes:
        process.terminate()
    for process in processes:
        try:
            process.wait(timeout=STOP_S)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    args = parser.parse_args()

    processes: list[subprocess.Popen] = []
    asked = stop_on_signals()
    try:
        link, http = start_rig(processes)
        env = {**os.environ, "DUET_RIG_LINK": link, "DUET_RIG_HTTP": http}
        env.setdefault("DUET_EXAMPLES", str(ROOT / "examples"))
        join_home(http)
        store_setlist(http, Path(env["DUET_EXAMPLES"]), env.get("DUET_RIG_PROFILE", "bottles-v1"))
        processes.append(
            subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "--factory", "duet.studio.api:create_app",
                 "--host", args.host, "--port", str(args.port)],
                env=env,
            )
        )  # fmt: skip
        print(f"the rig is at {link}; open http://{args.host}:{args.port}/", flush=True)
        rig, hub = processes
        while not asked.wait(0.5):
            if hub.poll() == -signal.SIGTERM:  # it stopped itself, as if asked: idle
                # (DUET_IDLE_STOP_S); this script asks it only once this loop is over
                print("the Hub stopped: nobody uses it", flush=True)
                return
            if rig.poll() is not None or hub.returncode is not None:
                gone = "the rig" if rig.returncode is not None else "the Hub"
                raise SystemExit(f"{gone} stopped by itself: stopping")
    finally:
        stop_all(processes)


if __name__ == "__main__":
    main()
