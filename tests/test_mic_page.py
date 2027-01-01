"""The microphone test (GET /v1/mic): the board in the address listens as in a practice
(POST /v1/live/listen), and each note it hears lights on the page's piano. The browser,
the Hub and the firmware as a PC program, whose simulated microphone hears C4, E4 and G4
(duet_sim_hal.hpp's ScriptedPianist), end to end."""

import json
import re
from pathlib import Path

import pytest
from playwright.sync_api import expect

from duet.conductor.rigs import LinkedRig
from duet.instruments.profile import keyboard_profile, robot_profile
from duet.listener.recording import SCRIPT, Recording
from duet.music.pitch import HEARD_RANGE, is_black_key
from duet.rig_sim.audio import SCRIPTED_PIANIST
from duet.rig_sim.view import stage
from duet.studio.api.context import ServerRig
from helpers import ROOT
from test_web_servers import LibraryServer


@pytest.fixture
def hub(device):
    server = LibraryServer(rig=ServerRig(LinkedRig(device.serial_url), "bottles-v1"))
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
    expect(phone.locator("#range")).to_contain_text("This method hears C3 to C6.")
    # each way's keys, on its row
    expect(phone.get_by_label("On the rig · C3 to C6")).to_be_checked()
    assert phone.locator("#piano .key:not(.unheard)").count() == HEARD_RANGE[1] - HEARD_RANGE[0] + 1
    phone.get_by_role("button", name="Start listening").click()
    for pitch in (60, 64, 67):
        phone.wait_for_selector(f'#piano [data-pitch="{pitch}"].lit')
    expect(phone.locator("#heard li")).to_have_text(["G4", "E4", "C4"])  # the latest first
    expect(phone.locator("#board")).to_contain_text("Listening: ")
    expect(phone.locator("#board")).to_contain_text(f"at {device.serial_url} (On the rig)")
    phone.get_by_role("button", name="Stop", exact=True).click()  # not "Stop learning"
    expect(phone.locator("#state")).to_have_text("Stopped.")
    expect(phone.get_by_role("button", name="Start listening")).to_be_enabled()


def test_how_it_listens_is_tried_then_saved_for_the_play_page(hub, device, phone):
    """The way chosen listens at once, here only; saved, the Play page uses it, and this page
    starts with it."""
    link = device.serial_url.replace(":", "%3A").replace("/", "%2F")
    phone.goto(f"{hub}/v1/mic#link={link}&profile=bottles-v1&mic=1")
    standard, profile, basic, board = (
        phone.locator(f'#ways [value="{way}"]')
        for way in ("hub-typical", "hub", "basic-pitch", "rig")
    )
    expect(board).to_be_checked()  # this site's own way
    expect(phone.locator("#record")).to_be_enabled()  # the board answered
    profile.check()
    expect(phone.locator("#what-hub")).to_contain_text("No keys saved yet")
    standard.check()
    expect(phone.locator("#range")).to_have_text(  # as a typical piano, and where to turn
        "This method hears C2 to C7. For the other keys, choose Basic Pitch."
    )
    expect(phone.locator("#piano .key.unheard")).to_have_count(88 - 61)
    basic.check()
    saved, save = phone.locator("#saved"), phone.get_by_role("button", name="Save for the Play")
    expect(saved).to_have_text("The Play page uses: On the rig.")
    expect(phone.locator("#piano .key.unheard")).to_have_count(0)  # it names every key
    phone.get_by_role("button", name="Start listening").click()
    expect(phone.locator("#board")).to_contain_text("(Basic Pitch)")
    expect(standard).to_be_disabled()  # held while it listens
    expect(phone.locator("#heard li")).to_have_text(["G4", "E4", "C4"])
    phone.get_by_role("button", name="Stop", exact=True).click()
    expect(standard).to_be_enabled()
    phone.reload()
    expect(board).to_be_checked()  # tried, not saved
    basic.check()
    save.click()
    expect(saved).to_have_text("The Play page uses: Basic Pitch.")
    expect(save).to_be_disabled()
    standard.check()  # tried only
    expect(saved).to_have_text("The Play page uses: Basic Pitch.")
    phone.goto(f"{hub}/#link={link}&profile=bottles-v1&mic=1")
    expect(phone.locator("#detection")).to_have_text("Pitch detection: Basic Pitch")
    phone.goto(f"{hub}/v1/mic#link={link}&profile=bottles-v1&mic=1")
    expect(basic).to_be_checked()


