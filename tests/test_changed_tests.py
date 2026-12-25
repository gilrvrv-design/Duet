"""tools/changed_tests.py: the tests a change can affect, for make changed."""

import subprocess
import sys

from helpers import ROOT

sys.path.insert(0, str(ROOT / "tools"))
import changed_tests  # noqa: E402


def test_a_page_selects_the_tests_of_its_route_and_those_that_read_it():
    chosen = changed_tests.tests_for({"src/duet/studio/api/setup.html"})
    assert "tests/test_setup_page.py" in chosen  # its route's
    assert "tests/test_live_api.py" not in chosen
    script = changed_tests.tests_for({"src/duet/studio/api/piano.js"})
    assert "tests/test_pages.py" in script  # ROOT / "src" / ... / "piano.js"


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
    assert changed_tests.main("HEAD", "0/1", every=True) == ["tests"]
    assert changed_tests.main("no-such-commit", "0/1") == ["tests"]


def test_the_shares_of_everything_are_every_test_file_once():
    files = sorted(str(f.relative_to(ROOT)) for f in (ROOT / "tests").rglob("test_*.py"))
    shares = [changed_tests.shard(["tests"], i, 3) for i in range(3)]
    assert sorted(sum(shares, [])) == files
    loads = [sum(map(changed_tests.weight, share)) for share in shares]
    assert max(loads) - min(loads) <= max(map(changed_tests.weight, files))  # near together


def test_the_gate_s_shares_leave_out_the_files_that_only_compile_c_plus_plus():
    files = sorted(str(f.relative_to(ROOT)) for f in (ROOT / "tests").rglob("test_*.py"))
    shares = [changed_tests.shard(["tests"], i, 3, builds=False) for i in range(3)]
    left_out = sorted(set(files) - set(sum(shares, [])))
    assert left_out == ["tests/test_firmware_lab.py", "tests/test_firmware_sandbox.py"]
    assert "tests/test_firmware_lab.py" not in changed_tests.main("", "0/3")
    assert "tests/test_firmware_lab.py" in sum((changed_tests.main("", f"{i}/3", every=True)
                                               for i in range(3)), [])  # fmt: skip


def test_a_file_weighs_its_measured_seconds_or_its_tests_at_the_seconds_a_test(monkeypatch):
    monkeypatch.setattr(changed_tests, "measured", lambda: {"tests/test_song.py": 12.0})
    monkeypatch.setattr(changed_tests, "seconds_a_test", lambda: 0.5)
    assert changed_tests.weight("tests/test_song.py") == 12.0
    pitch = "tests/test_pitch.py"  # not measured: a new file
    assert changed_tests.weight(pitch) == changed_tests.tests_in(pitch) * 0.5


def test_every_file_s_time_is_its_tests_added_up(tmp_path):
    import test_times

    report = tmp_path / "times.xml"
    report.write_text(
        '<testsuites><testsuite><testcase file="tests/test_a.py" time="1.25"/>'
        '<testcase file="tests/test_b.py" time="2"/><testcase file="tests/test_a.py" time="0.5"/>'
        "</testsuite></testsuites>"
    )
    assert test_times.file_times([str(report)]) == {"tests/test_a.py": 1.8, "tests/test_b.py": 2.0}
    measured = changed_tests.measured()
    assert "tests/test_play_page.py" in measured and changed_tests.seconds_a_test() > 0


def test_a_share_of_a_few_tests_is_a_share_of_those_the_heaviest_first():
    light, heavy = "tests/test_song.py", "tests/test_play_page.py"
    assert changed_tests.weight(heavy) > changed_tests.weight(light)
    shares = [changed_tests.shard([light, heavy], i, 3) for i in range(3)]
    assert shares == [[heavy], [light], []]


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


def test_a_module_changed_in_some_names_selects_only_what_imports_those():
    old = "import os\nA = 1\nB = 2\nC = (B, 3)\n"
    assert changed_tests.changed_names(old, old.replace("B = 2", "B = 5")) == {"B", "C"}
    assert changed_tests.changed_names(old, old + "D = 4\n") == {"D"}
    assert changed_tests.changed_names(old, old.replace("os", "sys")) is None  # its imports
    command = '@command("play")\ndef add_play(p):\n    p.add("a")\n'
    assert changed_tests.changed_names(command, command.replace('"a"', '"b"')) is None
    objects = {"duet.studio.architecture": {"FIRMWARE_OBJECTS"}}
    chosen = changed_tests.tests_for({"src/duet/studio/architecture.py"}, objects)
    assert "tests/test_firmware_objects.py" in chosen  # imports FIRMWARE_OBJECTS
    assert "tests/test_live_api.py" not in chosen  # imports only LATE_US
    assert "tests/test_play_page.py" not in chosen
    whole = changed_tests.tests_for({"src/duet/studio/architecture.py"})
    assert "tests/test_live_api.py" in whole  # without the names: everything importing it


