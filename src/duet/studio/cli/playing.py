"""The commands that play: a song on the simulated rig or a real one, several robots, call and
response; and the grade of what was played."""

from __future__ import annotations

import argparse
import sys

import mido

from duet.clock import hub_now_us
from duet.conductor.boards import BoardLinks
from duet.conductor.live import play_live
from duet.conductor.microphone import Microphone
from duet.conductor.perform import RealClock, VirtualClock, perform
from duet.conductor.stopping import StoppableClock, Stopped
from duet.conductor.watcher import Watcher
from duet.instruments.profile import (
    keyboard_profile,
    robot_profile,
)
from duet.listener.listening import SimulatedPianist, TempoPianist
from duet.listener.rig_ears import hearing_setting
from duet.music.pitch import COMFORTABLE_RANGE, midi_to_name
from duet.music.song import Song
from duet.orchestrator.performers import (
    Bot,
    in_use,
    performers,
)
from duet.orchestrator.timelines import HOME_STEPS
from duet.record import PlayedNote, Record
from duet.rig_sim.play import DEFAULT_SOURCE, piano_part, play
from duet.rig_sim.rig import SimulatedRig
from duet.studio.cli.common import (
    SOURCE_HELP,
    SOURCE_NAMES,
    Commands,
    describe,
    from_file,
    instruments_asked,
    keyboard_asked,
    live_keys,
    read_song,
    robot_asked,
    robot_on_device,
    song_asked,
)
from duet.teacher.grading import summary

commands = Commands()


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
    robot = robot_on_device(args) if args.device else robot_asked(args)
    score = song_asked(args, robot)
    if args.only:
        print(f"playing the {args.only} part only ({len(score.events)} notes)")
    with live_keys(args) as live:
        keys = None if args.mic else live if live is not None else _simulated_pianist(args)
        listens = keys is not None or args.mic
        mode = "follow" if args.follow else "wait" if listens else "play"
        if args.device:
            return _play_on_device(score, robot, args, mode, keys)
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
    instruments = instruments_asked(args)
    clock = RealClock() if realtime else VirtualClock()
    played = play(
        args.source, score, robot, keyboard_asked(args),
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

        views, agreed = _views(played, keyboard_asked(args), mode, args)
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


def _simulated_pianist(args):
    """Who plays the human part for wait and follow modes when no real pianist was asked
    for; None when nobody is listened to."""
    if args.follow:
        return TempoPianist(stretch=args.stretch)
    return SimulatedPianist(reaction_s=args.reaction) if args.wait else None


class _Said(Watcher):
    """Says which board it is connected to, and how well their clocks agree."""

    def connected(self, gateway) -> None:
        sync = gateway.sync
        print(f"connected to {describe(gateway.hello)}")
        print(f"clock offset {sync.offset_us} us (+/- {sync.error_bound_us:.0f} us)")


def _play_on_device(score, robot, args, mode: str, keys) -> int:
    """A live performance on a rig (duet.conductor.live), in play, wait or follow mode;
    the pianist's lights on a board of their own with ``--lights``."""

    if args.mic:
        keys = Microphone(args.hearing or hearing_setting())
    try:
        perf = play_live(
            score, BoardLinks(args.device, robot, args.lights, measured=from_file(args)),
            in_use(robot, keyboard_asked(args)), mode=mode, ears=keys,
            clock=StoppableClock(), watcher=_Said(),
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


DEMO_PHRASES = [
    [(0, 60), (1, 64), (2, 67), (4, 72)],
    [(0, 67), (1, 65), (2, 64), (3, 62), (6, 60)],
    [(0, 64), (0.5, 65), (1, 67), (3, 64)],
    [(0, 72), (2, 67), (4, 64), (6, 60)],
]


def cmd_jam(args) -> int:
    """Call and response: you play a phrase, the robot answers."""
    from duet.conductor.session import TurnLength, call_and_response
    from duet.listener.listening import PhrasePianist
    from duet.songwriter.respond import PhraseAnswers

    if args.mic or args.hearing:
        print("jam plays on the simulated rig, which has no microphone: use --midi-in",
              file=sys.stderr)  # fmt: skip
        return 2
    robot = robot_asked(args)
    with live_keys(args) as live:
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


@commands.command("play", "perform a song", "source", "pianist")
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


@commands.command("ensemble", "play a multi-track MIDI file with several robots")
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


@commands.command("jam", "call and response: you play, the robot answers", "pianist")
def _add_jam(p: argparse.ArgumentParser) -> None:
    p.add_argument("--turns", type=int, default=4)
    p.add_argument("--bars", type=int, default=2, help="bars per turn")
    p.add_argument("--tempo", type=float, default=90)
    p.set_defaults(func=cmd_jam)


@commands.command("grade", "grade a performance: a record, or a song and MIDI")
def _add_grade(p: argparse.ArgumentParser) -> None:
    p.add_argument("source", help="a performance record (duet play --record), or a song")
    p.add_argument("played", nargs="?", help="with a song: MIDI file of what was played")
    p.set_defaults(func=cmd_grade)
