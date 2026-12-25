"""Stopping a performance at any moment: every wait in it goes through its clock, so a
stopped clock ends it cleanly."""

from __future__ import annotations

import threading

from duet.conductor.perform import RealClock


class Stopped(Exception):
    """The performance was stopped before its end."""


class StoppableClock(RealClock):
    """The Hub's clock; once stopped, any wait on it raises Stopped."""

    def __init__(self) -> None:
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()

    def sleep_until(self, t_us: int) -> None:
        if self._stop.wait(max(0.0, (t_us - self.now_us()) / 1_000_000)):
            raise Stopped
