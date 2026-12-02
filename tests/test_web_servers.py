"""The web app with servers up, down and failing (docs/design/esp-first.md, "Architecture"): it
uses a server's repertoire when one answers, and falls back to the setlist on the rig."""

import threading
import time
from contextlib import nullcontext
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import uvicorn
from playwright.sync_api import expect

from duet.listener.listening import SimulatedPianist
from duet.studio.api.app import create_app
from duet.studio.api.codecs import new_store
from helpers import ROOT, SIMULATED_PIANIST, eventually, free_port


class LibraryServer:
    """The real server app, with the example duets in its repertoire."""

    def __init__(
        self, live_inputs=None, rig=None, songs_read_only=False, firmware_lab=False
    ) -> None:
        app = create_app(
            store=new_store(),
            examples_dir=ROOT / "examples",
            live_inputs=live_inputs or {},
            rig=rig,
            songs_read_only=songs_read_only,
            firmware_lab=firmware_lab,
        )
        self.url = f"http://127.0.0.1:{free_port()}"
        port = int(self.url.rsplit(":", 1)[1])
        self._server = uvicorn.Server(uvicorn.Config(app, port=port, log_level="warning"))
        self._thread = threading.Thread(target=self._server.run, daemon=True)
        self._thread.start()
        assert eventually(lambda: self._server.started, 10, every_s=0.02), "did not start"

    def stop(self) -> None:
        self._server.should_exit = True
        self._thread.join(timeout=10)


@pytest.fixture
def repertoire():
    server = LibraryServer()
    yield server.url
    server.stop()


class Failing(BaseHTTPRequestHandler):
    """A server that is up but broken: every request is a 503 (with CORS, so the page
    sees the error rather than a blocked request)."""

    def do_GET(self) -> None:
        self.send_response(503)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args) -> None:
        pass


@pytest.fixture
def failing():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Failing)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


@pytest.fixture
def down():
    return f"http://127.0.0.1:{free_port()}"  # nothing listens there


def use_servers(device, *urls) -> None:
    settings = {"wifi_ssid": "Home", "wifi_password": "correct horse", "servers": list(urls)}
    assert device.api("POST", "/api/settings", settings)[0] == 200


def test_without_servers_the_rig_plays_what_it_has(page, device):
    device.store_example(2)
    page.goto(device.http_url)
    expect(page.locator("#repertoire-note")).to_have_text(
        "Add a server in Settings for its repertoire. Without one, the rig plays the plans "
        "in its setlist."
    )
    page.get_by_role("button", name="Play Rain on the Bottles").click()
    expect(page.locator("#state")).not_to_have_text("Ready")


def test_a_library_song_goes_onto_the_rig(page, device, repertoire):
    use_servers(device, repertoire)
    page.goto(device.http_url)
    expect(page.locator("#server-list li[data-state=up]")).to_contain_text(repertoire)
    expect(page.locator("#repertoire-note")).to_have_text(f"From {repertoire}")
    expect(page.locator("#slot")).to_have_value("0")  # the first free slot
    page.get_by_role("button", name="Put Rain on the Bottles on the rig").click()
    expect(page.locator("#message")).to_have_text("“Rain on the Bottles” is on the rig, in slot 0.")
    assert device.api("GET", "/api/setlist")[1]["plans"] == [
        {"slot": 0, "title": "Rain on the Bottles"}
    ]
    expect(page.locator("#slot")).to_have_value("1")  # the next one goes into the next slot
    page.get_by_role("button", name="Play Rain on the Bottles").click()  # no server needed
    expect(page.locator("#state")).not_to_have_text("Ready")


