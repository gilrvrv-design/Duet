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
from pathlib import Path

from duet.music.song import Level, Song, load_song
from duet.progress import Progress, no_progress
from duet.songwriter.compose.chatgpt import ChatGPTComposer, Effort
from duet.songwriter.compose.service import (
    AS_WRITTEN_HERE,
    ArrangingPrompts,
    Composer,
    ComposerUnavailable,
    CompositionResult,
    arrange,
)

PER_HOUR = 100  # DUET_CHATGPT_PER_HOUR: arrangements an hour, at most
# DUET_LAB_PER_HOUR: the arrange lab's tries an hour, a budget of their own, so tries
# (anyone's words, on the public site) never use up what MIDI import arranges with
LAB_PER_HOUR = 20
HOUR_S = 3600
ROUNDS = 2  # of feedback, then repair: each round is another paid call
# The example duets shown to ChatGPT as the result wanted (as in the test it passed):
GUIDES = ("sunrise", "rain", "night-walk", "rain-on-the-bottles")


@dataclass
class Arranger:
    # A new one for each arrangement, thinking as hard as asked (None: its own way):
    composer: Callable[[Effort | None], Composer]
    per_hour: int = PER_HOUR
    now_s: Callable[[], float] = time.monotonic
    guides: tuple[Song, ...] = ()  # finished duets, the result wanted
    _started: deque[float] = field(default_factory=deque)  # this hour's arrangements
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def arrange(
        self,
        written: Song,
        difficulty: Level,
        prompts: ArrangingPrompts = AS_WRITTEN_HERE,
        progress: Progress = no_progress,
        effort: Effort | None = None,
    ) -> CompositionResult:
        """``written`` arranged as the duet, the person's part at ``difficulty``, asked
        for in ``prompts``, ChatGPT thinking with ``effort`` (its own, by default)."""
        self._spend()
        return arrange(
            written,
            self.composer(effort),
            difficulty=difficulty,
            progress=progress,
            max_rounds=ROUNDS,
            guides=self.guides,
            prompts=prompts,
        )

    def with_budget(self, per_hour: int) -> Arranger:
        """The same arranger, with a budget of its own of ``per_hour`` an hour."""
        return Arranger(self.composer, per_hour, self.now_s, self.guides)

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


def chatgpt_arranger(examples_dir: Path | None) -> Arranger:
    """ChatGPT (duet.songwriter.compose.chatgpt), within ``DUET_CHATGPT_PER_HOUR``, shown
    the GUIDES among the example duets in ``examples_dir``."""
    return Arranger(
        lambda effort: ChatGPTComposer(effort=effort),
        int(os.environ.get("DUET_CHATGPT_PER_HOUR", PER_HOUR)),
        guides=guides(examples_dir),
    )


def lab_arranger(arranger: Arranger) -> Arranger:
    """``arranger`` for the arrange lab: within ``DUET_LAB_PER_HOUR`` tries an hour."""
    return arranger.with_budget(int(os.environ.get("DUET_LAB_PER_HOUR", LAB_PER_HOUR)))


def guides(examples_dir: Path | None) -> tuple[Song, ...]:
    """The GUIDES in ``examples_dir`` (none without it)."""
    if examples_dir is None:
        return ()
    return tuple(load_song(Path(examples_dir) / f"{name}.json") for name in GUIDES)
