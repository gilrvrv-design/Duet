import json
import re
import shlex

import mido
import pytest

from duet.instruments.lights import led_count
from duet.instruments.profile import keyboard_profile, robot_profile
from duet.music.pitch import name_to_midi
from duet.songwriter.midi_io import save_midi
from duet.studio.cli import build_parser, main
from helpers import EXAMPLE, ROOT, make_song
from pinned import pinned


@pytest.mark.parametrize(
    ("only", "expect"),
    [("robot", "robot (bot): 9/9 notes"), ("pianist", "LED frames: ")],
)
def test_play_one_part_alone(only, expect, capsys):
    example = str(EXAMPLE)
    assert main(["play", example, "--sim", "--only", only]) == 0
    out = capsys.readouterr().out
    assert f"playing the {only} part only" in out and expect in out


def test_practise_the_piano_part_alone_in_wait_mode(capsys):
    example = str(EXAMPLE)
    assert main(["play", example, "--sim", "--only", "pianist", "--wait"]) == 0
    assert "The pianist played 4 of 4 notes right" in capsys.readouterr().out


def test_a_part_the_score_does_not_have_is_reported(capsys):
    example = str(EXAMPLE)
    assert main(["play", example, "--sim", "--only", "drums"]) == 2
    assert "no part named 'drums'; the score has ['robot', 'pianist']" in capsys.readouterr().err


def test_play_with_a_bot_on_the_piano(tmp_path, capsys):
    score = json.loads((EXAMPLE).read_text())
    score["parts"]["pianist"]["performer"] = "bot"  # the digital piano, over MIDI
    path = tmp_path / "two-bots.json"
    path.write_text(json.dumps(score))
    assert main(["play", str(path), "--sim"]) == 0
    out = capsys.readouterr().out
    assert "robot (bot): 9/9 notes, max timing error 0 us" in out
    assert "pianist (bot): 4/4 notes, max timing error 0 us" in out


SCALE = ["C5", "D5", "E5", "F5", "G5", "A5", "B5", "C6"]


