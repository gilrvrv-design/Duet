"""The setup page (GET /v1/setup): how to set up the system, its first section putting a rig
on a new Wi-Fi with a QR code that joins the rig's own setup network, its second updating a
rig's firmware, which the Play and Microphone pages link to for a rig on other firmware."""

import asyncio
import concurrent.futures
import re
import threading
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient
from playwright.sync_api import expect

from duet.protocol import JOIN_TIMEOUT_MS, PROTOCOL, SETUP_SSID
from duet.rig_sim.server import SimulatedDevice
from duet.studio.api.app import create_app
from duet.studio.api.codecs import new_store
from duet.studio.api.routes.setup import (
    BOARDS,
    INSTALL,
    UPDATE_FIRMWARE,
    UPLOADED,
    join_qr,
    upload,
)
from helpers import _ended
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


def test_the_page_gives_each_board_s_upload_command(hub, browser):
    phone = browser.new_page(viewport={"width": 390, "height": 800})
    phone.goto(f"{hub}{UPDATE_FIRMWARE}")
    section = phone.get_by_role("region", name="Update the rig's firmware")
    expect(section).to_be_in_viewport()
    expect(section).to_contain_text(INSTALL)
    boards = section.locator("ul.boards > li")
    expect(boards).to_have_text([f"{name}: {upload(env)}" for name, env in BOARDS.items()])
    expect(section).to_contain_text(UPLOADED)
    expect(section).to_contain_text(f"protocol {PROTOCOL}")
    phone.close()


@pytest.fixture
def old_rig():
    """A rig on firmware of the protocol before this Hub's, on ws://, from its own thread."""
    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, daemon=True).start()
    port = concurrent.futures.Future()
    device = SimulatedDevice(protocol=PROTOCOL - 1)
    serving = asyncio.run_coroutine_threadsafe(device.serve(port=0, ready=port.set_result), loop)
    yield f"ws://127.0.0.1:{port.result(5)}"
    serving.cancel()
    asyncio.run_coroutine_threadsafe(_ended(), loop).result(5)  # its sockets closed
    loop.call_soon_threadsafe(loop.stop)


def test_a_rig_on_other_firmware_is_answered_with_where_to_update_it(old_rig):
    client = TestClient(create_app(store=new_store(), live_inputs={}))
    answer = client.post("/v1/live/board", json={"link": old_rig, "profile": "bottles-v1"}).json()
    assert answer["answers"] is False
    assert f"speaks protocol {PROTOCOL - 1}" in answer["detail"]
    assert answer["update"] == UPDATE_FIRMWARE


@pytest.mark.parametrize("page", ["/", "/v1/mic"])
def test_a_rig_on_other_firmware_links_to_the_update_steps(hub, old_rig, browser, page):
    phone = browser.new_page(viewport={"width": 390, "height": 800})
    errors = []
    phone.on("pageerror", lambda e: errors.append(str(e)))
    phone.goto(f"{hub}{page}#link={quote(old_rig, safe='')}&profile=bottles-v1&mic=1")
    link = phone.get_by_role("link", name="Update its firmware")
    expect(link).to_have_attribute("href", UPDATE_FIRMWARE)
    link.click()
    expect(phone.get_by_role("region", name="Update the rig's firmware")).to_be_in_viewport()
    phone.close()
    assert not errors