def test_a_way_the_site_does_not_have_for_the_board_is_off_and_says_why(hub, phone, monkeypatch):
    """A board that dialed in is not heard by its own ears, nor any by Basic Pitch where it
    is not installed."""
    monkeypatch.setattr("duet.listener.rig_ears.installed", lambda: False)
    phone.goto(f"{hub}/v1/mic#lights=rig%3A%2F%2Fpiano-1&lights_key=k&mic=1")
    ways = phone.locator("#ways label")
    expect(ways).to_contain_text(
        ["Duet's own", "The same", "Not on this Hub yet.", "too little memory"]
    )
    expect(ways.nth(1).get_by_role("radio")).to_be_checked()
    for off in (2, 3):
        expect(ways.nth(off).get_by_role("radio")).to_be_disabled()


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


def who_plays(phone):
    """The buttons Real, On screen and Virtual pianist, named as the Play page's."""
    return [
        phone.get_by_role("group", name="Piano").get_by_role("button", name=name)
        for name in ("Real", "On screen", "Virtual pianist")
    ]


def test_a_piano_rig_without_a_microphone_is_not_heard_rather_than_not_linked(hub, phone):
    phone.goto(f"{hub}/v1/mic#lights=tcp%3A%2F%2F127.0.0.1%3A9&lights_key=k")
    expect(who_plays(phone)[0]).to_be_disabled()
    expect(who_plays(phone)[0]).to_have_attribute("data-why", "not heard")


def test_without_a_board_the_virtual_pianist_is_listened_to(hub, phone):
    """The site's own simulated rig, whose pianist plays C4, E4 and G4."""
    phone.goto(f"{hub}/v1/mic")
    real, _, virtual = who_plays(phone)
    expect(virtual).to_have_attribute("aria-pressed", "true")
    expect(real).to_be_disabled()
    expect(real).to_have_attribute("data-why", "not linked")  # as on the Play page
    expect(phone.locator("#no-rig")).to_be_visible()  # how to use one
    phone.locator('#ways [value="hub-typical"]').check()
    phone.get_by_role("button", name="Start listening").click()
    expect(phone.locator("#board")).to_have_text(
        "Listening: the virtual pianist (Standard: any piano)."
    )
    expect(virtual).to_be_disabled()  # held while it listens
    expect(phone.locator("#heard li")).to_have_text(["✓ G4", "✓ E4", "✓ C4"])
    for tool in ("Learn this keyboard", "Record"):  # both shown, saying what they need
        section = phone.get_by_role("region", name=tool)
        expect(section.get_by_role("button", name=tool, exact=True)).to_be_disabled()
        expect(section.locator(".needs-rig")).to_be_visible()
    expect(phone.locator("#with-bottles")).to_be_visible()
    phone.get_by_role("button", name="Stop", exact=True).click()
    expect(virtual).to_be_enabled()


def test_the_real_piano_or_the_virtual_pianist_is_chosen(hub, device, phone):
    link = device.serial_url.replace(":", "%3A").replace("/", "%2F")
    phone.goto(f"{hub}/v1/mic#link={link}&profile=bottles-v1&mic=1")
    real, _, virtual = who_plays(phone)
    expect(real).to_have_attribute("aria-pressed", "true")  # the one in the address first
    expect(phone.locator("#record")).to_be_enabled()
    virtual.click()
    expect(phone.locator("#board")).to_contain_text("A simulated piano")
    expect(phone.locator("#try")).to_contain_text("the virtual pianist plays")
    expect(phone.locator("#record")).to_be_disabled()
    real.click()
    expect(phone.locator("#board")).to_contain_text(f"Rig: {device.serial_url} (")
    expect(phone.locator("#record")).to_be_enabled()


