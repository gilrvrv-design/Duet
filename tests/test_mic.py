import numpy as np
import pytest

from duet.instruments.profile import RobotProfile, robot_profile
from duet.listener.mic import MicKeys, MicListener, RobotSound
from duet.music.pitch import midi_to_hz
from duet.orchestrator.performers import in_use
from duet.record import Expected
from duet.rig_sim.audio import bottle_tone
from duet.teacher.grading import grade

SR = 22050
_BOTTLES = robot_profile().instrument
GLASS = RobotProfile(_BOTTLES.revised({"sound": _BOTTLES.sound.revised({"partials": (1.0, 2.7)})}))


def piano(out, midi, t, dur=0.6, cents=0):
    """A piano-like tone: harmonics falling as 1/k, fast attack, exponential decay; its
    string tuned ``cents`` sharp."""
    n = np.arange(int(SR * dur)) / SR
    hz = midi_to_hz(midi) * 2 ** (cents / 1200)
    tone = sum(np.sin(2 * np.pi * hz * k * n) / k for k in range(1, 7)) * np.exp(-n / 0.4)
    i = int(SR * t)
    release = np.minimum(1, (dur - n) / 0.02)  # dampers come down over 20 ms
    out[i : i + n.size] += 0.25 * tone * np.minimum(1, n / 0.003) * release


def bottle(out, midi, t, dur=1.5):
    """Struck glass: an inharmonic partial at 2.7x and a long ring."""
    n = np.arange(int(SR * dur)) / SR
    hz = GLASS.notes[GLASS.bottle_index(midi)].hz
    tone = (np.sin(2 * np.pi * hz * n) + 0.5 * np.sin(2 * np.pi * 2.7 * hz * n)) * np.exp(-n / 0.6)
    i = int(SR * t)
    out[i : i + n.size] += 0.3 * tone * np.minimum(1, n / 0.002)


def listen(audio, listener, block=1024):
    notes = []
    for i in range(0, audio.size, block):
        notes += listener.feed(audio[i : i + block], 0 if i == 0 else None)
    notes += listener.feed(np.zeros(FRAME_PAD, np.float32))
    return notes


FRAME_PAD = 8192


def test_piano_alone_is_heard_correctly():
    audio = np.zeros(SR * 4, np.float32)
    melody = [(60, 0.5), (64, 1.0), (67, 1.5), (65, 2.0), (62, 2.5), (72, 3.0)]
    for midi, t in melody:
        piano(audio, midi, t)
    notes = listen(audio, MicListener(SR))
    assert [n.pitch for n in notes] == [m for m, _ in melody]
    for note, (_, t) in zip(notes, melody, strict=True):
        assert note.t_us == pytest.approx(t * 1e6, abs=25_000)


def test_a_full_piano_s_low_and_high_keys_are_named():
    """A low key is told from its neighbouring semitones by a longer look, and a high one
    is its key though its string is tuned sharp, as a piano's high strings are."""
    audio = np.zeros(SR * 5, np.float32)
    played = [(33, 0.5, 1.2), (43, 2.0, 0.8), (89, 3.0, 0.4), (98, 3.6, 0.4), (60, 4.2, 0.6)]
    for midi, t, dur in played:
        piano(audio, midi, t, dur, cents=20 if midi > 84 else 0)
    notes = listen(audio, MicListener(SR))
    assert [n.pitch for n in notes] == [m for m, _, _ in played]


def test_a_low_chord_is_not_taken_for_the_key_an_octave_below_it():
    """G3 and E4 are near the 3rd and 5th overtones of C2, the octave below the chord's
    C3: nothing sounds at C2 itself, so a note of the chord is named, as it was when
    no key below C3 was listened for."""
    audio = np.zeros(SR * 2, np.float32)
    for midi in (48, 55, 64):
        piano(audio, midi, 0.5)
    assert [n.pitch for n in listen(audio, MicListener(SR))] == [55]


# A duet: the robot strikes bottles while the pianist plays, sometimes at the same moment.
ROBOT = [(76, 0.5), (79, 1.25), (76, 2.0), (84, 2.75), (72, 3.5)]
PIANO = [(60, 0.5), (64, 1.0), (67, 2.0), (62, 3.0), (72, 4.0)]  # 72 = a bottle's note (C5)


def duet_audio():
    audio = np.zeros(int(SR * 5.5), np.float32)
    for midi, t in ROBOT:
        bottle(audio, midi, t)
    for midi, t in PIANO:
        piano(audio, midi, t)
    return audio


def expected():
    return [Expected(round(t * 1e6), m, 1) for m, t in PIANO]


def test_self_filtering_hears_only_the_pianist():
    listener = MicListener(SR, robot=GLASS)
    listener.robot_sounds = [RobotSound(round(t * 1e6), m) for m, t in ROBOT]
    report = grade(expected(), listen(duet_audio(), listener))
    assert [g.result for g in report.grades] == ["hit"] * 5, report.grades
    assert report.extras == []


