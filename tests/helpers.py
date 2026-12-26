import asyncio
import json
import socket
import threading
import time
from functools import partial
from pathlib import Path

import mido

from duet.instruments.profile import KeyboardProfile, RobotProfile, robot_profile
from duet.music.song import Song
from duet.orchestrator import for_piano as for_piano_module
from duet.songwriter.compose import CompositionRequest
from duet.songwriter.melody.kept import Tunes

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "rain-on-the-bottles.json"  # the example duet, 9 bottle notes
# two bottle notes over one key: a song that a practice plays to the end in a second
TWO_NOTES = ROOT / "tests" / "data" / "two-notes.json"


def bottles_on_a_carriage(v_max_mm_s: float, a_max_mm_s2: float) -> RobotProfile:
    """The bottles, on a carriage with these limits in place of the profile's."""
    bottles = robot_profile().instrument
    kinematics = bottles.bot.kinematics.revised(
        {"v_max_mm_s": v_max_mm_s, "a_max_mm_s2": a_max_mm_s2}
    )
    return RobotProfile(bottles.revised({"bot": bottles.bot.revised({"kinematics": kinematics})}))


# The bottles with a fixed, slow carriage (500 mm/s, 5000 mm/s2), for tests of the rules:
# a jump too fast to play, a note shifted to the next grid point, a tempo lowered. The
# shipped carriage's limits are the profile's to change (set from the rig), so a case
# built on them would stop being one. The same id, positions and striker: in_use() puts
# it in place of the built-in bottles-v1.
SLOW_BOTTLES = bottles_on_a_carriage(500, 5000)


def make_song(robot=(), pianist=(), tempo=120.0, time_signature=(4, 4), **meta) -> Song:
    """Build a score from (bar, beat, dur, pitch) tuples for each part."""
    events = [
        {"part": "robot", "bar": b, "beat": bt, "dur": d, "pitch": p} for b, bt, d, p in robot
    ] + [{"part": "pianist", "bar": b, "beat": bt, "dur": d, "pitch": p} for b, bt, d, p in pianist]
    return Song.model_validate(
        {"meta": {"tempo_bpm": tempo, "time_signature": time_signature, **meta}, "events": events}
    )


def synth(notes, sr=22050, total_s=None):
    """Render (midi, start_s, dur_s) notes as a plucked tone with a few harmonics."""
    import numpy as np

    end = max(s + d for _, s, d in notes) + 0.3
    out = np.zeros(int(sr * (total_s or end)), dtype=np.float32)
    for midi, start, dur in notes:
        hz = 440.0 * 2 ** ((midi - 69) / 12)
        t = np.arange(int(sr * dur)) / sr
        tone = sum(np.sin(2 * np.pi * hz * k * t) / k for k in (1, 2, 3))
        env = np.minimum(1, t / 0.01) * np.minimum(1, (dur - t) / 0.03).clip(0, 1)
        i = int(sr * start)
        out[i : i + t.size] += (0.3 * tone * env).astype(np.float32)
    return out


# A scripted composer and drafts, shared by the composition, API and job tests.


def draft(robot, pianist, **meta):
    note = lambda b, bt, d, p: {"bar": b, "beat": bt, "dur": d, "pitch": p, "vel": 80}  # noqa: E731
    return json.dumps(
        {
            "title": "Test",
            "key": "C major",
            "beats_per_bar": 4,
            "beat_unit": 4,
            "tempo_bpm": 100,
            "robot": [note(*n) for n in robot],
            "pianist": [note(*n) for n in pianist],
            "explanation": "The robot sings, you hold the bass.",
            **meta,
        }
    )


GOOD = draft(
    [(1, 1, 2, "E5"), (1, 3, 2, "G5"), (2, 1, 4, "C6")], [(1, 1, 4, "C4"), (2, 1, 4, "E4")]
)
TOO_FAST = draft([(1, 1, 0.25, "C5"), (1, 1.25, 0.25, "C6")], [(1, 1, 4, "C4")])  # for a rig
# two bottle notes at once: what a duet written for the bottles must not ask, on any rig
TWO_AT_ONCE = draft([(1, 1, 2, "C5"), (1, 1, 2, "E5"), (2, 1, 4, "G5")], [(1, 1, 4, "C4")])


