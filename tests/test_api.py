import base64
import io
import json

import pytest
import soundfile
from fastapi.testclient import TestClient

from duet.music.song import examples
from duet.songwriter.midi_io import read_midi, song_to_midi_bytes
from duet.studio.api import create_app
from duet.studio.api.codecs import new_store
from duet.studio.api.rig import StripSetup
from helpers import EXAMPLE, GOOD, ROOT, ScriptedComposer, eventually, hearing, make_song, synth

EXAMPLE = (EXAMPLE).read_text()


@pytest.fixture
def client():
    return make_client(new_store())


def make_client(store, guard=None):
    app = create_app(
        composer_factory=lambda: ScriptedComposer(GOOD),
        store=store,
        guard=guard,
        examples_dir=ROOT / "examples",
    )
    return TestClient(app)


def test_health_and_reachability(client):
    assert client.get("/v1/health").json()["status"] == "ok"
    body = client.get("/v1/profiles/bottles-v1/reachability").json()
    assert len(body["min_interval_s"]) == 8
    problem = client.get("/v1/profiles/kazoo/reachability")
    assert problem.status_code == 404
    assert problem.headers["content-type"] == "application/problem+json"
    assert problem.json()["code"] == "NOT_FOUND"


def test_duet_lifecycle(client):
    created = client.post(
        "/v1/songs", content=EXAMPLE, headers={"content-type": "application/json"}
    )
    assert created.status_code == 201
    duet = created.json()
    assert duet["playable"] and duet["bars"] == 4
    assert client.get(f"/v1/songs/{duet['id']}").json()["song"] == duet["song"]
    midi = client.get(f"/v1/songs/{duet['id']}/midi")
    assert midi.headers["content-type"] == "audio/midi"
    assert len(read_midi(midi.content)[0].events) == 13
    assert client.delete(f"/v1/songs/{duet['id']}").status_code == 204
    assert client.get(f"/v1/songs/{duet['id']}").status_code == 404


def test_invalid_score(client):
    response = client.post("/v1/songs", json={"events": [{"part": "drums"}]})
    assert response.status_code == 422 and response.json()["code"] == "SONG_INVALID"


def test_import(client):
    hard = make_song(robot=[(1, 1, 0.25, "C5"), (1, 1.25, 0.25, "C6")])
    files = {"file": ("hard.mid", song_to_midi_bytes(hard), "audio/midi")}
    duet = client.post("/v1/songs/import", files=files).json()
    assert not duet["playable"] and duet["parts"]["robot"]["problems"]
    bad = client.post("/v1/songs/import", files={"file": ("x.mid", b"nope", "audio/midi")})
    assert bad.status_code == 422 and bad.json()["code"] == "MIDI_INVALID"


def test_composition(client):
    response = client.post("/v1/compositions", json={"prompt": "happy", "difficulty": 1, "bars": 2})
    assert response.status_code == 201
    body = response.json()
    assert body["playable"] and body["rounds"] == 1
    assert body["explanation"].startswith("The robot sings")
    assert client.post("/v1/compositions", json={"prompt": ""}).status_code == 422


def hum(client, pitches) -> dict:
    """An upload of a hummed tune, a note each half second, which the server's
    transcriber (SheetSage2 with a fake model) hears."""
    tune = [(p, i * 0.5, 0.45) for i, p in enumerate(pitches)]
    client.app.state.ctx.transcriber = hearing(tune)
    buffer = io.BytesIO()
    soundfile.write(buffer, synth(tune), 22050, format="WAV")
    return {"file": ("hum.wav", buffer.getvalue(), "audio/wav")}


def test_transcription_and_arrangement(client):
    files = hum(client, [60, 64, 67, 72, 67, 64, 60])

    refused = client.post("/v1/transcriptions", files=files, data={"rights_confirmed": "false"})
    assert refused.json()["code"] == "RIGHTS_NOT_CONFIRMED"

    t = client.post("/v1/transcriptions", files=files, data={"rights_confirmed": "true"}).json()
    assert t["notes"] == 7 and t["model"] == "SheetSage2"
    assert client.get(f"/v1/transcriptions/{t['id']}").json() == t
    midi = client.get(f"/v1/transcriptions/{t['id']}/midi")
    assert midi.status_code == 200 and midi.content.startswith(b"MThd")

    duet = client.post(f"/v1/transcriptions/{t['id']}/arrangements").json()
    assert duet["playable"] and duet["coverage_after"] == 1.0
    assert duet["song"]["meta"]["title"] == "hum"

    junk = {"file": ("junk.mp3", b"not audio", "audio/mpeg")}
    bad = client.post("/v1/transcriptions", files=junk, data={"rights_confirmed": "true"})
    assert bad.status_code == 422 and bad.json()["code"] == "AUDIO_INVALID"


def test_a_recording_arranges_as_its_midi_file_does(client):
    """Audio to MIDI, then MIDI to a duet: a transcription's arrangement is the duet its
    MIDI file makes when it is imported with split=line, and says the same about it."""
    data = {"rights_confirmed": "true"}
    t = client.post(
        "/v1/transcriptions", files=hum(client, [55, 59, 62, 66, 62, 59, 55]), data=data
    )
    tid = t.json()["id"]
    heard = client.post(f"/v1/transcriptions/{tid}/arrangements").json()
    midi = {"file": ("hum.mid", client.get(f"/v1/transcriptions/{tid}/midi").content)}
    imported = client.post("/v1/songs/import", files=midi, data={"split": "line"}).json()
    assert imported["song"] == heard["song"]
    said = ("transpose", "coverage_before", "coverage_after", "chords", "retuning",
            "warnings", "playable")  # fmt: skip
    assert {k: imported[k] for k in said} == {k: heard[k] for k in said}
    # G B D F# down a tone: on the bottles' pitch classes
    assert heard["warnings"] == ["moved -2 semitones to fit the bottles"]


