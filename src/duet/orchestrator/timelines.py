"""Timelines for each part: a bot's carriage commands, a person's light cues (spec §5.3, §5.4).

All times are seconds from the first beat of bar 1. Count-in cues have negative times.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from duet.instruments.kinematics import move_time_s, strike_gap_s
from duet.instruments.profile import KeyboardProfile, RobotProfile
from duet.music.pitch import is_black_key
from duet.music.song import Song
from duet.music.timing import seconds_per_beat, timed_events
from duet.orchestrator.feasibility import check_robot, robot_strikes

HOME_STEPS = 0
COUNT_IN_BARS = 1  # the lights count everyone in for this many bars
# A person's note's dim "get ready" light comes on this many beats before its bright "play
# now" light; in wait mode a key of the note pressed from then on is the note's.
EARLY_LIGHT_BEATS = 1.0

Color = tuple[int, int, int]
PRE_CUE: Color = (40, 40, 40)
PLAY_NOW: Color = (255, 255, 255)
COUNT_IN: Color = (0, 80, 255)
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


def led_span(midi: int, keyboard: KeyboardProfile) -> tuple[int, int] | None:
    """(first LED, count) of the LEDs above a key: those whose centres are over its lit
    part (key_span_mm); on a sparse strip where none is, the LED nearest its middle.
    None for a key the strip does not reach: it stays dark (as KeyGlow has it).
    LED i's centre is (i + 0.5) LED pitches past the strip's start, which is
    ``first_led_mm`` past the lowest key's left edge (as led_count and the views have it)."""
    if not keyboard.contains(midi):
        raise ValueError(f"key {midi} is not on the keyboard")
    a, b = key_span_mm(midi, keyboard)
    a, b = a - keyboard.led.first_led_mm, b - keyboard.led.first_led_mm
    pitch_mm = 1000 / keyboard.led.leds_per_m
    first, last = math.ceil(a / pitch_mm - 0.5), math.floor(b / pitch_mm - 0.5)
    if first > last:
        first = last = math.floor((a + b) / 2 / pitch_mm)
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
    kind: str  # "pre", "now", "count_in"


def led_plan(
    score: Song,
    keyboard: KeyboardProfile,
    lead_beats: float = EARLY_LIGHT_BEATS,
    count_in_bars: int = COUNT_IN_BARS,
    *,
    part: str,
) -> list[LedCue]:
    """The light cues guiding a human through ``part`` on a keyboard, after a count-in.

    The count-in flashes the whole strip, so a note's early light waits for the last
    flash to end: lit sooner, that flash's "off" would put it out."""
    spb = seconds_per_beat(score.meta.tempo_bpm)
    cues = []
    total = led_count(keyboard)
    beats = score.meta.beats_per_bar * count_in_bars
    for i in range(beats):
        on = (i - beats) * spb
        cues.append(LedCue(on, on + spb / 2, 0, total, COUNT_IN, "count_in"))
    counted_in_s = -spb / 2 if beats else 0.0  # the last flash's end
    for t in timed_events(score, part):
        span = led_span(t.event.pitch, keyboard)
        if span is None:  # a key past the strip's end: played unlit
            continue
        first, count = span
        pre_on = max(t.start_s - lead_beats * spb, counted_in_s)
        if pre_on < t.start_s:
            cues.append(LedCue(pre_on, t.start_s, first, count, PRE_CUE, "pre"))
        cues.append(LedCue(t.start_s, t.end_s, first, count, PLAY_NOW, "now"))
    return sorted(cues, key=lambda c: (c.on_s, c.first_led))
