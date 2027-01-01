"""Practice from the rig's page, on the server's side (duet.conductor.practices): the
server plays a duet from the repertoire on the native device while it listens to a
simulated pianist (/v1/live)."""

import json
import struct
import threading
import time
from contextlib import ExitStack, contextmanager, nullcontext
from math import nan

import numpy as np
import pytest
from fastapi.testclient import TestClient

from duet.conductor import live, microphone
from duet.conductor.microphone import heard_where, needs_ears
from duet.conductor.perform import LOOKAHEAD_US
from duet.conductor.practice import Practice
from duet.conductor.practice_log import PracticeLog
from duet.conductor.practices import BROWSER, RIG_MIC, VIRTUAL, Practices
from duet.conductor.rigs import LinkedRig
from duet.errors import Problem
from duet.instruments.lights import COLORS
from duet.instruments.profile import robot_profile
from duet.listener.listening import SimulatedPianist
from duet.listener.mic import MicKeys, MicListener
from duet.listener.rig_ears import HEARING, PageSound
from duet.protocol import Light
from duet.record import MODES, PlayedNote
from duet.songwriter.midi_io import piano_midi_file
from duet.studio.api.app import create_app
from duet.studio.api.codecs import new_store
from duet.studio.architecture import LATE_US
from helpers import ROOT, SIMULATED_PIANIST, TWO_NOTES, eventually, make_song, timed_midi


class Pianist:
    """The simulated pianist as a practice input, counting how often it was opened and
    closed: a real keyboard or microphone must be closed after every practice."""

    def __init__(self) -> None:
        self.opened = self.closed = 0

    @contextmanager
    def __call__(self, _robot):
        self.opened += 1
        try:
            yield SimulatedPianist(reaction_s=0.2)
        finally:
            self.closed += 1


def app_with(inputs):
    return create_app(store=new_store(), examples_dir=ROOT / "examples", live_inputs=inputs)


@pytest.fixture
def pianist() -> Pianist:
    return Pianist()


@pytest.fixture
def client(pianist):
    with TestClient(
        app_with({SIMULATED_PIANIST: pianist})
    ) as client:  # stops any practice at the end
        yield client


def rain(client) -> str:
    return client.get("/v1/songs", params={"q": "Rain on the Bottles"}).json()[0]["id"]


def two_notes(client) -> str:
    """two-notes.json, stored: for a test that needs only some song played to the end."""
    return client.post("/v1/songs", json=json.loads(TWO_NOTES.read_text())).json()["id"]


# A practice here is played at the fastest tempo a practice may have (twice the song's),
# so the suite waits half as long; a test that is about the tempo asks for its own.
FASTEST = 2.0


def practise(client, device, **request) -> dict:
    body = {"song_id": rain(client), "link": device.serial_url, "profile": "bottles-v1",
            "tempo": FASTEST}  # fmt: skip
    reply = client.post("/v1/live", json=body | request)
    assert reply.status_code == 201, reply.text
    return reply.json()


def until_over(client, practice_id: str, timeout_s: float = 30) -> dict:
    seen = []

    def over():
        seen.append(client.get(f"/v1/live/{practice_id}").json())
        return seen[-1]["state"] in ("done", "stopped", "failed")

    assert eventually(over, timeout_s, every_s=0.1), f"still {seen[-1]['state']}"
    return seen[-1]


def test_the_server_offers_its_inputs(client):
    assert client.get("/v1/live/inputs").json()["inputs"] == [SIMULATED_PIANIST, RIG_MIC]


def test_a_practice_waits_for_the_pianist_and_grades_them(client, device, pianist):
    # Two notes, so the whole practice takes a few seconds (the page's test plays the
    # whole example song: tests/test_web_servers.py).
    started = practise(
        client, device, mode="wait", input=SIMULATED_PIANIST, song_id=two_notes(client)
    )
    assert started["state"] in ("connecting", "playing")
    assert started["title"] == "Two notes"
    done = until_over(client, started["id"])
    assert done["state"] == "done", done["detail"]
    assert done["detail"].startswith("waited ")
    assert "notes" in done["detail"]  # the grade of what was heard
    assert (pianist.opened, pianist.closed) == (1, 1)  # the input is closed again


def test_one_practice_at_a_time_and_stop(client, device):
    first = practise(client, device, mode="play")
    busy = client.post(
        "/v1/live",
        json={"song_id": rain(client), "link": device.serial_url, "profile": "bottles-v1",
              "mode": "play"},
    )  # fmt: skip
    assert busy.status_code == 409 and busy.json()["code"] == "PRACTICE_BUSY"
    state = lambda: client.get(f"/v1/live/{first['id']}").json()["state"]  # noqa: E731
    assert eventually(lambda: state() == "playing", 10)  # stopped while it plays
    stopped = client.post(f"/v1/live/{first['id']}/stop").json()
    assert until_over(client, stopped["id"])["state"] == "stopped"
    second = practise(client, device, mode="play")  # the server and the rig are free again
    client.post(f"/v1/live/{second['id']}/stop")
    assert until_over(client, second["id"])["state"] == "stopped"


def test_a_stuck_practice_on_both_boards_is_waited_for_once(monkeypatch):
    """Taking over the two boards it holds waits ``TAKE_OVER_S`` for it, not that for each."""
    monkeypatch.setattr("duet.conductor.practices.TAKE_OVER_S", 0.5)
    practices, let_go = Practices({}), threading.Event()
    rig, robot = LinkedRig("tcp://rig:1"), robot_profile()
    stuck, following = (
        Practice(name, name, "play", rig, lights="tcp://piano:1") for name in ("stuck", "next")
    )
    practices._begin(stuck, robot, lambda _: let_go.wait())
    asked = time.monotonic()
    with pytest.raises(Problem, match="stuck"):
        practices._begin(following, robot, lambda _: None, take_over=True)
    assert 0.5 <= time.monotonic() - asked < 0.9
    let_go.set()


def test_a_practice_can_take_over_the_rig(client, device):
    """As Start on the Play page does: the practice that plays (here one waiting for a
    pianist who left) is stopped, and the new one plays."""
    first = practise(client, device, mode="wait", input=SIMULATED_PIANIST)
    second = practise(client, device, mode="play", take_over=True)
    assert client.get(f"/v1/live/{first['id']}").json()["state"] == "stopped"
    assert second["state"] in ("connecting", "playing")
    client.post(f"/v1/live/{second['id']}/stop")
    assert until_over(client, second["id"])["state"] == "stopped"


def test_what_cannot_start_says_why(client, device):
    duet = rain(client)
    base = {"song_id": duet, "link": device.serial_url, "profile": "bottles-v1"}
    no_input = client.post("/v1/live", json=base | {"mode": "follow"})
    assert no_input.status_code == 422 and no_input.json()["code"] == "LIVE_INVALID"
    assert SIMULATED_PIANIST in no_input.json()["detail"]  # it says what it offers
    assert no_input.json()["detail"].startswith("follow mode listens to the pianist")
    unknown = client.post("/v1/live", json=base | {"mode": "play", "input": "MIDI: gone"})
    assert unknown.status_code == 422 and unknown.json()["code"] == "LIVE_INVALID"
    assert unknown.json()["detail"].startswith("no input 'MIDI: gone' here (offered: ")
    bad_rig = client.post("/v1/live", json=base | {"mode": "play", "link": "http://x/"})
    assert bad_rig.status_code == 422
    assert client.get("/v1/live/nothing").status_code == 404


