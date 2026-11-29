"""The firmware lab: changed firmware core files built, tested and played
(duet.rig_sim.firmware_lab), from the command line and uploaded to the server."""

import pytest
from fastapi.testclient import TestClient

from duet.rig_sim.firmware_lab import LabError, check_files, core_files, firmware_dir
from duet.studio.api import create_app
from duet.studio.api.codecs import new_store
from duet.studio.cli import main
from helpers import EXAMPLE, ROOT, eventually

CORE = ROOT / "firmware/lib/duet_core/src"


def test_only_the_core_s_files_can_be_replaced():
    firmware = firmware_dir()
    assert "duet_instruments.cpp" in core_files(firmware)
    check_files({"duet_instruments.cpp": b"//", "my_helpers.hpp": b"//"}, firmware)
    for files, why in [
        ({}, "no files"),
        ({"../Makefile": b""}, "a core file name"),
        ({"main.cpp": b""}, "not one of the core's .cpp files"),
        ({"duet_json.cpp": b"\xff\xfe"}, "not UTF-8"),
        ({"duet_json.cpp": b"x" * (512 * 1024 + 1)}, "larger than"),
    ]:
        with pytest.raises(LabError, match=why):
            check_files(files, firmware)


def test_a_change_the_unit_tests_and_the_comparison_both_catch(tmp_path, capsys):
    faster = (
        (CORE / "duet_config.hpp")
        .read_text()
        .replace("homing_speed_steps_s = 4000;", "homing_speed_steps_s = 6000;")
    )
    assert "6000" in faster
    (tmp_path / "duet_config.hpp").write_text(faster)
    view = tmp_path / "view.html"
    args = [str(EXAMPLE), str(tmp_path / "duet_config.hpp"), "--view", str(view)]
    assert main(["firmware-test", *args]) == 1
    out = capsys.readouterr().out
    assert "ok  build" in out and "FAILED  unit tests" in out and "ok  fuzzer" in out
    assert "DIFFERENT  homing" in out and "ok  bottles struck" in out
    assert "your firmware core" in view.read_text()


def test_a_build_that_fails_says_why(tmp_path, capsys):
    broken = (
        (CORE / "duet_instruments.cpp")
        .read_text()
        .replace("hal_.solenoid(true);", "hal_.solenoid(true)")
    )
    (tmp_path / "duet_instruments.cpp").write_text(broken)
    assert main(["firmware-test", str(EXAMPLE), str(tmp_path / "duet_instruments.cpp")]) == 1
    out = capsys.readouterr().out
    assert "FAILED  build" in out and "duet_instruments.cpp:" in out and "expected" in out
    assert "unit tests" not in out  # nothing to run


def lab(enabled: bool) -> TestClient:
    app = create_app(store=new_store(), examples_dir=ROOT / "examples", firmware_lab=enabled)
    return TestClient(app)


def song_id(client) -> str:
    return client.get("/v1/songs").json()[0]["id"]


def test_the_lab_is_off_unless_the_server_was_started_with_it():
    client = lab(enabled=False)
    files = client.get("/v1/firmware-lab/files").json()
    assert files["enabled"] is False and "DUET_FIRMWARE_LAB=1" in files["reason"]
    assert "duet_instruments.cpp" in files["files"]
    upload = [("files", ("duet_json.cpp", b"//", "text/plain"))]
    answer = client.post("/v1/firmware-tests", files=upload, data={"song_id": song_id(client)})
    assert answer.status_code == 403 and answer.json()["code"] == "FIRMWARE_LAB_OFF"
    assert "Test your firmware code" in client.get("/v1/firmware-lab").text
    current = client.get("/v1/firmware-lab/files/duet_json.cpp")
    assert current.text == (CORE / "duet_json.cpp").read_text()
    assert client.get("/v1/firmware-lab/files/..%2FMakefile").status_code == 404


def test_files_that_are_not_the_core_s_are_refused_at_once():
    client = lab(enabled=True)
    upload = [("files", ("main.cpp", b"int main(){}", "text/plain"))]
    answer = client.post("/v1/firmware-tests", files=upload, data={"song_id": song_id(client)})
    assert answer.status_code == 422 and answer.json()["code"] == "FIRMWARE_FILES_INVALID"


def test_uploaded_code_is_built_tested_and_played():
    client = lab(enabled=True)
    upload = [("files", ("duet_json.cpp", (CORE / "duet_json.cpp").read_bytes(), "text/x-c"))]
    form = {"song_id": song_id(client), "mode": "wait", "carriage": "8000"}
    job = client.post("/v1/firmware-tests", files=upload, data=form)
    assert job.status_code == 202

    def finished():
        state = client.get(f"/v1/jobs/{job.json()['id']}").json()
        return state if state["state"] in ("succeeded", "failed") else None

    done = eventually(finished, timeout_s=600, every_s=0.5)
    result = done["result"]
    assert result["ok"], result
    assert [s["name"] for s in result["steps"]] == ["build", "unit tests", "fuzzer", "performance"]
    assert {c["what"] for c in result["checks"]} >= {"bottles struck", "LED frames", "homing"}
    assert client.get(result["links"]["self"]).json()["ok"]
    view = client.get(result["links"]["view"])
    assert view.headers["content-type"].startswith("text/html")
    assert "your firmware core" in view.text and view.text.startswith("<!doctype html>")
