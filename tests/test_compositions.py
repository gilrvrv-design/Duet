"""Composing on the site: the composer chosen by the keys it has, a described song tried
for the rig and kept by nobody (POST /v1/compositions/try), and the budget an hour."""

import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from duet.errors import Problem
from duet.songwriter.compose.chatgpt import KEY, ChatGPTComposer
from duet.songwriter.compose.claude import ClaudeComposer
from duet.songwriter.compose.service import compose
from duet.studio.api.app import CLAUDE_KEY, composer_from_env, create_app
from duet.studio.api.codecs import new_store
from helpers import GOOD, REQUEST, TOO_FAST, ScriptedComposer
from test_chatgpt_arranger import response, text

TRY = "/v1/compositions/try"
ASKED = {"prompt": "a cheerful pop tune", "difficulty": 1}


def lines(reply):
    return [json.loads(line) for line in reply.text.strip().splitlines()]


def client_with(composer_factory=None, **options):
    store = new_store()
    return TestClient(create_app(composer_factory=composer_factory, store=store, **options)), store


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
    as its instructions and input: a draft the rig cannot play is fed back, and the next
    is the duet."""
    client = ScriptedOpenAI(TOO_FAST, GOOD)
    result = compose(REQUEST, ChatGPTComposer(client, model="m"))
    assert result.rounds == 2 and result.song.meta.difficulty_target == 1
    first, second = client.sent
    assert "bottle" in first["instructions"].lower()
    assert "a happy tune" in first["input"][0]["content"]
    assert [m["role"] for m in second["input"]] == ["user", "assistant", "user"]


# A described song, tried and kept by nobody ---------------------------------------------


def test_a_described_song_is_composed_at_its_level_and_tried_for_the_rig():
    composer = ScriptedComposer(GOOD)
    client, store = client_with(lambda: composer, read_only=True)  # as on the public site
    reply = client.post(TRY, json=ASKED)
    assert reply.status_code == 200 and reply.headers["content-type"] == "application/x-ndjson"
    said = lines(reply)
    assert said[0]["stage"] == "started" and "drafting" in [s.get("stage") for s in said]
    view = said[-1]["result"]
    assert view["difficulty"] == 1 and view["song"]["meta"]["prompt"] == ASKED["prompt"]
    assert view["composed"] == {"rounds": 1, "explanation": "The robot sings, you hold the bass."}
    assert view["report"]["changes"] == []
    _, messages = composer.calls[0]
    assert "a cheerful pop tune" in messages[0]["content"]
    assert store.list("song") == []  # nothing kept


def test_a_description_is_short():
    client, _ = client_with(lambda: ScriptedComposer(GOOD))
    for wrong in ({"prompt": ""}, {"prompt": "x" * 301}, {**ASKED, "bars": 64}):
        assert client.post(TRY, json=wrong).status_code == 422


def test_a_composer_that_fails_says_why_in_one_line():
    client, _ = client_with(lambda: ScriptedComposer(*["not json"] * 10))
    problem = lines(client.post(TRY, json=ASKED))[-1]["problem"]
    assert problem["code"] == "COMPOSITION_FAILED"


def test_the_site_composes_at_most_its_budget_an_hour(monkeypatch):
    """Stored or tried, each composition is paid for: past DUET_COMPOSE_PER_HOUR, the
    site says so before it asks the composer."""
    monkeypatch.setenv("DUET_COMPOSE_PER_HOUR", "2")
    asked = []
    client, _ = client_with(lambda: asked.append(1) or ScriptedComposer(GOOD))
    assert "result" in lines(client.post(TRY, json=ASKED))[-1]
    stored = client.post("/v1/compositions", json={"prompt": "happy", "difficulty": 1, "bars": 2})
    assert stored.status_code == 201
    refused = client.post(TRY, json=ASKED)
    assert refused.status_code == 502 and refused.json()["code"] == "LLM_ERROR"
    assert refused.json()["detail"] == (
        "the site composed 2 songs in the last hour, the most allowed"
    )
    assert len(asked) == 3  # made, and refused before it wrote anything
