"""tools/changed_tests.py: the tests a change can affect, for make changed."""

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
