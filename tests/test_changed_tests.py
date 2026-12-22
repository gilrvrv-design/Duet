"""tools/changed_tests.py: the tests a change can affect, for make changed."""

import subprocess
import sys

from helpers import ROOT

sys.path.insert(0, str(ROOT / "tools"))
import changed_tests  # noqa: E402


def test_a_page_selects_the_tests_of_its_route():
    assert changed_tests.tests_for({"src/duet/studio/api/setup.html"}) == [
        "tests/test_setup_page.py"
    ]


def test_a_module_selects_the_tests_that_import_it_or_what_imports_it():
    chosen = changed_tests.tests_for({"src/duet/conductor/link/dialed.py"})
    assert "tests/test_dialed_rig.py" in chosen  # imports it
    assert "tests/test_live_api.py" in chosen  # through the conductor
    assert "tests/test_setup_page.py" not in chosen  # only through the app


def test_a_test_helper_or_a_profile_selects_the_tests_that_use_it():
    assert "tests/test_firmware_loop.py" in changed_tests.tests_for({"tests/native_device.py"})
    profile = changed_tests.tests_for({"src/duet/instruments/profiles/bottles-v1.yaml"})
    assert "tests/test_live_api.py" in profile


def test_a_changed_test_runs_and_the_build_runs_everything():
    assert changed_tests.tests_for({"tests/test_setup_page.py"}) == ["tests/test_setup_page.py"]
    assert changed_tests.tests_for({"Makefile"}) == ["tests"]


def test_a_base_not_known_selects_every_test():
    assert changed_tests.main("", "0/1") == ["tests"]
    assert changed_tests.main("no-such-commit", "0/1") == ["tests"]


def test_the_shares_of_everything_are_every_test_file_once():
    files = sorted(str(f.relative_to(ROOT)) for f in (ROOT / "tests").rglob("test_*.py"))
    shares = [changed_tests.shard(["tests"], i, 3) for i in range(3)]
    assert sorted(sum(shares, [])) == files
    assert max(map(len, shares)) - min(map(len, shares)) <= 1


def test_a_share_of_a_few_tests_is_a_share_of_those():
    few = ["tests/test_a.py", "tests/test_b.py"]
    assert [changed_tests.shard(few, i, 3) for i in range(3)] == [few[:1], few[1:], []]


def test_a_run_installs_only_what_its_tests_need():
    assert changed_tests.needs(["tests/test_record.py"]) == []
    # the transcriber decodes MP3s: it needs ffmpeg though it is not the audio module's test
    assert "ffmpeg" in changed_tests.needs(["tests/test_transcriber.py"])
    page = changed_tests.needs(["tests/test_status_bar.py"])  # a page's test: no recordings
    assert "chromium" in page and "ffmpeg" not in page
    assert changed_tests.needs(["tests"]) == ["bubblewrap", "chromium", "ffmpeg", "uidmap"]
    every = subprocess.run(
        [sys.executable, "tools/changed_tests.py", "--all", "--needs"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )  # what the one download cache holds, whatever changed
    assert every.stdout.split() == changed_tests.needs(["tests"])
    for source in changed_tests.SYSTEM:  # each is the Hub's code
        assert (ROOT / source).is_file()


def test_a_tool_selects_its_tests_and_the_build_selects_everything():
    assert changed_tests.tests_for({"tools/smoke.py"}) == ["tests/test_smoke.py"]
    assert changed_tests.tests_for({".github/workflows/staging.yml"}) == ["tests"]
    assert changed_tests.tests_for({"tools/changed_tests.py"}) == ["tests"]
