"""The firmware lab: changed firmware core files built, tested and played
(duet.rig_sim.firmware_lab), from the command line and uploaded to the server."""

import os
import re

import pytest
from fastapi.testclient import TestClient

from duet.rig_sim import sandbox
from duet.rig_sim.firmware_lab import (
    EXAMPLES,
    LabError,
    check_files,
    core_files,
    example_files,
    firmware_dir,
)
from duet.studio.api import create_app
from duet.studio.api.codecs import new_store
from duet.studio.cli import main
from helpers import ROOT, eventually

pytestmark = pytest.mark.builds  # compiles C++: run by make check, not make quick

CORE = ROOT / "firmware/lib/duet_core/src"

# A test that builds the firmware (with the sanitizers), runs its tests and fuzzer and
# plays on it takes about a minute, more under coverage: it gets this long instead of the
# usual 60 s. Tighter than the lab's own limits (firmware_lab.BUILD_TIMEOUT_S) on purpose:
# a build that slow is a problem for the test to report, whoever stops it.
BUILD_LIMIT_S = 300
# The lab builds and runs in its sandbox (duet.rig_sim.sandbox): bubblewrap and user
# namespaces. A machine without them skips these tests, saying why; CI never does (it
# sets the machine up for them: .github/workflows/ci.yml).
NO_SANDBOX = None if os.environ.get("CI") else sandbox.unavailable()
NEEDS_SANDBOX = pytest.mark.skipif(NO_SANDBOX is not None, reason=f"no sandbox: {NO_SANDBOX}")


# A mark, named as one.
def BUILDS_FIRMWARE(test):  # noqa: N802
    return pytest.mark.timeout(BUILD_LIMIT_S)(NEEDS_SANDBOX(test))


def test_only_the_core_s_files_can_be_replaced():
    firmware = firmware_dir()
    assert "duet_instruments.cpp" in core_files(firmware)
    check_files({"duet_instruments.cpp": b"//", "my_helpers.hpp": b"//"}, firmware)
    check_files({}, firmware)  # the core as it is
    for files, why in [
        ({"../Makefile": b""}, "a core file name"),
        ({"main.cpp": b""}, "not one of the core's .cpp files"),
        ({"duet_json.cpp": b"\xff\xfe"}, "not UTF-8"),
        ({"duet_json.cpp": b"x" * (512 * 1024 + 1)}, "larger than"),
    ]:
        with pytest.raises(LabError, match=why):
            check_files(files, firmware)


@pytest.mark.parametrize("name", list(EXAMPLES))
def test_every_example_is_one_edit_to_the_current_core(name):
    example = EXAMPLES[name]
    files = example_files(name)
    assert list(files) == ([example.file] if example.file else [])
    for file, text in files.items():
        current = (CORE / file).read_text()
        assert text.decode() == current.replace(example.old, example.new) != current


@BUILDS_FIRMWARE  # twice: the change, and HEAD to compare
def test_a_change_the_unit_tests_and_the_comparison_both_catch(tmp_path, capsys):
    view = tmp_path / "view.html"
    assert main(["firmware-test", "--example", "faster-homing", "--view", str(view)]) == 1
    out = capsys.readouterr().out
    assert "ok  build" in out and "FAILED  unit tests" in out and "ok  fuzzer" in out
    assert "DIFFERENT  homing" in out and "ok  bottles struck" in out
    changes = out.split("What changed since HEAD:")[1]  # against the branch's own core
    assert "CHANGED  homing" in changes and "bottles struck" not in changes
    page = view.read_text()
    assert "the edited firmware core" in page and '"name": "unit tests", "ok": false' in page


@BUILDS_FIRMWARE
def test_a_build_that_fails_says_why(tmp_path, capsys):
    broken = (
        (CORE / "duet_carriage_striker.cpp")
        .read_text()
        .replace("hal_.solenoid(true);", "hal_.solenoid(true)")
    )
    (tmp_path / "duet_carriage_striker.cpp").write_text(broken)
    args = ["firmware-test", str(tmp_path / "duet_carriage_striker.cpp"), "--against", "none"]
    assert main(args) == 1
    out = capsys.readouterr().out
    assert "FAILED  build" in out and "duet_carriage_striker.cpp:" in out and "expected" in out
    assert "unit tests" not in out  # nothing to run


def lab(enabled: bool) -> TestClient:
    app = create_app(store=new_store(), examples_dir=ROOT / "examples", firmware_lab=enabled)
    return TestClient(app)


def song_id(client, title: str = "Rain on the Bottles") -> str:
    return next(s["id"] for s in client.get("/v1/songs").json() if s["title"] == title)


