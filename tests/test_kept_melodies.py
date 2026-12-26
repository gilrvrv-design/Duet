"""A song's tunes, found once and kept with it (duet.songwriter.melody.kept): on the server in its
entry, by the page in its kept song. Both go when the song does."""

import base64
import json
import sqlite3
import sys

import pytest
from fastapi.testclient import TestClient

from duet.music.song import load_song
from duet.repertoire import songs as repertoire
from duet.repertoire.storage import NotFound
from duet.songwriter.melody import kept
from duet.songwriter.melody.kept import FINDER, Tunes, notes_id
from duet.songwriter.midi_io import song_to_midi_bytes
from duet.studio.api.app import create_app
from duet.studio.api.codecs import new_store
from helpers import ROOT

sys.path.insert(0, str(ROOT / "tools"))
import melodies  # noqa: E402

EXAMPLES = sorted((ROOT / "examples").glob("*.json"))
ODE = ROOT / "examples" / "ode-to-joy.json"
ODE_MIDI = (ROOT / "examples" / "originals" / "ode-to-joy.mid").read_bytes()
PLAYERS = [[(0.0, 1.0, 60, 80), (1.0, 1.0, 62, 80)], [(0.0, 2.0, 48, 60)]]
WAYS = [
    {"split": split, "difficulty": level, "bottles": bottles}
    for split, level in (("tune", 1), ("piano", 1), ("piano", 4))
    for bottles in (True, False)
]


@pytest.fixture
def looked(monkeypatch):
    """The notes the finder was asked of, a time each."""
    asked = []

    def counting(players, time_signature, find=kept.tune_notes):
        asked.append(notes_id(players, time_signature))
        return find(players, time_signature)

    monkeypatch.setattr(kept, "tune_notes", counting)
    return asked


@pytest.fixture
def server(tmp_path):
    with TestClient(create_app(store=new_store(tmp_path / "duet.db"))) as client:
        yield client


def played(client, song_id):
    """The song's piano part, every way it is played."""
    answers = [client.post(f"/v1/songs/{song_id}/piano", json=way) for way in WAYS]
    assert all(a.status_code == 200 for a in answers)
    return [a.json()["song"] for a in answers]


def imported(client, split="line"):
    file = {"file": ("Ode.mid", ODE_MIDI)}
    answer = client.post("/v1/songs/import", files=file, data={"split": split})
    assert answer.status_code == 201
    return answer.json()["id"]


def entry(client, song_id):
    return client.app.state.ctx.store.get(repertoire.KIND, song_id)


# --- the tunes ---------------------------------------------------------------------------


def test_a_tune_is_looked_for_once(looked):
    tunes = Tunes()
    first = tunes.find(PLAYERS, (4, 4))
    assert tunes.find(PLAYERS, (4, 4)) == first
    again = Tunes.of(json.loads(json.dumps(tunes.to_dict())))
    assert again.find(PLAYERS, (4, 4)) == first
    assert len(looked) == 1


def test_a_page_s_whole_numbers_are_the_same_notes():
    """A page writes 1.0 as 1."""
    whole = [[(int(b), int(d), p, v) for b, d, p, v in notes] for notes in PLAYERS]
    assert notes_id(whole, [4, 4]) == notes_id(PLAYERS, (4, 4))


def test_notes_that_changed_have_their_tune_found_anew(looked):
    tunes = Tunes()
    tunes.find(PLAYERS, (4, 4))
    tunes.find([PLAYERS[0][:1], PLAYERS[1]], (4, 4))
    tunes.find(PLAYERS, (3, 4))
    assert len(looked) == 3


def test_a_kept_tune_is_used_whatever_finder_it_came_from(looked):
    """A new finder changes no song that has its melody."""
    ours = {notes_id(PLAYERS, (4, 4)): {"finder": "another", "notes": [[1, 0]]}}
    assert Tunes.of(ours).find(PLAYERS, (4, 4)) == [(1, 0)]
    assert looked == []


