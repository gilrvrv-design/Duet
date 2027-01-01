import os
import subprocess

import pytest
from playwright.sync_api import sync_playwright

import native_device
from helpers import ROOT


def pytest_sessionstart(session):
    """Build the firmware's Linux programs once, before any test worker starts: workers
    that each find them out of date would build them at once, and one runs a file another
    is still writing (PermissionError). Up to date, this is a quick no-op."""
    if not hasattr(session.config, "workerinput"):  # the controller, or a run without workers
        subprocess.run(
            ["make", "-s", "-C", str(ROOT / "firmware"), "device", "build/duet_core_cli"],
            check=True,
        )


@pytest.fixture
def device():
    """The firmware as a Linux process: its serial link, device API and web app, built
    with the optional Orchestrator Lite."""
    running = native_device.start()
    try:
        yield running
    finally:
        running.stop()


@pytest.fixture
def basic_device():
    """The same, built without Orchestrator Lite."""
    running = native_device.start(lite=False)
    try:
        yield running
    finally:
        running.stop()


@pytest.fixture
def bottle_device():
    """The firmware as a Linux process, built as the bench's bottle board: its carriage's
    speeds and its distance sensor."""
    running = native_device.start(binary=native_device.BOTTLES)
    try:
        yield running
    finally:
        running.stop()


@pytest.fixture
def piano_device():
    """The firmware as a Linux process, built as the piano's own board: the SP805E's
    channels (no carriage) and its strip until a person sets it up."""
    running = native_device.start(binary=native_device.PIANO)
    try:
        yield running
    finally:
        running.stop()


@pytest.fixture(scope="module")
def browser():
    """Chromium; DUET_CHROMIUM picks an installed one instead of Playwright's own. One per
    test file: Playwright's event loop must not outlive the file's tests, or a later test
    cannot run its own (asyncio.run, or another sync_playwright)."""
    with sync_playwright() as p:
        launched = p.chromium.launch(executable_path=os.environ.get("DUET_CHROMIUM"))
        yield launched
        launched.close()


@pytest.fixture
def page(browser):
    """A browser page for a device's web app, with its clock under the test's control:
    the app polls only when told (page.clock.run_for)."""
    opened = browser.new_page(viewport={"width": 390, "height": 760})
    opened.clock.install()
    yield opened
    opened.close()


@pytest.fixture(scope="session")
def firmware_cli():
    """The firmware core's command line (duet_core_cli), built once."""
    firmware = ROOT / "firmware"
    subprocess.run(["make", "-s", "-C", str(firmware), "build/duet_core_cli"], check=True)
    return firmware / "build" / "duet_core_cli"
