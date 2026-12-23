"""The microphone test (GET /v1/mic): the board in the address listens as in a practice
(POST /v1/live/listen), and each note it hears lights on the page's piano. The browser,
the Hub and the firmware as a PC program, whose simulated microphone hears C4, E4 and G4
(duet_sim_hal.hpp's ScriptedPianist), end to end."""

import pytest
from playwright.sync_api import expect

from duet.instruments.profile import keyboard_profile, robot_profile
from duet.music.pitch import HEARD_RANGE, is_black_key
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
    phone.get_by_role("button", name="Stop", exact=True).click()  # not "Stop learning"
    expect(phone.locator("#state")).to_have_text("Stopped.")
    expect(phone.get_by_role("button", name="Start listening")).to_be_enabled()


def test_what_names_the_notes_is_chosen_and_one_made_the_default(hub, device, phone):
    """The three ways: one chosen listens, whatever the default; the default, kept in the
    browser, is chosen when the page opens."""
    link = device.serial_url.replace(":", "%3A").replace("/", "%2F")
    phone.goto(f"{hub}/v1/mic#link={link}&profile=bottles-v1&mic=1")
    ways = phone.get_by_role("group", name="Notes named").get_by_role("button")
    default = phone.locator("#default")
    expect(ways).to_have_text(["On the rig", "On the website", "Basic Pitch (trial)"])
    expect(ways.nth(0)).to_have_attribute("aria-pressed", "true")
    expect(default).to_have_text("Default, used in practices: On the rig.")
    expect(phone.get_by_role("button", name="This is the default")).to_be_disabled()
    ways.nth(2).click()
    expect(phone.locator("#piano .key.unheard")).to_have_count(0)  # it names every key
    expect(default).to_contain_text("On the rig")  # chosen to try only
    phone.get_by_role("button", name="Start listening").click()
    expect(phone.locator("#board")).to_contain_text("(named by Basic Pitch)")
    expect(ways.nth(0)).to_be_disabled()  # held while it listens
    expect(phone.locator("#heard li")).to_have_text(["G4", "E4", "C4"])
    phone.get_by_role("button", name="Stop", exact=True).click()
    expect(ways.nth(0)).to_be_enabled()
    phone.get_by_role("button", name="Make it the default").click()
    expect(default).to_have_text("Default, used in practices: Basic Pitch (trial).")
    phone.reload()
    expect(ways.nth(2)).to_have_attribute("aria-pressed", "true")


def test_a_way_the_site_does_not_have_for_the_board_is_off_and_says_why(hub, phone, monkeypatch):
    """A board that dialed in is not heard by its own ears, nor any by Basic Pitch where it
    is not installed."""
    monkeypatch.setattr("duet.listener.rig_ears.installed", lambda: False)
    phone.goto(f"{hub}/v1/mic#lights=rig%3A%2F%2Fpiano-1&lights_key=k&mic=1")
    ways = phone.get_by_role("group", name="Notes named").get_by_role("button")
    expect(ways.nth(1)).to_have_attribute("aria-pressed", "true")
    expect(ways.nth(0)).to_be_disabled()
    expect(ways.nth(2)).to_be_disabled()
    said = phone.locator("#hearing-what")
    expect(said).to_contain_text("On the rig: a rig linked to the website has too little memory")
    expect(said).to_contain_text("Basic Pitch (trial): not installed on this site.")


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


def test_the_nav_keeps_the_board_on_every_page(hub, phone):
    board = "#lights=tcp%3A%2F%2F127.0.0.1%3A9&lights_key=k&mic=1"
    phone.goto(f"{hub}/{board}")
    nav = phone.get_by_role("navigation", name="Duet's pages")
    nav.get_by_role("link", name="Microphone").click()
    expect(phone).to_have_url(f"{hub}/v1/mic{board}")
    nav.get_by_role("link", name="Play").click()
    expect(phone).to_have_url(f"{hub}/{board}")
    nav.get_by_role("link", name="How it works").click()  # every page: back on Play, kept
    expect(phone).to_have_url(f"{hub}/v1/how{board}")


def test_the_keyboard_is_learned_key_by_key_and_then_heard_by_it(
    device, piano_device, phone, monkeypatch
):
    """Learn this keyboard, on the piano's own board set up for C4-C5: each key lights
    in turn and is asked for; C4 and E4 are learned from the simulated pianist, the keys
    between skipped, and learning stopped at F4; what is kept is shown, the test then
    hears the rig by it (named on the website), and Forget forgets it."""
    monkeypatch.setenv("DUET_HEARING", "hub")
    c4_to_c5 = {"low": 60, "high": 72, "strip_key": 60}
    assert piano_device.api("POST", "/api/piano", c4_to_c5)[0] == 200
    server = LibraryServer(rig=ServerRig(device.serial_url, "bottles-v1"))
    try:
        lights = piano_device.serial_url.replace(":", "%3A").replace("/", "%2F")
        phone.goto(f"{server.url}/v1/mic#lights={lights}&mic=1")
        kept, asking = phone.locator("#kept"), phone.locator("#asking")
        expect(kept).to_have_text(
            "Nothing learned for this rig yet: each key is heard as a typical piano's."
        )
        expect(phone.get_by_role("button", name="Forget")).to_be_hidden()
        phone.get_by_role("button", name="Learn this keyboard").click()
        expect(asking).to_have_text("Play C4 once, when it lights (1 of 13).")
        expect(phone.locator('#piano [data-pitch="60"]')).to_have_class("key asked")
        for key in ("C♯4", "D4", "D♯4"):  # the simulated pianist plays none of them
            expect(asking).to_contain_text(f"Play {key} once")
            phone.get_by_role("button", name="Skip").click()
        expect(asking).to_contain_text("Play F4 once", timeout=10_000)
        phone.get_by_role("button", name="Stop learning").click()
        expect(asking).to_have_text("Done. Start listening above to try it.")
        expect(phone.locator("#learned li")).to_have_text(
            ["C4 learned", "C♯4 skipped", "D4 skipped", "D♯4 skipped", "E4 learned"]
        )
        expect(kept).to_have_text(
            "Learned for this rig: 2 keys, C4 to E4. Each is heard by its own sound."
        )
        expect(phone.locator("#piano .key.learned")).to_have_count(2)
        phone.get_by_role("button", name="Start listening").click()
        expect(phone.locator("#heard li")).to_have_text(["G4", "E4", "C4"])
        expect(phone.locator("#board")).to_contain_text("(named on the website)")
        phone.get_by_role("button", name="Stop", exact=True).click()
        expect(phone.locator("#state")).to_have_text("Stopped.")
        phone.get_by_role("button", name="Forget").click()
        expect(kept).to_contain_text("Nothing learned for this rig yet")
        expect(phone.locator("#piano .key.learned")).to_have_count(0)
    finally:
        server.stop()
