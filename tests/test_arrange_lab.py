"""The arranging lab (GET /v1/arrange-lab): a piece read once, ChatGPT arranging it in
words edited on the page, each try scored, heard and kept by the page, nothing stored on
the server (duet.studio.api.routes.lab)."""

import json

import pytest
from fastapi.testclient import TestClient
from playwright.sync_api import expect

from duet.songwriter.compose.arranging import ARRANGING, ARRANGING_STYLE
from duet.songwriter.compose.faithful import arrangement_scores
from duet.studio.api.app import create_app
from duet.studio.api.arranger import ROUNDS, Arranger
from duet.studio.api.codecs import new_store
from helpers import GOOD, ScriptedComposer, make_song
from test_api import midi_file
from test_chatgpt_arranger import WRITTEN
from test_web_servers import LibraryServer

STYLE_TRIED, ARRANGING_TRIED = "Make the piano sing.", "Give the bottles the off-beats."


def lab(composer):
    return TestClient(create_app(store=new_store(), arranger=Arranger(composer)))


def last_line(reply) -> dict:
    assert reply.status_code == 200, reply.text
    return json.loads(reply.text.strip().splitlines()[-1])


def test_an_arrangement_is_scored():
    duet = make_song(
        robot=[(1, 1, 2, "B5"), (1, 3, 2, "G5")],  # B5 a major seventh over C4
        pianist=[(1, 1, 4, "C4"), (2, 1, 4, "C3")],
    )
    scores = arrangement_scores(WRITTEN, duet)
    assert scores["clashes"] == 1 and scores["robot_notes"] == 2
    assert scores["robot_silent_bars"] == 1 and scores["robot_notes_per_bar"] == 1.0
    assert scores["left_hand_bars"] == 1 and scores["bars"] == 2
    assert 0 < scores["tune_kept"] < 1
    assert scores["rests_lost"] == scores["tune_rests"] == 0


def test_the_bars_where_the_tune_rests_are_scored():
    piece = make_song(robot=[(2, 1, 4, "E5")], pianist=[(1, 1, 4, "C3"), (2, 1, 4, "C3")])
    duet = make_song(robot=[(2, 1, 4, "E5")], pianist=[(2, 1, 4, "C3")])
    scores = arrangement_scores(piece, duet)
    assert (scores["rests_lost"], scores["tune_rests"]) == (1, 1)


def test_a_piece_is_read_as_written_and_tried_in_the_words_sent():
    composer, efforts = ScriptedComposer(GOOD), []
    client = lab(lambda effort: efforts.append(effort) or composer)
    read = client.post("/v1/arrange-lab/pieces/midi", files=midi_file(WRITTEN, "Test.mid"))
    assert read.status_code == 200, read.text
    piece = read.json()["piece"]
    assert piece["meta"]["title"] == "Test"
    attempt = {
        "piece": piece,
        "difficulty": 1,
        "effort": "high",
        "style": STYLE_TRIED,
        "instructions": ARRANGING_TRIED,
    }
    result = last_line(client.post("/v1/arrange-lab/tries", json=attempt))["result"]
    assert result["rounds"] == 1 and result["scores"]["tune_kept"] == 1.0
    assert efforts == ["high"]
    assert result["song"]["parts"]["robot"]["instrument"] == "bottles-v1"
    system, messages = composer.calls[0]
    assert STYLE_TRIED in system and ARRANGING_STYLE not in system
    assert ARRANGING_TRIED in messages[0]["content"] and ARRANGING not in messages[0]["content"]


def test_a_try_chatgpt_cannot_make_says_why():
    result = last_line(
        lab(lambda _: ScriptedComposer(*["not a draft"] * (ROUNDS + 1))).post(
            "/v1/arrange-lab/tries", json={"piece": WRITTEN.to_dict()}
        )
    )
    assert result["problem"]["code"] == "COMPOSITION_FAILED"


def test_a_piece_too_long_is_refused_before_chatgpt_is_asked(monkeypatch):
    monkeypatch.setattr("duet.studio.api.trial.MAX_NOTES", len(WRITTEN.events) - 1)
    composer = ScriptedComposer(GOOD)
    reply = lab(lambda _: composer).post("/v1/arrange-lab/tries", json={"piece": WRITTEN.to_dict()})
    assert reply.status_code == 422 and reply.json()["code"] == "SONG_TOO_LONG"
    assert composer.calls == []