class ScriptedComposer:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []

    def write(self, system, messages):
        self.calls.append((system, [dict(m) for m in messages]))
        return self.answers.pop(0)


REQUEST = CompositionRequest(prompt="a happy tune", difficulty=1, bars=2)


# SheetSage2's model as Duet uses it (duet.songwriter.audio.sheetsage), without its weights.


class FakeSheetSage2:
    """Hears ``tune`` ((pitch, start_s, dur_s) notes, as ``synth`` takes) in any recording,
    in ``key``, with a beat every 60 / ``bpm`` s; says what it was given in ``heard``."""

    def __init__(self, tune=(), key="C:major", bpm=120.0, warnings=()):
        self.tune, self.key, self.bpm, self.warnings = list(tune), key, bpm, list(warnings)
        self.heard = []  # (seconds of audio, sampling rate), each recording

    def transcribe(self, audio, sampling_rate, progress):
        self.heard.append((audio.size / sampling_rate, sampling_rate))
        duration = audio.size / sampling_rate
        progress({"stage": "audio"})
        progress({"stage": "encoding", "window": 1, "windows": 1, "start": 0.0})
        for tokens in (64, 128, 192):
            progress({"stage": "decoding", "window": 1, "windows": 1, "tokens": tokens})
        progress({"stage": "notation"})
        rows = lambda rows: "".join("\t".join(map(str, r)) + "\n" for r in rows)  # noqa: E731
        beats = [
            [round(i * 60 / self.bpm, 3), i % 4 + 1, 4, 4]
            for i in range(int(duration * self.bpm / 60))
        ]
        return {
            "labs": {
                "melody_full": rows([[s, s + d, p, 1] for p, s, d in self.tune]),
                "key": rows([[0.0, duration, self.key]] if self.tune else []),
                "beat": rows(beats),
            },
            "warnings": self.warnings,
        }


def hearing(tune=(), **fake):
    """SheetSage2 with a FakeSheetSage2 that hears ``tune``."""
    from duet.songwriter.audio.sheetsage import SheetSage2

    model = FakeSheetSage2(tune, **fake)
    return SheetSage2(loader=lambda: model)


def wav(tune, name="hum.wav") -> dict:
    """``tune`` synthesized as a WAV upload (``files`` for an HTTP client)."""
    import io

    import soundfile

    buffer = io.BytesIO()
    soundfile.write(buffer, synth(tune), 22050, format="WAV")
    return {"file": (name, buffer.getvalue(), "audio/wav")}


SIMULATED_PIANIST = "Simulated pianist"  # the name practices know the simulated pianist by


class Served:
    """An ASGI app served by uvicorn on a free port, in a thread, until ``stop``."""

    def __init__(self, app) -> None:
        import uvicorn

        self.url = f"http://127.0.0.1:{free_port()}"
        port = int(self.url.rsplit(":", 1)[1])
        self._server = uvicorn.Server(uvicorn.Config(app, port=port, log_level="warning"))
        self._thread = threading.Thread(target=self._server.run, daemon=True)
        self._thread.start()
        assert eventually(lambda: self._server.started, 10, every_s=0.02), "did not start"

    def stop(self) -> None:
        self._server.should_exit = True
        self._thread.join(timeout=10)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def lab(enabled: bool):
    """A client of the Hub with the example songs, its firmware lab on or off (its app is
    the client's ``app``)."""
    from fastapi.testclient import TestClient

    from duet.studio.api.app import create_app
    from duet.studio.api.codecs import new_store

    app = create_app(store=new_store(), examples_dir=ROOT / "examples", firmware_lab=enabled)
    return TestClient(app)


