"""A whole performance, replayed on the firmware's own core at the moments the Hub sent
each message, against the Hub's simulated rig (rig_sim.firmware)."""

import pytest

from duet.conductor.perform import VirtualClock, one_rig, perform
from duet.instruments.profile import keyboard_profile, robot_profile
from duet.listener.listening import SimulatedPianist
from duet.music.song import load_song
from duet.orchestrator.performers import in_use
from duet.protocol import LedFrameAt, Light, LightAt
from duet.rig_sim.firmware import differences, replay
from duet.rig_sim.play import PRESSED_US, play
from duet.rig_sim.rig import SimulatedRig
from helpers import EXAMPLE

BOTTLES = robot_profile()


def performed(keyboard, mode="wait", start=12_000):
    song = load_song(EXAMPLE)
    clock = VirtualClock()
    rig = SimulatedRig(BOTTLES, clock=clock, position=start, keyboard=keyboard)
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


def test_the_firmware_shows_every_light_as_the_hub_works_it_out(firmware_cli):
    """Every light, on then out, one key's over another's: the LEDs and colours on the
    firmware's own strip are the Hub's (duet.instruments.lights)."""
    rig = SimulatedRig(BOTTLES)
    whole = {Light.COUNT_IN, Light.FINISH, Light.YOUR_TURN}
    lights = [
        (light, on, key)
        for light in Light
        for on in (True, False)
        for key in ([None] if light in whole else [21, 60, 61, 108])
    ]
    for i, light in enumerate(lights, start=1):
        rig.send(LightAt(i * 10_000, *light, seq=i, ch=1), at_us=0)
    rig.run()
    core = replay(rig, 0, firmware_cli)
    frames = [(f.first, f.count, f.rgb) for f in rig.led_frames]
    assert [(f.first, f.count, f.rgb) for f in core.led_frames] == frames
    assert len(frames) == len(lights) and not core.refused


@pytest.mark.parametrize("source", ["stored", "rig"])
def test_the_firmware_core_plays_from_its_memory_as_the_hub_s_model_does(source, firmware_cli):
    played = play(source, load_song(EXAMPLE), BOTTLES, keyboard_profile(), carriage=12_000)
    core = replay(played.rig, 12_000, firmware_cli, played.inputs, played.midi)
    assert [c for c in differences(played.rig, core) if not c["ok"]] == []
    assert len(core.strikes) == 9 and not core.refused  # every bottle note, nothing refused
    assert core.homings[0].start_us == PRESSED_US  # the button, not a message


def test_the_simulated_rig_refuses_leds_outside_its_strip_as_the_firmware_does():
    rig = SimulatedRig(BOTTLES)  # 176 LEDs, as rig.h
    rig.send(LedFrameAt(1_000, 170, 6, (9, 9, 9), ch=1))
    with pytest.raises(ValueError, match="strip has 176"):
        rig.send(LedFrameAt(1_000, 171, 6, (9, 9, 9), ch=1))


def test_the_simulated_rig_refuses_a_key_off_its_piano_as_the_firmware_does():
    with pytest.raises(ValueError, match="key 20 is not on this rig's piano"):
        SimulatedRig(BOTTLES).send(LightAt(1_000, Light.PLAY, True, 20, ch=1))
