"""Command line: check, repair, convert and play duets."""

from __future__ import annotations

import argparse
import contextlib
import os
import sys
import time
from collections.abc import Callable
from pathlib import Path

import mido

from duet.clock import hub_now_us
from duet.conductor.boards import BoardLinks
from duet.conductor.link.gateway import DeviceFault, DeviceGateway, DeviceMismatch
from duet.conductor.live import play_live
from duet.conductor.microphone import Microphone
from duet.conductor.perform import RealClock, VirtualClock, perform
from duet.conductor.stopping import StoppableClock, Stopped
from duet.conductor.watcher import Watcher
from duet.instruments.calibration import SWEEP_INTERVAL_S
from duet.instruments.instrument import CARRIAGE_SPEED, Instrument, plan_carriages
from duet.instruments.profile import (
    KeyboardProfile,
    RobotProfile,
    keyboard_profile,
    load_profile_file,
    robot_profile,
    save_profile_file,
)
from duet.listener.listening import SimulatedPianist, TempoPianist, midi_keys
from duet.listener.recording import RecordingError
from duet.listener.rig_ears import HEARING, hearing_setting
from duet.music.pitch import COMFORTABLE_RANGE, PitchError, midi_to_name
from duet.music.song import COMMON_TIME, DUO, REFERENCE_SONG, Duo, LineUpError, Song, load_song
from duet.music.timing import position
from duet.orchestrator.performers import (
    Bot,
    human_difficulty,
    in_use,
    performers,
    repair_bots,
    song_problems,
)
from duet.orchestrator.planfile import RIG, SLOTS, PlanError, check_slot, plan_file
from duet.orchestrator.timelines import HOME_STEPS, calibration_frames, led_count
from duet.protocol import LED_STRIP, LedFrameAt
from duet.record import PlayedNote, Record, RecordError
from duet.rig_sim.firmware import FirmwareFailed
from duet.rig_sim.firmware_lab import DEFAULT_CARRIAGE, EXAMPLES, LabError
from duet.rig_sim.play import DEFAULT_SOURCE, SOURCES, piano_part, play
from duet.rig_sim.rig import SimulatedRig
from duet.songwriter.audio.io import AudioError
from duet.songwriter.audio.pipeline import TranscriberUnavailable, TranscriptionFailed
from duet.songwriter.compose.composer import ComposerError
from duet.songwriter.compose.conversation import CompositionError
from duet.songwriter.copyright import CopyrightGuard
from duet.songwriter.midi_io import arrange_midi_file, read_midi, save_midi
from duet.songwriter.variations import VariationError
from duet.teacher.grading import summary


def _robot(args) -> RobotProfile:
    """``--robot`` is a built-in profile id or a calibrated profile file (.yaml)."""
    if str(args.robot).endswith((".yaml", ".yml")):
        profile = load_profile_file(args.robot)
        if not isinstance(profile, RobotProfile):
            raise SystemExit(f"{args.robot} is not a robot profile")
        return profile
    return robot_profile(args.robot)


def read_song(path: str) -> Song:
    if Path(path).suffix.lower() in (".mid", ".midi"):
        score, warnings = read_midi(path, title=Path(path).stem)
        for warning in warnings:  # what the import had to ignore or change
            print(f"warning: {warning}", file=sys.stderr)
        return score
    return load_song(Path(path))


def write_song(score: Song, path: str) -> None:
    if Path(path).suffix.lower() in (".mid", ".midi"):
        save_midi(score, path)
    else:
        Path(path).write_text(score.to_json(), encoding="utf-8")


def _keyboard(args) -> KeyboardProfile:
    return keyboard_profile(args.piano)


def _duo(args, robot: RobotProfile) -> Duo:
    """The duet's line-up: ``robot`` (from ``--robot``) and the ``--piano``."""
    return Duo(bot_instrument=robot.id, human_instrument=_keyboard(args).id)


def _in_use(args) -> dict[str, Instrument]:
    """The instruments this command plays, by id: ``--robot`` may be a calibrated file."""
    return in_use(_robot(args), _keyboard(args))


def cmd_check(args) -> int:
    """Every part, by its performer; fails if a bot cannot play its part."""
    score = read_song(args.song)
    problems = song_problems(score, _in_use(args))
    print(f"{score.meta.title}: {score.bar_count} bars, level {human_difficulty(score)}")
    for part, found in problems.items():
        who = score.parts[part].performer
        print(f"{part} ({who}): " + (f"{len(found)} problem(s)" if found else "playable"))
        for line in found:
            print(f"  {line}")
    return 1 if any(problems[part] for part in score.parts_played_by("bot")) else 0


