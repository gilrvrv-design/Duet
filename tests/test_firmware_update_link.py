"""A rig on other firmware: the board check answers with where to update it, and the Play
and Microphone pages link there (the setup page's "Update the rig's firmware")."""

import asyncio
import concurrent.futures
import threading
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient
from playwright.sync_api import expect

from duet.protocol import PROTOCOL
from duet.rig_sim.server import SimulatedDevice
from duet.studio.api.app import create_app
from duet.studio.api.codecs import new_store
from duet.studio.api.firmware_update import LINK
from helpers import _ended
from test_web_servers import LibraryServer


@pytest.fixture
def hub():
    server = LibraryServer()
    yield server.url
    server.stop()


@pytest.fixture
def old_rig():
    """A rig on firmware of the protocol before this Hub's, on ws://, from its own thread."""
    yield from _served(SimulatedDevice(protocol=PROTOCOL - 1))


@pytest.fixture
def newer_rig():
    """A rig on firmware of the protocol after this Hub's."""
    yield from _served(SimulatedDevice(protocol=PROTOCOL + 1))


def _served(device: SimulatedDevice):
    """``device`` on ws://, from its own thread: its address."""
    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, daemon=True).start()
    port = concurrent.futures.Future()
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
    assert "its firmware is older: update it" in answer["detail"]
    assert answer["update"] == LINK
    assert "off" not in answer  # it is on


def test_a_rig_on_newer_firmware_is_answered_with_the_hub_to_update(newer_rig):
    client = TestClient(create_app(store=new_store(), live_inputs={}))
    answer = client.post("/v1/live/board", json={"link": newer_rig, "profile": "bottles-v1"}).json()
    assert answer["answers"] is False
    assert "its firmware is newer: update the Hub" in answer["detail"]
    assert "update" not in answer  # the link is to the firmware's steps


@pytest.mark.parametrize("page", ["/", "/v1/mic"])
def test_a_rig_on_other_firmware_links_to_the_update_steps(hub, old_rig, browser, page):
    phone = browser.new_page(viewport={"width": 390, "height": 800})
    errors = []
    phone.on("pageerror", lambda e: errors.append(str(e)))
    phone.goto(f"{hub}{page}#link={quote(old_rig, safe='')}&profile=bottles-v1&mic=1")
    link = phone.get_by_role("link", name="Update its firmware")
    expect(link).to_have_attribute("href", LINK)
    link.click()
    expect(phone.get_by_role("region", name="Update the rig's firmware")).to_be_in_viewport()
    phone.close()
    assert not errors
