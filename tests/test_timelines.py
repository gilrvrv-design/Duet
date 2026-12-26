from dataclasses import replace

import pytest

from duet.instruments.profile import KeyboardProfile, keyboard_profile, robot_profile
from duet.music.pitch import is_black_key
from duet.orchestrator.performers import fitted_to_keys, keyboards_set_up, strip_over
from duet.orchestrator.timelines import (
    COUNT_IN,
    DARK_GAP_S,
    FINISH,
    FINISH_FLASH_S,
    FINISH_FLASHES,
    NEXT_KEY,
    PLAY_NOW,
    InfeasibleSongError,
    calibration_frames,
    carriage_timeline,
    key_span_mm,
    led_count,
    led_plan,
    led_span,
    white_keys,
)
from duet.protocol import LED_STRIP, Channel
from helpers import make_song

BOTTLES = robot_profile()
PIANO = keyboard_profile()


def test_the_carriage_timeline_moves_just_in_time():
    score = make_song(robot=[(1, 1, 1, "C5"), (1, 3, 1, "E5"), (2, 1, 1, "E5")])
    plan = carriage_timeline(score, BOTTLES, part="robot")
    first, second, third = plan.commands
    assert first.sound_s == 0 and first.fire_s == pytest.approx(-0.012)
    assert first.move_start_s < first.fire_s
    assert plan.preroll_s == pytest.approx(-first.move_start_s)
    assert second.target_steps == 5680
    assert second.move_start_s == pytest.approx(second.fire_s - second.move_s)
    assert second.move_start_s > first.fire_s + first.pulse_us / 1e6
    assert third.move_s == 0


def test_an_unlimited_carriage_still_travels_and_strikes_when_it_arrives():
    """DUET_CARRIAGE_SPEED=unlimited frees the plan, not the motor: the carriage still
    moves to each bottle, and a leap too fast for it is struck late, never skipped."""
    from duet.instruments.instrument import as_set

    free = type(BOTTLES)(as_set(BOTTLES.instrument, "unlimited"))
    leaps = make_song(robot=[(1, 1 + i * 0.25, 0.25, p) for i, p in enumerate(["C5", "C6"] * 3)])
    commands = carriage_timeline(leaps, free, part="robot").commands
    assert all(c.move_s > 0 for c in commands)  # every note is another bottle
    for before, c in zip(commands, commands[1:], strict=False):
        assert c.move_start_s >= before.fire_s + before.pulse_us / 1e6  # struck, then leaves
        assert c.move_start_s == pytest.approx(c.fire_s - c.move_s)  # there when it strikes
    assert commands[-1].sound_s > 5 * 0.125  # 120 bpm: written at 0.625 s, heard later


def test_the_carriage_timeline_refuses_infeasible_songs():
    with pytest.raises(InfeasibleSongError, match="no bottle"):
        carriage_timeline(make_song(robot=[(1, 1, 1, "C#5")]), BOTTLES, part="robot")


def test_led_strip_covers_keyboard():
    assert led_count(PIANO) == 176  # 52 white keys * 23.5 mm at 144/m


def test_white_keys_are_counted_from_any_key_to_any_key():
    assert white_keys(21, 109) == 52  # A0..C8
    assert white_keys(60, 48) == 0
    for low in range(0, 24):
        for high in range(0, 48):
            expected = sum(not is_black_key(m) for m in range(low, high))
            assert white_keys(low, high) == expected


def test_each_key_lights_its_own_leds_over_where_it_is():
    """KeyGlow's geometry: no LED lights two keys, every key lights at least one, and
    black keys sit where they really are, off-centre (C# left of the C-D line, D# right
    of D-E's; F# left, A# right)."""
    spans = [led_span(m, PIANO) for m in range(21, 109)]
    leds = [i for first, count in spans for i in range(first, first + count)]
    assert len(leds) == len(set(leds)) and leds == sorted(leds)  # in order, none shared
    assert all(1 <= count <= 3 for _, count in spans)
    assert spans[0][0] == 0 and spans[-1][0] + spans[-1][1] == led_count(PIANO)  # A0 .. C8
    w = PIANO.led.white_key_mm

    def middle(m):
        a, b = key_span_mm(m, PIANO)
        return (a + b) / 2

    c4 = key_span_mm(60, PIANO)[0] - PIANO.led.key_gap_mm / 2  # C4's left edge
    assert middle(61) < c4 + w < middle(62)  # C# sits left of the C|D line's centre..
    assert middle(61) == pytest.approx(c4 + 1.5 * 3 * w / 5)  # .. at 1.5 fifths of C-E
    assert middle(63) == pytest.approx(c4 + 3.5 * 3 * w / 5)
    assert middle(70) == pytest.approx(c4 + 3 * w + 5.5 * 4 * w / 7)  # A#: F-B in sevenths
    a, b = key_span_mm(62, PIANO)  # D: between its black neighbours, with the gaps
    assert a == pytest.approx(middle(61) + PIANO.led.black_key_mm / 2 + PIANO.led.key_gap_mm / 2)
    assert b == pytest.approx(middle(63) - PIANO.led.black_key_mm / 2 - PIANO.led.key_gap_mm / 2)
    with pytest.raises(ValueError):
        led_span(10, PIANO)