def test_a_rig_that_does_not_answer(client):
    started = client.post(
        "/v1/live",
        json={"song_id": rain(client), "link": "tcp://127.0.0.1:9", "profile": "bottles-v1",
              "mode": "play"},
    ).json()  # fmt: skip
    failed = until_over(client, started["id"])
    assert failed["state"] == "failed" and "tcp://127.0.0.1:9" in failed["detail"]


def test_an_input_that_cannot_be_opened_fails_only_that_practice(device):
    @contextmanager
    def busy(_robot):
        raise OSError("port in use")
        yield

    with TestClient(app_with({"MIDI: busy": busy})) as client:
        failed = until_over(client, practise(client, device, mode="wait", input="MIDI: busy")["id"])
        assert failed["state"] == "failed"
        assert failed["detail"] == "could not open MIDI: busy: port in use"
        again = practise(client, device, mode="play")  # the server is free for the next
        client.post(f"/v1/live/{again['id']}/stop")
        assert until_over(client, again["id"])["state"] in ("stopped", "done")


def test_a_practice_s_log_counts_from_its_start():
    """Each entry's ``at_ms`` is from the practice's start; a page's time maps back."""
    log = PracticeLog(started_us=5_000_000)
    log.heard(PlayedNote(pitch=60, t_us=5_250_400, velocity=80))
    log.heard(PlayedNote(pitch=62, t_us=5_500_000, dur_us=750_000))
    log.graded(0, "hit")
    assert log == [
        {"heard": {"pitch": 60, "at_ms": 250, "dur_ms": None}},
        {"heard": {"pitch": 62, "at_ms": 500, "dur_ms": 750}},
        {"graded": {"note": 0, "result": "hit"}},
    ]
    assert log.hub_us(250.4) == 5_250_400


def test_only_wait_and_follow_modes_need_ears():
    assert [mode for mode in MODES if needs_ears(mode)] == ["wait", "follow"]


def test_a_board_that_dialed_in_is_heard_on_the_hub():
    """A board dials a server over TLS, which leaves its ears no memory: it sends its
    sound, and the Hub hears the pianist in it."""
    assert heard_where("rig://piano-1", "rig") == "hub"
    assert heard_where("ws://10.0.0.7:8765", "rig") == "rig"
    assert heard_where("ws://10.0.0.7:8765", "hub") == "hub"
    assert heard_where("rig://piano-1", "basic-pitch") == "basic-pitch"


def test_a_piano_board_that_says_no_is_named_not_the_rig(client, device, basic_device):
    """The piano's own board shows the lights and hears the pianist; when it refuses,
    the failure names it, not the rig that plays the bottles."""
    piano = basic_device.serial_url
    basic_device.api("POST", "/api/estop")  # it refuses its lights from now on
    started = practise(client, device, mode="follow", input=RIG_MIC, lights=piano)
    failed = until_over(client, started["id"])
    assert failed["state"] == "failed"
    assert failed["detail"].startswith(f"the piano rig at {piano}: device refused seq ")
    assert failed["detail"].endswith("error: emergency stop")


def test_a_rig_s_page_is_offered_its_microphone_but_not_a_page_s_keys(client):
    offered = client.get("/v1/live/inputs").json()
    assert offered["inputs"][-1] == offered["rig_microphone"] == RIG_MIC
    assert "Browser" not in offered["inputs"]


def test_the_inputs_name_a_page_s_keys_and_the_virtual_pianist(client):
    """The Play page asks for these by the names the site gives them."""
    offered = client.get("/v1/live/inputs").json()
    assert (offered["browser"], offered["virtual"]) == (BROWSER, VIRTUAL)


def test_a_page_follows_the_rig_and_plays_the_piano_part(client, device):
    """The page's side of a practice: it hears what the rig's hardware does and presses
    the pianist's keys, and the server waits for them (wait mode, input "Browser"); a key
    is heard when the page says it was pressed (here, as C4's "play now" light came on)."""
    started = practise(client, device, mode="wait", input="Browser", song_id=two_notes(client))
    rig, views = [], []
    with client.websocket_connect(f"/v1/live/{started['id']}/stream") as page:
        pressed, start_ms = None, None
        while not views or views[-1]["state"] not in ("done", "stopped", "failed"):
            message = page.receive_json()
            if "planned" in message:
                start_ms = message["planned"]["start_ms"]
            if "rig" in message:
                rig.append(message["rig"])
                event = message["rig"]
                if play_now(event) and not pressed:
                    page.send_text('{"oops": 1}')  # not a key: ignored
                    page.send_json({"press": 60, "at_ms": event["at_ms"]})
                    pressed = event["at_ms"]
            elif "practice" in message:
                views.append(message["practice"])
    kinds = {event["kind"] for event in rig}
    assert {"move", "stop", "strike", "led"} <= kinds  # homing, the bot's notes, the lights
    homing = next(event for event in rig if event["kind"] == "move")
    assert homing["to"] < 0 and homing["speed"] > 0  # toward the motor end
    assert [event["at_ms"] for event in rig] == sorted(event["at_ms"] for event in rig)
    assert views[-1]["state"] == "done", views[-1]["detail"]
    assert views[-1]["detail"].startswith("waited ")  # it waited for the page's key
    (key,) = client.app.state.ctx.live.get(started["id"]).record.played
    assert abs(start_ms + key.t_us / 1000 - pressed) <= 1  # the record's times: from bar 1


def test_the_server_offers_the_rig_it_plays_on(device):
    from duet.studio.api.context import ServerRig

    plain = TestClient(app_with({}))
    assert plain.get("/v1/live/rig").status_code == 404
    rig = ServerRig(LinkedRig(device.serial_url), "bottles-v1")
    app = create_app(store=new_store(), examples_dir=ROOT / "examples", live_inputs={}, rig=rig)
    offered = TestClient(app).get("/v1/live/rig").json()
    assert offered["link"] == device.serial_url and offered["profile"] == "bottles-v1"
    assert offered["rig"]["bottles"] and offered["piano"]["leds"] > 0  # enough to draw it
    keys = offered["piano"]["keys"]  # each key's lit part and its LEDs, low to high
    assert len(keys) == 88 and keys[0]["leds"] == [0, 3] and keys[-1]["leds"] == [173, 3]


def test_a_stop_while_the_rig_homes_ends_the_practice_at_once(client):
    import native_device

    far = native_device.start(start_steps=40_000)  # ten seconds from home
    try:
        started = practise(client, far, mode="play")
        assert eventually(
            lambda: client.get(f"/v1/live/{started['id']}").json()["state"] == "playing", 10
        )
        stopped_at = time.monotonic()
        client.post(f"/v1/live/{started['id']}/stop")
        assert until_over(client, started["id"])["state"] == "stopped"
        assert time.monotonic() - stopped_at < 3  # not after the homing
    finally:
        far.stop()


def waiting_for_keys(client, device) -> dict:
    """A practice of two-notes.json that waits for the page's keys (input "Browser")."""
    return practise(client, device, mode="wait", input="Browser", song_id=two_notes(client))


def stream(client, started: dict):
    return client.websocket_connect(f"/v1/live/{started['id']}/stream")


def play_now(event: dict) -> bool:
    """Whether a rig report is a key's "play now" light, not its dim early light."""
    return event.get("kind") == "led" and tuple(event["rgb"]) == COLORS[Light.PLAY]


def until_lit(page) -> float:
    """When the strip lights the first key to play now."""
    while True:
        event = page.receive_json().get("rig", {})
        if play_now(event):
            return event["at_ms"]


def until_ended(page) -> dict:
    """The practice as the stream says it ended."""
    while True:
        view = page.receive_json().get("practice")
        if view and view["state"] in ("done", "stopped", "failed"):
            return view


