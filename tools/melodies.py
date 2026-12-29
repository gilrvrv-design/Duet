"""The example songs' melodies, as saved in examples/melodies, compared with what the melody
finder (duet.songwriter.melody) finds now: the notes each has that the other has not, bar by bar.

    python tools/melodies.py          # compare
    python tools/melodies.py --save   # save what the finder finds now, in their place

A song keeps the melody saved with it whatever finder comes later, so a new finder changes
no song until its melodies were compared and saved. A song changed, or added, needs its
melody saved (tests/test_kept_melodies.py says so)."""

from __future__ import annotations

import json
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from duet.music.pitch import midi_to_name
from duet.music.song import load_song
from duet.music.track import Found, PlayedNotes
from duet.orchestrator.for_piano import find_tunes
from duet.songwriter.melody.kept import Tunes, notes_id
from duet.songwriter.midi_io import read_piece

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
SAVED = EXAMPLES / "melodies"


@dataclass(frozen=True)
class Asked:
    """Notes of a song that playing it asks the tune of."""

    players: PlayedNotes
    time_signature: tuple[int, int]

    @property
    def key(self) -> str:
        return notes_id(self.players, self.time_signature)

    def by_bar(self, tune: Found) -> dict[int, list[str]]:
        """The names of ``tune``'s notes, by bar."""
        bars: dict[int, list[str]] = {}
        for player, i in tune:
            beat, _, pitch, _ = self.players[player][i]
            bars.setdefault(int(beat // self.time_signature[0]) + 1, []).append(midi_to_name(pitch))
        return bars


def tunes_of(example: Path) -> tuple[Tunes, list[Asked]]:
    """The tunes the finder finds for ``example``, and the notes each is asked of: its
    original's, if it has one, then its own."""
    tunes, asked = Tunes(), []

    def find(
        players: PlayedNotes, time_signature: tuple[int, int], lead: int | None = None
    ) -> Found:
        asked.append(Asked(players, time_signature))
        return tunes.find(players, time_signature, lead)

    original = example.parent / "originals" / f"{example.stem}.mid"
    if original.exists():
        read_piece(original.read_bytes(), find)
    find_tunes(load_song(example), find, alone=not original.exists())
    return tunes, asked


def saved(example: Path) -> Tunes:
    return Tunes.of(json.loads((SAVED / example.name).read_text()))


def differences(asked: Asked, before: Found, now: Found) -> Iterator[str]:
    """Each bar whose tune is another, as saved and as found now."""
    was, is_ = asked.by_bar(before), asked.by_bar(now)
    for bar in sorted(was.keys() | is_.keys()):
        if was.get(bar) != is_.get(bar):
            old, new = (" ".join(tune.get(bar, ["-"])) for tune in (was, is_))
            yield f"    bar {bar}: saved {old} | now {new}"


def compare(example: Path) -> None:
    now, asked = tunes_of(example)
    kept = saved(example)
    for notes in asked:
        before, after = kept.kept.get(notes.key), now.kept[notes.key]
        if before is None:
            print(f"{example.stem}: its notes changed, nothing saved for them")
            continue
        changed = list(differences(notes, before.notes, after.notes))
        said = f"{len(changed)} bars differ" if changed else "the same"
        whose = f"{len(notes.players)} players" if len(notes.players) > 1 else "one player"
        print(f"{example.stem} ({whose}, {len(before.notes)} notes): {said}")
        print(*changed, sep="\n", end="\n" if changed else "")


def save(example: Path) -> None:
    SAVED.mkdir(exist_ok=True)
    (SAVED / example.name).write_text(json.dumps(tunes_of(example)[0].to_dict()) + "\n")


if __name__ == "__main__":
    for path in sorted(EXAMPLES.glob("*.json")):
        (save if "--save" in sys.argv[1:] else compare)(path)
