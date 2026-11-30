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


def views(path):
    return json.loads(re.search(r"const VIEWS = (.*?);  //", path.read_text())[1])


def test_the_view_holds_what_the_rig_did(view):
    data = views(view)[0]
    assert data["title"] and "audio" not in data  # a developer's view: no sound to carry
    assert data["reference"] is None and data["changes"] is None  # the model alone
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


def test_the_view_can_show_the_firmware_core_playing(tmp_path, firmware_cli, capsys):
    path = tmp_path / "view.html"
    args = ["play", str(EXAMPLE), "--sim", "--wait", "--carriage", "8000"]
    assert main([*args, "--firmware", str(firmware_cli), "--view", str(path)]) == 0
    (core,) = views(path)  # the firmware's run, with the model as its reference
    assert core["rig_name"] == "the ESP32 firmware core"
    assert core["reference"]["name"] == "the Hub's model"
    assert len(core["reference"]["steps"]) == len(core["carriage"]["steps"])
    assert all(c["ok"] for c in core["checks"])
    assert "ok  LED frames" in capsys.readouterr().out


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
        page.click("#play")
        page.wait_for_timeout(600)
        assert page.evaluate("() => duetView.state().t") > 300_000  # it plays
        page.click("#play")  # pause
        sounds = page.evaluate("() => duetView.sounds()")  # what the page synthesises
        bottles = [(x["t"], x["midi"]) for x in sounds if x["voice"] == "bottle"]
        assert bottles == [(x["sounds"], x["midi"]) for x in data["strikes"]]
        assert any(x["voice"] == "piano" for x in sounds)
        page.click("#sound")
        assert page.locator("#sound").inner_text() == "Sound off"
        browser.close()
    assert not errors


def test_the_page_can_carry_the_firmware_editor(view):
    from duet.rig_sim.view import page

    data = views(view)
    assert "const EDITOR = false;" in page(data)  # the plain view: no editor
    with_editor = page(data, editor=True)
    assert "const EDITOR = true;" in with_editor and 'id="code-card"' in with_editor


def page_tool():
    import importlib.util
    import sys

    from helpers import ROOT

    spec = importlib.util.spec_from_file_location(
        "page_tool", ROOT / "tools/make_simulator_page.py"
    )
    tool = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = tool  # its dataclasses look themselves up there
    spec.loader.exec_module(tool)
    return tool


def edit_doc(folder, name: str, text: str, base: str) -> None:
    """An edit as the page saves it in its database."""
    from duet.rig_sim.firmware_lab import CORE

    path = f"firmware/{CORE}/{name}"
    folder.mkdir(exist_ok=True)
    (folder / f"{name}.json").write_text(
        json.dumps({"data": {"text": text, "path": path, "base": base}})
    )


def test_the_editor_s_files_are_the_firmware_s(tmp_path):
    from helpers import ROOT

    tool = page_tool()
    files = tool.firmware_files()["files"]
    by_name = {f["name"]: f for f in files}
    assert by_name["duet_instruments.cpp"]["group"] == "core"
    assert by_name["main.cpp"]["group"] == "board"
    assert by_name["duet_instrument_data.hpp"]["generated"]
    core = ROOT / "firmware/lib/duet_core/src/duet_config.hpp"
    assert by_name["duet_config.hpp"]["text"] == core.read_text()
    edit_doc(tmp_path / "edits", "duet_config.hpp", "x", "HEAD")
    (edit,) = tool.saved_edits(tmp_path / "edits").values()
    assert (edit.text, edit.path) == ("x", "firmware/lib/duet_core/src/duet_config.hpp")
    assert not tool.out_of_date(edit)  # made on the file as the branch has it


def test_an_edit_made_on_an_older_file_is_not_built(tmp_path):
    """Built as it is, it would undo what the branch changed in the file since."""
    tool = page_tool()
    edit_doc(tmp_path, "duet_config.hpp", "x", "0" * 40)  # a commit this checkout lacks
    (edit,) = tool.saved_edits(tmp_path).values()
    assert tool.out_of_date(edit)


def test_edits_the_lab_will_not_try_still_make_a_page_that_says_why(tmp_path, monkeypatch):
    import sys

    from duet.rig_sim.firmware_lab import MAX_FILES, core_files

    tool = page_tool()
    for name in core_files()[: MAX_FILES + 1]:
        edit_doc(tmp_path / "edits", name, "// x", "HEAD")
    monkeypatch.setattr(
        sys, "argv", ["page", str(tmp_path / "out"), "--edits", str(tmp_path / "edits")]
    )
    tool.main()
    result = json.loads((tmp_path / "out/result.json").read_text())
    assert not result["ok"] and result["summary"].startswith(f"not tried: {MAX_FILES + 1} files")
    assert (tmp_path / "out/index.html").exists()  # the Hub's model plays instead


def test_a_title_that_looks_like_the_page_s_own_text_is_only_text(view):
    """The page's own parts go in first, then the data, whatever it holds."""
    from duet.rig_sim.view import SOUND_PLACEHOLDER, page

    data = views(view)
    data[0]["title"] = SOUND_PLACEHOLDER
    html = page(data).replace(SOUND_PLACEHOLDER, "", 0)
    parsed = json.loads(re.search(r"const VIEWS = (.*?);  //", html)[1])
    assert parsed[0]["title"] == SOUND_PLACEHOLDER