def test_a_silent_recording_has_nothing_to_arrange(client):
    client.app.state.ctx.transcriber = hearing([])
    silence = io.BytesIO()
    soundfile.write(silence, synth([(60, 0, 0.01)]) * 0, 22050, format="WAV")
    files = {"file": ("quiet.wav", silence.getvalue(), "audio/wav")}
    t = client.post("/v1/transcriptions", files=files, data={"rights_confirmed": "true"}).json()
    assert t["notes"] == 0
    for made in ("arrangements", "lessons"):
        refused = client.post(f"/v1/transcriptions/{t['id']}/{made}")
        assert refused.status_code == 422 and refused.json()["code"] == "SONG_UNPLAYABLE"


def wait_for(client, job_id, timeout=30):
    def finished():
        job = client.get(f"/v1/jobs/{job_id}").json()
        return job if job["state"] in ("succeeded", "failed") else None

    job = eventually(finished, timeout, every_s=0.02)
    assert job is not None, "job did not finish"
    return job


def test_background_composition_with_stream(client):
    accepted = client.post(
        "/v1/compositions?background=true", json={"prompt": "happy", "difficulty": 1, "bars": 2}
    )
    assert accepted.status_code == 202
    job = accepted.json()
    assert job["links"]["stream"] == f"/v1/jobs/{job['id']}/stream"
    with client.websocket_connect(job["links"]["stream"]) as ws:
        messages = []
        while True:
            message = ws.receive_json()
            messages.append(message)
            if "job" in message:
                break
    stages = [m["event"]["stage"] for m in messages if "event" in m]
    assert stages[:2] == ["queued", "started"] and stages[-1] == "done"
    assert "drafting" in stages and "checking" in stages and "ready" in stages
    assert [m["event"]["seq"] for m in messages if "event" in m] == list(range(len(stages)))
    final = messages[-1]["job"]
    assert final["state"] == "succeeded" and final["progress"] == 1.0
    song_id = final["result"]["id"]
    assert client.get(f"/v1/songs/{song_id}").json()["playable"]


def test_background_transcription_and_failure(client):
    files = hum(client, [72, 76])
    data = {"rights_confirmed": "true"}
    job = client.post("/v1/transcriptions?background=true", files=files, data=data).json()
    done = wait_for(client, job["id"])
    assert done["state"] == "succeeded" and done["result"]["notes"] == 2

    junk = {"file": ("junk.mp3", b"not audio", "audio/mpeg")}
    job = client.post("/v1/transcriptions?background=true", files=junk, data=data).json()
    failed = wait_for(client, job["id"])
    assert failed["state"] == "failed" and failed["error"]["code"] == "AUDIO_INVALID"


def test_unknown_job(client):
    assert client.get("/v1/jobs/job_missing").status_code == 404
    with client.websocket_connect("/v1/jobs/job_missing/stream") as ws:
        assert ws.receive_json()["error"]["code"] == "NOT_FOUND"


def take_for(score_dict, results_ok=True, user=None):
    """Play every pianist note on time (or a wrong key each time)."""
    from duet.music.song import load_song
    from duet.music.timing import timed_events

    score = load_song(score_dict)
    played = [
        {
            "t_us": round(t.start_s * 1e6) + 500_000,
            "pitch": t.event.pitch if results_ok else t.event.pitch + 1,
        }
        for t in timed_events(score, "pianist")
    ]
    return {"played": played, **({"user": user} if user else {})}


def test_learning_endpoints(client):
    duet = client.post(
        "/v1/songs", content=EXAMPLE, headers={"content-type": "application/json"}
    ).json()
    assert client.get("/v1/users/ana/skills").json()["level"] == 1
    for _ in range(2):
        body = {"song_id": duet["id"], **take_for(duet["song"])}
        result = client.post("/v1/users/ana/performances", json=body).json()
    assert result["accuracy"] == 1.0 and result["feedback"].startswith("The pianist played 4 of 4")
    skills = client.get("/v1/users/ana/skills").json()
    assert skills["performances"] == 2 and skills["skills"]["steps"]["known"]
    assert skills["next"]["difficulty"] == 2
    composed = client.post("/v1/users/ana/compositions", json={"prompt": "happy", "bars": 2})
    assert composed.status_code == 201


def test_lessons_from_a_transcription(client):
    files = hum(client, [60, 64, 67, 72, 67, 64, 60, 62])
    t = client.post("/v1/transcriptions", files=files, data={"rights_confirmed": "true"}).json()
    lesson = client.post(
        f"/v1/transcriptions/{t['id']}/lessons", json={"target_level": 2, "user": "ben"}
    ).json()
    assert [s["title"] for s in lesson["steps"]] == [
        "Level 1 slowly",
        "Level 1 at full speed",
    ]  # a tune alone has no harder left hand
    assert lesson["current_step"] == 0
    slow, full = (
        client.post(f"/v1/songs/{s['song_id']}/piano", json={"split": "tune"}).json()["tempo_bpm"]
        for s in lesson["steps"]
    )
    assert slow == pytest.approx(0.7 * full, abs=0.1)  # for the piano alone too
    step = client.get(f"/v1/songs/{lesson['steps'][0]['song_id']}").json()
    bad = client.post(
        f"/v1/lessons/{lesson['id']}/steps/0/attempts", json=take_for(step["song"], False)
    ).json()
    assert not bad["passed"] and bad["lesson"]["current_step"] == 0
    good = client.post(
        f"/v1/lessons/{lesson['id']}/steps/0/attempts", json=take_for(step["song"])
    ).json()
    assert good["passed"] and good["lesson"]["current_step"] == 1
    assert good["performances"] == 2  # the lesson's user learned from both attempts
    assert (
        client.post(f"/v1/lessons/{lesson['id']}/steps/9/attempts", json={"played": []}).status_code
        == 404
    )