def test_a_page_that_goes_away_stops_its_practice(client, device):
    """The page plays the piano part: closed, and not back within the grace, nobody will
    press the keys it waits for."""
    client.app.state.ctx.followers.grace_s = 1.0
    started = waiting_for_keys(client, device)
    with stream(client, started) as page:
        page.receive_json()  # it is following; then it closes
    time.sleep(0.5)
    assert client.get(f"/v1/live/{started['id']}").json()["state"] != "stopped"  # the grace
    assert until_over(client, started["id"])["state"] == "stopped"


def test_a_page_whose_stream_drops_follows_again_and_plays_on(client, device):
    """A phone's network drops the stream mid practice: the page opens it again within
    the grace, and its keys, now pressed over the new stream, finish the practice."""
    client.app.state.ctx.followers.grace_s = 2.0
    started = waiting_for_keys(client, device)
    with stream(client, started) as page:
        until_lit(page)  # it plays; then the stream drops
    time.sleep(0.5)
    with stream(client, started) as page:
        page.send_json({"press": 60, "at_ms": until_lit(page)})
        ended = until_ended(page)
    assert ended["state"] == "done", ended["detail"]


def test_a_key_pressed_in_the_count_in_is_not_waited_for_again(client, device):
    """Wait mode: the one key, pressed during the count-in, finishes the practice (a key
    too early was once dropped, and the rig waited on for it)."""
    started = waiting_for_keys(client, device)
    with stream(client, started) as page:
        while page.receive_json().get("rig", {}).get("kind") != "led":  # the count-in
            pass
        page.send_json({"press": 60})
        ended = until_ended(page)
    assert ended["state"] == "done", ended["detail"]


def test_each_app_has_its_own_followers():
    """Who follows a practice is the app's: a stream following one app's practice is
    not heard by another's, though their practices share an id."""
    one, other = app_with({}).state.ctx.followers, app_with({}).state.ctx.followers
    stream = object()
    one.follow("practice", stream)
    assert one.heard("practice", stream) and not other.heard("practice", stream)


def test_only_the_latest_stream_s_keys_are_heard(client, device):
    """A stream the page left for a new one (its drop not yet noticed): its keys are not
    heard, and its going away late stops nothing."""
    client.app.state.ctx.followers.grace_s = 0.2
    started = waiting_for_keys(client, device)
    practice = client.app.state.ctx.live.get(started["id"])
    with ExitStack() as old:
        stale = old.enter_context(stream(client, started))
        stale.receive_json()
        with stream(client, started) as page:
            lit_ms = until_lit(page)
            stale.send_json({"press": 60, "at_ms": lit_ms})
            time.sleep(0.5)
            assert not [m for m in practice.log if "heard" in m]
            old.close()
            time.sleep(0.5)  # past the grace
            assert practice.state == "playing"
            page.send_json({"press": 60})
            ended = until_ended(page)
    assert ended["state"] == "done", ended["detail"]
    assert len(practice.record.played) == 1


def test_a_page_that_comes_late_still_hears_everything(client, device):
    """The stream sends every report the rig made, and the end, even once it is over."""
    started = practise(client, device, mode="play", song_id=two_notes(client))
    done = until_over(client, started["id"])
    with client.websocket_connect(f"/v1/live/{started['id']}/stream") as page:
        messages = []
        while not messages or "practice" not in messages[-1]:
            messages.append(page.receive_json())
    practice = client.app.state.ctx.live.get(started["id"])
    assert messages[:-1] == practice.log and practice.rig
    assert {key for m in messages[:-1] for key in m} == {
        "sent",
        "reply",
        "rig",
        "planned",
        "timing",
    }
    assert messages[-1]["practice"]["state"] == done["state"]


def test_a_page_that_follows_again_hears_the_log_from_where_it_was(client, device):
    """Opened ``?from=N`` (a page whose stream dropped, with N entries heard), the stream
    sends the log from entry N, then the practice's state."""
    started = practise(client, device, mode="play", song_id=two_notes(client))
    until_over(client, started["id"])
    log = client.app.state.ctx.live.get(started["id"]).log
    with client.websocket_connect(f"/v1/live/{started['id']}/stream?from=5") as page:
        messages = []
        while not messages or "practice" not in messages[-1]:
            messages.append(page.receive_json())
    assert len(log) > 5 and messages[:-1] == log[5:]


def test_a_page_follows_every_message_the_hub_sends_the_rig(client, device):
    """As they are written: the homing first, the song's commands each due about half a
    second ahead, the park last; each acknowledged by the rig, and the heartbeats too."""
    started = practise(client, device, mode="play", song_id=two_notes(client))
    messages = follow(client, started)
    assert messages[-1]["practice"]["state"] == "done"
    sent = [m["sent"] for m in messages if "sent" in m]
    told = [s["message"] for s in sent]
    assert [s["hub_us"] for s in sent] == sorted(s["hub_us"] for s in sent)
    commands = [m for m in told if m["type"] not in ("heartbeat", "time_ping")]
    assert [m["seq"] for m in commands] == sorted({m["seq"] for m in commands})  # once each
    gateway = client.app.state.ctx.live.get(started["id"]).gateways[0]
    assert [m["type"] for m in commands] == [m.type for _, m in gateway.sent]  # all of them
    assert commands[0]["type"] == "home" and commands[-1]["type"] == "ready_at"  # the park
    assert {"ring_at", "ready_at", "note_at"} <= {m["type"] for m in commands}  # listen: no lights
    assert {"heartbeat", "time_ping"} <= {m["type"] for m in told}
    park = next(s for s in reversed(sent) if s["message"]["type"] == "ready_at")
    assert park["message"]["t_us"] - park["hub_us"] == pytest.approx(LOOKAHEAD_US, abs=20_000)
    acked = {m["reply"]["message"]["seq"] for m in messages if "reply" in m}
    assert {m["seq"] for m in commands} <= acked


def follow(client, started) -> list[dict]:
    """Every message a page following the practice is sent, to its end."""
    with client.websocket_connect(f"/v1/live/{started['id']}/stream") as page:
        messages = [page.receive_json()]
        over = ("done", "stopped", "failed")
        while "practice" not in messages[-1] or messages[-1]["practice"]["state"] not in over:
            messages.append(page.receive_json())
    return messages


def test_the_stream_carries_the_song_as_played_and_when(client, device):
    """For the page's score: once, before the count-in, the song as the rig plays it (its
    planned notes, from bar 1 beat 1), when bar 1 starts, then where the practice is in
    the song. The bottles sound when the plan said they would."""
    started = practise(client, device, mode="play", tempo=1.0)  # the song's own tempo
    messages = follow(client, started)
    (planned,) = [m["planned"] for m in messages if "planned" in m]
    song = json.loads((ROOT / "examples" / "rain-on-the-bottles.json").read_text())
    assert planned["bars"] == 4 and planned["beats_per_bar"] == 3
    assert planned["bar_ms"] == pytest.approx(3 * 60_000 / 84)
    assert planned["sections"] == [{"name": "A", "bars": [1, 4]}]  # as the song has them
    assert planned["parts"]["pianist"] == {"instrument": "piano-88", "performer": "bot"}  # listen
    notes = planned["notes"]
    assert len(notes) == len(song["events"]) and notes[0]["at_ms"] == 0
    assert all(n["dur_ms"] > 0 for n in notes)
    before = messages[: messages.index({"planned": planned})]
    assert not [m for m in before if "sent" in m and m["sent"]["message"]["type"] == "ring_at"]
    (timing,) = [m["timing"] for m in messages if "timing" in m]  # listen: in time throughout
    assert timing == {"at_ms": planned["start_ms"], "score_ms": 0, "rate": 1.0}
    struck = [m["rig"]["at_ms"] for m in messages if "rig" in m and m["rig"]["kind"] == "strike"]
    bottles = [n["at_ms"] for n in notes if n["part"] == "robot"]
    for at, due in zip(struck, bottles, strict=True):  # each strike: its latency before
        assert at == pytest.approx(planned["start_ms"] + due, abs=80)


