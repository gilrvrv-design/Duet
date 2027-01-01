"""Hearing the expected notes (duet.listener.expected): "was it this note?", as wait mode
asks it, on synthesized piano tones in a quiet room."""

import numpy as np
import pytest

from duet.instruments.profile import robot_profile
from duet.listener.expected import ExpectedNotes
from duet.rig_sim.audio import bottle_tone, piano_tone

SR = 22050
C3, C4, CS4, E4, G4, C5 = 48, 60, 61, 64, 67, 72


def scene(notes: list[tuple[float, int]], seconds: float = 2.0, bottles=()) -> np.ndarray:
    """A room (faint noise) with piano notes, (time in s, pitch), and bottles struck."""
    audio = np.random.default_rng(1).normal(0, 0.002, round(seconds * SR))
    robot = robot_profile()
    for t_s, pitch in notes:
        tone = piano_tone(pitch, 90, SR)
        start = round(t_s * SR)
        audio[start : start + tone.size] += tone[: audio.size - start]
    for t_s, pitch in bottles:
        bottle = robot.notes[robot.bottle_index(pitch)]
        tone = 0.5 * bottle_tone(bottle.hz, robot.sound.partials, robot.sound.decay_ms / 1000, SR)
        start = round(t_s * SR)
        audio[start : start + tone.size] += tone[: audio.size - start]
    return audio.astype(np.float32)


def listen(audio: np.ndarray, expect, since_s: float = 0.0, at_s: float = 0.0, ears=None):
    """Feed ``audio`` in blocks as a microphone would; ``expect`` is given at ``at_s``."""
    ears = ears or ExpectedNotes(SR)
    block = 512
    told = False
    for start in range(0, audio.size, block):
        t0_us = round(start / SR * 1e6)
        if not told and t0_us >= at_s * 1e6:
            ears.expect(expect, round(since_s * 1e6))
            told = True
        ears.feed(audio[start : start + block], t0_us)
    return ears


def test_the_note_waited_for_is_heard_when_pressed():
    ears = listen(scene([(0.5, C4)]), [C4])
    assert ears.all_heard
    assert abs(ears.heard[C4] - 500_000) < 150_000  # about when the key went down


def test_a_key_outside_the_middle_has_a_look_of_its_own_length():
    from duet.listener.expected import FRAME_S, look_s

    assert look_s(48) == look_s(60) == look_s(84) == FRAME_S  # C3..C6: as KeyGlow tested
    assert look_s(36) == pytest.approx(2 * FRAME_S)  # an octave lower: twice as long
    assert look_s(96) < look_s(85) < FRAME_S / 2  # short enough for a string tuned sharp


def test_a_low_key_waited_for_is_heard_and_its_neighbour_is_not():
    A1, AS1 = 33, 34
    ears = listen(scene([(0.5, A1)]), [A1])
    assert abs(ears.heard[A1] - 500_000) < 150_000  # when the key went down, as a middle key's
    assert not listen(scene([(0.5, AS1)]), [A1]).heard


def test_a_neighbouring_semitone_or_another_octave_is_not_the_note():
    for wrong in (CS4, C3, C5):
        assert not listen(scene([(0.5, wrong)]), [C4]).heard, wrong


def test_the_room_alone_is_no_note():
    assert not listen(scene([]), [C4]).heard


def test_a_chord_needs_every_note():
    assert not listen(scene([(0.5, C4), (0.5, E4)]), [C4, E4, G4]).all_heard
    ears = listen(scene([(0.5, C4), (0.5, E4), (0.5, G4)]), [C4, E4, G4])
    assert ears.all_heard


def test_an_octave_pair_is_heard_once_the_lower_note_was_heard_alone():
    """C5 hides in C4's overtones: alone, C4 must not pass for the pair. Once C4 was
    heard alone, the listener knows how this piano sounds it, and hears the pair."""
    assert not listen(scene([(0.5, C4)]), [C4, C5]).all_heard
    ears = listen(scene([(0.3, C4)]), [C4])  # heard alone first: learned
    assert ears.all_heard
    pair = scene([(0.3, C4), (0.3, C5)])
    later = listen(pair, [C4, C5], ears=ears)
    assert later.all_heard


def test_the_previous_note_fading_is_not_a_new_press():
    """E4 again: the one still sounding does not count; pressed again, it does."""
    still = listen(scene([(0.2, E4)], seconds=1.5), [E4], since_s=0.8, at_s=0.8)
    assert not still.heard
    again = listen(scene([(0.2, E4), (1.0, E4)], seconds=1.8), [E4], since_s=0.8, at_s=0.8)
    assert again.all_heard and again.heard[E4] > 900_000


def test_a_press_just_before_the_wait_began_counts():
    """The conductor allows a press slightly early: what was heard is judged again."""
    ears = listen(scene([(0.5, C4)], seconds=1.5), [C4], since_s=0.3, at_s=0.9)
    assert ears.all_heard


def test_a_bottle_on_the_note_is_not_the_pianist():
    ears = ExpectedNotes(SR, robot=robot_profile())
    ears.bottle_struck(500_000, C5)
    assert not listen(scene([], bottles=[(0.5, C5)]), [C5], ears=ears).heard


