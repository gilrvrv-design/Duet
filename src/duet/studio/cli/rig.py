"""The commands about the rig: its setlist, its lights, its calibration, its ears, its
firmware."""

from __future__ import annotations

import argparse
import contextlib
import sys
import time
from pathlib import Path

from duet.clock import hub_now_us
from duet.conductor.link.gateway import DeviceGateway, DeviceMismatch
from duet.instruments.calibration import SWEEP_INTERVAL_S
from duet.instruments.lights import calibration_frames, led_count
from duet.instruments.profile import (
    save_profile_file,
)
from duet.music.song import COMMON_TIME, REFERENCE_SONG, Duo, Song
from duet.music.timing import position
from duet.orchestrator.planfile import RIG, SLOTS, check_slot, plan_file
from duet.protocol import LED_STRIP, LedFrameAt
from duet.rig_sim.firmware_lab import DEFAULT_CARRIAGE, EXAMPLES
from duet.rig_sim.play import DEFAULT_SOURCE
from duet.studio.cli.common import (
    SOURCE_HELP,
    SOURCE_NAMES,
    Commands,
    check_compiled_in,
    describe,
    keyboard_asked,
    read_song,
    rig_on_device,
    robot_asked,
    robot_on_device,
    song_asked,
    write_song,
)

LINK_HELP = "ws://host:port, serial:///dev/<port> or tcp://host:port"  # a rig's link
EXAMPLE_NAMES = list(EXAMPLES)

commands = Commands()


def cmd_plan(args) -> int:
    """Write a plan file: the song made playable and planned for the rig, for its web
    page to load with no server (docs/device-api.md, "Plan files"). With ``--device``, for
    that rig as it describes itself."""
    robot, board = rig_on_device(args) if args.device else (robot_asked(args), RIG)
    plan = plan_file(song_asked(args, robot), robot, keyboard_asked(args), board)
    Path(args.out).write_text(plan.text(), encoding="utf-8")
    print(
        f"wrote {plan.title!r} to {args.out}: {len(plan.commands)} commands, "
        f"{plan.duration_s:.1f} s; load it on the rig's page"
    )
    if not args.device:
        print(f"planned as fast as {robot.id} goes: for a slower rig, add --device <its link>")
    return 0


def cmd_upload(args) -> int:
    """Store a plan in the device's setlist, to play without the Hub (its play button)."""
    robot = robot_on_device(args)
    score = song_asked(args, robot)
    slot = check_slot(args.slot)
    with DeviceGateway(args.device, profile=robot) as gateway:
        print(f"connected to {describe(gateway.hello)}")
        plan = plan_file(score, robot, keyboard_asked(args), gateway.board)
        gateway.upload(slot, plan)
        print(
            f"stored {plan.title!r} in slot {slot}: {len(plan.commands)} commands, "
            f"{plan.duration_s:.1f} s"
        )
        if args.play:
            gateway.play(slot)
            print("playing from memory")
    return 0


LIGHT_LEAD_US = 200_000  # sent this far ahead, as every timed command is


def cmd_calibrate_lights(args) -> int:
    """Light every C red and middle C white on the rig's strip, to line it up with the
    keys; the lights go off when done (Enter, or after --seconds)."""
    keyboard = keyboard_asked(args)
    with DeviceGateway(args.device) as gateway:
        if LED_STRIP not in gateway.channels:
            raise DeviceMismatch(f"the device at {args.device} has no LED strip")
        ch = gateway.channels[LED_STRIP]

        def light(frames) -> None:
            at = hub_now_us() + LIGHT_LEAD_US
            for first, count, rgb in frames:
                gateway.send(LedFrameAt(at, first, count, rgb, ch=ch))
            gateway.wait_acked()

        light(calibration_frames(keyboard))
        try:
            print(
                "Every C is red, middle C white. Lit to the right of the C keys: raise\n"
                f"first_led_mm in the {keyboard.id} profile by that distance (mm); to the left:\n"
                "lower it. Then run this again."
            )
            if args.seconds is None:
                input("Press Enter when done: the lights go off.")
            else:
                time.sleep(args.seconds)
        finally:  # however it ends: Enter, Ctrl-C
            light([(0, led_count(keyboard), (0, 0, 0))])
    return 0


