import threading
from dataclasses import replace

import pytest

from duet.repertoire.storage import NotFound
from duet.songwriter.audio.notes import NoteEvent
from duet.songwriter.audio.pipeline import Transcription
from duet.studio.api.codecs import new_store, store_from_env
from helpers import make_song


@pytest.fixture
def store():
    return new_store()


def test_add_get_update_delete(store):
    score = make_song(robot=[(1, 1, 1, "C5")])
    record = store.add("song", score, source="test")
    again = store.get("song", record.id)
    assert again.data == score and again.meta == {"source": "test"}
    assert store.update_meta("song", record.id, rounds=2).meta == {"source": "test", "rounds": 2}
    assert store.get("song", record.id).meta["rounds"] == 2
    with pytest.raises(NotFound):
        store.get("transcription", record.id)  # wrong kind
    store.delete("song", record.id)
    with pytest.raises(NotFound):
        store.get("song", record.id)
    with pytest.raises(NotFound):
        store.delete("song", record.id)


def test_same_id_in_two_kinds_never_collides(store):
    """A user may be called like a duet's id; neither record may overwrite the other."""
    duet = store.add("song", make_song(robot=[(1, 1, 1, "C5")]))
    store.put("lesson", duet.id, {"steps": []})
    assert store.get("song", duet.id).data.events[0].pitch == 72
    assert store.get("lesson", duet.id).data == {"steps": []}
    store.delete("lesson", duet.id)
    assert store.get("song", duet.id)


def test_records_are_copies(store):
    store.put("lesson", "l1", {"steps": [1]})
    store.get("lesson", "l1").data["steps"].append(2)
    assert store.get("lesson", "l1").data == {"steps": [1]}


def test_concurrent_updates_are_not_lost(store):
    store.put("lesson", "count", {"n": 0})

    def bump(record):
        return replace(record, data={"n": record.data["n"] + 1})

    def worker():
        for _ in range(50):
            store.update("lesson", "count", bump)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert store.get("lesson", "count").data == {"n": 200}


def test_update_creates_or_refuses(store):
    with pytest.raises(NotFound):
        store.update("lesson", "nope", lambda r: r)
    made = store.update("lesson", "new", lambda r: r, create=lambda: {"steps": []})
    assert store.get("lesson", "new").data == made.data == {"steps": []}


def test_a_failed_change_writes_nothing(store):
    store.put("lesson", "l1", {"n": 1})

    def boom(record):
        record.data["n"] = 99
        raise RuntimeError("no")

    with pytest.raises(RuntimeError):
        store.update("lesson", "l1", boom)
    assert store.get("lesson", "l1").data == {"n": 1}


def test_transcriptions_round_trip(store):
    t = Transcription([NoteEvent(0.0, 0.5, 72, 90, 0.9, "vocals")], 120.0, "C major", 1.0, "pyin")
    assert store.get("transcription", store.add("transcription", t).id).data == t


def test_sqlite_survives_reopening(tmp_path):
    path = tmp_path / "keep.db"
    record = new_store(str(path)).add("song", make_song(robot=[(1, 1, 1, "E5")]))
    assert new_store(str(path)).get("song", record.id).data.events[0].pitch == 76


def test_unknown_kind_and_env(tmp_path):
    with pytest.raises(ValueError, match="no codec"):
        new_store().add("kazoo", 1)
    assert store_from_env(None).path == ":memory:"
    assert store_from_env(str(tmp_path / "e.db")).path == str(tmp_path / "e.db")


def test_examples_added_since_join_a_kept_store(store, tmp_path):
    """The deployed server keeps its songs on a disk: examples added to the repository
    after it was first seeded still arrive, each once."""
    from duet.repertoire.songs import KIND, seed_featured

    examples = tmp_path / "examples"
    examples.mkdir()
    (examples / "a.json").write_text(make_song(robot=[(1, 1, 1, "C5")], title="A").to_json())
    seed_featured(store, examples)
    (examples / "b.json").write_text(make_song(robot=[(1, 1, 1, "D5")], title="B").to_json())
    seed_featured(store, examples)
    seed_featured(store, examples)
    assert sorted(r.data.meta.title for r in store.list(KIND)) == ["A", "B"]
