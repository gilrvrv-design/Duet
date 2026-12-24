"""Compose a duet: ask the composer, check, give feedback, repeat, then repair (spec FR-C4).

The composer is anything with a ``write(system, messages) -> str`` method, so tests use
a scripted fake and production uses ChatGPT (:mod:`duet.songwriter.compose.chatgpt`)
or Claude (:mod:`duet.songwriter.compose.claude`), whichever the server has a key for.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from duet.instruments.profile import KeyboardProfile, RobotProfile, keyboard_profile, robot_profile
from duet.music.pitch import midi_to_name
from duet.music.song import Duo, Event, Level, PerformerKind, Song, Tempo
from duet.music.timing import timed_events
from duet.orchestrator.difficulty import level_problems
from duet.orchestrator.performers import human_difficulty, in_use, repair_bots, song_problems
from duet.orchestrator.repair import Change
from duet.progress import Progress, no_progress
from duet.songwriter.compose.draft import DraftError, draft_to_song, song_to_draft
from duet.songwriter.compose.prompts import (
    STYLE,
    feedback_message,
    request_message,
    system_prompt,
)
from duet.songwriter.copyright import CopyrightGuard
from duet.songwriter.excerpt import opening

MAX_FEEDBACK_ROUNDS = 3
MAX_BARS = 64  # the longest duet asked of the composer, written or arranged
EXCERPT_BARS = 32  # of a longer piece, its opening is arranged: at most this much of it


class Composer(Protocol):
    def write(self, system: str, messages: list[dict]) -> str:
        """Return the composer's answer (draft JSON text) to the conversation."""
        ...


class CompositionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    prompt: str = Field(min_length=1, max_length=2000)
    difficulty: Level = 2
    bars: int = Field(8, ge=1, le=MAX_BARS)
    lead: PerformerKind | None = "bot"  # who has the melody; None: the words say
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


class ComposerError(Exception):
    """The composer itself failed: unreachable, refused, or answered badly."""


class ComposerRefused(ComposerError):
    """The composer declined the request."""


class ComposerUnavailable(ComposerError):
    """The composer's API could not be reached or returned an error."""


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
    talk = _Conversation(request, composer, robot, keyboard, guard, progress, max_rounds)
    return talk.run(_request_text(request))


def _request_text(request: CompositionRequest) -> str:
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
        pianist_range=tuple(midi_to_name(p) for p in pianist_range),
        tempo_bpm=score.meta.tempo_bpm,
        time_signature=score.meta.time_signature,
    )
    text = (
        f"{_request_text(request)}\n\nHere is the current duet:\n{song_to_draft(score)}\n\n"
        f"Change it: {instruction}. Keep everything you are not asked to change. "
        "Answer with the full JSON object."
    )
    talk = _Conversation(request, composer, robot, keyboard, guard, progress, MAX_FEEDBACK_ROUNDS)
    return talk.run(text)


TUNE_KEPT = 0.8  # the share of a piece's tune an arrangement must keep
ARRANGED_RANGE = ("C2", "C7")  # the pianist's, both hands, in an arrangement
CLASHING = {1, 6, 11}  # semitones (in any octave): a semitone, a tritone, a major seventh
CLASHES_ALLOWED = 0.05  # the share of the robot's notes that may clash with the piano
CLASHES_SHOWN = 5
# How an arrangement is asked for, after the request's numbers and the guides: the part
# the arranging lab edits (duet.studio.api.routes.lab).
# How an arrangement's parts should sound (its system prompt's style; what the robot can
# play, the prompt says from its profile). Words found in the arrange lab.
ARRANGING_STYLE = """The person at the piano leads, and the robot follows them. The duet must
sound like music: a clear tune, a sensible harmony between the two parts, and phrases
that answer each other.

The piano (a person): never more notes at once, faster, or with bigger jumps than their
level allows.

The robot: avoid clashes with the piano notes sounding at the same moment, and play at
least one note in every bar."""