def test_repertoire_featured_search_versions_and_forks(client):
    featured = client.get("/v1/songs?featured=true").json()
    titles = {d["title"] for d in featured}
    assert titles == {score.meta.title for score in examples(ROOT / "examples")}
    original = next(d for d in featured if d["title"] == "Rain on the Bottles")
    assert original["version"] == 1 and original["root"] == original["id"]

    easier = client.post(f"/v1/songs/{original['id']}/variations", json={"instruction": "slower"})
    assert easier.status_code == 201
    v2 = easier.json()
    assert (
        v2["version"] == 2
        and v2["parent"] == original["id"]
        and v2["change"].startswith("tempo 84")
    )
    v3 = client.post(f"/v1/songs/{v2['id']}/variations", json={"instruction": "swap"}).json()
    line = client.get(f"/v1/songs/{v3['id']}/versions").json()
    assert [d["version"] for d in line] == [1, 2, 3]
    assert [d["instruction"] for d in line[1:]] == ["slower", "swap"]

    fork = client.post(f"/v1/songs/{v2['id']}/fork").json()
    assert fork["version"] == 1 and fork["forked_from"] == v2["id"] and fork["root"] == fork["id"]

    assert [d["title"] for d in client.get("/v1/songs?q=rain").json()][:1] == [
        "Rain on the Bottles"
    ]
    assert client.get("/v1/songs?q=nothing-matches-this").json() == []
    assert all(d["difficulty"] == 1 for d in client.get("/v1/songs?difficulty=1").json())


def test_variation_through_the_composer_and_errors(client):
    duet = client.get("/v1/songs?featured=true").json()[0]
    # The scripted composer answers with GOOD, so a free-form edit gives that duet back.
    edited = client.post(f"/v1/songs/{duet['id']}/variations", json={"instruction": "add a bridge"})
    assert edited.status_code == 201 and edited.json()["version"] == 2
    job = client.post(
        f"/v1/songs/{duet['id']}/variations?background=true", json={"instruction": "easier"}
    ).json()
    assert wait_for(client, job["id"])["state"] == "succeeded"
    assert (
        client.post("/v1/songs/missing/variations", json={"instruction": "slower"}).status_code
        == 404
    )


def test_publishing_and_copyright(tmp_path):
    from duet.songwriter.copyright import CopyrightGuard

    protected = tmp_path / "p.yaml"
    notes = ["E5", "G5", "E5", "D5", "C5", "E5", "F5", "G5", "C6"]  # the example's robot tune
    protected.write_text(json.dumps({"melodies": [{"title": "Invented Hit", "notes": notes}]}))
    client = make_client(new_store(), guard=CopyrightGuard.load(protected))

    featured = client.get("/v1/songs?featured=true").json()
    duet = next(d for d in featured if d["title"] == "Rain on the Bottles")
    assert client.get(f"/v1/songs/{duet['id']}").json()["copyright"] == "protected"
    blocked = client.post(f"/v1/songs/{duet['id']}/publish", json={})
    assert blocked.status_code == 422 and blocked.json()["code"] == "COPYRIGHT_MATCH"
    ok = client.post(f"/v1/songs/{duet['id']}/publish", json={"own_work": True}).json()
    assert ok["visibility"] == "public"
    assert [d["id"] for d in client.get("/v1/songs?public=true").json()] == [duet["id"]]

    t = client.post(
        "/v1/transcriptions",
        files=hum(client, [60, 67, 64, 71, 62]),
        data={"rights_confirmed": "true"},
    ).json()
    arranged = client.post(f"/v1/transcriptions/{t['id']}/arrangements").json()
    assert (
        client.post(f"/v1/songs/{arranged['id']}/publish").json()["code"] == "RIGHTS_NOT_CONFIRMED"
    )


class FailingComposer:
    def __init__(self, error):
        self.error = error

    def write(self, system, messages):
        raise self.error


@pytest.mark.parametrize(
    ("error", "code"),
    [
        ("api", "LLM_ERROR"),
        ("refused", "LLM_ERROR"),
        ("bad drafts", "COMPOSITION_FAILED"),
    ],
)
def test_composer_failures_are_problems_not_crashes(error, code):
    from duet.songwriter.compose.composer import ComposerError, ComposerRefused

    if error == "bad drafts":
        factory = lambda: ScriptedComposer(*["not json"] * 10)  # noqa: E731
    else:
        exc = ComposerRefused("no") if error == "refused" else ComposerError("API down")
        factory = lambda: FailingComposer(exc)  # noqa: E731
    client = TestClient(create_app(composer_factory=factory, store=new_store()))
    answer = client.post("/v1/compositions", json={"prompt": "x", "bars": 2})
    assert answer.status_code == 502 and answer.json()["code"] == code


def test_every_error_code_has_a_status():
    from duet.studio.api.errors import STATUS, Problem

    assert all(400 <= status < 600 for status in STATUS.values())
    with pytest.raises(ValueError, match="unknown error code"):
        Problem("TYPO", "x")


def test_inputs_are_bounded(client):
    assert client.get("/v1/users/bad%20id/skills").status_code == 422
    assert client.get("/v1/songs?limit=1000").status_code == 422
    duet = client.get("/v1/songs?featured=true").json()[0]
    too_many = {"song_id": duet["id"], "played": [{"t_us": 0, "pitch": 60}] * 20_001}
    assert client.post("/v1/users/u1/performances", json=too_many).status_code == 422
    negative = {"song_id": duet["id"], "played": [{"t_us": -5, "pitch": 60}]}
    assert client.post("/v1/users/u1/performances", json=negative).status_code == 422


def test_a_user_named_like_a_duet_cannot_overwrite_it(client):
    duet = client.get("/v1/songs?featured=true").json()[0]
    take = {"song_id": duet["id"], "played": [{"t_us": 0, "pitch": 60}]}
    assert client.post(f"/v1/users/{duet['id']}/performances", json=take).status_code == 201
    assert client.get(f"/v1/songs/{duet['id']}").json()["song"]["meta"]["title"]


def test_a_line_up_nobody_can_play_is_refused_before_it_is_stored(client):
    score = json.loads(EXAMPLE)
    score["parts"]["pianist"] = {"instrument": "bottles-v1", "performer": "human"}
    refused = client.post("/v1/songs", json=score)
    assert refused.status_code == 422 and refused.json()["code"] == "LINE_UP_INVALID"
    assert "Bottle xylophone cannot be played by a human" in refused.json()["detail"]
    before = len(client.get("/v1/songs").json())
    score["parts"]["pianist"] = {"instrument": "kazoo", "performer": "human"}
    assert client.post("/v1/songs", json=score).json()["code"] == "LINE_UP_INVALID"
    assert len(client.get("/v1/songs").json()) == before


