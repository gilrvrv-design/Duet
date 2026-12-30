"""An animated view of a simulated performance, as one HTML page (``duet play --sim
--view FILE``): the bottle xylophone's carriage, striker and home sensor, and the piano
with its LED strip, moving as the real code drove them.

Nothing here decides what happens. The planner and conductor played the song on the
simulated rig, which kept to the firmware's rules; the page only draws what the rig
recorded (its homings, moves, strikes, LED frames and the messages it received), where
the carriage was at each moment, and what the pianist was asked to play and played.

It is a developer's tool for changing the firmware without the hardware: the firmware
core's run is drawn with a reference beside it as a faint carriage (the Hub's model, or
the same firmware before the change), and every place where they differ is listed.
"""

from __future__ import annotations

import json
from importlib import resources
from pathlib import Path

import duet
from duet.conductor.perform import Performance
from duet.instruments.lights import COLORS, key_span_mm, led_count, led_span
from duet.instruments.profile import KeyboardProfile, RobotProfile
from duet.music.pitch import midi_to_name
from duet.music.song import Song
from duet.protocol import Light
from duet.record import PlayedNote
from duet.rig_sim.firmware import FirmwareRun, differences
from duet.rig_sim.play import DEFAULT_SOURCE, SOURCE_LABELS, SOURCES, Source, piano_part
from duet.rig_sim.rig import RigRecords, SimulatedRig

FRAME_US = 10_000  # how often the carriage's position is given: 100 a second
TAIL_US = 1_000_000  # shown after the last event
PLACEHOLDER = "/*DUET_VIEW_DATA*/null"
EDITOR_PLACEHOLDER = "/*DUET_EDITOR*/false"
SOUND_PLACEHOLDER = "/*DUET_SOUND*/"
KEYS_PLACEHOLDER = "/*DUET_KEYS*/"
LAB_ABOUT_PLACEHOLDER = "<!--DUET_LAB_ABOUT-->"
CODE_EDITOR_PLACEHOLDER = "<!--DUET_CODE_EDITOR-->"


def stage(profile: RobotProfile, keyboard: KeyboardProfile) -> dict:
    """The rig as a page draws it: the carriage's rail and its bottles, the piano and the
    LED strip over its keys."""
    return {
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
        "piano": {
            "low": keyboard.low,
            "high": keyboard.high,
            "leds": led_count(keyboard),
            "leds_per_m": keyboard.led.leds_per_m,
            "white_key_mm": keyboard.led.white_key_mm,
            "black_key_mm": keyboard.led.black_key_mm,
            "first_led_mm": keyboard.led.first_led_mm,
            # the "next key" light's colour: a key lit only in it is the next, not to play
            "next_rgb": list(COLORS[Light.NEXT]),
            # each key, low to high: the part of it that is lit (mm from the lowest key's
            # left edge) and its LEDs (null: past the strip)
            "keys": [
                {"mm": list(key_span_mm(m, keyboard)), "leds": span and list(span)}
                for m in range(keyboard.low, keyboard.high + 1)
                for span in [led_span(m, keyboard)]
            ],
        },
    }


