"""The web app the device serves (firmware/web/), in a real browser against the native
device. Set DUET_CHROMIUM to a Chromium binary to use it instead of Playwright's own."""

from playwright.sync_api import Page, expect

from duet.instruments.profile import keyboard_profile
from duet.music.song import load_song
from duet.songwriter.midi_io import song_to_midi_bytes
from duet.studio.cli import main
from helpers import EXAMPLE, eventually, unfold


def poll(page: Page) -> None:
    page.clock.run_for(1000)  # one poll of the device


def test_the_page_shows_what_the_board_can_do(page, device):
    page.goto(device.http_url)
    expect(page.locator("#device")).to_have_text("duet-rig-1 · native")
    expect(page.locator("#state")).to_have_text("Ready")
    abilities = page.locator("#abilities li")
    expect(abilities.filter(has_text="A bot plays the bottles")).to_have_count(1)
    expect(abilities.filter(has_text="176 LEDs")).to_have_count(1)
    expect(abilities.filter(has_text="A bot plays a digital piano over MIDI")).to_have_count(1)
    missing = page.locator("#abilities li[data-missing]")
    expect(missing.filter(has_text="lost at power-off")).to_have_count(1)  # no flash
    expect(missing.filter(has_text="No hardware emergency stop")).to_have_count(1)
    expect(abilities.filter(has_text="MIDI files are planned on the rig")).to_have_count(1)
    expect(page.locator("#song-file")).to_have_attribute("accept", ".plan,.txt,.mid,.midi")
    expect(page.locator("#no-songs")).to_be_visible()


def test_play_a_stored_plan_and_stop_it(page, device):
    page.goto(device.http_url)
    device.store_example(3)
    poll(page)  # the app sees the new song
    expect(page.locator("#no-songs")).to_be_hidden()
    page.get_by_role("button", name="Play Rain on the Bottles").click()
    expect(page.locator("#state")).to_have_text("Getting ready…")
    expect(page.get_by_role("button", name="Play Rain on the Bottles")).to_be_disabled()
    assert device.api("GET", "/api/info")[1]["state"] != "idle"

    page.get_by_role("button", name="Stop", exact=True).click()
    expect(page.locator("#state")).to_have_text("Ready")
    expect(page.get_by_role("button", name="Stop", exact=True)).to_be_hidden()
    assert device.api("GET", "/api/info")[1]["state"] == "idle"


def test_emergency_stop_and_a_refusal(page, device):
    device.store_example(1)
    page.clock.install()  # the page's timers wait for the test: it polls only on load
    page.goto(device.http_url)
    expect(page.get_by_role("button", name="Play Rain on the Bottles")).to_be_enabled()
    device.api("POST", "/api/estop")  # someone else stops the rig; the page has not polled
    page.get_by_role("button", name="Play Rain on the Bottles").click()
    expect(page.locator("#setlist-message")).to_have_text("The rig refused: emergency stop.")
    expect(page.locator("#state")).to_have_text("Emergency stop")
    expect(page.get_by_role("button", name="Play Rain on the Bottles")).to_be_disabled()


def test_the_estop_button_stops_the_rig(page, device):
    page.goto(device.http_url)
    page.get_by_role("button", name="Emergency stop").click()
    expect(page.locator("#state")).to_have_text("Emergency stop")
    assert device.api("GET", "/api/info")[1]["estopped"] is True


def test_the_page_says_when_the_device_stops_answering(page, device):
    page.goto(device.http_url)
    expect(page.locator("#state")).to_have_text("Ready")
    device.stop()
    poll(page)
    expect(page.locator("#state")).to_have_text("Not answering")