def test_without_self_filtering_the_bottles_confuse_it():
    report = grade(expected(), listen(duet_audio(), MicListener(SR)))
    assert report.extras or report.accuracy < 1.0


def test_mic_keys_poll_reads_the_source():
    audio = np.zeros(SR * 2, np.float32)
    piano(audio, 64, 0.5)

    class Source:
        def __init__(self):
            self.blocks = [(audio, 0), (np.zeros(FRAME_PAD, np.float32), None)]

        def read(self):
            return self.blocks.pop(0) if self.blocks else (np.zeros(0, np.float32), None)

    keys = MicKeys(MicListener(SR), Source())
    heard = keys.poll(None) + keys.poll(None) + keys.poll(None)
    assert [n.pitch for n in heard] == [64] and keys.played == heard


def test_high_notes_are_not_lowered_an_octave():
    audio = np.zeros(SR * 3, np.float32)
    high = [(84, 0.5), (79, 1.0), (76, 1.5), (83, 2.0)]
    for midi, t in high:
        piano(audio, midi, t)
    assert [n.pitch for n in listen(audio, MicListener(SR))] == [m for m, _ in high]


def test_duet_in_a_noisy_room():
    audio = duet_audio() + np.random.default_rng(1).normal(0, 0.01, int(SR * 5.5)).astype(
        np.float32
    )
    listener = MicListener(SR, robot=GLASS)
    listener.robot_sounds = [RobotSound(round(t * 1e6), m) for m, t in ROBOT]
    report = grade(expected(), listen(audio, listener))
    assert report.accuracy == 1.0 and report.extras == []


def test_conductor_tells_the_microphone_about_every_strike():
    from duet.conductor.perform import VirtualClock, one_rig, perform
    from duet.instruments.profile import keyboard_profile
    from duet.rig_sim.rig import SimulatedRig
    from helpers import make_song

    class Silent:
        def read(self):
            return np.zeros(0, np.float32), None

    keys = MicKeys(MicListener(SR, robot=GLASS), Silent())
    keys.begin = lambda expected: None
    score = make_song(robot=[(1, 1, 1, "E5"), (1, 3, 1, "G5")], pianist=[(1, 1, 4, "C4")])
    rig = SimulatedRig(GLASS)
    # Follow mode with nobody playing: the robot just keeps going at the written tempo.
    perform(
        score,
        one_rig(score, [rig]),
        VirtualClock(),
        instruments=in_use(GLASS, keyboard_profile()),
        keys=keys,
        mode="follow",
    )
    rig.run()
    told = [(s.t_us, s.pitch) for s in keys.listener.robot_sounds]
    assert told == [(s.t_us, s.pitch) for s in rig.sounds]


def test_a_long_session_keeps_only_recent_audio():
    listener = MicListener(SR)
    audio = np.zeros(SR * 30, np.float32)
    piano(audio, 64, 29.0)
    notes = listen(audio, listener)
    assert [n.pitch for n in notes] == [64]
    assert abs(notes[0].t_us - 29_000_000) < 15_000
    assert listener._buffer.size < 3 * SR  # not 30 s of audio


def test_lost_audio_re_anchors_the_clock():
    """The driver dropped half a second: the next block's time stamp says so."""
    listener = MicListener(SR)
    listener.feed(np.zeros(SR, np.float32), 0)
    audio = np.zeros(SR, np.float32)
    piano(audio, 67, 0.25)
    notes = listener.feed(audio, 1_500_000) + listener.feed(np.zeros(FRAME_PAD, np.float32))
    assert [n.pitch for n in notes] == [67]
    assert abs(notes[0].t_us - 1_750_000) < 15_000


def test_mic_keys_give_up_on_a_note_after_the_timeout():
    from duet.conductor.perform import VirtualClock

    class Silent:
        def read(self):
            return np.zeros(0, np.float32), None

    clock = VirtualClock(0)
    keys = MicKeys(MicListener(SR), Silent(), timeout_s=0.5)
    assert keys.wait_for(frozenset({60}), 0, clock) == 500_000  # no real waiting


def test_mic_keys_hear_a_note_listened_for_long_before_its_wait():
    """Wait mode listens for the next note from its early light (``listen_for``): a key
    then is heard, though the sound was taken in (the bottles playing on) long before the
    wait, more than the half second a wait looks back."""
    from duet.conductor.perform import VirtualClock

    class Once:
        def __init__(self, audio):
            self.audio = audio

        def read(self):
            audio, self.audio = self.audio, np.zeros(0, np.float32)
            return audio, 0 if audio.size else None

    audio = np.zeros(SR * 3, np.float32)
    piano(audio, 60, 0.25)
    keys = MicKeys(MicListener(SR), Once(audio), timeout_s=0.5)
    keys.listen_for(frozenset({60}), 200_000)
    clock = VirtualClock(3_000_000)
    keys.poll(clock)  # the sound until now
    assert abs(keys.wait_for(frozenset({60}), 200_000, clock) - 250_000) < 70_000


