"""The page for playing a duet with the server's rig (GET /): a person picks a song and
plays the piano part on the page while the rig, the firmware as a PC program, plays the
bottles. The browser, the Hub and the firmware, end to end."""

import base64
import io
import json
import os
import re
from urllib.parse import quote

import httpx
import pytest
from playwright.sync_api import expect

import native_device
from duet.conductor.rigs import LinkedRig
from duet.music.timing import timed_events
from duet.songwriter.midi_io import piano_midi_file, song_to_midi_bytes
from duet.studio.api.context import ServerRig
from helpers import HELD_TUNE, ROOT, TWO_NOTES, eventually, make_song, timed_midi
from test_web_servers import LibraryServer, fastest


def open_song_card(page):
    """Opens the song card, if it is folded to one line: once the songs are listed, as the
    card folds on the one last chosen then."""
    expect(page.locator("#song option").first).to_be_attached()
    if page.locator("#song-card.folded").count():
        page.locator("#change").click()


def select_song(page, value=None, *, label=None):
    """Chooses a song in the song menu, opening the song card first."""
    open_song_card(page)
    page.select_option("#song", value, label=label)


def select_made(page, label):
    """Chooses a site's song and waits for its piano part, and so its levels: seconds, on a
    busy machine."""
    song = page.locator("#song option", has_text=label).get_attribute("value")
    with page.expect_response(f"**/v1/songs/{song}/piano"):
        select_song(page, song)


def open_levels(page):
    """Opens the Difficulty card, folded to one line until it is pressed."""
    if page.locator("#level-card.folded").count():
        page.locator("#change-level").click()


def more(page):
    """Opens "More" (the plan file, the system, the wire) at the foot of the page."""
    if not page.locator("#more[open]").count():
        page.locator("#more-row").click()


def as_played(name: str) -> dict:
    """The site's song ``name`` (examples/) as the page plays it by default: with the
    bottles, the pianist playing its melody (POST /v1/songs/{id}/piano, bottles=true)."""
    from duet.music.song import load_song
    from helpers import with_the_bottles

    return with_the_bottles(load_song(ROOT / "examples" / f"{name}.json"), "tune").to_dict()


@pytest.fixture
def hub(device):
    server = LibraryServer(rig=ServerRig(LinkedRig(device.serial_url), "bottles-v1"))
    yield server.url
    server.stop()


@pytest.fixture
def arranging_hub(device):
    """A Hub whose ChatGPT (scripted) writes GOOD for every file: the duet of WRITTEN's MIDI,
    kept in the browser as ChatGPT's."""
    from duet.studio.api.arranger import Arranger
    from helpers import GOOD

    class Writes:
        def write(self, system, messages):
            return GOOD

    server = LibraryServer(
        rig=ServerRig(LinkedRig(device.serial_url), "bottles-v1"),
        arranger=Arranger(lambda _effort: Writes()),
    )
    yield server.url
    server.stop()


def written_midi() -> dict:
    """WRITTEN as a MIDI file to add: ChatGPT (as arranging_hub scripts it) arranges it."""
    from duet.songwriter.midi_io import song_to_midi_bytes
    from test_chatgpt_arranger import WRITTEN

    return {"name": "Test.mid", "mimeType": "audio/midi", "buffer": song_to_midi_bytes(WRITTEN)}


@pytest.fixture
def phone(browser):
    opened = browser.new_page(viewport={"width": 390, "height": 800})
    errors = []
    opened.on("pageerror", lambda e: errors.append(str(e)))
    yield opened
    opened.close()
    assert not errors


def test_the_songs_are_listed_easiest_first(hub, phone):
    """By the site's level for each, named by their titles alone: "Difficulty" is the level
    its piano part is played at."""
    songs = {s["title"]: s["difficulty"] for s in httpx.get(f"{hub}/v1/songs").json()}
    phone.goto(hub)
    expect(phone.locator("#song option")).to_have_count(len(songs))  # listed after the status
    titles = phone.locator("#song option").all_text_contents()
    assert set(titles) == set(songs)
    levels = [songs[t] for t in titles]
    assert len(levels) > 1 and levels == sorted(levels)


def test_the_rig_its_inputs_and_the_songs_are_asked_for_together(hub, phone):
    """The page does not wait for the rig before it asks for the songs."""
    held = []  # the rig's answer, held back
    phone.route("**/v1/live/rig", lambda route: held.append(route))
    asked = lambda path: phone.expect_request(lambda r: r.url == hub + path)  # noqa: E731
    with asked("/v1/live/inputs"), asked("/v1/songs?limit=100"):
        phone.goto(hub)
    held[0].continue_()
    expect(phone.locator("#song option").first).to_be_attached()


def test_start_waits_for_a_song_to_practise(hub, phone):
    """Until the page has shown a song, Start has none to send: it is off."""
    held = []  # the songs, held back
    phone.route("**/v1/songs?limit=100", lambda route: held.append(route))
    with phone.expect_request("**/v1/songs?limit=100"):
        phone.goto(hub)
    expect(phone.locator("#start")).to_be_disabled()
    held[0].continue_()
    expect(phone.locator("#start")).to_be_enabled()


def test_a_page_with_nothing_moving_draws_nothing(hub, phone):
    """The stage is drawn when something on it changes, and frame after frame only while
    something moves: not while the page waits for a person to press Start."""
    phone.add_init_script("""
      window.frames = 0;
      const ask = window.requestAnimationFrame.bind(window);
      window.requestAnimationFrame = (then) => { window.frames++; return ask(then); };
    """)
    phone.goto(hub)
    expect(phone.locator("#song option").first).to_be_attached()
    phone.wait_for_timeout(500)
    before = phone.evaluate("window.frames")
    phone.wait_for_timeout(1000)
    assert phone.evaluate("window.frames") - before < 5  # drawn each frame: about 60


def test_on_a_phone_the_stage_fits_above_the_controls(hub, phone):
    """The bottles, the score and the piano in one screen, with no scrolling, the
    practice's controls pinned under them (as KeyGlow's page has its own)."""
    phone.goto(hub)
    expect(phone.locator("#status")).to_contain_text("bottles-v1")
    expect(phone.locator("#summary span")).to_have_count(5)  # the chips over Start
    piano = phone.locator("#piano-fig").bounding_box()
    dock = phone.locator("#dock").bounding_box()
    assert piano["y"] + piano["height"] <= dock["y"] <= 800 - dock["height"]
    expect(phone.get_by_role("button", name="Start")).to_be_in_viewport()
    # Start's card, its Start pinned, holds nothing until a practice says how it went: no
    # empty card under the choices
    assert phone.locator("#start-card").evaluate("(c) => getComputedStyle(c).display") == (
        "contents"
    )


@pytest.mark.parametrize("width", [360, 390])
def test_on_a_phone_the_start_bar_covers_none_of_the_cards(hub, browser, width):
    """The cards under the stage, More and the footer last: scrolled to the foot of the
    page, the last of them ends over the Start bar pinned there, however many lines its
    chips take (a wide font, as CI's)."""
    phone = browser.new_page(viewport={"width": width, "height": 740})
    phone.goto(hub)
    expect(phone.locator("#song-note")).to_contain_text("bars")
    phone.add_style_tag(content="*{font-family:'DejaVu Sans'!important}")
    more(phone)  # the most the page holds
    phone.wait_for_timeout(100)  # the bar measured again
    phone.evaluate("scrollTo(0, document.documentElement.scrollHeight)")
    dock = phone.locator("#dock").bounding_box()
    for last in ("#log-card", "footer"):
        box = phone.locator(last).bounding_box()
        assert box["y"] + box["height"] <= dock["y"], last
    phone.close()


def test_on_a_laptop_the_song_stays_in_view_while_it_plays(hub, browser):
    """At 1280 × 800: before Start, the controls and Start on the screen under the page's
    head, nothing over them; during a practice, the bottles, the score and the keys on the
    screen together, with Start and Stop, however far the controls beside them are
    scrolled."""
    desk = browser.new_page(viewport={"width": 1280, "height": 800})
    desk.goto(hub)
    expect(desk.locator("#status")).to_contain_text("bottles-v1")
    box = lambda selector: desk.locator(selector).bounding_box()  # noqa: E731

    def in_view(selector):
        b = box(selector)
        return b["y"] >= 0 and b["y"] + b["height"] <= 800

    def clear_of_the_choices():  # Start under the modes, on the screen, and on top
        modes, start = box("#modes"), box("#start-card")
        assert in_view("#modes") and in_view("#start-card")
        assert modes["y"] + modes["height"] <= start["y"]
        on_top = "(([x, y]) => document.elementFromPoint(x, y).id)"
        middle = [start["x"] + start["width"] / 2, box("#start")["y"] + 10]
        assert desk.evaluate(on_top, middle) == "start"

    desk.get_by_role("button", name="Play along").click()  # on screen, the computer keys shown
    clear_of_the_choices()
    desk.get_by_role("button", name="Start").click()
    expect(desk.locator("#play-note")).to_contain_text("Playing", timeout=60_000)
    # where Start put the page, then the controls scrolled to their last (More), if they
    # go past the screen
    aside = "document.querySelector('aside').getBoundingClientRect().bottom - innerHeight"
    last = f"scrollY + Math.max(0, {aside})"
    for scrolled in ("scrollY", last):
        desk.evaluate(f"scrollTo(0, {scrolled})")
        for part in ("#rig-fig", "#score-card", "#piano-fig", "#keymap", "#start", "#stop"):
            assert in_view(part), (part, scrolled)
    desk.evaluate("scrollTo(0, 0)")
    clear_of_the_choices()
    desk.get_by_role("button", name="Stop").click()
    expect(desk.locator("#play-note")).not_to_contain_text("Playing")
    expect(desk.locator(".site-failed")).to_be_hidden()  # a whole practice, nothing failed
    desk.close()


def test_on_a_laptop_each_difficulty_says_what_it_adds(hub, browser):
    """At 1280 × 800, in a wide font (DejaVu Sans): each Difficulty button shows its small
    line (right hand, + 1 bass note, ...), as card 4's do, whole and as tall as the others."""
    desk = browser.new_page(viewport={"width": 1280, "height": 800})
    desk.goto(hub)
    expect(desk.locator("#song-note")).to_contain_text("bars")
    select_song(desk, label="The Entertainer")  # alone, all four levels: its written left hand
    with desk.expect_response(alone_made):  # its levels come with its piano part
        way(desk, bottles="Off")
    expect(desk.locator("#piano-part [data-hand]:not([hidden])")).to_have_count(4)
    open_levels(desk)
    desk.add_style_tag(content="*{font-family:'DejaVu Sans'!important}")
    for small in desk.locator("#piano-part small").all():
        expect(small).to_be_visible()
    buttons = desk.locator("#piano-part button").evaluate_all(
        "(bs) => bs.map((b) => [b.scrollWidth <= b.clientWidth, b.getBoundingClientRect().height])"
    )
    assert all(whole for whole, _ in buttons) and len({h for _, h in buttons}) == 1
    desk.close()


def test_the_song_card_folds_to_one_line_once_a_song_is_chosen(hub, phone):
    """On a first visit, with nothing chosen yet, the song card is open; a song chosen, it
    folds to one line (1 Song · its title · Change), so the next choice is on the screen,
    and a later visit opens on that song, folded. A press on the line opens it, and folds
    it again."""
    title = "Mary Had a Little Lamb"
    card, menu = phone.locator("#song-card"), phone.locator("#song")
    phone.goto(hub)
    expect(phone.locator("#song-note")).to_contain_text("bars")
    expect(menu).to_be_visible()
    phone.select_option("#song", label=title)
    expect(card).to_have_class(re.compile(r"\bfolded\b"))
    expect(menu).to_be_hidden()
    expect(phone.locator("#song-sum")).to_have_text(title)
    assert card.bounding_box()["height"] < 70  # one line
    phone.reload()
    expect(phone.locator("#song-note")).to_contain_text("bars")
    expect(phone.locator("#song option:checked")).to_have_text(title)
    expect(phone.locator("#song-sum")).to_have_text(title)
    line = phone.get_by_role("button", name="Change song")
    expect(line).to_have_attribute("aria-expanded", "false")
    line.click()
    expect(menu).to_be_visible()
    expect(menu).not_to_be_focused()  # a phone may not open one focused already
    expect(line).to_have_attribute("aria-expanded", "true")
    line.click()  # the same line folds it again
    expect(menu).to_be_hidden()


def test_each_card_folds_to_a_line_saying_what_is_chosen_and_opens_again(hub, phone):
    """The score, Who plays and Practice: a press on the heading folds the card to one line,
    kept for the next visit; another opens it. In a wide font (DejaVu Sans) too."""
    phone.goto(hub)
    expect(phone.locator("#song-note")).to_contain_text("bars")
    phone.add_style_tag(content="*{font-family:'DejaVu Sans'!important}")
    folds = {
        "Bottles": ("#rig-stage", "#rig", None),
        "Score": ("#score-card", "#score", None),
        "Who plays": ("#who-card", "[data-pianist=virtual]", "On screen · bottles on screen"),
        "Practice": ("#how-card", "#tempo", "Wait · 100%"),
    }
    for name, (card, inside, says) in folds.items():
        phone.get_by_role("button", name=name, exact=True).click()
        expect(phone.locator(inside)).to_be_hidden()
        assert phone.locator(card).bounding_box()["height"] < 70  # one line
        if says:
            expect(phone.locator(f"{card} .fold-sum")).to_have_text(says)
    phone.reload()
    expect(phone.locator("#song-note")).to_contain_text("bars")
    for name, (_, inside, _) in folds.items():
        expect(phone.locator(inside)).to_be_hidden()
        phone.get_by_role("button", name=name, exact=True).click()
        expect(phone.locator(inside)).to_be_visible()


def test_a_rig_that_does_not_answer_says_so_with_its_card_folded(hub, phone):
    phone.goto(f"{hub}/#lights=tcp%3A%2F%2F127.0.0.1%3A9&lights_key=k")
    status = phone.locator("#piano-status")
    expect(status).to_have_class(re.compile(r"\bbad\b"))
    phone.get_by_role("button", name="Who plays", exact=True).click()
    expect(phone.locator("[data-pianist=real]")).to_be_hidden()
    expect(status).to_be_visible()


def test_cards_folded_before_the_songs_come_name_what_is_chosen_once_they_have(hub, phone):
    held, songs = [], re.compile(r"/v1/songs\?limit=")
    phone.route(songs, lambda route: held.append(route))
    with phone.expect_request(songs):
        phone.goto(hub)
    phone.get_by_role("button", name="Change song").click()
    phone.get_by_role("button", name="Practice", exact=True).click()
    expect(phone.locator("#how-sum")).to_have_text("Wait · 100%")
    held[0].continue_()
    expect(phone.locator("#song-sum")).to_have_text(re.compile(r"\w"))
    expect(phone.locator("#song-card")).to_have_class(re.compile(r"\bfolded\b"))


def test_the_song_menu_says_why_it_is_shut_while_a_practice_plays(hub, phone):
    phone.goto(hub)
    expect(phone.locator("#start")).to_be_enabled()
    why = phone.locator("#song-held")
    expect(why).to_be_hidden()
    phone.get_by_role("button", name="Start").click()  # Wait: it waits for the first note
    expect(why).to_be_visible()
    expect(phone.locator("#song")).to_be_disabled()
    phone.get_by_role("button", name="Stop").click()
    expect(phone.locator("#song")).to_be_enabled()
    expect(why).to_be_hidden()


def test_the_score_shows_before_start_as_the_practice_will_plan_it(hub, phone):
    """As soon as a song is chosen, its score, every note to come and no playhead; asked
    again at the tempo chosen (POST /v1/live/planned)."""
    song = as_played("rain-on-the-bottles")
    bottles = sum(e["part"] == "robot" for e in song["events"])
    phone.goto(hub)
    expect(phone.locator("#status")).to_contain_text("bottles-v1")
    expect(phone.locator("#score-bar")).to_contain_text("bars")  # the first song's, at once
    option = phone.locator("#song option", has_text=song["meta"]["title"])
    with phone.expect_request("**/v1/live/planned") as asked:
        select_song(phone, option.get_attribute("value"))
    assert asked.value.post_data_json["song"]["meta"]["title"] == song["meta"]["title"]
    notes = f"{bottles} bottle notes, {len(song['events']) - bottles} piano notes; 4 bars"
    expect(phone.locator("#score")).to_have_attribute("aria-label", re.compile(notes))
    come = phone.locator("#score-legend [data-grade=come] b")
    expect(come).to_have_text(str(len(song["events"]) - bottles))
    with phone.expect_request("**/v1/live/planned") as asked:
        phone.get_by_label("Tempo").fill("50")
    assert asked.value.post_data_json["tempo"] == 0.5
    expect(phone.locator("#score-bar")).to_have_text("4 bars")  # not playing: no bar to be at


def test_the_engineering_panels_fold_while_a_practice_plays(hub, browser):
    """The system and the wire fold to their headings while a practice plays, and open
    again after it; one opened while playing is kept open while playing."""
    desk = browser.new_page(viewport={"width": 1280, "height": 800})
    desk.goto(hub)
    expect(desk.locator("#status")).to_contain_text("bottles-v1")
    way, wire = desk.locator("#way"), desk.locator("#log")
    expect(way).to_be_hidden()  # under More, folded at first
    more(desk)
    expect(way).to_be_visible()
    expect(wire).to_be_visible()
    choice(desk, "Piano", "Virtual").click()
    desk.get_by_role("button", name="Start").click()
    expect(way).to_be_hidden()
    expect(wire).to_be_hidden()
    more(desk)  # More folds too
    desk.get_by_text("The system, as a note goes through it").click()  # one tap
    expect(way).to_be_visible()
    desk.get_by_role("button", name="Stop").click()
    expect(desk.locator("#play-note")).to_have_text("Stopped.", timeout=10_000)
    expect(wire).to_be_visible()
    desk.reload()
    expect(desk.locator("#status")).to_contain_text("bottles-v1")
    choice(desk, "Piano", "Virtual").click()
    desk.get_by_role("button", name="Start").click()
    expect(wire).to_be_hidden()
    expect(way).to_be_visible()  # as chosen while playing
    desk.get_by_role("button", name="Stop").click()
    desk.close()


def test_a_practice_plays_at_the_tempo_chosen(hub, phone):
    """The tempo slider, as KeyGlow's: the practice is asked for at that share of the
    song's tempo, and the score drawn from the plan the server sends at it."""
    phone.goto(hub)
    expect(phone.locator("#status")).to_contain_text("bottles-v1")
    phone.get_by_label("Tempo").fill("50")
    expect(phone.locator("#tempo-out")).to_have_text("50%")  # of the song's tempo
    phone.get_by_role("group", name="Piano").get_by_role("button", name="Virtual").click()
    with phone.expect_request(lambda r: r.url.endswith("/v1/live") and r.method == "POST") as asked:
        phone.get_by_role("button", name="Start").click()
    assert asked.value.post_data_json["tempo"] == 0.5
    assert asked.value.post_data_json["show_next"] is False  # "Next key" is off
    expect(phone.locator("#play-note")).to_contain_text("Playing")
    expect(phone.get_by_label("Tempo")).to_be_disabled()
    phone.get_by_role("button", name="Stop").click()
    expect(phone.locator("#play-note")).to_have_text("Stopped.")
    expect(phone.get_by_label("Tempo")).to_be_enabled()


def test_the_next_key_shows_in_blue_once_asked(hub, phone):
    """KeyGlow's "show next key": waiting for the pianist's C4, the E4 after it is next,
    and the practice is asked to light it on the strip too (``show_next``); off, none is
    shown, and the choice is remembered."""
    import httpx

    two_notes = json.loads(TWO_NOTES.read_text())
    c4 = next(e for e in two_notes["events"] if e["part"] == "pianist")
    c4["dur"] = 1.0
    two_notes["events"].append(c4 | {"beat": 2.0, "pitch": "E4"})
    two_notes["meta"]["title"] = "C then E"
    song = httpx.post(f"{hub}/v1/songs", json=two_notes).json()
    phone.goto(hub)
    expect(phone.locator("#status")).to_contain_text("bottles-v1")
    select_song(phone, song["id"])
    toggle = phone.get_by_role("button", name="Next key")
    expect(toggle).to_have_attribute("aria-pressed", "false")
    toggle.click()
    choice(phone, "Mode", "Wait").click()
    with phone.expect_request(lambda r: r.url.endswith("/v1/live") and r.method == "POST") as asked:
        phone.get_by_role("button", name="Start").click()
    assert asked.value.post_data_json["show_next"] is True
    expect(phone.locator("#piano")).to_have_attribute("data-next", "64", timeout=30_000)
    toggle.click()
    expect(phone.locator("#piano")).to_have_attribute("data-next", "")
    phone.get_by_role("button", name="Stop").click()
    toggle.click()
    phone.reload()
    expect(phone.get_by_role("button", name="Next key")).to_have_attribute("aria-pressed", "true")


STRIP = """
window.strip = [];  // the strip as the page drew it, each time it changed
new MutationObserver(() => window.strip.push(document.getElementById("piano").dataset.lit))
  .observe(document, { subtree: true, attributeFilter: ["data-lit"] });
"""


def test_the_strip_flashes_white_three_times_once_the_song_has_ended(hub, phone):
    """As KeyGlow's does: once the pianist's song has ended, the whole strip over the
    keys flashes white three times, then goes dark."""
    from duet.instruments.lights import COLORS, led_count
    from duet.instruments.profile import keyboard_profile
    from duet.orchestrator.timelines import FINISH_FLASHES
    from duet.protocol import Light

    phone.add_init_script(STRIP)
    song = httpx.post(f"{hub}/v1/songs", json=json.loads(TWO_NOTES.read_text())).json()
    phone.goto(hub)
    expect(phone.locator("#status")).to_contain_text("bottles-v1")
    phone.select_option("#song", song["id"])
    phone.get_by_role("group", name="Piano").get_by_role("button", name="Virtual").click()
    fastest(phone)
    phone.get_by_role("button", name="Start").click()
    expect(phone.locator("#play-note")).to_have_text("Done.", timeout=60_000)
    white = f"{led_count(keyboard_profile())}x{','.join(map(str, COLORS[Light.FINISH]))}"
    flashes = [white, ""] * FINISH_FLASHES
    assert eventually(lambda: phone.evaluate("window.strip")[-len(flashes) :] == flashes, 5)


def test_a_person_plays_the_piano_part_while_the_rig_waits_for_them(hub, phone):
    import httpx

    two_notes = json.loads(TWO_NOTES.read_text())
    song = httpx.post(f"{hub}/v1/songs", json=two_notes).json()
    samples, keys = [], []
    phone.on("response", lambda r: "/piano/" in r.url and samples.append(r.status))
    phone.on("websocket", lambda ws: ws.on("framesent", lambda f: keys.append(json.loads(f))))
    phone.goto(hub)
    expect(phone.locator("#status")).to_contain_text("bottles-v1")
    select_song(phone, song["id"])
    expect(phone.locator("#song-note")).to_contain_text("pianist's notes C4–C4")
    choice(phone, "Mode", "Wait").click()
    phone.get_by_role("button", name="Start").click()
    expect(phone.locator("#play-note")).to_contain_text("Playing")

    def played_until_done() -> bool:  # the computer's A key is C4, the pianist's note
        phone.keyboard.press("a")
        return phone.locator("#result-card").is_visible()

    assert eventually(played_until_done, 30, every_s=0.4), phone.locator("#play-note").inner_text()
    expect(phone.locator("#result")).to_contain_text("waited")
    expect(phone.locator("#score-legend [data-grade=come] b")).to_have_text("0")  # graded
    # each key heard as it arrives: the page's clock is early by its soonest message's
    # delay (long on a busy machine), which made a key too early to be the note's
    assert keys and all(k["press"] == 60 and "at_ms" not in k for k in keys)
    assert len(samples) == 30 and set(samples) == {200}  # the piano's recordings, loaded
    assert phone.evaluate("document.documentElement.scrollWidth") <= 390  # no sideways scroll


