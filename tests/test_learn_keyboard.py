"""Learning the piano's own sound (POST /v1/live/learn, /v1/mic/keyboards/{device_id}):
the key lights, the rig's microphone sends its sound, the Hub learns the key from its
press and keeps it by the board's device id, and practices hear that board's piano by
it. The rig is the firmware as a PC program, whose simulated microphone hears C4, E4 and
G4 from when it starts (duet_sim_hal.hpp's ScriptedPianist)."""

import pytest
from fastapi.testclient import TestClient

from duet.conductor import boards, microphone
from duet.conductor.link.dialed import RigKeys
from duet.conductor.rigs import LinkedRig
from duet.instruments.lights import COLORS, led_span
from duet.instruments.profile import keyboard_profile
from duet.listener.expected import Ratios
from duet.listener.keyboard import KeySound
from duet.protocol import Light
from duet.studio.api.app import create_app
from duet.studio.api.codecs import new_store
from duet.studio.api.context import ServerRig
from helpers import KEY, ROOT

C4, D4, D5 = 60, 62, 74
OVER = ("done", "stopped", "failed")


def app(**options):
    return create_app(store=new_store(), examples_dir=ROOT / "examples", live_inputs={}, **options)


@pytest.fixture
def client():
    with TestClient(app()) as client:  # stops any practice at the end
        yield client


def learn(client, pitch: int, **boards) -> list[dict]:
    """Every message a page following the learning is sent, to its end."""
    reply = client.post("/v1/live/learn", json={"pitch": pitch, **boards})
    assert reply.status_code == 201, reply.text
    with client.websocket_connect(f"/v1/live/{reply.json()['id']}/stream") as page:
        messages = [page.receive_json()]
        while "practice" not in messages[-1] or messages[-1]["practice"]["state"] not in OVER:
            messages.append(page.receive_json())
    return messages


def on(device) -> dict:
    return {"link": device.serial_url, "profile": "bottles-v1"}


def test_a_key_lights_is_heard_and_kept_for_the_board(client, device):
    messages = learn(client, C4, **on(device))
    assert messages[-1]["practice"]["state"] == "done", messages[-1]["practice"]["detail"]
    assert messages[-1]["practice"]["title"] == "Learning C4"
    (listening,) = [m["listening"] for m in messages if "listening" in m]
    assert listening["heard_on"] == "hub"  # only the Hub learns, wherever it hears
    (learned,) = [m["learned"] for m in messages if "learned" in m]
    assert learned["pitch"] == C4 and learned["device_id"] == listening["device_id"]
    assert learned["key"]["typical"] is True  # the simulated piano sounds as a piano does
    rig = client.app.state.ctx.live.get(messages[-1]["practice"]["id"]).rig
    first, count = led_span(C4, keyboard_profile())
    lit = [r for r in rig if r["kind"] == "led" and tuple(r["rgb"]) == COLORS[Light.PLAY]]
    assert [(r["first"], r["count"]) for r in lit] == [(first, count)]
    assert rig[-1]["kind"] in ("clear", "stop")  # and out again
    kept = client.get(f"/v1/mic/keyboards/{learned['device_id']}").json()
    assert kept == {"device_id": learned["device_id"], "keys": {str(C4): learned["key"]}}


def test_a_key_nobody_plays_is_not_heard_and_nothing_is_kept(client, device):
    client.app.state.ctx.live.learn_s = 3.0  # the simulated pianist is done by then
    messages = learn(client, D4, **on(device))
    assert messages[-1]["practice"]["state"] == "done"
    (learned,) = [m["learned"] for m in messages if "learned" in m]
    assert learned["key"] is None  # C4 and E4 are heard, but neither is D4
    assert client.get(f"/v1/mic/keyboards/{learned['device_id']}").json()["keys"] == {}