def test_a_sparse_strip_still_lights_one_led_per_key():
    sparse = PIANO.with_leds_per_m(30)  # 33 mm between LEDs: wider than a key
    assert all(led_span(m, sparse)[1] == 1 for m in range(21, 109))


def test_every_key_lights_as_many_leds_as_the_others_of_its_colour():
    """On a dense strip (a 25-key board, C3-C5, 332 LEDs a metre) each white key lights 3
    LEDs and each black key 2, the middle ones of those over it; the highest key, C5, with
    no black key beside it, lights all those over it, as before the counts."""
    mini = Channel(
        kind=LED_STRIP, count=101, strip_key=48, leds_per_m=332, white_key_mm=19.5, low=48, high=72
    )
    keyboard = KeyboardProfile(strip_over(PIANO.instrument, mini))
    assert (keyboard.led.white_key_leds, keyboard.led.black_key_leds) == (3, 2)
    spans = {m: led_span(m, keyboard) for m in range(48, 73)}
    assert all(spans[m][1] == (2 if is_black_key(m) else 3) for m in range(48, 72))
    uncounted = keyboard.led.revised({"white_key_leds": None, "black_key_leds": None})
    whole = KeyboardProfile(keyboard.instrument.revised({"human": {"guide": uncounted}}))
    assert spans[72] == led_span(72, whole) == (91, 6)  # C5: as it was
    for m in range(48, 72):  # within the LEDs over the key, nearest its middle
        (first, count), (a, n) = spans[m], led_span(m, whole)
        assert a <= first and first + count <= a + n and abs(2 * first + count - 2 * a - n) <= 1
    lit = sorted(spans.values())
    assert all(f + c <= g for (f, c), (g, _) in zip(lit, lit[1:], strict=False))  # no LED shared


def test_led_plan_cues():
    score = make_song(pianist=[(1, 1, 1, "C4"), (1, 3, 2, "E4")], tempo=120)
    cues = led_plan(score, PIANO, part="pianist")
    kinds = [c.kind for c in cues]
    assert kinds.count("count_in") == 4
    assert kinds.count("now") == 2 and len(kinds) == 6  # one light a note: when to play it
    now = [c for c in cues if c.kind == "now"]
    assert [(c.on_s, c.off_s, c.color) for c in now] == [(0.0, 0.5, PLAY_NOW), (1.0, 2.0, PLAY_NOW)]
    assert cues[0].on_s == -2.0
    assert "next" not in kinds and "finish" not in kinds  # neither unless asked for


def _on(cues, kind, first_led):
    return [c for c in cues if c.kind == kind and c.first_led == first_led]


def test_the_song_ends_with_the_whole_strip_flashing_white_as_keyglow_s():
    """Once the last note of the song has ended (the bot's here, after the pianist's),
    the whole strip flashes white three times, 150 ms on and 150 ms off, as KeyGlow's
    finishSong does."""
    score = make_song(pianist=[(1, 1, 1, "C4")], robot=[(1, 2, 2, "C5")], tempo=120)
    flashes = [c for c in led_plan(score, PIANO, part="pianist", finish=True) if c.kind == "finish"]
    assert (FINISH_FLASHES, FINISH_FLASH_S, FINISH) == (3, 0.15, (255, 255, 255))
    ons = [1.5 + 2 * FINISH_FLASH_S * i for i in range(FINISH_FLASHES)]
    assert [(c.on_s, c.off_s) for c in flashes] == [(on, on + FINISH_FLASH_S) for on in ons]
    assert {(c.first_led, c.count, c.color) for c in flashes} == {(0, led_count(PIANO), FINISH)}


def test_a_key_played_twice_in_a_row_goes_dark_before_its_second_play_now_light():
    """C4 twice, legato: the first "play now" light goes out a dark gap before the second
    comes on, so the second press shows as a fresh flash."""
    score = make_song(pianist=[(1, 1, 1, "C4"), (1, 2, 1, "C4")], tempo=120)
    first_led = led_span(60, PIANO)[0]
    cues = led_plan(score, PIANO, count_in_bars=0, part="pianist")
    first, second = _on(cues, "now", first_led)
    assert first.off_s == pytest.approx(second.on_s - DARK_GAP_S)


