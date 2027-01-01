"""The status bar at the top of every page (duet.studio.api.status_bar.html), and the
release it shows (duet.studio.release): which commit runs here, read from the little of
the git metadata an image's build is given, without git."""

import json
import re
import subprocess
from pathlib import Path

import pytest
from playwright.sync_api import expect

from duet.conductor.rigs import LinkedRig
from duet.protocol import PROTOCOL
from duet.studio import release
from duet.studio.api.context import ServerRig
from helpers import ROOT, served_pages
from test_web_servers import LibraryServer

A, B = "a" * 40, "b" * 40


def minimal_git(checkout: Path, head: str, loose: dict | None = None, packed: str = "") -> Path:
    """A checkout with only what .dockerignore lets through: .git/HEAD, the branch refs,
    packed-refs."""
    git = checkout / ".git"
    (git / "refs" / "heads").mkdir(parents=True)
    (git / "HEAD").write_text(head + "\n")
    for name, sha in (loose or {}).items():
        (git / "refs" / "heads" / name).write_text(sha + "\n")
    if packed:
        (git / "packed-refs").write_text(packed)
    return checkout


def test_the_commit_head_names_from_minimal_git_metadata(tmp_path):
    loose = minimal_git(tmp_path / "loose", "ref: refs/heads/main", {"main": A})
    assert release.head_commit(loose) == A
    packed = minimal_git(
        tmp_path / "packed",
        "ref: refs/heads/main",
        packed=f"# pack-refs with: peeled sorted\n{B} refs/heads/dev\n{A} refs/heads/main\n",
    )
    assert release.head_commit(packed) == A
    assert release.head_commit(minimal_git(tmp_path / "detached", B)) == B
    (packed / "src").mkdir()
    assert release.head_commit(packed / "src") == A  # from a folder in the checkout
    missing = minimal_git(tmp_path / "missing", "ref: refs/heads/gone", {"main": A})
    assert release.head_commit(missing) is None
    assert release.head_commit(Path(tmp_path.anchor)) is None  # no checkout


def test_the_commit_of_this_checkout_is_its_head():
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True
    )
    assert release.head_commit(ROOT) == head.stdout.strip()


def test_an_images_build_writes_down_its_commit_and_time(tmp_path, monkeypatch):
    checkout = minimal_git(tmp_path / "checkout", "ref: refs/heads/main", {"main": A})
    written = tmp_path / "_release.json"
    release.write(checkout, written)
    assert json.loads(written.read_text())["commit"] == A
    monkeypatch.setattr(release, "BUILT", written)
    monkeypatch.delenv("DUET_COMMIT", raising=False)
    release.commit.cache_clear(), release.built_at.cache_clear()
    try:
        assert release.commit() == A
        assert release.built_at() == json.loads(written.read_text())["built"]
        monkeypatch.setenv("DUET_COMMIT", B)  # given, it wins
        release.commit.cache_clear()
        assert release.commit() == B
    finally:
        release.commit.cache_clear(), release.built_at.cache_clear()


def test_the_image_build_is_given_the_git_metadata_and_reads_it():
    ignored = (ROOT / ".dockerignore").read_text().split()
    assert {".git", "!.git/HEAD", "!.git/refs/heads", "!.git/packed-refs"} <= set(ignored)
    assert "-m duet.studio.release /tmp/checkout" in (ROOT / "Dockerfile").read_text()


@pytest.fixture
def hub(device):
    server = LibraryServer(rig=ServerRig(LinkedRig(device.serial_url), "bottles-v1"))
    yield server.url
    server.stop()


def test_the_bar_shows_the_rig_answering_and_turns_amber_when_nothing_answers(hub, browser):
    page = browser.new_page(viewport={"width": 390, "height": 844})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(f"{hub}/v1/architecture")
    bar = page.locator(".duet-status")
    expect(bar.locator(".ds-rig")).to_have_text("simulated rig answers")
    expect(bar).to_have_attribute("data-state", "ok")
    sha = release.commit()
    commit = bar.locator(".ds-commit a")
    expect(commit).to_have_text(sha[:7])
    expect(commit).to_have_attribute("href", f"https://github.com/gilrvrv-design/Duet/commit/{sha}")
    expect(bar).to_contain_text(f"protocol {PROTOCOL}")
    expect(bar.locator(".ds-when")).to_have_text(re.compile(r"started (just now|\d+ min ago)"))

    def asked_again():  # as when the page comes back into view
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")

    deployed = page.request.get(f"{hub}/v1/deployed").json()
    gone = {**deployed, "rig": {**deployed["rig"], "answers": False, "detail": "timed out"}}
    page.route("**/v1/deployed", lambda route: route.fulfill(json=gone))
    asked_again()
    expect(bar.locator(".ds-rig")).to_have_text("rig not answering")
    expect(bar).to_have_attribute("data-state", "warn")

    page.unroute("**/v1/deployed")
    page.route("**/v1/deployed", lambda route: route.abort())
    asked_again()
    expect(bar.locator(".ds-rig")).to_have_text("site not answering")
    expect(bar).to_have_attribute("data-state", "warn")
    expect(commit).to_have_text(sha[:7])  # what it last knew stays
    expect(bar).to_have_css("background-color", "rgb(92, 60, 0)")  # amber

    page.unroute("**/v1/deployed")
    asked_again()
    expect(bar.locator(".ds-rig")).to_have_text("simulated rig answers")
    assert page.evaluate("document.documentElement.scrollWidth") <= 390
    page.close()
    assert not errors


