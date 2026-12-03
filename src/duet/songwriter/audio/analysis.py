"""Tempo, key and beat-grid quantisation for transcribed notes (spec §5.14 stages 5-7)."""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np

from duet.music.timing import seconds_per_beat
from duet.songwriter.accompaniment import key_of
from duet.songwriter.audio.notes import NoteEvent


def estimate_key(notes: Sequence[NoteEvent]) -> tuple[str, int, str]:
    """The key of transcribed notes, weighted by how long each sounds (key_of)."""
    return key_of([(n.pitch, n.duration_s) for n in notes])


def estimate_tempo(
    notes: Sequence[NoteEvent], audio: np.ndarray | None = None, sr: int = 22050
) -> float:
    """Beats per minute. Uses librosa's beat tracker on the audio when given, else the
    most common gap between note onsets, folded into 60-180 bpm."""
    if audio is not None and audio.size > sr:
        import librosa

        tempo, _ = librosa.beat.beat_track(y=audio, sr=sr)
        value = float(np.atleast_1d(tempo)[0])
        if value > 0:
            return _fold(value)
    onsets = sorted({round(n.start_s, 3) for n in notes})
    gaps = np.diff(onsets)
    gaps = gaps[gaps > 0.1]
    if gaps.size == 0:
        return 100.0
    return _fold(60.0 / float(np.median(gaps)))


def _fold(bpm: float) -> float:
    while bpm < 60:
        bpm *= 2
    while bpm > 180:
        bpm /= 2
    return round(bpm, 1)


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
