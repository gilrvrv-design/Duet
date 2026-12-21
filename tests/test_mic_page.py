"""The microphone test (GET /v1/mic): the board in the address listens as in a practice
(POST /v1/live/listen), and each note it hears lights on the page's piano. The browser,
the Hub and the firmware as a PC program, whose simulated microphone hears C4, E4 and G4
(duet_sim_hal.hpp's ScriptedPianist), end to end."""

import pytest
from playwright.sync_api import expect

from duet.instruments.profile import keyboard_profile, robot_profile
from duet.listener.mic import HEARD_RANGE
from duet.music.pitch import is_black_key
from duet.rig_sim.view import stage
from duet.studio.api.context import ServerRig
from test_web_servers import LibraryServer


@pytest.fixture
def hub(device):
    server = LibraryServer(rig=ServerRig(device.serial_url, "bottles-v1"))
    yield server.url
    server.stop()


@pytest.fixture
def phone(browser):
    opened = browser.new_page(viewport={"width": 390, "height": 800})
    errors = []
    opened.on("pageerror", lambda e: errors.append(str(e)))
    yield opened
    opened.close()
    assert not errors


def test_each_note_the_board_hears_lights_its_key(hub, device, phone):
    link = device.serial_url.replace(":", "%3A").replace("/", "%2F")
    phone.goto(f"{hub}/v1/mic#link={link}&profile=bottles-v1&mic=1")
    expect(phone.locator("#board")).to_contain_text(f"Rig: {device.serial_url} (")
    assert phone.locator("#piano .key").count() == 88
    assert_black_keys_sit_where_the_site_has_them(phone)
    expect(phone.locator("#range")).to_contain_text("Heard from C3 to C6")
    assert phone.locator("#piano .key:not(.unheard)").count() == HEARD_RANGE[1] - HEARD_RANGE[0] + 1
    phone.get_by_role("button", name="Start listening").click()
    for pitch in (60, 64, 67):
        phone.wait_for_selector(f'#piano [data-pitch="{pitch}"].lit')
    expect(phone.locator("#heard li")).to_have_text(["G4", "E4", "C4"])  # the latest first
    expect(phone.locator("#board")).to_contain_text("Listening: ")
    expect(phone.locator("#board")).to_contain_text(f"at {device.serial_url} (named on the rig)")
    phone.get_by_role("button", name="Stop").click()
    expect(phone.locator("#state")).to_have_text("Stopped.")
    expect(phone.get_by_role("button", name="Start listening")).to_be_enabled()


def assert_black_keys_sit_where_the_site_has_them(phone):
    """Each black key's middle where the site's key geometry puts it, as the Play page
    draws it: across the white keys, in mm from the lowest key's left edge."""
    piano = stage(robot_profile(), keyboard_profile())["piano"]
    whole = phone.locator("#piano").bounding_box()
    mm_wide = (
        sum(not is_black_key(m) for m in range(piano["low"], piano["high"] + 1))
        * piano["white_key_mm"]
    )
    for pitch in (22, 66, 106):  # A♯0, F♯4, A♯7: each off the gap between its whites
        a, b = piano["keys"][pitch - piano["low"]]["mm"]
        key = phone.locator(f'#piano [data-pitch="{pitch}"]').bounding_box()
        middle = (key["x"] - whole["x"] + key["width"] / 2) / whole["width"]
        assert abs(middle - (a + b) / 2 / mm_wide) * whole["width"] < 0.25


def test_without_a_board_with_a_microphone_it_says_so_and_nothing_else(hub, phone):
    phone.goto(f"{hub}/v1/mic")
    expect(phone.locator("#board")).to_have_text("No rig with a microphone is connected.")
    expect(phone.get_by_role("button", name="Start listening")).to_be_hidden()
    expect(phone.locator("#piano")).to_be_hidden()


def test_the_play_page_links_to_it_with_its_board(hub, phone):
    board = "#lights=tcp%3A%2F%2F127.0.0.1%3A9&lights_key=k&mic=1"
    phone.goto(f"{hub}/{board}")
    test = phone.get_by_role("link", name="Test the microphone")
    expect(test).to_have_attribute("href", f"/v1/mic{board}")
    phone.goto(hub)
    expect(phone.get_by_role("link", name="Test the microphone")).to_be_hidden()


def test_the_nav_keeps_the_board_between_play_and_the_microphone(hub, phone):
    board = "#lights=tcp%3A%2F%2F127.0.0.1%3A9&lights_key=k&mic=1"
    phone.goto(f"{hub}/{board}")
    nav = phone.get_by_role("navigation", name="Duet's pages")
    nav.get_by_role("link", name="Microphone").click()
    expect(phone).to_have_url(f"{hub}/v1/mic{board}")
    nav.get_by_role("link", name="Play").click()
    expect(phone).to_have_url(f"{hub}/{board}")
    nav.get_by_role("link", name="How it works").click()
    expect(phone).to_have_url(f"{hub}/v1/how")
