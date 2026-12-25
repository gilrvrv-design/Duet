from dataclasses import dataclass, field

import pytest

from duet.conductor.perform import State, VirtualClock, one_rig, perform
from duet.instruments.profile import keyboard_profile, robot_profile
from duet.listener.listening import VirtualPianist
from duet.music.song import load_song
from duet.orchestrator.performers import in_use
from duet.orchestrator.plan import build_plan
from duet.protocol import Home, MoveAt, StrikeAt, message_time_us
from duet.rig_sim.rig import SimulatedRig
from duet.studio.cli import main
from helpers import EXAMPLE, make_song

BOTTLES = robot_profile()
PIANO = keyboard_profile()


def test_messages_are_sorted_numbered_and_serialisable():
    score = make_song(robot=[(1, 1, 1, "C5"), (1, 3, 1, "G5")], pianist=[(1, 1, 2, "C4")])
    plan = build_plan(score, instruments=in_use(BOTTLES, PIANO)).at(5_000_000)
    messages, planned = plan.messages, plan.planned
    times = [message_time_us(m) for m in messages]
    assert times == sorted(times)
    assert [m.seq for m in messages] == list(range(len(messages)))
    assert sum(isinstance(m, StrikeAt) for m in messages) == 2
    assert sum(isinstance(m, MoveAt) for m in messages) == 2
    assert '"type":"strike_at"' in next(m for m in messages if isinstance(m, StrikeAt)).to_json()
    assert [(p.part, p.pitch) for p in planned] == [("pianist", 60), ("robot", 72), ("robot", 79)]


def test_simulated_performance_plays_every_note_on_time():
    score = load_song(EXAMPLE)
    rig = SimulatedRig(BOTTLES)
    perf = perform(score, one_rig(score, [rig]), VirtualClock(), instruments=in_use(BOTTLES, PIANO))
    rig.run()
    assert rig.faults == []
    robot_planned = [p for p in perf.planned if p.performer == "bot"]
    assert [s.pitch for s in rig.sounds] == [p.pitch for p in robot_planned]
    assert all(abs(s.t_us - p.t_us) <= 1 for s, p in zip(rig.sounds, robot_planned, strict=True))
    assert perf.states == [
        State.IDLE,
        State.PREPARING,
        State.COUNT_IN,
        State.PLAYING,
        State.ENDING,
        State.REVIEW,
    ]
    assert isinstance(rig.received, list)


def test_in_play_mode_each_key_is_heard_as_it_is_played():
    """Not when the next command goes to the rig: a page plays the virtual pianist's notes
    as it hears of them, and a keyboard's keys are timed as they are heard."""

    @dataclass
    class Noted(VirtualPianist):
        heard_late: list[int] = field(default_factory=list)

        def poll(self, clock):
            new = super().poll(clock)
            self.heard_late += [clock.now_us() - n.t_us for n in new]
            return new

    # one note starts, and ends, within another: few commands come between them
    score = make_song(pianist=[(1, 1, 4, "C5"), (1, 2.5, 0.5, "A4"), (2, 1, 1, "B4")])
    pianist = Noted()
    perform(
        score,
        one_rig(score, [SimulatedRig(BOTTLES)]),
        VirtualClock(),
        instruments=in_use(BOTTLES, PIANO),
        keys=pianist,
        mode="play",
    )
    assert pianist.heard_late == [0, 0, 0]


def test_simulator_catches_a_bad_plan():
    rig = SimulatedRig(BOTTLES)
    for msg in (
        Home(),
        MoveAt(0, 16880, 500, 5000, seq=1, ch=0),
        StrikeAt(100_000, 20000, seq=2, ch=0),
    ):
        rig.send(msg)
    rig.run()
    assert rig.fault_codes == ["NOT_ARRIVED"]
    assert str(rig.faults[0]) == "t=100000: NOT_ARRIVED: strike before the carriage arrived"
    assert rig.sounds == []


