"""ChatGPT arranging this server's MIDI files (duet.songwriter.compose.service.arrange),
within a budget an hour: each arrangement is paid for, and the public site lets anyone
try a file. Past the budget, or when ChatGPT is unavailable, MIDI import arranges by the
rules instead and says why (duet.studio.api.trial)."""

from __future__ import annotations

import os
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field

from duet.music.song import Level, Song
from duet.songwriter.compose.service import (
    Composer,
    ComposerUnavailable,
    CompositionResult,
    arrange,
)

PER_HOUR = 100  # DUET_CHATGPT_PER_HOUR: arrangements an hour, at most
HOUR_S = 3600
ROUNDS = 2  # of feedback, then repair: each round is another paid call


@dataclass
class Arranger:
    composer: Callable[[], Composer]  # a new one for each arrangement
    per_hour: int = PER_HOUR
    now_s: Callable[[], float] = time.monotonic
    _started: deque[float] = field(default_factory=deque)  # this hour's arrangements
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def arrange(self, written: Song, difficulty: Level) -> CompositionResult:
        """``written`` arranged as the duet, the person's part at ``difficulty``."""
        self._spend()
        return arrange(written, self.composer(), difficulty=difficulty, max_rounds=ROUNDS)

    def _spend(self) -> None:
        with self._lock:
            now = self.now_s()
            while self._started and now - self._started[0] >= HOUR_S:
                self._started.popleft()
            if len(self._started) >= self.per_hour:
                raise ComposerUnavailable(
                    f"ChatGPT arranged {self.per_hour} files in the last hour, the most allowed"
                )
            self._started.append(now)


def chatgpt_arranger() -> Arranger:
    """ChatGPT (duet.songwriter.compose.chatgpt), within ``DUET_CHATGPT_PER_HOUR``."""
    from duet.songwriter.compose.chatgpt import ChatGPTComposer

    return Arranger(ChatGPTComposer, int(os.environ.get("DUET_CHATGPT_PER_HOUR", PER_HOUR)))
