import json
import shlex

import mido
import pytest

from duet.studio.cli import build_parser, main
from helpers import EXAMPLE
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


# The parser, pinned: every command's arguments as argparse holds them (which decides its
# --help, whatever the Python version's layout), and what real command lines parse to.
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
    "upload song.json --device ws://h:1 --slot 3 --play --only robot",
    "calibrate-lights --device serial:///dev/x --seconds 5",
    "plan examples/rain-on-the-bottles.json -o rain.plan",
    "firmware-test a.cpp b.hpp --song Sunrise --source stored --wait --carriage 9 --against none",
    "firmware-test --example faster-homing --view v.html",
    "device-sim --port 8765 --host 0.0.0.0",
]


def arguments(parser) -> list[dict]:
    """What argparse holds of each of ``parser``'s arguments."""
    held = []
    for action in parser._actions:
        held.append(
            {
                "kind": type(action).__name__,
                "options": action.option_strings,
                "dest": action.dest,
                "default": repr(getattr(action.default, "__name__", action.default)),
                "choices": list(action.choices) if action.choices is not None else None,
                "help": action.help,
                "metavar": action.metavar,
                "nargs": action.nargs,
                "required": action.required,
                "type": getattr(action.type, "__name__", None),
            }
        )
    return held


def named(values: dict) -> dict:
    """``values``, a function by its name (a command's ``func``)."""
    return {k: getattr(v, "__name__", v) for k, v in values.items()}


def test_the_parser_is_as_pinned():
    parser = build_parser()
    (commands,) = [a for a in parser._actions if type(a).__name__ == "_SubParsersAction"]
    held = {
        "duet": {
            "description": parser.description,
            "arguments": arguments(parser),
            "order": list(commands.choices),  # as --help lists them
        },
        **{
            name: {
                "help": next(c.help for c in commands._choices_actions if c.dest == name),
                "arguments": arguments(sub),
                "defaults": named(sub._defaults),
            }
            for name, sub in commands.choices.items()
        },
    }
    parsed = {line: named(vars(parser.parse_args(shlex.split(line)))) for line in COMMAND_LINES}
    now, then = pinned("cli-parser", {"commands": held, "parsed": parsed})
    assert now == then