def test_cli_check_play_convert_repair(tmp_path, capsys):
    assert main(["check", str(EXAMPLE)]) == 0
    assert "robot (bot): playable" in capsys.readouterr().out
    midi = tmp_path / "rain.mid"
    assert main(["convert", str(EXAMPLE), str(midi)]) == 0
    assert main(["play", str(midi), "--sim"]) == 0
    assert "robot (bot): 9/9 notes, max timing error 0 us" in capsys.readouterr().out

    hard = tmp_path / "hard.json"
    hard.write_text(make_song(robot=[(1, 1, 0.25, "C5"), (1, 1.25, 0.25, "C6")]).to_json())
    assert main(["check", str(hard)]) == 1
    fixed = tmp_path / "fixed.json"
    assert main(["repair", str(hard), str(fixed)]) == 0
    assert main(["check", str(fixed)]) == 0
    assert main(["play", str(hard), "--sim"]) == 0
    assert main(["play", str(hard)]) == 2


def test_a_part_needs_a_device_with_its_kind_of_channel():
    """A person's light cues need an LED strip; a board with only a carriage refuses."""

    class CarriageOnly:
        channels = {"carriage_striker": 0}
        leds = 0

        def send(self, msg):
            pass

        def wait_ready(self, timeout_s):
            pass

    score = make_song(robot=[(1, 1, 1, "C5")], pianist=[(1, 1, 2, "C4")])
    with pytest.raises(ValueError, match=r"part 'pianist'.*no \['led_strip'\]"):
        perform(
            score,
            one_rig(score, [CarriageOnly()]),
            VirtualClock(),
            instruments=in_use(BOTTLES, PIANO),
        )


def test_bot_notes_keep_their_bars():
    """On a downbeat, seconds / beats can land a hair short of the bar: the bar is the
    score's, not recomputed (at 90 bpm bars 8, 15, 26, ... came out one early)."""
    score = make_song(robot=[(bar, 1, 1, "C5") for bar in range(1, 33)], tempo=90)
    bars = [n.bar for n in build_plan(score).planned if n.performer == "bot"]
    assert bars == list(range(1, 33))


def test_in_wait_mode_the_pianist_sees_each_note_s_light_only_when_it_is_to_be_played():
    from duet.listener.listening import SimulatedPianist
    from duet.orchestrator.timelines import PLAY_NOW, led_count, led_span

    song = load_song(EXAMPLE)
    clock = VirtualClock()
    rig = SimulatedRig(BOTTLES, clock=clock)
    keys = SimulatedPianist(reaction_s=0.4)
    perf = perform(song, one_rig(song, [rig]), clock, instruments=in_use(BOTTLES, PIANO),
                   keys=keys, mode="wait")  # fmt: skip
    rig.run()
    leds = led_count(PIANO)
    for note in perf.played:
        first_led, count = led_span(note.pitch, PIANO)
        lit = rig.strip_at(note.t_us - 1, leds)[first_led : first_led + count]
        assert lit == [PLAY_NOW] * count, f"no light for {note.pitch} as it was played"
    first_led, count = led_span(perf.played[0].pitch, PIANO)  # on the first beat
    quarter_beat_us = round(60 / song.meta.tempo_bpm / 4 * 1e6)
    before = rig.strip_at(perf.start_us - quarter_beat_us, leds)[first_led : first_led + count]
    assert before == [(0, 0, 0)] * count, "the first note lit before its time"