def test_a_new_board_asks_for_wifi_first(page, device):
    page.goto(device.http_url)
    expect(page.get_by_role("heading", name="Connect to Wi-Fi")).to_be_visible()
    page.get_by_label("Wi-Fi network").fill("Home")
    page.get_by_label("Wi-Fi password").fill("correct horse")
    page.get_by_label("Duet websites").fill("https://duet.example\n\n http://10.0.0.2:8000 ")
    page.get_by_role("button", name="Save", exact=True).click()
    expect(page.locator("#settings-message")).to_contain_text("restarting to join “Home”")
    assert device.api("GET", "/api/settings")[1] == {
        "wifi_ssid": "Home",
        "wifi_password_set": True,
        "pin_set": False,
        "dial": "",
        "dial_key_set": False,
        "servers": ["https://duet.example", "http://10.0.0.2:8000"],
    }
    poll(page)  # the board has joined: the form moves to the end
    expect(page.get_by_role("heading", name="Settings")).to_be_visible()
    expect(page.locator("#password-hint")).to_have_text("Leave empty to keep the saved password.")


def test_changing_servers_keeps_the_password(page, device):
    home = {"wifi_ssid": "Home", "wifi_password": "correct horse", "servers": []}
    device.api("POST", "/api/settings", home)
    page.goto(device.http_url)
    expect(page.get_by_label("Wi-Fi network")).to_have_value("Home")
    unfold(page, "Settings")
    page.get_by_label("Duet websites").fill("https://duet.example")
    page.get_by_role("button", name="Save", exact=True).click()
    expect(page.locator("#settings-message")).to_have_text("Saved.")
    status, settings = device.api("GET", "/api/settings")
    assert settings["wifi_password_set"] and settings["servers"] == ["https://duet.example"]


A, B = "https://a.duet.example", "https://b.duet.example"
LINK_KEY = "a-key-for-the-rig"


def dial_choices(page) -> list[str]:
    return page.get_by_label("Duet website to stay linked to").locator("option").all_inner_texts()


def test_the_website_to_stay_linked_to_is_one_of_the_duet_websites(page, device):
    device.api("POST", "/api/settings", {"wifi_ssid": "Home", "servers": [A]})
    page.goto(device.http_url)
    unfold(page, "Settings")
    assert dial_choices(page) == ["None", A]
    expect(page.get_by_label("Duet website to stay linked to")).to_have_value("")
    expect(page.get_by_label("The rig's key on that website")).to_be_hidden()
    page.get_by_label("Duet websites").fill(f"{A}\n {B}/ ")  # the choices follow as it is typed
    assert dial_choices(page) == ["None", A, B]
    page.get_by_label("Duet website to stay linked to").select_option(B)
    expect(page.get_by_label("The rig's key on that website")).to_be_visible()
    page.get_by_label("Duet websites").fill(A)  # a choice taken away goes back to none
    assert dial_choices(page) == ["None", A]
    expect(page.get_by_label("Duet website to stay linked to")).to_have_value("")
    expect(page.get_by_label("The rig's key on that website")).to_be_hidden()


def test_a_website_to_stay_linked_to_is_saved_and_unlinked(page, device):
    home = {"wifi_ssid": "Home", "wifi_password": "correct horse", "servers": [A, B]}
    device.api("POST", "/api/settings", home)
    page.goto(device.http_url)
    unfold(page, "Settings")
    page.get_by_label("Duet website to stay linked to").select_option(B)
    page.get_by_label("The rig's key on that website").fill(LINK_KEY)
    page.get_by_role("button", name="Save", exact=True).click()
    expect(page.locator("#settings-message")).to_have_text(
        "Saved. The rig is restarting to link to that Duet website."
    )
    settings = device.api("GET", "/api/settings")[1]
    assert (settings["dial"], settings["dial_key_set"]) == (B, True)
    expect(page.get_by_label("Duet website to stay linked to")).to_have_value(B)
    page.get_by_label("Duet website to stay linked to").select_option(label="None")
    page.get_by_role("button", name="Save", exact=True).click()
    expect(page.locator("#settings-message")).to_have_text(
        "Saved. The rig is restarting, linked to no Duet website."
    )
    assert device.api("GET", "/api/settings")[1]["dial"] == ""


