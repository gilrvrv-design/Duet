"""A song performed on the simulated rig, by the real planner and conductor, with the
Hub or without it (played from the rig's memory)."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Literal

from duet.clock import Clock
from duet.conductor.perform import Performance, VirtualClock, one_rig, perform
from duet.instruments.kinematics import reachability
from duet.instruments.profile import KeyboardProfile, RobotProfile
from duet.music.song import Duo, Song
from duet.orchestrator.fitting import for_the_rig
from duet.orchestrator.performers import in_use
from duet.orchestrator.plan import build_plan
from duet.orchestrator.planfile import RIG, PlanFile, plan_file
from duet.protocol import PlanUpload, message_time_us
from duet.record import PlayedNote
from duet.rig_sim.carriage_plan import HOME_STEPS
from duet.rig_sim.rig import SimulatedRig
from duet.songwriter.midi_io import read_midi, song_to_midi_bytes


def simulate(
    score: Song,
    robot: RobotProfile,
    keyboard: KeyboardProfile,
    *,
    keys=None,
    mode: str = "play",
    clock: Clock | None = None,
    carriage: int = HOME_STEPS,
) -> tuple[SimulatedRig, Performance]:
    """``score`` on a simulated rig fitted with the keyboard's LED strip, its carriage
    at ``carriage`` before it is homed; ``keys`` and ``mode`` as for ``perform``. The rig
    (after it has run everything) and the performance."""
    clock = clock or VirtualClock()
    rig = SimulatedRig(robot, clock=clock, position=carriage, keyboard=keyboard)
    instruments = in_use(robot, keyboard)
    perf = perform(
        score, one_rig(score, [rig]), clock, instruments=instruments, keys=keys, mode=mode
    )
    rig.run()
    return rig, perf


def piano_part(perf: Performance) -> tuple[list[PlayedNote], str]:
    """What sounds on the piano besides the bots: the pianist's notes as heard, or, when
    nobody was listened to, the pianist's part as planned (and which of the two)."""
    if perf.played:
        return perf.played, "the pianist as heard"
    planned = [PlayedNote(n.t_us, n.pitch) for n in perf.planned if n.performer == "human"]
    return planned, "the pianist's part as planned"


# How the rig's player plays a plan from its memory (firmware duet_player.hpp, checked by
# tests/conformance/test_firmware.py): it homes, then the plan's t_us 0 comes this long
# after the carriage is home, and each command is queued this far, and the carriage's longest
# way to a bottle, ahead of its time.
PLAY_LEAD_US = 500_000
PLAY_LOOKAHEAD_US = 500_000
PRESSED_US = 0  # when the play button is pressed, in the simulations without the Hub
UPLOADED_US = -1_000_000  # when the Hub stored the plan on the rig, before that

Source = Literal["hub", "stored", "rig"]
DEFAULT_SOURCE: Source = "hub"  # as a rig plays: the Hub streams the song
SOURCE_LABELS: dict[str, str] = {
    "hub": "with the Hub",
    "stored": "stored plan, no server",
    "rig": "planned on the rig, no server",
}
SOURCES: dict[str, str] = {
    "hub": "with the Hub: it streams the song live",
    "stored": "without the Hub: the plan it stored on the rig, played with the button",
    "rig": "without any server: the rig plans a MIDI file itself, played with the button",
}


@dataclass
class Played:
    """A song played on the simulated rig, and what the firmware core is given to play
    it the same way: the lines for ``duet_core_cli --replay`` (``(t_us, "<json>")`` or
    ``(t_us, "press")``) and, when the rig plans it, the MIDI file."""

    rig: SimulatedRig
    perf: Performance
    score: Song
    inputs: list[tuple[int, str]]
    midi: bytes | None = None


def play(
    source: Source,
    score: Song,
    robot: RobotProfile,
    keyboard: KeyboardProfile,
    *,
    keys=None,
    mode: str = "play",
    clock: Clock | None = None,
    carriage: int = HOME_STEPS,
) -> Played:
    """``score`` played on the simulated rig with the Hub (``"hub"``: streamed live; the
    only way the pianist can be waited for or followed) or without it: the Hub's plan
    stored on the rig earlier (``"stored"``), or a MIDI file the rig plans itself
    (``"rig"``), played from the rig's memory when its button is pressed."""
    if source == "hub":
        rig, perf = simulate(
            score, robot, keyboard, keys=keys, mode=mode, clock=clock, carriage=carriage
        )
        return Played(rig, perf, score, [(t, m.to_json()) for t, m in rig.wire])
    if mode != "play":
        raise ValueError(f"without the Hub nobody listens for the pianist: {mode} mode needs it")
    if source == "stored":
        plan = plan_file(score, robot, keyboard, RIG)
        upload = PlanUpload(slot=0, lines=len(plan.commands), title=plan.title)
        inputs = [(UPLOADED_US, m.to_json()) for m in [upload, *plan.commands]]
        rig, perf = from_memory(score, plan, robot, keyboard, carriage)
        return Played(rig, perf, score, [*inputs, (PRESSED_US, "press")])
    midi = song_to_midi_bytes(score, in_use(robot, keyboard))
    heard = read_midi(
        midi, title=score.meta.title, duo=Duo(bot_instrument=robot.instrument.named_in_songs)
    )[0]
    playable = for_the_rig(heard, robot, keyboard)[0].song  # as the rig's planner does
    plan = plan_file(playable, robot, keyboard, RIG)
    rig, perf = from_memory(playable, plan, robot, keyboard, carriage)
    return Played(rig, perf, playable, [(PRESSED_US, "press")], midi)


def from_memory(
    score: Song, plan: PlanFile, robot: RobotProfile, keyboard: KeyboardProfile, carriage: int
) -> tuple[SimulatedRig, Performance]:
    """``plan`` (``score``'s), stored on the rig and played when its button is pressed,
    as the firmware's player plays it: home, then each command queued ahead of its time."""
    rig = SimulatedRig(robot, position=carriage, keyboard=keyboard)
    rig.home(PRESSED_US)  # the button: the player homes first (no message, so no Hub)
    homing = rig.homings[-1]
    base = homing.end_us + PLAY_LEAD_US
    lookahead = PLAY_LOOKAHEAD_US + reachability(robot).longest_ms * 1000
    for m in plan.commands if homing.found else []:
        due = message_time_us(m) + base
        rig.send(replace(m, t_us=due), at_us=max(homing.end_us, due - lookahead))
    rig.run()
    whole = build_plan(score, instruments=in_use(robot, keyboard))
    bar_one = base - message_time_us(whole.messages[0])  # the plan starts at its first command
    perf = Performance(start_us=bar_one, planned=whole.at(bar_one).planned)
    return rig, perf
