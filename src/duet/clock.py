"""The Hub clock: monotonic microseconds. Everything on the Hub uses this one; a
performance reads it through a ``Clock`` (a real one, or a virtual one in tests)."""

from __future__ import annotations

import time
from typing import Protocol


class Clock(Protocol):
    def now_us(self) -> int: ...
    def sleep_until(self, t_us: int) -> None: ...


def hub_now_us() -> int:
    """Now, on the Hub clock."""
    return time.monotonic_ns() // 1000
