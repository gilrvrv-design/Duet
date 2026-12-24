"""The transcription service (duet.studio.api.transcriber), its client, and the Hub using
it: a recording tried as a duet, answered as it goes, and nothing stored."""

import base64
import io
import json
import threading

import httpx
import pytest
from fastapi import FastAPI
from fastapi.responses import PlainTextResponse, StreamingResponse
from fastapi.testclient import TestClient

from duet.errors import Problem
from duet.songwriter.audio.io import AudioError
from duet.songwriter.audio.pipeline import (
    TranscriberUnavailable,
    Transcription,
    TranscriptionFailed,
    transcription_to_midi,
)
from duet.songwriter.audio.sheetsage import SheetSage2
from duet.studio.api import create_app, streams
from duet.studio.api import transcriber as service
from duet.studio.api.codecs import new_store
from helpers import ROOT, FakeSheetSage2, Served, free_port, hearing, wav

TUNE = [(p, 0.5 + i * 0.5, 0.45) for i, p in enumerate([60, 64, 67, 72, 67, 64, 60])]
JUNK = {"file": ("junk.mp3", b"not audio", "audio/mpeg")}
STAGES = ["started", "decoding", "loading", "listening", "transcribing", "ready"]


def lines(answer) -> list[dict]:
    assert answer.status_code == 200, answer.text
    assert answer.headers["content-type"] == streams.MEDIA_TYPE
    return [json.loads(line) for line in answer.text.splitlines()]


def stages_of(said: list[dict]) -> list[str]:
    return [line["stage"] for line in said if "stage" in line]


@pytest.fixture
def transcription_service():
    served = Served(service.create_service(hearing(TUNE)))
    yield served.url
    served.stop()


def test_more_than_max_streams_at_once_are_refused_and_the_work_still_ends(monkeypatch):
    """Each stream holds a server thread, and runs on when its asker leaves: so only
    MAX_STREAMS at once, whether their askers are still there or not."""
    monkeypatch.setattr(streams, "MAX_STREAMS", 1)
    release = threading.Event()
    app = FastAPI()

    @app.post("/work")
    async def work():
        return streams.progress_stream(lambda progress: release.wait(10) and "done")

    @app.exception_handler(Problem)
    async def refused(_, exc):
        return PlainTextResponse(exc.code, status_code=429)

    with TestClient(app) as client:
        first = threading.Thread(target=client.post, args=("/work",))
        first.start()
        while not streams._running:
            threading.Event().wait(0.01)
        busy = client.post("/work")
        assert busy.status_code == 429 and busy.text == "JOBS_BUSY"
        release.set()
        first.join(10)
        assert lines(client.post("/work"))[-1] == {"result": "done"}


# The service ------------------------------------------------------------------------


def test_the_service_answers_a_recording_with_its_progress_then_its_transcription():
    client = TestClient(service.create_service(hearing(TUNE, key="F:major", bpm=90)))
    said = lines(client.post(service.ROUTE, files=wav(TUNE)))
    assert stages_of(said) == STAGES
    heard = Transcription.from_dict(said[-1]["result"])
    assert [n.pitch for n in heard.notes] == [p for p, _, _ in TUNE]
    assert (heard.key, heard.tempo_bpm, heard.model) == ("F major", 90.0, "SheetSage2")
    assert client.get("/v1/health").json() == {
        "model": "m-a-p/SheetSage2",
        "revision": "fc5537d158e6045d5f45b3410c831fce638ca4c1",
        "licence": "CC BY-NC 4.0",
    }


def test_what_the_service_cannot_transcribe_it_says():
    client = TestClient(service.create_service(hearing(TUNE)))
    said = lines(client.post(service.ROUTE, files=JUNK))
    assert said[-1]["problem"]["code"] == "AUDIO_INVALID"
    assert "cannot decode" in said[-1]["problem"]["detail"]
    empty = client.post(service.ROUTE, files={"file": ("a.wav", b"", "audio/wav")})
    assert empty.status_code == 422 and empty.json()["code"] == "FILE_EMPTY"


def test_the_service_takes_recordings_as_large_as_the_hub_does(monkeypatch):
    monkeypatch.setattr(service, "AUDIO_BYTES", 1000)
    client = TestClient(service.create_service(hearing(TUNE)))
    refused = client.post(service.ROUTE, files=wav(TUNE))
    assert refused.status_code == 413 and refused.json()["code"] == "FILE_TOO_LARGE"


def test_the_recording_is_on_disk_only_while_it_is_transcribed(tmp_path):
    kept = []

    class Looking:
        def transcribe(self, path, progress):
            kept.append(path)
            assert path.read_bytes().startswith(b"RIFF") and path.suffix == ".wav"
            return hearing(TUNE).transcribe(path, progress)

    said = lines(TestClient(service.create_service(Looking())).post(service.ROUTE, files=wav(TUNE)))
    assert "result" in said[-1]
    assert not kept[0].exists() and not kept[0].parent.exists()