def _source(args, robot: RobotProfile) -> Song:
    """The song a command plays: read, cut to ``--only`` if given, and its bot parts made
    playable (saying so when something changed)."""
    score = read_song(args.song)
    if args.only:
        score = score.only(args.only)
    result = repair_bots(score, in_use(robot, _keyboard(args)))
    if result.changes:
        print(f"repaired {len(result.changes)} problem(s) so the bots can play it")
    return result.song


def cmd_repair(args) -> int:
    result = repair_bots(read_song(args.song), _in_use(args))
    write_song(result.song, args.out)
    print(result.summary() or "nothing to repair")
    return 0


def cmd_convert(args) -> int:
    write_song(read_song(args.song), args.out)
    return 0


def _flag_problem(args) -> str | None:
    """What is wrong with ``duet play``'s flags together, or None: the first rule broken."""
    rules = (
        ((args.audio or args.view) and not args.sim,
         "--audio and --view show the simulated rig: add --sim"),
        (args.source != "hub" and not args.sim,
         "--source is how the simulated rig gets the song: add --sim"),
        (args.lights and not args.device,
         "--lights is a second device for the pianist's lights: add --device"),
        (args.firmware and not args.view,
         "--firmware replays the performance for the view: add --view"),
        (not args.device and not args.sim, "choose --sim or --device ws://host:port"),
        (args.mic and not args.device, "--mic is the rig's microphone: add --device"),
        (args.hearing and not args.mic, "--hearing is where the microphone is heard: add --mic"),
        (args.mic and args.midi_in, "--mic or --midi-in: one way to hear the pianist"),
    )  # fmt: skip
    return next((message for broken, message in rules if broken), None)


def cmd_play(args) -> int:
    if problem := _flag_problem(args):
        print(problem, file=sys.stderr)
        return 2
    robot, instruments = _robot(args), _in_use(args)
    score = _source(args, robot)
    if args.only:
        print(f"playing the {args.only} part only ({len(score.events)} notes)")
    with _live_keys(args) as live:
        keys = None if args.mic else live if live is not None else _simulated_pianist(args)
        listens = keys is not None or args.mic
        mode = "follow" if args.follow else "wait" if listens else "play"
        if args.device:
            return _play_on_device(score, robot, instruments, args, mode, keys)
        if args.source != "hub" and keys is not None:
            print(f"--source {args.source} plays with no server: nobody listens for the "
                  "pianist, so no --wait or --follow", file=sys.stderr)  # fmt: skip
            return 2
        realtime = args.realtime or live is not None
        return _play_sim(score, robot, keys, mode, realtime, args)


def _play_sim(score, robot, keys, mode: str, realtime: bool, args) -> int:
    """Play on the simulated rig, with the Hub or without it (``--source``), and report
    what it played (and how the pianist did); save the record, the sound and the animated
    view if ``args`` asks."""
    instruments = _in_use(args)
    clock = RealClock() if realtime else VirtualClock()
    played = play(
        args.source, score, robot, _keyboard(args),
        keys=keys, mode=mode, clock=clock, carriage=args.carriage,
    )  # fmt: skip
    rig, perf = played.rig, played.perf
    record = _recorded(perf, played.score, mode, args.record)
    if keys is not None:
        print(summary(record))
    all_played = _report_bots(played.score, instruments, perf, rig)
    print(f"LED frames: {len(rig.led_frames)}, faults: {len(rig.faults)}")
    for fault in rig.faults:
        print(f"  {fault}")
    piano, who = piano_part(perf)
    if args.audio:
        from duet.rig_sim.audio import RATE, render, write_wav

        samples = render(rig, piano)
        write_wav(args.audio, samples)
        print(f"wrote {args.audio} ({len(samples) / RATE:.1f} s): the rig, and {who}")
    agreed = True
    if args.view:
        from duet.rig_sim.view import write_view

        views, agreed = _views(played, _keyboard(args), mode, args)
        write_view(args.view, views)
        print(f"wrote {args.view}: open it in a browser to watch the rig play")
    return 0 if not rig.faults and all_played and agreed else 1


def _views(played, keyboard, mode: str, args) -> tuple[list[dict], bool]:
    """The view of one performance on the simulated rig; with ``--firmware``, first the
    same performance played on the firmware core, and where the two agree (said too).
    True if they agree."""
    from duet.rig_sim.view import view_data

    rig, perf, score = played.rig, played.perf, played.score
    if not args.firmware:
        piano = piano_part(perf)[0]
        return [view_data(rig, perf, score, keyboard, mode, piano, source=args.source)], True
    from duet.rig_sim.firmware import replay
    from duet.rig_sim.view import compared_views

    core = replay(rig, args.carriage, args.firmware, played.inputs, played.midi)
    name = "the ESP32 firmware core"
    checks, views = compared_views(rig, core, perf, score, keyboard, mode, name, args.source)
    print("the firmware core and the Hub's model:")
    for c in checks:
        print(f"  {'ok' if c['ok'] else 'DIFFERENT'}  {c['what']}: {c['detail']}")
    return views, all(c["ok"] for c in checks)


