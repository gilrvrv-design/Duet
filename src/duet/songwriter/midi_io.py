"""Song <-> MIDI (spec §5.2 FR-S6, FR-S7).

Export writes a Type 1 file: track 0 holds tempo, time signature and markers, then one
track per part, named after it, on its own channel, with its instrument's General MIDI
program.

Import makes a duet for a ``Duo`` (by default the rig's: a bot on the bottles, a human
at the piano). Tracks named after the duo's parts are used as is. Otherwise the track
with the highest average pitch becomes the bot's melody and the rest goes to the human;
a single track is split by taking the top note of each onset for the bot (a "skyline"
split). That is the "top" split; the "line" split arranges the notes by rules instead
(duet.songwriter.arrange_midi).
"""

from __future__ import annotations

import io
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import mido

from duet.instruments.instrument import instrument
from duet.music.song import COMMON_TIME, DUO, Duo, PartName, Song, clamp_tempo
from duet.music.timing import beat_index, position
from duet.music.track import TrackNote, skyline
from duet.songwriter import arrange_midi
from duet.songwriter.accompaniment import PIANIST_RANGE

TICKS_PER_QUARTER = 480
Split = Literal["top", "line"]  # as written, or arranged by rules (arrange_midi)
DRUMS = 9  # General MIDI's percussion channel: never a part's


def _channels(parts: list[str]) -> dict[str, int]:
    usable = [ch for ch in range(16) if ch != DRUMS]
    if len(parts) > len(usable):
        raise ValueError(f"MIDI has {len(usable)} channels for parts; the score has {len(parts)}")
    return dict(zip(parts, usable, strict=False))


def _ticks_per_beat(score_unit: int) -> int:
    return TICKS_PER_QUARTER * 4 // score_unit


def us_per_quarter(tempo_bpm: float, unit: int) -> int:
    return round(60_000_000 / tempo_bpm * unit / 4)


def track_from_ticks(messages: list[tuple[int, int, mido.Message | mido.MetaMessage]]):
    """A track from (absolute tick, order, message), sorted by both; give note-offs a
    lower order than note-ons so a repeated note is released before it is struck again."""
    track = mido.MidiTrack()
    now = 0
    for tick, _, msg in sorted(messages, key=lambda m: (m[0], m[1])):
        track.append(msg.copy(time=tick - now))
        now = tick
    track.append(mido.MetaMessage("end_of_track", time=0))
    return track


def song_to_midi(score: Song) -> mido.MidiFile:
    beats, unit = score.meta.time_signature
    tpb = _ticks_per_beat(unit)
    midi = mido.MidiFile(type=1, ticks_per_beat=TICKS_PER_QUARTER)

    meta: list = [
        (0, 0, mido.MetaMessage("track_name", name=score.meta.title)),
        (0, 0, mido.MetaMessage("time_signature", numerator=beats, denominator=unit)),
        (0, 0, mido.MetaMessage("set_tempo", tempo=us_per_quarter(score.meta.tempo_bpm, unit))),
    ]
    for section in score.sections:
        tick = round(beat_index(section.bars[0], 1, beats) * tpb)
        meta.append((tick, 1, mido.MetaMessage("marker", text=f"section:{section.name}")))
    for turn in score.turns:
        tick = round(beat_index(turn.bars[0], 1, beats) * tpb)
        meta.append((tick, 1, mido.MetaMessage("marker", text=f"lead:{turn.lead}")))
    midi.tracks.append(track_from_ticks(meta))

    for part, ch in _channels(list(score.parts)).items():
        program = instrument(score.parts[part].instrument).midi_program
        msgs: list = [
            (0, 0, mido.MetaMessage("track_name", name=part)),
            (0, 0, mido.Message("program_change", channel=ch, program=program)),
        ]
        for e in score.part_events(part):
            start = round(beat_index(e.bar, e.beat, beats) * tpb)
            end = max(start + 1, round(start + e.dur * tpb))
            msgs.append(
                (start, 2, mido.Message("note_on", channel=ch, note=e.pitch, velocity=e.vel))
            )
            msgs.append((end, 1, mido.Message("note_off", channel=ch, note=e.pitch, velocity=0)))
        midi.tracks.append(track_from_ticks(msgs))
    return midi


def song_to_midi_bytes(score: Song) -> bytes:
    buffer = io.BytesIO()
    song_to_midi(score).save(file=buffer)
    return buffer.getvalue()


def save_midi(score: Song, path: str | Path) -> None:
    song_to_midi(score).save(str(path))


@dataclass(frozen=True)
class _Note:
    track: int
    start: int  # ticks
    end: int
    pitch: int
    vel: int


Source = str | Path | bytes | mido.MidiFile
DEFAULT_TEMPO_US = 500_000  # MIDI's default: 120 bpm in quarter notes


def _open(source: Source) -> mido.MidiFile:
    if isinstance(source, mido.MidiFile):
        return source
    if isinstance(source, bytes):
        return mido.MidiFile(file=io.BytesIO(source))
    return mido.MidiFile(str(source))


def _bpm(tempo_us: int, unit: int) -> float:
    """MIDI tempo (microseconds per quarter) in beats of the time signature per minute."""
    return round(60_000_000 / tempo_us * unit / 4, 3)


