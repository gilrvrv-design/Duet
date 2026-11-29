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
    args = ["--leds-per-m", "144,30", "play", str(EXAMPLE), "--sim", "--wait"]
    main([*args, "--carriage", "8000", "--view", str(path)])
    return path


def views(path):
    return json.loads(re.search(r"const VIEWS = (.*?);  //", path.read_text())[1])


def test_the_view_holds_what_the_rig_did(view):
    data = views(view)[0]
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


def test_the_view_compares_led_strips(view):
    dense, sparse = views(view)
    assert (dense["piano"]["leds_per_m"], sparse["piano"]["leds_per_m"]) == (144, 30)
    assert (dense["piano"]["leds"], sparse["piano"]["leds"]) == (176, 37)
    assert dense["piano"]["lit_alike"] == 0 < sparse["piano"]["lit_alike"]
    assert sparse["audio"] is None  # the same sound, kept once
    assert dense["strikes"] == sparse["strikes"]  # the strip changes nothing else
    assert dense["led_frames"] != sparse["led_frames"]


def test_the_view_can_show_the_firmware_core_playing(tmp_path, firmware_cli, capsys):
    path = tmp_path / "view.html"
    args = ["play", str(EXAMPLE), "--sim", "--wait", "--carriage", "8000"]
    assert main([*args, "--firmware", str(firmware_cli), "--view", str(path)]) == 0
    core, model = views(path)
    assert core["rig_name"] == "the ESP32 firmware core"
    assert model["rig_name"] == "the Hub's rig model"
    assert core["checks"] == model["checks"] and all(c["ok"] for c in core["checks"])
    assert [s["midi"] for s in core["strikes"]] == [s["midi"] for s in model["strikes"]]
    assert "ok  LED frames" in capsys.readouterr().out


def test_several_strips_are_only_compared_in_a_view(capsys):
    with pytest.raises(SystemExit):
        main(["--leds-per-m", "144,30", "check", str(EXAMPLE)])
    assert "play --sim --view" in capsys.readouterr().err


@pytest.mark.skipif(not os.environ.get("DUET_CHROMIUM"), reason="set DUET_CHROMIUM")
def test_the_page_animates_the_rig_and_the_strip(view):
    from playwright.sync_api import sync_playwright

    data = views(view)[0]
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
        count_in = next(f for f in data["led_frames"] if any(f["rgb"]))  # its first flash
        lit = page.evaluate("(t) => duetView.seek(t)", count_in["t"])["lit"]
        assert len(lit) == count_in["count"]  # the whole strip flashes the count-in
        assert page.locator("#phase").inner_text() == "Counting in"
        page.evaluate("() => duetView.seek(0)")
        page.click("#play")  # a tap: the sound starts from the page's own data
        page.wait_for_function("() => duetView.sounding()", timeout=10_000)
        page.wait_for_timeout(600)
        assert page.evaluate("() => duetView.state().t") > 300_000  # the sound's clock leads
        page.click("#sound")
        assert not page.evaluate("() => duetView.sounding()")
        page.click("#play")  # pause
        page.evaluate("(t) => duetView.seek(t)", count_in["t"])
        sparse = page.evaluate("() => duetView.show(1)")
        assert sparse["t"] == count_in["t"] and len(sparse["lit"]) == 37  # the same moment
        browser.close()
    assert not errors


def test_the_page_can_carry_the_firmware_editor(view):
    from duet.rig_sim.view import page

    data = views(view)
    assert "const EDITOR = false;" in page(data)  # the plain view: no editor
    with_editor = page(data, editor=True)
    assert "const EDITOR = true;" in with_editor and 'id="code-card"' in with_editor


def test_the_editor_s_files_are_the_firmware_s(tmp_path):
    import importlib.util

    from helpers import ROOT

    path = ROOT / "tools/make_simulator_page.py"
    spec = importlib.util.spec_from_file_location("page_tool", path)
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    files = tool.firmware_files()["files"]
    by_name = {f["name"]: f for f in files}
    assert by_name["duet_instruments.cpp"]["group"] == "core"
    assert by_name["main.cpp"]["group"] == "board"
    assert by_name["duet_instrument_data.hpp"]["generated"]
    core = ROOT / "firmware/lib/duet_core/src/duet_config.hpp"
    assert by_name["duet_config.hpp"]["text"] == core.read_text()
    (tmp_path / "edits").mkdir()
    (tmp_path / "edits/duet_config.hpp.json").write_text('{"data": {"text": "x"}}')
    assert tool.saved_edits(tmp_path / "edits") == {"duet_config.hpp": "x"}
