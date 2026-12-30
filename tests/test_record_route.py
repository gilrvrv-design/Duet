"""Recording the Record step's script (POST /v1/live/record, GET /v1/live/{id}/recording):
the page lights each step and sounds each bottle, telling the Hub on the practice's
stream; the Hub lights the step on the rig's strip and keeps the rig microphone's sound
with each mark on its timeline, and gives it as one zip. The rig is the firmware as a PC
program, whose simulated microphone hears C4, E4 and G4 at 0.5, 1.1 and 1.7 s from when it
starts (duet_sim_hal.hpp's ScriptedPianist)."""

import time

import pytest
from fastapi.testclient import TestClient

from duet.conductor import practices
from duet.conductor.recording import RECORD_MAX_S
from duet.instruments.lights import COLORS, OFF, led_span
from duet.instruments.profile import keyboard_profile
from duet.listener.hearing_check import check
from duet.listener.recording import CHORD_MS, GAP_MS, KEY_MS, SCRIPT, SILENCE_MS, Recording
from duet.protocol import Light
from duet.studio.api.app import create_app
from duet.studio.api.codecs import new_store
from hearing_recordings import key_step
from helpers import ROOT

G4, C5 = 67, 72
OVER = ("done", "stopped", "failed")


@pytest.fixture
def client():
    with TestClient(
        create_app(store=new_store(), examples_dir=ROOT / "examples", live_inputs={})
    ) as client:
        yield client


def on(device, **asked) -> dict:
    return {"link": device.serial_url, "profile": "bottles-v1", **asked}


def record(client, device, marks, **asked) -> tuple[str, list[dict]]:
    """Record on ``device``, the page sending ``marks`` ((seconds after the microphone
    listens, mark)) on the stream: the practice's id, and every message it is sent."""
    started = client.post("/v1/live/record", json=on(device, **asked))
    assert started.status_code == 201, started.text
    practice = started.json()["id"]
    with client.websocket_connect(f"/v1/live/{practice}/stream") as page:
        messages = [page.receive_json()]
        while "listening" not in messages[-1]:
            messages.append(page.receive_json())
        begun = time.monotonic()
        for at_s, mark in marks:
            time.sleep(max(0.0, begun + at_s - time.monotonic()))
            page.send_json(mark)
        while "practice" not in messages[-1] or messages[-1]["practice"]["state"] not in OVER:
            messages.append(page.receive_json())
    return practice, messages


def test_the_script_s_steps_lit_and_bottles_sounded_are_kept_on_the_sound_s_timeline(
    client, device
):
    marks = [(0.0, {"step": key_step(G4)}), (0.3, {"bottle": C5}), (2.2, {"dark": True}),
             (2.8, {"done": True})]  # fmt: skip
    practice, messages = record(client, device, marks, with_bottles=True)
    view = messages[-1]["practice"]
    assert view["state"] == "done", view["detail"]
    assert view["title"] == "Recording keys with bottles"
    (listening,) = [m["listening"] for m in messages if "listening" in m]
    rig = client.app.state.ctx.live.get(practice).rig
    span = led_span(G4, keyboard_profile())
    leds = [(tuple(r["rgb"]), r["first"], r["count"]) for r in rig if r["kind"] == "led"]
    assert leds[:2] == [(COLORS[Light.PLAY], *span), (OFF, *span)]  # lit, then out

    reply = client.get(f"/v1/live/{practice}/recording")
    assert reply.headers["content-type"] == "application/zip"
    assert "duet-hearing-keys-with-bottles-" in reply.headers["content-disposition"]
    kept = Recording.from_zip(reply.content)
    assert (kept.rate, kept.device_id, kept.robot) == (22050, listening["device_id"], "bottles-v1")
    assert kept.with_bottles and kept.keyboard is None
    (played,) = kept.played
    assert played.step == key_step(G4) and played.pitches == (G4,)
    assert played.to_s == pytest.approx(kept.seconds)
    (bottle,) = kept.bottles
    assert (bottle.pitch, bottle.step) == (C5, key_step(G4))
    assert 0.2 < bottle.at_s - played.from_s + 0.5 < 0.6  # lit 0.5 s after it was told
    assert 2.0 < kept.seconds < 2.6  # the simulated pianist's sound, all of it (2.3 s)
    wait = check(kept).scores[0]
    assert wait.ears == "wait mode (typical piano)"
    assert [(k.pitch, k.result) for k in wait.keys] == [(G4, "heard")]


def test_a_recording_stopped_is_not_given_and_a_newer_one_drops_the_older(client, device):
    stopped = client.post("/v1/live/record", json=on(device)).json()["id"]
    with client.websocket_connect(f"/v1/live/{stopped}/stream") as page:
        while "listening" not in page.receive_json():
            pass
        client.post(f"/v1/live/{stopped}/stop")
        while page.receive_json().get("practice", {}).get("state") not in OVER:
            pass
    assert client.get(f"/v1/live/{stopped}/recording").json()["code"] == "NOT_FOUND"
    first, _ = record(client, device, [(0.2, {"done": True})])
    assert client.get(f"/v1/live/{first}/recording").status_code == 200
    second, _ = record(client, device, [(0.2, {"done": True})])
    assert client.get(f"/v1/live/{first}/recording").json()["code"] == "NOT_FOUND"
    assert client.get(f"/v1/live/{second}/recording").status_code == 200


def test_a_recording_is_forgotten_on_time_with_none_after_it(client, device, monkeypatch):
    monkeypatch.setattr(practices, "KEPT_RECORDING_S", 1.0)
    practice, _ = record(client, device, [(0.2, {"done": True})])
    assert client.get(f"/v1/live/{practice}/recording").status_code == 200
    time.sleep(1.2)
    assert client.get(f"/v1/live/{practice}/recording").json()["code"] == "NOT_FOUND"


def test_a_step_off_the_board_s_piano_fails_it_and_a_mark_is_one_thing(
    client, device, piano_device
):
    assert (
        piano_device.api("POST", "/api/piano", {"low": 48, "high": 72, "strip_key": 48})[0] == 200
    )
    _, messages = record(
        client, device, [(0.0, {"step": key_step(84)})], lights=piano_device.serial_url
    )
    view = messages[-1]["practice"]
    assert view["state"] == "failed" and "C6 is not on the piano's keys (C3-C5)" in view["detail"]
    _, messages = record(client, device, [(0.0, {"step": 0, "dark": True}), (0.1, {"done": True})])
    assert messages[-1]["practice"]["state"] == "done"  # the mark of two things is not heard


def test_the_whole_script_fits_in_a_recording():
    gaps = len(SCRIPT) * GAP_MS
    assert sum(s.ms for s in SCRIPT) + gaps < RECORD_MAX_S * 1000
    assert {s.ms for s in SCRIPT} == {KEY_MS, CHORD_MS, SILENCE_MS}


def test_a_page_sending_more_marks_than_the_script_makes_is_not_heard_past_them():
    """The marks are capped at what the script makes, so a page that floods them keeps
    neither the Hub's memory nor the rig's strip busy."""
    from duet.conductor.recording import MOST_MARKS, Mark, Marks

    marks = Marks()
    for _ in range(MOST_MARKS + 50):
        marks.put(Mark(0, bottle=72))
    assert len(marks.take()) == MOST_MARKS
