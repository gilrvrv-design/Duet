"""Write a duet from a request, or change one as asked."""

from __future__ import annotations

from duet.instruments.profile import KeyboardProfile, RobotProfile, keyboard_profile, robot_profile
from duet.music.pitch import midi_to_name
from duet.music.song import Song
from duet.orchestrator.performers import human_difficulty
from duet.progress import Progress, no_progress
from duet.songwriter.compose.composer import Composer
from duet.songwriter.compose.conversation import (
    MAX_FEEDBACK_ROUNDS,
    CompositionRequest,
    CompositionResult,
    Conversation,
    request_text,
)
from duet.songwriter.compose.draft import song_to_draft
from duet.songwriter.copyright import CopyrightGuard


def compose(
    request: CompositionRequest,
    composer: Composer,
    robot: RobotProfile | None = None,
    keyboard: KeyboardProfile | None = None,
    max_rounds: int = MAX_FEEDBACK_ROUNDS,
    progress: Progress = no_progress,
    guard: CopyrightGuard | None = None,
) -> CompositionResult:
    """``guard``: an optional copyright guard; its problems are fed back too (FR-C5)."""
    robot, keyboard = robot or robot_profile(), keyboard or keyboard_profile()
    talk = Conversation(request, composer, robot, keyboard, guard, progress, max_rounds)
    return talk.run(request_text(request))


def revise(
    score: Song,
    instruction: str,
    composer: Composer,
    robot: RobotProfile | None = None,
    keyboard: KeyboardProfile | None = None,
    difficulty: int | None = None,
    progress: Progress = no_progress,
    guard: CopyrightGuard | None = None,
) -> CompositionResult:
    """Change an existing duet as asked (spec FR-C8): the composer edits the current
    draft instead of starting again, and the result is checked like a new composition."""
    robot = robot or robot_profile()
    keyboard = keyboard or keyboard_profile()
    pianist_range = score.parts[score.part_played_by("human")].range or (
        keyboard.low,
        keyboard.high,
    )
    request = CompositionRequest(
        prompt=score.meta.prompt or score.meta.title,
        difficulty=difficulty or score.meta.difficulty_target or human_difficulty(score),
        bars=max(1, score.bar_count),
        lead=None,  # whoever has the melody in the duet as it is
        pianist_range=tuple(midi_to_name(p) for p in pianist_range),
        tempo_bpm=score.meta.tempo_bpm,
        time_signature=score.meta.time_signature,
    )
    text = (
        f"{request_text(request)}\n\nHere is the current duet:\n{song_to_draft(score)}\n\n"
        f"Change it: {instruction}. Keep everything you are not asked to change. "
        "Answer with the full JSON object."
    )
    talk = Conversation(request, composer, robot, keyboard, guard, progress, MAX_FEEDBACK_ROUNDS)
    return talk.run(text)