@pytest.mark.parametrize("notes", [[], [[7, 0]], [[0, 9]], [[0, 0], [0, 0]], [[0, 1], [0, 0]]])
def test_what_is_no_line_through_the_notes_is_found_anew(notes, looked):
    """Tunes come back from a page: they may be anything."""
    tunes = Tunes.of({notes_id(PLAYERS, (4, 4)): {"finder": FINDER, "notes": notes}})
    assert tunes.find(PLAYERS, (4, 4)) == Tunes().find(PLAYERS, (4, 4))


# --- the examples' ------------------------------------------------------------------------


@pytest.mark.parametrize("example", EXAMPLES, ids=lambda p: p.stem)
def test_every_example_s_melody_is_saved(example):
    """For its notes as they are now (else: tools/melodies.py --save), and nothing else."""
    _, asked = melodies.tunes_of(example)
    assert {a.key for a in asked} == melodies.saved(example).kept.keys()


def test_the_examples_are_served_with_their_saved_melodies(looked):
    with TestClient(create_app(examples_dir=ROOT / "examples")) as client:
        songs = client.get("/v1/songs", params={"limit": 100}).json()
        assert len(songs) == len(EXAMPLES)
        for song in songs:
            played(client, song["id"])
    assert looked == []


def test_a_saved_melody_is_what_is_played():
    """The tune saved, and not the one the finder would find, is the pianist's."""
    song, whole = load_song(ODE), Tunes()
    repertoire.find_tunes(song, whole.find, alone=False)
    ((key, tune),) = whole.to_dict().items()
    tune["notes"] = tune["notes"][:-1]
    from helpers import with_the_bottles

    full = with_the_bottles(song, "tune")
    cut = with_the_bottles(song, "tune", find=Tunes.of({key: tune}).find)
    human = song.part_played_by("human")
    assert len(cut.part_events(human)) == len(full.part_events(human)) - 1


def test_examples_unchanged_are_not_written_again():
    """A server started again on its store leaves them as they are."""
    store = new_store()
    repertoire.seed_featured(store, ROOT / "examples")
    before = store.list(repertoire.KIND)
    repertoire.seed_featured(store, ROOT / "examples")
    assert store.list(repertoire.KIND) == before


def test_the_comparison_names_the_bars_that_differ():
    asked = melodies.Asked(PLAYERS, (4, 4))
    assert list(melodies.differences(asked, [(0, 0), (0, 1)], [(0, 0), (0, 1)])) == []
    (line,) = melodies.differences(asked, [(0, 0), (0, 1)], [(1, 0)])
    assert line.strip() == "bar 1: saved C4 D4 | now C3"


# --- on the server ------------------------------------------------------------------------


@pytest.mark.parametrize("split", ["line", "piano", "tune"])
def test_a_song_s_melody_is_found_as_it_is_written_and_never_again(server, looked, split):
    song = imported(server, split)
    assert repertoire.MELODY in entry(server, song).meta
    found = len(looked)
    assert found == len(set(looked)) == 2  # its file's, and its pianist's
    if split == "line":  # the others have no bottles to play it with
        played(server, song)
    assert len(looked) == found


def test_a_song_stored_before_melodies_were_is_given_its_own_as_it_is_played(server, looked):
    store, song = server.app.state.ctx.store, load_song(ODE)
    old = store.add(repertoire.KIND, song, **repertoire.with_original(ODE_MIDI))
    first = played(server, old.id)
    assert len(looked) == len(set(looked)) == 2
    assert played(server, old.id) == first
    assert len(looked) == 2
    assert store.get(repertoire.KIND, old.id).meta.keys() == {"original", "melody"}


def test_a_song_removed_takes_its_melody_with_it(server, tmp_path):
    song = imported(server)
    keys = entry(server, song).meta[repertoire.MELODY].keys()
    played(server, song)

    def stored():
        with sqlite3.connect(tmp_path / "duet.db") as db:
            return " ".join(str(row) for row in db.execute("SELECT * FROM records_v2"))

    assert all(key in stored() for key in keys)
    assert server.delete(f"/v1/songs/{song}").status_code == 204
    assert not any(key in stored() for key in keys)
    assert server.post(f"/v1/songs/{song}/piano", json=WAYS[0]).status_code == 404


