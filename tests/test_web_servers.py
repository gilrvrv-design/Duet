"""The web app with servers up, down and failing (docs/device-api.md, "Servers"): it links
to the Play page of a server that answers, to practise with the board there, and falls
back to the setlist on the rig."""

import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest
from playwright.sync_api import expect

from duet.conductor.link.dialed import DIALED, RigKeys
from duet.conductor.live import RIG_MIC
from duet.studio.api.app import create_app
from duet.studio.api.codecs import new_store
from helpers import KEY, ROOT, TWO_NOTES, Dialing, Served, eventually, free_port, unfold


class LibraryServer(Served):
    """The real server app, with the example duets in its repertoire."""

    def __init__(self, live_inputs=None, rig=None, firmware_lab=False, **options) -> None:
        super().__init__(
            create_app(
                store=new_store(),
                examples_dir=ROOT / "examples",
                live_inputs=live_inputs or {},
                rig=rig,
                firmware_lab=firmware_lab,
                **options,
            )
        )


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


ON_ITS_OWN = (
    "Not online, so the rig plays on its own: from the setlist below. A Duet website is "
    "added in Settings."
)


def test_without_servers_the_rig_plays_what_it_has(page, device):
    device.store_example(2)
    page.goto(device.http_url)
    expect(page.locator("#practise-note")).to_have_text(ON_ITS_OWN)
    expect(page.locator("#practise-link")).to_be_hidden()
    page.get_by_role("button", name="Play Rain on the Bottles").click()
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
    link = page.get_by_role("link", name="Open the Play page")
    expect(link).to_have_attribute("href", re.compile(rf"^{re.escape(repertoire)}/#"))


def test_when_no_server_answers_the_rig_still_plays(page, device, down, failing):
    use_servers(device, down, failing)
    device.store_example(5)
    page.goto(device.http_url)
    expect(page.locator("#practise-note")).to_have_text(ON_ITS_OWN)
    expect(page.locator("#practise-link")).to_be_hidden()
    page.get_by_role("button", name="Play Rain on the Bottles").click()
    expect(page.locator("#state")).not_to_have_text("Ready")


def test_a_server_that_goes_away(page, device):
    server = LibraryServer()
    use_servers(device, server.url)
    page.goto(device.http_url)
    expect(page.locator("#practise-link")).to_be_visible()
    server.stop()
    page.clock.run_for(30_000)  # the servers are checked again
    expect(page.locator("#server-list li")).to_have_attribute("data-state", "down")
    expect(page.locator("#practise-note")).to_have_text(ON_ITS_OWN)
    expect(page.locator("#practise-link")).to_be_hidden()


def test_a_server_that_answers_makes_the_section_ready(page, device, repertoire):
    """Ready: a badge, the section outlined, and one wide button that opens the server's
    Play page with this board, just under the board's state."""
    use_servers(device, repertoire)
    page.goto(device.http_url)
    practise = page.locator("#practise")
    expect(practise).to_have_attribute("data-ready", "")
    expect(practise.get_by_text("Connected")).to_be_visible()
    link = page.get_by_role("link", name="Open the Play page")
    expect(link).to_be_visible()
    expect(link).to_have_attribute("href", re.compile(rf"^{re.escape(repertoire)}/#.*link="))
    expect(page.locator("#practise-note")).to_be_hidden()
    text = practise.locator(".muted").bounding_box()
    assert link.bounding_box()["width"] == text["width"]  # as wide as the section's content
    shown = page.evaluate(
        """[...document.querySelectorAll("main > *")].filter((e) => e.offsetParent)
             .map((e) => e.id)"""
    )
    assert shown[:2] == ["status", "practise"]


def test_with_no_server_answering_the_section_stays_calm(page, device, down):
    use_servers(device, down)
    page.goto(device.http_url)
    expect(page.locator("#practise-note")).to_have_text(ON_ITS_OWN)
    practise = page.locator("#practise")
    expect(practise).not_to_have_attribute("data-ready", "")
    expect(practise.get_by_text("Connected")).to_be_hidden()
    expect(practise.get_by_role("link")).to_have_count(0)


# The board's two ways of working, named on the page, each with no more than it needs ---


def test_the_two_ways_are_named(page, device):
    page.goto(device.http_url)
    expect(page.locator("#practise h2")).to_have_text("Online")
    expect(page.locator("#setlist h2")).to_have_text("On its own")


