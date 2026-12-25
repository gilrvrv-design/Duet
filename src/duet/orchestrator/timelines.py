"""Timelines for each part: a bot's carriage commands, a person's light cues (spec §5.3, §5.4).

All times are seconds from the first beat of bar 1. Count-in cues have negative times.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

from duet.instruments.kinematics import move_time_s, strike_gap_s
from duet.instruments.profile import KeyboardProfile, RobotProfile
from duet.music.pitch import is_black_key
from duet.music.song import Song
from duet.music.timing import TimedEvent, onset_groups, seconds_per_beat, timed_events
from duet.orchestrator.feasibility import check_robot, robot_strikes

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

Color = tuple[int, int, int]
# A key lights white only when it is to be played; the rest of the strip's lights are the
# count-in and the next keys ("Show next key"), each a colour of its own, and the finish,
# white over the whole strip, flashing.
PLAY_NOW: Color = (255, 255, 255)  # play now: bright white
NEXT_KEY: Color = (0, 30, 80)  # the next keys ("Show next key"): a dim azure, as the page's
COUNT_IN: Color = (0, 80, 255)
# A stored plan's dim early light: the rig's own planner (Orchestrator Lite,
# duet_plan.cpp) plans a stored plan as the Hub does, bit for bit, with its own colours.
STORED_PRE_CUE: Color = (40, 40, 40)
FINISH: Color = (255, 255, 255)  # the song has ended: the whole strip flashes white
OFF: Color = (0, 0, 0)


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


WHITES_BELOW_IN_OCTAVE = (0, 1, 1, 2, 2, 3, 4, 4, 5, 5, 6, 6)  # by pitch class, from C


def white_keys(low: int, high: int) -> int:
    """The white keys from ``low`` up to ``high`` (not included); none if ``high`` is not
    above ``low``."""

    def below(m: int) -> int:  # from MIDI 0
        return m // 12 * 7 + WHITES_BELOW_IN_OCTAVE[m % 12]

    return max(0, below(high) - below(low))


def key_span_mm(midi: int, keyboard: KeyboardProfile) -> tuple[float, float]:
    """The part of a key that is lit, in mm from the lowest key's left edge (as KeyGlow
    does it): a black key where it really sits, a white key between its black neighbours,
    each with a dark gap at both ends. Black keys split C-E into 5 equal parts and F-B
    into 7, so they sit off-centre."""
    w, led = keyboard.led.white_key_mm, keyboard.led

    def white_left(m: int) -> float:  # from the left edge of MIDI 0's octave
        return white_keys(0, m) * w

    def black(m: int) -> tuple[float, float]:
        ce, fb = 3 * w / 5, 4 * w / 7
        centre = {1: 1.5 * ce, 3: 3.5 * ce, 6: 3 * w + 1.5 * fb, 8: 3 * w + 3.5 * fb,
                  10: 3 * w + 5.5 * fb}[m % 12] + m // 12 * 7 * w  # fmt: skip
        return centre - led.black_key_mm / 2, centre + led.black_key_mm / 2

    if is_black_key(midi):
        a, b = black(midi)
    else:
        a, b = white_left(midi), white_left(midi) + w
        if midi > keyboard.low and is_black_key(midi - 1):
            a = max(a, black(midi - 1)[1])
        if midi < keyboard.high and is_black_key(midi + 1):
            b = min(b, black(midi + 1)[0])
    origin = white_left(keyboard.low)
    return a - origin + led.key_gap_mm / 2, b - origin - led.key_gap_mm / 2


def key_leds(midi: int, keyboard: KeyboardProfile) -> int | None:
    """How many LEDs a key lights (the profile's ``white_key_leds``, ``black_key_leds``);
    None: all those over it, as the highest key does, for it has no black key beside it
    to share its width with."""
    if midi == keyboard.high:
        return None
    led = keyboard.led
    return led.black_key_leds if is_black_key(midi) else led.white_key_leds


def led_span(midi: int, keyboard: KeyboardProfile) -> tuple[int, int] | None:
    """(first LED, count) of the LEDs above a key: those whose centres are over its lit
    part (key_span_mm), at most ``key_leds`` of them, the ones nearest its middle; on a
    sparse strip where none is, the LED nearest its middle. None for a key the strip does
    not reach: it stays dark (as KeyGlow has it). LED i's centre is (i + 0.5) LED pitches
    past the strip's start, which is ``first_led_mm`` past the lowest key's left edge (as
    led_count and the views have it)."""
    if not keyboard.contains(midi):
        raise ValueError(f"key {midi} is not on the keyboard")
    a, b = key_span_mm(midi, keyboard)
    a, b = a - keyboard.led.first_led_mm, b - keyboard.led.first_led_mm
    pitch_mm = 1000 / keyboard.led.leds_per_m
    first, last = math.ceil(a / pitch_mm - 0.5), math.floor(b / pitch_mm - 0.5)
    if first > last:
        first = last = math.floor((a + b) / 2 / pitch_mm)
    n = key_leds(midi, keyboard)
    if n is not None and last - first + 1 > n:  # the n whose centres are nearest its middle
        first = min(max(math.floor((a + b) / 2 / pitch_mm - n / 2 + 0.5), first), last - n + 1)
        last = first + n - 1
    first, last = max(first, 0), min(last, led_count(keyboard) - 1)
    return (first, last - first + 1) if first <= last else None


MIDDLE_C = 60
RED, WHITE = (255, 0, 0), (255, 255, 255)


def calibration_frames(keyboard: KeyboardProfile) -> list[tuple[int, int, tuple[int, int, int]]]:
    """(first LED, count, colour) to light for lining the strip up with the keys, as
    KeyGlow does: every C red, middle C white. Lit to the right of the C keys, the strip
    starts further right than the profile says: raise its ``first_led_mm`` by how far
    (to the left: lower it), and light them again."""
    return [
        (*span, WHITE if m == MIDDLE_C else RED)
        for m in range(keyboard.low, keyboard.high + 1)
        if m % 12 == 0 and (span := led_span(m, keyboard))
    ]


def led_count(keyboard: KeyboardProfile) -> int:
    """The LEDs on the strip: as many as it has, else as many as reach the highest key."""
    if keyboard.led.leds is not None:
        return keyboard.led.leds
    whites = white_keys(keyboard.low, keyboard.high + 1)
    length = whites * keyboard.led.white_key_mm - keyboard.led.first_led_mm
    return round(length * keyboard.led.leds_per_m / 1000)


@dataclass(frozen=True)
class LedCue:
    on_s: float
    off_s: float
    first_led: int
    count: int
    color: Color
    kind: str  # "count_in", "next", "pre", "now", "finish"
    # In wait mode, the note (its start) as whose playing the light comes on; None: on
    # time. Every light goes out on time (shifted as the performance has waited): a held
    # note's light stays on until its key is to be let go.
    on_with: float | None = None


def led_plan(
    score: Song,
    keyboard: KeyboardProfile,
    lead_beats: float = EARLY_LIGHT_BEATS,
    count_in_bars: int = COUNT_IN_BARS,
    *,
    part: str,
    show_next: bool = False,
    finish: bool = False,
    stored: bool = False,
) -> list[LedCue]:
    """The light cues guiding a human through ``part`` on a keyboard, after a count-in:
    each note's "play now" light, white, as long as the note is held; with ``show_next``, before
    it, the "next key" light from when the note two before it is played (as the Play
    page's "Show next key" marks them); with ``finish``, the whole strip flashes white
    once the song has ended (``_finish``). ``stored``: as the rig's own planner lights a
    stored plan, each note's dim early light, then its "play now" light, as they fall
    (``_stored_note``).

    The count-in flashes the whole strip, so a "next key" light waits for the last flash
    to end: lit sooner, that flash's "off" would put it out. A key shows one light at a
    time: a note's lights wait for the note before on that key to go out."""
    total = led_count(keyboard)
    cues = _count_in(score, total, count_in_bars)
    counted_in_s = _counted_in_s(score, count_in_bars)
    early = early_lights(score, keyboard, lead_beats, count_in_bars, part=part)
    after = _next_after(score, part, counted_in_s) if show_next else {}
    keys: dict[tuple[int, int], list[LedCue]] = {}  # a key's LEDs -> its lights so far
    for t in timed_events(score, part):
        span = led_span(t.event.pitch, keyboard)
        if span is None:  # a key past the strip's end: played unlit
            continue
        if stored:
            cues += _stored_note(t, span, early.get(t.start_s))
            continue
        lights = keys.setdefault(span, [])
        _light_note(lights, t, span, after.get(t.start_s))
    cues += [c for lights in keys.values() for c in lights]
    if finish:
        cues += _finish(max(t.end_s for t in timed_events(score)), total)
    return sorted(cues, key=lambda c: (c.on_s, c.first_led))


def early_lights(
    score: Song,
    keyboard: KeyboardProfile,
    lead_beats: float = EARLY_LIGHT_BEATS,
    count_in_bars: int = COUNT_IN_BARS,
    *,
    part: str,
) -> dict[float, float]:
    """Each lit note's start -> when its early window opens: ``lead_beats`` before it,
    once the count-in has ended; a note whose window would open at its start has none.
    The pianist's key counts as the note's from then (in wait mode)."""
    spb = seconds_per_beat(score.meta.tempo_bpm)
    counted_in_s = _counted_in_s(score, count_in_bars)
    return {
        t.start_s: on
        for t in timed_events(score, part)
        if led_span(t.event.pitch, keyboard) is not None
        and (on := max(t.start_s - lead_beats * spb, counted_in_s)) < t.start_s
    }


def _count_in(score: Song, total: int, count_in_bars: int) -> list[LedCue]:
    """The count-in: the whole strip flashes on each beat of the bars before bar 1."""
    spb = seconds_per_beat(score.meta.tempo_bpm)
    beats = score.meta.beats_per_bar * count_in_bars
    ons = [(i - beats) * spb for i in range(beats)]
    return [LedCue(on, on + spb / 2, 0, total, COUNT_IN, "count_in") for on in ons]


def _finish(end_s: float, total: int) -> list[LedCue]:
    """The finish from ``end_s``: the whole strip flashes white ``FINISH_FLASHES`` times,
    each ``FINISH_FLASH_S`` on, then as long dark."""
    ons = [end_s + 2 * FINISH_FLASH_S * i for i in range(FINISH_FLASHES)]
    return [LedCue(on, on + FINISH_FLASH_S, 0, total, FINISH, "finish") for on in ons]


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


def _stored_note(t: TimedEvent, span: tuple[int, int], early_s: float | None) -> list[LedCue]:
    """A note's lights in a stored plan, as the rig's own planner makes them: a dim grey
    from ``early_s`` to its start, then "play now" to its end, whatever its key shows."""
    first, count = span
    now = LedCue(t.start_s, t.end_s, first, count, PLAY_NOW, "now")
    if early_s is None:
        return [now]
    return [LedCue(early_s, t.start_s, first, count, STORED_PRE_CUE, "pre"), now]


def _light_note(
    lights: list[LedCue], t: TimedEvent, span: tuple[int, int], next_s: _Next | None
) -> None:
    """Add a note's lights to its key's (``lights``, in time order): with ``next_s``, its
    "next key" light until it is to be played, then its "play now" light, each after the
    key's light before has gone out; the light just before "play now" goes out
    ``DARK_GAP_S`` before it (at most half way through)."""
    first, count = span
    start = t.start_s
    free = lights[-1].off_s if lights else -math.inf  # the key's light before goes out
    if next_s is not None:
        on = max(next_s.from_s, free)
        on_with = next_s.with_note if on == next_s.from_s else None  # as that note is played
        if on < start:
            lights.append(LedCue(on, start, first, count, NEXT_KEY, "next", on_with))
    if lights and lights[-1].off_s > start - DARK_GAP_S:
        last = lights[-1]
        dark_from = max(start - DARK_GAP_S, (last.on_s + start) / 2)
        lights[-1] = replace(last, off_s=min(last.off_s, dark_from))
    lights.append(LedCue(start, t.end_s, first, count, PLAY_NOW, "now"))
