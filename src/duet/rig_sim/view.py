"""An animated view of a simulated performance, as one HTML page (``duet play --sim
--view FILE``): the bottle xylophone's carriage, striker and home sensor, and the piano
with its LED strip, moving as the real code drove them.

Nothing here decides what happens. The planner and conductor played the song on the
simulated rig, which kept to the firmware's rules; the page only draws what the rig
recorded (its homings, moves, strikes, LED frames and the messages it received), where
the carriage was at each moment (the same motion the stepper's sound is made from), and
what the pianist was asked to play and played. The sound is the rig's own (``audio``).
"""

from __future__ import annotations

import base64
import json
from importlib import resources
from pathlib import Path

from duet.conductor.perform import Performance
from duet.instruments.profile import KeyboardProfile
from duet.music.pitch import midi_to_name
from duet.music.song import Song
from duet.orchestrator.timelines import led_count
from duet.record import PlayedNote
from duet.rig_sim.audio import render, wav_bytes
from duet.rig_sim.rig import SimulatedRig

FRAME_US = 10_000  # how often the carriage's position is given: 100 a second
VIEW_RATE = 22_050  # the page's sound: half the WAV file's rate keeps the page small
PLACEHOLDER = "/*DUET_VIEW_DATA*/null"


def view_data(
    rig: SimulatedRig,
    perf: Performance,
    song: Song,
    keyboard: KeyboardProfile,
    mode: str,
    piano: list[PlayedNote],
) -> dict:
    """Everything the page draws, from a performance on the simulated rig (after
    ``rig.run()``). Times are µs from the first message (on a virtual clock, the clock's
    own times). ``piano`` is what sounds on the piano besides the bots' MIDI out: the
    pianist as heard, or the part as planned."""
    profile = rig.profile
    t0 = rig.wire[0][0]
    samples = render(rig, piano, VIEW_RATE, start_us=t0)
    end = t0 + round(len(samples) / VIEW_RATE * 1e6)

    def us(t: int) -> int:
        return t - t0

    span = range(t0, end + FRAME_US, FRAME_US)
    last = max(
        [s.t_us for s in rig.sounds] + [n.t_us for n in piano] + [f.t_us for f in rig.led_frames],
        default=t0,
    )
    return {
        "title": song.meta.title,
        "mode": mode,
        "tempo_bpm": song.meta.tempo_bpm,
        "end_us": us(end),
        "phases": _phases(rig, perf, us, us(last)),
        "rig": {
            "travel_steps": profile.kinematics.travel_steps,
            "steps_per_mm": profile.kinematics.steps_per_mm,
            "latency_us": round(profile.striker.latency_ms * 1000),
            "decay_us": round(profile.sound.decay_ms * 1000),
            "bottles": [
                {"midi": b.midi, "name": midi_to_name(b.midi), "hz": b.hz, "steps": b.steps}
                for b in profile.notes
            ],
        },
        "carriage": {"every_us": FRAME_US, "steps": rig.carriage_at(span).round().tolist()},
        "homings": [
            {
                "start": us(h.start_us),
                "reached": us(h.reached_end_us),
                "end": us(h.end_us),
                "found": h.found,
            }
            for h in rig.homings
        ],
        "moves": [{"start": us(m.start_us), "end": us(m.end_us)} for m in rig.moves],
        "strikes": [
            {"t": us(s.t_us), "pulse": s.pulse_us, "sounds": us(sound.t_us), "midi": sound.pitch}
            for s, sound in zip(rig.strikes, rig.sounds, strict=True)
        ],
        "piano": {
            "low": keyboard.low,
            "high": keyboard.high,
            "leds": led_count(keyboard),
            "leds_per_m": keyboard.led.leds_per_m,
            "white_key_mm": keyboard.led.white_key_mm,
            "first_led_mm": keyboard.led.first_led_mm,
        },
        "led_frames": [
            {"t": us(f.t_us), "first": f.first, "count": f.count, "rgb": list(f.rgb)}
            for f in rig.led_frames
        ],
        "notes": _notes(perf, rig, us),
        "wire": [{"t": us(t), "text": msg.to_json()} for t, msg in rig.wire],
        "faults": [{"t": us(f.t_us), "code": f.code, "detail": f.detail} for f in rig.faults],
        "audio": _wav_data_uri(samples),
    }


def _phases(rig: SimulatedRig, perf: Performance, us, done: int) -> list[dict]:
    """What the performance was doing from when (``done``: its last event): the state
    shown above the rig."""
    phases = [{"t": us(h.start_us), "label": "Homing"} for h in rig.homings]
    if rig.homings:
        phases.append({"t": us(rig.homings[-1].end_us), "label": "Counting in"})
    phases.append({"t": us(perf.start_us), "label": "Playing"})
    phases.append({"t": done, "label": "Done"})
    return phases


def _notes(perf: Performance, rig: SimulatedRig, us) -> dict:
    """The score's notes as planned, the pianist's as heard, and the bots' on MIDI out."""
    return {
        "planned": [
            {"t": us(n.t_us), "pitch": n.pitch, "part": n.part, "who": n.performer}
            for n in perf.planned
        ],
        "played": [{"t": us(p.t_us), "pitch": p.pitch} for p in perf.played],
        "midi_out": [{"t": us(n.t_us), "pitch": n.pitch} for n in rig.notes if n.vel > 0],
    }


def _wav_data_uri(samples) -> str:
    return "data:audio/wav;base64," + base64.b64encode(wav_bytes(samples, VIEW_RATE)).decode()


def page(data: dict) -> str:
    """The view's page (the body; a standalone file adds its head), showing ``data``."""
    template = (resources.files("duet.rig_sim") / "view.html").read_text(encoding="utf-8")
    # "</" would end the script element the data sits in
    return template.replace(PLACEHOLDER, json.dumps(data).replace("</", "<\\/"))


def write_view(path: str | Path, data: dict) -> None:
    """The view as a page that opens on its own in a browser."""
    head = '<!doctype html>\n<meta charset="utf-8">\n'
    head += '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
    Path(path).write_text(head + page(data), encoding="utf-8")
