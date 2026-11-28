"""The Hub clock: monotonic microseconds. Everything on the Hub uses this one."""

from __future__ import annotations

import time


def hub_now_us() -> int:
    """Now, on the Hub clock."""
    return time.monotonic_ns() // 1000