def _report_bots(score, instruments, perf, rig: SimulatedRig) -> bool:
    """One line per bot part: notes heard of those planned, and the worst timing error.
    True if every planned note was heard."""
    all_played = True
    for bot in (p for p in performers(score, instruments) if isinstance(p, Bot)):
        planned = sorted(n.t_us for n in perf.planned if n.part == bot.part)
        heard = sorted(_heard(rig, bot))
        errors = [abs(h - t) for h, t in zip(heard, planned, strict=False)]
        print(
            f"{bot.part} (bot): {len(heard)}/{len(planned)} notes, "
            f"max timing error {max(errors, default=0)} us"
        )
        all_played &= len(heard) == len(planned)
    return all_played


def _heard(rig: SimulatedRig, bot: Bot) -> list[int]:
    """When the rig sounded the bot's notes: the carriage's strikes, or its MIDI note ons."""
    if bot.moves:  # one carriage on the rig, so every strike is this bot's
        return [s.t_us for s in rig.sounds]
    return [n.t_us for n in rig.notes if n.vel > 0 and n.midi == bot.mechanism.midi_channel]


def _live_keys(args) -> contextlib.AbstractContextManager:
    """A real pianist on a MIDI keyboard, where one was asked for (--midi-in), else None;
    the keyboard closes when done with. (--mic opens on the rig, once connected.)"""
    if args.midi_in:
        return midi_keys(args.midi_in)
    return contextlib.nullcontext()


def _simulated_pianist(args):
    """Who plays the human part for wait and follow modes when no real pianist was asked
    for; None when nobody is listened to."""
    if args.follow:
        return TempoPianist(stretch=args.stretch)
    return SimulatedPianist(reaction_s=args.reaction) if args.wait else None


DEMO_PHRASES = [
    [(0, 60), (1, 64), (2, 67), (4, 72)],
    [(0, 67), (1, 65), (2, 64), (3, 62), (6, 60)],
    [(0, 64), (0.5, 65), (1, 67), (3, 64)],
    [(0, 72), (2, 67), (4, 64), (6, 60)],
]


def cmd_vary(args) -> int:
    from functools import partial

    from duet.songwriter.variations import is_built_in, vary

    edit = None
    if not is_built_in(args.instruction):
        from duet.songwriter.compose.claude import ClaudeComposer
        from duet.songwriter.compose.service import revise

        edit = partial(
            revise,
            composer=ClaudeComposer(),
            keyboard=_keyboard(args),
            guard=CopyrightGuard.load(),
        )
    score, note = vary(read_song(args.song), args.instruction, edit, _robot(args))
    write_song(score, args.out)
    print(note)
    return 0


def cmd_ensemble(args) -> int:
    """Play a multi-track MIDI file with several robots and the pianist."""
    from duet.music.pitch import name_to_midi
    from duet.orchestrator.ensemble import Member, assign, build_song
    from duet.songwriter.midi_io import midi_tracks

    tempo, signature, tracks = midi_tracks(args.midi)
    members = [Member(r, robot_profile(r)) for r in args.robots.split(",") if r]
    if args.pianist != "none":
        low, high = (name_to_midi(n) for n in args.pianist.split("-"))
        members.append(Member("pianist", low=low, high=high))
    cast = assign(tracks, members)
    _print_cast(cast)
    if not args.sim:
        print("only simulated rigs so far; add --sim", file=sys.stderr)
        return 2
    keyboard = keyboard_profile(args.piano)
    score, playing = build_song(tracks, members, cast, tempo, signature, keyboard.id)
    faults = _play_ensemble(score, members, {**playing, **in_use(keyboard)})
    print(f"faults: {faults}")
    return 0 if not faults else 1


def _print_cast(cast) -> None:
    """Who plays which track, how much of it, and what nobody plays."""
    print(f"transposed {cast.transpose:+d}")
    for name, (track, octave) in cast.parts.items():
        moved = f", {octave:+d} semitones" if octave else ""
        print(f"  {name}: {track} ({cast.fit[name]:.0%} playable{moved})")
    for track in cast.unused:
        print(f"  nobody plays: {track}")


def _play_ensemble(score: Song, members, instruments) -> int:
    """Perform on one simulated rig per member (a robot's carriage, or the person's light
    strip), say how many notes each robot played, and return how many faults there were."""
    clock = VirtualClock()
    rigs = {m.name: SimulatedRig(m.robot or members[0].robot, clock=clock) for m in members}
    perform(score, {part: [rigs[part]] for part in score.parts}, clock, instruments=instruments)
    faults = 0
    for name, rig in rigs.items():
        rig.run()
        faults += len(rig.faults)
        if rig.sounds:
            print(f"  {name} played {len(rig.sounds)} notes")
    return faults


