"""A song performed on the simulated rig, by the real planner and conductor."""

from __future__ import annotations

from duet.clock import Clock
from duet.conductor.perform import Performance, VirtualClock, one_rig, perform
from duet.instruments.profile import KeyboardProfile, RobotProfile
from duet.music.song import Song
from duet.orchestrator.performers import in_use
from duet.orchestrator.timelines import HOME_STEPS, led_count
from duet.record import PlayedNote
from duet.rig_sim.rig import SimulatedRig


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
    rig = SimulatedRig(robot, clock=clock, position=carriage, leds=led_count(keyboard))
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
