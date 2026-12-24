"""The performance record (docs/design/components.md): what the conductor hands the
teacher. It holds the notes the pianist was expected to play and the notes they played,
with how the performance went, so it can be graded anywhere, now or later.

As a file it is JSON with the schema ``duet-record/2``; times are microseconds from the
start of the performance."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal, get_args

SCHEMA_ID = "duet-record/2"
Mode = Literal["play", "wait", "follow"]  # fixed tempo; wait for each note; follow the tempo
MODES: tuple[str, ...] = get_args(Mode)


@dataclass(frozen=True)
class PlayedNote:
    t_us: int
    pitch: int
    velocity: int = 80
    dur_us: int | None = None  # how long the key was held, if known


@dataclass(frozen=True)
class Expected:
    t_us: int
    pitch: int
    bar: int
    # Wait mode: from when a key was this note's, as the rig took it (its early light, once
    # the note before on its key had ended); None: from its due time.
    from_us: int | None = None
    dur_us: int | None = None  # how long the note is held, as planned


class RecordError(ValueError):
    """Not a performance record."""


@dataclass(frozen=True)
class Record:
    title: str
    mode: str  # play, wait or follow
    expected: list[Expected] = field(default_factory=list)  # the pianist's notes, when due
    played: list[PlayedNote] = field(default_factory=list)  # what was heard
    sent: int = 0  # commands sent to the players
    waited_us: int = 0  # wait mode: how long the bots waited for the pianist
    final_rate: float = 1.0  # follow mode: clock time per score time at the end
    beat_us: int = 500_000  # one beat at the tempo played: how long wait mode allows

    def to_dict(self) -> dict:
        return {"schema": SCHEMA_ID, **asdict(self)}

    @classmethod
    def from_dict(cls, data: dict) -> Record:
        if not isinstance(data, dict) or data.get("schema") != SCHEMA_ID:
            raise RecordError(f"not a performance record: its schema must be {SCHEMA_ID}")
        try:
            if data["mode"] not in MODES:
                raise RecordError(f"mode {data['mode']!r}: one of {', '.join(MODES)}")
            return cls(
                title=str(data["title"]),
                mode=data["mode"],
                expected=[Expected(**e) for e in data["expected"]],
                played=[PlayedNote(**p) for p in data["played"]],
                sent=int(data["sent"]),
                waited_us=int(data["waited_us"]),
                final_rate=float(data["final_rate"]),
                beat_us=int(data["beat_us"]),
            )
        except (KeyError, TypeError) as exc:
            raise RecordError(f"a performance record needs {exc}") from exc

    def save(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps(self.to_dict(), indent=1) + "\n", encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path) -> Record:
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise RecordError(f"not JSON: {exc}") from exc
        return cls.from_dict(data)
