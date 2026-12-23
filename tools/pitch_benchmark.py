"""How well each listener hears the pianist (docs/design/basic-pitch.md): today's
(``MicListener`` names a note, ``ExpectedNotes`` knows the notes it waits for) and Basic
Pitch, on the same sound: single keys, chords and songs, with and without bottles.

    python tools/pitch_benchmark.py            # needs the extra "pitch": make install

The piano is the Play page's (recordings of a grand piano), a synthesized one, and one with
a small speaker's thin low keys; the bottles are the simulated rig's."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable
from concurrent.futures import ProcessPoolExecutor
from functools import cache, partial
from pathlib import Path

import numpy as np
import soundfile
from scipy.signal import resample_poly

import duet.studio.api
from duet.instruments.profile import robot_profile
from duet.listener.basic_pitch import HOP, RATE, WINDOW, BasicPitch, BasicPitchListener
from duet.listener.expected import ExpectedNotes
from duet.listener.keyboard import KeyboardSound, KeyLearner
from duet.listener.mic import MicListener, RobotSound
from duet.music.pitch import HEARD_RANGE, midi_to_hz, name_to_midi
from duet.music.song import load_song
from duet.music.timing import timed_events
from duet.rig_sim.audio import bottle_tone, piano_tone

ROOT = Path(__file__).parents[1]
SAMPLES = Path(duet.studio.api.__file__).parent / "piano"
ROBOT = robot_profile()
LOW = range(48, 60)  # C3-B3
KEYS = range(HEARD_RANGE[0], HEARD_RANGE[1] + 1)
CHORDS = [(48, 52, 55), (60, 64, 67), (57, 60, 64), (55, 59, 62), (60, 67), (60, 72), (48, 60, 64)]
THIN = (0.2, 1, 0.2, 0.3, 0.15)  # a small speaker's low key: tests/test_keyboard_sound.py
SONGS = ["fur-elise", "the-entertainer", "night-walk", "ode-to-joy"]
SONG_S = 16.0  # of each song, from
LEAD_S = 2.5
NEAR_S = 0.1  # a note named this close to a played one is that note
AT_S = 2.2  # when the key is pressed in a scene: Basic Pitch hears from 2 s on
SCENE_S = 2.75
Notes = list[tuple[float, int]]  # (seconds, MIDI pitch)


@cache
def grand(pitch: int) -> np.ndarray:
    """A key of the Play page's grand piano, from the nearest key recorded."""
    recorded = {name_to_midi(p.stem.replace("s", "#")): p for p in SAMPLES.glob("*.mp3")}
    near = min(recorded, key=lambda p: abs(p - pitch))
    sound, rate = soundfile.read(recorded[near], always_2d=True)
    sound = sound.mean(axis=1)
    sound = sound[np.argmax(np.abs(sound) > 0.1 * np.abs(sound).max()) :][: 3 * rate]
    up = round(1000 * RATE / rate * 2 ** ((near - pitch) / 12))
    sound = resample_poly(sound, up, 1000)
    return 0.35 * sound / np.abs(sound).max()


def synthesized(pitch: int) -> np.ndarray:
    return 0.35 * piano_tone(pitch, 127, RATE)


def thin(pitch: int) -> np.ndarray:
    t = np.arange(RATE) / RATE
    wave = sum(
        a * np.sin(2 * np.pi * midi_to_hz(pitch) * k * t) for k, a in enumerate(THIN, start=1)
    )
    return 0.25 * wave * np.exp(-t / 0.4) * np.minimum(1, t / 0.003)


def released(sound: np.ndarray, held_s: float) -> np.ndarray:
    """``sound`` with its key let go after ``held_s``: the damper stops it in 50 ms."""
    t = np.arange(sound.size) / RATE
    return sound * np.exp(-np.maximum(0, t - held_s) / 0.05)


def mixed(
    piano: Callable, notes: Notes, bottles: Notes, seconds: float, cents: float = 0, held=None
):
    """A quiet room with ``notes`` on ``piano`` and ``bottles`` struck, ``cents`` sharp;
    each key held for its time in ``held`` (None: to the end)."""
    audio = np.random.default_rng(1).normal(0, 0.001, round(seconds * RATE))

    def add(t_s: float, sound: np.ndarray) -> None:
        start = round(t_s * RATE)
        audio[start : start + sound.size] += sound[: audio.size - start]

    for i, (t_s, pitch) in enumerate(notes):
        add(t_s, piano(pitch) if held is None else released(piano(pitch), held[i]))
    for t_s, pitch in bottles:
        hz = ROBOT.notes[ROBOT.bottle_index(pitch)].hz * 2 ** (cents / 1200)
        add(t_s, 0.5 * bottle_tone(hz, ROBOT.sound.partials, ROBOT.sound.decay_ms / 1000, RATE))
    return audio.astype(np.float32)