def test_a_song_removed_as_it_is_played_does_not_come_back(server):
    song = imported(server)
    record, tunes = entry(server, song), Tunes()
    tunes.find(PLAYERS, (4, 4))
    server.delete(f"/v1/songs/{song}")
    with pytest.raises(NotFound):
        repertoire.keep_melody(server.app.state.ctx.store, record, tunes)
    assert server.get("/v1/songs").json() == []


def test_a_fork_has_a_melody_of_its_own(server, looked):
    """The same music: found once for both, and one removed leaves the other's."""
    song = imported(server)
    looked.clear()
    fork = server.post(f"/v1/songs/{song}/fork").json()["id"]
    server.delete(f"/v1/songs/{song}")
    played(server, fork)
    assert looked == []


@pytest.mark.parametrize("change", ["repair", "variations"])
def test_a_song_made_of_another_has_the_melody_of_its_own_notes(server, looked, change):
    song = imported(server)
    body = {"instruction": "swap"} if change == "variations" else None
    made = server.post(f"/v1/songs/{song}/{change}", json=body)
    assert made.status_code == 201, made.text
    looked.clear()
    played(server, made.json()["id"])
    assert looked == []


def test_a_song_with_nothing_for_a_person_is_stored_all_the_same(server):
    song = load_song(ODE).to_dict()
    song["parts"] = {k: {**v, "performer": "bot"} for k, v in song["parts"].items()}
    song["parts"] = {k: v for k, v in song["parts"].items() if v["instrument"] == "bottles-v1"}
    song["events"] = [e for e in song["events"] if e["part"] in song["parts"]]
    song["turns"] = []
    made = server.post("/v1/songs", json=song)
    assert made.status_code == 201, made.text
    assert entry(server, made.json()["id"]).meta[repertoire.MELODY] == {}


# --- sent by a page -----------------------------------------------------------------------


def test_a_page_s_song_comes_with_its_melody_and_it_is_not_looked_for_again(server, looked):
    file = {"file": ("Ode.mid", ODE_MIDI)}
    tried = server.post("/v1/songs/try", files=file, data={"split": "line"}).json()
    assert len(looked) == len(set(looked)) == 2
    sent = {"song": tried["song"], "original": base64.b64encode(ODE_MIDI).decode()}
    for way in WAYS:
        if way["bottles"]:
            body = {**sent, **way, "melody": tried["melody"]}
            answer = server.post("/v1/songs/piano", json=body)
        else:
            asked = {"split": way["split"], "difficulty": way["difficulty"]}
            data = {**asked, "melody": json.dumps(tried["melody"])}
            answer = server.post("/v1/songs/try", files=file, data=data)
        assert answer.json()["melody"] == tried["melody"]
    assert len(looked) == 2
    assert server.get("/v1/songs").json() == []  # stored by no server


@pytest.mark.parametrize(
    "melody", ["not json", '{"a": 1}', '{"a": {"finder": "x", "notes": [[-1, 0]]}}']
)
def test_a_melody_that_is_none_is_refused(server, melody):
    file = {"file": ("Ode.mid", ODE_MIDI)}
    data = {"split": "tune", "melody": melody}
    assert server.post("/v1/songs/try", files=file, data=data).status_code == 422


def test_a_song_sent_with_no_melody_is_given_its_own(server):
    song = load_song(ODE)
    body = {"song": song.to_dict(), "split": "tune", "bottles": False}
    assert len(server.post("/v1/songs/piano", json=body).json()["melody"]) == 1
    midi = {"file": ("Ode.mid", song_to_midi_bytes(song))}
    made = server.post("/v1/songs/try", files=midi, data={"split": "tune"}).json()
    assert len(made["melody"]) == 1