def cmd_teach(args) -> int:
    """ "Teach me this song": a lesson path of duets from an audio recording."""
    from duet.songwriter.audio.pipeline import transcription_to_midi
    from duet.teacher.pedagogy import teach_song

    robot = _robot(args)
    midi = transcription_to_midi(_transcribe(args.audio))
    path = teach_song(midi, args.target, Path(args.audio).stem, _duo(args, robot), robot)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for i, step in enumerate(path.steps, start=1):
        file = out / f"{i:02d}-level{step.difficulty}-{round(step.tempo_factor * 100)}pct.json"
        write_song(step.song, str(file))
        print(f"step {i}: {step.title} ({step.song.meta.tempo_bpm:g} bpm) -> {file}")
    print("play each step with --wait until you get 90% right, then move on")
    return 0


def cmd_jam(args) -> int:
    """Call and response: you play a phrase, the robot answers."""
    from duet.conductor.session import TurnLength, call_and_response
    from duet.listener.listening import PhrasePianist
    from duet.songwriter.respond import PhraseAnswers

    if args.mic or args.hearing:
        print("jam plays on the simulated rig, which has no microphone: use --midi-in",
              file=sys.stderr)  # fmt: skip
        return 2
    robot = _robot(args)
    with _live_keys(args) as live:
        keys = live if live is not None else PhrasePianist(DEMO_PHRASES, args.tempo)
        clock = RealClock() if live is not None else VirtualClock(hub_now_us())
        rig = SimulatedRig(robot, clock=clock)
        length = TurnLength(args.tempo, args.bars)
        session = call_and_response(
            robot,
            keyboard_profile(args.piano),
            [rig],
            clock,
            keys,
            PhraseAnswers(robot, length.tempo_bpm, length.beats, length.beats_per_bar),
            length,
            turns=args.turns,
        )
    rig.run()
    for i, turn in enumerate(session.turns, start=1):
        heard = " ".join(midi_to_name(n.pitch) for n in turn.phrase) or "(nothing)"
        reply = " ".join(midi_to_name(n.pitch) for n in turn.reply) or "(rest)"
        wait_ms = (turn.reply_start_us - turn.pianist_end_us) / 1000
        print(f"turn {i}: you {heard} -> robot {turn.kind}: {reply} ({wait_ms:.0f} ms later)")
    print(f"faults: {len(rig.faults)}")
    return 0 if not rig.faults else 1


def cmd_grade(args) -> int:
    """Grade a performance: a record (duet play --record), or a score and a MIDI file of
    what the pianist played."""
    from duet.teacher.grading import grade_take, graded_record

    if args.played is None:
        record = Record.load(args.source)
        report = graded_record(record)
    else:
        report = grade_take(*_score_and_played(args.source, args.played))
    for g in report.grades:
        if g.result != "hit":
            print(f"bar {g.expected.bar}: {g.result}")
    print(report.feedback())
    return 0


def _score_and_played(score_path: str, played_path: str):
    """A score, what the pianist played in a MIDI file (times from its start), and the
    part they played."""

    score = read_song(score_path)
    now, played = 0.0, []
    for msg in mido.MidiFile(played_path):  # iterating gives times in seconds
        now += msg.time
        if msg.type == "note_on" and msg.velocity > 0:
            played.append(PlayedNote(round(now * 1e6), msg.note, msg.velocity))
    return score, played, score.part_played_by("human")


def describe(hello) -> str:
    """One line about a device: who it is, its board and what the board can do."""
    features = ", ".join(hello.features) or "no extras"
    return f"{hello.device_id} ({hello.board}: {features})"


def cmd_plan(args) -> int:
    """Write a plan file: the song made playable and planned for the rig, for its web
    page to load with no server (docs/device-api.md, "Plan files")."""
    robot = _robot(args)
    plan = plan_file(_source(args, robot), robot, _keyboard(args), RIG)
    Path(args.out).write_text(plan.text(), encoding="utf-8")
    print(
        f"wrote {plan.title!r} to {args.out}: {len(plan.commands)} commands, "
        f"{plan.duration_s:.1f} s; load it on the rig's page"
    )
    return 0


def cmd_upload(args) -> int:
    """Store a plan in the device's setlist, to play without the Hub (its play button)."""
    robot = _robot(args)
    score = _source(args, robot)
    slot = check_slot(args.slot)
    with DeviceGateway(args.device, profile=robot) as gateway:
        print(f"connected to {describe(gateway.hello)}")
        plan = plan_file(score, robot, _keyboard(args), gateway.board)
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
    keyboard = _keyboard(args)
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


