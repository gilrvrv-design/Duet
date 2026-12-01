"""The repertoire (spec §5.9): songs, their versions and forks, featured examples, search.

Plain functions over a store, so the rules can be used and tested without the API.
"""

from __future__ import annotations

from pathlib import Path

from duet.music.song import Song
from duet.orchestrator.performers import human_difficulty
from duet.repertoire.storage import Entry, Store, new_id

KIND = "song"


def add_song(store: Store, score: Song, **meta) -> Entry:
    """A new duet starts its own line (root) at version 1."""
    song_id = new_id(KIND)
    return store.put(KIND, song_id, score, root=song_id, version=1, **meta)


def add_version(store: Store, parent_id: str, score: Song, **meta) -> Entry:
    """A new version in the same line as ``parent_id`` (variations, repairs)."""
    parent = store.get(KIND, parent_id)
    return store.add(
        KIND,
        score,
        parent=parent_id,
        root=parent.meta.get("root", parent_id),
        version=parent.meta.get("version", 1) + 1,
        **meta,
    )


def versions(store: Store, song_id: str) -> list[Entry]:
    root = store.get(KIND, song_id).meta.get("root", song_id)
    line = [r for r in store.list(KIND) if r.meta.get("root") == root]
    return sorted(line, key=lambda r: r.meta.get("version", 1))


def seed_featured(store: Store, examples_dir: Path | None) -> None:
    """Add each example duet once (by title), marked as featured: a store kept from an
    earlier version gets the examples added since."""
    if examples_dir is None or not Path(examples_dir).is_dir():
        return
    featured = {r.data.meta.title for r in store.list(KIND) if r.meta.get("featured")}
    for path in sorted(Path(examples_dir).glob("*.json")):
        score = Song.model_validate_json(path.read_text(encoding="utf-8"))
        if score.meta.title not in featured:
            add_song(store, score, source="example", featured=True)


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
