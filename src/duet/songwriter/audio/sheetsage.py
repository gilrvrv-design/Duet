"""SheetSage2 (spec §5.14): a recording, a sung line or a whole song, to its melody, key
and beats. Needs the sheetsage extra: pip install "duet[sheetsage]" (PyTorch for the CPU
and transformers); the first run downloads its weights from Hugging Face (2.6 GB, with
the MERT-v2-FullSong model it is built on).

SheetSage2 is by Junyan Jiang, Ruibin Yuan et al. (m-a-p, https://huggingface.co/m-a-p/SheetSage2,
arXiv:2610.05336). Its weights, and MERT-v2-FullSong's, are licensed CC BY-NC 4.0: for
non-commercial use only.
"""

from __future__ import annotations

import importlib.util
import threading
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cached_property
from itertools import pairwise
from pathlib import Path
from statistics import median

from duet.music.song import COMMON_TIME
from duet.orchestrator.accompaniment import key_of
from duet.progress import Progress
from duet.songwriter.audio.io import load_audio
from duet.songwriter.audio.pipeline import NoteEvent, TranscriberUnavailable, Transcription

MODEL = "m-a-p/SheetSage2"
REVISION = "fc5537d158e6045d5f45b3410c831fce638ca4c1"  # the weights and code measured
SAMPLE_RATE = 24_000  # what the model listens at
SILENT = "no notes found; is the recording silent or very noisy?"
NO_BEATS_BPM = 120.0  # MIDI's own tempo, for a recording with fewer than two beats heard
NEARBY = 4  # the beats before and after one that say how long a beat is there
TOO_SOON = 0.75  # of a beat after one: no beat of its own, if its number is the same
# Its progress, as Duet's stages (duet.progress), each with where it starts in a window.
STAGES = {"encoding": ("listening", 0.0), "decoding": ("transcribing", 0.1)}


def load_model():
    """SheetSage2 at REVISION, from the Hugging Face cache (downloaded on first use)."""
    if importlib.util.find_spec("transformers") is None:
        raise TranscriberUnavailable(
            "SheetSage2 is not installed: pip install 'duet[sheetsage]', "
            "or set DUET_TRANSCRIBER_URL to a transcription service"
        )
    from transformers import AutoModel

    return AutoModel.from_pretrained(
        MODEL, revision=REVISION, code_revision=REVISION, trust_remote_code=True
    ).eval()


@dataclass
class SheetSage2:
    """The model, loaded on first use and kept; one recording at a time (a transcription
    takes 3.7 GB at its peak)."""

    loader: Callable[[], object] = load_model  # tests give a fake model
    name: str = "SheetSage2"
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    @cached_property
    def model(self):
        return self.loader()

    def transcribe(self, path: Path, progress: Progress) -> Transcription:
        progress("decoding", 0.0)
        audio, sr = load_audio(path, SAMPLE_RATE)
        if not self._lock.acquire(blocking=False):
            progress("waiting", 0.0)  # for the recording before it
            self._lock.acquire()
        try:
            progress("loading", 0.05)
            result = self.model.transcribe(audio, sampling_rate=sr, progress=_stages(progress))
        finally:
            self._lock.release()
        progress("ready", 1.0)
        return transcription(result, audio.size / sr, self.name)


def _stages(progress: Progress):
    """SheetSage2's progress (a dict for each step, many for each window) as Duet's
    stages, each said once, between 0.1 and 0.9."""
    said = set()

    def report(event: dict) -> None:
        stage, share = STAGES.get(event["stage"], (None, 0.0))
        if stage is None or (stage, event["window"]) in said:
            return
        said.add((stage, event["window"]))
        progress(stage, round(0.1 + 0.8 * (event["window"] - 1 + share) / event["windows"], 3))

    return report


