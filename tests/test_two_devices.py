"""A xylophone rig and a piano with its own light board: the bots on one device, the
pianist's lights on another, and boards plugged in over USB serial."""

import asyncio
import os
import re
from contextlib import contextmanager

import pytest

import native_device
from duet.conductor.link.gateway import DeviceGateway
from duet.conductor.link.lines import LineLink
from duet.conductor.perform import RealClock, VirtualClock, lights_apart, perform
from duet.instruments.profile import VIRTUAL_XYLOPHONE, keyboard_profile, robot_profile
from duet.listener.rig_ears import RigEars
from duet.music.song import load_song
from duet.orchestrator.performers import in_use
from duet.protocol import MICROPHONE, Bottle, LedFrameAt
from duet.rig_sim.rig import SimulatedRig
from duet.studio.cli import main
from helpers import EXAMPLE, eventually

BOTTLES = robot_profile(VIRTUAL_XYLOPHONE)
INSTRUMENTS = in_use(BOTTLES, keyboard_profile())
LED = re.compile(r"^# led t_us=(-?\d+) first=(\d+) count=(\d+) rgb=(\d+),(\d+),(\d+)")
STRIKE = re.compile(r"^# strike ")


def test_the_bots_play_on_the_rig_and_the_lights_show_on_the_piano_s_board():
    song = load_song(EXAMPLE)
    clock = VirtualClock()
    rig, lights = SimulatedRig(BOTTLES, clock=clock), SimulatedRig(BOTTLES, clock=clock)
    perform(song, lights_apart(song, rig, lights, INSTRUMENTS), clock, instruments=INSTRUMENTS)
    rig.run(), lights.run()
    assert len(rig.strikes) == 9 and not rig.faults
    assert all(f.rgb == (0, 0, 0) for f in rig.led_frames)  # only dark, when it was homed
    assert lights.strikes == [] and lights.homings == [] and lights.moves == []
    assert any(f.rgb != (0, 0, 0) for f in lights.led_frames) and not lights.faults


@contextmanager
def two_boards():
    """The native device twice, linked like USB serial ports: the rig and the piano's board."""
    rig_board = native_device.start()
    try:
        light_board = native_device.start()
    except BaseException:
        rig_board.stop()
        raise
    try:
        with (
            DeviceGateway(rig_board.serial_url, timeout_s=10, profile=BOTTLES) as rig,
            DeviceGateway(light_board.serial_url, timeout_s=10) as lights,
        ):
            yield rig, lights
    finally:
        rig_board.stop(), light_board.stop()


def test_two_firmware_boards_share_a_performance():
    """The real firmware on both."""
    song = load_song(EXAMPLE)
    with two_boards() as (rig, lights):
        routes = lights_apart(song, rig, lights, INSTRUMENTS)
        perform(song, routes, RealClock(), instruments=INSTRUMENTS)
        for gateway in (rig, lights):
            gateway.wait_acked()
        frames = sum(isinstance(msg, LedFrameAt) for _, msg in lights.sent)

        def all_shown() -> bool:  # the last notes and lights
            strikes = sum(1 for line in rig.console if STRIKE.match(line))
            return strikes == 9 and sum(1 for ln in lights.console if LED.match(ln)) == frames

        assert eventually(all_shown, 10)
        rig_lines, light_lines = list(rig.console), list(lights.console)
        assert rig.errors == lights.errors == [] and rig.faults == lights.faults == []
    lit = [m for m in map(LED.match, light_lines) if m and any(int(c) for c in m.groups()[3:])]
    assert sum(1 for line in rig_lines if STRIKE.match(line)) == 9
    assert not any(STRIKE.match(line) for line in light_lines)
    assert lit and not any(LED.match(line) for line in rig_lines)


def test_a_board_on_a_usb_serial_port_speaks_lines():
    """serial:///dev/... opens the port as a line link (a pseudo-terminal stands in for the
    board's USB serial port)."""
    board, port = os.openpty()

    async def talk() -> tuple[str, bytes]:
        link = await LineLink.open(f"serial://{os.ttyname(port)}")
        await link.send('{"type":"greet","seq":0}')
        heard = await asyncio.to_thread(os.read, board, 100)  # off the link's event loop
        os.write(board, b'duet: booting\r\n{"type":"hello","seq":0}\r\n')
        message = await asyncio.wait_for(link.recv(), 5)
        await link.close()
        return message, heard

    message, heard = asyncio.run(talk())
    assert heard == b'{"type":"greet","seq":0}\n'
    assert message == '{"type":"hello","seq":0}'  # the boot log is not a message


def test_the_lights_need_the_rig_too(capsys):
    assert main(["play", str(EXAMPLE), "--sim", "--lights", "serial:///dev/ttyUSB0"]) == 2
    assert "add --device" in capsys.readouterr().err


@pytest.mark.parametrize("url", ["serial://", "serial:///"])
def test_a_serial_url_names_its_port(url):
    with pytest.raises(ValueError, match="serial:///dev/"):
        asyncio.run(LineLink.open(url))


def test_the_piano_s_board_is_told_when_each_bottle_sounds():
    """Its microphone hears the bottles the rig strikes: the Hub tells it when each one
    sounds, on its own clock, so it does not take them for the pianist."""
    song = load_song(EXAMPLE)
    told: list[tuple[Bottle, int]] = []
    with two_boards() as (rig, lights):
        lights.on_sent(lambda msg, _: told.append(msg) if isinstance(msg, Bottle) else None)
        ears = RigEars(lights)
        perf = perform(
            song, lights_apart(song, rig, lights, INSTRUMENTS), RealClock(),
            instruments=INSTRUMENTS, keys=ears, mode="play",
        )  # fmt: skip
        ears.close()
        for gateway in (rig, lights):
            gateway.wait_acked()
        assert rig.errors == lights.errors == [] and rig.faults == lights.faults == []
        assert not any(isinstance(msg, Bottle) for _, msg in rig.sent)
    bots = [p for p in perf.planned if p.performer == "bot"]
    assert [(m.t_us, m.pitch) for m in told] == [(p.t_us, p.pitch) for p in bots]
    assert all(m.ch == lights.channels[MICROPHONE] for m in told)