def test_the_xylophone_plays_in_the_background(hub, device, phone):
    """With bottles: while it listens, the page strikes a bottle every so often, tells the
    Hub of it, and then sounds it; not once back to keys only, nor without a real piano."""
    link = device.serial_url.replace(":", "%3A").replace("/", "%2F")
    said = []
    phone.on("websocket", lambda ws: ws.on("framesent", lambda sent: said.append(json.loads(sent))))
    phone.goto(f"{hub}/v1/mic#link={link}&profile=bottles-v1&mic=1")
    phone.evaluate(
        "() => { window.rung = []; sound.note = (pitch, voice) => rung.push([pitch, voice]); }"
    )
    part = phone.get_by_role("region", name="Try it")
    with_bottles, keys_only = (part.get_by_label(f"Keys {w}") for w in ("with bottles", "only"))
    expect(keys_only).to_be_checked()
    with_bottles.check()
    phone.wait_for_timeout(1200)
    assert said == []  # nothing listens yet
    phone.get_by_role("button", name="Start listening").click()
    phone.wait_for_function("rung.length >= 3")
    keys_only.check()  # as it listens
    phone.wait_for_timeout(300)
    rung = phone.evaluate("rung")
    assert [pitch for pitch, _ in rung] == [s["bottle"] for s in said]
    assert {voice for _, voice in rung} == {"bottle"}
    assert {pitch for pitch, _ in rung} <= set(robot_profile().pitches)
    phone.wait_for_timeout(1200)
    assert phone.evaluate("rung") == rung
    phone.get_by_role("button", name="Stop", exact=True).click()
    with_bottles.check()
    virtual = who_plays(phone)[2]
    virtual.click()
    expect(keys_only).to_be_checked()
    expect(with_bottles).to_be_disabled()
    expect(phone.locator("#background-note")).to_contain_text("a piano that sounds in the room")


# the room: the device's microphone hears what its speaker plays, and a little noise
ROOM = """() => {
  navigator.mediaDevices.getUserMedia = async (asked) => {
    window.asked = asked.audio;
    const room = sound.ctx.createMediaStreamDestination();
    for (const voice of ["bottle", "piano"]) sound.voices[voice].connect(room);
    window.microphone = room.stream.getTracks()[0];
    return room.stream;
  };
}"""


def tap(phone, pitch: int) -> None:
    """The key ``pitch`` of the page's piano pressed for half a second."""
    x, y, w, h = phone.locator(f'[data-pitch="{pitch}"]').bounding_box().values()
    phone.mouse.move(x + w / 2, y + h - 10)
    phone.mouse.down()
    phone.wait_for_timeout(500)
    phone.mouse.up()


@pytest.mark.parametrize("way", ["Standard: any piano", "Basic Pitch"])
def test_the_page_s_piano_is_heard_by_the_device_s_own_microphone(hub, phone, way):
    """No rig: each key tapped sounds from the speaker, and the Hub names it in the
    microphone's sound, which is given untouched and let go at the end."""
    if way.startswith("Basic"):
        pytest.importorskip("onnxruntime")
    phone.goto(f"{hub}/v1/mic")
    phone.evaluate(ROOM)
    who_plays(phone)[1].click()
    for needs_a_piano in ("this piano's profile", "On the rig"):
        expect(phone.get_by_label(re.compile(needs_a_piano))).to_be_disabled()
    phone.get_by_label(re.compile(re.escape(way))).check()
    phone.get_by_role("button", name="Start listening").click()
    expect(phone.locator("#board")).to_contain_text("Listening: this device's microphone")
    phone.evaluate("piano.loading")
    phone.wait_for_timeout(500)
    for i, (pitch, name) in enumerate([(60, "C4"), (64, "E4"), (67, "G4")], start=1):
        tap(phone, pitch)
        expect(phone.locator("#heard li")).to_have_count(i)
        expect(phone.locator("#heard li").first).to_have_text(f"✓ {name}")
    expect(phone.locator("#score")).to_have_text("Played 3: 3 heard, 0 missed. Wrong notes: 0.")
    phone.get_by_role("button", name="Stop", exact=True).click()
    expect(phone.get_by_role("button", name="Start listening")).to_be_enabled()
    assert phone.evaluate("microphone.readyState") == "ended"
    assert phone.evaluate("Object.values(asked)") == [False, False, False]  # nothing cleaned up