def test_a_long_transcription_says_its_stage_again_so_no_proxy_takes_it_for_idle(monkeypatch):
    monkeypatch.setattr(streams, "HEARTBEAT_S", 0.05)
    go_on = threading.Event()

    class Slow(FakeSheetSage2):
        def transcribe(self, audio, sampling_rate, progress):
            progress({"stage": "encoding", "window": 1, "windows": 1})
            # timed from here, not from before the service starts: on a busy runner that
            # start can take the whole half second, and then nothing is waited for
            threading.Timer(0.5, go_on.set).start()
            go_on.wait(10)
            return super().transcribe(audio, sampling_rate, progress)

    client = TestClient(service.create_service(SheetSage2(loader=lambda: Slow(TUNE))))
    said = lines(client.post(service.ROUTE, files=wav(TUNE)))
    listening = [line for line in said if line.get("stage") == "listening"]
    assert len(listening) >= 3 and "result" in said[-1]


# Its client -------------------------------------------------------------------------


def test_the_client_relays_the_services_progress_and_answer(transcription_service, tmp_path):
    path = tmp_path / "hum.wav"
    path.write_bytes(wav(TUNE)["file"][1])
    said = []
    remote = service.RemoteTranscriber(transcription_service)
    heard = remote.transcribe(path, lambda stage, fraction=None: said.append(stage))
    assert heard == hearing(TUNE).transcribe(path, lambda *_: None)
    assert said == ["connecting", *STAGES[1:]]  # "started" is the service's own
    junk = tmp_path / "junk.mp3"
    junk.write_bytes(b"not audio")
    with pytest.raises(AudioError, match="cannot decode"):
        remote.transcribe(junk, lambda *_: None)


def test_a_service_that_is_not_there_or_fails_is_said_so(tmp_path):
    path = tmp_path / "hum.wav"
    path.write_bytes(wav(TUNE)["file"][1])
    nowhere = service.RemoteTranscriber(f"http://127.0.0.1:{free_port()}")
    with pytest.raises(TranscriberUnavailable, match="cannot be reached"):
        nowhere.transcribe(path, lambda *_: None)

    broken = FastAPI()

    @broken.post(service.ROUTE)
    def cut_short():
        return StreamingResponse(iter([b'{"stage": "started", "progress": 0.0}\n']))

    @broken.post("/down" + service.ROUTE)
    def down():
        return PlainTextResponse("no machine", status_code=503)

    served = Served(broken)
    try:
        with pytest.raises(TranscriptionFailed, match="stopped before it answered"):
            service.RemoteTranscriber(served.url).transcribe(path, lambda *_: None)
        with pytest.raises(TranscriptionFailed, match="answered 503 Service Unavailable"):
            service.RemoteTranscriber(served.url + "/down").transcribe(path, lambda *_: None)
    finally:
        served.stop()


def test_the_hub_uses_the_service_its_environment_names(monkeypatch):
    monkeypatch.setenv(service.ENV, "http://transcriber.flycast")
    remote = create_app(store=new_store()).state.ctx.transcriber
    assert remote == service.RemoteTranscriber("http://transcriber.flycast", remote.client)
    monkeypatch.delenv(service.ENV)
    assert create_app(store=new_store()).state.ctx.transcriber.name == "SheetSage2"


# The Hub: a recording tried as a duet, for this session -----------------------------


def read_only_hub(transcriber):
    store = new_store()
    app = create_app(
        store=store, examples_dir=ROOT / "examples", read_only=True, transcriber=transcriber
    )
    return TestClient(app), store


def test_a_read_only_hub_tries_a_recording_as_a_duet_and_keeps_nothing(transcription_service):
    client, store = read_only_hub(service.RemoteTranscriber(transcription_service))
    songs = client.get("/v1/songs").json()
    answer = client.post(
        "/v1/transcriptions/try",
        files=wav(TUNE, "Morning song.mp3"),
    )
    said = lines(answer)
    assert stages_of(said) == ["started", "connecting", *STAGES[1:], "arranging"]
    tried = said[-1]["result"]
    assert tried["title"] == "Morning song"
    assert tried["song"]["parts"]["pianist"]["role"] == "melody"  # the pianist has the tune
    assert tried["heard"] == {
        "model": "SheetSage2",
        "tempo_bpm": 120.0,
        "key": "C major",
        "duration_s": 4.25,
        "notes": 7,
        "warnings": [],
    }
    assert tried["report"]["warnings"] == []  # in C major already: the bottles' key
    assert client.get("/v1/songs").json() == songs
    assert store.list("transcription") == [] and store.list("job") == []