@pytest.mark.parametrize("hearing", ["hub", "hub-typical"])
def test_practices_hear_the_board_s_piano_by_what_was_learned(client, device, monkeypatch, hearing):
    """Once learned, the microphone test (as every practice) hears that board with its
    keyboard's sound; or, asked to, as a typical piano, with what was learned kept."""
    (learned,) = [m["learned"] for m in learn(client, C4, **on(device)) if "learned" in m]
    opened = []

    def rig_keys(*args, keyboard=None, **kwargs):
        opened.append(keyboard)
        return real(*args, keyboard=keyboard, **kwargs)

    real = microphone.rig_keys
    monkeypatch.setattr(microphone, "rig_keys", rig_keys)
    started = client.post("/v1/live/listen", json=on(device) | {"hearing": hearing}).json()
    with client.websocket_connect(f"/v1/live/{started['id']}/stream") as page:
        while "heard" not in page.receive_json():
            pass  # until the microphone hears C4
    (keyboard,) = opened
    kept = client.app.state.ctx.live.keyboards.sound(learned["device_id"])
    assert kept.knows(C4) and not kept.knows(D4)
    assert keyboard == (kept if hearing == "hub" else None)


def test_a_keyboard_is_forgotten(client):
    kept = client.app.state.ctx.live.keyboards
    kept.learned("piano-1", C4, KeySound(Ratios(4, 1e6, 0.05, 0.9)))
    view = client.get("/v1/mic/keyboards/piano-1").json()
    assert view["keys"][str(C4)]["typical"] is False
    assert view["keys"][str(C4)]["bar"]["odd"] == pytest.approx(0.025)
    forgot = client.post("/v1/mic/keyboards/piano-1/forget", json={})
    assert forgot.json() == {"device_id": "piano-1", "keys": {}}
    assert kept.sound("piano-1") is None
    again = client.post("/v1/mic/keyboards/piano-1/forget", json={})
    assert again.status_code == 404 and again.json()["code"] == "NOT_FOUND"


def test_a_site_that_keeps_nothing_learns_and_forgets_only_a_dialed_rig_s(device):
    own = ServerRig(LinkedRig(device.serial_url), "bottles-v1")
    with TestClient(app(read_only=True, rig=own, rig_keys=RigKeys({"piano-1": KEY}))) as client:
        refused = client.post("/v1/live/learn", json={"pitch": C4})  # the site's own rig
        assert refused.status_code == 403 and refused.json()["code"] == "READ_ONLY"
        client.app.state.ctx.live.keyboards.learned("piano-1", C4, KeySound(Ratios(4, 1e6, 1, 1)))
        path = "/v1/mic/keyboards/piano-1/forget"
        assert client.post(path, json={"key": "wrong"}).json()["code"] == "READ_ONLY"
        assert client.post(path, json={"key": KEY}).json()["keys"] == {}
        dialed = {"pitch": C4, "lights": "rig://piano-1", "lights_key": KEY}
        started = client.post("/v1/live/learn", json=dialed)
        assert started.status_code == 201, started.text  # it has not dialed in: it fails


def test_a_key_off_the_board_s_piano_or_off_any_piano_is_refused(client, device, piano_device):
    assert (
        piano_device.api("POST", "/api/piano", {"low": 48, "high": 72, "strip_key": 48})[0] == 200
    )
    messages = learn(client, D5, **on(device), lights=piano_device.serial_url)
    view = messages[-1]["practice"]
    assert view["state"] == "failed" and "D5 is not on the piano's keys (C3-C5)" in view["detail"]
    assert client.post("/v1/live/learn", json={"pitch": 12, **on(device)}).status_code == 422


def test_a_board_with_no_strip_learns_with_its_key_dark():
    """A board with a microphone and no LED strip: nothing is lit (nothing is sent to it),
    and the key is still learned."""
    from types import SimpleNamespace

    boards.light_key(SimpleNamespace(strip=None), C4, clock=None)  # a send would fail here


def test_a_dialed_rig_s_keyboard_is_forgotten_only_with_its_key():
    """On a site that keeps what it is sent too: a rig that dials in is played with its
    key, and its keyboard is forgotten only with it."""
    with TestClient(app(rig_keys=RigKeys({"piano-1": KEY}))) as client:
        client.app.state.ctx.live.keyboards.learned("piano-1", C4, KeySound(Ratios(4, 1e6, 1, 1)))
        path = "/v1/mic/keyboards/piano-1/forget"
        assert client.post(path, json={}).json()["code"] == "RIG_KEY_INVALID"
        assert client.get("/v1/mic/keyboards/piano-1").json()["keys"] != {}
        assert client.post(path, json={"key": KEY}).json()["keys"] == {}