class _Said(Watcher):
    """Says which board it is connected to, and how well their clocks agree."""

    def connected(self, gateway) -> None:
        sync = gateway.sync
        print(f"connected to {describe(gateway.hello)}")
        print(f"clock offset {sync.offset_us} us (+/- {sync.error_bound_us:.0f} us)")


def _play_on_device(score, robot, instruments, args, mode: str, keys) -> int:
    """A live performance on a rig (duet.conductor.live), in play, wait or follow mode;
    the pianist's lights on a board of their own with ``--lights``."""

    if args.mic:
        keys = Microphone(args.hearing or hearing_setting())
    try:
        perf = play_live(
            score, BoardLinks(args.device, robot, args.lights), instruments, mode=mode,
            ears=keys, clock=StoppableClock(), watcher=_Said(),
        )  # fmt: skip
    except (Stopped, KeyboardInterrupt):
        print("stopped; the rig is quiet")
        return 1
    print(summary(_recorded(perf, score, mode, args.record)))
    return 0


def _recorded(perf, score, mode: str, record_to: str | None) -> Record:
    """The performance record, saved where asked (duet play --record)."""
    record = perf.record(score.meta.title, mode)
    if record_to:
        record.save(record_to)
        print(f"saved the performance record to {record_to}")
    return record


