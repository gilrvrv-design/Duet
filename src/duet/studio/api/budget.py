"""A budget an hour for paid work: each arrangement and composition is a paid call to a
composer, and the public site lets anyone ask for one."""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field

from duet.songwriter.compose.composer import ComposerUnavailable

HOUR_S = 3600


@dataclass
class Budget:
    """At most ``per_hour`` uses in any hour; past it, ``refusal`` says why."""

    per_hour: int
    refusal: str
    now_s: Callable[[], float] = time.monotonic
    _started: deque[float] = field(default_factory=deque)  # this hour's uses
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def spend(self) -> None:
        """One use more, or ComposerUnavailable (``refusal``) when the hour's are used."""
        with self._lock:
            now = self.now_s()
            while self._started and now - self._started[0] >= HOUR_S:
                self._started.popleft()
            if len(self._started) >= self.per_hour:
                raise ComposerUnavailable(self.refusal)
            self._started.append(now)