def test_the_song_planned_before_a_practice_is_the_one_it_plays(client, device):
    """For the page's score before Start (POST /v1/live/planned): the stream's
    ``planned``, at the tempo asked, without when it starts; nothing connects."""
    asked = {"song_id": two_notes(client), "profile": "bottles-v1", "tempo": FASTEST,
             "input": SIMULATED_PIANIST}  # fmt: skip
    ahead = client.post("/v1/live/planned", json=asked)
    assert ahead.status_code == 200, ahead.text
    played = practise(
        client, device, mode="wait", input=SIMULATED_PIANIST, song_id=asked["song_id"]
    )
    messages = follow(client, played)
    (planned,) = [m["planned"] for m in messages if "planned" in m]
    assert ahead.json() == {k: v for k, v in planned.items() if k != "start_ms"}
    assert ahead.json()["parts"]["pianist"]["performer"] == "human"  # heard: theirs to play
    unheard = client.post("/v1/live/planned", json=asked | {"input": None}).json()
    assert unheard["parts"]["pianist"]["performer"] == "bot"  # the rig plays it, as it would
    assert client.post("/v1/live/planned", json={"tempo": 1}).status_code == 422  # no song


def test_the_song_planned_before_a_practice_is_on_the_carriage_it_would_play_on(
    client, monkeypatch
):
    """As POST /v1/live picks it: without a link, the site's own rig, whatever profile is
    asked; a link without its profile, refused; a plan that cannot be built, unplayable."""
    asked = {"song_id": rain(client), "input": SIMULATED_PIANIST}
    own = client.post("/v1/live/planned", json=asked).json()
    assert client.post("/v1/live/planned", json=asked | {"profile": "glock-v1"}).json() == own
    linked = client.post("/v1/live/planned", json=asked | {"link": "tcp://127.0.0.1:9"})
    assert (linked.status_code, linked.json()["code"]) == (422, "LIVE_INVALID")

    def unbuildable(score, instruments):
        raise ValueError("key 200 is not on the keyboard")

    monkeypatch.setattr("duet.studio.api.trial.build_plan", unbuildable)
    refused = client.post("/v1/live/planned", json=asked)
    assert (refused.status_code, refused.json()["code"]) == (422, "SONG_UNPLAYABLE")


def brahms(client) -> str:
    return client.get("/v1/songs", params={"q": "Brahms"}).json()[0]["id"]


# the piano board's strip over a 25-key keyboard, C3-C5, as its page sets it up
TWENTY_FIVE_KEYS = {"low": 48, "high": 72, "strip_key": 48}


def test_a_practice_on_a_smaller_piano_fits_the_part_onto_its_keys(client, device, piano_device):
    """The piano board set up for a 25-key keyboard (C3-C5): a song whose piano part goes
    up to G5 is played an octave down, to the end, and its stream says so; the score
    planned before Start with the board's description (POST /v1/live/planned) is the
    one played."""
    assert piano_device.api("POST", "/api/piano", TWENTY_FIVE_KEYS)[0] == 200
    lights = piano_device.serial_url
    board = client.post("/v1/live/board", json={"link": lights}).json()["board"]
    high = json.loads(TWO_NOTES.read_text())
    high["events"][2]["pitch"] = "G5"  # the pianist's key, above the board's C5
    song_id = client.post("/v1/songs", json=high).json()["id"]
    asked = {"song_id": song_id, "link": device.serial_url, "profile": "bottles-v1",
             "tempo": FASTEST, "lights": lights}  # fmt: skip
    ahead = client.post("/v1/live/planned", json=asked | {"board": board}).json()
    messages = follow(client, practise(client, device, **asked, mode="play"))
    assert messages[-1]["practice"]["state"] == "done", messages[-1]["practice"]["detail"]
    (planned,) = [m["planned"] for m in messages if "planned" in m]
    assert planned["fit"] == [
        {"part": "pianist", "octaves": -1, "folded": 0, "dropped": 0, "keys": ["C3", "C5"]}
    ]
    assert {n["pitch"] for n in planned["notes"] if n["part"] == "pianist"} <= set(range(48, 73))
    assert ahead == {k: v for k, v in planned.items() if k != "start_ms"}


def test_the_song_planned_for_a_board_is_fitted_onto_its_piano_s_keys(client):
    """POST /v1/live/planned with the board's description, as POST /v1/live/board gives
    it: the pianist's notes on its piano's keys, and how they were fitted; without one,
    the keyboard profile's 88 keys, and nothing fitted."""
    strip = {"count": 101, "strip_key": 48, "nudge_mm": 0, "leds_per_m": 332,
             "white_key_mm": 19.5, "low": 48, "high": 72}  # fmt: skip
    board = {"channels": {"led_strip": 0, "midi_out": 1, "microphone": 2}, "strip": strip}
    asked = {"song_id": brahms(client), "input": SIMULATED_PIANIST}
    full = client.post("/v1/live/planned", json=asked).json()
    small = client.post("/v1/live/planned", json=asked | {"board": board}).json()
    assert full["fit"] == [] and small["fit"][0]["octaves"] == -1
    pitches = [(n["at_ms"], n["pitch"]) for n in full["notes"] if n["part"] == "pianist"]
    assert [(n["at_ms"], n["pitch"] + 12) for n in small["notes"] if n["part"] == "pianist"] == (
        pitches
    )
    narrow = asked | {"board": board | {"strip": strip | {"high": 58}}}
    refused = client.post("/v1/live/planned", json=narrow)
    assert (refused.status_code, refused.json()["code"]) == (422, "LIVE_INVALID")


def test_the_song_planned_for_the_site_s_piano_of_a_size_is_on_its_keys(client):
    """POST /v1/live/planned with ``piano``, the site's piano of a size: on its 25 keys
    (C3-C5) Brahms' Lullaby, up to G5, is fitted onto them; on its 88, as written, as with
    none. A size the site has not is refused."""
    asked = {"song_id": brahms(client), "input": SIMULATED_PIANIST}
    full = client.post("/v1/live/planned", json=asked).json()
    small = client.post("/v1/live/planned", json=asked | {"piano": "piano-25"}).json()
    assert small["fit"] == [
        {"part": "pianist", "octaves": -1, "folded": 0, "dropped": 0, "keys": ["C3", "C5"]}
    ]
    assert {n["pitch"] for n in small["notes"] if n["part"] == "pianist"} <= set(range(48, 73))
    assert client.post("/v1/live/planned", json=asked | {"piano": "piano-88"}).json() == full
    refused = client.post("/v1/live/planned", json=asked | {"piano": "bottles-v1"})
    assert refused.status_code == 422