def cmd_firmware_test(args) -> int:
    """Your versions of some of the firmware core's files, built and tested in a copy of
    the firmware (duet.rig_sim.firmware_lab); 0 if every step passed and the core played
    the song as the Hub's model did."""
    from duet.rig_sim.firmware_lab import EXAMPLES, Trial, example_files, try_firmware
    from duet.rig_sim.view import write_view

    if args.example and args.files:
        print("give your files or --example, not both", file=sys.stderr)
        return 2
    if args.example:
        print(f"{args.example}: {EXAMPLES[args.example].what}", file=sys.stderr)
    files = (
        example_files(args.example)
        if args.example
        else {Path(f).name: Path(f).read_bytes() for f in args.files}
    )
    trial = Trial(
        song=read_song(args.song) if args.song else None,
        source=args.source,
        mode="wait" if args.wait else "play",
        carriage=args.carriage,
        robot=_robot(args),
        keyboard=_keyboard(args),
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

    device = SimulatedDevice(_robot(args))
    print(f"simulated device listening on ws://{args.host}:{args.port}")
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(device.serve(args.host, args.port))
    return 0


def cmd_eval(args) -> int:
    import json

    from duet.songwriter.compose.claude import ClaudeComposer
    from duet.songwriter.evaluation import gate, load_cases, run_eval

    cases = load_cases(args.cases)[: args.limit or None]
    model = ClaudeComposer(model=args.model).model
    run = run_eval(cases, lambda: ClaudeComposer(model=args.model), args.workers, model)
    s = run["summary"]
    print(
        f"{s['cases']} cases, prompt pack {run['prompt_pack']}, model {model}: "
        f"pass {s['pass_rate']:.0%}, first draft {s['first_draft_rate']:.0%}, "
        f"difficulty {s['difficulty_rate']:.0%}, {s['mean_rounds']} rounds, {s['mean_seconds']} s"
    )
    if args.out:
        Path(args.out).write_text(json.dumps(run, indent=2), encoding="utf-8")
    if args.baseline:
        problems = gate(run, json.loads(Path(args.baseline).read_text(encoding="utf-8")))
        for problem in problems:
            print("gate: " + problem)
        if problems:
            return 1
        print("gate: ok")
    return 0


def cmd_sweep(args) -> int:
    from duet.instruments.calibration import plan_sweep

    robot = _robot(args)
    beat = 1.0  # one strike per second at 60 bpm
    duo = Duo(bot_instrument=robot.id)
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
    write_song(score, args.out)
    print(f"play {args.out} on the rig and record it, then run: duet calibrate <recording>")
    return 0


def cmd_calibrate(args) -> int:
    from duet.instruments.calibration import calibrate_from_sweep, first_onset
    from duet.songwriter.audio.io import load_audio

    robot = _robot(args)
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


def cmd_compose(args) -> int:
    from duet.songwriter.compose import CompositionRequest, compose
    from duet.songwriter.compose.claude import ClaudeComposer

    request = CompositionRequest(
        prompt=args.prompt, difficulty=args.difficulty, bars=args.bars, lead=args.lead
    )
    result = compose(
        request,
        ClaudeComposer(model=args.model),
        robot=_robot(args),
        keyboard=_keyboard(args),
        guard=CopyrightGuard.load(),  # as the API: never hand back a protected melody
    )
    write_song(result.song, args.out)
    print(f"{result.song.meta.title}: {result.song.bar_count} bars in {result.rounds} round(s)")
    print(result.explanation)
    for warning in result.warnings:
        print("warning: " + warning)
    return 0


def _transcribe(audio: str):
    """The recording at ``audio``, transcribed by SheetSage2 here, or by the transcription
    service DUET_TRANSCRIBER_URL names (duet.studio.api.transcriber); each stage said on
    stderr, as it takes a minute or so."""
    from duet.studio.api.transcriber import transcriber_from_env

    def said(stage: str, fraction: float | None = None) -> None:
        print(f"{stage}…", file=sys.stderr)

    return transcriber_from_env().transcribe(Path(audio), said)


def cmd_transcribe(args) -> int:
    """A recording to MIDI, as heard; with --duet, that MIDI arranged as MIDI import
    arranges a file (duet.songwriter.midi_io)."""
    from duet.songwriter.audio.pipeline import transcription_to_midi

    result = _transcribe(args.audio)
    midi = transcription_to_midi(result, strength=args.quantize)
    midi.save(args.out)
    print(
        f"{len(result.notes)} notes, {result.tempo_bpm:g} bpm, {result.key}, "
        f"{result.duration_s:g} s ({result.model})"
    )
    for warning in result.warnings:
        print("warning: " + warning)
    if args.duet:
        if not result.notes:
            raise SystemExit("no duet: the recording has no notes to arrange")
        robot = _robot(args)
        arrangement = arrange_midi_file(
            midi, Path(args.audio).stem, _duo(args, robot), robot, args.difficulty
        )[0]
        write_song(arrangement.song, args.duet)
        print(
            f"duet: transposed {arrangement.transpose:+d}, chords on bottles "
            f"{arrangement.coverage_before:.0%} -> {arrangement.coverage_after:.0%}, "
            f"chords {' '.join(arrangement.chords)}, {len(arrangement.repairs)} repair(s)"
        )
        for tip in arrangement.retuning:
            print("tip: " + tip.advice())
    return 0


def _options() -> dict[str, argparse.ArgumentParser]:
    """Options several commands share, each defined once (argparse parents)."""

    def group() -> argparse.ArgumentParser:
        return argparse.ArgumentParser(add_help=False)

    source = group()  # a score to play or store, whole or one part of it
    source.add_argument("song", help="a song: song JSON or a MIDI file")
    source.add_argument(
        "--only", metavar="PART", help="one part alone, e.g. robot (the bottles) or pianist"
    )
    pianist = group()  # how a real pianist is heard; without either, none or a simulated one
    pianist.add_argument("--midi-in", help="MIDI keyboard port (default: a simulated pianist)")
    pianist.add_argument(
        "--mic", action="store_true",
        help="listen to an acoustic piano through the rig's microphone (with --device)",
    )  # fmt: skip
    pianist.add_argument(
        "--hearing", choices=HEARING, default=None,
        help="where the pianist is heard in the microphone's sound: on the rig, or on the "
        "Hub when the rig is too slow (default: DUET_HEARING, else rig)",
    )  # fmt: skip
    model = group()
    model.add_argument("--model", default=None, help="Claude model id (default: DUET_MODEL)")
    return {"source": source, "pianist": pianist, "model": model}


SOURCE_NAMES = list(SOURCES)
SOURCE_HELP = "; ".join(f"{name}: {what}" for name, what in SOURCES.items())
EXAMPLE_NAMES = list(EXAMPLES)


LINK_HELP = "ws://host:port, serial:///dev/<port> or tcp://host:port"  # a rig's link

Adds = Callable[[argparse.ArgumentParser], None]  # a command's own arguments, and its func

# Each command, in the order --help lists them: its name, its help, the shared options
# it takes (_options), and what adds its own arguments.
COMMANDS: list[tuple[str, str, tuple[str, ...], Adds]] = []


def command(name: str, help: str, *shared: str) -> Callable[[Adds], Adds]:
    """Registers the function it decorates as the command ``name``, after those before it,
    taking the ``shared`` options as well as its own."""

    def register(add: Adds) -> Adds:
        COMMANDS.append((name, help, shared, add))
        return add

    return register


def build_parser() -> argparse.ArgumentParser:
    """The ``duet`` command line: the rig's profiles, then one command each (COMMANDS)."""
    options = _options()
    parser = argparse.ArgumentParser(prog="duet", description=__doc__)
    parser.add_argument(
        "--robot", default=DUO.bot_instrument, help="robot profile id or calibrated .yaml file"
    )
    parser.add_argument("--piano", default=DUO.human_instrument, help="keyboard profile")
    sub = parser.add_subparsers(dest="command", required=True)
    for name, help, shared, add in COMMANDS:
        add(sub.add_parser(name, help=help, parents=[options[o] for o in shared]))
    return parser


@command("check", "can the robot play this song?")
def _add_check(p: argparse.ArgumentParser) -> None:
    p.add_argument("song")
    p.set_defaults(func=cmd_check)


@command("repair", "make the robot part playable")
def _add_repair(p: argparse.ArgumentParser) -> None:
    p.add_argument("song")
    p.add_argument("out")
    p.set_defaults(func=cmd_repair)


@command("convert", "convert between Song JSON and MIDI")
def _add_convert(p: argparse.ArgumentParser) -> None:
    p.add_argument("song")
    p.add_argument("out")
    p.set_defaults(func=cmd_convert)


@command("compose", "write a duet from a text request (needs Claude)", "model")
def _add_compose(p: argparse.ArgumentParser) -> None:
    p.add_argument("prompt")
    p.add_argument("out", help="output .json or .mid")
    p.add_argument("--difficulty", type=int, default=2)
    p.add_argument("--bars", type=int, default=8)
    p.add_argument("--lead", choices=["bot", "human"], default="human", help="who has the melody")
    p.set_defaults(func=cmd_compose)


@command("transcribe", "audio file (wav, mp3, m4a, video...) to MIDI")
def _add_transcribe(p: argparse.ArgumentParser) -> None:
    p.add_argument("audio")
    p.add_argument("out", help="output .mid")
    p.add_argument("--quantize", type=float, default=1.0, help="0 = as played, 1 = on the grid")
    p.add_argument("--duet", help="also arrange a playable duet into this .json or .mid file")
    p.add_argument(
        "--difficulty", type=int, default=1, help="the pianist's left-hand level for --duet"
    )
    p.set_defaults(func=cmd_transcribe)


@command("play", "perform a song", "source", "pianist")
def _add_play(p: argparse.ArgumentParser) -> None:
    p.add_argument("--sim", action="store_true", help="use the simulated rig")
    p.add_argument("--realtime", action="store_true", help="run the clock in real time")
    p.add_argument(
        "--device",
        help="play on a device: ws://host:port (the rig over Wi-Fi), serial:///dev/<port> "
        "(plugged in over USB) or tcp://host:port (a serial port over TCP)",
    )
    p.add_argument(
        "--lights",
        help="with --device: the pianist's lights on this board instead (a piano with its own "
        "LED strip): ws://, serial:// or tcp://",
    )
    p.add_argument("--wait", action="store_true", help="wait mode: pause for each pianist note")
    p.add_argument("--follow", action="store_true", help="follow mode: robot keeps your tempo")
    p.add_argument("--stretch", type=float, default=1.1, help="simulated pianist tempo factor")
    p.add_argument("--reaction", type=float, default=0.3, help="simulated pianist delay (s)")
    p.add_argument("--record", help="save the performance record here, for duet grade")
    _add_simulation(p)
    p.set_defaults(func=cmd_play)


def _add_simulation(p: argparse.ArgumentParser) -> None:
    """``play``'s options for the simulated rig: what it saves, where the plan is played
    from, the firmware core beside it, and where its carriage starts."""
    p.add_argument("--audio", help="with --sim: save what it sounded like as a .wav file")
    p.add_argument(
        "--view", help="with --sim: save an animated view of the rig playing, as an .html page"
    )
    p.add_argument("--source", choices=SOURCE_NAMES, default=DEFAULT_SOURCE, help=SOURCE_HELP)
    p.add_argument(
        "--firmware",
        metavar="DUET_CORE_CLI",
        help="with --view: also replay the performance on the firmware's own core "
        "(make -C firmware build/duet_core_cli) and show where it and the Hub's model differ",
    )
    p.add_argument(
        "--carriage",
        type=int,
        default=HOME_STEPS,
        help="with --sim: where the carriage stands (steps) before it is homed",
    )


@command("eval", "run the composition evaluation set (calls Claude)", "model")
def _add_eval(p: argparse.ArgumentParser) -> None:
    p.add_argument("cases", nargs="?", default="evals/prompts.yaml")
    p.add_argument("--out", help="save results (JSON), e.g. as the next baseline")
    p.add_argument("--baseline", help="fail if results regress against this run")
    p.add_argument("--limit", type=int, default=0, help="only the first N cases")
    p.add_argument("--workers", type=int, default=4)
    p.set_defaults(func=cmd_eval)


@command("vary", "a variation: slower, faster, easier, swap, or any request")
def _add_vary(p: argparse.ArgumentParser) -> None:
    p.add_argument("song")
    p.add_argument("instruction", help="built in: slower faster easier swap; else asks Claude")
    p.add_argument("out")
    p.set_defaults(func=cmd_vary)


@command("ensemble", "play a multi-track MIDI file with several robots")
def _add_ensemble(p: argparse.ArgumentParser) -> None:
    p.add_argument("midi")
    p.add_argument(
        "--robots", default="bottles-v1,glock-v1", help="robot profile ids, comma separated"
    )
    p.add_argument(
        "--pianist",
        default="-".join(midi_to_name(p) for p in COMFORTABLE_RANGE),
        help="the pianist's range (default: where a pianist plays comfortably), or none",
    )
    p.add_argument("--sim", action="store_true")
    p.set_defaults(func=cmd_ensemble)


@command("teach", "teach me this song: lesson steps from a recording")
def _add_teach(p: argparse.ArgumentParser) -> None:
    p.add_argument("audio")
    p.add_argument("--target", type=int, default=3, help="the level to reach")
    p.add_argument("--out", default="lesson")
    p.set_defaults(func=cmd_teach)


@command("jam", "call and response: you play, the robot answers", "pianist")
def _add_jam(p: argparse.ArgumentParser) -> None:
    p.add_argument("--turns", type=int, default=4)
    p.add_argument("--bars", type=int, default=2, help="bars per turn")
    p.add_argument("--tempo", type=float, default=90)
    p.set_defaults(func=cmd_jam)


@command("grade", "grade a performance: a record, or a song and MIDI")
def _add_grade(p: argparse.ArgumentParser) -> None:
    p.add_argument("source", help="a performance record (duet play --record), or a song")
    p.add_argument("played", nargs="?", help="with a song: MIDI file of what was played")
    p.set_defaults(func=cmd_grade)


@command("sweep", "write the calibration sweep song")
def _add_sweep(p: argparse.ArgumentParser) -> None:
    p.add_argument("out")
    p.set_defaults(func=cmd_sweep)


@command("calibrate", "new robot profile from a sweep recording")
def _add_calibrate(p: argparse.ArgumentParser) -> None:
    p.add_argument("recording")
    p.add_argument("--out", default="calibrated.yaml")
    p.add_argument("--first", type=float, help="seconds into the recording of the first strike")
    p.add_argument("--interval", type=float, default=SWEEP_INTERVAL_S)
    p.set_defaults(func=cmd_calibrate)


@command("hearing-check", "score the listeners on a recording of the Microphone page's script")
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


@command("upload", "store a plan in the rig's setlist, to play without the Hub", "source")
def _add_upload(p: argparse.ArgumentParser) -> None:
    p.add_argument("--device", required=True, help=LINK_HELP)
    p.add_argument("--slot", type=int, default=0, help=f"setlist slot 0-{SLOTS - 1} (default 0)")
    p.add_argument("--play", action="store_true", help="play it right away")
    p.set_defaults(func=cmd_upload)


@command("calibrate-lights", "light every C red, middle C white: line the strip up")
def _add_calibrate_lights(p: argparse.ArgumentParser) -> None:
    p.add_argument("--device", required=True, help=LINK_HELP)
    p.add_argument("--seconds", type=float, help="keep them lit this long (default: until Enter)")
    p.set_defaults(func=cmd_calibrate_lights)


@command("plan", "write a plan file for the rig's page to load", "source")
def _add_plan(p: argparse.ArgumentParser) -> None:
    p.add_argument("-o", "--out", required=True, help="the plan file to write (say rain.plan)")
    p.set_defaults(func=cmd_plan)


@command(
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


@command("device-sim", "run a simulated rig device on a WebSocket")
def _add_device_sim(p: argparse.ArgumentParser) -> None:
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8765)
    p.set_defaults(func=cmd_device_sim)


# What a command can fail with that is not a bug: said in one line, not a traceback, with
# an exit status. 2: what was asked cannot be done as asked (the score, the file, the
# request); 1: it was tried and failed (the rig, the composer, a tool).
FAILURES: tuple[tuple[type[Exception], int], ...] = (
    (LineUpError, 2),
    (RecordError, 2),
    (RecordingError, 2),
    (PlanError, 2),
    (VariationError, 2),
    (AudioError, 2),
    (PitchError, 2),
    (TranscriberUnavailable, 2),
    (DeviceMismatch, 2),
    (LabError, 2),
    (DeviceFault, 1),
    (FirmwareFailed, 1),
    (CompositionError, 1),
    (ComposerError, 1),
    (TranscriptionFailed, 1),
    (OSError, 1),  # a rig or a file that is not there
)


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        plan_carriages(os.environ.get(CARRIAGE_SPEED, "limited"))
        return args.func(args)
    except tuple(kind for kind, _ in FAILURES) as exc:
        print(f"duet {args.command}: {exc}", file=sys.stderr)
        return next(status for kind, status in FAILURES if isinstance(exc, kind))


if __name__ == "__main__":
    raise SystemExit(main())
