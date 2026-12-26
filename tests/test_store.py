import threading
from dataclasses import replace

import pytest

from duet.repertoire.storage import NotFound
from duet.songwriter.audio.pipeline import NoteEvent, Transcription
from duet.songwriter.midi_io import read_midi
from duet.studio.api.codecs import new_store, store_from_env
from helpers import ROOT, make_song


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
    t = Transcription([NoteEvent(0.0, 0.5, 72)], 120.0, "C major", 1.0, "SheetSage2", ["w"])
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


def test_an_example_changed_since_replaces_the_one_kept_and_one_removed_goes(store, tmp_path):
    from duet.repertoire.songs import KIND, seed_featured

    def example(name: str, pitch: str) -> None:
        song = make_song(robot=[(1, 1, 1, pitch)], title=name)
        (tmp_path / f"{name}.json").write_text(song.to_json())

    example("a", "C5")
    example("b", "D5")
    seed_featured(store, tmp_path)
    ids = {r.data.meta.title: r.id for r in store.list(KIND)}
    example("a", "E5")
    (tmp_path / "b.json").unlink()
    seed_featured(store, tmp_path)
    [song] = store.list(KIND)
    assert (song.id, song.data.events[0].pitch) == (ids["a"], 76)  # under the same link


def test_an_example_has_its_original_also_in_a_store_that_had_it_without(store, tmp_path):
    from duet.repertoire.songs import KIND, original, seed_featured

    (tmp_path / "a.json").write_text(make_song(robot=[(1, 1, 1, "C5")], title="A").to_json())
    seed_featured(store, tmp_path)
    (tmp_path / "originals").mkdir()
    (tmp_path / "originals" / "a.mid").write_bytes(b"as it came")
    seed_featured(store, tmp_path)
    [song] = store.list(KIND)
    assert original(song) == b"as it came" and song.meta["featured"]
    (tmp_path / "originals" / "a.mid").unlink()  # and none once it is no longer among them
    seed_featured(store, tmp_path)
    [song] = store.list(KIND)
    assert original(song) is None and song.meta["featured"]


@pytest.mark.parametrize(
    "name, bars",
    [("ode-to-joy", 16), ("brahms-lullaby", 17), ("fur-elise", 105), ("the-entertainer", 152)],
)
def test_the_examples_arranged_from_a_midi_file_keep_it_whole(name, bars):
    assert read_midi(ROOT / "examples" / "originals" / f"{name}.mid")[0].bar_count == bars
