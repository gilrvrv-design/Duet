"""Audio file -> Transcription -> MIDI (spec §5.14.1): what was played or sung, as it
was heard. Making a duet of it is the MIDI import's work (duet.songwriter.midi_io)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Protocol

import mido

from duet.music.timing import seconds_per_beat
from duet.progress import Progress
from duet.songwriter.midi_io import TICKS_PER_QUARTER, track_from_ticks, us_per_quarter

VELOCITY = 80  # a recording's notes are written at one loudness


class TranscriberUnavailable(Exception):
    """No transcriber can run: the model is not installed, or its service cannot be reached."""


class TranscriptionFailed(Exception):
    """The transcriber ran but did not answer with a transcription."""


@dataclass(frozen=True)
class NoteEvent:
    start_s: float
    end_s: float
    pitch: int  # MIDI number


@dataclass
class Transcription:
    notes: list[NoteEvent]
    tempo_bpm: float
    key: str
    duration_s: float
    model: str
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> Transcription:
        """A saved transcription, also one saved before SheetSage2: its route, and its
        notes' velocity, confidence and track, are no longer kept."""
        notes = [NoteEvent(**_known(NoteEvent, n)) for n in data["notes"]]
        return cls(**{**_known(cls, data), "notes": notes})


def _known(kind: type, data: dict) -> dict:
    """The fields of ``data`` that the dataclass ``kind`` has."""
    names = {f.name for f in fields(kind)}
    return {k: v for k, v in data.items() if k in names}


class Transcriber(Protocol):
    """Turns a recording into a Transcription: SheetSage2 here (songwriter.audio.sheetsage),
    or a service that runs it (duet.studio.api.transcriber)."""

    def transcribe(self, path: Path, progress: Progress) -> Transcription: ...


def quantize(
    notes: Sequence[NoteEvent],
    tempo_bpm: float,
    grid_beats: float = 0.25,
    strength: float = 1.0,
    origin_s: float | None = None,
) -> list[tuple[float, float, NoteEvent]]:
    """(start beat, duration in beats, note) with starts pulled toward the grid.

    ``strength`` 0 keeps the played timing, 1 snaps fully (spec FR-A6 quantise strength).
    Beat 0 is ``origin_s`` (default: the first note).
    """
    if not notes:
        return []
    beat_s = seconds_per_beat(tempo_bpm)
    origin = min(n.start_s for n in notes) if origin_s is None else origin_s
    result = []
    for n in sorted(notes, key=lambda n: (n.start_s, n.pitch)):
        start = (n.start_s - origin) / beat_s
        end = (n.end_s - origin) / beat_s
        snapped_start = round(start / grid_beats) * grid_beats
        snapped_end = max(snapped_start + grid_beats, round(end / grid_beats) * grid_beats)
        s = start + (snapped_start - start) * strength
        e = end + (snapped_end - end) * strength
        result.append(
            (round(s, 6), round(max(e - s, grid_beats * (1 - strength) or grid_beats), 6), n)
        )
    return result


def transcription_to_midi(
    t: Transcription, grid_beats: float = 0.25, strength: float = 1.0
) -> mido.MidiFile:
    """Type 1 MIDI: the tempo, metre and key, then the melody heard in a track of its own,
    on the beat grid; beat 0 is the first note heard."""
    midi = mido.MidiFile(type=1, ticks_per_beat=TICKS_PER_QUARTER)
    midi.tracks.append(
        track_from_ticks(
            [
                (0, 0, mido.MetaMessage("track_name", name="transcription")),
                (0, 0, mido.MetaMessage("set_tempo", tempo=us_per_quarter(t.tempo_bpm, 4))),
                (0, 0, mido.MetaMessage("time_signature", numerator=4, denominator=4)),
                (0, 0, mido.MetaMessage("marker", text=f"key:{t.key}")),
            ]
        )
    )
    events: list = [(0, 0, mido.MetaMessage("track_name", name="melody"))]
    for start, dur, n in quantize(t.notes, t.tempo_bpm, grid_beats, strength):
        on = round(start * TICKS_PER_QUARTER)
        off = max(on + 1, round((start + dur) * TICKS_PER_QUARTER))
        events.append((on, 2, mido.Message("note_on", note=n.pitch, velocity=VELOCITY)))
        events.append((off, 1, mido.Message("note_off", note=n.pitch, velocity=0)))
    midi.tracks.append(track_from_ticks(events))
    return midi