class Microphone:
    """One that hears ``audio`` as ``clock`` runs."""

    def __init__(self, audio, clock):
        self.audio, self.clock, self.sent = audio, clock, 0

    def read(self):  # what arrived up to now
        upto = min(self.audio.size, round(self.clock.now_us() / 1e6 * SR))
        block, t0 = self.audio[self.sent : upto], round(self.sent / SR * 1e6)
        self.sent = upto
        return block, t0


def test_wait_mode_hears_two_notes_played_ahead_through_the_microphone():
    """Both keys pressed over a second before the first is due: the second is listened for
    as soon as the first is heard, not once it is due, its sound long gone by."""
    from duet.conductor.perform import VirtualClock
    from duet.listener.mic import MicKeys, MicListener
    from test_listening import run_two_keys

    clock = VirtualClock()
    audio = scene([(2.5, C4), (3.0, E4)], seconds=8.0)
    perf = run_two_keys(MicKeys(MicListener(SR), Microphone(audio, clock), timeout_s=1.0), clock)
    assert perf.waited_us == 0
    second = next(n for n in perf.played if n.pitch == E4)
    assert abs(second.t_us - 3_000_000) < 150_000


def test_wait_mode_by_microphone_hears_a_key_pressed_right_after_the_last():
    """50 ms apart, both before they are due: the rig waits for neither (it once took no
    key for 100 ms after the last, and waited on for one already pressed)."""
    from duet.conductor.perform import VirtualClock
    from duet.listener.mic import MicKeys, MicListener
    from test_listening import run_two_keys

    clock = VirtualClock()
    audio = scene([(3.0, C4), (3.05, E4)], seconds=8.0)
    perf = run_two_keys(MicKeys(MicListener(SR), Microphone(audio, clock), timeout_s=1.0), clock)
    assert perf.waited_us == 0


def test_wait_mode_by_microphone_does_not_take_a_key_s_attack_for_the_next_note():
    """C4 struck and held, its attack rising over two looks: the F2 due after it, whose
    overtone it is, is not taken as pressed; the pianist is waited for."""
    from duet.conductor.perform import VirtualClock, one_rig, perform
    from duet.instruments.profile import keyboard_profile
    from duet.listener.mic import MicKeys, MicListener
    from duet.orchestrator.performers import in_use
    from duet.rig_sim.rig import SimulatedRig
    from helpers import make_song

    robot, clock = robot_profile(), VirtualClock()
    song = make_song(pianist=[(1, 1, 1, "C4"), (1, 2, 1, "F2")], tempo=60)
    keys = MicKeys(
        MicListener(SR), Microphone(scene([(4.3, C4)], seconds=8.0), clock), timeout_s=1.0
    )
    perf = perform(
        song, one_rig(song, [SimulatedRig(robot)]), clock,
        instruments=in_use(robot, keyboard_profile()), keys=keys, mode="wait",
    )  # fmt: skip
    assert perf.waited_us >= 1_000_000


def test_wait_mode_hears_a_chord_through_the_microphone():
    """MicKeys.wait_for, as the conductor calls it: audio arrives as the clock runs."""
    from duet.conductor.perform import VirtualClock
    from duet.listener.mic import MicKeys, MicListener

    audio = scene([(0.5, C4), (0.5, E4)], seconds=3.0)
    clock = VirtualClock()
    keys = MicKeys(MicListener(SR), Microphone(audio, clock), timeout_s=2.5)
    pressed = keys.wait_for(frozenset({C4, E4}), 0, clock)
    assert abs(pressed - 500_000) < 150_000  # not the timeout: both were heard
    assert {C4, E4} <= {n.pitch for n in keys.played}


def test_a_press_long_before_the_wait_does_not_count_even_if_heard_late():
    """Wait mode sleeps until the cue, then hears the audio from meanwhile: a press
    before ``since`` is the note before, however late its audio arrives."""
    ears = listen(scene([(0.6, C4)], seconds=2.0), [C4], since_s=1.2, at_s=0.2)
    assert not ears.heard


def test_audio_lost_on_the_way_does_not_shift_the_times():
    """The driver dropped 200 ms: the next block says where it really starts."""
    audio = scene([(1.0, C4)], seconds=2.0)
    ears = ExpectedNotes(SR)
    ears.expect([C4], 0)
    lost = slice(round(0.3 * SR), round(0.5 * SR))
    for start in range(0, audio.size, 512):
        if lost.start <= start < lost.stop:
            continue  # never arrives
        ears.feed(audio[start : start + 512], round(start / SR * 1e6))
    assert abs(ears.heard[C4] - 1_000_000) < 150_000


def test_a_bottle_struck_after_another_sound_is_not_the_pianist():
    """A wrong press starts a press; a bottle on the note, struck later, must not
    complete it."""
    ears = ExpectedNotes(SR, robot=robot_profile())
    ears.bottle_struck(800_000, C5)
    audio = scene([(0.5, 73)], bottles=[(0.8, C5)])  # C#5 by mistake, then the bottle C5
    assert not listen(audio, [C5], ears=ears).heard
