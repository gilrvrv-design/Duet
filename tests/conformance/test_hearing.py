"""Conformance (spec §5.6 FR-H1, FR-H2): the rig's ears (firmware duet_hearing) hear what
the Hub's listeners hear (duet.listener.mic and duet.listener.expected, the reference),
on the same recordings: the notes named, their times and velocities, and the notes wait
mode waits for. Both get the same 16-bit sound, in the same blocks, and each strike when
the rig makes it."""

import json
import re
import subprocess

import numpy as np
import pytest

from duet.instruments.profile import robot_profile
from duet.listener.expected import ExpectedNotes
from duet.listener.mic import MicListener, RobotSound
from duet.music.pitch import HEARD_RANGE
from helpers import ROOT
from test_expected_notes import scene
from test_mic import MELODY, SR, knock, piano, struck, voice

HEARING = ROOT / "firmware" / "lib" / "duet_core" / "src" / "duet_hearing.hpp"
RIG = robot_profile()
BLOCK = 512  # as the CLI feeds it
LATENCY_US = round(RIG.instrument.bot.striker.latency_ms * 1000)


def firmware_constant(name: str) -> int:
    """A constant of the rig's ears, as duet_hearing.hpp sets it."""
    return int(re.search(rf"\b{name} = (\d+)", HEARING.read_text()).group(1))


def test_the_rig_hears_at_the_rate_and_in_the_range_the_hub_does():
    assert firmware_constant("kHearingRate") == SR  # the recordings below are made at SR
    assert (firmware_constant("kPianoLow"), firmware_constant("kPianoHigh")) == HEARD_RANGE


def test_the_rig_keeps_as_many_attacks_as_the_hub_does():
    kept = MicListener(SR, robot=RIG)._note_flux.maxlen  # the median an attack must beat
    assert firmware_constant("kNoteFluxKept") == kept


def sixteen_bit(audio: np.ndarray) -> np.ndarray:
    return np.round(np.clip(audio, -1, 32767 / 32768) * 32768).astype("<i2")


def reference(audio: np.ndarray, strikes=(), expects=()):
    """The Hub's listeners on ``audio`` (16-bit): ``strikes`` (sound s, pitch), ``expects``
    (at s, pitches, since s). What each heard: named notes (t_us, pitch, vel) and the
    expected ones {pitch: t_us}."""
    listener, waiting = MicListener(SR, robot=RIG), ExpectedNotes(SR, robot=RIG)
    events = sorted(
        [(round(t * 1e6) - LATENCY_US, "strike", (round(t * 1e6), p)) for t, p in strikes]
        + [(round(at * 1e6), "expect", (ps, round(since * 1e6))) for at, ps, since in expects]
    )
    samples = audio.astype(np.float32) / 32768
    named, expected = [], {}
    for start in range(0, samples.size, BLOCK):
        t0 = round(start / SR * 1e6)
        while events and events[0][0] <= t0:
            _, kind, what = events.pop(0)
            if kind == "strike":
                listener.robot_sounds.append(RobotSound(*what))
                waiting.bottle_struck(*what)
            else:
                waiting.expect(*what)
        block = samples[start : start + BLOCK]
        named += [(n.t_us, n.pitch, n.velocity) for n in listener.feed(block, t0)]
        waiting.feed(block, t0)
        expected.update({p: t for p, t in waiting.heard.items() if p not in expected})
    return named, expected


def firmware(cli, tmp_path, audio: np.ndarray, strikes=(), expects=()):
    """The rig's ears on the same sound and events, through the firmware CLI."""
    raw = tmp_path / "heard.raw"
    raw.write_bytes(audio.tobytes())
    steps = RIG.instrument.bot.positions
    lines = [
        (round(t * 1e6) - LATENCY_US, {"strike_steps": steps[RIG.bottle_index(p)]})
        for t, p in strikes
    ] + [
        (round(at * 1e6), {"expect": sorted(ps), "since_us": round(since * 1e6)})
        for at, ps, since in expects
    ]
    stdin = "\n".join(json.dumps({"at_us": at, **e}) for at, e in sorted(lines, key=lambda x: x[0]))
    out = subprocess.run(
        [str(cli), "--hear", str(raw)], input=stdin, capture_output=True, text=True, check=True
    ).stdout
    heard = [json.loads(line) for line in out.splitlines()]
    named = [(h["t_us"], h["pitch"], h["vel"]) for h in heard if not h["expected"]]
    expected = {}
    for h in heard:
        if h["expected"]:
            expected.setdefault(h["pitch"], h["t_us"])  # each note when first heard, as above
    return named, expected