def test_the_lab_is_off_unless_the_server_was_started_with_it():
    client = lab(enabled=False)
    files = client.get("/v1/firmware-lab/files").json()
    assert files["enabled"] is False and "DUET_FIRMWARE_LAB=1" in files["reason"]
    assert "duet_instruments.cpp" in files["files"]
    upload = [("files", ("duet_json.cpp", b"//", "text/plain"))]
    answer = client.post("/v1/firmware-tests", files=upload, data={"song_id": song_id(client)})
    assert answer.status_code == 403 and answer.json()["code"] == "FIRMWARE_LAB_OFF"
    assert "Firmware lab" in client.get("/v1/firmware-lab").text
    current = client.get("/v1/firmware-lab/files/duet_json.cpp")
    assert current.text == (CORE / "duet_json.cpp").read_text()
    assert client.get("/v1/firmware-lab/files/..%2FMakefile").status_code == 404


def test_the_lab_says_what_it_does_as_the_simulator_page_does():
    """One text for both pages, linking docs that exist; the lab links its diagram, and
    the homepage and the lab link to each other (the nav bar)."""
    from duet.rig_sim.view import lab_about, page

    client = lab(enabled=False)
    about, lab_page = lab_about(), client.get("/v1/firmware-lab").text
    assert about in lab_page and about in page([], editor=True) and about not in page([])
    blob = "https://github.com/gilrvrv-design/Duet/blob/main/"
    linked = re.findall(re.escape(blob) + r'([^"]+)"', about)
    assert {"docs/testing.md", "docs/architecture.md"} == set(linked)
    assert all((ROOT / path).is_file() for path in linked)
    assert 'href="/v1/architecture#firmware"' in lab_page
    assert 'href="/"' in lab_page and 'href="/v1/firmware-lab"' in client.get("/").text


@NEEDS_SANDBOX  # else the lab is off
def test_files_that_are_not_the_core_s_are_refused_at_once():
    client = lab(enabled=True)
    upload = [("files", ("main.cpp", b"int main(){}", "text/plain"))]
    answer = client.post("/v1/firmware-tests", files=upload, data={"song_id": song_id(client)})
    assert answer.status_code == 422 and answer.json()["code"] == "FIRMWARE_FILES_INVALID"


@BUILDS_FIRMWARE
def test_with_no_choices_the_core_as_it_is_plays_the_default_song_with_no_server():
    client = lab(enabled=True)
    files = client.get("/v1/firmware-lab/files").json()
    assert files["defaults"] == {
        "song": "Rain on the Bottles",
        "source": "hub",
        "mode": "play",
        "carriage": 12_000,
    }
    assert set(files["sources"]) == {"hub", "stored", "rig"} and "as-is" in files["examples"]
    job = client.post("/v1/firmware-tests", data={"source": "rig"})
    assert job.status_code == 202, job.json()
    result = finished(client, job.json()["id"])["result"]
    assert result["ok"], result
    view = client.get(result["links"]["view"]).text
    assert '"source": "rig"' in view and "Rain on the Bottles" in view


@NEEDS_SANDBOX
def test_waiting_for_the_pianist_needs_the_hub():
    client = lab(enabled=True)
    answer = client.post("/v1/firmware-tests", data={"source": "stored", "mode": "wait"})
    assert answer.status_code == 422 and "nobody waits" in answer.json()["detail"]


def finished(client, job_id: str) -> dict:
    def done():
        state = client.get(f"/v1/jobs/{job_id}").json()
        return state if state["state"] in ("succeeded", "failed") else None

    state = eventually(done, timeout_s=BUILD_LIMIT_S - 30, every_s=0.5)  # before the test's
    assert state is not None, "the lab's job did not finish"  # own limit, to say so
    return state


@BUILDS_FIRMWARE
def test_uploaded_code_is_built_tested_and_played():
    client = lab(enabled=True)
    upload = [("files", ("duet_json.cpp", (CORE / "duet_json.cpp").read_bytes(), "text/x-c"))]
    # Sunrise as written is too fast for the carriage: repaired for the rig, as Play does.
    form = {"song_id": song_id(client, "Sunrise"), "mode": "wait", "carriage": "8000"}
    job = client.post("/v1/firmware-tests", files=upload, data=form)
    assert job.status_code == 202

    done = finished(client, job.json()["id"])
    result = done["result"]
    assert result["ok"], result
    assert [s["name"] for s in result["steps"]] == ["build", "unit tests", "fuzzer", "performance"]
    assert {c["what"] for c in result["checks"]} >= {"bottles struck", "LED frames", "homing"}
    assert client.get(result["links"]["self"]).json()["ok"]
    view = client.get(result["links"]["view"])
    assert view.headers["content-type"].startswith("text/html")
    assert "the edited firmware core" in view.text and view.text.startswith("<!doctype html>")
    assert '<a href="/v1/firmware-lab" aria-current="page">' in view.text  # the way back


