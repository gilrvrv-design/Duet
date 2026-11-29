"""Properties that hold for every input of a kind, checked by Hypothesis on many generated
ones (and shrunk to the smallest counterexample when one fails)."""

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from duet.conductor.perform import VirtualClock, one_rig, perform
from duet.instruments.profile import keyboard_profile, robot_profile
from duet.music.pitch import to_midi
from duet.music.song import load_song
from duet.orchestrator.difficulty import pianist_difficulty
from duet.orchestrator.feasibility import check_robot
from duet.orchestrator.performers import in_use, repair_bots
from duet.orchestrator.repair import repair_robot
from duet.protocol import LedFrameAt, MoveAt, NoteAt, StrikeAt, parse_message
from duet.rig_sim.rig import SimulatedRig
from duet.songwriter.midi_io import read_midi, song_to_midi_bytes
from duet.songwriter.variations import vary
from helpers import make_song

BOTTLES, PIANO = robot_profile(), keyboard_profile()
SLOW = settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.too_slow])

# Notes as (bar, beat, dur, pitch) on a half-beat grid in 4/4.
BEATS = [1 + i * 0.5 for i in range(8)]
DURS = [0.25, 0.5, 1.0, 2.0]
# The bottles' octave, notes between and beyond it (repair must fold or drop them).
ROBOT_PITCHES = ["C4", "C5", "D5", "E5", "G5", "A#5", "C6", "E6"]
PIANIST_PITCHES = ["C3", "E3", "G3", "A#3", "C4", "D4", "F#4", "G4", "B4", "C5", "E5", "A5"]


def notes(pitches, max_size=24):
    note = st.tuples(
        st.integers(1, 6), st.sampled_from(BEATS), st.sampled_from(DURS), st.sampled_from(pitches)
    )
    return st.lists(note, min_size=1, max_size=max_size)


tempos = st.sampled_from([40, 60, 90, 120, 160, 200, 240])


@given(notes(ROBOT_PITCHES, 40), tempos)
@SLOW
def test_repair_always_ends_playable(robot, tempo):
    score = make_song(robot=robot, tempo=tempo)
    assert check_robot(repair_robot(score, BOTTLES, part="robot").song, BOTTLES, part="robot").ok


@given(notes(PIANIST_PITCHES), st.sampled_from([60, 100, 140]))
@SLOW
def test_easier_always_lowers_the_level(pianist, tempo):
    score = make_song(robot=[(1, 1, 1, "C5")], pianist=pianist, tempo=tempo)
    level = pianist_difficulty(score, part="pianist")
    while level > 1:
        score, note = vary(score, "easier")
        new = pianist_difficulty(score, part="pianist")
        assert new < level, note
        level = new


@given(notes(ROBOT_PITCHES), notes(PIANIST_PITCHES), tempos)
@SLOW
def test_a_song_survives_its_json(robot, pianist, tempo):
    score = make_song(robot=robot, pianist=pianist, tempo=tempo)
    assert load_song(score.to_dict()) == score


def overlap_free(part):
    """No note of the same pitch starts while another is still sounding: MIDI cannot tell
    such notes apart, so they are not expected to survive it."""
    by_pitch = {}
    for bar, beat, dur, pitch in part:
        start = (bar - 1) * 4 + beat - 1
        by_pitch.setdefault(to_midi(pitch), []).append((start, start + dur))
    for spans in by_pitch.values():
        spans.sort()
        if any(b[0] < a[1] for a, b in zip(spans, spans[1:], strict=False)):
            return False
    return True


@given(notes(ROBOT_PITCHES), notes(PIANIST_PITCHES), tempos)
@SLOW
def test_a_song_survives_midi(robot, pianist, tempo):
    """Each part's notes come back exactly: where, how long and which (the parts' tracks are
    named, so nothing is guessed)."""
    from hypothesis import assume

    assume(overlap_free(robot) and overlap_free(pianist))
    score = make_song(robot=robot, pianist=pianist, tempo=tempo)
    back, _ = read_midi(song_to_midi_bytes(score))

    def notes_of(song, part):
        return sorted((e.bar, e.beat, e.dur, e.pitch) for e in song.part_events(part))

    assert back.meta.tempo_bpm == score.meta.tempo_bpm
    for part in ("robot", "pianist"):
        assert notes_of(back, part) == notes_of(score, part)


times = st.integers(0, 2**53)
messages = st.one_of(
    st.builds(
        MoveAt, times, st.integers(0, 48_000), st.floats(1, 2000), st.floats(1, 20_000),
        seq=st.integers(0, 2**31), ch=st.just(0),
    ),
    st.builds(StrikeAt, times, st.integers(0, 50_000), seq=st.integers(0, 2**31), ch=st.just(0)),
    st.builds(
        LedFrameAt, times, st.integers(0, 175), st.integers(1, 176),
        st.tuples(*[st.integers(0, 255)] * 3), seq=st.integers(0, 2**31), ch=st.just(1),
    ),
    st.builds(
        NoteAt, times, st.integers(0, 15), st.integers(0, 127), st.integers(0, 127),
        seq=st.integers(0, 2**31), ch=st.just(2),
    ),
)  # fmt: skip


@given(messages)
def test_every_timed_message_survives_the_wire(msg):
    assert parse_message(msg.to_json()) == msg


@given(notes(ROBOT_PITCHES, 16), notes(["C4", "D4", "E4", "G4", "C5"], 8), tempos)
@settings(max_examples=25, deadline=None, suppress_health_check=[HealthCheck.too_slow])
def test_a_repaired_song_plays_on_the_rig_without_a_fault(robot, pianist, tempo):
    """Whatever was written: once repaired, the simulated rig (with the firmware's safety
    rules) plays every bot note, on time, and refuses nothing."""
    playing = in_use(BOTTLES, PIANO)
    song = repair_bots(make_song(robot=robot, pianist=pianist, tempo=tempo), playing).song
    clock = VirtualClock()
    rig = SimulatedRig(BOTTLES, clock=clock)
    perf = perform(song, one_rig(song, [rig]), clock, instruments=playing)
    rig.run()
    assert rig.faults == []
    planned = sorted(n.t_us for n in perf.planned if n.performer == "bot")
    heard = sorted(s.t_us for s in rig.sounds)
    assert len(heard) == len(planned)
    assert all(abs(h - p) <= 1 for h, p in zip(heard, planned, strict=True))
