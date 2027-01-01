"""The firmware as a Linux process (firmware/host/duet_device.cpp), for tests: its serial
link over TCP, and its device API and web app over HTTP, as on the ESP32."""

import functools
import json
import queue
import subprocess
import threading
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from duet.instruments.profile import keyboard_profile, robot_profile
from duet.music.song import load_song
from duet.orchestrator.planfile import RIG, PlanFile, plan_file
from helpers import EXAMPLE, ROOT

FIRMWARE = ROOT / "firmware"
BINARY = FIRMWARE / "build" / "duet_device"  # built with the optional Orchestrator Lite
BASIC = FIRMWARE / "build" / "duet_device_basic"  # built without it
PIANO = FIRMWARE / "build" / "duet_device_piano"  # built as the piano's own board (the SP805E's)
BOTTLES = FIRMWARE / "build" / "duet_device_bottles"  # built as the bench's bottle board


@dataclass
class NativeDevice:
    process: subprocess.Popen
    serial_url: str  # tcp://127.0.0.1:<port>, for the Hub's DeviceGateway
    http_url: str  # http://127.0.0.1:<port>, the device API and web app
    # What it prints after its ports (its hardware's reports), read as it comes: its
    # output must be read, or the pipe fills and the device stops.
    lines: queue.Queue[str]

    def next_line(self, timeout_s: float) -> str | None:
        """The next line it prints; None if none comes within ``timeout_s``."""
        try:
            return self.lines.get(timeout=max(0.0, timeout_s))
        except queue.Empty:
            return None

    def api(
        self,
        method: str,
        path: str,
        body: dict | str | bytes | None = None,
        pin: str = "",
        origin: str = "",
    ) -> tuple[int, dict]:
        """Call the device API: the status and the JSON answer. A str or bytes body goes
        as is; a dict as JSON. ``pin``: the rig's PIN, sent as the page sends it;
        ``origin``: the page the request comes from, as a browser sends it."""
        data = json.dumps(body) if isinstance(body, dict) else body
        data = data.encode() if isinstance(data, str) else data
        headers = {"X-Duet-PIN": pin} if pin else {}
        if origin:
            headers["Origin"] = origin
        request = urllib.request.Request(
            self.http_url + path, data=data, method=method, headers=headers
        )
        try:
            with urllib.request.urlopen(request, timeout=5) as reply:
                return reply.status, json.load(reply)
        except urllib.error.HTTPError as refused:
            return refused.code, json.load(refused)

    def bottles(self) -> dict:
        """What the board says of finding its bottles."""
        return self.api("GET", "/api/info")[1]["bottles"]

    def store(self, slot: int, song: PlanFile) -> None:
        """Store a song through the device API, as the web app does."""
        assert self.api("PUT", f"/api/setlist/{slot}", song.text()) == (200, {"ok": True})

    def store_example(self, slot: int) -> PlanFile:
        """Store examples/rain-on-the-bottles.json, compiled for the rig."""
        score = load_song(EXAMPLE)
        song = plan_file(score, robot_profile(), keyboard_profile(), RIG)
        self.store(slot, song)
        return song

    def stop(self) -> None:
        stop_process(self.process)


def stop_process(process: subprocess.Popen) -> None:
    """Ask a device process to end; kill it if it does not."""
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()


@functools.cache
def build() -> None:
    """Build both native devices, once per test session."""
    built = subprocess.run(["make", "-s", "-C", str(FIRMWARE), "device"], capture_output=True)
    assert built.returncode == 0, built.stderr.decode()


def start(
    lite: bool = True, start_steps: int | None = None, binary: Path | None = None
) -> NativeDevice:
    """``start_steps``: where its carriage stands at power-on (the firmware's default:
    homing takes about a second); ``binary``: another build (``PIANO``)."""
    build()
    where = [] if start_steps is None else ["--start-steps", str(start_steps)]
    binary = binary or (BINARY if lite else BASIC)
    process = subprocess.Popen(
        [str(binary), "--port", "0", "--http-port", "0", *where],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    serial = int(process.stdout.readline().split()[1])  # "listening <port>"
    http = int(process.stdout.readline().split()[1])  # "http <port>"
    lines: queue.Queue[str] = queue.Queue()

    def read() -> None:
        for line in process.stdout:
            lines.put(line)

    threading.Thread(target=read, daemon=True).start()
    return NativeDevice(process, f"tcp://127.0.0.1:{serial}", f"http://127.0.0.1:{http}", lines)
