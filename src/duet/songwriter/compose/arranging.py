"""A piece written for other players, arranged as a duet by the composer
(docs/design/arranging.md, step 2)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from functools import partial
from itertools import pairwise

from duet.instruments.profile import KeyboardProfile, RobotProfile, keyboard_profile, robot_profile
from duet.music.song import MAX_LEVEL, Level, Song
from duet.progress import Progress, no_progress
from duet.songwriter.compose.composer import Composer
from duet.songwriter.compose.conversation import (
    MAX_BARS,
    MAX_FEEDBACK_ROUNDS,
    CompositionRequest,
    CompositionResult,
    Conversation,
    request_text,
)
from duet.songwriter.compose.draft import song_to_draft
from duet.songwriter.compose.faithful import arrangement_problems, in_beats, tune_of
from duet.songwriter.compose.lengths import held_as_written
from duet.songwriter.excerpt import opening

EXCERPT_BARS = 32  # of a piece longer than MAX_BARS, its opening is arranged: at most this
# The piano part of an arrangement is the piece's tune as written, so the tune sets how hard
# it is: no level holds it back.
ARRANGED_LEVEL = MAX_LEVEL
ARRANGED_RANGE = ("C2", "C7")  # the pianist's, both hands, in an arrangement
# How an arrangement's parts should sound (its system prompt's style; what the robot can
# play, the prompt says from its profile). Words found in the arrange lab.
ARRANGING_STYLE = """The person at the piano plays the song itself, and the robot plays beside
them. The duet must sound like music: a clear tune, a sensible harmony between the two
parts, and phrases that answer each other.

The piano (a person): never more notes at once, faster, or with bigger jumps than their
level allows.

The robot: a second voice of its own, never the tune; avoid clashes with the piano notes
sounding at the same moment, and play at least one note in every bar."""

# How to arrange, after the request's numbers and the guides. The arranging lab edits both
# (duet.studio.api.routes.lab).
ARRANGING = """Write a duet like the finished duets above: study them first, how busy each
part is, the registers, and how the parts answer each other.
- The listener must recognise the song from the first bar, and the pianist must feel
  they are playing the song itself, not its chords. The piano plays the whole tune, in
  the right hand, from its first note to its last: keep its notes and rhythm exactly as
  written, an octave up if that lifts it clear of what is under it, louder than
  everything around it. The tune is the notes labelled as the robot's part in the piece
  below, wherever they lie; the other notes are its accompaniment, there for the harmony
  and the style: keep their chords, not every note.
- Where the tune rests and the piece plays on (an introduction, a break, an ending), play
  what the piece plays there, in the same bars: the piano has its clearest line or figure,
  made easy to play, and both parts keep to its chords. Read the chord of each beat from
  the piece's own notes in that beat: it may change within a bar, and a chord pattern may
  not repeat. Never put the tune there, and never start it early.
- Write each note's real length: a sung note is held, not tapped.
- Under the tune, a light left hand where it fits, below C4 and below the tune: a bass
  note on the strong beats, now and then a fifth or a broken chord. Never so much that it
  covers the tune or makes the part hard to play.
- The robot never plays the tune, not even doubled in another octave. It plays a second
  voice, varied from phrase to phrase: a counter-melody that moves against the tune,
  harmony notes a third or a sixth from it on the strong beats, and answers in the tune's
  long notes and rests (an echo of its last few notes, a short run, a ringing chord tone).
- No robot note may clash with a piano note sounding at the same moment: a semitone, a
  tritone or a major seventh apart, in any octave.
- You may move the whole piece to another key or octave to fit the robot. Say when you
  do."""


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
    difficulty: Level = ARRANGED_LEVEL,
    progress: Progress = no_progress,
    max_rounds: int = MAX_FEEDBACK_ROUNDS,
    guides: Sequence[Song] = (),
    prompts: ArrangingPrompts = AS_WRITTEN_HERE,
) -> CompositionResult:
    """A piece written for other players (``source``, as written: its tune the bot's, the
    rest the person's; of one longer than MAX_BARS, its ``opening``) arranged as the duet
    by the composer (docs/design/arranging.md, step 2): the person plays its tune with a
    light left hand, their part at ``difficulty`` (by default, whatever the tune takes),
    and the bot a second voice; ``guides``, finished duets, show the
    composer the result wanted, and ``prompts`` are the words it is asked in.
    Checked as a composition is, for how much of the piece's tune it keeps, for what it
    plays where the tune rests (``rests_lost``), and for the robot's notes that clash with
    the piano; then the piece's notes are held as written (``held_as_written``), and the
    duet has the piece's title."""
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
        f"{request_text(request)}\n\n{_guides_text(guides)}"
        f"{prompts.instructions}\n"
        "Here it is as written, whoever played each note: its tune labelled as the "
        f"robot's part, everything else as the pianist's.\n{song_to_draft(source)}\n\n"
        "Answer with the full JSON object."
    )
    talk = Conversation(
        request,
        composer,
        robot,
        keyboard,
        None,
        progress,
        max_rounds,
        prompts.style,
        partial(arrangement_problems, source),
    )
    result = talk.run(text)
    song = held_as_written(source, result.song, difficulty)
    named = song.meta.model_copy(
        update={"title": whole.meta.title}
    )  # the piece's, not the composer's
    result.song = song.model_copy(update={"meta": named})
    if source.bar_count < whole.bar_count:
        result.opening_of = whole.bar_count
    return result


def arranged_part(piece: Song) -> Song:
    """The part of ``piece`` that ``arrange`` sends the composer: all of it, or of one
    longer than MAX_BARS, its ``opening``; its tune a line, each note over as the next
    starts. A singer's notes run into each other a little, and copied so they are two notes
    at once, which a person at an easy level is never asked for."""
    part = opening(piece, EXCERPT_BARS) if piece.bar_count > MAX_BARS else piece
    beats, tune = piece.meta.beats_per_bar, tune_of(part)
    starts = sorted({in_beats(e, beats).start for e in tune})
    after = dict(pairwise(starts))
    line = [
        e.model_copy(update={"dur": min(e.dur, round(after.get(start, math.inf) - start, 6))})
        for e in tune
        for start in [in_beats(e, beats).start]
    ]
    return part.with_events([*line, *part.part_events(part.part_played_by("human"))])


def _guides_text(guides: Sequence[Song]) -> str:
    """The finished duets that show the composer the result wanted, to study first."""
    if not guides:
        return ""
    duets = "\n".join(song_to_draft(g) for g in guides)
    return (
        "These finished duets sound right on the rig. Study them first: how busy each "
        "part is, the registers, and how the parts answer each other. Some give the robot "
        f"the tune; in this duet the piano plays it.\n{duets}\n\n"
    )