def test_a_saved_website_to_stay_linked_to_is_kept_when_not_listed(page, device):
    saved = {"wifi_ssid": "Home", "servers": [A], "dial": B, "dial_key": LINK_KEY}
    device.api("POST", "/api/settings", saved)
    page.goto(device.http_url)
    unfold(page, "Settings")
    assert dial_choices(page) == ["None", A, B]
    expect(page.get_by_label("Duet website to stay linked to")).to_have_value(B)
    expect(page.get_by_label("The rig's key on that website")).to_be_visible()


def test_a_refused_setting_says_why(page, device):
    page.goto(device.http_url)
    page.get_by_label("Wi-Fi network").fill("Home")
    page.get_by_label("Wi-Fi password").fill("short")
    page.get_by_role("button", name="Save", exact=True).click()
    expect(page.locator("#settings-message")).to_contain_text("Not saved: a Wi-Fi password is 8-63")
    assert device.api("GET", "/api/settings")[1]["wifi_ssid"] == ""


def test_a_plan_file_from_the_hub_goes_onto_the_rig(page, device, tmp_path):
    """No server and no Orchestrator Lite needed: the Hub made the file (duet plan)."""
    song = tmp_path / "rain.plan"
    assert main(["plan", str(EXAMPLE), "-o", str(song)]) == 0
    page.goto(device.http_url)
    expect(page.locator("#slot")).to_have_value("0")
    page.locator("#song-file").set_input_files(song)
    expect(page.locator("#song-message")).to_have_text(
        "“Rain on the Bottles” is on the rig, in slot 0."
    )
    assert device.api("GET", "/api/setlist")[1]["plans"] == [
        {"slot": 0, "title": "Rain on the Bottles"}
    ]
    page.get_by_role("button", name="Play Rain on the Bottles").click()
    expect(page.locator("#state")).not_to_have_text("Ready")


def test_a_rig_with_a_pin_asks_for_it_before_a_change(page, device, tmp_path):
    song = tmp_path / "rain.plan"
    assert main(["plan", str(EXAMPLE), "-o", str(song)]) == 0
    settings = {"wifi_ssid": "Home", "servers": [], "pin": "2468"}
    assert device.api("POST", "/api/settings", settings)[0] == 200
    page.goto(device.http_url)
    expect(page.locator("#unlock")).to_be_visible()  # it says so before anything is tried
    page.locator("#song-file").set_input_files(song)
    expect(page.locator("#song-message")).to_contain_text("this rig has a PIN")
    page.locator("#pin").fill("2468")
    page.get_by_role("button", name="Unlock").click()
    expect(page.locator("#unlock")).to_be_hidden()
    page.locator("#song-file").set_input_files(song)
    expect(page.locator("#song-message")).to_have_text(
        "“Rain on the Bottles” is on the rig, in slot 0."
    )


def test_a_pin_is_set_from_the_settings(page, device):
    page.goto(device.http_url)
    page.get_by_label("Wi-Fi network").fill("Home")
    page.get_by_label("PIN for changes").fill("1357")
    page.get_by_role("button", name="Save", exact=True).click()
    expect(page.locator("#settings-message")).to_contain_text("restarting to join “Home”")
    assert device.api("GET", "/api/settings")[1]["pin_set"]
    assert device.api("DELETE", "/api/setlist/0")[0] == 403  # without the PIN
    assert device.api("DELETE", "/api/setlist/0", pin="1357")[0] == 404  # with it: no plan there


def test_a_broken_plan_file_is_refused(page, device, tmp_path):
    broken = tmp_path / "broken.plan"
    broken.write_text(
        '{"title":"Broken"}\n{"type":"ring_at","seq":0,"ch":0,"t_us":-1,"pitch":72,"vel":90}\n'
    )
    page.goto(device.http_url)
    page.locator("#song-file").set_input_files(broken)
    expect(page.locator("#song-message")).to_have_text(
        "The rig refused “Broken”: bad plan line 2: time before the start."
    )
    assert device.api("GET", "/api/setlist")[1]["plans"] == []


