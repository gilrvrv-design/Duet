"""Timelines for each part: a bot's carriage commands, a person's light cues (spec §5.3, §5.4).

All times are seconds from the first beat of bar 1. Count-in cues have negative times.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

from duet.instruments.kinematics import move_time_s, strike_gap_s
from duet.instruments.profile import RobotProfile
from duet.music.song import Song
from duet.music.timing import TimedEvent, onset_groups, seconds_per_beat, timed_events
from duet.orchestrator.feasibility import check_robot, robot_strikes
from duet.protocol import Light

HOME_STEPS = 0
COUNT_IN_BARS = 1  # the lights count everyone in for this many bars
# In wait mode a key of a person's note pressed from this many beats before it is the
# note's (its early window); a stored plan's dim light comes on then too.
EARLY_LIGHT_BEATS = 1.0

# A key's light goes dark this long before its "play now" light, if lit just before (by the
# note before on it, held to its end, or its "next key" light), so each press shows as a
# fresh flash: long enough to see it go out, taken from the light before, never from the next.
DARK_GAP_S = 0.12
# Once the song has ended the whole strip flashes white, as KeyGlow's finishSong does: this
# many times, each flash on this long, then dark as long.
FINISH_FLASHES = 3
FINISH_FLASH_S = 0.15


class PlanError(ValueError):
    """The song cannot be planned for these instruments, or stored as a plan file."""


class InfeasibleSongError(PlanError):
    """A bot's part breaks its instrument's rules: repair it first."""


@dataclass(frozen=True)
class RobotCommand:
    sound_s: float  # when the bottle should be heard
    dur_s: float  # the note's length as written
    bar: int  # the score's bar of the note
    fire_s: float  # when to pulse the solenoid (sound time minus latency)
    bottle: int
    target_steps: int
    pulse_us: int
    move_start_s: float  # when the carriage leaves for this bottle
    move_s: float  # travel and settle time (0 if it is already there)


@dataclass(frozen=True)
class CarriageTimeline:
    commands: tuple[RobotCommand, ...]
    preroll_s: float  # time needed before bar 1 to reach the first bottle from home


def carriage_timeline(
    score: Song, profile: RobotProfile, start_steps: int = HOME_STEPS, *, part: str
) -> CarriageTimeline:
    """The carriage-striker's commands for a bot's ``part``. ``start_steps``: where the
    carriage is now (home, or where the last piece ended)."""
    report = check_robot(score, profile, part=part)
    if not report.ok:
        raise InfeasibleSongError(report.feedback())
    strikes, _ = robot_strikes(score, profile, part=part)
    latency = profile.striker.latency_ms / 1000
    spb = seconds_per_beat(score.meta.tempo_bpm)
    commands = []
    position, last_fire = start_steps, None
    for strike in strikes:
        target = profile.notes[strike.bottle].steps
        move = move_time_s(position, target, profile.kinematics)
        fire = strike.time_s - latency
        if last_fire is not None:  # later only where the plan allowed the carriage less time
            fire = max(fire, last_fire + strike_gap_s(profile, move))
        last_fire = fire
        commands.append(
            RobotCommand(
                sound_s=fire + latency,
                dur_s=score.events[strike.index].dur * spb,
                bar=strike.bar,
                fire_s=fire,
                bottle=strike.bottle,
                target_steps=target,
                pulse_us=profile.striker.pulse_for_velocity(strike.vel),
                move_start_s=fire - move,  # just in time: wait at the last bottle while it rings
                move_s=move,
            )
        )
        position = target
    preroll = max(0.0, -commands[0].move_start_s) if commands else 0.0
    return CarriageTimeline(tuple(commands), preroll)


@dataclass(frozen=True)
class LightCue:
    """A light for the pianist: ``light``, over ``key`` (None: the whole strip), from
    ``on_s`` to ``off_s``. Which LEDs and colour that is, is the strip's business."""

    on_s: float
    off_s: float
    light: Light
    key: int | None = None
    # In wait mode, the note (its start) as whose playing the light comes on; None: on
    # time. Every light goes out on time (shifted as the performance has waited): a held
    # note's light stays on until its key is to be let go.
    on_with: float | None = None


def light_plan(
    score: Song,
    count_in_bars: int = COUNT_IN_BARS,
    *,
    part: str,
    show_next: bool = False,
    finish: bool = False,
    stored: bool = False,
) -> list[LightCue]:
    """The light cues guiding a human through ``part``, after a count-in:
    each note's "play now" light as long as the note is held; with ``show_next``, before
    it, the "next key" light from when the note two before it is played (as the Play
    page's "Show next key" marks them); with ``finish``, the whole strip flashes
    once the song has ended (``_finish``). ``stored``: as the rig's own planner lights a
    stored plan, each note's early light, then its "play now" light, as they fall
    (``_stored_note``).

    The count-in flashes the whole strip, so a "next key" light waits for the last flash
    to end: lit sooner, that flash's "off" would put it out. A key shows one light at a
    time: a note's lights wait for the note before on that key to go out; and a key just
    let go is dark before the key beside it lights (``_dark_beside``)."""
    cues = _count_in(score, count_in_bars)
    counted_in_s = _counted_in_s(score, count_in_bars)
    early = early_lights(score, count_in_bars, part=part)
    after = _next_after(score, part, counted_in_s) if show_next else {}
    keys: dict[int, list[LightCue]] = {}  # a key -> its lights so far
    for t in timed_events(score, part):
        if stored:
            cues += _stored_note(t, early.get(t.start_s))
            continue
        for beside in (t.event.pitch - 1, t.event.pitch + 1):
            _dark_beside(keys.get(beside, []), t.start_s)
        _light_note(keys.setdefault(t.event.pitch, []), t, after.get(t.start_s))
    cues += [c for lights in keys.values() for c in lights]
    if finish:
        cues += _finish(max(t.end_s for t in timed_events(score)))
    return sorted(cues, key=lambda c: (c.on_s, -1 if c.key is None else c.key))