def _read_notes(midi: mido.MidiFile, warnings: list[str] | None = None):
    """All notes plus the first tempo and time signature in the file. What a Song
    cannot hold (later tempo or metre changes, notes never released) is reported in
    ``warnings``."""
    warnings = [] if warnings is None else warnings
    notes: list[_Note] = []
    names: dict[int, str] = {}
    tempo, signature = DEFAULT_TEMPO_US, COMMON_TIME
    seen_tempo = seen_sig = False
    tempo_changes = signature_changes = unreleased = 0
    for t, track in enumerate(midi.tracks):
        now = 0
        open_notes: dict[tuple[int, int], list[tuple[int, int]]] = defaultdict(list)
        for msg in track:
            now += msg.time
            if msg.type == "track_name":
                names[t] = msg.name.strip().lower()
            elif msg.type == "set_tempo":
                if not seen_tempo:
                    tempo, seen_tempo = msg.tempo, True
                elif msg.tempo != tempo:
                    tempo_changes += 1
            elif msg.type == "time_signature":
                if not seen_sig:
                    signature, seen_sig = (msg.numerator, msg.denominator), True
                elif (msg.numerator, msg.denominator) != signature:
                    signature_changes += 1
            elif msg.type == "note_on" and msg.velocity > 0:
                open_notes[(msg.channel, msg.note)].append((now, msg.velocity))
            elif msg.type in ("note_off", "note_on") and open_notes[(msg.channel, msg.note)]:
                start, vel = open_notes[(msg.channel, msg.note)].pop(0)
                notes.append(_Note(t, start, now, msg.note, vel))
        unreleased += sum(len(v) for v in open_notes.values())
    if tempo_changes:
        warnings.append(f"{tempo_changes} later tempo change(s) ignored: one tempo per score")
    if signature_changes:
        warnings.append(f"{signature_changes} later time signature change(s) ignored")
    if unreleased:
        warnings.append(f"{unreleased} note(s) never released were left out")
    return notes, names, tempo, signature


def _assign_parts(notes: list[_Note], names: dict[int, str], duo: Duo) -> dict[int, PartName]:
    tracks = sorted({n.track for n in notes})
    named = {t: names[t] for t in tracks if names.get(t) in (duo.bot, duo.human)}
    if named:
        return {t: named.get(t, duo.human) for t in tracks}
    if len(tracks) == 1:
        return {}
    mean = {
        t: sum(n.pitch for n in notes if n.track == t) / sum(n.track == t for n in notes)
        for t in tracks
    }
    melody = max(tracks, key=lambda t: mean[t])
    return {t: duo.bot if t == melody else duo.human for t in tracks}


def _skyline(notes: list[_Note], duo: Duo) -> list[PartName]:
    """Each note's part, by position: the top note of each onset is the bot's. (By
    position, not by value: a doubled note must not take its twin's part.)"""
    parts = [duo.human] * len(notes)
    for i in skyline(notes, lambda n: n.start, lambda n: n.pitch):
        parts[i] = duo.bot
    return parts


def read_midi(
    source: Source,
    title: str | None = None,
    quantize_beats: float | None = None,
    duo: Duo = DUO,
    split: Split = "top",
) -> tuple[Song, list[str]]:
    """The score, and what the import had to ignore or change to make it."""
    warnings: list[str] = []
    midi = _open(source)
    notes, names, tempo_us, (beats, unit) = _read_notes(midi, warnings)
    if not notes:
        raise ValueError("the file has no notes")
    tpb = midi.ticks_per_beat * 4 / unit
    tempo_bpm = clamp_tempo(_bpm(tempo_us, unit))
    if tempo_bpm != _bpm(tempo_us, unit):
        warnings.append(
            f"tempo {_bpm(tempo_us, unit):g} bpm is outside what a score allows; "
            f"using {tempo_bpm:g}"
        )

    def to_beats(ticks: int) -> float:
        value = ticks / tpb
        if quantize_beats:
            value = round(value / quantize_beats) * quantize_beats
        return round(value, 6)

    order = sorted(range(len(notes)), key=lambda i: (notes[i].start, notes[i].pitch))
    placed = []
    for i in order:
        n = notes[i]
        start = to_beats(n.start)
        dur = max(to_beats(n.end) - start, quantize_beats or 1 / 64)
        placed.append(arrange_midi.Placed(start, round(dur, 6), n.pitch, n.vel))

    meta: dict = {"tempo_bpm": tempo_bpm, "time_signature": (beats, unit)}
    if title:
        meta["title"] = title
    if split == "line":
        arranged = arrange_midi.arrange(placed, beats, duo)
        events = arranged.events
        meta |= {"key": arranged.key, "difficulty_target": arrange_midi.PIANIST_LEVEL}
        parts = duo.parts(human_range=PIANIST_RANGE, hand="left")
        if arranged.transpose:
            warnings.append(f"moved {arranged.transpose:+d} semitones to fit the bottles")
    else:
        by_track = _assign_parts(notes, names, duo)
        part_of = [by_track[n.track] for n in notes] if by_track else _skyline(notes, duo)
        events = [
            {
                "part": part_of[i],
                **position(p.start, beats),
                "dur": p.dur,
                "pitch": p.pitch,
                "vel": p.vel,
            }
            for i, p in zip(order, placed, strict=True)
        ]
        parts = duo.parts()
    score = Song.model_validate({"meta": meta, "parts": parts, "events": events})
    return score, warnings


def midi_tracks(source: Source):
    """Every track with notes, by name: (tempo_bpm, time signature, {name: notes}).

    For ensembles (spec Phase 4), where each line goes to its own instrument.
    """
    midi = _open(source)
    notes, names, tempo_us, (beats, unit) = _read_notes(midi)
    tpb = midi.ticks_per_beat * 4 / unit
    tracks: dict[str, list[TrackNote]] = {}
    for n in sorted(notes, key=lambda n: (n.start, -n.pitch)):
        name = names.get(n.track) or f"track {n.track}"
        tracks.setdefault(name, []).append(
            TrackNote(
                round(n.start / tpb, 6), round(max(n.end - n.start, 1) / tpb, 6), n.pitch, n.vel
            )
        )
    return _bpm(tempo_us, unit), (beats, unit), tracks