def test_a_held_note_s_key_stays_lit_until_it_is_let_go_then_flashes_for_its_next_press():
    """A left hand's C2 held a whole bar, again at once for a beat, then a beat's rest:
    its light is on for the whole bar, goes dark DARK_GAP_S before the second press (the
    second's light on time), and goes out as the second note ends."""
    score = make_song(pianist=[(1, 1, 4, "C2"), (2, 1, 1, "C2"), (2, 3, 1, "C2")], tempo=120)
    cues = led_plan(score, PIANO, count_in_bars=0, part="pianist")
    held, again, last = _on(cues, "now", led_span(36, PIANO)[0])
    assert (held.on_s, held.off_s) == (0.0, pytest.approx(2.0 - DARK_GAP_S))
    assert (again.on_s, again.off_s) == (2.0, 2.5)
    assert (last.on_s, last.off_s) == (3.0, 3.5)  # after a rest: dark already, no gap
    assert {c.color for c in (held, again, last)} == {PLAY_NOW}


def test_the_dark_gap_is_long_enough_to_see_and_never_more_than_half_a_light():
    """A tenth of a second or more; a short note's light keeps at least its first half."""
    assert 0.1 <= DARK_GAP_S <= 0.15
    score = make_song(pianist=[(1, 1, 0.25, "C4"), (1, 1.25, 0.25, "C4")], tempo=120)
    first, second = _on(led_plan(score, PIANO, count_in_bars=0, part="pianist"), "now",
                        led_span(60, PIANO)[0])  # fmt: skip
    assert first.off_s == pytest.approx(max(second.on_s - DARK_GAP_S, second.on_s / 2))
    assert second.on_s == 0.125


def test_a_key_is_dark_between_its_notes():
    """C4 for half a beat, then again a beat later: lit for each, dark between."""
    score = make_song(pianist=[(1, 1, 0.5, "C4"), (1, 2, 1, "C4")], tempo=120)
    cues = led_plan(score, PIANO, count_in_bars=0, part="pianist")
    lit = sorted((c for c in cues if c.first_led == led_span(60, PIANO)[0]), key=lambda c: c.on_s)
    assert [(c.on_s, c.off_s, c.kind) for c in lit] == [(0.0, 0.25, "now"), (0.5, 1.0, "now")]


def test_a_note_on_another_key_keeps_the_light_before_as_it_was():
    """C4 then E4, legato: no gap cuts C4's light, which lights other LEDs."""
    score = make_song(pianist=[(1, 1, 1, "C4"), (1, 2, 1, "E4")], tempo=120)
    cues = led_plan(score, PIANO, count_in_bars=0, part="pianist")
    (c4,) = _on(cues, "now", led_span(60, PIANO)[0])
    (e4,) = _on(cues, "now", led_span(64, PIANO)[0])
    assert c4.off_s == e4.on_s == 0.5


def test_the_next_keys_light_only_when_asked_for():
    """C4, E4, G4 two beats apart, with a count-in: while C4 is the one to play (once
    counted in), E4 is next; while E4 is, G4. Each next light comes on as the note two
    before it is played (in wait mode, just after: ``on_with``) and stays until its own
    note is to be played, a dark gap before it turns white."""
    score = make_song(pianist=[(1, 1, 2, "C4"), (1, 3, 2, "E4"), (2, 1, 2, "G4")], tempo=120)
    assert not [c for c in led_plan(score, PIANO, part="pianist") if c.kind == "next"]
    cues = led_plan(score, PIANO, part="pianist", show_next=True)
    nexts = [c for c in cues if c.kind == "next"]
    assert [(c.first_led, c.on_s, c.off_s, c.on_with) for c in nexts] == [
        (led_span(64, PIANO)[0], -0.25, pytest.approx(1.0 - DARK_GAP_S), None),
        (led_span(67, PIANO)[0], 0.0, pytest.approx(2.0 - DARK_GAP_S), 0.0),
    ]
    assert {c.color for c in nexts} == {NEXT_KEY}
    # the rest as without them
    others = [c for c in cues if c.kind != "next"]
    assert others == led_plan(score, PIANO, part="pianist")


def test_each_cue_has_a_colour_of_its_own():
    """Play now is bright white; the next keys a dim colour apart from it. The finish is
    white too, but over the whole strip, flashing."""
    colours = [PLAY_NOW, NEXT_KEY, COUNT_IN]
    assert len(set(colours)) == len(colours)
    assert max(NEXT_KEY) < max(PLAY_NOW)


def test_the_strip_s_offset_moves_every_key_s_leds_the_same_way_as_its_length():
    """first_led_mm: how far the strip starts past A0's left edge. The keys' LEDs move
    back by it, and the strip is that much shorter, so C8's LEDs still end it."""
    inst = PIANO.instrument
    guide = PIANO.led.revised({"first_led_mm": 20.0})
    later = KeyboardProfile(inst.revised({"human": inst.human.revised({"guide": guide})}))
    first, count = led_span(108, later)
    assert first + count == led_count(later) == 173
    assert led_span(60, later)[0] < led_span(60, PIANO)[0]