ARRANGING = """Write a duet like the finished duets above: study them first, who carries
the tune, how busy each part is, the registers, and how the parts answer each other.
- The listener must recognise the song from the first bar. The tune is always the
  highest, clearest line: keep its notes and rhythm exactly as written, and play it
  louder than everything around it. The tune is the notes labelled as the robot's part
  in the piece below, wherever they lie; the other notes are its accompaniment, there
  for the harmony and the style: keep their chords, not every note.
- The piano carries the tune most of the time, an octave up if that lifts it clear of
  what is under it.
- Hand a phrase of the tune to the robot now and then (call and response), and take it
  back. When the robot has the tune, the piano only accompanies, below it.
- What the piano plays under the tune depends on the level:
  - One note at a time: the piano is a single line, with no chords and nothing held under
    another note. The robot fills in the harmony, two to four notes in most bars. The
    level's notes per second are an average over the piece, and its largest jump is for
    every step of the line: where the tune is faster or leaps further, the robot plays
    those notes or that phrase, and the piano has fewer, slower notes near by.
  - More than one: the left hand plays in every bar, below C4 and below the tune, also
    while the robot has the tune: a bass note, then a light chord or a broken one. The
    piano alone should sound like the song.
- While the piano has the tune, the robot never plays against its notes: it answers in
  the tune's long notes and rests, echoes its last few notes, or rings a chord tone on a
  strong beat.
- No robot note may clash with a piano note sounding at the same moment: a semitone, a
  tritone or a major seventh apart, in any octave.
- You may move the whole piece to another key or octave to fit the robot. Say when you
  do, and say who carries the tune and where it moves."""


@dataclass(frozen=True)
class ArrangingPrompts:
    """The words an arrangement is asked for in: how the parts should sound (the system
    prompt's ``style``), and how to arrange (``instructions``)."""

    style: str = ARRANGING_STYLE
    instructions: str = ARRANGING


AS_WRITTEN_HERE = ArrangingPrompts()  # the words above


def arrange(
    source: Song,
    composer: Composer,
    robot: RobotProfile | None = None,
    keyboard: KeyboardProfile | None = None,
    difficulty: Level = 2,
    progress: Progress = no_progress,
    max_rounds: int = MAX_FEEDBACK_ROUNDS,
    guides: Sequence[Song] = (),
    prompts: ArrangingPrompts = AS_WRITTEN_HERE,
) -> CompositionResult:
    """A piece written for other players (``source``, as written: its tune the bot's, the
    rest the person's; of one longer than MAX_BARS, its ``opening``) arranged as the duet
    by the composer (docs/design/arranging.md, step 2), the person leading with its tune,
    with both hands, their part at ``difficulty``; ``guides``, finished duets, show the
    composer the result wanted, and ``prompts`` are the words it is asked in.
    Checked as a composition is, for how much of the piece's tune it keeps, and for the
    robot's notes that clash with the piano."""
    whole, source = source, arranged_part(source)
    robot, keyboard = robot or robot_profile(), keyboard or keyboard_profile()
    request = CompositionRequest(
        prompt=f"an arrangement of {source.meta.title}",
        difficulty=difficulty,
        bars=max(1, source.bar_count),
        lead=None,  # the instructions say who has the tune
        pianist_range=ARRANGED_RANGE,
        tempo_bpm=source.meta.tempo_bpm,
        time_signature=source.meta.time_signature,
    )
    text = (
        f"{_request_text(request)}\n\n{_guides_text(guides)}"
        f"{prompts.instructions}\n"
        "Here it is as written, whoever played each note: its tune labelled as the "
        f"robot's part, everything else as the pianist's.\n{song_to_draft(source)}\n\n"
        "Answer with the full JSON object."
    )
    talk = _Conversation(
        request, composer, robot, keyboard, None, progress, max_rounds, source, prompts.style
    )
    result = talk.run(text)
    if source is not whole:
        result.opening_of = whole.bar_count
    return result