def test_the_device_s_microphone_listens_again_after_a_stop(hub, phone):
    """The sound's "take" is added once: a second registerProcessor of one name is
    refused (by some browsers, by failing addModule)."""
    phone.goto(f"{hub}/v1/mic")
    phone.evaluate(ROOM)
    phone.evaluate("""() => { sound.start(); window.added = 0;
        const worklet = sound.ctx.audioWorklet, add = worklet.addModule.bind(worklet);
        worklet.addModule = (url) => { window.added += 1; return add(url); }; }""")
    who_plays(phone)[1].click()
    phone.get_by_label("Standard: any piano").check()
    for _ in range(2):
        phone.get_by_role("button", name="Start listening").click()
        expect(phone.locator("#board")).to_contain_text("Listening: this device's microphone")
        phone.get_by_role("button", name="Stop", exact=True).click()
        expect(phone.get_by_role("button", name="Start listening")).to_be_enabled()
    assert phone.evaluate("added") == 1


def test_a_note_missed_or_not_played_is_marked(hub, phone):
    """What the Hub names is held against the keys tapped: one it does not hear is missed,
    one nobody tapped is wrong; a key still waited for at Stop is not counted."""
    phone.goto(f"{hub}/v1/mic")
    phone.evaluate(ROOM)
    who_plays(phone)[1].click()
    phone.get_by_label("Standard: any piano").check()
    phone.get_by_role("button", name="Start listening").click()
    expect(phone.locator("#board")).to_contain_text("Listening: this device's microphone")
    phone.evaluate("piano.loading")
    notes, score = phone.locator("#heard li"), phone.locator("#score")
    phone.evaluate("piano.press(67)")  # it sounds, and nobody tapped it
    expect(notes).to_have_text(["✗ G4 not played"])
    phone.evaluate("microphone.enabled = false")
    tap(phone, 60)
    expect(score).to_have_text("Played 1: 0 heard, 0 missed, 1 waited for. Wrong notes: 1.")
    expect(notes).to_have_text(["C4 missed", "✗ G4 not played"])
    # a key this way does not listen for (far to the left, out of view): said, not counted
    phone.evaluate("played(30, 0)")
    expect(notes).to_have_text(["F♯1 outside this method's keys", "C4 missed", "✗ G4 not played"])
    expect(score).to_contain_text("Played 1:")
    expect(score).to_have_text("Played 1: 0 heard, 1 missed. Wrong notes: 1.")
    tap(phone, 62)
    phone.get_by_role("button", name="Stop", exact=True).click()
    expect(phone.get_by_role("button", name="Start listening")).to_be_enabled()
    expect(score).to_have_text("Played 1: 0 heard, 1 missed. Wrong notes: 1.")


def test_the_virtual_pianist_plays_what_the_page_expects():
    core = ROOT / "firmware" / "lib" / "duet_core" / "src" / "duet_sim_hal.hpp"
    keys = re.search(r"kKeys\[\] = \{(.*)\};", core.read_text())[1]
    played = re.findall(r"\{(\d+), ([\d.]+)f\}", keys)
    assert [(int(pitch), float(at_s)) for pitch, at_s in played] == list(SCRIPTED_PIANIST)


def test_a_microphone_the_browser_refuses_is_said(hub, phone):
    phone.goto(f"{hub}/v1/mic")
    phone.evaluate("""() => { navigator.mediaDevices.getUserMedia =
        async () => { throw new DOMException("no", "NotAllowedError"); }; }""")
    who_plays(phone)[1].click()
    phone.get_by_role("button", name="Start listening").click()
    expect(phone.locator("#state")).to_contain_text("not allowed to use the microphone")
    expect(phone.get_by_role("button", name="Start listening")).to_be_enabled()