def view_data(
    rig: RigRecords,
    perf: Performance,
    song: Song,
    keyboard: KeyboardProfile,
    mode: str,
    piano: list[PlayedNote],
    rig_name: str = "the Hub's rig model",
    checks: list[dict] | None = None,
    source: Source = DEFAULT_SOURCE,
    reference: tuple[str, RigRecords] | None = None,
    changes: tuple[str, list[dict]] | None = None,
) -> dict:
    """Everything the page draws, from what a rig did in a performance: the simulated
    rig (after ``rig.run()``), or a firmware core replaying it (``rig_name`` says which;
    ``checks``: where it and the Hub's model agree, from ``firmware.differences``).
    ``reference``: (its name, another run of the same performance), drawn as a faint
    carriage; ``changes``: (what it is compared with, the differences). Times are µs from
    the first message or homing (the play button, without the Hub; on a virtual clock,
    the clock's own times). ``piano``: what the pianist plays, as heard or as planned."""
    t0, last = first_and_last(rig, piano)
    end = last + round(rig.profile.sound.decay_ms * 1000) + TAIL_US

    def us(t: int) -> int:
        return t - t0

    span = range(t0, end + FRAME_US, FRAME_US)
    return {
        "title": song.meta.title,
        "rig_name": rig_name,
        "source": source,
        "source_text": SOURCES[source],
        "source_label": SOURCE_LABELS[source],
        "checks": checks or [],
        "mode": mode,
        "tempo_bpm": song.meta.tempo_bpm,
        "end_us": us(end),
        "phases": _phases(rig, perf, us, us(last)),
        **stage(rig.profile, keyboard),
        "carriage": _carriage(rig, span),
        "reference": {"name": reference[0], **_carriage(reference[1], span)} if reference else None,
        "changes": {"against": changes[0], "items": changes[1]} if changes else None,
        **_hardware(rig, us),
        "notes": _notes(perf, rig, us),
        "wire": [{"t": us(t), "text": msg.to_json()} for t, msg in rig.wire],
        "faults": [{"t": us(f.t_us), "code": f.code, "detail": f.detail} for f in rig.faults],
    }


def first_and_last(rig: RigRecords, piano: list[PlayedNote]) -> tuple[int, int]:
    """When the view starts (the first message, or homing: the play button, without the
    Hub) and when the performance's last event is: a sound, a key, a frame, a homing's
    end."""
    t0 = min([t for t, _ in rig.wire[:1]] + [h.start_us for h in rig.homings])
    last = max(
        [s.t_us for s in rig.sounds]
        + [n.t_us for n in piano]
        + [f.t_us for f in rig.led_frames]
        + [h.end_us for h in rig.homings],
        default=t0,
    )
    return t0, last


def _carriage(run: RigRecords, span: range) -> dict:
    """Where ``run``'s carriage was every FRAME_US over ``span``, in whole steps."""
    return {"every_us": FRAME_US, "steps": run.carriage_at(span).round().tolist()}


def _hardware(rig: RigRecords, us) -> dict:
    """What the rig's hardware did: its homings, moves, strikes and LED frames."""
    return {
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
            {
                "t": us(s.t_us),
                "pulse": s.pulse_us,
                "sounds": us(sound.t_us) if sound else None,
                "midi": sound.pitch if sound else None,
            }
            for s, sound in rig.struck
        ],
        "led_frames": [
            {"t": us(f.t_us), "first": f.first, "count": f.count, "rgb": list(f.rgb)}
            for f in rig.led_frames
        ],
    }


def compared_views(
    rig: SimulatedRig,
    core: FirmwareRun,
    perf: Performance,
    song: Song,
    keyboard: KeyboardProfile,
    mode: str,
    core_name: str,
    source: Source = DEFAULT_SOURCE,
    before: tuple[str, FirmwareRun] | None = None,
) -> tuple[list[dict], list[dict]]:
    """A performance on the simulated rig and replayed on a firmware core: where the two
    differ (``firmware.differences``), and the core's view, with the Hub's model as its
    faint reference; with ``before`` (a name such as ``HEAD``, and the same performance
    on the firmware before the change), that run is the reference instead, and what
    changed is listed too."""
    checks = differences(rig, core)
    changes = (before[0], differences(before[1], core, f"at {before[0]}")) if before else None
    reference = (f"the firmware at {before[0]}", before[1]) if before else ("the Hub's model", rig)
    piano = piano_part(perf)[0]
    view = view_data(
        core, perf, song, keyboard, mode, piano, core_name, checks, source, reference, changes
    )
    return checks, [view]