def test_the_lab_and_the_simulator_page_share_one_editor():
    """The C++ editor is one source (view.code_editor), put in both pages, not copied."""
    from importlib import resources

    from duet.rig_sim.view import code_editor, page

    editor = code_editor()
    assert "function codeEditor(root, options)" in editor
    assert editor in lab(enabled=False).get("/v1/firmware-lab").text
    assert editor in page([], editor=True) and editor not in page([])
    for package, name in [("duet.rig_sim", "view.html"), ("duet.studio.api", "firmware_lab.html")]:
        own = (resources.files(package) / name).read_text()
        assert "function highlight(" not in own and "function diff(" not in own


def test_an_example_s_files_are_given_to_read_and_edit():
    client = lab(enabled=False)  # read either way
    files = client.get("/v1/firmware-lab/examples/faster-homing").json()["files"]
    assert files == {k: v.decode() for k, v in example_files("faster-homing").items()}
    assert client.get("/v1/firmware-lab/examples/as-is").json() == {"files": {}}
    assert client.get("/v1/firmware-lab/examples/nothing").status_code == 404


def lab_server(enabled: bool):
    from test_web_servers import LibraryServer

    return LibraryServer(firmware_lab=enabled)


def test_with_the_lab_off_the_code_is_read_only_and_run_is_off(browser):
    from playwright.sync_api import expect

    server = lab_server(enabled=False)
    page = browser.new_page(viewport={"width": 390, "height": 844})
    try:
        page.goto(f"{server.url}/v1/firmware-lab")
        expect(page.locator("#off-reason")).to_contain_text("DUET_FIRMWARE_LAB=1")
        expect(page.locator("#run")).to_be_disabled()
        expect(page.locator(".ce-note")).to_contain_text("Read-only: the server runs without")
        expect(page.locator(".ce-text")).to_have_attribute("readonly", "")
        # an example still loads into the editor, to be read
        page.locator("#example").select_option("strikes-held-longer")
        expect(page.locator(".ce-file")).to_have_value("duet_carriage_striker.cpp")
        expect(page.locator(".ce-text")).to_have_value(
            example_files("strikes-held-longer")["duet_carriage_striker.cpp"].decode()
        )
        expect(page.locator(".ce-gutter .a")).to_have_count(1)
        expect(page.locator(".ce-summary")).to_contain_text("duet_carriage_striker.cpp +1 −1")
    finally:
        page.close()
        server.stop()


@BUILDS_FIRMWARE
def test_an_edit_is_built_tested_and_played_all_three_ways(browser):
    from playwright.sync_api import expect

    server = lab_server(enabled=True)
    page = browser.new_page(viewport={"width": 1280, "height": 800})
    try:
        page.goto(f"{server.url}/v1/firmware-lab")
        page.locator(".ce-file").select_option("duet_config.hpp")
        code = page.locator(".ce-text")
        expect(code).to_have_value((CORE / "duet_config.hpp").read_text())
        old, new = EXAMPLES["faster-homing"].old, EXAMPLES["faster-homing"].new
        code.fill(code.input_value().replace(old, new))
        expect(page.locator(".ce-gutter .a")).to_have_count(1)
        page.click(".ce-diff")
        expect(page.locator(".ce-changes .d")).to_contain_text(old)
        expect(page.locator(".ce-changes .a")).to_contain_text(new)
        page.reload()  # the edit is kept in the browser
        expect(page.locator(".ce-summary")).to_contain_text("duet_config.hpp +1 −1")

        page.check("#compare")
        page.click("#run")
        expect(page.locator("#ways .way")).to_have_count(3, timeout=(BUILD_LIMIT_S - 30) * 1000)
        expect(page.locator("#changed")).to_contain_text("duet_config.hpp +1 −1")
        steps = page.locator("#stages > li")
        names = steps.locator(":scope > span > b").all_inner_texts()
        assert names[:3] == ["build", "unit tests", "fuzzer"] and len(names) == 6, names
        expect(steps.locator(":scope > details.output")).to_have_count(6)  # every step's output
        expect(steps.nth(1)).to_have_class("failed")  # a unit test catches it
        expect(steps.nth(1).locator("details.output pre")).to_contain_text("FAIL")
        for source in ["hub", "stored", "rig"]:  # and the comparison, each way
            way = page.locator(f'#ways .way[data-source="{source}"]')
            expect(way).to_have_class("way failed")
            first_failing = re.compile(r"^✗ \w")  # a check's name
            expect(way.locator("span")).to_have_text(first_failing)
        expect(page.locator("#view")).to_be_visible()
    finally:
        page.close()
        server.stop()