def cmd_firmware_test(args) -> int:
    """Your versions of some of the firmware core's files, built and tested in a copy of
    the firmware (duet.rig_sim.firmware_lab); 0 if every step passed and the core played
    the song as the Hub's model did."""
    from duet.rig_sim.firmware_lab import EXAMPLES, Trial, example_files, try_firmware
    from duet.rig_sim.view import write_view

    if args.example and args.files:
        print("give your files or --example, not both", file=sys.stderr)
        return 2
    robot = robot_asked(args)
    check_compiled_in(robot)
    if args.example:
        print(f"{args.example}: {EXAMPLES[args.example].what}", file=sys.stderr)
    files = (
        example_files(args.example)
        if args.example
        else {Path(f).name: Path(f).read_bytes() for f in args.files}
    )
    trial = Trial(
        song=read_song(args, args.song) if args.song else None,
        source=args.source,
        mode="wait" if args.wait else "play",
        carriage=args.carriage,
        robot=robot,
        keyboard=keyboard_asked(args),
    )
    report = try_firmware(
        files,
        [trial],
        progress=lambda stage, _: print(f"{stage}...", file=sys.stderr),
        against=None if args.against == "none" else args.against,
    )
    print(report.text())
    if args.view and report.views:
        write_view(args.view, report.views)
        print(f"wrote {args.view}")
    return 0 if report.ok else 1


def cmd_device_sim(args) -> int:
    import asyncio

    from duet.rig_sim.server import SimulatedDevice

    device = SimulatedDevice(robot_asked(args))
    print(f"simulated device listening on ws://{args.host}:{args.port}")
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(device.serve(args.host, args.port))
    return 0


def cmd_sweep(args) -> int:
    from duet.instruments.calibration import plan_sweep

    robot = robot_asked(args)
    beat = 1.0  # one strike per second at 60 bpm
    duo = Duo(bot_instrument=robot.instrument.named_in_songs)
    events = [
        {
            "part": duo.bot,
            **position(t, COMMON_TIME[0]),
            "dur": beat,
            "pitch": robot.notes[i].midi,
            "vel": 100,
        }
        for t, i in plan_sweep(robot, interval_s=beat)
    ]
    score = Song.model_validate(
        {
            "meta": {"title": "Calibration sweep", "tempo_bpm": 60},
            "parts": duo.parts(),
            "events": events,
        }
    )
    write_song(args, score, args.out)
    print(f"play {args.out} on the rig and record it, then run: duet calibrate <recording>")
    return 0


def cmd_calibrate(args) -> int:
    from duet.instruments.calibration import calibrate_from_sweep, first_onset
    from duet.songwriter.audio.io import load_audio

    robot = robot_asked(args)
    audio, sr = load_audio(args.recording)
    first = args.first
    if first is None:  # start the first window a little before the first strike is heard
        heard = first_onset(audio, sr)
        if heard is None:
            print("the recording is silent", file=sys.stderr)
            return 1
        first = max(0.0, heard - 0.05)
    result = calibrate_from_sweep(audio, sr, robot, first_s=first, interval_s=args.interval)
    save_profile_file(result.profile, args.out)
    for m in result.bottles:
        if m.heard:
            print(f"bottle {m.index + 1} {m.name}: {m.hz:.1f} Hz, latency {m.latency_ms:g} ms")
    for warning in result.warnings:
        print("warning: " + warning)
    print(f"saved calibration v{result.profile.calibration.version} to {args.out}")
    return 0


def cmd_hearing_check(args) -> int:
    import json
    from dataclasses import replace

    from duet.listener.hearing_check import bottle_times, check, report_text
    from duet.listener.recording import Recording

    recording = Recording.from_zip(Path(args.recording).read_bytes())
    others = {}
    if args.rig_ears:
        from duet.rig_sim.firmware_ears import firmware_heard

        # told of the bottles at the times the others are, as the sound has them
        timed = replace(recording, bottles=bottle_times(recording).bottles)
        others["the rig's own ears (duet_hearing)"] = firmware_heard(args.rig_ears, timed)
    done = check(recording, others)
    print(report_text(done))
    if not args.rig_ears:
        print("\nThe rig's own ears: not run (--rig-ears DUET_CORE_CLI runs them)")
    if args.totals:
        totals = {s.ears: s.totals() for s in done.scores}
        Path(args.totals).write_text(json.dumps(totals, indent=1) + "\n", encoding="utf-8")
    return 0


