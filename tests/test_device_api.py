"""The device API over HTTP, on the native device: what the web app asks the rig."""

import json

from fastapi.testclient import TestClient

from duet.conductor.link.gateway import DeviceGateway
from duet.instruments.profile import robot_profile
from duet.music.song import load_song
from duet.protocol import (
    LED_STRIP,
    PIANO_CHANNELS,
    PIANO_STRIP,
    PROTOCOL,
    RIG_CHANNELS,
    parse_message,
)
from duet.songwriter.midi_io import song_to_midi_bytes
from duet.studio.api.app import create_app
from duet.studio.api.codecs import new_store
from duet.studio.api.rig import board_view
from helpers import EXAMPLE, eventually


def wait_for_state(device, state, timeout_s=10):
    seen = []

    def there():
        seen.append(device.api("GET", "/api/info")[1])
        return seen[-1]["state"] == state

    assert eventually(there, timeout_s), f"still {seen[-1]['state']}"
    return seen[-1]


def test_info_is_what_the_hub_hears(device):
    status, info = device.api("GET", "/api/info")
    assert status == 200
    assert info["hello"]["board"] == "native" and info["hello"]["protocol"] == PROTOCOL
    assert [c["kind"] for c in info["channels"]] == list(RIG_CHANNELS)
    assert info["channels"][0]["count"] == 8  # its bottles
    assert (info["state"], info["slot"], info["estopped"]) == ("idle", -1, False)


def test_a_plan_file_can_be_made_from_what_a_rig_says_of_itself(bottle_device):
    """Its carriage is slower than the instrument's file has it: info says how slow."""
    info = bottle_device.api("GET", "/api/info")[1]
    with DeviceGateway(bottle_device.serial_url, profile=robot_profile()) as gateway:
        assert info["carriage"] == json.loads(json.dumps(board_view(gateway.board)["carriage"]))
    board = {
        "channels": {c["kind"]: c["ch"] for c in info["channels"]},
        "carriage": info["carriage"],
    }
    song = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    client = TestClient(create_app(store=new_store()))
    plan = client.post("/v1/songs/plan", json={"song": song, "board": board})
    assert plan.status_code == 200, plan.text
    assert bottle_device.api("PUT", "/api/setlist/0", plan.text) == (200, {"ok": True})
    assert plan.text != client.post("/v1/songs/plan", json={"song": song}).text


def test_the_piano_board_is_described_as_the_hub_has_it(piano_device):
    """The piano's own board, built as the SP805E is: its channels and its strip as the
    Hub plans for them (PIANO_CHANNELS, PIANO_STRIP)."""
    info = piano_device.api("GET", "/api/info")[1]
    assert "carriage" not in info
    channels = info["channels"]
    assert {c["kind"]: c["ch"] for c in channels} == PIANO_CHANNELS
    assert [parse_message(c) for c in channels if c["kind"] == LED_STRIP] == [PIANO_STRIP]


def test_the_app_plays_a_stored_plan_and_stops_it(device):
    assert device.api("GET", "/api/setlist") == (200, {"slots": 8, "plans": []})
    device.store_example(4)
    assert device.api("GET", "/api/setlist")[1]["plans"] == [
        {"slot": 4, "title": "Rain on the Bottles"}
    ]

    assert device.api("POST", "/api/setlist/4/play") == (200, {"ok": True})
    info = wait_for_state(device, "playing")
    assert info["slot"] == 4
    assert device.api("POST", "/api/setlist/4/play") == (409, {"error": "already playing"})
    assert device.api("POST", "/api/stop") == (200, {"ok": True})
    wait_for_state(device, "idle", timeout_s=1)


def test_the_app_can_stop_the_rig(device):
    device.store_example(0)
    assert device.api("POST", "/api/estop") == (200, {"ok": True})
    assert device.api("GET", "/api/info")[1]["estopped"] is True
    assert device.api("POST", "/api/setlist/0/play") == (409, {"error": "emergency stop"})


def test_unknown_paths_and_wrong_methods(device):
    assert device.api("GET", "/api/nope") == (404, {"error": "no such path"})
    assert device.api("POST", "/api/info") == (405, {"error": "use GET"})
    assert device.api("GET", "/api/stop") == (405, {"error": "use POST"})


