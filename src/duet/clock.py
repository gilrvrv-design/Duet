"""The Hub clock: monotonic microseconds. Everything on the Hub uses this one; a
performance reads it through a ``Clock`` (a real one, or a virtual one in tests)."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Protocol


class Clock(Protocol):
    def now_us(self) -> int: ...
    def sleep_until(self, t_us: int) -> None: ...


def hub_now_us() -> int:
    """Now, on the Hub clock."""
    return time.monotonic_ns() // 1000


def later(wait_s: float, do: Callable[..., object], *args: object) -> threading.Timer:
    """``do(*args)`` in ``wait_s``, on a thread of its own that keeps no program running;
    cancelled by the timer it gives."""
    timer = threading.Timer(wait_s, do, args)
    timer.daemon = True
    timer.start()
    return timer
