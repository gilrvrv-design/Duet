"""The simulated rig as a program: the firmware's own core built for a PC
(firmware/host/duet_device.cpp), on simulated hardware, started and stopped at need."""

from __future__ import annotations

import subprocess
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from duet.instruments.profile import VIRTUAL_XYLOPHONE
from duet.rig_sim.carriage_plan import HOME_STEPS

STOP_S = 5  # it is given this long to stop, then killed


@contextmanager
def simulated_rig(program: Path, plays: str = VIRTUAL_XYLOPHONE) -> Iterator[str]:
    """A simulated rig of its own, which ``plays`` that instrument, its carriage at home
    (homing is quick then), while this is open: its link."""
    rig = subprocess.Popen(
        [str(program), "--port", "0", "--start-steps", str(HOME_STEPS), "--carriage", plays],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,  # bytes: whatever it prints cannot fail to be read
    )
    with rig:
        try:
            port = int(rig.stdout.readline().split()[1])  # "listening <port>"
            threading.Thread(target=_drain, args=(rig.stdout,), daemon=True).start()
            yield f"tcp://127.0.0.1:{port}"
        finally:
            _stop(rig)


def _drain(printed) -> None:
    """Read what it prints (what its hardware does), or the pipe fills and it stops."""
    for _ in iter(lambda: printed.read1(1 << 16), b""):
        pass


def _stop(rig: subprocess.Popen) -> None:
    rig.terminate()
    try:
        rig.wait(timeout=STOP_S)
    except subprocess.TimeoutExpired:
        rig.kill()