def blocks(audio: np.ndarray) -> Iterable[tuple[np.ndarray, int]]:
    """``audio`` as a board's microphone sends it."""
    for start in range(0, audio.size, 512):
        yield audio[start : start + 512], round(start / RATE * 1e6)


@cache
def model() -> BasicPitch:
    return BasicPitch()


def named(
    basic: bool, audio: np.ndarray, bottles: Notes, learned=None
) -> tuple[Notes, list[float]]:
    """The notes a listener names in ``audio``, and how long after each it did. ``learned``:
    the piano's own sound, which today's can use."""
    listener = (
        BasicPitchListener(model(), ROBOT) if basic else MicListener(RATE, ROBOT, keyboard=learned)
    )
    listener.robot_sounds = [RobotSound(round(t * 1e6), p) for t, p in bottles]
    notes, delays = [], []
    for samples, t0 in blocks(audio):
        for n in listener.feed(samples, t0):
            notes.append((n.t_us / 1e6, n.pitch))
            delays.append((t0 - n.t_us) / 1e6 + samples.size / RATE)
    return notes, delays


def awaited(audio: np.ndarray, bottles: Notes, wanted: tuple[int, ...], learned=None) -> bool:
    """Whether today's wait mode, waiting for ``wanted``, would go on."""
    ears = ExpectedNotes(RATE, ROBOT, keyboard=learned)
    for t, p in bottles:
        ears.bottle_struck(round(t * 1e6), p)
    ears.expect(wanted, 0)
    for samples, t0 in blocks(audio):
        ears.feed(samples, t0)
    return ears.all_heard


def share(found: Iterable[bool]) -> str:
    found = list(found)
    return f"{sum(found)}/{len(found)}"


def scene(basic: bool, piano: Callable, keys: tuple[int, ...], bottle_at: float | None, wanted=()):
    """``keys`` pressed together (with every other bottle struck at ``bottle_at``): for each
    bottle, whether they and nothing else are named, and for each of ``wanted`` (the keys
    themselves by default) whether it is heard when waited for."""
    names, waits = [], []
    for bottle in ROBOT.pitches[::2] if bottle_at is not None else [None]:
        bottles = [] if bottle is None else [(bottle_at, bottle)]
        audio = mixed(piano, [(AT_S, p) for p in keys], bottles, SCENE_S)
        heard = {p for _, p in named(basic, audio, bottles)[0]}
        names.append(heard == set(keys))
        for w in wanted or [keys]:
            waits.append(set(w) <= heard if basic else awaited(audio, bottles, w))
    return names, waits


def keys_heard(basic: bool, piano: Callable, bottle_at: float | None, keys=KEYS) -> tuple:
    """Each key alone: named, and heard when waited for."""
    scenes = [scene(basic, piano, (key,), bottle_at) for key in keys]
    return share(n for names, _ in scenes for n in names), share(w for _, ws in scenes for w in ws)


def chords_heard(basic: bool, bottle_at: float | None) -> tuple:
    return "", share(w for c in CHORDS for w in scene(basic, grand, c, bottle_at)[1])


def wrong_keys(basic: bool) -> tuple:
    """A key a semitone or an octave from the one waited for: how often it is taken for it."""
    waits = []
    for key in KEYS[::2]:
        others = [(key + d,) for d in (-12, -1, 1, 12) if key + d in KEYS]
        waits += scene(basic, grand, (key,), None, others)[1]
    return "", share(waits)


def learned_keys(basic: bool) -> tuple:
    """The thin low keys, once today's listeners learned each (Basic Pitch learns nothing)."""
    if basic:
        return "", ""
    names, waits = [], []
    for key in LOW:
        audio = mixed(thin, [(AT_S, key)], [], SCENE_S)
        learner = KeyLearner(RATE, key)
        sound = next((k for a, t0 in blocks(audio) if (k := learner.feed(a, t0))), None)
        keyboard = KeyboardSound({} if sound is None else {key: sound})
        names.append([p for _, p in named(False, audio, [], keyboard)[0]] == [key])
        waits.append(awaited(audio, [], (key,), keyboard))
    return share(names), share(waits)