def test_without_orchestrator_lite_the_page_takes_plan_files_only(page, basic_device):
    page.goto(basic_device.http_url)
    unfold(page, "Add a song")
    missing = page.locator("#abilities li[data-missing]")
    expect(missing.filter(has_text="No MIDI planning on this rig")).to_have_count(1)
    expect(page.locator("#song-file")).to_have_attribute("accept", ".plan,.txt")
    expect(page.get_by_text("Load a plan file", exact=True)).to_be_visible()


def test_a_midi_file_is_planned_on_the_rig(page, device, tmp_path):
    """No server: the rig's Orchestrator Lite plans it (firmware/lib/duet_core/src)."""
    rain = tmp_path / "Rain.mid"
    rain.write_bytes(song_to_midi_bytes(load_song(EXAMPLE)))
    page.goto(device.http_url)
    page.get_by_label("Load a plan or MIDI file").set_input_files(rain)
    expect(page.locator("#song-message")).to_have_text("“Rain” is on the rig, in slot 0.")
    assert device.api("GET", "/api/setlist")[1]["plans"] == [{"slot": 0, "title": "Rain"}]
    page.get_by_role("button", name="Play Rain").click()
    expect(page.locator("#state")).not_to_have_text("Ready")


def test_a_broken_midi_file_says_why(page, device, tmp_path):
    broken = tmp_path / "broken.mid"
    broken.write_bytes(b"MThd\x00\x00\x00\x06\x00\x01")
    page.goto(device.http_url)
    page.get_by_label("Load a plan or MIDI file").set_input_files(broken)
    expect(page.locator("#song-message")).to_have_text(
        "The rig could not plan “broken”: the MIDI header is cut short."
    )


def test_storing_the_same_song_again_never_falls_back_to_slot_0(page, device, tmp_path):
    """Storing a song the rig already has, in the same slot, leaves the song list as it
    was; the next song must still go to a free slot, not to slot 0."""
    song = tmp_path / "rain.plan"
    assert main(["plan", str(EXAMPLE), "-o", str(song)]) == 0
    device.store_example(0)
    device.store_example(3)
    page.goto(device.http_url)
    unfold(page, "Add a song")
    page.locator("#slot").select_option("3")
    page.locator("#song-file").set_input_files(song)  # the same title into slot 3
    expect(page.locator("#song-message")).to_have_text(
        "“Rain on the Bottles” is on the rig, in slot 3."
    )
    expect(page.locator("#slot")).to_have_value("1")  # the first free slot
    page.locator("#song-file").set_input_files(song)
    expect(page.locator("#song-message")).to_have_text(
        "“Rain on the Bottles” is on the rig, in slot 1."
    )
    assert [s["slot"] for s in device.api("GET", "/api/setlist")[1]["plans"]] == [0, 1, 3]


def lit_leds(device) -> list[str]:
    """The LEDs the device lit since last asked: each "first+count", in order."""
    lit = []
    while (line := device.next_line(0.5)) is not None:
        if line.startswith("# led t_us"):
            fields = dict(part.split("=") for part in line.split()[2:])
            lit.append(f"{fields['first']}+{fields['count']}")
    return lit