def test_the_bar_is_on_the_replays_and_not_in_a_frame(hub, browser):
    """The Play page watching a practice (?watch=) has it; the system check's stage, the
    same page in a frame, does not: the page around it has it."""
    page = browser.new_page(viewport={"width": 1280, "height": 800})
    page.goto(f"{hub}/v1/system-check")
    expect(page.locator(".duet-status .ds-rig")).to_have_text("simulated rig answers")
    page.goto(f"{hub}/?watch=nothing&song=nothing")
    expect(page.locator(".duet-status .ds-rig")).to_have_text("simulated rig answers")
    page.set_content(f'<iframe src="{hub}/" width="600" height="400"></iframe>')
    frame = page.frame_locator("iframe")
    expect(frame.locator("#rig")).to_be_attached()
    expect(frame.locator(".duet-status")).to_have_count(0)
    page.close()


def test_the_nav_bar_is_one_line_on_every_page_at_phone_width(hub, browser):
    """Each page's font differs in width, so the bar scrolls sideways when it does not
    fit, rather than wrapping on some pages only; the page itself never does."""
    page = browser.new_page(viewport={"width": 340, "height": 700})
    for path in served_pages():
        page.goto(f"{hub}{path}")
        nav = page.locator("nav.site-nav")
        heights = nav.locator("a").evaluate_all("as => as.map(a => a.getBoundingClientRect().top)")
        assert len(set(heights)) == 1, path
        assert page.evaluate("document.documentElement.scrollWidth") == 340, path
    page.close()


def test_a_board_in_the_address_goes_with_every_link(hub, browser):
    """Opened from a board's page, the Play page keeps that board after a visit to another
    page through the nav bar; a page's own anchor is not carried."""
    page = browser.new_page(viewport={"width": 1280, "height": 800})
    board = "#lights=rig://duet-piano-1&lights_key=k&mic"
    page.goto(f"{hub}/{board}")
    page.locator("nav.site-nav a", has_text="How it works").click()
    page.wait_for_url(f"**/v1/how{board}")
    page.locator("nav.site-nav a", has_text="Play").click()
    page.wait_for_url(f"**/{board}")
    expect(page.locator("[data-pianist=real]")).to_be_enabled()
    page.goto(f"{hub}/v1/how#piano")
    page.locator("nav.site-nav a", has_text="Play").click()
    page.wait_for_url(lambda url: "#" not in url)
    expect(page.locator("[data-pianist=real]")).to_be_disabled()
    page.close()


def test_a_board_that_cannot_be_asked_about_is_no_fault_of_the_site_s(hub, browser):
    """A proxy's own page for an answer, or none at all: that board's light is off, the
    other's is on, and the site answers."""
    page = browser.new_page(viewport={"width": 1280, "height": 800})
    failures = [
        lambda route: route.fulfill(status=502, body="<html>Bad gateway</html>"),
        lambda route: route.abort(),
    ]

    def answered(route) -> None:
        if "piano" in route.request.post_data_json["link"]:
            route.fulfill(json={"answers": True, "detail": "on", "board": None})
        else:
            failures[0](route)

    page.route("**/v1/live/board", answered)
    while failures:
        page.goto("about:blank")
        page.goto(f"{hub}/v1/how#lights=rig://piano-1&lights_key=k&link=rig://rig-1&rig_key=k")
        expect(page.locator(".duet-status .ds-rig")).to_have_text("Piano rigBottle rig off")
        expect(page.locator(".duet-status [data-light=on]")).to_have_text("Piano rig")
        failures.pop(0)
    page.close()


def test_a_page_whose_script_fails_says_so(hub, browser):
    """Shown under the nav bar, on every page; nothing shown on a page that works."""
    page = browser.new_page(viewport={"width": 1280, "height": 800})
    for path in served_pages():
        page.goto(f"{hub}{path}")
        page.wait_for_load_state("networkidle")
        expect(page.locator(".site-failed")).to_be_hidden()
    page.goto(f"{hub}/")
    page.evaluate(  # Chrome's report of a ResizeObserver laid out again: not a failure
        "() => dispatchEvent(new ErrorEvent('error', "
        "{ message: 'ResizeObserver loop completed with undelivered notifications.' }))"
    )
    expect(page.locator(".site-failed")).to_be_hidden()
    page.evaluate("setTimeout(() => { throw new Error('the keys are gone') })")
    expect(page.locator(".site-failed")).to_have_text(
        "Something on this page failed: Uncaught Error: the keys are gone. Reloading may help."
    )
    page.evaluate("() => { Promise.reject(new Error('no answer')); }")
    expect(page.locator(".site-failed")).to_contain_text("no answer")
    page.close()