def bottles_alone(basic: bool, cents: float = 0, told_early_s: float = 0) -> tuple:
    """Bottles with no pianist: how many are taken for a key."""
    names = []
    for bottle in ROBOT.pitches:
        audio = mixed(grand, [], [(AT_S, bottle)], SCENE_S, cents)
        names.append(bool(named(basic, audio, [(AT_S - told_early_s, bottle)])[0]))
    return share(names), ""


def song(basic: bool, name: str, with_bottles: bool) -> tuple[int, int, int, list[float]]:
    """A song's first ``SONG_S``: notes played, found, named that were not played, and
    how long after each note it was named."""
    score = load_song((ROOT / "examples" / f"{name}.json").read_text())
    human, bot = (timed_events(score, score.part_played_by(who)) for who in ("human", "bot"))
    human = [t for t in human if t.start_s + LEAD_S + 0.5 < SONG_S and t.event.pitch in KEYS]
    played = [(t.start_s + LEAD_S, t.event.pitch) for t in human]
    held = [t.end_s - t.start_s for t in human]
    bottles = [
        (t.start_s + LEAD_S, t.event.pitch)
        for t in bot
        if with_bottles and t.start_s + LEAD_S + 0.5 < SONG_S
    ]
    audio = mixed(grand, played, bottles, SONG_S, held=held)
    names, delays = named(basic, audio, bottles)
    found, left = 0, list(names)
    for t, p in played:
        match = next((n for n in left if n[1] == p and abs(n[0] - t) <= NEAR_S), None)
        if match:
            left.remove(match)
            found += 1
    return len(played), found, len(left), delays


def load() -> float:
    """One look of Basic Pitch over the time between looks, on this machine alone."""
    look, sound = model(), np.zeros(WINDOW, np.float32)
    began = time.perf_counter()
    for _ in range(20):
        look(sound)
    return (time.perf_counter() - began) / 20 / (HOP / RATE)


SCENES: dict[str, Callable[[bool], tuple]] = {
    "grand piano, each key": partial(keys_heard, piano=grand, bottle_at=None),
    "synthesized piano, each key": partial(keys_heard, piano=synthesized, bottle_at=None),
    "thin low keys (C3-B3)": partial(keys_heard, piano=thin, bottle_at=None, keys=LOW),
    "thin low keys, learned": learned_keys,
    "key while a bottle rings": partial(
        keys_heard, piano=grand, bottle_at=AT_S - 0.4, keys=KEYS[::3]
    ),
    "key with a bottle struck": partial(keys_heard, piano=grand, bottle_at=AT_S, keys=KEYS[::3]),
    "chords": partial(chords_heard, bottle_at=None),
    "chords while a bottle rings": partial(chords_heard, bottle_at=AT_S - 0.4),
    "chords with a bottle struck": partial(chords_heard, bottle_at=AT_S),
    "WRONG key accepted": wrong_keys,
    "FALSE notes: bottles": bottles_alone,
    "FALSE notes: bottles 40 cents sharp": partial(bottles_alone, cents=40),
    "FALSE notes: strike told 100 ms early": partial(bottles_alone, told_early_s=0.1),
}


def main() -> None:
    print(f"Basic Pitch takes {load():.0%} of one core of this machine\n")
    with ProcessPoolExecutor() as pool:
        songs = {
            (s, bottles, basic): pool.submit(song, basic, s, bottles)
            for s in SONGS
            for bottles in (False, True)
            for basic in (False, True)
        }
        scenes = {(s, b): pool.submit(f, b) for s, f in SCENES.items() for b in (True, False)}
        print(f"{'':38}{'NAMED today':>12}{'B. Pitch':>10}{'WAITED today':>14}{'B. Pitch':>10}")
        for s in SCENES:
            (n0, w0), (n1, w1) = scenes[s, False].result(), scenes[s, True].result()
            print(f"{s:38}{n0:>12}{n1:>10}{w0:>14}{w1:>10}")
        print(f"\n{'song, notes named':38}{'played':>12}{'found':>10}{'false':>14}{'delay':>10}")
        for (s, bottles, basic), done in songs.items():
            played, found, false, delays = done.result()
            who = f"{s}{' + bottles' if bottles else ''}, {'Basic Pitch' if basic else 'today'}"
            print(f"{who:38}{played:>12}{found:>10}{false:>14}{np.median(delays):>8.2f} s")


if __name__ == "__main__":
    main()