def test_servers_up_down_and_failing(page, device, repertoire, down, failing):
    use_servers(device, down, failing, repertoire)
    page.goto(device.http_url)
    servers = page.locator("#server-list li")
    expect(servers).to_have_count(3)
    expect(servers.nth(0)).to_have_attribute("data-state", "down")
    expect(servers.nth(0)).to_contain_text("not reachable")
    expect(servers.nth(1)).to_have_attribute("data-state", "failing")
    expect(servers.nth(1)).to_contain_text("error 503")
    expect(servers.nth(2)).to_have_attribute("data-state", "up")
    # the one that works:
    expect(page.locator("#repertoire-note")).to_have_text(f"From {repertoire}")


def test_when_no_server_answers_the_rig_still_plays(page, device, down, failing):
    use_servers(device, down, failing)
    device.store_example(5)
    page.goto(device.http_url)
    expect(page.locator("#repertoire-note")).to_have_text(
        "No server can be reached. The rig still plays the plans in its setlist."
    )
    expect(page.locator("#duets li")).to_have_count(0)
    page.get_by_role("button", name="Play Rain on the Bottles").click()
    expect(page.locator("#state")).not_to_have_text("Ready")


def test_a_server_that_goes_away(page, device):
    server = LibraryServer()
    use_servers(device, server.url)
    page.goto(device.http_url)
    expect(page.locator("#repertoire-note")).to_have_text(f"From {server.url}")
    server.stop()
    page.get_by_role("button", name="Put Rain on the Bottles on the rig").click()
    expect(page.locator("#message")).to_have_text(f"{server.url} stopped answering.")
    expect(page.locator("#server-list li")).to_have_attribute("data-state", "down")
    expect(page.locator("#repertoire-note")).to_have_text(
        "No server can be reached. The rig still plays the plans in its setlist."
    )
    assert device.api("GET", "/api/setlist")[1]["plans"] == []


# Practice: the server plays a duet on the rig, live, listening to the pianist ----------

PIANIST = SIMULATED_PIANIST


@pytest.fixture
def listening():
    """A server that hears the pianist (here a simulated one)."""
    server = LibraryServer({PIANIST: lambda _robot: nullcontext(SimulatedPianist(reaction_s=0.2))})
    yield server.url
    server.stop()


def poll_until(page, locator, text, timeout_s=30):
    deadline = time.monotonic() + timeout_s
    while text not in (locator.text_content() or ""):
        assert time.monotonic() < deadline, f"no {text!r}: {locator.text_content()!r}"
        page.clock.run_for(1000)  # the page follows the practice with each refresh
        time.sleep(0.2)


def test_practise_with_the_rig_waiting_for_me(page, device, listening):
    use_servers(device, listening)
    page.goto(device.http_url)
    page.get_by_role("button", name="Practise Rain on the Bottles").click()
    expect(page.locator("#practice-title")).to_have_text("Rain on the Bottles")
    expect(page.locator("#practice-input")).to_have_value(PIANIST)
    page.locator("#practice-mode").select_option("wait")
    page.get_by_role("button", name="Start").click()
    poll_until(page, page.locator("#practice-status"), "Done")
    result = page.locator("#practice-result").text_content()
    assert result.startswith("waited ") and "notes" in result  # how long, and the grade
    expect(page.get_by_role("button", name="Start")).to_be_visible()  # ready to go again


def test_stop_a_practice(page, device, listening):
    use_servers(device, listening)
    page.goto(device.http_url)
    page.get_by_role("button", name="Practise Rain on the Bottles").click()
    page.get_by_role("button", name="Start").click()  # play together
    poll_until(page, page.locator("#practice-status"), "Playing: Play together")
    page.get_by_role("button", name="Stop practice").click()
    poll_until(page, page.locator("#practice-status"), "Stopped")


def test_a_server_that_cannot_listen_only_plays_together(page, device, repertoire):
    use_servers(device, repertoire)
    page.goto(device.http_url)
    page.get_by_role("button", name="Practise Rain on the Bottles").click()
    expect(page.locator("#practice-note")).to_contain_text("can only play together")
    expect(page.locator("#practice-mode option[value=wait]")).to_be_disabled()
    expect(page.locator("#practice-mode")).to_have_value("play")