def test_the_computer_keyboard_lights_with_the_piano_and_plays_it(hub, browser):
    """The keys to press on a computer keyboard light when the piano's do: the note's
    own key in the computer keys' octave, else Z or X to reach it. Pressed, or tapped on
    the map, they play the piano. A key pressed on its note's dim "get ready" light is the
    note's: the rig carries on, and the key shows the grade, early."""
    import httpx

    from helpers import make_song

    score = make_song(robot=[(1, 1, 1, "C5"), (2, 1, 1, "E5")],
                      pianist=[(1, 1, 2, "C4"), (2, 1, 2, "D5")], tempo=60)  # fmt: skip
    song = httpx.post(f"{hub}/v1/songs", json=score.model_dump(mode="json")).json()
    desk = browser.new_page(viewport={"width": 1280, "height": 800})  # a computer keyboard
    desk.goto(hub)
    expect(desk.locator("#status")).to_contain_text("bottles-v1")
    select_song(desk, song["id"])
    expect(desk.locator("#keymap")).to_be_visible()
    key = lambda k: desk.locator(f"#kb [data-key={k}]")  # noqa: E731
    expect(key("a")).to_contain_text("C4")
    choice(desk, "Mode", "Wait").click()
    desk.get_by_role("button", name="Start").click()
    expect(desk.locator(".kk.lit")).to_have_count(1, timeout=60_000)  # after the LED test
    expect(key("a")).to_have_class(re.compile(r"\blit\b"))  # C4, as the piano's C4

    desk.keyboard.press("a")  # heard: the rig carries on, to the pianist's D5
    lit = "(k) => document.querySelector(`#kb [data-key=${k}]`).classList.contains('lit')"
    desk.wait_for_function(lit, arg="x", polling="raf", timeout=30_000)  # an octave up, at once
    expect(desk.locator(".kk.lit")).to_have_count(1)

    key("x").click()  # tapped on the map: the octave up
    expect(key("s")).to_contain_text("D5")
    # D5 lights only when it is to be played: pressed then, the rig goes on
    expect(key("s")).to_have_class(re.compile(r"\blit\b"), timeout=10_000)
    key("s").dispatch_event("pointerdown")
    expect(key("s")).to_have_class(re.compile(r"\bdown\b"))
    key("s").dispatch_event("pointerup")
    expect(key("s")).to_have_attribute("data-grade", re.compile("hit|near"))
    expect(desk.locator("#result-card")).to_be_visible(timeout=30_000)
    expect(desk.locator("#score-legend [data-grade=come] b")).to_have_text("0")
    desk.close()


def test_the_page_shows_the_messages_the_hub_sends_the_rig_as_it_plays(hub, browser):
    """Listening: the log under the controls shows the conductor's commands as they are
    written, each due ahead and ticked once the rig acknowledged it."""
    desk = browser.new_page(viewport={"width": 1280, "height": 800})
    desk.goto(hub)
    expect(desk.locator("#status")).to_contain_text("bottles-v1")
    more(desk)
    expect(desk.locator("#log")).to_be_visible()  # shown on a wide screen, under More
    sunrise = desk.locator("#song option", has_text="Sunrise").get_attribute("value")
    select_song(desk, sunrise)  # its bottles come in on their own, not with a key
    desk.get_by_role("group", name="Piano").get_by_role("button", name="Virtual").click()
    desk.get_by_role("button", name="Start").click()
    expect(desk.locator(".ln.out .ty").first).to_have_text("home")
    strike = desk.locator(".ln.out.k-strike").first
    expect(strike).to_contain_text("ring_at", timeout=60_000)
    expect(strike).to_contain_text(re.compile(r"[A-G]\d · vel \d+"))
    expect(strike).to_contain_text(re.compile(r"due \+0\.\d\d s"))
    expect(strike).to_have_class(re.compile(r"\backed\b"))
    expect(desk.locator(".ln.out.k-move").first).to_contain_text(
        re.compile(r"ready_at.*to [A-G]\d")
    )
    expect(desk.locator(".ln.in.k-strike").first).to_contain_text("strike")  # what it did
    expect(desk.locator("#log-count")).to_contain_text("heartbeats")
    assert desk.locator("#log li").count() <= 200
    desk.get_by_role("button", name="Stop").click()
    expect(desk.locator(".ln.out .ty").last).to_have_text("stop", timeout=10_000)
    desk.close()


def test_the_score_shows_both_parts_and_its_playhead_follows_the_practice(hub, phone):
    """Listening: over the bottles, the song as the rig plays it, the bottles' part and the
    piano's, its section, and a playhead that moves on through its bars; the virtual
    pianist plays the piano part on time."""
    song = as_played("rain-on-the-bottles")
    bottles = sum(e["part"] == "robot" for e in song["events"])
    phone.goto(hub)
    expect(phone.locator("#status")).to_contain_text("bottles-v1")
    option = phone.locator("#song option", has_text=song["meta"]["title"])  # title · its level
    select_song(phone, option.get_attribute("value"))
    top = lambda selector: phone.locator(selector).bounding_box()["y"]  # noqa: E731
    assert top("#rig") < top("#score-card") < top("#piano")  # the score, between the two
    phone.get_by_role("group", name="Piano").get_by_role("button", name="Virtual").click()
    fastest(phone)
    phone.get_by_role("button", name="Start").click()
    notes = f"{bottles} bottle notes, {len(song['events']) - bottles} piano notes"
    expect(phone.locator("#score")).to_have_attribute(
        "aria-label", re.compile(notes), timeout=60_000
    )
    expect(phone.locator("#score-bar")).to_have_text("bar 1 of 4", timeout=10_000)
    expect(phone.locator("#score-bar")).to_have_text("bar 2 of 4", timeout=5_000)  # 1.1 s a bar
    expect(phone.locator("#score-legend [data-grade=rig]")).to_be_hidden()  # it is heard
    assert phone.evaluate("document.documentElement.scrollWidth") <= 390
    expect(phone.locator("#score-bar")).to_have_text("bar 4 of 4", timeout=10_000)
    hits = phone.locator("#score-legend [data-grade=hit] b")  # graded as a person would be
    expect(hits).to_have_text(str(len(song["events"]) - bottles), timeout=10_000)


class Streams:
    """A page's practice streams, through Playwright: each to the server, until ``drop``
    ends the one open; after a drop, with ``forgotten``, the next is answered as a server
    that restarted answers it (it no longer has the practice)."""

    def __init__(self, page, forgotten: bool = False) -> None:
        self.open, self.dropped, self.forgotten = [], False, forgotten
        page.route_web_socket(re.compile(r"/v1/live/\w+/stream\?from=\d+$"), self._opened)

    def _opened(self, ws) -> None:
        if self.dropped and self.forgotten:
            ws.send(json.dumps({"error": {"code": "NOT_FOUND", "detail": "gone"}}))
            ws.close()
            return
        self.open.append((ws, ws.connect_to_server()))

    def drop(self) -> None:
        page_side, server_side = self.open.pop()
        self.dropped = True
        server_side.close()
        page_side.close()


@pytest.mark.parametrize("pianist", ["Virtual", "On screen"])
def test_a_stream_that_drops_is_followed_again_to_the_practice_s_end(hub, phone, pianist):
    """The practice plays on on the server when the page's stream drops (a phone's network,
    a page put away a while): the page opens it again and plays on, each note heard once,
    rather than stopping where it dropped; one played on screen too, its keys pressed on
    the page that left (the server waits for it a while)."""
    song = as_played("rain-on-the-bottles")
    piano_notes = sum(e["part"] == "pianist" for e in song["events"])
    streams = Streams(phone)
    phone.goto(hub)
    expect(phone.locator("#status")).to_contain_text("bottles-v1")
    option = phone.locator("#song option", has_text=song["meta"]["title"])
    select_song(phone, option.get_attribute("value"))
    choice(phone, "Piano", pianist).click()
    if pianist == "On screen":
        phone.get_by_role("button", name="Play along").click()  # no keys pressed: not waited for
    fastest(phone)
    phone.get_by_role("button", name="Start").click()
    expect(phone.locator("#score-bar")).to_have_text("bar 2 of 4", timeout=60_000)
    streams.drop()
    expect(phone.locator("#score-bar")).to_have_text("bar 4 of 4", timeout=10_000)
    expect(phone.locator("#play-note")).to_have_text("Done.", timeout=10_000)
    if pianist == "Virtual":
        hits = phone.locator("#score-legend [data-grade=hit] b")
        expect(hits).to_have_text(str(piano_notes))


def test_a_practice_the_server_no_longer_has_is_said_to_be_lost(hub, phone):
    """A server that restarted (a deploy) has forgotten the practice: the page says so."""
    streams = Streams(phone, forgotten=True)
    phone.goto(hub)
    expect(phone.locator("#status")).to_contain_text("bottles-v1")
    choice(phone, "Piano", "Virtual").click()
    phone.get_by_role("button", name="Start").click()
    expect(phone.locator("#play-note")).to_contain_text("Playing", timeout=60_000)
    streams.drop()
    expect(phone.locator("#play-note")).to_have_text(
        "This practice was lost: the Hub restarted. Press Start to play again."
    )
    expect(phone.get_by_role("button", name="Start")).to_be_enabled()


def test_a_song_is_not_forgotten_while_it_plays(hub, phone):
    """Forgetting a song shows another, which would take the score from under the
    practice's grades: shut while a practice plays, open again once it is over."""
    from duet.music.song import load_song
    from duet.songwriter.midi_io import song_to_midi_bytes

    midi = song_to_midi_bytes(load_song(ROOT / "examples" / "rain-on-the-bottles.json"))
    phone.goto(hub)
    expect(phone.locator("#status")).to_contain_text("bottles-v1")
    phone.set_input_files(
        "#song-file", files=[{"name": "Rain.mid", "mimeType": "audio/midi", "buffer": midi}]
    )
    loaded(phone)
    expect(phone.locator("#song option:checked")).to_contain_text("Rain · ")
    expect(phone.locator("#song-file")).to_be_enabled()
    open_song_card(phone)
    forget = phone.get_by_role("button", name="Forget song")
    expect(forget).to_be_enabled()
    choice(phone, "Piano", "Virtual").click()
    fastest(phone)
    phone.get_by_role("button", name="Start").click()
    expect(forget).to_be_disabled()
    expect(phone.locator("#result-card")).to_be_visible(timeout=60_000)
    expect(phone.locator("#score-legend [data-grade=come] b")).to_have_text("0")  # graded
    expect(forget).to_be_enabled()


def test_in_wait_mode_the_score_holds_for_the_pianist_and_grades_the_keys(hub, browser):
    """The playhead stops while the rig waits for the pianist's note; the lit key, pressed
    over a beat after the rig began to wait, colours that note late, as the server grades
    it: at once, and the same at the end."""
    import httpx

    two_notes = json.loads(TWO_NOTES.read_text())
    song = httpx.post(f"{hub}/v1/songs", json=two_notes).json()
    desk = browser.new_page(viewport={"width": 1280, "height": 800})
    desk.goto(hub)
    expect(desk.locator("#status")).to_contain_text("bottles-v1")
    select_song(desk, song["id"])
    choice(desk, "Mode", "Wait").click()
    desk.get_by_role("button", name="Start").click()
    grade = lambda g: desk.locator(f"#score-legend [data-grade={g}] b")  # noqa: E731
    expect(grade("come")).to_have_text("1", timeout=60_000)
    expect(desk.locator("#score-bar")).to_have_text(
        "waits for the pianist · bar 1 of 1", timeout=30_000
    )
    expect(desk.locator("#kb [data-key=a]")).to_have_class(re.compile(r"\blit\b"))  # C4
    expect(desk.locator("#awaits")).to_have_text("Waiting for C4")  # named, over the keys
    expect(desk.locator("#piano")).to_have_attribute("data-awaits", "60")  # pulsing
    expect(desk.locator("#kb [data-key=a]")).to_have_class(re.compile(r"\bawaited\b"))
    desk.wait_for_timeout(500)
    expect(desk.locator("#score-bar")).to_have_text("waits for the pianist · bar 1 of 1")  # held
    desk.keyboard.press("a")  # over a beat (0.5 s) after the rig began to wait
    expect(grade("near")).to_have_text("1")
    expect(grade("come")).to_have_text("0")
    expect(desk.locator("#score-bar")).not_to_contain_text("waits")  # on it goes
    expect(desk.locator("#awaits")).to_be_hidden()
    expect(desk.locator("#piano")).to_have_attribute("data-awaits", "")
    expect(desk.locator("#kb [data-key=a]")).not_to_have_class(re.compile(r"\bawaited\b"))
    expect(desk.locator("#result-card")).to_be_visible(timeout=30_000)
    expect(grade("near")).to_have_text("1")  # the same at the end
    assert [grade(g).inner_text() for g in ("hit", "missed")] == ["0", "0"]
    desk.close()


# Each (part, state) the page's system shows, as it changes: a part is lit only a moment.
SEEN = """
window.seen = new Set();
new MutationObserver((changes) => {
  for (const c of changes) for (const box of c.target.querySelectorAll?.("[data-part]") ?? [])
    window.seen.add(`${box.dataset.part}=${box.dataset.state}`);
}).observe(document, { childList: true, subtree: true });
"""


@pytest.mark.timeout(120)
def test_the_system_lights_each_part_as_a_note_goes_through_it(hub, browser, monkeypatch):
    """Waiting for the pianist: the Conductor waits, the key is heard, then the carriage,
    the solenoid and the bottle each light as they work. A strike done after its time (here,
    the first made 40 ms late) marks the solenoid and its bottle late; a fault the rig
    reports (here, one made up) marks the part it is about."""
    import httpx

    from duet.conductor import practice as practice_module
    from duet.protocol import Fault

    strikes = []

    def report(line):
        done = rig_report(line)
        if done and done["kind"] == "strike":
            strikes.append(done)
            if len(strikes) == 1:
                done = {**done, "t_us": done["t_us"] + 40_000}
        return done

    def reported(practice, line, to_hub):
        real_reported(practice, line, to_hub)
        if line.startswith("# strike") and len(strikes) == 2:
            fault = Fault(code="NOT_ARRIVED", detail="strike before the carriage arrived")
            practice.answered(fault, practice.clock.now_us())

    rig_report, real_reported = practice_module.rig_report, practice_module.Practice.reported
    monkeypatch.setattr(practice_module, "rig_report", report)
    monkeypatch.setattr(practice_module.Practice, "reported", reported)
    two_notes = json.loads(TWO_NOTES.read_text())
    song = httpx.post(f"{hub}/v1/songs", json=two_notes).json()
    desk = browser.new_page(viewport={"width": 1280, "height": 800})
    desk.add_init_script(SEEN)
    desk.goto(hub)
    box = lambda key: desk.locator(f'#way li[data-part="{key}"]')  # noqa: E731
    expect(box("piano")).to_have_attribute("data-state", "waiting")
    expect(box("piano")).to_contain_text("a key the pianist plays, heard by the Hub")
    select_song(desk, song["id"])
    choice(desk, "Mode", "Wait").click()
    desk.get_by_role("button", name="Start").click()
    expect(box("carriage")).to_contain_text("homes", timeout=10_000)
    expect(box("conductor")).to_contain_text("waits for the pianist", timeout=60_000)
    expect(box("conductor")).to_have_attribute("data-state", "now")
    desk.keyboard.press("a")  # C4
    expect(box("piano")).to_contain_text("C4 heard")
    expect(box("solenoid")).to_contain_text(re.compile(r"struck C5 4\d ms late"), timeout=10_000)
    expect(box("bottle")).to_contain_text(re.compile(r"C5 sounded 4\d ms late"))
    expect(box("carriage")).to_contain_text("NOT_ARRIVED: strike before the carriage arrived")
    expect(desk.locator("#result-card")).to_be_visible(timeout=30_000)
    settled = {"piano": "passed", "conductor": "passed", "carriage": "failed",
               "solenoid": "late", "bottle": "late"}  # fmt: skip
    for key, state in settled.items():  # once each has done its work
        expect(box(key)).to_have_attribute("data-state", state)
    expect(box("solenoid")).to_have_css("border-top-color", "rgb(255, 181, 71)")  # --near
    expect(box("carriage")).to_have_css("border-top-color", "rgb(255, 93, 93)")  # --fault
    seen = set(desk.evaluate("[...window.seen]"))
    assert {f"{key}=now" for key in settled} <= seen  # each lit as it worked
    desk.close()


def test_a_strike_the_rig_refused_is_never_paired_with_the_next(hub, browser, monkeypatch):
    """A report of the rig's is of the command sent for that time: a strike refused (here,
    the first, made to be) leaves the next strike on time, not late by the gap between
    them; a move no command was logged for (here, the first) is drawn, and not judged."""
    import httpx

    from duet.conductor import practice as practice_module
    from duet.protocol import Ack

    told, reported = practice_module.Practice.told, practice_module.Practice.reported
    dropped = []

    def tell(practice, msg, hub_us):
        if msg.type == "ready_at" and "move" not in dropped:
            dropped.append("move")
        else:
            told(practice, msg, hub_us)

    def report(practice, line, to_hub):
        if line.startswith("# strike") and "strike" not in dropped:
            dropped.append("strike")
            sent = [e["sent"]["message"] for e in practice.log if "sent" in e]
            seq = next(m["seq"] for m in sent if m["type"] == "ring_at")
            practice.answered(Ack(seq=seq, status="error: queue full"), practice.clock.now_us())
        else:
            reported(practice, line, to_hub)

    monkeypatch.setattr(practice_module.Practice, "told", tell)
    monkeypatch.setattr(practice_module.Practice, "reported", report)
    two_notes = json.loads(TWO_NOTES.read_text())
    song = httpx.post(f"{hub}/v1/songs", json=two_notes).json()
    desk = browser.new_page(viewport={"width": 1280, "height": 800})
    errors = []
    desk.on("pageerror", lambda e: errors.append(str(e)))
    desk.goto(hub)
    box = lambda key: desk.locator(f'#way li[data-part="{key}"]')  # noqa: E731
    select_song(desk, song["id"])
    desk.get_by_role("group", name="Piano").get_by_role("button", name="Virtual").click()
    desk.get_by_role("button", name="Start").click()
    expect(desk.locator("#play-note")).to_have_text("Done.", timeout=60_000)
    expect(box("conductor")).to_have_attribute("data-state", "failed")
    expect(box("conductor")).to_contain_text("refused: error: queue full")
    expect(box("solenoid")).to_have_attribute("data-state", "passed")
    expect(box("solenoid")).to_contain_text("strikes D5")
    expect(box("carriage")).to_have_attribute("data-state", "passed")
    assert not errors
    desk.close()


@pytest.mark.timing
def test_a_practice_started_again_shows_nothing_of_the_last(hub, browser):
    """Started again just as the rig reports a strike (a moment before the stage shows it),
    the system shows the new practice alone: nothing the last one left to show, and every
    part of the new one on time."""
    import httpx

    two_notes = json.loads(TWO_NOTES.read_text())
    song = httpx.post(f"{hub}/v1/songs", json=two_notes).json()
    desk = browser.new_page(viewport={"width": 1280, "height": 800})
    errors = []
    desk.on("pageerror", lambda e: errors.append(str(e)))
    desk.add_init_script(SEEN)
    desk.goto(hub)
    box = lambda key: desk.locator(f'#way li[data-part="{key}"]')  # noqa: E731
    expect(desk.locator("#status")).to_contain_text("bottles-v1")
    select_song(desk, song["id"])
    desk.get_by_role("group", name="Piano").get_by_role("button", name="Virtual").click()
    desk.evaluate("""() => new MutationObserver((changes, watching) => {
      if (!document.querySelector("#log .ln.in.k-strike")) return;
      watching.disconnect();
      document.getElementById("start").onclick();  // as Start does, while it is disabled
      window.seen.clear();
    }).observe(document.getElementById("log"), { childList: true })""")
    desk.get_by_role("button", name="Start").click()
    expect(desk.locator("#log .ln.in.k-strike")).to_have_count(0, timeout=60_000)  # again
    desk.wait_for_timeout(1500)  # the new practice homes: no strike yet
    shown = {s for s in desk.evaluate("[...window.seen]") if s.split("=")[0] in ("solenoid",
             "bottle")}  # fmt: skip
    assert shown <= {"solenoid=waiting", "bottle=waiting"}, shown
    expect(desk.locator("#play-note")).to_have_text("Done.", timeout=60_000)
    for key in ("conductor", "carriage", "solenoid"):
        expect(box(key)).to_have_attribute("data-state", "passed")
    assert not errors
    desk.close()


def test_every_fault_the_rig_reports_is_about_a_part():
    """Each fault code the device protocol lists (docs/device-protocol.md) marks one of the
    parts the Play page shows."""
    from duet.studio.architecture import FAULT_PART, NOTE_PARTS

    codes = re.findall(
        r"^\| `([A-Z_]+)` \|", (ROOT / "docs" / "device-protocol.md").read_text(), re.M
    )
    assert set(codes) == set(FAULT_PART)
    assert set(FAULT_PART.values()) <= {p.key for p in NOTE_PARTS}


def test_a_phone_shows_the_computer_keyboard_only_when_asked(hub, browser):
    touch = browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True,
                                is_mobile=True)  # fmt: skip
    phone = touch.new_page()
    phone.goto(hub)
    expect(phone.locator("#status")).to_contain_text("bottles-v1")
    expect(phone.locator("#keymap")).to_be_hidden()
    expect(phone.locator("#log")).to_be_hidden()  # the messages, folded until asked for
    more(phone)
    expect(phone.locator("#log")).to_be_hidden()
    phone.get_by_text("Hub ⇄ rig", exact=True).click()
    expect(phone.locator("#log")).to_be_visible()
    phone.get_by_role("button", name="Computer keys").click()
    expect(phone.locator("#keymap")).to_be_visible()
    assert phone.evaluate("document.documentElement.scrollWidth") <= 390
    phone.reload()  # as last chosen
    expect(phone.locator("#keymap")).to_be_visible()
    phone.get_by_role("group", name="Piano").get_by_role("button", name="Virtual").click()
    expect(phone.locator("#keymap")).to_be_hidden()  # for a pianist on screen only
    expect(phone.get_by_role("button", name="Computer keys")).to_be_hidden()
    touch.close()