def test_a_doc_selects_the_tests_whose_code_names_it():
    protocol = changed_tests.tests_for({"docs/device-protocol.md"})
    assert "tests/test_play_page.py" in protocol  # ROOT / "docs" / "device-protocol.md"
    assert "tests/test_docs.py" in protocol  # every "*.md"
    assert "tests/test_api.py" not in protocol  # names a doc only in a comment
    image = changed_tests.tests_for({"docs/images/firmware-objects.svg"})
    assert "tests/test_doc_images.py" in image  # ROOT / "docs" / "images"
    assert "tests/test_docs.py" not in image
    assert "tests/test_web_servers.py" not in image  # a route pattern "*" is not a path


def test_a_page_s_script_selects_the_page_s_browser_tests():
    api = "src/duet/studio/api"
    assert "tests/test_play_page.py" in changed_tests.tests_for({f"{api}/play/keys.js"})
    assert "tests/test_mic_page.py" in changed_tests.tests_for({f"{api}/mic/listening.js"})
    shared = changed_tests.tests_for({f"{api}/calls.js"})
    assert {"tests/test_play_page.py", "tests/test_mic_page.py"} <= set(shared)


def test_a_data_file_selects_the_tests_that_read_it_or_a_helper_s_name_that_does():
    song = changed_tests.tests_for({"examples/new-song.json"})
    assert "tests/test_repair.py" in song  # every (ROOT / "examples").glob("*.json")
    assert "tests/test_firmware_lab.py" in song  # helpers' lab(): examples_dir=ROOT / "examples"
    assert "tests/test_song.py" not in song  # helpers' EXAMPLE is another song
    rain = changed_tests.tests_for({"examples/rain-on-the-bottles.json"})
    assert "tests/test_song.py" in rain  # through helpers' EXAMPLE
    two_notes = changed_tests.tests_for({"tests/data/two-notes.json"})
    assert "tests/test_device_link.py" in two_notes  # ROOT / "tests" / "data" / "two-notes.json"
    assert "tests/test_song.py" not in two_notes
    pinned = changed_tests.tests_for({"tests/data/pinned/fixed-timing.json"})
    assert "tests/test_repair.py" in pinned  # through pinned.py's pinned()
    assert "tests/test_song.py" not in pinned
    defined = changed_tests.definitions('A = "x/a.json"\nB = A.upper()\nC = 1\n')
    assert changed_tests.defined_from(defined, {"A"}) == {"A", "B"}


def test_the_quick_look_is_the_changed_tests_and_those_named_after_a_change_but_pages():
    chosen = changed_tests.named_tests(
        {"src/duet/conductor/live.py", "src/duet/songwriter/audio/io.py", "tests/test_song.py"}
    )
    named = ["test_audio", "test_live_api", "test_midi_io", "test_song"]  # audio/: its folder
    assert chosen == [f"tests/{name}.py" for name in named]
    assert "tests/test_cli.py" in changed_tests.named_tests({"src/duet/studio/cli/rig.py"})
    importing = changed_tests.named_tests({"src/duet/conductor/boards.py"})  # none has its name
    assert "tests/test_device_link.py" in importing
    assert changed_tests.named_tests({"tests/test_play_page.py"}) == []  # drives a browser


def test_a_helper_reading_a_data_file_as_it_loads_selects_every_test_importing_it(tmp_path):
    """Code that runs when the helper loads reads the file: whatever a test imports from
    the helper may depend on it."""
    helper = tmp_path / "loading.py"
    helper.write_text(
        "import json\nif True:\n    DATA = json.loads(open('tests/data/x.json').read())\n"
        "def song():\n    return DATA\n"
    )
    assert changed_tests.reading_names(helper, {"tests/data/x.json"})[0] is True
    user = tmp_path / "test_user.py"
    user.write_text("from loading import song\n")
    assert changed_tests.imports_from(user, "loading")