def served_pages() -> list[str]:
    """Every page the Hub serves, as its routes describe them (a GET answering HTML), but
    those of one thing (a path with a parameter: a firmware test's view)."""
    from duet.studio.api.app import create_app
    from duet.studio.api.codecs import new_store

    paths = create_app(store=new_store(), live_inputs={}).openapi()["paths"]
    return [
        path
        for path, operations in paths.items()
        if "{" not in path
        and "get" in operations
        and "text/html" in operations["get"]["responses"].get("200", {}).get("content", {})
    ]


def eventually(probe, timeout_s: float, *, every_s: float = 0.05):
    """Ask ``probe`` until its answer is truthy or ``timeout_s`` has passed; its last
    answer, for the caller to check."""
    deadline = time.monotonic() + timeout_s
    while not (answer := probe()) and time.monotonic() < deadline:
        time.sleep(every_s)
    return answer


def open_link(host: str, port: int, timeout_s: float) -> socket.socket:
    """A connection to a port that opens a moment after its process starts."""
    deadline = time.monotonic() + timeout_s
    while True:
        try:
            return socket.create_connection((host, port), timeout=timeout_s)
        except OSError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.2)


def timed_midi(*notes, ticks=480):
    """One track of (start beat, beats, pitch) notes."""
    messages = []
    for start, dur, pitch in notes:
        messages += [(round(start * ticks), 1, pitch), (round((start + dur) * ticks), 0, pitch)]
    track, now = mido.MidiTrack(), 0
    for at, on, pitch in sorted(messages):
        kind = "note_on" if on else "note_off"
        track.append(mido.Message(kind, note=pitch, velocity=64, time=at - now))
        now = at
    midi = mido.MidiFile(type=1, ticks_per_beat=ticks)
    midi.tracks.append(track)
    return midi


# A tune held a bar over a broken chord below it, then a step up, an octave below the
# bottles: the bottles' notes are E and F, moved up to them.
HELD_TUNE = ((0, 4, 64), (0, 1, 48), (1, 1, 55), (2, 1, 52), (3, 1, 55), (4, 4, 65), (4, 4, 53))


# A rig that dials the server (duet.conductor.link.dialed) -------------------------------

KEY = "a-long-secret"  # a dialing rig's key, as the server's DUET_RIG_KEYS has it


class Dialing:
    """A simulated rig dialing ``server`` from a thread of its own, until ``hang_up``."""

    def __init__(self, server: Served, device_id: str, key: str = KEY) -> None:
        from duet.rig_sim.server import SimulatedDevice

        self.device = SimulatedDevice(device_id=device_id)
        self._loop = asyncio.new_event_loop()
        threading.Thread(target=self._loop.run_forever, daemon=True).start()
        url = server.url.replace("http://", "ws://") + "/v1/rigs/link"
        self.call = asyncio.run_coroutine_threadsafe(self.device.dial(url, key), self._loop)

    def hang_up(self) -> None:
        self.call.cancel()
        asyncio.run_coroutine_threadsafe(_ended(), self._loop).result(5)
        self._loop.call_soon_threadsafe(self._loop.stop)


async def _ended() -> None:
    """Once every other task on this loop has ended: the rig's socket is closed."""
    others = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
    await asyncio.gather(*others, return_exceptions=True)


def unfold(page, part: str) -> None:
    """Opens a folded part of the board's page ("More": "Settings", "Add a song", ..)."""
    page.locator("details > summary", has_text=part).click()


# The orchestrator's piano parts, given the songwriter's melody finder as the API gives it:
# the melody of the same notes is found once and kept, however many levels a song is made at.
found_once = Tunes().find
read = partial(for_piano_module.read, find=found_once)
for_piano = partial(for_piano_module.for_piano, find=found_once)
song_for_piano = partial(for_piano_module.song_for_piano, find=found_once)
with_the_bottles = partial(for_piano_module.with_the_bottles, find=found_once)


def under_a_strip_of(piano: KeyboardProfile, leds_per_m: float) -> KeyboardProfile:
    """The same keyboard under a strip of another density."""
    human = piano.instrument.human
    guide = piano.led.revised({"leds_per_m": leds_per_m})
    return KeyboardProfile(piano.instrument.revised({"human": human.revised({"guide": guide})}))