def test_the_piano_is_set_up_as_keyglow_and_calibrated_from_the_page(page, device):
    """The bench strip (60 LEDs at 60/m from C2): calibrated before saving, nudged one LED
    while lit, then saved."""
    page.goto(device.http_url)
    unfold(page, "Piano and lights")
    expect(page.get_by_label("LEDs on the strip")).to_have_value("176")
    lit_leds(device)  # whatever the page's loading lit
    page.get_by_label("Strip starts at").select_option(label="C2")
    page.get_by_label("LEDs on the strip").fill("60")
    expect(page.locator("#densities option")).to_have_count(5)  # the strips sold, offered
    page.get_by_label("LEDs a metre", exact=True).fill("500")
    expect(page.locator("#coverage")).to_have_text("Not set up: a strip has 10-400 LEDs a metre.")
    page.get_by_label("LEDs a metre", exact=True).fill("75")  # any density a strip has
    expect(page.locator("#density-hint")).to_have_text("The LEDs are 13.3 mm apart.")
    page.get_by_label("LEDs a metre", exact=True).fill("60")
    expect(page.locator("#density-hint")).to_have_text("The LEDs are 16.7 mm apart.")
    expect(page.locator("#coverage")).to_have_text(
        "The strip lights C2 to C8: 1 LED a white key, 1 a black key. A0 to B1 stay dark."
    )
    expect(page.locator("#keyboard rect.lit")).to_have_count(73)  # C2..C8
    page.get_by_role("button", name="Calibrate").click()
    assert lit_leds(device) == ["0+1", "10+1", "20+1", "30+1", "39+1", "49+1", "59+1"]
    page.get_by_role("button", name="Nudge one LED right").click()
    expect(page.get_by_label("Nudge right (mm)")).to_have_value("16.7")
    expect(page.locator("#nudge-hint")).to_contain_text("1.0 LEDs")
    assert lit_leds(device)[0] == "9+1"  # lit again: the strip starts a LED on, past C2
    assert device.api("GET", "/api/piano")[1]["leds"] == 176  # tried, not saved
    page.get_by_role("button", name="Save the piano").click()
    expect(page.locator("#piano-message")).to_have_text(
        "Saved. The rig is restarting with the new strip."
    )
    saved = device.api("GET", "/api/piano")[1]
    assert (saved["strip_key"], saved["leds"], saved["leds_per_m"]) == (36, 60, 60)
    assert saved["nudge_mm"] == 16.7


def test_a_mini_keyboard_s_narrower_keys_are_set_on_the_page(page, device):
    """A 25-key mini keyboard, C3 to C5, its white keys 20 mm wide, under 44 LEDs at 144
    a metre: the drawn keys and the calibration follow the width, and it is saved."""
    page.goto(device.http_url)
    unfold(page, "Piano and lights")
    width = page.get_by_label("White key width (mm)")
    expect(width).to_have_value("23.5")
    full_size = keyboard_profile().led.white_key_mm
    expect(page.locator("#white-key-hint")).to_contain_text(f"A full-size piano's is {full_size:g}")
    page.get_by_label("Lowest key").select_option(label="C3")
    page.get_by_label("Highest key").select_option(label="C5")
    page.get_by_label("Strip starts at").select_option(label="C3")
    page.get_by_label("LEDs on the strip").fill("44")
    page.get_by_label("LEDs a metre", exact=True).fill("144")
    expect(page.locator("#coverage")).to_have_text(
        "The strip lights C3 to A4: 2 LED a white key, 1-2 a black key. A♯4 to C5 stay dark."
    )  # a full-size piano's keys: the strip ends before the keyboard does
    width.fill("20")
    expect(page.locator("#coverage")).to_have_text(
        "The strip lights C3 to C5: 1-3 LED a white key, 1-2 a black key."
    )
    lit_leds(device)  # whatever the page's loading lit
    page.get_by_role("button", name="Calibrate").click()
    assert lit_leds(device) == ["0+2", "20+2", "40+3"]  # C3, C4 (white), C5 (no C♯5 beside it)
    page.get_by_role("button", name="Save the piano").click()
    expect(page.locator("#piano-message")).to_have_text(
        "Saved. The rig is restarting with the new strip."
    )
    assert device.api("GET", "/api/piano")[1]["white_key_mm"] == 20


def test_the_nudge_buttons_say_why_they_stop(page, device):
    """A strip of 3 LEDs at 60 a metre is 50 mm long: nudged that far at most, either
    way. A press past it leaves the nudge as it was and says what moves it further."""
    page.goto(device.http_url)
    unfold(page, "Piano and lights")
    page.get_by_label("LEDs on the strip").fill("3")
    page.get_by_label("LEDs a metre", exact=True).fill("60")
    right = page.get_by_role("button", name="Nudge one LED right")
    right.click()
    right.click()
    expect(page.get_by_label("Nudge right (mm)")).to_have_value("33.4")
    expect(page.locator("#piano-message")).to_be_hidden()
    right.click()
    expect(page.get_by_label("Nudge right (mm)")).to_have_value("33.4")
    expect(page.locator("#piano-message")).to_have_text(
        "The nudge is at most the strip's length, 50 mm: move “Strip starts at” for a bigger shift."
    )
    page.get_by_role("button", name="Nudge one LED left").click()
    expect(page.get_by_label("Nudge right (mm)")).to_have_value("16.7")
    expect(page.locator("#piano-message")).to_be_hidden()