RIG = {"profile": "bottles-v1", "channels": {"carriage_striker": 0, "led_strip": 1}}


def test_a_song_becomes_a_plan_for_the_rig(client):
    featured = client.get("/v1/songs", params={"q": "Rain on the Bottles"}).json()[0]
    reply = client.post(f"/v1/songs/{featured['id']}/plan", json=RIG)
    assert reply.status_code == 200 and reply.headers["content-type"].startswith("text/plain")
    lines = [json.loads(line) for line in reply.text.splitlines()]
    assert lines[0] == {"title": "Rain on the Bottles"}  # a plan file (docs/device-api.md)
    assert {line["type"] for line in lines[1:]} <= {"move_at", "strike_at", "led_frame_at"}
    assert {line["ch"] for line in lines[1:]} == {0, 1}  # the rig's channels

    for rig, says in [
        ({"profile": "kazoo", "channels": {}}, "no carriage instrument 'kazoo'"),
        ({"profile": "bottles-v1", "channels": {}}, "led_strip"),  # no strip on that rig
    ]:
        problem = client.post(f"/v1/songs/{featured['id']}/plan", json=rig)
        assert problem.status_code == 422 and problem.json()["code"] == "PLAN_INVALID"
        assert says in problem.json()["detail"]


def test_a_song_sent_becomes_the_plan_duet_plan_writes(tmp_path):
    """POST /v1/songs/plan (the Play page's "Save plan file"): a song not stored, planned
    as the CLI plans it, even on a server that keeps nothing."""
    from duet.studio.cli import main

    client = TestClient(create_app(store=new_store(), read_only=True))
    stored = client.get("/v1/songs").json()
    song = ROOT / "examples" / "rain-on-the-bottles.json"
    assert main(["plan", str(song), "-o", str(tmp_path / "rain.plan")]) == 0
    written = (tmp_path / "rain.plan").read_text(encoding="utf-8")
    body = {"song": json.loads(song.read_text(encoding="utf-8"))}
    # the virtual xylophone's too: a real board loads the file
    for sent in (body, *({**body, "profile": p} for p in ("bottles-v1", "bottles-virtual"))):
        reply = client.post("/v1/songs/plan", json=sent)
        assert reply.status_code == 200 and reply.headers["content-type"].startswith("text/plain")
        assert reply.text == written
    problem = client.post("/v1/songs/plan", json={**body, "profile": "kazoo"})
    assert problem.status_code == 422 and problem.json()["code"] == "PLAN_INVALID"
    assert client.get("/v1/songs").json() == stored  # stored nowhere


def test_a_plan_for_the_piano_board_is_stored_by_it(piano_device):
    """A plan file made for the piano's own board (by name, or as its /api/info describes
    it) is the one it takes: its strip's channel, its LEDs. One made for the rig is
    refused, saying why."""
    client = TestClient(create_app(store=new_store(), read_only=True))
    lullaby = ROOT / "tests" / "data" / "songs" / "brahms-lullaby.json"
    song = {"song": json.loads(lullaby.read_text("utf-8"))}
    info = piano_device.api("GET", "/api/info")[1]
    strip = next(c for c in info["channels"] if c["kind"] == "led_strip")
    described = {
        "channels": {c["kind"]: c["ch"] for c in info["channels"]},
        "strip": {k: strip[k] for k in StripSetup.model_fields},
    }
    for board in ("piano", described):
        plan = client.post("/v1/songs/plan", json={**song, "board": board})
        assert plan.status_code == 200, plan.text
        frames = [json.loads(line) for line in plan.text.splitlines()[1:]]
        assert {f["ch"] for f in frames} == {0}  # its strip's channel
        assert max(f["first"] + f["count"] for f in frames) <= 60  # its 60 LEDs
        assert piano_device.api("PUT", "/api/setlist/0", plan.text) == (200, {"ok": True})
    for_the_rig = client.post("/v1/songs/plan", json=song).text
    status, refused = piano_device.api("PUT", "/api/setlist/1", for_the_rig)
    assert status == 400 and refused["error"].startswith("bad plan line 2: no ")
    bad_strip = {**described, "strip": {**described["strip"], "leds_per_m": 0.5}}
    problem = client.post("/v1/songs/plan", json={**song, "board": bad_strip})
    assert problem.status_code == 422 and problem.json()["code"] == "PLAN_INVALID"


def test_a_rigs_page_may_call_the_server_and_other_sites_may_not(client):
    for origin, allowed in [
        ("http://duet-rig-1.local", True),
        ("http://192.168.4.1", True),  # the setup network
        ("http://127.0.0.1:8080", True),
        ("https://example.com", False),
        ("http://192.168.1.2.example.com", False),
    ]:
        preflight = client.options(
            "/v1/songs",
            headers={"Origin": origin, "Access-Control-Request-Method": "POST"},
        )
        assert (preflight.headers.get("access-control-allow-origin") == origin) is allowed


def test_an_unexpected_error_is_still_a_problem(monkeypatch):
    """A bug answers as a problem (INTERNAL), like every other error."""
    from duet.studio.api.routes import system

    def broken():
        raise RuntimeError("a bug")

    app = create_app(store=new_store())
    monkeypatch.setattr(system, "reachability", lambda _profile: broken())
    reply = TestClient(app, raise_server_exceptions=False).get(
        "/v1/profiles/bottles-v1/reachability"
    )
    assert reply.status_code == 500
    assert reply.headers["content-type"] == "application/problem+json"
    assert reply.json()["code"] == "INTERNAL"


