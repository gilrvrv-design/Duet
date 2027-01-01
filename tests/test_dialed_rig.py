"""A rig that dials the server (duet.conductor.link.dialed, the WebSocket /v1/rigs/link):
the simulated rig dials in, as the ESP32 does from behind a home router, and the Hub
talks to it as ``rig://<device id>``."""

import asyncio

import httpx
import pytest
from playwright.sync_api import expect
from websockets.exceptions import InvalidStatus

from duet.conductor.link.dialed import DIALED, DialedLink, RigKeys, parse_keys, rig_id
from duet.conductor.link.gateway import DeviceGateway
from duet.conductor.link.lines import GREET_RETRY_S
from duet.protocol import PROTOCOL, Greet, Hello, Sound
from duet.studio.api.app import create_app
from duet.studio.api.codecs import new_store
from helpers import KEY, ROOT, Dialing, Served, eventually


@pytest.fixture
def server():
    served = Served(
        create_app(
            store=new_store(),
            examples_dir=ROOT / "examples",
            live_inputs={},
            rig_keys=RigKeys({"rig-a": KEY, "rig-b": KEY}),
        )
    )
    yield served
    served.stop()


def dialed(server, device_id) -> Dialing:
    rig = Dialing(server, device_id)
    assert eventually(lambda: device_id in DIALED.connected(), 5), "never connected"
    return rig


def test_a_rig_that_dials_in_is_played_as_rig_id_again_and_again(server):
    rig = dialed(server, "rig-a")
    for _ in range(2):  # the rig stays connected between practices
        with DeviceGateway("rig://rig-a") as gateway:
            assert gateway.hello.device_id == "rig-a"
            assert gateway.sync is not None  # its clock, measured over the dialed link
    rig.hang_up()
    assert eventually(lambda: "rig-a" not in DIALED.connected(), 5)
    with pytest.raises(ConnectionError, match="not connected"):
        DeviceGateway("rig://rig-a").connect()


class Written:
    """A dialed rig, as far as its link writes to it: what was written."""

    device_id = "rig-a"

    def __init__(self):
        self.sent = []

    async def send(self, text: str) -> None:
        self.sent.append(text)


def test_a_dialed_rig_is_asked_for_its_greeting_once():
    """A rig that answers later than a serial link is asked again is still asked once:
    asked again, a slow rig would answer twice, and the second answer would reach the
    next practice on it."""
    rig, hello = Written(), Hello(device_id="rig-a").to_json()

    async def greeted() -> str:
        link = DialedLink(rig)
        asyncio.get_running_loop().call_later(3 * GREET_RETRY_S, link.deliver, hello)
        return await link.greeting(lambda: link.send(Greet().to_json()), timeout_s=5)

    assert asyncio.run(greeted()) == hello
    assert rig.sent == [Greet().to_json()]


def test_what_a_rig_sent_before_it_heard_the_greet_is_passed_over():
    """A rig streaming its microphone to the last practice keeps sending until the greet
    reaches it (greeted, it stops): the next practice takes its hello, not that sound."""
    rig, hello = Written(), Hello(device_id="rig-a")
    gateway = DeviceGateway("rig://rig-a")

    async def greeted() -> Hello:
        gateway._ws = link = DialedLink(rig)
        for _ in range(3):
            link.deliver(Sound(ch=2, t_us=1, pcm="AAAA").to_json())
        link.deliver(hello.to_json())
        return await gateway._hello()

    assert asyncio.run(greeted()) == hello
    assert rig.sent == [Greet().to_json()]


def test_a_dialed_rig_takes_one_hub_at_a_time(server):
    rig = dialed(server, "rig-b")
    with (
        DeviceGateway("rig://rig-b"),
        pytest.raises(ConnectionError, match="busy with another Hub"),
    ):
        DeviceGateway("rig://rig-b").connect()
    rig.hang_up()


@pytest.mark.parametrize("device_id, key", [("rig-a", "wrong"), ("rig-c", KEY)])
def test_a_rig_without_its_key_cannot_dial_in(server, device_id, key):
    rig = Dialing(server, device_id, key)
    assert eventually(rig.call.done, 5)
    with pytest.raises(InvalidStatus, match="403"):
        rig.call.result()
    assert device_id not in DIALED.connected()


def test_the_server_says_whether_a_dialed_board_answers_and_what_firmware_it_runs(server):
    piano = dialed(server, "rig-b")
    with httpx.Client(base_url=server.url, timeout=10) as client:
        ask = lambda board: client.post("/v1/live/board", json=board)  # noqa: E731
        found = ask({"link": "rig://rig-b", "key": KEY}).json()
        assert found["answers"] is True and found["detail"].endswith(f"rig-b, protocol {PROTOCOL}")
        missing = ask({"link": "rig://rig-a", "key": KEY}).json()
        why = "rig rig-a is not connected to this site"
        assert missing == {"answers": False, "off": True, "detail": why}
        assert ask({"link": "rig://rig-b", "key": "wrong"}).json()["code"] == "RIG_KEY_INVALID"
    piano.hang_up()