def planned(tmp_path, *options: str) -> list[dict]:
    """The commands of the plan file ``duet *options plan`` writes for a scale's MIDI file."""
    notes = [(1 + i // 4, 1 + i % 4, 1, p) for i, p in enumerate(SCALE)]
    midi, plan = tmp_path / "scale.mid", tmp_path / "scale.plan"
    save_midi(make_song(robot=notes, pianist=[(1, 1, 1, "C4")]), str(midi))
    assert main([*options, "plan", str(midi), "-o", str(plan)]) == 0
    return [json.loads(line) for line in plan.read_text().splitlines()[1:]]


@pytest.mark.parametrize("robot", ["bottles-v1", "glock-v1"])
def test_a_midi_file_is_planned_for_the_robot_asked_for(robot, tmp_path):
    """The notes it has, not the default bottles'."""
    asked = robot_profile(robot)
    has = {n.midi for n in asked.notes}
    rung = [m["pitch"] for m in planned(tmp_path, "--robot", robot) if m["type"] == "ring_at"]
    pitches = map(name_to_midi, SCALE)  # one below the glockenspiel is played an octave up
    assert rung == [p if p in has else p + 12 for p in pitches]


def test_a_midi_file_is_planned_for_the_piano_asked_for(tmp_path):
    lights = [m for m in planned(tmp_path, "--piano", "piano-25") if m["type"] == "led_frame_at"]
    assert lights[0]["count"] == led_count(keyboard_profile("piano-25"))  # the count-in: all


def test_a_song_for_another_carriage_is_refused(tmp_path):
    out = tmp_path / "x.plan"
    with pytest.raises(SystemExit, match="is for bottles-v1, not glock-v1: give --robot"):
        main(["--robot", "glock-v1", "plan", str(EXAMPLE), "-o", str(out)])
    assert not out.exists()


def test_one_part_of_a_song_for_another_carriage_is_planned_where_it_has_none(tmp_path):
    out = tmp_path / "x.plan"
    asked = ["plan", str(EXAMPLE), "--only", "pianist", "-o", str(out)]
    assert main(["--robot", "glock-v1", *asked]) == 0


def test_a_robot_file_with_an_id_of_its_own_reads_and_writes_midi(tmp_path, capsys):
    mine, midi = tmp_path / "mine.yaml", tmp_path / "song.mid"
    bottles = (ROOT / "src/duet/instruments/profiles/bottles-v1.yaml").read_text()
    mine.write_text(bottles.replace("id: bottles-v1", "id: my-bottles", 1))
    save_midi(make_song(robot=[(1, 1, 1, "C5")], pianist=[(1, 1, 1, "C4")]), midi)
    assert main(["--robot", str(mine), "check", str(midi)]) == 0
    assert main(["--robot", str(mine), "convert", str(midi), str(tmp_path / "again.mid")]) == 0


def test_a_midi_import_says_what_it_ignored(tmp_path, capsys):
    midi = mido.MidiFile()
    track = mido.MidiTrack()
    track += [
        mido.Message("note_on", note=72, velocity=80, time=0),
        mido.Message("note_off", note=72, time=480),
        mido.Message("note_on", note=74, velocity=80, time=0),  # never released
    ]
    midi.tracks.append(track)
    path = tmp_path / "tune.mid"
    midi.save(path)
    assert main(["check", str(path)]) == 0
    assert "warning: 1 note(s) never released were left out" in capsys.readouterr().err


def test_an_expected_failure_is_one_line_not_a_traceback(tmp_path, capsys):
    assert main(["transcribe", str(tmp_path / "nothing.wav"), str(tmp_path / "out.mid")]) == 2
    said = capsys.readouterr().err.strip().splitlines()
    assert said == ["decoding…", f"duet transcribe: no such file: {tmp_path}/nothing.wav"]


def test_a_performance_is_recorded_and_graded_later(tmp_path, capsys):
    example, record = str(EXAMPLE), tmp_path / "take.json"
    assert main(["play", example, "--sim", "--wait", "--record", str(record)]) == 0
    assert json.loads(record.read_text())["schema"] == "duet-record/2"
    capsys.readouterr()
    assert main(["grade", str(record)]) == 0
    assert capsys.readouterr().out.strip()  # the teacher's feedback
    record.write_text('{"schema": "duet-song/3"}')
    assert main(["grade", str(record)]) == 2


def test_the_simulated_rig_is_heard(tmp_path):
    example = str(EXAMPLE)
    wav = tmp_path / "duet.wav"
    assert main(["play", example, "--sim", "--audio", str(wav)]) == 0
    assert wav.stat().st_size > 44_100  # more than half a second of 16-bit samples
    assert main(["play", example, "--audio", str(wav)]) == 2  # only the simulated rig


@pytest.mark.parametrize(
    ("flags", "said"),
    [
        ([], "choose --sim or --device"),
        (["--sim", "--firmware", "HEAD"], "add --view"),
        (["--sim", "--lights", "ws://127.0.0.1:2"], "add --device"),
        (["--device", "ws://127.0.0.1:1", "--mic", "--midi-in", "x"], "one way to hear"),
    ],
)
def test_play_s_flags_are_checked_before_the_song_is_read(capsys, flags, said):
    assert main(["play", "no-such-song.json", *flags]) == 2
    assert said in capsys.readouterr().err


def test_where_the_microphone_is_heard_needs_the_microphone(capsys):
    device = ["--device", "ws://127.0.0.1:1"]
    assert main(["play", str(EXAMPLE), *device, "--hearing", "hub"]) == 2
    assert "add --mic" in capsys.readouterr().err
    assert main(["jam", "--hearing", "hub"]) == 2  # the simulated rig has no microphone


def test_a_plan_is_made_for_the_rig_asked(tmp_path, bottle_device, capsys):
    """The bench's carriage is slower than its instrument's file has it."""
    by_file, for_it = tmp_path / "file.plan", tmp_path / "rig.plan"
    assert main(["plan", str(EXAMPLE), "-o", str(by_file)]) == 0
    assert "for a slower rig, add --device" in capsys.readouterr().out
    link = bottle_device.serial_url
    assert main(["plan", str(EXAMPLE), "-o", str(for_it), "--device", link]) == 0
    assert "--device" not in capsys.readouterr().out
    text = for_it.read_text(encoding="utf-8")
    assert text != by_file.read_text(encoding="utf-8")
    assert bottle_device.api("PUT", "/api/setlist/0", text) == (200, {"ok": True})


# The parser, pinned: its commands, and what real command lines parse to.
COMMAND_LINES = [
    "check examples/rain-on-the-bottles.json",
    "repair song.json fixed.json",
    "convert examples/rain-on-the-bottles.json rain.mid",
    'compose "a gentle lullaby in 3/4" lullaby.mid --difficulty 1 --bars 8',
    "compose x out.json --lead human --model some-model",
    "transcribe hum.wav hum.mid --quantize 0.5 --duet duet.json --difficulty 2",
    "play examples/rain-on-the-bottles.json --sim",
    "play examples/rain-on-the-bottles.json --sim --follow --stretch 1.1",
    "play examples/rain-on-the-bottles.json --sim --only pianist --wait",
    "play song.json --sim --wait --carriage 12000 --view duet.html --firmware cli",
    "play song.json --sim --audio duet.wav --record take.json --source rig --reaction 0.2",
    "play examples/rain-on-the-bottles.json --device ws://duet-rig-1.local:8765 "
    "--lights ws://duet-piano-1.local:8765 --wait --mic --hearing hub",
    "play x.json --device ws://h:1 --wait --midi-in port",
    "--robot calibrated.yaml --piano keys-v1 play song.json --sim",
    "eval",
    "eval evals/prompts.yaml --out evals/baseline.json --baseline b.json --limit 3 --workers 2",
    "vary song.json slower out.json",
    "ensemble trio.mid --robots bottles-v1,glock-v1 --pianist C2-C5 --sim",
    "ensemble trio.mid",
    "teach take.wav --target 2 --out here",
    "jam --turns 4 --tempo 90 --bars 3 --mic",
    "grade take.json",
    "grade examples/rain-on-the-bottles.json my-take.mid",
    "sweep sweep.json",
    "calibrate sweep.wav --out calibrated.yaml --first 1.5 --interval 0.4",
    "hearing-check take.zip --rig-ears firmware/build/duet_core_cli --totals take.json",
    "upload song.json --device ws://h:1 --slot 3 --play --only robot",
    "calibrate-lights --device serial:///dev/x --seconds 5",
    "plan examples/rain-on-the-bottles.json -o rain.plan",
    "firmware-test a.cpp b.hpp --song Sunrise --source stored --wait --carriage 9 --against none",
    "firmware-test --example faster-homing --view v.html",
    "device-sim --port 8765 --host 0.0.0.0",
]


def named(values: dict) -> dict:
    """``values``, a function by its name (a command's ``func``)."""
    return {k: getattr(v, "__name__", v) for k, v in values.items()}


def test_the_parser_is_as_pinned():
    parser = build_parser()
    commands = re.search(r"\{(.*?)\}", parser.format_usage())[1].split(",")  # as usage lists them
    parsed = {line: named(vars(parser.parse_args(shlex.split(line)))) for line in COMMAND_LINES}
    now, then = pinned("cli-parser", {"commands": commands, "parsed": parsed})
    assert now == then
