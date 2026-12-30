"""The lights on a strip (duet.instruments.lights): the LEDs and colour of each, on the Hub
for a board on older firmware, and the same on the firmware's own strip
(tests/conformance/test_firmware_replay.py)."""

from dataclasses import replace

from duet.instruments.lights import COLORS, OFF, StripLights, led_count, led_frame, led_span
from duet.instruments.profile import KeyboardProfile, keyboard_profile
from duet.orchestrator.performers import strip_over
from duet.protocol import PIANO_STRIP, Channel, LedFrameAt, Light, LightAt, parse_message

PIANO = keyboard_profile()
C4, CS4 = 60, 61


def under(**strip) -> KeyboardProfile:
    """The piano under the piano board's strip (60 LEDs at 60 a metre from C2), changed so."""
    return KeyboardProfile(strip_over(PIANO.instrument, replace(PIANO_STRIP, **strip)))


def test_each_light_has_a_colour_and_play_now_is_the_brightest():
    assert set(COLORS) == set(Light)
    by_key = [COLORS[light] for light in (Light.PLAY, Light.NEXT, Light.EARLY)]
    assert len(set(by_key)) == 3 and COLORS[Light.PLAY] == (255, 255, 255)
    assert max(COLORS[Light.NEXT]) < max(COLORS[Light.PLAY])


def test_a_light_is_shown_over_its_key_or_the_whole_strip():
    on = LightAt(5, Light.NEXT, True, C4, seq=3, ch=1)
    assert led_frame(on, PIANO) == LedFrameAt(
        5, *led_span(C4, PIANO), COLORS[Light.NEXT], seq=3, ch=1
    )
    assert led_frame(replace(on, on=False), PIANO).rgb == OFF
    whole = led_frame(LightAt(5, Light.COUNT_IN, True), PIANO)
    assert (whole.first, whole.count) == (0, led_count(PIANO))


def test_a_key_past_the_strip_stays_dark():
    assert led_frame(LightAt(5, Light.PLAY, True, 21), under()) is None


def shown(keyboard, *lights) -> list:
    strip = StripLights(keyboard)
    return [strip.frame(LightAt(t, *light)).rgb for t, light in enumerate(lights)]


def test_two_keys_that_share_an_led_show_the_one_to_play():
    """At 60 LEDs a metre C#4 and D4 have one LED between them: the "next key" light of
    one leaves the other's "play now" light on, and it goes out with the last."""
    sparse, d4 = under(), CS4 + 1
    assert led_span(CS4, sparse) == led_span(d4, sparse)
    assert led_span(CS4, PIANO) != led_span(d4, PIANO)
    lights = [(Light.PLAY, True, CS4), (Light.NEXT, True, d4), (Light.PLAY, False, CS4),
              (Light.NEXT, False, d4)]  # fmt: skip
    play, following = COLORS[Light.PLAY], COLORS[Light.NEXT]
    assert shown(sparse, *lights) == [play, play, following, OFF]
    assert shown(PIANO, *lights) == [play, following, OFF, OFF]  # each its own


def test_a_light_over_the_whole_strip_puts_out_every_key_s():
    lights = [(Light.PLAY, True, CS4), (Light.FINISH, True), (Light.FINISH, False),
              (Light.PLAY, False, CS4 + 1)]  # fmt: skip
    assert shown(under(), *lights)[-1] == OFF


def test_a_light_goes_over_the_wire_with_a_key_only_if_it_is_a_key_s():
    key, whole = LightAt(5, Light.PLAY, True, C4, ch=1), LightAt(5, Light.COUNT_IN, False, ch=1)
    assert key.to_dict() == {
        "type": "light_at", "seq": 0, "t_us": 5, "light": "play", "on": True, "key": 60, "ch": 1,
    }  # fmt: skip
    assert "key" not in whole.to_dict()
    assert [parse_message(m.to_json()) for m in (key, whole)] == [key, whole]


def test_only_a_strip_that_takes_lights_says_so():
    assert PIANO_STRIP.to_dict()["lights"] is True
    old = replace(PIANO_STRIP, lights=False)
    assert "lights" not in old.to_dict()
    assert parse_message(old.to_json()) == old and isinstance(old, Channel)
