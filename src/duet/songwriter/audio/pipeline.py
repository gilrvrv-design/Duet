"""Audio file -> Transcription -> MIDI (spec §5.14.1): what was played or sung, as it
was heard. Making a duet of it is the MIDI import's work (duet.songwriter.midi_io)."""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Protocol

import mido

from duet.music.song import COMMON_TIME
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
    meter: tuple[int, int] = COMMON_TIME  # beats in a bar, and the note that is a beat
    downbeat_s: float | None = None  # a bar line heard (None: none was heard)
    # Each beat heard: when, and which it is, in beats of the metre from that bar line. No
    # player keeps to one tempo: these say where in the music a moment is (beat_at).
    beats: list[tuple[float, float]] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> Transcription:
        """A saved transcription, also one saved before SheetSage2: its route, and its
        notes' velocity, confidence and track, are no longer kept."""
        notes = [NoteEvent(**_known(NoteEvent, n)) for n in data["notes"]]
        meter = tuple(data.get("meter", COMMON_TIME))
        beats = [(at, beat) for at, beat in data.get("beats", [])]
        return cls(**{**_known(cls, data), "notes": notes, "meter": meter, "beats": beats})


def _known(kind: type, data: dict) -> dict:
    """The fields of ``data`` that the dataclass ``kind`` has."""
    names = {f.name for f in fields(kind)}
    return {k: v for k, v in data.items() if k in names}


class Transcriber(Protocol):
    """Turns a recording into a Transcription: SheetSage2 here (songwriter.audio.sheetsage),
    or a service that runs it (duet.studio.api.transcriber)."""

    def transcribe(self, path: Path, progress: Progress) -> Transcription: ...


def beat_at(t: Transcription, time_s: float) -> float:
    """Where in the music ``time_s`` falls, in beats from the bar line ``downbeat_s``:
    between the beats heard on either side of it; past the first or the last, or when none
    was heard, at the tempo. With neither beats nor a bar line heard, from the first note."""
    beat_s = seconds_per_beat(t.tempo_bpm)
    if not t.beats:
        origin = min(n.start_s for n in t.notes) if t.downbeat_s is None else t.downbeat_s
        return (time_s - origin) / beat_s
    after = bisect_right(t.beats, time_s, key=lambda heard: heard[0])
    if after in (0, len(t.beats)):
        near_s, near = t.beats[min(after, len(t.beats) - 1)]
        return near + (time_s - near_s) / beat_s
    (start_s, start), (end_s, end) = t.beats[after - 1 : after + 1]
    return start + (end - start) * (time_s - start_s) / (end_s - start_s)


def quantize(
    t: Transcription, grid_beats: float = 0.25, strength: float = 1.0
) -> list[tuple[float, float, NoteEvent]]:
    """(start beat, duration in beats, note) with starts pulled toward the grid.

    ``strength`` 0 keeps each note as far from the beat as it was played, 1 snaps fully
    (spec FR-A6 quantise strength). Beat 0 is the last bar line at or before the first
    note, so a tune that starts before its first strong beat (a pickup) ends an opening bar;
    or the beat the first note is in, when no bar line was heard.
    """
    if not t.notes:
        return []
    first = round(beat_at(t, min(n.start_s for n in t.notes)) / grid_beats) * grid_beats
    counted_from = 1 if t.downbeat_s is None else t.meter[0]
    origin = first // counted_from * counted_from
    result = []
    for n in sorted(t.notes, key=lambda n: (n.start_s, n.pitch)):
        start, end = (beat_at(t, at) - origin for at in (n.start_s, n.end_s))
        snapped_start = round(start / grid_beats) * grid_beats
        snapped_end = max(snapped_start + grid_beats, round(end / grid_beats) * grid_beats)
        s = max(0.0, start + (snapped_start - start) * strength)
        e = end + (snapped_end - end) * strength
        result.append(
            (round(s, 6), round(max(e - s, grid_beats * (1 - strength) or grid_beats), 6), n)
        )
    return result


def transcription_to_midi(
    t: Transcription, grid_beats: float = 0.25, strength: float = 1.0
) -> mido.MidiFile:
    """Type 1 MIDI: the tempo, metre and key, then the melody heard in a track of its own,
    on the beat grid; its beats and bar lines where the transcriber heard them (quantize)."""
    beats, unit = t.meter
    ticks_per_beat = TICKS_PER_QUARTER * 4 / unit
    midi = mido.MidiFile(type=1, ticks_per_beat=TICKS_PER_QUARTER)
    midi.tracks.append(
        track_from_ticks(
            [
                (0, 0, mido.MetaMessage("track_name", name="transcription")),
                (0, 0, mido.MetaMessage("set_tempo", tempo=us_per_quarter(t.tempo_bpm, unit))),
                (0, 0, mido.MetaMessage("time_signature", numerator=beats, denominator=unit)),
                (0, 0, mido.MetaMessage("marker", text=f"key:{t.key}")),
            ]
        )
    )
    events: list = [(0, 0, mido.MetaMessage("track_name", name="melody"))]
    for start, dur, n in quantize(t, grid_beats, strength):
        on = round(start * ticks_per_beat)
        off = max(on + 1, round((start + dur) * ticks_per_beat))
        events.append((on, 2, mido.Message("note_on", note=n.pitch, velocity=VELOCITY)))
        events.append((off, 1, mido.Message("note_off", note=n.pitch, velocity=0)))
    midi.tracks.append(track_from_ticks(events))
    return midi