def test_a_page_opened_again_stops_the_practice_it_left_when_it_starts_another(phone):
    """With a simulated rig for each practice, the one a page left playing as it was
    reloaded would keep a rig someone else could have."""
    import httpx

    import native_device
    from duet.studio.api.app import simulated_rigs

    native_device.build()
    server = LibraryServer(rig=simulated_rigs(native_device.BINARY))
    state = lambda i: httpx.get(f"{server.url}/v1/live/{i}").json()["state"]  # noqa: E731

    def started() -> str:
        with phone.expect_response(
            lambda r: r.url.endswith("/v1/live") and r.request.method == "POST"
        ) as answer:
            phone.get_by_role("button", name="Start").click()
        return answer.value.json()["id"]

    try:
        phone.goto(server.url)
        expect(phone.locator("#song-note")).to_contain_text("bars")
        choice(phone, "Piano", "Virtual").click()
        left = started()
        expect(phone.locator("#play-note")).to_contain_text("Playing", timeout=30_000)
        phone.reload()
        phone.reload()  # twice: still the one it left
        expect(phone.locator("#song-note")).to_contain_text("bars")
        assert state(left) == "playing"
        choice(phone, "Piano", "Virtual").click()
        again = started()
        assert eventually(lambda: state(left) == "stopped", 10)
        assert state(again) in ("connecting", "playing")
        phone.get_by_role("button", name="Stop").click()
        assert eventually(lambda: state(again) == "stopped", 10)
    finally:
        server.stop()


def test_a_duplicated_tab_does_not_stop_the_first_one_s_practice(phone):
    """A browser copies a tab's session storage into its duplicate."""
    import httpx

    import native_device
    from duet.studio.api.app import simulated_rigs

    native_device.build()
    server = LibraryServer(rig=simulated_rigs(native_device.BINARY))

    def start(page) -> str:
        choice(page, "Piano", "Virtual").click()
        with page.expect_response(
            lambda r: r.url.endswith("/v1/live") and r.request.method == "POST"
        ) as answer:
            page.get_by_role("button", name="Start").click()
        return answer.value.json()["id"]

    try:
        phone.goto(server.url)
        expect(phone.locator("#song-note")).to_contain_text("bars")
        first = start(phone)
        with phone.expect_popup() as opened:
            phone.evaluate("void window.open(location.href)")  # copied into, as a duplicate is
        twin = opened.value
        assert twin.evaluate("sessionStorage.getItem('play.practice')") == first
        expect(twin.locator("#song-note")).to_contain_text("bars")
        second = start(twin)
        for practice in (first, second):
            state = httpx.get(f"{server.url}/v1/live/{practice}").json()["state"]
            assert state in ("connecting", "playing")
            httpx.post(f"{server.url}/v1/live/{practice}/stop")
    finally:
        server.stop()


def test_start_plays_in_a_browser_that_keeps_nothing(hub, phone):
    """With site data blocked, reading the storage throws."""
    phone.add_init_script(
        """for (const kept of ["localStorage", "sessionStorage"])
          Object.defineProperty(window, kept, {
            get() { throw new DOMException("", "SecurityError"); }
          });"""
    )
    phone.goto(hub)
    expect(phone.locator("#song-note")).to_contain_text("bars")
    choice(phone, "Piano", "Virtual").click()
    phone.get_by_role("button", name="Start").click()
    expect(phone.locator("#play-note")).to_contain_text("Playing", timeout=30_000)
    phone.get_by_role("button", name="Stop").click()
    expect(phone.get_by_role("button", name="Start")).to_be_enabled(timeout=15_000)


def test_start_takes_the_rig_over_from_a_practice_left_playing(hub, phone):
    """One practice at a time, by design (docs/design/components.md): Start stops the one
    that plays (a tab left open, a pianist who left a wait) and plays."""
    import httpx

    rig = httpx.get(f"{hub}/v1/live/rig").json()
    songs = httpx.get(f"{hub}/v1/songs").json()
    first = {"song_id": songs[0]["id"], "link": rig["link"], "profile": rig["profile"],
             "mode": "play"}  # fmt: skip
    playing = httpx.post(f"{hub}/v1/live", json=first).json()
    try:
        phone.goto(hub)
        expect(phone.locator("#status")).to_contain_text("bottles-v1")
        phone.get_by_role("button", name="Start").click()
        state = lambda: httpx.get(f"{hub}/v1/live/{playing['id']}").json()["state"]  # noqa: E731
        assert eventually(lambda: state() == "stopped", 15)
        stop = phone.get_by_role("button", name="Stop")
        expect(stop).to_be_enabled()  # the page's own practice plays
        expect(phone.locator("#play-note")).not_to_contain_text("Rig busy")
        stop.click()
    finally:
        httpx.post(f"{hub}/v1/live/{playing['id']}/stop")


TWO_NOTES_TRIED = "Two notes · this visit"  # the rules made it
TWO_NOTES_KEPT = re.compile(r"^Two notes · kept in this browser$")
NOT_BY_CHATGPT = (
    "Kept for this visit only: ChatGPT did not arrange it, so it is asked again when the file is "
    "added again."
)


def loaded(page, timeout=60_000):
    """Waits for the song being made, chosen on the page by then, and closes its window."""
    expect(page.locator("#making .mark.good")).to_be_visible(timeout=timeout)
    leave(page)


def failed(page, name: str, why: str):
    """The window says no song was made of ``name``, and why."""
    expect(page.locator("#making .mark.bad")).to_be_visible()
    expect(page.locator("#making-name")).to_have_text(name)
    expect(page.locator("#making .made-why")).to_have_text(f"Not loaded: {why}")


def leave(page):
    """Closes the window by its X."""
    page.locator("#making-close").click()
    expect(page.locator("#making")).to_be_hidden()


def test_a_midi_file_is_tried_played_and_never_stored(hub, phone):
    """A MIDI file loaded on the page is checked for the rig (POST /v1/songs/try), kept in
    this browser alone and sent with the practice; one that cannot be played says why."""
    import httpx

    from duet.music.song import load_song
    from duet.songwriter.midi_io import song_to_midi_bytes

    stored = httpx.get(f"{hub}/v1/songs?limit=100").json()
    two_notes = song_to_midi_bytes(load_song(TWO_NOTES))
    midi = lambda name, data: {"name": name, "mimeType": "audio/midi", "buffer": data}  # noqa: E731
    phone.goto(hub)
    expect(phone.locator("#status")).to_contain_text("bottles-v1")
    expect(phone.locator("#split")).to_have_count(0)  # ChatGPT arranges every song
    # Without ChatGPT (not set up here), the rules arrange it, and the page says so: the
    # pianist plays the tune, E4 then F4, over a held note a bar; the bottles beside it.
    held = io.BytesIO()
    timed_midi(*HELD_TUNE).save(file=held)
    phone.set_input_files("#song-file", files=[midi("Held.mid", held.getvalue())])
    loaded(phone)
    expect(phone.locator("#try-note")).to_contain_text("Arranged by the rules: ")
    expect(phone.locator("#song-note")).to_contain_text("–F4")
    phone.set_input_files("#song-file", files=[midi("Two notes.mid", two_notes)])
    loaded(phone)
    expect(phone.locator("#song option:checked")).to_have_text(TWO_NOTES_TRIED)
    expect(phone.locator("#song-note")).to_contain_text("pianist's notes C5–D5")  # its tune alone
    phone.get_by_role("group", name="Piano").get_by_role("button", name="Virtual").click()
    phone.get_by_role("button", name="Start").click()
    expect(phone.locator("#play-note")).to_have_text("Done.", timeout=60_000)

    open_song_card(phone)
    phone.set_input_files("#song-file", files=[midi("notes.mid", b"not a song at all")])
    failed(phone, "notes", "cannot read the MIDI file: MThd not found. Probably not a MIDI file")
    leave(phone)
    expect(phone.locator("#song option:checked")).to_have_text(TWO_NOTES_TRIED)
    assert httpx.get(f"{hub}/v1/songs?limit=100").json() == stored
    phone.reload()  # duets the rules made in ChatGPT's place: for that visit only
    expect(phone.locator("#status")).to_contain_text("bottles-v1")
    expect(phone.locator("#song option", has_text="this visit")).to_have_count(0)
    expect(phone.locator("#song option", has_text="kept in this browser")).to_have_count(0)


def test_a_song_the_rig_cannot_play_says_why_and_plays_on_the_piano_alone(hub, phone):
    """Chords on the bottles: listed, with what stops it; nothing to start or save until the
    bottles are off."""
    chords = make_song(
        robot=[(b, t, 0.5, p) for b in (1, 2) for t in (1, 2, 3, 4) for p in ("C5", "E5", "G5")],
        pianist=[(1, 1, 1, "C4"), (2, 1, 1, "D4")],
        title="Chords",
    )
    httpx.post(f"{hub}/v1/songs", json=chords.to_dict()).raise_for_status()
    phone.goto(hub)
    expect(phone.locator("#status")).to_contain_text("bottles-v1")
    select_song(phone, label="Chords")
    start, note = phone.get_by_role("button", name="Start"), phone.locator("#try-note.bad")
    expect(note).to_contain_text("This rig cannot play it: the robot part would lose 16 of 24")
    expect(start).to_be_disabled()
    expect(phone.locator("#save-plan")).to_be_hidden()
    way(phone, bottles="Off")
    expect(start).to_be_enabled()
    expect(note).to_have_count(0)