def test_the_site_s_piano_of_a_size_is_refused_with_a_board_that_lights_the_keys(client):
    """With the piano's own board (``lights``) the keys are its piano's: ``piano``, the
    site's, is LIVE_INVALID, also where none of its keys are the board's (a board over
    A0-A2, the 25 keys C3-C5), before a practice connects to anything."""
    strip = {"count": 101, "strip_key": 21, "nudge_mm": 0, "leds_per_m": 332,
             "white_key_mm": 19.5, "low": 21, "high": 45}  # fmt: skip
    board = {"channels": {"led_strip": 0, "midi_out": 1, "microphone": 2}, "strip": strip}
    asked = {"song_id": brahms(client), "input": SIMULATED_PIANIST,
             "lights": "tcp://127.0.0.1:9"}  # fmt: skip
    own = client.post("/v1/live/planned", json=asked | {"board": board})
    assert own.status_code == 200, own.text
    assert own.json()["fit"][0]["keys"] == ["A0", "A2"]
    sized = asked | {"piano": "piano-25"}
    for refused in (
        client.post("/v1/live/planned", json=sized | {"board": board}),
        client.post("/v1/live", json=sized | {"mode": "play"}),
    ):
        assert (refused.status_code, refused.json()["code"]) == (422, "LIVE_INVALID")


def test_a_practice_on_the_site_s_25_keys_plays_the_part_on_them(client, device):
    """A practice with ``piano`` "piano-25" plays the part fitted onto C3-C5 to the end,
    as POST /v1/live/planned planned it."""
    high = json.loads(TWO_NOTES.read_text())
    high["events"][2]["pitch"] = "G5"  # the pianist's key, above C5
    song_id = client.post("/v1/songs", json=high).json()["id"]
    asked = {"song_id": song_id, "tempo": FASTEST, "input": VIRTUAL, "piano": "piano-25"}
    messages = follow(client, practise(client, device, **asked, mode="play"))
    assert messages[-1]["practice"]["state"] == "done", messages[-1]["practice"]["detail"]
    (planned,) = [m["planned"] for m in messages if "planned" in m]
    assert planned["fit"][0]["keys"] == ["C3", "C5"]
    assert {n["pitch"] for n in planned["notes"] if n["part"] == "pianist"} <= set(range(48, 73))


def test_a_practice_plays_at_the_tempo_asked(client, device):
    """Twice the song's tempo (120 bpm, 2 beats a bar): each bar half as long; past what
    the page offers, refused."""
    messages = follow(client, practise(client, device, mode="play", song_id=two_notes(client)))
    (planned,) = [m["planned"] for m in messages if "planned" in m]  # at FASTEST
    assert planned["bar_ms"] == pytest.approx(2 * 60_000 / 120 / FASTEST)
    for tempo in (0.1, 3):
        asked = {"song_id": rain(client), "mode": "play", "tempo": tempo}
        assert client.post("/v1/live", json=asked).status_code == 422


def test_in_wait_mode_the_stream_says_when_the_rig_waits_and_grades_each_note(client, device):
    started = practise(
        client, device, mode="wait", input=SIMULATED_PIANIST, song_id=two_notes(client)
    )
    messages = follow(client, started)
    planned = next(m["planned"] for m in messages if "planned" in m)
    timings = [m["timing"] for m in messages if "timing" in m]
    # in time from bar 1; held at the pianist's C4 (bar 1 beat 1) until it is played (the
    # simulated pianist: 0.2 s after its light), then on from there
    assert [(t["score_ms"], t["rate"]) for t in timings] == [(0, 1.0), (0, 0.0), (0, 1.0)]
    assert timings[0]["at_ms"] == timings[1]["at_ms"] == planned["start_ms"]
    assert timings[2]["at_ms"] - planned["start_ms"] == pytest.approx(200, abs=60)
    view = messages[-1]["practice"]
    assert [(g["pitch"], g["bar"], g["result"]) for g in view["grades"]] == [(60, 1, "hit")]
    # each grade streams once, as soon as it is final: here, as the key is heard
    streamed = [m["graded"]["result"] for m in messages if "graded" in m]
    assert streamed == [g["result"] for g in view["grades"]]
    # the pianist's key, as the Hub heard it, when it was played (the record's time: from
    # bar 1)
    (heard,) = [m["heard"] for m in messages if "heard" in m]
    (key,) = client.app.state.ctx.live.get(started["id"]).record.played
    assert heard["pitch"] == key.pitch == 60
    assert heard["at_ms"] == pytest.approx(planned["start_ms"] + key.t_us / 1000, abs=1)


def test_a_key_heard_at_the_very_end_is_in_the_log_before_the_practice_ends():
    """The practice ends (``overheard``, then its final state) only once every key its
    input heard is logged: a page following it stops at the end, and must not miss one."""
    from types import SimpleNamespace

    from duet.record import PlayedNote

    practice = Practice("p", "Two notes", "wait", LinkedRig("tcp://rig:1"))
    keys = SimpleNamespace(played=[])
    practice.hearing(keys)
    keys.played.append(PlayedNote(practice.clock.now_us(), 60))  # in its last moment
    practice.overheard()
    assert [e["heard"]["pitch"] for e in practice.log] == [60]


def test_a_grade_a_late_key_changes_is_said_again():
    """A key pressed in time, that reaches the Hub once its note is graded missed: the
    stream corrects the grade, so it ends as the practice's grades have it."""
    from types import SimpleNamespace

    from duet.record import Expected, PlayedNote
    from duet.teacher.grading import graded_for_good

    due = 1_000_000

    def grader(_perf, played, mode, now_us):
        return graded_for_good({Expected(due, 60, 1): 0}, played, mode, 500_000, now_us)

    practice = Practice("p", "One note", "play", LinkedRig("tcp://rig:1"), grader=grader)
    practice._perf = SimpleNamespace(due_us={})  # planned
    on_time = [PlayedNote(due, 60)]
    practice._grade([], due + 310_000)
    practice._grade(on_time, due + 350_000)
    practice._grade(on_time, due + 900_000)  # nothing new: not said again
    assert [e["graded"]["result"] for e in practice.log] == ["missed", "hit"]


@pytest.mark.timing
def test_the_stream_says_when_the_rig_did_each_thing(client, device):
    """Each hardware report, ``done_ms`` when the rig did it (its clock read on the Hub's):
    each strike when the Hub sent it to be done, and reported a moment later."""
    started = practise(client, device, mode="play")
    messages = follow(client, started)
    latency_ms = client.app.state.ctx.live.get(started["id"]).gateways[0].said.latency_ms
    rig = [m["rig"] for m in messages if "rig" in m]
    assert all(-1 < r["at_ms"] - r["done_ms"] < 50 for r in rig)  # at_ms: whole ms
    due = [
        s["at_ms"] + (s["message"]["t_us"] - s["hub_us"]) / 1000 - latency_ms
        for s in (m["sent"] for m in messages if "sent" in m)
        if s["message"]["type"] == "ring_at"
    ]
    done = [r["done_ms"] for r in rig if r["kind"] == "strike"]
    assert done == pytest.approx(due, abs=LATE_US / 1000)


def test_after_a_practice_the_carriage_is_parked_near_home(client, device):
    """At full speed, once the song is over: the next practice's homing, a slow creep
    toward the sensor, then starts beside it rather than across the rail."""
    started = practise(client, device, mode="play", song_id=two_notes(client))
    assert until_over(client, started["id"])["state"] == "done"
    practice = client.app.state.ctx.live.get(started["id"])
    moves = [r for r in practice.rig if r["kind"] == "move"]
    assert (
        moves[-1]["to"] == robot_profile().notes[0].steps and moves[-1]["speed"] > 4000
    )  # faster than homing


def test_in_listen_mode_the_rig_plays_the_piano_part_too(client, device):
    """Nobody plays: the piano part is heard, through the rig's MIDI out."""
    started = practise(client, device, mode="play", song_id=two_notes(client))
    assert until_over(client, started["id"])["state"] == "done"
    practice = client.app.state.ctx.live.get(started["id"])
    assert [r for r in practice.rig if r["kind"] == "midi" and r["bytes"][0] & 0xF0 == 0x90]