def arranged_part(piece: Song) -> Song:
    """The part of ``piece`` that ``arrange`` sends the composer: all of it, or of one
    longer than MAX_BARS, its ``opening``."""
    return opening(piece, EXCERPT_BARS) if piece.bar_count > MAX_BARS else piece


def _guides_text(guides: Sequence[Song]) -> str:
    """The finished duets that show the composer the result wanted, to study first."""
    if not guides:
        return ""
    duets = "\n".join(song_to_draft(g) for g in guides)
    return (
        "These finished duets sound right on the rig. They show the result wanted: study "
        "them first, who carries the tune, how busy each part is, the registers, and how "
        f"the parts answer each other.\n{duets}\n\n"
    )


def clashes(score: Song) -> list[Event]:
    """The robot's notes a semitone, a tritone or a major seventh (in any octave) from a
    piano note sounding as they start."""
    bot, human = score.part_played_by("bot"), score.part_played_by("human")
    piano = timed_events(score, human)
    return [
        t.event
        for t in timed_events(score, bot)
        if any(
            p.start_s <= t.start_s < p.end_s and abs(p.event.pitch - t.event.pitch) % 12 in CLASHING
            for p in piano
        )
    ]


def tune_kept(source: Song, duet: Song) -> float:
    """The share of ``source``'s tune (its bot's part) that ``duet`` sounds at its time, in
    either part, in any octave, under the one transposition that keeps the most."""
    tune = source.part_events(source.part_played_by("bot"))
    heard: dict[tuple[int, float], set[int]] = {}
    for e in duet.events:
        heard.setdefault(_onset(e), set()).add(e.pitch % 12)
    kept = max(
        sum((e.pitch + shift) % 12 in heard.get(_onset(e), ()) for e in tune) for shift in range(12)
    )
    return kept / len(tune) if tune else 1.0


LEFT_HAND_BELOW = 60  # C4: a piano note under it is the left hand's


def arrangement_scores(source: Song, duet: Song) -> dict:
    """How an arrangement of ``source`` came out, in numbers: the tune it keeps, the
    robot's clashes with the piano and how busy each part is, how often the left hand
    plays, and how hard the piano part is."""
    bot, human = duet.part_played_by("bot"), duet.part_played_by("human")
    robot, piano = duet.part_events(bot), duet.part_events(human)
    bars = max(1, duet.bar_count)
    playing_s = max((t.end_s for t in timed_events(duet)), default=0.0) or 1.0
    return {
        "tune_kept": round(tune_kept(source, duet), 3),
        "clashes": len(clashes(duet)),
        "robot_notes": len(robot),
        "robot_notes_per_bar": round(len(robot) / bars, 2),
        "robot_silent_bars": bars - len({e.bar for e in robot}),
        "piano_notes": len(piano),
        "piano_notes_per_s": round(len(piano) / playing_s, 2),
        "left_hand_bars": len({e.bar for e in piano if e.pitch < LEFT_HAND_BELOW}),
        "bars": bars,
        "piano_level": human_difficulty(duet),
    }


def _onset(event) -> tuple[int, float]:
    return event.bar, round(event.beat, 3)


