"""Composing on the site: the composer chosen by the keys it has, a described song tried
for the rig and kept by nobody (POST /v1/compositions/try, a job followed at
GET /v1/jobs/{id}), and the budget an hour."""

import threading
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from duet.errors import Problem
from duet.songwriter.compose.chatgpt import KEY, ChatGPTComposer
from duet.songwriter.compose.claude import ClaudeComposer
from duet.songwriter.compose.service import compose
from duet.studio.api.app import CLAUDE_KEY, composer_from_env, create_app
from duet.studio.api.codecs import new_store
from duet.studio.api.routes.compositions import DESCRIBED_LEVEL
from helpers import GOOD, REQUEST, TWO_AT_ONCE, ScriptedComposer
from test_chatgpt_arranger import response, text

TRY = "/v1/compositions/try"
ASKED = {"prompt": "a cheerful pop tune"}


def client_with(composer_factory=None, **options):
    store = new_store()
    return TestClient(create_app(composer_factory=composer_factory, store=store, **options)), store


def ended(client, reply) -> dict:
    """The job a try answered with, once it has ended, as GET /v1/jobs/{id} gives it."""
    assert reply.status_code == 202
    job = reply.json()
    client.app.state.ctx.jobs.wait(job["id"])
    return client.get(job["links"]["self"]).json()


# The composer the site has a key for ----------------------------------------------------


@pytest.fixture
def no_keys(monkeypatch):
    monkeypatch.delenv(KEY, raising=False)
    monkeypatch.delenv(CLAUDE_KEY, raising=False)
    return monkeypatch


def test_chatgpt_composes_when_its_key_is_set(no_keys):
    no_keys.setenv(KEY, "sk-test")
    no_keys.setenv(CLAUDE_KEY, "sk-ant-test")
    assert isinstance(composer_from_env(), ChatGPTComposer)


def test_claude_composes_when_only_its_key_is_set(no_keys):
    no_keys.setenv(CLAUDE_KEY, "sk-ant-test")
    assert isinstance(composer_from_env(), ClaudeComposer)


def test_without_a_key_composing_says_what_it_needs(no_keys):
    with pytest.raises(Problem, match="Composing needs an API key on the site") as refused:
        composer_from_env()
    assert refused.value.code == "COMPOSER_NOT_SET_UP"
    client, _ = client_with(read_only=True)
    answer = client.post(TRY, json=ASKED)
    assert answer.status_code == 503 and answer.json()["code"] == "COMPOSER_NOT_SET_UP"


class ScriptedOpenAI:
    """The Responses API answering each call in turn, keeping what each was sent."""

    def __init__(self, *drafts):
        self.drafts, self.sent = list(drafts), []
        self.responses = SimpleNamespace(create=self._create)

    def _create(self, **kwargs):
        self.sent.append({**kwargs, "input": [dict(m) for m in kwargs["input"]]})
        return response(text(self.drafts.pop(0)))


def test_chatgpt_writes_in_the_compose_loop_s_conversation():
    """The loop's system prompt and messages, as written for any composer, go to ChatGPT
    as its instructions and input: a draft the bottles cannot play is fed back, and the
    next is the duet."""
    client = ScriptedOpenAI(TWO_AT_ONCE, GOOD)
    result = compose(REQUEST, ChatGPTComposer(client, model="m"))
    assert result.rounds == 2 and result.song.meta.difficulty_target == 1
    first, second = client.sent
    assert "bottle" in first["instructions"].lower()
    assert "a happy tune" in first["input"][0]["content"]
    assert [m["role"] for m in second["input"]] == ["user", "assistant", "user"]


# A described song, tried and kept by nobody ---------------------------------------------


def test_a_described_song_is_composed_with_the_tune_on_the_piano_and_tried_for_the_rig():
    """A described song has no level to choose: the pianist plays its tune, over a light
    left hand (DESCRIBED_LEVEL), and the bottles a second voice."""
    composer = ScriptedComposer(GOOD)
    client, store = client_with(lambda: composer, read_only=True)  # as on the public site
    job = ended(client, client.post(TRY, json=ASKED))
    assert job["state"] == "succeeded" and job["type"] == "composition"
    view = job["result"]
    assert view["difficulty"] == 1 and view["song"]["meta"]["prompt"] == ASKED["prompt"]
    assert view["composed"] == {"rounds": 1, "explanation": "The robot sings, you hold the bass."}
    assert view["report"]["changes"] == []
    system, messages = composer.calls[0]
    assert "a cheerful pop tune" in messages[0]["content"]
    assert "Who leads with the melody: the pianist." in messages[0]["content"]
    assert f"Pianist difficulty level {DESCRIBED_LEVEL} of" in messages[0]["content"]
    assert "Pianist range: C3 to C6." in messages[0]["content"]
    assert "The pianist plays the tune" in system and "never the tune" in system
    assert store.list("song") == [] and store.list("job") == []  # nothing kept


def test_a_described_song_is_there_for_a_page_that_lost_its_connection():
    """A phone locked while the song is composed drops the page's connection: the job runs
    on, and the page that comes back finds the song, composed once however often it asks."""
    composer, writing = ScriptedComposer(GOOD), threading.Event()
    write = composer.write
    composer.write = lambda system, messages: (writing.wait(10), write(system, messages))[1]
    app = create_app(composer_factory=lambda: composer, store=new_store(), read_only=True)
    asked = TestClient(app)
    job = asked.post(TRY, json=ASKED).json()
    asked.close()  # its asker gone, the song still being composed
    assert job["state"] in ("queued", "running")
    writing.set()
    app.state.ctx.jobs.wait(job["id"])
    back = TestClient(app)  # a new connection
    again = [back.get(f"/v1/jobs/{job['id']}").json() for _ in range(2)]
    assert again[0] == again[1] and again[0]["result"]["composed"]["rounds"] == 1
    assert len(composer.calls) == 1
    assert len(job["id"]) == len("job_") + 12  # as unguessable as every job's


def test_a_description_is_short():
    client, _ = client_with(lambda: ScriptedComposer(GOOD))
    for wrong in ({"prompt": ""}, {"prompt": "x" * 301}, {**ASKED, "bars": 64}):
        assert client.post(TRY, json=wrong).status_code == 422


def test_a_composer_that_fails_says_why_in_one_line():
    client, _ = client_with(lambda: ScriptedComposer(*["not json"] * 10))
    job = ended(client, client.post(TRY, json=ASKED))
    assert job["state"] == "failed" and job["error"]["code"] == "COMPOSITION_FAILED"


def test_the_site_composes_at_most_its_budget_an_hour(monkeypatch):
    """Stored or tried, each composition is paid for: past DUET_COMPOSE_PER_HOUR, the
    site says so before it asks the composer."""
    monkeypatch.setenv("DUET_COMPOSE_PER_HOUR", "2")
    asked = []
    client, _ = client_with(lambda: asked.append(1) or ScriptedComposer(GOOD))
    assert "result" in ended(client, client.post(TRY, json=ASKED))
    stored = client.post("/v1/compositions", json={"prompt": "happy", "difficulty": 1, "bars": 2})
    assert stored.status_code == 201
    refused = client.post(TRY, json=ASKED)
    assert refused.status_code == 502 and refused.json()["code"] == "LLM_ERROR"
    assert refused.json()["detail"] == (
        "the site composed 2 songs in the last hour, the most allowed"
    )
    assert len(asked) == 3  # made, and refused before it wrote anything