@commands.command("sweep", "write the calibration sweep song")
def _add_sweep(p: argparse.ArgumentParser) -> None:
    p.add_argument("out")
    p.set_defaults(func=cmd_sweep)


@commands.command("calibrate", "new robot profile from a sweep recording")
def _add_calibrate(p: argparse.ArgumentParser) -> None:
    p.add_argument("recording")
    p.add_argument("--out", default="calibrated.yaml")
    p.add_argument("--first", type=float, help="seconds into the recording of the first strike")
    p.add_argument("--interval", type=float, default=SWEEP_INTERVAL_S)
    p.set_defaults(func=cmd_calibrate)


@commands.command(
    "hearing-check", "score the listeners on a recording of the Microphone page's script"
)
def _add_hearing_check(p: argparse.ArgumentParser) -> None:
    p.add_argument("recording", help="the .zip the Microphone page's Record step downloads")
    p.add_argument(
        "--rig-ears",
        metavar="DUET_CORE_CLI",
        help="also the rig's own ears, in the firmware's tool "
        "(make -C firmware build/duet_core_cli)",
    )
    p.add_argument(
        "--totals", help="save each listener's totals here (JSON), for a regression test"
    )
    p.set_defaults(func=cmd_hearing_check)


@commands.command("upload", "store a plan in the rig's setlist, to play without the Hub", "source")
def _add_upload(p: argparse.ArgumentParser) -> None:
    p.add_argument("--device", required=True, help=LINK_HELP)
    p.add_argument("--slot", type=int, default=0, help=f"setlist slot 0-{SLOTS - 1} (default 0)")
    p.add_argument("--play", action="store_true", help="play it right away")
    p.set_defaults(func=cmd_upload)


@commands.command("calibrate-lights", "light every C red, middle C white: line the strip up")
def _add_calibrate_lights(p: argparse.ArgumentParser) -> None:
    p.add_argument("--device", required=True, help=LINK_HELP)
    p.add_argument("--seconds", type=float, help="keep them lit this long (default: until Enter)")
    p.set_defaults(func=cmd_calibrate_lights)


@commands.command("plan", "write a plan file for the rig's page to load", "source")
def _add_plan(p: argparse.ArgumentParser) -> None:
    p.add_argument("-o", "--out", required=True, help="the plan file to write (say rain.plan)")
    p.add_argument("--device", help=f"plan it for this rig, asked now: {LINK_HELP}")
    p.set_defaults(func=cmd_plan)


@commands.command(
    "firmware-test", "try changed firmware core files: build, unit tests, fuzzer, a performance"
)
def _add_firmware_test(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "files",
        nargs="*",
        help="your versions of files in firmware/lib/duet_core/src (none: the core as it is)",
    )
    p.add_argument("--example", choices=EXAMPLE_NAMES, help="a ready-made change to try instead")
    p.add_argument("--song", help=f"the song to perform (default: {REFERENCE_SONG})")
    p.add_argument("--source", choices=SOURCE_NAMES, default=DEFAULT_SOURCE, help=SOURCE_HELP)
    p.add_argument("--wait", action="store_true", help="wait mode, with a simulated pianist")
    p.add_argument(
        "--carriage", type=int, default=DEFAULT_CARRIAGE, help="where the carriage starts"
    )
    p.add_argument(
        "--against",
        default="HEAD",
        metavar="GIT_REF",
        help="also play the firmware at this commit, and report what your change changed "
        "(default HEAD: your uncommitted edits; 'none' to skip)",
    )
    p.add_argument("--view", help="save the animated view of your core and the Hub's model")
    p.set_defaults(func=cmd_firmware_test)


@commands.command("device-sim", "run a simulated rig device on a WebSocket")
def _add_device_sim(p: argparse.ArgumentParser) -> None:
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8765)
    p.set_defaults(func=cmd_device_sim)
