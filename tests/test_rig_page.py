"""The Rig page (GET /v1/rig): the rig's own web app, as the server's rig (the firmware as a
PC program) serves it, through the Hub's /rig/ proxy, which keeps a shared rig safe from
its visitors."""

import httpx
import pytest
from playwright.sync_api import expect

from duet.studio.api.context import ServerRig
from test_web_servers import LibraryServer


def serve(device, rig_proxy_full=False) -> LibraryServer:
    rig = ServerRig(device.serial_url, "bottles-v1", device.http_url)
    return LibraryServer(rig=rig, rig_proxy_full=rig_proxy_full)


@pytest.fixture
def hub(device):
    server = serve(device)
    yield server.url
    server.stop()


def test_the_proxy_passes_the_rigs_app_reads_play_and_stop(hub, device):
    assert "<title>Duet</title>" in httpx.get(f"{hub}/rig/").text  # the app, as the rig has it
    assert httpx.get(f"{hub}/rig/app.js").headers["content-type"].startswith("text/javascript")
    info = httpx.get(f"{hub}/rig/api/info").json()
    assert info["hello"] == device.api("GET", "/api/info")[1]["hello"]
    device.store_example(2)
    assert httpx.get(f"{hub}/rig/api/setlist").json()["plans"] == [
        {"slot": 2, "title": "Rain on the Bottles"}
    ]
    assert httpx.post(f"{hub}/rig/api/setlist/2/play").json() == {"ok": True}
    assert device.api("GET", "/api/info")[1]["state"] != "idle"
    assert httpx.post(f"{hub}/rig/api/stop").json() == {"ok": True}
    assert device.api("GET", "/api/info")[1]["state"] == "idle"
    refused = httpx.post(f"{hub}/rig/api/setlist/5/play")  # the rig's own answer, as it is
    assert (refused.status_code, refused.json()) == (404, {"error": "no plan in that slot"})


@pytest.mark.parametrize(
    "method, path, why",
    [
        ("POST", "api/estop", "the emergency stop latches until the rig restarts"),
        ("POST", "api/settings", "settings (Wi-Fi, servers, PIN) are not changed"),
        ("PUT", "api/setlist/0", "songs are not uploaded"),
        ("PUT", "api/setlist/0/midi?title=Rain", "songs are not uploaded"),
        ("DELETE", "api/setlist/0", "or removed"),
    ],
)
def test_the_proxy_refuses_what_would_change_or_stop_the_shared_rig(hub, device, method, path, why):
    device.store_example(0)
    pin = {"wifi_ssid": "home", "servers": [], "pin": "1357"}
    reply = httpx.request(method, f"{hub}/rig/{path}", json=pin)
    assert reply.status_code == 403
    assert reply.json()["code"] == "RIG_RESTRICTED"
    assert why in reply.json()["detail"]
    assert not device.api("GET", "/api/info")[1]["estopped"]
    assert device.api("GET", "/api/settings")[1]["pin_set"] is False
    assert device.api("GET", "/api/setlist")[1]["plans"] == [
        {"slot": 0, "title": "Rain on the Bottles"}
    ]


def test_with_a_full_proxy_everything_reaches_the_rig(device):
    server = serve(device, rig_proxy_full=True)
    try:
        assert httpx.post(f"{server.url}/rig/api/estop").json() == {"ok": True}
        assert device.api("GET", "/api/info")[1]["estopped"] is True
    finally:
        server.stop()


def test_a_server_without_the_rigs_app_says_so(browser):
    server = LibraryServer()
    try:
        reply = httpx.get(f"{server.url}/rig/api/info")
        assert (reply.status_code, reply.json()["code"]) == (503, "RIG_OFFLINE")
        opened = browser.new_page()
        opened.goto(f"{server.url}/v1/rig")
        expect(opened.locator("#down")).to_have_text(
            "No rig to show: this server has no rig whose web app it can show."
        )
        expect(opened.locator("#app")).to_be_hidden()
        opened.close()
    finally:
        server.stop()


@pytest.mark.parametrize("width", [390, 1280])
def test_the_rig_page_shows_the_rigs_own_app_with_its_setlist(hub, device, browser, width):
    device.store_example(0)
    opened = browser.new_page(viewport={"width": width, "height": 800})
    errors = []
    opened.on("pageerror", lambda e: errors.append(str(e)))
    opened.goto(f"{hub}/v1/rig")
    expect(opened.locator("h1")).to_have_text("Rig")
    expect(opened.locator("#address")).to_have_text("http://duet.local · duet-rig-1")
    app = opened.frame_locator("#app")
    expect(app.locator("#device")).to_have_text("duet-rig-1 · native")
    play = app.get_by_role("button", name="Play Rain on the Bottles")
    expect(play).to_be_enabled()
    # What a visitor may not do to the shared rig is off; the note says so.
    expect(opened.locator("#note")).to_be_visible()
    for locked in ("#estop", "#song-file", "#slot", "#settings-form button"):
        expect(app.locator(locked)).to_be_disabled()

    play.click()
    expect(app.locator("#state")).not_to_have_text("Ready")
    assert device.api("GET", "/api/info")[1]["state"] != "idle"
    app.get_by_role("button", name="Stop", exact=True).click()
    expect(app.locator("#state")).to_have_text("Ready")
    # The frame is as tall as the rig's page: the site's page scrolls, not the frame.
    assert opened.evaluate(
        "() => { const f = document.getElementById('app');"
        " return f.contentDocument.documentElement.scrollHeight <= f.clientHeight; }"
    )
    assert opened.evaluate("document.documentElement.scrollWidth") <= width
    assert not errors
    opened.close()