def test_wifi_setup(device):
    """A new board has no Wi-Fi: it serves its setup network until one is saved."""
    assert device.api("GET", "/api/info")[1]["network"] == "setup"
    assert device.api("GET", "/api/settings")[1] == {
        "wifi_ssid": "",
        "wifi_password_set": False,
        "pin_set": False,
        "dial": "",
        "dial_key_set": False,
        "servers": [],
    }
    home = {"wifi_ssid": "Home", "wifi_password": "correct horse", "servers": []}
    assert device.api("POST", "/api/settings", home) == (200, {"ok": True, "restart": True})
    assert device.api("GET", "/api/info")[1]["network"] == "station"  # restarted, joined
    servers = {"wifi_ssid": "Home", "servers": ["https://duet.example"]}
    assert device.api("POST", "/api/settings", servers) == (200, {"ok": True})  # no restart
    assert device.api("GET", "/api/settings")[1] == {
        "wifi_ssid": "Home",
        "wifi_password_set": True,  # kept, and never sent back
        "pin_set": False,
        "dial": "",
        "dial_key_set": False,
        "servers": ["https://duet.example"],
    }
    short = {"wifi_ssid": "Home", "wifi_password": "short", "servers": []}
    status, answer = device.api("POST", "/api/settings", short)
    assert status == 400 and "8-63 characters" in answer["error"]


def test_a_pin_guards_changes_over_http(device):
    """The rules are the core's (firmware test_a_pin_guards_changes); this is the header."""
    pin = {"wifi_ssid": "Home", "servers": [], "pin": "2468"}
    assert device.api("POST", "/api/settings", pin) == (200, {"ok": True, "restart": True})
    assert device.api("PUT", "/api/setlist/1", "x")[0] == 403
    assert device.api("PUT", "/api/setlist/1", "x", pin="9999") == (403, {"error": "wrong PIN"})
    assert device.api("POST", "/api/stop") == (200, {"ok": True})  # never needs it
    assert device.api("GET", "/api/settings")[1]["pin_set"] is True


def test_only_the_rigs_own_page_uses_the_api_over_http(device):
    """The rules are the core's (firmware test_only_the_rigs_own_page_uses_the_api); this
    is the Origin and Host headers."""
    device.store_example(1)
    other = device.api("POST", "/api/setlist/1/play", origin="https://evil.example")
    assert other == (403, {"error": "only the rig's own page may use its API"})
    assert device.api("GET", "/api/info")[1]["state"] == "idle"
    assert device.api("POST", "/api/stop", origin=device.http_url)[0] == 200


def test_a_bad_plan_file_is_refused_whole_and_a_plan_can_be_deleted(device):
    song = device.store_example(7)
    broken = song.text().replace('"t_us":', '"t_us":-1', 1)  # line 2: before 0
    refused = {"error": "bad plan line 2: time before the start"}
    assert device.api("PUT", "/api/setlist/7", broken) == (400, refused)
    stored = [{"slot": 7, "title": "Rain on the Bottles"}]
    assert device.api("GET", "/api/setlist")[1]["plans"] == stored  # the old one stays
    assert device.api("DELETE", "/api/setlist/7") == (200, {"ok": True})
    assert device.api("GET", "/api/setlist")[1]["plans"] == []


def test_a_midi_file_is_planned_on_a_board_with_orchestrator_lite(device, basic_device):
    rain = song_to_midi_bytes(load_song(EXAMPLE))
    assert device.api("PUT", "/api/setlist/2/midi?title=Rain%20%E2%99%AA", rain) == (
        200,
        {"ok": True, "warnings": []},
    )
    assert device.api("GET", "/api/setlist")[1]["plans"] == [{"slot": 2, "title": "Rain ♪"}]
    assert device.api("POST", "/api/setlist/2/play") == (200, {"ok": True})
    wait_for_state(device, "playing")
    assert "orchestrator-lite" in device.api("GET", "/api/info")[1]["hello"]["features"]

    assert basic_device.api("PUT", "/api/setlist/2/midi?title=Rain", rain) == (
        404,
        {"error": "this board cannot plan MIDI files: it has no Orchestrator Lite"},
    )
    assert "orchestrator-lite" not in basic_device.api("GET", "/api/info")[1]["hello"]["features"]