def test_in_wait_mode_the_next_keys_change_as_the_pianist_plays_and_the_song_ends_lit():
    """With show_next, the strip shows the key after the one to play in its own colour,
    until it is to be played, however late the one before is; once the song has ended, every key
    flashes white three times, then none."""
    from duet.listener.listening import SimulatedPianist
    from duet.orchestrator.timelines import (
        FINISH,
        FINISH_FLASH_S,
        FINISH_FLASHES,
        NEXT_KEY,
        PLAY_NOW,
        led_count,
        led_span,
    )

    notes = [(1, 1, 2, "C4"), (1, 3, 2, "E4"), (2, 1, 2, "G4")]
    song = make_song(robot=[(1, 1, 1, "C5")], pianist=notes)
    clock = VirtualClock()
    rig = SimulatedRig(BOTTLES, clock=clock)
    perf = perform(song, one_rig(song, [rig]), clock, instruments=in_use(BOTTLES, PIANO),
                   keys=SimulatedPianist(reaction_s=0.4), mode="wait", show_next=True)  # fmt: skip
    rig.run()
    leds = led_count(PIANO)

    def colour(pitch, t_us):
        first_led, _ = led_span(pitch, PIANO)
        return rig.strip_at(t_us, leds)[first_led]

    c4, e4, g4 = perf.played
    assert colour(64, c4.t_us - 1) == NEXT_KEY  # waiting for C4: E4 is next
    assert colour(67, c4.t_us - 1) == (0, 0, 0)  # G4 not yet
    assert colour(67, c4.t_us + 10_000) == NEXT_KEY  # C4 played: G4 is
    assert colour(64, c4.t_us + 10_000) == NEXT_KEY  # E4: next until its time
    assert colour(64, e4.t_us - 1) == PLAY_NOW
    end_us = g4.t_us + 1_000_000  # G4 has ended (two beats, at 120 bpm: 1 s)
    flash_us = round(FINISH_FLASH_S * 1e6)
    for i in range(FINISH_FLASHES):  # the whole strip white, then dark, each half a flash in
        on_us = end_us + 2 * flash_us * i
        assert rig.strip_at(on_us + flash_us // 2, leds) == [FINISH] * leds
        assert rig.strip_at(on_us + flash_us * 3 // 2, leds) == [(0, 0, 0)] * leds
    assert rig.strip_at(end_us + 10 * flash_us, leds) == [(0, 0, 0)] * leds


def test_in_wait_mode_a_held_note_s_light_stays_on_until_it_is_let_go():
    """A left hand's C2 held a whole bar under a tune: its light stays white while it is
    held, however long the pianist took over the tune's notes meanwhile, and goes out at
    its end, shifted as the performance waited."""
    from duet.listener.listening import SimulatedPianist
    from duet.orchestrator.timelines import PLAY_NOW, led_count, led_span

    tune = [(1, 1, 1, "C4"), (1, 2, 1, "D4"), (1, 3, 1, "E4"), (1, 4, 1, "F4")]
    song = make_song(robot=[(1, 1, 1, "C5")], pianist=[(1, 1, 4, "C2"), *tune, (2, 1, 1, "G4")])
    clock = VirtualClock()
    rig = SimulatedRig(BOTTLES, clock=clock)
    perf = perform(song, one_rig(song, [rig]), clock, instruments=in_use(BOTTLES, PIANO),
                   keys=SimulatedPianist(reaction_s=0.4), mode="wait")  # fmt: skip
    rig.run()
    leds = led_count(PIANO)
    first_led, count = led_span(36, PIANO)

    def c2(t_us):
        return rig.strip_at(t_us, leds)[first_led : first_led + count]

    pressed = {n.pitch: n.t_us for n in perf.played}
    for pitch in (60, 62, 64, 65):  # held through each of the tune's presses
        assert c2(pressed[pitch] + 10_000) == [PLAY_NOW] * count, pitch
    assert c2(pressed[67] + 10_000) == [(0, 0, 0)] * count  # let go by the next bar


def test_in_wait_mode_a_key_to_press_again_goes_dark_then_lights_on_time():
    """C2 held two beats, then again: its light goes out DARK_GAP_S before the second
    press is due (shifted as the performance waited), and is on again when it is."""
    from duet.listener.listening import SimulatedPianist
    from duet.orchestrator.timelines import DARK_GAP_S, PLAY_NOW, led_count, led_span

    song = make_song(robot=[(1, 1, 1, "C5")], pianist=[(1, 1, 2, "C2"), (1, 3, 2, "C2")])
    clock = VirtualClock()
    rig = SimulatedRig(BOTTLES, clock=clock)
    perf = perform(song, one_rig(song, [rig]), clock, instruments=in_use(BOTTLES, PIANO),
                   keys=SimulatedPianist(reaction_s=0.4), mode="wait")  # fmt: skip
    rig.run()
    leds = led_count(PIANO)
    first_led, count = led_span(36, PIANO)

    def c2(t_us):
        return rig.strip_at(t_us, leds)[first_led : first_led + count]

    first, second = perf.played
    cue = second.t_us - 400_000  # its light comes on as it is due; pressed 0.4 s later
    gap_us = round(DARK_GAP_S * 1e6)
    assert c2(cue - gap_us - 10_000) == [PLAY_NOW] * count  # still held
    assert c2(cue - gap_us // 2) == [(0, 0, 0)] * count  # dark: to be pressed again
    assert c2(cue) == [PLAY_NOW] * count  # on time
    assert c2(second.t_us + 10_000) == [PLAY_NOW] * count  # and held
