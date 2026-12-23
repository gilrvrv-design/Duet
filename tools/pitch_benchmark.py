"""How well each listener hears the pianist (docs/design/basic-pitch.md): today's
(``MicListener`` names a note, ``ExpectedNotes`` knows the notes it waits for) and Basic
Pitch, on the same sound, as a practice with an electronic piano and the page's virtual
bottles sounds: single keys, chords and songs.

    python tools/pitch_benchmark.py      # needs Chromium, as the browser tests

The piano is a digital one: recordings of a grand piano (the Play page's) out of a small
speaker. The bottles are the page's own (sound.js, played in Chromium), heard ``LATE_S``
after the time the Hub tells the listeners, as a page plays them."""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Iterable
from concurrent.futures import ProcessPoolExecutor
from functools import cache, partial
from pathlib import Path

import numpy as np
import soundfile
from playwright.sync_api import sync_playwright
from scipy.signal import butter, resample_poly, sosfilt

import duet.studio.api
from duet.instruments.profile import robot_profile
from duet.listener.basic_pitch import (
    HOP,
    RATE,
    WINDOW,
    BasicPitch,
    BasicPitchListener,
    BottleDelay,
)
from duet.listener.expected import ExpectedNotes
from duet.listener.keyboard import KeyboardSound, KeyLearner
from duet.listener.mic import MicListener, RobotSound
from duet.music.pitch import HEARD_RANGE, midi_to_hz, name_to_midi
from duet.music.song import load_song
from duet.music.timing import timed_events
from duet.rig_sim.view import sound_js

ROOT = Path(__file__).parents[1]
SAMPLES = Path(duet.studio.api.__file__).parent / "piano"
ROBOT = robot_profile()
LOW = range(48, 60)  # C3-B3
KEYS = range(HEARD_RANGE[0], HEARD_RANGE[1] + 1)
CHORDS = [(48, 52, 55), (60, 64, 67), (57, 60, 64), (55, 59, 62), (60, 67), (60, 72), (48, 60, 64)]
THIN = (0.2, 1, 0.2, 0.3, 0.15)  # a small speaker's low key: tests/test_keyboard_sound.py
TUNED_ON = ["fur-elise", "the-entertainer", "night-walk", "ode-to-joy"]  # its limits were
SONGS = TUNED_ON + sorted({p.stem for p in (ROOT / "examples").glob("*.json")} - {*TUNED_ON})
LATE_US = 235_000  # as learned from the songs below
LATE_S = 0.22  # a page's playout (150 ms), and an ordinary network's and speaker's delay
JITTER_S = 0.03  # a bottle is up to this much later still
SPEAKER = butter(2, 200, "high", fs=RATE, output="sos")  # a small one: little below 200 Hz
SONG_S = 8.0  # of each song, from
LEAD_S = 0.5
NEAR_S = 0.1  # a note named this close to a played one is that note
AT_S = 1.2  # when the key is pressed in a scene
SCENE_S = 1.75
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


@cache
def electronic(pitch: int) -> np.ndarray:
    """A key of a digital piano: the grand piano's, out of a small speaker."""
    sound = sosfilt(SPEAKER, grand(pitch))
    return 0.35 * sound / np.abs(sound).max()


PAGE_BOTTLES = """async ([pitches, rate, decay_s]) => {
  const all = [];
  for (const pitch of pitches) {
    const ctx = new OfflineAudioContext(1, rate * 2.5, rate);
    Object.assign(sound, { ctx, voices: sound.room(ctx) });
    sound.glass(440 * 2 ** ((pitch - 69) / 12), decay_s);
    all.push([...(await ctx.startRendering()).getChannelData(0)]);
  }
  return all;
}"""


def page_bottles() -> dict[int, np.ndarray]:
    """Each bottle as the page plays it, in its room."""
    with sync_playwright() as p:
        page = p.chromium.launch(executable_path=os.environ.get("DUET_CHROMIUM")).new_page()
        page.add_script_tag(content=sound_js())
        played = page.evaluate(
            PAGE_BOTTLES, [list(ROBOT.pitches), RATE, ROBOT.sound.decay_ms / 1000]
        )
    sounds = (np.array(x) for x in played)
    return {b: 0.35 * x / np.abs(x).max() for b, x in zip(ROBOT.pitches, sounds, strict=True)}


BOTTLES: dict[int, np.ndarray] = {}  # page_bottles, in each process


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


def mixed(piano: Callable, notes: Notes, bottles: Notes, seconds: float, held=None):
    """A quiet room with ``notes`` on ``piano``, each key held for its time in ``held``
    (None: to the end), and ``bottles`` struck, each heard late."""
    rng = np.random.default_rng(1)
    audio = rng.normal(0, 0.001, round(seconds * RATE))

    def add(t_s: float, sound: np.ndarray) -> None:
        start = round(t_s * RATE)
        audio[start : start + sound.size] += sound[: audio.size - start]

    for i, (t_s, pitch) in enumerate(notes):
        add(t_s, piano(pitch) if held is None else released(piano(pitch), held[i]))
    for t_s, pitch in bottles:
        add(t_s + LATE_S + rng.uniform(0, JITTER_S), BOTTLES[pitch])
    return audio.astype(np.float32)


def blocks(audio: np.ndarray) -> Iterable[tuple[np.ndarray, int]]:
    """``audio`` as a board's microphone sends it."""
    for start in range(0, audio.size, 512):
        yield audio[start : start + 512], round(start / RATE * 1e6)


