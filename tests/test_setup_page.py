"""The setup page (GET /v1/setup): how to set up the system, its first section putting a rig
on a new Wi-Fi with a QR code that joins the rig's own setup network, its second updating a
rig's firmware."""

import re

import pytest
from fastapi.testclient import TestClient
from playwright.sync_api import expect

from duet.protocol import BOTTLES_SETUP_SSID, JOIN_TIMEOUT_MS, PROTOCOL, SETUP_SSID
from duet.studio.api.app import create_app
from duet.studio.api.codecs import new_store
from duet.studio.api.firmware_update import (
    BOARDS,
    INSTALL,
    LATEST,
    LINK,
    MAC_LATEST,
    MAC_UPLOAD,
    MAC_UPLOAD_TO_PORT,
    ONLINE,
    UPLOADED,
    upload,
)
from duet.studio.api.routes.setup import join_qr
from test_web_servers import LibraryServer


def test_the_page_s_code_joins_the_setup_network_black_on_white():
    html = TestClient(create_app(store=new_store(), live_inputs={})).get("/v1/setup").text
    (code,) = re.findall(r"<svg.*?</svg>", html, re.S)
    assert code == join_qr()
    assert '<path fill="#fff"' in code  # a white ground, so it reads on a dark page
    words = re.sub(r"<svg.*?</svg>|<[^>]+>", " ", html).lower().split()
    assert "you" not in words and "server" not in words


@pytest.fixture
def hub():
    server = LibraryServer()
    yield server.url
    server.stop()


def test_the_page_shows_the_steps_and_the_code(hub, browser):
    phone = browser.new_page(viewport={"width": 390, "height": 800})
    errors = []
    phone.on("pageerror", lambda e: errors.append(str(e)))
    phone.goto(f"{hub}/v1/setup")
    section = phone.get_by_role("region", name="Connect a rig to Wi-Fi")
    steps = section.locator("ol.steps > li")
    expect(steps).to_have_count(4)
    seconds = JOIN_TIMEOUT_MS // 1000
    expect(steps.first).to_have_text(
        f"Away from its saved Wi-Fi, the rig opens its own network, {SETUP_SSID} "
        f"(the bottle rig: {BOTTLES_SETUP_SSID}), after {seconds} s."
    )
    expect(steps.nth(1)).to_contain_text(f"Scan to join {SETUP_SSID}")
    code = steps.nth(1).locator("svg")
    expect(code).to_be_visible()
    box = code.bounding_box()
    assert box["width"] > 120 and abs(box["width"] - box["height"]) < 1
    expect(steps.nth(2)).to_contain_text("a phone hotspot works")
    expect(steps.nth(3)).to_contain_text("stays linked to its Duet website")
    phone.close()
    assert not errors


def test_the_page_gives_each_board_s_upload_command(hub, browser):
    phone = browser.new_page(viewport={"width": 390, "height": 800})
    phone.goto(f"{hub}{LINK}")
    section = phone.get_by_role("region", name="Update the rig's firmware")
    expect(section).to_be_in_viewport()
    expect(section).to_contain_text(INSTALL)
    boards = section.locator("ul.boards > li")
    expect(boards).to_have_text([f"{name}: {upload(env)}" for name, env in BOARDS.items()])
    expect(section).to_contain_text(UPLOADED)
    expect(section).to_contain_text(ONLINE)
    expect(section).to_contain_text(LATEST)
    expect(section.locator("pre")).to_have_text([MAC_LATEST, MAC_UPLOAD, MAC_UPLOAD_TO_PORT])
    width = phone.evaluate("document.documentElement.scrollWidth")
    assert width == 390  # a long command is not cut, nor does it widen the page
    expect(section).to_contain_text(f"protocol {PROTOCOL}")
    phone.close()
