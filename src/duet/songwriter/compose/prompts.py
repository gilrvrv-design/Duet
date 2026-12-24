"""Prompts for the composer. Built from the instrument profiles, so they never go stale."""

from __future__ import annotations

from duet.instruments.kinematics import reachability
from duet.instruments.profile import RobotProfile
from duet.music.pitch import midi_to_name
from duet.music.song import MAX_LEVEL
from duet.orchestrator.difficulty import rules_for

# How the parts should sound: the part of the system prompt that is about music, not the
# rig, and the part the arranging lab edits (duet.studio.api.routes.lab).
STYLE = """The pianist is usually a beginner who follows lights above the keys and does not read
music, and wants to feel they are playing the song itself, not its chords.
- The pianist plays the tune: a clear, singable melody in the right hand, the song's main
  line from the first bar to the last, in the range you are given. Where the level
  allows more than one note at once, add a light left hand below it: a bass note on the
  strong beats, now and then a fifth or a broken chord, never enough to cover the tune.
- Keep it at or below the requested difficulty level, but use what the level allows: a
  part far simpler than its level is boring to play.
- The robot plays a second voice of its own, never the tune and never doubling it: a
  counter-melody that moves against the tune, harmony notes a third or a sixth from it on
  the strong beats, and answers in the tune's long notes and rests. Vary it from phrase
  to phrase.
- If the request says the robot leads with the melody, the parts swap: the robot has the
  tune, and the pianist a part that moves the song along and answers it.

Write music that sounds good: a clear melody, a sensible harmony between the two parts, a
shape with a beginning and an ending, and phrases that answer each other."""


def system_prompt(robot: RobotProfile, style: str = STYLE) -> str:
    """What the composer is told first: the robot's notes and how fast it moves between
    them (from its profile), then ``style``."""
    pitches = ", ".join(midi_to_name(p) for p in robot.pitches)
    instrument = robot.instrument.name.lower()
    return f"""You compose short duets for a robot and a human pianist who perform together live.

The robot plays one part on {instrument}, {len(robot.notes)} notes: {pitches}.
- It has one striker on a carriage, so it plays one note at a time. Never write two robot notes
  that start together.
- The striker must travel between notes. The table gives the minimum time in milliseconds
  from one robot note to the next (rows: from, columns: to). Leave at least that much time,
  plus a little margin, between consecutive robot notes:
{reachability(robot).as_table()}
- Use only those pitches for the robot. A note rings for about
  {robot.sound.decay_ms / 1000:g} s, so long robot notes are fine.

{style}

Positions: bars and beats are 1-based (bar 1 beat 1 is the first beat). "dur" is in beats.
Tempo counts beats of the time signature. Pitches use scientific notation (C4 is middle C).
Answer with the JSON object only."""


def difficulty_rules(level: int) -> str:
    rules = rules_for(level)
    parts = [
        f"at most {rules.max_notes_per_s:g} pianist notes per second"
        if rules.max_notes_per_s < 1e6
        else "any speed",
        f"jumps of at most {rules.max_jump} semitones between notes, each hand's on its own",
        f"at most {rules.max_polyphony} notes at once",
        "notes may start between beats" if rules.offbeats else "every note starts on a beat",
        "black keys allowed" if rules.black_keys else "white keys only",
    ]
    return f"Pianist difficulty level {level} of {MAX_LEVEL}: " + "; ".join(parts) + "."


LEAD_WORDS = {"bot": "the robot", "human": "the pianist"}  # for a CompositionRequest.lead


def request_message(
    prompt: str,
    *,
    difficulty: int,
    bars: int,
    lead: str | None,
    pianist_range: tuple[str, str],
    tempo_bpm: float | None,
    time_signature: tuple[int, int] | None,
    focus: str | None = None,
) -> str:
    lines = [
        f"Request: {prompt}",
        f"Length: {bars} bars.",
        *([f"Who leads with the melody: {LEAD_WORDS[lead]}."] if lead else []),
        f"Pianist range: {pianist_range[0]} to {pianist_range[1]}.",
        difficulty_rules(difficulty),
    ]
    if tempo_bpm:
        lines.append(f"Tempo: {tempo_bpm:g} bpm.")
    if time_signature:
        lines.append(f"Time signature: {time_signature[0]}/{time_signature[1]}.")
    if focus:
        lines.append(
            f"Practice focus: include a few {focus} in the pianist part, but keep most of it "
            "comfortable (about 85% familiar, 15% new)."
        )
    return "\n".join(lines)


def feedback_message(problems: list[str]) -> str:
    listed = "\n".join(f"- {p}" for p in problems)
    return (
        "The duet cannot be performed as written. Fix only these problems and keep "
        f"everything else the same, then answer with the full JSON object again:\n{listed}"
    )
