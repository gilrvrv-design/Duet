"""The simulator's animated view: the page draws what the simulated rig did."""

import json
import os
import re

import pytest

from duet.studio.cli import main
from helpers import EXAMPLE


@pytest.fixture(scope="module")
def view(tmp_path_factory):
    path = tmp_path_factory.mktemp("view") / "view.html"
    main(["play", str(EXAMPLE), "--sim", "--wait", "--carriage", "8000", "--view", str(path)])
    return path


def view_data(path):
    return json.loads(re.search(r"const D = (.*?);\n\(\(\) =>", path.read_text(), re.S)[1])


def test_the_view_holds_what_the_rig_did(view):
    data = view_data(view)
    assert data["title"] and data["audio"].startswith("data:audio/wav;base64,")
    assert data["wire"][0] == {"t": 0, "text": '{"type":"home","seq":0}'}
    assert [p["label"] for p in data["phases"]] == ["Homing", "Counting in", "Playing", "Done"]
    homing = data["homings"][0]
    every = data["carriage"]["every_us"]
    assert data["carriage"]["steps"][0] == 8000
    assert data["carriage"]["steps"][homing["end"] // every + 1] == 0
    bottles = {b["midi"]: b["steps"] for b in data["rig"]["bottles"]}
    for strike in data["strikes"]:  # on its bottle when the solenoid fires
        assert data["carriage"]["steps"][strike["t"] // every] == bottles[strike["midi"]]
        assert strike["sounds"] - strike["t"] == data["rig"]["latency_us"]
    assert not data["faults"]


@pytest.mark.skipif(not os.environ.get("DUET_CHROMIUM"), reason="set DUET_CHROMIUM")
def test_the_page_animates_the_rig_and_the_strip(view):
    from playwright.sync_api import sync_playwright

    data = view_data(view)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ["DUET_CHROMIUM"])
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(view.as_uri())
        homing = page.evaluate("(t) => duetView.seek(t)", data["homings"][0]["start"] + 100_000)
        assert homing["phase"] == "Homing" and 0 < homing["carriage_steps"] < 8000
        strike = data["strikes"][0]
        at = page.evaluate("(t) => duetView.seek(t)", strike["t"] + 1_000)
        bottle = next(b for b in data["rig"]["bottles"] if b["midi"] == strike["midi"])
        assert at["solenoid"] and at["carriage_steps"] == bottle["steps"]
        rings = page.evaluate("(t) => duetView.seek(t)", strike["sounds"] + 1_000)
        assert strike["midi"] in rings["ringing"]
        count_in = data["led_frames"][0]
        lit = page.evaluate("(t) => duetView.seek(t)", count_in["t"])["lit"]
        assert len(lit) == count_in["count"]  # the whole strip flashes the count-in
        assert page.locator("#phase").inner_text() == "Counting in"
        browser.close()
    assert not errors
