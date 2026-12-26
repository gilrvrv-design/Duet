"""The repertoire (spec §5.9): songs, their versions and forks, featured examples, search.

Plain functions over a store, so the rules can be used and tested without the API.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path

from duet.music.song import Song, load_song
from duet.orchestrator.for_piano import find_tunes
from duet.orchestrator.performers import human_difficulty
from duet.repertoire.storage import Entry, Store, new_id
from duet.songwriter.melody.kept import Tunes

KIND = "song"
EXAMPLE = "example"  # in a featured song's meta: its source
ORIGINAL = "original"  # in a song's meta: the MIDI file it was arranged from, as base64
# and its tunes, found once (duet.songwriter.melody.kept): both go when the song does
MELODY = "melody"


def add_song(store: Store, score: Song, **meta) -> Entry:
    """A new duet starts its own line (root) at version 1."""
    song_id = new_id(KIND)
    return store.put(KIND, song_id, score, root=song_id, version=1, **_with_tunes(score, meta))


def _with_tunes(score: Song, meta: dict) -> dict:
    """``meta`` with the tunes that playing ``score`` asks for: those it has, and those it
    lacks, found now, as the song is written."""
    tunes = Tunes.of(meta.get(MELODY, {}))
    find_tunes(score, tunes.find, alone=ORIGINAL not in meta)
    return {**meta, **with_melody(tunes)}


def with_melody(tunes: Tunes) -> dict:
    """The meta that keeps ``tunes`` with the song they were found in."""
    return {MELODY: tunes.to_dict()}


def melody(song: Entry) -> Tunes:
    """The tunes kept with ``song``."""
    return Tunes.of(song.meta.get(MELODY, {}))


def keep_melody(store: Store, song: Entry, tunes: Tunes) -> None:
    """Keeps with ``song`` those of ``tunes`` it lacks: found as it was played, for a song
    stored before its tunes were."""
    found = with_melody(tunes)
    if found[MELODY] != song.meta.get(MELODY):
        store.update_meta(KIND, song.id, **found)


def with_original(midi: bytes) -> dict:
    """The meta that keeps ``midi``, the file a song was made from, with the song."""
    return {ORIGINAL: base64.b64encode(midi).decode()}


def original(song: Entry) -> bytes | None:
    """The MIDI file ``song`` was made from, as it came; None for a song made of none."""
    kept = song.meta.get(ORIGINAL)
    return base64.b64decode(kept) if kept else None


def same_music(song: Entry) -> dict:
    """The meta that gives another song ``song``'s original, if it has one, and its tunes:
    for one with the same music (a fork, a repair), not one changed (a variation)."""
    return {key: song.meta[key] for key in (ORIGINAL, MELODY) if key in song.meta}


def add_version(store: Store, parent_id: str, score: Song, **meta) -> Entry:
    """A new version in the same line as ``parent_id`` (variations, repairs)."""
    parent = store.get(KIND, parent_id)
    return store.add(
        KIND,
        score,
        parent=parent_id,
        root=parent.meta.get("root", parent_id),
        version=parent.meta.get("version", 1) + 1,
        **_with_tunes(score, meta),
    )


def versions(store: Store, song_id: str) -> list[Entry]:
    root = store.get(KIND, song_id).meta.get("root", song_id)
    line = [r for r in store.list(KIND) if r.meta.get("root") == root]
    return sorted(line, key=lambda r: r.meta.get("version", 1))


def kept_beside(example: Path) -> dict:
    """The meta kept in the files beside ``example``'s: its original, and its tunes."""
    midi = example.parent / "originals" / f"{example.stem}.mid"
    tunes = example.parent / "melodies" / example.name
    return {
        **(with_original(midi.read_bytes()) if midi.exists() else {}),
        **({MELODY: json.loads(tunes.read_text())} if tunes.exists() else {}),
    }


def seed_featured(store: Store, examples_dir: Path | None) -> None:
    """The example duets in ``store``, each once (by title), marked as featured, with its
    original (the MIDI file of its name in ``originals``) if it was arranged from one, and
    its tunes, as saved in ``melodies`` (tools/melodies.py). A
    store kept from an earlier version is brought up to date: an example changed since is
    replaced where it is, and one no longer among them goes."""
    if examples_dir is None or not Path(examples_dir).is_dir():
        return
    featured = {r.data.meta.title: r for r in store.list(KIND) if r.meta.get("source") == EXAMPLE}
    for path in sorted(Path(examples_dir).glob("*.json")):
        score = load_song(path)
        kept = _with_tunes(score, kept_beside(path))
        song = featured.pop(score.meta.title, None)
        if song is None:
            add_song(store, score, source=EXAMPLE, featured=True, **kept)
        elif song.data != score or same_music(song) != kept:
            meta = {k: v for k, v in song.meta.items() if k not in (ORIGINAL, MELODY)}
            store.put(KIND, song.id, score, **meta, **kept)
    for gone in featured.values():
        store.delete(KIND, gone.id)


def search(
    store: Store,
    q: str = "",
    difficulty: int | None = None,
    max_bars: int | None = None,
    featured: bool | None = None,
    public: bool | None = None,
    limit: int = 20,
) -> list[Entry]:
    """Keyword search: more matching words first, then newest."""
    words = [w for w in q.lower().split() if w]
    hits = []
    for record in store.list(KIND):
        score: Song = record.data
        if difficulty is not None and human_difficulty(score) != difficulty:
            continue
        if max_bars is not None and score.bar_count > max_bars:
            continue
        if featured is not None and bool(record.meta.get("featured")) != featured:
            continue
        if public is not None and (record.meta.get("visibility") == "public") != public:
            continue
        text = " ".join(
            [score.meta.title, score.meta.prompt or "", score.meta.key, *score.meta.style_tags]
        ).lower()
        matched = sum(w in text for w in words)
        if words and not matched:
            continue
        hits.append((matched, record.created_at, record))
    hits.sort(key=lambda h: (-h[0], -h[1]))
    return [r for _, _, r in hits[:limit]]