def test_a_note_just_heard_can_be_heard_again_by_the_next_wait_on_its_key():
    """Why wait mode, by microphone, takes a key for the next note on the same key only
    once the note before has ended as written: its attack rises over two looks, so a wait
    begun just after it was heard hears it again, though it was pressed once."""
    from duet.listener.expected import ExpectedNotes

    audio = np.zeros(SR * 3, np.float32)
    piano(audio, 60, 0.25, dur=2.0)
    ears = ExpectedNotes(SR)
    ears.expect([60], 0)
    heard = []
    for i in range(0, audio.size, 512):
        ears.feed(audio[i : i + 512], 0 if i == 0 else None)
        if 60 in ears.heard and len(heard) < 2:
            heard.append(ears.heard[60])
            ears.expect([60], heard[-1] + 1)  # the next C4's wait, at once
    assert len(heard) == 2 and heard[1] - heard[0] < 100_000  # one press, heard twice


def knock(out, t, level=1.0, seed=0):
    """A knock on the piano's lid, a clap: a short burst of noise, far louder than a note."""
    n = int(SR * 0.08)
    burst = np.random.default_rng(seed).standard_normal(n) * np.exp(-np.arange(n) / (SR * 0.012))
    i = int(SR * t)
    out[i : i + n] += (level * burst).astype(np.float32)


def voice(out, t, hz_from, hz_to, dur=0.3):
    """A spoken vowel: overtones like a note's, on a pitch that glides."""
    n = np.arange(int(SR * dur)) / SR
    phase = 2 * np.pi * np.cumsum(np.linspace(hz_from, hz_to, n.size)) / SR
    tone = sum(np.sin(k * phase) / k for k in range(1, 7))
    i = int(SR * t)
    out[i : i + n.size] += 0.25 * tone * np.minimum(1, n / 0.01) * np.minimum(1, (dur - n) / 0.02)


MELODY = [(60, 0.5), (64, 1.0), (67, 1.5), (65, 2.0), (62, 2.5), (72, 3.0)]


def test_knocks_and_talking_are_not_notes():
    audio = np.random.default_rng(2).normal(0, 0.001, SR * 4).astype(np.float32)
    for k, t in enumerate((0.5, 1.2, 1.9, 2.6)):
        knock(audio, t, seed=k)
    for t, lo, hi in ((0.8, 190, 260), (1.5, 240, 180), (2.2, 210, 300), (3.0, 330, 250)):
        voice(audio, t, lo, hi)
    assert listen(audio, MicListener(SR)) == []


def test_a_loud_knock_does_not_make_it_deaf_to_the_piano():
    audio = np.zeros(SR * 4, np.float32)
    for midi, t in MELODY:
        piano(audio, midi, t)
    for k, t in enumerate((0.75, 1.75, 2.25)):  # between the notes, ten times as loud
        knock(audio, t, level=2.5, seed=k)
    assert [n.pitch for n in listen(audio, MicListener(SR))] == [m for m, _ in MELODY]


RIG = robot_profile()


def struck(out, midi, t):
    """A bottle of the rig as the simulator sounds it, louder than the piano."""
    robot = RIG
    bottle = robot.notes[robot.bottle_index(midi)]
    tone = bottle_tone(bottle.hz, robot.sound.partials, robot.sound.decay_ms / 1000, SR)
    i = int(SR * t)
    out[i : i + tone.size] += (0.5 * tone[: out.size - i]).astype(np.float32)


def heard_in_a_duet(bottles, notes, knocks=()):
    audio = np.random.default_rng(3).normal(0, 0.001, SR * 2).astype(np.float32)
    for midi, t in bottles:
        struck(audio, midi, t)
    for midi, t in notes:
        piano(audio, midi, t)
    for k, t in enumerate(knocks):
        knock(audio, t, seed=k)
    listener = MicListener(SR, robot=RIG)
    listener.robot_sounds = [RobotSound(round(t * 1e6), m) for m, t in bottles]
    return [n.pitch for n in listen(audio, listener)]


def test_a_bottle_ringing_a_fifth_above_does_not_hide_the_note():
    """D5 rings at 1.5 times G4's frequency, where the octave below G4 would sound."""
    assert heard_in_a_duet(bottles=[(74, 0.3)], notes=[(67, 0.55)]) == [67]


def test_a_bottle_struck_with_the_note_does_not_hide_it():
    """C5's second partial is a semitone from E4's third overtone; the bottle is louder."""
    assert heard_in_a_duet(bottles=[(72, 0.49)], notes=[(64, 0.5)]) == [64]


def test_a_knock_just_before_a_bottle_is_not_the_bottles_note():
    assert heard_in_a_duet(bottles=[(79, 0.5)], notes=[], knocks=[0.44]) == []
