"""The Songs page (GET /v1/repertoire): the repertoire searched, each song's score drawn
from its notes, its MIDI, its Play link, and the changes that make new versions: off, with
the reason, while the server's songs are read-only (DUET_SONGS_READ_ONLY=1)."""

import re

import pytest
from fastapi.testclient import TestClient
from playwright.sync_api import expect

from duet.studio.api.app import create_app
from duet.studio.api.codecs import new_store
from duet.studio.api.context import ServerRig
from test_web_servers import LibraryServer

EXAMPLES = ["Sunrise", "Rain", "Rain on the Bottles", "Night walk"]  # newest first
READ_ONLY = "songs are read-only on this server"


@pytest.fixture
def songs(request):
    """The page on a server with the example songs; read-only if the test's parameter
    says so."""
    server = LibraryServer(songs_read_only=request.param)
    yield f"{server.url}/v1/repertoire"
    server.stop()


@pytest.fixture
def phone(browser):
    opened = browser.new_page(viewport={"width": 390, "height": 844})
    errors = []
    opened.on("pageerror", lambda e: errors.append(str(e)))
    yield opened
    opened.close()
    assert not errors


def test_the_page_is_served_and_the_health_says_whether_songs_are_read_only():
    for read_only in (True, False):
        client = TestClient(
            create_app(store=new_store(), live_inputs={}, songs_read_only=read_only)
        )
        html = client.get("/v1/repertoire").text
        assert "<title>Duet Songs</title>" in html
        assert re.findall(r"<option>(\d)</option>", html) == ["1", "2", "3", "4", "5"]  # levels
        assert client.get("/v1/health").json()["songs_read_only"] is read_only


@pytest.mark.parametrize("songs", [True], indirect=True)
def test_read_only_the_songs_are_listed_searched_drawn_and_downloaded_but_not_changed(songs, phone):
    phone.goto(songs)
    cards = phone.locator(".song")
    expect(cards.locator("summary strong")).to_have_text(EXAMPLES)
    first = phone.locator(".song[open]")
    expect(first).to_have_count(1)
    expect(first.locator("summary")).to_contain_text(re.compile(r"\d+ bpm · level \d · \d+ bars"))
    expect(first.locator(".score svg rect.bottles").first).to_be_attached()  # its score
    expect(first.locator(".score svg rect.piano").first).to_be_attached()
    expect(first.locator(".versions")).to_contain_text("v1 original")

    with phone.expect_download() as downloading:
        first.get_by_role("link", name="MIDI ↓").click()
    download = downloading.value
    assert download.suggested_filename == "Sunrise.mid"
    with open(download.path(), "rb") as midi:
        assert midi.read(4) == b"MThd"

    for name in ("Slower", "Faster", "Easier", "Swap parts"):
        expect(first.get_by_role("button", name=name)).to_be_disabled()
    expect(first.locator(".change-note")).to_contain_text(READ_ONLY)
    expect(phone.locator("#add-run")).to_be_disabled()
    expect(phone.locator("#add-note")).to_contain_text(READ_ONLY)
    expect(phone.locator("#status")).to_have_text("Songs read-only")

    phone.fill("#q", "rain")
    expect(cards.locator("summary strong")).to_have_text(["Rain", "Rain on the Bottles"])
    phone.locator(".song summary", has_text="Rain on the Bottles").click()  # opened: drawn
    expect(cards.nth(1).locator(".score svg rect").first).to_be_attached()
    phone.fill("#q", "xylophone")
    expect(phone.locator(".empty")).to_have_text("No songs match “xylophone”.")
    assert phone.evaluate("document.documentElement.scrollWidth") <= 390  # no sideways scroll


@pytest.mark.parametrize("songs", [False], indirect=True)
def test_a_variation_makes_a_new_version_and_the_list_shows_it(songs, phone):
    phone.goto(songs)
    first = phone.locator(".song[open]")
    expect(first.locator("summary strong")).to_have_text("Sunrise")
    expect(phone.locator("#add-run")).to_be_enabled()
    expect(phone.locator("#status")).to_have_text("Songs editable")
    first.get_by_role("button", name="Slower").click()

    cards = phone.locator(".song")
    expect(cards).to_have_count(5)
    made = phone.locator(".song[open]").first  # the new version, opened, newest first
    expect(made.locator("summary")).to_contain_text("Sunrise")
    expect(made.locator("summary .v")).to_have_text("v2")
    expect(made.locator("summary .facts")).to_contain_text("85 bpm")  # 100 bpm, slower
    expect(made.locator(".change-note")).to_contain_text("Made v2")
    expect(made.locator(".versions")).to_contain_text("v1 original (100 bpm) · v2 slower (85 bpm)")
    expect(made.get_by_role("button", name="Faster")).to_be_enabled()


@pytest.fixture
def hub_with_rig(device):
    server = LibraryServer(rig=ServerRig(device.serial_url, "bottles-v1"))
    yield server.url
    server.stop()


def test_play_opens_the_play_page_with_the_song_chosen(hub_with_rig, phone):
    phone.goto(f"{hub_with_rig}/v1/repertoire")
    phone.fill("#q", "night")
    card = phone.locator(".song[open]")
    expect(card.locator("summary strong")).to_have_text("Night walk")
    song_id = card.get_attribute("data-id")
    card.get_by_role("link", name="Play →").click()
    expect(phone).to_have_url(f"{hub_with_rig}/?song={song_id}")
    expect(phone.locator("#song")).to_have_value(song_id)
    expect(phone.locator("#song-note")).to_contain_text("16 bars · 132 bpm")
