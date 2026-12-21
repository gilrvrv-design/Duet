"""The connect page (GET /v1/connect): how to connect a rig, its first section putting a rig
on a new Wi-Fi with a QR code that joins the rig's own setup network."""

import re

import pytest
import segno
from fastapi.testclient import TestClient
from playwright.sync_api import expect

from duet.protocol import JOIN_TIMEOUT_MS, SETUP_SSID
from duet.studio.api.app import create_app
from duet.studio.api.codecs import new_store
from duet.studio.api.routes.setup import JOIN_SETUP, qr_svg
from test_web_servers import LibraryServer


def test_the_code_joins_the_open_setup_network():
    assert JOIN_SETUP == "WIFI:T:nopass;S:Duet-setup;;"


def test_the_page_s_code_is_the_qr_code_of_the_join_with_its_quiet_zone():
    html = TestClient(create_app(store=new_store(), live_inputs={})).get("/v1/connect").text
    (code,) = re.findall(r"<svg.*?</svg>", html, re.S)
    assert code == qr_svg(JOIN_SETUP, f"Join {SETUP_SSID}")
    made = segno.make(JOIN_SETUP, micro=False)
    side = made.symbol_size()[0]  # its modules and the quiet zone, 4 a side
    assert side == len(made.matrix) + 8
    assert f'viewBox="0 0 {side} {side}"' in code
    assert f'<path fill="#fff" d="M0 0h{side}v{side}h' in code  # white under all of it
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
    phone.goto(f"{hub}/v1/connect")
    expect(phone.locator(".site-nav [aria-current=page]")).to_have_text("Connect")
    section = phone.get_by_role("region", name="Connect a rig to Wi-Fi")
    steps = section.locator("ol.steps > li")
    expect(steps).to_have_count(4)
    seconds = JOIN_TIMEOUT_MS // 1000
    expect(steps.first).to_have_text(
        f"Away from its saved Wi-Fi, the rig opens its own network, {SETUP_SSID}, "
        f"after {seconds} s."
    )
    expect(steps.nth(1)).to_contain_text("Scan to join it.")
    code = steps.nth(1).locator("svg")
    expect(code).to_be_visible()
    box = code.bounding_box()
    assert box["width"] > 120 and abs(box["width"] - box["height"]) < 1
    expect(steps.nth(2)).to_contain_text("a phone hotspot works")
    expect(steps.nth(3)).to_contain_text("stays linked to its Duet website")
    phone.close()
    assert not errors