@pytest.mark.parametrize("mode", ["play", "wait"])
def test_the_virtual_pianist_plays_the_piano_part_and_is_graded_like_a_person(client, device, mode):
    """The Hub plays the pianist's part as their keys: the rig plays only its own part."""
    started = practise(client, device, mode=mode, input=VIRTUAL, song_id=two_notes(client))
    messages = follow(client, started)
    view = messages[-1]["practice"]
    assert view["state"] == "done"
    assert {g["result"] for g in view["grades"]} == {"hit"}
    assert len([m for m in messages if "graded" in m]) == len(view["grades"])
    practice = client.app.state.ctx.live.get(started["id"])
    notes_on = [r for r in practice.rig if r["kind"] == "midi" and r["bytes"][0] & 0xF0 == 0x90]
    assert notes_on == []  # the piano: not the rig's


def test_show_next_lights_the_next_keys_on_the_strip_and_the_end_lights_it_all(client, device):
    """``show_next``: the strip shows the pianist's next keys in their own colour; and once
    the song has ended, the rig flashes the whole strip, before the practice ends."""
    started = practise(client, device, mode="wait", input=VIRTUAL, show_next=True)  # many keys
    assert until_over(client, started["id"])["state"] == "done"
    practice = client.app.state.ctx.live.get(started["id"])
    shown = [tuple(r["rgb"]) for r in practice.rig if r["kind"] == "led"]
    assert COLORS[Light.NEXT] in shown
    assert shown[-6:] == [COLORS[Light.FINISH], (0, 0, 0)] * 3


def test_without_show_next_no_key_is_lit_as_next(client, device):
    started = practise(client, device, mode="play", input=VIRTUAL, song_id=two_notes(client))
    assert until_over(client, started["id"])["state"] == "done"
    sent = client.app.state.ctx.live.get(started["id"]).gateways[0].sent
    assert not [m for _, m in sent if getattr(m, "light", None) == Light.NEXT]


def test_without_a_link_a_practice_plays_on_the_server_s_rig_as_it_is_now(device):
    """The page sends no link: the server's rig gets a new port each time the server
    starts, and a page left open from before would send the old one."""
    from duet.studio.api.context import ServerRig

    app = app_with({})
    with TestClient(app) as client:
        app.state.ctx.rig = ServerRig(
            LinkedRig(device.serial_url), "bottles-v1"
        )  # after the page loaded
        asked = {"song_id": two_notes(client), "mode": "play", "tempo": FASTEST}
        reply = client.post("/v1/live", json=asked)
        assert reply.status_code == 201, reply.text
        assert until_over(client, reply.json()["id"])["state"] == "done"
    plain = TestClient(app_with({}))
    nowhere = plain.post("/v1/live", json={"song_id": rain(plain), "mode": "play"})
    assert nowhere.status_code == 404  # no link, and no rig of its own


def test_a_song_that_is_not_stored_plays_and_stays_unstored(client, device):
    """A song sent with the practice (as POST /v1/songs/try gives it) is played as a
    stored one is, and the repertoire is as it was."""
    two_notes = json.loads(TWO_NOTES.read_text())
    stored = client.get("/v1/songs?limit=100").json()
    body = {"song": two_notes, "link": device.serial_url, "profile": "bottles-v1", "mode": "play"}
    started = client.post("/v1/live", json=body)
    assert started.status_code == 201, started.text
    assert started.json()["title"] == "Two notes"
    assert until_over(client, started.json()["id"])["state"] == "done"
    assert client.get("/v1/songs?limit=100").json() == stored


def test_a_practice_plays_one_song_and_one_it_can(client, device):
    two_notes = json.loads(TWO_NOTES.read_text())
    base = {"link": device.serial_url, "profile": "bottles-v1", "mode": "play"}
    for songs in ({}, {"song_id": rain(client), "song": two_notes}):
        answer = client.post("/v1/live", json=base | songs)
        assert answer.status_code == 422
        assert "a practice plays one song: give song_id or song" in answer.text
    chords = [{"part": "robot", "bar": 1, "beat": 1.0, "dur": 1.0, "pitch": p}
              for p in ("C5", "E5", "G5")]  # fmt: skip
    unplayable = two_notes | {"events": two_notes["events"] + chords}
    refused = client.post("/v1/live", json=base | {"song": unplayable})
    assert refused.json()["code"] == "SONG_UNPLAYABLE"
    assert refused.json()["detail"] == (
        "the robot part would lose 3 of 5 notes (60%) to fit the rig; at most 20%"
    )
    assert not client.app.state.ctx.live.busy  # nothing started


def test_a_song_sent_with_a_practice_that_has_no_plan_is_refused_not_started(
    client, device, monkeypatch
):
    def unbuildable(score, instruments):
        raise ValueError("key 200 is not on the keyboard")

    monkeypatch.setattr("duet.studio.api.trial.build_plan", unbuildable)
    base = {"link": device.serial_url, "profile": "bottles-v1", "mode": "play"}
    refused = client.post("/v1/live", json=base | {"song": json.loads(TWO_NOTES.read_text())})
    assert (refused.status_code, refused.json()["code"]) == (422, "SONG_UNPLAYABLE")
    assert not client.app.state.ctx.live.busy  # nothing started