@dataclass
class _Conversation:
    """Ask the composer, check its draft, feed the problems back, repeat; then, if it
    never gets there, repair its best draft deterministically."""

    request: CompositionRequest
    composer: Composer
    robot: RobotProfile
    keyboard: KeyboardProfile
    guard: CopyrightGuard | None
    progress: Progress
    max_rounds: int
    source: Song | None = None  # the piece arranged, whose tune must be kept
    style: str = STYLE  # how the parts should sound (prompts.system_prompt)

    def run(self, first_message: str) -> CompositionResult:
        messages: list[dict] = [{"role": "user", "content": first_message}]
        best: tuple[Song, str] | None = None
        history: list[list[str]] = []
        total = self.max_rounds + 1  # the first draft, then the feedback rounds
        for round_no in range(1, total + 1):
            stage = "drafting" if round_no == 1 else f"revising:{round_no}"
            self.progress(stage, (round_no - 1) / total)
            text = self.composer.write(system_prompt(self.robot, self.style), messages)
            self.progress("checking", (round_no - 0.5) / total)
            messages.append({"role": "assistant", "content": text})
            draft, problems = self._check(text)
            if draft is not None:
                best = draft
                if not problems:
                    self.progress("ready", 1.0)
                    return CompositionResult(*draft, round_no, history)
                messages[-1]["content"] = song_to_draft(*draft)
            history.append(problems)
            if round_no < total:
                messages.append({"role": "user", "content": feedback_message(problems)})
        return self._last_resort(best, history)

    def _check(self, text: str) -> tuple[tuple[Song, str] | None, list[str]]:
        """The draft read from the composer's answer (None if it is not one), and its
        problems: what the performers cannot play, and protected melodies."""
        try:
            score, explanation = draft_to_song(
                text,
                prompt=self.request.prompt,
                difficulty=self.request.difficulty,
                pianist_range=self.request.pianist_range,
                duo=_duo(self.robot, self.keyboard),
            )
        except DraftError as exc:
            return None, [str(exc)]
        found = song_problems(score, in_use(self.robot, self.keyboard)).values()
        problems = [p for part_problems in found for p in part_problems]
        if self.guard is not None:
            problems += self.guard.check(score).problems()
        if self.source is not None:
            problems += _arrangement_problems(self.source, score)
        return (score, explanation), problems

    def _last_resort(self, best, history: list[list[str]]) -> CompositionResult:
        if best is None:
            raise CompositionError(
                "the composer never produced a valid score:\n" + "\n".join(history[-1])
            )
        self.progress("repairing", None)
        result = _finish(best, self.robot, self.keyboard, self.max_rounds + 1, history)
        if self.guard is not None and self.guard.check(result.song).status == "protected":
            # Repair fixes physics, not authorship: never hand back a copied melody.
            raise CompositionError("the composer kept copying a protected melody")
        self.progress("ready", 1.0)
        return result


def _arrangement_problems(source: Song, duet: Song) -> list[str]:
    """What an arrangement of ``source`` must still fix: the tune it drops, and the robot's
    notes that clash with the piano."""
    problems = []
    if (kept := tune_kept(source, duet)) < TUNE_KEPT:
        problems.append(
            f"the duet keeps {kept:.0%} of the piece's tune; keep at least {TUNE_KEPT:.0%} "
            "(at its times, in either part, in any octave)"
        )
    bot_notes = len(duet.part_events(duet.part_played_by("bot")))
    if (clashing := clashes(duet)) and len(clashing) > CLASHES_ALLOWED * bot_notes:
        shown = ", ".join(f"bar {e.bar} beat {e.beat:g}" for e in clashing[:CLASHES_SHOWN])
        problems.append(
            f"{len(clashing)} robot notes clash with the piano notes sounding with them "
            f"(a semitone, a tritone or a major seventh apart): {shown}"
            f"{', ...' if len(clashing) > CLASHES_SHOWN else ''}; change them"
        )
    return problems


def _duo(robot: RobotProfile, keyboard: KeyboardProfile) -> Duo:
    """The line-up a composition is for: the rig's two parts, on these instruments."""
    return Duo(bot_instrument=robot.id, human_instrument=keyboard.id)


def _finish(best, robot, keyboard, rounds: int, history) -> CompositionResult:
    """Deterministic last resort: repair the bot's part, drop the person's notes that are
    off the keyboard or out of their range."""
    score, explanation = best
    repaired = repair_bots(score, in_use(robot, keyboard))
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