def early_lights(
    score: Song, count_in_bars: int = COUNT_IN_BARS, *, part: str
) -> dict[float, float]:
    """Each note's start -> when its early window opens: EARLY_LIGHT_BEATS before it,
    once the count-in has ended; a note whose window would open at its start has none.
    The pianist's key counts as the note's from then (in wait mode)."""
    spb = seconds_per_beat(score.meta.tempo_bpm)
    counted_in_s = _counted_in_s(score, count_in_bars)
    return {
        t.start_s: on
        for t in timed_events(score, part)
        if (on := max(t.start_s - EARLY_LIGHT_BEATS * spb, counted_in_s)) < t.start_s
    }


def _count_in(score: Song, count_in_bars: int) -> list[LightCue]:
    """The count-in: the whole strip flashes on each beat of the bars before bar 1."""
    spb = seconds_per_beat(score.meta.tempo_bpm)
    beats = score.meta.beats_per_bar * count_in_bars
    ons = [(i - beats) * spb for i in range(beats)]
    return [LightCue(on, on + spb / 2, Light.COUNT_IN) for on in ons]


def _finish(end_s: float) -> list[LightCue]:
    """The finish from ``end_s``: the whole strip flashes ``FINISH_FLASHES`` times,
    each ``FINISH_FLASH_S`` on, then as long dark."""
    ons = [end_s + 2 * FINISH_FLASH_S * i for i in range(FINISH_FLASHES)]
    return [LightCue(on, on + FINISH_FLASH_S, Light.FINISH) for on in ons]


def _counted_in_s(score: Song, count_in_bars: int) -> float:
    """When the count-in's last flash ends (0 without a count-in)."""
    return -seconds_per_beat(score.meta.tempo_bpm) / 2 if count_in_bars else 0.0


@dataclass(frozen=True)
class _Next:
    """When a note's "next key" light comes on: at ``from_s``, as the note starting at
    ``with_note`` is played (None: on time)."""

    from_s: float
    with_note: float | None


def _next_after(score: Song, part: str, counted_in_s: float) -> dict[float, _Next]:
    """Each onset's start -> when it becomes the next: as the onset two before it is
    played, or for the second onset once counted in; the first onset is never next."""
    starts = [g[0].start_s for g in onset_groups(timed_events(score, part))]
    return {
        start: _Next(starts[j - 2], starts[j - 2]) if j > 1 else _Next(counted_in_s, None)
        for j, start in enumerate(starts)
        if j > 0
    }


def _stored_note(t: TimedEvent, early_s: float | None) -> list[LightCue]:
    """A note's lights in a stored plan, as the rig's own planner makes them: its early
    light from ``early_s`` to its start, then "play now" to its end, whatever its key
    shows."""
    now = LightCue(t.start_s, t.end_s, Light.PLAY, t.event.pitch)
    if early_s is None:
        return [now]
    return [LightCue(early_s, t.start_s, Light.EARLY, t.event.pitch), now]


def _light_note(lights: list[LightCue], t: TimedEvent, next_s: _Next | None) -> None:
    """Add a note's lights to its key's (``lights``, in time order): with ``next_s``, its
    "next key" light until it is to be played, then its "play now" light, each after the
    key's light before has gone out; the light just before "play now" goes out
    ``DARK_GAP_S`` before it (at most half way through)."""
    start, key = t.start_s, t.event.pitch
    free = lights[-1].off_s if lights else -math.inf  # the key's light before goes out
    if next_s is not None:
        on = max(next_s.from_s, free)
        on_with = next_s.with_note if on == next_s.from_s else None  # as that note is played
        if on < start:
            lights.append(LightCue(on, start, Light.NEXT, key, on_with))
    _dark_before(lights, start)
    lights.append(LightCue(start, t.end_s, Light.PLAY, key))


def _dark_beside(lights: list[LightCue], start: float) -> None:
    """The key beside one to play at ``start`` goes dark before it too (``_dark_before``),
    unless it is held on: the light is then seen to move even where the strip has one LED
    for the two."""
    if lights and lights[-1].off_s <= start:
        _dark_before(lights, start)


def _dark_before(lights: list[LightCue], start: float) -> None:
    """The last of ``lights`` goes out ``DARK_GAP_S`` before ``start``, at most half way
    through."""
    if lights and lights[-1].off_s > start - DARK_GAP_S:
        last = lights[-1]
        dark_from = max(start - DARK_GAP_S, (last.on_s + start) / 2)
        lights[-1] = replace(last, off_s=min(last.off_s, dark_from))