def test_a_song_too_fast_for_the_rig_may_be_started_slower(hub, phone):
    """Whether the rig can play it is said of the tempo chosen."""
    outer = [(1 + i // 32, 1 + i % 32 / 8, 0.0625, ("C5", "C6")[i % 2]) for i in range(24)]
    fast = make_song(robot=outer, pianist=[(1, 1, 1, "C4")], title="Too fast", tempo=60)
    httpx.post(f"{hub}/v1/songs", json=fast.to_dict()).raise_for_status()
    phone.goto(hub)
    expect(phone.locator("#status")).to_contain_text("bottles-v1")
    select_song(phone, label="Too fast")
    start, note = phone.get_by_role("button", name="Start"), phone.locator("#try-note.bad")
    expect(note).to_contain_text("This rig cannot play it: the robot part would lose 11 of 24")
    expect(start).to_be_disabled()
    phone.locator("#tempo").fill("50")
    expect(note).to_have_count(0)
    expect(start).to_be_enabled()
    phone.locator("#tempo").fill("100")
    expect(note).to_be_visible()
    expect(start).to_be_disabled()
    phone.route("**/v1/live/planned", lambda route: route.abort())  # not known: Start would say
    phone.locator("#tempo").fill("50")
    expect(note).to_have_count(0)
    expect(start).to_be_enabled()


def test_an_added_song_is_called_unplayable_only_as_it_is_played(hub, phone):
    """A tune below the piano's keys: the duet as arranged is off them, but its piano part
    is made again to be played, and that one plays."""
    low = make_song(
        robot=[(b, 1, 2, 14 + b) for b in range(1, 5)],
        pianist=[(b, 1, 4, 13) for b in range(1, 5)],
    )
    midi = song_to_midi_bytes(low)
    phone.goto(hub)
    expect(phone.locator("#status")).to_contain_text("bottles-v1")
    phone.set_input_files(
        "#song-file", files=[{"name": "Low.mid", "mimeType": "audio/midi", "buffer": midi}]
    )
    loaded(phone)
    expect(phone.locator("#song option:checked")).to_contain_text("Low · ")
    expect(phone.get_by_role("button", name="Start")).to_be_enabled()
    expect(phone.locator("#try-note")).to_contain_text("Arranged by the rules")
    expect(phone.locator("#try-note")).not_to_contain_text("cannot play")


def test_a_file_added_again_is_not_made_again_and_a_kept_song_can_be_forgotten(hub, phone):
    """The same file, asked for the same way, is the song made before: the site is not
    asked again (nor ChatGPT). A duet the rules made in ChatGPT's place is made again.
    Forgotten, a song is gone from this browser."""
    from duet.music.song import load_song
    from duet.songwriter.midi_io import song_to_midi_bytes

    two_notes = song_to_midi_bytes(load_song(TWO_NOTES))
    upload = {"name": "Two notes.mid", "mimeType": "audio/midi", "buffer": two_notes}
    tries = []
    phone.on("request", lambda r: tries.append(r.url) if "/v1/songs/try" in r.url else None)
    phone.goto(hub)
    expect(phone.locator("#status")).to_contain_text("bottles-v1")
    expect(phone.locator("#forget-song")).to_be_hidden()  # a site song: nothing to forget
    for _ in range(2):  # ChatGPT is not set up here: the rules make it, each time
        phone.set_input_files("#song-file", files=[upload])
        loaded(phone)
        expect(phone.locator("#try-note")).to_contain_text(NOT_BY_CHATGPT)
    expect(phone.locator("#song option", has_text="Two notes")).to_have_count(1)
    assert len(tries) == 2


def test_a_kept_song_added_again_is_not_made_again_and_can_be_forgotten(arranging_hub, phone):
    """ChatGPT's duet of a file is kept: the same file added again, renamed too, is that
    song, and the site is not asked again; on a later visit too. Forgotten, it is gone from
    this browser."""
    tries = []
    phone.on("request", lambda r: tries.append(r.url) if "/v1/songs/try" in r.url else None)
    kept = "Test · kept in this browser"
    phone.goto(arranging_hub)
    expect(phone.locator("#status")).to_contain_text("bottles-v1")
    way(phone, bottles="Off")  # whoever plays it, the file is made into its duet
    phone.set_input_files("#song-file", files=[written_midi()])
    loaded(phone)
    expect(phone.locator("#song option:checked")).to_have_text(kept)
    phone.reload()
    expect(phone.locator("#status")).to_contain_text("bottles-v1")
    select_song(phone, label=kept)
    expect(phone.locator("#song-note")).to_contain_text("bars")
    made = len(tries)
    open_song_card(phone)
    phone.get_by_text("+ Load a song").click()
    phone.set_input_files("#song-file", files=[{**written_midi(), "name": "renamed.mid"}])
    folded = re.compile(r"\bfolded\b")  # once the song kept is chosen
    expect(phone.locator("#song-card")).to_have_class(folded)
    expect(phone.locator("#song option:checked")).to_have_text(kept)
    expect(phone.locator("#song-file")).to_be_enabled()
    assert len(tries) == made
    open_song_card(phone)
    phone.get_by_role("button", name="Forget song").click()
    expect(phone.locator("#song option", has_text="kept in this browser")).to_have_count(0)
    phone.reload()
    expect(phone.locator("#status")).to_contain_text("bottles-v1")
    expect(phone.locator("#song option", has_text="kept in this browser")).to_have_count(0)


def test_a_song_the_browser_cannot_keep_is_said_to_be_for_this_visit(arranging_hub, phone):
    """With this browser's storage full, an added song is listed for this visit only, and
    the page says why."""
    phone.goto(arranging_hub)
    expect(phone.locator("#status")).to_contain_text("bottles-v1")
    phone.evaluate("""() => {  // fill the storage, halving what is left until nothing fits
        for (let n = 1 << 24, i = 0; n >= 1; ) {
            try { localStorage.setItem(`filler-${i++}`, "x".repeat(n)); } catch { n >>= 1; }
        }
    }""")
    open_song_card(phone)
    phone.get_by_text("+ Load a song").click()
    phone.set_input_files("#song-file", files=[written_midi()])
    expect(phone.locator("#making .small")).to_have_text(
        "Kept for this visit only: this browser's storage is full."
    )
    loaded(phone)
    expect(phone.locator("#try-note")).to_contain_text(
        "Kept for this visit only: this browser's storage is full."
    )
    expect(phone.locator("#song option:checked")).to_have_text("Test · this visit")


def chosen(phone, group: str):
    """The button pressed in the group "Bottles" (data-bottles) or "Difficulty" (data-hand),
    also while its card is folded."""
    return phone.get_by_role("group", name=group, include_hidden=True).locator(
        "[aria-pressed=true]"
    )


def alone_made(response) -> bool:
    """Whether ``response`` brings a song made for the piano alone (POST .../piano, no
    bottles): not the duet asked for as the song was chosen, which may come first."""
    return "/piano" in response.url and response.request.post_data_json.get("bottles") is False


def way(phone, bottles: str | None = None, hand: str | None = None):
    """Chooses who plays the bottles and the piano's part (the buttons' first words), and
    waits for the song to be made so."""
    for group, name in (("Bottles", bottles), ("Difficulty", hand)):
        if name:
            if group == "Difficulty":
                open_levels(phone)
            phone.get_by_role("group", name=group).get_by_role("button", name=name).click()
            expect(phone.locator("#song-file")).to_be_enabled(timeout=30_000)


CHOICES = {  # each choice that asks for the song's score again, made
    "pianist": lambda page: page.locator('[data-pianist="virtual"]').click(),
    "mode": lambda page: page.get_by_role("button", name="Play along").click(),
    "tempo": lambda page: page.locator("#tempo").fill("80"),
}


@pytest.mark.parametrize("choice", CHOICES)
def test_a_choice_made_while_the_song_is_adapted_asks_for_its_score_once_it_is(hub, phone, choice):
    """A choice made while the Hub adapts the song for the piano alone: no score is
    asked for while there is no song to plan (it would be refused), and once there is, the
    score of the piano's song."""
    with phone.expect_response(lambda r: r.url.endswith("/v1/live/planned")):
        phone.goto(hub)  # and the first song's score, asked for once it is shown
    expect(phone.locator("#song-note")).to_contain_text("bars")
    held, planned = [], []
    phone.route("**/v1/songs/*/piano", lambda route: held.append(route))  # held until let go
    phone.on("response", lambda r: r.url.endswith("/v1/live/planned") and planned.append(r))
    phone.get_by_role("group", name="Bottles").get_by_role("button", name="Off").click()
    expect(phone.locator("#try-note")).to_contain_text("Adapting it for the piano")
    CHOICES[choice](phone)
    phone.wait_for_timeout(500)
    assert held and planned == []  # nothing to plan yet
    with phone.expect_response(lambda r: r.url.endswith("/v1/live/planned")):
        held[0].continue_()
    assert all(r.ok for r in planned)
    assert all(r.request.post_data_json["song"] for r in planned)  # the piano's song


def test_a_site_song_is_played_on_the_piano_only_and_back_as_a_duet(hub, phone):
    """The bottles off are a way to play the site's song: the same song stays chosen,
    adapted by the Hub (POST /v1/songs/{id}/piano), with no bottles, and no song is added or
    kept. Another song chosen is played that way too; back to the duet, the site's again."""
    phone.goto(hub)
    expect(phone.locator("#status")).to_contain_text("bottles-v1")
    select_song(phone, label="Rain on the Bottles")  # short
    first = phone.locator("#song option:checked").inner_text()
    songs = phone.locator("#song option").count()
    expect(chosen(phone, "Bottles")).to_have_attribute("data-bottles", "virtual")
    way(phone, bottles="Off", hand="Easy")
    expect(phone.locator("#try-note")).to_have_text(
        "Piano, both hands: the tune in the right hand, its accompaniment in the left."
    )
    expect(phone.locator("#song option:checked")).to_have_text(first)
    expect(chosen(phone, "Difficulty")).to_have_attribute("data-hand", "1")
    way(phone, bottles="On screen")
    expect(phone.locator("#try-note")).to_be_empty()
    with phone.expect_response("**/v1/songs/*/piano") as made:
        way(phone, bottles="Off")
        ode = phone.locator("#song option", has_text="Ode to Joy").get_attribute("value")
        select_song(phone, ode)
    assert made.value.ok
    expect(chosen(phone, "Bottles")).to_have_attribute("data-bottles", "off")
    expect(chosen(phone, "Difficulty")).to_have_attribute("data-hand", "none")
    expect(phone.locator("#song-note")).to_contain_text("100 bpm")
    select_song(phone, label=first)
    expect(phone.locator("#song option")).to_have_count(songs)
    assert phone.evaluate("JSON.parse(localStorage.getItem('play.songs') || '[]')") == []
    expect(phone.locator("#start")).to_be_enabled()
    choice(phone, "Piano", "Virtual").click()
    fastest(phone)
    phone.get_by_role("button", name="Start").click()
    expect(phone.locator("#score")).to_have_attribute(
        "aria-label", re.compile(r"^The score: 0 bottle notes, \d+ piano notes"), timeout=60_000
    )
    held = phone.locator("[data-bottles]:disabled, [data-hand]:disabled")
    expect(held).to_have_count(7)  # held while the practice plays
    expect(phone.locator("#play-note")).to_have_text("Done.", timeout=60_000)
    expect(phone.locator("[data-bottles=virtual]")).to_be_enabled()


def test_a_site_song_s_tune_alone_on_the_piano_is_its_melody(hub, phone):
    """The bottles off and no left hand on Mary, whose duet shares the tune out: the tune
    alone is its original's, whole, moved by whole octaves only (POST /v1/songs/{id}/piano
    with split=tune), and a left hand chosen goes under it."""
    from duet.music.pitch import name_to_midi
    from duet.songwriter.midi_io import read_midi

    title = "Mary Had a Little Lamb"
    original = read_midi(ROOT / "examples" / "originals" / "mary-had-a-little-lamb.mid")[0]
    melody = [e.pitch for e in original.events]
    phone.goto(hub)
    expect(phone.locator("#status")).to_contain_text("bottles-v1")
    expect(phone.get_by_role("group", name="Bottles").get_by_role("button")).to_have_text(
        ["Bottle rig", "On screen", "Offpiano solo"]
    )
    mary = phone.locator("#song option", has_text=title).get_attribute("value")
    select_song(phone, mary)
    expect(phone.locator("#start")).to_be_enabled()  # the duet's, made
    with phone.expect_response(f"**/v1/songs/{mary}/piano") as made:  # not the first song's
        way(phone, bottles="Off")
    assert made.value.request.post_data_json == {"split": "tune", "bottles": False}
    expect(phone.locator("#try-note")).to_have_text("Piano: the tune alone, in the right hand.")
    expect(phone.locator("#song option:checked")).to_contain_text(title)
    # its original is the tune alone: no left hand is offered, and nothing to change
    expect(phone.locator("[data-hand]:not([hidden])")).to_have_count(1)
    expect(phone.locator("#level-sum")).to_have_text("Melody · right hand")
    expect(phone.locator("#change-level")).to_be_hidden()
    expect(chosen(phone, "Difficulty")).to_have_attribute("data-hand", "none")
    song = made.value.json()["song"]
    played = [name_to_midi(e["pitch"]) for e in song["events"]]
    moves = {p - m for p, m in zip(played, melody, strict=True)}
    assert len(moves) == 1 and moves.pop() % 12 == 0
    assert song["parts"]["pianist"]["hand"] == "right"
    assert song["parts"]["pianist"]["levels"] == []


def test_only_the_levels_a_song_has_are_offered(hub, phone):
    """On the piano alone The Entertainer offers all four (its written left hand), Für
    Elise Melody and Easy only, side by side."""
    phone.goto(hub)
    expect(phone.locator("#song-note")).to_contain_text("bars")
    select_song(phone, label="The Entertainer")
    with phone.expect_response(alone_made):  # its levels come with it
        way(phone, bottles="Off")
    offered = phone.locator("#piano-part [data-hand]:not([hidden])")
    expect(offered).to_have_count(4)
    with phone.expect_response(alone_made):
        select_song(phone, label="Für Elise")
    expect(offered).to_have_count(2)
    open_levels(phone)
    for hidden in ("2", "4"):
        expect(phone.locator(f"[data-hand='{hidden}']")).to_be_hidden()
    tops = offered.evaluate_all("(bs) => bs.map((b) => b.getBoundingClientRect().top)")
    assert len(set(tops)) == 1  # one row


def test_difficulty_is_folded_to_one_line_until_change_and_once_a_level_is_chosen(hub, phone):
    """The page opens with Difficulty one line, "Melody · right hand"; a press on it
    opens the levels, each of which may be chosen, and one chosen folds them again, named
    on the line, also the one it was."""
    phone.goto(hub)
    expect(phone.locator("#song-note")).to_contain_text("bars")
    select_song(phone, label="The Entertainer")  # all four levels
    card, line = phone.locator("#level-card"), phone.locator("#level-sum")
    levels, change = phone.locator("#piano-part"), phone.locator("#change-level")
    expect(line).to_have_text("Melody · right hand")
    expect(levels).to_be_hidden()
    assert card.bounding_box()["height"] < 70  # one line
    for level, says in (
        ("Easy", "Easy · + 1 bass note"),
        ("Medium", "Medium · + 2 bass notes"),
        ("Hard", "Hard · + chords"),
        ("Hard", "Hard · + chords"),
        ("Melody", "Melody · right hand"),
    ):
        phone.get_by_role("button", name="Change difficulty").click()
        expect(levels.locator("[aria-pressed=true]")).to_be_focused()
        choice(phone, "Difficulty", level).click()
        expect(levels).to_be_hidden()
        expect(change).to_be_focused()
        expect(line).to_have_text(says)


def test_every_song_opens_at_melody_whatever_level_was_chosen(hub, phone):
    """Hard chosen for one song: another song chosen opens at Melody, folded, and so does
    the page when it is opened again, also on a song this browser kept to be played at
    Hard: its tune alone."""
    phone.goto(hub)
    expect(phone.locator("#song-note")).to_contain_text("bars")
    select_song(phone, label="The Entertainer")
    way(phone, hand="Hard")
    expect(phone.locator("#summary span").nth(1)).to_have_text("Hard")
    open_levels(phone)
    ode = phone.locator("#song option", has_text="Ode to Joy").get_attribute("value")
    with phone.expect_response(f"**/v1/songs/{ode}/piano") as made:
        select_song(phone, ode)
    assert made.value.request.post_data_json == {"split": "tune", "bottles": True}
    expect(chosen(phone, "Difficulty")).to_have_attribute("data-hand", "none")
    expect(phone.locator("#summary span").nth(1)).to_have_text("Melody")
    expect(phone.locator("#piano-part")).to_be_hidden()
    held = io.BytesIO()
    timed_midi(*HELD_TUNE).save(file=held)
    original = {"name": "Held.mid", "midi": base64.b64encode(held.getvalue()).decode()}
    song = {"title": "Held", "made": "h-piano", "fp": "h",
            "asked": {"split": "piano", "difficulty": "4"}}  # fmt: skip
    phone.evaluate(
        """([songs, originals]) => { localStorage.setItem("play.songs", songs);
        localStorage.setItem("play.originals", originals);
        localStorage.setItem("play.song", '"tried-h-piano"'); }""",
        [json.dumps([song]), json.dumps({"h": original})],
    )
    with phone.expect_response("**/v1/songs/try") as made:  # its original, on the piano
        phone.reload()
    expect(phone.locator("#song option:checked")).to_contain_text("Held")
    expect(chosen(phone, "Difficulty")).to_have_attribute("data-hand", "none")
    expect(phone.locator("#piano-part")).to_be_hidden()
    assert made.value.json()["song"]["parts"]["pianist"]["hand"] == "right"  # the tune alone


def test_a_song_forgotten_leaves_the_next_at_melody(hub, phone):
    """An added song at Easy, forgotten: the song the menu falls to opens at Melody."""
    held = io.BytesIO()
    timed_midi(*HELD_TUNE).save(file=held)
    phone.goto(hub)
    expect(phone.locator("#song-note")).to_contain_text("bars")
    phone.set_input_files(
        "#song-file",
        files=[{"name": "Held.mid", "mimeType": "audio/midi", "buffer": held.getvalue()}],
    )
    with phone.expect_response("**/v1/songs/piano"):
        loaded(phone)
    with phone.expect_response("**/v1/songs/piano"):
        way(phone, hand="Easy")
    open_song_card(phone)
    phone.get_by_role("button", name="Forget song").click()
    expect(phone.locator("#song option:checked")).not_to_contain_text("Held")
    expect(chosen(phone, "Difficulty")).to_have_attribute("data-hand", "none")
    expect(phone.locator("#piano-part")).to_be_hidden()


def test_an_added_song_s_melody_is_kept_with_it_and_goes_when_it_is_forgotten(arranging_hub, phone):
    """The Hub finds a song's tunes once: the page keeps them in the song, sends them back
    each way it is played, and forgets them with it."""
    songs = "JSON.parse(localStorage.getItem('play.songs') || '[]')"
    phone.goto(arranging_hub)
    expect(phone.locator("#song-note")).to_contain_text("bars")
    phone.set_input_files("#song-file", files=[written_midi()])
    with phone.expect_response("**/v1/songs/piano") as first:
        loaded(phone)
    ((melody),) = phone.evaluate(f"{songs}.map((t) => t.melody)")
    assert len(melody) == 2  # its file's, and its pianist's
    assert first.value.request.post_data_json["melody"] == melody
    with phone.expect_response("**/v1/songs/try") as alone:
        way(phone, bottles="Off")
    assert alone.value.json()["melody"] == melody
    with phone.expect_response("**/v1/songs/piano") as opened:  # with the bottles again
        phone.reload()
    assert opened.value.json()["melody"] == melody
    # one kept before melodies were: found as it is played, and kept
    phone.evaluate(f"""localStorage.setItem("play.songs",
        JSON.stringify({songs}.map(({{melody, ...song}}) => song)))""")
    with phone.expect_response("**/v1/songs/piano"):
        phone.reload()
    expect(phone.locator("#start")).to_be_enabled()
    ((again),) = phone.evaluate(f"{songs}.map((t) => t.melody)")
    assert again == melody
    open_song_card(phone)
    phone.get_by_role("button", name="Forget song").click()
    expect(phone.locator("#song option:checked")).not_to_contain_text("Test")
    left = phone.evaluate("JSON.stringify({...localStorage})")
    assert not any(key in left for key in melody)


def test_a_level_that_could_not_be_made_is_asked_for_again(hub, phone):
    """The Hub lost as Easy is chosen: Start waits; Easy chosen again asks again."""
    phone.goto(hub)
    expect(phone.locator("#song-note")).to_contain_text("bars")
    select_made(phone, "The Entertainer")
    phone.route("**/v1/songs/*/piano", lambda route: route.abort())
    way(phone, hand="Easy")
    expect(phone.locator("#try-note")).to_have_class("note bad")
    expect(phone.locator("#start")).to_be_disabled()
    phone.unroute("**/v1/songs/*/piano")
    with phone.expect_response("**/v1/songs/*/piano") as made:
        way(phone, hand="Easy")
    assert made.value.request.post_data_json["difficulty"] == "1"
    expect(phone.locator("#start")).to_be_enabled()


def test_every_choice_is_held_from_start_until_the_practice_ends(hub, phone):
    """Start pressed, the site not answered yet: the song, the level, the bottles and the
    tempo are held, as they are while it plays; refused, they are free again."""
    phone.goto(hub)
    expect(phone.locator("#start")).to_be_enabled()
    asked = []
    phone.route("**/v1/live", lambda route: asked.append(route))
    with phone.expect_request("**/v1/live"):
        phone.get_by_role("button", name="Start").click()
    held = [phone.locator(c) for c in ("#song", "#tempo", "#start", "[data-hand=none]")]
    held.append(choice(phone, "Bottles", "Off"))
    for control in held:
        expect(control).to_be_disabled()
    asked[0].fulfill(status=503, json={"code": "RIG_UNREACHABLE", "detail": "a test"})
    for control in held:
        expect(control).to_be_enabled()


def test_a_song_with_a_left_hand_in_a_few_bars_offers_easy(hub, phone):
    """Night Walk's duet: its pianist has notes under the tune in 7 of 16 bars."""
    phone.goto(hub)
    expect(phone.locator("#song-note")).to_contain_text("bars")
    select_made(phone, "Night walk")
    expect(phone.locator("[data-hand]:not([hidden])")).to_have_count(2)  # Melody, Easy
    open_levels(phone)
    expect(phone.locator("[data-hand='1']")).to_be_visible()


def test_with_the_bottles_too_no_left_hand_is_offered_where_there_is_none(hub, phone):
    """Mary's piece is a tune alone, and its duet's pianist has no other notes: Melody is the
    one difficulty shown, and the one chosen."""
    phone.goto(hub)
    expect(phone.locator("#song-note")).to_contain_text("bars")
    select_made(phone, "The Entertainer")
    expect(phone.locator("#piano-part [data-hand]:not([hidden])")).to_have_count(4)
    expect(chosen(phone, "Bottles")).to_have_attribute("data-bottles", "virtual")
    select_song(phone, label="Mary Had a Little Lamb")
    expect(phone.locator("[data-hand]:not([hidden])")).to_have_text(["Melodyright hand"])
    expect(chosen(phone, "Difficulty")).to_have_attribute("data-hand", "none")


def test_a_duet_s_piano_part_is_chosen_and_its_bottles_stay_as_written(hub, phone):
    """With the bottles too, the pianist plays the song's tune, alone (Melody, at first) or
    over a left hand at the level chosen (POST /v1/songs/{id}/piano with bottles=true),
    and the bottles as written; a duet made from a file added alike, opened at Melody
    (POST /v1/songs/piano)."""
    title = "The Entertainer"
    written = as_played("the-entertainer")
    robot = [e for e in written["events"] if e["part"] == "robot"]
    phone.goto(hub)
    expect(phone.locator("#status")).to_contain_text("bottles-v1")
    expect(chosen(phone, "Bottles")).to_have_attribute("data-bottles", "virtual")
    expect(chosen(phone, "Difficulty")).to_have_attribute("data-hand", "none")
    song_id = phone.locator("#song option", has_text=title).get_attribute("value")
    # This song's own: the song chosen as the page opened is made too, and may answer later
    with phone.expect_response(f"**/v1/songs/{song_id}/piano") as made:
        select_song(phone, song_id)
    assert made.value.request.post_data_json == {"split": "tune", "bottles": True}
    assert made.value.json()["song"]["parts"]["pianist"]["hand"] == "right"
    with phone.expect_response(f"**/v1/songs/{song_id}/piano") as made:
        way(phone, hand="Easy")
    asked = made.value.request.post_data_json
    assert asked == {"split": "piano", "difficulty": "1", "bottles": True}
    song = made.value.json()["song"]
    assert song["parts"]["pianist"]["hand"] == "both"
    assert [e for e in song["events"] if e["part"] == "robot"] == robot
    expect(phone.locator("#try-note")).to_be_empty()  # the site's duet: nothing to say
    held = io.BytesIO()
    timed_midi(*HELD_TUNE).save(file=held)
    phone.set_input_files(
        "#song-file",
        files=[{"name": "Held.mid", "mimeType": "audio/midi", "buffer": held.getvalue()}],
    )
    with phone.expect_response("**/v1/songs/piano") as made:
        loaded(phone)
    assert made.value.request.post_data_json["bottles"] is True
    assert made.value.request.post_data_json["split"] == "tune"
    original = made.value.request.post_data_json["original"]  # its left hand is from it
    assert base64.b64decode(original) == held.getvalue()
    expect(phone.locator("#try-note")).to_contain_text("Arranged by the rules: ")
    choice(phone, "Piano", "Virtual").click()
    sent = asked_to_practise(phone, phone.get_by_role("button", name="Start").click)
    assert sent["song"] == made.value.json()["song"]


@pytest.mark.parametrize("width", [360, 390, 1280])
def test_what_to_play_is_one_set_of_controls(hub, browser, width):
    """The card "What to play": the song menu first, its details under it, then the
    actions; every menu and action one height, radius and type size, none cut short or past
    the card. Every choice, its word and its line, one height, none cut short or past its
    card; "Difficulty": two rows of two, each
    with its small line. At a phone's widths and a laptop's, in a wide font."""
    opened = browser.new_page(viewport={"width": width, "height": 800})
    opened.goto(hub)
    expect(opened.locator("#song-note")).to_contain_text("bars")
    select_song(opened, label="The Entertainer")  # alone, all four levels
    with opened.expect_response(alone_made):  # its levels come with its piano part
        way(opened, bottles="Off")
    expect(opened.locator("#piano-part [data-hand]:not([hidden])")).to_have_count(4)
    open_song_card(opened)
    open_levels(opened)
    opened.add_style_tag(content="*{font-family:'DejaVu Sans'!important}")  # wide, as CI's
    opened.locator("#forget-song").evaluate("b => b.hidden = false")  # the most the card holds
    opened.locator("#describe>summary").click()
    looks = opened.evaluate("""() => {
      const box = (e) => { const r = e.getBoundingClientRect();
        return { left: r.left, right: r.right, top: r.top, height: r.height }; };
      const shown = (selector) =>
        [...document.querySelectorAll(selector)].filter((e) => e.offsetParent);
      const cut = (e) => e.scrollWidth > e.clientWidth || e.scrollHeight > e.clientHeight;
      const controls = [".what select", ".what .acts button:not(.modes>button)",
        ".add>summary", ".what input[type=text]"].join();
      return { card: box(document.querySelector(".what")),
        groups: shown(".what .modes").length,
        choices: shown("#piano-part button").map((e) => box(e)),
        every: shown("aside .modes button").map((e) => ({ ...box(e), cut: cut(e),
          card: box(e.closest(".card")), name: e.textContent })),
        controls: shown(controls).map((e) => {
          const s = getComputedStyle(e);
          return { id: e.id || e.parentElement.id + ">summary", ...box(e),
            look: [s.borderRadius, s.fontSize, s.fontFamily], cut: cut(e) };
        }) };
    }""")
    opened.close()
    card = looks["card"]
    controls = {c["id"]: c for c in looks["controls"]}
    assert set(controls) >= {
        "song",
        "add>summary",
        "describe>summary",
        "description",
        "compose",
    }
    assert looks["groups"] == 0
    assert len({c["height"] for c in controls.values()}) == 1
    assert len({tuple(c["look"]) for c in controls.values()}) == 1
    assert len({c["height"] for c in looks["every"]}) == 1  # every choice one height
    for c, within in [
        *((c, card) for c in controls.values()),
        *((c, c["card"]) for c in looks["every"]),
    ]:
        assert not c["cut"], c
        assert within["left"] < c["left"] and c["right"] < within["right"], c
    assert len({c["top"] for c in looks["choices"]}) == 2
    song, add, describe = controls["song"], controls["add>summary"], controls["describe>summary"]
    assert song["top"] < add["top"] <= describe["top"]
    words, compose = controls["description"], controls["compose"]
    assert describe["top"] < words["top"] < compose["top"]


def test_a_described_song_is_composed_kept_chosen_and_played(device, phone):
    """ "Compose a song": the words alone, composed by the site's composer (scripted here),
    the pianist playing its tune, and tried for the rig (POST /v1/compositions/try), on a
    site that keeps nothing; the duet is kept in this browser, chosen, and plays at once."""
    from helpers import GOOD, ScriptedComposer

    server = LibraryServer(
        rig=ServerRig(LinkedRig(device.serial_url), "bottles-v1"),
        composer_factory=lambda: ScriptedComposer(GOOD),
        read_only=True,
    )
    try:
        phone.goto(server.url)
        expect(phone.locator("#song-note")).to_contain_text("bars")
        open_song_card(phone)
        phone.get_by_text("+ Compose a song").click()
        expect(phone.locator("#description")).to_have_attribute(
            "placeholder", "A cheerful pop tune"
        )
        phone.locator("#description").fill("a cheerful pop tune")
        expect(phone.locator("#describe [data-hand]")).to_have_count(0)  # no level to choose
        with phone.expect_request("**/v1/compositions/try") as asked:
            phone.get_by_role("button", name="Compose").click()
        assert asked.value.post_data_json == {"prompt": "a cheerful pop tune"}
        expect(phone.locator("#making .mark.good")).to_be_visible()
        expect(phone.locator("#making-name")).to_have_text("Test")
        expect(phone.locator("#making .small")).to_have_count(0)  # kept: nothing to know of it
        loaded(phone)
        expect(phone.locator("#song option:checked")).to_have_text("Test · kept in this browser")
        expect(phone.locator("#try-note")).to_be_empty()  # composed as asked: nothing to say
        expect(phone.locator("#describe")).not_to_have_attribute("open", "")
        phone.get_by_role("group", name="Piano").get_by_role("button", name="Virtual").click()
        phone.get_by_role("button", name="Start").click()
        expect(phone.locator("#play-note")).to_have_text("Done.", timeout=60_000)
        phone.reload()
        expect(phone.locator("#song option", has_text="Test · kept")).to_have_count(1)
    finally:
        server.stop()


def test_a_song_composed_while_the_page_lost_the_site_is_followed_again(device, phone):
    """A phone locked while a song is composed drops the page's connection; the page
    opened again follows the same job: the song is kept and chosen, composed once."""
    import threading

    from helpers import GOOD, ScriptedComposer

    composer, writing = ScriptedComposer(GOOD), threading.Event()
    write = composer.write
    composer.write = lambda system, messages: (writing.wait(30), write(system, messages))[1]
    server = LibraryServer(
        rig=ServerRig(LinkedRig(device.serial_url), "bottles-v1"),
        composer_factory=lambda: composer,
        read_only=True,
    )
    try:
        phone.goto(server.url)
        expect(phone.locator("#song-note")).to_contain_text("bars")
        open_song_card(phone)
        phone.get_by_text("+ Compose a song").click()
        phone.locator("#description").fill("a cheerful pop tune")
        phone.get_by_role("button", name="Compose").click()
        now = phone.locator("#making-now")
        expect(now).to_have_text("Writing the duet")
        phone.context.set_offline(True)  # the site out of reach, as from a locked phone
        phone.wait_for_timeout(2500)
        expect(now).to_have_text("Writing the duet")
        phone.context.set_offline(False)
        phone.reload()  # the page opened again, the song still being written
        expect(now).to_have_text("Writing the duet")
        expect(phone.locator("#making-name")).to_have_text("“a cheerful pop tune”")
        expect(phone.locator("#description")).to_have_value("a cheerful pop tune")
        writing.set()
        loaded(phone)
        expect(phone.locator("#song option:checked")).to_have_text("Test · kept in this browser")
        expect(phone.locator("#try-note")).to_be_empty()  # composed as asked: nothing to say
        expect(phone.locator("#describe")).not_to_have_attribute("open", "")
        assert len(composer.calls) == 1
        phone.reload()  # nothing left to follow
        expect(phone.locator("#song-note")).to_contain_text("bars")
        expect(phone.locator("#describe")).not_to_have_attribute("open", "")
        expect(phone.locator("#try-note")).to_be_empty()
    finally:
        writing.set()
        server.stop()


def test_a_file_added_while_the_page_opens_is_made_once(hub, phone):
    """The page, still waiting for its first song's score, does not take a file added
    meanwhile for one left from the last visit: that would add it twice."""
    scores, jobs = [], []  # the Hub's answers, held back
    phone.route("**/v1/songs/*/piano", lambda route: scores.append(route))
    phone.route("**/v1/jobs/*", lambda route: jobs.append(route))
    with phone.expect_request("**/v1/songs/*/piano"):  # the first song's score is asked for
        phone.goto(hub)
    expect(phone.locator("#status")).to_contain_text("bottles-v1")
    held = io.BytesIO()
    timed_midi(*HELD_TUNE).save(file=held)
    upload = {"name": "Held.mid", "mimeType": "audio/midi", "buffer": held.getvalue()}
    with phone.expect_request("**/v1/jobs/*"):
        phone.set_input_files("#song-file", files=[upload])
    with phone.expect_response("**/v1/songs/*/piano"):
        scores[0].continue_()
    expect(phone.locator("#song-note")).to_contain_text("bars")  # the first song's, shown
    assert len(jobs) == 1  # followed once
    phone.unroute("**/v1/jobs/*")
    jobs[0].continue_()
    loaded(phone)
    expect(phone.locator("#song option:checked")).to_have_text("Held · this visit")


def test_a_file_arranged_while_the_page_lost_the_hub_is_followed_again(device, phone):
    """As a described song is: a phone locked while ChatGPT arranges a file loses nothing,
    and a page opened again adds its song, each try made once, with its original."""
    import threading

    from duet.songwriter.midi_io import song_to_midi_bytes
    from duet.studio.api.arranger import Arranger
    from helpers import GOOD, ScriptedComposer
    from test_chatgpt_arranger import OFF_THE_TUNE, WRITTEN

    composer = ScriptedComposer(OFF_THE_TUNE, GOOD)  # the first does not pass the check
    first, writing = threading.Event(), threading.Event()
    write = composer.write

    def slowly(system, messages):
        (writing if composer.calls else first).wait(30)
        return write(system, messages)

    composer.write = slowly
    server = LibraryServer(
        rig=ServerRig(LinkedRig(device.serial_url), "bottles-v1"),
        arranger=Arranger(lambda _effort: composer),
        read_only=True,
    )
    midi = song_to_midi_bytes(WRITTEN)  # GOOD, as written
    upload = {"name": "Held.mid", "mimeType": "audio/midi", "buffer": midi}
    again = "Writing it again"
    note, now = phone.locator("#try-note"), phone.locator("#making-now")
    try:
        phone.goto(server.url)
        expect(phone.locator("#song-note")).to_contain_text("bars")
        phone.set_input_files("#song-file", files=[upload])
        expect(now).to_have_text("Writing the duet")
        first.set()
        expect(now).to_have_text(again)
        phone.wait_for_function("localStorage.getItem('play.adding')?.includes('job')")
        phone.context.set_offline(True)  # the Hub out of reach, as from a locked phone
        phone.wait_for_timeout(2500)
        expect(now).to_have_text(again)
        phone.context.set_offline(False)
        phone.reload()  # the page opened again, the file still being arranged
        expect(now).to_have_text(again)
        expect(phone.locator("#making-name")).to_have_text("Held")
        writing.set()
        loaded(phone)
        expect(note).to_be_empty()  # arranged by ChatGPT, played as written: nothing to say
        expect(phone.locator("#song option:checked")).to_contain_text("kept in this browser")
        assert len(composer.calls) == 2
        assert "Held.mid" in phone.evaluate("localStorage.getItem('play.originals')")
        phone.reload()  # nothing left to follow
        expect(phone.locator("#song-note")).to_contain_text("bars")
        expect(note).to_be_empty()
        expect(phone.locator("#song-file")).to_be_enabled()
    finally:
        first.set()
        writing.set()
        server.stop()


def test_the_bottles_off_fold_their_panel_to_one_line(hub, phone):
    """Off, the xylophone's panel folds to its line, "Bottles · Off", which still opens it;
    on again, it is as the viewer last left it, and drawn as before."""
    phone.goto(hub)
    expect(phone.locator("#song-note")).to_contain_text("bars")
    panel, rig = phone.locator("#rig-stage"), phone.locator("#rig")
    line = phone.get_by_role("button", name="Bottles", exact=True)
    off, on = (phone.locator(f'[data-bottles="{b}"]') for b in ("off", "virtual"))
    expect(phone.locator("#bottles-sum")).to_have_text("On screen")
    off.click()
    expect(rig).to_be_hidden()
    expect(phone.locator("#bottles-sum")).to_have_text("Off")
    assert panel.bounding_box()["height"] < 70  # one line
    line.click()
    expect(rig).to_be_visible()  # opened, for now
    line.click()
    on.click()
    expect(rig).to_be_visible()
    phone.wait_for_function(
        """() => { const c = document.querySelector("#rig"), ctx = c.getContext("2d");
        return c.width && ctx.getImageData(0, 0, c.width, c.height).data.some((byte) => byte); }"""
    )
    line.click()  # folded by the viewer: kept
    off.click()
    on.click()
    expect(phone.locator("#bottles-sum")).to_have_text("On screen")
    expect(rig).to_be_hidden()


def test_try_again_asks_for_the_duet_that_failed(hub, phone):
    """A file added with the bottles off, the Hub gone: Try again makes its duet."""
    held = io.BytesIO()
    timed_midi(*HELD_TUNE).save(file=held)
    phone.goto(hub)
    expect(phone.locator("#song-note")).to_contain_text("bars")
    phone.locator('[data-bottles="off"]').click()
    phone.route("**/v1/songs/try?background=true", lambda route: route.abort())
    upload = {"name": "Held.mid", "mimeType": "audio/midi", "buffer": held.getvalue()}
    phone.set_input_files("#song-file", files=[upload])
    failed(phone, "Held", "The Hub could not be reached.")
    phone.unroute("**/v1/songs/try?background=true")
    phone.get_by_role("button", name="Try again").click()
    loaded(phone)
    expect(phone.locator("#song option:checked")).to_have_text("Held · this visit")
    phone.locator('[data-bottles="virtual"]').click()  # the duet is made: the bottles play it
    expect(phone.locator('[data-bottles="virtual"]')).to_have_attribute("aria-pressed", "true")


RIG_LINKED = "/#link=tcp%3A%2F%2F127.0.0.1%3A9&rig_key=k&profile=bottles-v1"  # in the address


def open_on_a_piano_song(hub, phone, address=""):
    """The page, opened on a file this browser keeps for the piano alone, with no duet."""
    held = io.BytesIO()
    timed_midi(*HELD_TUNE).save(file=held)
    original = {"name": "Held.mid", "midi": base64.b64encode(held.getvalue()).decode()}
    song = {"title": "Held", "made": "h-piano", "fp": "h", "asked": {"split": "tune"}}
    phone.goto(hub + address)
    expect(phone.locator("#song-note")).to_contain_text("bars")  # its own songs kept by now
    phone.evaluate(
        """([songs, originals]) => { localStorage.setItem("play.songs", songs);
        localStorage.setItem("play.originals", originals);
        localStorage.setItem("play.song", '"tried-h-piano"'); }""",
        [json.dumps([song]), json.dumps({"h": original})],
    )
    phone.reload()
    expect(phone.locator("#song option:checked")).to_contain_text("Held")
    expect(chosen(phone, "Bottles")).to_have_attribute("data-bottles", "off")


@pytest.mark.parametrize("reopened", [False, True], ids=["at once", "after a reload"])
def test_the_duet_of_a_piano_song_is_tried_again_with_the_bottles_asked_for(hub, phone, reopened):
    """A file kept for the piano alone (before 2026-12-25), its duet asked for by turning the
    bottles on: once it fails they are off, and Try again has them on again."""
    open_on_a_piano_song(hub, phone)
    lost = "**/v1/jobs/*" if reopened else "**/v1/songs/try?background=true"
    if reopened:
        gone = {"code": "NOT_FOUND", "title": "Not found", "detail": "no such job", "status": 404}
        asks = []  # for the job, the first held: it is still being made as the page is left
        phone.route(lost, lambda r: r.fulfill(status=404, json=gone) if asks else asks.append(r))
        with phone.expect_request(lost):
            phone.locator('[data-bottles="virtual"]').click()
        phone.reload()
        failed(phone, "Held", "The Hub restarted while it was being made. Nothing was lost.")
    else:
        phone.route(lost, lambda route: route.abort())
        phone.locator('[data-bottles="virtual"]').click()
        failed(phone, "Held", "The Hub could not be reached.")
    expect(chosen(phone, "Bottles")).to_have_attribute("data-bottles", "off")
    phone.unroute(lost)
    phone.get_by_role("button", name="Try again").click()
    loaded(phone)
    expect(phone.locator("#song option:checked")).to_have_text("Held · this visit")
    expect(chosen(phone, "Bottles")).to_have_attribute("data-bottles", "virtual")


@pytest.mark.parametrize("asked", ["On screen", "Bottle rig"])
def test_a_duet_followed_after_a_reload_has_the_bottles_asked_for(hub, phone, asked):
    """On a page with a bottle rig too: never the rig where those on screen were asked for."""
    open_on_a_piano_song(hub, phone, RIG_LINKED)
    asks = []  # for the job, the first never answered: the page is left
    phone.route("**/v1/jobs/*", lambda r: r.continue_() if asks else asks.append(r))
    with phone.expect_request("**/v1/jobs/*"):
        choice(phone, "Bottles", asked).click()
    phone.reload()
    loaded(phone)
    expect(phone.locator("#song option:checked")).to_have_text("Held · this visit")
    expect(choice(phone, "Bottles", asked)).to_have_attribute("aria-pressed", "true")
    expect(phone.get_by_role("button", name="Start")).to_be_enabled()


def test_a_piano_song_s_duet_keeps_the_level_chosen(hub, phone):
    """Easy chosen, then the bottles turned on: the duet made is the same song, at Easy."""
    open_on_a_piano_song(hub, phone)
    way(phone, hand="Easy")
    phone.locator('[data-bottles="virtual"]').click()
    loaded(phone)
    expect(phone.locator("#song option:checked")).to_have_text("Held · this visit")
    expect(phone.locator("#start")).to_be_enabled(timeout=30_000)
    expect(chosen(phone, "Bottles")).to_have_attribute("data-bottles", "virtual")
    expect(chosen(phone, "Difficulty")).to_have_attribute("data-hand", "1")


def test_a_song_made_again_takes_the_place_of_the_one_chosen(hub, phone):
    """The menu, the page and Start have one song: the same duet, made again, is chosen and
    shown at once, once in the list."""
    held = io.BytesIO()
    timed_midi(*HELD_TUNE).save(file=held)
    phone.goto(hub)
    expect(phone.locator("#song-note")).to_contain_text("bars")
    chosen = phone.locator("#song option:checked")
    upload = {"name": "Held.mid", "mimeType": "audio/midi", "buffer": held.getvalue()}
    phone.set_input_files("#song-file", files=[upload])
    loaded(phone)
    expect(chosen).to_have_text("Held · this visit")
    expect(phone.locator("#song-note")).to_contain_text("120 bpm")
    with phone.expect_response("**/v1/songs/piano"):  # the new one's, shown
        phone.set_input_files("#song-file", files=[upload])
    loaded(phone)
    expect(chosen).to_have_text("Held · this visit")
    assert phone.locator("#song option", has_text="Held").count() == 1
    expect(phone.locator("#song-note")).to_contain_text("120 bpm")
    expect(phone.locator("#start")).to_be_enabled()
    with phone.expect_request(
        lambda r: r.method == "POST" and '"take_over"' in (r.post_data or "")
    ) as asked:
        phone.locator("#start").click()
    assert asked.value.post_data_json["song"]["meta"]["title"] == "Held"


def test_the_way_the_old_song_was_adapted_does_not_come_back(hub, phone):
    """A view of the duet asked for before it was made again, answered after: not kept."""
    held = io.BytesIO()
    timed_midi(*HELD_TUNE).save(file=held)
    phone.goto(hub)
    expect(phone.locator("#song-note")).to_contain_text("bars")
    upload = {"name": "Held.mid", "mimeType": "audio/midi", "buffer": held.getvalue()}
    phone.set_input_files("#song-file", files=[upload])
    loaded(phone)
    expect(phone.locator("#song-note")).to_contain_text("120 bpm")
    asked = []  # the Hub's views on the piano alone (its making is try?background=true)
    phone.route("**/v1/songs/try", lambda route: asked.append(route))
    with phone.expect_request("**/v1/songs/try"):
        choice(phone, "Bottles", "Off").click()  # of the song about to be made again
    with phone.expect_request("**/v1/songs/try"):
        phone.set_input_files("#song-file", files=[upload])
    expect(phone.locator("#making")).to_be_visible()  # by then both are held
    old, new = asked
    new.continue_()
    loaded(phone)
    expect(phone.locator("#start")).to_be_enabled()
    body = old.fetch().json()
    body["bars"] = 99
    with phone.expect_response("**/v1/songs/try"):
        old.fulfill(json=body)
    choice(phone, "Bottles", "On screen").click()
    phone.unroute("**/v1/songs/try")
    choice(phone, "Bottles", "Off").click()
    expect(phone.locator("#song-note")).to_contain_text("2 bars")


def test_a_file_the_hub_could_not_be_sent_says_so_and_is_tried_again(hub, phone):
    """The window says why no song was made; its X goes back to the song chosen before, and
    Try again makes the same file again. Ready, the song is the one chosen, what to know of
    it said, and Start plays it."""
    held = io.BytesIO()
    timed_midi(*HELD_TUNE).save(file=held)
    phone.goto(hub)
    expect(phone.locator("#song-note")).to_contain_text("bars")
    before = phone.locator("#song option:checked").text_content()
    phone.context.set_offline(True)
    upload = {"name": "My_Song.mid", "mimeType": "audio/midi", "buffer": held.getvalue()}
    phone.set_input_files("#song-file", files=[upload])
    failed(phone, "My_Song", "The Hub could not be reached.")
    leave(phone)
    expect(phone.locator("#song option:checked")).to_have_text(before)
    expect(phone.locator("#start")).to_be_enabled()
    phone.set_input_files("#song-file", files=[upload])
    failed(phone, "My_Song", "The Hub could not be reached.")
    phone.context.set_offline(False)
    phone.get_by_role("button", name="Try again").click()
    window = phone.get_by_role("dialog", name="My_Song")
    expect(window).to_contain_text("Ready to play")
    expect(phone.locator("#making .small")).to_have_text(NOT_BY_CHATGPT)
    expect(phone.locator("#song option:checked")).to_have_text("My_Song · this visit")
    expect(phone.locator("#song-card")).to_have_class(re.compile(r"\bfolded\b"))
    with phone.expect_request(
        lambda r: r.method == "POST" and '"take_over"' in (r.post_data or "")
    ) as asked:
        window.get_by_role("button", name="Start").click()
    assert asked.value.post_data_json["song"]["meta"]["title"] == "My_Song"
    expect(phone.locator("#making")).to_be_hidden()


def test_a_song_being_made_holds_the_page_until_it_is_ready_or_canceled(device, phone):
    """The window over the page: the song, what it is at, how far it should be by now and
    how long it usually takes. Nothing under it can be pressed. Its X, or Escape, asks first:
    Keep loading goes on, Cancel song stops following it, and the page adds nothing of it."""
    import threading

    from duet.songwriter.midi_io import song_to_midi_bytes
    from duet.studio.api.arranger import Arranger
    from helpers import GOOD, ScriptedComposer
    from test_chatgpt_arranger import OFF_THE_TUNE, WRITTEN

    composer, first = ScriptedComposer(OFF_THE_TUNE, GOOD), threading.Event()
    write = composer.write
    composer.write = lambda system, messages: (first.wait(30), write(system, messages))[1]
    server = LibraryServer(
        rig=ServerRig(LinkedRig(device.serial_url), "bottles-v1"),
        arranger=Arranger(lambda _effort: composer),
        read_only=True,
    )
    upload = {"name": "Held.mid", "mimeType": "audio/midi", "buffer": song_to_midi_bytes(WRITTEN)}
    window, now = phone.locator("#making"), phone.locator("#making-now")
    try:
        phone.goto(server.url)
        expect(phone.locator("#song-note")).to_contain_text("bars")
        songs = phone.locator("#song option").count()
        phone.set_input_files("#song-file", files=[upload])
        expect(phone.locator("#making-name")).to_have_text("Held")
        expect(now).to_have_text("Writing the duet")
        expect(phone.locator("#making-usually")).to_have_text("Usually 2–3 min.")
        assert (
            phone.evaluate("""() => {  // what is under the window's place for Start
            const at = document.querySelector("#start").getBoundingClientRect();
            return document.elementFromPoint(at.x + 9, at.y + 9).id; }""")
            == "making"
        )
        phone.locator("#making-close").click()
        expect(window).to_contain_text("Cancel this song?")
        phone.get_by_role("button", name="Keep loading").click()
        expect(now).to_have_text("Writing the duet")
        for said in ("Cancel this song?", "Writing the duet") * 2:
            phone.keyboard.press("Escape")
            expect(window).to_contain_text(said)
        phone.evaluate("""() => {  // asked for longer ago than it usually takes, and followed again
            const asked = JSON.parse(localStorage.getItem("play.adding"));
            asked.since -= 200_000;
            localStorage.setItem("play.adding", JSON.stringify(asked));
        }""")
        phone.reload()
        expect(phone.locator("#making-usually")).to_have_text("Taking longer than usual.")
        phone.keyboard.press("Escape")  # nothing pressed since: the browser closes it unasked
        expect(window).to_contain_text("Cancel this song?")
        phone.get_by_role("button", name="Keep loading").click()
        phone.locator("#making-close").click()
        phone.get_by_role("button", name="Cancel song").click()
        expect(window).to_be_hidden()
        expect(phone.locator("#try-note")).to_have_text("Song canceled.")
        assert phone.evaluate("localStorage.getItem('play.adding')") == "null"
        first.set()
        phone.wait_for_timeout(1500)
        expect(phone.locator("#song option")).to_have_count(songs)
        phone.reload()  # nothing followed again
        expect(phone.locator("#song-note")).to_contain_text("bars")
        expect(window).to_be_hidden()
    finally:
        first.set()
        server.stop()


def test_a_song_made_is_past_canceling_while_it_is_put_on_the_page(hub, phone):
    held = io.BytesIO()
    timed_midi(*HELD_TUNE).save(file=held)
    phone.goto(hub)
    expect(phone.locator("#song-note")).to_contain_text("bars")
    adapting = []  # the song made, asked for as it is played: held back
    phone.route("**/v1/songs/piano", lambda route: adapting.append(route))
    upload = {"name": "Held.mid", "mimeType": "audio/midi", "buffer": held.getvalue()}
    with phone.expect_request("**/v1/songs/piano"):
        phone.set_input_files("#song-file", files=[upload])
    expect(phone.locator("#making-now")).to_have_text("Getting it ready")
    expect(phone.locator("#making-close")).to_be_hidden()
    adapting[0].continue_()
    loaded(phone)


def test_two_songs_left_being_made_are_followed_one_after_the_other(hub, phone):
    """A file and words, each asked for in its own tab, and the page opened again: neither
    is lost. (Both jobs are gone here, so each window says so.)"""
    phone.goto(hub)
    expect(phone.locator("#song-note")).to_contain_text("bars")
    phone.evaluate("""() => {
        const since = Date.now(), from = { made: "h", fp: "h", asked: { split: "chatgpt" } };
        localStorage.setItem("play.composing", JSON.stringify(
            { job: "gone-1", prompt: "a tune", since }));
        localStorage.setItem("play.adding", JSON.stringify(
            { job: "gone-2", kind: "midi", name: "Held.mid", from, since }));
    }""")
    phone.reload()
    gone = "The Hub restarted while it was being made. Nothing was lost."
    failed(phone, "“a tune”", gone)
    phone.locator("#making-close").click()
    failed(phone, "Held", gone)
    leave(phone)


def test_a_file_that_cannot_be_read_says_so(hub, phone):
    phone.goto(hub)
    expect(phone.locator("#song-note")).to_contain_text("bars")
    phone.evaluate("""() => { File.prototype.arrayBuffer = () =>
        Promise.reject(new DOMException("The file could not be read.", "NotReadableError")); }""")
    upload = {"name": "Held.mid", "mimeType": "audio/midi", "buffer": b"x"}
    phone.set_input_files("#song-file", files=[upload])
    for _ in range(2):
        failed(phone, "Held", "The file could not be read.")
        phone.get_by_role("button", name="Try again").click()
    failed(phone, "Held", "The file could not be read.")


def test_a_job_s_stages_are_said_in_words():
    """Every stage a job says it is at (the transcriber's, the arranger's, the composer's)
    has its words in the window."""
    stages = (ROOT / "src/duet/studio/api/play/making.js").read_text(encoding="utf-8")
    table = stages[
        stages.index("const STAGES = {") : stages.index("};", stages.index("const STAGES"))
    ]
    from duet.songwriter.audio.sheetsage import STAGES

    said = {s for s, _ in STAGES.values()} | {"decoding", "loading", "connecting", "arranging"}
    said |= {"drafting", "revising", "checking", "repairing"}
    for stage in said:
        assert re.search(rf"\b{stage}: \"[^\"]+\"", table), stage


def test_without_a_key_describing_a_song_says_what_the_site_needs(hub, phone, monkeypatch):
    monkeypatch.delenv("CHATGPT_Midi_Converter", raising=False)
    phone.goto(hub)
    expect(phone.locator("#song-note")).to_contain_text("bars")
    open_song_card(phone)
    phone.get_by_text("+ Compose a song").click()
    phone.locator("#description").fill("a cheerful pop tune")
    phone.locator("#description").press("Enter")
    failed(
        phone,
        "“a cheerful pop tune”",
        "Composing needs an API key on the site (CHATGPT_Midi_Converter)",
    )
    leave(phone)  # to other words
    expect(phone.locator("#description")).to_have_value("a cheerful pop tune")
    expect(phone.get_by_role("button", name="Compose")).to_be_enabled()


def test_a_file_added_for_the_piano_is_played_with_the_bottles_once_they_are_chosen(hub, phone):
    """A file added with the bottles off, then the bottles on screen chosen: its duet, made
    already, is played with them at once."""
    held = io.BytesIO()
    timed_midi(*HELD_TUNE).save(file=held)
    phone.goto(hub)
    expect(phone.locator("#status")).to_contain_text("bottles-v1")
    way(phone, bottles="Off")
    phone.set_input_files(
        "#song-file",
        files=[{"name": "Held.mid", "mimeType": "audio/midi", "buffer": held.getvalue()}],
    )
    loaded(phone)
    expect(phone.locator("#try-note")).to_contain_text("Piano: the tune alone")
    phone.get_by_role("group", name="Bottles").get_by_role("button", name="On screen").click()
    expect(phone.locator("#try-note")).to_contain_text("Arranged by the rules: ", timeout=60_000)
    expect(chosen(phone, "Bottles")).to_have_attribute("data-bottles", "virtual")
    expect(phone.locator("#start")).to_be_enabled()


def test_an_added_songs_piano_part_is_made_from_its_original(arranging_hub, phone):
    """A file added is made into its duet; played on the piano alone, its piano part is made
    from the file's original, kept in this browser with the song: on a later visit too.
    Forgotten, a song's original goes with it."""
    import httpx

    kept = "Test · kept in this browser"
    phone.goto(arranging_hub)
    expect(phone.locator("#status")).to_contain_text("bottles-v1")
    phone.set_input_files("#song-file", files=[written_midi()])
    loaded(phone)
    expect(phone.locator("#try-note")).to_be_empty()  # as asked: nothing to say
    expect(phone.locator("#song option:checked")).to_have_text(kept)
    way(phone, bottles="Off", hand="Melody")
    piano = "Piano: the tune alone, in the right hand. Made from the original MIDI."
    expect(phone.locator("#try-note")).to_have_text(piano)
    expect(phone.locator("#start")).to_be_enabled()
    open_song_card(phone)
    phone.set_input_files("#song-file", files=[written_midi()])  # the same file, made before
    expect(phone.locator("#song-card")).to_have_class(re.compile(r"\bfolded\b"))
    expect(phone.locator("#try-note")).to_have_text(piano)  # of what is played, not of its duet
    phone.reload()
    expect(phone.locator("#status")).to_contain_text("bottles-v1")
    select_song(phone, label=kept)
    with phone.expect_response("**/v1/songs/try") as made:
        way(phone, bottles="Off", hand="Melody")
    of_file = httpx.post(  # the file as it came, not its duet
        f"{arranging_hub}/v1/songs/try",
        files={"file": ("Test.mid", written_midi()["buffer"], "audio/midi")},
        data={"split": "tune"},
    )
    page_s, file_s = made.value.json(), of_file.json()
    kept_tunes = page_s.pop("melody")  # the duet's too, which the page sent back
    assert file_s.pop("melody").items() <= kept_tunes.items()
    assert page_s == file_s
    expect(phone.locator("#try-note")).to_contain_text("Piano: the tune alone")
    expect(phone.locator("#start")).to_be_enabled()
    way(phone, bottles="On screen")  # its duet, made when it was added
    expect(phone.locator("#try-note")).to_be_empty()  # as asked: nothing to say
    expect(chosen(phone, "Bottles")).to_have_attribute("data-bottles", "virtual")
    expect(phone.locator("#song option:checked")).to_have_text(kept)
    originals = (
        "Object.values(JSON.parse(localStorage.getItem('play.originals'))).map((o) => o.name)"
    )
    assert phone.evaluate(originals) == ["Test.mid"]
    open_song_card(phone)
    phone.get_by_role("button", name="Forget song").click()
    assert phone.evaluate(originals) == []


def test_a_song_without_its_original_is_played_on_the_piano_from_its_notes(hub, phone):
    """A composed duet, or one kept from before originals were (and from before a duet had no
    level: the level it was asked at is ignored): adapted from the song (POST
    /v1/songs/piano)."""
    from duet.music.song import load_song

    view = {"song": load_song(TWO_NOTES).to_dict(), "title": "Old one"}
    report = {"warnings": ["1 later tempo ignored"], "tempo": {"from": 136, "to": 110},
              "opening_of": 65}  # fmt: skip
    slowed = (  # not the note it was kept with
        "Only the opening: 1 of the song's 65 bars. "
        "Adjusted for the rig: slowed from 136 to 110 bpm."
    )
    kept = [{**view, "bars": 1, "difficulty": 1, "report": report,
             "adjusted": "Plays on the rig as written.", "fp": "old", "made": "old-chatgpt-1",
             "asked": {"split": "chatgpt", "difficulty": "1"}}]  # fmt: skip
    phone.goto(hub)
    phone.evaluate("s => localStorage.setItem('play.songs', s)", json.dumps(kept))
    phone.reload()
    expect(phone.locator("#status")).to_contain_text("bottles-v1")
    select_song(phone, label="Old one · kept in this browser")
    expect(phone.locator("#try-note")).to_have_text(slowed)
    expect(phone.locator("#start")).to_be_enabled()  # the duet's, made
    facts = phone.locator("#song-note")
    expect(facts).to_have_attribute("title", "1 later tempo ignored")
    select_song(phone, label="Ode to Joy")
    expect(facts).to_have_attribute("title", "")  # that song's alone
    select_song(phone, label="Old one · kept in this browser")
    expect(facts).to_have_attribute("title", "1 later tempo ignored")
    expect(phone.locator("#start")).to_be_enabled()
    with phone.expect_response("**/v1/songs/piano") as made:
        way(phone, bottles="Off")
    assert list(made.value.json()["song"]["parts"]) == ["pianist"]
    expect(phone.locator("#try-note")).to_have_text("Piano: the tune alone, in the right hand.")
    way(phone, bottles="On screen")
    expect(phone.locator("#try-note")).to_have_text(slowed)


def test_a_song_that_arrives_late_does_not_replace_the_one_chosen_since(hub, phone):
    from duet.music.song import load_song

    mary = f"{load_song(ROOT / 'examples' / 'mary-had-a-little-lamb.json').bar_count} bars"
    phone.goto(hub)
    expect(phone.locator("#status")).to_contain_text("bottles-v1")
    late, chosen = (
        phone.locator("#song option", has_text=title).get_attribute("value")
        for title in ("Ode to Joy", "Mary Had a Little Lamb")
    )
    held = []
    phone.route(f"**/v1/songs/{late}/piano", lambda route: held.append(route))
    select_song(phone, late)
    select_song(phone, chosen)
    expect(phone.locator("#song-note")).to_contain_text(mary)
    with phone.expect_response(f"**/v1/songs/{late}/piano") as arrived:
        held[0].continue_()
    arrived.value.finished()
    phone.wait_for_timeout(200)  # for the page to have done with it
    expect(phone.locator("#song-note")).to_contain_text(mary)  # Mary's, not the Ode's 16


def test_the_piano_versions_a_browser_kept_before_go_and_the_files_added_stay(hub, phone):
    """Until 2026-12-24 a song played on the piano alone was kept as another song: the
    site's songs' go; an added file's, two here, are the file, once."""
    song = {"song": {}, "title": "x", "difficulty": 1, "report": {"warnings": []}}
    kept = [
        {**song, "title": "Ode to Joy", "fp": "o", "made": "o-tune", "site": "1",
         "asked": {"split": "tune"}},
        {**song, "title": "Mine", "fp": "m", "made": "m-tune", "asked": {"split": "tune"}},
        {**song, "title": "Mine", "fp": "m", "made": "m-piano-4",
         "asked": {"split": "piano", "difficulty": "4"}},
    ]  # fmt: skip
    phone.goto(hub)
    # once the page has listed, and kept again, what it found kept
    expect(phone.locator("#song option", has_text="Ode to Joy")).to_have_count(1)
    phone.evaluate(
        """([songs, originals]) => { localStorage.setItem("play.songs", songs);
        localStorage.setItem("play.originals", originals); }""",
        [json.dumps(kept), json.dumps({"m": {"name": "Mine.mid", "midi": ""}})],
    )
    phone.reload()
    expect(phone.locator("#status")).to_contain_text("bottles-v1")
    expect(phone.locator("#song option", has_text="Ode to Joy")).to_have_count(1)  # the site's
    expect(phone.locator("#song option", has_text="kept in this browser")).to_have_text(
        ["Mine · kept in this browser"]
    )


def test_a_midi_file_may_be_made_a_song_for_the_piano_only(hub, phone):
    """The bottles off: the file, made into its duet, opens as its tune alone on the piano
    (Melody, split=tune); a left hand chosen, its chords are played on the piano too, no
    bottles (split=piano). It plays with nothing struck, and its plan file lights the keys
    on either board."""
    held = io.BytesIO()
    timed_midi(*HELD_TUNE).save(file=held)
    phone.goto(hub)
    expect(phone.locator("#status")).to_contain_text("bottles-v1")
    open_song_card(phone)
    phone.get_by_text("+ Load a song").click()
    expect(chosen(phone, "Bottles")).to_have_attribute("data-bottles", "virtual")
    way(phone, bottles="Off")
    phone.set_input_files("#song-file", files=[
        {"name": "Held.mid", "mimeType": "audio/midi", "buffer": held.getvalue()}])  # fmt: skip
    loaded(phone)
    expect(phone.locator("#try-note")).to_have_text(
        "Piano: the tune alone, in the right hand. Made from the original MIDI."
    )
    way(phone, hand="Easy")
    expect(phone.locator("#try-note")).to_have_text(
        "Piano, both hands: the tune in the right hand, its accompaniment in the left. "
        "Made from the original MIDI."
    )
    expect(phone.locator("#song option:checked")).to_have_text("Held · this visit")  # the rules'
    for board in ("rig", "piano"):
        more(phone)
        phone.get_by_label("Plan file for").select_option(board)
        with phone.expect_download() as saved:
            phone.get_by_role("button", name="Save plan file").click()
        lines = saved.value.path().read_text(encoding="utf-8").splitlines()[1:]
        assert lines and {json.loads(line)["type"] for line in lines} == {"led_frame_at"}
    choice(phone, "Piano", "Virtual").click()
    phone.get_by_role("button", name="Start").click()
    expect(phone.locator("#score")).to_have_attribute(
        "aria-label", re.compile(r"^The score: 0 bottle notes, \d+ piano notes"), timeout=60_000
    )
    expect(phone.locator("#play-note")).to_have_text("Done.", timeout=60_000)


def test_the_song_shown_is_saved_as_a_plan_file(hub, phone):
    """The Play page's "Save plan file": the song shown, one tried too, as the plan file `duet
    plan` writes for the rig the page draws (POST /v1/songs/plan)."""
    from duet.music.song import load_song
    from duet.songwriter.midi_io import song_to_midi_bytes

    two_notes = song_to_midi_bytes(load_song(TWO_NOTES))
    phone.goto(hub)
    expect(phone.locator("#status")).to_contain_text("bottles-v1")
    upload = {"name": "Two notes.mid", "mimeType": "audio/midi", "buffer": two_notes}
    phone.set_input_files("#song-file", files=[upload])
    loaded(phone)
    expect(phone.locator("#song option:checked")).to_have_text(TWO_NOTES_TRIED)
    asking = phone.expect_request(lambda r: r.url.endswith("/v1/songs/plan"))
    more(phone)
    with asking as asked, phone.expect_download() as saved:
        phone.get_by_role("button", name="Save plan file").click()
    sent = asked.value.post_data_json
    assert sent["profile"] == "bottles-v1" and sent["song"]["meta"]["title"] == "Two notes"
    assert saved.value.suggested_filename == "Two notes.plan"
    text = saved.value.path().read_text(encoding="utf-8")
    assert json.loads(text.splitlines()[0]) == {"title": "Two notes"}
    assert text == httpx.post(f"{hub}/v1/songs/plan", json=sent).text


def test_a_plan_file_is_for_the_board_chosen_or_the_one_that_opened_the_page(
    hub, phone, piano_device
):
    """ "Save plan file" plans for one board: on the plain page, the one chosen (the bottle
    rig or the piano board, as the firmware builds them); opened from the piano's board,
    that board as it describes itself, with no choice. The board stores what it is given."""

    def saved_plan() -> tuple[dict, str]:
        asking = phone.expect_request(lambda r: r.url.endswith("/v1/songs/plan"))
        more(phone)
        with asking as asked, phone.expect_download() as saved:
            phone.get_by_role("button", name="Save plan file").click()
        return asked.value.post_data_json, saved.value.path().read_text(encoding="utf-8")

    phone.goto(hub)
    more(phone)
    choose = phone.get_by_label("Plan file for")
    expect(choose).to_have_value("rig")
    choose.select_option("piano")
    sent, plan = saved_plan()
    assert sent["board"] == "piano"
    assert piano_device.api("PUT", "/api/setlist/0", plan) == (200, {"ok": True})

    phone.goto(f"{hub}/#lights={piano_device.serial_url}")
    phone.reload()  # the address's fragment alone does not load the page again
    expect_lit(phone, "Piano", "Real")
    expect(phone.get_by_role("button", name="Save plan file")).to_be_visible()
    expect(choose).to_be_hidden()
    sent, plan = saved_plan()
    assert sent["board"] == {
        "channels": {"led_strip": 0, "midi_out": 1, "microphone": 2},
        "strip": {
            "count": 60,
            "strip_key": 36,
            "nudge_mm": 0,
            "leds_per_m": 60,
            "white_key_mm": 23.5,
            "low": 21,
            "high": 108,
        },
        "carriage": None,  # the piano's board has none
    }
    assert piano_device.api("PUT", "/api/setlist/1", plan) == (200, {"ok": True})


def test_the_score_says_how_the_part_was_fitted_onto_a_smaller_piano(hub, phone, piano_device):
    """Opened from a piano board over a 25-key keyboard (C3-C5): the score before Start is
    planned for its keys (POST /v1/live/planned, with the board as it describes itself),
    and one line under it says how Brahms' Lullaby, which goes up to G5, was fitted; a
    song already on the keys has none."""
    piano = {"low": 48, "high": 72, "strip_key": 48}
    assert piano_device.api("POST", "/api/piano", piano)[0] == 200
    phone.goto(f"{hub}/#lights={piano_device.serial_url}")
    phone.reload()  # the address's fragment alone does not load the page again
    expect_lit(phone, "Piano", "Real")
    brahms = phone.locator("#song option", has_text="Brahms' Lullaby").get_attribute("value")
    with phone.expect_request(lambda r: r.url.endswith("/v1/live/planned")) as asked:
        select_song(phone, brahms)
    assert asked.value.post_data_json["board"]["strip"]["high"] == 72
    expect(phone.locator("#score-fit")).to_have_text("Moved down an octave to fit C3–C5.")
    # C4 to G4, on the keys as it is
    fits = phone.locator("#song option", has_text="Rain on the Bottles").get_attribute("value")
    with phone.expect_response(lambda r: r.url.endswith("/v1/live/planned")) as planned:
        select_song(phone, fits)
    planned.value.finished()
    phone.wait_for_timeout(200)  # for the page to have done with it
    expect(phone.locator("#score-fit")).to_be_empty()


def test_a_real_piano_shows_its_board_s_keys_at_every_level(hub, phone, piano_device):
    """Opened from a piano board over a 25-key keyboard (C3-C5): the piano on the page is
    its keys at every difficulty, and the orchestrator fits each level's part onto them
    (POST /v1/live/planned)."""
    assert (
        piano_device.api("POST", "/api/piano", {"low": 48, "high": 72, "strip_key": 48})[0] == 200
    )
    phone.goto(f"{hub}/#lights={piano_device.serial_url}")
    phone.reload()  # the address's fragment alone does not load the page again
    expect_lit(phone, "Piano", "Real")
    select_made(phone, "The Entertainer")
    expect(phone.locator("#piano-part")).to_have_attribute("data-levels", "4")
    planned_ok = lambda r: r.url.endswith("/v1/live/planned") and r.ok  # noqa: E731
    for level in ("Medium", "Easy", "Melody"):
        with phone.expect_response(planned_ok) as planned:  # once the level's part is made
            way(phone, hand=level)
        notes = [n for n in planned.value.json()["notes"] if n["part"] == "pianist"]
        assert notes and all(48 <= n["pitch"] <= 72 for n in notes), level
        expect(phone.locator("#piano")).to_have_attribute("data-keys", "48 72")


def drawn_keys(page) -> int:
    """How many keys the piano on the page draws."""
    low, high = map(int, page.locator("#piano").get_attribute("data-keys").split())
    return high - low + 1


def test_the_site_s_piano_is_chosen_at_a_size_and_the_part_fitted_onto_it(hub, phone):
    """On screen and for the virtual pianist, the piano's size, on a switch over its keys:
    Fit (the keys around the pianist's notes, the part as written, no chip), 25 (C3-C5, the
    part fitted onto them by the orchestrator, POST /v1/live/planned with ``piano``) or 88
    (all of them); the line under the keys names those shown; kept in the browser, and
    shown over Start."""
    phone.goto(hub)
    expect(phone.locator("#status")).to_contain_text("bottles-v1")
    sizes = phone.get_by_role("radiogroup", name="Keys shown")
    expect(sizes.get_by_role("radio")).to_have_text(["Fit", "25", "88"])
    expect(sizes.get_by_role("radio", name="Fit")).to_be_checked()
    brahms = phone.locator("#song option", has_text="Brahms' Lullaby").get_attribute("value")
    with phone.expect_request(lambda r: r.url.endswith("/v1/live/planned")) as asked:
        select_song(phone, brahms)
    assert "piano" not in asked.value.post_data_json  # Fit: as before
    notes = re.search(r"pianist's notes (\S+)", phone.locator("#song-note").text_content())[1]
    expect(phone.locator("#keys-range")).to_have_text(f"Fit: the keys the song uses · {notes}")
    expect(phone.locator("#summary span")).to_have_count(5)
    auto = phone.locator("#piano").get_attribute("data-keys")
    on_25 = lambda r: (  # noqa: E731
        r.url.endswith("/v1/live/planned") and r.ok
        and r.request.post_data_json.get("piano") == "piano-25"
    )  # fmt: skip
    with phone.expect_response(on_25) as planned:
        sizes.get_by_role("radio", name="25 keys").click()
    notes = planned.value.json()["notes"]
    assert all(48 <= n["pitch"] <= 72 for n in notes if n["part"] == "pianist")
    expect(phone.locator("#piano")).to_have_attribute("data-keys", "48 72")
    assert drawn_keys(phone) == 25
    expect(phone.locator("#score-fit")).to_have_text("Moved down an octave to fit C3–C5.")
    expect(phone.locator("#keys-range")).to_have_text("25 keys · C3–C5")
    expect(phone.locator("#summary")).to_contain_text("25 keys")
    sizes.get_by_role("radio", name="88 keys").click()
    expect(phone.locator("#piano")).to_have_attribute("data-keys", "21 108")
    expect(phone.locator("#keys-range")).to_have_text("88 keys · A0–C8")
    assert drawn_keys(phone) == 88
    choice(phone, "Piano", "Virtual").click()  # the virtual pianist's piano too
    expect(sizes).to_be_visible()
    expect(phone.locator("#piano")).to_have_attribute("data-keys", "21 108")
    phone.reload()  # as last chosen
    expect(phone.locator("#song-note")).to_contain_text("bars")
    expect(sizes.get_by_role("radio", name="88 keys")).to_be_checked()
    expect(phone.locator("#piano")).to_have_attribute("data-keys", "21 108")
    expect(phone.locator("#summary")).to_contain_text("88 keys")
    with phone.expect_request(lambda r: r.url.endswith("/v1/live/planned")) as asked:
        sizes.get_by_role("radio", name="Fit").click()
    assert "piano" not in asked.value.post_data_json
    expect(phone.locator("#piano")).to_have_attribute("data-keys", auto)
    expect(phone.locator("#summary span")).to_have_count(5)
    expect(phone.locator("#score-fit")).to_be_empty()


def test_on_a_size_chosen_the_computer_keys_start_in_the_fitted_part_s_octave(hub, phone):
    """Jingle Bells on the 25 keys (C3-C5) is played an octave down, from G4 to G3: the
    computer keys start in the octave of its lowest note as fitted, C3, not in the one of
    G4, as written (C4); at Fit, as written."""
    phone.goto(hub)
    expect(phone.locator("#status")).to_contain_text("bottles-v1")
    select_song(phone, label="Jingle Bells")
    expect(phone.locator("#song-note")).to_contain_text("pianist's notes G4")
    written = phone.locator("#kb-range").text_content()
    on_25 = lambda r: (  # noqa: E731
        r.url.endswith("/v1/live/planned") and r.ok
        and r.request.post_data_json.get("piano") == "piano-25"
    )  # fmt: skip
    with phone.expect_response(on_25) as planned:
        phone.get_by_role("radio", name="25 keys").click()
    lowest = min(n["pitch"] for n in planned.value.json()["notes"] if n["part"] == "pianist")
    assert lowest // 12 * 12 == 48
    expect(phone.locator("#kb-range")).to_have_text("keys C3–C4")
    assert written == "keys C4–C5"
    phone.get_by_role("radio", name="Fit").click()
    expect(phone.locator("#kb-range")).to_have_text(written)


def test_the_piano_s_size_is_a_radio_group_over_its_keys(hub, phone):
    """The switch of the piano's size sits over the drawn keys' right corner (its foot on
    the empty edge above the strip, 10 px), each size tall enough to tap on a phone; the
    arrow keys choose the next and redraw the keys at once; held while a practice plays."""
    phone.goto(hub)
    expect(phone.locator("#song-note")).to_contain_text("bars")
    sizes = phone.get_by_role("radiogroup", name="Keys shown")
    fit = sizes.get_by_role("radio", name="Fit")
    switch, keys = sizes.bounding_box(), phone.locator("#piano").bounding_box()
    assert switch["y"] + switch["height"] <= keys["y"] + 10  # over the keys, the strip clear
    assert abs(switch["x"] + switch["width"] - (keys["x"] + keys["width"])) < 16  # at the right
    assert all(r.bounding_box()["height"] >= 32 for r in sizes.get_by_role("radio").all())
    fit.focus()
    phone.keyboard.press("ArrowRight")
    expect(sizes.get_by_role("radio", name="25 keys")).to_be_checked()
    expect(sizes.get_by_role("radio", name="25 keys")).to_be_focused()
    assert drawn_keys(phone) == 25
    phone.keyboard.press("ArrowLeft")
    expect(fit).to_be_checked()
    fastest(phone)
    phone.get_by_role("button", name="Start").click()
    expect(fit).to_be_disabled()


def test_the_virtual_pianist_plays_a_song_on_the_25_keys(hub, phone):
    """A practice on the site's 25 keys plays the part fitted onto them (POST /v1/live
    with ``piano``), to the end, every note heard."""
    song = as_played("rain-on-the-bottles")
    piano_notes = sum(e["part"] == "pianist" for e in song["events"])
    phone.goto(hub)
    expect(phone.locator("#status")).to_contain_text("bottles-v1")
    select_song(phone, label=song["meta"]["title"])
    choice(phone, "Piano", "Virtual").click()
    phone.get_by_role("radio", name="25 keys").click()
    fastest(phone)
    started = lambda r: r.url.endswith("/v1/live") and r.request.method == "POST"  # noqa: E731
    with phone.expect_response(started) as answer:
        phone.get_by_role("button", name="Start").click()
    assert answer.value.request.post_data_json["piano"] == "piano-25"
    expect(phone.locator("#play-note")).to_have_text("Done.", timeout=60_000)
    expect(phone.locator("#score-legend [data-grade=hit] b")).to_have_text(str(piano_notes))


def test_a_real_piano_has_no_choice_of_size(hub, phone, piano_device):
    """Opened from a piano board: at the real piano, its own keys, no size offered and no
    line of the keys shown; on screen, the switch and the line."""
    phone.goto(f"{hub}/#lights={piano_device.serial_url}")
    phone.reload()  # the address's fragment alone does not load the page again
    expect_lit(phone, "Piano", "Real")
    expect(choice(phone, "Piano", "Real")).to_have_attribute("aria-pressed", "true")
    expect(phone.get_by_role("radiogroup", name="Keys shown")).to_be_hidden()
    expect(phone.locator("#keys-range")).to_be_hidden()
    choice(phone, "Piano", "On screen").click()
    expect(phone.get_by_role("radiogroup", name="Keys shown")).to_be_visible()
    expect(phone.locator("#keys-range")).to_be_visible()
    choice(phone, "Piano", "Real").click()
    expect(phone.get_by_role("radiogroup", name="Keys shown")).to_be_hidden()
    expect(phone.locator("#keys-range")).to_be_hidden()


def test_a_recording_is_transcribed_tried_and_never_stored(device, phone):
    """A recording loaded on the page is transcribed by
    the server's transcription service (here with a fake SheetSage2 that waits to be
    let go), arranged and tried for the rig, saying how far it has got; kept by this
    browser alone, as a MIDI file is."""
    import threading

    import httpx

    from duet.songwriter.audio.sheetsage import SheetSage2
    from duet.studio.api.transcriber import RemoteTranscriber, create_service
    from helpers import FakeSheetSage2, Served, wav

    go_on = threading.Event()

    class Held(FakeSheetSage2):
        def transcribe(self, audio, sampling_rate, progress):
            progress({"stage": "encoding", "window": 1, "windows": 1})
            go_on.wait(30)
            return super().transcribe(audio, sampling_rate, progress)

    tune = [(p, 0.5 + i * 0.5, 0.45) for i, p in enumerate([60, 64, 67, 72, 67, 64, 60])]
    transcriber = Served(create_service(SheetSage2(loader=lambda: Held(tune, key="C:major"))))
    hub = LibraryServer(
        rig=ServerRig(LinkedRig(device.serial_url), "bottles-v1"),
        read_only=True,
        transcriber=RemoteTranscriber(transcriber.url),
    )
    try:
        stored = httpx.get(f"{hub.url}/v1/songs?limit=100").json()
        phone.goto(hub.url)
        expect(phone.locator("#status")).to_contain_text("bottles-v1")
        open_song_card(phone)
        phone.get_by_text("+ Load a song").click()
        expect(phone.get_by_label("Choose a file")).to_be_enabled()
        expect(phone.get_by_role("link", name="SheetSage2")).to_have_attribute(
            "href", "https://huggingface.co/m-a-p/SheetSage2"
        )
        expect(phone.locator("footer")).to_contain_text("CC BY-NC 4.0")
        recording = wav(tune, "Morning song.wav")["file"]
        upload = {"name": recording[0], "mimeType": recording[2], "buffer": recording[1]}
        phone.set_input_files("#song-file", files=[upload])
        expect(phone.locator("#making-name")).to_have_text("Morning song")
        now = phone.locator("#making-now")  # sent, connected and read first: slow on a busy machine
        expect(now).to_have_text("Listening", timeout=20_000)  # SheetSage2 hears it
        expect(phone.locator("#making-usually")).to_have_text("Usually 3–4 min.")
        go_on.set()
        loaded(phone)
        expect(phone.locator("#song option:checked")).to_have_text("Morning song · this visit")
        expect(phone.locator("#try-note")).to_have_text(
            re.compile(
                r"^Arranged by the rules: ChatGPT is not set up here.*\. "
                + re.escape(NOT_BY_CHATGPT)
                + "$"
            )
        )
        expect(phone.locator("#song-note")).to_contain_text("120 bpm")
        expect(phone.locator("#song-file")).to_be_enabled()
        # another way, from what was heard: not transcribed again
        with phone.expect_response("**/v1/songs/try") as made:
            way(phone, bottles="Off")
        song = made.value.json()["song"]
        assert song["meta"]["title"] == "Morning song"
        assert [e["pitch"] for e in song["events"]] == ["C4", "E4", "G4", "C5", "G4", "E4", "C4"]
        expect(phone.locator("#song option:checked")).to_contain_text("Morning song · ")

        junk = {"name": "noise.mp3", "mimeType": "audio/mpeg", "buffer": b"not audio"}
        phone.set_input_files("#song-file", files=[junk])
        expect(phone.locator("#making-name")).to_have_text("noise")
        expect(phone.locator("#making .made-why")).to_contain_text("cannot decode")
        leave(phone)
        assert httpx.get(f"{hub.url}/v1/songs?limit=100").json() == stored
        # added again: the rules' duet was not ChatGPT's, so it is made again, for this visit
        phone.set_input_files("#song-file", files=[upload])
        loaded(phone)
        expect(phone.locator("#song option:checked")).to_have_text("Morning song · this visit")
        expect(phone.locator("#song-note")).to_contain_text("120 bpm")
    finally:
        go_on.set()
        hub.stop()
        transcriber.stop()


def test_without_a_rig_the_page_says_so(browser):
    server = LibraryServer()
    try:
        opened = browser.new_page()
        opened.goto(server.url)
        expect(opened.locator("#status")).to_contain_text("No rig")
        expect(opened.get_by_role("button", name="Start")).to_be_disabled()
        opened.close()
    finally:
        server.stop()


def test_one_command_starts_the_hub_with_its_rigs(tmp_path):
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
        assert server.wait(timeout=30) == 0  # asked to stop: a clean stop


def test_if_the_hub_stops_by_itself_so_does_the_script_and_it_says_so(tmp_path):
    """So that whatever runs it (a restart policy) starts it again."""
    import signal
    import subprocess
    import sys

    import httpx

    from helpers import free_port

    port = free_port()
    server = subprocess.Popen(
        [sys.executable, str(ROOT / "tools" / "serve_with_rig.py"), "--port", str(port)],
        cwd=tmp_path,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:

        def rig_link() -> str | None:
            try:
                return httpx.get(f"http://127.0.0.1:{port}/v1/live/rig").json()["link"]
            except httpx.ConnectError:
                return None

        assert eventually(rig_link, 120, every_s=0.5)
        children = subprocess.run(["pgrep", "-P", str(server.pid), "-f", "uvicorn"],
                                  capture_output=True, text=True).stdout.split()  # fmt: skip
        (running,) = children  # the Hub
        os.kill(int(running), signal.SIGKILL)
        assert server.wait(timeout=30) == 1
        assert "the Hub stopped by itself" in server.stdout.read()
    finally:
        server.kill()


def test_when_nobody_uses_it_the_server_stops_well(tmp_path):
    """DUET_IDLE_STOP_S, as on Fly.io: a clean end (0), so that the host does not
    restart it but starts it on the next visit."""
    import subprocess
    import sys

    from helpers import free_port

    port = free_port()
    server = subprocess.Popen(
        [sys.executable, str(ROOT / "tools" / "serve_with_rig.py"), "--port", str(port)],
        cwd=tmp_path,
        env={**os.environ, "DUET_IDLE_STOP_S": "2"},
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        assert server.wait(timeout=150) == 0
        assert "nobody uses it" in server.stdout.read()
        orphans = subprocess.run(["pgrep", "-P", str(server.pid)], capture_output=True)
        assert orphans.stdout == b""
    finally:
        server.kill()


def test_the_piano_s_recordings_are_served_and_credited():
    from fastapi.testclient import TestClient

    from duet.studio.api.app import create_app
    from duet.studio.api.codecs import new_store

    client = TestClient(create_app(store=new_store(), live_inputs={}))
    c4 = client.get("/piano/C4.mp3")
    assert c4.status_code == 200 and c4.headers["content-type"] == "audio/mpeg"
    assert c4.content[:3] == b"ID3"  # an MP3
    assert client.get("/piano/B4.mp3").status_code == 404  # recorded every 3 semitones
    assert client.get("/piano/..%2Fplay.mp3").status_code == 404
    assert "Salamander Grand Piano by Alexander Holm (CC BY 3.0)" in client.get("/").text


def test_a_watcher_taps_once_to_hear_the_rig(hub, phone):
    """A browser plays nothing until a tap: watching a practice, the page offers one."""
    song = httpx.get(f"{hub}/v1/songs").json()[0]["id"]
    phone.goto(f"{hub}/?watch=nothing&song={song}")
    hear = phone.get_by_role("button", name="Tap to hear")
    hear.click()
    expect(hear).to_be_hidden()
    assert phone.evaluate("sound.ctx !== null")
    phone.goto(hub)
    expect(phone.get_by_role("button", name="Tap to hear")).to_be_hidden()


def test_the_tap_to_hear_is_offered_once_it_is_heard(hub, phone):
    """While the page still asks for its rig, a tap would do nothing: no button yet."""
    song = httpx.get(f"{hub}/v1/songs").json()[0]["id"]
    asked = []
    phone.route("**/v1/live/rig*", lambda route: asked.append(route))  # held, unanswered
    phone.goto(f"{hub}/?watch=nothing&song={song}")
    phone.wait_for_function("document.documentElement.classList.contains('watching')")
    hear = phone.get_by_role("button", name="Tap to hear")
    expect(hear).to_be_hidden()
    asked[0].continue_()
    expect(hear).to_be_visible()


def asked_to_practise(page, start) -> dict:
    """What the page asks the server to practise (POST /v1/live), answered as busy. The
    answer is awaited before the stand-in goes: taken away once the request is seen, it
    could go before it answered, and the request reach the server."""
    page.route("**/v1/live", lambda r: r.fulfill(
        status=409, json={"code": "PRACTICE_BUSY", "detail": "a test"}))  # fmt: skip
    with page.expect_response("**/v1/live") as answered:
        start()
    page.unroute("**/v1/live")
    return answered.value.request.post_data_json


def choice(page, instrument: str, which: str):
    """One of the buttons saying who plays the piano or the bottles."""
    return page.get_by_role("group", name=instrument).get_by_role("button", name=which)


def expect_lit(page, instrument: str, which: str, light: str = "on"):
    """The light on that button: whether its board answers."""
    word = choice(page, instrument, which).locator(".word")
    expect(word).to_have_attribute("data-light", light)


def test_without_a_board_a_person_plays_on_screen_with_the_bottles_on_screen(hub, phone):
    """The virtual pianist plays the piano part on the server, in the mode chosen, heard
    and graded as a person would be. Over Start, chips say what is chosen: the song, the
    level, the mode, the tempo as a share of the song's and the bottles."""
    phone.goto(hub)
    expect(choice(phone, "Bottles", "On screen")).to_have_attribute("aria-pressed", "true")
    expect(choice(phone, "Bottles", "Bottle rig")).to_be_disabled()
    expect(phone.locator("#bottles-status")).to_be_empty()  # no help under the choices
    expect(choice(phone, "Piano", "Real")).to_be_disabled()
    expect(choice(phone, "Piano", "On screen")).to_have_attribute("aria-pressed", "true")
    expect(phone.locator("#piano-status")).to_be_empty()
    summary = phone.locator("#summary span")
    chips = ["Brahms' Lullaby", "Melody", "Wait", "100%", "bottles on screen"]
    expect(summary).to_have_text(chips)
    choice(phone, "Piano", "Virtual").click()
    expect(choice(phone, "Piano", "On screen")).to_have_attribute("aria-pressed", "false")
    expect(phone.get_by_role("group", name="Mode")).to_be_visible()
    way(phone, hand="Easy")  # the one level the Lullaby's duet has
    choice(phone, "Mode", "Follow").click()
    phone.get_by_label("Tempo").fill("50")
    chips = ["Brahms' Lullaby", "Easy", "Follow", "50%", "bottles on screen"]
    expect(summary).to_have_text(chips)
    choice(phone, "Mode", "Wait").click()
    start = phone.get_by_role("button", name="Start").click
    expect(phone.get_by_role("button", name="Start")).to_be_enabled()
    sent = asked_to_practise(phone, start)
    assert (sent["mode"], sent["input"]) == ("wait", "Virtual pianist")
    colour = "(t) => getComputedStyle(document.documentElement).getPropertyValue(t)"
    assert phone.evaluate(f"({colour})('--played')") != phone.evaluate(f"({colour})('--hit')")


@pytest.mark.timing
def test_the_page_plays_each_of_the_virtual_pianist_s_notes_once_on_time_and_as_long(hub, phone):
    """Its piano's keys, as pressed and lifted in Play along: the
    Lullaby's first bars, which have short and long notes. Every song is played, without
    the page, in test_songs_played.py."""
    phone.goto(hub)
    expect(phone.locator("#status")).to_contain_text("bottles-v1")
    lullaby = phone.locator("#song option", has_text="Brahms' Lullaby").get_attribute("value")
    select_song(phone, lullaby)
    way(phone, bottles="Off")
    choice(phone, "Piano", "Virtual").click()
    phone.get_by_role("group", name="Mode").get_by_role("button", name="Play along").click()
    phone.evaluate("""() => {
      window.keys = [];
      const press = piano.press.bind(piano);
      piano.press = (pitch, vel) => {
        const key = { pitch, from: performance.now(), held: null }, release = press(pitch, vel);
        keys.push(key);
        return () => { key.held = performance.now() - key.from; release(); };
      };
    }""")
    phone.get_by_role("button", name="Start").click()
    phone.wait_for_function(
        "keys.length > 10 && keys.slice(0, 10).every((k) => k.held)", timeout=30_000
    )
    keys = phone.evaluate("keys.slice(0, 10)")
    midi = ROOT / "examples" / "originals" / "brahms-lullaby.mid"
    song, _ = piano_midi_file(midi.read_bytes(), split="tune")
    written = timed_events(song)[:10]
    assert [k["pitch"] for k in keys] == [t.event.pitch for t in written]
    due = [(t.start_s - written[0].start_s) * 1000 for t in written]
    assert [k["from"] - keys[0]["from"] for k in keys] == pytest.approx(due, abs=100)
    long = [(t.end_s - t.start_s) * 1000 for t in written]
    assert [k["held"] for k in keys] == pytest.approx(long, abs=100)


def test_stop_lifts_the_virtual_pianist_s_keys(hub, phone):
    phone.goto(hub)
    expect(phone.locator("#status")).to_contain_text("bottles-v1")
    lullaby = phone.locator("#song option", has_text="Brahms' Lullaby").get_attribute("value")
    select_song(phone, lullaby)
    way(phone, bottles="Off")
    phone.locator("#tempo").fill("30")  # its third note is held for 3.75 s
    choice(phone, "Piano", "Virtual").click()
    phone.evaluate("""() => {
      window.pressed = 0;
      window.down = new Set();
      piano.press = () => {
        const key = ++pressed;
        down.add(key);
        return () => down.delete(key);
      };
    }""")
    phone.get_by_role("button", name="Start").click()
    phone.wait_for_function("pressed === 3", timeout=20_000)
    phone.get_by_role("button", name="Stop").click()
    phone.wait_for_function("down.size === 0", timeout=2_000)


def test_the_piano_s_board_lights_the_keys_while_a_person_plays_them(hub, phone):
    phone.goto(f"{hub}/#lights=tcp%3A%2F%2F127.0.0.1%3A9&lights_key=k")
    expect(phone.locator("#status")).to_contain_text("with tcp://127.0.0.1:9")
    start = phone.get_by_role("button", name="Start").click
    expect(phone.get_by_role("button", name="Start")).to_be_enabled()
    sent = asked_to_practise(phone, start)
    assert (sent["mode"], sent["lights"], sent["lights_key"]) == ("play", "tcp://127.0.0.1:9", "k")
    expect(phone.locator("#piano-status")).to_contain_text("Piano rig: not found")
    expect(choice(phone, "Mode", "Wait")).to_be_disabled()  # no microphone
    choice(phone, "Piano", "Virtual").click()  # the piano part plays itself
    sent = asked_to_practise(phone, start)
    assert (sent["mode"], sent["input"]) == ("play", "Virtual pianist") and "lights" not in sent


def test_the_robot_may_give_way_to_the_bottles_on_screen(hub, phone):
    phone.goto(hub + RIG_LINKED)
    expect(phone.locator("#status")).to_contain_text("with tcp://127.0.0.1:9")
    expect(choice(phone, "Bottles", "Bottle rig")).to_have_attribute("aria-pressed", "true")
    start = phone.get_by_role("button", name="Start").click
    expect(phone.get_by_role("button", name="Start")).to_be_enabled()
    assert asked_to_practise(phone, start)["link"] == "tcp://127.0.0.1:9"
    choice(phone, "Bottles", "On screen").click()
    expect(choice(phone, "Bottles", "On screen")).to_have_attribute("aria-pressed", "true")
    expect(phone.locator("#bottles-status")).to_be_empty()
    expect(phone.locator("#status")).not_to_contain_text("with")
    assert "link" not in asked_to_practise(phone, start)


def test_the_bottles_off_play_the_piano_alone(hub, phone):
    """Off: no bottles, on no rig; the song chosen is played on the piano, the tune alone
    (Melody, at first), and the bottle rig chosen again plays the duet."""
    phone.goto(hub + RIG_LINKED)
    expect(phone.locator("#status")).to_contain_text("with tcp://127.0.0.1:9")
    expect(phone.locator("#song-note")).to_contain_text("bars")
    start = phone.get_by_role("button", name="Start").click
    duet = asked_to_practise(phone, start)
    way(phone, bottles="Off")
    expect(phone.locator("#bottles-status")).to_be_empty()
    expect(phone.locator("#summary span").last).to_have_text("piano solo")
    expect(phone.locator("#status")).not_to_contain_text("with")
    expect(chosen(phone, "Difficulty")).to_have_attribute("data-hand", "none")
    expect(phone.locator("#start")).to_be_enabled()
    alone = asked_to_practise(phone, start)
    assert "link" not in alone
    assert list(alone["song"]["parts"]) == ["pianist"]
    assert alone["song"]["parts"]["pianist"]["hand"] == "right"
    expect(phone.locator("#way")).to_contain_text("off: the piano plays alone")
    way(phone, bottles="Bottle rig")
    expect(phone.locator("#status")).to_contain_text("with tcp://127.0.0.1:9")
    again = asked_to_practise(phone, start)
    assert again["link"] == "tcp://127.0.0.1:9" and again["song"] == duet["song"]


def test_the_choice_made_is_filled_apart_from_the_others(hub, phone):
    phone.goto(hub)
    background = "(b) => getComputedStyle(b).backgroundColor"
    chosen = choice(phone, "Piano", "On screen")
    expect(chosen).to_have_attribute("aria-pressed", "true")
    other = choice(phone, "Piano", "Virtual")
    assert chosen.evaluate(background) != other.evaluate(background)
    other.click()
    expect(other).to_have_attribute("aria-pressed", "true")
    assert other.evaluate(background) != chosen.evaluate(background)
    start = phone.get_by_role("button", name="Start")
    assert other.evaluate(background) != start.evaluate(background)  # a choice, not an action


def test_a_choice_without_its_board_is_off_and_says_why(hub, phone):
    """On the button itself, in a tag (data-why, its line's place), and all of it in its
    title."""
    phone.goto(hub)
    for instrument, which in (("Piano", "Real"), ("Bottles", "Bottle rig")):
        off = choice(phone, instrument, which)
        expect(off).to_be_disabled()
        expect(off).to_have_attribute("data-why", "not linked")
        expect(off).to_have_attribute("title", re.compile("No .+ linked"))
        tag = off.evaluate("(b) => getComputedStyle(b, '::before').content")
        assert tag == '"not linked"'
    on = choice(phone, "Piano", "Virtual")
    expect(on).not_to_have_attribute("title", re.compile("."))
    expect(on).not_to_have_attribute("data-why", re.compile(""))


def test_a_practice_holds_every_choice_with_no_tag(hub, phone):
    phone.goto(hub)
    expect(phone.locator("#song-note")).to_contain_text("bars")
    open_levels(phone)
    phone.evaluate("playing(true)")
    held = choice(phone, "Difficulty", "Melody")
    expect(held).to_be_disabled()
    expect(held).not_to_have_attribute("data-why", re.compile(""))
    expect(held).to_have_attribute("title", re.compile("held while the practice plays"))


def test_a_mode_unheard_is_off_until_the_pianist_is_heard(hub, phone):
    """A real piano lit by its board, with no microphone, is not heard: only Play along."""
    phone.goto(f"{hub}/#lights=tcp%3A%2F%2F127.0.0.1%3A9&lights_key=k")
    wait = choice(phone, "Mode", "Wait")
    expect(wait).to_be_disabled()
    expect(wait).to_have_attribute("data-why", "not heard")
    expect(wait).to_have_attribute("title", re.compile("microphone"))
    choice(phone, "Piano", "On screen").click()
    expect(wait).to_be_enabled()


def test_the_bottles_colour_is_none_of_the_grades(hub, phone):
    phone.goto(hub)
    token = "(t) => getComputedStyle(document.documentElement).getPropertyValue(t).trim()"
    bottles = phone.evaluate(f"({token})('--bot')")
    for grade in ("--hit", "--near", "--miss", "--come"):
        assert phone.evaluate(f"({token})('{grade}')") != bottles, grade


# A MIDI keyboard plugged into the computer, as Web MIDI gives it: one input, its
# messages sent by the test (midi(status, pitch, velocity)), unplugged by unplug().
MIDI_KEYBOARD = """
const akai = { id: "akai-1", name: "Akai MPK Mini (MIDI)", state: "connected" };
const access = { inputs: new Map([[akai.id, akai]]) };
navigator.requestMIDIAccess = () => Promise.resolve(access);
window.midi = (...data) => akai.onmidimessage({ data: new Uint8Array(data) });
window.unplug = () => {
  akai.state = "disconnected";
  access.inputs.delete(akai.id);
  access.onstatechange({ port: akai });
};
"""
NOTE_ON, NOTE_OFF = 0x90, 0x80


def test_a_microphone_hears_the_way_saved_on_the_microphone_page(hub, phone):
    """A real piano heard by a microphone: its notes are heard the site's own way, or as
    saved on the Microphone page, and the page says which. Not for a pianist on screen."""
    board = "#lights=tcp%3A%2F%2F127.0.0.1%3A9&lights_key=k&mic=1"
    detection, start = phone.locator("#detection"), phone.get_by_role("button", name="Start")
    phone.goto(f"{hub}/{board}")
    expect(detection).to_have_text("Pitch detection: On the rig")
    expect(start).to_be_enabled()
    assert asked_to_practise(phone, start.click)["hearing"] == "rig"
    phone.goto(f"{hub}/v1/mic{board}")
    phone.get_by_label("Basic Pitch").check()
    phone.get_by_role("button", name="Save for the Play page").click()
    phone.goto(f"{hub}/{board}")
    expect(detection).to_have_text("Pitch detection: Basic Pitch")
    expect(start).to_be_enabled()
    assert asked_to_practise(phone, start.click)["hearing"] == "basic-pitch"
    expect(phone.locator("#play-note")).to_have_text("Rig busy: a test")
    choice(phone, "Piano", "On screen").click()
    assert "hearing" not in asked_to_practise(phone, start.click)


def test_a_midi_keyboard_is_offered_beside_the_board_s_microphone(hub, phone):
    """At the real piano, a MIDI keyboard plugged into the computer may hear the pianist,
    named as it names itself; heard by the site as the page's keys. Unplugged, the
    microphone hears them again."""
    phone.add_init_script(MIDI_KEYBOARD)
    phone.goto(f"{hub}/#lights=tcp%3A%2F%2F127.0.0.1%3A9&lights_key=k&mic=1")
    ears = phone.get_by_role("group", name="Heard by")
    midi = ears.get_by_role("button", name="Akai MPK Mini (MIDI)")
    microphone = ears.get_by_role("button", name="Microphone")
    expect(microphone).to_have_attribute("aria-pressed", "true")
    expect(midi).to_have_attribute("aria-pressed", "false")
    start = phone.get_by_role("button", name="Start").click
    expect(phone.get_by_role("button", name="Start")).to_be_enabled()
    assert asked_to_practise(phone, start)["input"] == "Rig microphone"
    expect(phone.locator("#play-note")).to_have_text("Rig busy: a test")  # answered
    midi.click()
    expect(midi).to_have_attribute("aria-pressed", "true")
    expect(phone.locator("#heard-by")).to_have_text(
        "Heard by Akai MPK Mini (MIDI), through this browser."
    )
    expect(phone.locator("#detection")).to_have_text(
        "Pitch detection: not needed, the Hub is told each key"
    )
    sent = asked_to_practise(phone, start)
    assert (sent["input"], sent["lights"]) == ("Browser", "tcp://127.0.0.1:9")
    choice(phone, "Piano", "On screen").click()
    expect(ears).to_be_hidden()  # the screen's keys are heard as they are
    choice(phone, "Piano", "Real").click()
    expect(ears).to_be_visible()
    phone.evaluate("unplug()")
    expect(ears).to_be_hidden()  # no keyboard: nothing to choose
    expect(phone.locator("#heard-by")).to_have_text("Heard by the piano rig’s microphone.")
    assert asked_to_practise(phone, start)["input"] == "Rig microphone"


def test_without_web_midi_nothing_new_is_offered(hub, phone):
    phone.add_init_script("delete Navigator.prototype.requestMIDIAccess;")
    phone.goto(f"{hub}/#lights=tcp%3A%2F%2F127.0.0.1%3A9&lights_key=k&mic=1")
    expect(phone.locator("#heard-by")).to_contain_text("microphone")
    expect(phone.get_by_role("group", name="Heard by")).to_be_hidden()


def test_a_midi_note_on_at_velocity_0_is_a_release(hub, phone):
    phone.add_init_script(MIDI_KEYBOARD)
    phone.goto(f"{hub}/#lights=tcp%3A%2F%2F127.0.0.1%3A9&lights_key=k")
    expect(phone.locator("#status")).to_contain_text("bottles-v1")
    expect(phone.locator("#heard-by")).to_contain_text("Akai")  # no microphone: the keyboard
    keys = phone.locator("#piano")
    phone.evaluate(f"midi({NOTE_ON}, 60, 100); midi({NOTE_ON}, 64, 90)")
    expect(keys).to_have_attribute("data-down", "60 64")  # drawn pressed
    phone.evaluate(f"midi({NOTE_ON}, 60, 0)")
    expect(keys).to_have_attribute("data-down", "64")
    phone.evaluate(f"midi({NOTE_OFF}, 64, 0)")
    expect(keys).to_have_attribute("data-down", "")


@pytest.mark.timeout(120)
def test_a_midi_keyboard_is_heard_while_the_piano_s_board_lights_the_keys(hub, phone, piano_device):
    """The piano's own board lights the keys (no microphone): the keyboard's note, sent
    over MIDI as the rig waits for it, is graded; the lights went to that board."""
    two_notes = json.loads(TWO_NOTES.read_text())
    song = httpx.post(f"{hub}/v1/songs", json=two_notes).json()
    frames = []
    phone.on("websocket", lambda ws: ws.on("framereceived", lambda f: frames.append(f)))
    phone.add_init_script(MIDI_KEYBOARD)
    phone.goto(f"{hub}/#lights={piano_device.serial_url}")
    expect_lit(phone, "Piano", "Real")
    select_song(phone, song["id"])
    choice(phone, "Mode", "Wait").click()
    phone.get_by_role("button", name="Start").click()
    expect(phone.locator("#piano")).to_have_attribute("data-awaits", "60", timeout=60_000)
    phone.evaluate(f"midi({NOTE_ON}, 60, 100); midi({NOTE_OFF}, 60, 0)")
    expect(phone.locator("#result-card")).to_be_visible(timeout=30_000)
    expect(phone.locator("#score-legend [data-grade=come] b")).to_have_text("0")  # graded
    assert phone.locator("#score-legend [data-grade=missed] b").inner_text() == "0"
    sent = [json.loads(f)["sent"]["message"]["type"] for f in frames if '"sent"' in f]
    assert "light_at" in sent


def test_a_watcher_is_shown_the_song_as_it_is_stored(hub, phone):
    """The practice watched plays the site's song as written, so that is what is shown:
    the song is read, and not adapted for the piano."""
    song = httpx.get(f"{hub}/v1/songs").json()[0]["id"]
    adapted = []
    phone.on("request", lambda r: r.method == "POST" and adapted.append(r.url))
    with phone.expect_response(f"**/v1/songs/{song}") as read:
        phone.goto(f"{hub}/?watch=nothing&song={song}")
    assert read.value.request.method == "GET"
    expect(phone.locator("#song-note")).to_contain_text("bars")
    assert not [url for url in adapted if "/piano" in url]


def test_a_watcher_sees_the_rig_on_its_stage_though_the_panel_was_folded(hub, phone):
    """The bottles' panel folded on the Play page stays so there; a practice watched shows
    the rig as ever, on the stage's own ground."""
    song = httpx.get(f"{hub}/v1/songs").json()[0]["id"]
    ground = "(stage) => getComputedStyle(stage).background + getComputedStyle(stage).borderRadius"
    seen = []
    for folded in (False, True):
        phone.goto(hub)
        expect(phone.locator("#bottles-sum")).to_have_text("On screen")
        if folded:
            phone.get_by_role("button", name="Bottles", exact=True).click()
            expect(phone.locator("#rig")).to_be_hidden()
        phone.goto(f"{hub}/?watch=nothing&song={song}")
        expect(phone.locator("#song-note")).to_contain_text("bars")
        expect(phone.locator("#rig")).to_be_visible()
        seen.append(phone.locator("#rig-stage").evaluate(ground))
    assert seen[0] == seen[1]


def test_a_watcher_s_piano_is_drawn_at_fit_whatever_size_it_keeps(hub, phone):
    """The practice watched plays the song as written, and the watcher has no switch of
    size: the keys are those around the pianist's notes, as at Fit, not the size kept."""
    song = httpx.get(f"{hub}/v1/songs").json()[0]["id"]
    watched = f"{hub}/?watch=nothing&song={song}"
    phone.goto(watched)
    expect(phone.locator("#song-note")).to_contain_text("bars")
    fit = phone.locator("#piano").get_attribute("data-keys")
    phone.evaluate("kept.set('play.piano-size', 'piano-25')")
    phone.goto(watched)
    expect(phone.locator("#song-note")).to_contain_text("bars")
    expect(phone.locator("#piano")).to_have_attribute("data-keys", fit)
    assert fit != "48 72"


def test_a_rig_that_cannot_be_had_leaves_the_hand_as_chosen_meanwhile(hub, phone):
    """The site's own rig is asked for and refused: the bottles are as they were, but the
    level chosen while it was asked for stays."""
    phone.goto(hub + RIG_LINKED)
    expect(phone.locator("#start")).to_be_enabled()
    held = []
    phone.route("**/v1/live/rig*", lambda route: held.append(route))
    with phone.expect_request("**/v1/live/rig*"):
        choice(phone, "Bottles", "On screen").click()
    open_levels(phone)
    choice(phone, "Difficulty", "Easy").click()
    for route in held:
        route.fulfill(status=503, json={"code": "RIG_UNREACHABLE", "detail": "a test"})
    expect(chosen(phone, "Bottles")).to_have_attribute("data-bottles", "robot")
    expect(chosen(phone, "Difficulty")).to_have_attribute("data-hand", "1")


def test_a_bottle_rig_that_cannot_be_had_from_the_piano_alone_is_not_kept(hub, phone):
    """Off, then the bottle rig asked for and refused: the piano still plays alone, and
    the bottles kept for the next visit are still those on screen, last turned on."""
    phone.goto(hub + RIG_LINKED)
    expect(phone.locator("#start")).to_be_enabled()
    way(phone, bottles="On screen")
    way(phone, bottles="Off")
    assert phone.evaluate("kept.get('play.bottles')") == "virtual"
    phone.route("**/v1/live/rig*", lambda route: route.fulfill(
        status=503, json={"code": "RIG_UNREACHABLE", "detail": "a test"}))  # fmt: skip
    with phone.expect_response("**/v1/live/rig*"):
        choice(phone, "Bottles", "Bottle rig").click()
    expect(phone.locator("#play-note")).to_have_text("a test")
    expect(chosen(phone, "Bottles")).to_have_attribute("data-bottles", "off")
    assert phone.evaluate("kept.get('play.bottles')") == "virtual"


DEJAVU_ON_CANVAS = """
// every canvas's words in DejaVu Sans, a wide font, as the page's are in the layout tests
const font = Object.getOwnPropertyDescriptor(CanvasRenderingContext2D.prototype, "font");
Object.defineProperty(CanvasRenderingContext2D.prototype, "font", {
  get() { return font.get.call(this); },
  set(value) { font.set.call(this, value.replace(/system-ui, sans-serif/, "'DejaVu Sans'")); },
});
"""


def overlaps(words) -> list:
    """The pairs of word boxes (kind, text, x, y, w, h) that cover each other."""
    return [
        (a[:2], b[:2])
        for i, a in enumerate(words)
        for b in words[i + 1 :]
        if a[2] < b[2] + b[4] and b[2] < a[2] + a[4] and a[3] < b[3] + b[5] and b[3] < a[3] + a[5]
    ]


@pytest.mark.parametrize("width", [390, 1280])
def test_no_word_on_the_score_covers_another(hub, browser, width):
    """At a phone's width and a laptop's, in a wide font: the lanes' names keep to the
    gutter at the left, and no word (a lane's, the count-in's, a section's, a bar's
    number) nor the playhead's pointer covers another, from the count-in to the end."""
    page = browser.new_page(viewport={"width": width, "height": 800})
    page.add_init_script(DEJAVU_ON_CANVAS)
    page.add_init_script(
        "window.words = [];"
        "new MutationObserver((cs) => {"
        "  for (const c of cs) window.words.push(c.target.dataset.words);"
        "})"
        ".observe(document, { subtree: true, attributeFilter: ['data-words'] });"
    )
    two_notes = json.loads(TWO_NOTES.read_text())
    two_notes["sections"] = [{"name": "Verse", "bars": [1, 1]}]
    song = httpx.post(f"{hub}/v1/songs", json=two_notes).json()
    page.goto(hub)
    select_song(page, song["id"])
    choice(page, "Piano", "Virtual").click()
    fastest(page)
    page.get_by_role("button", name="Start").click()
    expect(page.locator("#play-note")).to_have_text("Done.", timeout=60_000)
    drawn = [json.loads(w) for w in page.evaluate("window.words") if w]
    kinds = {kind for words in drawn for kind, *_ in words}
    assert {"lane", "countIn", "section", "bar", "playhead"} <= kinds, kinds
    for words in drawn:
        gutter = max(x + w for kind, _, x, _, w, _ in words if kind == "lane")
        assert all(x >= gutter for kind, _, x, *_ in words if kind != "lane"), words
        assert not overlaps(words), overlaps(words)
    page.close()


@pytest.fixture
def bottle_board():
    """The firmware as a Linux process, built as the bench's bottle board."""
    board = native_device.start(binary=native_device.BOTTLES)
    yield board
    board.stop()


def opened_from(hub, phone, fragment: str) -> None:
    """The Play page, opened by a board's own page."""
    phone.goto("about:blank")  # a fragment alone does not load the page again
    phone.goto(f"{hub}/#{fragment}")


def bottle_rig(link: str) -> str:
    return f"link={quote(link, safe='')}&profile=bottles-v1"


NO_BOARD = "tcp://127.0.0.1:9"  # where none answers


@pytest.mark.parametrize("last", ["the piano rig", "the bottle rig"])
def test_a_duet_plays_on_both_boards_once_each_has_opened_the_page(
    hub, phone, piano_device, bottle_board, last
):
    """Each board's page opens the Play page with that board alone. From the second time on
    both play, whichever opened it: the keys lit on the piano's, the bottles struck on the
    other. The microphone test is the piano's, which has one."""
    fragments = [
        bottle_rig(bottle_board.serial_url),
        f"lights={quote(piano_device.serial_url, safe='')}&mic=1",
    ]
    for fragment in fragments if last == "the piano rig" else reversed(fragments):
        opened_from(hub, phone, fragment)
        expect(phone.locator("#song-note")).to_contain_text("bars")
    expect_lit(phone, "Piano", "Real")
    expect_lit(phone, "Bottles", "Bottle rig")
    expect(choice(phone, "Piano", "Real")).to_have_attribute("aria-pressed", "true")
    expect(choice(phone, "Bottles", "Bottle rig")).to_have_attribute("aria-pressed", "true")
    expect(phone.locator("#status")).to_contain_text(
        f"with {piano_device.serial_url} and {bottle_board.serial_url}"
    )
    expect(phone.locator("#mic-test-link")).to_have_attribute("href", f"/v1/mic#{fragments[1]}")
    rain = phone.locator("#song option", has_text="Rain on the Bottles").get_attribute("value")
    select_song(phone, rain)
    choice(phone, "Mode", "Play along").click()
    with phone.expect_response("**/v1/live") as started:
        phone.get_by_role("button", name="Start").click()
    assert started.value.status == 201, started.value.text()
    expect(phone.locator("#play-note")).to_contain_text("Done.", timeout=40_000)

    def shown(board, kind: str) -> list[str]:
        lines = []
        while line := board.next_line(0.1):
            lines.append(line)
        return [line for line in lines if line.startswith(f"# {kind} ")]

    assert len(shown(bottle_board, "strike")) >= 8
    assert any("rgb=255,255,255" in line for line in shown(piano_device, "led"))


def test_a_bottle_rig_that_is_off_leaves_the_piano_rig_as_it_is(hub, phone, piano_device):
    """The bottle rig opened the page once, and is off now: the piano's practice is with the
    bottles on screen, as if it never had. The rig may still be chosen, and says it is not
    found."""
    piano = f"lights={quote(piano_device.serial_url, safe='')}"
    opened_from(hub, phone, bottle_rig(NO_BOARD))
    opened_from(hub, phone, piano)
    expect_lit(phone, "Piano", "Real")
    bar = phone.locator(".duet-status .ds-rig")
    expect(bar).to_have_text("Piano rigBottle rig off")
    expect(choice(phone, "Bottles", "On screen")).to_have_attribute("aria-pressed", "true")
    start = phone.get_by_role("button", name="Start")
    expect(start).to_be_enabled()
    sent = asked_to_practise(phone, start.click)
    assert sent["lights"] == piano_device.serial_url and "link" not in sent
    expect_lit(phone, "Bottles", "Bottle rig", "off")
    expect(phone.locator("#bottles-status")).to_be_empty()
    choice(phone, "Bottles", "Bottle rig").click()
    expect(phone.locator("#bottles-status")).to_contain_text("Bottle rig: not found")


def asked_again(page) -> None:
    """The boards asked now, as when the page comes back into view."""
    with page.expect_response("**/v1/live/board"):
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")


def test_the_lights_follow_a_board_turned_off_and_on(hub, phone):
    """One that dialed in: in the status bar and on its button, without a reload; the score
    stays as it is, with how the last practice went. Old firmware is not called off."""
    on = {
        "answers": True,
        "detail": "sp805e duet-piano-1",
        "board": {"channels": [], "strip": None},
    }
    said = {**on}
    phone.route("**/v1/live/board", lambda r: r.fulfill(json=said))
    opened_from(hub, phone, "lights=rig%3A%2F%2Fduet-piano-1&lights_key=k")
    light = phone.locator(".duet-status .ds-board")
    expect(light).to_have_text("Piano rig")
    expect_lit(phone, "Piano", "Real")
    expect(phone.locator("#piano-status")).to_be_empty()
    expect(phone.locator("#song-note")).to_contain_text("bars")
    phone.wait_for_load_state("networkidle")
    planned = []
    phone.on("request", lambda r: planned.append(r.url) if "/planned" in r.url else None)
    for answer, word, lit in [
        ({"answers": False, "off": True, "detail": "timed out"}, "Piano rig off", "off"),
        ({"answers": None, "detail": "busy: Rain"}, "Piano rig", "on"),
        ({"answers": False, "update": "/v1/setup", "detail": "older"},
         "Piano rig needs an update", "off"),
        (on, "Piano rig", "on"),
    ]:  # fmt: skip
        said.clear()
        said.update(answer)
        asked_again(phone)
        expect(light).to_have_text(word)
        expect(light).to_have_attribute("data-light", lit)
        expect_lit(phone, "Piano", "Real", lit)
        link = phone.locator("#piano-status").get_by_role("link", name="Update its firmware")
        expect(link).to_have_count(int("update" in answer))
    assert not planned


def test_a_board_at_its_own_address_is_not_asked_again_once_it_answered(hub, phone, piano_device):
    """It goes to the last Hub that connects: asking would take it from one that plays."""
    asked = []
    phone.on("request", lambda r: asked.append(r.url) if r.url.endswith("/live/board") else None)
    opened_from(hub, phone, f"lights={quote(piano_device.serial_url, safe='')}")
    expect_lit(phone, "Piano", "Real")
    for _ in range(2):
        with phone.expect_response("**/v1/deployed") as answered:
            phone.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        answered.value.finished()
        phone.wait_for_timeout(200)  # for the bar to ask what it would
    assert len(asked) == 1
    expect_lit(phone, "Piano", "Real")


def test_a_board_at_its_own_address_is_asked_only_where_it_is_practised_with(hub, phone):
    """Another page carries it in its address, and would take it from a Hub that plays."""
    asked = []
    phone.route("**/v1/live/board", lambda r: (asked.append(r.request.url), r.abort()))
    board = f"#{bottle_rig('ws://192.168.1.9:8765')}"
    for path in ("/v1/how", "/v1/setup"):
        phone.goto(f"{hub}{path}{board}")
        expect(phone.locator(".duet-status .ds-rig")).not_to_have_text("checking the rig…")
        phone.wait_for_load_state("networkidle")
        expect(phone.locator(".duet-status .ds-board")).to_have_count(0)
    assert not asked
    opened_from(hub, phone, board[1:])
    expect(phone.locator(".duet-status .ds-rig")).to_have_text("Bottle rig off")
    assert asked


def test_a_board_that_is_updated_is_seen_without_a_reload(hub, phone):
    """One at its own address too: not ready, it is asked again."""
    link = "ws://192.168.1.9:8765"
    said = {"answers": False, "update": "/v1/setup", "detail": "older"}
    phone.route("**/v1/live/board", lambda r: r.fulfill(json=said))
    opened_from(hub, phone, bottle_rig(link))
    light = phone.locator(".duet-status .ds-board")
    expect(light).to_have_text("Bottle rig needs an update")
    said = {"answers": True, "detail": "on", "board": None}
    asked_again(phone)
    expect(light).to_have_text("Bottle rig")
    expect(light).to_have_attribute("data-light", "on")


def test_a_bottle_rig_turned_on_later_joins_the_piano_rig(hub, phone, piano_device, bottle_board):
    opened_from(hub, phone, bottle_rig(bottle_board.serial_url))
    off = {"answers": False, "off": True, "detail": "timed out"}
    link = bottle_board.serial_url
    phone.route("**/v1/live/board", lambda r: r.fulfill(json=off)
                if r.request.post_data_json["link"] == link else r.continue_())  # fmt: skip
    opened_from(hub, phone, f"lights={quote(piano_device.serial_url, safe='')}")
    expect(phone.locator(".duet-status .ds-rig")).to_have_text("Piano rigBottle rig off")
    expect(choice(phone, "Bottles", "On screen")).to_have_attribute("aria-pressed", "true")
    phone.unroute("**/v1/live/board")
    asked_again(phone)
    expect(choice(phone, "Bottles", "Bottle rig")).to_have_attribute("aria-pressed", "true")


def dialed_rigs(phone) -> dict:
    """Answers, by link, of the boards that dialed in, for the page to hear; to change."""
    channels = {"rig://duet-piano-1": {"led_strip": 0},
                "rig://duet-rig-1": {"carriage_striker": 0, "led_strip": 1}}  # fmt: skip
    said = {
        link: {"answers": True, "detail": "on", "board": {"channels": has, "strip": None}}
        for link, has in channels.items()
    }
    phone.route(
        "**/v1/live/board", lambda r: r.fulfill(json=said[r.request.post_data_json["link"]])
    )
    return said


PIANO_DIALED = "lights=rig%3A%2F%2Fduet-piano-1&lights_key=k"
OFF = {"answers": False, "off": True, "detail": "timed out"}


def test_the_bottles_on_screen_chosen_again_are_left_by_a_rig_that_answers_later(hub, phone):
    """A tap on the choice already made is a choice too: Start must not move a carriage."""
    said = dialed_rigs(phone)
    on = said["rig://duet-rig-1"]
    opened_from(hub, phone, bottle_rig("rig://duet-rig-1"))
    said["rig://duet-rig-1"] = OFF
    opened_from(hub, phone, PIANO_DIALED)
    bar = phone.locator(".duet-status .ds-rig")
    expect(bar).to_have_text("Piano rigBottle rig off")
    choice(phone, "Bottles", "On screen").click()
    said["rig://duet-rig-1"] = on
    asked_again(phone)
    expect(bar).to_have_text("Piano rigBottle rig")
    phone.wait_for_load_state("networkidle")
    expect(choice(phone, "Bottles", "On screen")).to_have_attribute("aria-pressed", "true")


def test_a_bottle_rig_that_first_answered_during_a_practice_joins_with_its_score(hub, phone):
    """It joins once the practice is over, and the score is planned again, for its speed."""
    said = dialed_rigs(phone)
    on = said["rig://duet-rig-1"]
    opened_from(hub, phone, bottle_rig("rig://duet-rig-1"))
    said["rig://duet-rig-1"] = OFF
    opened_from(hub, phone, PIANO_DIALED)
    bar = phone.locator(".duet-status .ds-rig")
    expect(bar).to_have_text("Piano rigBottle rig off")
    phone.evaluate("playing(true)")  # as while a practice plays
    said["rig://duet-rig-1"] = on
    asked_again(phone)
    expect(bar).to_have_text("Piano rigBottle rig")
    expect(choice(phone, "Bottles", "On screen")).to_have_attribute("aria-pressed", "true")
    phone.evaluate("playing(false)")
    with phone.expect_request("**/v1/live/planned") as planned:
        asked_again(phone)
    assert planned.value.post_data_json["profile"] == "bottles-v1"
    expect(choice(phone, "Bottles", "Bottle rig")).to_have_attribute("aria-pressed", "true")


def test_a_plan_file_waits_for_the_linked_bottle_rig_to_say_how_fast_it_is(hub, phone):
    dialed_rigs(phone)["rig://duet-rig-1"] = OFF
    opened_from(hub, phone, bottle_rig("rig://duet-rig-1"))
    expect(phone.locator("#song-note")).to_contain_text("bars")
    more(phone)
    phone.get_by_role("button", name="Save plan file").click()
    expect(phone.locator("#try-note")).to_contain_text("The bottle rig has not answered yet.")


def test_a_plan_file_is_for_the_rig_as_it_is_now(hub, phone):
    """One at its own address is not asked again by itself: its bottles may have been found
    again since it answered, or it may be off."""
    link = "ws://192.168.1.9:8765"
    said = {"answers": True, "detail": "on", "board": {"channels": {"carriage_striker": 0}}}
    phone.route("**/v1/live/board", lambda r: r.fulfill(json=said))
    phone.route("**/v1/songs/plan", lambda r: r.fulfill(body="{}"))
    opened_from(hub, phone, bottle_rig(link))
    expect(phone.locator("#song-note")).to_contain_text("bars")
    expect_lit(phone, "Bottles", "Bottle rig")
    said = said | {"board": {"channels": {"carriage_striker": 3}}}
    more(phone)
    with phone.expect_request("**/v1/songs/plan") as asking:
        phone.get_by_role("button", name="Save plan file").click()
    assert asking.value.post_data_json["board"] == said["board"]
    said = OFF
    with phone.expect_request("**/v1/songs/plan"):
        phone.get_by_role("button", name="Save plan file").click()
    expect(phone.locator(".duet-status .ds-board")).to_have_text("Bottle rig off")


def test_a_board_is_asked_again_when_a_practice_on_it_fails(hub, phone):
    """Its light goes out though it is at its own address."""
    said = {"answers": True, "detail": "on", "board": None}
    phone.route("**/v1/live/board", lambda r: r.fulfill(json=said))
    opened_from(hub, phone, bottle_rig("ws://192.168.1.9:8765"))
    expect(phone.locator("#song-note")).to_contain_text("bars")
    expect_lit(phone, "Bottles", "Bottle rig")
    bar = phone.locator(".duet-status .ds-board")
    start = phone.get_by_role("button", name="Start")
    refused = {"code": "DEVICE_UNREACHABLE", "detail": "no rig there", "status": 502}
    phone.route("**/v1/live", lambda r: r.fulfill(status=502, json=refused))
    said, on = OFF, said
    start.click()  # it cannot even start
    expect(bar).to_have_text("Bottle rig off")
    said = on
    asked_again(phone)
    expect(bar).to_have_text("Bottle rig")
    started = {"id": "p1", "state": "starting"}
    phone.route("**/v1/live", lambda r: r.fulfill(status=201, json=started))

    def fails(ws) -> None:
        ws.send(json.dumps({"practice": started | {"state": "failed", "detail": "link lost"}}))
        ws.close()

    phone.route_web_socket("**/v1/live/p1/stream*", fails)
    said = OFF
    start.click()
    expect(bar).to_have_text("Bottle rig off")


def test_a_board_not_practised_with_for_two_days_is_forgotten(hub, phone):
    """What is kept of it holds its key. Opening the page from the other board is no use of it."""
    dialed_rigs(phone)
    practises = "practisesWith('link')"  # as a practice on it does, once it starts
    opened_from(hub, phone, bottle_rig("rig://duet-rig-1"))
    for days, kept in [(1.9, True), (1.9, True), (1.5, False)]:
        if days == 1.9:
            phone.evaluate(practises)
        phone.evaluate(
            """(days) => {
              const rig = JSON.parse(localStorage.getItem("duet.bottle-rig"));
              rig.used -= days * 86400000;
              localStorage.setItem("duet.bottle-rig", JSON.stringify(rig));
            }""",
            days,
        )
        opened_from(hub, phone, PIANO_DIALED)
        found = phone.evaluate("localStorage.getItem('duet.bottle-rig')")
        assert (found is not None) == kept


def test_the_bottles_on_screen_once_chosen_stay_with_both_boards_linked(
    hub, phone, piano_device, bottle_board
):
    opened_from(hub, phone, bottle_rig(bottle_board.serial_url))
    choice(phone, "Bottles", "On screen").click()
    opened_from(hub, phone, f"lights={quote(piano_device.serial_url, safe='')}")
    expect_lit(phone, "Piano", "Real")
    phone.wait_for_load_state("networkidle")
    expect(choice(phone, "Bottles", "On screen")).to_have_attribute("aria-pressed", "true")
    expect(choice(phone, "Bottles", "Bottle rig")).to_be_enabled()


def test_the_plain_page_has_no_board_though_one_opened_it_before(hub, phone):
    opened_from(hub, phone, bottle_rig(NO_BOARD))
    opened_from(hub, phone, "")
    expect(phone.locator("#song-note")).to_contain_text("bars")
    expect(choice(phone, "Bottles", "Bottle rig")).to_be_disabled()
    expect(choice(phone, "Piano", "Real")).to_be_disabled()
