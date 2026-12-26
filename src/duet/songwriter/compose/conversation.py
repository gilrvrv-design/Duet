"""The conversation with a composer that gives a duet: ask, check the draft, feed its
problems back, repeat, then repair (spec FR-C4)."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field

from pydantic import BaseModel, ConfigDict, Field

from duet.instruments.profile import KeyboardProfile, RobotProfile
from duet.music.song import Duo, Level, PerformerKind, Song, Tempo
from duet.orchestrator.difficulty import level_problems
from duet.orchestrator.performers import in_use, written_for, written_problems
from duet.orchestrator.repair import Change
from duet.progress import Progress
from duet.songwriter.compose.composer import Composer
from duet.songwriter.compose.draft import DraftError, draft_to_song, song_to_draft
from duet.songwriter.compose.prompts import STYLE, feedback_message, request_message, system_prompt
from duet.songwriter.copyright import CopyrightGuard

MAX_FEEDBACK_ROUNDS = 3
MAX_BARS = 64  # the longest duet asked of the composer, written or arranged


class CompositionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    prompt: str = Field(min_length=1, max_length=2000)
    difficulty: Level = 2
    bars: int = Field(8, ge=1, le=MAX_BARS)
    lead: PerformerKind | None = "human"  # who has the melody; None: the words say
    pianist_range: tuple[str, str] = ("C4", "C5")
    tempo_bpm: Tempo | None = None
    time_signature: tuple[int, int] | None = None
    focus: str | None = Field(None, max_length=200)  # what the pianist should practise


@dataclass
class CompositionResult:
    song: Song
    explanation: str
    rounds: int
    feedback: list[list[str]] = field(default_factory=list)
    repairs: list[Change] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    opening_of: int | None = None  # the bars of the piece, where only its opening is arranged


class CompositionError(Exception):
    """The composer answered, but no acceptable duet came out of it."""


def request_text(request: CompositionRequest) -> str:
    """``request`` as the composer is asked it."""
    return request_message(
        request.prompt,
        difficulty=request.difficulty,
        bars=request.bars,
        lead=request.lead,
        pianist_range=request.pianist_range,
        tempo_bpm=request.tempo_bpm,
        time_signature=request.time_signature,
        focus=request.focus,
    )


def no_problems(duet: Song) -> list[str]:
    """What a draft must fix beyond what every duet must: nothing."""
    return []


@dataclass
class Conversation:
    """Ask the composer, check its draft, feed the problems back, repeat; then, if it
    never gets there, repair its best draft deterministically: the latest with the fewest
    problems, one that copies a melody (which no repair changes) after any that does not."""

    request: CompositionRequest
    composer: Composer
    robot: RobotProfile
    keyboard: KeyboardProfile
    guard: CopyrightGuard | None
    progress: Progress
    max_rounds: int
    style: str = STYLE  # how the parts should sound (prompts.system_prompt)
    problems_of: Callable[[Song], list[str]] = no_problems  # what else a draft must fix

    def run(self, first_message: str) -> CompositionResult:
        messages: list[dict] = [{"role": "user", "content": first_message}]
        best: tuple[Song, str] | None = None
        fewest = (math.inf, math.inf)  # the best's problems: copied melodies, all
        history: list[list[str]] = []
        total = self.max_rounds + 1  # the first draft, then the feedback rounds
        for round_no in range(1, total + 1):
            stage = "drafting" if round_no == 1 else f"revising:{round_no}"
            self.progress(stage, (round_no - 1) / total)
            text = self.composer.write(system_prompt(self.robot, self.style), messages)
            self.progress("checking", (round_no - 0.5) / total)
            messages.append({"role": "assistant", "content": text})
            draft, copied, others = self._check(text)
            problems = copied + others
            if draft is not None:
                if (found := (len(copied), len(problems))) <= fewest:
                    best, fewest = draft, found
                if not problems:
                    self.progress("ready", 1.0)
                    return CompositionResult(*draft, round_no, history)
                messages[-1]["content"] = song_to_draft(*draft)
            history.append(problems)
            if round_no < total:
                messages.append({"role": "user", "content": feedback_message(problems)})
        return self._last_resort(best, history)

    def _check(self, text: str) -> tuple[tuple[Song, str] | None, list[str], list[str]]:
        """The draft read from the composer's answer (None if it is not one), and its
        problems: the protected melodies it copies, and the others (what it asks that the
        instruments do not have, and what else it must fix, ``problems_of``)."""
        try:
            score, explanation = draft_to_song(
                text,
                prompt=self.request.prompt,
                difficulty=self.request.difficulty,
                pianist_range=self.request.pianist_range,
                duo=_duo(self.robot, self.keyboard),
            )
        except DraftError as exc:
            return None, [], [str(exc)]
        found = written_problems(score, in_use(self.robot, self.keyboard)).values()
        unplayable = [p for part_problems in found for p in part_problems]
        copied = [] if self.guard is None else self.guard.check(score).problems()
        return (score, explanation), copied, unplayable + self.problems_of(score)

    def _last_resort(self, best, history: list[list[str]]) -> CompositionResult:
        if best is None:
            raise CompositionError(
                "the composer never produced a valid score:\n" + "\n".join(history[-1])
            )
        self.progress("repairing", None)
        result = _finish(best, self.robot, self.keyboard, self.max_rounds + 1, history)
        if self.guard is not None and self.guard.check(result.song).status == "protected":
            # Repair fixes notes, not authorship: never hand back a copied melody.
            raise CompositionError("the composer kept copying a protected melody")
        self.progress("ready", 1.0)
        return result


def _duo(robot: RobotProfile, keyboard: KeyboardProfile) -> Duo:
    """The line-up a composition is for: the rig's two parts, on these instruments."""
    return Duo(bot_instrument=robot.instrument.named_in_songs, human_instrument=keyboard.id)


def _finish(best, robot, keyboard, rounds: int, history) -> CompositionResult:
    """Deterministic last resort: the bot's part as its instrument can play it, the person's
    notes that are off the keyboard or out of their range dropped. The rig that plays it
    fits it to itself."""
    score, explanation = best
    repaired = written_for(score, in_use(robot, keyboard))
    score = repaired.song
    human = score.part_played_by("human")
    low, high = score.parts[human].range or (keyboard.low, keyboard.high)
    keep = [
        e
        for e in score.events
        if e.part != human or (keyboard.contains(e.pitch) and low <= e.pitch <= high)
    ]
    warnings = []
    if len(keep) < len(score.events):
        warnings.append(f"dropped {len(score.events) - len(keep)} {human} note(s) out of range")
        score = score.with_events(keep)
    if level := score.meta.difficulty_target:
        warnings += level_problems(score, part=human, level=level)
    return CompositionResult(score, explanation, rounds, history, repaired.changes, warnings)