def test_a_key_tapped_in_the_drawing_is_lit_alone(page, device):
    """Any key, white or black: its LEDs lit white, as the board lights it, and the
    message says how many; a change lights it again where it now falls."""
    page.goto(device.http_url)
    unfold(page, "Piano and lights")
    spans = device.api("POST", "/api/piano/keys", "")[1]["keys"]
    lit_leds(device)  # whatever the page's loading lit
    for midi, name in [(60, "C4"), (61, "C♯4")]:
        first, count = spans[midi - 21]
        page.locator(f'#keyboard rect[data-midi="{midi}"]').click()
        expect(page.locator("#piano-message")).to_have_text(
            f"{name} lights {count} LED{'s' * (count > 1)}."
        )
        assert lit_leds(device) == [f"{first}+{count}"]
    page.get_by_role("button", name="Nudge one LED right").click()
    expect(page.get_by_label("Nudge right (mm)")).to_have_value("6.9")
    assert lit_leds(device) == [f"{spans[61 - 21][0] - 1}+{spans[61 - 21][1]}"]  # C♯4 again
    page.get_by_label("LEDs on the strip").fill("10")
    page.locator('#keyboard rect[data-midi="108"]').click()
    expect(page.locator("#piano-message")).to_have_text("C8: the strip does not reach it.")
    page.get_by_role("button", name="Lights off").click()
    assert device.api("GET", "/api/piano")[1]["nudge_mm"] == 0  # tried, never saved


def test_a_board_with_nothing_that_moves_has_no_emergency_stop(page, device):
    """A light strip only (the piano's board): nothing to stop, so no button and no line."""

    def lights_only(route):
        info = route.fetch().json()
        info["channels"] = [c for c in info["channels"] if c["kind"] != "carriage_striker"]
        route.fulfill(json=info)

    page.route("**/api/info", lights_only)
    page.goto(device.http_url)
    expect(page.locator("#device")).not_to_have_text("Connecting…")
    expect(page.get_by_role("button", name="Emergency stop")).to_be_hidden()
    expect(page.locator("#abilities")).not_to_contain_text("emergency stop")


# The page's order: the state, then its two jobs (practice on a server, the setlist), then
# the rest folded under "More", the emergency stop at the bottom --------------------------

ON_WIFI = {"wifi_ssid": "Home", "wifi_password": "correct horse", "servers": []}


def shown_parts(page) -> list[str]:
    """The ids of the page's parts as shown, top to bottom."""
    return page.evaluate(
        """[...document.querySelectorAll("main > [id], #more > details")]
             .filter((e) => !e.hidden).map((e) => e.id)"""
    )


def test_the_parts_come_in_order_the_more_folded(page, device):
    device.api("POST", "/api/settings", ON_WIFI)
    page.goto(device.http_url)
    expect(page.locator("#settings-title")).to_have_text("Settings")
    expect(page.locator("#piano")).to_be_attached()
    expect(page.get_by_role("button", name="Emergency stop")).to_be_visible()
    assert shown_parts(page) == [
        "status",
        "practise",
        "setlist",
        "more",
        "piano",  # a board with a light strip: the piano first
        "add-song",
        "this-board",
        "settings",
        "dock",
    ]
    for part in page.locator("#more > details").all():
        expect(part).not_to_have_attribute("open", "")
    expect(page.locator("#abilities")).to_be_hidden()