def test_with_no_server_the_board_works_on_its_own(page, device):
    page.goto(device.http_url)
    expect(page.locator("#practise-note")).to_have_text(ON_ITS_OWN)
    expect(page.locator("#practise-note")).to_be_visible()
    expect(page.get_by_role("link", name="Open the Play page")).to_have_count(0)
    expect(page.get_by_text("Connected")).to_be_hidden()
    assert visible_text(page, "practise") == [
        "Online",
        "Practice with a score, the next key and grading.",
        ON_ITS_OWN,
    ]


def visible_text(page, part: str) -> list[str]:
    """The lines of text a part shows, its server list left out."""
    return page.evaluate(
        """(part) => [...document.querySelectorAll(`#${part} > :not(ul)`)]
             .filter((e) => e.offsetParent).map((e) => e.innerText.replace(/\\s+/g, " ").trim())""",
        part,
    )


def test_the_practise_section_says_no_more_than_it_needs(page, device, repertoire):
    use_servers(device, repertoire)
    page.goto(device.http_url)
    expect(page.locator("#practise-link")).to_be_visible()
    assert visible_text(page, "practise") == [
        "Online Connected",
        "Practice with a score, the next key and grading.",
        "Open the Play page →",
    ]


# Practice: the board's page opens the server's Play page, which practises with it -----


def board_link(page, device, server: str) -> str:
    """Where the board's page sends a person to practise: the server's Play page, with the
    board in the link's fragment."""
    use_servers(device, server)
    page.goto(device.http_url)
    link = page.get_by_role("link", name="Open the Play page")
    expect(link).to_have_attribute("href", re.compile(rf"^{re.escape(server)}/#"))
    return link.get_attribute("href")


def fastest(play) -> None:
    """The Play page's tempo at its fastest: a test played to the end waits half as long."""
    play.get_by_label("Tempo").fill("200")


def shortest(play, server: str) -> None:
    """A song of two notes added to ``server``'s songs, chosen on the Play page at its
    fastest: a test that plays a song to the end, whatever the song, waits a second or two."""
    two_notes = json.loads(TWO_NOTES.read_text())
    song = httpx.post(f"{server}/v1/songs", json=two_notes).json()
    play.reload()
    expect(play.locator(f'#song option[value="{song["id"]}"]')).to_have_count(1)
    play.select_option("#song", song["id"])
    fastest(play)


def test_the_board_opens_the_play_page_to_practise_with_it(page, browser, device, repertoire):
    """A board with a carriage: the Play page draws its rig, practises on it (its link and
    instrument), hears the pianist through its microphone in wait mode, and leaves the
    board out of the address bar."""
    expect_info = device.api("GET", "/api/info")[1]
    play = browser.new_page(viewport={"width": 390, "height": 800})
    play.goto(board_link(page, device, repertoire))
    expect(play.locator("#status")).to_contain_text(f"with {expect_info['link']}")
    assert play.url.startswith(f"{repertoire}/#")  # the address says it practises with the board
    expect(play.locator("#xylophone-status")).to_contain_text("Bottle rig: found (")
    expect(play.locator("#heard-by")).to_have_text(
        "Heard by the bottle rig’s microphone, named on the rig."
    )
    play.reload()
    expect(play.locator("#status")).to_contain_text(f"with {expect_info['link']}")
    with play.expect_request("**/v1/live") as asked:
        play.get_by_role("button", name="Start").click()  # wait for the pianist
    sent = asked.value.post_data_json
    assert (sent["link"], sent["profile"]) == (expect_info["link"], "bottles-v1")
    assert sent["mode"] == "wait" and sent["input"] == RIG_MIC
    expect(play.locator("#play-note")).to_contain_text("Playing")
    play.get_by_role("button", name="Stop").click()
    expect(play.locator("#play-note")).to_have_text("Stopped.")
    shortest(play, repertoire)
    play.get_by_role("group", name="Piano").get_by_role("button", name="Virtual").click()
    play.get_by_role("button", name="Start").click()  # the rig plays every part
    expect(play.locator("#play-note")).to_have_text("Done.", timeout=60_000)
    play.close()


def test_a_server_without_a_rig_of_its_own_has_no_virtual_xylophone(
    page, browser, device, repertoire
):
    expect_info = device.api("GET", "/api/info")[1]
    play = browser.new_page(viewport={"width": 390, "height": 800})
    play.goto(board_link(page, device, repertoire))
    xylophone = play.get_by_role("group", name="Xylophone")
    xylophone.get_by_role("button", name="Virtual").click()
    expect(play.locator("#play-note")).to_contain_text("no rig of its own")
    expect(xylophone.get_by_role("button", name="Bottle rig")).to_have_attribute(
        "aria-pressed", "true"
    )
    expect(play.locator("#status")).to_contain_text(f"with {expect_info['link']}")
    play.close()