@cache
def model() -> BasicPitch:
    return BasicPitch()


def named(
    basic: bool, audio: np.ndarray, bottles: Notes, learned=None, late_us=None, waited=()
) -> tuple[Notes, list[float]]:
    """The notes a listener names in ``audio``, and how long after each it did. ``learned``:
    the piano's own sound, which today's can use; ``late_us``: how late the bottles
    sound, where Basic Pitch learned it before; ``waited``: the keys wait mode waits for,
    for Basic Pitch."""
    if basic:
        listener = BasicPitchListener(
            model(), delay=BottleDelay(us=late_us), waited=frozenset(waited)
        )
    else:
        listener = MicListener(RATE, ROBOT, keyboard=learned)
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


def scene(basic: bool, piano: Callable, keys: tuple[int, ...], bottle: Notes, wanted=()):
    """``keys`` pressed together, with ``bottle`` struck: whether they and nothing else are
    named, and for each of ``wanted`` (the keys themselves by default) whether it is heard
    when waited for."""
    audio = mixed(piano, [(AT_S, p) for p in keys], bottle, SCENE_S)

    def names(waited=()) -> set[int]:
        return {p for _, p in named(basic, audio, bottle, late_us=LATE_US, waited=waited)[0]}

    heard = names()
    if basic:  # which keys are waited for matters only beside a bottle
        waits = [set(w) <= (names(w) if bottle else heard) for w in wanted or [keys]]
    else:
        waits = [awaited(audio, bottle, w) for w in wanted or [keys]]
    return heard == set(keys), waits


def with_bottles(heard_at: float | None) -> list[Notes]:
    """Every other bottle, each heard at ``heard_at``: told of ``LATE_S`` before; or none."""
    return [[]] if heard_at is None else [[(heard_at - LATE_S, b)] for b in ROBOT.pitches[::2]]


def keys_heard(basic: bool, piano: Callable, bottle_at: float | None, keys=KEYS) -> tuple:
    """Each key, with each bottle: named, and heard when waited for."""
    scenes = [scene(basic, piano, (k,), b) for k in keys for b in with_bottles(bottle_at)]
    return share(name for name, _ in scenes), share(w for _, [w] in scenes)


def same_note(basic: bool) -> tuple:
    """A bottle's own key, pressed up to 50 ms before or after it sounds."""
    waits = []
    for b in ROBOT.pitches:
        for off in (-0.05, 0, 0.05):
            waits += scene(basic, electronic, (b,), [(AT_S + off - LATE_S, b)])[1]
    return "", share(waits)


def chords_heard(basic: bool, bottle_at: float | None) -> tuple:
    bottles = with_bottles(bottle_at)
    return "", share(w for c in CHORDS for b in bottles for w in scene(basic, electronic, c, b)[1])


def wrong_keys(basic: bool) -> tuple:
    """A key a semitone or an octave from the one waited for: how often it is taken for it."""
    waits = []
    for key in KEYS[::2]:
        others = [(key + d,) for d in (-12, -1, 1, 12) if key + d in KEYS]
        waits += scene(basic, electronic, (key,), [], others)[1]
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


def bottles_alone(basic: bool) -> tuple:
    """Bottles with no pianist: how many are named as a key, and how many are taken for
    their own key when it is waited for."""
    alone = [scene(basic, electronic, (), [(AT_S - LATE_S, b)], [(b,)]) for b in ROBOT.pitches]
    return share(not nothing for nothing, _ in alone), share(w for _, [w] in alone)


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
    audio = mixed(electronic, played, bottles, SONG_S, held=held)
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
    "each key": partial(keys_heard, piano=electronic, bottle_at=None),
    "each key, thin (C3-B3)": partial(keys_heard, piano=thin, bottle_at=None, keys=LOW),
    "each key, thin, learned": learned_keys,
    "key while a bottle rings": partial(
        keys_heard, piano=electronic, bottle_at=AT_S - 0.4, keys=KEYS[::3]
    ),
    "key as a bottle sounds": partial(keys_heard, piano=electronic, bottle_at=AT_S, keys=KEYS[::3]),
    "key as its own bottle sounds": same_note,
    "chords": partial(chords_heard, bottle_at=None),
    "chords while a bottle rings": partial(chords_heard, bottle_at=AT_S - 0.4),
    "chords as a bottle sounds": partial(chords_heard, bottle_at=AT_S),
    "WRONG key accepted": wrong_keys,
    "FALSE notes: bottles alone": bottles_alone,
}


def main() -> None:
    print(f"Basic Pitch takes {load():.0%} of one core of this machine\n")
    with ProcessPoolExecutor(initializer=BOTTLES.update, initargs=(page_bottles(),)) as pool:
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
        print(f"\n{'songs, notes named':44}{'played':>8}{'found':>8}{'false':>8}{'delay':>8}")
        for which, names in {"tuned on": TUNED_ON, "others": SONGS[len(TUNED_ON) :]}.items():
            for bottles in (False, True):
                for basic in (False, True):
                    done = [songs[s, bottles, basic].result() for s in names]
                    played, found, false = (sum(d[i] for d in done) for i in range(3))
                    delay = np.median([x for d in done for x in d[3]])
                    how = f"{which}{' + bottles' if bottles else ''}"
                    who = "Basic Pitch" if basic else "today"
                    print(f"{how}, {who:<22}"[:44].ljust(44), end="")
                    print(f"{played:>8}{found:>8}{false:>8}{delay:>6.2f} s")


if __name__ == "__main__":
    main()
