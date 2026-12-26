"""A whole performance, replayed on the firmware's own core at the moments the Hub sent
each message, against the Hub's simulated rig (rig_sim.firmware)."""

import pytest

from duet.conductor.perform import VirtualClock, one_rig, perform
from duet.instruments.profile import keyboard_profile, robot_profile
from duet.listener.listening import SimulatedPianist
from duet.music.song import load_song
from duet.orchestrator.performers import in_use
from duet.orchestrator.timelines import led_count
from duet.protocol import LedFrameAt
from duet.rig_sim.firmware import differences, replay
from duet.rig_sim.play import PRESSED_US, play
from duet.rig_sim.rig import SimulatedRig
from helpers import EXAMPLE, under_a_strip_of

BOTTLES = robot_profile()


def performed(keyboard, mode="wait", start=12_000):
    song = load_song(EXAMPLE)
    clock = VirtualClock()
    rig = SimulatedRig(BOTTLES, clock=clock, position=start, leds=led_count(keyboard))
    keys = SimulatedPianist(reaction_s=0.3) if mode == "wait" else None
    routes = one_rig(song, [rig])
    perform(song, routes, clock, instruments=in_use(BOTTLES, keyboard), keys=keys, mode=mode)
    rig.run()
    return rig


@pytest.mark.parametrize("mode", ["wait", "play"])
def test_the_firmware_core_plays_a_performance_as_the_hub_s_rig_does(mode, firmware_cli):
    rig = performed(keyboard_profile(), mode)
    core = replay(rig, 12_000, firmware_cli)
    assert [c for c in differences(rig, core) if not c["ok"]] == []
    assert core.homings[0].end_us == rig.homings[0].end_us  # homes when a stepper would
    assert [f.rgb for f in core.led_frames] == [f.rgb for f in rig.led_frames]


def test_the_firmware_refuses_lights_for_a_longer_strip_than_its_own(firmware_cli):
    rig = performed(under_a_strip_of(keyboard_profile(), 300))  # 367 LEDs; the rig has 176
    core = replay(rig, 12_000, firmware_cli)
    failed = {c["what"] for c in differences(rig, core) if not c["ok"]}
    assert failed == {"LED frames", "accepted"}
    assert set(core.refused) == {"LEDs outside the strip"}


@pytest.mark.parametrize("source", ["stored", "rig"])
def test_the_firmware_core_plays_from_its_memory_as_the_hub_s_model_does(source, firmware_cli):
    played = play(source, load_song(EXAMPLE), BOTTLES, keyboard_profile(), carriage=12_000)
    core = replay(played.rig, 12_000, firmware_cli, played.inputs, played.midi)
    assert [c for c in differences(played.rig, core) if not c["ok"]] == []
    assert len(core.strikes) == 9 and not core.refused  # every bottle note, nothing refused
    assert core.homings[0].start_us == PRESSED_US  # the button, not a message


def test_the_conductor_will_not_play_lights_for_another_strip():
    song = load_song(EXAMPLE)
    dense = under_a_strip_of(keyboard_profile(), 300)
    rig = SimulatedRig(BOTTLES)  # 176 LEDs, as rig.h
    with pytest.raises(ValueError, match="need 367 LEDs; the device's strip has 176"):
        perform(song, one_rig(song, [rig]), VirtualClock(), instruments=in_use(BOTTLES, dense))
    assert rig.wire == []  # nothing was sent


def test_the_simulated_rig_refuses_leds_outside_its_strip_as_the_firmware_does():
    rig = SimulatedRig(BOTTLES, leds=10)
    rig.send(LedFrameAt(1_000, 4, 6, (9, 9, 9), ch=1))
    with pytest.raises(ValueError, match="strip has 10"):
        rig.send(LedFrameAt(1_000, 5, 6, (9, 9, 9), ch=1))
