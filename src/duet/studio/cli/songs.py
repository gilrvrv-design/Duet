"""The commands about a song: check it, repair it, convert it, write it, vary it, teach it."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from duet.orchestrator.performers import (
    human_difficulty,
    repair_bots,
    song_problems,
)
from duet.songwriter.copyright import CopyrightGuard
from duet.songwriter.midi_io import arrange_midi_file
from duet.studio.cli.common import (
    Commands,
    duo_asked,
    instruments_asked,
    keyboard_asked,
    read_song,
    robot_asked,
    write_song,
)

commands = Commands()


def cmd_check(args) -> int:
    """Every part, by its performer; fails if a bot cannot play its part."""
    score = read_song(args, args.song)
    problems = song_problems(score, instruments_asked(args))
    print(f"{score.meta.title}: {score.bar_count} bars, level {human_difficulty(score)}")
    for part, found in problems.items():
        who = score.parts[part].performer
        print(f"{part} ({who}): " + (f"{len(found)} problem(s)" if found else "playable"))
        for line in found:
            print(f"  {line}")
    return 1 if any(problems[part] for part in score.parts_played_by("bot")) else 0


def cmd_repair(args) -> int:
    result = repair_bots(read_song(args, args.song), instruments_asked(args))
    write_song(args, result.song, args.out)
    print(result.summary() or "nothing to repair")
    return 0


def cmd_convert(args) -> int:
    write_song(args, read_song(args, args.song), args.out)
    return 0


def cmd_compose(args) -> int:
    from duet.songwriter.compose import CompositionRequest, compose
    from duet.songwriter.compose.chatgpt import ChatGPTComposer

    request = CompositionRequest(
        prompt=args.prompt, difficulty=args.difficulty, bars=args.bars, lead=args.lead
    )
    result = compose(
        request,
        ChatGPTComposer(model=args.model),
        robot=robot_asked(args),
        keyboard=keyboard_asked(args),
        guard=CopyrightGuard.load(),  # as the API: never hand back a protected melody
    )
    write_song(args, result.song, args.out)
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
        robot = robot_asked(args)
        arrangement = arrange_midi_file(
            midi, Path(args.audio).stem, duo_asked(args, robot), robot, args.difficulty
        )[0]
        write_song(args, arrangement.song, args.duet)
        print(
            f"duet: transposed {arrangement.transpose:+d}, chords on bottles "
            f"{arrangement.coverage_before:.0%} -> {arrangement.coverage_after:.0%}, "
            f"chords {' '.join(arrangement.chords)}"
        )
        for tip in arrangement.retuning:
            print("tip: " + tip.advice())
    return 0


def cmd_eval(args) -> int:
    import json

    from duet.songwriter.compose.chatgpt import ChatGPTComposer
    from duet.songwriter.evaluation import gate, load_cases, run_eval

    cases = load_cases(args.cases)[: args.limit or None]
    model = ChatGPTComposer(model=args.model).model
    run = run_eval(cases, lambda: ChatGPTComposer(model=args.model), args.workers, model)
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


def cmd_vary(args) -> int:
    from functools import partial

    from duet.songwriter.variations import is_built_in, vary

    edit = None
    if not is_built_in(args.instruction):
        from duet.songwriter.compose.chatgpt import ChatGPTComposer
        from duet.songwriter.compose.service import revise

        edit = partial(
            revise,
            composer=ChatGPTComposer(),
            keyboard=keyboard_asked(args),
            guard=CopyrightGuard.load(),
        )
    score, note = vary(read_song(args, args.song), args.instruction, edit, robot_asked(args))
    write_song(args, score, args.out)
    print(note)
    return 0


def cmd_teach(args) -> int:
    """ "Teach me this song": a lesson path of duets from an audio recording."""
    from duet.songwriter.audio.pipeline import transcription_to_midi
    from duet.teacher.pedagogy import teach_song

    robot = robot_asked(args)
    midi = transcription_to_midi(_transcribe(args.audio))
    path = teach_song(midi, args.target, Path(args.audio).stem, duo_asked(args, robot), robot)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for i, step in enumerate(path.steps, start=1):
        file = out / f"{i:02d}-level{step.difficulty}-{round(step.tempo_factor * 100)}pct.json"
        write_song(args, step.song, str(file))
        print(f"step {i}: {step.title} ({step.song.meta.tempo_bpm:g} bpm) -> {file}")
    print("play each step with --wait until you get 90% right, then move on")
    return 0


@commands.command("check", "can the robot play this song?")
def _add_check(p: argparse.ArgumentParser) -> None:
    p.add_argument("song")
    p.set_defaults(func=cmd_check)


@commands.command("repair", "make the robot part playable")
def _add_repair(p: argparse.ArgumentParser) -> None:
    p.add_argument("song")
    p.add_argument("out")
    p.set_defaults(func=cmd_repair)


@commands.command("convert", "convert between Song JSON and MIDI")
def _add_convert(p: argparse.ArgumentParser) -> None:
    p.add_argument("song")
    p.add_argument("out")
    p.set_defaults(func=cmd_convert)


@commands.command("compose", "write a duet from a text request (needs ChatGPT's key)", "model")
def _add_compose(p: argparse.ArgumentParser) -> None:
    p.add_argument("prompt")
    p.add_argument("out", help="output .json or .mid")
    p.add_argument("--difficulty", type=int, default=2)
    p.add_argument("--bars", type=int, default=8)
    p.add_argument("--lead", choices=["bot", "human"], default="human", help="who has the melody")
    p.set_defaults(func=cmd_compose)


@commands.command("transcribe", "audio file (wav, mp3, m4a, video...) to MIDI")
def _add_transcribe(p: argparse.ArgumentParser) -> None:
    p.add_argument("audio")
    p.add_argument("out", help="output .mid")
    p.add_argument("--quantize", type=float, default=1.0, help="0 = as played, 1 = on the grid")
    p.add_argument("--duet", help="also arrange a playable duet into this .json or .mid file")
    p.add_argument(
        "--difficulty",
        type=int,
        default=1,
        help="the pianist's left-hand level for --duet (a tune alone has no left hand)",
    )
    p.set_defaults(func=cmd_transcribe)


@commands.command("eval", "run the composition evaluation set (calls ChatGPT)", "model")
def _add_eval(p: argparse.ArgumentParser) -> None:
    p.add_argument("cases", nargs="?", default="evals/prompts.yaml")
    p.add_argument("--out", help="save results (JSON), e.g. as the next baseline")
    p.add_argument("--baseline", help="fail if results regress against this run")
    p.add_argument("--limit", type=int, default=0, help="only the first N cases")
    p.add_argument("--workers", type=int, default=4)
    p.set_defaults(func=cmd_eval)


@commands.command("vary", "a variation: slower, faster, easier, swap, or any request")
def _add_vary(p: argparse.ArgumentParser) -> None:
    p.add_argument("song")
    p.add_argument("instruction", help="built in: slower faster easier swap; else asks ChatGPT")
    p.add_argument("out")
    p.set_defaults(func=cmd_vary)


@commands.command("teach", "teach me this song: lesson steps from a recording")
def _add_teach(p: argparse.ArgumentParser) -> None:
    p.add_argument("audio")
    p.add_argument("--target", type=int, default=3, help="the level to reach")
    p.add_argument("--out", default="lesson")
    p.set_defaults(func=cmd_teach)