def test_a_phone_never_scrolls_sideways_with_every_part_open(page, device):
    page.goto(device.http_url)  # the page is 390 px wide, a phone's
    expect(page.locator("#coverage")).not_to_be_empty()
    for name in ["Piano and lights", "Add a song", "This rig"]:
        unfold(page, name)
    expect(page.locator("#settings")).to_have_attribute("open", "")  # on the setup network
    assert page.evaluate("document.documentElement.scrollWidth") == 390
    inner = page.evaluate(
        """[...document.querySelectorAll("main *")].filter((e) => e.offsetParent)
             .filter((e) => e.getBoundingClientRect().right > 390).map((e) => e.id || e.tagName)"""
    )
    assert inner == []


def test_one_control_is_pink_the_play_page(page, device):
    page.goto(device.http_url)
    expect(page.locator("#device")).not_to_have_text("Connecting…")
    pink = page.evaluate(
        """(() => {
             const accent = getComputedStyle(document.body).getPropertyValue("--accent");
             const probe = document.createElement("i");
             probe.style.color = accent;
             document.body.append(probe);
             const rgb = getComputedStyle(probe).color;
             probe.remove();
             return [...document.querySelectorAll("button, a")]
               .filter((e) => getComputedStyle(e).backgroundColor === rgb).map((e) => e.id);
           })()"""
    )
    assert pink == ["practise-link"]


def test_a_message_shows_by_the_button_that_caused_it(page, device):
    device.store_example(1)
    page.goto(device.http_url)
    play = page.get_by_role("button", name="Play Rain on the Bottles")
    expect(play).to_be_enabled()  # the page has the rig as it was: stopped after, it has not
    device.api("POST", "/api/estop")
    play.click()
    setlist = page.locator("#setlist")
    expect(setlist.get_by_role("alert")).to_have_text("The rig refused: emergency stop.")


# The bottles, on a board whose carriage has a distance sensor ----------------------------


def test_the_bottles_are_found_and_saved_from_the_page(page, bottle_device):
    """The carriage runs the rail; then the rig plays by the places it found, and its Hub
    is given them (test_two_devices.py)."""
    bottle_device.store_example(0)
    page.goto(bottle_device.http_url)
    unfold(page, "Bottles")
    note, save = page.locator("#bottles-note"), page.get_by_role("button", name="Save the bottles")
    expect(note).to_have_text("Not found yet.")
    expect(save).to_be_disabled()
    page.get_by_role("button", name="Find bottles").click()
    expect(page.locator("#state")).to_have_text("Finding the bottles…")
    expect(page.locator("#songs li[data-playing]")).to_have_count(0)
    page.get_by_role("button", name="Stop", exact=True).click()
    expect(note).to_have_text("Not found: it was stopped.")
    page.get_by_role("button", name="Find bottles").click()
    assert eventually(lambda: bottle_device.bottles()["state"] == "found", 20)
    poll(page)
    expect(note).to_have_text("Found all 8 bottles. Save to play by them.")
    expect(page.locator("#rail .bottle")).to_have_count(8)
    save.click()
    expect(page.locator("#bottles-message")).to_have_text(
        "Saved. The rig is restarting. The songs in the setlist were made for the old "
        "places: store them again."
    )
    poll(page)
    expect(note).to_have_text("8 bottles, as last found.")
    how_many = page.get_by_label("Bottles on the rail")
    expect(how_many).to_have_value("8")
    how_many.fill("9")
    page.get_by_role("button", name="Find bottles").click()
    expect(page.locator("#bottles-message")).to_have_text(
        "The rig refused: bottles is a whole number, 1-8."
    )
    how_many.fill("6")
    page.get_by_role("button", name="Find bottles").click()
    assert eventually(lambda: bottle_device.bottles()["state"] == "found", 20)
    poll(page)
    expect(note).to_have_text("Found all 6 bottles. Save to play by them.")
    save.click()
    poll(page)
    expect(note).to_have_text("6 bottles, as last found.")
    expect(page.locator("#rail .bottle")).to_have_count(6)
    assert page.evaluate("document.documentElement.scrollWidth") == 390


def test_a_board_with_no_distance_sensor_offers_no_finding(page, device):
    page.goto(device.http_url)
    expect(page.locator("#piano")).to_be_attached()
    expect(page.locator("#bottles")).to_be_hidden()