def padded(audio: np.ndarray) -> np.ndarray:
    """A recording, and the silence after it that lets the last note be named."""
    return sixteen_bit(np.concatenate([audio, np.zeros(8192, np.float32)]))


def melody():
    audio = np.zeros(SR * 4, np.float32)
    for midi, t in MELODY:
        piano(audio, midi, t)
    return audio


def knocks_and_talking():
    audio = np.random.default_rng(2).normal(0, 0.001, SR * 4).astype(np.float32)
    for k, t in enumerate((0.5, 1.2, 1.9, 2.6)):
        knock(audio, t, seed=k)
    for t, lo, hi in ((0.8, 190, 260), (1.5, 240, 180), (2.2, 210, 300), (3.0, 330, 250)):
        voice(audio, t, lo, hi)
    return audio


def loud_knocks():
    audio = melody()
    for k, t in enumerate((0.75, 1.75, 2.25)):
        knock(audio, t, level=2.5, seed=k)
    return audio


BOTTLES = [(72, 0.3), (76, 0.9), (79, 1.6), (74, 2.3), (84, 2.9)]
PIANO = [(60, 0.5), (64, 1.0), (67, 1.6), (65, 2.5), (72, 3.2)]


def duet(noise: float = 0.001):
    audio = np.random.default_rng(3).normal(0, noise, SR * 4).astype(np.float32)
    for midi, t in BOTTLES:
        struck(audio, midi, t)
    for midi, t in PIANO:
        piano(audio, midi, t)
    return audio


RECORDINGS = {
    "a melody": (melody, ()),
    "knocks and talking": (knocks_and_talking, ()),
    "loud knocks between the notes": (loud_knocks, ()),
    "a duet with the bottles": (duet, [(t, m) for m, t in BOTTLES]),
    "a duet in a noisy room": (lambda: duet(0.01), [(t, m) for m, t in BOTTLES]),
}


@pytest.mark.parametrize("name", RECORDINGS)
def test_the_rig_names_the_notes_the_hub_names(firmware_cli, tmp_path, name):
    make, strikes = RECORDINGS[name]
    audio = padded(make())
    hub, _ = reference(audio, strikes)
    rig, _ = firmware(firmware_cli, tmp_path, audio, strikes)
    assert [p for _, p, _ in rig] == [p for _, p, _ in hub]
    for (t_rig, _, vel_rig), (t_hub, _, vel_hub) in zip(rig, hub, strict=True):
        assert abs(t_rig - t_hub) <= 1000 and abs(vel_rig - vel_hub) <= 2


def test_the_hub_names_the_pianists_notes_in_the_duet(firmware_cli, tmp_path):
    """The recordings are worth comparing on: the reference hears the pianist alone."""
    hub, _ = reference(padded(duet()), [(t, m) for m, t in BOTTLES])
    assert [p for _, p, _ in hub] == [m for m, _ in PIANO]


C4, CS4, E4, G4, C5 = 60, 61, 64, 67, 72
WAITS = {
    "one note": ([(0.5, C4)], [], [(0.0, [C4], 0.0)]),
    "a neighbour is not the note": ([(0.5, CS4)], [], [(0.0, [C4], 0.0)]),
    "a chord": ([(0.5, C4), (0.5, E4), (0.5, G4)], [], [(0.0, [C4, E4, G4], 0.0)]),
    "a press before the wait began": ([(0.5, C4)], [], [(0.7, [C4], 0.4)]),
    "the note before, still sounding": ([(0.6, C4)], [], [(1.2, [C4], 1.2)]),
    "a bottle on the note": ([], [(0.5, C5)], [(0.0, [C5], 0.0)]),
    "an octave pair, after its lower note alone": (
        [(0.3, C4), (1.2, C4), (1.2, C5)],
        [],
        [(0.0, [C4], 0.0), (1.0, [C4, C5], 1.0)],
    ),
}


@pytest.mark.parametrize("name", WAITS)
def test_the_rig_hears_the_notes_waited_for_as_the_hub_does(firmware_cli, tmp_path, name):
    notes, bottles, expects = WAITS[name]
    audio = padded(scene(notes, seconds=2.5, bottles=bottles))
    strikes = [(t, p) for t, p in bottles]
    _, hub = reference(audio, strikes, expects)
    _, rig = firmware(firmware_cli, tmp_path, audio, strikes, expects)
    assert rig.keys() == hub.keys()
    assert all(abs(rig[p] - hub[p]) <= 1000 for p in hub)