def test_a_performance_record_is_graded(client):
    record = {
        "schema": "duet-record/2", "title": "Rain", "mode": "wait", "sent": 9,
        "waited_us": 2_000_000, "final_rate": 1.0, "beat_us": 500_000,
        "expected": [{"t_us": 0, "pitch": 60, "bar": 1}, {"t_us": 500_000, "pitch": 62, "bar": 1}],
        "played": [{"t_us": 5_000, "pitch": 60, "velocity": 80}],
    }  # fmt: skip
    graded = client.post("/v1/performances", json=record).json()
    assert graded["results"] == ["hit", "missed"] and graded["accuracy"] == 0.5
    assert graded["summary"].startswith("waited 2.0 s for the pianist")
    refused = client.post("/v1/performances", json={**record, "schema": "duetscore/2"})
    assert refused.status_code == 422 and refused.json()["code"] == "RECORD_INVALID"


WRITES = [  # every route that stores what it is sent: (method, path, body)
    ("POST", "/v1/songs", {"json": json.loads(EXAMPLE)}),
    ("POST", "/v1/songs/import", {"files": {"file": ("a.mid", b"MThd", "audio/midi")}}),
    ("POST", "/v1/compositions", {"json": {"prompt": "happy", "bars": 2}}),
    ("POST", "/v1/users/ben/compositions", {"json": {"prompt": "happy", "bars": 2}}),
    ("POST", "/v1/songs/{id}/variations", {"json": {"instruction": "slower"}}),
    ("POST", "/v1/songs/{id}/publish", {"json": {"own_work": True}}),
    ("POST", "/v1/songs/{id}/fork", {}),
    ("DELETE", "/v1/songs/{id}", {}),
    ("POST", "/v1/transcriptions/t1/arrangements", {"json": {"difficulty": 2}}),
    ("POST", "/v1/transcriptions/t1/lessons", {"json": {"target_level": 2}}),
    ("POST", "/v1/lessons/l1/steps/0/attempts", {"json": {"played": []}}),
    ("POST", "/v1/users/ben/performances", {"json": {"song_id": "s1", "played": []}}),
    (
        "POST",
        "/v1/transcriptions",
        {
            "files": {"file": ("a.wav", b"RIFF", "audio/wav")},
            "data": {"rights_confirmed": "true"},
        },
    ),
]


def test_a_read_only_server_refuses_every_write_and_still_plays_its_songs(monkeypatch):
    def unread(file):
        raise AssertionError("a refused upload was read")

    monkeypatch.setattr("duet.studio.api.routes.songs.read_upload", unread)
    monkeypatch.setattr("duet.studio.api.routes.transcriptions.read_upload", unread)
    app = create_app(
        composer_factory=lambda: ScriptedComposer(GOOD),
        store=new_store(),
        examples_dir=ROOT / "examples",
        read_only=True,
    )
    client = TestClient(app)
    songs = client.get("/v1/songs").json()
    song_id = songs[0]["id"]
    for method, path, body in WRITES:
        answer = client.request(method, path.format(id=song_id), **body)
        assert answer.status_code == 403, path
        assert answer.json()["code"] == "READ_ONLY", path
        assert answer.json()["detail"] == "this site is read-only: it keeps nothing sent to it"
    assert client.get("/v1/songs").json() == songs  # nothing was added, changed or deleted
    assert client.get(f"/v1/songs/{song_id}").status_code == 200
    assert client.get(f"/v1/songs/{song_id}/versions").status_code == 200
    assert client.get(f"/v1/songs/{song_id}/midi").content.startswith(b"MThd")
    assert client.post(f"/v1/songs/{song_id}/plan", json=RIG).status_code == 200
    practice = client.post("/v1/live", json={"song_id": song_id, "mode": "play"})
    assert practice.json()["code"] == "NOT_FOUND"  # not refused: this server has no rig


def test_the_server_is_read_only_only_when_it_is_started_so(monkeypatch):
    def read_only() -> bool:
        return create_app(store=new_store()).state.ctx.read_only

    monkeypatch.delenv("DUET_READ_ONLY", raising=False)
    assert not read_only()
    monkeypatch.setenv("DUET_READ_ONLY", "1")
    assert read_only()


# Trying a MIDI file (POST /v1/songs/try): what a practice would need, nothing stored -----


def midi_file(score, name="tried.mid") -> dict:
    return {"file": (name, song_to_midi_bytes(score), "audio/midi")}


@pytest.mark.parametrize("read_only", [False, True])
def test_a_midi_file_is_tried_for_the_rig_and_not_stored(read_only):
    from duet.music.song import load_song

    client = TestClient(
        create_app(store=new_store(), examples_dir=ROOT / "examples", read_only=read_only)
    )
    stored = client.get("/v1/songs?limit=100").json()
    sunrise = load_song(ROOT / "examples" / "sunrise.json")
    tried = client.post("/v1/songs/try", files=midi_file(sunrise, "Sunrise again.mid"))
    assert tried.status_code == 200, tried.text
    view = tried.json()
    assert view["title"] == view["song"]["meta"]["title"] == "Sunrise again"
    assert (view["bars"], view["tempo_bpm"], view["pianist_range"]) == (14, 100.0, ["C4", "A4"])
    assert len(view["song"]["events"]) == len(sunrise.events)  # the duet, as made: unrepaired
    report = view["report"]
    assert (report["shifted"], report["dropped"], report["folded"], report["tempo"]) == (
        0,
        0,
        0,
        None,
    )
    assert report["changes"] == []  # the bottles reach every note of it as written
    assert client.get("/v1/songs?limit=100").json() == stored  # nothing was stored


def test_a_midi_file_tried_in_the_background_is_a_job_kept_by_nobody():
    """The same answer, or the same problem, found later at the job; nothing stored."""
    from duet.music.song import load_song

    store = new_store()
    client = TestClient(create_app(store=store, read_only=True))

    def ended(files):
        job = client.post("/v1/songs/try?background=true", files=files)
        assert job.status_code == 202, job.text
        client.app.state.ctx.jobs.wait(job.json()["id"])
        return client.get(job.json()["links"]["self"]).json()

    file = midi_file(load_song(ROOT / "examples" / "sunrise.json"))
    assert ended(file)["result"] == client.post("/v1/songs/try", files=file).json()
    junk = {"file": ("x.mid", b"not a song at all", "audio/midi")}
    assert ended(junk)["error"]["code"] == "MIDI_INVALID"
    assert store.list("job") == []


