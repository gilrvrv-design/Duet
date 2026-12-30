"""The rig's lights: the LED strip over the piano's keys. Which LEDs are over a key, the
colour of each light, and the LED frames that show a light (``LightAt``) on a strip.

The planner and the conductor say which key to light, when and as what; the LEDs are the
strip's business. A board that takes lights works them out itself, the same way
(firmware/lib/duet_core/src/duet_led_strip.hpp; the conformance suite keeps the two the
same); for one on firmware that takes only LED frames, and in a plan file, this module does.
"""

from __future__ import annotations

import math
from dataclasses import replace

from duet.instruments.profile import KeyboardProfile
from duet.music.pitch import is_black_key
from duet.protocol import LedFrameAt, Light, LightAt

Color = tuple[int, int, int]
# A key lights white only when it is to be played; the strip's other lights are each a
# colour of its own, and the finish is white over the whole strip, flashing. The same as
# kLights in firmware/lib/duet_core/src/duet_lights.hpp.
COLORS: dict[Light, Color] = {
    Light.PLAY: (255, 255, 255),
    Light.NEXT: (0, 30, 80),  # a dim azure, as the page's
    Light.EARLY: (40, 40, 40),
    Light.COUNT_IN: (0, 80, 255),
    Light.FINISH: (255, 255, 255),
    Light.YOUR_TURN: (0, 40, 90),  # a soft blue
}
OFF: Color = (0, 0, 0)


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


def led_frame(light: LightAt, keyboard: KeyboardProfile) -> LedFrameAt | None:
    """``light`` as the frame that shows it on the strip over ``keyboard``; None for a key
    the strip does not reach: it stays dark."""
    span = (0, led_count(keyboard)) if light.key is None else led_span(light.key, keyboard)
    if span is None:
        return None
    color = COLORS[light.light] if light.on else OFF
    return LedFrameAt(light.t_us, *span, color, seq=light.seq, ch=light.ch)


class StripLights:
    """The lights on the strip over ``keyboard``, one after another. On a sparse strip two
    keys may share an LED: it shows the key to play before any other light, and goes out
    with the last of them."""

    def __init__(self, keyboard: KeyboardProfile) -> None:
        self.keyboard = keyboard
        self.lit: dict[int, Light] = {}  # key -> its light, while it is on

    def all_out(self) -> None:
        """The strip made dark, as a board does when a performance starts or stops."""
        self.lit.clear()

    def frame(self, light: LightAt) -> LedFrameAt | None:
        """The frame that shows ``light`` on the strip as it is now (``led_frame``)."""
        frame = led_frame(light, self.keyboard)
        if light.key is None:
            self.all_out()  # the whole strip shows it, or goes dark
        else:
            self.lit.pop(light.key, None)
            if light.on:
                self.lit[light.key] = light.light  # the newest last
        if frame is None or light.key is None:
            return frame
        shown = [
            lit
            for key, lit in self.lit.items()
            if led_span(key, self.keyboard) == (frame.first, frame.count)
        ]
        if not shown:
            return frame
        return replace(frame, rgb=COLORS[Light.PLAY if Light.PLAY in shown else shown[-1]])