def test_a_short_strip_lights_only_the_keys_it_reaches():
    """KeyGlow's bench strip: 60 LEDs at 60/m, its first over C2: a metre, C2 to C8. The
    keys below C2 stay dark, and are left out of the lights; so would keys past its end."""
    guide = PIANO.led.revised({"leds_per_m": 60, "first_led_mm": 9 * 23.5, "leds": 60})
    bench = KeyboardProfile(PIANO.instrument.revised({"human": {"guide": guide}}))
    assert led_count(bench) == 60
    assert led_span(35, bench) is None and led_span(36, bench) == (0, 1)  # B1, C2
    assert led_span(108, bench) == (59, 1)  # C8, the strip's last LED
    shorter = KeyboardProfile(
        bench.instrument.revised({"human": {"guide": {**guide.model_dump(), "leds": 50}}})
    )
    assert led_span(108, shorter) is None
    song = make_song(pianist=[(1, 1, 1, "B1"), (1, 2, 1, "C2"), (1, 3, 1, "C8")])
    cues = [c for c in led_plan(song, shorter, count_in_bars=0, part="pianist") if c.kind == "now"]
    assert [(c.first_led, c.count) for c in cues] == [(0, 1)]  # C2 only


def test_a_board_set_up_as_keyglow_lights_the_keys_as_the_board_does():
    """The piano board's greeting says where its strip lies (KeyGlow's bench: 60 LEDs at
    60/m from C2); the Hub then lights the keys as the board's calibration does."""
    strip = Channel(
        kind=LED_STRIP,
        count=60,
        strip_key=36,
        nudge_mm=0,
        leds_per_m=60,
        white_key_mm=23.5,
        low=21,
        high=108,
    )
    bench = KeyboardProfile(strip_over(PIANO.instrument, strip))
    assert led_count(bench) == 60 and bench.led.first_led_mm == 9 * 23.5
    assert [f[0] for f in calibration_frames(bench)] == [0, 10, 20, 30, 39, 49, 59]
    score = make_song(pianist=[(1, 1, 1, "C2")])
    assert keyboards_set_up(score, {}, Channel(kind=LED_STRIP, count=176)) == {}  # the sim
    (keyboard,) = keyboards_set_up(score, {}, strip).values()
    assert keyboard == bench.instrument


def test_a_board_with_narrower_keys_lights_them_as_the_board_does():
    """A 25-key mini keyboard, its white keys 20 mm wide, under a strip of 144 LEDs a
    metre from C3: the black keys and gaps shrink with the white keys, so C4 is 140 mm on
    (LED 20, where a full-size piano's is LED 24), as the board's own key spans
    (test_a_narrower_keyboard_lights_narrower_keys in firmware/test/native/test_core.cpp)."""
    mini = Channel(
        kind=LED_STRIP, count=44, strip_key=48, leds_per_m=144, white_key_mm=20, low=48, high=72
    )
    keyboard = KeyboardProfile(strip_over(PIANO.instrument, mini))
    assert keyboard.led.white_key_mm == 20 and keyboard.led.first_led_mm == 0
    assert (keyboard.low, keyboard.high) == (48, 72)  # the board's piano's keys
    assert keyboard.led.black_key_mm == 11.0 * 20 / 23.5
    assert keyboard.led.key_gap_mm == 1.5 * 20 / 23.5
    assert [led_span(m, keyboard) for m in (48, 49)] == [(0, 2), (2, 1)]
    assert led_span(60, keyboard)[0] == 20 and led_span(72, keyboard)[0] == 40
    full = KeyboardProfile(strip_over(PIANO.instrument, replace(mini, white_key_mm=23.5)))
    assert led_span(60, full)[0] == 24


def test_a_song_beyond_the_boards_keys_is_fitted_onto_them():
    """A practice on a 25-key board (C3-C5) fits a part that goes past it onto its keys
    (duet.conductor.live): the keys are the board's, as it set them up."""
    mini = Channel(kind=LED_STRIP, count=101, strip_key=48, leds_per_m=332, low=48, high=72)
    mini = replace(mini, white_key_mm=19.5)
    score = make_song(pianist=[(1, 1, 1, "C5"), (1, 2, 1, "G5"), (1, 3, 1, "A5")])
    fitted, (fit,) = fitted_to_keys(score, keyboards_set_up(score, {}, mini))
    assert [e.pitch for e in fitted.events] == [60, 67, 69]  # an octave down: all three on
    assert (fit.octaves, fit.folded, fit.dropped, fit.low, fit.high) == (-1, 0, 0, 48, 72)