def test_a_midi_file_can_be_arranged_instead_of_split_as_written():
    """split=line (songwriter.arrange_midi): the tune to the piano, over a light left
    hand, and a second voice for the bottles; any other split is refused."""
    from duet.music.pitch import name_to_midi
    from duet.music.song import load_song

    client = TestClient(create_app(store=new_store()))
    song = load_song(ROOT / "examples" / "sunrise.json")
    view = client.post("/v1/songs/try", files=midi_file(song), data={"split": "line"}).json()
    parts = view["song"]["parts"]
    assert parts["pianist"]["role"] == "melody" and parts["robot"]["role"] == "accompaniment"
    tune = {(e.bar, e.beat, e.pitch) for e in song.part_events("robot")}  # Sunrise's tune
    piano = {(e["bar"], e["beat"], name_to_midi(e["pitch"])) for e in view["song"]["events"]
             if e["part"] == "pianist"}  # fmt: skip
    assert len(tune & piano) >= 0.8 * len(tune)
    sunrise = midi_file(song)
    assert client.post("/v1/songs/try", files=sunrise, data={"split": "x"}).status_code == 422


def but_its_melody(answer):
    """A song as answered, without its tunes: a stored one has those of every way to play it,
    one sent with none those of the way asked (tests/test_kept_melodies.py)."""
    return {k: v for k, v in answer.json().items() if k != "melody"}


def test_a_song_sent_is_played_on_the_piano_as_a_stored_one_is():
    from duet.music.song import load_song

    client = TestClient(create_app(store=new_store()))
    sunrise = load_song(ROOT / "examples" / "sunrise.json")
    stored = client.post("/v1/songs", json=sunrise.to_dict()).json()
    way = {"split": "piano", "difficulty": 2}
    sent = client.post("/v1/songs/piano", json={"song": sunrise.to_dict(), **way})
    assert sent.status_code == 200, sent.text
    assert list(sent.json()["song"]["parts"]) == ["pianist"]
    made = client.post(f"/v1/songs/{stored['id']}/piano", json=way)
    assert but_its_melody(sent) == but_its_melody(made)


def test_a_duet_is_played_with_its_piano_part_made_at_a_level():
    """bottles=true (orchestrator.for_piano.with_the_bottles): the duet's bottles as
    written, its pianist its own part's tune alone or over a left hand at the level; a
    song sent is made alike."""
    from duet.music.song import load_song

    client = TestClient(create_app(store=new_store()))
    duet = load_song(ROOT / "examples" / "the-entertainer.json")
    stored = client.post("/v1/songs", json=duet.to_dict()).json()
    robot = [e for e in duet.to_dict()["events"] if e["part"] == "robot"]
    sizes = []
    for way in ({"split": "tune"}, {"split": "piano", "difficulty": 1},
                {"split": "piano", "difficulty": 4}):  # fmt: skip
        made = client.post(f"/v1/songs/{stored['id']}/piano", json={**way, "bottles": True})
        assert made.status_code == 200, made.text
        song = made.json()["song"]
        assert [e for e in song["events"] if e["part"] == "robot"] == robot
        hand = song["parts"]["pianist"]["hand"]
        assert hand == ("right" if way["split"] == "tune" else "both")
        sizes.append(sum(e["part"] == "pianist" for e in song["events"]))
        sent = client.post("/v1/songs/piano", json={"song": duet.to_dict(), **way, "bottles": True})
        assert but_its_melody(sent) == but_its_melody(made)
    assert sizes == sorted(sizes) and len(set(sizes)) == 3  # more left hand at each level


def test_a_duet_sent_with_its_original_has_its_left_hand_from_it():
    """``original``, the MIDI file a duet was arranged from, as a stored song's is kept."""
    client = TestClient(create_app(store=new_store()))
    midi = (ROOT / "examples" / "originals" / "the-entertainer.mid").read_bytes()
    song = json.loads((ROOT / "examples" / "the-entertainer.json").read_text())
    way = {"song": song, "split": "piano", "difficulty": 4, "bottles": True}
    alone = client.post("/v1/songs/piano", json=way).json()["song"]["events"]
    original = base64.b64encode(midi).decode()
    under = client.post("/v1/songs/piano", json={**way, "original": original})
    assert under.status_code == 200, under.text
    assert len(under.json()["song"]["events"]) > len(alone)
    junk = base64.b64encode(b"not a song at all").decode()
    refused = client.post("/v1/songs/piano", json={**way, "original": junk})
    assert refused.status_code == 422, refused.text
    assert refused.json()["code"] == "MIDI_INVALID"


@pytest.mark.parametrize("bottles", [False, True], ids=["alone", "with-bottles"])
@pytest.mark.parametrize("instrument", ["kazoo", "bottles-v1"])
def test_a_song_sent_for_the_piano_whose_pianist_has_no_piano_is_refused(instrument, bottles):
    """A pianist's part on an instrument there is none of, or one no person plays, is
    LINE_UP_INVALID, as it is when stored, not an error of the site."""
    client = TestClient(create_app(store=new_store()), raise_server_exceptions=False)
    song = json.loads((ROOT / "examples" / "the-entertainer.json").read_text())
    song["parts"]["pianist"] = {"instrument": instrument, "performer": "human"}
    way = {"split": "piano", "difficulty": 1, "bottles": bottles}
    refused = client.post("/v1/songs/piano", json={"song": song, **way})
    assert refused.status_code == 422, refused.text
    assert refused.json()["code"] == "LINE_UP_INVALID"


