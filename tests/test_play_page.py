"""The page for playing a duet with the server's rig (GET /): a person picks a song and
plays the piano part on the page while the rig, the firmware as a PC program, plays the
bottles. The browser, the Hub and the firmware, end to end."""

import json
import os

import pytest
from playwright.sync_api import expect, sync_playwright

from duet.studio.api.context import ServerRig
from helpers import ROOT, eventually
from test_web_servers import LibraryServer


@pytest.fixture(scope="module")
def chromium():
    """A browser of these tests' own, closed after them: Playwright's event loop must not
    outlive them, or later tests cannot run theirs."""
    with sync_playwright() as p:
        launched = p.chromium.launch(executable_path=os.environ.get("DUET_CHROMIUM"))
        yield launched
        launched.close()


@pytest.fixture
def hub(device):
    server = LibraryServer(rig=ServerRig(device.serial_url, "bottles-v1"))
    yield server.url
    server.stop()


@pytest.fixture
def phone(chromium):
    opened = chromium.new_page(viewport={"width": 390, "height": 800})
    errors = []
    opened.on("pageerror", lambda e: errors.append(str(e)))
    yield opened
    opened.close()
    assert not errors


def test_a_person_plays_the_piano_part_while_the_rig_waits_for_them(hub, phone):
    import httpx

    two_notes = json.loads((ROOT / "tests" / "data" / "two-notes.json").read_text())
    song = httpx.post(f"{hub}/v1/songs", json=two_notes).json()
    phone.goto(hub)
    expect(phone.locator("#status")).to_contain_text("bottles-v1")
    phone.select_option("#song", song["id"])
    expect(phone.locator("#song-note")).to_contain_text("your notes C4–C4")
    phone.get_by_role("button", name="Wait for me").click()
    phone.get_by_role("button", name="Start").click()
    expect(phone.locator("#play-note")).to_contain_text("Playing")

    def played_until_done() -> bool:  # the computer's A key is C4, the pianist's note
        phone.keyboard.press("a")
        return phone.locator("#result-card").is_visible()

    assert eventually(played_until_done, 30, every_s=0.4), phone.locator("#play-note").inner_text()
    expect(phone.locator("#result")).to_contain_text("waited")
    assert phone.evaluate("document.documentElement.scrollWidth") <= 390  # no sideways scroll


def test_without_a_rig_the_page_says_so(chromium):
    server = LibraryServer()
    try:
        opened = chromium.new_page()
        opened.goto(server.url)
        expect(opened.locator("#status")).to_contain_text("No rig")
        expect(opened.get_by_role("button", name="Start")).to_be_disabled()
        opened.close()
    finally:
        server.stop()


def test_one_command_starts_the_hub_with_its_rig(tmp_path):
    """tools/serve_with_rig.py, as the container and Codespaces run it."""
    import subprocess
    import sys

    import httpx

    from helpers import free_port

    port = free_port()
    server = subprocess.Popen(
        [sys.executable, str(ROOT / "tools" / "serve_with_rig.py"), "--port", str(port)],
        cwd=tmp_path,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:

        def offers_its_rig() -> bool:
            try:
                return httpx.get(f"http://127.0.0.1:{port}/v1/live/rig").status_code == 200
            except httpx.ConnectError:
                return False

        assert eventually(offers_its_rig, 120, every_s=0.5)
        assert "Rain on the Bottles" in httpx.get(f"http://127.0.0.1:{port}/v1/songs").text
        assert "<title>Duet</title>" in httpx.get(f"http://127.0.0.1:{port}/").text
    finally:
        server.terminate()
        server.wait(timeout=10)