def test_the_page_s_piano_is_moved_an_octave_at_a_time(hub, phone):
    phone.goto(f"{hub}/v1/mic")
    who_plays(phone)[1].click()
    phone.locator("#lower").scroll_into_view_if_needed()
    c3, c4, c5 = (phone.locator(f'[data-pitch="{m}"]') for m in (48, 60, 72))
    expect(c4).to_be_in_viewport()
    expect(c3).not_to_be_in_viewport()
    assert c4.bounding_box()["width"] > 30  # a finger's
    phone.get_by_role("button", name="Lower keys").click()
    expect(c3).to_be_in_viewport()
    for _ in range(2):
        phone.get_by_role("button", name="Higher keys").click()
    expect(c5).to_be_in_viewport()
    who_plays(phone)[2].click()  # nobody's to play: seen whole
    expect(phone.get_by_role("button", name="Lower keys")).to_be_hidden()
    phone.locator("#range").scroll_into_view_if_needed()
    expect(c3).to_be_in_viewport()


def test_with_neither_pianist_there_is_nothing_to_start(phone):
    server = LibraryServer()
    try:
        phone.goto(f"{server.url}/v1/mic")
        expect(phone.locator("#no-rig")).to_be_visible()
        real, screen, virtual = who_plays(phone)
        expect(virtual).to_be_disabled()
        expect(screen).to_have_attribute("aria-pressed", "true")  # it needs no rig
    finally:
        server.stop()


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
    between skipped, and learning stopped at F4; what is kept is shown, a key missed is
    learned on its own, the test then hears the rig by them, and Forget forgets them."""
    monkeypatch.setenv("DUET_HEARING", "hub")
    c4_to_c5 = {"low": 60, "high": 72, "strip_key": 60}
    assert piano_device.api("POST", "/api/piano", c4_to_c5)[0] == 200
    server = LibraryServer(rig=ServerRig(LinkedRig(device.serial_url), "bottles-v1"))
    try:
        phone.goto(server.url + linked_by(piano_device))
        kept, asking = phone.locator("#kept"), phone.locator("#asking")
        expect(phone.locator("#learned-count")).to_have_text("no keys saved yet")
        expect(phone.locator("#piano .key")).to_have_count(13)  # the board's piano, no other
        expect(phone.get_by_label("Standard: this piano's profile · all 13 keys")).to_be_checked()
        expect(kept).to_have_text(
            "Nothing learned for this rig yet: each key is heard as a typical piano's."
        )
        expect(phone.get_by_role("button", name="Forget")).to_be_hidden()
        phone.get_by_role("button", name="Learn this keyboard").click()
        expect(asking).to_have_text("Play C4 once, when it lights (1 of 13).")
        expect(phone.locator('#piano [data-pitch="60"]')).to_have_class("key asked")
        for key in ("C♯4", "D4", "D♯4"):  # the simulated pianist plays none of them
            expect(asking).to_contain_text(f"Play {key} once")
            phone.get_by_role("button", name="Skip", exact=True).click()
        expect(asking).to_contain_text("Play F4 once", timeout=10_000)
        phone.get_by_role("button", name="Stop learning").click()
        expect(asking).to_have_text("Done. Start listening above to try it.")
        expect(phone.locator("#learned li")).to_have_text(
            ["✓ C4", "C♯4", "D4", "D♯4", "✓ E4", "F4", "F♯4", "G4", "G♯4", "A4", "A♯4", "B4", "C5"]
        )
        expect(kept).to_have_text(
            "Learned for this rig: 2 keys, C4 to E4. Each is heard by its own sound."
        )
        expect(phone.locator("#piano .key.learned")).to_have_count(2)
        phone.reload()  # what is missing is still known, and learned on its own
        expect(phone.locator("#learned li")).to_have_count(11)
        phone.get_by_role("button", name="G4 not learned yet").click()
        expect(asking).to_have_text("Play G4 once, when it lights.")
        expect(asking).to_have_text("Done. Start listening above to try it.", timeout=10_000)
        phone.get_by_role("button", name="G4 learned").wait_for()
        expect(phone.locator("#learned li")).to_have_count(11)
        expect(phone.locator("#piano .key.learned")).to_have_count(3)
        phone.get_by_role("button", name="Start listening").click()
        expect(phone.locator("#heard li")).to_have_text(["G4", "E4", "C4"])
        expect(phone.locator("#board")).to_contain_text("(Standard: this piano's profile)")
        expect(phone.locator("#what-hub")).to_contain_text("3 keys saved.")
        expect(phone.locator("#range")).to_have_text(
            "Keys not learned are heard as a typical piano's: C2 to C7."
        )
        phone.get_by_role("button", name="Stop", exact=True).click()
        expect(phone.locator("#state")).to_have_text("Stopped.")
        phone.get_by_role("button", name="Forget").click()
        expect(kept).to_contain_text("Nothing learned for this rig yet")
        expect(phone.locator("#piano .key.learned")).to_have_count(0)
        expect(phone.locator("#again")).to_be_hidden()
    finally:
        server.stop()


def linked_by(piano_device) -> str:
    """The page's address with the piano's own board linked, its microphone listening."""
    link = piano_device.serial_url.replace(":", "%3A").replace("/", "%2F")
    return f"/v1/mic#lights={link}&mic=1"


def test_a_key_not_heard_is_said_and_learned_again_on_its_own(
    device, piano_device, phone, monkeypatch
):
    monkeypatch.setattr("duet.conductor.practices.LEARN_S", 3.0)
    d4_to_d5 = {"low": 62, "high": 74, "strip_key": 62}  # D4-D5: D4 is not played
    assert piano_device.api("POST", "/api/piano", d4_to_d5)[0] == 200
    server = LibraryServer(rig=ServerRig(LinkedRig(device.serial_url), "bottles-v1"))
    try:
        phone.goto(server.url + linked_by(piano_device))
        asking = phone.locator("#asking")
        phone.get_by_role("button", name="Learn this keyboard").click()
        expect(asking).to_contain_text("Play D♯4 once", timeout=10_000)
        phone.get_by_role("button", name="Stop learning").click()
        expect(asking).to_have_text("Done: 1 key not heard.")
        phone.get_by_role("button", name="D4 not heard", exact=True).click()
        expect(asking).to_have_text("Play D4 once, when it lights.")
        expect(phone.locator("#learned button")).to_be_disabled()
        expect(asking).to_have_text("Done: 1 key not heard.", timeout=10_000)
        expect(phone.locator("#learned li")).to_have_text(["✗ D4"])
    finally:
        server.stop()


def test_a_board_that_does_not_say_its_piano_has_the_site_s(device, piano_device, phone):
    def unsaid(route):
        answer = route.fetch().json()
        answer["board"]["strip"] |= {"leds_per_m": 0, "low": 0, "high": 0}
        route.fulfill(json=answer)

    server = LibraryServer(rig=ServerRig(LinkedRig(device.serial_url), "bottles-v1"))
    try:
        phone.route("**/v1/live/board", unsaid)
        phone.goto(server.url + linked_by(piano_device))
        expect(phone.get_by_role("button", name="Learn this keyboard")).to_be_enabled()
        expect(phone.locator("#piano .key")).to_have_count(88)
        # the status bar has its answer too: none is on its way as the page closes
        expect(phone.locator(".duet-status .ds-board")).to_have_attribute("data-light", "on")
    finally:
        server.stop()


def test_nothing_else_is_begun_until_what_was_learned_is_shown(
    device, piano_device, phone, monkeypatch
):
    monkeypatch.setattr("duet.conductor.practices.LEARN_S", 1.0)
    server = LibraryServer(rig=ServerRig(LinkedRig(device.serial_url), "bottles-v1"))
    try:
        phone.goto(server.url + linked_by(piano_device))
        learn = phone.get_by_role("button", name="Learn this keyboard")
        expect(phone.locator("#kept")).to_contain_text("Nothing learned")
        held = []
        phone.route("**/v1/mic/keyboards/*", lambda route: held.append(route))
        learn.click()
        phone.get_by_role("button", name="Stop learning").click()
        with phone.expect_request("**/v1/mic/keyboards/*"):
            pass
        expect(learn).to_be_disabled()
        expect(phone.get_by_role("button", name="Virtual")).to_be_disabled()
        held[0].continue_()
        expect(learn).to_be_enabled()
    finally:
        server.stop()


def test_a_note_heard_off_the_board_s_piano_is_listed_and_lights_no_key(
    device, piano_device, phone
):
    """A piano of F4-E5, where the simulated pianist's C4 and E4 are on no key."""
    f4_to_e5 = {"low": 65, "high": 76, "strip_key": 65}
    assert piano_device.api("POST", "/api/piano", f4_to_e5)[0] == 200
    server = LibraryServer(rig=ServerRig(LinkedRig(device.serial_url), "bottles-v1"))
    try:
        phone.goto(server.url + linked_by(piano_device))
        expect(phone.locator("#piano .key")).to_have_count(12)
        phone.get_by_role("button", name="Start listening").click()
        phone.wait_for_selector('#piano [data-pitch="67"].lit')
        expect(phone.locator("#heard li")).to_have_text(["G4", "E4", "C4"])
        phone.get_by_role("button", name="Stop", exact=True).click()
        phone.get_by_role("button", name="Virtual").click()  # the site's own, of 88 keys
        expect(phone.locator("#piano .key")).to_have_count(88)
    finally:
        server.stop()