def test_a_duet_sent_for_the_piano_is_refused_whole_before_it_is_read():
    """An ``original`` over the MIDI files' limit is FILE_TOO_LARGE, unread; a duet whose
    piano part has no notes is SONG_UNPLAYABLE, not an error of the site."""
    from duet.studio.api.limits import MIDI_BYTES

    client = TestClient(create_app(store=new_store()))
    song = json.loads((ROOT / "examples" / "the-entertainer.json").read_text())
    way = {"split": "piano", "difficulty": 1, "bottles": True}
    huge = base64.b64encode(b"\0" * (MIDI_BYTES + 1)).decode()
    refused = client.post("/v1/songs/piano", json={"song": song, **way, "original": huge})
    assert refused.status_code == 413, refused.text
    assert refused.json()["code"] == "FILE_TOO_LARGE"
    silent = {**song, "events": [e for e in song["events"] if e["part"] != "pianist"]}
    refused = client.post("/v1/songs/piano", json={"song": silent, **way})
    assert refused.status_code == 422, refused.text
    assert refused.json()["code"] == "SONG_UNPLAYABLE"
    silent = {**song, "events": [e for e in song["events"] if e["part"] == "pianist"]}
    alone = client.post("/v1/songs/piano", json={"song": silent, **way, "bottles": False})
    assert alone.status_code == 200, alone.text  # its bots' parts are not played


def test_a_midi_file_can_be_made_a_song_for_the_piano_only():
    """split=piano (orchestrator.for_piano): one part, the person's, the
    tune over a left hand at the level; nothing for the bottles to repair, and a plan file
    of light cues for either board."""
    from duet.music.pitch import HEARD_RANGE, name_to_midi
    from duet.music.song import load_song

    client = TestClient(create_app(store=new_store()))
    sunrise = midi_file(load_song(ROOT / "examples" / "sunrise.json"))
    tried = client.post("/v1/songs/try", files=sunrise, data={"split": "piano", "difficulty": 2})
    assert tried.status_code == 200, tried.text
    view = tried.json()
    assert list(view["song"]["parts"]) == ["pianist"]
    assert view["pianist_range"] == ["C4", "C6"]  # the left hand in the octave under the tune
    assert HEARD_RANGE[0] <= name_to_midi("C4") and name_to_midi("C6") <= HEARD_RANGE[1]
    report = view["report"]
    assert (report["shifted"], report["dropped"], report["folded"], report["tempo"]) == (
        0, 0, 0, None)  # fmt: skip
    assert report["changes"] == report["warnings"] == []
    for board in ("rig", "piano"):
        plan = client.post("/v1/songs/plan", json={"song": view["song"], "board": board})
        assert plan.status_code == 200, plan.text
        commands = [json.loads(line) for line in plan.text.splitlines()[1:]]
        assert {c["type"] for c in commands} == {"led_frame_at"}  # light cues only
    stored = client.post("/v1/songs/import", files=sunrise, data={"split": "piano"})
    assert stored.status_code == 201, stored.text
    assert list(stored.json()["song"]["parts"]) == ["pianist"]


def test_a_midi_file_s_tune_alone_is_tried_for_the_piano():
    """split=tune: the person's part alone, the tune in the right hand, no left hand."""
    from duet.music.song import load_song

    client = TestClient(create_app(store=new_store()))
    sunrise = midi_file(load_song(ROOT / "examples" / "sunrise.json"))
    tried = client.post("/v1/songs/try", files=sunrise, data={"split": "tune"})
    assert tried.status_code == 200, tried.text
    parts = tried.json()["song"]["parts"]
    assert list(parts) == ["pianist"] and parts["pianist"]["hand"] == "right"


def test_a_stored_song_is_made_for_the_piano_from_its_melody_part():
    """POST /v1/songs/{id}/piano: the tune is the part whose role is melody (Mary's is the
    pianist's), answered as POST /v1/songs/try answers, and nothing stored."""
    from duet.music.pitch import name_to_midi
    from duet.music.song import load_song

    client = TestClient(create_app(store=new_store()))
    mary = load_song(ROOT / "tests" / "data" / "songs" / "mary-had-a-little-lamb.json")
    song_id = client.post("/v1/songs", json=mary.to_dict()).json()["id"]
    before = client.get("/v1/songs?limit=100").json()
    melody = [e.pitch for e in mary.part_events("pianist")]
    tune = client.post(f"/v1/songs/{song_id}/piano", json={"split": "tune"})
    assert tune.status_code == 200, tune.text
    view = tune.json()
    assert view["title"] == mary.meta.title and list(view["song"]["parts"]) == ["pianist"]
    played = [name_to_midi(e["pitch"]) for e in view["song"]["events"]]
    assert {p - m for p, m in zip(played, melody, strict=True)} <= {-12, 0, 12}
    assert len({p - m for p, m in zip(played, melody, strict=True)}) == 1
    both = client.post(f"/v1/songs/{song_id}/piano", json={"split": "piano", "difficulty": 4})
    assert both.status_code == 200, both.text
    assert len(both.json()["song"]["events"]) > len(melody)  # a left hand too
    assert client.get("/v1/songs?limit=100").json() == before
    assert client.post(f"/v1/songs/{song_id}/piano", json={"split": "x"}).status_code == 422
    assert client.post("/v1/songs/nope/piano", json={}).status_code == 404


def test_a_stored_song_is_made_for_the_piano_from_the_file_it_came_from():
    """An imported file is kept with its duet, and with a fork of it: the piano
    alone is made from it, as POST /v1/songs/try makes it. A variation is other music: from
    itself. The file is not in what the API answers about the song."""
    from duet.music.song import load_song

    client = TestClient(create_app(store=new_store()))
    file = midi_file(load_song(ROOT / "tests" / "data" / "songs" / "the-entertainer.json"))
    imported = client.post("/v1/songs/import", files=file, data={"split": "line"}).json()
    assert "original" not in imported
    of_file = client.post("/v1/songs/try", files=file, data={"split": "tune"}).json()["song"]
    assert [e["part"] for e in of_file["events"]]
    fork = client.post(f"/v1/songs/{imported['id']}/fork").json()
    for song in (imported, fork):
        made = client.post(f"/v1/songs/{song['id']}/piano", json={"split": "tune"}).json()["song"]
        assert made["events"] == of_file["events"]
    slower = client.post(
        f"/v1/songs/{imported['id']}/variations", json={"instruction": "slower"}
    ).json()
    made = client.post(f"/v1/songs/{slower['id']}/piano", json={"split": "tune"}).json()["song"]
    assert made["meta"]["tempo_bpm"] == slower["song"]["meta"]["tempo_bpm"]