@pytest.mark.parametrize("split", ["line", "top"])
def test_a_recording_is_tried_as_its_midi_file_is(tmp_path, split):
    """The duet is the one ``POST /v1/songs/try`` makes of the recording's MIDI, split
    the same way, or the same problem (as written, a tune alone leaves the piano none)."""
    client, _ = read_only_hub(hearing(TUNE))
    data = {"split": split}
    tried = lines(client.post("/v1/transcriptions/try", files=wav(TUNE), data=data))[-1]
    path = tmp_path / "hum.wav"
    path.write_bytes(wav(TUNE)["file"][1])
    buffer = io.BytesIO()
    transcription_to_midi(hearing(TUNE).transcribe(path, lambda *_: None)).save(file=buffer)
    midi = {"file": ("hum.mid", buffer.getvalue(), "audio/midi")}
    as_midi = client.post("/v1/songs/try", files=midi, data={"split": split})
    if as_midi.status_code != 200:
        assert tried["problem"] == as_midi.json()
        return
    assert tried["result"].pop("heard")["notes"] == 7
    assert base64.b64decode(tried["result"].pop("midi")) == buffer.getvalue()
    assert tried["result"] == as_midi.json()


def test_a_recording_is_tried_in_the_background_as_a_job_kept_by_nobody():
    client, store = read_only_hub(hearing(TUNE))
    streamed = lines(client.post("/v1/transcriptions/try", files=wav(TUNE)))[-1]["result"]
    job = client.post("/v1/transcriptions/try?background=true", files=wav(TUNE))
    assert job.status_code == 202, job.text
    client.app.state.ctx.jobs.wait(job.json()["id"])
    assert client.get(job.json()["links"]["self"]).json()["result"] == streamed
    assert store.list("job") == []


def test_what_stops_a_recording_from_becoming_a_duet_is_said():
    client, _ = read_only_hub(hearing([]))
    data = {}  # nothing kept: no rights confirmation asked for
    silent = lines(client.post("/v1/transcriptions/try", files=wav(TUNE), data=data))[-1]
    assert silent["problem"]["code"] == "SONG_UNPLAYABLE"
    assert silent["problem"]["detail"] == "the recording has no notes to arrange"
    junk = lines(client.post("/v1/transcriptions/try", files=JUNK, data=data))[-1]
    assert junk["problem"]["code"] == "AUDIO_INVALID"

    nowhere, _ = read_only_hub(service.RemoteTranscriber(f"http://127.0.0.1:{free_port()}"))
    unreached = lines(nowhere.post("/v1/transcriptions/try", files=wav(TUNE), data=data))[-1]
    assert unreached["problem"]["code"] == "TRANSCRIBER_UNAVAILABLE"
    assert unreached["problem"]["status"] == 503


def test_without_a_service_or_sheetsage2_the_hub_says_how_to_have_one(monkeypatch):
    from duet.songwriter.audio import sheetsage

    find_spec = sheetsage.importlib.util.find_spec
    monkeypatch.setattr(
        sheetsage.importlib.util,
        "find_spec",
        lambda name, *rest: None if name == "transformers" else find_spec(name, *rest),
    )
    client, _ = read_only_hub(sheetsage.SheetSage2())
    data = {"rights_confirmed": "true"}
    said = lines(client.post("/v1/transcriptions/try", files=wav(TUNE), data=data))[-1]
    assert said["problem"]["code"] == "TRANSCRIBER_UNAVAILABLE"
    assert "DUET_TRANSCRIBER_URL" in said["problem"]["detail"]


def test_the_stream_is_lines_as_they_come():
    """Over a real connection, the first line arrives while the model is still at work."""
    go_on = threading.Event()

    class Held(FakeSheetSage2):
        def transcribe(self, audio, sampling_rate, progress):
            go_on.wait(10)
            return super().transcribe(audio, sampling_rate, progress)

    served = Served(service.create_service(SheetSage2(loader=lambda: Held(TUNE))))
    try:
        with httpx.stream("POST", served.url + service.ROUTE, files=wav(TUNE)) as answer:
            said = answer.iter_lines()
            assert json.loads(next(said)) == streams.STARTED
            assert not go_on.is_set()
            go_on.set()
            assert "result" in json.loads(list(said)[-1])
    finally:
        served.stop()


# Its deployment ---------------------------------------------------------------------


def test_the_hub_on_fly_reaches_the_service_fly_deploys_over_the_private_network():
    import tomllib

    hub = tomllib.loads((ROOT / "fly.toml").read_text())
    transcriber = tomllib.loads((ROOT / "fly.transcriber.toml").read_text())
    assert hub["env"][service.ENV] == f"http://{transcriber['app']}.flycast"
    assert transcriber["build"]["dockerfile"] == "Dockerfile.transcriber"
    assert transcriber["http_service"]["auto_stop_machines"] == "stop"
    assert transcriber["http_service"]["min_machines_running"] == 0


def test_the_service_image_holds_the_weights_sheetsage2_loads():
    from duet.songwriter.audio import sheetsage

    image = (ROOT / "Dockerfile.transcriber").read_text()
    assert f"ARG SHEETSAGE2_REVISION={sheetsage.REVISION}\n" in image
    assert "duet.studio.api.transcriber:create_service" in image
    assert "CC BY-NC 4.0" in image