def outer_bottles(tempo: float) -> dict:
    """The first bottle and the last in turn, 24 times, 8 to the beat."""
    beats = [(1 + i // 32, 1 + i % 32 / 8) for i in range(24)]
    robot = [(bar, beat, 0.0625, ("C5", "C6")[i % 2]) for i, (bar, beat) in enumerate(beats)]
    return make_song(robot=robot, pianist=[(1, 1, 1, "C4")], tempo=tempo).to_dict()


@pytest.mark.parametrize("stored", [False, True])
def test_whether_the_rig_can_play_a_song_is_asked_at_the_tempo_it_is_practised_at(client, stored):
    """The same speed, however it is come to, gives the same answer and the same notes; a
    stored song's as one's sent."""

    def planned(written: float, share: float):
        song = outer_bottles(written)
        sent = (
            {"song_id": client.post("/v1/songs", json=song).json()["id"]}
            if stored
            else {"song": song}
        )
        asked = {"tempo": share, "input": VIRTUAL, "link": "tcp://rig:1", "profile": "bottles-v1"}
        return client.post("/v1/live/planned", json=sent | asked)

    for written, share in ((60, 1), (30, 2)):  # a carriage crosses the rail too slowly
        refused = planned(written, share)
        assert (refused.status_code, refused.json()["code"]) == (422, "SONG_UNPLAYABLE")
    for written, share in ((30, 1), (60, 0.5)):
        notes = planned(written, share).json()["notes"]
        assert len([n for n in notes if n["part"] == "robot"]) == 24


@pytest.mark.parametrize(
    "pianist",
    [[], [(1, 1, 1, "C0"), (2, 1, 1, "C4")]],
    ids=["no notes", "a note off the keys, which the practice moves onto them"],
)
def test_a_stored_song_is_planned_whatever_its_piano_part(client, pianist):
    song = make_song(robot=[(1, 1, 1, "C5")], pianist=pianist).to_dict()
    asked = {"song_id": client.post("/v1/songs", json=song).json()["id"], "input": VIRTUAL}
    asked |= {"link": "tcp://rig:1", "profile": "bottles-v1"}
    planned = client.post("/v1/live/planned", json=asked)
    assert planned.status_code == 200, planned.text


def test_a_practice_starts_at_once_while_the_status_bar_asks_the_rig():
    """Asking the rig who it is (GET /v1/deployed) holds no practice up: one started
    meanwhile starts at once, and connects once the asking is over (a rig takes one Hub
    at a time). The rig here never answers, so the asking takes its whole timeout."""
    import socket
    import threading

    from duet.conductor.rigs import GREET_TIMEOUT_S, LinkedRig
    from duet.studio.api.context import ServerRig

    server = socket.create_server(("127.0.0.1", 0))
    events = []

    def drain(conn, n):
        with conn:
            while conn.recv(1024):
                pass
        events.append(("closed", n))

    def serve():
        for n in range(2):
            conn, _ = server.accept()
            events.append(("open", n))
            threading.Thread(target=drain, args=(conn, n), daemon=True).start()

    threading.Thread(target=serve, daemon=True).start()
    rig = ServerRig(LinkedRig(f"tcp://127.0.0.1:{server.getsockname()[1]}"), "bottles-v1")
    app = create_app(store=new_store(), examples_dir=ROOT / "examples", live_inputs={}, rig=rig)
    with TestClient(app) as client, server:
        asking = threading.Thread(target=client.get, args=("/v1/deployed",))
        asking.start()
        assert eventually(lambda: ("open", 0) in events, 5)
        began = time.monotonic()
        started = client.post("/v1/live", json={"song_id": rain(client), "mode": "play"})
        assert started.status_code == 201, started.text
        assert time.monotonic() - began < GREET_TIMEOUT_S / 2
        asking.join()
        assert eventually(lambda: ("open", 1) in events, 10)
        assert events.index(("closed", 0)) < events.index(("open", 1))
        assert until_over(client, started.json()["id"])["state"] == "failed"  # no answer


def test_a_read_only_server_plays_only_on_its_own_rig(device):
    """On the public site a practice cannot make the server connect anywhere else."""
    from duet.studio.api.context import ServerRig

    rig = ServerRig(LinkedRig(device.serial_url), "bottles-v1")
    app = create_app(store=new_store(), examples_dir=ROOT / "examples", live_inputs={},
                     rig=rig, read_only=True)  # fmt: skip
    client = TestClient(app)
    song_id = client.get("/v1/songs?limit=1").json()[0]["id"]
    elsewhere = {"song_id": song_id, "mode": "play", "link": "tcp://10.0.0.1:80",
                 "profile": "bottles-v1"}  # fmt: skip
    refused = client.post("/v1/live", json=elsewhere)
    assert refused.status_code == 403 and refused.json()["code"] == "READ_ONLY"
    own = client.post("/v1/live", json={**elsewhere, "link": device.serial_url})
    assert own.status_code == 201, own.text
    client.post(f"/v1/live/{own.json()['id']}/stop")
    assert until_over(client, own.json()["id"])["state"] == "stopped"


@pytest.mark.parametrize("hearing", HEARING)
def test_the_microphone_test_hears_the_pianist_as_a_practice_would(device, monkeypatch, hearing):
    """POST /v1/live/listen: the microphone a practice would hear the pianist with
    listens; the rig's simulated one hears C4, E4 and G4 from when it starts
    (duet_sim_hal.hpp's ScriptedPianist), named on the board, or on the Hub
    (``hearing`` "hub": its MicListener names the tones in the sound the board sends). Each
    streams as a practice's keys do. While it listens no practice starts, and a page that
    leaves stops it."""
    monkeypatch.setenv("DUET_HEARING", hearing)
    board = {"link": device.serial_url, "profile": "bottles-v1"}
    with TestClient(app_with({})) as client:
        client.app.state.ctx.followers.grace_s = 0.2
        reply = client.post("/v1/live/listen", json=board)
        assert reply.status_code == 201, reply.text
        started = reply.json()
        assert (started["mode"], started["link"]) == (None, device.serial_url)
        busy = client.post("/v1/live", json=board | {"song_id": rain(client), "mode": "play"})
        assert busy.status_code == 409 and busy.json()["code"] == "PRACTICE_BUSY"
        with client.websocket_connect(f"/v1/live/{started['id']}/stream") as page:
            messages = [page.receive_json()]
            while len([m for m in messages if "heard" in m]) < 3:
                messages.append(page.receive_json())
        assert [m["heard"]["pitch"] for m in messages if "heard" in m] == [60, 64, 67]
        (listening,) = [m["listening"] for m in messages if "listening" in m]
        assert listening["link"] == device.serial_url and listening["heard_on"] == hearing
        assert listening["device_id"]
        assert until_over(client, started["id"])["state"] == "stopped"  # the page left
        again = client.post("/v1/live/listen", json=board).json()  # free again
        assert client.post(f"/v1/live/{again['id']}/stop").json()["id"] == again["id"]
        assert until_over(client, again["id"])["state"] == "stopped"


@pytest.mark.parametrize("hearing", HEARING)
def test_the_microphone_is_told_of_the_bottles_the_page_strikes(
    client, device, monkeypatch, hearing
):
    """While it only listens, the page's virtual bottles are told to the microphone as a
    practice tells it of the rig's: when each was struck, and its pitch. What is no bottle
    is not."""
    opened, told = [], []
    real = microphone.rig_keys

    @contextmanager
    def rig_keys(*args, **kwargs):
        opened.append(kwargs)
        with real(*args, **kwargs) as keys:
            strike = keys.robot_strike
            keys.robot_strike = lambda t_us, pitch: (
                told.append((t_us, pitch)),
                strike(t_us, pitch),
            )
            yield keys

    monkeypatch.setattr(microphone, "rig_keys", rig_keys)
    board = {"link": device.serial_url, "profile": "bottles-v1", "hearing": hearing}
    started = client.post("/v1/live/listen", json=board).json()
    practice = client.app.state.ctx.live.get(started["id"])
    clock = practice.clock
    with client.websocket_connect(f"/v1/live/{started['id']}/stream") as page:
        while "listening" not in page.receive_json():
            pass
        before = clock.now_us()
        for said in ({"bottle": 72}, {"bottle": 999}, {"press": 60}, {"bottle": 76, "at_ms": 1.5}):
            page.send_json(said)
        assert eventually(lambda: len(told) == 2, 5)
    assert [pitch for _, pitch in told] == [72, 76]
    assert before <= told[0][0] <= clock.now_us()  # as it arrives
    assert told[1][0] == practice.hub_us(1.5)  # when the page says it sounded
    # the page's bottles, not that rig's own: it does not know when they sound
    assert opened[0]["strikes_itself"] is False and opened[0]["virtual_bottles"] is True


def test_the_page_s_own_microphone_is_heard_frame_by_frame(client, monkeypatch):
    """Each frame is kept with when it was heard; what is no frame of sound is not."""
    deaf = MicKeys(MicListener(22050), PageSound())  # leaves the frames to the test
    monkeypatch.setattr(live, "keys_in", lambda *_, **__: nullcontext(deaf))
    started = client.post("/v1/live/listen", json={"link": "page", "hearing": "rig"}).json()
    practice = client.app.state.ctx.live.get(started["id"])
    pcm = np.array([0, 16384, -16384], "<i2").tobytes()
    with client.websocket_connect(f"/v1/live/{started['id']}/stream") as page:
        while "listening" not in (said := page.receive_json()):
            pass
        assert said["listening"]["link"] == "page" and said["listening"]["board"] is None
        assert said["listening"]["heard_on"] == "hub-typical"  # no rig, no learned piano
        for at_ms, sent in ((-1, pcm), (nan, pcm), (5, b""), (5, b"odd"), (5, bytes(1 << 17))):
            page.send_bytes(struct.pack("<d", at_ms) + sent)
        page.send_bytes(b"short")
        page.send_bytes(struct.pack("<d", 250) + pcm)
        page.send_json({"bottle": 72})
        assert eventually(lambda: practice.sound._frames.qsize() == 1, 5)
        samples, t0_us = practice.sound.read()
    assert list(samples) == [0, 0.5, -0.5] and t0_us == practice.hub_us(250)


def test_a_practice_heard_through_the_rig_s_microphone_says_which_board_hears(client, device):
    """A practice played to the rig's microphone logs, as the microphone test does, which
    board's microphone hears the pianist and where its sound is heard."""
    started = practise(client, device, mode="play", input=RIG_MIC)
    log = client.app.state.ctx.live.get(started["id"]).log
    assert eventually(lambda: any("listening" in entry for entry in log), 10, every_s=0.05)
    client.post(f"/v1/live/{started['id']}/stop")
    until_over(client, started["id"])
    (listening,) = [entry["listening"] for entry in log if "listening" in entry]
    assert listening["link"] == device.serial_url and listening["device_id"]
    assert listening["heard_on"] == client.app.state.ctx.live.hearing


def test_a_practice_says_how_the_microphone_is_heard(client, device, monkeypatch):
    """``hearing``: Basic Pitch for one practice, whatever the server's own way; offered,
    and played, only by a server that has it."""
    assert client.get("/v1/live/inputs").json()["hearings"] == list(HEARING)
    started = practise(client, device, mode="play", input=RIG_MIC, hearing="basic-pitch")
    log = client.app.state.ctx.live.get(started["id"]).log
    assert eventually(lambda: any("listening" in entry for entry in log), 10, every_s=0.05)
    client.post(f"/v1/live/{started['id']}/stop")
    until_over(client, started["id"])
    (listening,) = [entry["listening"] for entry in log if "listening" in entry]
    assert listening["heard_on"] == "basic-pitch"
    test = {"link": device.serial_url, "profile": "bottles-v1", "hearing": "basic-pitch"}
    assert client.post("/v1/live/listen", json=test).status_code == 201  # the test too
    client.app.state.ctx.live.shutdown()

    monkeypatch.setattr("duet.listener.rig_ears.installed", lambda: False)
    assert "basic-pitch" not in client.get("/v1/live/inputs").json()["hearings"]
    refused = client.post("/v1/live", json={
        "song_id": rain(client), "mode": "play", "input": RIG_MIC, "hearing": "basic-pitch",
        "link": device.serial_url, "profile": "bottles-v1"})  # fmt: skip
    assert refused.json()["code"] == "LIVE_INVALID" and "not installed" in refused.json()["detail"]
    refused = client.post("/v1/live/listen", json=test).json()
    assert refused["code"] == "LIVE_INVALID" and "not installed" in refused["detail"]


def test_a_board_that_dialed_in_is_not_heard_by_its_own_ears(client):
    """What the site offers for a board's microphone, and its own way for it."""
    own = client.get("/v1/live/inputs", params={"board": "ws://10.0.0.7:8765"}).json()
    assert (own["hearings"], own["hearing"]) == (list(HEARING), "rig")
    dialed = client.get("/v1/live/inputs", params={"board": "rig://piano-1"}).json()
    assert (dialed["hearings"], dialed["hearing"]) == (
        ["hub", "hub-typical", "basic-pitch"],
        "hub",
    )


def piano_only() -> dict:
    """A song for the piano alone, as POST /v1/songs/try gives it with split=piano: a key
    held over two below it, two beats long, so that a practice of it ends at once."""
    song, _ = piano_midi_file(timed_midi((0, 2, 64), (0, 1, 48), (1, 1, 55)), title="Piano alone")
    return song.to_dict()


@pytest.mark.parametrize(
    ("mode", "heard"), [("play", None), ("play", VIRTUAL), ("wait", VIRTUAL), ("follow", VIRTUAL)]
)
@pytest.mark.parametrize("bottles", ["robot", "virtual"])
def test_a_song_for_the_piano_alone_is_practised_with_no_bottles(device, mode, heard, bottles):
    """No bot part: the rig homes and lights the keys (or, with nobody heard, plays them
    through its MIDI out), and strikes nothing, on the xylophone's board as on the
    server's own rig."""
    from duet.studio.api.context import ServerRig

    app = app_with({})
    with TestClient(app) as client:
        app.state.ctx.rig = ServerRig(LinkedRig(device.serial_url), "bottles-v1")
        body = {"song": piano_only(), "mode": mode, "input": heard, "tempo": FASTEST}
        if bottles == "robot":
            body |= {"link": device.serial_url, "profile": "bottles-v1"}
        reply = client.post("/v1/live", json=body)
        assert reply.status_code == 201, reply.text
        messages = follow(client, reply.json())
        view = messages[-1]["practice"]
        assert view["state"] == "done", view["detail"]
        (planned,) = [m["planned"] for m in messages if "planned" in m]
        assert list(planned["parts"]) == ["pianist"]
        rig = client.app.state.ctx.live.get(reply.json()["id"]).rig
        assert not [r for r in rig if r["kind"] == "strike"]
        notes_on = [r for r in rig if r["kind"] == "midi" and r["bytes"][0] & 0xF0 == 0x90]
        assert bool(notes_on) == (heard is None)  # the piano is the rig's only with nobody
        if heard:
            assert {g["result"] for g in view["grades"]} == {"hit"}


class _EndsAsItsLogIsRead(list):
    """A practice's log that, just after the stream first reads it, gets its last entry and
    the practice ends: what a practice does when it ends while the stream sends."""

    def __init__(self, practice):
        super().__init__([{"started": True}])
        self.practice = practice

    def __getitem__(self, index):
        read = super().__getitem__(index)
        if isinstance(index, slice) and self.practice.state == "playing":
            self.append({"learned": True})
            self.practice.state = "done"
        return read


class _Ending:
    id, title, mode, link, lights, detail = "p1", "Learning C4", None, "x", None, ""
    input = take = bottles = record = None

    def __init__(self):
        self.state = "playing"
        self.log = _EndsAsItsLogIsRead(self)

    @property
    def over(self):
        return self.state == "done"

    def view(self):
        return {"id": self.id, "state": self.state}


def test_a_practice_s_state_comes_after_every_entry_made_before_it(monkeypatch):
    """A page that stops reading at "done" has had the whole log."""
    app = create_app(store=new_store(), live_inputs={})
    practice = _Ending()
    monkeypatch.setattr(app.state.ctx.live, "get", lambda _: practice)
    with TestClient(app) as client, client.websocket_connect("/v1/live/p1/stream?watch=1") as page:
        messages = [page.receive_json()]
        while messages[-1].get("practice", {}).get("state") != "done":
            messages.append(page.receive_json())
    assert {"learned": True} in messages


def test_a_song_is_planned_on_the_keys_the_microphone_hears_in_the_mode():
    """Für Elise goes down to G2: heard where it is waited for, not where every key played
    is named; and without a microphone it is as written."""
    from duet.music.song import load_song

    song = load_song("tests/data/songs/fur-elise.json").to_dict()
    with TestClient(create_app()) as client:

        def lowest(**asked):
            planned = client.post("/v1/live/planned", json={"song": song, **asked}).json()
            return min(n["pitch"] for n in planned["notes"] if n["part"] == "pianist")

        assert lowest(input="Rig microphone", mode="wait") == 43
        assert lowest(input="Rig microphone", mode="follow") >= 48
        assert lowest(input="Browser", mode="follow") == 43