def test_a_slower_song_says_so():
    client = TestClient(create_app(store=new_store()))
    jumps = make_song(robot=[(1, 1 + i / 2, 0.5, "C5" if i % 2 else "C6") for i in range(8)],
                      pianist=[(1, 1, 4, "C4")], tempo=300)  # fmt: skip
    report = client.post("/v1/songs/try", files=midi_file(jumps)).json()["report"]
    assert report["tempo"] == {"from": 300.0, "to": report["tempo"]["to"]}
    assert report["tempo"]["to"] < 300 and report["changes"][0].startswith("tempo: ")


def _no_notes() -> bytes:
    import mido

    midi = mido.MidiFile()
    midi.tracks.append(mido.MidiTrack([mido.MetaMessage("set_tempo", tempo=500_000)]))
    buffer = io.BytesIO()
    midi.save(file=buffer)
    return buffer.getvalue()


CHORDS = [(b, bt, 0.5, p) for b in range(1, 5) for bt in (1, 2, 3, 4) for p in ("C5", "E5", "G5")]


@pytest.mark.parametrize(
    ("upload", "code", "detail"),
    [
        (b"not a song at all", "MIDI_INVALID",
         "cannot read the MIDI file: MThd not found. Probably not a MIDI file"),
        (b"MThd", "MIDI_INVALID",
         "cannot read the MIDI file: it ends early (cut short, or not MIDI)"),
        (_no_notes(), "MIDI_INVALID", "cannot read the MIDI file: the file has no notes"),
        (make_song(robot=[(1, 1, 1, "C5"), (1, 2, 1, "D5")]), "SONG_UNPLAYABLE",
         "the pianist part has no notes: a duet needs notes in each part"),
        (make_song(robot=[(b, 1, 1, "C5") for b in range(1, 140)], pianist=[(1, 1, 1, "C4")],
                   tempo=30),
         "SONG_TOO_LONG", "the song plays for 18 min 26 s; at most 15 min"),
    ],
)  # fmt: skip
def test_trying_a_midi_file_says_what_stops_it(client, upload, code, detail):
    data = upload if isinstance(upload, bytes) else song_to_midi_bytes(upload)
    stored = client.get("/v1/songs?limit=100").json()
    answer = client.post("/v1/songs/try", files={"file": ("x.mid", data, "audio/midi")})
    assert answer.status_code == 422
    assert (answer.json()["code"], answer.json()["detail"]) == (code, detail)
    assert client.get("/v1/songs?limit=100").json() == stored


@pytest.mark.parametrize(
    ("song", "why"),
    [
        # chords on the bottles: one carriage strikes one bottle at a time, at any tempo
        (make_song(robot=CHORDS, pianist=[(1, 1, 1, "C4")]),
         "the robot part would lose 32 of 48 notes (67%) to fit the rig; at most 20%"),
        (make_song(robot=[(1, 1, 1, "C5")], pianist=[(1, 1, 1, 12), (2, 1, 1, "C4")]),
         "the pianist part has 1 note outside the lit keys (A0–C8), "
         "the first C0 in bar 1 beat 1"),
    ],
)  # fmt: skip
def test_a_song_the_rig_cannot_play_is_given_and_says_why(client, song, why):
    """Not lost: its music, melody and what stops it; a practice of it is refused."""
    answer = client.post("/v1/songs/try", files=midi_file(song))
    assert answer.status_code == 200, answer.text
    view = answer.json()
    assert view["report"]["stopped"] == why and view["melody"]
    assert len(view["song"]["events"]) == len(song.events)
    sent = {"song": view["song"], "input": "simulated"}
    refused = client.post("/v1/live/planned", json=sent)
    assert (refused.status_code, refused.json()["detail"]) == (422, why)


def test_trying_a_protected_melody_says_whose(tmp_path):
    from duet.music.song import load_song
    from duet.songwriter.copyright import CopyrightGuard

    protected = tmp_path / "p.yaml"
    notes = ["E5", "G5", "E5", "D5", "C5", "E5", "F5", "G5", "C6"]  # the example's robot tune
    protected.write_text(json.dumps({"melodies": [{"title": "Invented Hit", "notes": notes}]}))
    client = make_client(new_store(), guard=CopyrightGuard.load(protected))
    answer = client.post("/v1/songs/try", files=midi_file(load_song(EXAMPLE)))
    assert answer.json()["code"] == "COPYRIGHT_MATCH"
    assert answer.json()["detail"] == (
        'the robot part copies 9 notes of "Invented Hit", a protected work'
    )


def test_import_and_try_make_the_same_duet(client):
    from duet.music.song import load_song

    files = midi_file(load_song(ROOT / "examples" / "rain.json"), "rain.mid")
    imported = client.post("/v1/songs/import", files=files).json()
    tried = client.post("/v1/songs/try", files=files).json()
    assert imported["song"] == tried["song"]


def test_too_large_is_refused_before_it_is_read():
    """Each file kind has its cap, and a request over the largest is refused from its
    Content-Length, or as it arrives when it has none."""
    from duet.studio.api.limits import BODY_BYTES, MIDI_BYTES

    client = TestClient(create_app(store=new_store()))
    big_midi = {"file": ("big.mid", b"M" * (MIDI_BYTES + 1), "audio/midi")}
    refused = client.post("/v1/songs/try", files=big_midi)
    assert refused.status_code == 413 and refused.json()["detail"].endswith("2 MB")

    def chunks():  # no Content-Length: counted as it comes
        for _ in range(BODY_BYTES // 2**20 + 2):
            yield b"x" * 2**20

    for body in (b"x" * (BODY_BYTES + 1), chunks()):
        response = client.post(
            "/v1/songs/try",
            content=body,
            headers={"Content-Type": "multipart/form-data; boundary=b"},
        )
        assert response.status_code == 413, response.text
        assert response.json()["code"] == "FILE_TOO_LARGE"