def test_the_lab_spends_a_budget_of_its_own(monkeypatch):
    """Past the lab's tries an hour, tries are refused; MIDI import keeps its own."""
    monkeypatch.setenv("DUET_LAB_PER_HOUR", "1")
    importing = Arranger(lambda _: ScriptedComposer(GOOD), per_hour=1)
    client = TestClient(create_app(store=new_store(), arranger=importing))
    attempt = {"piece": WRITTEN.to_dict()}
    assert "result" in last_line(client.post("/v1/arrange-lab/tries", json=attempt))
    refused = last_line(client.post("/v1/arrange-lab/tries", json=attempt))
    assert refused["problem"]["code"] == "LLM_ERROR"
    assert "1 files in the last hour" in refused["problem"]["detail"]
    assert importing.arrange(WRITTEN, 1).song  # MIDI import's one an hour, still unspent


def test_a_long_piece_is_scored_against_the_opening_that_was_arranged(monkeypatch):
    """Of a piece over MAX_BARS, only its opening is sent, so only it is scored."""
    monkeypatch.setattr("duet.songwriter.compose.arranging.MAX_BARS", 1)
    monkeypatch.setattr("duet.songwriter.compose.arranging.EXCERPT_BARS", 1)
    scored = []
    monkeypatch.setattr(
        "duet.studio.api.routes.lab.arrangement_scores",
        lambda piece, duet: scored.append(piece) or arrangement_scores(piece, duet),
    )
    lab(lambda _: ScriptedComposer(GOOD)).post(
        "/v1/arrange-lab/tries", json={"piece": WRITTEN.to_dict()}
    )
    assert WRITTEN.bar_count > 1 and [p.bar_count for p in scored] == [1]


def test_a_file_that_is_not_midi_is_refused():
    read = lab(lambda _: ScriptedComposer()).post(
        "/v1/arrange-lab/pieces/midi", files={"file": ("x.mid", b"not midi", "audio/midi")}
    )
    assert read.status_code == 422 and read.json()["code"] == "MIDI_INVALID"


@pytest.fixture
def hub():
    server = LibraryServer(arranger=Arranger(lambda _: ScriptedComposer(GOOD)))
    yield server.url
    server.stop()


def test_the_lab_tries_words_scores_them_and_keeps_them_in_the_page(hub, browser):
    page = browser.new_page(viewport={"width": 390, "height": 800})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(f"{hub}/v1/arrange-lab")
    expect(page.locator("#style")).to_have_value(ARRANGING_STYLE)
    expect(page.locator("#go")).to_be_disabled()  # no piece yet
    name, data, kind = midi_file(WRITTEN, "Test.mid")["file"]
    page.set_input_files("#midi", files=[{"name": name, "mimeType": kind, "buffer": data}])
    expect(page.locator("#piece-note")).to_contain_text("“Test”: 5 notes in 2 bars.")
    page.fill("#instructions", ARRANGING_TRIED)
    expect(page.locator("#edited")).to_have_text("edited")
    page.get_by_role("button", name="Try this prompt").click()
    tried = page.locator("#tries > li").first
    expect(tried).to_contain_text("Try 1 · Test · level 4 · edited prompt")
    expect(tried.locator(".verdict")).to_contain_text("1 round · 0 repairs for the rig")
    expect(tried.locator("ul.checks li")).to_have_count(6)
    tried.get_by_role("button", name="▶ Both").click()
    expect(tried.get_by_role("button", name="▶ Both")).to_have_attribute("aria-pressed", "true")
    page.get_by_role("button", name="Back to the site's prompt").click()
    expect(page.locator("#edited")).to_have_text("")

    page.reload()  # the piece and the try are kept by the page
    expect(page.locator("#piece option:checked")).to_have_text("Test (MIDI)")
    tried = page.locator("#tries > li").first
    expect(tried).to_contain_text("Try 1")
    tried.get_by_role("button", name="Use this prompt").click()
    expect(page.locator("#instructions")).to_have_value(ARRANGING_TRIED)
    page.evaluate("""() => {  // the same try of a piece whose tune rests in five bars
        const [t] = kept.get("lab.tries", []);
        Object.assign(t.result.scores, { tune_rests: 5, rests_lost: 2 });
        kept.set("lab.tries", [t]);
    }""")
    page.reload()
    lost = page.locator("ul.checks li.bad", has_text="Music kept while the tune rests")
    expect(lost).to_contain_text("lost in 2 of 5 bars (at most 20%)")
    assert not errors
