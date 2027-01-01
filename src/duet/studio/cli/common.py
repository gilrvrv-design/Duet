"""What the commands share: how one is registered, the options several take, and the song,
the rig and the piano they name."""

from __future__ import annotations

import argparse
import contextlib
import sys
from collections.abc import Callable
from pathlib import Path

from duet.conductor.link.gateway import CONNECT_TIMEOUT_S
from duet.conductor.link.limits import as_it_says
from duet.conductor.rigs import greeted
from duet.instruments.instrument import Instrument
from duet.instruments.profile import (
    KeyboardProfile,
    RobotProfile,
    keyboard_profile,
    load_profile_file,
    robot_profile,
)
from duet.listener.listening import midi_keys
from duet.listener.rig_ears import HEARING
from duet.music.song import Duo, Song, load_song
from duet.orchestrator.fitting import for_the_rig
from duet.orchestrator.performers import Instruments, carriage_bots, in_use
from duet.orchestrator.planfile import Board
from duet.rig_sim.play import SOURCES
from duet.songwriter.midi_io import read_midi, save_midi

SOURCE_NAMES = list(SOURCES)
SOURCE_HELP = "; ".join(f"{name}: {what}" for name, what in SOURCES.items())

Adds = Callable[[argparse.ArgumentParser], None]  # a command's own arguments, and its func


class Commands(list[tuple[str, str, tuple[str, ...], Adds]]):
    """Some commands, in the order ``--help`` lists them: each its name, its help, the shared
    options it takes (shared_options), and what adds its own arguments."""

    def command(self, name: str, help: str, *shared: str) -> Callable[[Adds], Adds]:
        """Adds the function it decorates as the command ``name``, taking the ``shared``
        options as well as its own."""

        def add(own: Adds) -> Adds:
            self.append((name, help, shared, own))
            return own

        return add


def robot_asked(args) -> RobotProfile:
    """``--robot`` is a built-in profile id or a calibrated profile file (.yaml)."""
    if str(args.robot).endswith((".yaml", ".yml")):
        profile = load_profile_file(args.robot)
        if not isinstance(profile, RobotProfile):
            raise SystemExit(f"{args.robot} is not a robot profile")
        return profile
    return robot_profile(args.robot)


def rig_on_device(args) -> tuple[RobotProfile, Board]:
    """``--robot`` as the rig at ``--device`` plays it: with the notes it says it has, and as
    fast as it says; and that board, as it describes itself."""
    robot = robot_asked(args)
    _, board = greeted(args.device, robot, CONNECT_TIMEOUT_S)
    return as_it_says(robot, board.said), board


def robot_on_device(args) -> RobotProfile:
    return rig_on_device(args)[0]


def check_compiled_in(robot: RobotProfile) -> None:
    """Refuses a ``robot`` the firmware core would play by other numbers: it has those of the
    built-in instrument files, not a calibrated file's."""
    try:
        built_in = robot_profile(robot.id)
    except KeyError:
        raise SystemExit(f"the firmware core has no instrument {robot.id}") from None
    if (robot.instrument.bot, robot.pitches) != (built_in.instrument.bot, built_in.pitches):
        raise SystemExit(
            f"the firmware core plays {robot.id} by the numbers compiled into it, not this "
            f"file's: put them in src/duet/instruments/profiles/{robot.id}.yaml, then run "
            "make -C firmware instruments build/duet_core_cli"
        )


def keyboard_asked(args) -> KeyboardProfile:
    return keyboard_profile(args.piano)


def duo_asked(args, robot: RobotProfile) -> Duo:
    """The duet's line-up: ``robot`` (from ``--robot``) and the ``--piano``."""
    return Duo(
        bot_instrument=robot.instrument.named_in_songs, human_instrument=keyboard_asked(args).id
    )


def instruments_asked(args) -> dict[str, Instrument]:
    """The instruments this command plays, by id: ``--robot`` may be a calibrated file."""
    return in_use(robot_asked(args), keyboard_asked(args))


def read_song(args, path: str) -> Song:
    """The song in the file ``path``: a MIDI file's parts are for the ``--robot`` and the
    ``--piano``, and song JSON's for the instruments it names."""
    if Path(path).suffix.lower() in (".mid", ".midi"):
        duo = duo_asked(args, robot_asked(args))
        score, warnings = read_midi(path, title=Path(path).stem, duo=duo)
        for warning in warnings:  # what the import had to ignore or change
            print(f"warning: {warning}", file=sys.stderr)
        return score
    return load_song(Path(path))


def write_song(args, score: Song, path: str) -> None:
    if Path(path).suffix.lower() in (".mid", ".midi"):
        save_midi(score, path, instruments_asked(args))
    else:
        Path(path).write_text(score.to_json(), encoding="utf-8")


def song_asked(args, robot: RobotProfile) -> Song:
    """The song a command plays: read, cut to ``--only`` if given, and its bot parts made
    playable (saying so when something changed)."""
    score = read_song(args, args.song)
    if args.only:
        score = score.only(args.only)
    _for_this_carriage(score, robot, instruments_asked(args))
    result, _ = for_the_rig(score, robot, keyboard_asked(args))
    if result.changes:
        print(f"repaired {len(result.changes)} problem(s) so the bots can play it")
    return result.song


def _for_this_carriage(score: Song, robot: RobotProfile, playing: Instruments) -> None:
    """Refuses a song with notes for another carriage than ``robot``: its moves would be
    the other's, by the other's limits."""
    for bot in carriage_bots(score, playing):
        asked = score.parts[bot.part].instrument
        if asked not in playing and score.part_events(bot.part):
            raise SystemExit(
                f"the {bot.part} part is for {asked}, not {robot.id}: give --robot {asked}"
            )


def shared_options() -> dict[str, argparse.ArgumentParser]:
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
    model.add_argument(
        "--model", default=None, help="ChatGPT model id (default: DUET_CHATGPT_MODEL)"
    )
    return {"source": source, "pianist": pianist, "model": model}


def live_keys(args) -> contextlib.AbstractContextManager:
    """A real pianist on a MIDI keyboard, where one was asked for (--midi-in), else None;
    the keyboard closes when done with. (--mic opens on the rig, once connected.)"""
    if args.midi_in:
        return midi_keys(args.midi_in)
    return contextlib.nullcontext()


def describe(hello) -> str:
    """One line about a device: who it is, its board and what the board can do."""
    features = ", ".join(hello.features) or "no extras"
    return f"{hello.device_id} ({hello.board}: {features})"