def test_a_dialed_rig_is_practised_on_only_with_its_key(server):
    rig = dialed(server, "rig-a")
    with httpx.Client(base_url=server.url, timeout=10) as client:
        song = client.get("/v1/songs", params={"q": "Rain on the Bottles"}).json()[0]["id"]
        body = {"song_id": song, "link": "rig://rig-a", "profile": "bottles-v1", "mode": "play"}
        refused = client.post("/v1/live", json=body | {"rig_key": "wrong"})
        assert refused.status_code == 403, refused.text
        assert refused.json()["code"] == "RIG_KEY_INVALID"
        started = client.post("/v1/live", json=body | {"rig_key": KEY})
        assert started.status_code == 201, started.text
        pid = started.json()["id"]
        state = lambda: client.get(f"/v1/live/{pid}").json()  # noqa: E731
        assert eventually(lambda: state()["state"] in ("done", "failed"), 60, every_s=0.2)
        assert state()["state"] == "done", state()["detail"]
    assert rig.device.commands > 0  # the rig played it
    rig.hang_up()


def test_a_piano_board_shows_the_lights_while_the_rig_plays(server):
    rig, piano = dialed(server, "rig-a"), dialed(server, "rig-b")
    with httpx.Client(base_url=server.url, timeout=10) as client:
        song = client.get("/v1/songs", params={"q": "Rain on the Bottles"}).json()[0]["id"]
        body = {"song_id": song, "link": "rig://rig-a", "rig_key": KEY, "profile": "bottles-v1",
                "mode": "play", "lights": "rig://rig-b"}  # fmt: skip
        refused = client.post("/v1/live", json=body)
        assert refused.json()["code"] == "RIG_KEY_INVALID"  # the piano's board has its key too
        started = client.post("/v1/live", json=body | {"lights_key": KEY})
        assert started.status_code == 201, started.text
        pid = started.json()["id"]
        state = lambda: client.get(f"/v1/live/{pid}").json()  # noqa: E731
        assert eventually(lambda: state()["state"] in ("done", "failed"), 60, every_s=0.2)
        assert state()["state"] == "done", state()["detail"]
        assert state()["lights"] == "rig://rig-b"
    assert rig.device.commands > 0 and piano.device.commands > 0  # bottles; the lights
    rig.hang_up()
    piano.hang_up()


def test_the_rig_keys_setting():
    assert parse_keys(" rig-a=k1, rig-b = k2 ,") == {"rig-a": "k1", "rig-b": "k2"}
    with pytest.raises(ValueError, match="<device id>=<key>"):
        parse_keys("rig-a")
    keys = RigKeys({"rig-a": "k1"})
    assert keys.admits("rig-a", "k1")
    assert not keys.admits("rig-a", None)
    assert not keys.admits("rig-b", "k1")
    assert rig_id("rig://rig-a") == "rig-a"
    with pytest.raises(ValueError):
        rig_id("ws://rig-a:81")


def test_the_status_bar_lights_while_a_rig_is_linked(server, browser):
    """Where rigs may dial in, the bar's light is theirs: grey with none linked, green
    while one is, grey again once it hangs up."""
    page = browser.new_page()
    page.goto(f"{server.url}/v1/how")
    light, bar = page.locator(".duet-status .ds-rig"), page.locator(".duet-status")
    expect(light).to_have_text("no rig linked")
    expect(bar).to_have_attribute("data-state", "none")
    rig = dialed(server, "rig-a")
    page.reload()
    expect(light).to_have_text("rig linked")
    expect(bar).to_have_attribute("data-state", "ok")
    rig.hang_up()
    assert eventually(lambda: not DIALED.connected(), 5)
    page.reload()
    expect(light).to_have_text("no rig linked")
    deployed = page.request.get(f"{server.url}/v1/deployed").json()  # a rig of its own stops
    own = {"simulated": True, "answers": False, "detail": "timed out"}
    gone = {**deployed, "rig": own}
    page.route("**/v1/deployed", lambda route: route.fulfill(json=gone))
    page.reload()
    expect(light).to_have_text("rig not answering")
    expect(bar).to_have_attribute("data-state", "warn")
    page.close()


def test_a_site_no_rig_may_dial_says_so():
    served = Served(create_app(store=new_store(), examples_dir=ROOT / "examples", live_inputs={}))
    assert httpx.get(f"{served.url}/v1/deployed").json()["linked"] is None
    served.stop()


def test_a_page_opened_from_a_board_has_its_light_on_every_page(server, browser):
    """The bar names the board of the address in place of how many rigs are linked; one whose
    key is refused is not called off."""
    rig = dialed(server, "rig-b")
    page = browser.new_page()
    page.goto(f"{server.url}/v1/how#lights=rig%3A%2F%2Frig-b&lights_key={KEY}")
    light = page.locator(".duet-status .ds-board")
    expect(light).to_have_text("Piano rig")
    expect(light).to_have_attribute("data-light", "on")
    page.goto("about:blank")
    page.goto(f"{server.url}/v1/how#lights=rig%3A%2F%2Frig-b&lights_key=wrong")
    expect(light).to_have_text("Piano rig not ready")
    page.goto("about:blank")
    page.goto(f"{server.url}/v1/how")
    expect(page.locator(".duet-status .ds-rig")).to_have_text("rig linked")
    page.close()
    rig.hang_up()
