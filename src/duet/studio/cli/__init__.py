"""Command line: check, repair, convert and play duets."""

from __future__ import annotations

import argparse
import os
import sys

from duet.conductor.link.gateway import DeviceFault, DeviceMismatch
from duet.instruments.instrument import CARRIAGE_SPEED, plan_carriages
from duet.listener.recording import RecordingError
from duet.music.pitch import PitchError
from duet.music.song import DUO, LineUpError
from duet.orchestrator.planfile import PlanError
from duet.record import RecordError
from duet.rig_sim.firmware import FirmwareFailed
from duet.rig_sim.firmware_lab import LabError
from duet.songwriter.audio.io import AudioError
from duet.songwriter.audio.pipeline import TranscriberUnavailable, TranscriptionFailed
from duet.songwriter.compose.composer import ComposerError
from duet.songwriter.compose.conversation import CompositionError
from duet.songwriter.variations import VariationError
from duet.studio.cli import playing, rig, songs
from duet.studio.cli.common import shared_options


def build_parser() -> argparse.ArgumentParser:
    """The ``duet`` command line: the rig's profiles, then one command each."""
    options = shared_options()
    parser = argparse.ArgumentParser(prog="duet", description=__doc__)
    parser.add_argument(
        "--robot", default=DUO.bot_instrument, help="robot profile id or calibrated .yaml file"
    )
    parser.add_argument("--piano", default=DUO.human_instrument, help="keyboard profile")
    sub = parser.add_subparsers(dest="command", required=True)
    for name, help, shared, add in (*songs.commands, *playing.commands, *rig.commands):
        add(sub.add_parser(name, help=help, parents=[options[o] for o in shared]))
    return parser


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