@pytest.mark.parametrize("bottles", [False, True], ids=["keys only", "keys with bottles"])
def test_the_script_is_recorded_and_downloaded(device, piano_device, browser, bottles):
    """Record, on the piano's own board set up for C3-C5: the page lights each step of the
    script on those keys in turn (its clock run on by the test), with bottles sounds each
    bottle and tells the site, and downloads the recording at the end: its labels say
    each step played and each bottle sounded."""
    assert (
        piano_device.api("POST", "/api/piano", {"low": 48, "high": 72, "strip_key": 48})[0] == 200
    )
    server = LibraryServer(rig=ServerRig(LinkedRig(device.serial_url), "bottles-v1"))
    phone = browser.new_page(viewport={"width": 390, "height": 800})
    errors = []
    phone.on("pageerror", lambda e: errors.append(str(e)))
    phone.clock.install()  # the script's timers run when the test says
    try:
        phone.goto(server.url + linked_by(piano_device))
        phone.locator("#with-bottles" if bottles else "#keys-only").check()
        phone.get_by_role("button", name="Record", exact=True).click()
        state = phone.locator("#recording-state")
        expect(state).to_have_text("Play C3 once, when it lights (1 of 32).")
        expect(phone.locator('#piano [data-pitch="48"]')).to_have_class("key asked")
        expect(phone.get_by_role("button", name="Start listening")).to_be_disabled()
        with phone.expect_download() as downloading:
            phone.clock.run_for(200_000)  # the whole script, at once
            expect(state).to_have_text("Done: the recording is downloaded.", timeout=20_000)
        kept = Recording.from_zip(Path(downloading.value.path()).read_bytes())
        expect(phone.get_by_role("button", name="Record", exact=True)).to_be_enabled()
    finally:
        phone.close()
        server.stop()
    assert not errors
    on_keys = [i for i, s in enumerate(SCRIPT) if all(48 <= p <= 72 for p in s.pitches)]
    assert [p.step for p in kept.played] == on_keys
    assert kept.with_bottles is bottles
    cues = [c.pitch for i in on_keys for c in SCRIPT[i].bottles] if bottles else []
    assert [b.pitch for b in kept.bottles] == cues