def test_a_choice_made_while_the_rig_loads_keeps_the_status_true(page, browser, device, repertoire):
    """Virtual pressed before the page has its rig: the first answer, coming back while the
    choice is being asked, is shown as the board's rig it was asked for (as on a slow
    machine, here held back)."""
    expect_info = device.api("GET", "/api/info")[1]
    play = browser.new_page(viewport={"width": 390, "height": 800})
    held = []
    play.route("**/v1/live/rig*", lambda route: held.append(route))
    play.goto(board_link(page, device, repertoire))
    while not held:
        play.wait_for_timeout(20)
    play.get_by_role("group", name="Xylophone").get_by_role("button", name="Virtual").click()
    while len(held) < 2:
        play.wait_for_timeout(20)
    first, virtual = held
    first.continue_()  # the board's rig comes back while Virtual is still being asked
    play.wait_for_timeout(200)
    virtual.continue_()  # refused: the site has no rig of its own
    expect(play.locator("#play-note")).to_contain_text("no rig of its own")
    expect(play.locator("#status")).to_contain_text(f"with {expect_info['link']}")
    play.close()


# A rig that dialed the server: practice through the server, from anywhere ------------


def test_the_rig_s_link_to_a_server_is_set_with_its_key(page, device, repertoire):
    use_servers(device, repertoire)
    page.goto(device.http_url)
    unfold(page, "Settings")
    page.locator("#wifi-password").fill("correct horse")
    page.get_by_label("Duet website to stay linked to").select_option(repertoire)
    page.locator("#dial-key").fill(KEY)
    page.get_by_role("button", name="Save", exact=True).click()
    expect(page.locator("#settings-message")).to_contain_text("Saved")
    settings = device.api("GET", "/api/settings")[1]
    assert (settings["dial"], settings["dial_key_set"]) == (repertoire, True)
    assert KEY not in str(settings)


def test_the_play_page_is_the_linked_website_s_when_it_is_up(page, device, repertoire):
    """With two websites up, the button opens the one the rig is linked to, though it is
    listed second: a website on the internet reaches the board only over its link."""
    linked = LibraryServer()
    use_servers(device, repertoire, linked.url)
    dial = {"state": "connected", "server": linked.url, "link": "rig://sim-1", "key": KEY}

    def linked_to_it(route):
        route.fulfill(json=route.fetch().json() | {"dial": dial})

    page.route("**/api/info", linked_to_it)
    page.goto(device.http_url)
    expect(page.locator("#server-list li[data-state=up]")).to_have_count(2)
    link = page.get_by_role("link", name="Open the Play page")
    through_link = rf"^{re.escape(linked.url)}/#.*rig%3A%2F%2Fsim-1"
    expect(link).to_have_attribute("href", re.compile(through_link))
    page.unroute_all(behavior="wait")
    linked.stop()


def test_a_practice_through_the_server_reaches_the_rig_over_the_link_it_dialed(
    page, browser, device
):
    """The rig's page, told by the rig that it is linked to the server (as the ESP32 says
    once it has dialed; here a simulated rig dials in its place), sends the server's Play
    page rig://<device id> with the rig's key: the server plays it over the dialed link."""
    server = LibraryServer(rig_keys=RigKeys({"sim-1": KEY}))
    rig = Dialing(server, "sim-1")
    assert eventually(lambda: "sim-1" in DIALED.connected(), 5)
    dial = {"state": "connected", "server": server.url, "link": "rig://sim-1", "key": KEY}

    def linked(route):
        info = route.fetch().json()
        route.fulfill(json=info | {"dial": dial})

    page.route("**/api/info", linked)
    play = browser.new_page(viewport={"width": 390, "height": 800})
    play.goto(board_link(page, device, server.url))
    expect(page.locator("#dial-note")).to_have_text(
        f"Linked to {server.url}: it reaches the rig from anywhere."
    )
    shortest(play, server.url)
    play.get_by_role("group", name="Piano").get_by_role("button", name="Virtual").click()
    with play.expect_request("**/v1/live") as asked:
        play.get_by_role("button", name="Start").click()
    assert asked.value.post_data_json["link"] == "rig://sim-1"
    assert asked.value.post_data_json["rig_key"] == KEY
    expect(play.locator("#play-note")).to_have_text("Done.", timeout=60_000)
    assert rig.device.commands > 0  # the dialed rig played it
    play.close()
    page.unroute_all(behavior="wait")  # the page asks again as it closes: answer it first
    rig.hang_up()
    server.stop()