def transcription(result: dict, duration_s: float, model: str) -> Transcription:
    """What SheetSage2 answered (its timed annotations, ``result["labs"]``) as a
    Transcription: the melody, vocal and instrumental as one line; the tempo, metre and
    first bar line from its beats; the key it heard longest."""
    labs = {
        name: [row.split("\t") for row in text.splitlines()]
        for name, text in result["labs"].items()
    }
    notes = [NoteEvent(float(a), float(b), int(p)) for a, b, p, _ in labs["melody_full"]]
    heard_for: Counter[str] = Counter()  # seconds in each key, over all its stretches
    for start, end, label in labs["key"]:
        heard_for[label] += float(end) - float(start)
    heard = [(n.pitch, n.end_s - n.start_s) for n in notes]
    beats = [Beat(float(t), int(at), int(of), int(unit)) for t, at, of, unit in labs["beat"]]
    meter = _meter(beats)
    counted, bar_line = _counted(beats, meter)
    return Transcription(
        notes=notes,
        tempo_bpm=_tempo(counted),
        key=heard_for.most_common(1)[0][0].replace(":", " ") if heard_for else key_of(heard)[0],
        duration_s=round(duration_s, 3),
        model=model,
        warnings=([] if notes else [SILENT]) + result["warnings"],
        meter=meter,
        downbeat_s=bar_line,
        beats=counted,
    )


@dataclass(frozen=True)
class Beat:
    """A beat SheetSage2 heard (a row of its beat label): when, which beat of the bar
    (1 is the bar line), and the metre it heard it in."""

    time_s: float
    in_bar: int
    beats: int
    unit: int


def _meter(beats: list[Beat]) -> tuple[int, int]:
    """The metre heard over the most beats (common time when none was heard)."""
    heard = Counter((b.beats, b.unit) for b in beats)
    return heard.most_common(1)[0][0] if heard else COMMON_TIME


def _counted(
    beats: list[Beat], meter: tuple[int, int]
) -> tuple[list[tuple[float, float]], float | None]:
    """Each beat heard as (when, which), counted in the beats of ``meter`` from a bar line,
    and when that bar line is. A song has one metre: where a bar is heard in another (a
    pickup as a bar of 3/8), the bar lines after it no longer fit those before, and the
    count is from the first of those that the most agree on."""
    beats, count = _numbered(beats, meter[1])
    lines = [i for i, b in enumerate(beats) if b.in_bar == 1]
    if not lines:
        return [(b.time_s, at) for b, at in zip(beats, count, strict=False)], None
    agreed = Counter(count[i] % meter[0] for i in lines).most_common(1)[0][0]
    line = next(i for i in lines if count[i] % meter[0] == agreed)
    return (
        [(b.time_s, at - count[line]) for b, at in zip(beats, count, strict=True)],
        beats[line].time_s,
    )


def _numbered(beats: list[Beat], unit: int) -> tuple[list[Beat], list[float]]:
    """The ``beats``, and which each is, in beats of ``unit`` from the first. A beat that
    was missed is counted: the next one's number in the bar skips it, and comes as much
    later. One heard twice (the same number again, TOO_SOON) is left out; on time, it is a
    beat, as where a bar is cut short."""
    if not beats:
        return [], []
    # seconds a beat of ``unit``, between each two
    pace = [(b.time_s - a.time_s) * a.unit / unit for a, b in pairwise(beats)]
    kept, count = [beats[0]], [0.0]
    for i, (a, b) in enumerate(pairwise(beats)):
        steps = (b.in_bar - a.in_bar) % a.beats or a.beats
        passed = pace[i] / median(pace[max(0, i - NEARBY) : i + NEARBY + 1])
        if b.in_bar == a.in_bar and passed < TOO_SOON:
            continue
        kept.append(b)
        count.append(count[-1] + (steps if round(passed) == steps else 1) * unit / a.unit)
    return kept, count


def _tempo(beats: list[tuple[float, float]]) -> float:
    """Beats per minute: the most common time between the beats heard."""
    if len(beats) < 2:
        return NO_BEATS_BPM
    return round(60 / median((b - a) / (n - m) for (a, m), (b, n) in pairwise(beats)), 1)