def _phases(rig: RigRecords, perf: Performance, us, done: int) -> list[dict]:
    """What the performance was doing from when (``done``: its last event): the state
    shown above the rig."""
    phases = [{"t": us(h.start_us), "label": "Homing"} for h in rig.homings]
    if rig.homings:
        phases.append({"t": us(rig.homings[-1].end_us), "label": "Counting in"})
    phases.append({"t": us(perf.start_us), "label": "Playing"})
    phases.append({"t": done, "label": "Done"})
    return phases


def _notes(perf: Performance, rig: RigRecords, us) -> dict:
    """The score's notes as planned, the pianist's as heard, and the bots' on MIDI out."""
    return {
        "planned": [
            {"t": us(n.t_us), "pitch": n.pitch, "part": n.part, "who": n.performer}
            for n in perf.planned
        ],
        "played": [{"t": us(p.t_us), "pitch": p.pitch} for p in perf.played],
        "midi_out": [{"t": us(n.t_us), "pitch": n.pitch} for n in rig.notes if n.vel > 0],
    }


def page(views: list[dict], editor: bool = False) -> str:
    """The view's page (the body; a standalone file adds its head), showing ``views``
    (each from ``view_data``: say, one per way of playing), the first at first.
    ``editor``: the page also edits the firmware (``firmware.json`` beside it, edits kept
    in its database, run by Claude in the firmware lab; an artifact with ``db``, ``user``
    and ``comments``)."""
    template = (resources.files("duet.rig_sim") / "view.html").read_text(encoding="utf-8")
    # The page's own parts first: the data, put in last, may hold any text. "</" in it
    # would end the script element it sits in.
    html = template.replace(EDITOR_PLACEHOLDER, json.dumps(editor))
    for placeholder, script in rig_scripts().items():
        html = html.replace(placeholder, script)
    html = html.replace(LAB_ABOUT_PLACEHOLDER, lab_about() if editor else "")
    html = html.replace(CODE_EDITOR_PLACEHOLDER, code_editor() if editor else "")
    return html.replace(PLACEHOLDER, json.dumps(views).replace("</", "<\\/"))


def rig_scripts() -> dict[str, str]:
    """The scripts the rig's view shares with the site's pages, each by its placeholder:
    the rig's sound (``sound_js``), and the piano's keys (keys.js: ``nameOf``,
    ``keysAcross``)."""
    keys = (resources.files("duet.rig_sim") / "keys.js").read_text(encoding="utf-8")
    return {SOUND_PLACEHOLDER: sound_js(), KEYS_PLACEHOLDER: keys}


def sound_js() -> str:
    """The rig's sound, synthesised in the browser: ``sound.start()``, ``sound.note``."""
    return (resources.files("duet.rig_sim") / "sound.js").read_text(encoding="utf-8")


def code_editor() -> str:
    """The firmware's C++ editor (its style and ``codeEditor(root, options)``): one source
    for the firmware lab's page and the simulator page with its editor."""
    return (resources.files("duet.rig_sim") / "code_editor.html").read_text(encoding="utf-8")


LAB_ABOUT_FOLDED = '<details class="card lab-about">'


def lab_about(*, unfolded: bool = False) -> str:
    """What the firmware lab does, with links to the diagrams: for the lab's page and the
    simulator page with the firmware editor, folded under their action; ``unfolded`` for
    the How page (GET /v1/how), where it is read on its own."""
    html = (resources.files("duet.rig_sim") / "lab_about.html").read_text(encoding="utf-8")
    html = html.replace(duet.REPO_PLACEHOLDER, duet.REPO_URL)
    if unfolded:
        assert html.count(LAB_ABOUT_FOLDED) == 1, "lab_about.html: one folded card"
        html = html.replace(LAB_ABOUT_FOLDED, LAB_ABOUT_FOLDED[:-1] + " open>")
    return html


def standalone(views: list[dict]) -> str:
    """The view as a page that opens on its own in a browser."""
    head = '<!doctype html>\n<meta charset="utf-8">\n'
    head += '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
    return head + page(views)


def write_view(path: str | Path, views: list[dict]) -> None:
    Path(path).write_text(standalone(views), encoding="utf-8")
