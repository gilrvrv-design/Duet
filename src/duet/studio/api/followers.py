"""Who follows each practice a page plays: the stream whose keys are heard, and the stop
of a practice whose stream went away and did not come back."""

from __future__ import annotations

import threading
from collections.abc import Callable

# How long a practice the page plays (or only listens with) waits for its stream to come
# back once it drops (a phone's network): the page opens it again within a second or two.
STREAM_GRACE_S = 5.0
FIRST_STREAM_S = 30.0  # how long one just started waits for its first (a slow network)


class Followers:
    """The stream each practice the page plays is followed on: the latest to connect,
    whose keys are heard. When it drops, the practice is stopped after ``grace_s``,
    unless a new stream follows it first; so is one no stream follows within ``first_s`` of
    its start. One per app (AppContext)."""

    def __init__(self, grace_s: float = STREAM_GRACE_S, first_s: float = FIRST_STREAM_S) -> None:
        self.grace_s = grace_s
        self.first_s = first_s
        self._lock = threading.Lock()
        self._latest: dict[str, object] = {}
        self._stops: dict[str, threading.Timer] = {}

    def expect(self, practice_id: str, stop: Callable[[], None]) -> None:
        """The practice began: ``stop`` it unless a stream follows it within ``first_s``."""
        with self._lock:
            self._stop_after(self.first_s, practice_id, stop)

    def follow(self, practice_id: str, stream: object) -> None:
        """``stream`` now follows the practice: a stop waiting for its last one is called off."""
        with self._lock:
            self._latest[practice_id] = stream
            stop = self._stops.pop(practice_id, None)
        if stop is not None:
            stop.cancel()

    def heard(self, practice_id: str, stream: object) -> bool:
        """Whether ``stream`` is the one the practice is followed on (its keys count)."""
        with self._lock:
            return self._latest.get(practice_id) is stream

    def left(self, practice_id: str, stream: object, stop: Callable[[], None]) -> None:
        """``stream`` went away: if the practice was followed on it, ``stop`` it after the
        grace, unless a new stream follows it before."""
        with self._lock:
            if self._latest.get(practice_id) is not stream:
                return  # an older stream, or one already gone
            del self._latest[practice_id]
            self._stop_after(self.grace_s, practice_id, stop)

    def _stop_after(self, wait_s: float, practice_id: str, stop: Callable[[], None]) -> None:
        timer = threading.Timer(wait_s, lambda: self._stop(practice_id, timer, stop))
        self._stops[practice_id] = timer
        timer.daemon = True
        timer.start()

    def _stop(self, practice_id: str, timer: threading.Timer, stop: Callable[[], None]) -> None:
        with self._lock:
            if self._stops.get(practice_id) is not timer:
                return  # a new stream followed it
            del self._stops[practice_id]
        stop()
